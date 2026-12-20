/**
 * Deep-dive record projection helpers (`SURFACE_METHOD_RULES`,
 * `projectSurfaceMethods`, `ecdBand`, `pickDeepDiveFilters`).
 */

import { DD_BOOL_FIELDS } from "./bool-fields";
import { DD_ENUM_FIELDS } from "./enum-fields";
import type { DdEnumKey } from "./types";

/**
 * Project a deep-dive record's `filters` block onto the `DeepDiveFilters`
 * field set (the 13 enum + 8 bool keys above). The deployed public Worker
 * doesn't ship the catalog `ddf` field yet, so the compare page rebuilds
 * it at BUILD time from the bundled per-gene records — whose `filters`
 * block carries the same field names. Older records omit some of the
 * newer fields; those are left out and read as `undefined` by the
 * enrichment (so their groups simply don't render). Returns `undefined`
 * when nothing maps, so the caller can skip attaching an empty object.
 */
/** Surface-evidence method categories, tried in order (first match wins;
 *  unmatched -> "other"). The record's method_family and method_subclass
 *  overlap, so the subclass decides where it does and the family breaks
 *  ties. MUST match SURFACE_METHOD_RULES in the Worker and in
 *  scripts/build_figure_tsvs.py (Supp Fig 13) —
 *  tests/test_surface_method_rules_sync.py fails on drift. */
export const SURFACE_METHOD_RULES: readonly (readonly [string, string, string])[] = [
  ["family", "proximity_labeling", "proximity_labeling"],
  ["subclass", "surface_biotinylation", "surface_biotin_pulldown"],
  ["subclass", "cell_surface_capture", "cell_surface_capture_ms"],
  ["subclass", "N_glycoproteomics", "cell_surface_capture_ms"],
  ["family", "glycoproteomics", "cell_surface_capture_ms"],
  ["subclass", "live_cell_flow", "flow_cytometry"],
  ["subclass", "fixed_cell_flow", "flow_cytometry"],
  ["family", "flow_cytometry", "flow_cytometry"],
  ["subclass", "nonpermeabilized_IF", "immunofluorescence"],
  ["subclass", "permeabilized_IF", "immunofluorescence"],
  ["family", "immunofluorescence", "immunofluorescence"],
  ["subclass", "IHC", "immunohistochemistry"],
  ["subclass", "IHC_membranous", "immunohistochemistry"],
  ["family", "immunohistochemistry", "immunohistochemistry"],
  ["family", "functional_surface_assay", "functional_surface_assay"],
];

const NATIVE_EXPRESSION_SYSTEMS = new Set(["endogenous", "mixed", "knock_in_tag"]);

/** Labeling / capture chemistries only work on intact cells with
 *  membrane-impermeable reagents, so they count as live-cell unless a row is
 *  explicitly permeabilized. Flow and IF need an explicit live_cell label
 *  (their "nonpermeabilized" rows are usually fixed cells). Functional
 *  assays never count. MUST match the Worker's isLiveCellRow. */
const LIVE_BY_CHEMISTRY = new Set([
  "surface_biotin_pulldown",
  "cell_surface_capture_ms",
  "proximity_labeling",
]);

function isLiveCellRow(method: string, permeabilization: unknown): boolean {
  if (method === "functional_surface_assay") return false;
  if (permeabilization === "live_cell") return true;
  return LIVE_BY_CHEMISTRY.has(method) && permeabilization !== "permeabilized";
}

function surfaceMethodCategory(family: unknown, subclass: unknown): string {
  for (const [field, value, method] of SURFACE_METHOD_RULES) {
    if ((field === "family" ? family : subclass) === value) return method;
  }
  return "other";
}

/** Project surface_evidence.methods onto the three catalog facets. MUST
 *  match the Worker's projectSurfaceMethods (which reads the same fields,
 *  packed server-side). A method with a direct row is not repeated as
 *  supporting; rows at other relevance levels are not surface evidence. */
export function projectSurfaceMethods(methods: unknown): {
  surface_method_direct: string[];
  surface_method_supporting: string[];
  has_native_direct_surface_evidence: boolean;
  has_live_cell_surface_evidence: boolean;
} {
  const direct = new Set<string>();
  const supporting = new Set<string>();
  let native = false;
  // Live-cell: a direct row on live cells at native expression, excluding
  // functional assays (see isLiveCellRow). Overrides the record's baked
  // flag, which keyed on method family.
  let liveCell = false;
  for (const m of Array.isArray(methods) ? methods : []) {
    const row = m as Record<string, unknown>;
    const method = surfaceMethodCategory(row.method_family, row.method_subclass);
    if (row.accessibility_relevance === "direct_surface_accessibility") {
      direct.add(method);
      if (NATIVE_EXPRESSION_SYSTEMS.has(row.expression_system as string)) {
        native = true;
        if (isLiveCellRow(method, row.permeabilization)) liveCell = true;
      }
    } else if (row.accessibility_relevance === "supports_surface_localization") {
      supporting.add(method);
    }
  }
  for (const m of direct) supporting.delete(m);
  return {
    surface_method_direct: [...direct].sort(),
    surface_method_supporting: [...supporting].sort(),
    has_native_direct_surface_evidence: native,
    has_live_cell_surface_evidence: liveCell,
  };
}

/** Bin an ECD %-identity into a coarse band. `null` (no ortholog / paralog
 *  in Compara) → "none". MUST stay in sync with the Worker's
 *  `projectDeepDiveFilters` (cloudflare/workers/surfaceome_api/src/index.js). */
export function ecdBand(
  pct: number | null | undefined,
  hi: number,
  mid: number,
): "high" | "moderate" | "low" | "none" {
  if (pct == null) return "none";
  if (pct >= hi) return "high";
  if (pct >= mid) return "moderate";
  return "low";
}

/** Derived ECD-band fields and the numeric record field each bins from.
 *  Cross-species use 90/70 (preclinical-model cross-reactivity); paralog
 *  uses 70/40 (off-target cross-reactivity risk). */
const ECD_BAND_SOURCES: readonly {
  key: DdEnumKey;
  source: string;
  hi: number;
  mid: number;
}[] = [
  { key: "cyno_ortholog_ecd", source: "cyno_ortholog_ecd_pct_identity", hi: 90, mid: 70 },
  { key: "mouse_ortholog_ecd", source: "mouse_ortholog_ecd_pct_identity", hi: 90, mid: 70 },
  { key: "max_paralog_ecd", source: "max_paralog_ecd_pct_identity", hi: 70, mid: 40 },
];

/** Bucket a SURFACE-Bind n_sites count into the catalog's targetability
 *  enum. Mirrors the 4-way logic from the existing catalog quick-filter
 *  but as a forward enum value rather than a filter state. Keep in sync
 *  with the Worker's `projectDeepDiveFilters`. */
function surfaceBindTargetability(
  hasData: boolean,
  nSites: number,
): "high" | "moderate" | "none" | "not_scored" {
  if (!hasData) return "not_scored";
  if (nSites >= 3) return "high";
  if (nSites >= 1) return "moderate";
  return "none";
}

/** Rounded 1-decimal ECD % identity + 3-way ortholog provenance so consumers
 *  can distinguish 1:1 GLOB orthologs (0 predicted ECD aa) from absent or
 *  non-1:1 Compara families. MUST match the Worker's `orthologProvenance`. */
function orthologProvenance(
  pct: unknown,
  orthologCount: number | null,
): { pct: number | null; status: "one2one_ecd" | "one2one_no_ecd" | "no_highconf_one2one" | null } {
  if (typeof pct === "number" && Number.isFinite(pct)) {
    return { pct: Math.round(pct * 10) / 10, status: "one2one_ecd" };
  }
  if (typeof orthologCount === "number") {
    return {
      pct: null,
      status: orthologCount > 0 ? "one2one_no_ecd" : "no_highconf_one2one",
    };
  }
  return { pct: null, status: null };
}

export function pickDeepDiveFilters(
  filters: Record<string, unknown> | null | undefined,
  biologicalContext?: Record<string, unknown> | null,
  accessibilityRisks?: Record<string, unknown> | null,
  deterministicFeatures?: Record<string, unknown> | null,
  surfaceEvidence?: Record<string, unknown> | null,
): Record<string, unknown> | undefined {
  if (!filters) return undefined;
  const out: Record<string, unknown> = {};
  for (const f of DD_ENUM_FIELDS) {
    if (filters[f.key] != null) out[f.key] = filters[f.key];
  }
  for (const f of DD_BOOL_FIELDS) {
    if (typeof filters[f.key] === "boolean") out[f.key] = filters[f.key];
  }
  // Derived ECD bands — the numeric source lives in the record's filters
  // block; the band (not the float) is the catalog/compare facet.
  for (const b of ECD_BAND_SOURCES) {
    if (b.source in filters) {
      out[b.key] = ecdBand(filters[b.source] as number | null, b.hi, b.mid);
    }
  }
  // Numeric 1-decimal ECD % identity + 3-way ortholog provenance (row_schema 13+)
  // and 1-decimal full-length 1:1 ortholog % identity (row_schema 14+, rescuing
  // one2one_no_ecd GLOB/GPI orthologs). Mirrors the Worker's projectDeepDiveFiltersFromParts.
  const orth =
    (deterministicFeatures?.orthologs as
      | {
          mouse?: { full_length_pct_identity_to_human_canonical?: unknown }[];
          cynomolgus?: { full_length_pct_identity_to_human_canonical?: unknown }[];
        }
      | undefined) ?? undefined;
  const mouseList = Array.isArray(orth?.mouse) ? orth.mouse : null;
  const cynoList = Array.isArray(orth?.cynomolgus) ? orth.cynomolgus : null;
  for (const [pctKey, fullKey, statusKey, src, list] of [
    ["mouse_ortholog_ecd_pct", "mouse_ortholog_full_pct", "mouse_ortholog_status", "mouse_ortholog_ecd_pct_identity", mouseList],
    ["cyno_ortholog_ecd_pct", "cyno_ortholog_full_pct", "cyno_ortholog_status", "cyno_ortholog_ecd_pct_identity", cynoList],
  ] as const) {
    const prov = orthologProvenance(filters[src], list ? list.length : null);
    if (prov.pct != null) out[pctKey] = prov.pct;
    const rawFull = list?.[0]?.full_length_pct_identity_to_human_canonical;
    if (typeof rawFull === "number" && Number.isFinite(rawFull)) {
      out[fullKey] = Math.round(rawFull * 10) / 10;
    }
    if (prov.status != null) out[statusKey] = prov.status;
  }
  // Sourced from biological_context, not filters — the record schema
  // keeps the localization in the biology block. MUST stay in sync with
  // the Worker's `projectDeepDiveFilters` (which performs the same
  // pull on the server side).
  const sl =
    (biologicalContext?.subcellular_localization as
      | { primary_compartment?: unknown }
      | undefined) ?? undefined;
  if (sl && typeof sl.primary_compartment === "string") {
    out.primary_compartment = sl.primary_compartment;
  }
  // Sourced from accessibility_risks.restricted_subdomain.domain ONLY
  // when present === true. The schema requires `domain` to always be
  // set (with "unknown" as the not-applicable sentinel); projecting it
  // unconditionally would pile every non-restricted gene into the
  // "unknown" bucket and drown the signal. MUST stay in sync with the
  // Worker's `projectDeepDiveFilters`.
  const rs =
    (accessibilityRisks?.restricted_subdomain as
      | { present?: unknown; domain?: unknown }
      | undefined) ?? undefined;
  if (rs && rs.present === true && typeof rs.domain === "string") {
    out.restricted_subdomain_kind = rs.domain;
  }
  // Same project-when-present pattern for secreted_form.source — only
  // surface the source when there's a secreted form to attribute it to.
  // Empty/null source on a present-true secreted form is allowed by the
  // schema (`source: SecretedFormSource | None`); skip silently.
  const sf =
    (accessibilityRisks?.secreted_form as
      | { present?: unknown; source?: unknown }
      | undefined) ?? undefined;
  if (sf && sf.present === true && typeof sf.source === "string") {
    out.secreted_form_source = sf.source;
  }
  // SURFACE-Bind facets (Balbi 2026, PMID 41604262) — sourced from
  // `deterministic_features.surface_bind`. MUST stay in sync with the
  // Worker's `projectDeepDiveFilters`. Bucket `n_sites` into the same
  // 4-way targetability enum the existing catalog quick-filter uses.
  const sb =
    (deterministicFeatures?.surface_bind as
      | { has_data?: unknown; n_sites?: unknown; main_class?: unknown }
      | undefined) ?? undefined;
  if (sb) {
    const hasData = sb.has_data === true;
    const nSites = typeof sb.n_sites === "number" ? sb.n_sites : 0;
    out.surface_bind_targetability = surfaceBindTargetability(hasData, nSites);
    // `main_class` is only meaningful when has_data=true (it's the
    // family axis from SURFACE-Bind's reference table). Skip when
    // unscored so the filter UI doesn't show every not-in-SURFACE-Bind
    // gene as a single bucket.
    if (hasData && typeof sb.main_class === "string") {
      out.surface_bind_main_class = sb.main_class;
    }
  }
  // Schweke 2024 homo-oligomer prediction (PMID 38325366) — sourced
  // from `deterministic_features.homo_oligomerization.is_homo_oligomer`.
  // Schweke is POSITIVES-ONLY: an absent/empty block (pre-Schweke
  // annotation, ~16% of in-tree snapshots) means "not in the predicted
  // homomer refset" — coerce to `false` so the filter has a value to
  // match against. The live Worker LEFT JOINs `schweke_homomer_public`
  // and patches the record at serve-time for these legacy snapshots
  // (see handleGene in cloudflare/workers/surfaceome_api/src/index.js,
  // commit e14a2feb4) — the SSG-fallback path here mirrors the same
  // "absent = false" semantics so the filter behaves consistently
  // whether the record arrived via Worker or local snapshot.
  const ho =
    (deterministicFeatures?.homo_oligomerization as
      | { is_homo_oligomer?: unknown }
      | undefined) ?? undefined;
  out.is_homo_oligomer = ho?.is_homo_oligomer === true;
  // Transmembrane-topology facets — sourced from
  // deterministic_features.canonical_topology (DeepTMHMM v1.0.24). MUST
  // stay in sync with the Worker's projectDeepDiveFiltersFromParts (which
  // reads the same scalar via json_extract). `has_tm` / `tm_count_band`
  // derive from tm_helix_count.
  const ct =
    (deterministicFeatures?.canonical_topology as
      | { tm_helix_count?: unknown }
      | undefined) ?? undefined;
  if (ct && typeof ct.tm_helix_count === "number") {
    const tmc = ct.tm_helix_count;
    out.has_tm = tmc > 0;
    out.tm_count_band = tmc === 0 ? "none" : tmc === 1 ? "single" : "multi";
  }
  // Surface-evidence method facets — sourced from surface_evidence.methods.
  // MUST stay in sync with the Worker's projectSurfaceMethods. Also
  // re-derives has_live_cell_surface_evidence, overriding the copy taken
  // from the record's filters block above (the baked flag keyed on method
  // family; it was itself derived from this block, so a record without
  // methods has it false either way).
  Object.assign(out, projectSurfaceMethods(surfaceEvidence?.methods));
  return Object.keys(out).length > 0 ? out : undefined;
}
