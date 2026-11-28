"""ExecutiveSummary and Filters models for SurfaceomeRecord."""

from __future__ import annotations

from typing import ClassVar

from pydantic import BaseModel, ConfigDict, Field, model_validator

from ._identifiers import _warn_prose_overshoot
from ._triage import TriageReason, _CONTEXTUAL_REASONS, _NO_REASONS, _YES_REASONS
from ._enums import (
    Confidence,
    CoreceptorDependency,
    ECDAccessibilityClass,
    EvidenceDensity,
    EvidenceGrade,
    ExpressionBreadth,
    ExpressionLevel,
    HeadlineRisk,
    InductionTrigger,
    ProteinFamily,
    StateDependence,
    Subcategory,
    SurfaceAccessibility,
    SurfaceSpecificity,
)

# ---- executive summary ----------------------------------------------------


class ExecutiveSummary(BaseModel):
    """LLM-emitted top-line synthesis — the consultant-readable headline."""

    model_config = ConfigDict(extra="forbid")

    one_paragraph: str = Field(
        ...,
        description="Consultant-readable headline. Soft target ≤600 chars (overshoots are warned but accepted).",
    )
    # A1.7 — the load-bearing §03 headline: ONE sentence on WHEN and WHERE the
    # protein is surface-accessible (not a generic blurb). Optional default ""
    # so v1 records emitted before this field still validate.
    accessibility_context_summary: str = ""
    surface_accessibility: SurfaceAccessibility
    evidence_grade_summary: EvidenceGrade
    confidence: Confidence
    state_dependence: StateDependence
    # Architecture (how the protein sits in the membrane). See the
    # ``Subcategory`` Literal for the closed enum + the SURFACE-Bind
    # alignment that splits architecture from function.
    subcategory: Subcategory
    # NEW: functional family per SURFACE-Bind (Balbi et al. 2026 PNAS).
    # ``receptor`` = signaling receptors (GPCRs, RTKs, cytokine
    # receptors, integrins, immunoreceptors). ``enzyme`` = surface-
    # exposed catalytic activity (CD13/ANPEP, CD26/DPP4, CD73/NT5E,
    # PSMA/FOLH1, ADAM family, MMPs, ectonucleotidases — and inner-
    # leaflet kinases like SRC by protein identity, even when the
    # ectopic-surface story is moderate). ``transporter`` = SLCs, ABC
    # transporters, ion channels, aquaporins, pumps. ``miscellaneous``
    # = adhesion / junction / tetraspanin / scaffold / structural /
    # chaperone proteins that don't fit the first three.
    #
    # Named ``llm_family`` to make explicit that this is the model's
    # high-level functional call — distinct from the deterministic,
    # curator-assigned ``hgnc_gene_groups`` / ``uniprot_family`` tags
    # that the orchestrator injects alongside it.
    llm_family: ProteinFamily = "miscellaneous"
    # Deterministic, curator-assigned family tags injected by the
    # orchestrator from the resolved ``IdentifierBundle`` (NOT emitted by
    # the synthesizer). They sit beside ``llm_family`` so the reader can
    # cross-check the model's high-level call against registry/curator
    # ground truth. ``hgnc_gene_groups`` = HGNC gene-group lineage
    # (e.g. ["G protein-coupled receptors, Class A orphans"]);
    # ``uniprot_family`` = UniProt SIMILARITY family with the "Belongs to
    # the " boilerplate stripped (e.g. "G-protein coupled receptor 1
    # family"). Both default empty/None for back-compat with records
    # generated before the injection landed.
    hgnc_gene_groups: list[str] = Field(default_factory=list)
    uniprot_family: str | None = None
    # The synthesizer's re-derived reason for its surface call. Reuses
    # the TriageReason enum so the catalog can filter by the same
    # vocabulary regardless of which agent emitted the reason. The
    # synth MUST re-derive from the A1+A2 evidence ledger — not just
    # copy ``triage_record.reason`` — so the rolled-up value is the
    # deep-dive's verdict, not the triage's echo. Often agrees with
    # the triage (e.g., canonical surface receptors); deliberately
    # disagrees when A1+A2 evidence overrides (e.g., a ``no /
    # inner_leaflet_anchored`` triage that the deep-dive promotes to
    # a contextual reason like ``lysosomal_exocytosis`` after finding
    # the cancer-state surface evidence).
    surface_call_reason: TriageReason
    # One-sentence, reader-facing rationale for WHEN / WHERE the protein
    # is surface-accessible — the headline behind the §03 "Localization &
    headline_risks: list[HeadlineRisk] = Field(default_factory=list, max_length=3)
    cited_evidence_ids: list[str] = Field(default_factory=list)

    _PROSE_TARGETS: ClassVar[dict[str, int]] = {"one_paragraph": 600}

    @model_validator(mode="after")
    def _warn_soft_target_overshoot(self) -> "ExecutiveSummary":
        _warn_prose_overshoot(self, type(self)._PROSE_TARGETS)
        return self

    @model_validator(mode="after")
    def _check_surface_call_reason_aligns_with_accessibility(
        self,
    ) -> "ExecutiveSummary":
        """Enforce bucket alignment between ``surface_accessibility``,
        ``state_dependence``, and ``surface_call_reason``.

        The synth-side analogue of TriageRecord's
        ``_check_reason_matches_verdict``. Without this, the synth can
        emit nonsensical combos like ``surface_accessibility=high`` +
        ``state_dependence=low`` + ``surface_call_reason=cytoplasmic``
        (a high canonical-surface call with a NO-bucket reason) and
        nothing else in the schema catches it.

        Rules (mirror the bucket structure documented in the
        ``surface_call_reason`` section of
        ``surfaceome_synthesizer/prompts/system.md``):

        * ``high/moderate`` + ``low/unclear`` state_dep → YES-bucket only
          (canonical surface mechanisms)
        * ``high/moderate`` + ``moderate/high`` state_dep → YES OR
          CONTEXTUAL bucket (state-gated surface OK)
        * ``low`` → NO OR CONTEXTUAL bucket (marginal-yes state may
          justify a low headline)
        * ``no`` → NO-bucket only
        * ``uncertain`` → any reason (by definition the synth wasn't
          sure enough to constrain the explanation)

        ``other`` is in every bucket so it's always valid as an
        escape hatch.
        """
        sa = self.surface_accessibility
        sd = self.state_dependence
        r = self.surface_call_reason

        # uncertain → any reason allowed
        if sa == "uncertain":
            return self

        # `other` is in every bucket — always valid
        if r == "other":
            return self

        yes_bucket = _YES_REASONS - {"other"}
        contextual_bucket = _CONTEXTUAL_REASONS - {"other"}
        no_bucket = _NO_REASONS - {"other"}

        if sa == "no":
            if r not in no_bucket:
                raise ValueError(
                    f"surface_accessibility='no' requires surface_call_reason "
                    f"in the NO-bucket; got {r!r}. NO-bucket: "
                    f"{sorted(no_bucket)}"
                )
            return self

        if sa == "low":
            allowed = no_bucket | contextual_bucket
            if r not in allowed:
                raise ValueError(
                    f"surface_accessibility='low' requires surface_call_reason "
                    f"in the NO or CONTEXTUAL bucket; got {r!r}"
                )
            return self

        # sa ∈ {high, moderate}
        if sd in ("low", "unclear"):
            if r not in yes_bucket:
                raise ValueError(
                    f"surface_accessibility={sa!r} with state_dependence={sd!r} "
                    f"requires surface_call_reason in the YES-bucket "
                    f"(canonical surface mechanisms); got {r!r}. YES-bucket: "
                    f"{sorted(yes_bucket)}"
                )
            return self

        # sd ∈ {moderate, high}
        allowed = yes_bucket | contextual_bucket
        if r not in allowed:
            raise ValueError(
                f"surface_accessibility={sa!r} with state_dependence={sd!r} "
                f"requires surface_call_reason in the YES or CONTEXTUAL bucket "
                f"(canonical or state-gated surface); got {r!r}"
            )
        return self


# ---- filters --------------------------------------------------------------


class Filters(BaseModel):
    """Flat, closed-enum/bool/list rollups of the deep buckets.

    Top-level so every field is a D1-indexed column on ``deep_dive_run``;
    the catalog page renders one chip per field. Most fields are
    orchestrator-derived from deeper blocks; three (``expression_level``,
    ``expression_breadth``, ``surface_specificity``) are LLM-emitted rollups
    that live ONLY here (no duplication in the deep blocks).
    """

    model_config = ConfigDict(extra="forbid")

    surface_accessibility: SurfaceAccessibility
    confidence: Confidence
    subcategory: Subcategory
    # Mirror of ``executive_summary.state_dependence``. Promoted to
    # Filters so catalog UI can D1-filter on state-conditional candidates
    # without joining through executive_summary.
    state_dependence: StateDependence
    # Mirror of ``executive_summary.surface_call_reason`` — the
    # synthesizer's re-derived reason for its surface call (reuses the
    # TriageReason enum). Distinct from the triage record's own reason:
    # the synth weighs A1+A2 evidence and re-emits, so the rolled-up
    # value is the deep-dive's verdict, not the triage's echo.
    surface_call_reason: TriageReason
    # Mirror of ``executive_summary.llm_family``. Rolled up by
    # the orchestrator so the catalog can filter by functional family
    # (SURFACE-Bind axis) at the top level alongside architecture.
    llm_family: ProteinFamily = "miscellaneous"
    evidence_grade: EvidenceGrade
    ecd_accessibility_class: ECDAccessibilityClass
    # Legacy bucketed counter (≥30 → high, ≥10 → moderate, else low) over
    # evidence ROWS (citation rows the agent pulled). One paper can produce
    # multiple rows, so this conflates per-claim depth with paper count.
    # Superseded by the two paper-count fields below for the viewer's
    # "understudied / well-studied" filter; kept for back-compat.
    evidence_density: EvidenceDensity
    # Unique papers in the evidence list — `len({source.source_id
    # for ev in evidence for span in ev.spans})`. The filterable signal
    # for "how much surface-relevant literature did the agent actually
    # surface for this gene?". Percentile bands (low ≤p10, moderate
    # p10–p90, high ≥p90) computed at catalog-build time over the
    # deep-dive cohort, not pinned on each record.
    #
    # ``None`` on records annotated before this field landed (schema
    # 2.14.0+) — the viewer's filter treats None as "unknown", a
    # distinct band from "actually-zero", so a legacy record doesn't
    # erroneously read as "understudied".
    n_papers_selected: int | None = Field(default=None, ge=0)
    # Pre-trim discovery corpus size — every pmid the literature
    # pipeline surfaced from EuropePMC + PubTator NER + gene2pubmed
    # BEFORE plan_trim_select picked any clips. Distinct from
    # ``n_papers_selected`` (post-selection) — the right signal for
    # "is this gene generally understudied, regardless of how
    # aggressively the agent filtered". On the 100-gene methods
    # audit: median 234.5, range ~50 (orphan genes) to ~400
    # (well-studied receptors).
    #
    # ``None`` for records annotated before this field landed; honest
    # backfill requires a discover-only rerun (no LLM, ~30 s/gene).
    n_papers_found: int | None = Field(default=None, ge=0)
    expression_level: ExpressionLevel
    expression_breadth: ExpressionBreadth
    surface_specificity: SurfaceSpecificity
    has_shed_form: bool
    has_secreted_form: bool
    requires_coreceptor_for_expression: bool
    # Full 4-value CoreceptorDependency enum
    # (required / modulatory / none / unknown). Mirror of
    # ``accessibility_risks.co_receptor_requirements.surface_expression_dependency``.
    # The existing ``requires_coreceptor_for_expression`` bool collapses
    # ``modulatory`` into ``False``, losing a real "not strictly required
    # but matters" signal; this enum field is the catalog-filterable version.
    co_receptor_dependency: CoreceptorDependency
    max_paralog_ecd_pct_identity: float | None = Field(default=None, ge=0.0, le=100.0)
    has_epitope_masking: bool
    has_restricted_subdomain: bool
    mouse_ortholog_ecd_pct_identity: float | None = Field(
        default=None, ge=0.0, le=100.0
    )
    cyno_ortholog_ecd_pct_identity: float | None = Field(default=None, ge=0.0, le=100.0)
    n_term_extracellular: bool
    c_term_extracellular: bool
    # Derived, NOT agent-emitted: the orchestrator computes this in
    # ``_derive_filters`` after the synthesizer call so the headline
    # signal can't drift from the catalog filter. ``True`` when EITHER
    # the baseline expression is low/absent OR it's moderate but
    # concentrated in one or two tissues:
    #   * ``expression_level ∈ {low, absent}``, OR
    #   * ``expression_level == 'moderate'`` AND
    #     ``expression_breadth == 'restricted'`` (catches the moderate-
    #     but-tissue-restricted case where endogenous burden in non-
    #     target tissues is effectively low — GPR75-class).
    # Replaces the now-dropped ``HeadlineRisk.low_endogenous_expression``
    # enum value — readers see one canonical signal, the catalog filters
    # on it.
    low_endogenous_expression: bool = False
    # Orphan-receptor status — ``True`` (the default) when a validated
    # endogenous ligand is documented. Set ``False`` for orphan
    # receptors (orphan GPCRs / nuclear receptors / kinases). Replaces
    # the now-dropped ``HeadlineRisk.ligand_unknown`` enum value; the
    # catalog can filter on this as a tractability signal.
    has_known_ligand: bool = True
    # Derived from ``surface_evidence.claim_stances`` by the
    # orchestrator. Lets the catalog distinguish "conflicting grade
    # from a single contradicting claim (artifact-suspect)" from
    # "conflicting grade from ≥3 contradicting claims (real
    # disagreement)" without re-parsing the grade_rationale prose.
    # Defaults to 0 — old records (no stance map emitted) and genes
    # whose builder didn't return stances both read as 0.
    n_supporting_claims_high_weight: int = Field(default=0, ge=0)
    n_contradicting_claims_high_weight: int = Field(default=0, ge=0)
    # Derived from ``surface_evidence.methods[]`` by the orchestrator.
    # True iff any MethodObservation has
    # ``expression_system ∈ {overexpression, mixed}`` AND
    # ``accessibility_relevance ∈ {direct_surface_accessibility,
    # supports_surface_localization}``. Signals "the gene has been
    # shown to surface-localize in an overexpression context" — useful
    # for assessing whether OE-based validation is on precedent for
    # this target. Distinct from ``has_known_ligand`` and
    # ``low_endogenous_expression``: this is specifically the OE +
    # surface combination, regardless of endogenous level or ligand
    # status. Defaults to False — records whose builder produced no
    # methods (weak grade, errored runs) read as False.
    overexpression_surface_localization_observed: bool = False

    # ---- deep-block rollups --------------------------------------------
    # Promoted to top-level catalog facets from blocks that previously
    # lived only nested (biological_context.tissues / .accessibility_
    # modulation, surface_evidence.methods). All deterministic — the
    # orchestrator derives them in ``_derive_filters``; default values keep
    # records emitted before these fields existed valid.
    #
    # Expressed in a tumor / tumor-adjacent tissue context (any
    # ``tissues[]`` row with disease_context ∈ {tumor, tumor_adjacent} at a
    # non-absent level). Oncology-target triage.
    tumor_associated: bool = False
    # Dominant induction trigger across ``accessibility_modulation`` rows —
    # *what stimulus* surfaces the protein, bucketed from CellStateTrigger.
    # ``surface_call_reason`` gives the *mechanism*; this gives the
    # *trigger*; ``"none"`` when no modulation row carries one.
    induction_trigger: InductionTrigger = "none"
    # ≥1 ``surface_evidence.methods`` row showing DIRECT surface
    # accessibility on live/intact cells in an endogenous context (flow
    # cytometry, surface biotinylation, or proximity labeling; expression
    # system endogenous/mixed). Filter by evidence MODALITY, not just grade.
    has_live_cell_surface_evidence: bool = False

    # ---- per-chip rationales -------------------------------------------
    # Every catalog chip carries a one-line "why". Four mirror B's
    # ``SynthesizerLLMFilters`` rationales (LLM-emitted rollups with no
    # deep block); two are composed deterministically by the orchestrator
    # for the derived booleans, referencing the source they were derived
    # from. The five remaining chips (co-receptor, restricted-subdomain,
    # shed, secreted, epitope-masking) carry their rationale in the deep
    # ``accessibility_risks`` blocks and are not duplicated here.
    #
    # Default ``""`` for backward compatibility: records emitted before
    # this field existed (or genes not yet re-annotated) read as empty,
    # and the viewer renders the chip without an expansion in that case.
    expression_level_rationale: str = ""
    expression_breadth_rationale: str = ""
    surface_specificity_rationale: str = ""
    has_known_ligand_rationale: str = ""
    # Orchestrator-composed (deterministic): the synth's
    # ``expression_level_rationale`` verbatim. No pipeline-internal
    # preamble (no enum names, no "Derived from" framing) — the synth
    # already writes natural-language reasoning anchored by cites; the
    # composition rule (see ``low_endogenous_expression`` above) is
    # documented in code, not surfaced to the reader. Empty when the
    # synth left its rationale blank.
    low_endogenous_expression_rationale: str = ""
    # Orchestrator-composed (deterministic): names the overexpression +
    # surface-localization method observation(s) that set the flag True.
    overexpression_surface_localization_observed_rationale: str = ""

    @model_validator(mode="after")
    def _require_has_known_ligand_rationale_when_true(self) -> "Filters":
        """Persisted-record gate: ``has_known_ligand=True`` requires a
        non-empty rationale.

        Same rule as the validator on ``SynthesizerLLMFilters`` (the
        draft slice), repeated here on ``Filters`` (the persisted shape
        the orchestrator assembles after merging the draft) so a record
        can't ship the bug even if a future code path bypasses the
        draft-side check. If the ligand can't be named, the bool should
        be ``False`` (orphan-receptor case).
        """
        if self.has_known_ligand and not self.has_known_ligand_rationale.strip():
            raise ValueError(
                "filters.has_known_ligand=True requires a non-empty "
                "has_known_ligand_rationale naming the ligand. If the "
                "ligand identity is genuinely unknown, set "
                "has_known_ligand=False (orphan-receptor case) and "
                "explain in the rationale."
            )
        return self
