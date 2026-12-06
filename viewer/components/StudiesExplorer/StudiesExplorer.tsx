"use client";

import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import {
  FAMILY_ORDER,
  INCLUDE_OTHER_LABEL,
  INCLUDE_OTHER_PARAM,
  STATUS_ORDER,
  countableOtherConditions,
  countingRule,
  includeOtherHelp,
  loadPresence,
  screenScore,
  shortCitation,
  type ArmStatus,
  type CellGroup,
  type MethodClass,
  type StudyArm,
  type StudyIndex,
} from "../../lib/surface-proteomics";
import { ProteinLookup } from "./ProteinLookup";
import { InfoTip } from "../InfoTip/InfoTip";
import { useTableSort, type SortValue } from "../surfaceome/_shared/useTableSort";
import { StudyTable } from "./StudyTable";
import { SelectionPanel } from "./SelectionPanel";
import {
  ALL_CLASSES,
  CHOICES,
  VIEWS,
  param,
  readSelection,
  readView,
  scrollToRow,
  setParams,
  type Choice,
  type PaperGroup,
  type StudySort,
  type View,
} from "./types";
import styles from "./StudiesExplorer.module.css";

export { ArmSources } from "./StudyBadges";
export type { View } from "./types";

interface Props {
  index: StudyIndex;
}

export function StudiesExplorer({ index }: Props) {
  const arms = index.arms;
  const idxById = useMemo(() => new Map(arms.map((a, i) => [a.id, i])), [arms]);
  const aliases = index.aliases;
  const CLASS_ORDER = useMemo(
    () => ALL_CLASSES.filter((c) => arms.some((a) => a.method_class === c)),
    [arms],
  );
  // Opt-in (?oc=1): also count other conditions whose baseline arm counts.
  // Off by default, so each study counts only its baseline samples.
  const [includeOther, setIncludeOther] = useState(false);
  const counts = useMemo(() => countingRule(arms, includeOther), [arms, includeOther]);
  const nOther = useMemo(() => arms.filter((a) => a.status === "perturbed").length, [arms]);
  const nCountableOther = useMemo(() => countableOtherConditions(arms).length, [arms]);
  const countedIdx = useMemo(() => arms.flatMap((a, i) => (counts(a) ? [i] : [])), [arms, counts]);
  const countedPubCount = useMemo(
    () => new Set(countedIdx.map((i) => arms[i].publication)).size,
    [countedIdx, arms],
  );
  const [query, setQuery] = useState("");
  // Catalog-style chips: nothing checked = no filter; checked values OR together.
  const [statuses, setStatuses] = useState<Set<ArmStatus>>(() => new Set());
  const [classes, setClasses] = useState<Set<MethodClass>>(() => new Set());
  const [cellGroups, setCellGroups] = useState<Set<CellGroup>>(() => new Set());
  const [families, setFamilies] = useState<Set<string>>(() => new Set());
  // The page is prerendered without query parameters, so these have to START at the
  // prerendered defaults and take the URL only after mount — the same shape as the
  // ?arm= effect below. Reading the URL in a useState initializer instead makes the
  // first client render disagree with the HTML it is hydrating (?oc=1 rendered "129
  // counted datasets" over a prerendered "92"), and React answers a text mismatch by
  // throwing the whole prerendered page away and rebuilding it in the browser.
  useEffect(() => {
    const csv = <T,>(name: string): Set<T> =>
      new Set((param(name)?.split(",").filter(Boolean) ?? []) as T[]);
    if (param(INCLUDE_OTHER_PARAM) === "1") setIncludeOther(true);
    const q = param("dq");
    if (q) setQuery(q);
    const st = csv<ArmStatus>("st");
    if (st.size) setStatuses(st);
    const mc = csv<MethodClass>("mc");
    if (mc.size) setClasses(mc);
    const cg = csv<CellGroup>("cg");
    if (cg.size) setCellGroups(cg);
    const fam = csv<string>("fam");
    if (fam.size) setFamilies(fam);
  }, []);
  const FAMILIES = useMemo(
    () => FAMILY_ORDER.filter((f) => arms.some((a) => a.family === f)),
    [arms],
  );
  const familyLabel = useMemo(
    () => new Map(arms.map((a) => [a.family, a.family_label])),
    [arms],
  );
  // ?det=ACC (from a gene page): only the datasets that detected that protein.
  // Read after mount: the static HTML has no query string, so reading it
  // during the first render would not match the server markup.
  const [det, setDet] = useState<string | null>(null);
  useEffect(() => setDet(param("det")), []);
  const [detHits, setDetHits] = useState<{ set: Set<number>; symbol: string } | null>(null);
  useEffect(() => {
    if (!det) {
      setDetHits(null);
      return;
    }
    let live = true;
    loadPresence(det).then(
      ({ entry }) => live && setDetHits({ set: new Set(entry?.a ?? []), symbol: entry?.s || det }),
      () => live && setDetHits({ set: new Set(), symbol: det }),
    );
    return () => {
      live = false;
    };
  }, [det]);
  useEffect(() => {
    setParams({
      dq: query.trim() || null,
      st: [...statuses].join(",") || null,
      mc: [...classes].join(",") || null,
      cg: [...cellGroups].join(",") || null,
      fam: [...families].join(",") || null,
      det,
      [INCLUDE_OTHER_PARAM]: includeOther ? "1" : null,
    });
  }, [query, statuses, classes, cellGroups, families, det, includeOther]);
  // Papers opened to show their datasets.
  const [expanded, setExpanded] = useState<Set<string>>(new Set());
  const toggleExpanded = (pub: string) =>
    setExpanded((prev) => {
      const next = new Set(prev);
      if (next.has(pub)) next.delete(pub);
      else next.add(pub);
      return next;
    });
  const [selected, setSelected] = useState<number[]>([]);
  const [view, setView] = useState<View | null>(null);
  // Hand-picked modes; a preset view takes precedence when set.
  // The study table is the landing state; a preset view replaces it.
  const [mode, setMode] = useState<"compare" | "lookup" | null>("compare");
  const [pickOpen, setPickOpen] = useState(true);
  const { sortKey, sortDir, onSort, reset, ariaSort, sortRows } = useTableSort<StudySort>();
  const showResults = () => {
    setPickOpen(false);
    requestAnimationFrame(() =>
      document.getElementById("results")?.scrollIntoView({ behavior: "smooth", block: "start" }),
    );
  };

  // Selection lives in ?arm=a,b so a gene page's dots can deep-link to a study.
  useEffect(() => {
    const v = readView();
    const ids = v ? [] : readSelection(aliases ?? {});
    const sel = v
      ? countedIdx
      : ids.map((id) => idxById.get(id)).filter((i): i is number => i !== undefined);
    setView(v);
    setSelected(sel);
    if (!v && sel.length) {
      // Arriving from a link (a gene page dot, an email): open each linked
      // dataset's paper in the table and bring the first one into view.
      setMode("compare");
      setExpanded(new Set(sel.map((i) => arms[i].publication)));
      if (sel.length > 1 && param("pf")) {
        // A link that also names a protein (?pf=DPP4) is a comparison to read, not a
        // selection to make: open on the results with the picker folded away.
        setPickOpen(false);
        requestAnimationFrame(() =>
          document.getElementById("results")?.scrollIntoView({ behavior: "smooth", block: "start" }),
        );
      } else {
        scrollToRow(`arm-${arms[sel[0]].id}`);
      }
    }
    // Read the URL once; a later change of counting rule is handled below.
  }, [idxById, aliases, arms]);
  const updateSelected = useCallback(
    (next: number[], nextView: View | null = null) => {
      setSelected(next);
      setView(nextView);
      const url = new URL(window.location.href);
      url.searchParams.delete("arm");
      url.searchParams.delete("view");
      if (nextView) url.searchParams.set("view", nextView);
      else if (next.length) url.searchParams.set("arm", next.map((i) => arms[i].id).join(","));
      window.history.replaceState(null, "", url.toString());
    },
    [arms],
  );
  // A preset view runs over every counted dataset, so it follows the toggle.
  const viewRef = useRef(view);
  viewRef.current = view;
  useEffect(() => {
    if (viewRef.current) setSelected(countedIdx);
  }, [countedIdx]);
  const openView = (v: View) => {
    setMode(null);
    updateSelected(countedIdx, v);
    showResults();
  };
  const choose = (c: Choice) => {
    if (c === "compare" || c === "lookup") {
      setMode(c);
      updateSelected([]);
      setPickOpen(true);
      requestAnimationFrame(() =>
        document.getElementById(c === "compare" ? "dataset-search" : "protein-lookup")?.focus(),
      );
    } else openView(c);
  };
  const active: Choice | null = view ?? mode;
  const toggle = (i: number) =>
    updateSelected(selected.includes(i) ? selected.filter((x) => x !== i) : [...selected, i]);

  const q = query.trim().toLowerCase();
  const visible = arms
    .map((arm, i) => ({ arm, i }))
    .filter(
      ({ arm, i }) =>
        (!det || (detHits !== null && detHits.set.has(i))) &&
        (statuses.size === 0 || statuses.has(arm.status)) &&
        (classes.size === 0 || classes.has(arm.method_class)) &&
        (cellGroups.size === 0 || (arm.cell_group != null && cellGroups.has(arm.cell_group))) &&
        (families.size === 0 || families.has(arm.family)) &&
        (!q ||
          [arm.name, arm.first_author, arm.sample, arm.family_label, arm.journal, arm.pmid, String(arm.year)]
            .filter(Boolean)
            .join(" ")
            .toLowerCase()
            .includes(q)),
    );
  const comparators: Record<StudySort, (r: { arm: StudyArm }) => SortValue> = {
    study: (r) => shortCitation(r.arm),
    year: (r) => r.arm.year ?? 0,
    method: (r) => r.arm.method_class,
    family: (r) => FAMILY_ORDER.indexOf(r.arm.family as (typeof FAMILY_ORDER)[number]),
    sample: (r) => r.arm.sample ?? "",
    n: (r) => r.arm.n_proteins,
    overlap: (r) => screenScore(r.arm).value ?? -1,
    status: (r) => STATUS_ORDER.indexOf(r.arm.status),
  };
  const rows = sortRows(visible, comparators);
  const maxN = Math.max(...arms.map((a) => a.n_proteins));

  // Default order (no column sorted): counted datasets first, then by
  // status, newest first.
  const ordered =
    sortKey === null
      ? [...visible].sort(
          (a, b) =>
            Number(counts(b.arm)) - Number(counts(a.arm)) ||
            STATUS_ORDER.indexOf(a.arm.status) - STATUS_ORDER.indexOf(b.arm.status) ||
            (b.arm.year ?? 0) - (a.arm.year ?? 0) ||
            shortCitation(a.arm).localeCompare(shortCitation(b.arm)),
        )
      : rows;
  // One row per paper, placed where its first dataset falls in that order.
  const groups: PaperGroup[] = [];
  {
    const at = new Map<string, number>();
    for (const r of ordered) {
      const k = at.get(r.arm.publication);
      if (k === undefined) {
        at.set(r.arm.publication, groups.length);
        groups.push({ pub: r.arm.publication, items: [r] });
      } else groups[k].items.push(r);
    }
  }
  // A search or a gene filter opens every matching paper.
  const autoOpen = q.length > 0 || det !== null;

  return (
    <div className={styles.wrap}>
      <section className={styles.start} aria-label="Where to start">
        <div className={styles.startRow} role="group" aria-label="Where to start">
          <span className={`label-mono ${styles.startLabel}`}>Start with</span>
          <InfoTip wide align="start" label="About the starting views">
            The three preset views, each over every counted dataset:
            <ul className={styles.tipList}>
              {CHOICES.filter((c) => VIEWS.includes(c.key as View)).map((c) => (
                <li key={c.key}>
                  <strong>{c.label}:</strong> {c.desc(countedPubCount)}
                </li>
              ))}
            </ul>
          </InfoTip>
          {CHOICES.map((c) => (
            <button
              key={c.key}
              type="button"
              className={styles.startOption}
              data-on={active === c.key ? "true" : "false"}
              aria-pressed={active === c.key}
              onClick={() => choose(c.key)}
            >
              {c.label}
            </button>
          ))}
        </div>
        <p className={styles.startDesc}>
          {CHOICES.find((c) => c.key === (active ?? "compare"))?.desc(countedPubCount)}
        </p>
        {nOther > 0 ? (
          <p className={styles.otherNote} data-on={includeOther ? "true" : "false"}>
            {includeOther
              ? `Counting other conditions (not the default): ${nCountableOther} senescent, infected, knockout, treated or diseased datasets count alongside their studies' baselines.`
              : `Each study counts only its baseline samples. The same studies' ${nOther} other-condition datasets (senescent, infected, knockout, treated or diseased samples) are listed but not counted.`}{" "}
            <label className={styles.otherToggle}>
              <input
                type="checkbox"
                checked={includeOther}
                onChange={(e) => setIncludeOther(e.target.checked)}
              />{" "}
              {INCLUDE_OTHER_LABEL}
            </label>
            <InfoTip wide align="start" label={`About ${INCLUDE_OTHER_LABEL.toLowerCase()}`}>
              {includeOtherHelp(nCountableOther, nOther)}
            </InfoTip>
          </p>
        ) : null}
        {active === "lookup" ? <ProteinLookup /> : null}
      </section>

      {active === "compare" ? (
        <StudyTable
          index={index}
          arms={arms}
          selected={selected}
          counts={counts}
          pickOpen={pickOpen}
          setPickOpen={setPickOpen}
          query={query}
          setQuery={setQuery}
          statuses={statuses}
          setStatuses={setStatuses}
          cellGroups={cellGroups}
          setCellGroups={setCellGroups}
          classes={classes}
          setClasses={setClasses}
          families={families}
          setFamilies={setFamilies}
          classOrder={CLASS_ORDER}
          familyOrder={FAMILIES}
          familyLabel={familyLabel}
          det={det}
          setDet={setDet}
          detHits={detHits}
          rowsCount={rows.length}
          groups={groups}
          autoOpen={autoOpen}
          expanded={expanded}
          toggleExpanded={toggleExpanded}
          maxN={maxN}
          toggle={toggle}
          updateSelected={updateSelected}
          sortKey={sortKey}
          sortDir={sortDir}
          onSort={onSort}
          resetSort={reset}
          ariaSort={ariaSort}
        />
      ) : null}

      {active === "compare" && selected.length > 0 && pickOpen ? (
        <div className={styles.stickyBar} role="region" aria-label="Selection">
          <span>
            <strong>{selected.length}</strong> dataset{selected.length === 1 ? "" : "s"} selected
          </span>
          <button type="button" className={styles.primaryButton} onClick={showResults}>
            Show results ↓
          </button>
          <button type="button" className={styles.linkButton} onClick={() => updateSelected([])}>
            clear
          </button>
        </div>
      ) : null}

      {selected.length > 0 && (view || active === "compare") ? (
        <div id="results" className={styles.results}>
          <SelectionPanel
            arms={arms}
            selected={selected}
            countedIdx={countedIdx}
            counts={counts}
            view={
              view ??
              (selected.length === countedIdx.length && countedIdx.every((i) => selected.includes(i))
                ? "consensus"
                : null)
            }
          />
        </div>
      ) : null}
    </div>
  );
}
