"use client";

import type { Dispatch, SetStateAction } from "react";
import { prettyEnum } from "../../lib/enums";
import type {
  DdBoolKey,
  DdBoolSpec,
  DdEnumKey,
  DdEnumSpec,
} from "../../lib/deep-dive-fields";
import {
  PRESET_IMPLIED_FILTERS,
  type DeepDiveTier,
  type InductionSubKey,
  type PresetKey,
} from "../../lib/catalog-presets";
import { InfoTip } from "../InfoTip/InfoTip";
import { tooltips } from "../../lib/tooltips";
import {
  TIER_OPTIONS,
  resolveImpliedTriggerSet,
  type DdBoolFilter,
  type DdPartitions,
  type SurfaceBindFilter,
} from "./types";
import styles from "./CatalogTable.module.css";

export function DeepDiveFilterSection({
  deepDiveGroupOpen,
  setDeepDiveGroupOpen,
  ddLlmOpen,
  setDdLlmOpen,
  ddRisksOpen,
  setDdRisksOpen,
  ddDetOpen,
  setDdDetOpen,
  ddActiveCount,
  n_with_deep_dive,
  tierFilter,
  toggleTierFilter,
  surfaceBindFilter,
  toggleSurfaceBindFilter,
  ddEnumFilters,
  toggleDdEnumFilter,
  ddBoolFilters,
  cycleDdBoolFilter,
  presetKeys,
  inductionSubs,
  ddPartitions,
}: {
  deepDiveGroupOpen: boolean;
  setDeepDiveGroupOpen: Dispatch<SetStateAction<boolean>>;
  ddLlmOpen: boolean;
  setDdLlmOpen: Dispatch<SetStateAction<boolean>>;
  ddRisksOpen: boolean;
  setDdRisksOpen: Dispatch<SetStateAction<boolean>>;
  ddDetOpen: boolean;
  setDdDetOpen: Dispatch<SetStateAction<boolean>>;
  ddActiveCount: number;
  n_with_deep_dive: number;
  tierFilter: Set<DeepDiveTier>;
  toggleTierFilter: (key: DeepDiveTier) => void;
  surfaceBindFilter: SurfaceBindFilter;
  toggleSurfaceBindFilter: (key: NonNullable<SurfaceBindFilter>) => void;
  ddEnumFilters: Record<DdEnumKey, Set<string>>;
  toggleDdEnumFilter: (field: DdEnumKey, value: string) => void;
  ddBoolFilters: Record<DdBoolKey, DdBoolFilter>;
  cycleDdBoolFilter: (field: DdBoolKey, value: DdBoolFilter) => void;
  presetKeys: Set<PresetKey>;
  inductionSubs: Set<InductionSubKey>;
  ddPartitions: DdPartitions;
}) {
  function renderDdEnumRow(field: DdEnumSpec) {
    const sel = ddEnumFilters[field.key];
    let staticImplied: ReadonlySet<string> | null = null;
    if (presetKeys.size > 0) {
      const union = new Set<string>();
      for (const k of presetKeys) {
        const s = PRESET_IMPLIED_FILTERS[k][field.key];
        if (s) for (const v of s) union.add(v);
      }
      staticImplied = union.size > 0 ? union : null;
    }
    const implied =
      field.key === "induction_trigger" && presetKeys.has("induced") && inductionSubs.size > 0
        ? resolveImpliedTriggerSet(inductionSubs)
        : staticImplied;
    return (
      <div key={`dd-enum-${field.key}`} className={styles.filterRowDd}>
        <span className={styles.filterLabelWithTip}>
          {field.label}
          <InfoTip label={`About ${field.label}`} wide>
            {tooltips[field.tooltipKey] ?? field.label}
          </InfoTip>
        </span>
        <div className={styles.filterChips}>
          {field.values.map((v) => {
            const on = sel.has(v);
            const isImplied = implied?.has(v) ?? false;
            const label = field.valueLabels?.[v] ?? prettyEnum(v);
            const titleHint = on
              ? `Require ${field.label} = ${label}`
              : isImplied
                ? `${field.label} = ${label} — already implied by the active preset${presetKeys.size > 1 ? "s" : ""}; click to narrow further by user choice`
                : `Require ${field.label} = ${label}`;
            return (
              <button
                key={`dd-${field.key}-${v}`}
                type="button"
                className={`${styles.filterChip} ${on ? styles.filterChipOn : ""} ${
                  isImplied && !on ? styles.filterChipPresetImplied : ""
                }`}
                onClick={() => toggleDdEnumFilter(field.key, v)}
                aria-pressed={on}
                data-track={`Filter: ${field.label} = ${label}`}
                data-preset-implied={isImplied ? "true" : undefined}
                title={titleHint}
              >
                {label}
              </button>
            );
          })}
        </div>
      </div>
    );
  }

  function renderDdBoolRow(field: DdBoolSpec) {
    const mode = ddBoolFilters[field.key];
    const triStates: { k: DdBoolFilter; label: string }[] = [
      { k: "yes", label: "yes" },
      { k: "no", label: "no" },
    ];
    return (
      <div
        key={`dd-bool-${field.key}`}
        className={styles.filterRowDd}
        role="radiogroup"
        aria-label={field.label}
      >
        <span className={styles.filterLabelWithTip}>
          {field.label}
          <InfoTip label={`About ${field.label}`} wide>
            {tooltips[field.tooltipKey] ?? field.label}
          </InfoTip>
        </span>
        <div className={styles.filterChips}>
          {triStates.map(({ k, label }) => {
            const on = mode === k;
            const toneClass =
              on && k === "yes" ? styles.verdictYes : on && k === "no" ? styles.verdictNo : "";
            return (
              <button
                key={`dd-${field.key}-${k}`}
                type="button"
                role="radio"
                aria-checked={on}
                className={`${styles.filterVerdictChip} ${toneClass}`}
                onClick={() => cycleDdBoolFilter(field.key, k)}
                data-track={`Filter: ${field.label} = ${label}`}
              >
                {label}
              </button>
            );
          })}
        </div>
      </div>
    );
  }

  return (
    <div className={styles.filterGroup}>
      <div className={styles.groupHeaderRow}>
        <button
          type="button"
          className={styles.groupHeader}
          onClick={() => setDeepDiveGroupOpen((v) => !v)}
          data-track="Filter group: Deep Dive"
          aria-expanded={deepDiveGroupOpen}
          aria-controls="catalog-filter-group-deep-dive"
        >
          <span className={styles.groupHeaderChevron} aria-hidden="true">
            {deepDiveGroupOpen ? "▾" : "▸"}
          </span>
          Deep Dive
          {!deepDiveGroupOpen && ddActiveCount > 0 ? (
            <span className={styles.chipCount}>{ddActiveCount}</span>
          ) : null}
        </button>
        <InfoTip label="About the Deep Dive filter group" wide>
          {tooltips.catalog_deep_dive_group}
        </InfoTip>
      </div>
      {deepDiveGroupOpen ? (
        <div id="catalog-filter-group-deep-dive" className={styles.groupBody}>
          {n_with_deep_dive === 0 ? (
            <p className={styles.ddEmptyHint}>
              No rows carry deep-dive filters yet. The catalog payload exposes them once the Worker
              rev that serves the `deep_dive_filters` projection is live.
            </p>
          ) : null}

          <div className={styles.filterRow}>
            <span className={styles.filterLabel}>Tier</span>
            <div className={styles.filterChips}>
              {TIER_OPTIONS.map((t) => {
                const on = tierFilter.has(t.key);
                return (
                  <button
                    key={`tier-filter-${t.key}`}
                    type="button"
                    className={`${styles.filterChip} ${on ? styles.filterChipOn : ""}`}
                    onClick={() => toggleTierFilter(t.key)}
                    aria-pressed={on}
                    data-track={`Filter: Deep-dive tier = ${t.label}`}
                    title={`Deep-dive tier = ${t.label}`}
                  >
                    {t.label}
                  </button>
                );
              })}
            </div>
            <span className={styles.filterHint}>
              The five-tier deep-dive scale (paper Figure 5); checked tiers combine with OR
            </span>
          </div>

          <div className={styles.subheadButtonRow}>
            <button
              type="button"
              className={styles.subheadButton}
              onClick={() => setDdLlmOpen((v) => !v)}
              data-track="Filter group: Deep Dive / Surface call"
              aria-expanded={ddLlmOpen}
            >
              <span className={styles.groupHeaderChevron} aria-hidden="true">
                {ddLlmOpen ? "▾" : "▸"}
              </span>
              Surface call
            </button>
            <InfoTip wide label="About surface-call deep-dive filters">
              {tooltips.catalog_deep_dive_llm_subhead}
            </InfoTip>
          </div>
          {ddLlmOpen ? (
            <div className={styles.subgroupBody}>
              {ddPartitions.surfaceCallEnum.map(renderDdEnumRow)}
              {ddPartitions.surfaceCallBool.map(renderDdBoolRow)}
            </div>
          ) : null}

          <div className={styles.subheadButtonRow}>
            <button
              type="button"
              className={styles.subheadButton}
              onClick={() => setDdRisksOpen((v) => !v)}
              data-track="Filter group: Deep Dive / Risks"
              aria-expanded={ddRisksOpen}
            >
              <span className={styles.groupHeaderChevron} aria-hidden="true">
                {ddRisksOpen ? "▾" : "▸"}
              </span>
              Risks
            </button>
            <InfoTip wide label="About risk filters">
              {tooltips.catalog_deep_dive_risks_subhead}
            </InfoTip>
          </div>
          {ddRisksOpen ? (
            <div className={styles.subgroupBody}>
              {ddPartitions.riskEnum.map(renderDdEnumRow)}
              {ddPartitions.riskBool.map(renderDdBoolRow)}
            </div>
          ) : null}

          <div className={styles.subheadButtonRow}>
            <button
              type="button"
              className={styles.subheadButton}
              onClick={() => setDdDetOpen((v) => !v)}
              data-track="Filter group: Deep Dive / Deterministic"
              aria-expanded={ddDetOpen}
            >
              <span className={styles.groupHeaderChevron} aria-hidden="true">
                {ddDetOpen ? "▾" : "▸"}
              </span>
              Deterministic
            </button>
            <InfoTip wide label="About deterministic-tool deep-dive filters">
              {tooltips.catalog_deep_dive_deterministic_subhead}
            </InfoTip>
          </div>
          {ddDetOpen ? (
            <div className={styles.subgroupBody}>
              <div
                className={styles.filterRow}
                role="radiogroup"
                aria-label="SURFACE-Bind site count"
              >
                <span className={styles.filterLabel}>SURFACE-Bind</span>
                <div className={styles.filterChips}>
                  {(
                    [
                      { k: "any", label: "any (scored)" },
                      { k: "ge1", label: "≥1 site" },
                      { k: "ge3", label: "≥3 sites" },
                      { k: "not_in", label: "not in" },
                    ] as const
                  ).map(({ k, label }) => {
                    const on = surfaceBindFilter === k;
                    return (
                      <button
                        key={`sb-filter-${k}`}
                        type="button"
                        role="radio"
                        aria-checked={on}
                        className={`${styles.filterVerdictChip} ${on ? styles.verdictYes : ""}`}
                        onClick={() => toggleSurfaceBindFilter(k)}
                        data-track={`Filter: SURFACE-Bind = ${label}`}
                      >
                        {label}
                      </button>
                    );
                  })}
                </div>
                <span className={styles.filterHint}>
                  {`"any" includes proteins scored with 0 patches; "not in" = filtered at structural QC. Click an active chip to clear.`}
                </span>
              </div>
              {ddPartitions.deterministicEnum.map(renderDdEnumRow)}
              {ddPartitions.deterministicBool.map(renderDdBoolRow)}
            </div>
          ) : null}
        </div>
      ) : null}
    </div>
  );
}
