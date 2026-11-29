/*
 * Deep-dive gene index (`/v1/genes`) + schema-version freshness tracking.
 */

import {
  DEFAULT_API_BASE,
  FETCH_TIMEOUT_MS,
  INDEX_FETCH_ATTEMPTS,
  INDEX_RETRY_DELAYS_MS,
  RECORD_FETCH_CACHE,
} from "./config";
import { loadGeneNamesMap } from "./gene-names";

/**
 * The set of genes that have a viewable deep-dive page. Sourced from the
 * Worker's `/v1/genes` endpoint, which lists the `surface_annotation`
 * rows in public D1 — the authoritative deep-dive store. Drives which
 * gene pages `generateStaticParams` emits.
 *
 * Returns `[]` ONLY under `SURFACEOME_API_BASE=local` (or empty) so the
 * offline CI smoke build emits no gene routes; the Pages-side build runs
 * against the real Worker and emits the full set.
 *
 * On a real Worker error it now THROWS (retry-on-5xx, mirroring
 * `loadCatalog`) rather than returning `[]`. An empty list is not a
 * benign "no extra routes" state: `loadCatalog` reconciles every catalog
 * row's `deep_dive` flag against this set, so a silent `[]` would drop
 * all gene routes AND mark every row non-deep-dive — shipping a viewer
 * with no gene pages and no error. The build must fail loudly instead,
 * exactly like the catalog fetch.
 */
/** One deep-dive gene in the index: its symbol plus whether its published
 *  record is `stale` — i.e. its declared `schema_version` lags the current
 *  observed target (the highest `schema_version` seen across the cohort,
 *  computed per-fetch by :func:`maxSchemaVersion`). The per-gene
 *  `schema_version` is read straight off the Worker's `/v1/genes` index
 *  (D1 column `surface_annotation.schema_version`), so the freshness
 *  signal updates the moment a re-annotated record lands in D1 — no
 *  manifest to regenerate, no constant to bump. The GeneJump dropdown
 *  colors each entry's freshness dot from this flag (amber = stale,
 *  green = current). */
export interface GeneEntry {
  symbol: string;
  stale: boolean;
  synonyms?: string[];
}

/** Hard-coded fallback when `/v1/genes` returns zero entries with a
 *  `schema_version` field (offline-stub build, malformed payload, very
 *  early bring-up). The cohort-observed max is preferred whenever it's
 *  computable; this only fires as a safety net.
 *
 *  Update this string if the Pydantic `SurfaceomeRecord.schema_version`
 *  default moves AND the entire cohort is empty (unlikely after bring-up).
 *  In normal operation it has no effect on the freshness dot — the
 *  observed-max wins. */
const FALLBACK_SCHEMA_VERSION = "2.9.0";

/** Cohort-wide current `schema_version` — derived from `/v1/genes` on
 *  the most recent call to :func:`listSurfaceomeGeneEntries`. Initialized
 *  to the fallback so the first import has a sensible value before the
 *  Worker fetch runs; replaced with the observed max after each fetch.
 *  Exported for any caller that wants to display "current schema
 *  version: X" (none today; reserved for future use). */
export let CURRENT_RECORD_SCHEMA_VERSION: string = FALLBACK_SCHEMA_VERSION;

/** Compare two semver-shaped `"major.minor.patch"` strings numerically.
 *  Returns negative / 0 / positive in the standard sort order. Falls
 *  back to lexical comparison for non-numeric components so it doesn't
 *  throw on a malformed value (just sorts it conservatively). */
function _semverCmp(a: string, b: string): number {
  const pa = a.split(".");
  const pb = b.split(".");
  const len = Math.max(pa.length, pb.length);
  for (let i = 0; i < len; i++) {
    const na = parseInt(pa[i] ?? "0", 10);
    const nb = parseInt(pb[i] ?? "0", 10);
    if (Number.isNaN(na) || Number.isNaN(nb)) {
      return (pa[i] ?? "").localeCompare(pb[i] ?? "");
    }
    if (na !== nb) return na - nb;
  }
  return 0;
}

/** Pick the highest `schema_version` from an iterable of strings (skipping
 *  `null` / `undefined` / empty). Returns `null` when no real version is
 *  present so the caller can fall back to its preferred default. */
export function maxSchemaVersion(
  versions: Iterable<string | undefined | null>,
): string | null {
  let best: string | null = null;
  for (const v of versions) {
    if (!v) continue;
    if (best === null || _semverCmp(v, best) > 0) best = v;
  }
  return best;
}

let _geneEntriesPromise: Promise<GeneEntry[]> | null = null;

/**
 * Deep-dive genes WITH each gene's declared `schema_version`. This is the
 * single primitive behind the gene list: `listSurfaceomeGenes()` projects
 * it to symbols, so the Worker's `/v1/genes` index is fetched at most once
 * per build (the result is memoized).
 */
export async function listSurfaceomeGeneEntries(): Promise<GeneEntry[]> {
  if (_geneEntriesPromise) return _geneEntriesPromise;
  _geneEntriesPromise = _listSurfaceomeGeneEntriesImpl();
  return _geneEntriesPromise;
}

export async function listSurfaceomeGenes(): Promise<string[]> {
  return (await listSurfaceomeGeneEntries()).map((e) => e.symbol);
}

async function _listSurfaceomeGeneEntriesImpl(): Promise<GeneEntry[]> {
  const base = (process.env.SURFACEOME_API_BASE ?? DEFAULT_API_BASE).trim();
  // Offline-build stub stays a benign empty list: the GitHub-Actions
  // viewer-build smoke sets SURFACEOME_API_BASE=local and expects zero
  // gene routes (the Pages-side build does the real fetch).
  if (base === "local" || !base) return [];
  // Retry-on-5xx loop mirroring loadCatalog. /v1/genes is a small
  // payload, but the Worker brushes Cloudflare's per-request CPU cap when
  // D1 is cold, so intermittent 503s are normal and recover on the next
  // call. Retries per INDEX_RETRY_DELAYS_MS; 4xx is deterministic so we
  // break and surface it without retrying.
  let res: Response | null = null;
  let lastStatus: number | null = null;
  for (let attempt = 0; attempt < INDEX_FETCH_ATTEMPTS; attempt += 1) {
    const controller = new AbortController();
    const timer = setTimeout(() => controller.abort(), FETCH_TIMEOUT_MS);
    try {
      // Same dev/prod pattern as RECORD_FETCH_CACHE: force-cache in prod
      // so the static export bakes the gene list, no-store in dev so the
      // freshness-dot auto-derive sees the live cohort. Without this,
      // Next dev's fetch-cache persists across restarts and the
      // auto-derived current-schema-version reads off a frozen cohort
      // (the symptom: gene republished at 2.9.0 still reads amber because
      // the cached /v1/genes payload only has the pre-republish 1.1.0).
      res = await fetch(`${base}/v1/genes`, {
        cache: RECORD_FETCH_CACHE,
        signal: controller.signal,
      });
    } finally {
      clearTimeout(timer);
    }
    if (res.ok) break;
    lastStatus = res.status;
    // Don't retry on 4xx — those are deterministic.
    if (res.status < 500) break;
    if (attempt < INDEX_FETCH_ATTEMPTS - 1) {
      const delay = INDEX_RETRY_DELAYS_MS[attempt];
      await new Promise((r) => setTimeout(r, delay));
    }
  }
  if (!res || !res.ok) {
    throw new Error(
      `${base}/v1/genes returned ${lastStatus ?? "no-response"} ` +
        `after ${INDEX_FETCH_ATTEMPTS} attempts`,
    );
  }
  const data = (await res.json()) as {
    genes?: Array<{
      gene_symbol?: string;
      schema_version?: string;
      prompt_corpus_version?: string;
    }>;
  };
  // Map symbol → (schema_version, prompt_corpus_version) straight off
  // the Worker payload. ``prompt_corpus_version`` joined the
  // ``surface_annotation`` row in 2026-06: the freshness dot now
  // tracks BOTH coordinates so a re-annotation under the same schema
  // but a newer prompt_corpus surfaces as fresh. Pre-corpus rows
  // (missing column) fall back to '0.0.0' so they don't masquerade as
  // newer than corpus-tagged rows. The /v1/genes index runs through
  // `COALESCE(prompt_corpus_version, '0.0.0')` on the Worker side, so
  // this fallback is symmetric.
  const schemaBySymbol = new Map<string, string | undefined>();
  const promptCorpusBySymbol = new Map<string, string | undefined>();
  for (const g of data.genes ?? []) {
    if (g.gene_symbol) {
      schemaBySymbol.set(g.gene_symbol, g.schema_version);
      promptCorpusBySymbol.set(g.gene_symbol, g.prompt_corpus_version);
    }
  }
  // Derive the current target from observation: the highest
  // schema_version present across the cohort. This makes the freshness
  // dot auto-update when a re-annotated record lands at a new schema
  // version — no constant to bump in lock-step with the Pydantic
  // default. Empty cohort → keep the fallback (so an early bring-up
  // / stub build still has a sensible target).
  const observed = maxSchemaVersion(schemaBySymbol.values());
  if (observed !== null) CURRENT_RECORD_SCHEMA_VERSION = observed;
  const target = CURRENT_RECORD_SCHEMA_VERSION;
  // The current prompt_corpus target is the highest one observed
  // across the cohort, computed the same way the schema_version
  // target is. Both axes default-stale when missing — a row whose
  // schema is current but whose corpus lags the observed max still
  // reads stale.
  const observedCorpus = maxSchemaVersion(promptCorpusBySymbol.values());
  const targetCorpus = observedCorpus ?? "0.0.0";
  const names = loadGeneNamesMap();
  return Array.from(schemaBySymbol.keys())
    .sort((a, b) => a.localeCompare(b))
    .map((symbol) => ({
      symbol,
      stale:
        schemaBySymbol.get(symbol) !== target ||
        (promptCorpusBySymbol.get(symbol) ?? "0.0.0") !== targetCorpus,
      synonyms: names[symbol]?.synonyms,
    }));
}
