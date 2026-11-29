/**
 * Client-side cached JSON loaders (with transient-error retries) for the
 * static surface-proteomics data files under `/data/surface-proteomics/`.
 */
import { baseAccession, shardOf } from "./labels-and-rules";
import type { ArmMethods, PresenceEntry, PresenceShard, StudyIndex } from "./types";

const BASE = "/data/surface-proteomics";

let _index: Promise<StudyIndex> | null = null;
const _shards = new Map<number, Promise<PresenceShard>>();

/** Statuses worth a second try: a transient edge or network hiccup, never a real 404. */
const RETRY_STATUS = new Set([408, 425, 429, 500, 502, 503, 504]);

/** Attempts per request, and the backoff before each retry. */
const FETCH_TRIES = 3;
const RETRY_DELAY_MS = 200;

/** Fetch JSON, retrying a transient failure.
 *
 * The studies explorer asks for all 32 presence shards at once, so a single dropped
 * request — a hiccup, or a deploy swapping files underneath an open page — used to reject
 * the whole `Promise.all` and leave the view reading "Protein lists could not be loaded."
 * with no way back. A 404 or other non-retryable status still throws on the first try.
 */
class HttpError extends Error {
  constructor(readonly status: number, url: string) {
    super(`${url}: HTTP ${status}`);
    this.name = "HttpError";
  }
}

async function getJson<T>(url: string): Promise<T> {
  let last: unknown;
  for (let attempt = 0; attempt < FETCH_TRIES; attempt++) {
    try {
      const r = await fetch(url);
      if (!r.ok) throw new HttpError(r.status, url);
      return (await r.json()) as T;
    } catch (e) {
      // A status the server meant (404, 403) is an answer, not a hiccup: fail now rather
      // than sleep through two more attempts. Anything else — a dropped connection, a
      // half-written body — is what the retries are for.
      if (e instanceof HttpError && !RETRY_STATUS.has(e.status)) throw e;
      last = e;
    }
    if (attempt < FETCH_TRIES - 1) {
      await new Promise((res) => setTimeout(res, RETRY_DELAY_MS * 2 ** attempt));
    }
  }
  throw last;
}

export function loadStudyIndex(): Promise<StudyIndex> {
  if (!_index) {
    _index = getJson<StudyIndex>(`${BASE}/studies.json`).catch((e) => {
      _index = null;
      throw e;
    });
  }
  return _index;
}

export function loadShard(i: number): Promise<PresenceShard> {
  let p = _shards.get(i);
  if (!p) {
    const key = String(i).padStart(2, "0");
    p = getJson<PresenceShard>(`${BASE}/presence/${key}.json`).catch((e) => {
      _shards.delete(i);
      throw e;
    });
    _shards.set(i, p);
  }
  return p;
}

let _methods: Promise<Record<string, ArmMethods>> | null = null;

/** Methods and source detail for every arm (~0.8 MB), loaded on first open. */
export function loadMethods(): Promise<Record<string, ArmMethods>> {
  if (!_methods) {
    _methods = getJson<Record<string, ArmMethods>>(`${BASE}/methods.json`).catch((e) => {
      _methods = null;
      throw e;
    });
  }
  return _methods;
}

/** Arm indices an accession was listed in (empty when never listed). */
export async function loadPresence(acc: string): Promise<{ index: StudyIndex; entry: PresenceEntry | null }> {
  const index = await loadStudyIndex();
  const base = baseAccession(acc);
  const shard = await loadShard(shardOf(base, index.n_shards));
  return { index, entry: shard[base] ?? null };
}

/** Every accession, for the studies explorer. ~1.4 MB across all shards. */
export async function loadAllPresence(): Promise<PresenceShard> {
  const index = await loadStudyIndex();
  const shards = await Promise.all(
    Array.from({ length: index.n_shards }, (_, i) => loadShard(i)),
  );
  return Object.assign({}, ...shards) as PresenceShard;
}
