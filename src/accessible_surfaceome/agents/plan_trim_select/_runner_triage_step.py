"""Step-2b triage & pool-merge helpers for ``run_plan_trim_select``.

Extracted from :mod:`accessible_surfaceome.agents.plan_trim_select.runner`
so ``run_plan_trim_select`` stays concise and readable.
"""

from __future__ import annotations

import logging
from collections.abc import Callable
from pathlib import Path
from typing import Any

from anthropic import Anthropic

from accessible_surfaceome.agents._support.pricing import UsageRecord
from accessible_surfaceome.agents._support.timing import TimingRecorder
from accessible_surfaceome.agents.plan_trim_select._runner_trim_select import (
    _format_menu_for_selector,
)
from accessible_surfaceome.agents.plan_trim_select._runner_types import (
    GeneContext,
    IterationLogEntry,
    PlanTrimSelectResult,
    SearchLogEntry,
    _add_to_pool,
)
from accessible_surfaceome.agents.plan_trim_select.abstract_triage import (
    apply_triage_outcomes,
    paper_source_id,
    triage_abstracts,
)
from accessible_surfaceome.agents.plan_trim_select.schemas import (
    SearchPlan,
    SelectionResponse,
)
from accessible_surfaceome.tools._shared.http import CachedHTTP
from accessible_surfaceome.tools._shared.models import EvidenceClaimDraft, Paper
from accessible_surfaceome.tools._shared.retraction_watch import RetractionIndex

logger = logging.getLogger(__name__)


def _merge_iter_pool(
    iter_pool: dict[str, EvidenceClaimDraft],
    pool: dict[str, EvidenceClaimDraft],
    clips_by_source: dict[str, list[EvidenceClaimDraft]],
) -> int:
    """Merge new drafts from one iteration into the cumulative pool."""
    n_new_drafts = 0
    for draft in iter_pool.values():
        if draft.suggested_evidence_id in pool:
            continue
        pool[draft.suggested_evidence_id] = draft
        clips_by_source[draft.source_id].append(draft)
        n_new_drafts += 1
    return n_new_drafts


def _run_triage_step(
    *,
    iteration: int,
    gene: str,
    context: GeneContext,
    client: Anthropic,
    http: CachedHTTP,
    retraction: RetractionIndex,
    cumulative_discovered: dict[int, Paper],
    pool: dict[str, EvidenceClaimDraft],
    clips_by_source: dict[str, list[EvidenceClaimDraft]],
    triaged_ids: set[str],
    triage_usage: list[UsageRecord],
    pretrim_audits: list[Any],
    result: PlanTrimSelectResult,
    enable_pretrim_filter: bool,
    triage_cache: dict[str, Any] | None,
) -> None:
    """Route newly-discovered papers through pretrim filter, Haiku triage, and body fetch."""
    new_papers: list[Paper] = []
    papers_by_id: dict[str, Paper] = {}
    for paper in cumulative_discovered.values():
        sid = paper_source_id(paper)
        if sid in triaged_ids:
            continue
        if sid in clips_by_source:
            triaged_ids.add(sid)
            continue
        if not (paper.abstract or "").strip():
            triaged_ids.add(sid)
            continue
        new_papers.append(paper)
        papers_by_id[sid] = paper

    if not new_papers:
        return

    from accessible_surfaceome.agents.plan_trim_select.pretrim_filter import (
        pretrim_filter,
    )

    filtered_papers, pretrim_audit = pretrim_filter(
        new_papers, enable=enable_pretrim_filter
    )
    if (
        enable_pretrim_filter
        and pretrim_audit.activated
        and len(filtered_papers) < len(new_papers)
    ):
        dropped_pmids = {d.paper_pmid for d in pretrim_audit.decisions if not d.kept}
        for paper in new_papers:
            if paper.pmid in dropped_pmids:
                triaged_ids.add(paper_source_id(paper))
        new_papers = filtered_papers
    pretrim_audits.append(pretrim_audit)

    cached_outcomes: list[Any] = []
    papers_needing_triage: list[Paper] = []
    if triage_cache is not None:
        for paper in new_papers:
            sid = paper_source_id(paper)
            if sid in triage_cache:
                cached_outcomes.append(triage_cache[sid])
            else:
                papers_needing_triage.append(paper)
    else:
        papers_needing_triage = list(new_papers)

    logger.info(
        "iteration %d: triaging %d newly-discovered papers"
        " (pretrim_filter: activated=%s, dropped=%d, "
        "triage_cache_hits=%d, fresh=%d)",
        iteration,
        len(new_papers),
        pretrim_audit.activated,
        pretrim_audit.n_input - pretrim_audit.n_kept,
        len(cached_outcomes),
        len(papers_needing_triage),
    )
    fresh_outcomes = (
        triage_abstracts(
            client,
            papers=papers_needing_triage,
            gene=gene,
            bundle=context.bundle,
        )
        if papers_needing_triage
        else []
    )
    if triage_cache is not None:
        for o in fresh_outcomes:
            triage_cache[o.paper_id] = o
    triage_outcomes = cached_outcomes + fresh_outcomes
    for o in triage_outcomes:
        if o.usage is not None:
            triage_usage.append(o.usage)
        triaged_ids.add(o.paper_id)
    actions = apply_triage_outcomes(
        triage_outcomes,
        papers_by_id,
        pool=pool,
        by_source=clips_by_source,
        http=http,
        retraction_index=retraction,
        add_to_pool_fn=_add_to_pool,
    )
    result.triage_actions.extend(actions)
    n_kept_abstract = sum(1 for a in actions if a.decision == "keep_abstract")
    n_fetched = sum(1 for a in actions if a.fetched_body)
    n_discard = sum(1 for a in actions if a.decision == "discard")
    logger.info(
        "iteration %d: triage → %d discard / %d keep_abstract / "
        "%d fetched-body (pool now %d across %d papers)",
        iteration,
        n_discard,
        n_kept_abstract,
        n_fetched,
        len(pool),
        len(clips_by_source),
    )


def _run_iteration(
    iteration: int,
    *,
    current_plan: SearchPlan,
    gene: str,
    context: GeneContext,
    client: Anthropic,
    http: CachedHTTP,
    retraction: RetractionIndex,
    pool: dict[str, EvidenceClaimDraft],
    clips_by_source: dict[str, list[EvidenceClaimDraft]],
    cumulative_search_log: list[SearchLogEntry],
    cumulative_discovered: dict[int, Paper],
    triaged_ids: set[str],
    triage_usage: list[UsageRecord],
    trim_usage: list[UsageRecord],
    select_usage: list[UsageRecord],
    pretrim_audits: list[Any],
    result: PlanTrimSelectResult,
    trim_prompt_path: Path,
    select_prompt_path: Path,
    timing: TimingRecorder | None,
    timing_phase: str,
    enable_pretrim_filter: bool,
    triage_cache: dict[str, Any] | None,
    execute_plan_fn: Callable[..., Any],
    run_trim_fn: Callable[..., Any],
    run_selector_fn: Callable[..., SelectionResponse | None],
) -> SelectionResponse | None:
    """Execute one execute → triage → trim → select cycle."""
    iter_pool, iter_log, _iter_by_source, iter_discovered = execute_plan_fn(
        current_plan,
        context=context,
        http=http,
        retraction_index=retraction,
        timing=timing,
        timing_phase=timing_phase,
    )
    n_new_drafts = _merge_iter_pool(iter_pool, pool, clips_by_source)
    cumulative_search_log.extend(iter_log)
    for pmid, paper in iter_discovered.items():
        cumulative_discovered.setdefault(pmid, paper)
    logger.info(
        "iteration %d: executed %d searches → %d new drafts (pool now %d across %d papers)",
        iteration,
        len(current_plan.searches),
        n_new_drafts,
        len(pool),
        len(clips_by_source),
    )

    _run_triage_step(
        iteration=iteration,
        gene=gene,
        context=context,
        client=client,
        http=http,
        retraction=retraction,
        cumulative_discovered=cumulative_discovered,
        pool=pool,
        clips_by_source=clips_by_source,
        triaged_ids=triaged_ids,
        triage_usage=triage_usage,
        pretrim_audits=pretrim_audits,
        result=result,
        enable_pretrim_filter=enable_pretrim_filter,
        triage_cache=triage_cache,
    )

    if not pool:
        result.warnings.append(
            f"iteration {iteration} returned no drafts; nothing to trim or select"
        )
        return None

    trim_results = run_trim_fn(
        client,
        clips_by_source=dict(clips_by_source),
        gene=gene,
        usage_sink=trim_usage,
        trim_prompt_path=trim_prompt_path,
        timing=timing,
        timing_phase=timing_phase,
        timing_iteration=iteration,
    )
    n_kept = sum(len(t.kept) for t in trim_results.values())
    logger.info(
        "iteration %d: trim kept %d/%d clips across %d papers",
        iteration,
        n_kept,
        len(pool),
        len(trim_results),
    )
    if n_kept == 0:
        result.warnings.append(
            f"iteration {iteration}: trim kept zero clips; selector skipped"
        )
        return None

    menu = _format_menu_for_selector(pool, trim_results)
    sel_resp = run_selector_fn(
        client,
        context=context,
        menu_markdown=menu,
        n_kept=n_kept,
        usage_sink=select_usage,
        select_prompt_path=select_prompt_path,
        timing=timing,
        timing_phase=timing_phase,
    )
    if sel_resp is None:
        result.warnings.append(
            f"iteration {iteration}: selector returned no valid SelectionResponse"
        )
        return None

    result.iteration_log.append(
        IterationLogEntry(
            iteration=iteration,
            new_searches=len(current_plan.searches),
            new_drafts=n_new_drafts,
            n_papers_after=len(clips_by_source),
            n_drafts_after=len(pool),
            n_kept_after_trim=n_kept,
            n_selections=len(sel_resp.selections),
        )
    )
    logger.info(
        "iteration %d: selector finalized %d selections",
        iteration,
        len(sel_resp.selections),
    )
    return sel_resp
