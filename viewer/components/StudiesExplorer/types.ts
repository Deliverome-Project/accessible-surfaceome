import {
  surfacePreference,
  type MethodClass,
  type PresenceEntry,
  type StudyArm,
  type TierCode,
} from "../../lib/surface-proteomics";

export type Tier = TierCode | "none";
export type StudySort = "study" | "year" | "method" | "family" | "sample" | "n" | "overlap" | "status";
export type ProteinSort = "protein" | "name" | "votes" | "tier" | "counted" | "amount" | "pref";

export const ALL_CLASSES: MethodClass[] = ["intact_cell", "fractionation"];
export const PAGE = 200;
/** Above this many selected studies the exact-intersection list stops being readable. */
export const MAX_UPSET = 10;
export const UPSET_ROWS = 15;

export interface Protein {
  acc: string;
  symbol: string;
  deep: boolean;
  name: string;
  /** Source databases (of five) listing it as surface; null when not in the catalog. */
  votes: number | null;
  tier: Tier;
  /** Indices of the selected arms that list it. */
  arms: Set<number>;
  /** Counted arms (anywhere in the compendium) that detect it. */
  nCounted: number;
  /** [value, within-dataset percentile] when exactly one dataset is selected. */
  q: [number, number] | null;
  /** Surface preference (see surfacePreference). */
  pref: ReturnType<typeof surfacePreference>;
  prefRaw: PresenceEntry["p"];
}

/** Preset views over all counted datasets; each has a short link (?view=…). */
export type View = "consensus" | "novel" | "review";
export const VIEWS: View[] = ["consensus", "novel", "review"];
/** Detection floor the two discovery presets start from. */
export const DISCOVERY_MIN = 3;
/** New-candidate defaults: at most this many DB votes, and at least this surface preference. */
export const NOVEL_MAX_DB = 1;
export const NOVEL_MIN_PREF = 10;

export type Choice = View | "compare" | "lookup";

/** Mode: "all" / "any" selected studies, or one exact intersection (sorted arm indices). */
export type Mode = "all" | "any" | `c:${string}`;

export type StudyItem = { arm: StudyArm; i: number };
export type PaperGroup = { pub: string; items: StudyItem[] };
export type ComboRow = { key: string; members: Set<number>; n: number; nShort: number };

/** The starting options, shortest label first; the one-line description shows
 *  for whichever is chosen. */
export const CHOICES: { key: Choice; label: string; desc: (nCounted: number) => string }[] = [
  {
    key: "consensus",
    label: "Consensus list",
    desc: (n) =>
      `Every protein any of the ${n} counted publications detected, ranked by how many unique publications found it.`,
  },
  {
    key: "novel",
    label: "New candidates",
    desc: () =>
      `Detected on intact cells in at least ${DISCOVERY_MIN} counted publications, listed by at most one of the five surfaceome databases, and enriched over background (surface preference +10 or more). All three are adjustable.`,
  },
  {
    key: "review",
    label: "Possible misses",
    desc: () =>
      `Detected in at least ${DISCOVERY_MIN} counted publications and enriched over background (surface preference +10 or more), but our deep dive rates them Low confidence, Uncertain or Not surface: a review list for our own calls.`,
  },
  {
    key: "compare",
    label: "Compare studies",
    desc: () =>
      "Every dataset, one row per paper (expand a paper for its datasets), counted ones first. Tick one dataset to see its proteins, or several to see which proteins they share.",
  },
  {
    key: "lookup",
    label: "Look up a protein",
    desc: () => "Type a symbol, name or accession to see every dataset that detected it.",
  },
];

/** Arm ids in ?arm=, with split-study aliases (e.g. a parent paper id) expanded. */
export function readSelection(aliases: Record<string, string[]>): string[] {
  if (typeof window === "undefined") return [];
  const v = new URLSearchParams(window.location.search).get("arm");
  const ids = v ? v.split(",").filter(Boolean) : [];
  return [...new Set(ids.flatMap((id) => aliases[id] ?? [id]))];
}

/** Bring a table row into view once it has rendered (retries for about a
 *  second: the row appears after the selection and its paper are set). */
export function scrollToRow(id: string, tries = 20) {
  // The browser restores the scroll position when the page finishes
  // loading, which would undo an earlier scroll; wait for that first.
  if (document.readyState !== "complete") {
    window.addEventListener("load", () => setTimeout(() => scrollToRow(id, tries), 0), {
      once: true,
    });
    return;
  }
  const el = document.getElementById(id);
  if (!el) {
    if (tries > 0) setTimeout(() => scrollToRow(id, tries - 1), 50);
    return;
  }
  const top = el.getBoundingClientRect().top + window.scrollY - window.innerHeight / 3;
  window.scrollTo({ top: Math.max(0, top), behavior: "instant" });
}

/** One query parameter, or null (server render / absent). */
export function param(name: string): string | null {
  if (typeof window === "undefined") return null;
  return new URLSearchParams(window.location.search).get(name);
}

/** Write (or clear) query parameters without adding a history entry, so the
 *  page's filters survive clicking through to a protein and coming back. */
export function setParams(values: Record<string, string | null>) {
  const url = new URL(window.location.href);
  for (const [k, v] of Object.entries(values)) {
    if (v) url.searchParams.set(k, v);
    else url.searchParams.delete(k);
  }
  window.history.replaceState(window.history.state, "", url.toString());
}

export function readView(): View | null {
  if (typeof window === "undefined") return null;
  const v = new URLSearchParams(window.location.search).get("view");
  return VIEWS.includes(v as View) ? (v as View) : null;
}

export const pct = (x: number | null) => (x == null ? "—" : `${Math.round(x * 100)}%`);

export function comboKey(arms: Set<number>, selected: number[]): string {
  return selected.filter((i) => arms.has(i)).join(",");
}

/** "Only A", "A and B, not C", "All three" — an exact intersection in words. */
export function describeCombo(
  members: Set<number>,
  selected: number[],
  label: (i: number) => string,
): string {
  const inn = selected.filter((i) => members.has(i)).map(label);
  const out = selected.filter((i) => !members.has(i)).map(label);
  if (!out.length)
    return selected.length === 2 ? "Both" : selected.length === 3 ? "All three" : `All ${selected.length}`;
  if (inn.length === 1) return `Only ${inn[0]}`;
  return `${inn.join(" and ")}, not ${out.join(" or ")}`;
}
