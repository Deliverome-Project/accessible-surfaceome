"use client";

import Link from "next/link";
import { useEffect, useLayoutEffect, useMemo, useRef, useState } from "react";
import { useVirtualizer } from "@tanstack/react-virtual";
import type { BenchmarkMatrix } from "../../lib/surfaceome-types";
import { downloadTextFile } from "../../lib/tsv";
import { isQueuedDeepDive } from "../../lib/queued-deep-dives";
import { RationaleDrawer, type SelectedCell } from "./RationaleDrawer";
import {
  PRODUCTION_VARIANT_ID,
  modelLabelsFor,
  variantLabelsFor,
  type LabelDef,
} from "./benchmarkLabels";
import {
  ROW_ESTIMATE_PX,
  ROW_OVERSCAN,
  buildBenchmarkTsv,
  gridTemplate,
  rowHasAnyDisagreement,
  sortValue,
  type SortDir,
  type SortKey,
  type TruthFilter,
} from "./benchmarkHelpers";
import { BenchmarkHeaderRow, FilterChip } from "./BenchmarkTableHeader";
import { BenchRowView } from "./BenchmarkRowView";
import styles from "./BenchmarkTable.module.css";

interface BenchmarkTableProps {
  matrix: BenchmarkMatrix;
  deepDiveGenes: Set<string>;
  geneNames?: Record<string, string>;
  geneSynonyms?: Record<string, string[]>;
}

export function BenchmarkTable({
  matrix,
  deepDiveGenes,
  geneNames,
  geneSynonyms,
}: BenchmarkTableProps) {
  const { rows } = matrix;
  // Rendered model / variant sets: whatever the payload carries, in the
  // label tables' display order, unknown ids appended with derived labels.
  const modelLabels = useMemo(() => modelLabelsFor(matrix), [matrix]);
  const variantLabels = useMemo(() => variantLabelsFor(matrix), [matrix]);
  const modelIds = useMemo(() => modelLabels.map((m) => m.id), [modelLabels]);
  const variantIds = useMemo(() => variantLabels.map((v) => v.id), [variantLabels]);
  const headlineVariant = matrix.headline_variant || PRODUCTION_VARIANT_ID;
  const headlineLabel: LabelDef =
    variantLabels.find((v) => v.id === headlineVariant) ?? {
      id: headlineVariant,
      short: headlineVariant,
      long: headlineVariant,
    };
  const [query, setQuery] = useState("");
  const [filter, setFilter] = useState<TruthFilter>("all");
  // Row-level expand: a single gene's full model × variant grid is
  // open at a time. Clicking another gene's chevron / verdict cell
  // collapses the previous expansion — keeps the table scannable
  // when the reader is moving through many rows.
  const [expandedRow, setExpandedRow] = useState<string | null>(null);
  // Cell selection: which (gene, model, variant) the right-side
  // rationale drawer is showing. One cell at a time — drawer content
  // swaps as the reader clicks through cells; clicking the same cell
  // twice closes the drawer.
  const [selectedCell, setSelectedCell] = useState<SelectedCell | null>(null);
  // Sort state — defaults to gene_symbol ASC so the resting view
  // matches the figure-style alphabetical scan.
  const [sortKey, setSortKey] = useState<SortKey>("gene_symbol");
  const [sortDir, setSortDir] = useState<SortDir>("asc");

  function toggleSort(key: SortKey) {
    setSortKey((prev) => {
      if (prev === key) {
        // Same column → flip direction.
        setSortDir((d) => (d === "asc" ? "desc" : "asc"));
        return prev;
      }
      // New column → reset to a sensible default (text ASC, numeric DESC).
      const isNumeric =
        key === "n_db_surface" || key === "truth" || key.startsWith("model:");
      setSortDir(isNumeric ? "desc" : "asc");
      return key;
    });
  }

  function toggleRow(symbol: string) {
    setExpandedRow((prev) => (prev === symbol ? null : symbol));
  }

  function handleSelectCell(symbol: string, model: string, variant: string) {
    setSelectedCell((prev) =>
      prev && prev.symbol === symbol && prev.model === model && prev.variant === variant
        ? null
        : { symbol, model, variant },
    );
    // Auto-expand the parent row so the selected cell stays visible
    // when the reader closes the drawer or clicks a different cell.
    // Single-row only — collapses whatever else was open.
    setExpandedRow(symbol);
  }

  // ESC closes the drawer. Installed on the table, not the drawer, so
  // we don't depend on drawer focus (the drawer is non-modal).
  useEffect(() => {
    if (!selectedCell) return;
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") setSelectedCell(null);
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [selectedCell]);

  function handleDownload() {
    // Download the current filtered + sorted view (matches the
    // CatalogTable pattern — what you see is what gets saved). Clear
    // the search / chips to download the whole 147 rows.
    const tsv = buildBenchmarkTsv(matrix, modelIds, variantIds, filtered);
    const isFiltered = filtered.length !== rows.length;
    const suffix = isFiltered ? `-filtered-${filtered.length}` : "";
    downloadTextFile(`surfacebench${suffix}.tsv`, tsv);
  }

  const counts = useMemo(() => {
    let yes = 0, contextual = 0, no = 0, disagreements = 0;
    for (const r of rows) {
      if (r.truth_verdict === "yes") yes++;
      else if (r.truth_verdict === "contextual") contextual++;
      else if (r.truth_verdict === "no") no++;
      if (rowHasAnyDisagreement(r, modelIds, variantIds)) disagreements++;
    }
    return { yes, contextual, no, disagreements };
  }, [rows, modelIds, variantIds]);

  const filtered = useMemo(() => {
    const q = query.trim().toLowerCase();
    const passing = rows.filter((r) => {
      if (q) {
        const syn = geneSynonyms?.[r.gene_symbol]?.join(" ") ?? "";
        const hay =
          `${r.gene_symbol} ${r.uniprot_acc} ${r.class} ${r.truth_reason} ${syn}`.toLowerCase();
        if (!hay.includes(q)) return false;
      }
      if (filter === "yes" && r.truth_verdict !== "yes") return false;
      if (filter === "contextual" && r.truth_verdict !== "contextual") return false;
      if (filter === "no" && r.truth_verdict !== "no") return false;
      if (
        filter === "disagreements" &&
        !rowHasAnyDisagreement(r, modelIds, variantIds)
      ) {
        return false;
      }
      return true;
    });
    // Apply sort on a copy so the source `rows` order is preserved
    // (matters when the user clears the sort by switching to a column
    // and then back, expecting alphabetical default).
    const dir = sortDir === "asc" ? 1 : -1;
    const sorted = [...passing].sort((a, b) => {
      const av = sortValue(a, sortKey, headlineVariant);
      const bv = sortValue(b, sortKey, headlineVariant);
      if (typeof av === "string" && typeof bv === "string") {
        return av.localeCompare(bv) * dir;
      }
      return ((av as number) - (bv as number)) * dir;
    });
    return sorted;
  }, [
    rows,
    query,
    filter,
    modelIds,
    variantIds,
    sortKey,
    sortDir,
    headlineVariant,
    geneSynonyms,
  ]);

  const [mounted, setMounted] = useState(false);
  useEffect(() => setMounted(true), []);

  const scrollRef = useRef<HTMLDivElement | null>(null);
  const virtualizer = useVirtualizer({
    count: filtered.length,
    getScrollElement: () => scrollRef.current,
    estimateSize: () => ROW_ESTIMATE_PX,
    overscan: ROW_OVERSCAN,
  });
  const virtualItems = virtualizer.getVirtualItems();
  const totalSize = virtualizer.getTotalSize();

  // After expand/collapse, force the virtualizer's offsets to track the
  // current DOM heights. react-virtual's built-in ResizeObserver should
  // catch the row growing from one resting row (~42 px) to its expanded
  // height (~220-335 px) and shift the subsequent rows' transformY
  // down — but under React 19's concurrent commit, the notification
  // sometimes lands a tick AFTER the expanded row has already painted,
  // leaving the next row's transformY at the pre-expand offset. The
  // visual effect: the expanded row's grid extends below the next row's
  // position, and the next row paints ON TOP of the expanded content
  // (later-in-source-order absolutely-positioned siblings win the
  // stacking order). Reading offsetHeight here is the synchronous-layout
  // checkpoint that forces the offset recompute before paint. Iterating
  // every rendered row (not just the expanded one) also fixes the
  // mirror-image bug where collapsing left a stale tall offset and the
  // virtualizer never recovered the gap.
  useLayoutEffect(() => {
    const scrollEl = scrollRef.current;
    if (!scrollEl) return;
    const rowNodes = scrollEl.querySelectorAll<HTMLElement>(
      '[role="row"][data-index]',
    );
    rowNodes.forEach((node) => {
      const idx = Number(node.dataset.index);
      if (Number.isNaN(idx)) return;
      virtualizer.resizeItem(idx, node.offsetHeight);
    });
  }, [expandedRow, virtualizer]);

  const grid = gridTemplate(modelLabels.length);
  const gridStyle: React.CSSProperties = {
    ["--bench-cols" as string]: grid.template,
    // + 1rem for the scroll container's vertical scrollbar.
    ["--bench-width" as string]: `${(grid.widthRem + 1).toFixed(1)}rem`,
  };

  return (
    <div className={styles.wrap} style={gridStyle}>
      <p className={styles.meta}>
        <span>
          {modelLabels.length} models · headline columns show the{" "}
          <strong>{headlineLabel.short}</strong> ({headlineLabel.long}) variant
        </span>
        <span className={styles.metaDot}>·</span>
        <span>
          <span className={styles.metaLegend}>ctx</span> = contextual,{" "}
          <span className={`${styles.metaLegend} ${styles.metaLegendRefused}`}>ref</span>{" "}
          = refused (the model&apos;s safety classifier declined the call)
        </span>
        <span className={styles.metaDot}>·</span>
        <span>
          Click a gene to compare all {variantLabels.length} prompt
          variants; click a verdict cell to read the agent&apos;s reasoning.
        </span>
      </p>

      <div className={styles.toolbar}>
        <div className={styles.search}>
          <label htmlFor="bench-search" className="sr-only">
            Filter by gene, alias, UniProt, class, or reason
          </label>
          <input
            id="bench-search"
            className={styles.searchInput}
            placeholder="gene · alias · UniProt · class · reason…"
            value={query}
            onChange={(e) => setQuery(e.target.value)}
            type="search"
            autoComplete="off"
            spellCheck={false}
          />
        </div>
        <div className={styles.chipsActions}>
          <div className={styles.chips} role="tablist" aria-label="Truth filters">
            <FilterChip on={filter === "all"} onClick={() => setFilter("all")}>
              All <span className={styles.chipCount}>{rows.length}</span>
            </FilterChip>
            <FilterChip on={filter === "yes"} onClick={() => setFilter("yes")}>
              Yes <span className={styles.chipCount}>{counts.yes}</span>
            </FilterChip>
            <FilterChip
              on={filter === "contextual"}
              onClick={() => setFilter("contextual")}
            >
              Contextual <span className={styles.chipCount}>{counts.contextual}</span>
            </FilterChip>
            <FilterChip on={filter === "no"} onClick={() => setFilter("no")}>
              No <span className={styles.chipCount}>{counts.no}</span>
            </FilterChip>
            <FilterChip
              on={filter === "disagreements"}
              onClick={() => setFilter("disagreements")}
              title="Rows where at least one LLM (any model × any prompt variant) disagrees with the curated truth verdict. Not LLM-vs-LLM — strictly LLM-vs-truth."
            >
              LLM ≠ truth{" "}
              <span className={styles.chipCount}>{counts.disagreements}</span>
            </FilterChip>
          </div>
          <button
            type="button"
            className={styles.downloadBtn}
            onClick={handleDownload}
            title={
              filtered.length === rows.length
                ? `Download all ${rows.length} bench rows as TSV — every (model, variant) cell flattened to its own columns`
                : `Download ${filtered.length} filtered rows as TSV (of ${rows.length} total)`
            }
          >
            TSV ↓{" "}
            <span className={styles.downloadCount}>
              {filtered.length === rows.length
                ? rows.length
                : `${filtered.length}/${rows.length}`}
            </span>
          </button>
        </div>
      </div>

      <div className={styles.resultRow}>
        <p className={styles.resultMeta}>
          {filtered.length === rows.length
            ? `${filtered.length} genes`
            : `${filtered.length} of ${rows.length} genes`}
          <span className={styles.metaDot} aria-hidden="true">·</span>
          <span>
            TSV ships verdicts + reason codes + telemetry. Free-text
            reasoning per cell is on{" "}
            <Link href="/api/#benchmark-matrix" className={styles.apiHintLink}>
              <code>GET /v1/benchmark/matrix</code>
            </Link>
            .
          </span>
        </p>
      </div>

      <div
        className={styles.tableScroll}
        ref={scrollRef}
        role="table"
        aria-rowcount={filtered.length + 1}
      >
        <BenchmarkHeaderRow
          sortKey={sortKey}
          sortDir={sortDir}
          onToggleSort={toggleSort}
          modelLabels={modelLabels}
          headlineLabel={headlineLabel}
        />

        <div
          className={styles.body}
          style={
            mounted && filtered.length > 0
              ? {
                  // `minHeight` (not `height`) so when a single-gene
                  // search match has content taller than the
                  // estimateSize (e.g. a 2-line gene name +
                  // synonyms), the row doesn't get clipped. The
                  // virtualizer's measureElement still drives the
                  // accurate per-row positioning above this.
                  minHeight: totalSize,
                  position: "relative",
                }
              : undefined
          }
          role="rowgroup"
        >
          {!mounted ? (
            <div className={styles.loadingRow} role="row" aria-hidden="true">
              Loading {filtered.length} rows…
            </div>
          ) : null}
          {mounted && filtered.length > 0
            ? virtualItems.map((item) => {
                const r = filtered[item.index];
                return (
                  <BenchRowView
                    key={r.gene_symbol}
                    row={r}
                    measureRef={virtualizer.measureElement}
                    dataIndex={item.index}
                    virtualStart={item.start}
                    isExpanded={expandedRow === r.gene_symbol}
                    onToggleRow={toggleRow}
                    selectedCell={selectedCell}
                    onSelectCell={handleSelectCell}
                    hasDeepDive={deepDiveGenes.has(r.gene_symbol)}
                    isQueuedDeepDive={isQueuedDeepDive(
                      r.gene_symbol,
                      deepDiveGenes.has(r.gene_symbol),
                    )}
                    geneName={geneNames?.[r.gene_symbol]}
                    modelLabels={modelLabels}
                    variantLabels={variantLabels}
                    headlineLabel={headlineLabel}
                  />
                );
              })
            : null}
          {mounted && filtered.length === 0 ? (
            <div className={styles.empty} role="row">
              No rows match these filters.
            </div>
          ) : null}
        </div>
      </div>

      {/* Backdrop overlay — click anywhere off the drawer to close.
       *  ESC also works (handler installed above). Stays under the
       *  drawer's z-index so the drawer itself stays interactive. */}
      <div
        className={`${styles.backdrop} ${selectedCell ? styles.backdropOpen : ""}`}
        aria-hidden="true"
        onClick={() => setSelectedCell(null)}
      />

      <RationaleDrawer
        selected={selectedCell}
        matrix={matrix}
        modelLabels={modelLabels}
        variantLabels={variantLabels}
        deepDiveGenes={deepDiveGenes}
        geneNames={geneNames}
        onClose={() => setSelectedCell(null)}
      />
    </div>
  );
}
