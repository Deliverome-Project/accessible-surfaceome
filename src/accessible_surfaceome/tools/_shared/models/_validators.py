"""Cross-block coherence and triage-signal consistency validators."""

from __future__ import annotations


from ._surface_evidence import MethodObservation
from ._biological_context import SubcellularLocalization
from ._risks import AccessibilityRisks, SecretedForm, ShedForm

# ---- triage_signal ↔ surface_accessibility consistency --------------------

# Cross-agent coherence: when the triage verdict and the deep-dive
# ``surface_accessibility`` class point in OPPOSITE directions, that is a
# disagreement the LLM must justify in ``confidence_reasoning``. We don't
# hard-reject the disagreement (the deep-dive can legitimately overturn
# triage) — we require the record to carry an explanation. The synthesizer
# prompt promises ANY cross-agent disagreement is gated, so we enumerate
# every opposing (triage, accessibility) pair rather than only the strongest
# one (the historical ``unlikely``↔``high`` case).
#
# "Opposing" = the two agents lean to opposite ends of the accessibility
# scale:
#   * triage ``unlikely`` (surface-UNlikely) vs deep-dive a strongly
#     ACCESSIBLE class (``high`` / ``moderate``); and
#   * triage ``likely_accessible`` (likely-surface) vs deep-dive an
#     INACCESSIBLE / none class (``no`` / ``low``).
# Neutral / uncertain pairings do NOT fire: ``possibly_accessible`` and
# ``unknown`` are weak/no-signal on the triage side, ``uncertain`` is
# no-signal on the deep-dive side, and same-direction pairs (e.g.
# ``unlikely``↔``low``, ``likely_accessible``↔``high``) agree.
_TRIAGE_ACCESSIBILITY_CONFLICT: dict[str, frozenset[str]] = {
    "unlikely": frozenset({"high", "moderate"}),
    "likely_accessible": frozenset({"no", "low"}),
}


def _validate_triage_signal_consistency(
    triage_signal: str,
    surface_accessibility: str,
    confidence_reasoning: str,
) -> None:
    """Flag triage ↔ deep-dive disagreement that lacks a written justification.

    Raises ``ValueError`` when ``triage_signal`` points in the opposite
    direction from ``executive_summary.surface_accessibility`` and
    ``confidence_reasoning`` is empty — the LLM must explain the disagreement.
    """

    conflicting = _TRIAGE_ACCESSIBILITY_CONFLICT.get(triage_signal, frozenset())
    if surface_accessibility in conflicting and not confidence_reasoning.strip():
        raise ValueError(
            f"triage_signal={triage_signal!r} conflicts with "
            f"surface_accessibility={surface_accessibility!r}; the disagreement must "
            "be justified in a non-empty confidence_reasoning"
        )


# ---- cross-block coherence validators ------------------------------------
#
# These enforce that the v2 block-builders' outputs are internally
# coherent. The synthesizer is supposed to keep its claims aligned with
# the builders' structured output, but until v2.4.0 nothing in the schema
# stopped a record like ``evidence_grade='direct_multi_method'`` paired
# with an empty ``methods=[]`` from validating — the synthesizer could
# write a prose-level claim that no MethodObservation backed. Each helper
# below is exposed for both ``SurfaceomeRecord`` and ``SurfaceomeRecordDraft``
# so the agent's draft fails at synthesis time rather than at final
# assembly.


def _validate_evidence_grade_methods_cardinality(
    evidence_grade: str,
    methods: list["MethodObservation"],
) -> None:
    """``evidence_grade`` must have the methods support it claims.

    * ``direct_multi_method`` ⇒ ≥2 ``MethodObservation`` entries with
      ``accessibility_relevance='direct_surface_accessibility'`` and
      those entries cite ≥2 distinct ``evidence_id`` sources. ("Multi-
      method" requires at least two independent sources, not two
      observations from the same paper.)
    * ``direct_single_method`` ⇒ ≥1 such entry. The prompt allows "all
      direct observations from a single source," so source diversity is
      not required.
    * Other grades (``supportive_but_indirect``, ``conflicting``,
      ``weak``) impose no methods cardinality — they explicitly describe
      cases where the methods evidence is partial / indirect / absent.
    """
    if evidence_grade not in ("direct_multi_method", "direct_single_method"):
        return
    direct = [
        m
        for m in methods
        if m.accessibility_relevance == "direct_surface_accessibility"
    ]
    if evidence_grade == "direct_single_method":
        if not direct:
            raise ValueError(
                "evidence_grade='direct_single_method' requires at least one "
                "MethodObservation with "
                "accessibility_relevance='direct_surface_accessibility'; "
                "surface_evidence.methods has none. Either downgrade the "
                "grade or add the direct-method evidence."
            )
        return
    # direct_multi_method
    if len(direct) < 2:
        raise ValueError(
            "evidence_grade='direct_multi_method' requires at least 2 "
            "MethodObservations with "
            "accessibility_relevance='direct_surface_accessibility'; "
            f"surface_evidence.methods has {len(direct)}. Either "
            "downgrade the grade or add another direct-method observation."
        )
    distinct_sources: set[str] = set()
    for m in direct:
        distinct_sources.update(m.cited_evidence_ids or [])
    if len(distinct_sources) < 2:
        raise ValueError(
            "evidence_grade='direct_multi_method' requires direct-method "
            "observations from at least 2 distinct sources "
            f"(cited_evidence_ids). Found {len(direct)} direct methods "
            f"covering only {len(distinct_sources)} source(s) "
            f"({sorted(distinct_sources)}). Either downgrade to "
            "direct_single_method or cite an independent second source."
        )


# Compartments + dual-localization labels that count as secretory-pathway
# corroboration for ``secreted_form.present=True``. Loose string match on
# DualLocalization.compartment since the field is free-text (with a
# canonical-token validator) rather than a closed enum.
_SECRETORY_PRIMARY_COMPARTMENTS: frozenset[str] = frozenset({"secreted"})
_SECRETORY_DUAL_LABELS: frozenset[str] = frozenset(
    {
        "secreted",
        "extracellular",
        "supernatant",
        "serum",
        "plasma",
        "er",
        "endoplasmic_reticulum",
        "endoplasmic reticulum",
        "golgi",
        "secretory_vesicle",
    }
)


def _validate_secreted_form_corroboration(
    secreted_form: "SecretedForm",
    subcellular_localization: "SubcellularLocalization",
    methods: list["MethodObservation"],
) -> None:
    """``accessibility_risks.secreted_form.present=True`` must be backed
    by at least one of:

      a) ``cited_evidence_ids`` on the ``SecretedForm`` itself (the
         synthesizer pointed to specific ledger entries),
      b) a secretory-pathway compartment in
         ``biological_context.subcellular_localization`` (primary or
         dual),
      c) a fractionation / glycoproteomics method in
         ``surface_evidence.methods`` (``accessibility_relevance=
         supports_membrane_association``).

    A record claiming a secreted form with none of these is structurally
    unbacked — the synthesizer prose may sound right, but downstream
    consumers (the catalog, the viewer's risk chip) read this as a hard
    risk signal and the absence of any backing is the signature pattern
    of a hallucinated risk."""
    if not secreted_form.present:
        return
    # (a) explicit citation — accept
    if secreted_form.cited_evidence_ids:
        return
    # (b) subcellular_localization corroboration
    if subcellular_localization.primary_compartment in _SECRETORY_PRIMARY_COMPARTMENTS:
        return
    for dual in subcellular_localization.dual_localization:
        compartment = (dual.compartment or "").strip().lower()
        if compartment in _SECRETORY_DUAL_LABELS:
            return
    # (c) fractionation / glycoproteomics method evidence
    for m in methods:
        if m.accessibility_relevance == "supports_membrane_association":
            return
    raise ValueError(
        "accessibility_risks.secreted_form.present=True but no "
        "corroboration: SecretedForm.cited_evidence_ids is empty AND "
        "biological_context.subcellular_localization has no secretory "
        "compartment (primary or dual) AND surface_evidence.methods has "
        "no supports_membrane_association entry. Either cite a ledger "
        "evidence_id, add a secretory dual_localization, include a "
        "fractionation method, or set secreted_form.present=False."
    )


def _is_headline_risk_backed(headline: str, risks: "AccessibilityRisks") -> bool:
    """True iff ``headline`` corresponds to a non-trivially-present sub-block
    in ``risks``. ``isoform_decoy`` has no dedicated risk sub-block — the
    synthesizer's prose carries it — so it always passes here. Unknown
    headline values also pass (forward-compat)."""
    if headline == "shed_form":
        return risks.shed_form.present
    if headline == "secreted_form":
        return risks.secreted_form.present
    if headline == "co_receptor":
        return risks.co_receptor_requirements.surface_expression_dependency in (
            "required",
            "modulatory",
        )
    if headline == "epitope_masked":
        return risks.epitope_masking.severity in ("low", "moderate", "high")
    return True


def _validate_headline_risks_match_present_risks(
    headline_risks: list[str],
    risks: "AccessibilityRisks",
) -> None:
    """Each ``headline_risks`` entry must correspond to a present
    ``accessibility_risks`` sub-block. The orchestrator post-pass already
    SCRUBS unbacked entries (``scrub_headline_risks`` in orchestrator.py)
    so this is a belt-and-suspenders check that fires at the schema
    level — even if the orchestrator post-pass is skipped (e.g. a stub
    annotate path), a record can never persist with an unbacked
    headline."""
    unbacked = [h for h in headline_risks if not _is_headline_risk_backed(h, risks)]
    if unbacked:
        raise ValueError(
            f"executive_summary.headline_risks={headline_risks} contains "
            f"entries with no backing in accessibility_risks: {unbacked}. "
            "Either remove the unbacked entries from headline_risks or "
            "update the corresponding sub-block "
            "(shed_form.present / secreted_form.present / "
            "epitope_masking.severity / "
            "co_receptor_requirements.surface_expression_dependency)."
        )


def _validate_shed_form_not_secreted_only(
    shed_form: "ShedForm",
    surface_call_reason: str | None,
    *,
    tm_helix_count: int | None = None,
    primary_compartment: str | None = None,
) -> None:
    """Forbid ``shed_form.present=True`` on a non-membrane ``secreted_only`` protein.

    Proteolytic maturation or degradation of a constitutively secreted protein
    with no membrane anchor (``surface_call_reason='secreted_only'`` and
    ``tm_helix_count == 0``, or draft-level ``primary_compartment='secreted'``
    when topology is not yet attached) is NOT ectodomain shedding from a
    membrane-anchored precursor. Transmembrane secreted precursors (e.g.
    ``tm_helix_count >= 1``) remain allowed.
    """
    if not shed_form.present or surface_call_reason != "secreted_only":
        return
    if tm_helix_count is not None:
        if tm_helix_count > 0:
            return
    elif primary_compartment != "secreted":
        return
    raise ValueError(
        "accessibility_risks contradiction: shed_form.present=True is invalid "
        "when filters.surface_call_reason='secreted_only' with no membrane "
        "anchor (tm_helix_count=0). Extracellular proteolytic maturation or "
        "cleavage of a constitutively secreted protein is not ectodomain "
        "shedding — set shed_form.present=False and (if endogenous soluble "
        "protein circulates) secreted_form.present=True with source='unknown'."
    )
