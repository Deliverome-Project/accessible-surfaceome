"use client";

import Link from "next/link";
import type { ReactNode } from "react";
import {
  formatQuant,
  formatStudyPct,
  ordinalPct,
  shortCitation,
  type StudyArm,
} from "../../lib/surface-proteomics";
import { HoverTip } from "../surfaceome/_shared/HoverTip";
import { InfoTip } from "../InfoTip/InfoTip";
import { tooltips } from "../../lib/tooltips";
import { SortableHeader } from "../surfaceome/_shared/SortableHeader";
import type { SortDir } from "../surfaceome/_shared/useTableSort";
import { TierPill } from "./TierPill";
import { Bar, PrefCell } from "./StudyBadges";
import { PAGE, type Protein, type ProteinSort } from "./types";
import styles from "./StudiesExplorer.module.css";

interface ProteinResultsTableProps {
  arms: StudyArm[];
  selected: number[];
  countedCount: number;
  shown: readonly Protein[];
  limit: number;
  setLimit: (fn: (l: number) => number) => void;
  single: boolean;
  wide: boolean;
  label: (i: number) => string;
  sortKey: ProteinSort | null;
  sortDir: SortDir;
  onSort: (k: ProteinSort) => void;
  ariaSort: (k: ProteinSort) => "ascending" | "descending" | "none";
}

export function ProteinResultsTable({
  arms,
  selected,
  countedCount,
  shown,
  limit,
  setLimit,
  single,
  wide,
  label,
  sortKey,
  sortDir,
  onSort,
  ariaSort,
}: ProteinResultsTableProps) {
  const pHeader = (k: ProteinSort, text: string, num = false, info?: ReactNode) => (
    <th aria-sort={ariaSort(k)} className={num ? styles.num : undefined}>
      <span className={styles.headWithTip}>
        <SortableHeader k={k} active={sortKey === k} direction={sortDir} onSort={onSort}>
          {text}
        </SortableHeader>
        {info ? (
          <InfoTip wide align="end" label={`About ${text}`}>
            {info}
          </InfoTip>
        ) : null}
      </span>
    </th>
  );

  return (
    <>
      <div className={styles.tableScroll}>
        <table className={styles.table}>
          <thead>
            <tr>
              {pHeader("protein", "Protein")}
              {pHeader("name", "Name")}
              {pHeader("votes", "DB votes", true, tooltips.db_votes)}
              {pHeader("tier", "Surfaceome tier")}
              {pHeader("counted", `% of studies (of ${countedCount})`)}
              {pHeader(
                "pref",
                "Surface pref.",
                false,
                <>
                  How much higher the protein ranks in surface preps than in two backgrounds,
                  in percentile points. It averages two comparisons: its median percentile in
                  the counted surface datasets minus (1) its percentile in the ProCan whole
                  proteome (949 cancer cell lines,{" "}
                  <a href="https://pubmed.ncbi.nlm.nih.gov/35839778/" target="_blank" rel="noreferrer">
                    PMID 35839778
                  </a>
                  ) and (2) its median percentile in our membrane-fraction datasets. +10 or more
                  (green) is surface-enriched; −10 or less (yellow) looks like intracellular
                  carryover. Hover a value for both comparisons. Blank: quantified in fewer than
                  5 counted datasets.
                </>,
              )}
              {single && arms[selected[0]].quant_unit
                ? pHeader("amount", `Amount here (${arms[selected[0]].quant_unit})`)
                : null}
              {!single && !wide
                ? selected.map((i) => (
                    <th key={i} className={styles.center}>
                      <HoverTip tip={`${shortCitation(arms[i])}: ${arms[i].name}`}>{label(i)}</HoverTip>
                    </th>
                  ))
                : null}
            </tr>
          </thead>
          <tbody>
            {shown.slice(0, limit).map((p) => (
              <tr key={p.acc}>
                <td>
                  {p.deep && p.symbol ? (
                    <Link href={`/${p.symbol}/`} prefetch={false} className={styles.protein}>
                      {p.symbol}
                    </Link>
                  ) : (
                    <a
                      href={`https://www.uniprot.org/uniprotkb/${p.acc}/entry`}
                      target="_blank"
                      rel="noreferrer"
                      className={styles.noPage}
                      aria-label={`${p.symbol || p.acc}: not deep-dived; opens UniProt ${p.acc}`}
                    >
                      {p.symbol || p.acc}
                    </a>
                  )}
                </td>
                <td className={styles.nameCell}>{p.name || "—"}</td>
                <td className={styles.num}>{p.votes ?? "—"}</td>
                <td>
                  <TierPill tier={p.tier} />
                </td>
                <td
                  className={styles.countedCell}
                  title={`${p.nCounted} of ${countedCount} counted publications (${formatStudyPct(p.nCounted, countedCount)})`}
                >
                  <span className={styles.countedNum}>
                    {formatStudyPct(p.nCounted, countedCount)}
                  </span>
                  <Bar value={p.nCounted / Math.max(1, countedCount)} />
                </td>
                {/* Left-aligned like Proteins: the cell is a widget, not a bare
                    number, so a right-aligned header would sit well left of it. */}
                <td className={styles.countCell}>
                  <PrefCell pref={p.pref} raw={p.prefRaw} />
                </td>
                {single && arms[selected[0]].quant_unit ? (
                  <td className={styles.countedCell}>
                    {p.q ? (
                      <>
                        <span className={styles.amountNum}>{formatQuant(p.q[0])}</span>
                        <span className={styles.sub}> {ordinalPct(p.q[1])}</span>
                      </>
                    ) : (
                      <span className={styles.sub}>—</span>
                    )}
                  </td>
                ) : null}
                {!single && !wide
                  ? selected.map((i) => (
                      <td key={i} className={styles.center}>
                        <span className={p.arms.has(i) ? styles.memberOn : styles.memberOff} />
                      </td>
                    ))
                  : null}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      {shown.length > limit ? (
        <button type="button" className={styles.linkButton} onClick={() => setLimit((l) => l + PAGE * 5)}>
          Show more ({(shown.length - limit).toLocaleString("en-US")} remaining)
        </button>
      ) : null}
    </>
  );
}
