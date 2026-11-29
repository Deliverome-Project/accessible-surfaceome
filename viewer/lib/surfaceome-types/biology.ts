/*
 * Biological context types — expression rows, subcellular localization,
 * anatomical accessibility, and accessibility modulation.
 */

import type { DiseaseContext, Species, TissueLevel } from "./core";

// ============================================================
// Biological context
// ============================================================

export type Compartment =
  | "plasma_membrane"
  | "endosome"
  | "lysosome"
  | "ER"
  | "Golgi"
  | "mitochondrion"
  | "nucleus"
  | "cytosol"
  | "secreted"
  | "other";

export type AnatomicalOrientation =
  | "blood_interstitial_facing"
  | "luminal_facing"
  | "apical"
  | "basolateral"
  | "lateral"
  | "junction_restricted"
  | "ciliary"
  | "synaptic"
  | "matrix_facing"
  | "unknown";

export type AccessibilityImplication =
  | "favorable"
  | "restricted"
  | "context_dependent"
  | "unclear";

export type ModulationCategory =
  | "cell_state_induced"
  | "tissue_restricted_surface"
  | "lysosomal_exocytosis"
  | "dual_localization"
  | "stable_surface_attachment"
  | "activation_induced"
  | "stress_induced"
  | "disease_state_induced"
  | "polarization_dependent"
  | "post_translational_dependent"
  | "developmental_stage"
  | "none"
  | "other"
  | "unknown";

export type CellStateTrigger =
  | "ER_stress"
  | "heat_shock"
  | "oxidative_stress"
  | "DNA_damage_response"
  | "apoptosis"
  | "necroptosis"
  | "oncogenic_transformation"
  | "infection_viral"
  | "infection_bacterial"
  | "immune_activation"
  | "antigen_stimulation"
  | "cytokine_stimulation"
  | "hypoxia"
  | "nutrient_deprivation"
  | "hyperthermia"
  | "mechanical_stress"
  | "other"
  | "unknown";

export type RestrictedLineage =
  | "germline_reproductive"
  | "embryonic_developmental"
  | "hematopoietic"
  | "neural"
  | "epithelial"
  | "endothelial"
  | "muscle"
  | "endocrine"
  | "specialized_somatic_other"
  | "other"
  | "unknown";

export type DualLocPartnerCompartment =
  | "ER"
  | "Golgi"
  | "endosome"
  | "lysosome"
  | "mitochondrion"
  | "nucleus"
  | "cytosol"
  | "secretory_vesicle"
  | "other"
  | "unknown";

/** One (tissue × cell_type × disease_context) expression observation —
 *  the v2 unification of TissueContext + CellTypeContext. Self-describing:
 *  each row carries its own disease context + present level. */
export interface ExpressionRow {
  tissue: string;
  /** The specific cell type when named; null for a tissue-level row. */
  cell_type: string | null;
  present: TissueLevel;
  disease_context: DiseaseContext;
  /** Free-text specific disease (e.g. "clear-cell renal carcinoma"). */
  disease_label: string | null;
  cell_states: string[];
  species?: Species;
  species_inferred?: boolean;
  cited_evidence_ids: string[];
}

/** DEPRECATED (v1 only). Superseded by ExpressionRow; retained so v1
 *  records still type-check. */
export interface TissueContext {
  tissue: string;
  /** Optional cell-type narrowing for the tissue observation (e.g. a
   *  specific epithelial subtype). Older records omit it. */
  cell_type?: string | null;
  present: TissueLevel;
  disease_context: DiseaseContext;
  /** Specific disease name when `disease_context` can't name it on its own
   *  (e.g. "Fabry disease"). Optional — older records omit it. */
  disease_label?: string | null;
  cell_types: string[];
  cell_states: string[];
  species?: Species;
  species_inferred?: boolean;
  cited_evidence_ids: string[];
}

/** DEPRECATED (v1 only). Superseded by ExpressionRow. */
export interface CellTypeContext {
  cell_type: string;
  ontology_id: string;
  present_in_tissues: string[];
  /** Per-cell disease context / level / specific-disease label, so a
   *  cell-of-origin row is self-describing instead of inheriting from a
   *  paired tissue row. Optional — older records omit them. */
  disease_context?: DiseaseContext;
  present?: TissueLevel;
  disease_label?: string | null;
  species?: Species;
  species_inferred?: boolean;
  cited_evidence_ids: string[];
}

export interface DualLocalization {
  compartment: Compartment;
  fraction_estimate: number | null;
  condition: string | null;
  rationale: string;
  cited_evidence_ids: string[];
}

export interface MembraneSubdomain {
  subdomain: string;
  rationale: string;
  cited_evidence_ids: string[];
}

export interface SubcellularLocalization {
  primary_compartment: Compartment;
  rationale: string;
  dual_localization: DualLocalization[];
  membrane_subdomains: MembraneSubdomain[];
}

export interface AnatomicalAccessibilityObservation {
  context: string;
  orientation: AnatomicalOrientation;
  accessibility_implication: AccessibilityImplication;
  rationale: string;
  cited_evidence_ids: string[];
}

export interface AccessibilityModulationObservation {
  category: ModulationCategory;
  category_other_label: string | null;
  cell_state_trigger: CellStateTrigger | null;
  restricted_lineage: RestrictedLineage | null;
  dual_loc_partner_compartment: DualLocPartnerCompartment | null;
  /** Schema 2.5.0: both nullable. Contrast row has both set; single-
   *  context row (former cell_states block) has both null. */
  baseline_context: string | null;
  modulating_state: string | null;
  change: string;
  accessibility_implication: string;
  /** Up/down direction of the surface-pool change — orthogonal to the
   *  favorable/restricted verdict in `accessibility_implication`. Mirrors
   *  Pydantic's `direction: ModulationDirection = "unclear"` (always present). */
  direction: ModulationDirection;
  species?: Species;
  species_inferred?: boolean;
  cited_evidence_ids: string[];
}

export type ModulationDirection =
  | "increases"
  | "decreases"
  | "bidirectional"
  | "no_change"
  | "unclear";

export interface BiologicalContext {
  /** v2: one self-describing row per (tissue × cell_type × disease). */
  expression: ExpressionRow[];
  /** DEPRECATED (v1 only) — v2 leaves these empty. Schema 2.5.0
   *  retired ``cell_states`` entirely; single-context state observations
   *  now live in ``accessibility_modulation`` as rows with
   *  ``baseline_context: null`` + ``modulating_state: null``. */
  tissues: TissueContext[];
  cell_types: CellTypeContext[];
  subcellular_localization: SubcellularLocalization;
  anatomical_accessibility: AnatomicalAccessibilityObservation[];
  accessibility_modulation: AccessibilityModulationObservation[];
  /** A2 rollup — the A2 analog of SurfaceEvidence.evidence_grade: how
   *  well-characterized & internally consistent the A2 biological picture is
   *  (coverage × consistency across expression / localization / anatomical /
   *  modulation). */
  biological_context_grade: "rich" | "moderate" | "sparse" | "absent";
  grade_rationale: string;
  grade_cited_evidence_ids: string[];
}
