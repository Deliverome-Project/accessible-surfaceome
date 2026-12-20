/**
 * Enum-valued deep-dive filter specifications (`DD_ENUM_FIELDS`).
 */

import type { DdEnumSpec } from "./types";

/** Surface-method facet values, in the Supp Fig 13 order. */
const SURFACE_METHOD_VALUES = [
  "functional_surface_assay",
  "flow_cytometry",
  "immunofluorescence",
  "surface_biotin_pulldown",
  "cell_surface_capture_ms",
  "proximity_labeling",
  "immunohistochemistry",
  "other",
] as const;

const SURFACE_METHOD_LABELS: Readonly<Record<string, string>> = {
  functional_surface_assay: "Functional surface assay",
  flow_cytometry: "Flow cytometry",
  immunofluorescence: "Immunofluorescence",
  surface_biotin_pulldown: "Surface biotin pulldown",
  cell_surface_capture_ms: "Cell-surface capture MS",
  proximity_labeling: "Proximity labeling",
  immunohistochemistry: "Immunohistochemistry",
  other: "Other",
};

export const DD_ENUM_FIELDS: readonly DdEnumSpec[] = [
  {
    // Wire/storage name stays `surface_accessibility` everywhere (Pydantic,
    // records on disk, D1, Worker, /v1/* API consumers). Only the DISPLAY
    // LABEL changes — the field reads as a verdict graded by evidence
    // strength (best-case-state, capped by THE BRACKET in
    // surfaceome_synthesizer/prompts/system.md), not a steady-state
    // magnitude. "Accessibility" misled readers into expecting % surface;
    // "Surface verdict" is what it actually is. Pair with
    // `surface_specificity` for the proportion axis.
    key: "surface_accessibility",
    label: "Surface verdict",
    values: ["high", "moderate", "low", "uncertain", "no"],
    tooltipKey: "surface_accessibility",
    provenance: "llm",
  },
  {
    key: "confidence",
    label: "Confidence",
    values: ["high", "moderate", "low"],
    tooltipKey: "confidence",
    provenance: "llm",
  },
  {
    key: "state_dependence",
    label: "State dependence",
    values: ["low", "moderate", "high", "unclear"],
    tooltipKey: "state_dependence",
    provenance: "llm",
  },
  {
    key: "surface_call_reason",
    label: "Surface reason",
    values: [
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
    ],
    // User-facing display labels — plain biology language, not the
    // snake_case enum token. prettyEnum mangles a few of these
    // ("Pmhc Only Intracellular", "Gpi Anchored"), so spell them out.
    valueLabels: {
      classical_surface_receptor: "Single-pass",
      gpi_anchored: "GPI-anchored",
      multipass_with_exposed_loops: "Multi-pass",
      extracellular_face_protein: "Extracellular-face protein",
      stable_complex_partner: "Stable complex partner",
      cell_state_induced: "Cell-state induced",
      tissue_restricted_surface: "Tissue-restricted surface",
      lysosomal_exocytosis: "Lysosomal exocytosis",
      dual_localization: "Dual localization",
      stable_surface_attachment: "Stable surface attachment",
      cytoplasmic: "Cytoplasmic",
      nuclear: "Nuclear",
      mitochondrial_internal: "Mitochondrial (internal)",
      endomembrane_resident: "Endomembrane-resident",
      nuclear_envelope: "Nuclear envelope",
      inner_leaflet_anchored: "Inner-leaflet anchored",
      secreted_only: "Secreted only",
      pmhc_only_intracellular: "pMHC (intracellular only)",
      other: "Other",
    },
    tooltipKey: "catalog_surface_call_reason",
    provenance: "llm",
  },
  {
    key: "subcategory",
    label: "Architecture",
    values: [
      "single_pass_T1",
      "single_pass_T2",
      "multi_pass",
      "GPCR",
      "GPI_anchored",
      "tetraspanin",
      "other",
    ],
    // Cap the acronyms — sentence-casing would mangle these to
    // "Gpcr" / "Gpi anchored" / "Single pass t1".
    valueLabels: {
      single_pass_T1: "Single-pass (type I)",
      single_pass_T2: "Single-pass (type II)",
      multi_pass: "Multi-pass",
      GPCR: "GPCR",
      GPI_anchored: "GPI-anchored",
      tetraspanin: "Tetraspanin",
      other: "Other",
    },
    tooltipKey: "catalog_subcategory",
    provenance: "llm",
  },
  {
    key: "llm_family",
    label: "Family (LLM)",
    values: ["receptor", "enzyme", "transporter", "miscellaneous"],
    tooltipKey: "catalog_llm_family",
    provenance: "llm",
  },
  {
    // Mirrors `biological_context.subcellular_localization.primary_compartment`
    // (the `Compartment` enum in `viewer/lib/surfaceome-types.ts`, sourced from
    // `PrimaryCompartment` in `src/accessible_surfaceome/tools/_shared/models.py`).
    // Note: sourced from the biological-context block, NOT the top-level
    // `filters` block — see `pickDeepDiveFilters` in this file + the Worker's
    // `projectDeepDiveFilters`.
    key: "primary_compartment",
    label: "Primary localization",
    values: [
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
    ],
    valueLabels: {
      plasma_membrane: "Plasma membrane",
      endosome: "Endosome",
      lysosome: "Lysosome",
      ER: "ER",
      Golgi: "Golgi",
      mitochondrion: "Mitochondrion",
      nucleus: "Nucleus",
      cytosol: "Cytosol",
      secreted: "Secreted",
      other: "Other",
    },
    tooltipKey: "catalog_primary_compartment",
    provenance: "llm",
  },
  {
    // Sourced from `accessibility_risks.restricted_subdomain.domain`
    // ONLY when `restricted_subdomain.present === true`. The schema
    // requires `domain` to always be set (with "unknown" as the
    // not-applicable sentinel); projecting unconditionally would pile
    // every non-restricted gene into "unknown" and drown the signal.
    // The bool `has_restricted_subdomain` says whether the protein has
    // a polarized localization at all; this enum says what kind of
    // domain.
    key: "restricted_subdomain_kind",
    label: "Restricted subdomain",
    values: [
      "apical",
      "junctional",
      "ciliary",
      "synaptic",
      "raft",
      "basolateral",
      "other",
      "unknown",
    ],
    valueLabels: {
      apical: "Apical",
      junctional: "Junctional",
      ciliary: "Ciliary",
      synaptic: "Synaptic",
      raft: "Lipid raft",
      basolateral: "Basolateral",
      other: "Other",
      unknown: "Unknown",
    },
    tooltipKey: "catalog_restricted_subdomain_kind",
    provenance: "llm",
    isRisk: true,
  },
  {
    // Sourced from `deterministic_features.surface_bind.{has_data,n_sites}`
    // (Balbi et al. 2026, PMID 41604262). 4-way bucketing of the
    // existing catalog quick-filter so it surfaces in the registry +
    // compare TSV too:
    //   • `high`        — has_data && n_sites >= 3 (multiple MaSIF patches)
    //   • `moderate`    — has_data && 1 <= n_sites < 3 (a few patches)
    //   • `none`        — has_data && n_sites == 0 (in SURFACE-Bind dataset
    //                     but no scored sites — rare; e.g. GPR75)
    //   • `not_scored`  — !has_data (not in SURFACE-Bind's results_no_TM
    //                     table — ~12% of surfaceome proteins)
    // Pure structural prior; truly deterministic — same MaSIF run on
    // the same AF2 model gives the same n_sites.
    key: "surface_bind_targetability",
    label: "SURFACE-Bind targetability",
    values: ["high", "moderate", "none", "not_scored"],
    valueLabels: {
      high: "High (≥3 patches)",
      moderate: "Moderate (1-2 patches)",
      none: "None (0 patches scored)",
      not_scored: "Not in SURFACE-Bind",
    },
    tooltipKey: "catalog_surface_bind_targetability",
    provenance: "deterministic",
  },
  {
    // SURFACE-Bind's native family axis — cross-check against the LLM's
    // `llm_family` (which is curated against the same 4 categories per
    // tooltips.tsx). When the two diverge, the LLM saw cell-biology
    // evidence that overrode the structural prior — useful filter for
    // auditing model disagreement. Only populated when has_data=true.
    key: "surface_bind_main_class",
    label: "SURFACE-Bind family",
    values: ["Receptors", "Enzymes", "Transporters", "Miscellaneous"],
    valueLabels: {
      Receptors: "Receptors",
      Enzymes: "Enzymes",
      Transporters: "Transporters",
      Miscellaneous: "Miscellaneous",
    },
    tooltipKey: "catalog_surface_bind_main_class",
    provenance: "deterministic",
  },
  {
    // Sourced from `accessibility_risks.secreted_form.source` ONLY when
    // `secreted_form.present === true` — same project-when-present
    // pattern as restricted_subdomain_kind. The bool
    // `has_secreted_form` says whether a non-membrane-anchored form
    // exists; this enum says how it's made. `alternative_splicing`
    // covers soluble splice isoforms (per the Pydantic SecretedForm
    // rationale field's own docstring: "alternative splicing producing
    // a TM-less isoform"). Useful to find decoys with a specific
    // sheddability profile (e.g. proteolytic-only shed targets that
    // antibody campaigns must compete with).
    key: "secreted_form_source",
    label: "Secreted-form source",
    values: ["alternative_splicing", "proteolytic", "both", "unknown"],
    valueLabels: {
      alternative_splicing: "Alt. splicing (incl. soluble isoform)",
      proteolytic: "Proteolytic shedding",
      both: "Both (splicing + proteolysis)",
      unknown: "Unknown",
    },
    tooltipKey: "catalog_secreted_form_source",
    provenance: "llm",
    isRisk: true,
  },
  {
    key: "evidence_grade",
    label: "Evidence grade",
    values: [
      "direct_multi_method",
      "direct_single_method",
      "supportive_but_indirect",
      "conflicting",
      "weak",
    ],
    tooltipKey: "experimental_surface_evidence",
    provenance: "llm",
  },
  {
    // Which kinds of experiment showed the protein is reachable from outside
    // an intact cell — the "which" behind evidence_grade's "how many". From
    // the record's surface_evidence.methods block; categories match Supp
    // Fig 13. Multi-valued: a gene lists every direct method it has.
    key: "surface_method_direct",
    label: "Direct surface method",
    values: SURFACE_METHOD_VALUES,
    valueLabels: SURFACE_METHOD_LABELS,
    tooltipKey: "catalog_surface_method_direct",
    provenance: "llm",
    multi: true,
  },
  {
    // Methods that place the protein at the plasma membrane without showing
    // its outside is reachable (membrane-rim staining, fluorescent fusions,
    // membranous IHC). Lists only methods with no direct row for the gene.
    key: "surface_method_supporting",
    label: "Supporting method",
    values: SURFACE_METHOD_VALUES,
    valueLabels: SURFACE_METHOD_LABELS,
    tooltipKey: "catalog_surface_method_supporting",
    provenance: "llm",
    multi: true,
  },
  {
    // `deterministic` provenance (sub-case 2: mechanical record count):
    // the filter exposes a bucketed count of evidence rows (≥30 / ≥10 /
    // else) — a pure function of the persisted record, with no LLM
    // judgement read at filter time. The underlying rows were
    // agent-selected, but so were the papers behind n_papers_selected,
    // and both filters are classified the same way: a count-then-band
    // is a mechanical readout, not an LLM rollup. (The LLM-graded
    // counterpart for "how strong is the evidence" is evidence_grade,
    // which stays `llm`.) Keeping evidence_density and
    // n_papers_selected_band both deterministic holds the LLM-graded
    // filter count at the 24 the manuscript reports.
    key: "evidence_density",
    label: "Evidence density",
    values: ["low", "moderate", "high"],
    tooltipKey: "catalog_evidence_density",
    provenance: "deterministic",
  },
  {
    // Cohort-percentile-banded unique-paper count behind the evidence
    // list (schema 2.14.0+). The viewer's understudied-vs-well-studied
    // filter — distinct from evidence_density which buckets evidence
    // ROWS (one paper can produce many rows). Cutoffs come from the
    // catalog response's `n_papers_selected_cutoffs` (low at-or-below
    // p10, moderate between p10 and p90, high at-or-above p90); the
    // catalog handler recomputes them each build from the deep-dive
    // subset's distribution.
    //
    // `deterministic` provenance: although the underlying paper set
    // was chosen by the agent, the value this filter exposes is a
    // pure mechanical count (unique papers behind the evidence list)
    // then a percentile band — no LLM judgement is read at filter
    // time, and the band is reproducible from the record alone. It
    // groups with the tool-derived attributes, not the LLM-graded
    // verdict/reason filters. (Distinct from evidence_density, which
    // stays `llm` because its buckets track the agent's evidence-row
    // selection more directly.)
    key: "n_papers_selected_band",
    label: "Papers selected",
    values: ["low", "moderate", "high"],
    tooltipKey: "catalog_n_papers_selected",
    provenance: "deterministic",
  },
  {
    key: "ecd_accessibility_class",
    label: "ECD class",
    values: ["large", "moderate", "small", "minimal", "none"],
    tooltipKey: "catalog_ecd_class",
    provenance: "deterministic",
  },
  {
    key: "expression_level",
    label: "Expression level",
    values: ["high", "moderate", "low", "absent"],
    tooltipKey: "expression_level",
    provenance: "llm",
  },
  {
    key: "expression_breadth",
    label: "Expression breadth",
    values: ["pan_tissue", "broad", "restricted", "rare"],
    tooltipKey: "expression_breadth",
    provenance: "llm",
  },
  {
    key: "surface_specificity",
    label: "Surface specificity",
    values: ["surface_dominant", "mixed", "mostly_intracellular"],
    tooltipKey: "surface_specificity",
    provenance: "llm",
  },
  {
    key: "co_receptor_dependency",
    label: "Co-receptor",
    values: ["required", "modulatory", "none", "unknown"],
    tooltipKey: "co_receptor_dependency",
    provenance: "llm",
    isRisk: true,
  },
  // Cross-species + paralog ECD %-identity bands. The numeric source fields
  // aren't catalog facets; the binned band is (derived in
  // `pickDeepDiveFilters` / the Worker via `ecdBand`).
  {
    key: "cyno_ortholog_ecd",
    label: "Cyno ECD identity",
    values: ["high", "moderate", "low", "none"],
    valueLabels: {
      high: "≥90% (cross-reactive)",
      moderate: "70–90%",
      low: "<70%",
      none: "No 1:1 ECD alignment",
    },
    tooltipKey: "catalog_cyno_ecd",
    provenance: "deterministic",
  },
  {
    key: "mouse_ortholog_ecd",
    label: "Mouse ECD identity",
    values: ["high", "moderate", "low", "none"],
    valueLabels: {
      high: "≥90% (cross-reactive)",
      moderate: "70–90%",
      low: "<70%",
      none: "No 1:1 ECD alignment",
    },
    tooltipKey: "catalog_mouse_ecd",
    provenance: "deterministic",
  },
  {
    key: "max_paralog_ecd",
    label: "Paralog ECD identity",
    values: ["high", "moderate", "low", "none"],
    valueLabels: {
      high: "≥70% (cross-reactivity risk)",
      moderate: "40–70%",
      low: "<40%",
      none: "No paralog",
    },
    tooltipKey: "catalog_paralog_ecd",
    provenance: "deterministic",
  },
  // Dominant induction trigger (deep-block rollup from
  // accessibility_modulation.cell_state_trigger). surface_call_reason is
  // the mechanism; this is the stimulus that surfaces it.
  {
    key: "induction_trigger",
    label: "Induction trigger",
    values: [
      "none",
      "oncogenic",
      "immune",
      "stress_hypoxia",
      "cell_death",
      "infection",
      "other",
    ],
    valueLabels: {
      none: "Not induced",
      oncogenic: "Oncogenic transformation",
      immune: "Immune activation",
      stress_hypoxia: "Stress / hypoxia",
      cell_death: "Cell death (apoptosis/necroptosis)",
      infection: "Infection",
      other: "Other",
    },
    tooltipKey: "catalog_induction_trigger",
    provenance: "llm",
  },
  {
    // Transmembrane-helix count band, binned from
    // deterministic_features.canonical_topology.tm_helix_count
    // (DeepTMHMM v1.0.24 on the canonical isoform):
    //   • none   — 0 TM helices
    //   • single — exactly 1 (single-pass)
    //   • multi  — ≥2 (multi-pass)
    // Deterministic — the same DeepTMHMM run on the same sequence gives
    // the same count. More useful than the bare `has_tm` boolean: it
    // separates single-pass from multi-pass architecture, which drives
    // very different antibody-design geometry.
    key: "tm_count_band",
    label: "TM helices",
    values: ["none", "single", "multi"],
    valueLabels: {
      none: "None (0 TM)",
      single: "Single-pass (1 TM)",
      multi: "Multi-pass (≥2 TM)",
    },
    tooltipKey: "catalog_tm_count_band",
    provenance: "deterministic",
  },
];
