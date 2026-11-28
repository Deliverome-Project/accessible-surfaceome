"""Closed enums and canonical string validators for SurfaceomeRecord v1.0.0."""

from __future__ import annotations

from typing import Literal


# ===========================================================================
# SurfaceomeRecord v1.0.0 — surface-accessibility deep-dive record.
#
# Two structurally separated regions:
#   * ``deterministic_features`` — verbatim tool output, populated by the
#     orchestrator. The agent never writes here; a validator on
#     :class:`SurfaceomeRecordDraft` rejects any attempt to populate it.
#   * the LLM-synthesis blocks (``executive_summary``, ``surface_evidence``,
#     ``biological_context``, ``accessibility_risks``, ``filters``) — the
#     agent's work.
# Evidence + search log live at the top level and are referenced from both.
# Field order mirrors the viewer mockup so JSON-reading humans see the same
# scientific flow.
#
# Several enums are intentionally **hybrid** — a closed list plus an
# ``"other"`` escape hatch with a required ``*_other_label`` and a validator
# enforcing ``category == "other" ↔ label is not None``.
# ===========================================================================


# ---- closed enums ---------------------------------------------------------

TriageSignal = Literal[
    "likely_accessible",
    "possibly_accessible",
    "unlikely",
    "unknown",
]

# Adds explicit ``"no"`` (PR follow-up after the design review): when
# the synthesizer's read is "this protein is confidently NOT on the
# surface", the catalog should be able to distinguish that from the
# weaker ``"uncertain"`` (no signal either way). Mirrors the triage
# ``verdict="no"`` end of the scale.
SurfaceAccessibility = Literal["high", "moderate", "low", "uncertain", "no"]
EvidenceGrade = Literal[
    "direct_multi_method",
    "direct_single_method",
    "supportive_but_indirect",
    "conflicting",
    "weak",
]
# A2 analog of ``EvidenceGrade``: how well-characterized and internally
# consistent the biological-context picture (expression / cell_states /
# subcellular_localization / anatomical_accessibility /
# accessibility_modulation) is. Rolled up by the A2 ``biological_context_grade``
# builder and surfaced flat on ``BiologicalContext`` (mirroring how
# ``SurfaceEvidence.evidence_grade`` sits flat). Values run high → low coverage.
BiologicalContextGrade = Literal[
    "rich",
    "moderate",
    "sparse",
    "absent",
]
Confidence = Literal["high", "moderate", "low"]
StateDependence = Literal["low", "moderate", "high", "unclear"]
# Subcategory = ARCHITECTURE only — how the protein sits in the
# membrane. Function lives on the separate ``ProteinFamily`` axis.
# Slimmed in the SURFACE-Bind alignment (Balbi et al. 2026 PNAS,
# doi:10.1073/pnas.2506269123): the SURFACE-Bind taxonomy splits
# function (Receptor / Enzyme / Transporter / Miscellaneous) from
# architectural detail (which SURFACE-Bind doesn't enumerate to
# this depth — we keep our own architecture axis).
#
# Removed values: ``ion_channel`` and ``transporter`` were functional,
# not architectural — they now flow to ``ProteinFamily=transporter``
# with ``Subcategory=multi_pass``. ``GPCR`` stays here as a common-
# name shortcut for the 7TM heptahelical architecture (the canonical
# functional use, but the name labels architecture in this taxonomy).
Subcategory = Literal[
    "single_pass_T1",
    "single_pass_T2",
    "multi_pass",
    "GPCR",
    "GPI_anchored",
    "tetraspanin",
    "other",
]

# ProteinFamily = FUNCTIONAL family. Mirrors SURFACE-Bind's four main
# classes verbatim (Balbi et al. 2026 PNAS), dropping the
# bookkeeping ``unclassified`` / ``unmatched`` since those reflect
# their mapping-pipeline state rather than biology.
ProteinFamily = Literal[
    "receptor",
    "enzyme",
    "transporter",
    "miscellaneous",
]
# Headline risks — slimmed from 11 → 5 after the redundancy audit.
# Each remaining value names a real load-bearing risk that the reader
# can't easily reconstruct from another structured field.
#
# Removed values + replacement signal:
#   * ``ecd_too_small`` → read ``filters.ecd_accessibility_class``
#     (small / minimal / none) — the headline flag was a binary
#     restatement of the same field.
#   * ``restricted_subdomain`` → read
#     ``accessibility_risks.restricted_subdomain.present`` — the
#     headline flag was a direct copy.
#   * ``antibody_validation_weak`` → read
#     ``surface_evidence.evidence_grade`` (weak / conflicting); per-
#     antibody detail lives in ``AntibodyRef.validation_strategy``.
#   * ``low_endogenous_expression`` → read the DERIVED
#     ``filters.low_endogenous_expression`` (computed deterministically
#     from ``filters.expression_level`` + ``expression_breadth`` — see
#     the field's docstring for the exact rule), so the headline list
#     can't drift from the filter the catalog filters on.
#   * ``ligand_unknown`` → not a "risk"; orphan-receptor status now
#     lives on ``filters.has_known_ligand: bool``.
#   * ``other`` → forbidden escape hatch. If the risk doesn't fit one
#     of the five remaining values, raise it in
#     ``executive_summary.one_paragraph`` instead and let the reader
#     see the prose.
HeadlineRisk = Literal[
    "shed_form",
    "secreted_form",
    "co_receptor",
    "epitope_masked",
    "isoform_decoy",
]

ExpressionLevel = Literal["high", "moderate", "low", "absent"]
ExpressionBreadth = Literal["pan_tissue", "broad", "restricted", "rare"]
SurfaceSpecificity = Literal["surface_dominant", "mixed", "mostly_intracellular"]
EvidenceDensity = Literal["low", "moderate", "high"]
ECDAccessibilityClass = Literal["large", "moderate", "small", "minimal", "none"]

MethodFamily = Literal[
    "flow_cytometry",
    "immunofluorescence",
    "immunohistochemistry",
    "mass_spec",
    "biotinylation",
    "glycoproteomics",
    "proximity_labeling",
    "fractionation",
    # Functional engagement / pharmacology demonstrations of surface
    # access — antibody-mediated tumor killing in xenografts, ADC
    # efficacy, surface-targeted photo-tag labeling, FRET-on-surface,
    # radioligand binding. Use ``functional_surface_assay`` instead of
    # ``other`` for these; ``other`` stays for true catch-all cases
    # the bucket list doesn't cover.
    "functional_surface_assay",
    "other",
]
MethodSubclass = Literal[
    "live_cell_flow",
    "fixed_cell_flow",
    "nonpermeabilized_IF",
    "permeabilized_IF",
    "IHC_membranous",
    # Non-membranous IHC — tissue staining that reports expression
    # without a described membrane-pattern. Supportive-but-indirect:
    # the protein is present in the tissue but the assay does not
    # localize it to the cell surface. ``IHC_membranous`` is reserved
    # for explicit membrane-pattern staining.
    "IHC",
    "surface_biotinylation",
    "cell_surface_capture",
    "N_glycoproteomics",
    "plasma_membrane_fractionation",
    "whole_cell_proteomics",
    # Functional / pharmacological readouts that imply surface access
    # without direct staining or isolation of the protein: ADC
    # killing, anti-target-mediated tumor depletion, CAR-T cytotoxicity
    # against target+ cells, radioligand binding on live cells,
    # surface-restricted small-molecule probes. The functional
    # readout is impossible without surface access, so this counts as
    # DIRECT surface evidence (anti-pattern caps in the prompt apply).
    "functional_surface_assay",
    # True fallback for novel / hybrid methods the enum does not cover.
    # Prefer over ``unknown`` whenever the method is identified but
    # does not fit a named subclass.
    "other",
    "unknown",
]
Permeabilization = Literal[
    "live_cell",
    "nonpermeabilized",
    "permeabilized",
    "fixed_unknown",
    "unknown",
]
ExpressionSystem = Literal[
    "endogenous",
    "overexpression",
    "knock_in_tag",
    "mixed",
    "unknown",
]
AccessibilityRelevance = Literal[
    "direct_surface_accessibility",
    "supports_surface_localization",
    "supports_membrane_association",
    "expression_only",
    "weak_or_ambiguous",
]
SurfaceClaimType = Literal[
    "surface_accessible",
    "plasma_membrane_localized",
    "membrane_fraction_enriched",
    "cell_junction_localized",
    "apical_or_luminal",
    "secreted_or_shed",
    "intracellular_pool",
    "unclear",
]
AntibodyClonality = Literal["monoclonal", "polyclonal", "recombinant", "unknown"]
AntibodyEpitopeRegion = Literal[
    "extracellular",
    "intracellular",
    "conformational",
    "isoform_specific",
    "unknown",
]
ValidationStrategy = Literal[
    "genetic_KO",
    "siRNA_knockdown",
    "CRISPR_KO",
    "orthogonal_method",
    "ip_ms_pulldown",
    "isoform_specific_KO",
    "overexpression_reference",
    "vendor_claim_only",
    "none",
    "unknown",
]
ValidationStrength = Literal["strong", "moderate", "weak", "none", "unknown"]
SampleType = Literal[
    "primary_human_tissue",
    "primary_human_cell",
    "patient_sample",
    "patient_derived_organoid",
    "iPSC_derived",
    "established_cell_line",
    "xenograft",
    "ex_vivo",
    "unknown",
]
MeasurementType = Literal[
    "RNA",
    "bulk_protein",
    "IHC_protein",
    "single_cell_RNA",
    "unknown",
]
ContradictionType = Literal[
    "intracellular_pool",
    "alternative_localization",
    "secreted_only",
    "cell_line_specific_absence",
    "antibody_conflict",
    "proteomics_conflict",
    "isoform_conflict",
    "other",
]
ContradictionSeverity = Literal["high", "moderate", "low", "unclear"]

TissuePresence = Literal["high", "moderate", "low", "absent", "mixed", "unknown"]
DiseaseContext = Literal[
    "normal",
    "tumor",
    "tumor_adjacent",
    "other_disease",
    "mixed",
    "unknown",
]
PrimaryCompartment = Literal[
    "plasma_membrane",
    "endosome",
    "lysosome",
    "ER",
    "Golgi",
    "mitochondrion",
    "nucleus",
    "cytosol",
    "secreted",
    "other",
]
Orientation = Literal[
    "blood_interstitial_facing",
    "luminal_facing",
    "apical",
    "basolateral",
    "lateral",
    "junction_restricted",
    "ciliary",
    "synaptic",
    "matrix_facing",
    "unknown",
]
AccessibilityImplication = Literal[
    "favorable",
    "restricted",
    "context_dependent",
    "unclear",
]
ModulationCategory = Literal[
    # First five are VERBATIM from surface_triage's contextual `reason`
    # taxonomy so cross-agent vocabulary stays in sync.
    "cell_state_induced",
    "tissue_restricted_surface",
    "lysosomal_exocytosis",
    "dual_localization",
    "stable_surface_attachment",
    # Deep-dive expansions — roll up to the broader triage category at
    # cross-validation time.
    "activation_induced",
    "stress_induced",
    "disease_state_induced",
    "polarization_dependent",
    "post_translational_dependent",
    "developmental_stage",
    "none",
    "other",
    "unknown",
]
# Direction of the surface-pool change — orthogonal to the favorable/restricted
# accessibility verdict, so the viewer can show the up/down arrow independently
# of the risk grade.
ModulationDirection = Literal[
    "increases",
    "decreases",
    "bidirectional",
    "no_change",
    "unclear",
]
CellStateTrigger = Literal[
    "ER_stress",
    "heat_shock",
    "oxidative_stress",
    "DNA_damage_response",
    "apoptosis",
    "necroptosis",
    "oncogenic_transformation",
    "infection_viral",
    "infection_bacterial",
    "immune_activation",
    "antigen_stimulation",
    "cytokine_stimulation",
    "hypoxia",
    "nutrient_deprivation",
    "hyperthermia",
    "mechanical_stress",
    "other",
    "unknown",
]
# Coarse induction-context bucket for the catalog `induction_trigger`
# filter — the dominant CellStateTrigger across a record's
# accessibility_modulation rows, grouped so the catalog can ask "show me
# stimulus-induced surface candidates" at one level instead of 18.
InductionTrigger = Literal[
    "none",
    "oncogenic",
    "immune",
    "stress_hypoxia",
    "cell_death",
    "infection",
    "other",
]
RestrictedLineage = Literal[
    "germline_reproductive",
    "embryonic_developmental",
    "hematopoietic",
    "neural",
    "epithelial",
    "endothelial",
    "muscle",
    "endocrine",
    "specialized_somatic_other",
    "other",
    "unknown",
]
DualLocPartnerCompartment = Literal[
    "ER",
    "Golgi",
    "endosome",
    "lysosome",
    "mitochondrion",
    "nucleus",
    "cytosol",
    "secretory_vesicle",
    "other",
    "unknown",
]

# accessibility_modulation category-conditional pairings (validator support).
_STATE_INDUCED_CATEGORIES: frozenset[str] = frozenset(
    {
        "cell_state_induced",
        "stress_induced",
        "activation_induced",
        "disease_state_induced",
        "lysosomal_exocytosis",
    }
)

# Cancer-context vocabulary — gates the oncogenic_transformation trigger so a
# non-cancer disease state can't be mapped into it (A7.2). Substring match,
# case-insensitive.
_CANCER_VOCAB: tuple[str, ...] = (
    "tumor",
    "tumour",
    "cancer",
    "carcinoma",
    "malignan",
    "oncogen",
    "metasta",
    "neoplas",
    "sarcoma",
    "leukemia",
    "leukaemia",
    "lymphoma",
    "glioma",
    "glioblastoma",
    "melanoma",
    "adenocarcinoma",
)

# Clause markers that signal a value is a sentence, not a canonical name —
# rejected in compartment / subdomain fields (A5.1).
_CLAUSE_MARKERS: tuple[str, ...] = (
    " upon ",
    " under ",
    " when ",
    " during ",
    " after ",
    " following ",
    " if ",
    " in response to ",
    " stimulat",
)


def _assert_short_canonical(value: str, field: str) -> str:
    """Reject sentence-like compartment / subdomain values (A5.1).

    Canonical organelle / microdomain names are short and condition-free; a
    clause-packed value ("endosome upon ligand stimulation") belongs in a
    ``condition`` field, not the name.
    """
    # Generous length backstop — the parenthetical + clause-marker guards below
    # catch the real "packed a sentence into the field" failure mode; the cap
    # only stops a genuine run-on. 60 admits the longest real organelle names
    # (e.g. "endoplasmic reticulum-Golgi intermediate compartment", 52 chars).
    if len(value) > 60:
        raise ValueError(
            f"{field} must be a short canonical name (≤60 chars), not a "
            f"sentence; got {value!r}. Move conditions out of the name."
        )
    if "(" in value or ")" in value:
        raise ValueError(f"{field} must not contain parentheticals; got {value!r}.")
    padded = f" {value.lower()} "
    for marker in _CLAUSE_MARKERS:
        if marker in padded:
            raise ValueError(
                f"{field} must be a canonical name, not a conditional clause; "
                f"got {value!r} (contains '{marker.strip()}')."
            )
    return value


TerminalOrientation = Literal["extracellular", "cytoplasmic"]
OrthologyType = Literal["one2one", "one2many", "many2many"]
# AFDB bumps its model version periodically (v1→v6 between 2021 and
# 2026 for many entries; old versions are removed from the file
# server, so a stale ``v4`` URL is now a 404 for a sizable subset).
# The fetcher reads the real ``latestVersion`` from AFDB's metadata
# API at write time; we accept any vN through v9 in the schema and an
# ``"unknown"`` sentinel for the placeholder path. Widen further when
# v10+ ships.
AFDBVersion = Literal["v1", "v2", "v3", "v4", "v5", "v6", "v7", "v8", "v9", "unknown"]

RiskSeverity = Literal["high", "moderate", "low", "unknown"]
EvidenceStrength = Literal["strong", "moderate", "weak", "inferred"]
RestrictedSubdomainName = Literal[
    "apical",
    "junctional",
    "ciliary",
    "synaptic",
    "raft",
    "basolateral",
    "other",
    "unknown",
]
CoreceptorDependency = Literal["required", "modulatory", "none", "unknown"]
CoreceptorEvidenceBasis = Literal[
    "co_expression_only",
    "trafficking",
    "knockout",
    "mixed",
]
SecretedFormSource = Literal["alternative_splicing", "proteolytic", "both", "unknown"]
EpitopeMaskingMechanism = Literal[
    # OTHER — glycocalyx / N-/O-glycan shielding of the epitope.
    "glycan",
    # HETERO — a *different* protein in a hetero-complex covers the epitope
    # (e.g. CD19 over the CD81 large extracellular loop). Self-association
    # does NOT go here — use ``oligomerization``.
    "partner",
    # HOMO — the target's *own* homodimer / homo-oligomer interface buries
    # epitope surface (tetraspanin / claudin cis-clustering, GPCR or
    # receptor homodimers). Distinct from ``partner`` (a second protein) and
    # from ``conformational`` (a monomer closed/open state).
    "oligomerization",
    # OTHER — closed/open conformer occlusion intrinsic to the monomer.
    "conformational",
    # OTHER — epitope removed by proteolytic cleavage.
    "cleaved",
    "none",
]
EpitopeMaskingSeverity = Literal["high", "moderate", "low", "none"]
