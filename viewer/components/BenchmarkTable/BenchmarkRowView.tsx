"use client";

import type {
  BenchmarkRow,
  BenchmarkVariantResult,
} from "../../lib/surfaceome-types";
import { prettyEnum } from "../../lib/enums";
import type { SelectedCell } from "./RationaleDrawer";
import {
  PRODUCTION_MODEL_ID,
  PRODUCTION_VARIANT_ID,
  cellStatus,
  type LabelDef,
  type ModelLabelDef,
} from "./benchmarkLabels";
import {
  DB_KEYS,
  VERDICT_SHORT,
  cellTitle,
  isCorrect,
} from "./benchmarkHelpers";
import styles from "./BenchmarkTable.module.css";

function verdictTone(v: string | null | undefined): string {
  if (v === "yes") return styles.verdictYes;
  if (v === "no") return styles.verdictNo;
  if (v === "contextual") return styles.verdictContextual;
  return styles.verdictUnknown;
}

export function BenchRowView({
  row,
  measureRef,
  dataIndex,
  virtualStart,
  isExpanded,
  onToggleRow,
  selectedCell,
  onSelectCell,
  hasDeepDive,
  isQueuedDeepDive,
  geneName,
  modelLabels,
  variantLabels,
  headlineLabel,
}: {
  row: BenchmarkRow;
  measureRef?: (el: HTMLDivElement | null) => void;
  dataIndex?: number;
  virtualStart?: number;
  isExpanded: boolean;
  onToggleRow: (symbol: string) => void;
  selectedCell: SelectedCell | null;
  onSelectCell: (symbol: string, model: string, variant: string) => void;
  hasDeepDive: boolean;
  isQueuedDeepDive: boolean;
  geneName?: string;
  modelLabels: ModelLabelDef[];
  variantLabels: LabelDef[];
  headlineLabel: LabelDef;
}) {
  const style: React.CSSProperties | undefined =
    virtualStart != null
      ? {
          position: "absolute",
          top: 0,
          left: 0,
          right: 0,
          transform: `translateY(${virtualStart}px)`,
        }
      : undefined;
  const geneCell = (
    <button
      type="button"
      className={styles.symbolButton}
      onClick={() => onToggleRow(row.gene_symbol)}
      aria-expanded={isExpanded}
      data-track={isExpanded ? "Collapse benchmark row" : "Expand benchmark row"}
      aria-label={
        isExpanded
          ? `Collapse ${row.gene_symbol}`
          : `Expand ${row.gene_symbol}`
      }
    >
      <span className={styles.symbolChevron} aria-hidden="true">
        {isExpanded ? "▾" : "▸"}
      </span>
      <span className={styles.symbolStack}>
        <span className={styles.symbolText}>{row.gene_symbol}</span>
        {geneName ? (
          <span className={styles.symbolName} title={geneName}>
            {geneName}
          </span>
        ) : null}
      </span>
    </button>
  );
  return (
    <div
      ref={measureRef}
      data-index={dataIndex}
      role="row"
      className={`${styles.row} ${isExpanded ? styles.rowExpanded : ""} ${
        isQueuedDeepDive ? styles.rowQueuedDeepDive : ""
      }`}
      style={style}
    >
      <div className={`${styles.cell} ${styles.geneCell}`} role="cell">
        {geneCell}
        {isQueuedDeepDive ? (
          <span
            className={styles.queuedDeepDivePill}
            title="Queued for deep-dive run — agent hasn't been executed yet. See viewer/lib/queued-deep-dives.ts."
          >
            queued
          </span>
        ) : null}
      </div>
      <div className={`${styles.cell} ${styles.truthCell}`} role="cell">
        <span
          className={`${styles.verdictLabel} ${verdictTone(row.truth_verdict)}`}
          title={prettyEnum(row.truth_reason)}
        >
          {row.truth_verdict}
        </span>
      </div>
      {/* Ground-truth reason — the curator's single TriageReason code
       *  (closed vocabulary, same one the triage agent must pick from)
       *  behind the truth verdict. Truncates with an ellipsis; full
       *  label on hover. */}
      <div className={`${styles.cell} ${styles.reasonCell}`} role="cell">
        <span className={styles.reasonText} title={prettyEnum(row.truth_reason)}>
          {prettyEnum(row.truth_reason)}
        </span>
      </div>
      {/* DB consensus count — same nBubble pattern as CatalogTable;
       *  color-coded by data-n so high-consensus genes pop visually. */}
      <div className={`${styles.cell} ${styles.nCell}`} role="cell">
        <span className={styles.nBubble} data-n={row.n_db_surface ?? 0}>
          {row.n_db_surface ?? 0}
        </span>
      </div>
      {DB_KEYS.map((d) => {
        const yes = row.db ? Boolean(row.db[d.key]) : false;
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
      {modelLabels.map((m) => {
        // Headline column: this model's verdict on the headline prompt
        // variant. Clickable — opens the rationale drawer for this
        // (gene, model, headline variant) cell. Same drawer the
        // expanded-row variant grid opens, so a reader doesn't have to
        // expand the row to read the headline call's reasoning.
        const variant = headlineLabel.id;
        const cell: BenchmarkVariantResult | null | undefined =
          row.verdicts?.[m.id]?.[variant];
        const status = cellStatus(cell);
        const isProd = m.id === PRODUCTION_MODEL_ID;
        const isSelected =
          selectedCell != null &&
          selectedCell.symbol === row.gene_symbol &&
          selectedCell.model === m.id &&
          selectedCell.variant === variant;
        const where = `${m.long} · ${headlineLabel.short}`;
        return (
          <div
            key={`${m.id}-${variant}`}
            className={`${styles.cell} ${styles.modelCell} ${
              isProd ? styles.modelCellProd : ""
            }`}
            role="cell"
          >
            {status === "missing" ? (
              <span className={styles.dim} title={`${where}: no run on file`}>
                —
              </span>
            ) : (
              <button
                type="button"
                onClick={() => onSelectCell(row.gene_symbol, m.id, variant)}
                aria-pressed={isSelected}
                className={`${styles.modelVerdictBtn} ${
                  isSelected ? styles.modelVerdictBtnSelected : ""
                }`}
                title={cellTitle(where, cell, status)}
              >
                {status === "verdict" ? (
                  <span
                    className={`${styles.verdictLabel} ${styles.verdictMini} ${verdictTone(cell!.verdict)} ${
                      isCorrect(cell!.verdict, row.truth_verdict)
                        ? styles.verdictCorrect
                        : styles.verdictWrong
                    }`}
                  >
                    {VERDICT_SHORT[cell!.verdict!] ?? cell!.verdict}
                  </span>
                ) : (
                  <span
                    className={`${styles.verdictLabel} ${styles.verdictMini} ${
                      status === "refused" ? styles.verdictRefused : styles.verdictErrored
                    }`}
                  >
                    {status === "refused" ? "ref" : "err"}
                  </span>
                )}
              </button>
            )}
          </div>
        );
      })}
      {isExpanded ? (
        <div className={styles.expandedBlock}>
          {hasDeepDive ? (
            <p className={styles.expandedActions}>
              <a href={`/${row.gene_symbol}/`} className={styles.deepDiveLink}>
                ↗ Open the {row.gene_symbol} deep-dive page
              </a>
            </p>
          ) : null}
          <VariantGrid
            row={row}
            modelLabels={modelLabels}
            variantLabels={variantLabels}
            selectedCell={selectedCell}
            onSelectCell={onSelectCell}
          />
        </div>
      ) : null}
    </div>
  );
}

/** Expanded model × variant grid. Clicking any verdict cell opens
 *  the side-rationale drawer with that cell's reasoning. Rows and
 *  columns are data-driven; the column count reaches CSS through
 *  `--variant-count`. */
function VariantGrid({
  row,
  modelLabels,
  variantLabels,
  selectedCell,
  onSelectCell,
}: {
  row: BenchmarkRow;
  modelLabels: ModelLabelDef[];
  variantLabels: LabelDef[];
  selectedCell: SelectedCell | null;
  onSelectCell: (symbol: string, model: string, variant: string) => void;
}) {
  const gridStyle: React.CSSProperties = {
    ["--variant-count" as string]: String(Math.max(variantLabels.length, 1)),
  };
  return (
    <div className={styles.variantGridScroll}>
      <div className={styles.variantGrid} style={gridStyle}>
        <div className={styles.variantHeader} />
        {variantLabels.map((v) => (
          <div
            key={`vh-${v.id}`}
            className={styles.variantHeader}
            title={v.long}
          >
            {v.long}
          </div>
        ))}
        {modelLabels.map((m) => (
          <ModelVariantRow
            key={`vrow-${m.id}`}
            row={row}
            model={m}
            variantLabels={variantLabels}
            selectedCell={selectedCell}
            onSelectCell={onSelectCell}
          />
        ))}
      </div>
    </div>
  );
}

function ModelVariantRow({
  row,
  model,
  variantLabels,
  selectedCell,
  onSelectCell,
}: {
  row: BenchmarkRow;
  model: ModelLabelDef;
  variantLabels: LabelDef[];
  selectedCell: SelectedCell | null;
  onSelectCell: (symbol: string, model: string, variant: string) => void;
}) {
  const isProd = model.id === PRODUCTION_MODEL_ID;
  return (
    <>
      <div className={styles.variantRowLabel}>
        {model.long}
        {isProd ? (
          <span
            className={styles.prodTag}
            title={`${model.long} on the ${PRODUCTION_VARIANT_ID} prompt is the production triage configuration`}
          >
            production
          </span>
        ) : null}
      </div>
      {variantLabels.map((v) => {
        const cell: BenchmarkVariantResult | null | undefined =
          row.verdicts?.[model.id]?.[v.id];
        const status = cellStatus(cell);
        const isSelected =
          selectedCell != null &&
          selectedCell.symbol === row.gene_symbol &&
          selectedCell.model === model.id &&
          selectedCell.variant === v.id;
        const where = `${model.long} · ${v.long}`;
        return (
          <div
            key={`vcell-${model.id}-${v.id}`}
            className={styles.variantCellWrap}
          >
            {status === "missing" ? (
              <span
                className={styles.variantCellMissing}
                title={`${where}: no run on file`}
              >
                —
              </span>
            ) : status === "verdict" ? (
              <button
                type="button"
                className={`${styles.variantCellBtn} ${
                  isSelected ? styles.variantCellSelected : ""
                } ${verdictTone(cell!.verdict)} ${
                  isCorrect(cell!.verdict, row.truth_verdict)
                    ? styles.verdictCorrect
                    : styles.verdictWrong
                }`}
                onClick={() => onSelectCell(row.gene_symbol, model.id, v.id)}
                aria-pressed={isSelected}
                title={cellTitle(where, cell, status)}
              >
                <span className={`${styles.verdictLabel} ${verdictTone(cell!.verdict)}`}>
                  {cell!.verdict}
                </span>
              </button>
            ) : (
              <button
                type="button"
                className={`${styles.variantCellBtn} ${
                  isSelected ? styles.variantCellSelected : ""
                }`}
                onClick={() => onSelectCell(row.gene_symbol, model.id, v.id)}
                aria-pressed={isSelected}
                title={cellTitle(where, cell, status)}
              >
                <span
                  className={`${styles.verdictLabel} ${
                    status === "refused" ? styles.verdictRefused : styles.verdictErrored
                  }`}
                >
                  {status === "refused" ? "refused" : "errored"}
                </span>
              </button>
            )}
          </div>
        );
      })}
    </>
  );
}
