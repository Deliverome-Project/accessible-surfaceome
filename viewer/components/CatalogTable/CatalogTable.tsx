"use client";

import { useEffect, useMemo, useRef, useState } from "react";
import { useVirtualizer } from "@tanstack/react-virtual";
import {
  DD_BOOL_FIELDS,
  DD_ENUM_FIELDS,
  type DdBoolKey,
  type DdEnumKey,
} from "../../lib/deep-dive-fields";
import type {
  DeepDiveTier,
  InductionSubKey,
  PresetKey,
} from "../../lib/catalog-presets";
import type { ProteomicsMode } from "../../lib/catalog-url-state";
import {
  CatalogRationaleDrawer,
  type CatalogTriageDetailState,
} from "./CatalogRationaleDrawer";
import { PresetBar } from "./PresetBar";
import { CatalogToolbar } from "./CatalogToolbar";
import { FilterPanel } from "./FilterPanel";
import { CatalogRowView, CatalogTableHeader } from "./CatalogRowView";
import { filterCatalogRows, sortCatalogRows } from "./filterRows";
import { useCatalogUrlSync } from "./useCatalogUrlSync";
import { useTriageDrawer } from "./useTriageDrawer";
import {
  DEFAULT_SORT_KEY,
  GRID_TEMPLATE,
  REASON_GROUPS,
  REASON_OTHER,
  ROW_ESTIMATE_PX,
  ROW_OVERSCAN,
  fallbackFromRows,
  geneNameFromRows,
  naturalSortDir,
  type CatalogTableProps,
  type DbKey,
  type DdBoolFilter,
  type DdPartitions,
  type SortDir,
  type SortKey,
  type SurfaceBindFilter,
  type VerdictKey,
} from "./types";
import styles from "./CatalogTable.module.css";

// Partition the shared DD_ENUM_FIELDS / DD_BOOL_FIELDS registry into the
// three collapsible subsections rendered by DeepDiveFilterSection:
//   * "Surface call"  — provenance === "llm" && !isRisk
//   * "Risks"         — isRisk
//   * "Deterministic" — provenance === "deterministic"
const DD_PARTITIONS: DdPartitions = {
  surfaceCallEnum: DD_ENUM_FIELDS.filter(
    (f) => f.provenance === "llm" && !f.isRisk,
  ),
  surfaceCallBool: DD_BOOL_FIELDS.filter(
    (f) => f.provenance === "llm" && !f.isRisk,
  ),
  riskEnum: DD_ENUM_FIELDS.filter((f) => f.isRisk),
  riskBool: DD_BOOL_FIELDS.filter((f) => f.isRisk),
  deterministicEnum: DD_ENUM_FIELDS.filter(
    (f) => f.provenance === "deterministic",
  ),
  deterministicBool: DD_BOOL_FIELDS.filter(
    (f) => f.provenance === "deterministic",
  ),
};

export function CatalogTable({
  rows,
  generated_at,
  n_rows,
  n_with_deep_dive,
  universe_version,
  n_proteomics_datasets,
}: CatalogTableProps) {
  const [query, setQuery] = useState("");
  const [sortKey, setSortKey] = useState<SortKey>(DEFAULT_SORT_KEY);
  const [sortDir, setSortDir] = useState<SortDir>(naturalSortDir(DEFAULT_SORT_KEY));
  const [showFilters, setShowFilters] = useState(false);
  const [databasesGroupOpen, setDatabasesGroupOpen] = useState(false);
  const [triageGroupOpen, setTriageGroupOpen] = useState(false);
  const [deepDiveGroupOpen, setDeepDiveGroupOpen] = useState(false);
  const [ddLlmOpen, setDdLlmOpen] = useState(true);
  const [ddRisksOpen, setDdRisksOpen] = useState(true);
  const [ddDetOpen, setDdDetOpen] = useState(true);
  const [presetKeys, setPresetKeys] = useState<Set<PresetKey>>(() => new Set());
  const [lowLitSurfy, setLowLitSurfy] = useState(false);
  const [inductionSubs, setInductionSubs] = useState<Set<InductionSubKey>>(() => new Set());

  const prevShowFiltersRef = useRef(showFilters);
  useEffect(() => {
    const wasOpen = prevShowFiltersRef.current;
    prevShowFiltersRef.current = showFilters;
    if (!wasOpen && showFilters && presetKeys.size > 0) {
      setDeepDiveGroupOpen(true);
      setDdRisksOpen(false);
      setDdDetOpen(false);
    }
  }, [showFilters, presetKeys]);

  const [dbFilter, setDbFilter] = useState<Set<DbKey>>(new Set());
  const [nSourcesFilter, setNSourcesFilter] = useState<Set<number>>(new Set());
  const [tierFilter, setTierFilter] = useState<Set<DeepDiveTier>>(new Set());
  const [verdictFilter, setVerdictFilter] = useState<Set<VerdictKey>>(new Set());
  const [reasonFilter, setReasonFilter] = useState<Set<string>>(new Set());
  const [deepDiveFilter, setDeepDiveFilter] = useState<"yes" | "no" | null>(null);
  const [surfaceBindFilter, setSurfaceBindFilter] = useState<SurfaceBindFilter>(null);
  const [proteomicsFilter, setProteomicsFilter] = useState<ProteomicsMode | null>(null);
  const [ddEnumFilters, setDdEnumFilters] = useState<Record<DdEnumKey, Set<string>>>(() => {
    const out = {} as Record<DdEnumKey, Set<string>>;
    for (const f of DD_ENUM_FIELDS) out[f.key] = new Set();
    return out;
  });
  const [ddBoolFilters, setDdBoolFilters] = useState<Record<DdBoolKey, DdBoolFilter>>(() => {
    const out = {} as Record<DdBoolKey, DdBoolFilter>;
    for (const f of DD_BOOL_FIELDS) out[f.key] = "any";
    return out;
  });

  function toggleDbFilter(key: DbKey) {
    setDbFilter((prev) => {
      const next = new Set(prev);
      if (next.has(key)) next.delete(key);
      else next.add(key);
      return next;
    });
  }
  function toggleNSourcesFilter(n: number) {
    setNSourcesFilter((prev) => {
      const next = new Set(prev);
      if (next.has(n)) next.delete(n);
      else next.add(n);
      return next;
    });
  }
  function toggleTierFilter(key: DeepDiveTier) {
    setTierFilter((prev) => {
      const next = new Set(prev);
      if (next.has(key)) next.delete(key);
      else next.add(key);
      return next;
    });
  }
  function toggleVerdictFilter(key: VerdictKey) {
    const nextVerdict = new Set(verdictFilter);
    if (nextVerdict.has(key)) nextVerdict.delete(key);
    else nextVerdict.add(key);
    setVerdictFilter(nextVerdict);
    if (nextVerdict.size === 0) return;
    setReasonFilter((prev) => {
      const compatible = new Set<string>();
      for (const r of prev) {
        if (r === REASON_OTHER) {
          compatible.add(r);
          continue;
        }
        const group = REASON_GROUPS.find((g) => g.reasons.includes(r));
        if (group && nextVerdict.has(group.verdict)) {
          compatible.add(r);
        }
      }
      return compatible;
    });
  }
  function toggleReasonFilter(key: string) {
    setReasonFilter((prev) => {
      const next = new Set(prev);
      if (next.has(key)) next.delete(key);
      else next.add(key);
      return next;
    });
  }
  function toggleDeepDiveFilter(key: "yes" | "no") {
    setDeepDiveFilter((prev) => (prev === key ? null : key));
  }
  function toggleSurfaceBindFilter(key: NonNullable<SurfaceBindFilter>) {
    setSurfaceBindFilter((prev) => (prev === key ? null : key));
  }
  function toggleDdEnumFilter(field: DdEnumKey, value: string) {
    setDdEnumFilters((prev) => {
      const nextSet = new Set(prev[field]);
      if (nextSet.has(value)) nextSet.delete(value);
      else nextSet.add(value);
      return { ...prev, [field]: nextSet };
    });
  }
  function cycleDdBoolFilter(field: DdBoolKey, value: DdBoolFilter) {
    setDdBoolFilters((prev) => ({
      ...prev,
      [field]: prev[field] === value ? "any" : value,
    }));
  }
  function clearAdvancedFilters() {
    setDbFilter(new Set());
    setNSourcesFilter(new Set());
    setTierFilter(new Set());
    setVerdictFilter(new Set());
    setReasonFilter(new Set());
    setDeepDiveFilter(null);
    setSurfaceBindFilter(null);
    setProteomicsFilter(null);
    setDdEnumFilters(() => {
      const out = {} as Record<DdEnumKey, Set<string>>;
      for (const f of DD_ENUM_FIELDS) out[f.key] = new Set();
      return out;
    });
    setDdBoolFilters(() => {
      const out = {} as Record<DdBoolKey, DdBoolFilter>;
      for (const f of DD_BOOL_FIELDS) out[f.key] = "any";
      return out;
    });
  }

  const ddEnumActiveCount = DD_ENUM_FIELDS.reduce(
    (n, f) => n + (ddEnumFilters[f.key].size > 0 ? 1 : 0),
    0,
  );
  const ddBoolActiveCount = DD_BOOL_FIELDS.reduce(
    (n, f) => n + (ddBoolFilters[f.key] !== "any" ? 1 : 0),
    0,
  );
  const ddActiveCount =
    ddEnumActiveCount +
    ddBoolActiveCount +
    (surfaceBindFilter !== null ? 1 : 0) +
    (tierFilter.size > 0 ? 1 : 0);

  const activeFilterCount =
    dbFilter.size +
    nSourcesFilter.size +
    verdictFilter.size +
    reasonFilter.size +
    (deepDiveFilter !== null ? 1 : 0) +
    (proteomicsFilter !== null ? 1 : 0) +
    ddActiveCount;
  const ddActive = ddEnumActiveCount + ddBoolActiveCount > 0;

  const visibleReasonGroups = useMemo<{
    groups: typeof REASON_GROUPS;
    showOther: boolean;
    hint: string | null;
  }>(() => {
    if (verdictFilter.size === 0) {
      return { groups: REASON_GROUPS, showOther: true, hint: null };
    }
    return {
      groups: REASON_GROUPS.filter((g) => verdictFilter.has(g.verdict)),
      showOther: true,
      hint: null,
    };
  }, [verdictFilter]);

  const {
    selectedSymbol,
    setSelectedSymbol,
    triageDetails,
    drawerRef,
    handleSelectSymbol,
  } = useTriageDrawer();

  const [mounted, setMounted] = useState(false);
  useEffect(() => setMounted(true), []);

  useCatalogUrlSync({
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
  });

  const scrollRef = useRef<HTMLDivElement | null>(null);

  const filtered = useMemo(
    () =>
      filterCatalogRows(rows, {
        query,
        dbFilter,
        nSourcesFilter,
        tierFilter,
        verdictFilter,
        reasonFilter,
        deepDiveFilter,
        surfaceBindFilter,
        proteomicsFilter,
        ddActive,
        ddEnumFilters,
        ddBoolFilters,
        presetKeys,
        inductionSubs,
        lowLitSurfy,
      }),
    [
      rows,
      query,
      dbFilter,
      nSourcesFilter,
      tierFilter,
      verdictFilter,
      reasonFilter,
      deepDiveFilter,
      surfaceBindFilter,
      proteomicsFilter,
      ddActive,
      ddEnumFilters,
      ddBoolFilters,
      presetKeys,
      inductionSubs,
      lowLitSurfy,
    ],
  );

  const sorted = useMemo(
    () => sortCatalogRows(filtered, sortKey, sortDir, query),
    [filtered, sortKey, sortDir, query],
  );

  const virtualizer = useVirtualizer({
    count: sorted.length,
    getScrollElement: () => scrollRef.current,
    estimateSize: () => ROW_ESTIMATE_PX,
    overscan: ROW_OVERSCAN,
    getItemKey: (index) => sorted[index]?.symbol ?? index,
  });

  const virtualItems = virtualizer.getVirtualItems();
  const totalSize = virtualizer.getTotalSize();

  function setSort(k: SortKey) {
    if (k === sortKey) {
      setSortDir(sortDir === "asc" ? "desc" : "asc");
    } else {
      setSortKey(k);
      setSortDir(naturalSortDir(k));
    }
  }

  const gridStyle: React.CSSProperties = {
    ["--catalog-cols" as string]: GRID_TEMPLATE,
  };

  return (
    <div className={styles.wrap} style={gridStyle}>
      <PresetBar
        rows={rows}
        presetKeys={presetKeys}
        setPresetKeys={setPresetKeys}
        inductionSubs={inductionSubs}
        setInductionSubs={setInductionSubs}
        lowLitSurfy={lowLitSurfy}
        setLowLitSurfy={setLowLitSurfy}
      />

      <CatalogToolbar
        query={query}
        setQuery={setQuery}
        deepDiveFilter={deepDiveFilter}
        setDeepDiveFilter={setDeepDiveFilter}
        showFilters={showFilters}
        setShowFilters={setShowFilters}
        activeFilterCount={activeFilterCount}
        n_rows={n_rows}
        n_with_deep_dive={n_with_deep_dive}
        rowsCount={rows.length}
        sorted={sorted}
        universe_version={universe_version}
        generated_at={generated_at}
      />

      {showFilters ? (
        <FilterPanel
          databasesGroupOpen={databasesGroupOpen}
          setDatabasesGroupOpen={setDatabasesGroupOpen}
          triageGroupOpen={triageGroupOpen}
          setTriageGroupOpen={setTriageGroupOpen}
          deepDiveGroupOpen={deepDiveGroupOpen}
          setDeepDiveGroupOpen={setDeepDiveGroupOpen}
          ddLlmOpen={ddLlmOpen}
          setDdLlmOpen={setDdLlmOpen}
          ddRisksOpen={ddRisksOpen}
          setDdRisksOpen={setDdRisksOpen}
          ddDetOpen={ddDetOpen}
          setDdDetOpen={setDdDetOpen}
          dbFilter={dbFilter}
          toggleDbFilter={toggleDbFilter}
          nSourcesFilter={nSourcesFilter}
          toggleNSourcesFilter={toggleNSourcesFilter}
          proteomicsFilter={proteomicsFilter}
          setProteomicsFilter={setProteomicsFilter}
          n_proteomics_datasets={n_proteomics_datasets}
          verdictFilter={verdictFilter}
          toggleVerdictFilter={toggleVerdictFilter}
          reasonFilter={reasonFilter}
          toggleReasonFilter={toggleReasonFilter}
          visibleReasonGroups={visibleReasonGroups}
          deepDiveFilter={deepDiveFilter}
          toggleDeepDiveFilter={toggleDeepDiveFilter}
          n_with_deep_dive={n_with_deep_dive}
          n_rows={n_rows}
          tierFilter={tierFilter}
          toggleTierFilter={toggleTierFilter}
          surfaceBindFilter={surfaceBindFilter}
          toggleSurfaceBindFilter={toggleSurfaceBindFilter}
          ddEnumFilters={ddEnumFilters}
          toggleDdEnumFilter={toggleDdEnumFilter}
          ddBoolFilters={ddBoolFilters}
          cycleDdBoolFilter={cycleDdBoolFilter}
          ddActiveCount={ddActiveCount}
          activeFilterCount={activeFilterCount}
          clearAdvancedFilters={clearAdvancedFilters}
          presetKeys={presetKeys}
          inductionSubs={inductionSubs}
          ddPartitions={DD_PARTITIONS}
        />
      ) : null}

      <div
        className={styles.tableScroll}
        ref={scrollRef}
        role="table"
        aria-rowcount={sorted.length + 1}
      >
        <CatalogTableHeader
          sortKey={sortKey}
          sortDir={sortDir}
          onSort={setSort}
          n_proteomics_datasets={n_proteomics_datasets}
        />

        <div
          className={styles.body}
          style={
            mounted && sorted.length > 0
              ? { height: totalSize, position: "relative" }
              : undefined
          }
          role="rowgroup"
        >
          {!mounted ? (
            <div className={styles.loadingRow} role="row" aria-hidden="true">
              Loading {sorted.length.toLocaleString()} rows…
            </div>
          ) : null}
          {mounted && sorted.length > 0
            ? virtualItems.map((item) => {
                const r = sorted[item.index];
                const isSelected = selectedSymbol === r.symbol;
                return (
                  <CatalogRowView
                    key={`${r.symbol}-${r.uniprot}`}
                    row={r}
                    measureRef={virtualizer.measureElement}
                    dataIndex={item.index}
                    virtualStart={item.start}
                    isSelected={isSelected}
                    onSelect={handleSelectSymbol}
                    n_proteomics_datasets={n_proteomics_datasets}
                  />
                );
              })
            : null}
          {mounted && sorted.length === 0 ? (
            <div className={styles.empty} role="row">
              No rows match these filters.
            </div>
          ) : null}
        </div>
      </div>

      <CatalogRationaleDrawer
        selectedSymbol={selectedSymbol}
        detail={
          selectedSymbol
            ? (triageDetails[selectedSymbol] as CatalogTriageDetailState | undefined)
            : undefined
        }
        fallback={selectedSymbol ? fallbackFromRows(sorted, selectedSymbol) : null}
        geneName={selectedSymbol ? geneNameFromRows(sorted, selectedSymbol) : null}
        hasDeepDive={
          selectedSymbol
            ? Boolean(sorted.find((r) => r.symbol === selectedSymbol)?.deep_dive)
            : false
        }
        onClose={() => setSelectedSymbol(null)}
        drawerRef={drawerRef}
      />
    </div>
  );
}
