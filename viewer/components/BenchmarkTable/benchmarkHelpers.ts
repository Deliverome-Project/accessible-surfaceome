import type {
  BenchmarkMatrix,
  BenchmarkRow,
  BenchmarkSource,
  BenchmarkVariantResult,
} from "../../lib/surfaceome-types";
import { buildTsv, type TsvCell } from "../../lib/tsv";
import { prettyEnum } from "../../lib/enums";
import { cellStatus, modelSlug } from "./benchmarkLabels";

// Sortable column key. Matches the keys we surface in the header row;
// numeric sorts (per-DB / per-model) use n_db_surface and a verdict-rank
// derived from the row. Model columns are data-driven, so their key
// carries the model id: `model:claude-sonnet-4-6` sorts by that model's
// headline-variant verdict. UniProt sort dropped with the column.
export type SortKey =
  | "gene_symbol"
  | "truth"
  | "reason"
  | "n_db_surface"
  | `model:${string}`;

export type SortDir = "asc" | "desc";

export type TruthFilter = "all" | "yes" | "contextual" | "no" | "disagreements";

// Maps verdict strings to a numeric rank for stable sorting. Order is
// yes (3) > contextual (2) > no (1) > unknown / null (0), so DESC puts
// the "yes" rows on top — matches the figure-style narrative.
const VERDICT_RANK: Record<string, number> = {
  yes: 3,
  contextual: 2,
  no: 1,
};

export function verdictRank(v: string | null | undefined): number {
  return v ? (VERDICT_RANK[v] ?? 0) : 0;
}

export const ROW_ESTIMATE_PX = 44;
export const ROW_OVERSCAN = 12;

// Resting-grid template: symbol | truth | reason | # DBs (nBubble) |
// 5 DB dots | one compact headline-variant pill per model. The DB block
// mirrors the CatalogTable layout (nBubble count before the per-DB
// dots). Model columns are data-driven — one per model in the payload —
// so the template is built per render; .wrap's max-width tracks the sum
// so rows end flush with the last model column.
const FIXED_COLS: { width: number; note: string }[] = [
  { width: 10.5, note: "symbol + gene name" },
  { width: 6.6, note: "truth verdict pill" },
  { width: 10, note: "ground-truth reason (prettyEnum label)" },
  { width: 3.6, note: "n_db_surface count bubble" },
  { width: 4.2, note: "UniProt dot" },
  { width: 3, note: "GO dot" },
  { width: 4, note: "SURFY dot" },
  { width: 3.6, note: "CSPA dot" },
  { width: 3, note: "HPA dot" },
];

/** Width (rem) of one compact per-model headline column. */
const MODEL_COL_REM = 3.9;

export function gridTemplate(nModels: number): {
  template: string;
  widthRem: number;
} {
  const fixed = FIXED_COLS.map((c) => `${c.width}rem`).join(" ");
  const models = Array.from({ length: nModels }, () => `${MODEL_COL_REM}rem`).join(" ");
  const widthRem =
    FIXED_COLS.reduce((sum, c) => sum + c.width, 0) + nModels * MODEL_COL_REM;
  return { template: `${fixed} ${models}`.trim(), widthRem };
}

/** Compact verdict text for the narrow headline pills. The full verdict
 *  is always in the cell's tooltip and the drawer. */
export const VERDICT_SHORT: Record<string, string> = {
  yes: "yes",
  no: "no",
  contextual: "ctx",
};

export const DB_KEYS: { key: BenchmarkSource; short: string; long: string }[] = [
  { key: "uniprot", short: "U", long: "UniProt" },
  { key: "go", short: "G", long: "GO" },
  { key: "surfy", short: "S", long: "SURFY" },
  { key: "cspa", short: "C", long: "CSPA" },
  { key: "hpa", short: "H", long: "HPA" },
];

export function isCorrect(verdict: string | null, truth: string): boolean {
  if (!verdict) return false;
  if (verdict === truth) return true;
  if (
    (verdict === "yes" || verdict === "contextual") &&
    (truth === "yes" || truth === "contextual")
  ) {
    return true;
  }
  return false;
}

/** True when any rendered (model, variant) cell carries a verdict that
 *  disagrees with truth. Refused / errored cells have no verdict, so they
 *  never count as a disagreement. */
export function rowHasAnyDisagreement(
  r: BenchmarkRow,
  modelIds: string[],
  variantIds: string[],
): boolean {
  const verdicts = r.verdicts ?? {};
  for (const m of modelIds) {
    const byVariant = verdicts[m];
    if (!byVariant) continue;
    for (const v of variantIds) {
      const cell = byVariant[v];
      if (cell?.verdict && !isCorrect(cell.verdict, r.truth_verdict)) return true;
    }
  }
  return false;
}

/** Map a benchmark row + sort key onto a primitive that the sort
 *  function can compare. Strings get .localeCompare; numbers go
 *  straight to subtraction. */
export function sortValue(
  r: BenchmarkRow,
  key: SortKey,
  headlineVariant: string,
): string | number {
  switch (key) {
    case "gene_symbol":
      return r.gene_symbol.toUpperCase();
    case "truth":
      return verdictRank(r.truth_verdict);
    case "reason":
      return prettyEnum(r.truth_reason).toUpperCase();
    case "n_db_surface":
      return r.n_db_surface ?? 0;
    default: {
      const model = key.slice("model:".length);
      return verdictRank(r.verdicts?.[model]?.[headlineVariant]?.verdict);
    }
  }
}

/** Tooltip text for a verdict / refused / errored cell. */
export function cellTitle(
  where: string,
  cell: BenchmarkVariantResult | null | undefined,
  status: ReturnType<typeof cellStatus>,
): string {
  if (status === "refused") {
    return `${where}: refused — the model's safety classifier declined the call, so there is no verdict. Click for detail.`;
  }
  if (status === "errored") {
    return `${where}: errored — the run returned no valid verdict. Click for detail.`;
  }
  if (status === "missing" || !cell?.verdict) return `${where}: no run on file`;
  return cell.reason
    ? `${where} → ${cell.verdict} (${prettyEnum(cell.reason)}) — click for full reasoning`
    : `${where} → ${cell.verdict} — click for full reasoning`;
}

/** Wide TSV download — one row per gene, columns for every cell
 *  (model × variant) in the matrix. */
export function buildBenchmarkTsv(
  matrix: BenchmarkMatrix,
  modelIds: string[],
  variantIds: string[],
  rows?: BenchmarkRow[],
): string {
  // Optional `rows` arg lets the caller download a filtered + sorted
  // subset (what they see in the table) instead of the full matrix.
  // The header set + column order depends only on the payload's model /
  // variant sets (in display order), never on the filter, so a script
  // pinning to this TSV's shape doesn't break between filtered and full
  // downloads. Each model's prefix is its full id minus "claude-"
  // (sonnet_4_6, opus_5_5, ...) so models of one family never collide.
  const sourceRows = rows ?? matrix.rows;
  const headers: string[] = [
    "gene_symbol",
    "uniprot_acc",
    "class",
    "truth_verdict",
    "truth_signal",
    "truth_reason",
    "n_db_surface",
  ];
  for (const src of matrix.sources) headers.push(`db_${src}`);
  for (const model of modelIds) {
    const slug = modelSlug(model);
    for (const variant of variantIds) {
      headers.push(
        `${slug}_${variant}_verdict`,
        `${slug}_${variant}_reason`,
        `${slug}_${variant}_correct`,
        `${slug}_${variant}_confidence`,
        `${slug}_${variant}_latency_s`,
        `${slug}_${variant}_cost_usd`,
        `${slug}_${variant}_error`,
      );
    }
  }

  const body: TsvCell[][] = sourceRows.map((r) => {
    const row: TsvCell[] = [
      r.gene_symbol,
      r.uniprot_acc,
      r.class,
      r.truth_verdict,
      r.truth_signal,
      r.truth_reason,
      r.n_db_surface,
    ];
    for (const src of matrix.sources) {
      row.push(r.db ? r.db[src] : "");
    }
    for (const model of modelIds) {
      const byVariant = r.verdicts?.[model] ?? {};
      for (const variant of variantIds) {
        const c: BenchmarkVariantResult | null | undefined = byVariant[variant];
        row.push(
          c?.verdict ?? "",
          c?.reason ?? "",
          c?.correct ?? "",
          c?.confidence ?? "",
          c?.latency_s ?? "",
          c?.cost_usd ?? "",
          c?.error ?? "",
        );
      }
    }
    return row;
  });
  return buildTsv(headers, body);
}
