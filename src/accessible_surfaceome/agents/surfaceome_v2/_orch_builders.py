"""Builder fan-out, evidence_grade sequencing, and draft validation for v2."""

from __future__ import annotations

import logging
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from typing import Any

from anthropic import Anthropic
from pydantic import ValidationError

from accessible_surfaceome.agents._support.pricing import UsageRecord
from accessible_surfaceome.agents._support.timing import TimingRecorder
from accessible_surfaceome.agents.plan_trim_select import DualPlanTrimSelectResult
from accessible_surfaceome.agents.plan_trim_select.runner import (
    _summarize_triage_for_planner,
)
from accessible_surfaceome.agents.surfaceome_v1.orchestrator import _load_triage_record
from accessible_surfaceome.agents.surfaceome_v2._orch_postpass import (
    _demote_multimethod_if_unsupported,
    _format_methods_summary_for_grade,
)
from accessible_surfaceome.agents.surfaceome_v2._orch_types import (
    AGENT_MODEL,
    BUILDER_CONCURRENCY,
    AnnotateResultV2,
    BlockBuilderUsage,
    _BuilderSpec,
    _count_blocks,
    _dump_builder_output,
)
from accessible_surfaceome.agents.surfaceome_v2.builders import (
    EvidenceGradeBlock,
    build_accessibility_modulation,
    build_biological_context_grade,
    build_contradictions,
    build_evidence_grade,
    build_expression,
    build_methods,
)
from accessible_surfaceome.agents.surfaceome_v2.builders.subloc_anatomical_combined import (
    build_subloc_anatomical_combined,
)
from accessible_surfaceome.tools._shared.models import (
    BiologicalContext,
    BiologicalContextDraft,
    EvidenceClaim,
    GeneIdentifier,
    MethodObservation,
    SubcellularLocalization,
    SurfaceEvidence,
    SurfaceEvidenceDraft,
)

logger = logging.getLogger(__name__)


def _run_builders_concurrently(
    specs: list[_BuilderSpec],
    *,
    client: Anthropic,
    timing: TimingRecorder,
    builder_usage: dict[str, BlockBuilderUsage],
) -> dict[str, Any]:
    """Dispatch every builder spec on a thread pool, gather results.

    Side effects:
      * Populates ``builder_usage[spec.name]`` with the per-builder
        UsageRecord list (so the existing cost-rollup properties keep
        working).
      * Appends one ``StepTiming`` row per builder to ``timing``.

    Concurrency invariants:
      * The Anthropic client object is shared across workers — that's
        safe (the SDK uses httpx with connection pooling).
      * Each builder writes only to its own ``UsageRecord`` list, so
        token-accounting state is per-thread.
      * Two threads never race on the same ``builder_usage`` key (each
        spec has a unique ``name``); CPython's GIL makes the individual
        dict ``__setitem__`` atomic.
      * Reads from ``builder_usage`` happen only after every future has
        resolved, eliminating publication races.

    A worker exception propagates through ``Future.result()`` and
    aborts the whole annotate run — matches the pre-parallel behavior
    where a builder failure raised out of the orchestrator.
    """

    def _runner(
        spec: _BuilderSpec,
    ) -> tuple[str, Any, list[UsageRecord], dict[str, Any]]:
        records: list[UsageRecord] = []
        meta_sink: dict[str, Any] = {}
        with timing.step(
            f"builder:{spec.name}",
            phase=spec.phase,
            n_items=len(spec.claims),
            model=AGENT_MODEL,
        ) as handle:
            result = spec.fn(
                spec.claims,
                client=client,
                usage_sink=records,
                context=spec.ctx,
                meta_sink=meta_sink,
            )
            handle.set_usage(records, model=AGENT_MODEL)
        return spec.name, result, records, meta_sink

    outputs: dict[str, Any] = {}
    with ThreadPoolExecutor(max_workers=BUILDER_CONCURRENCY) as executor:
        futures = [executor.submit(_runner, spec) for spec in specs]
        for fut in futures:
            name, result, records, meta_sink = fut.result()
            outputs[name] = result
            builder_usage[name] = BlockBuilderUsage(
                label=name,
                records=records,
                n_repair_attempts=int(meta_sink.get("n_repair_attempts", 0) or 0),
                validation_error=meta_sink.get("validation_error"),
            )
    return outputs


def _run_fanout_builders(
    gene_symbol: str,
    *,
    a1_claims: list[EvidenceClaim],
    a2_claims: list[EvidenceClaim],
    client: Anthropic,
    timing: TimingRecorder,
    builder_usage: dict[str, BlockBuilderUsage],
) -> dict[str, Any]:
    """Steps 2+3: dispatch the six independent A1/A2 builders concurrently."""
    a1_ctx = {"gene": gene_symbol}
    a2_ctx = {"gene": gene_symbol}
    specs: list[_BuilderSpec] = [
        _BuilderSpec("methods", "builders_a1", build_methods, a1_claims, a1_ctx),
        _BuilderSpec(
            "contradictions", "builders_a1", build_contradictions, a1_claims, a1_ctx
        ),
        _BuilderSpec("expression", "builders_a2", build_expression, a2_claims, a2_ctx),
        _BuilderSpec(
            "subloc_anatomical_combined",
            "builders_a2",
            build_subloc_anatomical_combined,
            a2_claims,
            a2_ctx,
        ),
        _BuilderSpec(
            "accessibility_modulation",
            "builders_a2",
            build_accessibility_modulation,
            a2_claims,
            a2_ctx,
        ),
        _BuilderSpec(
            "biological_context_grade",
            "builders_a2",
            build_biological_context_grade,
            a2_claims,
            a2_ctx,
        ),
    ]
    outputs = _run_builders_concurrently(
        specs, client=client, timing=timing, builder_usage=builder_usage
    )
    combined_result = outputs.pop("subloc_anatomical_combined", None)
    if combined_result is not None and isinstance(combined_result, tuple):
        subloc, anatomical = combined_result
        outputs["subcellular_localization"] = subloc
        outputs["anatomical_accessibility"] = anatomical
    else:
        outputs["subcellular_localization"] = SubcellularLocalization(
            primary_compartment="other",
            dual_localization=[],
            membrane_subdomains=[],
        )
        outputs["anatomical_accessibility"] = []
    return outputs


def _run_evidence_grade_stage(
    gene_symbol: str,
    *,
    dual: DualPlanTrimSelectResult,
    a1_claims: list[EvidenceClaim],
    methods_output: list[MethodObservation],
    client: Anthropic,
    timing: TimingRecorder,
    builder_usage: dict[str, BlockBuilderUsage],
) -> EvidenceGradeBlock:
    """Step 3.5: run evidence_grade sequentially after methods, with 1-retry & demote."""
    triage_record_for_ctx = _load_triage_record(gene_symbol)
    assert dual.bundle is not None
    evidence_grade_ctx: dict[str, Any] = {
        "gene": gene_symbol,
        "triage_summary_json": (
            _summarize_triage_for_planner(triage_record_for_ctx)
            if triage_record_for_ctx is not None
            else None
        ),
        "hgnc_gene_groups": list(dual.bundle.hgnc_gene_groups),
        "uniprot_family": dual.bundle.uniprot_family,
    }
    methods_summary = _format_methods_summary_for_grade(
        methods_output, claims=a1_claims
    )
    if methods_summary:
        evidence_grade_ctx["methods_summary"] = methods_summary
    grade_spec = _BuilderSpec(
        "evidence_grade",
        "builders_a1",
        build_evidence_grade,
        a1_claims,
        evidence_grade_ctx,
    )
    grade_block: EvidenceGradeBlock = _run_builders_concurrently(
        [grade_spec], client=client, timing=timing, builder_usage=builder_usage
    )["evidence_grade"]

    n_direct = sum(
        1
        for m in methods_output
        if getattr(m, "accessibility_relevance", None) == "direct_surface_accessibility"
    )
    if n_direct == 0 and grade_block.evidence_grade in (
        "direct_multi_method",
        "direct_single_method",
    ):
        logger.warning(
            "evidence_grade_builder picked %r with %d direct_surface_accessibility "
            "methods (cardinality validator would raise) — retrying with explicit "
            "feedback",
            grade_block.evidence_grade,
            n_direct,
        )
        retry_ctx = dict(evidence_grade_ctx)
        retry_ctx["cardinality_feedback"] = (
            f"PREVIOUS ATTEMPT WAS REJECTED. You picked "
            f"evidence_grade={grade_block.evidence_grade!r}, but the methods "
            f"builder produced 0 rows with "
            f"accessibility_relevance='direct_surface_accessibility'. The "
            f"direct_* grades REQUIRE at least one such row. Re-grade now "
            f"with this constraint: the grade MUST be one of "
            f"{{supportive_but_indirect, weak, conflicting}} — pick whichever "
            f"the surviving (non-excluded) methods support."
        )
        retry_spec = _BuilderSpec(
            "evidence_grade",
            "builders_a1",
            build_evidence_grade,
            a1_claims,
            retry_ctx,
        )
        grade_block = _run_builders_concurrently(
            [retry_spec], client=client, timing=timing, builder_usage=builder_usage
        )["evidence_grade"]

    demoted = _demote_multimethod_if_unsupported(
        grade_block.evidence_grade, methods_output
    )
    if demoted != grade_block.evidence_grade:
        logger.info(
            "v2 orchestrator: demoting evidence_grade %s → %s (multi requires "
            "≥2 direct method rows AND ≥2 distinct cited sources)",
            grade_block.evidence_grade,
            demoted,
        )
        grade_block = grade_block.model_copy(update={"evidence_grade": demoted})
    return grade_block


def _snapshot_builder_usage(
    builder_usage: dict[str, BlockBuilderUsage],
) -> dict[str, dict[str, Any]]:
    return {
        name: {
            "n_calls": bu.n_calls,
            "cost_usd": round(bu.cost_usd, 6),
            "n_repair_attempts": bu.n_repair_attempts,
            "validation_error": bu.validation_error,
        }
        for name, bu in builder_usage.items()
    }


def _assemble_and_validate_drafts(
    *,
    gene_id: GeneIdentifier,
    dual: DualPlanTrimSelectResult,
    a1_claims: list[EvidenceClaim],
    a2_claims: list[EvidenceClaim],
    outputs: dict[str, Any],
    grade_block: EvidenceGradeBlock,
    builder_usage: dict[str, BlockBuilderUsage],
    timing: TimingRecorder,
    intermediates: dict[str, Any],
) -> tuple[
    SurfaceEvidence,
    BiologicalContext,
    SurfaceEvidenceDraft | None,
    BiologicalContextDraft | None,
    AnnotateResultV2 | None,
]:
    """Steps 3b & 4: build SurfaceEvidence/BiologicalContext and validate drafts."""
    all_builder_outputs = {**outputs, "evidence_grade": grade_block}
    intermediates["builders"] = {
        name: _dump_builder_output(name, out)
        for name, out in all_builder_outputs.items()
    }
    intermediates["builder_usage"] = _snapshot_builder_usage(builder_usage)

    surface_evidence = SurfaceEvidence(
        evidence_grade=grade_block.evidence_grade,
        grade_rationale=grade_block.grade_rationale,
        claim_stances=grade_block.claim_stances,
        methods=outputs["methods"],
        non_surface_expression=grade_block.non_surface_expression,
        contradicting_evidence=outputs["contradictions"],
        excluded_as_ligand_engagement=grade_block.excluded_as_ligand_engagement,
    )
    bcg = outputs["biological_context_grade"]
    biological_context = BiologicalContext(
        expression=outputs["expression"],
        subcellular_localization=outputs["subcellular_localization"],
        anatomical_accessibility=outputs["anatomical_accessibility"],
        accessibility_modulation=outputs["accessibility_modulation"],
        biological_context_grade=bcg.biological_context_grade,
        grade_rationale=bcg.grade_rationale,
        grade_cited_evidence_ids=bcg.cited_evidence_ids,
    )

    try:
        a1_draft = SurfaceEvidenceDraft(
            surface_evidence=surface_evidence,
            evidence_claims=a1_claims,
        )
    except ValidationError as exc:
        intermediates["timing"] = [t.as_dict() for t in list(timing.entries)]
        return (
            surface_evidence,
            biological_context,
            None,
            None,
            AnnotateResultV2(
                gene=gene_id.hgnc_symbol,
                record=None,
                dual=dual,
                synthesizer=None,
                blocks_used=_count_blocks(surface_evidence, biological_context),
                builder_usage=builder_usage,
                error=f"SurfaceEvidenceDraft validation failed: {exc}",
                failure_mode="validation_failed",
                timing=list(timing.entries),
                intermediates=intermediates,
            ),
        )
    try:
        a2_draft = BiologicalContextDraft(
            biological_context=biological_context,
            evidence_claims=a2_claims,
        )
    except ValidationError as exc:
        intermediates["timing"] = [t.as_dict() for t in list(timing.entries)]
        return (
            surface_evidence,
            biological_context,
            a1_draft,
            None,
            AnnotateResultV2(
                gene=gene_id.hgnc_symbol,
                record=None,
                dual=dual,
                synthesizer=None,
                blocks_used=_count_blocks(surface_evidence, biological_context),
                builder_usage=builder_usage,
                error=f"BiologicalContextDraft validation failed: {exc}",
                failure_mode="validation_failed",
                timing=list(timing.entries),
                intermediates=intermediates,
            ),
        )
    return surface_evidence, biological_context, a1_draft, a2_draft, None


@dataclass
class _BuildersStageResult:
    outputs: dict[str, Any]
    grade_block: EvidenceGradeBlock
    surface_evidence: SurfaceEvidence
    biological_context: BiologicalContext
    a1_draft: SurfaceEvidenceDraft | None
    a2_draft: BiologicalContextDraft | None
    error: AnnotateResultV2 | None = None


def _run_builders_stage(
    *,
    gene_id: GeneIdentifier,
    dual: DualPlanTrimSelectResult,
    a1_claims: list[EvidenceClaim],
    a2_claims: list[EvidenceClaim],
    client: Anthropic,
    timing: TimingRecorder,
    builder_usage: dict[str, BlockBuilderUsage],
    intermediates: dict[str, Any],
) -> _BuildersStageResult:
    """Steps 2–4 combined: fan-out builders, evidence_grade, and draft validation."""
    outputs = _run_fanout_builders(
        gene_id.hgnc_symbol,
        a1_claims=a1_claims,
        a2_claims=a2_claims,
        client=client,
        timing=timing,
        builder_usage=builder_usage,
    )
    grade_block = _run_evidence_grade_stage(
        gene_id.hgnc_symbol,
        dual=dual,
        a1_claims=a1_claims,
        methods_output=outputs["methods"],
        client=client,
        timing=timing,
        builder_usage=builder_usage,
    )
    surface_evidence, biological_context, a1_draft, a2_draft, draft_err = (
        _assemble_and_validate_drafts(
            gene_id=gene_id,
            dual=dual,
            a1_claims=a1_claims,
            a2_claims=a2_claims,
            outputs=outputs,
            grade_block=grade_block,
            builder_usage=builder_usage,
            timing=timing,
            intermediates=intermediates,
        )
    )
    return _BuildersStageResult(
        outputs=outputs,
        grade_block=grade_block,
        surface_evidence=surface_evidence,
        biological_context=biological_context,
        a1_draft=a1_draft,
        a2_draft=a2_draft,
        error=draft_err,
    )
