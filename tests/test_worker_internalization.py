"""Exercise the real Worker router and internalization catalog projection offline."""

from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path

import pytest

from _worker_test_util import stage_worker_for_node



def test_internalization_routes_and_catalog(tmp_path: Path) -> None:
    node = shutil.which("node")
    if node is None:
        if os.environ.get("REQUIRE_WORKER_NODE") == "1":
            pytest.fail("Shared API compatibility checks require Node; refusing to skip")
        pytest.skip("Node is required for Worker tests")
    stage_worker_for_node(
        tmp_path,
        catalog_presets_stub=(
            "const deepDiveTier = () => ({tier: 'no', facet: null});\n"
            "const isLowLiteratureSurface = () => false;"
        ),
    )
    (tmp_path / "test.mjs").write_text(r'''
import assert from "node:assert/strict";
import worker from "./worker.mjs";

const record = {
  gene_symbol: "TMEM123",
  model_priors: [{ overall_grade: "moderate" }],
  literature: { overall_grade: "moderate", observations: [{ id: "observation-1" }],
    sources: [
      { spans: [{ source: { source_id: "DOI:10.1234/preprint" } }] },
      { spans: [{ source: { source_id: "PMC:PMC9999999", pmc_id: "PMC9999999" } }] },
    ],
  },
};
const keys = [];
globalThis.caches = { default: {
  match: async (key) => { keys.push(key.url); return undefined; },
  put: async () => {},
} };
let reads = 0;
const env = {
  CF_VERSION_METADATA: { id: "restored-deployment" },
  DB: {
    async batch(statements) {
      assert.equal(statements.length, 1);
      return [{ results: [
        { source_id: "DOI:10.1234/preprint", pmid: null, pmc_id: null, doi: "10.1234/preprint",
          title: "An uptake assay", authors_short: "Smith et al.", journal: "bioRxiv (preprint)", year: 2025 },
        { source_id: "PMC:PMC9999999", pmid: "39999999", pmc_id: "PMC9999999", doi: "10.1038/example",
          title: "Kinetics paper", authors_short: "Jones et al.", journal: "Nature", year: 2025 },
      ] }];
    },
    prepare(sql) {
    let args = [];
    return {
      bind(...values) { args = values; return this; },
      async first() {
        if (sql.includes("FROM candidate_universe_release")) return { universe_version: "test" };
        if (sql.includes("FROM candidate_universe_public u") && sql.includes("LIMIT 1")) {
          assert(sql.includes("gi.hgnc_id"), "handleCatalogOne stopped selecting gi.hgnc_id");
          assert(sql.includes("gi.ensembl_gene"), "handleCatalogOne stopped selecting gi.ensembl_gene");
          if (args[0] === "TMEM123") {
            return {
              gene_symbol: "TMEM123", uniprot_acc: "Q8N131",
              hgnc_id: "HGNC:24155", ensembl_gene: "ENSG00000152556",
              n_sources_surface: 1, uniprot_optimized: 1, cspa_optimized: 0,
              go_surface_flag: 0, surfy_surface_flag: 0, hpa_surface_flag: 0,
              has_deep_dive: 1, sb_n_sites: 2,
            };
          }
          return null;
        }
        return null;
      },
      async all() {
        reads++;
        if (sql.includes("SELECT record_json FROM surface_internalization")) {
          assert.match(sql, /COLLATE NOCASE/);
          assert.match(sql, /ORDER BY schema_version DESC LIMIT 1/);
          return { results: args[0] === "TMEM123" ? [{ record_json: JSON.stringify(record) }] : [] };
        }
        if (sql.includes("FROM candidate_universe_public u")) {
          // A mocked row alone would hide a removed SQL join: pin the scalar
          // inputs too, so neither fetching nor serializing grades can regress.
          assert.match(sql, /FROM surface_internalization sii1/);
          for (const column of [
            "gi.hgnc_id",
            "gi.ensembl_gene",
            "seq_canonical_grade",
            "has_literature",
            "lit_overall_grade",
            "$.deterministic_features.orthologs.mouse",
            "$.deterministic_features.orthologs.cynomolgus",
            "$.deterministic_features.orthologs.mouse[0].full_length_pct_identity_to_human_canonical",
            "$.deterministic_features.orthologs.cynomolgus[0].full_length_pct_identity_to_human_canonical",
          ]) {
            assert(sql.includes(column), `catalog stopped reading ${column}`);
          }
          return { results: [{
            gene_symbol: "TMEM123", uniprot_acc: "Q8N131",
            hgnc_id: "HGNC:24155", ensembl_gene: "ENSG00000152556",
            n_sources_surface: 1, has_deep_dive: 1,
            intern_grade: "moderate", intern_has_lit: 1, intern_lit_grade: "moderate",
            sa_ddf_filters: JSON.stringify({
              mouse_ortholog_ecd_pct_identity: 74.26,
              cyno_ortholog_ecd_pct_identity: 95.84,
            }),
            sa_ddf_mouse_ortholog_n: 1, sa_ddf_cyno_ortholog_n: 1,
            sa_ddf_mouse_ortholog_full_pct: 71.16, sa_ddf_cyno_ortholog_full_pct: 94.44,
          }, {
            gene_symbol: "CD274", uniprot_acc: "Q9NZQ7",
            hgnc_id: "HGNC:17635", ensembl_gene: "ENSG00000120217",
            n_sources_surface: 3, has_deep_dive: 1,
            intern_grade: "unknown", intern_has_lit: 1, intern_lit_grade: "high",
            sa_ddf_filters: JSON.stringify({
              mouse_ortholog_ecd_pct_identity: null,
              cyno_ortholog_ecd_pct_identity: null,
            }),
            sa_ddf_mouse_ortholog_n: 1, sa_ddf_cyno_ortholog_n: 0,
            sa_ddf_mouse_ortholog_full_pct: 76.86, sa_ddf_cyno_ortholog_full_pct: null,
          }, {
            gene_symbol: "SEQFALLBACK", n_sources_surface: 1, has_deep_dive: 0,
            intern_grade: "moderate", intern_has_lit: 1, intern_lit_grade: "unknown",
          }, {
            gene_symbol: "LITNO", n_sources_surface: 1, has_deep_dive: 0,
            intern_grade: "moderate", intern_has_lit: 1, intern_lit_grade: "no",
          }, {
            gene_symbol: "BOTHUNK", n_sources_surface: 1, has_deep_dive: 0,
            intern_grade: "unknown", intern_has_lit: 1, intern_lit_grade: "unknown",
          }, { gene_symbol: "UNSWEPT", n_sources_surface: 0 }] };
        }
        if (sql.includes("FROM surface_annotation sa1")) {
          assert.match(sql, /JOIN surface_internalization/);
          assert(sql.includes("gi.hgnc_id"), "orphanDeep stopped selecting gi.hgnc_id");
          assert(sql.includes("gi.ensembl_gene"), "orphanDeep stopped selecting gi.ensembl_gene");
          assert(sql.includes("$.deterministic_features.orthologs.mouse"));
          return { results: [{
            gene_symbol: "ORPHAN", hgnc_id: "HGNC:99999", ensembl_gene: "ENSG00000999999",
            intern_grade: "high", intern_has_lit: 0,
            ddf_filters: JSON.stringify({ mouse_ortholog_ecd_pct_identity: null }),
            ddf_mouse_ortholog_n: 0,
          }] };
        }
        return { results: [] };
      },
    };
  } },
};
async function call(path) {
  const pending = [];
  const response = await worker.fetch(
    new Request("https://api.deliverome.org/surfaceome" + path),
    env, { waitUntil(p) { pending.push(p); } },
  );
  await Promise.all(pending);
  return response;
}
const response = await call("/v1/internalization/tmem123");
assert.equal(response.status, 200);
const payload = await response.json();
const { papers, ...savedRecord } = payload;
assert.equal(savedRecord.gene_symbol, record.gene_symbol);
assert.equal(savedRecord.literature.overall_grade, "moderate");
assert.equal(savedRecord.literature.sources[0].spans[0].source.doi, "10.1234/preprint");
assert.equal(savedRecord.literature.sources[1].spans[0].source.pmid, "39999999");
assert.equal(savedRecord.literature.sources[1].spans[0].source.doi, "10.1038/example");
assert.equal(papers["DOI:10.1234/preprint"].title, "An uptake assay");
assert.equal(papers["DOI:10.1234/preprint"].authors_short, "Smith et al.");
assert.equal(papers["DOI:10.1234/preprint"].journal, "bioRxiv (preprint)");
assert.equal(papers["DOI:10.1234/preprint"].year, 2025);
assert.equal(papers["PMC:PMC9999999"].pmid, "39999999");
assert.equal(response.headers.get("Access-Control-Allow-Origin"), "*");
assert.match(response.headers.get("Cache-Control"), /max-age=86400/);
const missing = await call("/v1/internalization/UNSWEPT");
assert.equal(missing.status, 200);
assert.equal(await missing.json(), null);
const beforeInvalid = reads;
assert.equal((await call("/v1/internalization/invalid!symbol")).status, 400);
assert.equal(reads, beforeInvalid);
const oneRow = await (await call("/v1/catalog/TMEM123")).json();
assert.equal(oneRow.hgnc_id, "HGNC:24155");
assert.equal(oneRow.ensembl_gene, "ENSG00000152556");
const catalog = await (await call("/v1/catalog")).json();
assert(catalog.row_schema >= 14);
const bySym = Object.fromEntries(catalog.rows.map(r => [r.symbol, r]));
const tmem = bySym.TMEM123;
assert.equal(tmem.hgnc_id, "HGNC:24155");
assert.equal(tmem.ensembl_gene, "ENSG00000152556");
assert.equal(tmem.intern, "moderate");
assert.equal(tmem.intern_lit, 1);
assert.equal(tmem.intern_lit_grade, "moderate");
assert.equal(tmem.intern_summary, "moderate");
assert.equal(tmem.intern_summary_source, "literature");
assert.equal(tmem.ddf.mouse_ortholog_ecd, "moderate");
assert.equal(tmem.ddf.mouse_ortholog_ecd_pct, 74.3);
assert.equal(tmem.ddf.mouse_ortholog_full_pct, 71.2);
assert.equal(tmem.ddf.mouse_ortholog_status, "one2one_ecd");
assert.equal(tmem.ddf.cyno_ortholog_ecd, "high");
assert.equal(tmem.ddf.cyno_ortholog_ecd_pct, 95.8);
assert.equal(tmem.ddf.cyno_ortholog_full_pct, 94.4);
assert.equal(tmem.ddf.cyno_ortholog_status, "one2one_ecd");
// Literature overrides sequence-prior "unknown" (CD274 pattern) + GLOB 1:1 full-length % vs no-1:1 ortholog status.
assert.equal(bySym.CD274.intern, "unknown");
assert.equal(bySym.CD274.intern_lit_grade, "high");
assert.equal(bySym.CD274.intern_summary, "high");
assert.equal(bySym.CD274.intern_summary_source, "literature");
assert.equal(bySym.CD274.ddf.mouse_ortholog_ecd, "none");
assert.equal(bySym.CD274.ddf.mouse_ortholog_ecd_pct, undefined);
assert.equal(bySym.CD274.ddf.mouse_ortholog_full_pct, 76.9);
assert.equal(bySym.CD274.ddf.mouse_ortholog_status, "one2one_no_ecd");
assert.equal(bySym.CD274.ddf.cyno_ortholog_ecd, "none");
assert.equal(bySym.CD274.ddf.cyno_ortholog_ecd_pct, undefined);
assert.equal(bySym.CD274.ddf.cyno_ortholog_full_pct, undefined);
assert.equal(bySym.CD274.ddf.cyno_ortholog_status, "no_highconf_one2one");
// Sequence prior fallback when literature is "unknown".
assert.equal(bySym.SEQFALLBACK.intern_summary, "moderate");
assert.equal(bySym.SEQFALLBACK.intern_summary_source, "sequence_prior");
// Explicit literature "no" overrides positive sequence prior.
assert.equal(bySym.LITNO.intern_summary, "no");
assert.equal(bySym.LITNO.intern_summary_source, "literature");
// Both unknown -> summary="unknown", source="none".
assert.equal(bySym.BOTHUNK.intern_summary, "unknown");
assert.equal(bySym.BOTHUNK.intern_summary_source, "none");
// Orphan deep-dive row carries stable IDs, seq-only rollup, and ortholog status.
assert.equal(bySym.ORPHAN.hgnc_id, "HGNC:99999");
assert.equal(bySym.ORPHAN.ensembl_gene, "ENSG00000999999");
assert.equal(bySym.ORPHAN.intern, "high");
assert.equal(bySym.ORPHAN.intern_summary, "high");
assert.equal(bySym.ORPHAN.intern_summary_source, "sequence_prior");
assert.equal(bySym.ORPHAN.ddf.mouse_ortholog_status, "no_highconf_one2one");
// Unswept row omits stable IDs when null and omits internalization rollup.
assert.equal(bySym.UNSWEPT.hgnc_id, undefined);
assert.equal(bySym.UNSWEPT.ensembl_gene, undefined);
assert.equal(bySym.UNSWEPT.intern, undefined);
assert.equal(bySym.UNSWEPT.intern_summary, undefined);
assert.equal(bySym.UNSWEPT.intern_summary_source, undefined);
assert(keys.every(key => new URL(key).pathname.startsWith("/restored-deployment/")));
''')
    subprocess.run([node, str(tmp_path / "test.mjs")], check=True, capture_output=True, text=True)


def test_required_worker_runtime_cannot_skip(monkeypatch, tmp_path: Path) -> None:
    monkeypatch.setenv("REQUIRE_WORKER_NODE", "1")
    monkeypatch.setattr(shutil, "which", lambda _: None)
    with pytest.raises(pytest.fail.Exception, match="refusing to skip"):
        test_internalization_routes_and_catalog(tmp_path)
