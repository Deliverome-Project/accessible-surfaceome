/*
 * Catalog (`/v1/catalog`) and SurfaceBench matrix (`/v1/benchmark/matrix`)
 * build-time loaders and row-inflation helpers.
 */

import type { Catalog, CatalogRow, DeepDiveFilters, TriageCell } from "../surfaceome";
import type { BenchmarkMatrix, BenchmarkRow } from "../surfaceome-types";
import {
  DEFAULT_API_BASE,
  FETCH_TIMEOUT_MS,
  INDEX_FETCH_ATTEMPTS,
  INDEX_RETRY_DELAYS_MS,
  readBuildCache,
} from "./config";
import { enrichRowsWithNames, loadGeneNamesMap } from "./gene-names";
import { listSurfaceomeGenes } from "./genes";

/**
 * The Worker (`row_schema: 3`) packs each row's per-model NCBI
 * verdicts into a 3-slot tuple at `r.tr` — `[haiku?, sonnet?, opus?]`
 * where each slot is either `null` or `[verdict, reason]`. Plus the
 * 5 DB flags as a 5-bit integer at `r.db` (LSB → MSB: uniprot, go,
 * surfy, cspa, hpa).
 *
 * Inflate both into the object/array shape the CatalogTable consumes.
 * No-op if a snapshot fallback already has the inflated form.
 */
function inflateCatalogRow(raw: unknown): CatalogRow {
  const r = raw as Record<string, unknown>;
  let db: CatalogRow["db"];
  if (typeof r.db === "number") {
    const bits = r.db as number;
    db = {
      uniprot: bits & 1 ? 1 : 0,
      go: bits & 2 ? 1 : 0,
      surfy: bits & 4 ? 1 : 0,
      cspa: bits & 8 ? 1 : 0,
      hpa: bits & 16 ? 1 : 0,
    };
  } else {
    db = r.db as CatalogRow["db"];
  }
  const tr = (r.tr ?? r.triage_by_model) as
    | Array<[string, string | null] | null>
    | undefined;
  const triage_by_model: (TriageCell | null)[] = (tr ?? [null, null, null]).map(
    (slot) => (slot ? { verdict: slot[0], reason: slot[1] } : null),
  );
  // Worker row_schema v4+ ships an optional ``sb`` field — number of
  // SURFACE-Bind targetable patches. Undefined on rows whose UniProt
  // isn't in SURFACE-Bind at all (the "not in dataset" state); 0
  // means scored-but-no-patches. Decoder passes the value through
  // unchanged so the table filter can distinguish the three states.
  const sb = r.sb as number | undefined;
  // Worker row_schema v5+ ships an optional ``ddf`` field — slim
  // projection of SurfaceomeRecord.filters. Snapshot fallbacks may
  // carry the inflated `deep_dive_filters` shape instead, so accept
  // either. Type-cast pass-through; the field is fully optional and
  // the catalog filter pass guards `r.deep_dive_filters` before reading.
  const ddf = (r.ddf ?? r.deep_dive_filters) as DeepDiveFilters | undefined;
  return {
    symbol: r.symbol as string,
    uniprot: (r.uniprot as string | undefined) ?? "",
    hgnc_id: typeof r.hgnc_id === "string" ? r.hgnc_id : undefined,
    ensembl_gene: typeof r.ensembl_gene === "string" ? r.ensembl_gene : undefined,
    name: r.name as string | undefined,
    synonyms: r.synonyms as string[] | undefined,
    n_sources: r.n_sources as number,
    db,
    triage_by_model,
    deep_dive: Boolean(r.deep_dive),
    surface_bind_sites: typeof sb === "number" ? sb : undefined,
    deep_dive_filters: ddf,
    low_lit_uniprot:
      typeof r.low_lit_uniprot === "boolean" ? r.low_lit_uniprot : undefined,
  };
}

// Module-level memo. SSG builds call loadCatalog once per home/benchmark
// build, plus once per gene page if we ask for the row by symbol. Memo
// avoids re-inflating 19k rows on every per-gene lookup.
let _catalogPromise: Promise<Catalog> | null = null;
let _catalogRowIndex: Map<string, CatalogRow> | null = null;

/**
 * Server-side lookup for a single gene's catalog row — gives the per-
 * gene page access to the 5 source-DB votes (`r.db`) and `n_sources`
 * count that the catalog + benchmark tables surface. Returns `null`
 * when the symbol is absent from the universe (rare; resolver-failure
 * outliers). Builds an index on first call; subsequent lookups are
 * O(1).
 */
export async function loadCatalogRow(symbol: string): Promise<CatalogRow | null> {
  if (!_catalogRowIndex) {
    const cat = await loadCatalog();
    _catalogRowIndex = new Map(cat.rows.map((r) => [r.symbol, r]));
  }
  return _catalogRowIndex.get(symbol) ?? null;
}

/**
 * Build-time catalog fetch. The committed
 * ``viewer/public/data/catalog.json`` snapshot fallback was dropped
 * once the public Worker stabilized — the snapshot's 270k-line
 * formatted JSON dominated the PR diff for ~zero runtime benefit.
 * In production, the `surfaceome-viewer` Pages project depends on
 * `api.deliverome.org/surfaceome/v1/catalog` being live.
 *
 * Two non-production paths:
 *   * ``SURFACEOME_API_BASE=local`` — return an empty stub catalog
 *     without hitting the network. Used by the GitHub-Actions
 *     viewer-build workflow (the runner's IPs hit Cloudflare's WAF
 *     and get 403'd, so the workflow runs an offline build smoke
 *     and lets the Pages-side build do the live fetch).
 *   * Custom URL — point at a staging Worker for previews.
 *
 * If the live fetch fails, the build fails loudly with the Worker
 * response status.
 */
export async function loadCatalog(): Promise<Catalog> {
  if (_catalogPromise) return _catalogPromise;
  _catalogPromise = _loadCatalogImpl();
  return _catalogPromise;
}

async function _loadCatalogImpl(): Promise<Catalog> {
  const names = loadGeneNamesMap();
  const base = (process.env.SURFACEOME_API_BASE ?? DEFAULT_API_BASE).trim();
  if (!base) {
    throw new Error(
      "SURFACEOME_API_BASE is empty — set it to the public Worker (e.g. " +
        "https://api.deliverome.org/surfaceome), to `local` for an empty " +
        "stub, or to a staging endpoint.",
    );
  }
  if (base === "local") {
    // Offline-build stub. Used by the GitHub-Actions viewer-build
    // smoke; the rendered page shows the chrome but a 0-row catalog.
    // Pages-side builds run with the real Worker URL and emit the
    // populated page.
    return {
      source: "api",
      generated_at: undefined,
      universe_version: "local-stub",
      bench_version: null,
      models: ["claude-haiku-4-5", "claude-sonnet-4-6", "claude-opus-4-8"],
      n_rows: 0,
      n_with_triage: 0,
      n_with_deep_dive: 0,
      rows: [],
    };
  }
  // Try the build-time snapshot first (written by
  // `viewer/scripts/build-data-snapshot.mjs` before `next build`). When
  // present this saves us a ~5.7 MB Worker fetch × every SSG worker —
  // and avoids the Next.js Data-Cache miss that the 2MB cap forces.
  type CatalogPayload = Omit<Catalog, "source" | "rows"> & {
    rows: unknown[];
  };
  let payload = readBuildCache<CatalogPayload>("catalog.json");
  if (!payload) {
    // Retry-on-5xx loop. The /v1/catalog response is ~5.7 MB and the
    // Worker brushes Cloudflare's per-request CPU cap when D1 is cold,
    // so intermittent 503s are normal — they almost always recover on
    // the next call. Retries per INDEX_RETRY_DELAYS_MS. After
    // that, fall through to the throw so build failures stay loud
    // (we don't want to ship a viewer built against a wedged Worker).
    let res: Response | null = null;
    let lastStatus: number | null = null;
    for (let attempt = 0; attempt < INDEX_FETCH_ATTEMPTS; attempt += 1) {
      const controller = new AbortController();
      const timer = setTimeout(() => controller.abort(), FETCH_TIMEOUT_MS);
      try {
        res = await fetch(`${base}/v1/catalog`, {
          // `force-cache` is still set on the fallback path so dev / no-
          // snapshot builds at least share the response across pages,
          // even though Next.js will warn that the payload exceeds 2MB.
          cache: "force-cache",
          signal: controller.signal,
        });
      } finally {
        clearTimeout(timer);
      }
      if (res.ok) break;
      lastStatus = res.status;
      // Don't retry on 4xx — those are deterministic.
      if (res.status < 500) break;
      // 503 / 502 / 504 — usually transient; back off and retry.
      if (attempt < INDEX_FETCH_ATTEMPTS - 1) {
        const delay = INDEX_RETRY_DELAYS_MS[attempt];
        await new Promise((r) => setTimeout(r, delay));
      }
    }
    if (!res || !res.ok) {
      throw new Error(
        `${base}/v1/catalog returned ${lastStatus ?? "no-response"} ` +
          `after ${INDEX_FETCH_ATTEMPTS} attempts`,
      );
    }
    payload = (await res.json()) as CatalogPayload;
  }
  if (!payload.rows || payload.rows.length === 0) {
    throw new Error(
      `${base}/v1/catalog returned an empty catalog — the Worker is ` +
        "reachable but no candidate-universe data has been loaded into D1 yet.",
    );
  }
  // Sonnet 4.6 (slot 1 in triage_by_model) is the catalog's headline
  // verdict — every page surface reads from that slot. Rows where it
  // didn't run on file are the universe's resolver-failure outliers
  // (e.g. CTXN1 as of 2026-05; SEA was healed by PR #30). Drop them
  // from the catalog so the visible universe matches `n_with_triage`
  // and the verdict filter doesn't need a "no call" bucket.
  const inflated = payload.rows
    .map(inflateCatalogRow)
    .filter((r) => Boolean(r.triage_by_model[1]));
  // Reconcile the per-row `deep_dive` flag against the exact set of genes
  // `generateStaticParams` will emit pages for — the Worker's `/v1/genes`
  // list (memoized, so both call sites share one build-cached fetch).
  // CatalogTable renders a `/[symbol]` link only for `deep_dive` rows, and
  // under `output: export` a link to a gene without a generated page is a
  // hard build error ("missing param … in generateStaticParams"). Deriving
  // both the link set and the page set from `/v1/genes` makes them
  // consistent by construction, even if `/v1/catalog`'s own `deep_dive`
  // column momentarily disagrees while D1 is mid-write (e.g. a deep-dive
  // landing between the two endpoint fetches).
  const deepDiveGenes = new Set(await listSurfaceomeGenes());
  const reconciled = inflated.map((r) =>
    r.deep_dive === deepDiveGenes.has(r.symbol)
      ? r
      : { ...r, deep_dive: deepDiveGenes.has(r.symbol) },
  );
  const rows = enrichRowsWithNames(reconciled, names);
  const n_with_deep_dive = rows.reduce(
    (n, r) => n + (r.deep_dive ? 1 : 0),
    0,
  );
  return {
    source: "api",
    ...payload,
    // Override the Worker's header counts so they match what we
    // actually shipped to the page (after dropping null-triage rows).
    n_rows: rows.length,
    n_with_triage: rows.length,
    rows,
    n_with_deep_dive,
  };
}

/**
 * Build-time fetch for the 147-gene benchmark matrix. Same pattern as
 * `loadCatalog`: hit the public Worker with `cache: "force-cache"` so the
 * response gets baked into the `output: "export"` artifact. Returns an
 * empty stub under `SURFACEOME_API_BASE=local` so the GitHub-Actions
 * smoke build (whose IPs hit the Cloudflare WAF) doesn't 403.
 */
export async function loadBenchmarkMatrix(): Promise<BenchmarkMatrix> {
  const base = (process.env.SURFACEOME_API_BASE ?? DEFAULT_API_BASE).trim();
  if (!base) {
    throw new Error(
      "SURFACEOME_API_BASE is empty — set it to the public Worker (e.g. " +
        "https://api.deliverome.org/surfaceome), to `local` for an empty " +
        "stub, or to a staging endpoint.",
    );
  }
  if (base === "local") {
    return {
      bench_version: null,
      universe_version: null,
      sources: ["uniprot", "go", "surfy", "cspa", "hpa"],
      models: [
        "claude-haiku-4-5", "claude-haiku-5-5",
        "claude-sonnet-4-6", "claude-sonnet-5", "claude-sonnet-5-5",
        "claude-opus-4-8", "claude-opus-5", "claude-opus-5-5",
      ],
      variants: ["naive", "ncbi", "ncbi_effort_low", "web_ncbi", "pubmed_ncbi"],
      headline_variant: "ncbi",
      n_genes: 0,
      rows: [],
    };
  }
  // Build-time snapshot first (same rationale as loadCatalog: matrix is
  // ~3 MB, exceeds the Next.js Data-Cache 2 MB cap, refetched per page
  // without the snapshot).
  const cached = readBuildCache<BenchmarkMatrix>("benchmark-matrix.json");
  if (cached) {
    return cached;
  }
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), FETCH_TIMEOUT_MS);
  const res = await fetch(`${base}/v1/benchmark/matrix`, {
    cache: "force-cache",
    signal: controller.signal,
  }).finally(() => clearTimeout(timer));
  if (!res.ok) {
    throw new Error(`${base}/v1/benchmark/matrix returned ${res.status}`);
  }
  const payload = (await res.json()) as BenchmarkMatrix;
  return payload;
}

// Module-level memo for per-gene benchmark-row lookups. The benchmark
// matrix is ~147 rows; index it once so every gene page that asks "is
// this gene in SurfaceBench?" is an O(1) Map hit rather than a re-fetch.
let _benchmarkRowIndex: Map<string, BenchmarkRow> | null = null;

/**
 * Server-side lookup for a single gene's benchmark row — gives the per-
 * gene page the curated ground-truth verdict (`truth_verdict`) when the
 * gene is one of the ~147 SurfaceBench members. Returns `null` for the
 * ~19k genes NOT in the benchmark (the common case), so the caller can
 * conditionally render the benchmark call only for bench members.
 *
 * Builds the index off `loadBenchmarkMatrix()` on first call; under
 * `SURFACEOME_API_BASE=local` that matrix is the empty stub, so every
 * lookup returns `null` and the benchmark row simply doesn't render.
 */
export async function loadBenchmarkRow(
  symbol: string,
): Promise<BenchmarkRow | null> {
  if (!_benchmarkRowIndex) {
    const matrix = await loadBenchmarkMatrix();
    _benchmarkRowIndex = new Map(matrix.rows.map((r) => [r.gene_symbol, r]));
  }
  return _benchmarkRowIndex.get(symbol) ?? null;
}
