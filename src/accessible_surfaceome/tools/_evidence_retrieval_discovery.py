"""Category paper discovery helpers for ``evidence_retrieval``.

Implements Europe PMC keyword discovery, PubTator3 entity-anchored discovery,
source-policy dispatch, PMC-OA filtering, and PMID deduplication. Callers in
:mod:`accessible_surfaceome.tools.evidence_retrieval` inject their module-level
callables so monkeypatching attributes on ``evidence_retrieval`` intercepts
every downstream call.
"""

from __future__ import annotations

import logging
from collections.abc import Callable
from typing import Any

from ._evidence_retrieval_catalog import _EPMC_FIRST_CATEGORIES, _CategorySpec
from ._shared.europepmc import (
    europepmc_bulk_by_pmid,
    europepmc_search,
    ncbi_pubmed_search,
    papers_from_europepmc_records,
)
from ._shared.http import CachedHTTP
from ._shared.models import EvidenceCategory, IdentifierBundle, Paper
from ._shared.pubtator import build_gene_entity_query, pubtator_search
from ._shared.retraction_watch import RetractionIndex

logger = logging.getLogger(__name__)


def _pmc_oa_candidate_pool(papers: list[Paper]) -> list[Paper]:
    """Papers eligible for downstream full-text/snippet extraction."""
    return [p for p in papers if p.is_pmc_oa and p.pmc_id and not p.is_retracted]


def _union_by_pmid(*paper_lists: list[Paper]) -> list[Paper]:
    """Concatenate paper lists, keeping first occurrence per PMID.

    Order is preserved: papers from earlier lists win, so callers pass
    the higher-precision source (PubTator) first.
    """
    seen: set[int] = set()
    out: list[Paper] = []
    for papers in paper_lists:
        for paper in papers:
            if paper.pmid in seen:
                continue
            seen.add(paper.pmid)
            out.append(paper)
    return out


def europepmc_discovery(
    *,
    bundle: IdentifierBundle,
    spec: _CategorySpec,
    max_papers: int,
    http: CachedHTTP,
    retraction_index: RetractionIndex,
    europepmc_search_fn: Callable[..., dict[str, Any]] = europepmc_search,
    ncbi_pubmed_search_fn: Callable[..., list[Paper]] = ncbi_pubmed_search,
) -> list[Paper]:
    """Keyword discovery: gene-name disjunction AND category clauses.

    High recall, no subject grounding — a paper matches if the gene's
    name (or an alias) appears anywhere the index covers. PubTator's
    entity-anchored results are preferred over these; this backfills
    recall for papers PubTator's NER missed.
    """
    name_terms = [bundle.hgnc_symbol, *bundle.aliases]
    name_disjunction = " OR ".join(f'"{n}"' for n in name_terms if n)
    # SRC:(MED OR PPR) widens to PubMed-indexed journals + Europe PMC-
    # partnered preprint servers (bioRxiv, medRxiv, ChemRxiv, ResearchSquare,
    # Preprints.org, SSRN-Health, arXiv-q-bio). PPR records do not carry
    # numeric PMIDs, so the converter skips them for now rather than
    # aborting the whole Europe PMC page and forcing NCBI fallback.
    query = (
        f"({name_disjunction}) AND "
        + " AND ".join(spec.query_clauses)
        + " AND SRC:(MED OR PPR)"
    )
    try:
        payload = europepmc_search_fn(http=http, query=query, page_size=max_papers * 3)
        hits = (payload.get("resultList") or {}).get("result") or []
        return papers_from_europepmc_records(
            hits,
            retraction_index=retraction_index,
            context=f"evidence_retrieval:{bundle.hgnc_symbol}",
        )
    except Exception as exc:  # noqa: BLE001
        logger.warning(
            "Europe PMC category discovery failed for %s; falling back to NCBI PubMed: %s",
            bundle.hgnc_symbol,
            exc,
        )
        return ncbi_pubmed_search_fn(
            http=http,
            query=query,
            page_size=max_papers * 3,
            retraction_index=retraction_index,
        )


def pubtator_discovery(
    *,
    bundle: IdentifierBundle,
    spec: _CategorySpec,
    max_papers: int,
    http: CachedHTTP,
    retraction_index: RetractionIndex,
    pubtator_search_fn: Callable[..., Any] = pubtator_search,
    europepmc_bulk_by_pmid_fn: Callable[..., list[Paper]] = europepmc_bulk_by_pmid,
) -> list[Paper]:
    """Entity-anchored discovery: ``@GENE_<symbol> <category terms>``.

    A PubTator hit means its NER tagged this gene as a subject entity in
    the paper — not just that the name appears — which is the fix for
    the "method paper mentions the gene in passing" failure mode.

    PubTator returns PMIDs + metadata but no open-access status or full
    text, so the PMIDs are resolved against Europe PMC (one bulk call)
    to get the ``Paper`` shape the rest of the pipeline expects.

    Degrades gracefully: any failure on either hop logs a warning and
    returns an empty list, leaving Europe PMC keyword discovery as the
    sole source for that call.
    """
    if not spec.pubtator_terms:
        return []
    query = build_gene_entity_query(bundle.hgnc_symbol, spec.pubtator_terms)
    try:
        result = pubtator_search_fn(http=http, query=query)
    except Exception as exc:  # noqa: BLE001 - degrade to Europe-PMC-only discovery
        logger.warning("PubTator search failed for %r: %s", query, exc)
        return []
    # PubTator pre-sorts by relevance score; take a generous slice so the
    # downstream PMC-OA filter still has candidates to work with.
    pmids = [hit.pmid for hit in result.hits[: max_papers * 2]]
    if not pmids:
        return []
    try:
        return europepmc_bulk_by_pmid_fn(
            http=http, pmids=pmids, retraction_index=retraction_index
        )
    except Exception as exc:  # noqa: BLE001 - degrade to Europe-PMC-only discovery
        logger.warning(
            "Europe PMC bulk resolve of %d PubTator PMIDs failed: %s",
            len(pmids),
            exc,
        )
        return []


def discover_category_papers(
    *,
    bundle: IdentifierBundle,
    category: EvidenceCategory,
    spec: _CategorySpec,
    max_papers: int,
    http: CachedHTTP,
    retraction_index: RetractionIndex,
    europepmc_discovery_fn: Callable[..., list[Paper]] = europepmc_discovery,
    pubtator_discovery_fn: Callable[..., list[Paper]] = pubtator_discovery,
) -> list[Paper]:
    """Run category discovery with the appropriate source policy.

    PubTator remains first-line for broad/noisy categories where entity
    grounding and PubTator's relevance score are doing real precision work.
    For high-specificity categories, Europe PMC runs first; PubTator is called
    only when Europe PMC fails to produce enough PMC-OA candidates for the
    requested paper budget.
    """
    if category in _EPMC_FIRST_CATEGORIES:
        epmc_papers = europepmc_discovery_fn(
            bundle=bundle,
            spec=spec,
            max_papers=max_papers,
            http=http,
            retraction_index=retraction_index,
        )
        if len(_pmc_oa_candidate_pool(epmc_papers)) >= max_papers:
            return epmc_papers
        pubtator_papers = pubtator_discovery_fn(
            bundle=bundle,
            spec=spec,
            max_papers=max_papers,
            http=http,
            retraction_index=retraction_index,
        )
        return _union_by_pmid(epmc_papers, pubtator_papers)

    # Noisy/entity-grounding-sensitive categories keep PubTator first:
    # a hit means PubTator tagged the gene as an entity, not just that an
    # alias string appeared near broad terms like "surface" or "soluble".
    pubtator_papers = pubtator_discovery_fn(
        bundle=bundle,
        spec=spec,
        max_papers=max_papers,
        http=http,
        retraction_index=retraction_index,
    )
    epmc_papers = europepmc_discovery_fn(
        bundle=bundle,
        spec=spec,
        max_papers=max_papers,
        http=http,
        retraction_index=retraction_index,
    )
    return _union_by_pmid(pubtator_papers, epmc_papers)
