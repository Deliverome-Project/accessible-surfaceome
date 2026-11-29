"""``evidence_retrieval`` — per-category, retrieval-grounded surface evidence.

The deep-dive agent's job is to anchor every load-bearing surface call to a
verbatim quote from a paper or database it actually fetched. ``gene_literature``
gives the agent bibliographic access; this tool drives the agent to specific
*assay-category* evidence with pre-extracted candidate quotes.

One call → one (uniprot_acc, category) pair → a small set of papers + the
≤600-char sentences from those papers where the category's hallmark phrases
appear (cap is ``_QUOTE_MAX_CHARS``; bumped from 200 → 600 after the EGFR
audit showed mid-clause truncation on long methodology sentences). The
agent then picks one of the candidate snippets verbatim, pastes it into
``EvidenceClaim.quote``, and the orchestrator's substring check passes by
construction (the snippet was extracted from the cached source body the
substring check normalizes against).

Categories
----------

``ihc``, ``if``, ``flow_cytometry``, ``surface_biotinylation``,
``mass_spec_surfaceome``, ``western_blot_paired``, ``structure_with_ecd``,
``other``.

* ``ihc`` covers all immunohistochemistry, including HPA antibody panels
  and stand-alone IHC literature. HPA's per-tissue reliability call is
  already exposed deterministically via the ``db_panel`` HPA SourceVote;
  ``ihc`` retrieves the broader literature that cites or extends HPA.
* ``if`` covers immunofluorescence in two shapes: non-permeabilized IF
  (only surface epitopes visible) AND permeabilized confocal IF with
  explicit PM-marker colocalization (Na+/K+-ATPase, E-cadherin,
  β1-integrin, pan-cadherin, ZO-1, GM1) — the colocalization is what
  distinguishes "surface" from "generic membranous".
* ``other`` is a catch-all for surface evidence that doesn't fit the
  methodology-specific buckets — pharmacology / radioligand binding /
  BRET for receptor classes, shedding / soluble-form detection,
  proximity labeling (APEX2 / TurboID / BioID), live-cell tomography,
  functional surface assays. Used heavily for tm=7 GPCRs (where the
  bulk of the literature is pharmacology) and shedding-prone
  type-I membrane proteins.

Why a separate tool from ``gene_literature``: the contract is different
(retrieval + extraction, not just bibliography). Keeping the per-category
hallmark-phrase + section-weighting logic out of ``gene_literature`` keeps
that module's four-mode cascade narrow and lets the evidence-retrieval
heuristics evolve independently.
"""

from __future__ import annotations

import logging
from typing import get_args

from . import _evidence_retrieval_discovery as _discovery
from ._evidence_retrieval_catalog import (
    _CATEGORY_SPECS as _CATEGORY_SPECS,
    _DEFAULT_ANTIBODY_WEIGHTS as _DEFAULT_ANTIBODY_WEIGHTS,
    _DEFAULT_BIOTIN_WEIGHTS as _DEFAULT_BIOTIN_WEIGHTS,
    _DEFAULT_MS_WEIGHTS as _DEFAULT_MS_WEIGHTS,
    _DEFAULT_STRUCT_WEIGHTS as _DEFAULT_STRUCT_WEIGHTS,
    _EPMC_FIRST_CATEGORIES as _EPMC_FIRST_CATEGORIES,
    _SECTION_TO_CLAIM as _SECTION_TO_CLAIM,
    _CategorySpec as _CategorySpec,
)
from ._evidence_retrieval_discovery import (
    _pmc_oa_candidate_pool as _pmc_oa_candidate_pool,
    _union_by_pmid as _union_by_pmid,
)
from ._evidence_retrieval_snippets import (
    TARGET_MENTION_HALLMARK as TARGET_MENTION_HALLMARK,
    _CONTEXT_EXCERPT_MAX_CHARS as _CONTEXT_EXCERPT_MAX_CHARS,
    _MAX_DRAFTS_PER_PAPER as _MAX_DRAFTS_PER_PAPER,
    _MAX_DRAFTS_PER_SECTION as _MAX_DRAFTS_PER_SECTION,
    _MAX_TARGET_MENTIONS_PER_PAPER as _MAX_TARGET_MENTIONS_PER_PAPER,
    _QUOTE_MAX_CHARS as _QUOTE_MAX_CHARS,
    _SENTENCE_SPLIT as _SENTENCE_SPLIT,
    _SNAP_BUDGETS as _SNAP_BUDGETS,
    _TARGET_MENTION_BOOST as _TARGET_MENTION_BOOST,
    _adjacent_context as _adjacent_context,
    _count_hallmarks as _count_hallmarks,
    _extract_snippets as _extract_snippets,
    _extract_target_mentions as _extract_target_mentions,
    _snap_left_to_clause as _snap_left_to_clause,
    _snap_right_to_clause as _snap_right_to_clause,
    _snippet_to_draft as _snippet_to_draft,
    _split_sentences as _split_sentences,
    _trim_to_quote_cap as _trim_to_quote_cap,
    _trim_to_target as _trim_to_target,
    extract_paper_drafts as extract_paper_drafts,
)
from ._shared.europepmc import (
    SectionName as SectionName,
    europepmc_bulk_by_pmid as europepmc_bulk_by_pmid,
    europepmc_search as europepmc_search,
    fetch_fulltext as fetch_fulltext,
    ncbi_pubmed_search as ncbi_pubmed_search,
    papers_from_europepmc_records as papers_from_europepmc_records,
)
from ._shared.gene_gazetteer import (
    build_target_names as build_target_names,
    extract_symbol_tokens as extract_symbol_tokens,
    load_gazetteer as load_gazetteer,
    sentence_subject as sentence_subject,
)
from ._shared.http import CachedHTTP, open_default_client
from ._shared.models import (
    CandidateSnippet,
    EvidenceCategory,
    EvidenceClaimDraft as EvidenceClaimDraft,
    EvidenceRetrievalPack,
    IdentifierBundle,
    Paper,
    PaperSection as PaperSection,
    PaperSection_ as PaperSection_,
)
from ._shared.pubtator import (
    build_gene_entity_query as build_gene_entity_query,
    pubtator_search as pubtator_search,
)
from ._shared.retraction_watch import (
    RetractionIndex,
    empty as _empty_retraction_index,
)
from .gene_lookup import resolve as _resolve

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Public dispatch
# ---------------------------------------------------------------------------


def evidence_retrieval(
    *,
    uniprot_acc: str,
    category: EvidenceCategory,
    max_papers: int = 5,
    max_snippets_per_paper: int = 3,
    http: CachedHTTP | None = None,
    retraction_index: RetractionIndex | None = None,
    discover_only: bool = False,
) -> EvidenceRetrievalPack:
    """Run a category-tuned retrieval pass for one gene.

    Resolves the symbol from ``uniprot_acc``, queries Europe PMC with a
    category-specific term set, fetches up to ``max_papers`` PMC-OA full
    texts, and extracts up to ``max_snippets_per_paper`` candidate
    quotes per paper. Returns an :class:`EvidenceRetrievalPack` carrying
    the papers, the snippets, and (when empty) an ``empty_reason`` the
    agent can pass through to ``confidence_reasoning``.

    HPA per-tissue evidence is no longer a retrieval category — the HPA
    surface vote + main_location ride on the deterministic ``db_panel``
    input instead, and broader IHC literature (including papers that
    cite or extend HPA) is covered by ``category="ihc"``.

    ``discover_only=True`` runs only the discovery half (PubTator +
    EuropePMC category search) and skips the body-fetch + hallmark-
    filtered snippet extraction. Returns papers populated, snippets
    empty. Use this when the body-fetch decision is being deferred to
    a downstream agent (e.g. abstract-triage).
    """
    if category not in get_args(EvidenceCategory):
        raise ValueError(
            f"unknown evidence_retrieval category: {category!r}; "
            f"expected one of {get_args(EvidenceCategory)!r}"
        )

    own_client = http is None
    client = http or open_default_client()
    index = (
        retraction_index if retraction_index is not None else _empty_retraction_index()
    )
    try:
        return _pmc_retrieval(
            uniprot_acc=uniprot_acc,
            category=category,
            max_papers=max_papers,
            max_snippets_per_paper=max_snippets_per_paper,
            http=client,
            retraction_index=index,
            discover_only=discover_only,
        )
    finally:
        if own_client:
            client.close()


# ---------------------------------------------------------------------------
# PMC retrieval path
# ---------------------------------------------------------------------------


# The gene-proximity filter can empty a top-ranked paper's snippets, so
# instead of stopping at a fixed ``max_papers`` slice we keep pulling
# deeper into the candidate pool until that many papers have actually
# *yielded* snippets. The fetch cap bounds the cost of that backfill:
# ``max(max_papers * _BACKFILL_FETCH_MULTIPLIER, _BACKFILL_MIN_FETCHES)``
# full-text fetches are attempted before we give up and report an honest
# empty result. The floor keeps small ``max_papers`` calls (e.g. a
# focused ``max_papers=1`` query) from having essentially no backfill
# room — the realistic "good paper ranked below the filtered top"
# scenario needs to look ~8 deep regardless of the target count.
_BACKFILL_FETCH_MULTIPLIER = 3
_BACKFILL_MIN_FETCHES = 8


def _backfill_candidate_snippets(
    *,
    candidate_pool: list[Paper],
    spec: _CategorySpec,
    max_papers: int,
    max_snippets_per_paper: int,
    target_names: frozenset[str],
    gazetteer: frozenset[str],
    http: CachedHTTP,
    retraction_index: RetractionIndex,
) -> tuple[list[Paper], list[CandidateSnippet], int]:
    """Fetch PMC-OA full texts and extract snippets until ``max_papers`` yield.

    Stops once ``max_papers`` papers have contributed snippets, the candidate
    pool is exhausted, or the fetch cap is hit. Papers fetched but filtered
    empty are omitted from the returned list so they don't add dead weight.
    """
    fetch_cap = max(max_papers * _BACKFILL_FETCH_MULTIPLIER, _BACKFILL_MIN_FETCHES)
    snippet_papers: list[Paper] = []
    all_snippets: list[CandidateSnippet] = []
    n_fetch_attempts = 0
    for paper in candidate_pool:
        if len(snippet_papers) >= max_papers or n_fetch_attempts >= fetch_cap:
            break
        n_fetch_attempts += 1
        try:
            full = fetch_fulltext(
                http=http, pmcid=paper.pmc_id or "", retraction_index=retraction_index
            )
        except (LookupError, ValueError) as exc:
            logger.warning("fetch_fulltext failed for %s: %s", paper.pmc_id, exc)
            continue
        per_paper = _extract_snippets(
            paper=full,
            spec=spec,
            max_snippets=max_snippets_per_paper,
            target_names=target_names,
            gazetteer=gazetteer,
        )
        # For high-throughput categories, additionally pull verbatim
        # target-naming sentences from the paper body. These give the
        # agent a ready-to-quote paper-level attribution that pairs
        # with the methodology snippet for a complete "Paper performed
        # X AND identified target" citation. Dedup against hallmark
        # snippets so a target-naming sentence that ALSO matched a
        # hallmark pattern (e.g. "CD81 was detected by Western blot")
        # is only emitted once.
        already_emitted = {s.text for s in per_paper}
        target_mentions = [
            tm
            for tm in _extract_target_mentions(
                full,
                spec=spec,
                target_names=target_names,
            )
            if tm.text not in already_emitted
        ]
        if per_paper or target_mentions:
            # Pin the target-mention excerpts on the paper itself so the
            # agent can find them via the Paper record even if the
            # snippet ranking pushes some out of the top-N.
            full_with_mentions = (
                full.model_copy(
                    update={
                        "target_mention_excerpts": [s.text for s in target_mentions]
                    }
                )
                if target_mentions
                else full
            )
            snippet_papers.append(full_with_mentions)
            all_snippets.extend(per_paper)
            all_snippets.extend(target_mentions)
    return snippet_papers, all_snippets, n_fetch_attempts


def _pmc_retrieval(
    *,
    uniprot_acc: str,
    category: EvidenceCategory,
    max_papers: int,
    max_snippets_per_paper: int,
    http: CachedHTTP,
    retraction_index: RetractionIndex,
    discover_only: bool = False,
) -> EvidenceRetrievalPack:
    bundle = _resolve(uniprot_acc, http=http)
    spec = _CATEGORY_SPECS[category]

    # Subject-grounding dictionaries for the snippet filter: the target's
    # own safe name set (from the resolved bundle) and the HGNC gazetteer
    # of every other gene symbol. ``load_gazetteer`` is cached and
    # degrades to an empty set when the LFS-tracked TSV isn't hydrated.
    target_names = build_target_names(
        bundle.hgnc_symbol, bundle.aliases, bundle.previous_symbols
    )
    gazetteer = load_gazetteer()

    papers = _discover_category_papers(
        bundle=bundle,
        category=category,
        spec=spec,
        max_papers=max_papers,
        http=http,
        retraction_index=retraction_index,
    )

    # Full PMC-OA, non-retracted candidate pool. Source ordering is set by
    # _discover_category_papers: PubTator-first for noisy/entity-sensitive
    # categories, Europe-PMC-first for high-specificity categories where
    # PubTator is now a fallback.
    candidate_pool = _pmc_oa_candidate_pool(papers)

    if not candidate_pool:
        return EvidenceRetrievalPack(
            uniprot_acc=uniprot_acc,
            category=category,
            n_papers_searched=len(papers),
            n_papers_with_snippets=0,
            papers=papers[:max_papers],
            snippets=[],
            empty_reason=(
                "no PMC-OA full-text hits for this category — try "
                "gene_literature topic_search for abstract-only signal"
            ),
        )

    if discover_only:
        # Body-fetch + hallmark-filtered extraction is deferred to the
        # downstream triage path. Return the discovered candidate pool
        # so the orchestrator can merge it into the unified inventory.
        return EvidenceRetrievalPack(
            uniprot_acc=uniprot_acc,
            category=category,
            n_papers_searched=len(papers),
            n_papers_with_snippets=0,
            papers=candidate_pool,
            snippets=[],
            empty_reason=None,
        )

    snippet_papers, all_snippets, n_fetch_attempts = _backfill_candidate_snippets(
        candidate_pool=candidate_pool,
        spec=spec,
        max_papers=max_papers,
        max_snippets_per_paper=max_snippets_per_paper,
        target_names=target_names,
        gazetteer=gazetteer,
        http=http,
        retraction_index=retraction_index,
    )

    # Sort across papers by score (descending) so the agent sees the
    # strongest matches first.
    all_snippets.sort(key=lambda s: s.score, reverse=True)

    # Convert every snippet into a pre-built EvidenceClaimDraft so the
    # agent doesn't have to re-type (quote, source_id, section) into a
    # new claim — the (quote, source_id) pair the orchestrator
    # substring-checks at promotion is locked together by construction.
    claim_drafts = [
        _snippet_to_draft(snippet, seq=i + 1) for i, snippet in enumerate(all_snippets)
    ]

    empty_reason: str | None = None
    if not all_snippets:
        empty_reason = (
            f"fetched {n_fetch_attempts} of {len(candidate_pool)} PMC-OA candidate "
            "papers; none yielded an on-subject hallmark match — the literature "
            "may lack this category, or the full text uses non-standard phrasing"
        )

    return EvidenceRetrievalPack(
        uniprot_acc=uniprot_acc,
        category=category,
        n_papers_searched=len(papers),
        n_papers_with_snippets=len(snippet_papers),
        papers=snippet_papers,
        snippets=all_snippets,
        evidence_claim_drafts=claim_drafts,
        empty_reason=empty_reason,
    )


# ---------------------------------------------------------------------------
# Discovery wrappers (bind module-level callables for monkeypatchability)
# ---------------------------------------------------------------------------


def _discover_category_papers(
    *,
    bundle: IdentifierBundle,
    category: EvidenceCategory,
    spec: _CategorySpec,
    max_papers: int,
    http: CachedHTTP,
    retraction_index: RetractionIndex,
) -> list[Paper]:
    return _discovery.discover_category_papers(
        bundle=bundle,
        category=category,
        spec=spec,
        max_papers=max_papers,
        http=http,
        retraction_index=retraction_index,
        europepmc_discovery_fn=_europepmc_discovery,
        pubtator_discovery_fn=_pubtator_discovery,
    )


def _europepmc_discovery(
    *,
    bundle: IdentifierBundle,
    spec: _CategorySpec,
    max_papers: int,
    http: CachedHTTP,
    retraction_index: RetractionIndex,
) -> list[Paper]:
    return _discovery.europepmc_discovery(
        bundle=bundle,
        spec=spec,
        max_papers=max_papers,
        http=http,
        retraction_index=retraction_index,
        europepmc_search_fn=europepmc_search,
        ncbi_pubmed_search_fn=ncbi_pubmed_search,
    )


def _pubtator_discovery(
    *,
    bundle: IdentifierBundle,
    spec: _CategorySpec,
    max_papers: int,
    http: CachedHTTP,
    retraction_index: RetractionIndex,
) -> list[Paper]:
    return _discovery.pubtator_discovery(
        bundle=bundle,
        spec=spec,
        max_papers=max_papers,
        http=http,
        retraction_index=retraction_index,
        pubtator_search_fn=pubtator_search,
        europepmc_bulk_by_pmid_fn=europepmc_bulk_by_pmid,
    )


__all__ = [
    "evidence_retrieval",
]
