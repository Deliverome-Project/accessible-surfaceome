"""Dataclasses, paper-keying, and abstract-clipping helpers for abstract triage.

Extracted from :mod:`accessible_surfaceome.agents.plan_trim_select.abstract_triage`.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from accessible_surfaceome.agents._support.pricing import UsageRecord
from accessible_surfaceome.agents.plan_trim_select.schemas import (
    AbstractTriageResponse,
)
from accessible_surfaceome.tools._shared.models import (
    EvidenceClaimDraft,
    IdentifierBundle,
    Paper,
)
from accessible_surfaceome.tools.evidence_retrieval import _split_sentences

_ABSTRACT_QUOTE_CAP = 600  # matches EvidenceClaimDraft.quote max_length
_ABSTRACT_PERSIST_CAP = 1500  # bound intermediates blob size


@dataclass
class TriageOutcome:
    paper_id: str
    response: AbstractTriageResponse | None
    usage: UsageRecord | None
    elapsed_s: float
    error: str | None = None


@dataclass
class TriageAction:
    """Result of applying one triage decision to the pool.

    Carries audit detail for the case where ``worth_fetching`` couldn't
    actually retrieve a body and fell back to ``keep_abstract``.
    """

    paper_id: str
    decision: str  # discard | keep_abstract | worth_fetching | error
    drafts_added: int = 0
    fetched_body: bool = False
    fetch_source: str | None = None
    fetch_license: str | None = None
    fetch_error: str | None = None
    fell_back_to_abstract: bool = False
    elapsed_s: float = 0.0
    paper_title: str | None = None
    paper_year: int | None = None
    paper_journal: str | None = None
    paper_abstract: str | None = None  # truncated to first 1500 chars to bound size
    paper_publication_type: str | None = None
    paper_is_review: bool = False


@dataclass
class _BodyFetch:
    """A successfully fetched body: its drafts + which path produced it."""

    drafts: list[EvidenceClaimDraft]
    source: str
    oa_license: str | None = None


def _format_synonyms(bundle: IdentifierBundle | None) -> str:
    """Build the human-readable synonyms string for the prompt."""
    if bundle is None:
        return "(no known synonyms)"
    parts: list[str] = []
    seen: set[str] = {bundle.hgnc_symbol.upper()}
    if bundle.approved_name:
        parts.append(bundle.approved_name)
        seen.add(bundle.approved_name.upper())
    for s in (*bundle.aliases, *bundle.previous_symbols):
        if not s:
            continue
        key = s.upper()
        if key in seen:
            continue
        seen.add(key)
        parts.append(s)
    if not parts:
        return "(no known synonyms)"
    return ", ".join(parts)


def paper_source_id(paper: Paper) -> str:
    """Canonical pool/source key for a paper: ``PMC:<id>`` > ``PMID:<id>`` > ``DOI:<doi>``."""
    if paper.pmc_id:
        return f"PMC:{paper.pmc_id}"
    if paper.pmid:
        return f"PMID:{paper.pmid}"
    if paper.doi:
        return f"DOI:{paper.doi}"
    return "UNKNOWN"


_paper_source_id = paper_source_id


def _chunk_abstract(text: str, cap: int) -> list[str]:
    """Greedy sentence-pack ``text`` into chunks of at most ``cap`` chars."""
    sentences = _split_sentences(text.strip())
    chunks: list[str] = []
    current = ""
    for sentence in sentences:
        sentence = sentence.strip()
        if not sentence:
            continue
        if len(sentence) > cap:
            if current:
                chunks.append(current)
                current = ""
            start = 0
            while start < len(sentence):
                window = sentence[start : start + cap]
                if start + cap < len(sentence):
                    cut = window.rfind(" ")
                    if cut > cap * 2 // 3:
                        window = window[:cut]
                chunks.append(window.strip())
                start += len(window)
            continue
        candidate = f"{current} {sentence}".strip() if current else sentence
        if len(candidate) > cap:
            if current:
                chunks.append(current)
            current = sentence
        else:
            current = candidate
    if current:
        chunks.append(current)
    return chunks


def _abstract_clips(paper: Paper) -> list[EvidenceClaimDraft]:
    """Build preview clip(s) from a paper's abstract for keep_abstract."""
    if not paper.abstract or not paper.abstract.strip():
        return []
    source_id = _paper_source_id(paper)
    if source_id == "UNKNOWN":
        return []
    bare = source_id.split(":", 1)[-1]
    chunks = _chunk_abstract(paper.abstract, _ABSTRACT_QUOTE_CAP)
    drafts: list[EvidenceClaimDraft] = []
    n = len(chunks)
    for i, chunk in enumerate(chunks):
        if not chunk:
            continue
        score = 1.0 + (n - i) / n if n else 1.0
        drafts.append(
            EvidenceClaimDraft(
                suggested_evidence_id=f"draft_{bare}_abstract_{i + 1:02d}",
                quote=chunk,
                source_id=source_id,
                section="abstract",
                figure_or_table_id=None,
                context_excerpt=None,
                hallmark_phrase="abstract_preview",
                score=score,
            )
        )
    return drafts


def _meta_kwargs(paper: Paper | None) -> dict[str, Any]:
    """Capture paper metadata into kwargs accepted by ``TriageAction``."""
    if paper is None:
        return {}
    abstract = (paper.abstract or "").strip()
    if len(abstract) > _ABSTRACT_PERSIST_CAP:
        abstract = abstract[:_ABSTRACT_PERSIST_CAP]
    return {
        "paper_title": paper.title or None,
        "paper_year": paper.year,
        "paper_journal": paper.journal,
        "paper_abstract": abstract or None,
        "paper_publication_type": paper.publication_type or None,
        "paper_is_review": bool(paper.is_review),
    }
