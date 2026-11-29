/*
 * Per-gene SurfaceomeRecord loader, triage headline/metadata fetchers,
 * and catalog deep-dive filter re-derivation.
 */

import { pickDeepDiveFilters } from "../deep-dive-fields";
import { renumberEvidenceIds } from "../evidenceRenumber";
import type { CatalogRow, DeepDiveFilters } from "../surfaceome";
import type { SurfaceomeRecord } from "../surfaceome-types";
import { parseTriageHeadline } from "../triage-headline";
import {
  DEFAULT_API_BASE,
  DEGRADED_HEADER,
  FETCH_TIMEOUT_MS,
  parseRetryAfterMs,
  readBuildCache,
  RECORD_FETCH_CACHE,
} from "./config";
import { listSurfaceomeGenes } from "./genes";

/**
 * Worker fetch for one gene's full SurfaceomeRecord. Returns `null` on a
 * genuine 404 (unpublished gene) or a persistent error/degraded response;
 * retries transient failures (429 rate-limit, 5xx cold-D1, network) AND a
 * 200 response carrying `X-Surfaceome-Degraded` (serve-time enrichment
 * failed) with backoff, honouring `Retry-After` when present — mirroring
 * `loadCatalog` and the build's bulk fetchers. On a persistently-degraded
 * response this still falls back to `null` exactly as a persistent error
 * does — same behavior the caller (and the page's `notFound()`) already
 * handles today; a degraded record is simply never returned.
 *
 * This is the LIVE-fetch fallback for `next dev` and any build that
 * skipped the record snapshot (or whose snapshot skipped this specific
 * gene because it was persistently degraded there — see
 * `build-data-snapshot.mjs`). Production SSG never reaches here for a
 * healthy gene: `loadSurfaceomeRecord` reads the per-gene record from
 * `build-cache/records/{SYMBOL}.json` (written by `build-data-snapshot.mjs`)
 * first. The retry matters because a naive `next build` fires ~1.2k
 * concurrent per-gene fetches; before the snapshot + retry existed, the
 * resulting 429s were swallowed as `null` → `notFound()` baked a not-found
 * page for every rate-limited gene while the build still succeeded (every
 * gene page 404'd in production). Cache mode is `RECORD_FETCH_CACHE`
 * (force-cache in prod for SSG, no-store in dev for always-fresh).
 */
async function _fetchRecordFromWorker(
  symbol: string,
  base: string,
): Promise<SurfaceomeRecord | null> {
  const attempts = 3;
  const backoffMs = [750, 2000];
  // Once ANY attempt saw a degraded response, every subsequent attempt
  // uses `no-store` regardless of `RECORD_FETCH_CACHE` (PR #275 review,
  // M6) — `force-cache` in production opts this fetch into Next's Data
  // Cache, and a retry's whole point is to reach the Worker again, not
  // risk a cache layer handing back the very degraded response being
  // retried away from.
  let sawDegraded = false;
  for (let attempt = 0; attempt < attempts; attempt += 1) {
    const controller = new AbortController();
    const timer = setTimeout(() => controller.abort(), FETCH_TIMEOUT_MS);
    let res: Response | null = null;
    try {
      res = await fetch(`${base}/v1/genes/${symbol}`, {
        cache: sawDegraded ? "no-store" : RECORD_FETCH_CACHE,
        signal: controller.signal,
      });
    } catch {
      res = null; // network error / abort — transient
    } finally {
      clearTimeout(timer);
    }
    let degraded = false;
    if (res) {
      const degradedHeader = res.headers.get(DEGRADED_HEADER);
      if (res.ok && !degradedHeader) {
        try {
          return (await res.json()) as SurfaceomeRecord;
        } catch {
          return null; // malformed JSON — deterministic, don't retry
        }
      }
      if (res.ok && degradedHeader) {
        degraded = true;
        sawDegraded = true;
        await res.text().catch(() => undefined); // drain; never use degraded bytes
      } else {
        if (res.status === 404) return null; // unpublished — deterministic
        if (res.status !== 429 && res.status < 500) return null; // hard 4xx
      }
    }
    // transient (network error, 429, 5xx, or degraded 200) — back off and retry
    if (attempt < attempts - 1) {
      const retryAfterMs = degraded ? null : parseRetryAfterMs(res);
      const delay = retryAfterMs ?? backoffMs[attempt] ?? 2000;
      await new Promise((r) => setTimeout(r, delay));
    }
  }
  return null;
}

interface TriageMeta {
  reasoning: string | null;
  reason: string | null;
  confidence: string | null;
}

/** Server-side wrapper: fetch `/v1/triage/{symbol}` (with the SSG cache
 *  mode) and hand the payload to the shared `parseTriageHeadline`. The
 *  bundled `rec.triage_signal` on a SurfaceomeRecord is a SPECIFIC triage
 *  call (the one that triggered the deep-dive); this surfaces the latest
 *  positive consensus. KLK2 is the smoking gun: bundled signal='unlikely'
 *  (2026-06-01 sonnet-ncbi), headline='possibly_accessible' (2026-06-23
 *  sonnet-pubmed_ncbi). */
export async function loadTriageHeadline(symbol: string) {
  const base = (process.env.SURFACEOME_API_BASE ?? DEFAULT_API_BASE).trim();
  if (!base || base === "local") return null;
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), FETCH_TIMEOUT_MS);
  try {
    const res = await fetch(`${base}/v1/triage/${symbol}`, {
      cache: RECORD_FETCH_CACHE,
      signal: controller.signal,
    });
    if (!res.ok) return null;
    return parseTriageHeadline(await res.json());
  } catch {
    return null;
  } finally {
    clearTimeout(timer);
  }
}

/**
 * Pull the triage agent's headline call (reasoning + reason code +
 * confidence) from `/v1/triage/{symbol}` (the `triage_run` store),
 * picking the latest Sonnet 4.6 + `ncbi` variant run — the same (model,
 * variant) the catalog rationale drawer surfaces.
 *
 * Used to backfill deep-dive records that pre-date one or more of these
 * fields. `verdict_reasoning` is selected from the latest run that has
 * non-empty prose (older runs sometimes have an empty body); the reason
 * + confidence come from that same latest-with-reasoning run so the
 * three fields stay consistent. Returns ``{null, null, null}`` on any
 * miss so the caller can do a single shallow merge.
 */
async function _fetchTriageMetaFromWorker(
  symbol: string,
  base: string,
): Promise<TriageMeta> {
  const empty: TriageMeta = { reasoning: null, reason: null, confidence: null };
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), FETCH_TIMEOUT_MS);
  try {
    const res = await fetch(`${base}/v1/triage/${symbol}`, {
      cache: RECORD_FETCH_CACHE,
      signal: controller.signal,
    });
    if (!res.ok) return empty;
    const data = (await res.json()) as {
      runs?: Array<{
        created_at: string;
        model: string;
        prompt_variant: string | null;
        verdict_reasoning: string | null;
        predicted_reason?: string | null;
        predicted_confidence?: string | null;
      }>;
    };
    let latest:
      | {
          created_at: string;
          verdict_reasoning: string;
          predicted_reason: string | null;
          predicted_confidence: string | null;
        }
      | null = null;
    for (const r of data.runs ?? []) {
      if (r.model !== "claude-sonnet-4-6") continue;
      if (r.prompt_variant !== "ncbi") continue;
      const reasoning = r.verdict_reasoning?.trim();
      if (!reasoning) continue;
      if (!latest || latest.created_at < r.created_at) {
        latest = {
          created_at: r.created_at,
          verdict_reasoning: reasoning,
          predicted_reason: r.predicted_reason?.trim() || null,
          predicted_confidence: r.predicted_confidence?.trim() || null,
        };
      }
    }
    if (!latest) return empty;
    return {
      reasoning: latest.verdict_reasoning,
      reason: latest.predicted_reason,
      confidence: latest.predicted_confidence,
    };
  } catch {
    return empty;
  } finally {
    clearTimeout(timer);
  }
}

/**
 * Load one gene's full SurfaceomeRecord from public D1 via the Worker.
 *
 * D1 is the only source — there is no fs fallback. Returns `null` under
 * `SURFACEOME_API_BASE=local` (or empty), which the offline CI smoke
 * build uses, and on any Worker error.
 *
 * Triage-meta backfill: when any of ``triage_reasoning`` /
 * ``triage_reason`` / ``triage_confidence`` is missing on the resolved
 * record, pull the headline (Sonnet 4.6 + NCBI variant) run from
 * ``/v1/triage/{symbol}`` and overlay each field that the record itself
 * doesn't carry. Records published before these fields existed serve
 * them as ``null`` / ``undefined`` even though the values live in
 * ``triage_run`` and render in the catalog drawer — sourcing from the
 * same place keeps the two surfaces in sync without re-publishing the
 * record into D1.
 */
export async function loadSurfaceomeRecord(
  symbol: string,
): Promise<SurfaceomeRecord | null> {
  const base = (process.env.SURFACEOME_API_BASE ?? DEFAULT_API_BASE).trim();
  if (base === "local" || !base) {
    return null;
  }
  // Build-time snapshot first (written by `build-data-snapshot.mjs` before
  // `next build`), exactly like `loadCatalog` reads `catalog.json`. This
  // is the CORRECTNESS path for production SSG, not just an optimization:
  // without it, `next build` fires ~1.2k concurrent `/v1/genes/{sym}`
  // fetches, trips the Worker's per-IP rate limiter, and the resulting
  // nulls make the gene page's `if (!rec) notFound()` bake a not-found
  // page for every rate-limited gene — every gene page 404s in production
  // while the build still exits 0. Reading each record from disk makes
  // the per-gene load deterministic and rate-limit-proof. Falls through
  // to the live fetch for `next dev` / any build that skipped the
  // snapshot (the file is simply absent → `readBuildCache` returns null).
  let record =
    readBuildCache<SurfaceomeRecord>(`records/${symbol}.json`) ??
    (await _fetchRecordFromWorker(symbol, base));
  if (
    record &&
    (!record.triage_reasoning?.trim() ||
      !record.triage_reason ||
      !record.triage_confidence)
  ) {
    const meta = await _fetchTriageMetaFromWorker(symbol, base);
    record = {
      ...record,
      triage_reasoning:
        record.triage_reasoning?.trim() ? record.triage_reasoning : meta.reasoning,
      triage_reason: record.triage_reason ?? meta.reason,
      triage_confidence: record.triage_confidence ?? meta.confidence,
    };
  }
  // Renumber the `aN_evi_NN` ids into a single per-record `evi_N`
  // sequence so chip labels are unambiguous across the merged ledger.
  // See `renumberEvidenceIds` docstring — collisions are real (13/14
  // sample records had them), so this is on by default rather than gated.
  return record ? renumberEvidenceIds(record) : null;
}

/**
 * Rebuild each deep-dived row's `deep_dive_filters` from its per-gene
 * record, replacing whatever the Worker's `/v1/catalog` shipped. The Worker
 * projection lags the in-tree filter taxonomy until it's redeployed, so
 * deriving ddf from records here means a NEW filter field works the moment
 * it lands — no Worker deploy, no "inert until deploy" window. Both the
 * catalog index and `/compare` call this. Build-time only;
 * `loadSurfaceomeRecord` is memoized, so the per-gene reads dedup across the
 * build.
 */
export async function withDeepDiveFilters(
  rows: CatalogRow[],
): Promise<CatalogRow[]> {
  const ddSymbols = rows.filter((r) => r.deep_dive).map((r) => r.symbol);
  if (ddSymbols.length === 0) return rows;
  const base = (process.env.SURFACEOME_API_BASE ?? DEFAULT_API_BASE).trim();
  if (base === "local" || !base) return rows; // stub build — keep Worker ddf
  const ddfBySymbol = new Map<string, DeepDiveFilters>();
  // Derive ddf in bounded chunks. A single Promise.all over EVERY
  // deep-dive record (~120 KB parsed each) peaks well past 1 GB of heap at
  // the ~5k-gene cohort — enough to OOM the Pages builder. Chunking caps
  // the live-record set to CHUNK at a time; only the small derived ddf
  // objects survive each iteration. Read the record straight from the
  // build snapshot (or a plain live fetch when unsnapshot) rather than via
  // loadSurfaceomeRecord: ddf needs only the filter/context blocks, and
  // loadSurfaceomeRecord's per-gene triage-meta backfill would fire ~5k
  // extra, rate-limit-prone /v1/triage calls this path never uses.
  const CHUNK = 300;
  for (let i = 0; i < ddSymbols.length; i += CHUNK) {
    const batch = ddSymbols.slice(i, i + CHUNK);
    const records = await Promise.all(
      batch.map(
        (s) =>
          readBuildCache<SurfaceomeRecord>(`records/${s}.json`) ??
          _fetchRecordFromWorker(s, base),
      ),
    );
    batch.forEach((sym, j) => {
      const rec = records[j];
      const ddf = pickDeepDiveFilters(
        rec?.filters as Record<string, unknown> | undefined,
        rec?.biological_context as Record<string, unknown> | undefined,
        rec?.accessibility_risks as Record<string, unknown> | undefined,
        rec?.deterministic_features as Record<string, unknown> | undefined,
        rec?.surface_evidence as Record<string, unknown> | undefined,
      );
      // Partial DeepDiveFilters (older records omit newer fields); every
      // reader accesses fields optionally, so route the cast via unknown.
      if (ddf) ddfBySymbol.set(sym, ddf as unknown as DeepDiveFilters);
    });
    // `records` leaves scope each iteration → the batch's full record
    // objects are GC-eligible before the next chunk loads.
  }
  if (ddfBySymbol.size === 0) return rows;
  return rows.map((r) =>
    r.deep_dive && ddfBySymbol.has(r.symbol)
      ? {
          ...r,
          deep_dive_filters: {
            ...(ddfBySymbol.get(r.symbol) as DeepDiveFilters),
            // The slim pickDeepDiveFilters projection keeps only
            // n_papers_selected_band and drops the raw n_papers_found —
            // but the low-literature + SURFY badge gates on n_papers_found.
            // The Worker's catalog ddf already carries it, so carry it
            // across the re-derivation rather than losing it.
            n_papers_found: r.deep_dive_filters?.n_papers_found ?? null,
            // Same carry-across for evidence_grade_summary: pickDeepDiveFilters
            // reads record.filters, but the holistic summary lives in
            // executive_summary, so the re-derivation drops it and
            // effectiveEvidenceGrade silently falls back to the A1-only
            // evidence_grade. That under-called 25 confidently-surface genes
            // (PCSK9, BAFF, EFNA5, …: A1 `weak` but summary `supportive`+) out
            // of Canonical — inconsistent with what their gene page displays.
            // The Worker's catalog ddf carries the summary, so preserve it.
            evidence_grade_summary:
              r.deep_dive_filters?.evidence_grade_summary ?? null,
          },
        }
      : r,
  );
}

export async function loadAllSurfaceomeRecords(): Promise<SurfaceomeRecord[]> {
  const symbols = await listSurfaceomeGenes();
  // Concurrent fetch — each gene hits the Worker independently;
  // `cache: "force-cache"` dedups across the same build.
  const records = await Promise.all(
    symbols.map((sym) => loadSurfaceomeRecord(sym)),
  );
  return records.filter((r): r is SurfaceomeRecord => r != null);
}
