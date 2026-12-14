/*
 * L1 full-plasmid GenBank download: which site's map a model offers, and the index lookup.
 *
 *   npx --yes tsx --import ./tests/helpers/register.mjs --test tests/l1_plasmids.test.ts
 */
import { test } from "node:test";
import assert from "node:assert/strict";
import {
  L1_PLASMID_BASE,
  L1_PLASMID_LATEST_URL,
  L1_PLASMID_ROOT,
  fetchL1PlasmidIndex,
  l1PlasmidMapUrl,
  l1PlasmidReleaseUrl,
  l1PlasmidSiteId,
  resetL1PlasmidIndexCache,
  type L1PlasmidIndex,
} from "../lib/l1-design/plasmids";

const INDEX: L1PlasmidIndex = {
  release: "full-vectors-2026-12-13",
  load_version: "l1d-test",
  sites: { "l1-p0168-nsp-34": "p0076_l1-p0168-a1" },
};
const FUTURE_INDEX: L1PlasmidIndex = {
  release: "full-vectors-2027-01-05",
  load_version: "l1d-future",
  sites: { "l1-p0168-nsp-34": "p0076_l1-p0168-a1" },
};
const SITES = [
  { site_id: "l1-p0168-nsp-34", is_primary: true, status: "built" },
  { site_id: "l1-p0168-alt-90", is_primary: false, status: "alternative" },
];

test("a tagged model offers its own site's map", () => {
  assert.equal(l1PlasmidSiteId({ kind: "tagged", site_id: "l1-p0168-alt-90" }, SITES), "l1-p0168-alt-90");
});

test("a native model offers the member's built primary site", () => {
  assert.equal(l1PlasmidSiteId({ kind: "native", site_id: null }, SITES), "l1-p0168-nsp-34");
  assert.equal(l1PlasmidSiteId(undefined, SITES), "l1-p0168-nsp-34");
});

test("no built primary site means no plasmid", () => {
  const unbuilt = [{ site_id: "x", is_primary: true, status: "pending" }];
  assert.equal(l1PlasmidSiteId({ kind: "native", site_id: null }, unbuilt), null);
});

test("indexed sites get a map URL following index.release; unindexed and missing get none", () => {
  assert.equal(
    l1PlasmidMapUrl(INDEX, "l1-p0168-nsp-34"),
    `${L1_PLASMID_BASE}/p0076_l1-p0168-a1.gb`,
  );
  assert.equal(
    l1PlasmidMapUrl(FUTURE_INDEX, "l1-p0168-nsp-34"),
    `${L1_PLASMID_ROOT}/full-vectors-2027-01-05/p0076_l1-p0168-a1.gb`,
  );
  assert.equal(
    l1PlasmidReleaseUrl(FUTURE_INDEX),
    "https://github.com/Deliverome-Project/deliverome-surfaceome-library-v1/releases/tag/full-vectors-2027-01-05",
  );
  assert.equal(l1PlasmidMapUrl(INDEX, "l1-p0168-alt-90"), null);
  assert.equal(l1PlasmidMapUrl(null, "l1-p0168-nsp-34"), null);
  assert.equal(l1PlasmidMapUrl(INDEX, null), null);
});

test("fetchL1PlasmidIndex reads latest.json once, falls back to pinned index.json, and retries failure", async () => {
  const realFetch = globalThis.fetch;
  let calls = 0;
  try {
    resetL1PlasmidIndexCache();
    globalThis.fetch = (async (url: string) => {
      calls += 1;
      assert.equal(url, L1_PLASMID_LATEST_URL);
      return new Response(JSON.stringify(FUTURE_INDEX), { status: 200 });
    }) as typeof fetch;
    assert.deepEqual(await fetchL1PlasmidIndex(), FUTURE_INDEX);
    assert.deepEqual(await fetchL1PlasmidIndex(), FUTURE_INDEX);
    assert.equal(calls, 1, "memoized after a successful read");

    // Fallback to pinned index.json if latest.json 404s
    resetL1PlasmidIndexCache();
    const seen: string[] = [];
    globalThis.fetch = (async (url: string) => {
      seen.push(url);
      if (url === L1_PLASMID_LATEST_URL) return new Response("missing", { status: 404 });
      return new Response(JSON.stringify(INDEX), { status: 200 });
    }) as typeof fetch;
    assert.deepEqual(await fetchL1PlasmidIndex(), INDEX);
    assert.deepEqual(seen, [L1_PLASMID_LATEST_URL, `${L1_PLASMID_BASE}/index.json`]);

    resetL1PlasmidIndexCache();
    globalThis.fetch = (async () => new Response("nope", { status: 404 })) as typeof fetch;
    assert.equal(await fetchL1PlasmidIndex(), null);
    globalThis.fetch = (async () => {
      throw new TypeError("Failed to fetch");
    }) as typeof fetch;
    assert.equal(await fetchL1PlasmidIndex(), null, "a failed read is retried, not cached");
  } finally {
    globalThis.fetch = realFetch;
    resetL1PlasmidIndexCache();
  }
});
