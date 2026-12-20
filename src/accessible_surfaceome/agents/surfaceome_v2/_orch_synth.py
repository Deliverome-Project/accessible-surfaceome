"""Deterministic features, risks, synthesizer, promotion, and record assembly for v2."""

from __future__ import annotations

import logging
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from anthropic import Anthropic

from accessible_surfaceome._version_guard import PROMPT_CORPUS_VERSION
from accessible_surfaceome.agents._support.evidence_promotion import promote_claim
from accessible_surfaceome.agents._support.pricing import UsageRecord
from accessible_surfaceome.agents._support.timing import TimingRecorder
from accessible_surfaceome.agents.plan_trim_select import DualPlanTrimSelectResult
from accessible_surfaceome.agents.plan_trim_select.runner import (
    _summarize_triage_for_planner,
)
from accessible_surfaceome.agents.surfaceome_synthesizer.runner import (
    BResult,
    _summarize_deterministic_for_synthesizer,
    run_synthesizer_with_drafts,
)
from accessible_surfaceome.agents.surfaceome_v1.orchestrator import (
    _derive_filters,
    _load_triage_record,
    _stub_deterministic_features,
)
from accessible_surfaceome.agents.surfaceome_v2._orch_builders import (
    _BuildersStageResult,
    _snapshot_builder_usage,
)
from accessible_surfaceome.agents.surfaceome_v2._orch_postpass import (
    _attach_deterministic_ecd_size_assessment,
    _attach_homo_oligomerization_prediction,
    _mark_cross_planner_duplicates,
    _apply_reason_and_sa_postpasses,
    _apply_state_and_secreted_postpasses,
    _stub_accessibility_risks,
)
from accessible_surfaceome.agents.surfaceome_v2._orch_types import (
    AGENT_MODEL,
    AnnotateResultV2,
    BlockBuilderUsage,
    SCHEMA_VERSION_LITERAL,
    _build_search_log,
    _count_blocks,
    _max_or_none,
    _synthetic_source_store,
    _triage_signal_and_reasoning_from_record,
)
from accessible_surfaceome.agents.surfaceome_v2.builders import build_risks
from accessible_surfaceome.paths import DATA_DIR
from accessible_surfaceome.tools._shared.failure_modes import FailureMode
from accessible_surfaceome.tools._shared.models import (
    AccessibilityRisks,
    BiologicalContext,
    DeterministicFeatures,
    Evidence,
    EvidenceClaim,
    Filters,
    GeneIdentifier,
    SurfaceEvidence,
    SurfaceomeRecord,
)

logger = logging.getLogger(__name__)

_MAX_COST_USD = 7.0


def _fetch_deterministic_features(
    uniprot_acc: str, timing: TimingRecorder
) -> DeterministicFeatures:
    """Step 4.5: fetch DeterministicFeatures from public D1 with stub fallback."""
    with timing.step("deterministic_features", phase="post"):
        try:
            from accessible_surfaceome.agents.surfaceome_v1.d1_deterministic import (
                fetch_deterministic_features,
            )

            return fetch_deterministic_features(uniprot_acc)
        except Exception as exc:  # noqa: BLE001 — keep the run going if D1 is down
            logger.warning(
                "DeterministicFeatures D1 fetch failed for %s (%s); using stub",
                uniprot_acc,
                exc,
            )
            return _stub_deterministic_features(uniprot_acc)


def _run_risks_stage(
    *,
    gene_symbol: str,
    a1_claims: list[EvidenceClaim],
    a2_claims: list[EvidenceClaim],
    det_features: DeterministicFeatures,
    primary_compartment: str | None = None,
    client: Anthropic,
    timing: TimingRecorder,
    builder_usage: dict[str, BlockBuilderUsage],
    intermediates: dict[str, Any],
) -> AccessibilityRisks:
    """Steps 4.6 & 4.7: run cross-focus risks builder + deterministic risk post-passes."""
    with timing.step("risks_builder", phase="builders_risks", model=AGENT_MODEL) as rh:
        risks_records: list[UsageRecord] = []
        risks_meta: dict[str, Any] = {}
        risks_context: dict[str, Any] = {
            "gene": gene_symbol,
            "deterministic_features": det_features,
        }
        if primary_compartment:
            risks_context["primary_compartment"] = primary_compartment
        risks_block = build_risks(
            a1_claims + a2_claims,
            client=client,
            usage_sink=risks_records,
            context=risks_context,
            meta_sink=risks_meta,
        )
        rh.set_usage(risks_records, model=AGENT_MODEL)
    builder_usage["risks_builder"] = BlockBuilderUsage(
        label="risks_builder",
        records=risks_records,
        n_repair_attempts=int(risks_meta.get("n_repair_attempts", 0) or 0),
        validation_error=risks_meta.get("validation_error"),
    )
    if risks_block is None:
        logger.warning(
            "risks_builder returned None for %s; using all-absent stub",
            gene_symbol,
        )
        risks_block = _stub_accessibility_risks()

    from accessible_surfaceome.agents.surfaceome_v2.secreted_form_postpass import (
        apply_secreted_form_post_pass,
    )

    canonical_risks = _attach_deterministic_ecd_size_assessment(
        _attach_homo_oligomerization_prediction(risks_block, det_features),
        det_features,
    )
    apply_secreted_form_post_pass(
        accessibility_risks=canonical_risks,
        deterministic_features=det_features,
    )
    intermediates["risks_builder"] = (
        risks_block.model_dump(mode="json") if risks_block is not None else None
    )
    intermediates["canonical_risks"] = canonical_risks.model_dump(mode="json")
    intermediates["deterministic_features"] = det_features.model_dump(mode="json")
    return canonical_risks


def _run_synthesizer_step(
    *,
    gene_id: GeneIdentifier,
    dual: DualPlanTrimSelectResult,
    a1_claims: list[EvidenceClaim],
    a2_claims: list[EvidenceClaim],
    builders: _BuildersStageResult,
    det_features: DeterministicFeatures,
    canonical_risks: AccessibilityRisks,
    synth_feedback: str | None,
    client: Anthropic,
    timing: TimingRecorder,
    builder_usage: dict[str, BlockBuilderUsage],
    intermediates: dict[str, Any],
) -> tuple[BResult, Any, AnnotateResultV2 | None]:
    """Step 5: invoke synthesizer, snapshot intermediates, enforce cost & draft guards."""
    assert dual.bundle is not None
    assert builders.a1_draft is not None and builders.a2_draft is not None
    a1_draft, a2_draft = builders.a1_draft, builders.a2_draft
    surface_evidence, biological_context = (
        builders.surface_evidence,
        builders.biological_context,
    )
    with timing.step(
        "synthesizer",
        phase="synthesizer",
        n_items=len(a1_claims) + len(a2_claims),
        model=AGENT_MODEL,
    ) as h:
        triage_record = _load_triage_record(gene_id.hgnc_symbol)
        triage_summary_json = (
            _summarize_triage_for_planner(triage_record)
            if triage_record is not None
            else None
        )
        deterministic_summary_json = _summarize_deterministic_for_synthesizer(
            det_features,
            hgnc_gene_groups=list(dual.bundle.hgnc_gene_groups),
            uniprot_family=dual.bundle.uniprot_family,
        )
        b = run_synthesizer_with_drafts(
            gene_id.hgnc_symbol,
            a1_draft=a1_draft,
            a2_draft=a2_draft,
            client=client,
            triage_summary_json=triage_summary_json,
            deterministic_summary_json=deterministic_summary_json,
            accessibility_risks=canonical_risks,
            external_feedback=synth_feedback,
        )
        h.model = b.usage.model
        synth_rec = UsageRecord(
            input_tokens=b.usage.input_tokens,
            output_tokens=b.usage.output_tokens,
            cache_creation_input_tokens=b.usage.cache_creation_input_tokens,
            cache_read_input_tokens=b.usage.cache_read_input_tokens,
            cost_usd=b.usage.cost_usd,
        )
        h.set_usage([synth_rec], model=b.usage.model)

    intermediates["synthesizer"] = {
        "raw_json": b.raw_json,
        "validation_error": b.validation_error,
        "n_repair_attempts": b.n_repair_attempts,
        "draft": b.draft.model_dump(mode="json") if b.draft is not None else None,
    }
    intermediates["builder_usage"] = _snapshot_builder_usage(builder_usage)
    try:
        intermediates["bundle"] = dual.bundle.model_dump(mode="json")
    except Exception:  # noqa: BLE001
        intermediates["bundle"] = None
    intermediates["triage_summary_json"] = triage_summary_json
    prov = triage_record.provenance if triage_record is not None else None
    intermediates["triage_run_id"] = prov.run_id if prov is not None else None
    intermediates["triage_model"] = prov.model if prov is not None else None
    intermediates["triage_prompt_variant"] = (
        prov.prompt_variant if prov is not None else None
    )
    intermediates["cost_total_usd"] = (
        (dual.total_cost_usd if dual is not None else 0.0)
        + sum(u.cost_usd for u in builder_usage.values())
        + (b.usage.cost_usd if b is not None else 0.0)
    )
    intermediates["cost_per_pipeline"] = {
        "plan_trim_select": dual.total_cost_usd if dual is not None else 0.0,
        "builders": sum(u.cost_usd for u in builder_usage.values()),
        "synthesizer": b.usage.cost_usd if b is not None else 0.0,
    }
    intermediates["timing"] = [t.as_dict() for t in list(timing.entries)]

    if intermediates["cost_total_usd"] > _MAX_COST_USD:
        logger.warning(
            "v2 orchestrator: per-gene cost ceiling exceeded for %s: "
            "$%.2f > $%.2f. Aborting before record assembly.",
            gene_id.hgnc_symbol,
            intermediates["cost_total_usd"],
            _MAX_COST_USD,
        )
        return (
            b,
            triage_record,
            AnnotateResultV2(
                gene=gene_id.hgnc_symbol,
                record=None,
                dual=dual,
                synthesizer=b,
                blocks_used=_count_blocks(surface_evidence, biological_context),
                builder_usage=builder_usage,
                error=(
                    f"per-gene cost ceiling exceeded: "
                    f"${intermediates['cost_total_usd']:.2f} > ${_MAX_COST_USD:.2f}"
                ),
                failure_mode="cost_ceiling_total",
                timing=list(timing.entries),
                intermediates=intermediates,
            ),
        )

    if b.draft is None:
        mode: FailureMode = (
            "validation_failed"
            if b.validation_error is not None
            else "synth_draft_missing"
        )
        return (
            b,
            triage_record,
            AnnotateResultV2(
                gene=gene_id.hgnc_symbol,
                record=None,
                dual=dual,
                synthesizer=b,
                blocks_used=_count_blocks(surface_evidence, biological_context),
                builder_usage=builder_usage,
                error=f"synthesizer returned no valid draft: {b.validation_error}",
                failure_mode=mode,
                timing=list(timing.entries),
                intermediates=intermediates,
            ),
        )
    return b, triage_record, None


def _promote_and_derive_filters(
    *,
    dual: DualPlanTrimSelectResult,
    a1_claims: list[EvidenceClaim],
    a2_claims: list[EvidenceClaim],
    synth_draft: Any,
    surface_evidence: SurfaceEvidence,
    biological_context: BiologicalContext,
    det_features: DeterministicFeatures,
    timing: TimingRecorder,
) -> tuple[list[Evidence], Filters]:
    """Steps 6, 6.25, 6.5, and 8: promote claims, dedup, species post-pass, derive filters."""
    merged_claims = a1_claims + a2_claims
    with timing.step(
        "evidence_promotion",
        phase="post",
        n_items=len(merged_claims),
    ):
        source_store = _synthetic_source_store(merged_claims)
        evidence: list[Evidence] = [
            promote_claim(c, store=source_store) for c in merged_claims
        ]

    _mark_cross_planner_duplicates(evidence, timing)

    with timing.step("species_post_pass", phase="post"):
        from accessible_surfaceome.agents.surfaceome_v2.species_postpass import (
            apply_species_post_pass,
        )

        apply_species_post_pass(
            biological_context=biological_context,
            surface_evidence=surface_evidence,
            evidence=evidence,
        )

    with timing.step(
        "filters_derivation",
        phase="post",
        n_items=len(evidence),
    ):
        filters = _derive_filters(
            executive_summary=synth_draft.executive_summary,
            surface_evidence=surface_evidence,
            biological_context=biological_context,
            accessibility_risks=synth_draft.accessibility_risks,
            filters_llm=synth_draft.filters_llm,
            deterministic_features=det_features,
            n_evidence=len(evidence),
            evidence=evidence,
            n_papers_found=_max_or_none(
                getattr(dual.a1, "n_papers_discovered", None),
                getattr(dual.a2, "n_papers_discovered", None),
            ),
        )
    return evidence, filters


def _build_surfaceome_record(
    *,
    gene_id: GeneIdentifier,
    dual: DualPlanTrimSelectResult,
    triage_record: Any,
    synth_draft: Any,
    filters: Filters,
    surface_evidence: SurfaceEvidence,
    biological_context: BiologicalContext,
    det_features: DeterministicFeatures,
    evidence: list[Evidence],
) -> SurfaceomeRecord:
    """Step 9: construct and validate the final ``SurfaceomeRecord``."""
    triage_signal_value, triage_reasoning_value = (
        _triage_signal_and_reasoning_from_record(triage_record)
    )
    return SurfaceomeRecord(
        schema_version=SCHEMA_VERSION_LITERAL,
        prompt_corpus_version=PROMPT_CORPUS_VERSION,
        gene=gene_id,
        triage_signal=triage_signal_value,
        triage_reasoning=triage_reasoning_value,
        executive_summary=synth_draft.executive_summary,
        filters=filters,
        surface_evidence=surface_evidence,
        biological_context=biological_context,
        deterministic_features=det_features,
        accessibility_risks=synth_draft.accessibility_risks,
        evidence=evidence,
        search_log=_build_search_log(dual),
        evidence_count=len(evidence),
        primary_evidence_count=sum(1 for e in evidence if e.evidence_tier == "primary"),
        secondary_evidence_count=sum(
            1 for e in evidence if e.evidence_tier == "secondary"
        ),
        confidence=synth_draft.confidence,
        confidence_reasoning=synth_draft.confidence_reasoning,
        model_path=AGENT_MODEL,
        record_generated_at=datetime.now(UTC),
    )


def _persist_record_if_requested(
    record: SurfaceomeRecord, gene_symbol: str, *, persist: bool
) -> Path | None:
    if not persist:
        return None
    annotation_path = DATA_DIR / "annotations" / f"{gene_symbol}.json"
    annotation_path.parent.mkdir(parents=True, exist_ok=True)
    annotation_path.write_text(record.model_dump_json(indent=2))
    return annotation_path


def _postpass_and_build_record(
    *,
    gene_id: GeneIdentifier,
    dual: DualPlanTrimSelectResult,
    triage_record: Any,
    synth_draft: Any,
    a1_claims: list[EvidenceClaim],
    a2_claims: list[EvidenceClaim],
    builders: _BuildersStageResult,
    det_features: DeterministicFeatures,
    timing: TimingRecorder,
) -> SurfaceomeRecord:
    """Steps 5.65–9: coherence post-passes, evidence promotion, filters, record build."""
    methods = builders.outputs["methods"]
    evidence_grade = builders.grade_block.evidence_grade
    surface_evidence = builders.surface_evidence
    biological_context = builders.biological_context
    synth_draft = _apply_state_and_secreted_postpasses(
        synth_draft,
        biological_context=biological_context,
        methods=methods,
        evidence_grade=evidence_grade,
    )
    synth_draft = _apply_reason_and_sa_postpasses(
        synth_draft, methods=methods, a1_claims=a1_claims
    )
    from accessible_surfaceome.agents.surfaceome_v2.secreted_form_postpass import (
        reconcile_secreted_only_shed_form,
    )

    synth_draft = reconcile_secreted_only_shed_form(synth_draft, det_features)
    evidence, filters = _promote_and_derive_filters(
        dual=dual,
        a1_claims=a1_claims,
        a2_claims=a2_claims,
        synth_draft=synth_draft,
        surface_evidence=surface_evidence,
        biological_context=biological_context,
        det_features=det_features,
        timing=timing,
    )
    return _build_surfaceome_record(
        gene_id=gene_id,
        dual=dual,
        triage_record=triage_record,
        synth_draft=synth_draft,
        filters=filters,
        surface_evidence=surface_evidence,
        biological_context=biological_context,
        det_features=det_features,
        evidence=evidence,
    )
