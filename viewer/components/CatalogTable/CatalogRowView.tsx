"use client";

import type { CSSProperties, ReactNode } from "react";
import type { CatalogRow } from "../../lib/surfaceome";
import { prettyEnum } from "../../lib/enums";
import { isQueuedDeepDive } from "../../lib/queued-deep-dives";
import { effectiveEvidenceGrade } from "../../lib/catalog-presets";
import { formatStudyPct, PREF_LABEL, STUDIES_PATH } from "../../lib/surface-proteomics";
import { InfoTip } from "../InfoTip/InfoTip";
import { tooltips } from "../../lib/tooltips";
import {
  CATALOG_MODELS,
  DB_KEYS,
  accessibilityTone,
  confidenceTone,
  ddShort,
  gradeTone,
  stateDependenceTone,
  type SortDir,
  type SortKey,
  type VitalTone,
} from "./types";
import styles from "./CatalogTable.module.css";

function verdictTone(v: string | null | undefined): string {
  if (v === "yes") return styles.verdictYes;
  if (v === "no") return styles.verdictNo;
  if (v === "contextual") return styles.verdictContextual;
  return styles.verdictUnknown;
}

const DD_TONE_CLASS: Record<VitalTone, string> = {
  success: styles.ddToneSuccess,
  amber: styles.ddToneAmber,
  danger: styles.ddToneDanger,
  neutral: styles.ddToneNeutral,
};

function spChipClass(pref: CatalogRow["sp_pref"]): string {
  if (pref === "enriched") return styles.spEnriched;
  if (pref === "unclear") return styles.spUnclear;
  if (pref === "carryover") return styles.spCarryover;
  return styles.spNeutral;
}

function spChipTitle(row: CatalogRow, total?: number): string {
  const n = row.sp_counted ?? 0;
  const base = total
    ? `Detected in ${formatStudyPct(n, total)} of counted surface-proteomics publications (${n} of ${total})`
    : `Detected in ${n} counted surface-proteomics publication${n === 1 ? "" : "s"}`;
  if (!row.sp_pref) return `${base} · no quantitative background comparison yet — click to see studies`;
  const mean = row.sp_pref_mean;
  const delta = mean != null ? ` (${mean > 0 ? `+${mean}` : mean} percentile pts vs background)` : "";
  return `${base} · ${PREF_LABEL[row.sp_pref]}${delta} — click to see studies`;
}

function SortableHeader({
  label,
  k,
  sortKey,
  sortDir,
  onClick,
  align,
  mono,
  title,
  extraClass,
  info,
}: {
  label: string;
  k: SortKey;
  sortKey: SortKey;
  sortDir: SortDir;
  onClick: (k: SortKey) => void;
  align: "left" | "center";
  mono?: boolean;
  title?: string;
  extraClass?: string;
  info?: ReactNode;
}) {
  const active = sortKey === k;
  return (
    <div
      role="columnheader"
      className={`${styles.headerCell} ${align === "center" ? styles.headerCenter : ""} ${mono ? styles.headerMono : ""} ${extraClass ?? ""}`}
      aria-sort={active ? (sortDir === "asc" ? "ascending" : "descending") : "none"}
    >
      <button
        type="button"
        className={`${styles.thBtn} ${active ? styles.thBtnActive : ""}`}
        onClick={() => onClick(k)}
        title={title}
      >
        {label}
        <span className={styles.sortIndicator} aria-hidden="true">
          {active ? (sortDir === "asc" ? "▲" : "▼") : ""}
        </span>
      </button>
      {info ? (
        <InfoTip align="end" label={`About the ${label} column`}>
          {info}
        </InfoTip>
      ) : null}
    </div>
  );
}

export function CatalogTableHeader({
  sortKey,
  sortDir,
  onSort,
  n_proteomics_datasets,
}: {
  sortKey: SortKey;
  sortDir: SortDir;
  onSort: (k: SortKey) => void;
  n_proteomics_datasets?: number;
}) {
  return (
    <div className={`${styles.headerRow} ${styles.row}`} role="row">
      <SortableHeader
        label="Symbol"
        k="symbol"
        sortKey={sortKey}
        sortDir={sortDir}
        onClick={onSort}
        align="left"
      />
      <SortableHeader
        label="DB votes"
        k="n_sources"
        sortKey={sortKey}
        sortDir={sortDir}
        onClick={onSort}
        align="center"
        title="Count of DB sources voting surface (0-5)"
        info={tooltips.db_votes}
      />
      {DB_KEYS.map((d) => (
        <SortableHeader
          key={d.key}
          label={d.long}
          k={`db_${d.key}` as SortKey}
          sortKey={sortKey}
          sortDir={sortDir}
          onClick={onSort}
          align="center"
          title={`${d.long} surface call (sort by yes / no)`}
          extraClass={styles.headerDbCell}
        />
      ))}
      <SortableHeader
        label="Proteomics"
        k="proteomics"
        sortKey={sortKey}
        sortDir={sortDir}
        onClick={onSort}
        align="center"
        title="Share of counted surface-proteomics publications that detected it (sort)"
        info={
          <>
            Percentage of the {n_proteomics_datasets ?? "counted"} published intact-cell
            surface-proteomics publications that pass our review detecting this protein (each
            paper counts once even when it contributes several arms; hover a chip for exact
            counts). Experimental surface evidence, independent of the five databases. Click a
            chip to see the studies.{" "}
            <br />
            <br />
            Chip color shows surface-vs-background rank preference (not study count):{" "}
            <span className={`${styles.spLegendDot} ${styles.spEnriched}`}>green</span>{" "}
            surface-enriched (≥+10),{" "}
            <span className={`${styles.spLegendDot} ${styles.spUnclear}`}>amber</span> no clear
            difference,{" "}
            <span className={`${styles.spLegendDot} ${styles.spCarryover}`}>red</span> intracellular
            carryover pattern (≤−10),{" "}
            <span className={`${styles.spLegendDot} ${styles.spNeutral}`}>grey</span> too few
            quantitative datasets to compare.{" "}
            <a href={STUDIES_PATH} className={styles.tooltipLink}>
              Explore all surface-proteomics datasets →
            </a>
          </>
        }
      />
      {CATALOG_MODELS.map((m) => (
        <SortableHeader
          key={`mhdr-${m.id}`}
          label={m.long}
          k="triage"
          sortKey={sortKey}
          sortDir={sortDir}
          onClick={onSort}
          align="center"
          title={`Sort by ${m.long} verdict`}
        />
      ))}
      <div className={styles.headerCell} role="columnheader">
        Triage reason
        <InfoTip align="end" label="About the Triage reason column">
          The first-pass triage agent&rsquo;s mechanism code, paired with the Triage verdict to its
          left. The pairing is schema-enforced: a <code>yes</code> verdict can only carry a
          yes-bucket reason. This is also the reason the filter chips above filter on.
        </InfoTip>
      </div>
      <div className={styles.headerCell} role="columnheader">
        Deep-dive reason
        <InfoTip align="end" label="About the Deep-dive reason column">
          The deep-dive agent&rsquo;s mechanism code (<code>surface_call_reason</code>), re-derived
          from the full evidence ledger rather than abstracts. It is bound to the deep-dive verdict
          and state-dependence, <em>not</em> to the triage verdict, so it legitimately disagrees
          with triage for roughly a third of deep-dived genes — that disagreement is the deep dive
          doing its job, not a data error. Blank where no deep dive has run.
        </InfoTip>
      </div>
      <SortableHeader
        label="Deep dive"
        k="dd_access"
        sortKey={sortKey}
        sortDir={sortDir}
        onClick={onSort}
        align="center"
        title="Deep-dive agent surface verdict (sort)"
        extraClass={styles.ddHeaderCell}
        info="The deep-dive agent's surface verdict — does this protein reach the cell surface in at least one cell state (high, moderate, low, or no)? The levels are evidence strength for the surfaces-at-all call, not a steady-state magnitude. Present only for genes with a deep dive; click to open it."
      />
      <SortableHeader
        label="Conf"
        k="dd_conf"
        sortKey={sortKey}
        sortDir={sortDir}
        onClick={onSort}
        align="center"
        title="Deep-dive agent confidence in the call (sort)"
        extraClass={styles.ddHeaderCell}
        info="How confident the deep-dive agent is in its surface verdict — high, moderate, or low."
      />
      <SortableHeader
        label="Evidence"
        k="dd_evidence"
        sortKey={sortKey}
        sortDir={sortDir}
        onClick={onSort}
        align="center"
        title="Deep-dive experimental surface-evidence grade (sort)"
        extraClass={styles.ddHeaderCell}
        info="Strength of the experimental surface evidence behind the call — from direct multi-method down to weak or conflicting."
      />
      <SortableHeader
        label="State dep."
        k="dd_state"
        sortKey={sortKey}
        sortDir={sortDir}
        onClick={onSort}
        align="center"
        title="Deep-dive state-dependence of the surface call (sort)"
        extraClass={styles.ddHeaderCell}
        info="How much the surface verdict depends on cell state or context (e.g. activation, stress) — low, moderate, or high."
      />
    </div>
  );
}

export function CatalogRowView({
  row,
  measureRef,
  dataIndex,
  virtualStart,
  isSelected,
  onSelect,
  n_proteomics_datasets,
}: {
  row: CatalogRow;
  measureRef?: (el: HTMLDivElement | null) => void;
  dataIndex?: number;
  virtualStart?: number;
  isSelected: boolean;
  onSelect: (symbol: string) => void;
  n_proteomics_datasets?: number;
}) {
  const symbolStack = (
    <span className={styles.symbolStack}>
      <span className={styles.symbolText}>{row.symbol}</span>
      {row.name ? (
        <span className={styles.symbolName} title={row.name}>
          {row.name}
        </span>
      ) : null}
    </span>
  );
  const symbolButton = row.deep_dive ? (
    <a
      href={`/${row.symbol}/`}
      className={styles.symbolButton}
      aria-label={`Open the deep-dive page for ${row.symbol}`}
      data-track="Open gene page"
    >
      {symbolStack}
    </a>
  ) : (
    <button
      type="button"
      className={styles.symbolButton}
      onClick={() => onSelect(row.symbol)}
      aria-pressed={isSelected}
      aria-label={`Open triage reasoning for ${row.symbol}`}
    >
      {symbolStack}
    </button>
  );
  const style: CSSProperties | undefined =
    virtualStart != null
      ? {
          position: "absolute",
          top: 0,
          left: 0,
          right: 0,
          transform: `translateY(${virtualStart}px)`,
        }
      : undefined;
  const queued = isQueuedDeepDive(row.symbol, Boolean(row.deep_dive));
  const ddf = row.deep_dive_filters;
  const vital = (
    val: string | null | undefined,
    tone: VitalTone,
    label: string,
    title: string,
  ) => (
    <div className={`${styles.cell} ${styles.ddCell}`} role="cell">
      {val ? (
        <a
          href={`/${row.symbol}/`}
          className={`${styles.ddVital} ${DD_TONE_CLASS[tone]} ${styles.ddVitalLink}`}
          title={`${title} — open the ${row.symbol} deep-dive`}
          aria-label={`${title} — open the ${row.symbol} deep-dive page`}
        >
          {label}
        </a>
      ) : (
        <span className={styles.dim}>—</span>
      )}
    </div>
  );
  const effectiveGrade = ddf ? effectiveEvidenceGrade(ddf) : undefined;

  return (
    <div
      ref={measureRef}
      data-index={dataIndex}
      role="row"
      className={`${styles.row} ${isSelected ? styles.rowSelected : ""} ${
        queued ? styles.rowQueuedDeepDive : ""
      }`}
      data-deep-dive={row.deep_dive || undefined}
      data-queued-deep-dive={queued || undefined}
      style={style}
    >
      <div className={`${styles.cell} ${styles.symbolCell}`} role="cell">
        {symbolButton}
        {queued ? (
          <span
            className={styles.queuedDeepDivePill}
            title="Queued for deep-dive run — agent hasn't been executed yet. See viewer/lib/queued-deep-dives.ts."
          >
            queued
          </span>
        ) : null}
      </div>
      <div className={`${styles.cell} ${styles.nCell}`} role="cell">
        <span className={styles.nBubble} data-n={row.n_sources}>
          {row.n_sources}
        </span>
      </div>
      {DB_KEYS.map((d) => {
        const yes = Boolean(row.db[d.key]);
        return (
          <div
            key={d.key}
            className={`${styles.cell} ${styles.dbCell} ${yes ? styles.dbCellYes : ""}`}
            role="cell"
            aria-label={`${d.long}: ${yes ? "yes" : "no"}`}
          >
            <span className={styles.dbDot} aria-hidden="true" />
          </div>
        );
      })}
      <div className={`${styles.cell} ${styles.proteomicsCell}`} role="cell">
        {row.sp_counted ? (
          <a
            href={row.deep_dive ? `/${row.symbol}/#section-expression` : STUDIES_PATH}
            className={`${styles.proteomicsChip} ${spChipClass(row.sp_pref)}`}
            title={spChipTitle(row, n_proteomics_datasets)}
            aria-label={spChipTitle(row, n_proteomics_datasets)}
            onClick={(e) => e.stopPropagation()}
          >
            {n_proteomics_datasets ? formatStudyPct(row.sp_counted, n_proteomics_datasets) : row.sp_counted}
          </a>
        ) : (
          <span className={styles.dim} aria-label="Not detected by any counted surface-proteomics publication">
            {n_proteomics_datasets ? "0%" : 0}
          </span>
        )}
      </div>
      {CATALOG_MODELS.map((m) => {
        const cell = row.triage_by_model[m.idx];
        return (
          <div
            key={`triage-${m.id}`}
            className={`${styles.cell} ${styles.triageCell} ${styles.modelCell}`}
            role="cell"
          >
            {cell ? (
              <button
                type="button"
                className={`${styles.verdictBtn} ${styles.verdictLabel} ${styles.verdictMini} ${verdictTone(cell.verdict)}`}
                onClick={() => onSelect(row.symbol)}
                aria-pressed={isSelected}
                title={
                  cell.reason
                    ? `${m.long}: ${cell.verdict} (${prettyEnum(cell.reason)}) — click for reasoning`
                    : `${m.long}: ${cell.verdict} — click for reasoning`
                }
              >
                {cell.verdict}
              </button>
            ) : (
              <span className={styles.dim} title={`${m.long}: no run on file`}>—</span>
            )}
          </div>
        );
      })}
      {(
        [
          ["triage", row.triage_by_model[1]?.reason],
          ["deep dive", row.deep_dive_filters?.surface_call_reason],
        ] as const
      ).map(([src, reason]) => (
        <div key={src} className={`${styles.cell} ${styles.reasonCell}`} role="cell">
          {reason ? (
            <span className={styles.reasonText} title={`${prettyEnum(reason)} (${src})`}>
              {prettyEnum(reason)}
            </span>
          ) : (
            <span
              className={styles.dim}
              title={src === "triage" ? "No triage run on file" : "No deep dive on file"}
            >
              —
            </span>
          )}
        </div>
      ))}
      {vital(
        ddf?.surface_accessibility,
        accessibilityTone(ddf?.surface_accessibility),
        ddf?.surface_accessibility ?? "—",
        `Deep-dive surface verdict: ${ddf?.surface_accessibility ?? "n/a"}`,
      )}
      {vital(
        ddf?.confidence,
        confidenceTone(ddf?.confidence),
        ddf?.confidence ?? "—",
        `Deep-dive confidence: ${ddf?.confidence ?? "n/a"}`,
      )}
      {vital(
        effectiveGrade,
        gradeTone(effectiveGrade),
        ddShort(effectiveGrade),
        `Deep-dive evidence grade: ${(effectiveGrade ?? "n/a").replace(/_/g, " ")}`,
      )}
      {vital(
        ddf?.state_dependence,
        stateDependenceTone(ddf?.state_dependence),
        ddf?.state_dependence ?? "—",
        `Deep-dive state dependence: ${ddf?.state_dependence ?? "n/a"}`,
      )}
    </div>
  );
}
