"use client";

import { useEffect, useMemo, useRef, useState } from "react";
import {
  STATUS_HELP,
  TIER_ORDER,
  armStatusLabel,
  letter,
  loadAllPresence,
  shortCitation,
  surfacePreference,
  tierOf,
  type PresenceShard,
  type StudyArm,
} from "../../lib/surface-proteomics";
import { SortResetButton } from "../surfaceome/_shared/SortResetButton";
import { useTableSort } from "../surfaceome/_shared/useTableSort";
import { MethodsPanel } from "./MethodsPanel";
import { OutsideModeHint } from "./StudyBadges";
import { IntersectionsPanel } from "./IntersectionsPanel";
import { ProteinResultsTable } from "./ProteinResultsTable";
import { SelectionControls, SelectionHeader, downloadProteinsCsv } from "./SelectionControls";
import {
  DISCOVERY_MIN,
  MAX_UPSET,
  NOVEL_MAX_DB,
  NOVEL_MIN_PREF,
  PAGE,
  comboKey,
  param,
  setParams,
  type ComboRow,
  type Mode,
  type Protein,
  type ProteinSort,
  type Tier,
  type View,
} from "./types";
import styles from "./StudiesExplorer.module.css";

export function SelectionPanel({
  arms,
  selected,
  countedIdx,
  counts,
  view,
}: {
  arms: StudyArm[];
  selected: number[];
  countedIdx: number[];
  /** The page's counting rule (baseline only, or with other conditions). */
  counts: (arm: StudyArm) => boolean;
  /** A preset over all counted datasets, or null for a hand-picked selection. */
  view: View | null;
}) {
  const consensus = view !== null;
  const [presence, setPresence] = useState<PresenceShard | null>(null);
  const [error, setError] = useState(false);
  // Bumped by the retry button, to re-run the load effect after a failure.
  const [attempt, setAttempt] = useState(0);
  // Filters start from the URL (pf, tiers, min, mode, ps) so Back restores them.
  const restored = useRef(
    param("pf") != null || param("tiers") != null || param("min") != null || param("mode") != null,
  );
  // These may read the URL during render, unlike the page's own parameters above: this
  // panel renders nothing but "Loading protein lists…" until the shards arrive on the
  // client, so none of it reaches the prerendered HTML and none of it can mismatch on
  // hydration. Anything moved above that early return has to move into an effect.
  const [filter, setFilter] = useState(() => param("pf") ?? "");
  const [mode, setMode] = useState<Mode>(() => (param("mode") as Mode | null) ?? "any");
  // Same as the catalog's tier filter: nothing checked = every tier; checked tiers OR together.
  const [tierSel, setTierSel] = useState<Set<Tier>>(
    () => new Set((param("tiers")?.split(",").filter(Boolean) ?? []) as Tier[]),
  );
  const [limit, setLimit] = useState(PAGE);
  const [minCounted, setMinCounted] = useState(() => Number(param("min")) || 1);
  const [maxDb, setMaxDb] = useState(() => (param("maxdb") != null ? Number(param("maxdb")) : NOVEL_MAX_DB));
  // null = no surface-preference requirement.
  // Discovery views default to +10; the consensus list and comparisons to no filter.
  const prefDefault = view === "novel" || view === "review" ? NOVEL_MIN_PREF : null;
  const [minPref, setMinPref] = useState<number | null>(() =>
    param("minpref") === "any"
      ? null
      : param("minpref") != null
        ? Number(param("minpref"))
        : prefDefault,
  );
  useEffect(() => {
    // Keep filters restored from the URL on first mount; reset them on a later view change.
    if (restored.current) return;
    setMinCounted(view === "novel" || view === "review" ? DISCOVERY_MIN : 1);
    // Database-absent detections are dominated by abundant ER / cytosolic
    // background; start from the ones our deep dive also calls surface.
    setTierSel(new Set());
    setMaxDb(NOVEL_MAX_DB);
    setMinPref(view === "novel" || view === "review" ? NOVEL_MIN_PREF : null);
  }, [view]);
  const { sortKey, sortDir, onSort, reset, ariaSort, sortRows } = useTableSort<ProteinSort>(
    (() => {
      const [k, d] = (param("ps") ?? "").split(":");
      return k ? { key: k as ProteinSort, dir: d === "desc" ? "desc" : "asc" } : undefined;
    })(),
  );
  useEffect(() => {
    setParams({
      pf: filter.trim() || null,
      tiers: [...tierSel].join(",") || null,
      min: minCounted > 1 ? String(minCounted) : null,
      mode: mode !== "any" ? mode : null,
      ps: sortKey ? `${sortKey}:${sortDir}` : null,
      maxdb: view === "novel" && maxDb !== NOVEL_MAX_DB ? String(maxDb) : null,
      minpref: minPref !== prefDefault ? (minPref == null ? "any" : String(minPref)) : null,
    });
  }, [filter, tierSel, minCounted, mode, sortKey, sortDir, maxDb, minPref, view, prefDefault]);

  useEffect(() => {
    let live = true;
    setError(false);
    loadAllPresence().then(
      (p) => live && setPresence(p),
      () => live && setError(true),
    );
    return () => {
      live = false;
    };
  }, [attempt]);
  // An intersection stops making sense once the selection changes under it.
  const selKey = selected.join(",");
  useEffect(() => {
    if (restored.current) {
      // Restored from the URL: keep it this once, then behave normally.
      restored.current = false;
      return;
    }
    // Every protein any selected dataset detected; "In all" narrows to the shared ones.
    setMode("any");
    setLimit(PAGE);
  }, [selKey]);

  const counted = useMemo(() => new Set(countedIdx), [countedIdx]);
  const countedPubCount = useMemo(
    () => new Set(countedIdx.map((i) => arms[i].publication)).size,
    [countedIdx, arms],
  );
  const proteins = useMemo<Protein[]>(() => {
    if (!presence) return [];
    const sel = new Set(selected);
    const out: Protein[] = [];
    for (const [acc, e] of Object.entries(presence)) {
      const hit = e.a.filter((i) => sel.has(i));
      if (!hit.length) continue;
      out.push({
        acc,
        symbol: e.s,
        deep: e.d === 1,
        name: e.n ?? "",
        votes: e.v ?? null,
        tier: tierOf(e),
        arms: new Set(hit),
        nCounted: new Set(e.a.filter((i) => counted.has(i)).map((i) => arms[i].publication)).size,
        q: selected.length === 1 ? (e.q?.[String(selected[0])] ?? null) : null,
        pref: surfacePreference(e.p),
        prefRaw: e.p,
      });
    }
    return out;
  }, [presence, selected, counted, arms]);

  const combos = useMemo<ComboRow[]>(() => {
    if (selected.length < 2 || selected.length > MAX_UPSET) return [];
    const m = new Map<string, ComboRow>();
    for (const p of proteins) {
      const key = comboKey(p.arms, selected);
      let c = m.get(key);
      if (!c) {
        c = { key, members: new Set(p.arms), n: 0, nShort: 0 };
        m.set(key, c);
      }
      c.n += 1;
      if (p.tier === "canonical" || p.tier === "likely") c.nShort += 1;
    }
    return [...m.values()].sort((a, b) => b.n - a.n || b.members.size - a.members.size);
  }, [proteins, selected]);

  if (error)
    return (
      <p className={styles.empty} role="alert">
        Protein lists could not be loaded.{" "}
        <button type="button" className={styles.linkButton} onClick={() => setAttempt((n) => n + 1)}>
          Try again
        </button>
      </p>
    );
  if (!presence) return <p className={styles.empty}>Loading protein lists…</p>;

  const single = selected.length === 1;
  // Past MAX_UPSET a per-dataset legend and dot columns are noise; the counts carry it.
  const wide = selected.length > MAX_UPSET;
  const label = (i: number) => letter(selected.indexOf(i));
  const inAll = proteins.filter((p) => p.arms.size === selected.length).length;
  const f = filter.trim().toUpperCase();
  const inMode = proteins.filter((p) => {
    if (mode === "all") return p.arms.size === selected.length;
    if (mode.startsWith("c:")) return comboKey(p.arms, selected) === mode.slice(2);
    return true;
  });
  // Everything but the tier chips, so each chip's count is what checking it adds.
  const preTier = inMode.filter(
    (p) =>
      p.nCounted >= minCounted &&
      (view !== "novel" || (p.votes ?? 0) <= maxDb) &&
      (minPref == null || (p.pref.mean ?? -Infinity) >= minPref) &&
      (view !== "review" || p.tier === "low" || p.tier === "uncertain" || p.tier === "no"),
  );
  const filtered = preTier.filter(
    (p) =>
      (tierSel.size === 0 || tierSel.has(p.tier)) &&
      (!f ||
        p.acc.includes(f) ||
        p.symbol.toUpperCase().includes(f) ||
        p.name.toUpperCase().includes(f)),
  );
  // Default order: most-detected first, so the strongest surface evidence leads.
  const shown =
    sortKey === null
      ? [...filtered].sort(
          (a, b) =>
            // New candidates lead with enrichment over background.
            (view === "novel" || view === "review"
              ? (b.pref.mean ?? -999) - (a.pref.mean ?? -999)
              : 0) ||
            (consensus
              ? b.nCounted - a.nCounted || b.arms.size - a.arms.size
              : b.arms.size - a.arms.size || b.nCounted - a.nCounted) ||
            Number(!a.symbol) - Number(!b.symbol) ||
            (a.symbol || a.acc).localeCompare(b.symbol || b.acc),
        )
      : sortRows(filtered, {
          protein: (p) => p.symbol || `~${p.acc}`,
          name: (p) => p.name || "~",
          votes: (p) => p.votes ?? -1,
          tier: (p) => TIER_ORDER.indexOf(p.tier),
          counted: (p) => p.nCounted,
          // Missing values sort last in either direction.
          amount: (p) => p.q?.[1] ?? (sortDir === "asc" ? Infinity : -Infinity),
          pref: (p) => p.pref.mean ?? (sortDir === "asc" ? Infinity : -Infinity),
        });
  const tierCount = (t: Tier) => preTier.filter((p) => p.tier === t).length;
  const modeLabel =
    mode === "all"
      ? selected.length === 2
        ? "in both selected datasets"
        : `in all ${selected.length} selected datasets`
      : mode === "any"
        ? "in any selected dataset"
        : `in exactly ${mode
            .slice(2)
            .split(",")
            .map((i) => label(Number(i)))
            .join(" + ")}`;

  const nCanonical = proteins.filter((p) => p.tier === "canonical").length;
  const nLikely = proteins.filter((p) => p.tier === "likely").length;

  return (
    <section className={styles.panel} aria-label="Selected studies">
      <SelectionHeader
        view={view}
        consensus={consensus}
        single={single}
        arms={arms}
        selected={selected}
        proteinsCount={proteins.length}
        inAll={inAll}
        minCounted={minCounted}
        maxDb={maxDb}
        minPref={minPref}
        nCanonical={nCanonical}
        nLikely={nLikely}
      />

      {!single && wide ? null : !single ? (
        <ol className={styles.legend}>
          {selected.map((i) => (
            <li key={i}>
              <span className={styles.letter}>{label(i)}</span>
              <span>
                <strong>{shortCitation(arms[i])}</strong> · {arms[i].name}{" "}
                <span className={styles.sub}>
                  ({arms[i].n_proteins.toLocaleString("en-US")} proteins
                  {counts(arms[i]) ? "" : `; ${armStatusLabel(arms[i]).toLowerCase()}, not counted`})
                </span>
              </span>
            </li>
          ))}
        </ol>
      ) : null}

      {single && !counts(arms[selected[0]]) ? (
        <p className={styles.caveat}>{STATUS_HELP[arms[selected[0]].status]}</p>
      ) : null}
      {single && !consensus ? <MethodsPanel key={arms[selected[0]].id} arm={arms[selected[0]]} /> : null}
      {!single && selected.some((i) => !counts(arms[i])) ? (
        <p className={styles.caveat}>
          The selection includes datasets that are not counted as surface evidence (held, high background, pre-filtered by surface annotation, membrane fractions, or other conditions of a study&apos;s samples).
        </p>
      ) : null}

      {combos.length > 0 ? (
        <IntersectionsPanel
          arms={arms}
          selected={selected}
          proteins={proteins}
          combos={combos}
          mode={mode}
          setMode={setMode}
          setLimit={setLimit}
          label={label}
        />
      ) : !single ? (
        <p className={styles.sub}>
          {consensus
            ? "Intersections are shown when you compare up to " + MAX_UPSET + " datasets."
            : `Select ${MAX_UPSET} or fewer datasets to see their exact intersections; the protein list below works for any selection.`}
        </p>
      ) : null}

      <h3 className={styles.subTitle}>Proteins {single || consensus ? "" : modeLabel}</h3>
      <SelectionControls
        view={view}
        single={single}
        consensus={consensus}
        selected={selected}
        countedCount={countedPubCount}
        filter={filter}
        setFilter={setFilter}
        mode={mode}
        setMode={setMode}
        minCounted={minCounted}
        setMinCounted={setMinCounted}
        maxDb={maxDb}
        setMaxDb={setMaxDb}
        minPref={minPref}
        setMinPref={setMinPref}
        tierSel={tierSel}
        setTierSel={setTierSel}
        tierCount={tierCount}
        setLimit={setLimit}
        label={label}
      />
      <p className={styles.linkHint}>
        Click a protein name to open its page in the Surfaceome viewer, with the full evidence
        record. Names in gray were not deep-dived, so they link to their UniProt entry instead.
      </p>
      {shown.length === 0 && f && mode !== "any" ? (
        <OutsideModeHint
          matches={proteins.filter(
            (p) =>
              p.acc.includes(f) ||
              p.symbol.toUpperCase().includes(f) ||
              p.name.toUpperCase().includes(f),
          )}
          total={selected.length}
          onAny={() => setMode("any")}
        />
      ) : null}
      <div className={styles.count}>
        {shown.length.toLocaleString("en-US")} protein{shown.length === 1 ? "" : "s"}
        <button
          type="button"
          className={styles.linkButton}
          onClick={() => downloadProteinsCsv({ arms, selected, single, shown })}
        >
          download CSV
        </button>
        <SortResetButton visible={sortKey !== null} onReset={reset} />
      </div>

      <ProteinResultsTable
        arms={arms}
        selected={selected}
        countedCount={countedPubCount}
        shown={shown}
        limit={limit}
        setLimit={setLimit}
        single={single}
        wide={wide}
        label={label}
        sortKey={sortKey}
        sortDir={sortDir}
        onSort={onSort}
        ariaSort={ariaSort}
      />
    </section>
  );
}
