import type { CatalogRow } from "../../lib/surfaceome";
import {
  DD_BOOL_FIELDS,
  DD_ENUM_FIELDS,
  type DdBoolKey,
  type DdEnumKey,
} from "../../lib/deep-dive-fields";
import {
  INDUCTION_SUBS,
  PRESETS,
  deepDiveTier,
  effectiveEvidenceGrade,
  isLowLiteratureSurface,
  type DeepDiveTier,
  type InductionSubKey,
  type PresetKey,
} from "../../lib/catalog-presets";
import type { ProteomicsMode } from "../../lib/catalog-url-state";
import {
  sortValue,
  type DbKey,
  type DdBoolFilter,
  type SortDir,
  type SortKey,
  type SurfaceBindFilter,
  type VerdictKey,
} from "./types";

export interface CatalogFilterInput {
  query: string;
  dbFilter: ReadonlySet<DbKey>;
  nSourcesFilter: ReadonlySet<number>;
  tierFilter: ReadonlySet<DeepDiveTier>;
  verdictFilter: ReadonlySet<VerdictKey>;
  reasonFilter: ReadonlySet<string>;
  deepDiveFilter: "yes" | "no" | null;
  surfaceBindFilter: SurfaceBindFilter;
  proteomicsFilter: ProteomicsMode | null;
  ddActive: boolean;
  ddEnumFilters: Record<DdEnumKey, Set<string>>;
  ddBoolFilters: Record<DdBoolKey, DdBoolFilter>;
  presetKeys: ReadonlySet<PresetKey>;
  inductionSubs: ReadonlySet<InductionSubKey>;
  lowLitSurfy: boolean;
}

export function filterCatalogRows(rows: CatalogRow[], input: CatalogFilterInput): CatalogRow[] {
  const q = input.query.trim().toLowerCase();
  const dbList = Array.from(input.dbFilter);
  return rows.filter((r) => {
    if (q) {
      const syn = r.synonyms ? r.synonyms.join(" ") : "";
      const hay = `${r.symbol} ${r.uniprot} ${r.name ?? ""} ${syn}`.toLowerCase();
      if (!hay.includes(q)) return false;
    }
    if (dbList.length > 0) {
      for (const dbKey of dbList) {
        if (!r.db[dbKey]) return false;
      }
    }
    if (input.nSourcesFilter.size > 0 && !input.nSourcesFilter.has(r.n_sources)) {
      return false;
    }
    if (input.tierFilter.size > 0) {
      const ddf = r.deep_dive_filters;
      if (!ddf || !input.tierFilter.has(deepDiveTier(ddf).tier)) return false;
    }
    if (input.verdictFilter.size > 0) {
      const v = r.triage_by_model[1]?.verdict;
      if (v !== "yes" && v !== "contextual" && v !== "no") return false;
      if (!input.verdictFilter.has(v)) return false;
    }
    if (input.reasonFilter.size > 0) {
      const reason = r.triage_by_model[1]?.reason ?? "";
      if (!input.reasonFilter.has(reason)) return false;
    }
    if (input.deepDiveFilter !== null) {
      const k = r.deep_dive ? "yes" : "no";
      if (k !== input.deepDiveFilter) return false;
    }
    if (input.proteomicsFilter !== null) {
      const n = r.sp_counted ?? 0;
      if (input.proteomicsFilter === "none" ? n !== 0 : n < Number(input.proteomicsFilter.slice(2))) {
        return false;
      }
    }
    if (input.surfaceBindFilter !== null) {
      const sb = r.surface_bind_sites;
      switch (input.surfaceBindFilter) {
        case "any":
          if (sb == null) return false;
          break;
        case "ge1":
          if (sb == null || sb < 1) return false;
          break;
        case "ge3":
          if (sb == null || sb < 3) return false;
          break;
        case "not_in":
          if (sb != null) return false;
          break;
      }
    }
    if (input.presetKeys.size > 0) {
      const ddf = r.deep_dive_filters;
      if (!ddf) return false;
      const matchAny = PRESETS.some((p) => {
        if (!input.presetKeys.has(p.key)) return false;
        if (!p.predicate(ddf)) return false;
        if (p.key === "induced" && input.inductionSubs.size > 0) {
          return INDUCTION_SUBS.some((s) => input.inductionSubs.has(s.key) && s.predicate(ddf));
        }
        return true;
      });
      if (!matchAny) return false;
    }
    if (input.lowLitSurfy) {
      const ddf = r.deep_dive_filters;
      const lowLit =
        r.low_lit_uniprot ?? (!!ddf && isLowLiteratureSurface(ddf, r.db.uniprot === 1));
      if (!lowLit) return false;
    }
    if (input.ddActive) {
      const ddf = r.deep_dive_filters;
      if (!ddf) return false;
      for (const f of DD_ENUM_FIELDS) {
        const sel = input.ddEnumFilters[f.key];
        if (sel.size === 0) continue;
        if (f.multi) {
          const vs = ddf[f.key] as string[] | undefined;
          if (!Array.isArray(vs) || !vs.some((v) => sel.has(v))) return false;
          continue;
        }
        // The Evidence grade chip filters on the synthesizer's holistic grade
        // (`effectiveEvidenceGrade`), matching the table column, sort order,
        // gene header, and Canonical/Likely predicates.
        const v = (
          f.key === "evidence_grade" ? effectiveEvidenceGrade(ddf) : ddf[f.key]
        ) as string | undefined;
        if (v == null || !sel.has(v)) return false;
      }
      for (const f of DD_BOOL_FIELDS) {
        const mode = input.ddBoolFilters[f.key];
        if (mode === "any") continue;
        const v = ddf[f.key] as boolean | undefined;
        if (typeof v !== "boolean") return false;
        if (mode === "yes" && !v) return false;
        if (mode === "no" && v) return false;
      }
    }
    return true;
  });
}

function relevanceRank(r: CatalogRow, q: string): number {
  if (!q) return 0;
  const sym = r.symbol.toLowerCase();
  const up = r.uniprot.toLowerCase();
  const aliases = (r.synonyms ?? []).map((s) => s.toLowerCase());
  if (sym === q) return 0;
  if (up === q) return 1;
  if (aliases.some((a) => a === q)) return 2;
  if (sym.startsWith(q)) return 3;
  if (aliases.some((a) => a.startsWith(q))) return 4;
  if (sym.includes(q)) return 5;
  if (up.includes(q)) return 6;
  if ((r.name ?? "").toLowerCase().includes(q)) return 7;
  if (aliases.some((a) => a.includes(q))) return 8;
  return 9;
}

export function sortCatalogRows(
  filtered: CatalogRow[],
  sortKey: SortKey,
  sortDir: SortDir,
  query: string,
): CatalogRow[] {
  const copy = filtered.slice();
  const dir = sortDir === "asc" ? 1 : -1;
  const q = query.trim().toLowerCase();
  copy.sort((a, b) => {
    if (q) {
      const ra = relevanceRank(a, q);
      const rb = relevanceRank(b, q);
      if (ra !== rb) return ra - rb;
      if (a.n_sources !== b.n_sources) return b.n_sources - a.n_sources;
    }
    const av = sortValue(a, sortKey);
    const bv = sortValue(b, sortKey);
    if (av < bv) return -1 * dir;
    if (av > bv) return 1 * dir;
    return a.symbol < b.symbol ? -1 : a.symbol > b.symbol ? 1 : 0;
  });
  return copy;
}
