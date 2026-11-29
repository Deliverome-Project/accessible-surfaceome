"use client";

import {
  PRODUCTION_MODEL_ID,
  type LabelDef,
  type ModelLabelDef,
} from "./benchmarkLabels";
import { DB_KEYS, type SortDir, type SortKey } from "./benchmarkHelpers";
import styles from "./BenchmarkTable.module.css";

/** Click-to-sort column header. Renders an inline `thBtn` (label + arrow
 *  slot) inside a header cell — same shape as CatalogTable so the two
 *  tables share a sort grammar. The arrow slot is always reserved (a
 *  thin space when inactive) to avoid layout shift on toggle. */
export function SortHeader({
  label,
  labelNode,
  sortKey,
  activeKey,
  dir,
  onClick,
  extraClass,
  title,
}: {
  label: string;
  /** Optional rich label (e.g. a two-line model name); `label` stays the
   *  plain-text name used for the default tooltip. */
  labelNode?: React.ReactNode;
  sortKey: SortKey;
  activeKey: SortKey;
  dir: SortDir;
  onClick: (k: SortKey) => void;
  extraClass?: string;
  title?: string;
}) {
  const active = sortKey === activeKey;
  return (
    <div
      role="columnheader"
      aria-sort={active ? (dir === "asc" ? "ascending" : "descending") : "none"}
      className={`${styles.headerCell} ${extraClass ?? ""}`}
    >
      <button
        type="button"
        onClick={() => onClick(sortKey)}
        className={`${styles.thBtn} ${active ? styles.thBtnActive : ""}`}
        title={title ?? `Sort by ${label}`}
      >
        {labelNode ?? <span>{label}</span>}
        <span className={styles.sortIndicator} aria-hidden="true">
          {active ? (dir === "asc" ? "▲" : "▼") : "\u00a0"}
        </span>
      </button>
    </div>
  );
}

export function FilterChip({
  on,
  onClick,
  children,
  title,
}: {
  on: boolean;
  onClick: () => void;
  children: React.ReactNode;
  title?: string;
}) {
  return (
    <button
      type="button"
      className={`${styles.chip} ${on ? styles.chipOn : ""}`}
      onClick={onClick}
      aria-pressed={on}
      title={title}
    >
      {children}
    </button>
  );
}

export function BenchmarkHeaderRow({
  sortKey,
  sortDir,
  onToggleSort,
  modelLabels,
  headlineLabel,
}: {
  sortKey: SortKey;
  sortDir: SortDir;
  onToggleSort: (k: SortKey) => void;
  modelLabels: ModelLabelDef[];
  headlineLabel: LabelDef;
}) {
  return (
    <div className={`${styles.headerRow} ${styles.row}`} role="row">
      <SortHeader
        label="Symbol"
        sortKey="gene_symbol"
        activeKey={sortKey}
        dir={sortDir}
        onClick={onToggleSort}
      />
      <SortHeader
        label="Truth"
        sortKey="truth"
        activeKey={sortKey}
        dir={sortDir}
        onClick={onToggleSort}
        extraClass={styles.headerModelCell}
      />
      <SortHeader
        label="Reason"
        sortKey="reason"
        activeKey={sortKey}
        dir={sortDir}
        onClick={onToggleSort}
        title="Curated ground-truth reason — the single TriageReason code (same closed vocabulary the triage agent must choose from) behind the truth verdict."
      />
      <SortHeader
        label="DB votes"
        sortKey="n_db_surface"
        activeKey={sortKey}
        dir={sortDir}
        onClick={onToggleSort}
        extraClass={styles.headerDbCell}
        title="Count of the 5 gating DBs that voted yes for this gene. Same column label as the homepage CatalogTable. Click to sort rows by DB consensus."
      />
      {DB_KEYS.map((d) => (
        <div
          key={`hdr-db-${d.key}`}
          className={`${styles.headerCell} ${styles.headerDbCell}`}
          title={d.long}
          role="columnheader"
        >
          {d.long}
        </div>
      ))}
      {modelLabels.map((m) => {
        const isProd = m.id === PRODUCTION_MODEL_ID;
        return (
          <SortHeader
            key={`hdr-model-${m.id}`}
            label={m.long}
            labelNode={
              <span className={styles.modelHeaderStack}>
                <span>{m.family}</span>
                <span className={styles.modelHeaderVersion}>
                  {m.version}
                  {isProd ? (
                    <span className={styles.prodMark} aria-hidden="true">
                      ★
                    </span>
                  ) : null}
                </span>
              </span>
            }
            sortKey={`model:${m.id}`}
            activeKey={sortKey}
            dir={sortDir}
            onClick={onToggleSort}
            extraClass={`${styles.headerModelCell} ${
              isProd ? styles.headerModelProd : ""
            }`}
            title={`${m.long} · ${headlineLabel.long}${
              isProd ? " · production configuration" : ""
            } — click to sort`}
          />
        );
      })}
    </div>
  );
}
