"use client";

import Link from "next/link";
import {
  armStatusLabel,
  formatQuant,
  METHOD_CLASS_LABEL,
  ordinalPct,
  PREF_LABEL,
  shortCitation,
  STATUS_DEFINITION,
  studyHref,
  surfacePreference,
  type ArmStatus,
  type PresenceEntry,
  type StudyArm,
  type StudyIndex,
} from "../../../lib/surface-proteomics";
import { InfoTip } from "../../InfoTip/InfoTip";
import tip from "../../InfoTip/InfoTip.module.css";
import { HoverTip } from "../_shared/HoverTip";
import { StatusPill } from "../StatusPill/StatusPill";
import styles from "./StudyPresence.module.css";

export const signed = (x: number) => (x > 0 ? `+${x}` : `${x}`);

/** This dataset's percentile minus the mean of the available references, or null. */
export function studyPrefMean(
  pct: number | undefined,
  refs: [number | null, number | null],
): number | null {
  if (pct == null) return null;
  const diffs = refs.filter((x): x is number => x != null).map((r) => pct - r);
  return diffs.length ? Math.round(diffs.reduce((a, b) => a + b, 0) / diffs.length) : null;
}

export function statusTone(s: ArmStatus) {
  if (s === "core") return "success" as const;
  if (s === "provisional") return "teal" as const;
  if (s === "comparator") return "amber" as const;
  return "neutral" as const;
}

/** "Detected in 18 of 25 lines", with the lines listed on hover. */
export function LineDetail({ lines, hitLines }: { lines: string[]; hitLines: number[] }) {
  const hitSet = new Set(hitLines);
  return (
    <div className={styles.lineDetail}>
      Detected in <strong>{hitLines.length} of {lines.length}</strong> lines{" "}
      <InfoTip label="Which cell lines">
        <span className={styles.tipLine}>
          <strong>Detected:</strong> {hitLines.map((j) => lines[j]).join(", ") || "none"}
        </span>
        <span className={styles.tipLine}>
          <strong>Not detected:</strong>{" "}
          {lines.filter((_, j) => !hitSet.has(j)).join(", ") || "none"}
        </span>
      </InfoTip>
    </div>
  );
}

/** The dataset's own value for the protein, its unit, and its within-dataset rank. */
export function Amount({ arm, hit, q }: { arm: StudyArm; hit: boolean; q?: [number, number] }) {
  if (!hit) return <span className={styles.muted}>—</span>;
  if (!q || !arm.quant_unit) {
    return (
      <HoverTip tip="This dataset publishes a protein list without a per-protein quantity.">
        <span className={styles.muted}>list only</span>
      </HoverTip>
    );
  }
  const [value, pct] = q;
  return (
    <div className={styles.amount}>
      <div>
        <strong>{formatQuant(value)}</strong> <span className={styles.unit}>{arm.quant_unit}</span>
      </div>
      <HoverTip
        tip={`Value: ${arm.quant_note}. Percentile: rank among the ${arm.n_quantified?.toLocaleString("en-US")} proteins this dataset quantified. Values aren't comparable across datasets; percentiles are.`}
      >
        <div className={styles.pctLine}>
          <span className={styles.pctBar} aria-hidden="true">
            <span style={{ width: `${Math.max(2, pct)}%` }} />
          </span>
          {ordinalPct(pct)}
        </div>
      </HoverTip>
    </div>
  );
}

/** This dataset's percentile minus each reference: the per-study version of
 *  the surface-preference score. */
export function StudyPref({ pct, refs }: { pct: number; refs: [number | null, number | null] }) {
  const [procan, membrane] = refs;
  const mean = studyPrefMean(pct, refs);
  if (mean == null) return null;
  const tone = mean >= 10 ? "success" : mean <= -10 ? "amber" : "neutral";
  const verdict =
    mean >= 10 ? "surface-enriched" : mean <= -10 ? "intracellular carryover" : "no clear difference";
  const short = mean >= 10 ? "enriched" : mean <= -10 ? "carryover" : "no difference";
  return (
    <StatusPill
      size="sm"
      tone={tone}
      title={
        <>
          <span className={styles.tipLine}>
            <strong>
              {signed(mean)} in this study: {verdict}
            </strong>
          </span>
          {procan != null ? (
            <span className={styles.tipLine}>
              {signed(pct - procan)} vs the ProCan whole proteome ({ordinalPct(pct)} here,{" "}
              {ordinalPct(procan)} in ProCan)
            </span>
          ) : null}
          {membrane != null ? (
            <span className={styles.tipLine}>
              {signed(pct - membrane)} vs membrane preps ({ordinalPct(membrane)} median)
            </span>
          ) : null}
          <span className={`${styles.tipLine} ${styles.tipMuted}`}>
            Average of the comparisons. +10 or more = surface-enriched (green), −10 or less =
            intracellular carryover (yellow).
          </span>
        </>
      }
    >
      {signed(mean)} {short}
    </StatusPill>
  );
}

/** Diverging bar: -50 … +50 percentile points around a center line. */
function DivBar({ value }: { value: number }) {
  const w = Math.min(50, Math.abs(value));
  return (
    <span className={styles.divBar} aria-hidden="true">
      <span
        className={value >= 0 ? styles.divPos : styles.divNeg}
        style={value >= 0 ? { left: "50%", width: `${w}%` } : { right: "50%", width: `${w}%` }}
      />
      <span className={styles.divMid} />
    </span>
  );
}

/** Whether the protein ranks higher in surface preps than in a whole proteome
 *  (ProCan) and than in membrane preps: enrichment by intact-cell labeling vs
 *  carryover from internal membranes. */
export function PreferenceBox({
  pref,
  meta,
}: {
  pref: PresenceEntry["p"];
  meta: StudyIndex["surface_preference"];
}) {
  const { vsProcan, vsMembrane, mean, verdict } = surfacePreference(pref);
  const tipContent = (
    <>
      <span className={styles.tipLine}>
        Compares where this protein ranks in surface preps with where it ranks elsewhere. Each
        number is the median within-dataset percentile across the counted surface datasets that
        quantified it, minus its percentile in a reference: the ProCan whole proteome (949 cancer
        cell lines,{" "}
        <a href="https://pubmed.ncbi.nlm.nih.gov/35839778/" target="_blank" rel="noreferrer">
          Gonçalves 2022, PMID 35839778
        </a>
        ) and our membrane-fraction datasets.
      </span>
      <span className={styles.tipLine}>
        Intact-cell labeling enriches outward-facing proteins, so true surface proteins rank
        higher in surface preps. Abundant intracellular proteins that ride along (lysosome and
        ER membrane proteins, but also cytosolic ones) rank lower. At least +10 reads as surface-enriched, at most −10 as a carryover
        pattern.
      </span>
      {meta?.auroc_canonical_vs_low_or_not.vs_procan ? (
        <span className={styles.tipLine}>
          Check: separates Canonical from Low / Not-surface proteins with AUROC{" "}
          {meta.auroc_canonical_vs_low_or_not.vs_procan} (vs whole proteome) and{" "}
          {meta.auroc_canonical_vs_low_or_not.vs_membrane} (vs membrane preps).
        </span>
      ) : null}
      <span className={styles.tipLine}>
        Limits: comparisons across studies and cell types; very abundant proteins sit near the top
        everywhere, so they score near 0; proteins ProCan misses get no whole-proteome number.
      </span>
    </>
  );
  return (
    <div className={styles.prefBox}>
      <div className={styles.prefHead}>
        <span className={styles.groupName}>Surface preference</span>
        <InfoTip wide label="About surface preference">
          {tipContent}
        </InfoTip>
        {verdict ? (
          <StatusPill
            size="sm"
            tone={verdict === "enriched" ? "success" : verdict === "carryover" ? "amber" : "neutral"}
          >
            {PREF_LABEL[verdict]}
          </StatusPill>
        ) : null}
      </div>
      {!pref ? (
        <p className={styles.prefLine}>
          Not enough data: needs a value in at least {meta?.min_surface_values ?? 5} quantified
          counted datasets.
        </p>
      ) : (
        <>
          {vsProcan != null ? (
            <p className={styles.prefLine}>
              <DivBar value={vsProcan} />
              <span>
                <strong>{signed(vsProcan)}</strong> vs whole proteome: {ordinalPct(pref[0])} in
                surface preps, {ordinalPct(pref[2] ?? 0)} in ProCan
              </span>
            </p>
          ) : (
            <p className={styles.prefLine}>Not in ProCan, so no whole-proteome comparison.</p>
          )}
          {vsMembrane != null ? (
            <p className={styles.prefLine}>
              <DivBar value={vsMembrane} />
              <span>
                <strong>{signed(vsMembrane)}</strong> vs membrane preps: {ordinalPct(pref[0])} in
                surface preps, {ordinalPct(pref[1] ?? 0)} in membrane fractions
              </span>
            </p>
          ) : (
            <p className={styles.prefLine}>Too few membrane-fraction values to compare.</p>
          )}
        </>
      )}
      {mean != null ? (
        <p className={styles.prefRule}>
          Average of the two: <strong>{signed(mean)}</strong> percentile points. We call{" "}
          <strong>+10 or more</strong> surface-enriched, <strong>−10 or less</strong> an
          intracellular carryover pattern, and anything in between no clear difference.
        </p>
      ) : null}
    </div>
  );
}

export function Dot({
  arm,
  hit,
  counted,
  q,
}: {
  arm: StudyArm;
  hit: boolean;
  counted: boolean;
  q?: [number, number];
}) {
  const label =
    `${shortCitation(arm)}: ${arm.name}. ${hit ? "Detected" : "Not detected"}; ` +
    `${armStatusLabel(arm)}${counted ? "" : ", not counted"}`;
  const cls = [
    styles.dot,
    hit ? `${styles[`fam_${arm.family.replace(/-/g, "_")}`] ?? ""} ${styles.hit}` : "",
    counted ? "" : styles.dim,
  ]
    .filter(Boolean)
    .join(" ");
  // Styled popover (the InfoTip one) rather than the OS title bubble.
  return (
    <span className={tip.wrap} data-infotip="">
      <Link href={studyHref([arm.id])} className={cls} aria-label={label} />
      <span role="tooltip" className={`${tip.popover} ${styles.dotTip}`}>
        <span className={styles.tipLine}>
          <strong className={hit ? styles.tipHit : styles.tipMiss}>
            {hit ? "Detected" : "Not detected"}
          </strong>{" "}
          in {shortCitation(arm)}
          {arm.journal ? <span className={styles.tipMuted}> · {arm.journal}</span> : null}
        </span>
        <span className={styles.tipLine}>{arm.name}</span>
        <span className={styles.tipLine}>
          <span className={styles.tipMuted}>Method:</span> {METHOD_CLASS_LABEL[arm.method_class]},{" "}
          {arm.family_label.toLowerCase()}
        </span>
        <span className={styles.tipLine}>
          <span className={styles.tipMuted}>Cells:</span> {arm.sample ?? "—"}
        </span>
        <span className={styles.tipLine}>
          <span className={styles.tipMuted}>Proteins in list:</span>{" "}
          {arm.n_proteins.toLocaleString("en-US")}
          {arm.reference_overlap != null
            ? `, ${Math.round(arm.reference_overlap * 100)}% Canonical or Likely`
            : ""}
          {arm.screen_basis === "abundance" && arm.abundance_share != null
            ? ` (${Math.round(arm.abundance_share * 100)}% of its length-corrected amount)`
            : ""}
        </span>
        {hit && q && arm.quant_unit ? (
          <span className={styles.tipLine}>
            <span className={styles.tipMuted}>Amount:</span> {formatQuant(q[0])} {arm.quant_unit},{" "}
            {ordinalPct(q[1])} in this dataset
          </span>
        ) : null}
        <span className={styles.tipLine}>
          <span className={styles.tipMuted}>Status:</span> {armStatusLabel(arm)}
          {/* The dataset's own reason when it has one; the status's definition otherwise. */}
          {arm.status_reason
            ? `: ${arm.status_reason}.`
            : `. ${STATUS_DEFINITION[arm.status]}`}
        </span>
        <span className={`${styles.tipLine} ${styles.tipMuted}`}>
          Click to open this dataset&apos;s protein list.
        </span>
      </span>
    </span>
  );
}
