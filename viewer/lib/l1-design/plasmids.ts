/*
 * Full-plasmid GenBank maps for built L1 sites: each order insert in the p0076 backbone,
 * annotated like the AXL example map. Published as a library repository release
 * (`full-vectors-<date>`) and mirrored to the public structures bucket by
 * scripts/cloud/ingest_l1_plasmid_maps_to_r2.py, which writes both
 * `l1-plasmids/<release>/index.json` and the active pointer `l1-plasmids/latest.json`
 * so the viewer switches atomically to new order cuts without a frontend redeploy.
 *
 * The index was joined on the tagged protein's SHA-256, not on residue numbering, so a
 * site only gets a link when its map encodes exactly that protein. A site the index does
 * not list (an alternative, or a site from a later load) gets no link rather than a
 * wrong one.
 */
import { STRUCTURES_BASE } from "../structure-viewer-types";

export const L1_PLASMID_ROOT = `${STRUCTURES_BASE}/l1-plasmids`;
export const L1_PLASMID_LATEST_URL = `${L1_PLASMID_ROOT}/latest.json`;
export const L1_PLASMID_RELEASE = "full-vectors-2026-12-13";
export const L1_PLASMID_BASE = `${L1_PLASMID_ROOT}/${L1_PLASMID_RELEASE}`;
const L1_PLASMID_RELEASE_PREFIX =
  "https://github.com/Deliverome-Project/deliverome-surfaceome-library-v1/releases/tag/";
export const L1_PLASMID_RELEASE_URL = `${L1_PLASMID_RELEASE_PREFIX}${L1_PLASMID_RELEASE}`;

export interface L1PlasmidIndex {
  release: string;
  load_version: string;
  /** site_id -> plasmid id (the map is `${plasmid}.gb` under `l1-plasmids/${release}`). */
  sites: Record<string, string>;
}

let cached: Promise<L1PlasmidIndex | null> | null = null;

function readIndexUrl(url: string): Promise<L1PlasmidIndex | null> {
  return fetch(url)
    .then((res) => (res.ok ? (res.json() as Promise<L1PlasmidIndex>) : null))
    .then((body) => (body && typeof body.sites === "object" ? body : null))
    .catch(() => null);
}

/**
 * Fetch the active site -> plasmid index once per page; null when it cannot be read.
 * Reads `l1-plasmids/latest.json` by default, falling back to the pinned release's
 * `index.json` if `latest.json` is absent.
 */
export function fetchL1PlasmidIndex(base?: string): Promise<L1PlasmidIndex | null> {
  if (base !== undefined) {
    return readIndexUrl(`${base}/index.json`);
  }
  if (!cached) {
    const p = readIndexUrl(L1_PLASMID_LATEST_URL).then(
      (latest) => latest ?? readIndexUrl(`${L1_PLASMID_BASE}/index.json`),
    );
    cached = p.then((v) => {
      if (v === null) cached = null; // let a later render retry a failed fetch
      return v;
    });
  }
  return cached;
}

/** Test hook: forget the memoized index. */
export function resetL1PlasmidIndexCache(): void {
  cached = null;
}

/** Release tag URL for the active plasmid index (falls back to the pinned release). */
export function l1PlasmidReleaseUrl(index: L1PlasmidIndex | null | undefined): string {
  const rel = index?.release || L1_PLASMID_RELEASE;
  return `${L1_PLASMID_RELEASE_PREFIX}${encodeURIComponent(rel)}`;
}

/** The GenBank map URL for a built site, or null when the index has none for it. */
export function l1PlasmidMapUrl(
  index: L1PlasmidIndex | null,
  siteId: string | null | undefined,
  base?: string,
): string | null {
  if (!index || !siteId) return null;
  const plasmid = index.sites[siteId];
  if (!plasmid) return null;
  const dir =
    base ?? (index.release ? `${L1_PLASMID_ROOT}/${encodeURIComponent(index.release)}` : L1_PLASMID_BASE);
  return `${dir}/${encodeURIComponent(plasmid)}.gb`;
}

/**
 * Which site's plasmid to offer for the model on screen: the model's own site for a
 * tagged model, otherwise the member's built primary site.
 */
export function l1PlasmidSiteId(
  model: { kind: string; site_id: string | null } | null | undefined,
  sites: readonly { site_id: string; is_primary?: boolean; status: string }[],
): string | null {
  if (model?.kind === "tagged" && model.site_id) return model.site_id;
  const primary = sites.find((s) => s.is_primary && s.status === "built");
  return primary?.site_id ?? null;
}
