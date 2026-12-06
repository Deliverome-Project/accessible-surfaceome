"use client";

import {
  TIER_LABEL,
  TIER_ORDER,
  shortCitation,
  type StudyArm,
} from "../../lib/surface-proteomics";
import { ChipGroup } from "./StudyBadges";
import {
  PAGE,
  describeCombo,
  type Mode,
  type Protein,
  type Tier,
  type View,
} from "./types";
import styles from "./StudiesExplorer.module.css";

export function downloadProteinsCsv({
  arms,
  selected,
  single,
  shown,
}: {
  arms: StudyArm[];
  selected: number[];
  single: boolean;
  shown: readonly Protein[];
}) {
  const head = [
    "symbol",
    "name",
    "uniprot_acc",
    "db_votes_of_5",
    "surfaceome_tier",
    "n_counted_publications_detected",
    "surface_pref_vs_procan",
    "surface_pref_vs_membrane",
    ...(single && arms[selected[0]].quant_unit
      ? [`amount_${(arms[selected[0]].quant_unit ?? "").replace(/\W+/g, "_")}`, "percentile_in_dataset"]
      : []),
    ...selected.map((i) => arms[i].id),
  ];
  const csv = (v: string) => (/[",\n]/.test(v) ? `"${v.replace(/"/g, '""')}"` : v);
  const lines = [head.join(",")];
  for (const p of shown) {
    lines.push(
      [
        csv(p.symbol),
        csv(p.name),
        p.acc,
        p.votes ?? "",
        p.tier === "none" ? "not_deep_dived" : p.tier,
        p.nCounted,
        p.pref.vsProcan ?? "",
        p.pref.vsMembrane ?? "",
        ...(single && arms[selected[0]].quant_unit ? [p.q?.[0] ?? "", p.q?.[1] ?? ""] : []),
        ...selected.map((i) => (p.arms.has(i) ? 1 : 0)),
      ].join(","),
    );
  }
  const blob = new Blob([lines.join("\n") + "\n"], { type: "text/csv" });
  const a = document.createElement("a");
  a.href = URL.createObjectURL(blob);
  a.download = `surface-proteomics-${single ? arms[selected[0]].id : `${selected.length}-studies`}.csv`;
  a.click();
  URL.revokeObjectURL(a.href);
}

export function SelectionHeader({
  view,
  consensus,
  single,
  arms,
  selected,
  proteinsCount,
  inAll,
  minCounted,
  maxDb,
  minPref,
  nCanonical,
  nLikely,
}: {
  view: View | null;
  consensus: boolean;
  single: boolean;
  arms: StudyArm[];
  selected: number[];
  proteinsCount: number;
  inAll: number;
  minCounted: number;
  maxDb: number;
  minPref: number | null;
  nCanonical: number;
  nLikely: number;
}) {
  return (
    <>
      <h2 className={`h-section ${styles.sectionTitle}`}>
        {view === "novel"
          ? "New surface candidates"
          : view === "review"
            ? "Possible misses: surface-detected, but not in our Canonical or Likely tiers"
            : consensus
              ? "Consensus surface list"
              : single
                ? `Proteins in ${shortCitation(arms[selected[0]])}`
                : `Comparing ${selected.length} datasets`}
      </h2>
      <p className={styles.summary}>
        {view === "novel" ? (
          <>
            Proteins detected on intact cells in at least {minCounted} counted publication
            {minCounted === 1 ? "" : "s"}, listed as surface by at most {maxDb} of the five
            surfaceome databases (UniProt, GO, SURFY, CSPA, HPA)
            {minPref == null
              ? ""
              : `, and ranking at least ${minPref > 0 ? "+" : ""}${minPref} points higher in surface preps than in the whole proteome and membrane preps`}
            . Sorted by surface preference. The enrichment filter is what keeps out abundant ER
            and cytosolic background; blank it to see every detection. Watch for known
            look-alikes: naturally biotinylated carboxylases (PCCA, ACACA, MCCC1) in biotin
            datasets, skin contaminants (hornerin, filaggrin-2), and serum or matrix proteins that
            stick to cells.
          </>
        ) : view === "review" ? (
          <>
            Proteins detected on intact cells in at least {minCounted} counted publication
            {minCounted === 1 ? "" : "s"}
            {minPref == null
              ? ""
              : ` and ranking at least ${minPref > 0 ? "+" : ""}${minPref} points higher in surface preps than in the whole proteome and membrane preps`}
            , that our deep dive rated Low confidence, Uncertain or Not surface. Sorted by surface
            preference. These are where the data and our calls disagree most: either the deep dive
            missed surface evidence, or the enrichment has another cause (see the look-alikes
            under New candidates). Blank the enrichment filter to see every detection.
          </>
        ) : consensus ? (
          <>
            <strong>{proteinsCount.toLocaleString("en-US")}</strong> proteins were detected across{" "}
            {new Set(selected.map((i) => arms[i].publication)).size} unique counted publications ({selected.length}{" "}
            datasets), ranked by how many publications found each one, so the proteins most
            independent studies agree on come first.
          </>
        ) : single ? (
          <>
            <strong>{proteinsCount.toLocaleString("en-US")}</strong> proteins.
          </>
        ) : (
          <>
            <strong>{inAll.toLocaleString("en-US")}</strong> proteins in{" "}
            {selected.length === 2 ? "both" : `all ${selected.length}`},{" "}
            <strong>{proteinsCount.toLocaleString("en-US")}</strong> in at least one.
          </>
        )}{" "}
        {view === "novel" || view === "review" ? null : (
          <>
            Of these, {nCanonical.toLocaleString("en-US")} are Canonical and{" "}
            {nLikely.toLocaleString("en-US")} Likely Surfaceome proteins.
          </>
        )}
      </p>
    </>
  );
}

export function SelectionControls({
  view,
  single,
  consensus,
  selected,
  countedCount,
  filter,
  setFilter,
  mode,
  setMode,
  minCounted,
  setMinCounted,
  maxDb,
  setMaxDb,
  minPref,
  setMinPref,
  tierSel,
  setTierSel,
  tierCount,
  setLimit,
  label,
}: {
  view: View | null;
  single: boolean;
  consensus: boolean;
  selected: number[];
  countedCount: number;
  filter: string;
  setFilter: (v: string) => void;
  mode: Mode;
  setMode: (m: Mode) => void;
  minCounted: number;
  setMinCounted: (n: number) => void;
  maxDb: number;
  setMaxDb: (n: number) => void;
  minPref: number | null;
  setMinPref: (n: number | null) => void;
  tierSel: Set<Tier>;
  setTierSel: (v: Set<Tier>) => void;
  tierCount: (t: Tier) => number;
  setLimit: (n: number) => void;
  label: (i: number) => string;
}) {
  return (
    <div className={styles.controls}>
      <input
        type="search"
        className={styles.search}
        placeholder="Filter by symbol, name or accession…"
        value={filter}
        onChange={(e) => {
          setFilter(e.target.value);
          setLimit(PAGE);
        }}
        aria-label="Filter proteins"
      />
      {!single && !consensus ? (
        <div className={styles.segmented} role="group" aria-label="Which proteins to list">
          {(
            [
              ["all", selected.length === 2 ? "In both" : `In all ${selected.length}`],
              ["any", "In any"],
            ] as const
          ).map(([m, text]) => (
            <button
              key={m}
              type="button"
              className={styles.chip}
              data-on={mode === m ? "true" : "false"}
              aria-pressed={mode === m}
              onClick={() => {
                setMode(m);
                setLimit(PAGE);
              }}
            >
              {text}
            </button>
          ))}
          {mode.startsWith("c:") ? (
            <button
              type="button"
              className={styles.chip}
              data-on="true"
              aria-pressed="true"
              aria-label="Clear this intersection"
              onClick={() => setMode("any")}
            >
              {describeCombo(new Set(mode.slice(2).split(",").map(Number)), selected, label)} ×
            </button>
          ) : null}
        </div>
      ) : null}
      <label className={styles.minCount}>
        Found in at least
        <input
          type="number"
          min={1}
          max={countedCount}
          value={minCounted}
          onChange={(e) => {
            const v = Math.max(1, Math.min(countedCount, Number(e.target.value) || 1));
            setMinCounted(v);
            setLimit(PAGE);
          }}
          aria-label="Minimum number of counted publications"
        />
        counted publication{minCounted === 1 ? "" : "s"}
      </label>
      {view === "novel" ? (
        <label className={styles.minCount}>
          Listed by at most
          <input
            type="number"
            min={0}
            max={5}
            value={maxDb}
            onChange={(e) => {
              setMaxDb(Math.max(0, Math.min(5, Number(e.target.value) || 0)));
              setLimit(PAGE);
            }}
            aria-label="Maximum number of surfaceome databases listing it"
          />
          of 5 databases
        </label>
      ) : null}
      <label className={styles.minCount}>
        Surface pref. at least
        <input
          type="number"
          min={-100}
          max={100}
          step={5}
          value={minPref ?? ""}
          placeholder="any"
          onChange={(e) => {
            const raw = e.target.value.trim();
            setMinPref(raw === "" ? null : Math.max(-100, Math.min(100, Number(raw))));
            setLimit(PAGE);
          }}
          aria-label="Minimum surface preference (blank for any)"
        />
        <span className={styles.sub}>(blank = any)</span>
      </label>
      <ChipGroup
        label="Tier"
        options={TIER_ORDER}
        labelOf={(t) => TIER_LABEL[t]}
        countOf={tierCount}
        value={tierSel}
        onChange={(v) => {
          setTierSel(v);
          setLimit(PAGE);
        }}
      />
      <span className={styles.filterHint}>
        {tierSel.size === 0 ? (
          "All tiers shown; check tiers to narrow (they combine with OR)"
        ) : (
          <button type="button" className={styles.linkButton} onClick={() => setTierSel(new Set())}>
            show all tiers
          </button>
        )}
      </span>
    </div>
  );
}
