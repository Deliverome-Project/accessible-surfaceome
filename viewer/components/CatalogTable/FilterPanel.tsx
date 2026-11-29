"use client";

import type { Dispatch, SetStateAction } from "react";
import type { DdBoolKey, DdEnumKey } from "../../lib/deep-dive-fields";
import type {
  DeepDiveTier,
  InductionSubKey,
  PresetKey,
} from "../../lib/catalog-presets";
import type { ProteomicsMode } from "../../lib/catalog-url-state";
import { InfoTip } from "../InfoTip/InfoTip";
import { tooltips } from "../../lib/tooltips";
import { DeepDiveFilterSection } from "./DeepDiveFilterSection";
import {
  DB_KEYS,
  N_SOURCES_OPTIONS,
  REASON_GROUPS,
  REASON_OTHER,
  VERDICT_OPTIONS,
  prettyReason,
  type DbKey,
  type DdBoolFilter,
  type DdPartitions,
  type SurfaceBindFilter,
  type VerdictKey,
} from "./types";
import styles from "./CatalogTable.module.css";

function reasonGroupLabelToneClass(v: VerdictKey): string {
  if (v === "yes") return styles.filterReasonGroupLabelYes;
  if (v === "contextual") return styles.filterReasonGroupLabelContextual;
  if (v === "no") return styles.filterReasonGroupLabelNo;
  return styles.filterReasonGroupLabelAny;
}

export function FilterPanel({
  databasesGroupOpen,
  setDatabasesGroupOpen,
  triageGroupOpen,
  setTriageGroupOpen,
  deepDiveGroupOpen,
  setDeepDiveGroupOpen,
  ddLlmOpen,
  setDdLlmOpen,
  ddRisksOpen,
  setDdRisksOpen,
  ddDetOpen,
  setDdDetOpen,
  dbFilter,
  toggleDbFilter,
  nSourcesFilter,
  toggleNSourcesFilter,
  proteomicsFilter,
  setProteomicsFilter,
  n_proteomics_datasets,
  verdictFilter,
  toggleVerdictFilter,
  reasonFilter,
  toggleReasonFilter,
  visibleReasonGroups,
  deepDiveFilter,
  toggleDeepDiveFilter,
  n_with_deep_dive,
  n_rows,
  tierFilter,
  toggleTierFilter,
  surfaceBindFilter,
  toggleSurfaceBindFilter,
  ddEnumFilters,
  toggleDdEnumFilter,
  ddBoolFilters,
  cycleDdBoolFilter,
  ddActiveCount,
  activeFilterCount,
  clearAdvancedFilters,
  presetKeys,
  inductionSubs,
  ddPartitions,
}: {
  databasesGroupOpen: boolean;
  setDatabasesGroupOpen: Dispatch<SetStateAction<boolean>>;
  triageGroupOpen: boolean;
  setTriageGroupOpen: Dispatch<SetStateAction<boolean>>;
  deepDiveGroupOpen: boolean;
  setDeepDiveGroupOpen: Dispatch<SetStateAction<boolean>>;
  ddLlmOpen: boolean;
  setDdLlmOpen: Dispatch<SetStateAction<boolean>>;
  ddRisksOpen: boolean;
  setDdRisksOpen: Dispatch<SetStateAction<boolean>>;
  ddDetOpen: boolean;
  setDdDetOpen: Dispatch<SetStateAction<boolean>>;
  dbFilter: Set<DbKey>;
  toggleDbFilter: (key: DbKey) => void;
  nSourcesFilter: Set<number>;
  toggleNSourcesFilter: (n: number) => void;
  proteomicsFilter: ProteomicsMode | null;
  setProteomicsFilter: Dispatch<SetStateAction<ProteomicsMode | null>>;
  n_proteomics_datasets?: number;
  verdictFilter: Set<VerdictKey>;
  toggleVerdictFilter: (key: VerdictKey) => void;
  reasonFilter: Set<string>;
  toggleReasonFilter: (key: string) => void;
  visibleReasonGroups: {
    groups: typeof REASON_GROUPS;
    showOther: boolean;
    hint: string | null;
  };
  deepDiveFilter: "yes" | "no" | null;
  toggleDeepDiveFilter: (key: "yes" | "no") => void;
  n_with_deep_dive: number;
  n_rows: number;
  tierFilter: Set<DeepDiveTier>;
  toggleTierFilter: (key: DeepDiveTier) => void;
  surfaceBindFilter: SurfaceBindFilter;
  toggleSurfaceBindFilter: (key: NonNullable<SurfaceBindFilter>) => void;
  ddEnumFilters: Record<DdEnumKey, Set<string>>;
  toggleDdEnumFilter: (field: DdEnumKey, value: string) => void;
  ddBoolFilters: Record<DdBoolKey, DdBoolFilter>;
  cycleDdBoolFilter: (field: DdBoolKey, value: DdBoolFilter) => void;
  ddActiveCount: number;
  activeFilterCount: number;
  clearAdvancedFilters: () => void;
  presetKeys: Set<PresetKey>;
  inductionSubs: Set<InductionSubKey>;
  ddPartitions: DdPartitions;
}) {
  return (
    <div
      id="catalog-filter-panel"
      className={styles.filterPanel}
      role="region"
      aria-label="Advanced catalog filters"
    >
      <div className={styles.filterGroup}>
        <div className={styles.groupHeaderRow}>
          <button
            type="button"
            className={styles.groupHeader}
            onClick={() => setDatabasesGroupOpen((v) => !v)}
            data-track="Filter group: Databases"
            aria-expanded={databasesGroupOpen}
            aria-controls="catalog-filter-group-databases"
          >
            <span className={styles.groupHeaderChevron} aria-hidden="true">
              {databasesGroupOpen ? "▾" : "▸"}
            </span>
            Databases
            {!databasesGroupOpen && dbFilter.size + nSourcesFilter.size > 0 ? (
              <span className={styles.chipCount}>
                {dbFilter.size + nSourcesFilter.size}
              </span>
            ) : null}
          </button>
          <InfoTip label="About the Databases filter group" wide>
            {tooltips.catalog_databases_group}
          </InfoTip>
        </div>
        {databasesGroupOpen ? (
          <div id="catalog-filter-group-databases" className={styles.groupBody}>
            <div className={styles.filterRow}>
              <span className={styles.filterLabel}>DBs</span>
              <div className={styles.filterChips}>
                {DB_KEYS.map((d) => {
                  const on = dbFilter.has(d.key);
                  return (
                    <button
                      key={`db-filter-${d.key}`}
                      type="button"
                      className={`${styles.filterChip} ${on ? styles.filterChipOn : ""}`}
                      onClick={() => toggleDbFilter(d.key)}
                      aria-pressed={on}
                      data-track={`Filter: Database lists it = ${d.long}`}
                      title={`Require ${d.long} = yes`}
                    >
                      {d.long}
                    </button>
                  );
                })}
              </div>
              <span className={styles.filterHint}>
                Requires all checked DBs to vote yes
              </span>
            </div>
            <div className={styles.filterRow}>
              <span className={styles.filterLabel}>Listed by</span>
              <div className={styles.filterChips}>
                {N_SOURCES_OPTIONS.map((n) => {
                  const on = nSourcesFilter.has(n);
                  return (
                    <button
                      key={`nsrc-filter-${n}`}
                      type="button"
                      className={`${styles.filterChip} ${on ? styles.filterChipOn : ""}`}
                      onClick={() => toggleNSourcesFilter(n)}
                      aria-pressed={on}
                      data-track={`Filter: Databases listing it = ${n}`}
                      title={`Listed as surface by exactly ${n} of the 5 databases`}
                    >
                      {n === 0 ? "none" : n === 5 ? "all 5" : `${n} of 5`}
                    </button>
                  );
                })}
              </div>
              <span className={styles.filterHint}>
                Exactly this many of the 5 DBs; checked counts combine with OR
              </span>
            </div>
            <div
              className={styles.filterRow}
              role="radiogroup"
              aria-label="Surface proteomics"
            >
              <span className={styles.filterLabel}>Surface proteomics</span>
              <div className={styles.filterChips}>
                {(
                  [
                    { k: "ge1", label: "≥1 dataset" },
                    { k: "ge3", label: "≥3 datasets" },
                    { k: "ge10", label: "≥10 datasets" },
                    { k: "none", label: "none" },
                  ] as const
                ).map(({ k, label }) => {
                  const on = proteomicsFilter === k;
                  return (
                    <button
                      key={`sp-filter-${k}`}
                      type="button"
                      role="radio"
                      aria-checked={on}
                      className={`${styles.filterChip} ${on ? styles.filterChipOn : ""}`}
                      onClick={() => setProteomicsFilter(on ? null : k)}
                      data-track={`Filter: Surface proteomics = ${label}`}
                    >
                      {label}
                    </button>
                  );
                })}
              </div>
              <span className={styles.filterHint}>
                Detected on intact cells by this many of the counted datasets
                {n_proteomics_datasets ? ` (of ${n_proteomics_datasets})` : ""}.{" "}
                <a href="/surface-proteomics/">About the data</a>. Click an active chip to clear.
              </span>
            </div>
          </div>
        ) : null}
      </div>

      <div className={styles.filterGroup}>
        <div className={styles.groupHeaderRow}>
          <button
            type="button"
            className={styles.groupHeader}
            onClick={() => setTriageGroupOpen((v) => !v)}
            data-track="Filter group: Triage"
            aria-expanded={triageGroupOpen}
            aria-controls="catalog-filter-group-triage"
          >
            <span className={styles.groupHeaderChevron} aria-hidden="true">
              {triageGroupOpen ? "▾" : "▸"}
            </span>
            Triage
            {!triageGroupOpen &&
            verdictFilter.size + reasonFilter.size + (deepDiveFilter !== null ? 1 : 0) > 0 ? (
              <span className={styles.chipCount}>
                {verdictFilter.size + reasonFilter.size + (deepDiveFilter !== null ? 1 : 0)}
              </span>
            ) : null}
          </button>
          <InfoTip label="About the Triage filter group" wide>
            {tooltips.catalog_triage_group}
          </InfoTip>
        </div>
        {triageGroupOpen ? (
          <div id="catalog-filter-group-triage" className={styles.groupBody}>
            <div className={styles.filterRow}>
              <span className={styles.filterLabel}>Triage</span>
              <div className={styles.filterChips}>
                {VERDICT_OPTIONS.map((v) => {
                  const on = verdictFilter.has(v.key);
                  const toneClass =
                    v.key === "yes"
                      ? styles.verdictYes
                      : v.key === "contextual"
                        ? styles.verdictContextual
                        : v.key === "no"
                          ? styles.verdictNo
                          : styles.verdictUnknown;
                  return (
                    <button
                      key={`verdict-filter-${v.key}`}
                      type="button"
                      className={`${styles.filterVerdictChip} ${on ? toneClass : ""}`}
                      onClick={() => toggleVerdictFilter(v.key)}
                      aria-pressed={on}
                      data-track={`Filter: Triage verdict = ${v.label}`}
                    >
                      {v.label}
                    </button>
                  );
                })}
              </div>
              <span className={styles.filterHint}>Any of the checked verdicts</span>
            </div>

            <div className={styles.filterReason}>
              <span className={styles.filterLabel}>Triage reason</span>
              <div className={styles.filterReasonGroups}>
                {visibleReasonGroups.hint ? (
                  <span className={styles.filterHint}>{visibleReasonGroups.hint}</span>
                ) : null}
                {visibleReasonGroups.groups.map((g) => (
                  <div className={styles.filterReasonGroup} key={`rg-${g.verdict}`}>
                    <span
                      className={`${styles.filterReasonGroupLabel} ${reasonGroupLabelToneClass(g.verdict)}`}
                    >
                      {g.label}
                    </span>
                    <div className={styles.filterChips}>
                      {g.reasons.map((r) => {
                        const on = reasonFilter.has(r);
                        return (
                          <button
                            key={`rf-${r}`}
                            type="button"
                            className={`${styles.filterChip} ${on ? styles.filterChipOn : ""}`}
                            onClick={() => toggleReasonFilter(r)}
                            aria-pressed={on}
                            data-track={`Filter: Triage reason = ${prettyReason(r)}`}
                          >
                            {prettyReason(r)}
                          </button>
                        );
                      })}
                    </div>
                  </div>
                ))}
                {visibleReasonGroups.showOther ? (
                  <div className={styles.filterReasonGroup}>
                    <span
                      className={`${styles.filterReasonGroupLabel} ${styles.filterReasonGroupLabelAny}`}
                    >
                      any
                    </span>
                    <div className={styles.filterChips}>
                      {(() => {
                        const on = reasonFilter.has(REASON_OTHER);
                        return (
                          <button
                            type="button"
                            className={`${styles.filterChip} ${on ? styles.filterChipOn : ""}`}
                            onClick={() => toggleReasonFilter(REASON_OTHER)}
                            aria-pressed={on}
                            data-track="Filter: Triage reason = other"
                            title="Catch-all bucket the agent uses when nothing else fits"
                          >
                            other
                          </button>
                        );
                      })()}
                    </div>
                  </div>
                ) : null}
              </div>
            </div>

            <div
              className={styles.filterRow}
              role="radiogroup"
              aria-label="Deep dive presence"
            >
              <span className={styles.filterLabel}>Deep dive</span>
              <div className={styles.filterChips}>
                {(["yes", "no"] as const).map((k) => {
                  const on = deepDiveFilter === k;
                  const toneClass = k === "yes" ? styles.verdictYes : styles.verdictUnknown;
                  return (
                    <button
                      key={`dd-filter-${k}`}
                      type="button"
                      role="radio"
                      aria-checked={on}
                      className={`${styles.filterVerdictChip} ${on ? toneClass : ""}`}
                      onClick={() => toggleDeepDiveFilter(k)}
                      data-track={`Filter: Has deep dive = ${k}`}
                    >
                      {k}
                    </button>
                  );
                })}
              </div>
              <span className={styles.filterHint}>
                {`Has a deep-dive page — currently ${n_with_deep_dive} of ${n_rows.toLocaleString()} genes. Click an active chip to clear.`}
              </span>
            </div>
          </div>
        ) : null}
      </div>

      <DeepDiveFilterSection
        deepDiveGroupOpen={deepDiveGroupOpen}
        setDeepDiveGroupOpen={setDeepDiveGroupOpen}
        ddLlmOpen={ddLlmOpen}
        setDdLlmOpen={setDdLlmOpen}
        ddRisksOpen={ddRisksOpen}
        setDdRisksOpen={setDdRisksOpen}
        ddDetOpen={ddDetOpen}
        setDdDetOpen={setDdDetOpen}
        ddActiveCount={ddActiveCount}
        n_with_deep_dive={n_with_deep_dive}
        tierFilter={tierFilter}
        toggleTierFilter={toggleTierFilter}
        surfaceBindFilter={surfaceBindFilter}
        toggleSurfaceBindFilter={toggleSurfaceBindFilter}
        ddEnumFilters={ddEnumFilters}
        toggleDdEnumFilter={toggleDdEnumFilter}
        ddBoolFilters={ddBoolFilters}
        cycleDdBoolFilter={cycleDdBoolFilter}
        presetKeys={presetKeys}
        inductionSubs={inductionSubs}
        ddPartitions={ddPartitions}
      />

      {activeFilterCount > 0 ? (
        <div className={styles.filterFoot}>
          <button
            type="button"
            className={styles.filterClearBtn}
            onClick={clearAdvancedFilters}
          >
            Clear filters ({activeFilterCount})
          </button>
        </div>
      ) : null}
    </div>
  );
}
