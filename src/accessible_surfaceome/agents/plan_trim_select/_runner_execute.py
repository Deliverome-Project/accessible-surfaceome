"""Search-plan execution stage for plan-trim-select.

Extracted from :mod:`accessible_surfaceome.agents.plan_trim_select.runner`
and decomposed into single-request dispatch + plan loop so both functions
stay concise.
"""

from __future__ import annotations

import logging
import time
from collections import defaultdict
from datetime import UTC, datetime
from typing import Any

from accessible_surfaceome.agents._support.timing import StepTiming, TimingRecorder
from accessible_surfaceome.agents.plan_trim_select._runner_types import (
    GeneContext,
    SearchLogEntry,
    _add_to_pool,
)
from accessible_surfaceome.agents.plan_trim_select.schemas import (
    SearchPlan,
    SearchRequest,
)
from accessible_surfaceome.tools._shared.http import CachedHTTP
from accessible_surfaceome.tools._shared.models import (
    EvidenceClaimDraft,
    IdentifierBundle,
    LiteraturePack,
    Paper,
)
from accessible_surfaceome.tools._shared.retraction_watch import RetractionIndex
from accessible_surfaceome.tools.evidence_retrieval import evidence_retrieval
from accessible_surfaceome.tools.gene_literature import gene_literature

logger = logging.getLogger(__name__)


def _dispatch_search_request(
    req: SearchRequest,
    *,
    bundle: IdentifierBundle,
    http: CachedHTTP,
    retraction_index: RetractionIndex,
    pool: dict[str, EvidenceClaimDraft],
    clips_by_source: dict[str, list[EvidenceClaimDraft]],
    discovered_papers: dict[int, Paper],
) -> tuple[dict[str, Any], int, int]:
    """Execute one ``SearchRequest`` and return ``(params, n_drafts, n_papers)``."""
    acc = bundle.uniprot_acc
    n_drafts = 0
    if req.tool == "evidence_retrieval":
        params: dict[str, Any] = {"category": req.category, "uniprot_acc": acc}
        if req.category is None:
            raise ValueError("evidence_retrieval requires category")
        pack = evidence_retrieval(
            uniprot_acc=acc,
            category=req.category,
            http=http,
            retraction_index=retraction_index,
            discover_only=True,
        )
        for draft in pack.evidence_claim_drafts:
            _add_to_pool(draft, pool, clips_by_source)
            n_drafts += 1
        for paper in pack.papers:
            if paper.pmid:
                discovered_papers.setdefault(paper.pmid, paper)
        return params, n_drafts, len(pack.papers)

    if req.tool != "gene_literature":
        raise ValueError(f"unknown tool: {req.tool!r}")

    params = {"mode": req.mode}
    if req.mode == "gene2pubmed":
        res = gene_literature(
            mode="gene2pubmed",
            uniprot_acc=acc,
            hgnc_symbol=bundle.hgnc_symbol,
            ncbi_gene_id=bundle.ncbi_gene_id,
            aliases=bundle.aliases,
            http=http,
            retraction_index=retraction_index,
        )
        assert isinstance(res, LiteraturePack)
        for paper in res.papers:
            discovered_papers.setdefault(paper.pmid, paper)
        return params, 0, len(res.papers)

    if req.mode == "topic_search":
        if not req.anchors:
            raise ValueError("topic_search requires anchors")
        params["anchors"] = list(req.anchors)
        res = gene_literature(
            mode="topic_search",
            uniprot_acc=acc,
            hgnc_symbol=bundle.hgnc_symbol,
            ncbi_gene_id=bundle.ncbi_gene_id,
            aliases=bundle.aliases,
            previous_symbols=bundle.previous_symbols,
            topic_anchors=list(req.anchors),
            http=http,
            retraction_index=retraction_index,
        )
        assert isinstance(res, LiteraturePack)
        for paper in res.papers:
            discovered_papers.setdefault(paper.pmid, paper)
        return params, 0, len(res.papers)

    if req.mode == "recent_corpus":
        res = gene_literature(
            mode="recent_corpus",
            uniprot_acc=acc,
            hgnc_symbol=bundle.hgnc_symbol,
            ncbi_gene_id=bundle.ncbi_gene_id,
            aliases=bundle.aliases,
            http=http,
            retraction_index=retraction_index,
        )
        assert isinstance(res, LiteraturePack)
        for paper in res.papers:
            discovered_papers.setdefault(paper.pmid, paper)
        return params, 0, len(res.papers)

    if req.mode == "fetch_abstract":
        if not req.pmid:
            raise ValueError("fetch_abstract requires pmid")
        params["pmid"] = req.pmid
        paper = gene_literature(
            mode="fetch_abstract",
            pmid=req.pmid,
            http=http,
            retraction_index=retraction_index,
        )
        assert isinstance(paper, Paper)
        for draft in paper.evidence_claim_drafts:
            _add_to_pool(draft, pool, clips_by_source)
            n_drafts += 1
        return params, n_drafts, 1

    if req.mode == "fetch_fulltext":
        if not req.pmcid:
            raise ValueError("fetch_fulltext requires pmcid")
        params["pmcid"] = req.pmcid
        paper = gene_literature(
            mode="fetch_fulltext",
            pmcid=req.pmcid,
            http=http,
            retraction_index=retraction_index,
        )
        assert isinstance(paper, Paper)
        for draft in paper.evidence_claim_drafts:
            _add_to_pool(draft, pool, clips_by_source)
            n_drafts += 1
        return params, n_drafts, 1

    raise ValueError(f"unknown gene_literature mode: {req.mode!r}")


def _execute_plan(
    plan: SearchPlan,
    *,
    context: GeneContext,
    http: CachedHTTP,
    retraction_index: RetractionIndex,
    timing: TimingRecorder | None = None,
    timing_phase: str = "plan_trim_select",
) -> tuple[
    dict[str, EvidenceClaimDraft],
    list[SearchLogEntry],
    dict[str, list[EvidenceClaimDraft]],
    dict[int, Paper],
]:
    """Dispatch each search; collect drafts into a global pool keyed by ``clip_id``."""
    pool: dict[str, EvidenceClaimDraft] = {}
    clips_by_source: dict[str, list[EvidenceClaimDraft]] = defaultdict(list)
    discovered_papers: dict[int, Paper] = {}
    search_log: list[SearchLogEntry] = []

    for req in plan.searches:
        t0 = time.time()
        started_at = datetime.now(UTC)
        n_drafts = 0
        n_papers = 0
        err: str | None = None
        params: dict[str, Any] = {}
        step_name = (
            f"search:{req.tool}"
            if req.tool == "evidence_retrieval"
            else f"search:{req.tool}:{getattr(req, 'mode', '?')}"
        )
        try:
            params, n_drafts, n_papers = _dispatch_search_request(
                req,
                bundle=context.bundle,
                http=http,
                retraction_index=retraction_index,
                pool=pool,
                clips_by_source=clips_by_source,
                discovered_papers=discovered_papers,
            )
        except Exception as exc:  # noqa: BLE001 — search-level robustness
            err = f"{type(exc).__name__}: {exc}"
            logger.warning("search failed: %s %s → %s", req.tool, params, err)
        elapsed = time.time() - t0
        search_log.append(
            SearchLogEntry(
                tool=req.tool,
                params=params,
                intent=req.intent,
                n_drafts=n_drafts,
                n_papers=n_papers,
                elapsed_s=round(elapsed, 2),
                error=err,
            )
        )
        if timing is not None:
            timing.add(
                StepTiming(
                    step_name=step_name,
                    phase=timing_phase,
                    started_at=started_at.isoformat().replace("+00:00", "Z"),
                    elapsed_s=round(elapsed, 3),
                    n_items=n_drafts if n_drafts else n_papers,
                )
            )

    return pool, search_log, dict(clips_by_source), discovered_papers
