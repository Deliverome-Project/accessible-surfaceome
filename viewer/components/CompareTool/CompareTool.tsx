"use client";

import { useMemo, useRef, useState } from "react";
import type { CatalogRow } from "../../lib/surfaceome";
import {
  buildIndex,
  resolveList,
  type ResolvedEntry,
} from "../../lib/compare-match";
import {
  computeCompareStats,
  SONNET_IDX,
} from "../../lib/compare-stats";
import { DD_BOOL_FIELDS, DD_ENUM_FIELDS } from "../../lib/deep-dive-fields";
import { buildTsv, downloadTextFile, type TsvCell } from "../../lib/tsv";
import { CompareEnrichmentSections, Stat } from "./CompareEnrichment";
import styles from "./CompareTool.module.css";

/** Export text for a deep-dive facet value; multi-valued facets (surface
 *  methods) join with "; " so a CSV cell stays one field. */
function ddValueText(v: unknown): string {
  if (Array.isArray(v)) return v.join("; ");
  return typeof v === "string" ? v : "";
}

const EXAMPLE_LIST = "EGFR, ERBB2, SRC, CD81, GPR75, P12931, FOObarFAKE";

interface CompareToolProps {
  rows: CatalogRow[];
  nRows: number;
  nWithDeepDive: number;
}

export function CompareTool({ rows, nRows, nWithDeepDive }: CompareToolProps) {
  const [text, setText] = useState("");
  const [submitted, setSubmitted] = useState<string | null>(null);
  const [copied, setCopied] = useState(false);
  const fileRef = useRef<HTMLInputElement | null>(null);

  const index = useMemo(() => buildIndex(rows), [rows]);

  const result = useMemo(
    () => (submitted ? resolveList(submitted, index) : null),
    [submitted, index],
  );

  const matchedEntries = useMemo(
    () => (result ? result.entries.filter((e) => e.row) : []),
    [result],
  );
  const notFound = useMemo(
    () => (result ? result.entries.filter((e) => e.matchedBy === "none") : []),
    [result],
  );
  const ambiguous = useMemo(
    () =>
      result ? result.entries.filter((e) => e.matchedBy === "ambiguous") : [],
    [result],
  );

  // Unique genes — two tokens (a symbol and its accession) can resolve to
  // the same row; dedupe so a gene isn't counted twice in the stats.
  const uniqueMatchedRows = useMemo(() => {
    const seen = new Set<string>();
    const out: CatalogRow[] = [];
    for (const e of matchedEntries) {
      const r = e.row;
      if (!r) continue;
      const k = r.uniprot || r.symbol;
      if (seen.has(k)) continue;
      seen.add(k);
      out.push(r);
    }
    return out;
  }, [matchedEntries]);

  const stats = useMemo(
    () => (result ? computeCompareStats(rows, uniqueMatchedRows) : null),
    [result, rows, uniqueMatchedRows],
  );

  function runCompare() {
    setSubmitted(text);
  }

  function loadExample() {
    setText(EXAMPLE_LIST);
    setSubmitted(EXAMPLE_LIST);
  }

  function clearAll() {
    setText("");
    setSubmitted(null);
    if (fileRef.current) fileRef.current.value = "";
  }

  function onFile(e: React.ChangeEvent<HTMLInputElement>) {
    const file = e.target.files?.[0];
    if (!file) return;
    const reader = new FileReader();
    reader.onload = () => {
      const content = String(reader.result ?? "");
      setText(content);
      setSubmitted(content);
    };
    reader.readAsText(file);
  }

  function copyNotFound() {
    const lines = [...notFound, ...ambiguous].map((e) => e.input).join("\n");
    if (typeof navigator !== "undefined" && navigator.clipboard) {
      navigator.clipboard.writeText(lines).then(
        () => {
          setCopied(true);
          setTimeout(() => setCopied(false), 1800);
        },
        () => undefined,
      );
    }
  }

  function downloadMatches() {
    if (matchedEntries.length === 0) return;
    downloadTextFile(
      `surfaceome-compare-${uniqueMatchedRows.length}-genes.tsv`,
      buildCompareTsv(matchedEntries),
    );
  }

  function downloadAll() {
    if (!result) return;
    // First input token per matched gene (a gene can be hit by both its
    // symbol and accession; the TSV flags the gene once).
    const matched = new Map<string, { input: string; matchedBy: string }>();
    for (const e of matchedEntries) {
      if (e.row && !matched.has(e.row.symbol)) {
        matched.set(e.row.symbol, { input: e.input, matchedBy: e.matchedBy });
      }
    }
    downloadTextFile(
      `surfaceome-all-${rows.length}-genes.tsv`,
      buildFullCatalogTsv(rows, matched),
    );
  }

  const uploadedCount = result ? result.entries.length : 0;
  // Inputs that matched a gene already counted under a different
  // identifier (e.g. a UniProt accession + its gene symbol both pasted).
  // Surfaced so "uploaded" reconciles with "matched genes" + not-found.
  const redundantMatches = matchedEntries.length - uniqueMatchedRows.length;

  return (
    <div className={styles.wrap}>
      {/* ---- Input ------------------------------------------------- */}
      <div className={styles.inputCard}>
        <label htmlFor="compare-input" className={styles.inputLabel}>
          Paste gene symbols or UniProt accessions
          <span className={styles.inputHint}>
            One per line, or separated by commas / spaces / tabs. Old
            (previous) gene symbols are matched too.
          </span>
        </label>
        <textarea
          id="compare-input"
          className={styles.textarea}
          value={text}
          onChange={(e) => setText(e.target.value)}
          rows={6}
          spellCheck={false}
          placeholder={"EGFR\nERBB2\nCD81\nP12931"}
        />
        <div className={styles.inputActions}>
          <button
            type="button"
            className={styles.primaryBtn}
            onClick={runCompare}
            disabled={text.trim().length === 0}
          >
            Compare
          </button>
          <label className={styles.fileBtn}>
            Upload file
            <input
              ref={fileRef}
              type="file"
              accept=".csv,.txt,.tsv"
              onChange={onFile}
              className={styles.fileInput}
            />
          </label>
          <button type="button" className={styles.ghostBtn} onClick={loadExample}>
            Try an example
          </button>
          {submitted ? (
            <button type="button" className={styles.ghostBtn} onClick={clearAll}>
              Clear
            </button>
          ) : null}
          <span className={styles.universeNote}>
            Compared against {nRows.toLocaleString()} genes. Your list stays
            in your browser.
          </span>
        </div>
      </div>

      {result && stats ? (
        <>
          {/* ---- Summary ------------------------------------------- */}
          <div className={styles.summary}>
            <div className={styles.coverageRow}>
              <Stat label="Uploaded" value={uploadedCount} />
              <Stat label="Matched genes" value={uniqueMatchedRows.length} />
              <Stat
                label="Not found"
                value={notFound.length}
                tone={notFound.length > 0 ? "warn" : undefined}
              />
              {ambiguous.length > 0 ? (
                <Stat label="Ambiguous" value={ambiguous.length} tone="warn" />
              ) : null}
              {redundantMatches > 0 ? (
                <Stat label="Same gene, other ID" value={redundantMatches} />
              ) : null}
              {result.duplicateCount > 0 ? (
                <Stat
                  label="Duplicates collapsed"
                  value={result.duplicateCount}
                />
              ) : null}
            </div>

            {/* Downloads — per-gene detail lives in the TSVs. "Matched"
                is your list; "All genes" is the whole catalog with your
                list flagged (in_user_list) + DB votes / triage / deep-dive
                filters as columns, for an offline deeper dive. */}
            <div className={styles.downloadRow}>
              <span className={styles.downloadMeta}>
                Download as TSV — DB votes, triage call &amp; deep-dive filters
                per gene, your list flagged, for offline analysis →
              </span>
              {matchedEntries.length > 0 ? (
                <button
                  type="button"
                  className={styles.primaryBtn}
                  onClick={downloadMatches}
                >
                  Matched ({uniqueMatchedRows.length}) ↓
                </button>
              ) : null}
              <button
                type="button"
                className={styles.ghostBtn}
                onClick={downloadAll}
              >
                All {nRows.toLocaleString()} genes ↓
              </button>
            </div>
            {matchedEntries.length === 0 ? (
              <p className={styles.emptyMatched}>
                None of your inputs matched a gene in the catalog.
              </p>
            ) : null}
          </div>

          <CompareEnrichmentSections
            stats={stats}
            nRows={nRows}
            uniqueMatchedCount={uniqueMatchedRows.length}
            notFound={notFound}
            ambiguous={ambiguous}
            copied={copied}
            onCopyNotFound={copyNotFound}
          />
        </>
      ) : (
        <p className={styles.placeholder}>
          Paste a list above and hit <strong>Compare</strong> to see which
          source databases, triage calls, and deep-dive filters are enriched
          in your set — and download a per-protein TSV.{" "}
          {nWithDeepDive.toLocaleString()} of the {nRows.toLocaleString()}{" "}
          catalog genes have a deep-dive record.
        </p>
      )}
    </div>
  );
}

/**
 * TSV of the matched genes — one row per matched input token, with the
 * DB votes, triage call, deep-dive flag, and the 21 DeepDiveFilters
 * (blank when the gene wasn't deep-dived).
 */
function buildCompareTsv(entries: ResolvedEntry[]): string {
  const headers = [
    "input",
    "matched_by",
    "matched_symbol",
    "uniprot_acc",
    "n_sources",
    "db_uniprot",
    "db_go",
    "db_surfy",
    "db_cspa",
    "db_hpa",
    "triage_verdict",
    "triage_reason",
    "deep_dive",
    ...DD_ENUM_FIELDS.map((f) => f.key),
    ...DD_BOOL_FIELDS.map((f) => f.key),
  ];
  const body: TsvCell[][] = entries.map((e) => {
    const r = e.row;
    const triage = r?.triage_by_model[SONNET_IDX];
    const ddf = r?.deep_dive ? r.deep_dive_filters : undefined;
    return [
      e.input,
      e.matchedBy,
      r?.symbol ?? "",
      r?.uniprot ?? "",
      r ? r.n_sources : "",
      r ? r.db.uniprot : "",
      r ? r.db.go : "",
      r ? r.db.surfy : "",
      r ? r.db.cspa : "",
      r ? r.db.hpa : "",
      triage?.verdict ?? "",
      triage?.reason ?? "",
      r ? (r.deep_dive ? 1 : 0) : "",
      ...DD_ENUM_FIELDS.map((f) =>
        ddf ? ddValueText(ddf[f.key]) : "",
      ),
      ...DD_BOOL_FIELDS.map((f) => {
        if (!ddf) return "";
        const v = ddf[f.key] as boolean | undefined;
        return typeof v === "boolean" ? (v ? 1 : 0) : "";
      }),
    ];
  });
  return buildTsv(headers, body);
}

/**
 * Full-catalog TSV — EVERY gene, with the user's list flagged
 * (`in_user_list` yes/no + which input matched it), the 5 DB votes and
 * deep-dive booleans as yes/no, and triage call + deep-dive enum values
 * as columns. Lets the reader pivot the whole genome against their list
 * offline. Deep-dive columns are blank for non-deep-dived genes.
 */
function buildFullCatalogTsv(
  rows: CatalogRow[],
  matched: Map<string, { input: string; matchedBy: string }>,
): string {
  const yn = (b: boolean) => (b ? "yes" : "no");
  const headers = [
    "symbol",
    "uniprot",
    "in_user_list",
    "matched_input",
    "matched_by",
    "n_sources",
    "db_uniprot",
    "db_go",
    "db_surfy",
    "db_cspa",
    "db_hpa",
    "triage_verdict",
    "triage_reason",
    "deep_dive",
    ...DD_ENUM_FIELDS.map((f) => f.key),
    ...DD_BOOL_FIELDS.map((f) => f.key),
  ];
  const body: TsvCell[][] = rows.map((r) => {
    const m = matched.get(r.symbol);
    const triage = r.triage_by_model[SONNET_IDX];
    const ddf = r.deep_dive ? r.deep_dive_filters : undefined;
    return [
      r.symbol,
      r.uniprot,
      yn(Boolean(m)),
      m?.input ?? "",
      m?.matchedBy ?? "",
      r.n_sources,
      yn(Boolean(r.db.uniprot)),
      yn(Boolean(r.db.go)),
      yn(Boolean(r.db.surfy)),
      yn(Boolean(r.db.cspa)),
      yn(Boolean(r.db.hpa)),
      triage?.verdict ?? "",
      triage?.reason ?? "",
      yn(r.deep_dive),
      ...DD_ENUM_FIELDS.map((f) =>
        ddf ? ddValueText(ddf[f.key]) : "",
      ),
      ...DD_BOOL_FIELDS.map((f) => {
        if (!ddf) return "";
        const v = ddf[f.key] as boolean | undefined;
        return typeof v === "boolean" ? yn(v) : "";
      }),
    ];
  });
  return buildTsv(headers, body);
}
