"""Snippet and claim-draft extraction helpers for ``evidence_retrieval``.

Pure text-processing helpers for sentence splitting, hallmark-pattern
matching, target-mention extraction, quote trimming, and verbatim-anchored
``EvidenceClaimDraft`` construction. Re-exported by
:mod:`accessible_surfaceome.tools.evidence_retrieval`.
"""

from __future__ import annotations

import re

from ._evidence_retrieval_catalog import _SECTION_TO_CLAIM, _CategorySpec
from ._shared.gene_gazetteer import extract_symbol_tokens, sentence_subject
from ._shared.models import (
    CandidateSnippet,
    EvidenceClaimDraft,
    Paper,
    PaperSection,
    PaperSection_,
)

# A sentence-ish splitter. Doesn't try to be perfect — surface biology
# papers use plenty of "Fig. 3A" and "i.e." that throw off naive
# splitters, so we keep a lenient pattern and let the cap do
# the trimming.
_SENTENCE_SPLIT = re.compile(r"(?<=[.!?])\s+(?=[A-Z(])")

# Score bump for a sentence that names the target gene, so on-subject
# snippets outrank anaphoric ones ("the protein was detected...").
_TARGET_MENTION_BOOST = 2.0

# For the high-throughput categories, a sentence that names the target
# but doesn't fire a methodology hallmark is still load-bearing — it is
# the paper-level attribution that ties the methodology (described in a
# different sentence) to this specific gene. We emit those as separate
# CandidateSnippets with this synthetic hallmark_phrase so the agent
# (and audit code) can tell them apart from regex-matched ones.
TARGET_MENTION_HALLMARK = "target_mention"

# Max target-mention snippets emitted per paper. Keeps the snippet
# budget bounded while ensuring at least one target-attribution
# excerpt makes it through alongside the methodology snippets.
_MAX_TARGET_MENTIONS_PER_PAPER = 3

# Verbatim-quote cap for ``CandidateSnippet.text``. Substring-anchored
# into ``SourceTextStore`` at promotion; bumped from 200 → 600 to fit
# up to ~3 sentences of context (EGFR audit, 2026-05-15: 10/37 quotes
# were truncated mid-clause at the old 199-char ceiling). Schema-side
# cap is in ``models.CandidateSnippet.text`` / ``EvidenceClaim.quote``;
# this constant is the snippet extractor's pre-cap target so the schema
# never has to refuse a tool-emitted snippet.
_QUOTE_MAX_CHARS = 600

# Context-excerpt cap. ``CandidateSnippet.text`` is the substring
# anchor; ``context_excerpt`` carries broader surrounding text
# (≤1500 chars) so the agent can READ the snippet in situ. High-
# throughput methodology routinely spans multiple sentences ("Cells
# were biotinylated. Eluted proteins were analyzed by LC-MS/MS")
# and the focal-sentence-only quote is insufficient context without it.
_CONTEXT_EXCERPT_MAX_CHARS = 1500


def _adjacent_context(
    section_text: str,
    focal_sentence: str,
    *,
    max_chars: int = _CONTEXT_EXCERPT_MAX_CHARS,
) -> str | None:
    """Return up to ``max_chars`` of section text around ``focal_sentence``.

    Picks the focal sentence + at most one sentence on each side, joined
    with single spaces. Returns ``None`` when the focal sentence stands
    alone in its section (no extra context to add) or when the lookup
    can't locate it among the split sentences (punctuation-edge cases).

    The window is verbatim from ``section_text`` — if downstream code
    wants to register it as a quote-anchorable excerpt it can; the
    primary use is the agent's understanding of multi-sentence
    methodology context.
    """
    sentences = _split_sentences(section_text)
    try:
        idx = sentences.index(focal_sentence)
    except ValueError:
        return None
    start = max(0, idx - 1)
    end = min(len(sentences), idx + 2)
    chosen = sentences[start:end]
    if len(chosen) <= 1:
        return None  # focal sentence is alone — no useful surrounding context
    window = " ".join(chosen)
    if len(window) <= max_chars:
        return window
    # Window too long: try dropping the further-out sentence first to
    # keep focal + one adjacent.
    if start < idx:
        narrowed = " ".join(sentences[idx:end])
        if len(narrowed) <= max_chars:
            return narrowed
    if end > idx + 1:
        narrowed = " ".join(sentences[start : idx + 1])
        if len(narrowed) <= max_chars:
            return narrowed
    return None  # even minimal context overflows — give up rather than truncate mid-sentence


def _extract_snippets(
    *,
    paper: Paper,
    spec: _CategorySpec,
    max_snippets: int,
    target_names: frozenset[str] = frozenset(),
    gazetteer: frozenset[str] = frozenset(),
) -> list[CandidateSnippet]:
    """Pull up to ``max_snippets`` candidate sentences from ``paper.sections``.

    Per-section: split into sentences, score each by section weight ×
    hallmark-match count, keep the top sentences (capped at
    ``_QUOTE_MAX_CHARS``). Deduplicate against already-emitted snippets
    from the same paper.

    ``target_names`` + ``gazetteer`` drive the subject-grounding filter
    (see :func:`accessible_surfaceome.tools._shared.gene_gazetteer.sentence_subject`):
    a sentence about a *competing* gene — a sibling target on a
    multi-target paper — is dropped, and a sentence that names the
    target is score-boosted. Both default empty, in which case the
    filter is a no-op and extraction behaves as it did pre-filter.
    """
    if not paper.sections or not spec.hallmark_patterns:
        return []
    source_id = f"PMC:{paper.pmc_id}" if paper.pmc_id else f"PMID:{paper.pmid}"
    candidates: list[tuple[float, CandidateSnippet]] = []
    for section in paper.sections:
        weight = spec.section_weights.get(section.name, 0.5)
        if weight <= 0:
            continue
        section_enum = _SECTION_TO_CLAIM.get(section.name, "other")
        # Per-section paper-level relaxation. High-throughput methods
        # describe the experiment generically and only name the target in
        # a different sentence (or supplementary table). When the target
        # appears anywhere in this section's text we keep "competing"
        # sentences too — they're describing the same experiment.
        section_mentions_target = bool(target_names) and any(
            tok in target_names for tok in extract_symbol_tokens(section.text)
        )
        for sentence in _split_sentences(section.text):
            # Subject-grounding: drop sentences about a sibling gene,
            # boost sentences that name the target. Computed once per
            # sentence, before the (pattern-independent) hallmark loop.
            subject = sentence_subject(
                sentence, target_names=target_names, gazetteer=gazetteer
            )
            if subject == "competing" and not (
                spec.accepts_paper_level_evidence and section_mentions_target
            ):
                continue
            for pattern in spec.hallmark_patterns:
                match = pattern.search(sentence)
                if not match:
                    continue
                snippet_text = _trim_to_quote_cap(sentence, match)
                if not snippet_text:
                    continue
                # Confirm the trimmed snippet is a substring of the
                # source body — otherwise the orchestrator's substring
                # check (which runs against the same body) would reject
                # a claim made from this snippet.
                if snippet_text not in section.text:
                    continue
                score = weight + min(
                    2.0, _count_hallmarks(sentence, spec.hallmark_patterns)
                )
                if subject == "target":
                    score += _TARGET_MENTION_BOOST
                candidates.append(
                    (
                        score,
                        CandidateSnippet(
                            source_id=source_id,
                            section=section_enum,
                            figure_or_table_id=None,
                            text=snippet_text,
                            score=score,
                            hallmark_phrase=match.group(0)[:80],
                            context_excerpt=_adjacent_context(section.text, sentence),
                        ),
                    )
                )
                break  # one pattern match per sentence is enough
    candidates.sort(key=lambda pair: pair[0], reverse=True)

    seen: set[str] = set()
    chosen: list[CandidateSnippet] = []
    for _, snippet in candidates:
        # Dedup on normalized text — full-snippet overlap (under the
        # quote cap) is enough to consider the same snippet under
        # different patterns.
        key = re.sub(r"\s+", " ", snippet.text.lower()).strip()
        if key in seen:
            continue
        seen.add(key)
        chosen.append(snippet)
        if len(chosen) >= max_snippets:
            break
    return chosen


def _extract_target_mentions(
    paper: Paper,
    *,
    spec: _CategorySpec,
    target_names: frozenset[str],
    max_mentions: int = _MAX_TARGET_MENTIONS_PER_PAPER,
) -> list[CandidateSnippet]:
    """Emit verbatim ≤``_QUOTE_MAX_CHARS`` sentences where the target gene is named.

    Only fires for ``spec.accepts_paper_level_evidence=True`` categories
    (high-throughput methods) — for antibody assays the existing
    hallmark + target-boost path already covers target-naming sentences.
    The score puts target-mention snippets between the
    hallmark-with-target snippets (which carry both methodology and gene
    in one sentence — the strongest signal) and the methodology-only
    snippets (the paper-level relaxation), so a tier-ranked agent picks
    a target-mention when one is available.

    Sentences over the cap are trimmed around the first target token;
    the trimmed text must still substring-match the source body or the
    snippet is dropped (substring-anchoring guarantee).
    """
    if not spec.accepts_paper_level_evidence or not target_names or not paper.sections:
        return []
    emitted: list[tuple[float, CandidateSnippet]] = []
    seen_norm: set[str] = set()
    source_id = f"PMC:{paper.pmc_id}" if paper.pmc_id else f"PMID:{paper.pmid}"
    for section in paper.sections:
        weight = spec.section_weights.get(section.name, 0.5)
        if weight <= 0:
            continue
        section_enum = _SECTION_TO_CLAIM.get(section.name, "other")
        for sentence in _split_sentences(section.text):
            tokens = extract_symbol_tokens(sentence)
            target_hits = [t for t in tokens if t in target_names]
            if not target_hits:
                continue
            snippet_text = _trim_to_target(sentence, target_hits[0])
            if not snippet_text or snippet_text not in section.text:
                continue
            key = re.sub(r"\s+", " ", snippet_text.lower()).strip()
            if key in seen_norm:
                continue
            seen_norm.add(key)
            # Target-mention scoring: section weight + the existing
            # target boost. A target-named sentence in methods scores
            # weight 3 + boost 2 = 5; in results, 2 + 2 = 4. A
            # hallmark+target sentence still wins (it adds hallmark
            # match credit on top).
            score = weight + _TARGET_MENTION_BOOST
            emitted.append(
                (
                    score,
                    CandidateSnippet(
                        source_id=source_id,
                        section=section_enum,
                        figure_or_table_id=None,
                        text=snippet_text,
                        score=score,
                        hallmark_phrase=TARGET_MENTION_HALLMARK,
                        context_excerpt=_adjacent_context(section.text, sentence),
                    ),
                )
            )
    emitted.sort(key=lambda pair: pair[0], reverse=True)
    return [snippet for _, snippet in emitted[:max_mentions]]


def _trim_to_target(sentence: str, target_token: str) -> str:
    """Trim a sentence to ``_QUOTE_MAX_CHARS``, biased to keep the target
    token in view. Snaps window edges to the nearest clause boundary so
    the snippet doesn't start or end mid-clause.
    """
    sentence = sentence.strip()
    if len(sentence) <= _QUOTE_MAX_CHARS:
        return sentence
    idx = sentence.find(target_token)
    if idx < 0:
        # Token might be a normalized form (hyphens dropped); fall back to first cap chars.
        return sentence[:_QUOTE_MAX_CHARS].rstrip()
    pad = max(0, (_QUOTE_MAX_CHARS - len(target_token)) // 2)
    start = max(0, idx - pad)
    end = min(len(sentence), start + _QUOTE_MAX_CHARS)
    start = max(0, end - _QUOTE_MAX_CHARS)
    snippet = sentence[start:end]
    if start > 0:
        snippet = _snap_left_to_clause(snippet)
    if end < len(sentence):
        snippet = _snap_right_to_clause(snippet)
    return snippet.strip()


# ---------------------------------------------------------------------------
# Paper-level draft extraction (used by gene_literature.fetch_abstract /
# fetch_fulltext to give the agent verbatim-anchored EvidenceClaimDraft
# skeletons even when the call didn't go through evidence_retrieval).
#
# Motivation: the GPR75 audit (2026-05-15) showed that 6/6 unanchored rows
# came from A2 paraphrasing quotes off papers fetched via gene_literature
# rather than via evidence_retrieval. evidence_retrieval pre-builds
# (quote, source_id)-locked drafts; gene_literature did not. With the same
# pre-extraction pattern here, the agent can't paraphrase what it never
# types — substring anchoring passes by construction.
# ---------------------------------------------------------------------------


# Max drafts per paper, summed across abstract + sections. 30 is enough
# to surface the load-bearing sentences from a typical 8-section
# full-text paper (≈4/section) without blowing up the agent's tool-
# result payload. For an abstract-only fetch this is effectively a
# no-op cap (abstracts rarely have >12 sentences).
_MAX_DRAFTS_PER_PAPER = 30
# Per-section sentence cap inside the per-paper budget. Keeps long
# results / discussion sections from monopolizing the draft list and
# starving the abstract / methods quotes.
_MAX_DRAFTS_PER_SECTION = 8


def extract_paper_drafts(
    *,
    source_id: str,
    abstract: str | None,
    sections: list[PaperSection],
    max_drafts: int = _MAX_DRAFTS_PER_PAPER,
) -> list[EvidenceClaimDraft]:
    """Pre-extract verbatim-anchored EvidenceClaimDraft skeletons from a
    Europe-PMC-style paper's abstract + (optionally) full-text sections.

    Strategy: split each available body into sentences, trim any sentence
    that exceeds ``_QUOTE_MAX_CHARS`` to a clause-snapped substring, and
    emit one draft per sentence that substring-matches its source text.
    No hallmark filter — the agent fetched this paper because they
    already think it's topical, so we hand over every sentence as a
    quotable anchor and let the agent pick. Per-section and per-paper
    caps keep the payload bounded.

    The substring check (``snippet_text not in body``) guarantees that
    every emitted draft will satisfy the orchestrator's promotion-time
    substring anchor by construction — same invariant
    ``_extract_snippets`` provides for the category-bounded path.

    ``sections`` is the same ``list[PaperSection]`` carried on ``Paper``;
    we map each section's ``name`` to the ``PaperSection_`` enum used by
    EvidenceClaim via ``_SECTION_TO_CLAIM`` (unknown names → "other").
    """
    drafts: list[EvidenceClaimDraft] = []
    seq = 0
    bare = source_id.split(":", 1)[-1] if ":" in source_id else source_id

    body_iter: list[tuple[PaperSection_, str]] = []
    if abstract and abstract.strip():
        body_iter.append(("abstract", abstract))
    for sec in sections:
        body_iter.append((_SECTION_TO_CLAIM.get(sec.name, "other"), sec.text))

    for section_enum, text in body_iter:
        if not text or not text.strip():
            continue
        per_section = 0
        # Score by position: earlier sentences score higher. Uniform
        # base so the agent's tier-ranking logic stays compatible with
        # evidence_retrieval-emitted drafts (which use weight + match
        # count); paper-level drafts sit below the methodology snippets
        # by design.
        n_sentences = max(1, len(_split_sentences(text)))
        for pos, sentence in enumerate(_split_sentences(text)):
            if len(drafts) >= max_drafts or per_section >= _MAX_DRAFTS_PER_SECTION:
                break
            quote = sentence.strip()
            if len(quote) > _QUOTE_MAX_CHARS:
                # Sentence is over the cap — center the trim on the
                # first long-enough alphanumeric stretch as a stand-in
                # for "where the content is."
                m = re.search(r"\w{5,}", quote)
                if m is None:
                    continue
                quote = _trim_to_quote_cap(quote, m)
            if not quote or quote not in text:
                continue
            position_score = 1.0 + (n_sentences - pos) / n_sentences  # 1..2
            seq += 1
            per_section += 1
            drafts.append(
                EvidenceClaimDraft(
                    suggested_evidence_id=f"draft_{bare}_{section_enum}_{seq:02d}",
                    quote=quote,
                    source_id=source_id,
                    section=section_enum,
                    figure_or_table_id=None,
                    context_excerpt=None,
                    hallmark_phrase="paper_level",
                    score=position_score,
                )
            )
    return drafts


def _snippet_to_draft(snippet: CandidateSnippet, *, seq: int) -> EvidenceClaimDraft:
    """Convert a ``CandidateSnippet`` into a pre-filled EvidenceClaim skeleton.

    The agent extends the draft into a full :class:`EvidenceClaim` by
    adding the narrative + classification fields; the load-bearing
    anchor fields (``quote``, ``source_id``, ``section``,
    ``figure_or_table_id``) are copied from the snippet verbatim so the
    substring check at promotion passes by construction.
    """
    # source_id like "PMC:PMC10898066" or "PMID:38414005"; strip the
    # prefix for the suggested handle, fall back to the raw value.
    bare = (
        snippet.source_id.split(":", 1)[-1]
        if ":" in snippet.source_id
        else snippet.source_id
    )
    return EvidenceClaimDraft(
        suggested_evidence_id=f"draft_{bare}_{snippet.section}_{seq:02d}",
        quote=snippet.text,
        source_id=snippet.source_id,
        section=snippet.section,
        figure_or_table_id=snippet.figure_or_table_id,
        context_excerpt=snippet.context_excerpt,
        hallmark_phrase=snippet.hallmark_phrase,
        score=snippet.score,
    )


def _split_sentences(text: str) -> list[str]:
    return [s.strip() for s in _SENTENCE_SPLIT.split(text) if s.strip()]


def _count_hallmarks(sentence: str, patterns: tuple[re.Pattern[str], ...]) -> int:
    return sum(1 for p in patterns if p.search(sentence))


def _trim_to_quote_cap(sentence: str, match: re.Match[str]) -> str:
    """Return up to ``_QUOTE_MAX_CHARS`` characters centered on ``match``
    while staying within ``sentence``. Prefer the whole sentence when it
    fits; otherwise carve a window around the match, snapping the edges
    to the nearest clause boundary (sentence-end, semicolon, colon,
    comma) so the snippet doesn't start or end mid-clause.
    """
    sentence = sentence.strip()
    if len(sentence) <= _QUOTE_MAX_CHARS:
        return sentence

    start, end = match.span()
    span_len = end - start
    pad = max(0, (_QUOTE_MAX_CHARS - span_len) // 2)
    window_start = max(0, start - pad)
    window_end = min(len(sentence), window_start + _QUOTE_MAX_CHARS)
    window_start = max(0, window_end - _QUOTE_MAX_CHARS)

    snippet = sentence[window_start:window_end]
    if window_start > 0:
        snippet = _snap_left_to_clause(snippet)
    if window_end < len(sentence):
        snippet = _snap_right_to_clause(snippet)
    return snippet.strip()


# Per-separator snap budgets, ordered by preference. A sentence-end
# boundary is worth giving up the most chars for (the result reads as
# a complete thought); semicolons and colons are strong-enough clause
# breaks to be worth a similar budget; commas get a small budget so
# we don't drop a quarter of the snippet chasing one. Tuned so that
# with cap=600 the trim path (sentence > cap) typically loses <150
# chars when it fires; under cap=600 the trim path doesn't fire at
# all.
_SNAP_BUDGETS: tuple[tuple[str, int], ...] = (
    (". ", 150),
    ("! ", 150),
    ("? ", 150),
    ("; ", 150),
    (": ", 120),
    (", ", 60),
)


def _snap_left_to_clause(text: str) -> str:
    """Drop leading characters up to the nearest clause boundary, with
    per-separator budgets that prefer sentence-end snaps over comma
    snaps. Falls back to a word boundary when no clause boundary is in
    range.
    """
    for sep, budget in _SNAP_BUDGETS:
        idx = text.find(sep, 0, budget)
        if 0 <= idx < budget:
            return text[idx + len(sep) :]
    first_space = text.find(" ")
    if 0 < first_space < 40:
        return text[first_space + 1 :]
    return text


def _snap_right_to_clause(text: str) -> str:
    """Drop trailing characters back to the nearest clause boundary, with
    per-separator budgets. Sentence-end terminators are kept on the
    retained side; mid-clause separators (semicolon, colon, comma) are
    dropped so the snippet doesn't end with a dangling punctuation mark.
    """
    n = len(text)
    for sep, budget in _SNAP_BUDGETS:
        tail_start = max(0, n - budget)
        idx = text.rfind(sep, tail_start)
        if idx >= 0:
            if sep[0] in ".!?":
                return text[: idx + 1]
            return text[:idx]
    last_space = text.rfind(" ")
    if last_space > n - 40:
        return text[:last_space]
    return text
