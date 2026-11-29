/**
 * Deep-dive filter taxonomy types — shared by the catalog filter panel
 * (`components/CatalogTable/CatalogTable.tsx`) and the upload-compare
 * tool (`components/CompareTool/CompareTool.tsx`).
 */

export type DdEnumKey =
  | "surface_accessibility"
  | "confidence"
  | "state_dependence"
  | "surface_call_reason"
  | "subcategory"
  | "llm_family"
  | "primary_compartment"
  | "restricted_subdomain_kind"
  | "secreted_form_source"
  | "surface_bind_targetability"
  | "surface_bind_main_class"
  | "evidence_grade"
  | "evidence_density"
  | "n_papers_selected_band"
  | "ecd_accessibility_class"
  | "expression_level"
  | "expression_breadth"
  | "surface_specificity"
  | "co_receptor_dependency"
  // Derived ECD-identity bands (binned from the numeric *_ecd_pct_identity
  // record fields in pickDeepDiveFilters / the Worker).
  | "cyno_ortholog_ecd"
  | "mouse_ortholog_ecd"
  | "max_paralog_ecd"
  | "induction_trigger"
  // Deterministic transmembrane-topology band (DeepTMHMM canonical_topology).
  | "tm_count_band"
  // Surface-evidence method facets (multi-valued: a gene carries every
  // method category it has a methods row for). See projectSurfaceMethods.
  | "surface_method_direct"
  | "surface_method_supporting";

export type DdBoolKey =
  | "has_known_ligand"
  | "low_endogenous_expression"
  | "overexpression_surface_localization_observed"
  | "has_shed_form"
  | "has_secreted_form"
  | "has_epitope_masking"
  | "has_restricted_subdomain"
  | "n_term_extracellular"
  | "c_term_extracellular"
  | "tumor_associated"
  | "has_live_cell_surface_evidence"
  | "is_homo_oligomer"
  // Deterministic transmembrane presence (DeepTMHMM canonical_topology).
  | "has_tm"
  // Any direct surface method in an endogenous / mixed / knock-in system.
  | "has_native_direct_surface_evidence";

/**
 * Provenance bucket used by the catalog filter panel to partition
 * deep-dive fields under the Deep Dive group.
 *
 * **The contract — what makes a field `deterministic`:** the value is
 * derived purely from tool output on the protein sequence (DeepTMHMM
 * topology, AlphaFold pLDDT, Compara %-identity, SURFACE-Bind MaSIF
 * patch scoring). Re-running the same tool on the same sequence gives
 * the same value, regardless of which deep-dive agent ran. No LLM
 * inclusion judgement enters the chain.
 *
 * **What is NOT `deterministic`, even when the final transform is
 * mechanical:** a field whose input depends on what the LLM chose to
 * include. Example: `evidence_density` buckets `len(evidence_rows)`
 * with fixed thresholds, but the agent's pick of which rows to include
 * is LLM-driven, so the bucket value reflects that judgement. That's
 * `llm` provenance even though the bucketing itself is a one-liner.
 *
 * - `llm` — synthesizer rollups (re-derived from the merged A1+A2
 *   evidence ledger but still an LLM judgement), and any mechanical
 *   downstream transforms of LLM-pulled inputs.
 * - `deterministic` — tool-derived readouts on the sequence only.
 *
 * The catalog filter panel renders three collapsible subsections:
 * "Surface call" (`provenance === "llm" && !isRisk`), "Risks"
 * (`isRisk`, orthogonal to provenance), and "Deterministic"
 * (`provenance === "deterministic"`). `isRisk` is a topical tag, not a
 * provenance value — the risk fields keep their `llm` provenance.
 *
 * The same provenance split is used by the gene-page FiltersCard at
 * `viewer/components/surfaceome/FiltersCard/FiltersCard.tsx`.
 */
export type DdProvenance = "llm" | "deterministic";

export interface DdEnumSpec {
  key: DdEnumKey;
  label: string;
  values: readonly string[];
  /** Key into the `tooltips` map for the InfoTip body. */
  tooltipKey: string;
  /** LLM-rollup vs deterministic-tool readout. */
  provenance: DdProvenance;
  /** Accessibility-risk topical tag. Orthogonal to `provenance` — a
   *  risk field keeps its `llm`/`deterministic` provenance but is
   *  surfaced under the catalog's "Risks" subsection rather than the
   *  "Surface call" one. Undefined = not a risk. */
  isRisk?: boolean;
  /** Optional per-value display label override. When a value isn't in
   *  the map (or the map is absent), the renderer falls back to
   *  `prettyEnum(value)`. Used where the raw snake_case value
   *  prettifies poorly — e.g. `pmhc_only_intracellular` →
   *  "Pmhc Only Intracellular" — so the reader sees a human-facing
   *  label instead of a mangled token. */
  valueLabels?: Readonly<Record<string, string>>;
  /** Multi-valued facet: the row carries a string[] and passes when ANY of
   *  its values is selected (OR within the field, AND across fields, same
   *  as single-valued facets). */
  multi?: boolean;
}

export interface DdBoolSpec {
  key: DdBoolKey;
  label: string;
  tooltipKey: string;
  /** LLM-rollup vs deterministic-tool readout. */
  provenance: DdProvenance;
  /** Accessibility-risk topical tag (see `DdEnumSpec.isRisk`). */
  isRisk?: boolean;
}
