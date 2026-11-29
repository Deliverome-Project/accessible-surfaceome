/**
 * Boolean-valued deep-dive filter specifications (`DD_BOOL_FIELDS`).
 */

import type { DdBoolSpec } from "./types";

export const DD_BOOL_FIELDS: readonly DdBoolSpec[] = [
  {
    key: "has_known_ligand",
    label: "Known ligand",
    tooltipKey: "catalog_has_known_ligand",
    provenance: "llm",
  },
  {
    key: "low_endogenous_expression",
    label: "Low endogenous expression",
    tooltipKey: "catalog_low_endogenous_expression",
    provenance: "llm",
    isRisk: true,
  },
  {
    key: "overexpression_surface_localization_observed",
    label: "Overexpression precedent",
    tooltipKey: "catalog_overexpression_precedent",
    provenance: "llm",
  },
  {
    key: "has_shed_form",
    label: "Shed form",
    tooltipKey: "catalog_shed_form",
    provenance: "llm",
    isRisk: true,
  },
  {
    key: "has_secreted_form",
    label: "Secreted form",
    tooltipKey: "catalog_secreted_form",
    provenance: "llm",
    isRisk: true,
  },
  {
    key: "has_epitope_masking",
    label: "Epitope masking",
    tooltipKey: "catalog_epitope_masking",
    provenance: "llm",
    isRisk: true,
  },
  {
    key: "has_restricted_subdomain",
    label: "Restricted subdomain",
    tooltipKey: "catalog_restricted_subdomain",
    provenance: "llm",
    isRisk: true,
  },
  {
    key: "n_term_extracellular",
    label: "N-term extracellular",
    tooltipKey: "catalog_n_term_extracellular",
    provenance: "deterministic",
  },
  {
    key: "c_term_extracellular",
    label: "C-term extracellular",
    tooltipKey: "catalog_c_term_extracellular",
    provenance: "deterministic",
  },
  // Deep-block rollups (from biological_context.tissues /
  // surface_evidence.methods).
  {
    key: "tumor_associated",
    label: "Tumor-associated",
    tooltipKey: "catalog_tumor_associated",
    provenance: "llm",
  },
  {
    key: "has_live_cell_surface_evidence",
    label: "Live-cell surface evidence",
    tooltipKey: "catalog_live_cell_evidence",
    provenance: "llm",
  },
  {
    // A direct surface method run where the protein is at its own
    // expression level (endogenous, mixed, knock-in tag) — not only in
    // overexpressing constructs, which can force surface localization.
    key: "has_native_direct_surface_evidence",
    label: "Direct evidence, native expression",
    tooltipKey: "catalog_native_direct_surface_evidence",
    provenance: "llm",
  },
  {
    // Schweke 2024 AF2 homo-oligomer prediction (PMID 38325366) —
    // sourced from `deterministic_features.homo_oligomerization.is_homo_oligomer`.
    // Schweke's atlas is POSITIVES-ONLY: a `false` (or absent) value
    // means "not in the predicted homomer refset", NOT "AF2 explicitly
    // disagrees" — this is a lower bound (the docstring on
    // `HomoOligomerizationFeatures` explicitly calls out EGFR + INSR
    // as known dimers Schweke under-calls). Useful as a structural
    // prior for filtering homo-oligomerization epitope-masking risk —
    // a `true` is a strong AF2-derived signal.
    key: "is_homo_oligomer",
    label: "Schweke homomer (AF2)",
    tooltipKey: "catalog_is_homo_oligomer",
    provenance: "deterministic",
    isRisk: true,
  },
  {
    // Transmembrane presence — `tm_helix_count > 0` from
    // deterministic_features.canonical_topology (DeepTMHMM v1.0.24).
    // Deterministic: identical DeepTMHMM run on the same sequence gives
    // the same value. The primary "does this protein span the membrane"
    // filter; pair with tm_count_band (single vs multi) for architecture.
    key: "has_tm",
    label: "Transmembrane",
    tooltipKey: "catalog_has_tm",
    provenance: "deterministic",
  },
];
