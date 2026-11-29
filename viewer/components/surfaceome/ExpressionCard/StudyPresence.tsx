"use client";

import Link from "next/link";
import { useEffect, useMemo, useState, type ReactNode } from "react";
import {
  armStatusLabel,
  countableOtherConditions,
  countingRule,
  FAMILY_ORDER,
  INCLUDE_OTHER_LABEL,
  INCLUDE_OTHER_PARAM,
  includeOtherHelp,
  loadPresence,
  METHOD_CLASS_LABEL,
  paperUrl,
  shortCitation,
  STATUS_HELP,
  STATUS_ORDER,
  statusShortLabel,
  STUDIES_PATH,
  tierOf,
  type ArmStatus,
  type PresenceEntry,
  type StudyIndex,
  type TierCode,
} from "../../../lib/surface-proteomics";
import { tooltips } from "../../../lib/tooltips";
import { InfoTip } from "../../InfoTip/InfoTip";
import { FamilyChip } from "../../StudiesExplorer/FamilyChip";
import { SortableHeader } from "../_shared/SortableHeader";
import { useTableSort, type SortValue } from "../_shared/useTableSort";
import { StatusPill } from "../StatusPill/StatusPill";
import styles from "./StudyPresence.module.css";
import {
  Amount,
  Dot,
  LineDetail,
  PreferenceBox,
  statusTone,
  StudyPref,
  studyPrefMean,
} from "./StudyPresenceCells";

export { statusTone };

interface Props {
  uniprotAcc: string;
  symbol: string;
}

const GROUPS: { key: string; label: string; desc: string; statuses: ArmStatus[] }[] = [
  {
    key: "counted",
    label: "Surface evidence",
    desc: "Proteins labeled on intact, living cells, in datasets that passed our quality checks. These count.",
    statuses: ["core", "provisional"],
  },
  {
    key: "held",
    label: "Surface experiments we don't count",
    desc: "Also intact-cell labeling, but most of the list is intracellular background (high background), the published table was already restricted to annotated or predicted surface proteins (pre-filtered by surface annotation), or the published table can't tell us which proteins were detected (held).",
    statuses: ["held", "below_screen", "annotation_selected"],
  },
  {
    key: "comparator",
    label: "Membrane fractions, for context",
    desc: "Cells broken open and membranes purified, or labels that reach inside the cell. Shows a protein is on a membrane, not that it faces outward.",
    statuses: ["comparator"],
  },
  {
    key: "perturbed",
    label: "Other conditions in the same studies",
    desc: "The same experiments after a change of state: senescent, infected, knockout, drug-treated or diseased samples. Each study counts only its baseline samples; these lists show what was detected in the other condition.",
    statuses: ["perturbed"],
  },
];

/** Short labels shown above each technology's cluster of dots. */
const FAMILY_SHORT: Record<string, string> = {
  "biotin-amine": "Amine biotin",
  "glycoprotein-capture": "Glycoprotein",
  "glycopeptide-capture": "Glycopeptide",
  "peroxidase-proximity": "Peroxidase / laccase",
  "other-chemoproteomic": "Other",
  "membrane-fractionation": "Fractionation",
};

type RowSort = "study" | "found" | "bg" | "amount" | "method" | "family" | "sample" | "status";

/**
 * Presence of this protein across published cell-surface proteomics
 * studies (the S3E8 compendium), one dot per study arm. Only admitted
 * intact-cell labeling arms count as surface detections; held, below-
 * screen and comparator arms (membrane fractionation, inner-leaflet
 * labeling) are drawn separately and labeled as not counted.
 */
export function StudyPresence({ uniprotAcc, symbol }: Props) {
  const [data, setData] = useState<{
    index: StudyIndex;
    hits: Set<number>;
    tier: TierCode | "none";
    lines: Record<string, number[]>;
    quant: Record<string, [number, number]>;
    pref: PresenceEntry["p"];
    /** References for per-dataset comparisons: [ProCan pct, membrane median]. */
    refs: [number | null, number | null];
  } | null>(null);
  const [error, setError] = useState(false);
  const [showOther, setShowOther] = useState(false);
  const [showMissing, setShowMissing] = useState(false);
  // Opt-in: off by default, so each study counts only its baseline samples.
  const [includeOther, setIncludeOther] = useState(false);
  const { sortKey, sortDir, onSort, ariaSort, sortRows } = useTableSort<RowSort>();

  useEffect(() => {
    let live = true;
    loadPresence(uniprotAcc)
      .then(({ index, entry }) => {
        if (live)
          setData({
            index,
            hits: new Set(entry?.a ?? []),
            tier: entry ? tierOf(entry) : "none",
            lines: entry?.l ?? {},
            quant: entry?.q ?? {},
            pref: entry?.p,
            refs: [entry?.w ?? null, entry?.m ?? null],
          });
      })
      .catch(() => live && setError(true));
    return () => {
      live = false;
    };
  }, [uniprotAcc]);

  const summary = useMemo(() => {
    if (!data) return null;
    const counts = countingRule(data.index.arms, includeOther);
    const arms = data.index.arms.map((arm, i) => ({ arm, i, hit: data.hits.has(i) }));
    const counted = arms.filter((x) => counts(x.arm));
    const countedHits = counted.filter((x) => x.hit);
    const pubs = new Set(counted.map((x) => x.arm.publication));
    const pubHits = new Set(countedHits.map((x) => x.arm.publication));
    const otherHits = arms.filter((x) => x.hit && !counts(x.arm)).length;
    const nOther = data.index.arms.filter((a) => a.status === "perturbed").length;
    const nCountableOther = countableOtherConditions(data.index.arms).length;
    const otherCountedHits = countedHits.filter((x) => x.arm.status === "perturbed").length;
    return { counts, arms, counted, countedHits, pubs, pubHits, otherHits, nOther, nCountableOther, otherCountedHits };
  }, [data, includeOther]);

  if (error) {
    return <p className={styles.empty}>Study presence data could not be loaded.</p>;
  }
  if (!data || !summary) {
    return <p className={styles.empty}>Loading study presence…</p>;
  }

  const { counts, arms, counted, countedHits, pubs, pubHits, otherHits, nOther, nCountableOther, otherCountedHits } =
    summary;
  const filtered = arms.filter((x) => (showMissing || x.hit) && (showOther || counts(x.arm)));
  const rows =
    sortKey === null
      ? [...filtered].sort(
          (a, b) =>
            Number(b.hit) - Number(a.hit) ||
            Number(counts(b.arm)) - Number(counts(a.arm)) ||
            // Most enriched over background first; datasets without a value last.
            (studyPrefMean(data.quant[String(b.i)]?.[1], data.refs) ?? -999) -
              (studyPrefMean(data.quant[String(a.i)]?.[1], data.refs) ?? -999) ||
            (b.arm.year ?? 0) - (a.arm.year ?? 0),
        )
      : sortRows(filtered, {
          study: (r) => shortCitation(r.arm),
          found: (r) => Number(r.hit),
          // Missing values sort last in either direction.
          bg: (r) =>
            studyPrefMean(data.quant[String(r.i)]?.[1], data.refs) ??
            (sortDir === "asc" ? Infinity : -Infinity),
          amount: (r) => data.quant[String(r.i)]?.[1] ?? (sortDir === "asc" ? Infinity : -Infinity),
          method: (r) => r.arm.method_class,
          family: (r) => r.arm.family_label,
          sample: (r) => r.arm.sample ?? "",
          status: (r) => STATUS_ORDER.indexOf(r.arm.status),
        } satisfies Record<RowSort, (r: (typeof filtered)[number]) => SortValue>);
  const th = (key: RowSort, text: string, info?: ReactNode) => (
    <th aria-sort={ariaSort(key)}>
      <span className={styles.headWithTip}>
        <SortableHeader k={key} active={sortKey === key} direction={sortDir} onSort={onSort}>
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
    <div className={styles.wrap}>
      <div className={`label-mono ${styles.subhead}`}>
        Published surface-proteomics studies
        <span className={styles.rollup}>
          Detected in {countedHits.length} of {counted.length} counted datasets (
          {counted.length ? Math.round((100 * countedHits.length) / counted.length) : 0}%;{" "}
          {pubHits.size} of {pubs.size} papers)
          {includeOther ? `, counting ${otherCountedHits} other-condition dataset${otherCountedHits === 1 ? "" : "s"}` : ""}
          {otherHits > 0 ? `, plus ${otherHits} not counted` : ""}.
          {countedHits.length + otherHits > 0 ? (
            <>
              {" "}
              <Link
                href={`${STUDIES_PATH}?det=${encodeURIComponent(uniprotAcc)}${includeOther ? `&${INCLUDE_OTHER_PARAM}=1` : ""}`}
                className={styles.studiesLink}
              >
                See {countedHits.length + otherHits === 1 ? "this dataset" : `these ${countedHits.length + otherHits} datasets`}{" "}
                in the study table →
              </Link>
            </>
          ) : null}
        </span>
        <InfoTip wide label="About study presence">
          Whether {symbol} ({uniprotAcc}) appears in the protein list of each
          human cell-surface proteomics dataset we collected and audited
          ({data.index.n_arms} datasets from {data.index.n_publications} papers).
          Each reported accession is mapped to the gene&apos;s canonical UniProt
          entry through its HGNC ID, the same resolver the rest of the site uses.
          <br />
          <br />
          <strong>Counted</strong> datasets label proteins on intact cells and
          pass review (core or provisional). <strong>Held</strong> and{" "}
          <strong>high-background</strong> datasets are listed but not counted.{" "}
          <strong>Membrane fractions</strong> (and one label that reaches the
          inner side of the membrane) show that a protein co-purifies with
          membranes, not that it is reachable from outside the cell.
          <br />
          <br />
          The compendium covers whole-surface measurements: labeling of exposed proteins on intact cells, and membrane fractionation. It does not include targeted membrane enrichment of chosen proteins, such as proximity labeling around a single bait, antibody or affinity pulldowns, or lists restricted to a target panel.
          <br />
          <br />
          Not detected means the protein is absent from that study&apos;s
          list. It is not evidence the protein is absent from the cell
          surface. Snapshot: {data.index.snapshot}.
        </InfoTip>
      </div>
      <PreferenceBox pref={data.pref} meta={data.index.surface_preference} />

      <div className={styles.strip} role="list" aria-label="Detection per dataset">
        {GROUPS.map((g) => {
          const items = arms.filter((x) => g.statuses.includes(x.arm.status));
          if (items.length === 0) return null;
          return (
            <div key={g.key} className={styles.group} role="listitem">
              <span className={styles.groupLabel}>
                <span className={styles.groupName}>{g.label}</span>
                <InfoTip label={`About ${g.label}`}>{g.desc}</InfoTip>
                <span className={styles.groupStatus}>
                  {g.statuses.map((st) => statusShortLabel(st)).join(" + ")}
                </span>
              </span>
              <span className={styles.dots}>
                {/* One cluster per labeling technology, in a fixed order. */}
                {FAMILY_ORDER.map((fam) => {
                  const inFam = items
                    .filter((x) => x.arm.family === fam)
                    .sort((a, b) => Number(b.hit) - Number(a.hit) || (b.arm.year ?? 0) - (a.arm.year ?? 0));
                  if (!inFam.length) return null;
                  return (
                    <span
                      key={fam}
                      className={styles.famCluster}
                      aria-label={`${inFam[0].arm.family_label}: ${inFam.filter((x) => x.hit).length} of ${inFam.length} detected`}
                    >
                      <span className={`${styles.famLabel} ${styles[`famText_${fam.replace(/-/g, "_")}`] ?? ""}`}>
                        {FAMILY_SHORT[fam] ?? inFam[0].arm.family_label}
                      </span>
                      <span className={styles.famDots}>
                        {inFam.map(({ arm, hit, i }) => (
                          <Dot key={arm.id} arm={arm} hit={hit} counted={counts(arm)} q={data.quant[String(i)]} />
                        ))}
                      </span>
                    </span>
                  );
                })}
              </span>
            </div>
          );
        })}
      </div>
      <p className={styles.legend}>
        <span className={styles.legendItem}>
          <span className={`${styles.dot} ${styles.hit} ${styles.fam_biotin_amine}`} /> filled = detected in
          a counted dataset; <span className={`${styles.dot} ${styles.hit} ${styles.fam_biotin_amine} ${styles.dim}`} />{" "}
          colored ring = detected in a dataset we don&apos;t count; <span className={styles.dot} /> gray ring = not
          detected. Hover a dot for the study.
        </span>
      </p>

      {nOther > 0 ? (
        <p className={styles.otherNote} data-on={includeOther ? "true" : "false"}>
          {includeOther
            ? "Counting other conditions (not the default): the same studies' senescent, infected, knockout, treated or diseased samples count wherever the study's baseline dataset counts."
            : "Other conditions of these studies (senescent, infected, knockout, treated or diseased samples) are shown but not counted: each study counts only its baseline samples."}{" "}
          <label className={styles.otherToggle}>
            <input
              type="checkbox"
              checked={includeOther}
              onChange={(e) => setIncludeOther(e.target.checked)}
            />{" "}
            {INCLUDE_OTHER_LABEL}
          </label>
          <InfoTip wide label={`About ${INCLUDE_OTHER_LABEL.toLowerCase()}`}>
            {includeOtherHelp(nCountableOther, nOther)}
          </InfoTip>
        </p>
      ) : null}

      <p className={styles.actions}>
        <label>
          <input type="checkbox" checked={showOther} onChange={(e) => setShowOther(e.target.checked)} />{" "}
          include not-counted datasets
        </label>
        <label>
          <input type="checkbox" checked={showMissing} onChange={(e) => setShowMissing(e.target.checked)} />{" "}
          include datasets where it was not detected
        </label>
        <span aria-hidden="true">·</span>
        <Link href={STUDIES_PATH}>Explore all surface proteomics data →</Link>
      </p>

      {rows.length > 0 ? (
        <div className={styles.tableScroll}>
          <table className={`${styles.table} ${styles.fixedTable}`}>
            {/* Fixed widths, so toggling which rows show never re-flows the columns. */}
            <colgroup>
              <col style={{ width: "11.5rem" }} />
              <col style={{ width: "6.75rem" }} />
              <col style={{ width: "8.5rem" }} />
              <col style={{ width: "9.5rem" }} />
              <col style={{ width: "8.5rem" }} />
              <col style={{ width: "13.75rem" }} />
              <col />
              <col style={{ width: "10rem" }} />
            </colgroup>
            <thead>
              <tr>
                {th("study", "Study")}
                {th("found", "Detected")}
                {th("bg", "Vs background")}
                {th("amount", "Amount in dataset")}
                {th("method", "Method")}
                {th("family", "Chemistry")}
                {th("sample", "Cell type / sample")}
                {th("status", "Status", tooltips.arm_status)}
              </tr>
            </thead>
            <tbody>
              {rows.map(({ arm, hit, i }) => {
                const url = paperUrl(arm);
                return (
                  <tr key={arm.id} className={counts(arm) ? undefined : styles.notCounted}>
                    <td className={styles.studyCell}>
                      {url ? (
                        <a href={url} target="_blank" rel="noreferrer">
                          {shortCitation(arm)}
                        </a>
                      ) : (
                        shortCitation(arm)
                      )}
                      {arm.pmid ? <span className={styles.pmid}> PMID {arm.pmid}</span> : null}
                      <div className={styles.armName}>{arm.name}</div>
                    </td>
                    <td>
                      <StatusPill size="sm" tone={hit ? "success" : "neutral"}>
                        {hit ? "Yes" : "No"}
                      </StatusPill>
                    </td>
                    <td>
                      {hit && data.quant[String(i)] ? (
                        <StudyPref pct={data.quant[String(i)][1]} refs={data.refs} />
                      ) : (
                        <span className={styles.muted}>—</span>
                      )}
                    </td>
                    <td className={styles.amountCell}>
                      <Amount arm={arm} hit={hit} q={data.quant[String(i)]} />
                    </td>
                    <td className={styles.nowrap}>{METHOD_CLASS_LABEL[arm.method_class]}</td>
                    <td>
                      <FamilyChip arm={arm} />
                    </td>
                    <td className={styles.sampleCell}>
                      {arm.sample}
                      {arm.lines && hit ? (
                        <LineDetail lines={arm.lines} hitLines={data.lines[String(i)] ?? []} />
                      ) : null}
                    </td>
                    <td>
                      <StatusPill size="sm" tone={statusTone(arm.status)} title={STATUS_HELP[arm.status]}>
                        {armStatusLabel(arm, "pill")}
                      </StatusPill>
                      {arm.status_reason ? (
                        <div className={styles.statusReason}>{arm.status_reason}</div>
                      ) : null}
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      ) : (
        <p className={styles.empty}>
          {data.hits.size === 0
            ? `Not listed in any of the ${arms.length} datasets.`
            : "Not detected in any counted dataset; tick “include not-counted datasets” to see where it was listed."}
        </p>
      )}
    </div>
  );
}
