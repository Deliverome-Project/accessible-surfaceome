/**
 * Catalog preset metadata — keys, advisory copy, implied filter chips, and
 * human-facing descriptions for the toolbar chips and induction sub-axes.
 *
 * Predicate logic lives in `../catalog-presets.ts` alongside the Worker and
 * Python mirror invariants.
 */

export type PresetKey =
  | "all"
  | "canonical"
  | "likely"
  | "induced"
  | "cell_type_restricted";
export type InductionSubKey = "cancer" | "disease" | "stress" | "immune";

/** Standard advisory line appended (visually, via the InfoTip) to
 *  every preset description so the reader sees, without scrolling
 *  to the API page, that these shortlists only apply to genes that
 *  carry a deep-dive record. Non-deep-dive rows auto-drop on any
 *  non-"All" preset because there's no `deep_dive_filters` to
 *  evaluate — the count badge on a preset chip is therefore the
 *  population of (deep-dive ∩ predicate), never a subset of the
 *  full 6.5k-row universe. */
export const DEEP_DIVE_ONLY_NOTE =
  "Applies only to genes with a deep-dive record. " +
  "Non-deep-dive rows auto-exclude because the predicate reads " +
  "fields the catalog row doesn't carry.";

/** Per-preset map of deep-dive filter chips the preset's predicate
 *  REQUIRES to be set. Drives the "preset-implied" visual state on
 *  the More-filters chips so the reader can see which facet values
 *  are already in play before they refine. Keyed by the enum field
 *  key on `DeepDiveFilters`; the value is the set of allowed values.
 *
 *  Conditional rules (Canonical's `state_dependence=high` escape when
 *  `expression_level ∈ {moderate, high}` and Likely's `weak` +
 *  `STRUCTURAL_SURFACE_REASONS` carve-out) surface as the dominant set
 *  only — the bypass is documented in the preset description rather
 *  than visualized as an implied chip. Trying to encode it visually
 *  would require an OR-pill, which would clutter the row for marginal
 *  payoff. */
export const PRESET_IMPLIED_FILTERS: Record<
  PresetKey,
  Partial<Record<string, ReadonlySet<string>>>
> = {
  all: {},
  canonical: {
    evidence_grade: new Set([
      "direct_multi_method",
      "direct_single_method",
      "supportive_but_indirect",
    ]),
    confidence: new Set(["high", "moderate"]),
    surface_specificity: new Set(["surface_dominant", "mixed"]),
    // Dominant set only — `state_dependence=high` also passes when
    // `expression_level ∈ {moderate, high}` (see `passesCanonical`).
    state_dependence: new Set(["low", "moderate", "unclear"]),
    surface_accessibility: new Set(["high", "moderate"]),
    evidence_density: new Set(["high", "moderate"]),
    // ecd_accessibility_class intentionally dropped — see
    // passesCanonical docstring.
  },
  likely: {
    evidence_grade: new Set([
      "direct_multi_method",
      "direct_single_method",
      "supportive_but_indirect",
    ]),
    surface_specificity: new Set([
      "surface_dominant",
      "mixed",
      "mostly_intracellular",
    ]),
    state_dependence: new Set(["low", "moderate", "high", "unclear"]),
    surface_accessibility: new Set(["high", "moderate"]),
  },
  induced: {
    evidence_grade: new Set([
      "direct_multi_method",
      "direct_single_method",
      "supportive_but_indirect",
    ]),
    surface_specificity: new Set([
      "surface_dominant",
      "mixed",
      "mostly_intracellular",
    ]),
    state_dependence: new Set(["moderate", "high", "unclear"]),
    surface_accessibility: new Set(["high", "moderate"]),
    // surface_call_reason values implied by the predicate's OR clause.
    // Not strictly required (the predicate also matches on
    // induction_trigger), but worth highlighting in More filters so
    // the reader sees which reasons land here. The induction_trigger
    // chip set is computed dynamically from the active sub-axes — see
    // resolveImpliedTriggerSet() in CatalogTable.tsx.
    surface_call_reason: new Set([
      "cell_state_induced",
      "lysosomal_exocytosis",
    ]),
  },
  cell_type_restricted: {
    evidence_grade: new Set([
      "direct_multi_method",
      "direct_single_method",
      "supportive_but_indirect",
    ]),
    surface_specificity: new Set([
      "surface_dominant",
      "mixed",
      "mostly_intracellular",
    ]),
    state_dependence: new Set(["moderate", "high"]),
    surface_accessibility: new Set(["high", "moderate"]),
    surface_call_reason: new Set(["tissue_restricted_surface"]),
  },
};

export interface PresetMetadata {
  key: PresetKey;
  label: string;
  description: string;
}

export interface InductionSubMetadata {
  key: InductionSubKey;
  label: string;
  description: string;
}

/** Ordered display metadata for the toolbar preset chips — strictest tier first. */
export const PRESET_METADATA: readonly PresetMetadata[] = [
  {
    key: "all",
    label: "All",
    description: "Every catalog row, no preset filter.",
  },
  {
    key: "canonical",
    label: "Canonical",
    description:
      "The high-confidence surface shortlist: a confident " +
      "overall call — surface-dominant or mixed, accessible, dense evidence " +
      "(direct evidence, or supportive-but-indirect when primary compartment " +
      "is plasma membrane; weak and conflicting excluded). Full gate on the " +
      "API page.",
  },
  {
    key: "likely",
    label: "Likely",
    description:
      "Broader surface set than Canonical — meets the same surface-" +
      "accessibility bar but falls short on other criteria: admits " +
      "predominantly intracellular proteins with a surface fraction (e.g. SRC " +
      "via lysosomal exocytosis, HMGB1 via DAMP release) and stronger " +
      "state-dependence. This chip excludes Canonical genes; every Canonical " +
      "gene is also Likely, so select both chips to see the full Likely tier.",
  },
  {
    key: "induced",
    label: "Cell-state induced",
    description:
      "Subset of Likely that reaches the surface because of a cell-state " +
      "change — activation, stress, or oncogenic transformation — rather than " +
      "constitutively (SRC, CD63, HMGB1, C3). Defined by the deep dive's " +
      "surface-mechanism call (genuine state-induced surfacing), not by mere " +
      "tumour association; the oncogenic / immune / stress / infection trigger " +
      "is shown as the sub-chips.",
  },
  {
    key: "cell_type_restricted",
    label: "Cell-type restricted",
    description:
      "Subset of Likely with constitutive surface in specific cell types " +
      "only (ACP3 in prostate, AMHR2 in gonads, etc.). Different cell types — " +
      "not same cell across states.",
  },
];

export const INDUCTION_SUB_METADATA: readonly InductionSubMetadata[] = [
  {
    key: "cancer",
    label: "Cancer",
    description:
      "induction_trigger = oncogenic — surface form is induced by " +
      "oncogenic transformation specifically (TROP2-class cancer " +
      "overexpression, eSrc-class lysosomal-exocytosis pool). Split " +
      "off from Disease because oncogenic is the largest single " +
      "trigger in the cohort and conflating it with infection / cell-" +
      "death buries those rarer buckets.",
  },
  {
    key: "disease",
    label: "Other disease",
    description:
      "induction_trigger ∈ {cell_death, infection} — non-oncogenic " +
      "disease state (pyroptosis / necroptosis / immune-cell-death; " +
      "viral or bacterial infection). HMGB1-class DAMP release lives " +
      "here rather than under Cancer.",
  },
  {
    key: "stress",
    label: "Stress",
    description:
      "induction_trigger = stress_hypoxia — surface form responds to " +
      "hypoxia / ER stress / metabolic stress. Independent of " +
      "tumor / inflammation context.",
  },
  {
    key: "immune",
    label: "Immune",
    description:
      "induction_trigger = immune — surface form responds to immune " +
      "activation. Coarse umbrella for both constitutive-surface-with-" +
      "immune-modulation (KIR2DL1-class) and release-by-immune-" +
      "activation (HMGB1 DAMP-release pool); the prose distinguishes.",
  },
];
