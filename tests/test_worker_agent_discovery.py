"""Offline contract tests for Worker agent-discovery routes, HEAD, and .md lookup.

Prevents the `api.deliverome.org/robots.txt` HTTP 526 regression by testing both:
1. The real Worker router (via Node) for `/robots.txt`, `/llms.txt`, root `/`,
   `/surfaceome` (no trailing slash), `HEAD` requests, and case-insensitive
   `/v1/genes/{symbol}.md` lookup.
2. The committed `wrangler.toml.example` route pattern, asserting it covers the
   entire `api.deliverome.org/*` subdomain rather than only `/surfaceome/*`.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import tomllib
from pathlib import Path

import pytest

from _worker_test_util import REPO_ROOT, stage_worker_for_node

WRANGLER_TEMPLATE = (
    REPO_ROOT / "cloudflare" / "workers" / "surfaceome_api" / "wrangler.toml.example"
)


def test_wrangler_template_routes_entire_api_subdomain() -> None:
    """A route scoped to `api.deliverome.org/surfaceome/*` lets `/robots.txt`
    and `/llms.txt` fall through to origin 526 (RFC 9309 full disallow)."""
    cfg = tomllib.loads(WRANGLER_TEMPLATE.read_text(encoding="utf-8"))
    routes = cfg.get("routes", [])
    patterns = [r.get("pattern") for r in routes if isinstance(r, dict)]
    assert "api.deliverome.org/*" in patterns, (
        f"wrangler.toml.example must bind 'api.deliverome.org/*' so /robots.txt "
        f"and /llms.txt are served by the Worker; found routes={patterns}"
    )


def test_worker_robots_llms_head_and_case_insensitive_md(tmp_path: Path) -> None:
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
  default: {
    match: async () => undefined,
    put: async () => {},
  },
};

let rateCalls = 0;
const mdObjects = new Map([
  ["FN1.md", "# FN1\nFibronectin 1 record.\n"],
  ["C11orf24.md", "# C11orf24\nMixed-case symbol record.\n"],
]);

const env = {
  RATE_LIMITER: {
    async limit() {
      rateCalls++;
      return { success: true };
    },
  },
  GENE_MD: {
    async get(key) {
      const body = mdObjects.get(key);
      return body ? { body } : null;
    },
  },
  DB: {
    prepare(sql) {
      let args = [];
      return {
        bind(...values) {
          args = values;
          return this;
        },
        async first() {
          if (sql.includes("SELECT count(*) AS n FROM surface_annotation")) {
            return { n: 5332 };
          }
          if (sql.includes("SELECT COUNT(*) AS n FROM surface_annotation")) {
            return { n: 5332 };
          }
          if (sql.includes("FROM benchmark_version")) {
            return { bench_version: "v1" };
          }
          if (sql.includes("FROM candidate_universe_release")) {
            return { universe_version: "v1" };
          }
          if (sql.includes("SELECT gene_symbol FROM surface_annotation")) {
            const sym = String(args[0] || "").toLowerCase();
            if (sym === "c11orf24") return { gene_symbol: "C11orf24" };
            return null;
          }
          return null;
        },
        async all() {
          return { results: [] };
        },
      };
    },
  },
};

async function call(url, method = "GET") {
  const pending = [];
  const res = await worker.fetch(new Request(url, { method }), env, {
    waitUntil(p) {
      pending.push(p);
    },
  });
  await Promise.all(pending);
  return res;
}

// 1. /robots.txt at subdomain root and under /surfaceome/ — never rate-limited.
for (const url of [
  "https://api.deliverome.org/robots.txt",
  "https://api.deliverome.org/surfaceome/robots.txt",
]) {
  const r = await call(url);
  assert.equal(r.status, 200, url);
  assert.match(r.headers.get("Content-Type"), /text\/plain/);
  assert.equal(r.headers.get("Access-Control-Allow-Origin"), "*");
  const body = await r.text();
  assert.match(body, /^Allow:\s*\/$/m);
  assert.doesNotMatch(body, /^Disallow:\s*\S+/im);
  for (const bot of ["GPTBot", "OAI-SearchBot", "ClaudeBot", "PerplexityBot"]) {
    assert(body.includes(bot), `missing ${bot} in ${url}`);
  }
}

// 2. /llms.txt at subdomain root and under /surfaceome/ — never rate-limited.
for (const url of [
  "https://api.deliverome.org/llms.txt",
  "https://api.deliverome.org/surfaceome/llms.txt",
]) {
  const r = await call(url);
  assert.equal(r.status, 200, url);
  assert.match(r.headers.get("Content-Type"), /text\/plain/);
  const body = await r.text();
  assert(body.includes("https://api.deliverome.org/surfaceome/v1"));
  assert(body.includes("surfaceome-api.skill.md"));
}
assert.equal(rateCalls, 0, "robots.txt and llms.txt must bypass rate limiting");

// 3. Root `/`, `/surfaceome` (no slash), `/surfaceome/`, and `/surfaceome/v1` all return 200 JSON index.
for (const url of [
  "https://api.deliverome.org/",
  "https://api.deliverome.org/surfaceome",
  "https://api.deliverome.org/surfaceome/",
  "https://api.deliverome.org/surfaceome/v1",
]) {
  const r = await call(url);
  assert.equal(r.status, 200, url);
  const data = await r.json();
  assert.equal(data.service, "surfaceome");
  assert(Array.isArray(data.endpoints) && data.endpoints.length > 0);
}

// 4. OPTIONS advertises HEAD and HEAD succeeds with empty body across read routes.
const opt = await call("https://api.deliverome.org/surfaceome/v1", "OPTIONS");
assert.equal(opt.status, 204);
assert(opt.headers.get("Access-Control-Allow-Methods").includes("HEAD"));

for (const [url, expectedCt] of [
  ["https://api.deliverome.org/robots.txt", /text\/plain/],
  ["https://api.deliverome.org/llms.txt", /text\/plain/],
  ["https://api.deliverome.org/surfaceome/v1", /application\/json/],
  ["https://api.deliverome.org/surfaceome/v1/health", /application\/json/],
  ["https://api.deliverome.org/surfaceome/v1/genes/fn1.md", /text\/markdown/],
]) {
  const r = await call(url, "HEAD");
  assert.equal(r.status, 200, `HEAD ${url}`);
  assert.match(r.headers.get("Content-Type"), expectedCt);
  assert.equal(await r.text(), "", `HEAD ${url} must have empty body`);
}

// 5. Case-insensitive `.md` lookup (exact, uppercase, and mixed-case via D1).
for (const [sym, expectedFilename] of [
  ["FN1", "FN1.md"],
  ["fn1", "FN1.md"],
  ["Fn1", "FN1.md"],
  ["c11orf24", "C11orf24.md"],
  ["C11ORF24", "C11orf24.md"],
]) {
  const r = await call(`https://api.deliverome.org/surfaceome/v1/genes/${sym}.md`);
  assert.equal(r.status, 200, `${sym}.md`);
  assert.match(r.headers.get("Content-Type"), /text\/markdown/);
  assert(r.headers.get("Content-Disposition").includes(expectedFilename));
  assert((await r.text()).includes("# "));
}
const missingMd = await call("https://api.deliverome.org/surfaceome/v1/genes/NOPE999.md");
assert.equal(missingMd.status, 404);
''',
        encoding="utf-8",
    )

    proc = subprocess.run(
        [node, str(tmp_path / "test.mjs")],
        capture_output=True,
        text=True,
    )
    assert proc.returncode == 0, f"Node test failed:\nSTDOUT:\n{proc.stdout}\nSTDERR:\n{proc.stderr}"


def test_worker_handle_gene_forwards_primary_compartment_to_tier(tmp_path: Path) -> None:
    """/v1/genes/{symbol} must forward biological_context.subcellular_localization
    .primary_compartment into deepDiveTier so secreted+supportive genes (FN1)
    get the exact same `likely` tier as /v1/catalog."""
    node = shutil.which("node")
    if node is None:
        if os.environ.get("REQUIRE_WORKER_NODE") == "1":
            pytest.fail("Worker tests require Node; refusing to skip")
        pytest.skip("Node is required for Worker tests")

    stage_worker_for_node(
        tmp_path,
        catalog_presets_stub=(
            "const deepDiveTier = (f) => {\n"
            "  const g = f.evidence_grade_summary ?? f.evidence_grade;\n"
            "  const nonPmIndirect = g === 'supportive_but_indirect' && f.primary_compartment !== 'plasma_membrane';\n"
            "  return { tier: nonPmIndirect ? 'likely' : 'canonical', facet: null };\n"
            "};\n"
            "const isLowLiteratureSurface = () => false;"
        ),
    )
    (tmp_path / "test_gene_tier.mjs").write_text(
        r'''
import assert from "node:assert/strict";
import worker from "./worker.mjs";

globalThis.caches = {
  default: { match: async () => undefined, put: async () => {} },
};

const fn1Record = {
  gene: { hgnc_symbol: "FN1", uniprot_acc: "P02751" },
  executive_summary: { evidence_grade_summary: "supportive_but_indirect" },
  biological_context: { subcellular_localization: { primary_compartment: "secreted" } },
  filters: { evidence_grade: "supportive_but_indirect" },
  deterministic_features: {
    paralogs_checked: true,
    isoform_topologies_checked: true,
    orthologs: { checked: true },
    canonical_topology: { protein_length: 2477, tm_helix_count: 0 },
    surface_bind: { has_data: false },
    homo_oligomerization: { is_homo_oligomer: false },
  },
};

const env = {
  DB: {
    prepare(sql) {
      return {
        bind() { return this; },
        async first() {
          if (sql.includes("FROM surface_annotation")) {
            return {
              annotation_json: JSON.stringify(fn1Record),
              schema_version: "2.14.2",
              annotated_at: "2026-08-01T00:00:00Z",
              prompt_corpus_version: "2.50.2",
              cohort_run_id: "test",
            };
          }
          return null;
        },
        async all() { return { results: [] }; },
      };
    },
  },
};

const res = await worker.fetch(
  new Request("https://api.deliverome.org/surfaceome/v1/genes/FN1"),
  env,
  { waitUntil() {} },
);
assert.equal(res.status, 200);
const body = await res.json();
assert.equal(body.deep_dive_tier, "likely");
''',
        encoding="utf-8",
    )

    proc = subprocess.run(
        [node, str(tmp_path / "test_gene_tier.mjs")],
        capture_output=True,
        text=True,
    )
    assert proc.returncode == 0, f"Node test failed:\nSTDOUT:\n{proc.stdout}\nSTDERR:\n{proc.stderr}"


def test_worker_surface_bind_enrichment_receives_canonical_topo_version(
    tmp_path: Path,
) -> None:
    """Regression guard: enrichSurfaceBindAndBindome must receive canonicalTopoVersion
    (missing arg after ES-module split threw ReferenceError / CF 1101 on MUC22, MUC3B,
    PODXL, and SIGLEC5)."""
    node = shutil.which("node")
    if node is None:
        if os.environ.get("REQUIRE_WORKER_NODE") == "1":
            pytest.fail("Worker tests require Node; refusing to skip")
        pytest.skip("Node is required for Worker tests")

    entry = stage_worker_for_node(tmp_path)
    script = tmp_path / "test_sb_enrich.mjs"
    script.write_text(
        f'''
import assert from "node:assert/strict";
import worker from {entry.as_uri()!r};

globalThis.caches = {{ default: {{ match: async () => undefined, put: async () => {{}} }} }};

const podxlRecord = {{
  gene: {{ hgnc_symbol: "PODXL", uniprot_acc: "O00592" }},
  executive_summary: {{ evidence_grade_summary: "direct_multi_method" }},
  biological_context: {{ subcellular_localization: {{ primary_compartment: "plasma_membrane" }} }},
  filters: {{ surface_accessibility: "yes", confidence: "high", evidence_grade: "direct_multi_method" }},
  deterministic_features: {{
    paralogs_checked: true,
    isoform_topologies_checked: true,
    orthologs: {{ checked: true }},
    canonical_topology: {{ protein_length: 10, tm_helix_count: 1, predicted_surface_membrane: true }},
    surface_bind: {{ has_data: false }},
    homo_oligomerization: {{ is_homo_oligomer: false }},
  }},
}};

const env = {{
  DB: {{
    prepare(sql) {{
      return {{
        bind() {{ return this; }},
        async first() {{
          if (sql.includes("FROM surface_annotation")) {{
            return {{
              annotation_json: JSON.stringify(podxlRecord),
              schema_version: "2.14.2",
              annotated_at: "2026-08-01T00:00:00Z",
              prompt_corpus_version: "2.50.2",
              cohort_run_id: "test",
            }};
          }}
          if (sql.includes("FROM topology_release")) {{
            return {{ topology_version: "v1-test" }};
          }}
          if (sql.includes("FROM surface_bind_protein")) {{
            return {{
              chain: "A", main_class: "TM", sub_class: "1TM", protein_name: "PODXL",
              n_sites: 1, n_seeds_alpha: 2, n_seeds_beta: 1, n_seeds_total: 3, pdbs: "[]",
            }};
          }}
          if (sql.includes("FROM topology_public")) {{
            return {{ per_residue_topology: "OOOOOMIIII" }};
          }}
          return null;
        }},
        async all() {{
          if (sql.includes("FROM surface_bind_site")) {{
            return {{
              results: [{{
                site_id: 1, anchor_residue: 3, area_a2: 450,
                n_seeds_alpha: 2, n_seeds_beta: 1, hydrophobicity: 0.4,
              }}],
            }};
          }}
          return {{ results: [] }};
        }},
      }};
    }},
  }},
}};

const res = await worker.fetch(
  new Request("https://api.deliverome.org/surfaceome/v1/genes/PODXL"),
  env,
  {{ waitUntil() {{}} }},
);
assert.equal(res.status, 200);
const body = await res.json();
assert.equal(body.deterministic_features.surface_bind.has_data, true);
assert.equal(body.deterministic_features.surface_bind.sites[0].anchor_topology, "extracellular");
''',
        encoding="utf-8",
    )

    proc = subprocess.run(
        [node, str(script)],
        capture_output=True,
        text=True,
    )
    assert proc.returncode == 0, f"Node test failed:\nSTDOUT:\n{proc.stdout}\nSTDERR:\n{proc.stderr}"
