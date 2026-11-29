/*
 * Top-level SurfaceomeRecord and SurfaceBench benchmark matrix shapes.
 */

import type { BiologicalContext } from "./biology";
import type {
  ExecutiveSummary,
  Filters,
  GeneIdentifier,
  TriageSignal,
} from "./core";
import type { DeterministicFeatures } from "./deterministic";
import type { Evidence, SearchEntry, SurfaceEvidence } from "./evidence";
import type { AccessibilityRisks } from "./risks";

// ============================================================
// Top-level record
// ============================================================

export interface SurfaceomeRecord {
  schema_version: "1.0.0";
  /** The prompt corpus version active when this record was synthesized
   *  (e.g. ``"2.50.1"``). Default ``""`` for legacy records that pre-date
   *  the field. Used by the freshness dot + post-cohort forensic
   *  queries — joins the record to the prompt corpus that produced it
   *  without going through the D1 mirror column. */
  prompt_corpus_version: string;
  gene: GeneIdentifier;
  triage_signal: TriageSignal;
  /** The triage agent's prose justification for its verdict
   *  (``TriageRecord.verdict_reasoning``). Orchestrator-populated from
   *  the same triage record that derives ``triage_signal``; surfaced in
   *  the gene-header Triage row's "Reasoning" drawer. ``null`` when no
   *  triage record exists for the gene. */
  triage_reasoning: string | null;
  /** Closed-vocabulary reason code the triage agent chose (e.g.
   *  ``"classical_surface_receptor"``). Mirrors the same reason field
   *  the catalog rationale drawer surfaces, so the Triage drawer on the
   *  deep-dive page can show "Reason code · …" without a second fetch.
   *  Optional + backfilled from ``/v1/triage/{symbol}`` for records that
   *  pre-date the field — keep optional so older snapshots typecheck. */
  triage_reason?: string | null;
  /** Triage agent's self-reported confidence ("high" / "moderate" /
   *  "low"). Surfaced in the deep-dive Triage drawer's metadata block;
   *  same field the catalog drawer renders. Optional + backfilled — see
   *  ``triage_reason`` above. */
  triage_confidence?: string | null;
  executive_summary: ExecutiveSummary;
  filters: Filters;
  deterministic_features: DeterministicFeatures;
  surface_evidence: SurfaceEvidence;
  biological_context: BiologicalContext;
  accessibility_risks: AccessibilityRisks;
  /** Citation ledger (verbatim quotes + provenance) backing the record's
   *  claims. OPTIONAL on the wire: `GET /v1/genes/{SYMBOL}` no longer
   *  inlines it (it was 42–47% of the payload) — the viewer lazy-loads it
   *  from `GET /v1/genes/{SYMBOL}/evidence` after first paint and merges
   *  it in (see `app/gene/page.tsx`). Reads must be null/empty-tolerant:
   *    * `undefined` — not (yet) loaded / lazy split deployed, ledger pending
   *    * `[]`        — loaded, but the gene genuinely has no ledger entries
   *  Pre-split records (and the build-time server loader) still carry it
   *  inline, so a non-empty value here means "use it directly, skip the
   *  lazy fetch". This is the citation LEDGER only — the narrative
   *  reasoning (executive_summary / surface_evidence / biological_context /
   *  filters) is unaffected and stays in the core response. */
  evidence?: Evidence[];
  search_log: SearchEntry[];
  confidence: number;
  /** Free-text justification for the top-level confidence value.
   *  PR23 round 9 constraint: max 600 chars; required when
   *  confidence != "high" (validator-enforced). */
  confidence_reasoning: string;
  /** Record-assembly time (renamed from `generated_at` in
   *  PR23 round 9 for explicit contrast with the nested
   *  `retrieved_at` fields on each deterministic-feature block,
   *  which capture tool-fetch time). */
  record_generated_at: string;
  model_path: string;
}

// ---------------------------------------------------------------------------
// Benchmark matrix — shape of /v1/benchmark/matrix from the public Worker.
// Renders at /benchmark/ as the 147-gene table with all four prompt
// variants per model laid out flat (one column per model × variant cell),
// the same five DB columns the homepage CatalogTable shows, and a
// row-expand reveal of each cell's verdict reasoning.
// ---------------------------------------------------------------------------

export type BenchmarkSource =
  | "uniprot"
  | "go"
  | "surfy"
  | "cspa"
  | "hpa";

/** One (gene, model, variant) cell of the SurfaceBench matrix. The cell is
 *  the MAJORITY over the run's replicates (refused replicates excluded) —
 *  the same per-cell numbers the paper and mainbench_canonical_v2.tsv use.
 *  `verdict` / `reason` / `confidence` / `correct` describe the majority;
 *  `reasoning` and the per-call telemetry (latency, cost, tokens) come from
 *  the representative replicate named by `replicate`. A cell whose every
 *  replicate refused has `verdict: null`, `correct: null`, `n_reps: 0`. */
export interface BenchmarkVariantResult {
  verdict: string | null;
  reason: string | null;
  confidence: string | null;
  key_uncertainty: string | null;
  /** Free-text reasoning from the representative replicate (one that made
   *  the majority call). Shown in the drawer so readers can audit the
   *  call's logic. */
  reasoning: string | null;
  /** Soft-credit match of the majority verdict against truth (yes ≡
   *  contextual); null when no replicate returned a verdict. */
  correct: number | null;
  latency_s: number | null;
  n_web_searches: number | null;
  created_at: string | null;
  error: string | null;
  cost_usd?: number | null;
  prompt_tokens?: number | null;
  completion_tokens?: number | null;
  cache_creation_tokens?: number | null;
  cache_read_tokens?: number | null;
  /** Representative replicate number (source of reasoning + telemetry). */
  replicate?: number | null;
  /** Replicates that returned a verdict (the majority's denominator). */
  n_reps?: number;
  /** Share of n_reps on the winning side, e.g. 0.667 for a 2–1 split. */
  majority_agreement?: number | null;
  /** Telemetry summed over every replicate of the cell. */
  totals?: {
    prompt_tokens: number;
    completion_tokens: number;
    cache_creation_tokens: number;
    cache_read_tokens: number;
    n_web_searches: number;
    cost_usd: number;
    latency_s: number;
  };
}

export interface BenchmarkRow {
  gene_symbol: string;
  uniprot_acc: string;
  class: string;
  truth_verdict: "yes" | "contextual" | "no" | string;
  truth_signal: string;
  truth_reason: string;
  db: Record<BenchmarkSource, 0 | 1> | null;
  n_db_surface: number;
  /** model-id → variant-name → run result (or null for a missing cell). */
  verdicts: Record<string, Record<string, BenchmarkVariantResult | null>>;
}

export interface BenchmarkMatrix {
  bench_version: string | null;
  universe_version: string | null;
  generated_at?: string;
  sources: BenchmarkSource[];
  models: string[];
  /** All prompt variants in display order — every one renders as its
   *  own column on the page. */
  variants: string[];
  /** Optional hint for consumers that want to highlight one variant
   *  visually (e.g. emboss the column header). */
  headline_variant: string;
  /** "majority_of_replicates": every cell aggregates the run's replicates. */
  cell_aggregation?: string;
  run_id?: string;
  n_genes: number;
  rows: BenchmarkRow[];
}
