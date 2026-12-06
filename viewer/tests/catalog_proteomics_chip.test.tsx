import test from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import path from "node:path";
import React from "react";
import { renderToStaticMarkup } from "react-dom/server";

import { CatalogRowView, CatalogTableHeader } from "../components/CatalogTable/CatalogRowView";
import { withProteomicsCounts } from "../lib/surface-proteomics-server";
import type { CatalogRow } from "../lib/surfaceome";

function baseRow(overrides: Partial<CatalogRow> = {}): CatalogRow {
  return {
    symbol: "EGFR",
    uniprot: "P00533",
    hgnc_id: "HGNC:3236",
    ensembl_gene: "ENSG00000146648",
    n_sources: 5,
    db: { uniprot: 1, go: 1, surfy: 1, cspa: 1, hpa: 1 },
    triage_by_model: [null, { verdict: "yes", reason: "canonical_tm" }, null],
    deep_dive: true,
    deep_dive_tier: "canonical",
    ...overrides,
  };
}

test("Proteomics column InfoTip links to /surface-proteomics/ and explains chip colors", () => {
  const html = renderToStaticMarkup(
    React.createElement(CatalogTableHeader, {
      sortKey: "symbol",
      sortDir: "asc",
      onSort: () => {},
      n_proteomics_datasets: 105,
    }),
  );
  assert.match(html, /href="\/surface-proteomics\/"/);
  assert.match(html, /105 published intact-cell/);
  assert.match(html, /surface-enriched/);
  assert.match(html, /intracellular carryover pattern/i);
});

test("Proteomics row chip colors by surface-vs-background preference verdict", () => {
  const cases: Array<{
    pref: CatalogRow["sp_pref"];
    mean?: number;
    expectedClass: string;
    expectedTitle: RegExp;
  }> = [
    { pref: "enriched", mean: 24, expectedClass: "spEnriched", expectedTitle: /Surface-enriched \(\+24/ },
    { pref: "unclear", mean: -3, expectedClass: "spUnclear", expectedTitle: /No clear difference \(-3/ },
    { pref: "carryover", mean: -18, expectedClass: "spCarryover", expectedTitle: /Intracellular carryover pattern \(-18/ },
    { pref: undefined, expectedClass: "spNeutral", expectedTitle: /no quantitative background comparison/ },
  ];

  for (const c of cases) {
    const html = renderToStaticMarkup(
      React.createElement(CatalogRowView, {
        row: baseRow({ sp_counted: 73, sp_pref: c.pref, sp_pref_mean: c.mean }),
        isSelected: false,
        onSelect: () => {},
        n_proteomics_datasets: 88,
      }),
    );
    assert.match(html, new RegExp(`proteomicsChip[^"]*${c.expectedClass}`));
    assert.match(html, c.expectedTitle);
    assert.match(html, /73 of 88/);
    assert.match(html, />83%<\/a>/);
  }
});

test("withProteomicsCounts attaches sp_pref and sp_pref_mean alongside sp_counted", () => {
  // P00533 (EGFR) is surface-enriched; P27797 (CALR) is an abundant ER carryover protein.
  const rows = withProteomicsCounts([
    baseRow({ symbol: "EGFR", uniprot: "P00533" }),
    baseRow({ symbol: "CALR", uniprot: "P27797", deep_dive: false, deep_dive_tier: null }),
  ]);
  const egfr = rows[0];
  const calr = rows[1];
  assert.ok((egfr.sp_counted ?? 0) > 20);
  assert.equal(egfr.sp_pref, "enriched");
  assert.ok((egfr.sp_pref_mean ?? 0) >= 10);

  assert.ok((calr.sp_counted ?? 0) > 20);
  assert.equal(calr.sp_pref, "carryover");
  assert.ok((calr.sp_pref_mean ?? 0) <= -10);
});

test("L1Review CSS gives table refs and context links visible color, underline, and external cue", () => {
  const css = readFileSync(
    path.join(process.cwd(), "components", "L1Review", "L1Review.module.css"),
    "utf8",
  );
  assert.match(css, /\.table a[\s\S]*?color:\s*var\(--accent\)/);
  assert.match(css, /\.table a[\s\S]*?text-decoration:\s*underline/);
  assert.match(css, /\.table a\[target="_blank"\]::after/);
});
