/**
 * Build-time (Node) reads of the committed surface-proteomics data, for
 * server components that bake a per-protein count into a page.
 */
import { existsSync, readFileSync } from "node:fs";
import path from "node:path";
import {
  baseAccession,
  countingRule,
  isCounted,
  surfacePreference,
  type PrefVerdict,
  type PresenceShard,
  type StudyIndex,
} from "./surface-proteomics";
import type { CatalogRow } from "./surfaceome";

const DIR = path.join(process.cwd(), "public", "data", "surface-proteomics");

export interface ProteomicsRowSummary {
  counted: number;
  pref?: PrefVerdict;
  prefMean?: number;
}

/** Base accession → unique counted publication count + surface-vs-background preference (only counted > 0). */
export function proteomicsSummaryByAccession(): Map<string, ProteomicsRowSummary> {
  const out = new Map<string, ProteomicsRowSummary>();
  const indexPath = path.join(DIR, "studies.json");
  if (!existsSync(indexPath)) return out;
  const index = JSON.parse(readFileSync(indexPath, "utf8")) as StudyIndex;
  const counted = new Set(index.arms.flatMap((a, i) => (isCounted(a) ? [i] : [])));
  for (let i = 0; i < index.n_shards; i++) {
    const shard = JSON.parse(
      readFileSync(path.join(DIR, "presence", `${String(i).padStart(2, "0")}.json`), "utf8"),
    ) as PresenceShard;
    for (const [acc, e] of Object.entries(shard)) {
      const pubs = new Set<string>();
      for (const j of e.a) {
        if (counted.has(j)) pubs.add(index.arms[j].publication);
      }
      const n = pubs.size;
      if (!n) continue;
      const { verdict, mean } = surfacePreference(e.p);
      out.set(
        acc,
        verdict != null && mean != null
          ? { counted: n, pref: verdict, prefMean: mean }
          : { counted: n },
      );
    }
  }
  return out;
}

/** Base accession → number of unique counted publications detecting it (only > 0). */
export function countedByAccession(): Map<string, number> {
  const out = new Map<string, number>();
  for (const [acc, s] of proteomicsSummaryByAccession()) out.set(acc, s.counted);
  return out;
}

/**
 * Counted datasets, papers and distinct proteins under one counting rule:
 * baseline only (the default) or with the opt-in other conditions. Read
 * from the committed presence shards so the page's headline agrees with
 * what the study table shows under the same switch.
 */
export function countedTotals(includeOther: boolean): {
  datasets: number;
  papers: number;
  proteins: number;
} {
  const indexPath = path.join(DIR, "studies.json");
  if (!existsSync(indexPath)) return { datasets: 0, papers: 0, proteins: 0 };
  const index = JSON.parse(readFileSync(indexPath, "utf8")) as StudyIndex;
  const counts = countingRule(index.arms, includeOther);
  const counted = new Set(index.arms.flatMap((a, i) => (counts(a) ? [i] : [])));
  let proteins = 0;
  for (let i = 0; i < index.n_shards; i++) {
    const shard = JSON.parse(
      readFileSync(path.join(DIR, "presence", `${String(i).padStart(2, "0")}.json`), "utf8"),
    ) as PresenceShard;
    for (const e of Object.values(shard)) if (e.a.some((j) => counted.has(j))) proteins++;
  }
  return {
    datasets: counted.size,
    papers: new Set([...counted].map((i) => index.arms[i].publication)).size,
    proteins,
  };
}

/** Number of unique counted publications, for column headers and tooltips. */
export function nCountedDatasets(): number {
  const indexPath = path.join(DIR, "studies.json");
  if (!existsSync(indexPath)) return 0;
  const index = JSON.parse(readFileSync(indexPath, "utf8")) as StudyIndex;
  return new Set(index.arms.filter(isCounted).map((a) => a.publication)).size;
}

/** Attach `sp_counted` (+ surface-vs-background preference when available) to catalog rows. */
export function withProteomicsCounts(rows: CatalogRow[]): CatalogRow[] {
  const summary = proteomicsSummaryByAccession();
  return rows.map((r) => {
    const s = r.uniprot ? summary.get(baseAccession(r.uniprot)) : undefined;
    if (!s) return r;
    return s.pref != null && s.prefMean != null
      ? { ...r, sp_counted: s.counted, sp_pref: s.pref, sp_pref_mean: s.prefMean }
      : { ...r, sp_counted: s.counted };
  });
}
