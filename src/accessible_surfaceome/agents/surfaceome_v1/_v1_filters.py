"""Deterministic filter derivation and executive-summary scrubbing helpers.

Extracted from :mod:`accessible_surfaceome.agents.surfaceome_v1.orchestrator`
to keep the module under the file/function size ratchets. All symbols are
re-exported from ``surfaceome_v1.orchestrator`` for backward compatibility.
"""

from __future__ import annotations

import logging
from typing import Any

from accessible_surfaceome.tools._shared.models import (
    AccessibilityRisks,
    BiologicalContext,
    DeterministicFeatures,
    Evidence,
    EvidenceDensity,
    ExecutiveSummary,
    Filters,
    IdentifierBundle,
    InductionTrigger,
    SurfaceEvidence,
    SynthesizerLLMFilters,
)

logger = logging.getLogger(__name__)

_SURFACE_TIERS = frozenset(
    {
        "direct_surface_accessibility",
        "supports_surface_localization",
    }
)
_OE_SYSTEMS = frozenset({"overexpression", "mixed"})
_TUMOR_CTX = frozenset({"tumor", "tumor_adjacent"})
_PRESENT_LEVELS = frozenset({"high", "moderate", "low", "mixed", "unknown"})
_LIVE_CELL_FAMILIES = frozenset(
    {"flow_cytometry", "biotinylation", "proximity_labeling"}
)
_ENDOG_SYSTEMS = frozenset({"endogenous", "mixed"})

_TRIGGER_BUCKET: dict[str, InductionTrigger] = {
    "oncogenic_transformation": "oncogenic",
    "immune_activation": "immune",
    "antigen_stimulation": "immune",
    "cytokine_stimulation": "immune",
    "ER_stress": "stress_hypoxia",
    "heat_shock": "stress_hypoxia",
    "oxidative_stress": "stress_hypoxia",
    "DNA_damage_response": "stress_hypoxia",
    "hypoxia": "stress_hypoxia",
    "nutrient_deprivation": "stress_hypoxia",
    "hyperthermia": "stress_hypoxia",
    "mechanical_stress": "stress_hypoxia",
    "apoptosis": "cell_death",
    "necroptosis": "cell_death",
    "infection_viral": "infection",
    "infection_bacterial": "infection",
    "other": "other",
    "unknown": "other",
}

_TRIGGER_PRIORITY: tuple[InductionTrigger, ...] = (
    "oncogenic",
    "immune",
    "stress_hypoxia",
    "cell_death",
    "infection",
    "other",
)


def _evidence_density(n: int) -> EvidenceDensity:
    """Bucket evidence count into the ``Filters.evidence_density`` enum.

    Doc spec: ``≥30 → high, ≥10 → moderate, else → low``.
    """
    if n >= 30:
        return "high"
    if n >= 10:
        return "moderate"
    return "low"


def _count_unique_papers(evidence: list[Evidence] | None) -> int | None:
    """Count distinct papers in an evidence list.

    Returns ``None`` only when ``evidence is None``; empty/spanless input
    returns ``0``.
    """
    if evidence is None:
        return None
    ids: set[str] = set()
    for ev in evidence:
        for span in getattr(ev, "spans", None) or []:
            src = getattr(span, "source", None)
            sid = getattr(src, "source_id", None) if src else None
            if sid:
                ids.add(sid)
    return len(ids)


def scrub_headline_risks(
    executive_summary: ExecutiveSummary,
    accessibility_risks: AccessibilityRisks,
) -> ExecutiveSummary:
    """Drop ``headline_risks`` entries whose structured field disagrees."""
    risks = list(executive_summary.headline_risks)
    dropped: list[str] = []

    em_sev = accessibility_risks.epitope_masking.severity
    if "epitope_masked" in risks and em_sev in ("none", "low"):
        dropped.append("epitope_masked")

    if "shed_form" in risks and not accessibility_risks.shed_form.present:
        dropped.append("shed_form")

    if "secreted_form" in risks and not accessibility_risks.secreted_form.present:
        dropped.append("secreted_form")

    cr_dep = accessibility_risks.co_receptor_requirements.surface_expression_dependency
    if "co_receptor" in risks and cr_dep != "required":
        dropped.append("co_receptor")

    if not dropped:
        return executive_summary
    cleaned = [r for r in risks if r not in dropped]
    logger.info(
        "scrubbed headline_risks (no structured backing): dropped=%s; kept=%s",
        dropped,
        cleaned,
    )
    return executive_summary.model_copy(update={"headline_risks": cleaned})


def _attach_deterministic_families(
    executive_summary: ExecutiveSummary,
    bundle: IdentifierBundle,
) -> ExecutiveSummary:
    """Inject the deterministic, curator-assigned family tags onto the summary."""
    return executive_summary.model_copy(
        update={
            "hgnc_gene_groups": list(bundle.hgnc_gene_groups),
            "uniprot_family": bundle.uniprot_family,
        }
    )


def _compute_oe_surface_signal(surface_evidence: SurfaceEvidence) -> tuple[bool, str]:
    """Derive ``overexpression_surface_localization_observed`` and its rationale."""
    oe_methods = [
        m
        for m in surface_evidence.methods
        if m.expression_system in _OE_SYSTEMS
        and m.accessibility_relevance in _SURFACE_TIERS
    ]
    if not oe_methods:
        return (
            False,
            "No method observation pairs an overexpression/mixed expression "
            "system with a direct or supportive surface-accessibility readout.",
        )
    oe_cites = sorted(
        {
            cid
            for m in oe_methods
            for cid in (
                m.overexpression.cited_evidence_ids
                if (m.overexpression and m.overexpression.cited_evidence_ids)
                else m.cited_evidence_ids
            )
        }
    )
    rationale = (
        f"{len(oe_methods)} method observation(s) pair an "
        "overexpression/mixed expression system with a "
        "surface-localization readout"
        + (f" (cites {', '.join(oe_cites)})" if oe_cites else "")
        + "."
    )
    return True, rationale


def _compute_induction_trigger(
    biological_context: BiologicalContext,
) -> InductionTrigger:
    """Dominant stimulus bucket across ``accessibility_modulation`` rows."""
    buckets = {
        _TRIGGER_BUCKET.get(m.cell_state_trigger, "other")
        for m in biological_context.accessibility_modulation
        if m.cell_state_trigger is not None
    }
    for bucket in _TRIGGER_PRIORITY:
        if bucket in buckets:
            return bucket
    return "none"


def _canonical_species_identity(entries: list[Any]) -> float | None:
    for entry in entries:
        if entry.is_canonical:
            return entry.ecd_pct_identity_to_human_canonical
    return None


def _derive_filters(
    *,
    executive_summary: ExecutiveSummary,
    surface_evidence: SurfaceEvidence,
    biological_context: BiologicalContext,
    accessibility_risks: AccessibilityRisks,
    filters_llm: SynthesizerLLMFilters,
    deterministic_features: DeterministicFeatures,
    n_evidence: int,
    evidence: list[Evidence] | None = None,
    n_papers_found: int | None = None,
) -> Filters:
    """Build the 17-field top-level ``Filters`` from B's blocks + deterministic side."""
    canon = deterministic_features.canonical_topology
    has_restricted = accessibility_risks.restricted_subdomain.present

    paralog_ids = [
        p.ecd_pct_identity
        for p in deterministic_features.paralogs
        if p.ecd_pct_identity is not None
    ]
    max_paralog = max(paralog_ids) if paralog_ids else None

    n_supporting_hi = sum(
        1
        for s in surface_evidence.claim_stances
        if s.stance == "supports_surface" and s.weight == "high"
    )
    n_contradicting_hi = sum(
        1
        for s in surface_evidence.claim_stances
        if s.stance == "contradicts_surface" and s.weight == "high"
    )

    oe_surface_observed, oe_rationale = _compute_oe_surface_signal(surface_evidence)
    low_endog = filters_llm.expression_level in ("low", "absent") or (
        filters_llm.expression_level == "moderate"
        and filters_llm.expression_breadth == "restricted"
    )
    tumor_associated = any(
        t.disease_context in _TUMOR_CTX and t.present in _PRESENT_LEVELS
        for t in biological_context.expression
    )
    induction_trigger = _compute_induction_trigger(biological_context)
    has_live_cell_surface_evidence = any(
        m.method_family in _LIVE_CELL_FAMILIES
        and m.accessibility_relevance == "direct_surface_accessibility"
        and m.expression_system in _ENDOG_SYSTEMS
        for m in surface_evidence.methods
    )

    return Filters(
        surface_accessibility=executive_summary.surface_accessibility,
        confidence=executive_summary.confidence,
        subcategory=executive_summary.subcategory,
        state_dependence=executive_summary.state_dependence,
        surface_call_reason=executive_summary.surface_call_reason,
        llm_family=executive_summary.llm_family,
        evidence_grade=surface_evidence.evidence_grade,
        ecd_accessibility_class=accessibility_risks.ecd_size_assessment.ecd_accessibility_class,
        evidence_density=_evidence_density(n_evidence),
        n_papers_selected=_count_unique_papers(evidence),
        n_papers_found=n_papers_found,
        expression_level=filters_llm.expression_level,
        expression_breadth=filters_llm.expression_breadth,
        surface_specificity=filters_llm.surface_specificity,
        has_shed_form=accessibility_risks.shed_form.present,
        has_secreted_form=accessibility_risks.secreted_form.present,
        requires_coreceptor_for_expression=(
            accessibility_risks.co_receptor_requirements.surface_expression_dependency
            == "required"
        ),
        co_receptor_dependency=(
            accessibility_risks.co_receptor_requirements.surface_expression_dependency
        ),
        has_epitope_masking=accessibility_risks.epitope_masking.severity
        in ("high", "moderate"),
        has_restricted_subdomain=has_restricted,
        max_paralog_ecd_pct_identity=max_paralog,
        mouse_ortholog_ecd_pct_identity=_canonical_species_identity(
            deterministic_features.orthologs.mouse
        ),
        cyno_ortholog_ecd_pct_identity=_canonical_species_identity(
            deterministic_features.orthologs.cynomolgus
        ),
        n_term_extracellular=canon.n_terminal_orientation == "extracellular",
        c_term_extracellular=canon.c_terminal_orientation == "extracellular",
        low_endogenous_expression=low_endog,
        has_known_ligand=filters_llm.has_known_ligand,
        n_supporting_claims_high_weight=n_supporting_hi,
        n_contradicting_claims_high_weight=n_contradicting_hi,
        overexpression_surface_localization_observed=oe_surface_observed,
        tumor_associated=tumor_associated,
        induction_trigger=induction_trigger,
        has_live_cell_surface_evidence=has_live_cell_surface_evidence,
        expression_level_rationale=filters_llm.expression_level_rationale,
        expression_breadth_rationale=filters_llm.expression_breadth_rationale,
        surface_specificity_rationale=filters_llm.surface_specificity_rationale,
        has_known_ligand_rationale=filters_llm.has_known_ligand_rationale,
        low_endogenous_expression_rationale=filters_llm.expression_level_rationale,
        overexpression_surface_localization_observed_rationale=oe_rationale,
    )
