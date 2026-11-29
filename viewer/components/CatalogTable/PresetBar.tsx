"use client";

import type { Dispatch, SetStateAction } from "react";
import type { CatalogRow } from "../../lib/surfaceome";
import {
  DEEP_DIVE_ONLY_NOTE,
  INDUCTION_SUBS,
  LOW_LIT_PAPERS_MAX,
  PRESETS,
  isLowLiteratureSurface,
  type InductionSubKey,
  type PresetKey,
} from "../../lib/catalog-presets";
import { InfoTip } from "../InfoTip/InfoTip";
import styles from "./CatalogTable.module.css";

export function PresetBar({
  rows,
  presetKeys,
  setPresetKeys,
  inductionSubs,
  setInductionSubs,
  lowLitSurfy,
  setLowLitSurfy,
}: {
  rows: CatalogRow[];
  presetKeys: Set<PresetKey>;
  setPresetKeys: Dispatch<SetStateAction<Set<PresetKey>>>;
  inductionSubs: Set<InductionSubKey>;
  setInductionSubs: Dispatch<SetStateAction<Set<InductionSubKey>>>;
  lowLitSurfy: boolean;
  setLowLitSurfy: Dispatch<SetStateAction<boolean>>;
}) {
  const lowLitCount = rows.reduce(
    (n, r) =>
      r.deep_dive_filters &&
      (r.low_lit_uniprot ?? isLowLiteratureSurface(r.deep_dive_filters, r.db.uniprot === 1))
        ? n + 1
        : n,
    0,
  );

  return (
    <div className={styles.presetBar} role="tablist" aria-label="Catalog presets">
      <div className={styles.presetLabelGroup}>
        <span className={`label-mono ${styles.presetBarLabel}`}>Curated lists</span>
        <InfoTip label="About catalog preset lists" wide>
          <p>
            <strong>Curated shortlists</strong> over the deep-dive cohort. Canonical is the
            strictest tier, Likely is broader, Cell-state induced and Cell-type restricted are
            sub-buckets of Likely.
          </p>
          <p>
            <em>{DEEP_DIVE_ONLY_NOTE}</em> The count badge on each chip is the population that
            survives the predicate alone — refine further with the existing search and facet chips
            below.
          </p>
          <p>
            See the{" "}
            <a href="/api/#presets" className={styles.tooltipLink}>
              full filter definitions on the API page →
            </a>
          </p>
        </InfoTip>
      </div>
      {PRESETS.filter((p) => p.key !== "all").map((p) => {
        const count =
          p.key === "all"
            ? rows.length
            : rows.reduce(
                (n, r) => (r.deep_dive_filters && p.predicate(r.deep_dive_filters) ? n + 1 : n),
                0,
              );
        const on = p.key === "all" ? presetKeys.size === 0 : presetKeys.has(p.key);
        return (
          <span key={p.key} className={styles.presetChipWrap}>
            <button
              type="button"
              role="tab"
              aria-selected={on}
              aria-pressed={p.key === "all" ? undefined : on}
              className={`${styles.presetChip} ${on ? styles.presetChipOn : ""}`}
              data-track={`Preset: ${p.label}`}
              onClick={() => {
                if (p.key === "all") {
                  setPresetKeys(new Set());
                  setInductionSubs(new Set());
                  return;
                }
                const next = new Set(presetKeys);
                if (next.has(p.key)) next.delete(p.key);
                else next.add(p.key);
                setPresetKeys(next);
                if (!next.has("induced")) setInductionSubs(new Set());
              }}
            >
              {p.label}
              <span className={styles.presetCount}>{count.toLocaleString()}</span>
            </button>
            {p.key !== "all" ? (
              <InfoTip label={`About the ${p.label} preset`} wide>
                <p>{p.description}</p>
                <p>
                  <em>{DEEP_DIVE_ONLY_NOTE}</em>
                </p>
                <p>
                  See the{" "}
                  <a href="/api/#presets" className={styles.tooltipLink}>
                    exact {p.label} gate definition on the API page →
                  </a>
                </p>
              </InfoTip>
            ) : null}
          </span>
        );
      })}
      <span className={styles.presetChipWrap}>
        <button
          type="button"
          role="tab"
          aria-selected={lowLitSurfy}
          className={`${styles.presetChip} ${lowLitSurfy ? styles.presetChipOn : ""}`}
          data-track="Preset: Low-lit + UniProt"
          onClick={() => setLowLitSurfy(!lowLitSurfy)}
        >
          Low-lit + UniProt
          <span className={styles.presetCount}>{lowLitCount.toLocaleString()}</span>
        </button>
        <InfoTip align="end" label="About the Low-lit + UniProt list" wide>
          <p>
            Non-canonical genes with a thin discovery corpus (&lt; {LOW_LIT_PAPERS_MAX} papers
            found) that UniProt nonetheless annotates as cell-surface. These are under-studied
            surface candidates — the deep dive likely couldn&apos;t reach a confident call for lack
            of literature, not because the protein is intracellular. Good re-dive targets. (UniProt
            is the surface database used here because it outperformed the others on our
            gold-standard positive controls.)
          </p>
          <p>
            <em>{DEEP_DIVE_ONLY_NOTE}</em>
          </p>
        </InfoTip>
      </span>
      {presetKeys.has("induced") ? (
        <div className={styles.presetSubBar}>
          <span className={`label-mono ${styles.presetSubLabel}`}>by trigger:</span>
          {INDUCTION_SUBS.map((s) => {
            const count = rows.reduce(
              (n, r) =>
                r.deep_dive_filters &&
                PRESETS.find((p) => p.key === "induced")!.predicate(r.deep_dive_filters) &&
                s.predicate(r.deep_dive_filters)
                  ? n + 1
                  : n,
              0,
            );
            const on = inductionSubs.has(s.key);
            return (
              <span key={s.key} className={styles.presetChipWrap}>
                <button
                  type="button"
                  role="tab"
                  aria-selected={on}
                  aria-pressed={on}
                  className={`${styles.presetChip} ${styles.presetSubChip} ${on ? styles.presetChipOn : ""}`}
                  data-track={`Preset: Cell-state induced / ${s.label}`}
                  onClick={() =>
                    setInductionSubs((cur) => {
                      const next = new Set(cur);
                      if (next.has(s.key)) next.delete(s.key);
                      else next.add(s.key);
                      return next;
                    })
                  }
                >
                  {s.label}
                  <span className={styles.presetCount}>{count.toLocaleString()}</span>
                </button>
                <InfoTip label={`About the ${s.label} trigger sub-bucket`} wide>
                  <p>{s.description}</p>
                </InfoTip>
              </span>
            );
          })}
        </div>
      ) : null}
    </div>
  );
}
