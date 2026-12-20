"""Guard README deep-dive tier counts and Worker data_release metadata against drift.

Failure mode this guards against
================================

Commit bf59d9e3 updated README.md's deep-dive candidate total from 5,130 to
5,332 while leaving the per-tier counts stuck at v1.0.0 (sum = 5,130) and the
zero-DB rescue count at 960. Separately, `/v1` and `/v1/catalog` surfaced only
`universe_version` (unchanged across releases 1.0.0, 1.3.0, and 1.4.0) without
the active numbered `data_release` version, leaving external users unable to
reconcile counts across the live API, README, and preprint.

These tests assert:
1. README.md's five `deep_dive_tier` counts sum exactly to its stated candidate
   total, and its prose `canonical`/`likely` figures match the table.
2. When `data/processed/figures/deep_dive_final_categories.tsv` is materialized
   (not an unsmudged git-LFS pointer), README.md's tier counts match the TSV.
3. The live Worker router surfaces `data_release` and `data_release_doi` on
   both `GET /v1` (`versions`) and `GET /v1/catalog` (and degrades cleanly to
   `null` when the `data_release` table is absent).
"""

from __future__ import annotations

import csv
import os
import re
import shutil
import subprocess
from collections import Counter
from pathlib import Path

import pytest

from _worker_test_util import REPO_ROOT, stage_worker_for_node

README_PATH = REPO_ROOT / "README.md"
TIER_TSV_PATH = REPO_ROOT / "data/processed/figures/deep_dive_final_categories.tsv"
_TIERS = ("canonical", "likely", "low", "no", "uncertain")


def _parse_int(raw: str) -> int:
    return int(raw.replace(",", ""))


def _parse_readme_tier_counts(text: str) -> tuple[int, dict[str, int]]:
    total_m = re.search(
        r"for the ([\d,]+) candidates that survive triage", text
    )
    assert total_m, "README.md missing deep-dive candidate total sentence"
    candidate_total = _parse_int(total_m.group(1))

    tier_row_m = re.search(r"\| `deep_dive_tier` \|([^\n]+)\|", text)
    assert tier_row_m, "README.md missing `deep_dive_tier` table row"
    row_text = tier_row_m.group(1)

    counts: dict[str, int] = {}
    for tier in _TIERS:
        m = re.search(rf"`{tier}` \(([\d,]+)\)", row_text)
        assert m, f"README.md `deep_dive_tier` row missing `{tier}` count"
        counts[tier] = _parse_int(m.group(1))
    return candidate_total, counts


def test_readme_tier_counts_are_internally_consistent() -> None:
    text = README_PATH.read_text(encoding="utf-8")
    candidate_total, counts = _parse_readme_tier_counts(text)

    assert sum(counts.values()) == candidate_total, (
        f"README.md tier counts sum to {sum(counts.values())} != candidate total "
        f"{candidate_total}: {counts}"
    )

    prose_m = re.search(
        r"the result is ([\d,]+) high-confidence \(`canonical`\) surface proteins "
        r"and ([\d,]+) with weaker or context-dependent evidence \(`likely`\)",
        text,
    )
    assert prose_m, "README.md missing canonical/likely summary sentence"
    assert _parse_int(prose_m.group(1)) == counts["canonical"]
    assert _parse_int(prose_m.group(2)) == counts["likely"]

    diagram_m = re.search(r"triage agent ──▶ ([\d,]+) candidates", text)
    assert diagram_m, "README.md missing ASCII pipeline diagram candidate count"
    assert _parse_int(diagram_m.group(1)) == candidate_total

    assert re.search(r"v\d+\.\d+\.\d+", text), (
        "README.md must name the numbered data release version alongside its counts"
    )


def test_readme_tier_counts_match_figure_source_tsv() -> None:
    if not TIER_TSV_PATH.is_file():
        pytest.skip("deep_dive_final_categories.tsv absent")
    head = TIER_TSV_PATH.read_text(encoding="utf-8", errors="replace")[:80]
    if head.startswith("version https://git-lfs.github.com/spec/v1"):
        pytest.skip("deep_dive_final_categories.tsv is an unsmudged git-LFS pointer")

    with TIER_TSV_PATH.open(encoding="utf-8") as fh:
        tsv_counts = Counter(r["category"] for r in csv.DictReader(fh, delimiter="\t"))

    candidate_total, readme_counts = _parse_readme_tier_counts(
        README_PATH.read_text(encoding="utf-8")
    )
    assert candidate_total == sum(tsv_counts.values())
    for tier in _TIERS:
        assert readme_counts[tier] == tsv_counts[tier], (
            f"README.md `{tier}`={readme_counts[tier]} != TSV {tsv_counts[tier]}"
        )


def test_worker_exposes_data_release_on_v1_and_catalog(tmp_path: Path) -> None:
    node = shutil.which("node")
    if node is None:
        if os.environ.get("REQUIRE_WORKER_NODE") == "1":
            pytest.fail("Worker tests require Node; refusing to skip")
        pytest.skip("Node is required for Worker tests")

    stage_worker_for_node(tmp_path)
    (tmp_path / "test.mjs").write_text(
        r'''
import assert from "node:assert/strict";
import worker from "./worker.mjs";

globalThis.caches = {
  default: { match: async () => undefined, put: async () => {} },
};

function makeEnv(hasReleaseTable) {
  return {
    DB: {
      prepare(sql) {
        return {
          bind() { return this; },
          async first() {
            if (sql.includes("FROM surface_annotation")) return { n: 5332 };
            if (sql.includes("FROM benchmark_version")) return { bench_version: "21731d746b50" };
            if (sql.includes("FROM candidate_universe_release")) {
              return { universe_version: "cu_2026_05_12_post_silentdrop_fix", n_rows: 1, loaded_at: "2026-05-12" };
            }
            if (sql.includes("FROM data_release")) {
              if (!hasReleaseTable) throw new Error("no such table: data_release");
              return { version: "1.4.0", zenodo_version_doi: "10.5281/zenodo.24853723" };
            }
            return null;
          },
          async all() {
            if (sql.includes("FROM candidate_universe_public u")) {
              return { results: [{ gene_symbol: "ERBB2", n_sources_surface: 5 }] };
            }
            return { results: [] };
          },
        };
      },
    },
  };
}

async function fetchJson(env, path) {
  const pending = [];
  const res = await worker.fetch(
    new Request("https://api.deliverome.org/surfaceome" + path),
    env,
    { waitUntil(p) { pending.push(p); } },
  );
  await Promise.all(pending);
  assert.equal(res.status, 200);
  return res.json();
}

const idx = await fetchJson(makeEnv(true), "/v1");
assert.equal(idx.versions.data_release, "1.4.0");
assert.equal(idx.versions.data_release_doi, "10.5281/zenodo.24853723");

const cat = await fetchJson(makeEnv(true), "/v1/catalog");
assert.equal(cat.data_release, "1.4.0");
assert.equal(cat.data_release_doi, "10.5281/zenodo.24853723");

const idxMissing = await fetchJson(makeEnv(false), "/v1");
assert.equal(idxMissing.versions.data_release, null);
assert.equal(idxMissing.versions.data_release_doi, null);

const catMissing = await fetchJson(makeEnv(false), "/v1/catalog");
assert.equal(catMissing.data_release, null);
assert.equal(catMissing.data_release_doi, null);
''',
        encoding="utf-8",
    )
    subprocess.run(
        [node, str(tmp_path / "test.mjs")],
        check=True,
        capture_output=True,
        text=True,
    )
