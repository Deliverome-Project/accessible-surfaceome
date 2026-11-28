"""Section 1 SurfaceEvidence and observation/stance models."""

from __future__ import annotations

from typing import ClassVar, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from ._identifiers import _has_inline_evi_cite, _warn_prose_overshoot, logger
from ._evidence import Species
from ._enums import (
    AccessibilityRelevance,
    AntibodyClonality,
    AntibodyEpitopeRegion,
    ContradictionSeverity,
    ContradictionType,
    EvidenceGrade,
    ExpressionLevel,
    ExpressionSystem,
    MeasurementType,
    MethodFamily,
    MethodSubclass,
    Permeabilization,
    SampleType,
    SurfaceClaimType,
    ValidationStrategy,
    ValidationStrength,
)

# ---- surface evidence (section 1) -----------------------------------------


class AntibodyRef(BaseModel):
    """One antibody reagent used in a :class:`MethodObservation`.

    Antibody specificity is load-bearing for surface evidence — a "positive"
    flow signal from an antibody that cross-reacts with a paralog is a false
    positive that's nearly invisible without these fields. ``validation_strategy``
    is the gold-standard evidence; ``validation_strength`` is the LLM's
    rolled-up judgment after weighing the strategy + cross-reactivity caveats.
    """

    model_config = ConfigDict(extra="forbid")

    name: str
    clone: str | None = None
    vendor: str | None = None
    catalog: str | None = None
    rrid: str | None = None
    monoclonal_or_polyclonal: AntibodyClonality
    antibody_epitope_region: AntibodyEpitopeRegion
    validation_strategy: ValidationStrategy
    validation_strength: ValidationStrength
    cross_reactivity_notes: str | None = Field(
        default=None,
        description="Cross-reactivity notes. Soft target ≤200 chars (overshoots warned but accepted).",
    )

    _PROSE_TARGETS: ClassVar[dict[str, int]] = {"cross_reactivity_notes": 200}

    @model_validator(mode="after")
    def _warn_soft_target_overshoot(self) -> "AntibodyRef":
        _warn_prose_overshoot(self, type(self)._PROSE_TARGETS)
        return self


class ExpressionObservation(BaseModel):
    """One expression-level observation anchored to a surface-evidence method.

    ``species`` defaults to ``"unspecified"`` (never ``"human"``) so the field
    is opt-in; downstream filters can distinguish "agent confirmed human" from
    "agent didn't say." ``species_inferred`` is set ``True`` by the deterministic
    post-pass when a cell-line token in ``context`` implied the species (e.g.
    "MC3T3-E1" → mouse) and the agent had left it unspecified.
    """

    model_config = ConfigDict(extra="forbid")

    context: str
    sample_type: SampleType
    level: ExpressionLevel
    species: Species = "unspecified"
    species_inferred: bool = False
    cited_evidence_ids: list[str] = Field(default_factory=list)


class OverexpressionContext(BaseModel):
    """Construct details for overexpression-based surface evidence.

    Populated by the methods builder when ``MethodObservation.expression_system``
    is ``"overexpression"`` or ``"mixed"``. The ``signal_peptide_source``
    field is the critical tier discriminator: a foreign / exogenous signal
    peptide forces secretory-pathway entry regardless of the protein's
    native trafficking, so foreign-SP overexpression cannot directly evidence
    native surface localization (csGRP78 / cell-surface-vimentin failure
    mode). The trim + select prompts require the SP source on every
    overexpression clip; this is where the builder lands it so downstream
    consumers (the viewer, the synthesizer, future automated audits) can
    tier the evidence without re-reading the methods sentence.

    Schema-optional: ``MethodObservation.overexpression`` defaults to
    ``None`` so endogenous-evidence records and pre-PR-#38 records remain
    valid.
    """

    model_config = ConfigDict(extra="forbid")

    signal_peptide_source: Literal["native", "exogenous", "unspecified"]
    signal_peptide_detail: str | None = (
        None  # "IgG kappa leader", "preprotrypsin SP", "BiP leader"
    )
    construct_tag: str | None = None  # "C-terminal FLAG", "N-terminal HA", "GFP fusion"
    cell_line: str | None = None  # "HEK293", "CHO", "293T", "HeLa"
    cited_evidence_ids: list[str] = Field(default_factory=list)


class MethodObservation(BaseModel):
    """One surface-evidence method panel: how the surface claim was measured."""

    model_config = ConfigDict(extra="forbid")

    method_family: MethodFamily
    method_subclass: MethodSubclass
    permeabilization: Permeabilization
    expression_system: ExpressionSystem
    antibodies: list[AntibodyRef] = Field(default_factory=list)
    accessibility_relevance: AccessibilityRelevance
    surface_claim_type: SurfaceClaimType
    expression_observations: list[ExpressionObservation] = Field(default_factory=list)
    # Construct details for overexpression-based evidence. ``None`` for
    # ``expression_system="endogenous"``; required-in-practice (enforced by
    # the methods builder prompt, not the schema) when expression_system is
    # ``"overexpression"`` or ``"mixed"``.
    overexpression: OverexpressionContext | None = None
    cited_evidence_ids: list[str] = Field(default_factory=list)


class NonSurfaceExpression(BaseModel):
    """RNA / IHC / bulk-protein levels NOT tied to a surface-evidence panel.

    Held separately so the report can't drift into treating RNA expression as
    surface accessibility.
    """

    model_config = ConfigDict(extra="forbid")

    context: str
    sample_type: SampleType
    measurement_type: MeasurementType
    level: ExpressionLevel
    cited_evidence_ids: list[str] = Field(default_factory=list)


class Contradiction(BaseModel):
    """One piece of contradicting evidence + the LLM's read on whether it
    matters for surface accessibility."""

    model_config = ConfigDict(extra="forbid")

    claim: str
    contradiction_type: ContradictionType
    severity_for_surface_accessibility: ContradictionSeverity
    likely_explanation: str | None = None
    cited_evidence_ids: list[str] = Field(default_factory=list)


ClaimStance = Literal[
    "supports_surface",  # claim supports surface accessibility
    "contradicts_surface",  # claim refutes surface accessibility
    "tangential",  # informs picture but doesn't commit either way
    "expression_only",  # tissue/cell expression claim, not surface evidence
]

ClaimWeight = Literal[
    "high",  # direct surface methodology + KO control or multi-source
    "moderate",  # direct methodology, single source, weak validation
    "low",  # indirect / inferred / single mention
]


class ClaimStanceRow(BaseModel):
    """One per-claim stance backing the evidence_grade verdict.

    Structured per-claim accounting alongside the free-text
    ``grade_rationale`` prose. Lets the catalog query "conflicting grade
    with only 1 high-weight contradiction → likely artifact" vs "≥3
    high-weight contradictions → real disagreement" — distinctions the
    grade enum alone collapses.

    Weight criteria the LLM applies:
      * ``high`` — direct surface methodology (live flow, nonperm IF,
        surface biotin, IHC membranous) with knockout / siRNA control
        OR corroboration across multiple independent sources.
      * ``moderate`` — direct methodology, single source, weaker
        validation (e.g. one published flow study with vendor-only
        antibody validation).
      * ``low`` — indirect (fractionation / glycoproteomics) OR a
        single mention without methodology detail.
    """

    model_config = ConfigDict(extra="forbid")

    claim_id: str
    stance: ClaimStance
    weight: ClaimWeight
    note: str | None = Field(
        default=None,
        description="Optional ≤120-char qualifier (e.g. 'antibody from non-KO-validated paper').",
    )


class ExcludedClaim(BaseModel):
    """One claim the methods builder REJECTED at the inclusion stage as
    receptor-engagement-as-ligand evidence rather than surface accessibility
    of the protein itself.

    The methods builder's inclusion criterion is: the protein must be the
    membrane-anchored entity in the assay. Claims where the protein is the
    SOLUBLE LIGAND whose engagement was captured by binding / crosslinking
    a receptor on ANOTHER cell describe biology (receptor pharmacology, DAMP
    signaling, partner engagement) but NOT surface accessibility of the
    protein in question. Those claims don't emit a ``MethodObservation``
    row; they're enumerated here with their original ``evidence_id`` + a
    short reason so the audit trail of "which papers were excluded and
    why" is visible to readers (and downstream re-grade scripts).

    Populated by the evidence-grade builder from its read of the same A1
    ledger the methods builder consumed — the grade builder marks each
    such claim with ``stance=tangential`` in ``claim_stances`` AND adds a
    row here. Parallel surface to ``non_surface_expression`` (claims that
    are real expression data but not surface evidence) so the reader can
    triage A1's input pile cleanly: surface-method observations, expression-
    only observations, ligand-engagement observations, and the residual.
    """

    model_config = ConfigDict(extra="forbid")

    evidence_id: str = Field(
        ...,
        description="The evidence_id from the input A1 ledger (e.g. 'a1_evi_13').",
    )
    reason: str = Field(
        ...,
        max_length=240,
        description=(
            "Short explanation of why this claim was excluded as ligand-"
            "engagement evidence rather than surface accessibility. Name "
            "the specific receptor / partner the protein was binding "
            "(e.g. 'HMGB1 binding TREM-1 on monocytes — soluble ligand "
            "engagement, not surface anchoring of HMGB1')."
        ),
    )


# Tokens that mark a "specific surface-method claim" in grade_rationale
# prose — used by the fail-validator below. When ANY of these appear in
# the rationale AND ``claim_stances`` has ≥2 rows AND zero inline
# ``(aN_evi_NN)`` cites are present, the validator refuses the record.
# Anchored on tokens that REQUIRE a citable source under the citation-
# discipline rule (named experimental method, structured enumeration of
# multiple claims, named structural technique). Kept narrow on purpose:
# loose prose without these tokens still passes warn-only so genuinely
# narrative rationales aren't blocked.
_GRADE_RATIONALE_STRUCTURED_CLAIM_TOKENS: frozenset[str] = frozenset(
    {
        # Numbered enumerations of separate claims: "(1)", "(2)", "(3)"
        "(1)",
        "(2)",
        "(3)",
        # Direct surface-method terms — when these appear, the reader
        # expects a citable source on the same line.
        "knockin",
        "knock-in",
        "knockout",
        "knock-out",
        "live-cell flow",
        "live cell flow",
        "non-permeabilized",
        "nonpermeabilized",
        "flow cytometry",
        "surface biotinylation",
        "cell surface capture",
        "crosslinking",
        "cross-linking",
        "cryo-em",
        "cryo em",
        "x-ray",
        "photoaffinity",
        "proteinase-k",
        "proteinase k",
    }
)


def _has_structured_claim_marker(s: str) -> bool:
    """True when ``s`` contains a token that marks a specific surface-method
    claim (per :data:`_GRADE_RATIONALE_STRUCTURED_CLAIM_TOKENS`). Case-
    insensitive substring match; kept loose because this gates a hard
    failure and the false-negative cost (no fail) is lower than the false-
    positive cost (fail on prose that doesn't actually need a cite).
    """
    lower = s.lower()
    return any(tok in lower for tok in _GRADE_RATIONALE_STRUCTURED_CLAIM_TOKENS)


class SurfaceEvidence(BaseModel):
    """Section 1 — the surface-accessibility evidence the agent assembled."""

    model_config = ConfigDict(extra="forbid")

    evidence_grade: EvidenceGrade
    grade_rationale: str = Field(
        ...,
        description="Why this evidence_grade. Soft target ≤800 chars (overshoots warned but accepted).",
    )
    # Per-claim structured accounting that backs the grade. Each row
    # names one EvidenceClaim from the input ledger + its stance
    # (supports/contradicts/tangential/expression_only) + weight
    # (high/moderate/low). Used by the orchestrator to derive the
    # ``n_supporting_claims_high_weight`` / ``n_contradicting_claims_high_weight``
    # filters so the catalog can distinguish artifact vs. real
    # conflicting-grade cases. Defaults to ``[]`` for backward compat
    # with records emitted before this field existed; the derived
    # filters read 0 in that case.
    claim_stances: list[ClaimStanceRow] = Field(default_factory=list)
    methods: list[MethodObservation] = Field(default_factory=list)
    non_surface_expression: list[NonSurfaceExpression] = Field(default_factory=list)
    contradicting_evidence: list[Contradiction] = Field(default_factory=list)
    # Audit trail of A1 ledger claims the methods builder rejected at the
    # inclusion stage as ligand-engagement-as-soluble-partner evidence
    # rather than surface accessibility of the protein itself. Parallel to
    # ``non_surface_expression``; default-empty for back-compat with v2
    # records emitted before this field landed.
    excluded_as_ligand_engagement: list[ExcludedClaim] = Field(default_factory=list)

    _PROSE_TARGETS: ClassVar[dict[str, int]] = {"grade_rationale": 800}

    @model_validator(mode="after")
    def _warn_soft_target_overshoot(self) -> "SurfaceEvidence":
        _warn_prose_overshoot(self, type(self)._PROSE_TARGETS)
        return self

    @model_validator(mode="after")
    def _check_evidence_grade_methods_cardinality(self) -> "SurfaceEvidence":
        from ._validators import _validate_evidence_grade_methods_cardinality

        _validate_evidence_grade_methods_cardinality(
            self.evidence_grade,
            self.methods,
        )
        return self

    @model_validator(mode="after")
    def _warn_grade_rationale_missing_cite(self) -> "SurfaceEvidence":
        """Warn when ``grade_rationale`` has no inline ``(aN_evi_NN)`` cite.

        Same shape as ``_warn_rationale_missing_cite`` on
        ``SynthesizerLLMFilters`` — soft signal for citation discipline so
        the reader can click straight to the source for every claim.
        Loud-fails to a hard error are reserved for the stricter validator
        below; this one just logs.

        Skip placeholder content (an em-dash, "n/a", "—", or anything
        shorter than 20 chars when stripped) — those can't carry claim-
        shaped prose, so flagging a missing cite would be noise.
        """
        stripped = (self.grade_rationale or "").strip()
        if len(stripped) < 20:
            return self
        if not _has_inline_evi_cite(self.grade_rationale):
            # DEBUG, not WARNING: this is a soft citation-discipline signal that
            # fires on every (re)validation and legitimately on no-evidence genes
            # (the rationale is "No evidence claims were available to grade").
            # The hard guard below is what actually refuses uncited claim-prose.
            logger.debug(
                "SurfaceEvidence.grade_rationale lacks an inline "
                "(a1_evi_NN)/(a2_evi_NN) cite: %r",
                self.grade_rationale[:200],
            )
        return self

    @model_validator(mode="after")
    def _fail_grade_rationale_structured_claims_uncited(
        self,
    ) -> "SurfaceEvidence":
        """Refuse the record when ``grade_rationale`` makes specific
        surface-method claims without backing them with inline cites.

        Trigger condition:
          * the rationale contains structured-claim markers (numbered
            enumerations like ``(1)`` / ``(2)`` / ``(3)``, OR named
            experimental methods — see
            :data:`_GRADE_RATIONALE_STRUCTURED_CLAIM_TOKENS`), AND
          * ``claim_stances`` has ≥2 rows (i.e. the grader already
            committed structured per-claim attributions, so the cites are
            available — the writer just didn't inline them), AND
          * the rationale contains zero ``(aN_evi_NN)`` cites.

        Together those three conditions mean "the writer made specific
        claims that the schema knows have citable sources, and chose not
        to cite them." That's an unambiguous citation-discipline failure
        and the reader can't audit it.

        Loose prose without specific method claims still passes (warn-
        only above), so genuinely narrative rationales for genes with
        only one or two stance rows aren't blocked.
        """
        rationale = self.grade_rationale or ""
        if not rationale:
            return self
        if _has_inline_evi_cite(rationale):
            return self
        if len(self.claim_stances) < 2:
            return self
        if not _has_structured_claim_marker(rationale):
            return self
        raise ValueError(
            "SurfaceEvidence.grade_rationale makes specific surface-method "
            "claims (numbered items or named experimental methods) and "
            "claim_stances has "
            f"{len(self.claim_stances)} attributions, but the rationale "
            "carries no inline (aN_evi_NN) cites — readers cannot verify "
            "which claim_stances row backs each prose claim. "
            "Inline a cite per substantive claim, drawn from claim_stances."
        )
