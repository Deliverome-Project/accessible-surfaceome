"use client";

import { useEffect, useState, type Dispatch, type SetStateAction } from "react";
import {
  DD_BOOL_FIELDS,
  DD_ENUM_FIELDS,
  type DdBoolKey,
  type DdEnumKey,
} from "../../lib/deep-dive-fields";
import {
  INDUCTION_SUBS,
  PRESETS,
  type DeepDiveTier,
  type InductionSubKey,
  type PresetKey,
} from "../../lib/catalog-presets";
import {
  emptyCatalogUrlState,
  isEmptyCatalogUrlState,
  parseCatalogUrl,
  serializeCatalogUrl,
  type CatalogUrlVocabulary,
  type ProteomicsMode,
} from "../../lib/catalog-url-state";
import {
  DB_KEYS,
  DEFAULT_SORT_KEY,
  REASON_GROUPS,
  REASON_OTHER,
  SORT_KEYS,
  TIER_OPTIONS,
  VERDICT_OPTIONS,
  naturalSortDir,
  type DbKey,
  type DdBoolFilter,
  type SortDir,
  type SortKey,
  type SurfaceBindFilter,
  type VerdictKey,
} from "./types";

interface CatalogUrlSyncParams {
  query: string;
  setQuery: Dispatch<SetStateAction<string>>;
  sortKey: SortKey;
  setSortKey: Dispatch<SetStateAction<SortKey>>;
  sortDir: SortDir;
  setSortDir: Dispatch<SetStateAction<SortDir>>;
  presetKeys: Set<PresetKey>;
  setPresetKeys: Dispatch<SetStateAction<Set<PresetKey>>>;
  inductionSubs: Set<InductionSubKey>;
  setInductionSubs: Dispatch<SetStateAction<Set<InductionSubKey>>>;
  lowLitSurfy: boolean;
  setLowLitSurfy: Dispatch<SetStateAction<boolean>>;
  dbFilter: Set<DbKey>;
  setDbFilter: Dispatch<SetStateAction<Set<DbKey>>>;
  nSourcesFilter: Set<number>;
  setNSourcesFilter: Dispatch<SetStateAction<Set<number>>>;
  tierFilter: Set<DeepDiveTier>;
  setTierFilter: Dispatch<SetStateAction<Set<DeepDiveTier>>>;
  verdictFilter: Set<VerdictKey>;
  setVerdictFilter: Dispatch<SetStateAction<Set<VerdictKey>>>;
  reasonFilter: Set<string>;
  setReasonFilter: Dispatch<SetStateAction<Set<string>>>;
  deepDiveFilter: "yes" | "no" | null;
  setDeepDiveFilter: Dispatch<SetStateAction<"yes" | "no" | null>>;
  surfaceBindFilter: SurfaceBindFilter;
  setSurfaceBindFilter: Dispatch<SetStateAction<SurfaceBindFilter>>;
  proteomicsFilter: ProteomicsMode | null;
  setProteomicsFilter: Dispatch<SetStateAction<ProteomicsMode | null>>;
  ddEnumFilters: Record<DdEnumKey, Set<string>>;
  setDdEnumFilters: Dispatch<SetStateAction<Record<DdEnumKey, Set<string>>>>;
  ddBoolFilters: Record<DdBoolKey, DdBoolFilter>;
  setDdBoolFilters: Dispatch<SetStateAction<Record<DdBoolKey, DdBoolFilter>>>;
  setShowFilters: Dispatch<SetStateAction<boolean>>;
  setDatabasesGroupOpen: Dispatch<SetStateAction<boolean>>;
  setTriageGroupOpen: Dispatch<SetStateAction<boolean>>;
  setDeepDiveGroupOpen: Dispatch<SetStateAction<boolean>>;
}

export function useCatalogUrlSync(params: CatalogUrlSyncParams) {
  const {
    query,
    setQuery,
    sortKey,
    setSortKey,
    sortDir,
    setSortDir,
    presetKeys,
    setPresetKeys,
    inductionSubs,
    setInductionSubs,
    lowLitSurfy,
    setLowLitSurfy,
    dbFilter,
    setDbFilter,
    nSourcesFilter,
    setNSourcesFilter,
    tierFilter,
    setTierFilter,
    verdictFilter,
    setVerdictFilter,
    reasonFilter,
    setReasonFilter,
    deepDiveFilter,
    setDeepDiveFilter,
    surfaceBindFilter,
    setSurfaceBindFilter,
    proteomicsFilter,
    setProteomicsFilter,
    ddEnumFilters,
    setDdEnumFilters,
    ddBoolFilters,
    setDdBoolFilters,
    setShowFilters,
    setDatabasesGroupOpen,
    setTriageGroupOpen,
    setDeepDiveGroupOpen,
  } = params;

  const [urlHydrated, setUrlHydrated] = useState(false);

  useEffect(() => {
    const vocab: CatalogUrlVocabulary = {
      presets: PRESETS.map((p) => p.key).filter((k) => k !== "all"),
      triggers: INDUCTION_SUBS.map((s) => s.key),
      db: DB_KEYS.map((d) => d.key),
      tiers: TIER_OPTIONS.map((t) => t.key),
      verdicts: VERDICT_OPTIONS.map((v) => v.key),
      reasons: [...REASON_GROUPS.flatMap((g) => g.reasons), REASON_OTHER],
      ddEnum: Object.fromEntries(DD_ENUM_FIELDS.map((f) => [f.key, f.values])),
      ddBoolKeys: DD_BOOL_FIELDS.map((f) => f.key),
      sortKeys: SORT_KEYS,
    };
    const s = parseCatalogUrl(window.location.search, vocab);
    if (!isEmptyCatalogUrlState(s)) {
      if (s.sort) {
        const k = s.sort as SortKey;
        setSortKey(k);
        setSortDir(s.dir ?? naturalSortDir(k));
      }
      setQuery(s.q);
      setPresetKeys(new Set(s.presets as PresetKey[]));
      setInductionSubs(new Set(s.triggers as InductionSubKey[]));
      setLowLitSurfy(s.lowLit);
      setDbFilter(new Set(s.db as DbKey[]));
      setNSourcesFilter(new Set(s.nSources));
      setTierFilter(new Set(s.tiers as DeepDiveTier[]));
      setVerdictFilter(new Set(s.verdicts as VerdictKey[]));
      setReasonFilter(new Set(s.reasons));
      setDeepDiveFilter(s.deepDive);
      setSurfaceBindFilter(s.surfaceBind);
      setProteomicsFilter(s.proteomics);
      setDdEnumFilters((prev) => {
        const out = { ...prev };
        for (const f of DD_ENUM_FIELDS) out[f.key] = new Set(s.ddEnum[f.key] ?? []);
        return out;
      });
      setDdBoolFilters((prev) => {
        const out = { ...prev };
        for (const f of DD_BOOL_FIELDS) out[f.key] = s.ddBool[f.key] ?? "any";
        return out;
      });
      const panelFilters =
        s.db.length +
        s.nSources.length +
        s.verdicts.length +
        s.reasons.length +
        s.tiers.length +
        Object.keys(s.ddEnum).length +
        Object.keys(s.ddBool).length +
        (s.surfaceBind ? 1 : 0) +
        (s.proteomics ? 1 : 0);
      if (panelFilters > 0) setShowFilters(true);
      if (s.db.length || s.nSources.length || s.proteomics) setDatabasesGroupOpen(true);
      if (s.verdicts.length || s.reasons.length) setTriageGroupOpen(true);
      if (
        s.tiers.length ||
        Object.keys(s.ddEnum).length ||
        Object.keys(s.ddBool).length ||
        s.surfaceBind
      ) {
        setDeepDiveGroupOpen(true);
      }
    }
    setUrlHydrated(true);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  useEffect(() => {
    if (!urlHydrated) return;
    const s = emptyCatalogUrlState();
    s.q = query.trim();
    s.presets = [...presetKeys].filter((k) => k !== "all");
    s.triggers = presetKeys.has("induced") ? [...inductionSubs] : [];
    s.lowLit = lowLitSurfy;
    s.db = [...dbFilter];
    s.nSources = [...nSourcesFilter];
    s.tiers = TIER_OPTIONS.map((t) => t.key).filter((k) => tierFilter.has(k));
    s.verdicts = [...verdictFilter];
    s.reasons = [...reasonFilter];
    s.deepDive = deepDiveFilter;
    s.surfaceBind = surfaceBindFilter;
    s.proteomics = proteomicsFilter;
    for (const f of DD_ENUM_FIELDS) {
      if (ddEnumFilters[f.key].size) s.ddEnum[f.key] = [...ddEnumFilters[f.key]];
    }
    for (const f of DD_BOOL_FIELDS) {
      const mode = ddBoolFilters[f.key];
      if (mode !== "any") s.ddBool[f.key] = mode;
    }
    if (sortKey !== DEFAULT_SORT_KEY || sortDir !== naturalSortDir(DEFAULT_SORT_KEY)) {
      s.sort = sortKey;
      s.dir = sortDir === naturalSortDir(sortKey) ? null : sortDir;
    }
    const qs = serializeCatalogUrl(s);
    const next = `${window.location.pathname}${qs ? `?${qs}` : ""}${window.location.hash}`;
    const current = `${window.location.pathname}${window.location.search}${window.location.hash}`;
    if (next !== current) window.history.replaceState(window.history.state, "", next);
  }, [
    urlHydrated,
    query,
    presetKeys,
    inductionSubs,
    lowLitSurfy,
    dbFilter,
    nSourcesFilter,
    tierFilter,
    verdictFilter,
    reasonFilter,
    deepDiveFilter,
    surfaceBindFilter,
    proteomicsFilter,
    ddEnumFilters,
    ddBoolFilters,
    sortKey,
    sortDir,
  ]);
}
