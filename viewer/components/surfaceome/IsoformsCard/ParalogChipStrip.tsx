"use client";

import type { ParalogEntry } from "../../../lib/surfaceome-types";
import { tooltips } from "../../../lib/tooltips";
import { InfoTip } from "../../InfoTip/InfoTip";
import { paralogRiskTier, paralogRiskValue } from "./IsoformVariantRows";
import styles from "./IsoformsCard.module.css";

interface ParalogChipStripProps {
  paralogs: ParalogEntry[];
  closeParalogs: ParalogEntry[];
}

const PARALOG_MIN_PCT = 40;

/** Compact within-species paralog chip strip rendered below the
 *  sequence-variants table in IsoformsCard. */
export function ParalogChipStrip({ paralogs, closeParalogs }: ParalogChipStripProps) {
  // Three framings for the paralog strip:
  //  • coloredByEcd     — protein has an ECD; chips colored by ECD %id.
  //  • coloredByFullLen — ECD-less protein where every paralog is "no ECD",
  //    but whole-protein (full-length) identities exist.
  //  • neither          — pre-population records with no identity at all.
  const anyParalogEcd = paralogs.some((p) => p.ecd_pct_identity != null);
  const anyParalogFullLen = paralogs.some(
    (p) => p.full_length_pct_identity != null,
  );
  const coloredByEcd = anyParalogEcd;
  const coloredByFullLen = !anyParalogEcd && anyParalogFullLen;
  const anyParalogRisk = coloredByEcd || coloredByFullLen;

  const visibleParalogs = anyParalogRisk
    ? paralogs.filter((p) => {
        const v = paralogRiskValue(p);
        return v != null && v >= PARALOG_MIN_PCT;
      })
    : paralogs;

  return (
    <div className={styles.subsection}>
      <p className={`label-mono ${styles.subhead}`}>
        {coloredByEcd
          ? "Paralogs · within-species, ECD percent identity"
          : coloredByFullLen
            ? "Paralogs · within-species, full-length identity"
            : "Paralogs · within-species sequence family"}
        <InfoTip label="Paralog (specificity)">
          {tooltips.paralog_specificity}
        </InfoTip>
      </p>
      {paralogs.length === 0 ? (
        <p className={styles.empty}>No paralogs in Compara.</p>
      ) : visibleParalogs.length === 0 ? (
        <p className={styles.empty}>
          No paralogs above 40% identity in Compara.
        </p>
      ) : (
        <>
          <ul className={styles.paralogChips} aria-label="Paralog list">
            {visibleParalogs.map((p, i) => {
              const riskVal = paralogRiskValue(p);
              const tier = paralogRiskTier(riskVal);
              const tierClass =
                tier === "high"
                  ? styles.riskHigh
                  : tier === "med"
                    ? styles.riskMed
                    : tier === "low"
                      ? styles.riskLow
                      : "";
              return (
                <li key={i} className={styles.paralogChip}>
                  <a
                    className={`${styles.paralogChipLink}${tierClass ? ` ${tierClass}` : ""}`}
                    href={`https://www.uniprot.org/uniprotkb/${p.paralog_uniprot_acc}`}
                    target="_blank"
                    rel="noopener noreferrer"
                    title={`${p.paralog_symbol} · ${p.paralog_uniprot_acc} · family ${p.family_id}`}
                  >
                    <span className={styles.paralogChipSym}>
                      {p.paralog_symbol}
                    </span>
                    <span className={styles.paralogChipPct}>
                      {riskVal != null
                        ? `${riskVal.toFixed(0)}%`
                        : "no ECD"}
                    </span>
                  </a>
                </li>
              );
            })}
          </ul>
          {anyParalogRisk ? (
            <p className={styles.paralogLegend} aria-hidden="true">
              <span className={styles.paralogLegendItem}>
                <span
                  className={`${styles.paralogLegendDot} ${styles.riskLow}`}
                />
                &lt;60% lower risk
              </span>
              <span className={styles.paralogLegendItem}>
                <span
                  className={`${styles.paralogLegendDot} ${styles.riskMed}`}
                />
                60–80% caution
              </span>
              <span className={styles.paralogLegendItem}>
                <span
                  className={`${styles.paralogLegendDot} ${styles.riskHigh}`}
                />
                &gt;80% multitarget
              </span>
            </p>
          ) : null}
          {closeParalogs.length > 0 ? (
            <p className={styles.empty}>
              The {closeParalogs.length} closest paralog
              {closeParalogs.length === 1 ? "" : "s"} (&gt;80%) {closeParalogs.length === 1 ? "is" : "are"}{" "}
              also shown as rows in the table above.
            </p>
          ) : null}
        </>
      )}
    </div>
  );
}
