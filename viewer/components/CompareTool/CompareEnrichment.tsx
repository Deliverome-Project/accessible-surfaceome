"use client";

import { useMemo, useState } from "react";
import type { ResolvedEntry } from "../../lib/compare-match";
import type { CompareStats, EnrichRow } from "../../lib/compare-stats";
import { downloadTextFile } from "../../lib/tsv";
import { InfoTip } from "../InfoTip/InfoTip";
import styles from "./CompareTool.module.css";

function fmtPct(x: number): string {
  return `${(x * 100).toFixed(x < 0.01 && x > 0 ? 1 : 0)}%`;
}

function fmtP(p: number): string {
  if (!Number.isFinite(p)) return "—"; // no-baseline category
  if (p <= 0) return "0";
  if (p < 1e-4) return p.toExponential(1);
  if (p >= 0.9995) return "1.00";
  return p.toFixed(3);
}

function fmtFold(f: number): string {
  if (!Number.isFinite(f)) return "—";
  if (f === 0) return "0×"; // fully depleted — absent from the list
  return `${f.toFixed(f >= 10 ? 0 : f >= 1 ? 1 : 2)}×`;
}

export function Collapsible({
  summary,
  children,
  defaultOpen = false,
}: {
  summary: React.ReactNode;
  children: React.ReactNode;
  defaultOpen?: boolean;
}) {
  return (
    <details
      className={styles.collapsible}
      {...(defaultOpen ? { open: true } : {})}
    >
      <summary className={styles.collapsibleSummary}>{summary}</summary>
      <div className={styles.collapsibleBody}>{children}</div>
    </details>
  );
}

export function Stat({
  label,
  value,
  tone,
}: {
  label: string;
  value: number;
  tone?: "warn";
}) {
  return (
    <div className={styles.stat}>
      <span
        className={`${styles.statValue} ${tone === "warn" ? styles.statWarn : ""}`}
      >
        {value.toLocaleString()}
      </span>
      <span className={styles.statLabel}>{label}</span>
    </div>
  );
}

type EnrichSortKey = "label" | "list" | "baseline" | "fold" | "p";

export function EnrichTable({
  rows,
  firstCol,
  baseline = "catalog",
}: {
  rows: EnrichRow[];
  firstCol: string;
  baseline?: "catalog" | "deep-dived";
}) {
  // Each table sorts independently; default is fold desc (most enriched
  // first, depleted trailing). Click a header to re-sort / flip direction.
  const [sortKey, setSortKey] = useState<EnrichSortKey>("fold");
  const [sortDir, setSortDir] = useState<"asc" | "desc">("desc");

  const sorted = useMemo(() => {
    const val = (r: EnrichRow): number | string => {
      switch (sortKey) {
        case "label":
          return r.label.toLowerCase();
        case "list":
          return r.listTotal > 0 ? r.listHits / r.listTotal : 0;
        case "baseline":
          return r.baselineTotal > 0 ? r.baselineHits / r.baselineTotal : 0;
        case "fold":
          // No-baseline categories (NaN fold) sort to the bottom (desc).
          return Number.isFinite(r.fold) ? r.fold : -Infinity;
        case "p":
          return Number.isFinite(r.pValue) ? r.pValue : Infinity;
      }
    };
    const dir = sortDir === "asc" ? 1 : -1;
    return [...rows].sort((a, b) => {
      const av = val(a);
      const bv = val(b);
      if (av < bv) return -dir;
      if (av > bv) return dir;
      return a.label < b.label ? -1 : a.label > b.label ? 1 : 0;
    });
  }, [rows, sortKey, sortDir]);

  function setSort(k: EnrichSortKey) {
    if (k === sortKey) setSortDir((d) => (d === "asc" ? "desc" : "asc"));
    else {
      setSortKey(k);
      setSortDir(k === "label" ? "asc" : "desc");
    }
  }

  if (rows.length === 0) return null;
  const cols: { key: EnrichSortKey; label: string; num: boolean }[] = [
    { key: "label", label: firstCol, num: false },
    { key: "list", label: "Your list", num: true },
    { key: "baseline", label: baseline === "deep-dived" ? "Deep-dived" : "Catalog", num: true },
    { key: "fold", label: "Fold", num: true },
    { key: "p", label: "p", num: true },
  ];
  return (
    <div className={styles.enrichTable}>
      <div className={`${styles.enrichRow} ${styles.enrichHead}`}>
        {cols.map((c) => (
          <button
            key={c.key}
            type="button"
            className={`${styles.enrichSortBtn} ${c.num ? styles.enrichSortNum : ""} ${sortKey === c.key ? styles.enrichSortActive : ""}`}
            onClick={() => setSort(c.key)}
            aria-label={`Sort by ${c.label}`}
          >
            {c.label}
            <span className={styles.enrichSortInd} aria-hidden="true">
              {sortKey === c.key ? (sortDir === "asc" ? "▲" : "▼") : ""}
            </span>
          </button>
        ))}
      </div>
      {sorted.map((r) => {
        const listRate = r.listTotal > 0 ? r.listHits / r.listTotal : 0;
        const baselineRate =
          r.baselineTotal > 0 ? r.baselineHits / r.baselineTotal : 0;
        const enriched = r.fold >= 2 && r.pValue < 0.05;
        const depleted = r.fold <= 0.5 && r.pValue < 0.05;
        return (
          <div key={r.label} className={styles.enrichRow}>
            <span className={styles.enrichLabel}>{r.label}</span>
            <span className={styles.num}>
              {fmtPct(listRate)}
              <span className={styles.numSub}>
                {" "}
                {r.listHits}/{r.listTotal}
              </span>
            </span>
            <span className={`${styles.num} ${styles.muted}`}>
              {fmtPct(baselineRate)}
            </span>
            <span
              className={`${styles.num} ${enriched ? styles.foldHot : depleted ? styles.foldCold : ""}`}
            >
              {fmtFold(r.fold)}
            </span>
            <span className={`${styles.num} ${styles.muted}`}>
              {fmtP(r.pValue)}
            </span>
          </div>
        );
      })}
    </div>
  );
}

export function CompareEnrichmentSections({
  stats,
  nRows,
  uniqueMatchedCount,
  notFound,
  ambiguous,
  copied,
  onCopyNotFound,
}: {
  stats: CompareStats;
  nRows: number;
  uniqueMatchedCount: number;
  notFound: ResolvedEntry[];
  ambiguous: ResolvedEntry[];
  copied: boolean;
  onCopyNotFound: () => void;
}) {
  return (
    <>
      {/* ---- Catalog-wide enrichment --------------------------- */}
      {uniqueMatchedCount > 0 ? (
        <div className={styles.summary}>
          <p className={`label-mono ${styles.blockHead}`}>
            Enrichment vs the full catalog
            <InfoTip label="About enrichment">
              Each row: the share of your matched genes carrying the value
              vs the share across all {nRows.toLocaleString()} catalog
              genes, the fold (&gt;1 enriched, &lt;1 depleted, 0 = absent
              from your list), and a one-tailed hypergeometric p in the
              direction of the deviation. Every catalog value is shown —
              depleted ones included — and any column header sorts. The
              p-values are descriptive, not multiple-testing-corrected
              (signals are correlated; only matched genes are tested).
            </InfoTip>
          </p>
          <EnrichTable rows={stats.signals} firstCol="Signal" />

          {/* Short categories (triage verdict, 3 values) render inline;
              long ones (triage reason, ~18 values) collapse so they
              don't dominate the panel. */}
          {stats.catalogGroups.map((g) =>
            g.rows.length > 6 ? (
              <Collapsible
                key={g.key}
                summary={`${g.label} · ${g.rows.length} values`}
              >
                <EnrichTable rows={g.rows} firstCol="Value" />
              </Collapsible>
            ) : (
              <div key={g.key} className={styles.enrichGroup}>
                <span className={styles.enrichGroupLabel}>{g.label}</span>
                <EnrichTable rows={g.rows} firstCol="Value" />
              </div>
            ),
          )}
        </div>
      ) : null}

      {/* ---- Deep-dive enrichment ------------------------------ */}
      {stats.deepDivedListCount > 0 &&
      (stats.deepDiveVerdict ||
        stats.deepDiveEnumGroups.length > 0 ||
        stats.deepDiveBoolFlags.length > 0) ? (
        <div className={styles.summary}>
          <p className={`label-mono ${styles.blockHead}`}>
            Deep-dive enrichment · {stats.deepDivedListCount} of your genes
            deep-dived
            <InfoTip label="About deep-dive enrichment">
              Deep-dive fields exist only on deep-dived genes (a curated,
              non-random subset), so these test your{" "}
              {stats.deepDivedListCount} deep-dived matches against the{" "}
              {stats.deepDivedBaselineCount.toLocaleString()} deep-dived
              catalog genes — not the whole catalog. The verdict
              (accessibility call) is shown on its own; the rest of the
              filter fields are in the disclosure below. Every category is
              shown, including ones with no match (rendered &ldquo;—&rdquo;
              when there&rsquo;s no baseline to compare); click a column
              header to sort. Underpowered on small lists — read fold +
              counts descriptively.
            </InfoTip>
          </p>
          {/* Verdict on its own, like the triage verdict. */}
          {stats.deepDiveVerdict ? (
            <div className={styles.enrichGroup}>
              <span className={styles.enrichGroupLabel}>
                {stats.deepDiveVerdict.label}
              </span>
              <EnrichTable
                rows={stats.deepDiveVerdict.rows}
                firstCol="Verdict"
                baseline="deep-dived"
              />
            </div>
          ) : null}
          {stats.deepDiveEnumGroups.length > 0 ||
          stats.deepDiveBoolFlags.length > 0 ? (
            <Collapsible
              summary={`${stats.deepDiveEnumGroups.length} more filter field${
                stats.deepDiveEnumGroups.length === 1 ? "" : "s"
              }${stats.deepDiveBoolFlags.length > 0 ? " + flags" : ""}`}
            >
              {stats.deepDiveEnumGroups.map((g) => (
                <div key={g.key} className={styles.enrichGroup}>
                  <span className={styles.enrichGroupLabel}>{g.label}</span>
                  <EnrichTable
                    rows={g.rows}
                    firstCol="Value"
                    baseline="deep-dived"
                  />
                </div>
              ))}
              {stats.deepDiveBoolFlags.length > 0 ? (
                <div className={styles.enrichGroup}>
                  <span className={styles.enrichGroupLabel}>
                    Flags (= yes)
                  </span>
                  <EnrichTable
                    rows={stats.deepDiveBoolFlags}
                    firstCol="Flag"
                    baseline="deep-dived"
                  />
                </div>
              ) : null}
            </Collapsible>
          ) : null}
        </div>
      ) : null}

      {/* ---- Unresolved ---------------------------------------- */}
      {notFound.length + ambiguous.length > 0 ? (
        <div className={styles.notFoundCard}>
          <div className={styles.notFoundHead}>
            <p className={`label-mono ${styles.blockHead}`}>
              Unresolved · {notFound.length + ambiguous.length}
            </p>
            <div className={styles.notFoundActions}>
              <button
                type="button"
                className={styles.ghostBtn}
                onClick={onCopyNotFound}
              >
                {copied ? "Copied" : "Copy"}
              </button>
              <button
                type="button"
                className={styles.ghostBtn}
                onClick={() =>
                  downloadTextFile(
                    "compare-not-found.txt",
                    [...notFound, ...ambiguous]
                      .map((e) => e.input)
                      .join("\n") + "\n",
                    "text/plain",
                  )
                }
              >
                Download
              </button>
            </div>
          </div>
          {ambiguous.length > 0 ? (
            <p className={styles.unresolvedNote}>
              {ambiguous.length} input
              {ambiguous.length === 1 ? "" : "s"} matched a synonym shared
              by multiple genes and weren&rsquo;t auto-resolved — search
              the catalog by the canonical symbol instead.
            </p>
          ) : null}
          <ul className={styles.tokenList}>
            {notFound.map((e, i) => (
              <li key={`nf-${i}`} className={styles.token}>
                {e.input}
              </li>
            ))}
            {ambiguous.map((e, i) => (
              <li
                key={`amb-${i}`}
                className={`${styles.token} ${styles.tokenAmbiguous}`}
                title="Synonym maps to multiple genes"
              >
                {e.input}
              </li>
            ))}
          </ul>
        </div>
      ) : null}
    </>
  );
}
