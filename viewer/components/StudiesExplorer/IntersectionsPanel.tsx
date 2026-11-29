"use client";

import { useState } from "react";
import { shortCitation, type StudyArm } from "../../lib/surface-proteomics";
import { HoverTip } from "../surfaceome/_shared/HoverTip";
import { describeCombo, PAGE, UPSET_ROWS, type ComboRow, type Mode, type Protein } from "./types";
import styles from "./StudiesExplorer.module.css";

export function IntersectionsPanel({
  arms,
  selected,
  proteins,
  combos,
  mode,
  setMode,
  setLimit,
  label,
}: {
  arms: StudyArm[];
  selected: number[];
  proteins: Protein[];
  combos: ComboRow[];
  mode: Mode;
  setMode: (m: Mode) => void;
  setLimit: (n: number) => void;
  label: (i: number) => string;
}) {
  const [showAllCombos, setShowAllCombos] = useState(false);
  const maxCombo = combos[0]?.n ?? 1;
  const visibleCombos = showAllCombos ? combos : combos.slice(0, UPSET_ROWS);

  return (
    <div className={styles.upset}>
      <h3 className={styles.subTitle}>Intersections</h3>
      <p className={styles.sub}>
        Each row is one exact combination of the selected datasets: proteins found in the
        filled ones and in none of the others, largest group first. Click a row to list those
        proteins below.
      </p>
      <p className={styles.totals}>
        Totals:{" "}
        {selected.map((i, k) => (
          <span key={i}>
            {k ? " · " : ""}
            <strong>{label(i)}</strong> {arms[i].n_proteins.toLocaleString("en-US")}
          </span>
        ))}
        . Each dataset&apos;s total is the sum of the rows its dot is filled in.
      </p>
      <div className={styles.tableScroll}>
        <table className={`${styles.table} ${styles.upsetTable}`}>
          <thead>
            <tr>
              {selected.map((i) => (
                <th key={i} className={styles.center}>
                  <HoverTip tip={`${shortCitation(arms[i])}: ${arms[i].name}`}>{label(i)}</HoverTip>
                </th>
              ))}
              <th>Found in</th>
              <th>Proteins</th>
              <th className={styles.num}>Canonical + Likely</th>
            </tr>
          </thead>
          <tbody>
            {visibleCombos.map((c) => {
              const active = mode === `c:${c.key}`;
              const pick = () => {
                setMode(active ? "any" : `c:${c.key}`);
                setLimit(PAGE);
              };
              return (
                <tr key={c.key} className={`${styles.upsetRow} ${active ? styles.selectedRow : ""}`} onClick={pick}>
                  {selected.map((i) => (
                    <td key={i} className={styles.center}>
                      <span className={c.members.has(i) ? styles.memberOn : styles.memberOff} />
                    </td>
                  ))}
                  <td className={styles.comboText}>{describeCombo(c.members, selected, label)}</td>
                  <td className={styles.upsetBarCell}>
                    <button
                      type="button"
                      className={styles.upsetButton}
                      aria-pressed={active}
                      onClick={(e) => {
                        e.stopPropagation();
                        pick();
                      }}
                    >
                      <span className={styles.upsetBar} style={{ width: `${Math.max(1, (c.n / maxCombo) * 100)}%` }} />
                      <span className={styles.upsetNum}>{c.n.toLocaleString("en-US")}</span>
                    </button>
                  </td>
                  <td className={styles.num}>{c.nShort.toLocaleString("en-US")}</td>
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>
      {combos.length > UPSET_ROWS ? (
        <button type="button" className={styles.linkButton} onClick={() => setShowAllCombos((v) => !v)}>
          {showAllCombos ? "show fewer" : `show all ${combos.length} intersections`}
        </button>
      ) : null}
      <details className={styles.pairwise}>
        <summary>Pairwise overlap</summary>
        <OverlapMatrix arms={arms} selected={selected} proteins={proteins} label={label} />
      </details>
    </div>
  );
}

function OverlapMatrix({
  arms,
  selected,
  proteins,
  label,
}: {
  arms: StudyArm[];
  selected: number[];
  proteins: Protein[];
  label: (i: number) => string;
}) {
  const n = selected.length;
  const shared: number[][] = Array.from({ length: n }, () => Array(n).fill(0));
  for (const p of proteins) {
    for (let a = 0; a < n; a++) {
      if (!p.arms.has(selected[a])) continue;
      for (let b = 0; b < n; b++) if (p.arms.has(selected[b])) shared[a][b] += 1;
    }
  }
  return (
    <div className={styles.tableScroll}>
      <table className={`${styles.table} ${styles.matrix}`}>
        <caption className={styles.sub}>
          Proteins shared by each pair, with the Jaccard index (shared ÷ combined) in brackets. The
          diagonal is each study&apos;s total.
        </caption>
        <thead>
          <tr>
            <th />
            {selected.map((i) => (
              <th key={i} className={styles.num}>
                <HoverTip tip={`${shortCitation(arms[i])}: ${arms[i].name}`}>{label(i)}</HoverTip>
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {selected.map((i, a) => (
            <tr key={i}>
              <th scope="row">
                {label(i)} <span className={styles.sub}>{shortCitation(arms[i])}</span>
              </th>
              {selected.map((j, b) => {
                const union = shared[a][a] + shared[b][b] - shared[a][b];
                return (
                  <td key={j} className={styles.num}>
                    {shared[a][b].toLocaleString("en-US")}
                    {a !== b && union > 0 ? (
                      <span className={styles.sub}> ({(shared[a][b] / union).toFixed(2)})</span>
                    ) : null}
                  </td>
                );
              })}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
