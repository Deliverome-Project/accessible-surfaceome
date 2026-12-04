import assert from "node:assert/strict";
import test from "node:test";
import {
  filterCatalogRows,
  type CatalogFilterInput,
} from "../components/CatalogTable/filterRows";
import { DD_BOOL_FIELDS, DD_ENUM_FIELDS } from "../lib/deep-dive-fields";
import type { CatalogRow, DeepDiveFilters } from "../lib/surfaceome";
import { deepDiveTier } from "../lib/catalog-presets";

function emptyInput(over: Partial<CatalogFilterInput> = {}): CatalogFilterInput {
  const ddEnumFilters = {} as CatalogFilterInput["ddEnumFilters"];
  for (const f of DD_ENUM_FIELDS) ddEnumFilters[f.key] = new Set();
  const ddBoolFilters = {} as CatalogFilterInput["ddBoolFilters"];
  for (const f of DD_BOOL_FIELDS) ddBoolFilters[f.key] = "any";
  return {
    query: "",
    dbFilter: new Set(),
    nSourcesFilter: new Set(),
    tierFilter: new Set(),
    verdictFilter: new Set(),
    reasonFilter: new Set(),
    deepDiveFilter: null,
    surfaceBindFilter: null,
    proteomicsFilter: null,
    ddActive: false,
    ddEnumFilters,
    ddBoolFilters,
    presetKeys: new Set(),
    inductionSubs: new Set(),
    lowLitSurfy: false,
    ...over,
  };
}

function makeRow(symbol: string, ddfOver: Partial<DeepDiveFilters>): CatalogRow {
  const ddf: DeepDiveFilters = {
    surface_accessibility: "moderate",
    confidence: "moderate",
    state_dependence: "low",
    surface_call_reason: "classical_surface_receptor",
    subcategory: "single_pass",
    llm_family: "receptor",
    evidence_grade: "direct_multi_method",
    evidence_grade_summary: "direct_multi_method",
    evidence_density: "high",
    ecd_accessibility_class: "large",
    expression_level: "high",
    expression_breadth: "pan_tissue",
    surface_specificity: "surface_dominant",
    primary_compartment: "plasma_membrane",
    co_receptor_dependency: "none",
    has_known_ligand: false,
    low_endogenous_expression: false,
    overexpression_surface_localization_observed: false,
    has_shed_form: false,
    has_secreted_form: false,
    has_epitope_masking: false,
    has_restricted_subdomain: false,
    n_term_extracellular: true,
    c_term_extracellular: false,
    tumor_associated: false,
    induction_trigger: "none",
    has_live_cell_surface_evidence: true,
    ...ddfOver,
  };
  return {
    symbol,
    uniprot: "P00000",
    n_sources: 3,
    db: { uniprot: 1, go: 1, surfy: 1, cspa: 0, hpa: 0 },
    triage_by_model: [null, null, null],
    deep_dive: true,
    deep_dive_filters: ddf,
  };
}

test("evidence_grade filter matches effectiveEvidenceGrade (summary over A1)", () => {
  const efna5 = makeRow("EFNA5", {
    evidence_grade: "weak",
    evidence_grade_summary: "supportive_but_indirect",
    surface_call_reason: "gpi_anchored",
    primary_compartment: "plasma_membrane",
  });
  const trulyWeak = makeRow("WEAK1", {
    evidence_grade: "weak",
    evidence_grade_summary: "weak",
  });

  const inpSupportive = emptyInput({ ddActive: true });
  inpSupportive.ddEnumFilters.evidence_grade.add("supportive_but_indirect");
  assert.deepEqual(
    filterCatalogRows([efna5, trulyWeak], inpSupportive).map((r) => r.symbol),
    ["EFNA5"],
  );

  const inpWeak = emptyInput({ ddActive: true });
  inpWeak.ddEnumFilters.evidence_grade.add("weak");
  assert.deepEqual(
    filterCatalogRows([efna5, trulyWeak], inpWeak).map((r) => r.symbol),
    ["WEAK1"],
  );
});

test("boolean filters support both yes and no modes", () => {
  const secreted = makeRow("FN1", { has_secreted_form: true });
  const nonSecreted = makeRow("CD19", { has_secreted_form: false });

  const inpYes = emptyInput({ ddActive: true });
  inpYes.ddBoolFilters.has_secreted_form = "yes";
  assert.deepEqual(
    filterCatalogRows([secreted, nonSecreted], inpYes).map((r) => r.symbol),
    ["FN1"],
  );

  const inpNo = emptyInput({ ddActive: true });
  inpNo.ddBoolFilters.has_secreted_form = "no";
  assert.deepEqual(
    filterCatalogRows([secreted, nonSecreted], inpNo).map((r) => r.symbol),
    ["CD19"],
  );
});

test("canonical requires direct evidence when primary_compartment !== plasma_membrane", () => {
  const fn1 = makeRow("FN1", {
    primary_compartment: "secreted",
    evidence_grade: "supportive_but_indirect",
    evidence_grade_summary: "supportive_but_indirect",
    surface_call_reason: "cell_state_induced",
    surface_specificity: "mixed",
    state_dependence: "high",
    expression_level: "high",
  });
  const hhip = makeRow("HHIP", {
    primary_compartment: "other",
    evidence_grade: "supportive_but_indirect",
    evidence_grade_summary: "supportive_but_indirect",
    surface_call_reason: "extracellular_face_protein",
    surface_specificity: "mixed",
  });
  const ly96 = makeRow("LY96", {
    primary_compartment: "secreted",
    evidence_grade: "direct_multi_method",
    evidence_grade_summary: "direct_multi_method",
    surface_call_reason: "stable_surface_attachment",
    surface_specificity: "mixed",
  });
  const efna5 = makeRow("EFNA5", {
    primary_compartment: "plasma_membrane",
    evidence_grade: "weak",
    evidence_grade_summary: "supportive_but_indirect",
    surface_call_reason: "gpi_anchored",
  });

  assert.equal(deepDiveTier(fn1.deep_dive_filters!).tier, "likely");
  assert.equal(deepDiveTier(hhip.deep_dive_filters!).tier, "likely");
  assert.equal(deepDiveTier(ly96.deep_dive_filters!).tier, "canonical");
  assert.equal(deepDiveTier(efna5.deep_dive_filters!).tier, "canonical");
});
