"""v2 deep-dive orchestrator.

Pipeline:

1. ``run_plan_trim_select_dual(gene, http=http, client=client)`` →
   ``DualPlanTrimSelectResult`` with A1 + A2 ledgers (verbatim claims).
2. Two A1-side block builders (methods, contradictions) + five A2-side
   block builders run concurrently.
3. evidence_grade runs sequentially after methods (needs methods output
   to make a coherent grade call).
3b. Assemble ``SurfaceEvidence`` + ``BiologicalContext`` from outputs.
4. Wrap into ``SurfaceEvidenceDraft`` / ``BiologicalContextDraft`` (the
   draft validators ensure every cited evidence_id resolves to a claim).
5. ``run_synthesizer_with_drafts`` → B output (executive_summary,
   filters_llm, accessibility_risks, confidence).
6. Build synthetic ``SourceTextStore`` from claim quotes and promote
   each claim → ``Evidence``.
7. Stub ``DeterministicFeatures`` (reused from v1).
8. Derive ``Filters`` (reused from v1).
9. Assemble ``SurfaceomeRecord`` and (optionally) persist.

The v1 orchestrator is unchanged — v2 lives alongside it and shares the
synthesizer + evidence_promotion + deterministic_features stub + filters
derivation helpers.
"""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Any

from anthropic import Anthropic
from pydantic import ValidationError

from accessible_surfaceome.agents._support.claim_grounding import (
    drop_competing_claims_for_bundle,
)
from accessible_surfaceome.agents._support.client import get_client
from accessible_surfaceome.agents._support.pricing import UsageSummary
from accessible_surfaceome.agents._support.timing import TimingRecorder
from accessible_surfaceome.agents.plan_trim_select import (
    DualPlanTrimSelectResult,
    run_plan_trim_select_dual,
)
from accessible_surfaceome.agents.surfaceome_v1.d1_deterministic import (
    topology_is_measured,
)
from accessible_surfaceome.agents.surfaceome_v1.orchestrator import (
    _attach_deterministic_families,
    scrub_headline_risks,
)
from accessible_surfaceome.agents.surfaceome_v2._orch_builders import (
    _run_builders_concurrently as _run_builders_concurrently,
    _run_builders_stage,
)
from accessible_surfaceome.agents.surfaceome_v2._orch_checkpoint import (
    _checkpoint_path_in_dir,
    _delete_pts_checkpoint_in_dir,
    _dual_from_serialized as _dual_from_serialized,
    _load_pts_checkpoint_in_dir,
    _pts_only_intermediates as _pts_only_intermediates,
    _publish_pts_checkpoint_with,
    _save_pts_checkpoint_in_dir,
    load_resumable_dual as load_resumable_dual,
    set_pts_checkpoint_publisher as set_pts_checkpoint_publisher,
)
from accessible_surfaceome.agents.surfaceome_v2._orch_postpass import (
    _attach_deterministic_ecd_size_assessment as _attach_deterministic_ecd_size_assessment,
    _attach_homo_oligomerization_prediction as _attach_homo_oligomerization_prediction,
    _demote_multimethod_if_unsupported as _demote_multimethod_if_unsupported,
    _format_methods_summary_for_grade as _format_methods_summary_for_grade,
    _homo_oligomerization_severity as _homo_oligomerization_severity,
    _resolve_method_species as _resolve_method_species,
    _secreted_isoform_ids as _secreted_isoform_ids,
    _stub_accessibility_risks as _stub_accessibility_risks,
)
from accessible_surfaceome.agents.surfaceome_v2._orch_synth import (
    _fetch_deterministic_features,
    _persist_record_if_requested,
    _postpass_and_build_record,
    _run_risks_stage,
    _run_synthesizer_step,
)
from accessible_surfaceome.agents.surfaceome_v2._orch_types import (
    AGENT_MODEL as AGENT_MODEL,
    BUILDER_CONCURRENCY as BUILDER_CONCURRENCY,
    MAX_PTS_COST_USD as MAX_PTS_COST_USD,
    RUNS_DIR as RUNS_DIR,
    SCHEMA_VERSION_LITERAL as SCHEMA_VERSION_LITERAL,
    AnnotateResultV2 as AnnotateResultV2,
    BlockBuilderUsage as BlockBuilderUsage,
    UnmeasuredTopologyError as UnmeasuredTopologyError,
    _build_search_log as _build_search_log,
    _BuilderSpec as _BuilderSpec,
    _count_blocks as _count_blocks,
    _dump_builder_output as _dump_builder_output,
    _existing_fresh_record as _existing_fresh_record,
    _infer_url_and_type as _infer_url_and_type,
    _max_or_none as _max_or_none,
    _search_log_entry_to_search_entry as _search_log_entry_to_search_entry,
    _serialize_pts as _serialize_pts,
    _synthetic_source_store as _synthetic_source_store,
    _triage_signal_and_reasoning_from_record as _triage_signal_and_reasoning_from_record,
    _wall_clock_for_timing as _wall_clock_for_timing,
    write_summary_meta as write_summary_meta,
)
from accessible_surfaceome.agents.surfaceome_v2.builders import (
    build_anatomical_accessibility,  # noqa: F401 — back-compat for callers
    build_subcellular_localization,  # noqa: F401 — back-compat for callers
)
from accessible_surfaceome.tools._shared.http import CachedHTTP, open_default_client
from accessible_surfaceome.tools._shared.models import (
    EvidenceClaim,
    GeneIdentifier,
)

logger = logging.getLogger(__name__)

_CHECKPOINT_DIR = RUNS_DIR / "_phase_checkpoint"


def _checkpoint_path(gene: str) -> Path:
    return _checkpoint_path_in_dir(gene, _CHECKPOINT_DIR)


def _save_pts_checkpoint(gene: str, dual: DualPlanTrimSelectResult) -> None:
    _save_pts_checkpoint_in_dir(gene, dual, _CHECKPOINT_DIR)


def _load_pts_checkpoint(gene: str) -> DualPlanTrimSelectResult | None:
    return _load_pts_checkpoint_in_dir(gene, _CHECKPOINT_DIR)


def _delete_pts_checkpoint(gene: str) -> None:
    _delete_pts_checkpoint_in_dir(gene, _CHECKPOINT_DIR)


def _publish_pts_checkpoint(
    gene: str, dual: DualPlanTrimSelectResult, timing: TimingRecorder
) -> None:
    _publish_pts_checkpoint_with(gene, dual, timing, _pts_only_intermediates)


def annotate(
    gene: str,
    *,
    client: Anthropic | None = None,
    http: CachedHTTP | None = None,
    persist: bool = False,
    timing: TimingRecorder | None = None,
    skip_if_fresh: bool = False,
    cached_dual: DualPlanTrimSelectResult | None = None,
    read_phase_checkpoint: bool = True,
    require_measured_topology: bool = True,
) -> AnnotateResultV2:
    """Run the v2 deep-dive pipeline on one gene.

    A fresh :class:`TimingRecorder` is allocated when ``timing`` is
    ``None`` so every annotate run captures the per-step wall-clock
    trace by default. Pass an externally-owned recorder to merge into a
    larger audit (e.g. a sweep over multiple genes).

    When ``skip_if_fresh=True``, returns an early-exit
    :class:`AnnotateResultV2` (record=None, error='already_fresh') if
    public D1's ``surface_annotation`` already carries a row for this
    gene at the current ``SurfaceomeRecord.schema_version``. Used by
    cohort resume — avoids re-paying ~$2/gene to land an identical call.
    Modal's :class:`D1DeepDiveSink` filters the gene list at dispatch
    via :meth:`already_done`; this flag is the equivalent guard for
    direct-CLI re-runs and any non-Modal cohort dispatcher.

    When ``cached_dual`` is supplied (a previously-computed
    :class:`DualPlanTrimSelectResult` reconstructed from D1 intermediates),
    the orchestrator SKIPS the expensive plan-trim-select step and runs
    only the builders + synth + assembly. Used by the
    ``surfaceome_v2_replay_builders`` driver for cheap prompt iteration
    on builder / synth changes — ~$0.65/iteration vs ~$2 for a full
    pipeline run. The cached dual must have been produced under prompts
    compatible with the current builders' input contracts (typically
    same major prompt_corpus version).

    When ``read_phase_checkpoint=True`` (default) and a per-gene
    checkpoint file exists at ``.runs/_phase_checkpoint/{gene}.pts.json``,
    the saved dual is loaded and used as ``cached_dual``. This lets a
    mid-gene crash on the builders/synth half restart cheaply — the
    PTS spend (~$1.35 of a typical $2 gene) is recovered. Pass
    ``read_phase_checkpoint=False`` to force a fresh PTS dual even when
    a checkpoint exists (e.g. when iterating on PTS prompts). Write of
    the checkpoint is always on; only the read is opt-out. Explicit
    ``cached_dual`` wins over the on-disk checkpoint.
    """
    if skip_if_fresh:
        existing = _existing_fresh_record(gene)
        if existing is not None:
            logger.info(
                "v2 orchestrator: skipping %s — fresh record exists at "
                "schema_version=%s, generated_at=%s",
                gene,
                existing["schema_version"],
                existing["record_generated_at"],
            )
            return AnnotateResultV2(
                gene=gene,
                record=None,
                dual=None,
                synthesizer=None,
                blocks_used={},
                builder_usage={},
                error=f"skipped: fresh record already in public D1 ({existing['record_generated_at']})",
                failure_mode="ok",
                timing=[],
                intermediates={},
            )
    # Checkpoint-driven resume — load before the http/client allocation
    # so a successful checkpoint hit doesn't even open a network handle
    # for the PTS-side. Explicit cached_dual wins (caller knows best).
    if cached_dual is None and read_phase_checkpoint:
        loaded = _load_pts_checkpoint(gene)
        if loaded is not None:
            logger.info(
                "v2 orchestrator: PTS checkpoint hit for %s — skipping "
                "PTS dual (saved ~$1.35 in PTS spend)",
                gene,
            )
            cached_dual = loaded
    own_http = http is None
    client = client or get_client()
    http = http or open_default_client()
    timing = timing if timing is not None else TimingRecorder()
    try:
        return _annotate(
            client,
            http,
            gene,
            persist=persist,
            timing=timing,
            cached_dual=cached_dual,
            require_measured_topology=require_measured_topology,
        )
    finally:
        if own_http:
            http.close()


def _resolve_pts_dual(
    gene: str,
    *,
    client: Anthropic,
    http: CachedHTTP,
    timing: TimingRecorder,
    cached_dual: DualPlanTrimSelectResult | None,
) -> tuple[
    DualPlanTrimSelectResult,
    GeneIdentifier | None,
    list[EvidenceClaim],
    list[EvidenceClaim],
    AnnotateResultV2 | None,
]:
    """Step 1: obtain the PTS dual and drop competing-gene claims."""
    if cached_dual is not None:
        logger.info("v2 orchestrator: using cached plan-trim-select dual for %s", gene)
        dual = cached_dual
    else:
        logger.info("v2 orchestrator: running plan-trim-select dual for %s", gene)
        dual = run_plan_trim_select_dual(gene, client=client, http=http, timing=timing)
    if dual.bundle is None:
        err = AnnotateResultV2(
            gene=gene,
            record=None,
            dual=dual,
            synthesizer=None,
            error="plan-trim-select did not resolve a gene bundle",
            failure_mode="pts_failure",
            timing=list(timing.entries),
            intermediates={
                "plan_trim_select": _serialize_pts(dual),
                "timing": [t.as_dict() for t in list(timing.entries)],
            },
        )
        return dual, None, [], [], err
    gene_id = GeneIdentifier(
        hgnc_symbol=dual.bundle.hgnc_symbol,
        hgnc_id=dual.bundle.hgnc_id,
        uniprot_acc=dual.bundle.uniprot_acc,
        ncbi_gene_id=dual.bundle.ncbi_gene_id,
        ensembl_gene=dual.bundle.ensembl_gene,
    )
    a1_claims, a2_claims, a1_dropped, a2_dropped = drop_competing_claims_for_bundle(
        list(dual.a1.claims), list(dual.a2.claims), dual.bundle
    )
    if a1_dropped or a2_dropped:
        logger.info(
            "v2 orchestrator: gene-grounding dropped %d A1 + %d A2 competing-gene claims for %s",
            len(a1_dropped),
            len(a2_dropped),
            dual.bundle.hgnc_symbol,
        )
    return dual, gene_id, a1_claims, a2_claims, None


def _annotate(
    client: Anthropic,
    http: CachedHTTP,
    gene: str,
    *,
    persist: bool,
    timing: TimingRecorder,
    cached_dual: DualPlanTrimSelectResult | None = None,
    require_measured_topology: bool = True,
) -> AnnotateResultV2:
    builder_usage: dict[str, BlockBuilderUsage] = {}
    dual, gene_id, a1_claims, a2_claims, pts_err = _resolve_pts_dual(
        gene, client=client, http=http, timing=timing, cached_dual=cached_dual
    )
    if pts_err is not None or gene_id is None or dual.bundle is None:
        assert pts_err is not None
        return pts_err

    # PTS-level cost cap MUST run before any resumable checkpoint write.
    if dual.total_cost_usd > MAX_PTS_COST_USD:
        msg = f"PTS-level cost ceiling exceeded: ${dual.total_cost_usd:.2f} > ${MAX_PTS_COST_USD:.2f}"
        logger.warning("v2 orchestrator: %s (%s)", msg, gene_id.hgnc_symbol)
        return AnnotateResultV2(
            gene=gene_id.hgnc_symbol,
            record=None,
            dual=dual,
            synthesizer=None,
            error=msg,
            failure_mode="cost_ceiling_pts",
            timing=list(timing.entries),
            intermediates=_pts_only_intermediates(dual, timing),
        )
    if cached_dual is None:
        _save_pts_checkpoint(gene_id.hgnc_symbol, dual)
        _publish_pts_checkpoint(gene_id.hgnc_symbol, dual, timing)

    intermediates: dict[str, Any] = {"plan_trim_select": _serialize_pts(dual)}
    builders = _run_builders_stage(
        gene_id=gene_id,
        dual=dual,
        a1_claims=a1_claims,
        a2_claims=a2_claims,
        client=client,
        timing=timing,
        builder_usage=builder_usage,
        intermediates=intermediates,
    )
    if (
        builders.error is not None
        or builders.a1_draft is None
        or builders.a2_draft is None
    ):
        assert builders.error is not None
        return builders.error

    det_features = _fetch_deterministic_features(gene_id.uniprot_acc, timing)
    if require_measured_topology and not topology_is_measured(
        det_features.canonical_topology
    ):
        raise UnmeasuredTopologyError(
            f"{gene_id.hgnc_symbol} ({gene_id.uniprot_acc}): no measured DeepTMHMM topology "
            f"(tool_version={det_features.canonical_topology.tool_version!r}). Run:\n"
            f"  uv run python scripts/build/build_topology_candidate_set.py --topology-version <ver> --override-hgnc-ids {gene_id.hgnc_id}\n"
            "  uv run python scripts/build/run_topology_sweep.py --topology-version <ver> --cohorts human_canonical,human_isoforms --compara-version <ver> --skip-paralogs"
        )

    canonical_risks = _run_risks_stage(
        gene_symbol=gene_id.hgnc_symbol,
        a1_claims=a1_claims,
        a2_claims=a2_claims,
        det_features=det_features,
        primary_compartment=builders.biological_context.subcellular_localization.primary_compartment,
        client=client,
        timing=timing,
        builder_usage=builder_usage,
        intermediates=intermediates,
    )
    last_validation_error: ValidationError | None = None
    record, b = None, None
    for retry_attempt in range(2):
        feedback = (
            None
            if last_validation_error is None
            else f"SurfaceomeRecord assembly failed: {last_validation_error}"
        )
        b, triage_record, synth_err = _run_synthesizer_step(
            gene_id=gene_id,
            dual=dual,
            a1_claims=a1_claims,
            a2_claims=a2_claims,
            builders=builders,
            det_features=det_features,
            canonical_risks=canonical_risks,
            synth_feedback=feedback,
            client=client,
            timing=timing,
            builder_usage=builder_usage,
            intermediates=intermediates,
        )
        if synth_err is not None:
            return synth_err
        assert b.draft is not None
        synth_draft = b.draft.model_copy(
            update={"accessibility_risks": canonical_risks}
        )
        synth_draft = synth_draft.model_copy(
            update={
                "executive_summary": _attach_deterministic_families(
                    scrub_headline_risks(
                        synth_draft.executive_summary, synth_draft.accessibility_risks
                    ),
                    dual.bundle,
                )
            }
        )
        try:
            record = _postpass_and_build_record(
                gene_id=gene_id,
                dual=dual,
                triage_record=triage_record,
                synth_draft=synth_draft,
                a1_claims=a1_claims,
                a2_claims=a2_claims,
                builders=builders,
                det_features=det_features,
                timing=timing,
            )
        except ValidationError as exc:
            last_validation_error = exc
            logger.warning(
                "SurfaceomeRecord assembly failed on attempt %d/2: %s",
                retry_attempt + 1,
                exc,
            )
        else:
            break

    return _finalize_annotate_result(
        gene_symbol=gene_id.hgnc_symbol,
        record=record,
        dual=dual,
        b=b,
        surface_evidence=builders.surface_evidence,
        biological_context=builders.biological_context,
        builder_usage=builder_usage,
        last_validation_error=last_validation_error,
        persist=persist,
        timing=timing,
        intermediates=intermediates,
    )


def _finalize_annotate_result(
    *,
    gene_symbol: str,
    record: Any,
    dual: DualPlanTrimSelectResult,
    b: Any,
    surface_evidence: Any,
    biological_context: Any,
    builder_usage: dict[str, BlockBuilderUsage],
    last_validation_error: ValidationError | None,
    persist: bool,
    timing: TimingRecorder,
    intermediates: dict[str, Any],
) -> AnnotateResultV2:
    intermediates["timing"] = [t.as_dict() for t in list(timing.entries)]
    blocks_used = _count_blocks(surface_evidence, biological_context)
    if record is None:
        return AnnotateResultV2(
            gene=gene_symbol,
            record=None,
            dual=dual,
            synthesizer=b,
            blocks_used=blocks_used,
            builder_usage=builder_usage,
            error=f"SurfaceomeRecord assembly failed after retry: {last_validation_error}",
            failure_mode="schema_drift",
            timing=list(timing.entries),
            intermediates=intermediates,
        )
    annotation_path = _persist_record_if_requested(record, gene_symbol, persist=persist)
    _delete_pts_checkpoint(gene_symbol)
    return AnnotateResultV2(
        gene=gene_symbol,
        record=record,
        dual=dual,
        synthesizer=b,
        blocks_used=blocks_used,
        builder_usage=builder_usage,
        annotation_path=annotation_path,
        timing=list(timing.entries),
        intermediates=intermediates,
    )


__all__ = [
    "AnnotateResultV2",
    "BlockBuilderUsage",
    "UsageSummary",
    "annotate",
    "write_summary_meta",
]
