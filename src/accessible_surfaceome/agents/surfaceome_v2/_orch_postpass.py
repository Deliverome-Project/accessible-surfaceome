"""Deterministic post-passes for v2 builders, risks, synthesizer output, and evidence."""

from __future__ import annotations

import logging
from typing import Any

from accessible_surfaceome.agents._support.timing import TimingRecorder
from accessible_surfaceome.tools._shared.models import (
    AccessibilityRisks,
    BiologicalContext,
    CoReceptorRequirements,
    DeterministicFeatures,
    ECDSizeAssessment,
    EpitopeMasking,
    Evidence,
    EvidenceClaim,
    HomoOligomerizationPredictionRisk,
    IsoformTopology,
    MethodObservation,
    RestrictedSubdomain,
    RiskSeverity,
    SecretedForm,
    ShedForm,
    classify_ecd_accessibility_class,
)

logger = logging.getLogger(__name__)

_SUBSTANTIAL_CONTEXTUAL_REASONS = {
    "cell_state_induced",
    "lysosomal_exocytosis",
    "tissue_restricted_surface",
    "stable_surface_attachment",
}

_NO_BUCKET_REASONS = {
    "cytoplasmic",
    "nuclear",
    "mitochondrial_internal",
    "endomembrane_resident",
    "nuclear_envelope",
    "inner_leaflet_anchored",
    "secreted_only",
    "pmhc_only_intracellular",
}

_CONTEXTUAL_REASONS = {
    "cell_state_induced",
    "tissue_restricted_surface",
    "lysosomal_exocytosis",
    "dual_localization",
    "stable_surface_attachment",
}

_YES_REASONS = {
    "classical_surface_receptor",
    "gpi_anchored",
    "multipass_with_exposed_loops",
    "extracellular_face_protein",
    "stable_complex_partner",
}

_SURFACE_SIGNAL_RELEVANCES = {
    "direct_surface_accessibility",
    "supports_surface_localization",
}


def _resolve_method_species(
    method: MethodObservation,
    claims_by_id: dict[str, EvidenceClaim],
) -> str:
    """Deterministic species inheritance for a MethodObservation.

    MethodObservation has no `species` field of its own — species lives on
    each cited `EvidenceClaim.assay_context.species`. This helper walks
    the row's `cited_evidence_ids`, collects the species values, and
    returns a single human-readable label following the human-anchored
    rule: if any cited claim is human, the row is human-anchored;
    otherwise return the unique species, or a comma-joined string when
    the cites span multiple non-human species.

    Returns ``"unspecified"`` when no cite resolves or all assay_contexts
    are unspecified.

    This deterministic post-pass replaces an earlier prompt-only rule
    that asked the LLM to "default species from assay_context" — but
    the schema doesn't even have a species field on MethodObservation,
    so the prompt rule had nowhere to land. The species data was
    always in the claims; we just need to read it programmatically.
    """
    species_set: set[str] = set()
    for evid in method.cited_evidence_ids:
        claim = claims_by_id.get(evid)
        if claim is None:
            continue
        s = (claim.assay_context.species or "unspecified").strip()
        if s and s != "unspecified":
            species_set.add(s)
    if not species_set:
        return "unspecified"
    # Human-anchored rule: if any cite is human, the row is human.
    if "human" in species_set:
        return "human"
    # Otherwise return the unique species, or a comma-joined cross-species
    # list (alphabetized for stability).
    if len(species_set) == 1:
        return next(iter(species_set))
    return ", ".join(sorted(species_set))


def _format_methods_summary_for_grade(
    methods: list[MethodObservation],
    claims: list[EvidenceClaim] | None = None,
) -> str:
    """Compact summary of the methods builder's output for the evidence_grade
    builder.

    Returns one line per method: ``method_type | accessibility_relevance |
    species | cited_evidence_ids``. Species is resolved deterministically
    from each cited claim's `assay_context.species` (see
    :func:`_resolve_method_species`). Empty string when no methods were
    emitted.

    ``claims`` is the A1 ledger used to resolve species; when omitted the
    summary falls back to the older shape (no species column) for
    callers that don't have the claim list handy.
    """
    if not methods:
        return ""
    claims_by_id: dict[str, EvidenceClaim] = {}
    if claims:
        claims_by_id = {c.evidence_id: c for c in claims if c.evidence_id}
    lines = []
    for m in methods:
        cites = ", ".join(m.cited_evidence_ids) if m.cited_evidence_ids else "none"
        if claims_by_id:
            species = _resolve_method_species(m, claims_by_id)
            lines.append(
                f"- {m.method_family} / {m.method_subclass} | "
                f"{m.accessibility_relevance} | species: {species} | "
                f"cites: {cites}"
            )
        else:
            lines.append(
                f"- {m.method_family} / {m.method_subclass} | "
                f"{m.accessibility_relevance} | cites: {cites}"
            )
    return "\n".join(lines)


def _secreted_isoform_ids(isoform_topologies: list[IsoformTopology]) -> list[str]:
    """IDs of isoforms that are soluble forms by topology alone.

    A TM-less alternative isoform that still carries a real ECD (≥30 aa) is a
    soluble/secreted species: the membrane anchor is gone but the ectodomain
    is retained (e.g. EGFR's sEGFR isoforms). ``isoform_topologies`` holds
    ONLY the alternative isoforms (the canonical lives in
    ``canonical_topology``), so every entry is non-canonical by construction
    — there is NO ``is_canonical`` field on ``IsoformTopology`` (referencing
    one raised AttributeError and crashed every v2 run; see the regression
    test). Extracted so the secreted-form upgrade is unit-testable without a
    full annotate run."""
    return [
        iso.isoform_id
        for iso in isoform_topologies
        if iso.tm_helix_count == 0 and iso.ecd_length_residues >= 30
    ]


def _homo_oligomerization_severity(stoichiometry: int | None) -> RiskSeverity:
    """Map Schweke cyclic-symmetry order N onto a ``RiskSeverity`` band.

    The synthesizer already weights epitope-masking severity by N (a
    13-mer hides far more surface than a 2-mer); the risk-side chip
    needs the same monotone mapping so the viewer's chip color tracks
    the underlying signal. ``None`` (Schweke didn't reconstruct higher-
    order, or the protein isn't in the positive refset) → ``unknown``.

    Bands (per CLAUDE.md task spec):

    * ``<= 2``  → ``low``      (dimer: relatively little surface hidden)
    * ``3..7``  → ``moderate``
    * ``8..24`` → ``high``     (large complex: substantial surface buried)
    """
    if stoichiometry is None:
        return "unknown"
    if stoichiometry <= 2:
        return "low"
    if stoichiometry <= 7:
        return "moderate"
    return "high"


def _attach_homo_oligomerization_prediction(
    accessibility_risks: AccessibilityRisks,
    deterministic_features: DeterministicFeatures,
) -> AccessibilityRisks:
    """Copy the deterministic Schweke homo-oligomer prediction onto the
    risks block as a structured chip.

    Mirrors :func:`_attach_deterministic_families`: a small,
    orchestrator-only post-pass that lifts a deterministic signal into a
    region the LLM authored, so the viewer can render it next to the
    LLM-emitted ``epitope_masking`` chip without conflating the two.

    Returns a *new* ``AccessibilityRisks`` (via ``model_copy``); the
    input is left untouched. Severity is derived deterministically from
    ``stoichiometry`` (see :func:`_homo_oligomerization_severity`).
    """
    schweke = deterministic_features.homo_oligomerization
    prediction = HomoOligomerizationPredictionRisk(
        present=schweke.is_homo_oligomer,
        stoichiometry=schweke.stoichiometry,
        severity=_homo_oligomerization_severity(schweke.stoichiometry),
        is_ecd_only=schweke.is_ecd_only,
        source=schweke.source,
    )
    return accessibility_risks.model_copy(
        update={"homo_oligomerization_prediction": prediction}
    )


def _attach_deterministic_ecd_size_assessment(
    accessibility_risks: AccessibilityRisks,
    deterministic_features: DeterministicFeatures,
) -> AccessibilityRisks:
    """Overwrite ``ecd_size_assessment`` with a deterministic classification.

    ``ecd_accessibility_class`` is the **single source of truth** for ECD
    size: it is computed by :func:`classify_ecd_accessibility_class` from the
    deterministic
    ``deterministic_features.canonical_topology.ecd_length_residues`` count and
    overwrites whatever the synthesizer emitted (the synthesizer is no longer
    allowed a literature override). This mirrors
    :func:`_attach_homo_oligomerization_prediction` /
    :func:`_attach_deterministic_families`: an orchestrator-only post-pass that
    replaces an LLM-authored field with a deterministic one.

    Runs *before* the filters-derivation step so ``_derive_filters`` reads the
    deterministic class straight off this block — keeping the
    ``filters.ecd_accessibility_class`` mirror in lock-step (they cannot
    diverge). Returns a *new* ``AccessibilityRisks`` via ``model_copy``.
    """
    ecd_len = deterministic_features.canonical_topology.ecd_length_residues
    ecd_class = classify_ecd_accessibility_class(ecd_len)
    if ecd_len is None:
        rationale = (
            "ECD length unavailable -> none; computed deterministically "
            "from DeepTMHMM topology."
        )
    else:
        if ecd_class == "large":
            band = ">=200"
        elif ecd_class == "moderate":
            band = "60-199"
        elif ecd_class == "small":
            band = "30-59"
        elif ecd_class == "minimal":
            band = "<30"
        else:  # "none"
            band = "==0"
        rationale = (
            f"ECD length {ecd_len} residues ({band}) -> {ecd_class}; "
            "computed deterministically from DeepTMHMM topology."
        )
    assessment = ECDSizeAssessment(
        ecd_accessibility_class=ecd_class,
        rationale=rationale,
        cited_evidence_ids=[],
    )
    return accessibility_risks.model_copy(update={"ecd_size_assessment": assessment})


def _stub_accessibility_risks() -> AccessibilityRisks:
    """All-absent ``AccessibilityRisks`` fallback for the risks-builder miss.

    ``build_risks`` returns ``None`` when its repair loop exhausts; a record
    still needs a risks block to ship. This is the labeled fallback: every
    literature-driven risk ``present=false`` / ``unknown`` with a "no data"
    rationale. The deterministic post-passes (ECD-size class +
    homo-oligomerization chip + the secreted_form topology safety net) still
    run on top of it, so the record carries the deterministic signals even
    when the LLM call failed. Mirrors the all-absent shapes the builder
    itself emits on an empty ledger.
    """
    no_data = "risks builder produced no block; no literature risk call made."
    return AccessibilityRisks(
        co_receptor_requirements=CoReceptorRequirements(
            surface_expression_dependency="unknown",
            evidence_basis="mixed",
            rationale=no_data,
        ),
        shed_form=ShedForm(present=False, severity="unknown", evidence_strength="weak"),
        secreted_form=SecretedForm(
            present=False, severity="unknown", evidence_strength="weak"
        ),
        restricted_subdomain=RestrictedSubdomain(
            present=False,
            domain="unknown",
            severity="unknown",
            evidence_strength="weak",
            rationale=no_data,
        ),
        ecd_size_assessment=ECDSizeAssessment(
            ecd_accessibility_class="none",
            rationale=no_data,
        ),
        epitope_masking=EpitopeMasking(
            mechanism=["none"],
            severity="none",
            evidence_strength="weak",
            rationale=no_data,
        ),
    )


def _demote_multimethod_if_unsupported(
    grade: str, methods: list[MethodObservation]
) -> str:
    """Reconcile ``direct_multi_method`` against the methods that back it.

    ``direct_multi_method`` requires BOTH ≥2 ``direct_surface_accessibility``
    method rows AND those rows citing ≥2 distinct sources — the exact rule the
    ``SurfaceEvidence`` cardinality validator enforces. When the grade is
    ``direct_multi_method`` but either bar is unmet (1 direct row, or ≥2 rows
    that all cite the same source), this returns ``direct_single_method`` so the
    orchestrator can demote in-process. Otherwise the validator raises at
    ``SurfaceEvidence`` construction, the ``ValidationError`` bubbles out of the
    Modal worker, and the **whole gene is retried** (~$1.5 of re-spend) — or
    hard-fails if the model keeps over-grading.

    Returns the grade unchanged for any other grade, and (deliberately) does NOT
    demote when there are **zero** direct rows — ``direct_single_method`` itself
    requires ≥1, so that case is left to the re-LLM retry in ``_annotate``.
    """
    if grade != "direct_multi_method":
        return grade
    direct = [
        m
        for m in methods
        if getattr(m, "accessibility_relevance", None) == "direct_surface_accessibility"
    ]
    sources = {
        eid for m in direct for eid in (getattr(m, "cited_evidence_ids", None) or [])
    }
    if direct and (len(direct) < 2 or len(sources) < 2):
        return "direct_single_method"
    return grade


def _apply_state_and_secreted_postpasses(
    synth_draft: Any,
    *,
    biological_context: BiologicalContext,
    methods: list[MethodObservation],
    evidence_grade: str,
) -> Any:
    """Steps 5.65, 5.68, 5.685, 5.69: state-dependence & secreted-form coherence."""
    # Step 5.65: state_dependence bump when biological_context shows state induction.
    has_state_induction = any(
        getattr(m, "direction", None) == "increases"
        for m in (biological_context.accessibility_modulation or [])
    )
    if synth_draft.executive_summary.state_dependence == "low" and has_state_induction:
        logger.info(
            "v2 orchestrator: bumping state_dependence low → moderate "
            "(biological_context.accessibility_modulation has "
            "direction='increases' rows; surface form is state-induced)"
        )
        synth_draft = synth_draft.model_copy(
            update={
                "executive_summary": synth_draft.executive_summary.model_copy(
                    update={"state_dependence": "moderate"}
                )
            }
        )

    # Step 5.68: demote uncorroborated secreted_form=True to False.
    risks = synth_draft.accessibility_risks
    if risks and risks.secreted_form and risks.secreted_form.present:
        sf = risks.secreted_form
        has_cites = bool(sf.cited_evidence_ids)
        has_secretory_dual = any(
            "secret" in (d.compartment or "").lower()
            for d in (
                biological_context.subcellular_localization.dual_localization
                if biological_context and biological_context.subcellular_localization
                else []
            )
        )
        has_fractionation_method = any(
            m.accessibility_relevance == "supports_membrane_association"
            for m in methods
        )
        if not (has_cites or has_secretory_dual or has_fractionation_method):
            logger.info(
                "v2 orchestrator: demoting accessibility_risks.secreted_form "
                "present=True → False (no cites + no secretory "
                "dual_localization + no fractionation method — risks "
                "builder set the flag without corroboration)"
            )
            new_sf = sf.model_copy(update={"present": False, "severity": "low"})
            synth_draft = synth_draft.model_copy(
                update={
                    "accessibility_risks": risks.model_copy(
                        update={"secreted_form": new_sf}
                    )
                }
            )

    # Step 5.685: force state_dependence='unclear' when surface_accessibility='no'.
    if (
        synth_draft.executive_summary.surface_accessibility == "no"
        and synth_draft.executive_summary.state_dependence != "unclear"
    ):
        logger.info(
            "v2 orchestrator: forcing state_dependence %r → 'unclear' "
            "(surface_accessibility=no; no surface fraction to state-modulate)",
            synth_draft.executive_summary.state_dependence,
        )
        synth_draft = synth_draft.model_copy(
            update={
                "executive_summary": synth_draft.executive_summary.model_copy(
                    update={"state_dependence": "unclear"}
                )
            }
        )

    # Step 5.69: surface_accessibility floor when state-conditional + substantial reason.
    if (
        synth_draft.executive_summary.surface_accessibility == "low"
        and synth_draft.executive_summary.state_dependence in ("moderate", "high")
        and synth_draft.executive_summary.surface_call_reason
        in _SUBSTANTIAL_CONTEXTUAL_REASONS
        and evidence_grade != "weak"
    ):
        logger.info(
            "v2 orchestrator: bumping surface_accessibility low → "
            "moderate (state_dependence=%r + surface_call_reason=%r: "
            "substantial state-induced surface pool, low contradicts "
            "the record)",
            synth_draft.executive_summary.state_dependence,
            synth_draft.executive_summary.surface_call_reason,
        )
        synth_draft = synth_draft.model_copy(
            update={
                "executive_summary": synth_draft.executive_summary.model_copy(
                    update={"surface_accessibility": "moderate"}
                )
            }
        )
    return synth_draft


def _apply_reason_and_sa_postpasses(
    synth_draft: Any,
    *,
    methods: list[MethodObservation],
    a1_claims: list[EvidenceClaim],
) -> Any:
    """Steps 5.7 & 5.75: NO-bucket reason override and sa-magnitude ↔ reason consistency."""
    claims_by_id = {c.evidence_id: c for c in a1_claims if c.evidence_id}

    def _has_supporting_cite(method: MethodObservation) -> bool:
        for cid in method.cited_evidence_ids or []:
            claim = claims_by_id.get(cid)
            if claim is not None and claim.direction == "supports":
                return True
        return False

    supporting_signal_methods = [
        m
        for m in methods
        if m.accessibility_relevance in _SURFACE_SIGNAL_RELEVANCES
        and _has_supporting_cite(m)
    ]
    current_reason = synth_draft.executive_summary.surface_call_reason
    if current_reason in _NO_BUCKET_REASONS and supporting_signal_methods:
        new_reason = (
            "dual_localization"
            if current_reason == "endomembrane_resident"
            and any(
                m.accessibility_relevance == "supports_surface_localization"
                for m in supporting_signal_methods
            )
            else "cell_state_induced"
        )
        logger.info(
            "v2 orchestrator: overriding surface_call_reason %r → %r "
            "(methods has %d supporting-cite surface-signal row(s); "
            "NO-bucket reason contradicts the record's own evidence)",
            current_reason,
            new_reason,
            len(supporting_signal_methods),
        )
        synth_draft = synth_draft.model_copy(
            update={
                "executive_summary": synth_draft.executive_summary.model_copy(
                    update={"surface_call_reason": new_reason}
                )
            }
        )

    reason = synth_draft.executive_summary.surface_call_reason
    sa = synth_draft.executive_summary.surface_accessibility
    new_sa = sa
    if reason in _NO_BUCKET_REASONS and sa != "no":
        new_sa = "no"
    elif reason in _CONTEXTUAL_REASONS and sa == "no":
        new_sa = "low"
    elif reason in _YES_REASONS and sa in ("no", "low"):
        new_sa = "moderate"
    if new_sa != sa:
        logger.info(
            "v2 orchestrator: forcing surface_accessibility %r → %r "
            "(reason=%r requires consistent bucket; the two axes were "
            "mismatched in the synth output)",
            sa,
            new_sa,
            reason,
        )
        synth_draft = synth_draft.model_copy(
            update={
                "executive_summary": synth_draft.executive_summary.model_copy(
                    update={"surface_accessibility": new_sa}
                )
            }
        )
        if (
            new_sa == "no"
            and synth_draft.executive_summary.state_dependence != "unclear"
        ):
            logger.info(
                "v2 orchestrator: cascading state_dependence → 'unclear' "
                "after sa forced to 'no'"
            )
            synth_draft = synth_draft.model_copy(
                update={
                    "executive_summary": synth_draft.executive_summary.model_copy(
                        update={"state_dependence": "unclear"}
                    )
                }
            )
    return synth_draft


def _mark_cross_planner_duplicates(
    evidence: list[Evidence], timing: TimingRecorder
) -> None:
    """Step 6.25: mark cross-planner duplicate Evidence entries via ``duplicate_of``."""
    with timing.step("evidence_dedup", phase="post"):
        clusters: dict[tuple[str, str], list[int]] = {}
        for i, ev in enumerate(evidence):
            if not ev.spans:
                continue
            first = ev.spans[0]
            src = (first.source.source_id or "").strip()
            qsha = (first.quote_sha256 or "").strip()
            if not src or not qsha:
                continue
            clusters.setdefault((src, qsha), []).append(i)
        n_dups = 0
        n_clusters_with_dups = 0
        for indices in clusters.values():
            if len(indices) < 2:
                continue
            n_clusters_with_dups += 1
            canonical_i = min(indices, key=lambda j: evidence[j].evidence_id)
            canonical_id = evidence[canonical_i].evidence_id
            for j in indices:
                if j == canonical_i:
                    continue
                evidence[j].duplicate_of = canonical_id
                n_dups += 1
        if n_dups > 0:
            logger.info(
                "evidence_dedup: %d duplicate(s) marked across %d cluster(s) "
                "(viewer collapses; citations still resolve)",
                n_dups,
                n_clusters_with_dups,
            )
