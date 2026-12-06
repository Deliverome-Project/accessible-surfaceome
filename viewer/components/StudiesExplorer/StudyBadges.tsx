"use client";

import type { ReactNode } from "react";
import {
  OVERLAP_ALLOWANCE_PTS,
  OVERLAP_SCREEN,
  PREF_LABEL,
  RAW_FLAG_LABEL,
  ordinalPct,
  repositoryUrl,
  screenScore,
  surfacePreference,
  type PresenceEntry,
  type StudyArm,
} from "../../lib/surface-proteomics";
import { HoverTip } from "../surfaceome/_shared/HoverTip";
import { InfoTip } from "../InfoTip/InfoTip";
import { pct } from "./types";
import styles from "./StudiesExplorer.module.css";

export function Bar({ value, inline = false }: { value: number; inline?: boolean }) {
  return (
    <span className={inline ? `${styles.bar} ${styles.barInline}` : styles.bar} aria-hidden="true">
      <span style={{ width: `${Math.max(2, value * 100)}%` }} />
    </span>
  );
}

/** The screen score (share of the amount, or of the list) with a tick at the bar
 *  an intact-cell arm must reach. */
export function OverlapBar({ arm }: { arm: StudyArm }) {
  const { value, cutoff, basis } = screenScore(arm);
  const intact = arm.method_class === "intact_cell";
  const status = arm.status;
  if (value == null) return <span className={styles.sub}>—</span>;
  const byAmount = basis === "abundance";
  const byAuroc = Boolean(arm.auroc_rescued && arm.abundance_auroc != null);
  const rescueBar = arm.auroc_rescue_cutoff ?? 0.56;
  // Color follows the review outcome, not the raw number: a provisional
  // arm inside the 2-point allowance is counted (light teal), and a
  // pre-filtered list below its raised bar is high background (amber).
  const counted = status === "core" || status === "provisional";
  // A table pre-filtered by surface annotation has an inflated overlap by
  // construction, so it is drawn neutral rather than as a pass.
  const tone = !intact || status === "annotation_selected" || status === "perturbed"
    ? styles.na
    : status === "below_screen"
      ? styles.fail
      : counted && value < cutoff
        ? styles.near
        : value >= cutoff
          ? styles.pass
          : styles.fail;
  return (
    <HoverTip
      tip={
        byAmount
          ? `${pct(value)} of this dataset's length-corrected protein amount is Canonical or Likely in our Surfaceome (${pct(arm.reference_overlap)} of its proteins). Datasets whose table reports amounts need at least ${pct(cutoff)} of their amount (the tick)${
              byAuroc
                ? `, or amounts that rank Canonical or Likely proteins first. This one ${status === "perturbed" ? "would count" : "counts"} that way: AUROC ${arm.abundance_auroc!.toFixed(2)}, at or above ${rescueBar.toFixed(2)}`
                : ""
            }.${status === "perturbed" ? " As another condition of its study, it is shown with the same score but never counted." : ""}`
          : `${pct(value)} of this dataset's proteins are Canonical or Likely in our Surfaceome${
              arm.abundance_auroc != null
                ? ` (within-dataset length-corrected ranking AUROC ${arm.abundance_auroc.toFixed(2)}; rescue bar ${rescueBar.toFixed(2)}${
                    arm.abundance_share != null ? `; ${pct(arm.abundance_share)} of length-corrected signal` : ""
                  })`
                : ""
            }${
              intact
                ? byAuroc
                  ? `. ${status === "perturbed" ? "Would count" : "Counted"} via the AUROC rescue (length-corrected signal ranks Canonical or Likely proteins above background, AUROC ${arm.abundance_auroc!.toFixed(2)} ≥ ${rescueBar.toFixed(2)})`
                  : `; intact-cell datasets pass at ${pct(OVERLAP_SCREEN)} of their proteins (the tick; Provisional within ${OVERLAP_ALLOWANCE_PTS} points below it) or, for quantitative tables, at within-dataset AUROC ≥ ${rescueBar.toFixed(2)}`
                : ""
            }.${status === "perturbed" ? " As another condition of its study, it is shown with the same score but never counted." : ""}`
      }
    >
      <span className={styles.overlap}>
        <span className={styles.overlapTrack}>
          <span
            className={`${styles.overlapFill} ${tone}`}
            style={{ width: `${Math.min(100, value * 100)}%` }}
          />
          <span className={styles.overlapTick} style={{ left: `${cutoff * 100}%` }} />
        </span>
        <span className={styles.overlapNum}>{pct(value)}</span>
        {byAmount ? (
          <span className={styles.overlapBasis}>amount</span>
        ) : byAuroc ? (
          <span className={styles.overlapBasis}>AUROC</span>
        ) : null}
      </span>
    </HoverTip>
  );
}

export function ChipGroup<T extends string>({
  label,
  info,
  options,
  labelOf,
  titleOf,
  countOf,
  value,
  onChange,
}: {
  label: string;
  info?: ReactNode;
  options: T[];
  labelOf: (v: T) => string;
  titleOf?: (v: T) => string;
  countOf: (v: T) => number;
  value: Set<T>;
  onChange: (v: Set<T>) => void;
}) {
  return (
    <fieldset className={styles.chips}>
      <legend className="label-mono">{label}</legend>
      {info ? (
        <InfoTip wide align="start" label={`About ${label}`}>
          {info}
        </InfoTip>
      ) : null}
      {options.map((o) => {
        const on = value.has(o);
        const chip = (
          <button
            key={o}
            type="button"
            className={styles.chip}
            data-on={on ? "true" : "false"}
            aria-pressed={on}
            onClick={() => {
              const next = new Set(value);
              if (on) next.delete(o);
              else next.add(o);
              onChange(next);
            }}
          >
            {labelOf(o)} <span className={styles.chipCount}>{countOf(o)}</span>
          </button>
        );
        const help = titleOf?.(o);
        return help ? (
          <HoverTip key={o} tip={help}>
            {chip}
          </HoverTip>
        ) : (
          chip
        );
      })}
    </fieldset>
  );
}

/** When a filter finds nothing in "In all" (or an intersection) but the protein is in
 *  some of the selected datasets, say so, so an empty table doesn't read as "not detected". */
export function OutsideModeHint({
  matches,
  total,
  onAny,
}: {
  matches: { symbol: string; acc: string; arms: Set<number> }[];
  total: number;
  onAny: () => void;
}) {
  if (!matches.length) return null;
  const first = matches[0];
  const name = first.symbol || first.acc;
  return (
    <p className={styles.filterHint}>
      {matches.length === 1
        ? `${name} is in ${first.arms.size} of the ${total} selected datasets, so it is not listed here.`
        : `${matches.length} matching proteins are in some of the selected datasets but not this set.`}{" "}
      <button type="button" className={styles.linkButton} onClick={onAny}>
        Show proteins in any selected dataset
      </button>
    </p>
  );
}

/** Mean surface preference, colored by verdict; both comparisons on hover. */
export function PrefCell({
  pref,
  raw,
}: {
  pref: ReturnType<typeof surfacePreference>;
  raw: PresenceEntry["p"];
}) {
  if (pref.mean == null || !raw) return <span className={styles.sub}>—</span>;
  const cls =
    pref.verdict === "enriched" ? styles.prefPos : pref.verdict === "carryover" ? styles.prefNeg : "";
  const sign = (x: number) => (x > 0 ? `+${x}` : `${x}`);
  return (
    <HoverTip
      tip={
        <>
          {pref.verdict ? <strong>{PREF_LABEL[pref.verdict]}. </strong> : null}
          Median {ordinalPct(raw[0])} in counted surface datasets
          {pref.vsProcan != null && raw[2] != null
            ? `; ${sign(pref.vsProcan)} vs the ProCan whole proteome (${ordinalPct(raw[2])})`
            : ""}
          {pref.vsMembrane != null && raw[1] != null
            ? `; ${sign(pref.vsMembrane)} vs membrane-fraction datasets (${ordinalPct(raw[1])})`
            : "; too few membrane-fraction values to compare"}
          .
        </>
      }
    >
      <span className={`${styles.prefNum} ${cls}`}>{sign(pref.mean)}</span>
    </HoverTip>
  );
}

/** The paper itself: PubMed and DOI links. */
export function PaperLinks({ arm }: { arm: StudyArm }) {
  if (!arm.pmid && !arm.doi) return null;
  return (
    <div className={styles.paperLinks}>
      {arm.pmid ? (
        <a href={`https://pubmed.ncbi.nlm.nih.gov/${arm.pmid}/`} target="_blank" rel="noreferrer">
          PMID {arm.pmid}
        </a>
      ) : null}
      {arm.doi ? (
        <a href={`https://doi.org/${arm.doi}`} target="_blank" rel="noreferrer">
          DOI
        </a>
      ) : null}
    </div>
  );
}

/** One dataset's own sources: its tab in the shared study workbook, and
 *  where its raw instrument files are (from the S3E8 raw-data audit). */
export function ArmSources({
  arm,
  studyList,
}: {
  arm: StudyArm;
  studyList?: { name: string; url: string };
}) {
  const raw = arm.raw_data;
  const accs = raw?.accessions ?? arm.repository_ids;
  const rawHref = raw?.url ?? (accs.length ? repositoryUrl(accs[0]) : null);
  return (
    <div className={styles.paperLinks}>
      {studyList && arm.sheet_tab ? (
        <a
          href={studyList.url}
          target="_blank"
          rel="noreferrer"
          title={`Opens ${studyList.name}; this dataset is on the tab named ${arm.sheet_tab}`}
        >
          Study list, tab “{arm.sheet_tab}”
        </a>
      ) : null}
      {raw ? (
        raw.flag === "raw_not_deposited" || raw.flag === "accession_invalid" || !accs.length ? (
          <span className={styles.sub}>{RAW_FLAG_LABEL[raw.flag]}</span>
        ) : raw.repository === "Deliverome R2" && rawHref ? (
          <>
            <span className={styles.sub}>
              <a href={rawHref} target="_blank" rel="noreferrer">
                Deliverome R2
              </a>
              : {RAW_FLAG_LABEL[raw.flag]}
            </span>
            {arm.repository_ids.length ? (
              <span className={styles.sub}>
                {repositoryUrl(arm.repository_ids[0]) ? (
                  <a href={repositoryUrl(arm.repository_ids[0])!} target="_blank" rel="noreferrer">
                    {arm.repository ? `${arm.repository} ` : ""}
                    {arm.repository_ids.join(", ")}
                  </a>
                ) : (
                  `${arm.repository ? `${arm.repository} ` : ""}${arm.repository_ids.join(", ")}`
                )}
              </span>
            ) : null}
          </>
        ) : (
          <span className={styles.sub}>
            {rawHref ? (
              <a href={rawHref} target="_blank" rel="noreferrer">
                {raw.repository ? `${raw.repository} ` : ""}
                {accs.join(", ")}
              </a>
            ) : (
              `${raw.repository ? `${raw.repository} ` : ""}${accs.join(", ")}`
            )}
            : {RAW_FLAG_LABEL[raw.flag]}
          </span>
        )
      ) : accs.length ? (
        <span className={styles.sub}>
          {arm.repository ? `${arm.repository} ` : ""}
          {accs.join(", ")}
        </span>
      ) : null}
    </div>
  );
}
