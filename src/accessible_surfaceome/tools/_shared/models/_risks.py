"""Section 6 AccessibilityRisks and ECD size classification models."""

from __future__ import annotations

from typing import ClassVar

from pydantic import BaseModel, ConfigDict, Field, model_validator

from ._identifiers import _warn_prose_overshoot
from ._enums import (
    CoreceptorDependency,
    CoreceptorEvidenceBasis,
    ECDAccessibilityClass,
    EpitopeMaskingMechanism,
    EpitopeMaskingSeverity,
    EvidenceStrength,
    RestrictedSubdomainName,
    RiskSeverity,
    SecretedFormSource,
)

# ---- accessibility risks (section 6) --------------------------------------


class CoReceptorRequirements(BaseModel):
    """Does a partner have to be present for the target to reach the surface?

    Surface-expression axis ONLY — function-side dependency (does the partner
    have to be present for signaling?) is out of scope for v1.0.0.
    """

    model_config = ConfigDict(extra="forbid")

    surface_expression_dependency: CoreceptorDependency
    partners: list[str] = Field(default_factory=list)
    evidence_basis: CoreceptorEvidenceBasis
    rationale: str = Field(
        ...,
        description="Why this surface-expression dependency. Soft target ≤400 chars (overshoots warned but accepted).",
    )
    cited_evidence_ids: list[str] = Field(default_factory=list)

    _PROSE_TARGETS: ClassVar[dict[str, int]] = {"rationale": 400}

    @model_validator(mode="after")
    def _warn_soft_target_overshoot(self) -> "CoReceptorRequirements":
        _warn_prose_overshoot(self, type(self)._PROSE_TARGETS)
        return self


class ShedForm(BaseModel):
    """Proteolytically shed soluble form of the protein."""

    model_config = ConfigDict(extra="forbid")

    present: bool
    severity: RiskSeverity
    evidence_strength: EvidenceStrength
    mechanism: str | None = None
    sheddase_if_known: str | None = None
    rationale: str = Field(
        default="",
        description=(
            "Why this shed-form call - name the proteolysis evidence "
            "(sheddase identity, ectodomain release assay, serum/supernatant "
            "detection of the soluble target), cell type, and decoy-behavior "
            "evidence when graded above weak, with inline "
            "(a1_evi_NN)/(a2_evi_NN) cites per claim. Soft target "
            "<=300 chars (overshoots warned but accepted). Defaults to "
            '"" for backward-compat with legacy records loaded from '
            "D1 / on-disk snapshots that pre-date this field; new annotator "
            "runs must fill it."
        ),
    )
    cited_evidence_ids: list[str] = Field(default_factory=list)

    _PROSE_TARGETS: ClassVar[dict[str, int]] = {"rationale": 300}

    @model_validator(mode="after")
    def _warn_soft_target_overshoot(self) -> "ShedForm":
        _warn_prose_overshoot(self, type(self)._PROSE_TARGETS)
        return self


class SecretedForm(BaseModel):
    """Secreted (non-membrane-anchored) form of the protein."""

    model_config = ConfigDict(extra="forbid")

    present: bool
    severity: RiskSeverity
    evidence_strength: EvidenceStrength
    ratio_to_membrane: float | None = None
    source: SecretedFormSource | None = None
    rationale: str = Field(
        default="",
        description=(
            "Why this secreted-form call - name the soluble-protein evidence "
            "(serum / plasma quantification, alternative splicing producing a "
            "TM-less isoform, documented antibody-decoy competition), cell "
            "type / sample, and the decoy-behavior evidence when graded above "
            "weak, with inline (a1_evi_NN)/(a2_evi_NN) cites per claim. "
            "Soft target <=300 chars (overshoots warned but accepted). Defaults "
            'to "" for backward-compat with legacy records loaded from D1 '
            "/ on-disk snapshots that pre-date this field; new annotator runs "
            "must fill it."
        ),
    )
    cited_evidence_ids: list[str] = Field(default_factory=list)

    _PROSE_TARGETS: ClassVar[dict[str, int]] = {"rationale": 300}

    @model_validator(mode="after")
    def _warn_soft_target_overshoot(self) -> "SecretedForm":
        _warn_prose_overshoot(self, type(self)._PROSE_TARGETS)
        return self


class RestrictedSubdomain(BaseModel):
    """Surface presence restricted to a membrane subdomain (apical, junctional,
    ciliary, etc.) that a systemic binder may not reach."""

    model_config = ConfigDict(extra="forbid")

    present: bool
    domain: RestrictedSubdomainName
    severity: RiskSeverity
    evidence_strength: EvidenceStrength
    rationale: str = Field(
        ...,
        description="Why surface presence is restricted to this subdomain. Soft target ≤300 chars (overshoots warned but accepted).",
    )
    cited_evidence_ids: list[str] = Field(default_factory=list)

    _PROSE_TARGETS: ClassVar[dict[str, int]] = {"rationale": 300}

    @model_validator(mode="after")
    def _warn_soft_target_overshoot(self) -> "RestrictedSubdomain":
        _warn_prose_overshoot(self, type(self)._PROSE_TARGETS)
        return self


def classify_ecd_accessibility_class(
    ecd_length_residues: int | None,
) -> ECDAccessibilityClass:
    """Canonical deterministic ECD-size classifier.

    These thresholds are the **single source of truth** for
    ``ecd_accessibility_class`` — the v2 orchestrator applies them to the
    deterministic
    ``deterministic_features.canonical_topology.ecd_length_residues`` after
    synthesis, overwriting whatever the synthesizer emitted. The synthesizer
    prompt documents the same numbers (for the model's awareness only); they
    are enforced here in code, not by LLM judgment, so there is no literature
    override.

    Threshold table (residue count → class):

    * ``None`` or ``0`` → ``"none"``   (no surface-exposed ECD)
    * ``< 30``          → ``"minimal"``
    * ``30 <= n < 60``  → ``"small"``
    * ``60 <= n < 200`` → ``"moderate"``
    * ``>= 200``        → ``"large"``

    ``None`` is treated identically to ``0`` (no ECD): a record without a
    deterministic ECD length has no surface to host a binder.
    """
    if ecd_length_residues is None or ecd_length_residues == 0:
        return "none"
    if ecd_length_residues < 30:
        return "minimal"
    if ecd_length_residues < 60:
        return "small"
    if ecd_length_residues < 200:
        return "moderate"
    return "large"


class ECDSizeAssessment(BaseModel):
    """How much extracellular surface a binder has to engage.

    Renamed from ``druggability_class``. The viewer reads
    ``deterministic_features.canonical_topology.ecd_length_residues``
    directly — no FK needed since that field is a known singleton.
    """

    # NOTE: ``ecd_accessibility_class`` is deterministic — the v2 orchestrator
    # overwrites this block post-synthesis via
    # ``classify_ecd_accessibility_class`` (single source of truth, no LLM
    # override). Kept as a code comment, not a class docstring, because the
    # docstring becomes the JSON-schema ``description`` and would churn the
    # SurfaceomeRecord schema fingerprint for a non-structural change.

    model_config = ConfigDict(extra="forbid")

    ecd_accessibility_class: ECDAccessibilityClass
    rationale: str = Field(
        ...,
        description="Why this ECD-size class. Soft target ≤300 chars (overshoots warned but accepted).",
    )
    cited_evidence_ids: list[str] = Field(default_factory=list)

    _PROSE_TARGETS: ClassVar[dict[str, int]] = {"rationale": 300}

    classify = staticmethod(classify_ecd_accessibility_class)

    @model_validator(mode="after")
    def _warn_soft_target_overshoot(self) -> "ECDSizeAssessment":
        _warn_prose_overshoot(self, type(self)._PROSE_TARGETS)
        return self


class EpitopeMasking(BaseModel):
    """Whether the extracellular epitope is masked from binders.

    ``mechanism`` is a list so multi-mechanism cases don't collapse to a
    single value. It spans three masking axes: HOMO self-association
    (``oligomerization``), HETERO partner/complex coverage (``partner``),
    and other monomer-level causes (``glycan`` / ``conformational`` /
    ``cleaved``).
    """

    model_config = ConfigDict(extra="forbid")

    mechanism: list[EpitopeMaskingMechanism] = Field(default_factory=list)
    severity: EpitopeMaskingSeverity
    evidence_strength: EvidenceStrength
    rationale: str = Field(
        ...,
        description="Why the epitope is (or isn't) masked. Soft target ≤400 chars (overshoots warned but accepted).",
    )
    cited_evidence_ids: list[str] = Field(default_factory=list)

    _PROSE_TARGETS: ClassVar[dict[str, int]] = {"rationale": 400}

    @model_validator(mode="after")
    def _warn_soft_target_overshoot(self) -> "EpitopeMasking":
        _warn_prose_overshoot(self, type(self)._PROSE_TARGETS)
        return self


class HomoOligomerizationPredictionRisk(BaseModel):
    """Risk-side view of the Schweke 2024 AF2 homo-oligomer prediction.

    Mirrors ``deterministic_features.homo_oligomerization`` (Schweke 2024,
    PMID 38325366) as a structured *risk* chip so the viewer can render it
    alongside ``epitope_masking`` without conflating the two. The synthesizer
    already consults the deterministic block when choosing the
    ``homo-oligomerization`` mechanism for ``epitope_masking``; this field
    is the **deterministic, orchestrator-populated** counterpart — a separate
    AF2-derived signal a reader can scan independently from the LLM call.

    Severity is derived from cyclic-symmetry order N:

    * ``stoichiometry <= 2`` → ``low`` (a dimer hides relatively little
      surface),
    * ``3..7`` → ``moderate``,
    * ``8..24`` → ``high`` (large complexes bury substantial surface),
    * ``None`` (Schweke didn't reconstruct higher-order or
      ``present=False``) → ``unknown``.

    Populated by the v2 orchestrator post-pass (`_attach_homo_oligomerization_prediction`)
    from ``deterministic_features.homo_oligomerization``. The synthesizer
    never emits this — keeping it orchestrator-only mirrors the
    ``_attach_deterministic_families`` pattern and prevents the agent from
    smuggling a competing AF2 call into the draft.
    """

    model_config = ConfigDict(extra="forbid")

    # ``True`` iff Schweke flagged the protein in the positive refset.
    # Mirrors ``HomoOligomerizationFeatures.is_homo_oligomer``.
    present: bool = False
    # Cyclic-symmetry order N from Schweke's atlas. ``None`` when
    # ``present=False`` or Schweke flagged the protein as a dimer but
    # didn't reconstruct higher-order.
    stoichiometry: int | None = Field(default=None, ge=2, le=24)
    # Severity derived from N — the viewer reads it directly for the
    # chip color. See class docstring for the mapping.
    severity: RiskSeverity = "unknown"
    # Schweke ``nodiso3`` flag: the predicted homomer is ECD-only (the
    # TM helix was stripped as a disconnected cluster). Important
    # context — an ECD-only dimer means the soluble ECD is the
    # dimerizing surface, which IS the epitope-accessible region.
    is_ecd_only: bool = False
    source: str = "Schweke 2024 (PMID 38325366)"
    # Empty by default — this is a deterministic AF2 prediction, not a
    # literature-anchored claim. Kept for shape consistency with the
    # other accessibility-risk blocks so the viewer / markdown
    # renderers can iterate uniformly.
    cited_evidence_ids: list[str] = Field(default_factory=list)


class AccessibilityRisks(BaseModel):
    """Section 6 — risks to a binder physically engaging the surface form.

    Every risk carries ``severity`` + ``evidence_strength`` so
    speculative-but-severe is distinguishable from real-but-mild.
    """

    model_config = ConfigDict(extra="forbid")

    co_receptor_requirements: CoReceptorRequirements
    shed_form: ShedForm
    secreted_form: SecretedForm
    restricted_subdomain: RestrictedSubdomain
    ecd_size_assessment: ECDSizeAssessment
    epitope_masking: EpitopeMasking
    # Deterministic AF2 homo-oligomer prediction (Schweke 2024) rendered
    # as a sibling chip to ``epitope_masking``. ``None`` (the default) on
    # records emitted before this field existed — back-compat.
    # **Orchestrator-populated only.** The synthesizer never emits this;
    # the v2 orchestrator post-pass copies it from
    # ``deterministic_features.homo_oligomerization``.
    homo_oligomerization_prediction: HomoOligomerizationPredictionRisk | None = None

    @model_validator(mode="after")
    def _check_shed_secreted_consistency(self) -> "AccessibilityRisks":
        _validate_shed_secreted_consistency(self.shed_form, self.secreted_form)
        return self


_PROTEOLYTIC_SECRETED_SOURCES = frozenset({"proteolytic", "both"})


def _validate_shed_secreted_consistency(
    shed_form: ShedForm,
    secreted_form: SecretedForm,
) -> None:
    """Enforce internal consistency between ``shed_form`` and ``secreted_form``.

    1. Forbids ``shed_form.present=False`` when ``secreted_form`` explicitly
       attributes a circulating soluble form to proteolysis (``source='proteolytic'``
       or ``'both'``).
    2. Requires non-empty ``shed_form.cited_evidence_ids`` whenever
       ``shed_form.present=True`` so an ungrounded shed-form call can never pass
       ``AccessibilityRisks`` validation.

    Audit finding (v1.4.0): 125 records — including 48 canonical/likely
    plasma-membrane proteins such as TLR2, FOLR2, CLEC4G, CEACAM6, and ITGB6 —
    set ``secreted_form.present=True, source='proteolytic'|'both'`` while
    leaving ``shed_form.present=False`` (so ``filters.has_shed_form=False``),
    silently failing decoy screens that filter on ``has_shed_form``. Enforcing
    these invariants on ``AccessibilityRisks`` triggers the risks builder's
    automatic repair loop before a contradictory record can ever persist.
    """
    if (
        secreted_form.present
        and secreted_form.source in _PROTEOLYTIC_SECRETED_SOURCES
        and not shed_form.present
    ):
        raise ValueError(
            "accessibility_risks contradiction: secreted_form.present=True "
            f"with secreted_form.source={secreted_form.source!r} requires "
            "shed_form.present=True (otherwise filters.has_shed_form silently "
            "reports False for a proteolytically released soluble form). "
            "Either set shed_form.present=True with the supporting cites "
            "(leaving sheddase_if_known=null if unnamed), or — if the soluble "
            "form is NOT from proteolysis — set secreted_form.source to "
            "'alternative_splicing' or 'unknown' (or secreted_form.present=False "
            "if it is only a recombinant reagent)."
        )
    if shed_form.present and not shed_form.cited_evidence_ids:
        raise ValueError(
            "accessibility_risks contradiction: shed_form.present=True requires "
            "at least one cited_evidence_ids entry backing the proteolytic "
            "ectodomain-shedding claim. Either cite the supporting ledger "
            "evidence_id(s) or set shed_form.present=False."
        )
