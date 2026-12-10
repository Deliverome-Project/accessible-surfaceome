/*
 * Full-plasmid GenBank maps for built L1 sites: each order insert in the p0076 backbone,
 * annotated like the AXL example map. Published as the library repository's release
 * `full-vectors-2026-12-09` and mirrored to the public structures bucket by
 * scripts/cloud/ingest_l1_plasmid_maps_to_r2.py, with an index of site_id -> plasmid.
 *
 * The index was joined on the tagged protein's SHA-256, not on residue numbering, so a
 * site only gets a link when its map encodes exactly that protein. A site the index does
 * not list (an alternative, or a site from a later load) gets no link rather than a
 * wrong one.
 */
import { STRUCTURES_BASE } from "../structure-viewer-types";

export const L1_PLASMID_RELEASE = "full-vectors-2026-12-09";
export const L1_PLASMID_BASE = `${STRUCTURES_BASE}/l1-plasmids/${L1_PLASMID_RELEASE}`;
export const L1_PLASMID_RELEASE_URL =
  "https://github.com/Deliverome-Project/deliverome-surfaceome-library-v1/releases/tag/" +
  L1_PLASMID_RELEASE;

export interface L1PlasmidIndex {
  release: string;
  load_version: string;
  /** site_id -> plasmid id (the map is `${plasmid}.gb` under L1_PLASMID_BASE). */
  sites: Record<string, string>;
}

let cached: Promise<L1PlasmidIndex | null> | null = null;

/** Fetch the site -> plasmid index once per page; null when it cannot be read. */
export function fetchL1PlasmidIndex(base: string = L1_PLASMID_BASE): Promise<L1PlasmidIndex | null> {
  if (!cached || base !== L1_PLASMID_BASE) {
    const p = fetch(`${base}/index.json`)
      .then((res) => (res.ok ? (res.json() as Promise<L1PlasmidIndex>) : null))
      .then((body) => (body && typeof body.sites === "object" ? body : null))
      .catch(() => null);
    if (base !== L1_PLASMID_BASE) return p;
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

/** The GenBank map URL for a built site, or null when the index has none for it. */
export function l1PlasmidMapUrl(
  index: L1PlasmidIndex | null,
  siteId: string | null | undefined,
  base: string = L1_PLASMID_BASE,
): string | null {
  if (!index || !siteId) return null;
  const plasmid = index.sites[siteId];
  return plasmid ? `${base}/${encodeURIComponent(plasmid)}.gb` : null;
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
