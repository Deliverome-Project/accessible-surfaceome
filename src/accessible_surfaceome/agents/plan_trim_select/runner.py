"""Runner for the kickoff → discover → triage → trim → select loop.

End-to-end driver:

1. Resolve the gene (gene_lookup) so we have a UniProt acc + DB-vote
   panel for the selector's context.
2. Build a deterministic ``SearchPlan`` from a fixed per-focus kickoff
   template (``kickoff_templates.build_kickoff``) — no LLM planner.
3. Dispatch each ``SearchRequest`` via the existing tool entry points
   (``evidence_retrieval`` in discover-only mode, ``gene_literature``).
4. Triage each newly-discovered paper's abstract with a Haiku call
   (``abstract_triage``): discard / keep_abstract / worth_fetching.
5. Group pool clips by source paper; per-paper, ask Haiku to ``keep``
   the load-bearing ones (one call per paper).
6. Build the trimmed menu, ask Sonnet selector to pick clip_ids with
   classifications (no ``quote`` field).
7. Look up each picked clip in the pool, construct ``EvidenceClaim``
   records with ``quote`` = ``Clip.quote`` (verbatim by construction).
8. Return the claim list + audit traces + usage summary.
"""

from __future__ import annotations

import logging
import time
from collections import defaultdict
from pathlib import Path
from typing import Any, cast

from anthropic import Anthropic
from anthropic.types import TextBlock
from pydantic import BaseModel, ValidationError

from accessible_surfaceome.agents._support.api_retry import (
    messages_create_with_backoff,
)
from accessible_surfaceome.agents._support.client import get_client
from accessible_surfaceome.agents._support.payload import cached_system
from accessible_surfaceome.agents._support.pricing import (
    UsageRecord,
    record_from_response,
    summarize_usage,
)
from accessible_surfaceome.agents._support.timing import TimingRecorder
from accessible_surfaceome.agents.plan_trim_select._runner_cache_pad import (
    _TRIM_CACHE_PAD as _TRIM_CACHE_PAD,
    _TRIM_TEMPLATE_CACHE as _TRIM_TEMPLATE_CACHE,
    _split_trim_template as _split_trim_template,
)
from accessible_surfaceome.agents.plan_trim_select._runner_context import (
    _hgnc_id_for_symbol as _hgnc_id_for_symbol,
    build_gene_context,
)
from accessible_surfaceome.agents.plan_trim_select._runner_execute import (
    _execute_plan as _execute_plan,
)
from accessible_surfaceome.agents.plan_trim_select._runner_triage_step import (
    _run_iteration,
)
from accessible_surfaceome.agents.plan_trim_select._runner_trim_select import (
    _format_clips_for_trim as _format_clips_for_trim,
    _format_menu_for_selector as _format_menu_for_selector,
    run_selector,
    run_trim,
    trim_one_paper,
)
from accessible_surfaceome.agents.plan_trim_select._runner_types import (
    _EVIDENCE_ID_PREFIX as _EVIDENCE_ID_PREFIX,
    _FENCED_JSON_RE as _FENCED_JSON_RE,
    HAIKU_MODEL as HAIKU_MODEL,
    HAIKU_PRICING_KEY as HAIKU_PRICING_KEY,
    MAX_CLIPS_PER_TRIM_CALL as MAX_CLIPS_PER_TRIM_CALL,
    MAX_PLAN_ITERATIONS as MAX_PLAN_ITERATIONS,
    MAX_REPAIRS as MAX_REPAIRS,
    MAX_TOKENS_SELECT as MAX_TOKENS_SELECT,
    MAX_TOKENS_TRIM as MAX_TOKENS_TRIM,
    SONNET_MODEL as SONNET_MODEL,
    TRIM_CONCURRENCY as TRIM_CONCURRENCY,
    TRIM_PREVIEW_CHARS as TRIM_PREVIEW_CHARS,
    AgentFocus as AgentFocus,
    DualPlanTrimSelectResult as DualPlanTrimSelectResult,
    GeneContext as GeneContext,
    IterationLogEntry as IterationLogEntry,
    PlanTrimSelectResult as PlanTrimSelectResult,
    SearchLogEntry as SearchLogEntry,
    _add_to_pool as _add_to_pool,
    _extract_json as _extract_json,
    _is_anchored as _is_anchored,
    _normalize_clip_id as _normalize_clip_id,
    _promote_selections as _promote_selections,
    _summarize_deterministic_for_planner as _summarize_deterministic_for_planner,
    _summarize_triage_for_planner as _summarize_triage_for_planner,
    _TrimOutcome as _TrimOutcome,
    search_log_from_dicts as search_log_from_dicts,
)
from accessible_surfaceome.agents.plan_trim_select.kickoff_templates import (
    build_kickoff,
)
from accessible_surfaceome.agents.plan_trim_select.schemas import (
    SearchPlan,
    SelectionResponse,
    TrimResponse,
)
from accessible_surfaceome.tools._shared.http import CachedHTTP, open_default_client
from accessible_surfaceome.tools._shared.models import (
    EvidenceClaim as EvidenceClaim,
    EvidenceClaimDraft,
    IdentifierBundle as IdentifierBundle,
    Paper,
)
from accessible_surfaceome.tools._shared.retraction_watch import (
    RetractionIndex,
    empty as _empty_retraction_index,
)
from accessible_surfaceome.tools.gene_lookup import (
    db_panel,
    looks_like_uniprot_acc as looks_like_uniprot_acc,
    resolve,
    resolve_by_hgnc_id,
    uniprot_summary,
)

logger = logging.getLogger(__name__)

PROMPTS_DIR = Path(__file__).parent / "prompts"

A1_TRIM_PROMPT_PATH = PROMPTS_DIR / "a1_trim_system.md"
A1_SELECT_PROMPT_PATH = PROMPTS_DIR / "a1_select_system.md"
A2_TRIM_PROMPT_PATH = PROMPTS_DIR / "a2_trim_system.md"
A2_SELECT_PROMPT_PATH = PROMPTS_DIR / "a2_select_system.md"


# ---------------------------------------------------------------------------
# Step 0 — gene context (thin wrapper binding runner globals for patch.object)
# ---------------------------------------------------------------------------


def _build_gene_context(
    gene: str, *, http: CachedHTTP, retraction_index: RetractionIndex
) -> GeneContext:
    """Resolve gene + pull UniProt + DB-vote + deterministic + triage context."""
    return build_gene_context(
        gene,
        http=http,
        retraction_index=retraction_index,
        hgnc_id_for_symbol_fn=_hgnc_id_for_symbol,
        resolve_by_hgnc_id_fn=resolve_by_hgnc_id,
        resolve_fn=resolve,
        uniprot_summary_fn=uniprot_summary,
        db_panel_fn=db_panel,
    )


# ---------------------------------------------------------------------------
# LLM call + thin wrappers binding runner-module globals for monkeypatching
# ---------------------------------------------------------------------------


def _call_with_repair(
    client: Anthropic,
    *,
    model: str,
    system_prompt: str,
    user_prompt: str,
    schema: type[BaseModel],
    max_tokens: int,
    usage_sink: list[UsageRecord],
    label: str,
) -> tuple[BaseModel | None, dict[str, Any] | None, str]:
    """Repair-looped messages.create until emitted JSON validates against ``schema``."""
    messages: list[dict[str, Any]] = [{"role": "user", "content": user_prompt}]
    validation_error: str | None = None
    parsed: BaseModel | None = None
    raw_json: dict[str, Any] | None = None
    final_text = ""
    cached_sys = cached_system(system_prompt)

    for attempt in range(MAX_REPAIRS + 1):
        resp = messages_create_with_backoff(
            client,
            model=model,
            max_tokens=max_tokens,
            system=cast("Any", cached_sys),
            messages=cast("Any", messages),
        )
        usage_sink.append(record_from_response(resp.usage, model, response=resp))
        final_text = "\n".join(
            b.text for b in resp.content if isinstance(b, TextBlock)
        ).strip()
        raw_json = _extract_json(final_text)
        if raw_json is None:
            validation_error = "no fenced JSON block in model output"
        else:
            try:
                parsed = schema.model_validate(raw_json)
                return parsed, raw_json, final_text
            except ValidationError as exc:
                validation_error = str(exc)
        logger.info(
            "%s repair %d/%d — %s",
            label,
            attempt + 1,
            MAX_REPAIRS,
            validation_error[:200],
        )
        messages.append({"role": "assistant", "content": final_text})
        messages.append(
            {
                "role": "user",
                "content": (
                    f"Your JSON failed schema validation:\n\n{validation_error[:1500]}\n\n"
                    "Emit a corrected JSON object as one fenced ```json block. "
                    "Respect the schema exactly — no extra fields."
                ),
            }
        )
    logger.warning("%s validation failed after %d repairs", label, MAX_REPAIRS)
    return None, raw_json, final_text


def _trim_one_paper(
    client: Anthropic,
    *,
    source_id: str,
    clips: list[EvidenceClaimDraft],
    gene: str,
    schema_str: str,
    trim_prompt_template: str,
    timing_phase: str,
    timing_iteration: int,
    emit_timing: bool,
) -> _TrimOutcome:
    return trim_one_paper(
        client,
        source_id=source_id,
        clips=clips,
        gene=gene,
        schema_str=schema_str,
        trim_prompt_template=trim_prompt_template,
        timing_phase=timing_phase,
        timing_iteration=timing_iteration,
        emit_timing=emit_timing,
        text_block_cls=TextBlock,
    )


def _run_trim(
    client: Anthropic,
    *,
    clips_by_source: dict[str, list[EvidenceClaimDraft]],
    gene: str,
    usage_sink: list[UsageRecord],
    trim_prompt_path: Path,
    timing: TimingRecorder | None = None,
    timing_phase: str = "plan_trim_select",
    timing_iteration: int = 0,
) -> dict[str, TrimResponse]:
    return run_trim(
        client,
        clips_by_source=clips_by_source,
        gene=gene,
        usage_sink=usage_sink,
        trim_prompt_path=trim_prompt_path,
        timing=timing,
        timing_phase=timing_phase,
        timing_iteration=timing_iteration,
        trim_one_fn=_trim_one_paper,
    )


def _run_selector(
    client: Anthropic,
    *,
    context: GeneContext,
    menu_markdown: str,
    n_kept: int,
    usage_sink: list[UsageRecord],
    select_prompt_path: Path,
    timing: TimingRecorder | None = None,
    timing_phase: str = "plan_trim_select",
) -> SelectionResponse | None:
    return run_selector(
        client,
        context=context,
        menu_markdown=menu_markdown,
        n_kept=n_kept,
        usage_sink=usage_sink,
        select_prompt_path=select_prompt_path,
        call_with_repair_fn=_call_with_repair,
        timing=timing,
        timing_phase=timing_phase,
    )


# ---------------------------------------------------------------------------
# End-to-end driver
# ---------------------------------------------------------------------------


def _resolve_focus_prompts(
    agent_focus: AgentFocus,
) -> tuple[Path, Path, str]:
    """Map agent_focus → (trim_prompt_path, select_prompt_path, evi_prefix)."""
    if agent_focus == "a1":
        return (
            A1_TRIM_PROMPT_PATH,
            A1_SELECT_PROMPT_PATH,
            _EVIDENCE_ID_PREFIX["a1"],
        )
    if agent_focus == "a2":
        return (
            A2_TRIM_PROMPT_PATH,
            A2_SELECT_PROMPT_PATH,
            _EVIDENCE_ID_PREFIX["a2"],
        )
    raise ValueError(f"unknown agent_focus={agent_focus!r}; expected 'a1' or 'a2'")


def run_plan_trim_select(
    gene: str,
    *,
    client: Anthropic | None = None,
    http: CachedHTTP | None = None,
    retraction_index: RetractionIndex | None = None,
    agent_focus: AgentFocus,
    timing: TimingRecorder | None = None,
    enable_pretrim_filter: bool = True,
    triage_cache: dict[str, Any] | None = None,
) -> PlanTrimSelectResult:
    """Run plan → trim → select for one gene. Returns the full audit result."""
    t0 = time.time()
    client = client or get_client()
    own_http = http is None
    http = http or open_default_client()
    retraction = retraction_index or _empty_retraction_index()

    trim_prompt_path, select_prompt_path, evidence_id_prefix = _resolve_focus_prompts(
        agent_focus
    )
    timing_phase = f"plan_trim_select_{agent_focus}"
    timing_start_index = len(timing.entries) if timing is not None else 0

    triage_usage: list[UsageRecord] = []
    trim_usage: list[UsageRecord] = []
    select_usage: list[UsageRecord] = []

    result = PlanTrimSelectResult(
        gene=gene,
        bundle=None,
        plan=None,
        selection_response=None,
        agent_focus=agent_focus,
    )
    pool: dict[str, EvidenceClaimDraft] = {}
    clips_by_source: dict[str, list[EvidenceClaimDraft]] = defaultdict(list)
    cumulative_search_log: list[SearchLogEntry] = []
    cumulative_discovered: dict[int, Paper] = {}
    sel_resp: SelectionResponse | None = None
    triaged_ids: set[str] = set()
    pretrim_audits: list[Any] = []

    try:
        context = _build_gene_context(gene, http=http, retraction_index=retraction)
        result.bundle = context.bundle
        logger.info("gene context built: %s → %s", gene, context.bundle.uniprot_acc)

        initial_plan = build_kickoff(agent_focus, context.n_tmh, context.ecd_aa)
        result.plan = initial_plan
        logger.info("kickoff emitted %d searches", len(initial_plan.searches))

        current_plan: SearchPlan | None = initial_plan
        for iteration in range(MAX_PLAN_ITERATIONS):
            if current_plan is None or not current_plan.searches:
                break
            sel_resp = _run_iteration(
                iteration,
                current_plan=current_plan,
                gene=gene,
                context=context,
                client=client,
                http=http,
                retraction=retraction,
                pool=pool,
                clips_by_source=clips_by_source,
                cumulative_search_log=cumulative_search_log,
                cumulative_discovered=cumulative_discovered,
                triaged_ids=triaged_ids,
                triage_usage=triage_usage,
                trim_usage=trim_usage,
                select_usage=select_usage,
                pretrim_audits=pretrim_audits,
                result=result,
                trim_prompt_path=trim_prompt_path,
                select_prompt_path=select_prompt_path,
                timing=timing,
                timing_phase=timing_phase,
                enable_pretrim_filter=enable_pretrim_filter,
                triage_cache=triage_cache,
                execute_plan_fn=_execute_plan,
                run_trim_fn=_run_trim,
                run_selector_fn=_run_selector,
            )
            if sel_resp is None:
                break

        result.search_log = cumulative_search_log
        result.n_drafts_total = len(pool)
        result.n_papers_total = len(clips_by_source)
        result.n_papers_discovered = len(cumulative_discovered)
        if result.iteration_log:
            result.n_kept_after_trim = result.iteration_log[-1].n_kept_after_trim
        result.n_iterations_run = len(result.iteration_log)
        result.selection_response = sel_resp

        if sel_resp is None:
            return result

        claims, promote_warnings = _promote_selections(
            sel_resp, pool=pool, evidence_id_prefix=evidence_id_prefix
        )
        result.claims = claims
        result.warnings.extend(promote_warnings)
        result.n_claims = len(claims)
        result.n_anchored = sum(1 for c in claims if _is_anchored(c, pool))
        logger.info(
            "FINAL: %d iterations → %d claims (%d anchored, %.1f%%)",
            result.n_iterations_run,
            result.n_claims,
            result.n_anchored,
            100.0 * result.n_anchored / max(1, result.n_claims),
        )
    finally:
        result.triage_usage = summarize_usage(triage_usage, HAIKU_PRICING_KEY)
        result.trim_usage = summarize_usage(trim_usage, HAIKU_PRICING_KEY)
        result.select_usage = summarize_usage(select_usage, SONNET_MODEL)
        result.elapsed_s = round(time.time() - t0, 1)
        result.pretrim_audits = pretrim_audits
        if timing is not None:
            result.timing = list(timing.entries[timing_start_index:])
        if own_http:
            http.close()

    return result


def run_plan_trim_select_dual(
    gene: str,
    *,
    client: Anthropic | None = None,
    http: CachedHTTP | None = None,
    retraction_index: RetractionIndex | None = None,
    timing: TimingRecorder | None = None,
    enable_pretrim_filter: bool = True,
) -> DualPlanTrimSelectResult:
    """Phase 1's sequential-dual driver: A1 then A2, shared HTTP + triage cache."""
    t0 = time.time()
    client = client or get_client()
    own_http = http is None
    http = http or open_default_client()
    retraction = retraction_index or _empty_retraction_index()
    shared_triage_cache: dict[str, Any] = {}

    try:
        logger.info("=== dual run %s: starting A1 ===", gene)
        a1 = run_plan_trim_select(
            gene,
            client=client,
            http=http,
            retraction_index=retraction,
            agent_focus="a1",
            timing=timing,
            enable_pretrim_filter=enable_pretrim_filter,
            triage_cache=shared_triage_cache,
        )
        logger.info(
            "=== dual run %s: A1 done (%d claims, %s anchored) — starting A2 ===",
            gene,
            a1.n_claims,
            f"{a1.pct_anchored:.1f}%" if a1.pct_anchored is not None else "n/a",
        )
        a2 = run_plan_trim_select(
            gene,
            client=client,
            http=http,
            retraction_index=retraction,
            agent_focus="a2",
            timing=timing,
            enable_pretrim_filter=enable_pretrim_filter,
            triage_cache=shared_triage_cache,
        )
        logger.info(
            "=== dual run %s: A2 done (%d claims, %s anchored) ===",
            gene,
            a2.n_claims,
            f"{a2.pct_anchored:.1f}%" if a2.pct_anchored is not None else "n/a",
        )
    finally:
        if own_http:
            http.close()

    return DualPlanTrimSelectResult(
        gene=gene,
        bundle=a1.bundle,
        a1=a1,
        a2=a2,
        elapsed_s=round(time.time() - t0, 1),
    )
