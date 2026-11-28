"""Section 2 BiologicalContext, localization, and modulation models."""

from __future__ import annotations

import re
from typing import Any, ClassVar, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from ._identifiers import _warn_prose_overshoot
from ._evidence import Species
from ._enums import (
    AccessibilityImplication,
    BiologicalContextGrade,
    CellStateTrigger,
    DiseaseContext,
    DualLocPartnerCompartment,
    ModulationCategory,
    ModulationDirection,
    Orientation,
    PrimaryCompartment,
    RestrictedLineage,
    TissuePresence,
    _CANCER_VOCAB,
    _STATE_INDUCED_CATEGORIES,
    _assert_short_canonical,
)

# ---- biological context (section 2) ---------------------------------------


class ExpressionRow(BaseModel):
    """One ``(tissue × cell_type × disease_context)`` expression observation.

    Tissue and cell-type are the same pivot — where the protein was seen — so
    they live on one self-describing row rather than two cross-referenced
    arrays. Each row carries its OWN disease context (``disease_context`` enum
    + free-text ``disease_label``) and ``present`` level, so a reader never
    walks from a cell row to a paired tissue row to learn its disease state.

    The same tissue/cell_type can appear twice (a normal baseline row + a
    disease row) with different ``present`` levels — both are kept, because the
    off-tumor baseline is load-bearing for toxicity even when the level matches
    the disease read. ``cell_type`` is ``None`` for a tissue-level observation
    with no resolved cell type. Names are free text — no ontology IDs for
    v1.0.0. See ``ExpressionObservation`` for the ``species`` /
    ``species_inferred`` contract.
    """

    model_config = ConfigDict(extra="forbid")

    tissue: str
    cell_type: str | None = None
    present: TissuePresence
    disease_context: DiseaseContext
    disease_label: str | None = None
    cell_states: list[str] = Field(default_factory=list)
    species: Species = "unspecified"
    species_inferred: bool = False
    cited_evidence_ids: list[str] = Field(default_factory=list)


class TissueContext(BaseModel):
    """DEPRECATED (v1 only). Superseded by :class:`ExpressionRow`.

    Retained so the v1 ``biology_compiler`` Managed Agent — which emits
    ``tissues`` / ``cell_types`` and validates against the shared
    ``BiologicalContext`` — still reproduces. The v2 path leaves this empty and
    populates ``expression`` instead. Delete when v1 reproducibility is retired.
    """

    model_config = ConfigDict(extra="forbid")

    tissue: str | None = None
    cell_type: str | None = None
    present: TissuePresence
    disease_context: DiseaseContext
    # Specific disease name when ``disease_context`` can't name it on its own
    # (e.g. "Fabry disease", "diabetic nephropathy", "lung adenocarcinoma").
    # Free text; null for a plain normal read or a generic unnamed tumor. The
    # viewer shows this in place of the bare enum.
    disease_label: str | None = Field(default=None, max_length=120)
    cell_states: list[str] = Field(default_factory=list)
    species: Species = "unspecified"
    species_inferred: bool = False
    cited_evidence_ids: list[str] = Field(default_factory=list)


class CellTypeContextV1(BaseModel):
    """DEPRECATED (v1 only). Superseded by :class:`ExpressionRow`. See
    :class:`TissueContext` for why it's retained."""

    model_config = ConfigDict(extra="forbid")

    cell_type: str
    ontology_id: str | None = None
    present_in_tissues: list[str] = Field(default_factory=list)
    species: Species = "unspecified"
    species_inferred: bool = False
    cited_evidence_ids: list[str] = Field(default_factory=list)


class DualLocalization(BaseModel):
    """One non-primary compartment the protein also occupies."""

    model_config = ConfigDict(extra="forbid")

    compartment: str
    fraction_estimate: float | None = None
    condition: str | None = None
    rationale: str = Field(
        default="",
        description=(
            "Why this compartment - name the assay (IF / fractionation / IHC / "
            "biotinylation / Atlas annotation), cell type, and permeabilization "
            "status, with inline (a2_evi_NN) cites per claim. Soft target "
            "<=300 chars (overshoots warned but accepted). Defaults to "
            " "
            "for backward-compat with legacy records loaded from D1 / on-disk "
            "snapshots that pre-date this field; new annotator runs must fill it."
        ),
    )
    cited_evidence_ids: list[str] = Field(default_factory=list)

    _PROSE_TARGETS: ClassVar[dict[str, int]] = {"rationale": 300}

    @field_validator("compartment")
    @classmethod
    def _short_compartment(cls, v: str) -> str:
        return _assert_short_canonical(v, "DualLocalization.compartment")

    @model_validator(mode="after")
    def _warn_soft_target_overshoot(self) -> "DualLocalization":
        _warn_prose_overshoot(self, type(self)._PROSE_TARGETS)
        return self


# Closed enum for membrane-subdomain assignments. Free text let models emit
# "cilia" / "primary cilium" / "Primary Cilium" for the same biology, which
# broke grouping queries; the enum collapses that to a canonical token. The
# ``mode="before"`` coercion below normalizes legacy free-text values so
# already-stored records (D1 rows, viewer snapshots) still load.
MembraneSubdomainName = Literal[
    "lipid_raft",
    "tight_junction",
    "primary_cilium",
    "apical_membrane",
    "basolateral_membrane",
    "immune_synapse",
    "focal_adhesion",
    "caveolae",
    "other",
]

# Synonym → canonical map applied AFTER whitespace/hyphen normalization
# (lowercase, strip, collapse runs of space/hyphen to a single underscore).
# Anything not present here — including inner-leaflet / cytoplasmic-face
# anchors, which are not surface-accessible — coerces to ``"other"`` rather
# than raising, so no legacy record is ever rejected on load.
_MEMBRANE_SUBDOMAIN_SYNONYMS: dict[str, str] = {
    # primary cilium
    "cilia": "primary_cilium",
    "cilium": "primary_cilium",
    "primary_cilium": "primary_cilium",
    "ciliary": "primary_cilium",
    "ciliary_membrane": "primary_cilium",
    # lipid raft
    "lipid_raft": "lipid_raft",
    "lipid_rafts": "lipid_raft",
    "raft": "lipid_raft",
    "rafts": "lipid_raft",
    "membrane_raft": "lipid_raft",
    # apical membrane
    "apical": "apical_membrane",
    "apical_membrane": "apical_membrane",
    "apical_surface": "apical_membrane",
    # basolateral membrane
    "basolateral": "basolateral_membrane",
    "basolateral_membrane": "basolateral_membrane",
    # tight junction
    "tight_junction": "tight_junction",
    "tight_junctions": "tight_junction",
    "zonula_occludens": "tight_junction",
    # immune synapse
    "immune_synapse": "immune_synapse",
    "immunological_synapse": "immune_synapse",
    "immunologic_synapse": "immune_synapse",
    # focal adhesion
    "focal_adhesion": "focal_adhesion",
    "focal_adhesions": "focal_adhesion",
    # caveolae
    "caveolae": "caveolae",
    "caveola": "caveolae",
    "caveolar": "caveolae",
}

# Canonical tokens that pass straight through (the Literal members).
_MEMBRANE_SUBDOMAIN_CANONICAL: frozenset[str] = frozenset(
    {
        "lipid_raft",
        "tight_junction",
        "primary_cilium",
        "apical_membrane",
        "basolateral_membrane",
        "immune_synapse",
        "focal_adhesion",
        "caveolae",
        "other",
    }
)


def _coerce_membrane_subdomain(value: str) -> str:
    """Normalize a free-text subdomain to a canonical ``MembraneSubdomainName``.

    Lowercase + strip, collapse any run of spaces / hyphens / underscores to a
    single underscore, then map through the synonym table. Already-canonical
    values pass through; anything unrecognized coerces to ``"other"`` — the
    field is a closed enum for NEW data but never rejects legacy data.
    """
    normalized = re.sub(r"[\s\-_]+", "_", value.strip().lower()).strip("_")
    if normalized in _MEMBRANE_SUBDOMAIN_CANONICAL:
        return normalized
    return _MEMBRANE_SUBDOMAIN_SYNONYMS.get(normalized, "other")


class MembraneSubdomain(BaseModel):
    """One membrane subdomain assignment (lipid raft, tight junction, cilium...)."""

    model_config = ConfigDict(extra="forbid")

    subdomain: MembraneSubdomainName
    rationale: str = Field(
        default="",
        description=(
            "Why this microdomain — name the assay that assigned it (raft "
            "purification, cilium IF, polarized-epithelium IHC, immune-synapse "
            "co-cluster), cell type, and permeabilization status, with inline "
            "``(a2_evi_NN)`` cites. Soft target ≤200 chars (overshoots warned "
            'but accepted). Defaults to ``""`` for backward-compat with legacy '
            "records loaded from D1 / on-disk snapshots that pre-date this "
            "field; new annotator runs must fill it."
        ),
    )
    cited_evidence_ids: list[str] = Field(default_factory=list)

    _PROSE_TARGETS: ClassVar[dict[str, int]] = {"rationale": 200}

    @field_validator("subdomain", mode="before")
    @classmethod
    def _coerce_subdomain(cls, v: object) -> object:
        # Backward-compat: stored records carry FREE-TEXT subdomain values
        # ("lipid rafts", "Primary Cilium", "apical surface", or even an
        # inner-leaflet / cytoplasmic-face anchor that is not surface-
        # accessible). Normalize every string to a canonical token so the
        # closed enum never rejects legacy data; unrecognized → "other".
        if isinstance(v, str):
            return _coerce_membrane_subdomain(v)
        return v

    @model_validator(mode="after")
    def _warn_soft_target_overshoot(self) -> "MembraneSubdomain":
        _warn_prose_overshoot(self, type(self)._PROSE_TARGETS)
        return self


class SubcellularLocalization(BaseModel):
    """Where the protein lives, and how its localization is split."""

    model_config = ConfigDict(extra="forbid")

    primary_compartment: PrimaryCompartment
    rationale: str = Field(
        default="",
        description=(
            "Why this primary compartment - name the methods that pinned it "
            "(IF / fractionation / IHC / Atlas annotation / nonperm flow), "
            "cell type, and permeabilization status, with inline "
            "(a2_evi_NN) cites per claim. Soft target <=400 chars "
            '(overshoots warned but accepted). Defaults to "" for '
            "backward-compat with legacy records loaded from D1 / on-disk "
            "snapshots that pre-date this field; new annotator runs must "
            "fill it."
        ),
    )
    dual_localization: list[DualLocalization] = Field(default_factory=list)
    membrane_subdomains: list[MembraneSubdomain] = Field(default_factory=list)

    _PROSE_TARGETS: ClassVar[dict[str, int]] = {"rationale": 400}

    @model_validator(mode="after")
    def _warn_soft_target_overshoot(self) -> "SubcellularLocalization":
        _warn_prose_overshoot(self, type(self)._PROSE_TARGETS)
        return self


class AnatomicalAccessibilityObservation(BaseModel):
    """How the protein's anatomical orientation affects whether a systemic
    binder can physically reach it."""

    model_config = ConfigDict(extra="forbid")

    context: str
    orientation: Orientation
    accessibility_implication: AccessibilityImplication
    rationale: str = Field(
        ...,
        description="Why this orientation affects accessibility. Soft target ≤300 chars (overshoots warned but accepted).",
    )
    cited_evidence_ids: list[str] = Field(default_factory=list)

    _PROSE_TARGETS: ClassVar[dict[str, int]] = {"rationale": 300}

    @model_validator(mode="after")
    def _warn_soft_target_overshoot(self) -> "AnatomicalAccessibilityObservation":
        _warn_prose_overshoot(self, type(self)._PROSE_TARGETS)
        return self


class AccessibilityModulationObservation(BaseModel):
    """How surface presence/exposure shifts with cell state, tissue, or disease.

    The first five ``category`` values are verbatim from ``surface_triage``'s
    contextual ``reason`` taxonomy. The three optional sub-fields
    (``cell_state_trigger``, ``restricted_lineage``,
    ``dual_loc_partner_compartment``) port the rich descriptive substructure
    from the triage prompt into closed enums for catalog filtering.

    Validators enforce category-conditional pairing.
    """

    model_config = ConfigDict(extra="forbid")

    category: ModulationCategory
    category_other_label: str | None = None
    cell_state_trigger: CellStateTrigger | None = None
    restricted_lineage: RestrictedLineage | None = None
    dual_loc_partner_compartment: DualLocPartnerCompartment | None = None
    # ``baseline_context`` and ``modulating_state`` are the two endpoints
    # of a state contrast. Both optional (default None) so the merged-in
    # cell_states case — a single-context state observation where the
    # paper describes the protein's behavior in one state without a
    # comparison condition — emits as a row with both fields null. When
    # both are set, the row is a contrast pair (the original modulation
    # row shape); when both are null, it is a single-context observation
    # (the former cell_states row shape). Mixed (one set, one null) is
    # forbidden by ``_check_contrast_and_trigger_vocab`` — pick one
    # shape per row.
    baseline_context: str | None = None
    modulating_state: str | None = None
    # Up/down direction of the surface-pool change — orthogonal to the
    # favorable/restricted verdict in ``accessibility_implication``. Optional
    # (defaults ``unclear``) so v1 records emitted before this field validate.
    direction: ModulationDirection = "unclear"
    change: str = Field(
        ...,
        description="What changes between baseline_context and modulating_state. Soft target ≤300 chars (overshoots warned but accepted).",
    )
    accessibility_implication: str = Field(
        ...,
        description="What the change means for accessibility. Soft target ≤300 chars (overshoots warned but accepted).",
    )
    # Structured up/down direction of the change described in ``change`` /
    # ``accessibility_implication``. Defaults to ``"unclear"`` so records
    # predating this field stay valid and the viewer shows no glyph for them.
    direction: ModulationDirection = "unclear"
    species: Species = "unspecified"
    species_inferred: bool = False
    cited_evidence_ids: list[str] = Field(default_factory=list)

    _PROSE_TARGETS: ClassVar[dict[str, int]] = {
        "change": 300,
        "accessibility_implication": 300,
    }

    @model_validator(mode="after")
    def _warn_soft_target_overshoot(self) -> AccessibilityModulationObservation:
        _warn_prose_overshoot(self, type(self)._PROSE_TARGETS)
        return self

    @model_validator(mode="after")
    def _check_category_conditionals(self) -> AccessibilityModulationObservation:
        if self.category == "other" and not self.category_other_label:
            raise ValueError(
                "AccessibilityModulationObservation.category='other' requires "
                "category_other_label"
            )
        if self.category != "other" and self.category_other_label is not None:
            raise ValueError(
                "AccessibilityModulationObservation.category_other_label must be None "
                f"when category={self.category!r}"
            )
        if self.cell_state_trigger is not None and (
            self.category not in _STATE_INDUCED_CATEGORIES
        ):
            raise ValueError(
                "AccessibilityModulationObservation.cell_state_trigger may be set only "
                f"when category is one of {sorted(_STATE_INDUCED_CATEGORIES)}; "
                f"got category={self.category!r}"
            )
        if (
            self.restricted_lineage is not None
            and self.category != "tissue_restricted_surface"
        ):
            raise ValueError(
                "AccessibilityModulationObservation.restricted_lineage may be set only "
                f"when category=='tissue_restricted_surface'; got category={self.category!r}"
            )
        if (
            self.dual_loc_partner_compartment is not None
            and self.category != "dual_localization"
        ):
            raise ValueError(
                "AccessibilityModulationObservation.dual_loc_partner_compartment may be "
                f"set only when category=='dual_localization'; got category={self.category!r}"
            )
        return self

    @model_validator(mode="after")
    def _check_contrast_and_trigger_vocab(self) -> AccessibilityModulationObservation:
        # Post-2.5.0 — a row is either a CONTRAST (both baseline_context
        # and modulating_state set, naming two different states) or a
        # SINGLE-CONTEXT observation (both null — the merged-in
        # cell_states case where the paper describes the protein in one
        # state without a comparison condition). One set and the other
        # null is an under-specified contrast and is rejected — emit
        # both, or neither.
        has_baseline = bool(
            self.baseline_context is not None and self.baseline_context.strip()
        )
        has_modulating = bool(
            self.modulating_state is not None and self.modulating_state.strip()
        )
        if has_baseline != has_modulating:
            raise ValueError(
                "AccessibilityModulationObservation: baseline_context and "
                "modulating_state must both be set (contrast row) or both be "
                "null (single-context state observation). Got "
                f"baseline_context={self.baseline_context!r}, "
                f"modulating_state={self.modulating_state!r}."
            )
        # A7.1 — when the row IS a contrast, the two endpoints must name
        # two DIFFERENT states (a documented change), not the same one
        # ("cells express X" is not a modulation contrast).
        if has_baseline and has_modulating:
            assert self.baseline_context is not None  # narrowing for ty
            assert self.modulating_state is not None
            if (
                self.baseline_context.strip().lower()
                == self.modulating_state.strip().lower()
            ):
                raise ValueError(
                    "AccessibilityModulationObservation contrast: "
                    "baseline_context and modulating_state must name two "
                    "DIFFERENT states. Drop rows that merely restate "
                    "expression context, or emit as a single-context "
                    "observation (both null)."
                )
        # A7.2 — the oncogenic_transformation trigger is cancer-specific; a
        # non-cancer disease state must not be coerced into it. Only
        # enforceable when the row carries a contrast pair (single-context
        # observations pass through — the trigger still has to match the
        # category, which is checked separately).
        if self.cell_state_trigger == "oncogenic_transformation" and has_baseline:
            text = (
                f"{self.baseline_context or ''} {self.modulating_state or ''}".lower()
            )
            if not any(v in text for v in _CANCER_VOCAB):
                raise ValueError(
                    "cell_state_trigger='oncogenic_transformation' requires a "
                    "cancer / tumor context in baseline_context or "
                    "modulating_state; use a different trigger for non-cancer "
                    "disease states."
                )
        return self


class BiologicalContext(BaseModel):
    """Section 2 — where, in what cell types/states, and under what
    conditions the protein presents at the surface.

    Schema 2.5.0 retired the standalone ``cell_states: list[StateContext]``
    field — empirically ~70% of cell_states rows duplicated information
    already structured in ``accessibility_modulation``, and the unique
    remainder (single-context state observations without a clean baseline ↔
    modulating contrast) is now absorbed into
    ``AccessibilityModulationObservation`` rows with
    ``baseline_context=None`` + ``modulating_state=None``. Legacy records
    carrying a populated ``cell_states`` field are loadable — a
    ``model_validator(mode="before")`` drops the legacy data and emits a
    warning (re-annotate to recover the state content as modulation rows).
    """

    model_config = ConfigDict(extra="forbid")

    # v2: one self-describing (tissue × cell_type × disease_context) row each.
    expression: list[ExpressionRow] = Field(default_factory=list)
    # DEPRECATED (v1 only) — the v1 biology_compiler emits these; v2 leaves
    # them empty and populates ``expression``. Retained for v1 reproducibility.
    tissues: list[TissueContext] = Field(default_factory=list)
    cell_types: list[CellTypeContextV1] = Field(default_factory=list)
    subcellular_localization: SubcellularLocalization
    anatomical_accessibility: list[AnatomicalAccessibilityObservation] = Field(
        default_factory=list
    )
    accessibility_modulation: list[AccessibilityModulationObservation] = Field(
        default_factory=list
    )
    # A2 rollup (the A2 analog of ``SurfaceEvidence.evidence_grade``):
    # how well-characterized + internally consistent the biological-context
    # picture is, graded across the five A2 axes above. Emitted by the
    # ``biological_context_grade`` builder. Defaults so records predating the
    # rollup still validate.
    biological_context_grade: BiologicalContextGrade = "absent"
    grade_rationale: str = Field(
        default="",
        description="Why this biological_context_grade. Soft target ≤300 chars.",
    )
    grade_cited_evidence_ids: list[str] = Field(default_factory=list)

    @model_validator(mode="before")
    @classmethod
    def _drop_legacy_cell_states(cls, data: Any) -> Any:
        """Schema 2.5.0 retired ``BiologicalContext.cell_states``. Old
        records (≤ 2.4.0) emit this field; absorb-on-load by dropping it
        so the record still parses. State content is permanently lost
        for those records — re-annotate to populate the corresponding
        single-context ``accessibility_modulation`` rows."""
        if isinstance(data, dict) and "cell_states" in data:
            dropped = data.pop("cell_states")
            if dropped:
                import warnings

                warnings.warn(
                    f"BiologicalContext: dropped {len(dropped)} legacy "
                    "cell_states row(s) on load (schema 2.5.0 merged "
                    "cell_states into accessibility_modulation). "
                    "Re-annotate to recover the state content as "
                    "single-context modulation rows.",
                    DeprecationWarning,
                    stacklevel=2,
                )
        return data
