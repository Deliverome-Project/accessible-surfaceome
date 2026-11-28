"""TriageRecord, TriageRecordDraft, TriageProvenance, and triage enums."""

from __future__ import annotations

from typing import ClassVar, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from ._identifiers import GeneIdentifier, _warn_prose_overshoot
from ._evidence import SearchEntry

# ---------------------------------------------------------------------------
# Triage record — lightweight per-protein decision: is this protein surface
# accessible? Pure-model inference (no tools, no web search, no evidence
# emission); the orchestrator records the verdict + a single structured
# reason describing why.
# ---------------------------------------------------------------------------


TRIAGE_SCHEMA_VERSION = "v0.9.1"


TriageVerdict = Literal["yes", "contextual", "no"]
# NOTE: ``TriageModelPath`` was removed when the loader started threading
# the actual D1 row's model + prompt_variant via :class:`TriageProvenance`.
# The closed enum couldn't carry model version (4.5 vs 4.6 vs 4.7) or
# prompt variant, both of which the synthesizer needs to weight the prior.
TriageConfidence = Literal["low", "medium", "high"]


# Per-verdict reason taxonomies. Each is a closed enum + escape-hatch
# "other" with a required free-text label. The union below is what the
# agent emits in the single ``reason`` field; a model_validator on the
# record enforces that the reason value is in the set allowed for the
# emitted verdict.

YesReason = Literal[
    # Single-pass TM with a substantial extracellular domain
    "classical_surface_receptor",
    # GPI anchor on the outer leaflet. (Almost all bona-fide
    # "outer-leaflet lipidation" cases are GPI; truly non-GPI outer-
    # leaflet lipidations are rare and usually transient.)
    "gpi_anchored",
    # Multi-pass TM (GPCR / transporter / channel) with extracellular
    # loops large enough for a binder to engage
    "multipass_with_exposed_loops",
    # Any other architecture with an explicit extracellular face
    "extracellular_face_protein",
    # Stable non-covalent partner of an anchored surface protein,
    # assembled intracellularly and co-trafficked to the PM as a
    # complex. Examples: β2-microglobulin co-trafficked with MHC-I /
    # CD1 family. The partner protein itself has no TM / GPI /
    # lipidation, but it is stably present on the surface under
    # baseline conditions as part of the complex.
    "stable_complex_partner",
    "other",
]


ContextualReason = Literal[
    # Cell-state translocates an otherwise intracellular protein to the
    # outer leaflet. Includes stress, immunogenic cell death, infection,
    # oncogenic transformation, apoptosis, AND disease-state ecto-forms
    # (e.g. cancer-cell-restricted ecto-Src / ecto-LYN). The unifying
    # feature is "the protein reaches the surface because the cell is
    # in a non-baseline state."
    "cell_state_induced",
    # Surface form exists only in specific tissues / cell types /
    # developmental contexts
    "tissue_restricted_surface",
    # Lysosomal / late-endosomal TM protein reaches PM during lysosomal
    # exocytosis
    "lysosomal_exocytosis",
    # The protein has a documented PM pool alongside a dominant non-PM
    # compartment. Covers both (a) active vesicular trafficking cycling
    # between an intracellular compartment and the PM — secretory
    # recycling (TGN ↔ PM), cargo-receptor cycling (ER ↔ Golgi ↔ PM),
    # regulated non-lysosomal exocytosis, ER-PM junctional clustering;
    # and (b) constitutive partial-PM residence (steady-state across
    # multiple compartments, e.g. plasma-membrane VDAC alongside its
    # dominant mitochondrial-OM pool). The mechanism distinction
    # (vesicular cycling vs steady-state dual home) doesn't change
    # accessibility — both have a minority but stable PM pool.
    "dual_localization",
    # A secreted (or otherwise non-membrane-anchored) protein becomes
    # STABLY anchored to a cell-surface partner post-translationally —
    # either COVALENTLY (disulfide tethering of a latent ligand to a TM
    # partner co-trafficked from the ER as a covalent complex; thioester
    # deposition on cells; transamidase cross-linking) or via
    # WASH-RESISTANT, NON-REVERSIBLE non-covalent association (very
    # strong, stable binding that does NOT stay in equilibrium with the
    # soluble pool). The defining criterion is that the protein remains
    # attached to the cell surface after washing — clinical antibody
    # programs against such surface complexes exist (e.g. livmoniplimab
    # against GARP:latent-TGF-β1).
    #
    # **Excluded — use `secreted_only` instead:** Ca²⁺-dependent
    # reversible binding to membrane lipids (prothrombin/F2 Gla-PS
    # interaction); integrin-mediated ECM tethering (fibronectin/FN1);
    # transient cytokine-receptor binding equilibria; any non-covalent
    # interaction that washes off.
    #
    # **ECM / matrix is also NOT cell surface.** Covalent attachment to
    # extracellular matrix (transamidase-cross-linked secreted proteins
    # deposited into tumor stroma, latent TGF-β bound to LTBP-ECM,
    # complement fragments deposited on connective tissue) does not
    # count — those are matrix-anchored, not cell-surface anchored.
    # Use `no` / `secreted_only` for matrix-deposited covalent products.
    "stable_surface_attachment",
    "other",
]


NoReason = Literal[
    # Soluble cytoplasmic, no membrane association
    "cytoplasmic",
    # Nuclear-resident (chromatin-bound, nucleolar, nucleoplasmic)
    "nuclear",
    # Mitochondrial matrix or inner-membrane facing matrix
    "mitochondrial_internal",
    # ER, Golgi, lysosomal, peroxisomal, or autophagosomal membrane only;
    # no documented PM access
    "endomembrane_resident",
    # Inner / outer nuclear membrane only
    "nuclear_envelope",
    # Lipidated or peripheral on the cytoplasmic face of the PM
    # (wrong-side; membrane-associated but not extracellular)
    "inner_leaflet_anchored",
    # Secreted with no stable surface anchoring. INCLUDES transient
    # non-covalent recruitment to surface receptors or ECM
    # (recruiting partner is the surface target, not the recruited
    # protein). Direct outer-leaflet *lipid* binding and covalent
    # post-translational attachment are NOT recruitment — use yes /
    # contextual reasons instead.
    "secreted_only",
    # The protein body is strictly intracellular; the only "surface"
    # story is that proteolytic peptides derived from it are MHC-
    # presented. pMHC presentation is NOT credited for surface
    # accessibility in this triage — every intracellular protein has
    # potentially MHC-presentable peptides, so pMHC is not a
    # discriminating signal. Downstream TCR / TCR-mimic / bispecific
    # programs are handled as a separate axis from surface accessibility.
    "pmhc_only_intracellular",
    "other",
]


# Union for the on-the-wire ``reason`` field. Pydantic will accept any
# value here; the model_validator below cross-checks against verdict.
TriageReason = Literal[
    "classical_surface_receptor",
    "gpi_anchored",
    "multipass_with_exposed_loops",
    "extracellular_face_protein",
    "stable_complex_partner",
    "cell_state_induced",
    "tissue_restricted_surface",
    "lysosomal_exocytosis",
    "dual_localization",
    "stable_surface_attachment",
    "cytoplasmic",
    "nuclear",
    "mitochondrial_internal",
    "endomembrane_resident",
    "nuclear_envelope",
    "inner_leaflet_anchored",
    "secreted_only",
    "pmhc_only_intracellular",
    "other",
]


_YES_REASONS: frozenset[str] = frozenset(
    {
        "classical_surface_receptor",
        "gpi_anchored",
        "multipass_with_exposed_loops",
        "extracellular_face_protein",
        "stable_complex_partner",
        "other",
    }
)
_CONTEXTUAL_REASONS: frozenset[str] = frozenset(
    {
        "cell_state_induced",
        "tissue_restricted_surface",
        "lysosomal_exocytosis",
        "dual_localization",
        "stable_surface_attachment",
        "other",
    }
)
_NO_REASONS: frozenset[str] = frozenset(
    {
        "cytoplasmic",
        "nuclear",
        "mitochondrial_internal",
        "endomembrane_resident",
        "nuclear_envelope",
        "inner_leaflet_anchored",
        "secreted_only",
        "pmhc_only_intracellular",
        "other",
    }
)
_REASONS_BY_VERDICT: dict[str, frozenset[str]] = {
    "yes": _YES_REASONS,
    "contextual": _CONTEXTUAL_REASONS,
    "no": _NO_REASONS,
}


class TriageProvenance(BaseModel):
    """Where a persisted TriageRecord actually came from.

    Populated when the record was hydrated from D1's ``triage_run_public``
    table; ``None`` when the record came from a local ``data/triage/{gene}.json``
    file or was emitted in-process by the triage agent. The synthesizer
    reads ``model`` + ``prompt_variant`` to weight the prior (a high-confidence
    Sonnet ``ncbi`` verdict is a stronger prior than a Haiku one, and a
    non-canonical variant choice is worth surfacing in confidence_reasoning).

    Replaces the prior ``TriageModelPath`` closed enum, which couldn't
    carry model version (4.5 vs 4.6 vs 4.7) or prompt_variant — both
    needed to calibrate the prior correctly.
    """

    model_config = ConfigDict(extra="forbid")

    model: str = Field(
        ...,
        description="Exact model identifier from D1 (e.g. 'claude-sonnet-4-6').",
    )
    prompt_variant: str = Field(
        ...,
        description="Triage prompt variant (e.g. 'ncbi', 'web_ncbi', 'naive').",
    )
    run_id: str = Field(
        ...,
        description="D1 run_id (e.g. 'mainbench_canonical_v1').",
    )
    replicate: int | None = Field(
        default=None,
        description="Replicate index from the sweep; None when not recorded.",
    )


class TriageRecordDraft(BaseModel):
    """What the AGENT emits for triage — small, self-contained.

    Pure-model inference. The agent has no tools, no web search, and emits
    no evidence quotes. Just a verdict (``yes`` / ``contextual`` / ``no``),
    a short prose reasoning, and a single structured ``reason`` enum
    explaining the verdict.
    """

    model_config = ConfigDict(extra="forbid")

    schema_version: str = TRIAGE_SCHEMA_VERSION
    gene: GeneIdentifier
    verdict: TriageVerdict
    verdict_reasoning: str = Field(
        ...,
        description="Why this triage verdict. Soft target ≤1250 chars (overshoots warned but accepted). Floor set from the empirical distribution on the 2026-05-12 mainbench Sonnet ncbi sweep (147 cells): median 956, p99 1199, max 1221. Catches genuine multi-thousand-char outliers without flagging the typical case.",
    )
    reason: TriageReason
    confidence: TriageConfidence
    key_uncertainty: str | None = Field(
        default=None,
        description="The most important uncertainty. Soft target ≤300 chars (overshoots warned but accepted). Floor set from the empirical distribution (Sonnet ncbi 2026-05-12 sweep): p90 250, max 267.",
    )

    _PROSE_TARGETS: ClassVar[dict[str, int]] = {
        # Caps set from empirical distribution of 147 Sonnet ncbi cells
        # in the 2026-05-12 mainbench sweep: verdict_reasoning median
        # 956 / p99 1199 / max 1221; key_uncertainty p90 250 / max 267.
        # Old caps (800 / 200) fired on 80% / 37% of rows respectively.
        "verdict_reasoning": 1250,
        "key_uncertainty": 300,
    }

    @model_validator(mode="after")
    def _warn_soft_target_overshoot(self) -> TriageRecordDraft:
        _warn_prose_overshoot(self, type(self)._PROSE_TARGETS)
        return self

    @model_validator(mode="after")
    def _check_reason_matches_verdict(self) -> TriageRecordDraft:
        allowed = _REASONS_BY_VERDICT[self.verdict]
        if self.reason not in allowed:
            raise ValueError(
                f"reason={self.reason!r} is not valid for verdict={self.verdict!r}; "
                f"allowed reasons are {sorted(allowed)}"
            )
        return self


class TriageRecord(BaseModel):
    """The reconciled per-protein triage decision persisted to data/triage/{gene}.json.

    Same shape as :class:`TriageRecordDraft` plus the orchestrator-built
    search_log (typically empty since the triage agent has no tools).
    """

    model_config = ConfigDict(extra="forbid")

    schema_version: str = TRIAGE_SCHEMA_VERSION
    gene: GeneIdentifier
    verdict: TriageVerdict
    verdict_reasoning: str = Field(
        ...,
        description="Why this triage verdict. Soft target ≤1250 chars (overshoots warned but accepted). Floor set from the empirical distribution on the 2026-05-12 mainbench Sonnet ncbi sweep (147 cells): median 956, p99 1199, max 1221. Catches genuine multi-thousand-char outliers without flagging the typical case.",
    )
    reason: TriageReason
    confidence: TriageConfidence
    key_uncertainty: str | None = Field(
        default=None,
        description="The most important uncertainty. Soft target ≤300 chars (overshoots warned but accepted). Floor set from the empirical distribution (Sonnet ncbi 2026-05-12 sweep): p90 250, max 267.",
    )
    search_log: list[SearchEntry] = Field(default_factory=list)
    provenance: TriageProvenance | None = Field(
        default=None,
        description=(
            "D1 row provenance (model + prompt_variant + run_id + replicate) "
            "when hydrated from triage_run_public; None for local-file records "
            "or in-process drafts."
        ),
    )

    _PROSE_TARGETS: ClassVar[dict[str, int]] = {
        # Caps set from empirical distribution of 147 Sonnet ncbi cells
        # in the 2026-05-12 mainbench sweep: verdict_reasoning median
        # 956 / p99 1199 / max 1221; key_uncertainty p90 250 / max 267.
        # Old caps (800 / 200) fired on 80% / 37% of rows respectively.
        "verdict_reasoning": 1250,
        "key_uncertainty": 300,
    }

    @model_validator(mode="after")
    def _warn_soft_target_overshoot(self) -> TriageRecord:
        _warn_prose_overshoot(self, type(self)._PROSE_TARGETS)
        return self

    @model_validator(mode="after")
    def _check_reason_matches_verdict(self) -> TriageRecord:
        allowed = _REASONS_BY_VERDICT[self.verdict]
        if self.reason not in allowed:
            raise ValueError(
                f"reason={self.reason!r} is not valid for verdict={self.verdict!r}; "
                f"allowed reasons are {sorted(allowed)}"
            )
        return self
