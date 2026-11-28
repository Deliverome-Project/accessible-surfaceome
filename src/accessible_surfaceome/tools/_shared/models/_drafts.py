"""Per-agent partial drafts and synthesizer draft models."""

from __future__ import annotations

from typing import ClassVar

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from ._identifiers import (
    _has_inline_evi_cite,
    _warn_prose_overshoot,
    logger,
)
from ._evidence import EvidenceClaim
from ._enums import (
    Confidence,
    ExpressionBreadth,
    ExpressionLevel,
    SurfaceSpecificity,
)
from ._summary_filters import ExecutiveSummary
from ._surface_evidence import SurfaceEvidence
from ._biological_context import BiologicalContext
from ._risks import AccessibilityRisks

# ---- per-agent partial drafts (multi-agent topology) ----------------------


class SurfaceEvidenceDraft(BaseModel):
    """What agent A1 (Surface Evidence Compiler) emits.

    The ``surface_evidence`` block plus the evidence-ledger slice backing it.
    Claim ids are prefixed ``a1_evi_`` so the orchestrator can merge A1's and
    A2's ledgers without collision. Every ``cited_evidence_ids`` entry inside
    ``surface_evidence`` must resolve to an ``evidence_claims`` entry — A1
    cannot cite a claim it didn't emit.
    """

    model_config = ConfigDict(extra="forbid")

    surface_evidence: SurfaceEvidence
    evidence_claims: list[EvidenceClaim] = Field(default_factory=list)

    @field_validator("evidence_claims")
    @classmethod
    def _check_claim_id_prefix(cls, claims: list[EvidenceClaim]) -> list[EvidenceClaim]:
        bad = [c.evidence_id for c in claims if not c.evidence_id.startswith("a1_evi_")]
        if bad:
            raise ValueError(
                f"A1 evidence_claims must use the 'a1_evi_' id prefix; got: {bad}"
            )
        return claims

    @model_validator(mode="after")
    def _check_citations_resolve(self) -> SurfaceEvidenceDraft:
        known = {c.evidence_id for c in self.evidence_claims}
        cited: set[str] = set()
        se = self.surface_evidence
        for method in se.methods:
            cited.update(method.cited_evidence_ids)
            for obs in method.expression_observations:
                cited.update(obs.cited_evidence_ids)
        for nse in se.non_surface_expression:
            cited.update(nse.cited_evidence_ids)
        for contradiction in se.contradicting_evidence:
            cited.update(contradiction.cited_evidence_ids)
        # claim_stances rows each name one claim_id directly (not in
        # a cited_evidence_ids list) — fold their ids into the same
        # cross-check so an LLM that fabricates a claim_id in the
        # stance map fails fast at parse time.
        for stance_row in se.claim_stances:
            cited.add(stance_row.claim_id)
        unresolved = sorted(cited - known)
        if unresolved:
            raise ValueError(
                "surface_evidence cites evidence_ids absent from evidence_claims: "
                f"{unresolved}"
            )
        return self


class BiologicalContextDraft(BaseModel):
    """What agent A2 (Biology Compiler) emits.

    The ``biological_context`` block plus the evidence-ledger slice backing
    it. Claim ids are prefixed ``a2_evi_`` so the orchestrator can merge A2's
    ledger with A1's (``a1_evi_``) without collision. Every
    ``cited_evidence_ids`` value referenced anywhere inside
    ``biological_context`` must resolve to a claim A2 emits.
    """

    model_config = ConfigDict(extra="forbid")

    biological_context: BiologicalContext
    evidence_claims: list[EvidenceClaim] = Field(default_factory=list)

    @field_validator("evidence_claims")
    @classmethod
    def _check_claim_id_prefix(cls, claims: list[EvidenceClaim]) -> list[EvidenceClaim]:
        bad = [c.evidence_id for c in claims if not c.evidence_id.startswith("a2_evi_")]
        if bad:
            raise ValueError(
                f"A2 evidence_claims must use the 'a2_evi_' id prefix; got: {bad}"
            )
        return claims

    @model_validator(mode="after")
    def _check_citations_resolve(self) -> BiologicalContextDraft:
        known = {c.evidence_id for c in self.evidence_claims}
        cited: set[str] = set()
        bc = self.biological_context
        for row in bc.expression:
            cited.update(row.cited_evidence_ids)
        for tissue in bc.tissues:  # deprecated v1 path
            cited.update(tissue.cited_evidence_ids)
        for cell_type in bc.cell_types:  # deprecated v1 path
            cited.update(cell_type.cited_evidence_ids)
        for dual in bc.subcellular_localization.dual_localization:
            cited.update(dual.cited_evidence_ids)
        for sub in bc.subcellular_localization.membrane_subdomains:
            cited.update(sub.cited_evidence_ids)
        for anat in bc.anatomical_accessibility:
            cited.update(anat.cited_evidence_ids)
        for mod in bc.accessibility_modulation:
            cited.update(mod.cited_evidence_ids)
        unresolved = sorted(cited - known)
        if unresolved:
            raise ValueError(
                "biological_context cites evidence_ids absent from evidence_claims: "
                f"{unresolved}"
            )
        return self


class SynthesizerLLMFilters(BaseModel):
    """The four ``filters`` rollups B is responsible for, each with its
    one-line rationale.

    The full :class:`Filters` block has 17 value fields; 14 of those are
    orchestrator-derived from A1/A2 deep blocks and ``deterministic_features``.
    B emits the rollups that don't have a deterministic source — surface vs.
    intracellular split, expression breadth across tissues, expression level
    for the protein's primary contexts, and orphan-ligand status — plus a
    short ``*_rationale`` for each so every catalog chip carries its "why".
    The orchestrator composes the full :class:`Filters` after the fact,
    mirroring these rationales onto the top-level block.
    """

    model_config = ConfigDict(extra="forbid")

    expression_level: ExpressionLevel
    expression_level_rationale: str = Field(
        ...,
        description="Why this expression_level. Cite the dominant tissue/context the call anchors to. Soft target ≤300 chars.",
    )
    expression_breadth: ExpressionBreadth
    expression_breadth_rationale: str = Field(
        ...,
        description="Why this expression_breadth — how many / which tissue families carry the protein. Soft target ≤300 chars.",
    )
    surface_specificity: SurfaceSpecificity
    surface_specificity_rationale: str = Field(
        ...,
        description="Why this surface-vs-intracellular split (e.g. dual-localization fractions, dominant compartment). Soft target ≤300 chars.",
    )
    # Orphan-receptor flag. Replaces the dropped
    # ``HeadlineRisk.ligand_unknown`` value — moved here so the
    # catalog can filter on ligand-known-or-not as a tractability
    # signal. Defaults to ``True`` (most surface proteins have a
    # validated endogenous ligand); the synthesizer flips it to
    # ``False`` for orphan GPCRs / nuclear receptors / kinases where
    # the deorphanization status is genuinely unknown.
    has_known_ligand: bool = True
    # A1.6 — one-line "why" per LLM-rollup chip, each with inline
    # ``(a1_evi_NN)`` / ``(a2_evi_NN)`` cites so the chip is self-auditable.
    # Optional default "" (v1-safe); a warn-only validator flags a non-empty
    # rationale that omits any inline cite (A8.2) — it warns rather than raises
    # because the synthesizer is a Managed Agent with no in-process repair loop.
    expression_level_rationale: str = ""
    expression_breadth_rationale: str = ""
    surface_specificity_rationale: str = ""
    has_known_ligand_rationale: str = ""

    @field_validator(
        "expression_level_rationale",
        "expression_breadth_rationale",
        "surface_specificity_rationale",
        "has_known_ligand_rationale",
    )
    @classmethod
    def _warn_rationale_missing_cite(cls, v: str) -> str:
        if v and not _has_inline_evi_cite(v):
            # DEBUG, not WARNING: soft citation-discipline signal that fires on
            # every (re)validation and legitimately on orphan genes with no
            # ligand/expression evidence to cite. Kept for audit, off the
            # operator's WARNING stream at cohort scale.
            logger.debug(
                "SynthesizerLLMFilters rationale lacks an inline (a1_evi_NN)/"
                "(a2_evi_NN) cite: %r",
                v,
            )
        return v

    @model_validator(mode="after")
    def _require_has_known_ligand_rationale_when_true(
        self,
    ) -> SynthesizerLLMFilters:
        """``has_known_ligand=True`` requires a non-empty rationale.

        Catches the TROP2-class miscalibration: the synth flipped the
        bool to ``True`` (its default) but left
        ``has_known_ligand_rationale`` empty, so the catalog reader
        has no way to verify which ligand grounds the claim. If the
        ligand can't be named, the bool should be ``False`` (orphan-
        receptor case) — empty strings are not a valid third state.

        Warn-only on missing inline cite stays above; this validator
        is the harder backstop on the boolean half of the flag.
        """
        if self.has_known_ligand and not self.has_known_ligand_rationale.strip():
            raise ValueError(
                "has_known_ligand=True requires a non-empty "
                "has_known_ligand_rationale naming the ligand. If the "
                "ligand identity is genuinely unknown, set "
                "has_known_ligand=False (orphan-receptor case) and "
                "explain in the rationale."
            )
        return self


class SynthesizerDraft(BaseModel):
    """What agent B (Surfaceome Synthesizer) emits.

    Cite-only integration over the merged A1 + A2 evidence ledger. B has no
    tools — the orchestrator validates ``cited_evidence_ids`` against the
    merged ledger after the fact, so this draft does NOT carry an
    ``evidence_claims`` slice.

    The ``confidence_reasoning`` non-empty-on-non-high rule mirrors the rule
    on the assembled :class:`SurfaceomeRecord` — surfacing the constraint at
    parse time keeps B honest before the orchestrator stitches the record.
    """

    model_config = ConfigDict(extra="forbid")

    executive_summary: ExecutiveSummary
    accessibility_risks: AccessibilityRisks
    filters_llm: SynthesizerLLMFilters
    confidence: Confidence
    confidence_reasoning: str = Field(
        ...,
        description="Why this confidence level. Soft target ≤600 chars (overshoots warned but accepted).",
    )

    _PROSE_TARGETS: ClassVar[dict[str, int]] = {"confidence_reasoning": 600}

    @model_validator(mode="after")
    def _warn_soft_target_overshoot(self) -> SynthesizerDraft:
        _warn_prose_overshoot(self, type(self)._PROSE_TARGETS)
        return self

    @model_validator(mode="after")
    def _check_confidence_reasoning(self) -> SynthesizerDraft:
        if (
            self.confidence in ("moderate", "low")
            and not self.confidence_reasoning.strip()
        ):
            raise ValueError(
                f"confidence={self.confidence!r} requires a non-empty confidence_reasoning"
            )
        return self
