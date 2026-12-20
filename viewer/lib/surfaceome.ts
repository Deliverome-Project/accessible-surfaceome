/*
 * Surfaceome data loader + label helpers.
 * ------------------------------------------------------------
 * Per-gene `SurfaceomeRecord` data flows from the public Cloudflare
 * Worker at `api.deliverome.org/surfaceome/v1/genes/{SYMBOL}` —
 * fetched at build time, baked into the static export via
 * `cache: "force-cache"`. Same SSG lifecycle as the catalog: a
 * re-deploy of the Worker surfaces in the viewer on the next
 * `npm run build`, no per-page-load D1 hits in production.
 *
 * D1 is the SINGLE source of truth for deep-dive records. There is no
 * on-disk fallback whatsoever: deep-dive SurfaceomeRecords are written
 * direct to public D1 (`cloud.surface_annotation.publish_record`), and
 * the viewer reads them only through the Worker. The set of routes is
 * sourced the same way — `listSurfaceomeGenes` hits the Worker's
 * `/v1/genes` (the annotated-gene list backed by `surface_annotation`)
 * to decide which gene pages `generateStaticParams` emits.
 *
 * Like the catalog (`loadCatalog`), the gene pages therefore
 * hard-require the live Worker in production. `SURFACEOME_API_BASE=local`
 * makes both surfaces return empty (0-row catalog, 0 gene routes) so the
 * offline CI smoke build renders the chrome without a network hit; the
 * Pages-side build runs against the real Worker and emits the full set.
 */

import type {
  Compartment,
  Confidence,
  CoreceptorDependency,
  EcdAccessibilityClass,
  EvidenceDensity,
  EvidenceGrade,
  ExpressionBreadth,
  ExpressionLevel,
  ProteinFamily,
  RestrictedSubdomainKind,
  SecretedSource,
  StateDependence,
  Subcategory,
  SurfaceAccessibility,
  SurfaceSpecificity,
  TriageReason,
} from "./surfaceome-types";

/**
 * One row of the genome-wide catalog the index table renders. Sourced
 * from the public Worker's `/v1/catalog` endpoint (which joins
 * `candidate_universe_public` + `triage_run_public` + `surface_annotation`
 * in the `surfaceome_public` D1 mirror). The committed
 * `public/data/catalog.json` is a snapshot fallback used when the API
 * is unreachable (offline dev, Worker not yet deployed, etc.).
 */
export interface TriageCell {
  verdict: string;
  reason: string | null;
}

/**
 * Slimmed projection of `SurfaceomeRecord.filters` carried on each
 * catalog row for the deep-dive-filter section in the CatalogTable.
 * The Worker only emits this when `deep_dive=true` AND the
 * annotation_json parsed cleanly; rows without a deep-dive simply
 * omit `deep_dive_filters`.
 *
 * 21 fields: 13 enums + 8 booleans. Continuous fields
 * (max_paralog_ecd_pct_identity, ortholog identities) are excluded
 * — the catalog UI doesn't expose range filters yet, and the deep-
 * dive page already shows them in the FiltersCard. The schema
 * mirrors `DDF_KEYS` in cloudflare/workers/surfaceome_api/src/index.js
 * — extend both when adding a field.
 */
/** Coarse band an ECD %-identity is binned into for catalog/compare
 *  filtering (see deep-dive-fields.ts:ecdBand). */
export type EcdBand = "high" | "moderate" | "low" | "none";

/** 3-way provenance behind `mouse_ortholog_ecd` / `cyno_ortholog_ecd` (row_schema 13+):
 *    • `one2one_ecd`         — strict 1:1 high-confidence Compara ortholog with aligned ECD % identity
 *    • `one2one_no_ecd`      — strict 1:1 high-confidence Compara ortholog exists, but predicted ECD is 0 aa (e.g. GLOB)
 *    • `no_highconf_one2one` — no strict 1:1 high-confidence Compara pair (1:many/many:many immune families, low-confidence pairs, or true absences) */
export type OrthologStatus =
  | "one2one_ecd"
  | "one2one_no_ecd"
  | "no_highconf_one2one";

/** Catalog-baked percentile band on `n_papers_selected` (unique-paper
 *  count behind the evidence list). Cutoffs are recomputed from the
 *  live deep-dive cohort at catalog-build time:
 *    • `low`      — n_papers_selected ≤ p10
 *    • `moderate` — p10 < n_papers_selected < p90
 *    • `high`     — n_papers_selected ≥ p90
 *  The viewer's filter UI presents these as a multi-select pill row;
 *  the exact p10 / p90 cutoffs travel on the catalog response as
 *  `n_papers_selected_cutoffs` so tooltips can render the concrete
 *  thresholds. */
export type PapersSelectedBand = "low" | "moderate" | "high";

/** Cohort percentile cutoffs surfaced as catalog metadata so the
 *  viewer can display "low ≤ 8 papers · high ≥ 47 papers" in the
 *  filter tooltip rather than just band names. Null on cold catalogs
 *  with fewer than 3 deep-dive records (cutoffs aren't meaningful). */
export interface PapersSelectedCutoffs {
  p10: number;
  p90: number;
  /** Population size the cutoffs were computed over. */
  n: number;
}

/** Transmembrane-helix count band, derived deterministically from
 *  `deterministic_features.canonical_topology.tm_helix_count`
 *  (DeepTMHMM v1.0.24):
 *    • `none`   — 0 TM helices
 *    • `single` — exactly 1 TM helix (single-pass)
 *    • `multi`  — ≥2 TM helices (multi-pass) */
export type TmCountBand = "none" | "single" | "multi";

/** Dominant induction-trigger bucket (mirrors models.py InductionTrigger). */
export type InductionTrigger =
  | "none"
  | "oncogenic"
  | "immune"
  | "stress_hypoxia"
  | "cell_death"
  | "infection"
  | "other";

export interface DeepDiveFilters {
  surface_accessibility: SurfaceAccessibility;
  confidence: Confidence;
  state_dependence: StateDependence;
  surface_call_reason: TriageReason;
  subcategory: Subcategory;
  llm_family: ProteinFamily;
  evidence_grade: EvidenceGrade;
  /** Synthesizer's holistic grade (`executive_summary.evidence_grade_summary`).
   *  Optional/nullable — absent on older ddf projections until the Worker
   *  ships it; the tiers gate on this via `effectiveEvidenceGrade`, falling
   *  back to the deterministic `evidence_grade`. */
  evidence_grade_summary?: EvidenceGrade | null;
  evidence_density: EvidenceDensity;
  /** Raw unique-paper count behind the evidence list (schema 2.14.0).
   *  Optional because records annotated before 2.14.0 lack the field. */
  n_papers_selected?: number;
  /** Pre-trim discovery corpus size — display-only context for the
   *  filter. Optional + nullable: records annotated before 2.14.0
   *  lack it AND the backfill for it requires a discover-only rerun
   *  (not yet done for the 14 already-published genes). */
  n_papers_found?: number | null;
  /** Catalog-baked percentile band keyed off `n_papers_selected`.
   *  Cohort cutoffs travel as the top-level
   *  `n_papers_selected_cutoffs` field on the catalog response. */
  n_papers_selected_band?: PapersSelectedBand;
  ecd_accessibility_class: EcdAccessibilityClass;
  expression_level: ExpressionLevel;
  expression_breadth: ExpressionBreadth;
  surface_specificity: SurfaceSpecificity;
  co_receptor_dependency: CoreceptorDependency;
  has_known_ligand: boolean;
  low_endogenous_expression: boolean;
  overexpression_surface_localization_observed: boolean;
  has_shed_form: boolean;
  has_secreted_form: boolean;
  has_epitope_masking: boolean;
  n_term_extracellular: boolean;
  c_term_extracellular: boolean;
  // Newer fields — optional so older records (which omit them) still type.
  has_restricted_subdomain?: boolean;
  cyno_ortholog_ecd?: EcdBand;
  mouse_ortholog_ecd?: EcdBand;
  /** Rounded 1-decimal mouse 1:1 ortholog ECD % identity (display/thresholding; row_schema 13+). */
  mouse_ortholog_ecd_pct?: number;
  /** Rounded 1-decimal cyno 1:1 ortholog ECD % identity (display/thresholding; row_schema 13+). */
  cyno_ortholog_ecd_pct?: number;
  /** Rounded 1-decimal mouse 1:1 ortholog full-length % identity from Compara (covers GLOB/GPI `one2one_no_ecd` rows too; row_schema 14+). */
  mouse_ortholog_full_pct?: number;
  /** Rounded 1-decimal cyno 1:1 ortholog full-length % identity from Compara (covers GLOB/GPI `one2one_no_ecd` rows too; row_schema 14+). */
  cyno_ortholog_full_pct?: number;
  /** Disambiguates `mouse_ortholog_ecd: "none"` between 1:1 GLOB (0-aa ECD) and absent/non-1:1 Compara pairs (row_schema 13+). */
  mouse_ortholog_status?: OrthologStatus;
  /** Disambiguates `cyno_ortholog_ecd: "none"` between 1:1 GLOB (0-aa ECD) and absent/non-1:1 Compara pairs (row_schema 13+). */
  cyno_ortholog_status?: OrthologStatus;
  max_paralog_ecd?: EcdBand;
  tumor_associated?: boolean;
  induction_trigger?: InductionTrigger;
  has_live_cell_surface_evidence?: boolean;
  /** Sourced from `biological_context.subcellular_localization.primary_compartment`,
   *  not the top-level `filters` block. Optional so older catalog payloads
   *  (pre-rollup) still type. */
  primary_compartment?: Compartment;
  /** Sourced from `accessibility_risks.restricted_subdomain.domain`, but
   *  ONLY when `restricted_subdomain.present === true`. Tells you the
   *  *kind* of polarized localization (apical / ciliary / junctional /
   *  …); use alongside `has_restricted_subdomain` which is the bool
   *  presence flag. Optional so non-restricted genes simply omit it. */
  restricted_subdomain_kind?: RestrictedSubdomainKind;
  /** Sourced from `accessibility_risks.secreted_form.source`, but ONLY
   *  when `secreted_form.present === true`. Tells you how the soluble
   *  form is generated (alternative splicing / proteolytic / both /
   *  unknown). `alternative_splicing` covers soluble splice isoforms.
   *  Use alongside `has_secreted_form` which is the bool presence flag. */
  secreted_form_source?: SecretedSource;
  /** Sourced from `deterministic_features.surface_bind` (Balbi 2026,
   *  PMID 41604262). 4-way bucket of `n_sites` × `has_data`. */
  surface_bind_targetability?:
    | "high"
    | "moderate"
    | "none"
    | "not_scored";
  /** SURFACE-Bind's native family axis. Only set when `has_data=true`. */
  surface_bind_main_class?:
    | "Receptors"
    | "Enzymes"
    | "Transporters"
    | "Miscellaneous";
  /** Schweke 2024 AF2 homo-oligomer prediction (PMID 38325366). Schweke
   *  is positives-only — `false` (or absent in the record) means "not
   *  in the predicted homomer refset", NOT "AF2 disagrees". Use as a
   *  lower-bound structural prior on homo-oligomerization risk. */
  is_homo_oligomer?: boolean;
  /** Deterministic — derived from
   *  `deterministic_features.canonical_topology.tm_helix_count`
   *  (DeepTMHMM v1.0.24). `true` when the canonical isoform has ≥1 TM
   *  helix. Optional so records/catalog payloads that predate the
   *  facet still type. */
  has_tm?: boolean;
  /** Deterministic TM-helix count band (none / single / multi) — see
   *  `TmCountBand`. Derived from the same `tm_helix_count` scalar as
   *  `has_tm`; the band is the finer axis the filter UI keys off. */
  tm_count_band?: TmCountBand;
  /** Method categories with a DIRECT surface-evidence row in
   *  `surface_evidence.methods` (catalog row_schema 10+). Sorted. */
  surface_method_direct?: string[];
  /** Method categories with only SUPPORTING rows (a method with a direct row
   *  is not repeated here). Sorted. */
  surface_method_supporting?: string[];
  /** A direct surface method in an endogenous / mixed / knock-in system. */
  has_native_direct_surface_evidence?: boolean;
}

export interface CatalogRow {
  symbol: string;
  uniprot: string;
  hgnc_id?: string;
  ensembl_gene?: string;
  name?: string;
  synonyms?: string[];
  n_sources: number;
  db: {
    uniprot: number;
    go: number;
    surfy: number;
    cspa: number;
    hpa: number;
  };
  /** Per-model NCBI-variant verdict in the order matrix.models
   *  exposes. Today: [Haiku 4.5, Sonnet 4.6, Opus 4.8]. Each slot is
   *  null when no run exists for that model on that gene (most non-
   *  bench genes have only the Sonnet slot populated). */
  triage_by_model: (TriageCell | null)[];
  deep_dive: boolean;
  /** SURFACE-Bind scored-patch count (Balbi et al 2026, PMID 41604262). Three-
   *  state semantics:
   *   - ``undefined`` → UniProt not in SURFACE-Bind's dataset at
   *     all (filtered out at structural QC).
   *   - ``0`` → scored, but no patches cleared the MaSIF threshold.
   *   - ``N > 0`` → number of scored targetable patches.
   *  Populated by the Worker via D1 join on ``surface_bind_protein``;
   *  ``undefined`` here also covers the pre-Worker-deploy interim
   *  where the field hasn't shipped yet. */
  surface_bind_sites?: number;
  /** Slimmed deep-dive `filters` projection — present only when
   *  `deep_dive=true` AND the annotation_json parsed. See the
   *  DeepDiveFilters docstring for the field set; the catalog
   *  filter panel reads this for the "Deep Dive" filter group. */
  deep_dive_filters?: DeepDiveFilters;
  /** Worker-computed low-literature badge. Authoritative: the Worker
   *  evaluates it against the SurfaceBench-OPTIMIZED UniProt cutoff,
   *  which `db.uniprot` (the native 5-DB strip flag) cannot express.
   *  Recomputing it client-side from `db.uniprot` is what made the
   *  gene page disagree with the catalog — prefer this field and fall
   *  back to the local predicate only when the Worker hasn't shipped
   *  it (pre-deploy interim / fs snapshot). */
  low_lit_uniprot?: boolean;
  /** Counted surface-proteomics datasets (intact-cell labeling, passed review)
   *  that detect this protein; set at build time from the study compendium,
   *  absent when none do. */
  sp_counted?: number;
  /** Surface-vs-background preference verdict from the study compendium
   *  (`enriched` >= +10, `carryover` <= -10, `unclear` in between); absent
   *  when no quantitative background comparison is available. */
  sp_pref?: "enriched" | "unclear" | "carryover";
  /** Mean surface-vs-background percentile difference (rounded integer),
   *  present whenever `sp_pref` is set. */
  sp_pref_mean?: number;
}

export interface Catalog {
  /** Always ``"api"`` — the committed snapshot path was dropped when
   *  the public Worker stabilized. */
  source: "api";
  generated_at?: string;
  universe_version?: string;
  bench_version?: string | null;
  data_release?: string | null;
  data_release_doi?: string | null;
  /** Model order for `CatalogRow.triage_by_model`. The viewer pins
   *  this to a known [Haiku, Sonnet, Opus] but reads from the
   *  response so a future Worker-side reorder doesn't silently swap
   *  columns. */
  models: string[];
  n_rows: number;
  n_with_triage: number;
  n_with_deep_dive: number;
  /** Cohort percentile cutoffs for `n_papers_selected`, baked at
   *  catalog-build time by the Worker (`row_schema ≥ 6`). Null on
   *  responses from older Workers OR when fewer than 3 deep-dive
   *  records carry the count — in that case the per-row
   *  `n_papers_selected_band` will be absent too and the filter UI
   *  should fall back to "any" only. */
  n_papers_selected_cutoffs?: PapersSelectedCutoffs | null;
  rows: CatalogRow[];
}

export { loadGeneName } from "./surfaceome/gene-names";
export {
  CURRENT_RECORD_SCHEMA_VERSION,
  listSurfaceomeGeneEntries,
  listSurfaceomeGenes,
  maxSchemaVersion,
  type GeneEntry,
} from "./surfaceome/genes";
export {
  loadBenchmarkMatrix,
  loadBenchmarkRow,
  loadCatalog,
  loadCatalogRow,
} from "./surfaceome/catalog";
export {
  loadAllSurfaceomeRecords,
  loadSurfaceomeRecord,
  loadTriageHeadline,
  withDeepDiveFilters,
} from "./surfaceome/records";

// The triage-headline types + the pure picker (`parseTriageHeadline`) live
// in the browser-safe `./triage-headline` leaf so the client gene shell can
// reuse the exact same picking logic (yes > contextual > unclear > no,
// latest as tiebreak) without dragging this file's `node:fs` import into the
// browser bundle. Re-exported here for existing server-side type importers
// (GeneHeader / TriageRow reference `TriageHeadlinePayload` from this module).
export type {
  TriageHeadlinePayload,
  TriageHeadlineSecondaryEntry,
} from "./triage-headline";

// Enum display helpers (`titleCase` / `prettyEnum` / `tissueLabel` +
// the curated `ENUM_MAP` behind them) live in the dependency-free
// `./enums` leaf module so CLIENT components can import them without
// dragging this file's top-level `node:fs` / `node:path` imports into
// the browser bundle (webpack can't tree-shake a `node:*` import across
// a `"use client"` boundary). Re-exported here for back-compat so the
// existing server-side importers keep working unchanged.
export { titleCase, prettyEnum, tissueLabel } from "./enums";
