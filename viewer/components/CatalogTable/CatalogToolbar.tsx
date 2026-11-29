"use client";

import Link from "next/link";
import type { CatalogRow } from "../../lib/surfaceome";
import { downloadTextFile } from "../../lib/tsv";
import { InfoTip } from "../InfoTip/InfoTip";
import { buildCatalogTsv } from "./types";
import styles from "./CatalogTable.module.css";

export function CatalogToolbar({
  query,
  setQuery,
  deepDiveFilter,
  setDeepDiveFilter,
  showFilters,
  setShowFilters,
  activeFilterCount,
  n_rows,
  n_with_deep_dive,
  rowsCount,
  sorted,
  universe_version,
  generated_at,
}: {
  query: string;
  setQuery: (q: string) => void;
  deepDiveFilter: "yes" | "no" | null;
  setDeepDiveFilter: (v: "yes" | "no" | null) => void;
  showFilters: boolean;
  setShowFilters: (fn: (s: boolean) => boolean) => void;
  activeFilterCount: number;
  n_rows: number;
  n_with_deep_dive: number;
  rowsCount: number;
  sorted: CatalogRow[];
  universe_version?: string;
  generated_at?: string;
}) {
  return (
    <div className={styles.toolbar}>
      <div className={styles.search}>
        <label htmlFor="catalog-search" className="sr-only">
          Filter by symbol, UniProt, gene name, or synonym
        </label>
        <input
          id="catalog-search"
          className={styles.searchInput}
          placeholder="Filter by symbol, UniProt, name, or synonym…"
          value={query}
          onChange={(e) => setQuery(e.target.value)}
          type="search"
          autoComplete="off"
          spellCheck={false}
        />
      </div>
      <div className={styles.chipsActions}>
        <div className={styles.chips} role="tablist" aria-label="Quick filters">
          <button
            type="button"
            className={`${styles.chip} ${deepDiveFilter !== "yes" ? styles.chipOn : ""}`}
            onClick={() => setDeepDiveFilter(null)}
            aria-pressed={deepDiveFilter !== "yes"}
            data-track="Quick filter: All"
          >
            All <span className={styles.chipCount}>{n_rows}</span>
          </button>
          <button
            type="button"
            className={`${styles.chip} ${deepDiveFilter === "yes" ? styles.chipOn : ""}`}
            onClick={() => setDeepDiveFilter("yes")}
            aria-pressed={deepDiveFilter === "yes"}
            data-track="Quick filter: Deep dive"
            title={`Only genes with a deep-dive record — ${n_with_deep_dive} of ${n_rows.toLocaleString()}`}
          >
            Deep dive <span className={styles.chipCount}>{n_with_deep_dive}</span>
          </button>
          <button
            type="button"
            className={`${styles.chip} ${showFilters ? styles.chipOn : ""}`}
            onClick={() => setShowFilters((s) => !s)}
            aria-pressed={showFilters}
            aria-expanded={showFilters}
            aria-controls="catalog-filter-panel"
            data-track="More filters panel"
          >
            {showFilters ? "Hide filters" : "More filters"}
            {activeFilterCount > 0 ? (
              <span className={styles.chipCount}>{activeFilterCount}</span>
            ) : null}
          </button>
        </div>
        <div className={styles.toolbarEnd}>
          <span className={styles.resultCount} aria-live="polite">
            {sorted.length === rowsCount
              ? `${sorted.length.toLocaleString()} genes`
              : `${sorted.length.toLocaleString()} of ${rowsCount.toLocaleString()} genes`}
          </span>
          <button
            type="button"
            className={styles.downloadBtn}
            onClick={() => {
              const tsv = buildCatalogTsv(sorted);
              const tag = universe_version ?? "snapshot";
              const isFiltered = sorted.length !== rowsCount;
              const suffix = isFiltered ? `-filtered-${sorted.length}` : "";
              downloadTextFile(`surfaceome-catalog-${tag}${suffix}.tsv`, tsv);
            }}
            title={
              sorted.length === rowsCount
                ? `Download all ${rowsCount.toLocaleString()} catalog rows as TSV`
                : `Download ${sorted.length.toLocaleString()} filtered rows as TSV (of ${rowsCount.toLocaleString()} total)`
            }
          >
            TSV ↓
          </button>
          <InfoTip align="end" label="About the TSV download" wide>
            <p>
              The TSV has verdicts and reason codes only. Free-text reasoning per run is on{" "}
              <Link href="/api/#triage" className={styles.apiHintLink}>
                <code>GET /v1/triage/&#123;SYMBOL&#125;</code>
              </Link>
              ; the full deep-dive record is on{" "}
              <Link href="/api/#genes" className={styles.apiHintLink}>
                <code>GET /v1/genes/&#123;SYMBOL&#125;</code>
              </Link>
              .
            </p>
            {generated_at ? <p>Catalog generated {generated_at.slice(0, 10)}.</p> : null}
          </InfoTip>
        </div>
      </div>
    </div>
  );
}
