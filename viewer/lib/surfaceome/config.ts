/*
 * Shared build-cache reader, Worker API constants, retry timing, and
 * degraded-response helpers for surfaceome data loaders.
 */

import { readFileSync } from "node:fs";
import path from "node:path";

// Build-time snapshot cache for the two over-2MB Worker endpoints
// (/v1/catalog ≈ 5.7 MB, /v1/benchmark/matrix ≈ 3 MB). Pre-written by
// `viewer/scripts/build-data-snapshot.mjs` BEFORE `next build` runs, so
// SSG reads from disk instead of refetching per-worker per-page (each
// fetch was a Next.js Data-Cache miss because both exceed the 2 MB cap,
// hammering D1 ~15× per build). Falls back to the live fetch path when
// the snapshot file is missing — i.e. `next dev` or any contributor who
// didn't run `npm run build:snapshot` first.
const BUILD_CACHE_DIR = path.join(process.cwd(), "build-cache");

export function readBuildCache<T>(file: string): T | null {
  try {
    const p = path.join(BUILD_CACHE_DIR, file);
    const raw = readFileSync(p, "utf-8");
    return JSON.parse(raw) as T;
  } catch {
    // ENOENT (no snapshot run yet) or malformed JSON — let the caller
    // fall through to the live fetch. Deliberately swallowed: the
    // snapshot is an optimization, not a correctness gate.
    return null;
  }
}

export const DEFAULT_API_BASE = "https://api.deliverome.org/surfaceome";
export const FETCH_TIMEOUT_MS = 8_000;

/** Backoff (ms) between build-time retries of the large index fetches
 *  (/v1/catalog, /v1/genes). The Worker returns 503 in bursts of several
 *  seconds when D1 is cold; the earlier 1.5s/3s schedule gave up inside one
 *  burst and failed whole Pages builds (dev, 2026-11-13..15). Six attempts
 *  spread over ~1 minute ride out a burst while a truly wedged Worker still
 *  fails the build loudly. */
export const INDEX_RETRY_DELAYS_MS = [2_000, 4_000, 8_000, 15_000, 30_000];
export const INDEX_FETCH_ATTEMPTS = INDEX_RETRY_DELAYS_MS.length + 1;

/**
 * Cache mode for the live Worker fetches (/v1/genes index + per-gene
 * record + triage reasoning). Production keeps `force-cache` so each
 * fetched payload is baked into the static export (SSG,
 * citation-stable). In dev / any non-production build we use
 * `no-store` so the page always reflects the LATEST published D1
 * record immediately — no stale Next-dev fetch-cache to fight while
 * iterating on annotations. Flip is driven by NODE_ENV (Next sets it:
 * `development` under `next dev`, `production` under `next build`).
 *
 * Applies to BOTH `/v1/genes` (the freshness-dot auto-derive reads
 * cohort schema_versions off this) and per-gene record fetches.
 * Skipping this for `/v1/genes` lets the freshness signal go stale
 * after a re-annotation lands — symptom: a gene republished at a new
 * schema_version still reads amber because the cached payload only
 * has the pre-republish version.
 */
export const RECORD_FETCH_CACHE: RequestCache =
  process.env.NODE_ENV === "production" ? "force-cache" : "no-store";

// Header the Worker sets on a 200 whose serve-time enrichment failed
// (also carries `Cache-Control: no-store`). Never bake those bytes into a
// static page — treat exactly like a transient failure and retry, same as
// the build's bulk fetchers (viewer/scripts/lib/build-fetch.mjs).
export const DEGRADED_HEADER = "X-Surfaceome-Degraded";

// Upper bound on an honoured `Retry-After` wait here (PR #275 review, I2).
// The Worker's 429 response sends `Retry-After: 60`, but this fetch sits
// inside a single Next.js `generateStaticParams`/page-render call during
// `next build`, and `staticPageGenerationTimeout` defaults to 60s for the
// WHOLE page — a single 60s wait (let alone across up to 3 attempts) would
// by itself blow that budget and time out the page. 5s keeps the retry
// responsive to a real rate-limit signal without risking the page timeout;
// the shared build-fetch.mjs limiter (used by the bulk pre-fetch this is
// only a fallback for) has no such per-page deadline and doesn't cap it.
export const RETRY_AFTER_CAP_MS = 5_000;

/**
 * Honour `Retry-After` (seconds, or an HTTP-date) when the Worker sends
 * one, capped at `RETRY_AFTER_CAP_MS`. A past/now HTTP-date returns
 * `null` (falls back to the computed backoff) rather than a 0ms wait —
 * mirrors `parseRetryAfterMs` in `scripts/lib/build-fetch.mjs`.
 */
export function parseRetryAfterMs(res: Response | null): number | null {
  const raw = res?.headers?.get?.("Retry-After");
  if (raw == null) return null;
  const seconds = Number(raw);
  if (Number.isFinite(seconds)) {
    return Math.min(Math.max(0, seconds * 1000), RETRY_AFTER_CAP_MS);
  }
  const dateMs = Date.parse(raw);
  if (!Number.isNaN(dateMs)) {
    const delta = dateMs - Date.now();
    return delta > 0 ? Math.min(delta, RETRY_AFTER_CAP_MS) : null;
  }
  return null;
}
