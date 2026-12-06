import type { CatalogRow } from "../../lib/surfaceome";
import type { DdBoolSpec, DdEnumSpec } from "../../lib/deep-dive-fields";
import { buildTsv, type TsvCell } from "../../lib/tsv";
import {
  effectiveEvidenceGrade,
  type DeepDiveTier,
  type InductionSubKey,
} from "../../lib/catalog-presets";

// Per-row height estimate fed to @tanstack/react-virtual. Rows with
// a triage verdict are taller (two lines — verdict pill above, reason
// underneath) so we keep the estimate slightly above the no-triage
// height. The virtualizer dynamically re-measures as rows enter the
// viewport, so this only needs to be in the right ballpark for the
// initial scroll-height calc and overscan window.
export const ROW_ESTIMATE_PX = 56;
export const ROW_OVERSCAN = 12;

// 14 columns: Symbol | DB votes | U G S C H | Proteomics | Triage verdict |
// Triage reason | Deep-dive reason | Deep dive | Conf | Evidence | State dep.
export const GRID_TEMPLATE =
  "10rem 3.4rem 4.6rem 2.6rem 3.8rem 3.4rem 3rem 5.2rem 7rem minmax(6rem, 1fr) minmax(6rem, 1fr) 6.2rem 6.2rem 6.2rem 6.2rem";

// Worker base for the on-demand /v1/triage/{symbol} fetch the row
// expander triggers. Falls back to the production deployment when
// `NEXT_PUBLIC_SURFACEOME_API_BASE` isn't set (local dev or static
// export without a build-time override). The `_PUBLIC_` prefix is
// required for Next.js to inline the value into the client bundle.
export const TRIAGE_API_BASE =
  process.env.NEXT_PUBLIC_SURFACEOME_API_BASE ?? "https://api.deliverome.org/surfaceome";

export interface TriageRun {
  created_at: string;
  model: string;
  prompt_variant: string | null;
  prompt_filename: string | null;
  schema_version: string | null;
  replicate: number | null;
  predicted_verdict: string;
  predicted_reason: string | null;
  predicted_confidence: string | null;
  predicted_key_uncertainty: string | null;
  verdict_reasoning: string | null;
  correct: number | null;
  latency_s: number | null;
  n_web_searches: number | null;
  error: string | null;
}

export type TriageDetailState =
  | { status: "loading" }
  | { status: "error"; message: string }
  | { status: "ready"; runs: TriageRun[] };

// Five gating DBs. DeepTMHMM + COMPARTMENTS were demoted from the
// candidate-universe gate upstream (kept in the D1 row for fidelity but
// hidden in the public catalog).
export const DB_KEYS: { key: keyof CatalogRow["db"]; short: string; long: string }[] = [
  { key: "uniprot", short: "U", long: "UniProt" },
  { key: "go", short: "G", long: "GO" },
  { key: "surfy", short: "S", long: "SURFY" },
  { key: "cspa", short: "C", long: "CSPA" },
  { key: "hpa", short: "H", long: "HPA" },
];

// `idx` is the index in the Worker's `triage_by_model` array (still
// fixed at Haiku=0, Sonnet=1, Opus=2 per Worker contract).
export const CATALOG_MODELS: { id: string; idx: number; short: string; long: string }[] = [
  { id: "claude-sonnet-4-6", idx: 1, short: "S", long: "Triage agent" },
];

// Every sortable column. The URL accepts exactly these as `sort=`, and the
// type is derived from the list so the two can't drift apart.
export const SORT_KEYS = [
  "symbol", "n_sources", "db_uniprot", "db_go", "db_surfy", "db_cspa", "db_hpa",
  "proteomics", "triage", "dd_access", "dd_conf", "dd_evidence", "dd_state",
] as const;
export type SortKey = (typeof SORT_KEYS)[number];
export type SortDir = "asc" | "desc";

// The view a fresh visit opens in. A URL leaves `sort` out for it, so
// existing links (and the paper's figure links) keep working unchanged.
export const DEFAULT_SORT_KEY: SortKey = "dd_access";

/** The direction a column sorts in when first clicked. */
export function naturalSortDir(k: SortKey): SortDir {
  return k === "symbol" ? "asc" : "desc";
}

export type DbKey = keyof CatalogRow["db"];
export type VerdictKey = "yes" | "contextual" | "no";
export type DdBoolFilter = "any" | "yes" | "no";
export type SurfaceBindFilter = "any" | "ge1" | "ge3" | "not_in" | null;
export type VitalTone = "success" | "amber" | "danger" | "neutral";

export interface DdPartitions {
  surfaceCallEnum: readonly DdEnumSpec[];
  surfaceCallBool: readonly DdBoolSpec[];
  riskEnum: readonly DdEnumSpec[];
  riskBool: readonly DdBoolSpec[];
  deterministicEnum: readonly DdEnumSpec[];
  deterministicBool: readonly DdBoolSpec[];
}

export const VERDICT_OPTIONS: { key: VerdictKey; label: string }[] = [
  { key: "yes", label: "yes" },
  { key: "contextual", label: "contextual" },
  { key: "no", label: "no" },
];

// Deep-dive tiers, strictest first — the five-tier scale of Figure 5 and
// the gene page's tier callout (same labels as GeneHeader's TIER_META).
export const TIER_OPTIONS: { key: DeepDiveTier; label: string }[] = [
  { key: "canonical", label: "Canonical" },
  { key: "likely", label: "Likely" },
  { key: "low", label: "Low confidence" },
  { key: "uncertain", label: "Uncertain" },
  { key: "no", label: "Not surface" },
];

// "Listed by exactly N of the five source DBs" — complements the AND-only
// DB chips, which can't express "listed by none" (the zero-DB rescues).
export const N_SOURCES_OPTIONS = [0, 1, 2, 3, 4, 5] as const;

/** The canonical TriageReason enum from
 *  ``src/accessible_surfaceome/tools/_shared/models.py`` (YesReason,
 *  ContextualReason, NoReason). */
export const REASON_GROUPS: { verdict: VerdictKey; label: string; reasons: string[] }[] = [
  {
    verdict: "yes",
    label: "yes",
    reasons: [
      "classical_surface_receptor",
      "gpi_anchored",
      "multipass_with_exposed_loops",
      "extracellular_face_protein",
      "stable_complex_partner",
    ],
  },
  {
    verdict: "contextual",
    label: "contextual",
    reasons: [
      "cell_state_induced",
      "tissue_restricted_surface",
      "lysosomal_exocytosis",
      "dual_localization",
      "stable_surface_attachment",
    ],
  },
  {
    verdict: "no",
    label: "no",
    reasons: [
      "cytoplasmic",
      "nuclear",
      "mitochondrial_internal",
      "endomembrane_resident",
      "nuclear_envelope",
      "inner_leaflet_anchored",
      "secreted_only",
      "pmhc_only_intracellular",
    ],
  },
];

export const REASON_OTHER = "other";

export function prettyReason(r: string): string {
  return r.replace(/_/g, " ");
}

/** Map the multi-select Induced sub-axes to the concrete
 *  `induction_trigger` enum values they each represent. */
export function resolveImpliedTriggerSet(subs: ReadonlySet<InductionSubKey>): Set<string> {
  const out = new Set<string>();
  for (const s of subs) {
    if (s === "cancer") out.add("oncogenic");
    else if (s === "disease") {
      out.add("cell_death");
      out.add("infection");
    } else if (s === "stress") out.add("stress_hypoxia");
    else if (s === "immune") out.add("immune");
  }
  return out;
}

export function accessibilityTone(v: string | null | undefined): VitalTone {
  if (v === "high") return "success";
  if (v === "moderate") return "amber";
  if (v === "low" || v === "no") return "danger";
  return "neutral";
}

export function confidenceTone(v: string | null | undefined): VitalTone {
  if (v === "high") return "success";
  if (v === "moderate") return "amber";
  if (v === "low") return "danger";
  return "neutral";
}

export function gradeTone(v: string | null | undefined): VitalTone {
  if (v === "direct_multi_method" || v === "direct_single_method") return "success";
  if (v === "supportive_but_indirect" || v === "conflicting") return "amber";
  return "neutral";
}

export function stateDependenceTone(v: string | null | undefined): VitalTone {
  if (v === "low") return "danger";
  if (v === "moderate") return "amber";
  if (v === "high") return "success";
  return "neutral";
}

/** Compact label for a deep-dive enum value in a narrow cell. */
export function ddShort(v: string | null | undefined): string {
  if (!v) return "—";
  const map: Record<string, string> = {
    direct_multi_method: "multi",
    direct_single_method: "single",
    supportive_but_indirect: "indirect",
    conflicting: "mixed",
    weak: "weak",
  };
  return map[v] ?? v.replace(/_/g, " ");
}

export interface CatalogTableProps {
  rows: CatalogRow[];
  /** When sourcing from the snapshot, the timestamp at which it was
   *  built. The API path omits it; the toolbar drops the timestamp
   *  chip when undefined. */
  generated_at?: string;
  n_rows: number;
  n_with_triage: number;
  n_with_deep_dive: number;
  /** universe_version identifier from /v1/catalog — included in the
   *  TSV download filename so a downloaded snapshot is traceable. */
  universe_version?: string;
  /** Counted surface-proteomics datasets, for the Proteomics column's tooltip. */
  n_proteomics_datasets?: number;
}

/** Headline NCBI Sonnet verdict from the catalog row — used as a
 *  synchronous fallback while the drawer's lazy fetch is in flight. */
export function fallbackFromRows(
  rows: CatalogRow[],
  symbol: string,
): { verdict: string | null; reason: string | null } | null {
  const row = rows.find((r) => r.symbol === symbol);
  if (!row) return null;
  const cell = row.triage_by_model[1];
  return {
    verdict: cell?.verdict ?? null,
    reason: cell?.reason ?? null,
  };
}

export function geneNameFromRows(rows: CatalogRow[], symbol: string): string | null {
  const row = rows.find((r) => r.symbol === symbol);
  return row?.name ?? null;
}

/** Build a TSV of the catalog rows — one row per gene. */
export function buildCatalogTsv(rows: CatalogRow[]): string {
  const headers = [
    "gene_symbol",
    "uniprot_acc",
    "gene_name",
    "synonyms",
    "n_sources",
    "db_uniprot",
    "db_go",
    "db_surfy",
    "db_cspa",
    "db_hpa",
    "haiku_ncbi_verdict", "haiku_ncbi_reason",
    "sonnet_ncbi_verdict", "sonnet_ncbi_reason",
    "opus_ncbi_verdict", "opus_ncbi_reason",
    "has_deep_dive",
    "n_counted_surface_proteomics_publications",
  ];
  const body: TsvCell[][] = rows.map((r) => [
    r.symbol,
    r.uniprot,
    r.name ?? "",
    r.synonyms ? r.synonyms.join("|") : "",
    r.n_sources,
    r.db.uniprot,
    r.db.go,
    r.db.surfy,
    r.db.cspa,
    r.db.hpa,
    r.triage_by_model[0]?.verdict ?? "", r.triage_by_model[0]?.reason ?? "",
    r.triage_by_model[1]?.verdict ?? "", r.triage_by_model[1]?.reason ?? "",
    r.triage_by_model[2]?.verdict ?? "", r.triage_by_model[2]?.reason ?? "",
    r.deep_dive ? 1 : 0,
    r.sp_counted ?? 0,
  ]);
  return buildTsv(headers, body);
}

export function sortValue(r: CatalogRow, k: SortKey): string | number {
  if (k === "symbol") return r.symbol;
  if (k === "n_sources") return r.n_sources;
  if (k === "db_uniprot") return r.db.uniprot ? 1 : 0;
  if (k === "db_go") return r.db.go ? 1 : 0;
  if (k === "db_surfy") return r.db.surfy ? 1 : 0;
  if (k === "db_cspa") return r.db.cspa ? 1 : 0;
  if (k === "db_hpa") return r.db.hpa ? 1 : 0;
  if (k === "proteomics") return r.sp_counted ?? 0;
  if (k === "triage") {
    const v = r.triage_by_model[1]?.verdict;
    if (v === "yes") return 3;
    if (v === "contextual") return 2;
    if (v === "no") return 1;
    return 0;
  }
  if (k === "dd_access") {
    const v = r.deep_dive_filters?.surface_accessibility;
    return v === "high" ? 4 : v === "moderate" ? 3 : v === "low" ? 2 : v === "no" ? 1 : 0;
  }
  if (k === "dd_conf") {
    const v = r.deep_dive_filters?.confidence;
    return v === "high" ? 3 : v === "moderate" ? 2 : v === "low" ? 1 : 0;
  }
  if (k === "dd_evidence") {
    const f = r.deep_dive_filters;
    const v = f ? effectiveEvidenceGrade(f) : undefined;
    return v === "direct_multi_method"
      ? 5
      : v === "direct_single_method"
        ? 4
        : v === "supportive_but_indirect"
          ? 3
          : v === "conflicting"
            ? 2
            : v === "weak"
              ? 1
              : 0;
  }
  if (k === "dd_state") {
    const v = r.deep_dive_filters?.state_dependence;
    return v === "high" ? 3 : v === "moderate" ? 2 : v === "low" ? 1 : 0;
  }
  return 0;
}
