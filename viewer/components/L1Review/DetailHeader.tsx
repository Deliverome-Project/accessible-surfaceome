"use client";

import {
  l1MemberRoleLabel,
  l1OrderedProteinLabel,
  type L1IndexMember,
} from "../../lib/l1-design";
import type { LibraryTopologyRow } from "../../lib/structure-viewer-types";
import { memberPickCount } from "./helpers";
import styles from "./L1Review.module.css";

export function DetailHeader({
  current,
  siblings,
  topoFor,
  pos,
  visibleLength,
  go,
  onSelect,
}: {
  current: L1IndexMember;
  siblings: L1IndexMember[];
  topoFor: (m: { design_id: string | null; ordered_length_aa: number | null }) => LibraryTopologyRow | null;
  pos: number;
  visibleLength: number;
  go: (delta: number) => void;
  onSelect: (m: L1IndexMember) => void;
}) {
  const pickCount = memberPickCount(current);
  const showNav = visibleLength > 1;
  const spLabel = current.species
    ? current.species.charAt(0).toUpperCase() + current.species.slice(1)
    : "";
  const setLabel =
    current.candidate_set && current.candidate_set !== "library_reference"
      ? current.candidate_set.replace(/_/g, " ")
      : "";
  const originLabel = [spLabel, setLabel].filter(Boolean).join(" ");

  return (
    <div className={showNav ? styles.detailHead : `${styles.detailHead} ${styles.detailHeadSingle}`}>
      {showNav ? (
        <button type="button" onClick={() => go(-1)} aria-label="Previous member" title="Previous member (←)">
          <svg width="14" height="14" viewBox="0 0 16 16" fill="none" aria-hidden="true">
            <path d="M10 3.5L5.5 8L10 12.5" stroke="currentColor" strokeWidth="1.6" strokeLinecap="round" strokeLinejoin="round" />
          </svg>
        </button>
      ) : null}
      <div>
        <h2 className={styles.h2}>
          <a
            className={styles.geneLink}
            href={`/${encodeURIComponent(current.gene_symbol)}`}
            target="_blank"
            rel="noreferrer"
            title={`Open ${current.gene_symbol} in the main Surfaceome viewer`}
          >
            {current.gene_symbol}
          </a>
          {current.variant_label ? (
            <>
              {" "}
              <span
                className={styles.badge}
                title="Curated ectodomain truncation construct"
              >
                {current.variant_label}
              </span>
            </>
          ) : null}
          {pickCount > 1 ? (
            <>
              {" "}
              <span
                className={styles.badge}
                title={`${pickCount} ordered tagged constructs (picks) for this protein`}
              >
                {pickCount} constructs
              </span>
            </>
          ) : null}
        </h2>
        <p className={styles.muted}>
          {originLabel}
          {originLabel ? " · " : ""}{current.rung} · {current.membrane_class}
          {current.n_tm != null ? ` · ${current.n_tm} TM` : ""}
          {current.ordered_length_aa ? ` · ${current.ordered_length_aa} aa` : ""}
          {pos >= 0 ? (
            showNav ? ` · ${pos + 1} of ${visibleLength} in this view (← → keys)` : null
          ) : (
            <>
              {" "}
              · <span className={styles.badge}>not in the current filter</span>
            </>
          )}
        </p>
        {siblings.length > 1 ? (
          <div className={styles.detailTabs} role="group" aria-label={`${current.gene_symbol} forms`}>
            {siblings.map((m) => {
              const on = m.member_id === current.member_id;
              const subLabel =
                m.candidate_set === "giant_truncation" && m.variant_label
                  ? "Ectodomain truncation"
                  : l1OrderedProteinLabel(topoFor(m));
              return (
                <button
                  key={m.member_id}
                  type="button"
                  aria-pressed={on}
                  className={on ? styles.memberTabOn : styles.memberTab}
                  title={`${m.member_id}${m.variant_label ? ` · ${m.variant_label}` : ""}${m.ordered_length_aa ? ` · ${m.ordered_length_aa} aa` : ""} · its own numbering`}
                  onClick={() => onSelect(m)}
                >
                  {l1MemberRoleLabel(m)}
                  {subLabel ? <span className={styles.chipSub}>{subLabel}</span> : null}
                  {m.ordered_length_aa ? <span className={styles.mono}>{m.ordered_length_aa} aa</span> : null}
                </button>
              );
            })}
          </div>
        ) : null}
      </div>
      {showNav ? (
        <button type="button" onClick={() => go(1)} aria-label="Next member" title="Next member (→)">
          <svg width="14" height="14" viewBox="0 0 16 16" fill="none" aria-hidden="true">
            <path d="M6 3.5L10.5 8L6 12.5" stroke="currentColor" strokeWidth="1.6" strokeLinecap="round" strokeLinejoin="round" />
          </svg>
        </button>
      ) : null}
    </div>
  );
}
