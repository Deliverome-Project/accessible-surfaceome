"""Assembled SurfaceomeRecord, drafts, and synthesizer draft models."""

from __future__ import annotations

from datetime import datetime
from typing import Any, ClassVar, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from ._identifiers import (
    GeneIdentifier,
    _warn_prose_overshoot,
)
from ._evidence import Evidence, EvidenceClaim, SearchEntry
from ._enums import (
    Confidence,
    TriageSignal,
)
from ._summary_filters import ExecutiveSummary, Filters
from ._surface_evidence import SurfaceEvidence
from ._biological_context import BiologicalContext
from ._deterministic import DeterministicFeatures
from ._risks import AccessibilityRisks
from ._validators import (
    _validate_headline_risks_match_present_risks,
    _validate_secreted_form_corroboration,
    _validate_shed_form_not_secreted_only,
    _validate_triage_signal_consistency,
)

# ---- assembled record + agent draft ---------------------------------------


class SurfaceomeRecord(BaseModel):
    """The reconciled per-protein surface-accessibility record (v1.0.0).

    Persisted to ``data/annotations/{gene}.json``. Two structurally separated
    regions — ``deterministic_features`` (orchestrator-populated tool output)
    and the LLM-synthesis blocks. Field order mirrors the viewer mockup.
    """

    model_config = ConfigDict(extra="forbid")

    schema_version: Literal[
        "1.0.0",
        "1.1.0",
        "2.0.0",
        "2.1.0",
        "2.2.0",
        "2.3.0",
        "2.4.0",
        "2.4.1",
        "2.5.0",
        "2.6.0",
        "2.7.0",
        "2.8.0",
        "2.9.0",
        "2.10.0",
        "2.11.0",
        "2.12.0",
        "2.13.0",
        "2.14.0",
        "2.14.1",
        "2.14.2",
        "2.14.3",
        "2.14.4",
        "2.14.5",
        "2.14.6",
    ] = "2.14.6"
    # The prompt corpus version active when this record was synthesized.
    # Default ``""`` for backward-compat with legacy records loaded from D1
    # / on-disk snapshots that pre-date this field; new annotator runs stamp
    # it from ``_version_guard.PROMPT_CORPUS_VERSION`` at synthesis time so
    # post-cohort forensic queries ("which prompt corpus produced this call?")
    # can join on the record itself, not just on the D1 mirror column.
    prompt_corpus_version: str = ""
    gene: GeneIdentifier

    # Cross-agent coherence — populated by the orchestrator from the most
    # recent surface_triage record.
    triage_signal: TriageSignal = "unknown"
    # The triage agent's prose justification for its verdict (the
    # ``verdict_reasoning`` field on the upstream ``TriageRecord``). Loaded
    # by the orchestrator alongside ``triage_signal`` — the triage record is
    # already fetched to derive the signal, so this carries no extra cost —
    # and surfaced verbatim in the viewer's Triage row so the reader can see
    # WHY the initial no-web-search pass called it the way it did, distinct
    # from the deep-dive ``confidence_reasoning``. ``None`` (the default)
    # when no triage record exists for the gene, so records generated before
    # this field existed validate unchanged.
    triage_reasoning: str | None = None

    # LLM synthesis
    executive_summary: ExecutiveSummary

    # Catalog-facing flat rollups (D1-indexed)
    filters: Filters

    # Section 1
    surface_evidence: SurfaceEvidence

    # Section 2
    biological_context: BiologicalContext

    # Sections 3, 4, 5, appendix — orchestrator-only
    deterministic_features: DeterministicFeatures

    # Section 6
    accessibility_risks: AccessibilityRisks

    # Provenance — centralized Evidence array referenced by per-bucket
    # ``cited_evidence_ids``. Built by the orchestrator from agent-emitted
    # ``EvidenceClaim`` records after substring validation.
    evidence: list[Evidence] = Field(default_factory=list)
    search_log: list[SearchEntry] = Field(default_factory=list)
    evidence_count: int = 0
    primary_evidence_count: int = 0
    secondary_evidence_count: int = 0

    # Synthesis metadata
    confidence: Confidence
    confidence_reasoning: str = Field(
        ...,
        description="Why this confidence level. Soft target ≤600 chars (overshoots warned but accepted).",
    )
    model_path: str
    record_generated_at: datetime

    _PROSE_TARGETS: ClassVar[dict[str, int]] = {"confidence_reasoning": 600}

    @model_validator(mode="after")
    def _warn_soft_target_overshoot(self) -> SurfaceomeRecord:
        _warn_prose_overshoot(self, type(self)._PROSE_TARGETS)
        return self

    @model_validator(mode="after")
    def _check_confidence_reasoning(self) -> SurfaceomeRecord:
        if (
            self.confidence in ("moderate", "low")
            and not self.confidence_reasoning.strip()
        ):
            raise ValueError(
                f"confidence={self.confidence!r} requires a non-empty confidence_reasoning"
            )
        return self

    @model_validator(mode="after")
    def _check_triage_signal_consistency(self) -> SurfaceomeRecord:
        _validate_triage_signal_consistency(
            self.triage_signal,
            self.executive_summary.surface_accessibility,
            self.confidence_reasoning,
        )
        return self

    @model_validator(mode="after")
    def _check_secreted_form_corroboration(self) -> SurfaceomeRecord:
        _validate_secreted_form_corroboration(
            self.accessibility_risks.secreted_form,
            self.biological_context.subcellular_localization,
            self.surface_evidence.methods,
        )
        return self

    @model_validator(mode="after")
    def _check_headline_risks_match_present_risks(self) -> SurfaceomeRecord:
        _validate_headline_risks_match_present_risks(
            list(self.executive_summary.headline_risks),
            self.accessibility_risks,
        )
        return self

    @model_validator(mode="after")
    def _check_shed_form_not_secreted_only(self) -> SurfaceomeRecord:
        _validate_shed_form_not_secreted_only(
            self.accessibility_risks.shed_form,
            self.filters.surface_call_reason,
            tm_helix_count=self.deterministic_features.canonical_topology.tm_helix_count,
            primary_compartment=self.biological_context.subcellular_localization.primary_compartment,
        )
        return self

    @model_validator(mode="after")
    def _check_state_dependence_consistent_with_modulation(
        self,
    ) -> SurfaceomeRecord:
        """Refuse ``state_dependence='low'`` when the biology shows
        state-conditional upregulation of the surface form.

        ``state_dependence`` captures how much the targetable surface
        fraction VARIES by state. ``low`` means "essentially the same
        across observed contexts." That is incompatible with the
        evidence patterns flagged below — picking ``low`` when the
        ledger carries oncogenic-induction or repeated "increases"
        modulation rows erases the very signal the catalog reader is
        filtering for (the TROP2-class miscalibration the synth made
        for this gene: state_dependence='low' alongside 10 increases-
        direction modulation rows + induction_trigger='oncogenic').

        Conditions that forbid ``state_dependence='low'``:
          * ``filters.induction_trigger != 'none'`` — the synth's own
            rollup says there IS a dominant induction trigger.
          * ``accessibility_modulation`` has ≥3 rows with
            ``direction='increases'`` — multiple independent
            observations of the surface form going up under some state.
          * any ``accessibility_modulation`` row carries
            ``cell_state_trigger='oncogenic_transformation'`` with
            ``direction='increases'`` AND the call isn't
            ``surface_accessibility='no'`` — the textbook tumor-induced
            overexpression case.

        ``tumor_associated=True`` is intentionally NOT in the gate —
        that flag means "found on tumors" (could be constitutive
        expression in tumor tissue without state-induction); the
        actual state-induction signal lives in
        ``induction_trigger`` and the modulation rows.
        """
        if self.executive_summary.state_dependence != "low":
            return self

        modulation = self.biological_context.accessibility_modulation
        n_increases = sum(1 for m in modulation if m.direction == "increases")
        has_oncogenic_increase = any(
            m.cell_state_trigger == "oncogenic_transformation"
            and m.direction == "increases"
            for m in modulation
        )
        sa = self.executive_summary.surface_accessibility
        induction = self.filters.induction_trigger

        violations: list[str] = []
        if induction != "none":
            violations.append(f"filters.induction_trigger={induction!r} (≠ 'none')")
        if n_increases >= 3:
            violations.append(
                f"{n_increases} accessibility_modulation rows have "
                f"direction='increases'"
            )
        if has_oncogenic_increase and sa != "no":
            violations.append(
                "an accessibility_modulation row has "
                "cell_state_trigger='oncogenic_transformation' with "
                f"direction='increases' alongside surface_accessibility={sa!r}"
            )

        if violations:
            raise ValueError(
                "executive_summary.state_dependence='low' is incompatible "
                "with the A2 biology: "
                + "; ".join(violations)
                + ". The targetable surface fraction is state-conditional — "
                "pick at least state_dependence='moderate' so the catalog "
                "reader sees the gating."
            )
        return self


class SurfaceomeRecordDraft(BaseModel):
    """What the AGENT emits for a surface-accessibility deep-dive.

    Same LLM-synthesis blocks as :class:`SurfaceomeRecord`, but:

    * ``deterministic_features`` is absent — the orchestrator populates that
      region after the agent emits. A validator rejects any attempt by the
      agent to smuggle a deterministic block into the draft.
    * Evidence is the small, human-shaped ``evidence_claims: list[EvidenceClaim]``
      rather than the promoted ``evidence: list[Evidence]`` chain. The
      orchestrator promotes ``EvidenceClaim`` → ``Evidence`` by normalizing
      the source + quote, running a substring check, and filling in hashes /
      char offsets / ``SourceRef`` metadata.
    * ``search_log`` and the derived evidence counts are orchestrator-built and
      not part of the draft.
    """

    model_config = ConfigDict(extra="forbid")

    schema_version: Literal[
        "1.0.0",
        "1.1.0",
        "2.0.0",
        "2.1.0",
        "2.2.0",
        "2.3.0",
        "2.4.0",
        "2.4.1",
        "2.5.0",
        "2.6.0",
        "2.7.0",
        "2.8.0",
        "2.9.0",
        "2.10.0",
        "2.11.0",
        "2.12.0",
        "2.13.0",
        "2.14.0",
        "2.14.1",
        "2.14.2",
        "2.14.3",
        "2.14.4",
        "2.14.5",
        "2.14.6",
    ] = "2.14.6"
    # The prompt corpus version active when this record was synthesized.
    # Default ``""`` for backward-compat with legacy records loaded from D1
    # / on-disk snapshots that pre-date this field; new annotator runs stamp
    # it from ``_version_guard.PROMPT_CORPUS_VERSION`` at synthesis time so
    # post-cohort forensic queries ("which prompt corpus produced this call?")
    # can join on the record itself, not just on the D1 mirror column.
    prompt_corpus_version: str = ""
    gene: GeneIdentifier

    # Orchestrator-injected before the agent call; the agent reads it but does
    # not change it.
    triage_signal: TriageSignal = "unknown"

    # LLM synthesis
    executive_summary: ExecutiveSummary
    filters: Filters
    surface_evidence: SurfaceEvidence
    biological_context: BiologicalContext
    accessibility_risks: AccessibilityRisks

    # Agent-emitted evidence — promoted to ``Evidence`` by the orchestrator.
    evidence_claims: list[EvidenceClaim] = Field(default_factory=list)

    # Synthesis metadata
    confidence: Confidence
    confidence_reasoning: str = Field(
        ...,
        description="Why this confidence level. Soft target ≤600 chars (overshoots warned but accepted).",
    )
    model_path: str

    _PROSE_TARGETS: ClassVar[dict[str, int]] = {"confidence_reasoning": 600}

    @model_validator(mode="after")
    def _warn_soft_target_overshoot(self) -> SurfaceomeRecordDraft:
        _warn_prose_overshoot(self, type(self)._PROSE_TARGETS)
        return self

    @model_validator(mode="after")
    def _check_confidence_reasoning(self) -> SurfaceomeRecordDraft:
        if (
            self.confidence in ("moderate", "low")
            and not self.confidence_reasoning.strip()
        ):
            raise ValueError(
                f"confidence={self.confidence!r} requires a non-empty confidence_reasoning"
            )
        return self

    @model_validator(mode="after")
    def _check_triage_signal_consistency(self) -> SurfaceomeRecordDraft:
        _validate_triage_signal_consistency(
            self.triage_signal,
            self.executive_summary.surface_accessibility,
            self.confidence_reasoning,
        )
        return self

    @model_validator(mode="after")
    def _check_secreted_form_corroboration(self) -> SurfaceomeRecordDraft:
        _validate_secreted_form_corroboration(
            self.accessibility_risks.secreted_form,
            self.biological_context.subcellular_localization,
            self.surface_evidence.methods,
        )
        return self

    @model_validator(mode="after")
    def _check_headline_risks_match_present_risks(self) -> SurfaceomeRecordDraft:
        _validate_headline_risks_match_present_risks(
            list(self.executive_summary.headline_risks),
            self.accessibility_risks,
        )
        return self

    @model_validator(mode="after")
    def _check_shed_form_not_secreted_only(self) -> SurfaceomeRecordDraft:
        _validate_shed_form_not_secreted_only(
            self.accessibility_risks.shed_form,
            self.filters.surface_call_reason,
            primary_compartment=self.biological_context.subcellular_localization.primary_compartment,
        )
        return self

    @model_validator(mode="before")
    @classmethod
    def _reject_deterministic_features(cls, data: Any) -> Any:
        # ``deterministic_features`` is orchestrator-only — the agent reads it
        # in its task prompt but must never emit it. ``extra="forbid"`` would
        # already reject the key with a generic error; this before-validator
        # raises a precise, self-documenting message so a stale-prompt run is
        # diagnosed immediately rather than as an opaque extra-field error.
        if isinstance(data, dict) and "deterministic_features" in data:
            raise ValueError(
                "SurfaceomeRecordDraft must not carry deterministic_features — "
                "that region is orchestrator-only and is populated after the agent emits"
            )
        return data
