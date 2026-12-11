"""``POST /v1/l1-review`` takes a name (rate-limited per IP), or the optional token.

Outside reviewers of the L1 library type a name without a CAPTCHA or shared token
(Turnstile was removed on 2026-11-26 at Becca Carlson's request). The name is trusted
as typed because reviews are advisory and a person reads each one; a per-IP limit keeps
out floods. The ``X-L1-Review-Token`` header still works and skips the rate limit.

These tests pin, against the real Worker router with D1 and KV stubbed:

* a missing or over-long name is rejected before consuming rate-limit quota;
* a normal submission without Turnstile succeeds with ``auth_method == "rate_limited"``
  and never calls ``challenges.cloudflare.com``;
* the 31st submission from one IP in an hour gets 429, under its own KV counter
  (the feedback form's 5/hour counter is untouched);
* a success stores the row with the name as typed and ``auth_method``;
* the token path skips the rate limit; a wrong token falls through to the rate-limited
  path instead of getting ``auth_method == "token"``;
* with no KV rate-limit binding and no token the endpoint answers 503, never runs open;
* a Worker deployed before migration ``l1_review_v2`` still stores the row;
* reads still need the token.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
from pathlib import Path

import pytest

from _worker_test_util import stage_worker_for_node

_ROOT = Path(__file__).resolve().parents[1]
_WORKER = _ROOT / "cloudflare/workers/surfaceome_api/src/index.js"

_HARNESS = r"""
import { writeFileSync } from "node:fs";
import worker, { classifyUsagePage } from "./worker.mjs";

const [, , outPath] = process.argv;
globalThis.caches = { default: { match: async () => undefined, put: async () => {} } };

// Any outbound fetch (e.g. Turnstile siteverify) must fail loudly unless explicitly allowed for Resend email tests.
const fetchCalls = [];
let allowResend = false;
globalThis.fetch = async (url, init) => {
  const s = String(url);
  fetchCalls.push({ url: s, body: init?.body ? JSON.parse(String(init.body)) : null });
  if (allowResend && s === "https://api.resend.com/emails") {
    return new Response(JSON.stringify({ id: "email-1" }), { status: 200 });
  }
  throw new Error(`unexpected fetch ${url}`);
};

// D1 stub: records INSERTs; `legacy` rejects auth_method/is_public columns like a
// database that has only migration l1_review_v1.
const makeDb = ({ legacy = false, rows = null } = {}) => {
  const inserts = [];
  return {
    inserts,
    prepare(sql) {
      let args = [];
      return {
        bind(...v) { args = v; return this; },
        async run() {
          if (legacy && (sql.includes("auth_method") || sql.includes("is_public"))) {
            const col = sql.includes("auth_method") ? "auth_method" : "is_public";
            throw new Error(`D1_ERROR: table l1_review has no column named ${col}: SQLITE_ERROR`);
          }
          const cols = sql.match(/\(([^)]*)\)\s*VALUES/s)[1].split(",").map((c) => c.trim());
          inserts.push(Object.fromEntries(cols.map((c, i) => [c, args[i]])));
          return { success: true };
        },
        async all() {
          if (legacy && sql.includes("is_public")) {
            throw new Error("D1_ERROR: no such column: is_public: SQLITE_ERROR");
          }
          if (!rows) return { results: [] };
          const list = sql.includes("FROM l1_alt_tag") ? (rows.alt_tags ?? []) : (rows.reviews ?? []);
          const filtered = sql.includes("WHERE is_public = 1")
            ? list.filter((r) => r.is_public === 1).map(({ auth_method, ...rest }) => rest)
            : list;
          return { results: filtered };
        },
        async first() { return null; },
      };
    },
  };
};
const makeKv = () => {
  const store = new Map();
  return { store, get: async (k) => store.get(k) ?? null, put: async (k, v) => { store.set(k, v); } };
};

const verdict = { kind: "verdict", reviewer: "  Dr. Ada Q. Reviewer  ", member_id: "l1-m0006",
  design_id: "l1-p0006", sequence_sha256: "f".repeat(64), gene_symbol: "GENEE", verdict: "good",
  reason: "", load_version: "l1d-0123456789abcdef" };
const alt = { kind: "alt_tag", reviewer: "Ada", member_id: "l1-m0006", design_id: "l1-p0006",
  gene_symbol: "GENEE", insert_after_residue: 60, placement: "internal", reason: "loop 2",
  load_version: "l1d-0123456789abcdef" };

const ctx = { waitUntil() {}, passThroughOnException() {} };
const call = async (env, { method = "POST", path = "/v1/l1-review", body, token, invite, origin, ip = "203.0.113.9" } = {}) => {
  const headers = { "Content-Type": "application/json", "CF-Connecting-IP": ip };
  if (token) headers["X-L1-Review-Token"] = token;
  if (invite) headers["X-L1-Invite-Token"] = invite;
  if (origin) headers["Origin"] = origin;
  const r = await worker.fetch(
    new Request(`https://api.test${path}`, { method, headers, body: body && JSON.stringify(body) }), env, ctx);
  const text = await r.text();
  let parsed = text;
  try { parsed = JSON.parse(text); } catch {}
  return { status: r.status, body: parsed };
};
const baseEnv = (over = {}) => ({
  DB: makeDb(), FEEDBACK_DB: makeDb(), FEEDBACK_RATELIMIT: makeKv(),
  L1_REVIEW_TOKEN: "s3cret",
  L1_INVITE_TOKENS: "plain-invite,sab:sab-code-42,Dr. Aashish Manglik:aashish-key",
  ...over,
});

const out = {};
const run = async (name, env, opts) => {
  const before = fetchCalls.length;
  const r = await call(env, opts);
  out[name] = {
    ...r,
    inserts: env.FEEDBACK_DB.inserts.slice(),
    fetches: fetchCalls.slice(before),
    kv_keys: env.FEEDBACK_RATELIMIT ? [...env.FEEDBACK_RATELIMIT.store.keys()] : [],
  };
};

await run("missing_name", baseEnv(), { body: { ...verdict, reviewer: "   " } });
await run("long_name", baseEnv(), { body: { ...verdict, reviewer: "x".repeat(81) } });
await run("wrong_token", baseEnv(), { body: verdict, token: "wrong" });
await run("success_verdict", baseEnv(), { body: verdict });
await run("success_alt", baseEnv(), { body: alt });
await run("token_path", baseEnv(), { body: verdict, token: "s3cret" });
await run("invite_plain", baseEnv(), { body: verdict, invite: "plain-invite" });
await run("invite_labeled", baseEnv(), { body: verdict, invite: "sab-code-42" });
await run("invite_prefill_name", baseEnv(), { body: { ...verdict, reviewer: "" }, invite: "aashish-key" });
await run("invite_plain_missing_name", baseEnv(), { body: { ...verdict, reviewer: "" }, invite: "plain-invite" });
await run("invite_wrong", baseEnv(), { body: verdict, invite: "not-a-valid-invite" });
await run("foreign_origin", baseEnv(), { body: verdict, origin: "https://evil.example" });
await run("allowed_origin", baseEnv(), { body: verdict, origin: "https://surfaceome.deliverome.org" });
await run("honeypot", baseEnv(), { body: { ...verdict, website: "https://spam.example" } });
await run("no_ratelimit_no_token", baseEnv({ FEEDBACK_RATELIMIT: undefined, L1_REVIEW_TOKEN: undefined }),
  { body: verdict });
await run("token_only_deploy", baseEnv({ FEEDBACK_RATELIMIT: undefined }), { body: verdict, token: "s3cret" });
await run("legacy_db", baseEnv({ FEEDBACK_DB: makeDb({ legacy: true }) }), { body: verdict });

// Rate limit: 100 per IP per hour, then 429; another IP is unaffected; token and
// invite paths are not counted.
{
  const env = baseEnv();
  const statuses = [];
  for (let i = 0; i < 101; i++) {
    statuses.push((await call(env, { body: verdict })).status);
  }
  const other = await call(env, { body: verdict, ip: "198.51.100.7" });
  const viaToken = await call(env, { body: verdict, token: "s3cret" });
  const viaInvite = await call(env, { body: verdict, invite: "sab-code-42" });
  out.rate = {
    statuses, last: (await call(env, { body: verdict })).body,
    other: other.status, via_token: viaToken.status, via_invite: viaInvite.status,
    stored: env.FEEDBACK_DB.inserts.length,
    keys: [...env.FEEDBACK_RATELIMIT.store.keys()],
  };
}

// Global daily cap stops distributed IP floods while invite/token still succeed.
{
  const env = baseEnv({ L1_REVIEW_GLOBAL_DAILY_MAX: "2" });
  const s1 = (await call(env, { body: verdict, ip: "198.51.100.1" })).status;
  const s2 = (await call(env, { body: verdict, ip: "198.51.100.2" })).status;
  const s3 = await call(env, { body: verdict, ip: "198.51.100.3" });
  const inv = await call(env, { body: verdict, ip: "198.51.100.4", invite: "sab-code-42" });
  out.global_cap = { s1, s2, s3_status: s3.status, s3_body: s3.body, inv_status: inv.status };
}

// Atomic burst limiter rejects immediately when tripped.
{
  const env = baseEnv({ RATE_LIMITER_HEAVY: { limit: async () => ({ success: false }) } });
  out.burst_blocked = await call(env, { body: verdict });
}

// Reads unchanged: token required (invite token must NOT unlock reads).
out.read_no_token = await call(baseEnv(), { method: "GET" });
out.read_invite_token = await call(baseEnv(), { method: "GET", invite: "sab-code-42" });
out.read_token = await call(baseEnv(), { method: "GET", token: "s3cret" });
out.export_no_token = await call(baseEnv(), { method: "GET", path: "/v1/l1-review/export.tsv" });

// Public opt-in reads (/v1/l1-review/public) return only is_public=1 rows without auth_method.
{
  const seeded = makeDb({
    rows: {
      reviews: [
        { review_id: "r-pub", reviewer: "Ada", gene_symbol: "GENEE", verdict: "good", is_public: 1, auth_method: "rate_limited" },
        { review_id: "r-priv", reviewer: "Bob", gene_symbol: "GENEE", verdict: "no", is_public: 0, auth_method: "invite" },
      ],
      alt_tags: [
        { suggestion_id: "a-pub", reviewer: "Ada", gene_symbol: "GENEE", insert_after_residue: 60, is_public: 1, auth_method: "rate_limited" },
        { suggestion_id: "a-priv", reviewer: "Bob", gene_symbol: "GENEE", insert_after_residue: 80, is_public: 0, auth_method: "token" },
      ],
    },
  });
  out.public_read = await call(baseEnv({ FEEDBACK_DB: seeded }), { method: "GET", path: "/v1/l1-review/public" });
  out.public_read_legacy = await call(baseEnv({ FEEDBACK_DB: makeDb({ legacy: true }) }), { method: "GET", path: "/v1/l1-review/public" });
}

// Public opt-in write + Resend email notification when RESEND_API_KEY + MAINTAINER_EMAIL are set.
{
  allowResend = true;
  const before = fetchCalls.length;
  const env = baseEnv({ RESEND_API_KEY: "re_test_key", MAINTAINER_EMAIL: "becca@deliverome.org" });
  const rPub = await call(env, { body: { ...verdict, is_public: true, reason: "Looks great" } });
  const rPriv = await call(env, { body: { ...alt, is_public: false } });
  allowResend = false;
  out.public_and_resend = {
    pub_status: rPub.status,
    pub_is_public: rPub.body.is_public,
    priv_status: rPriv.status,
    priv_is_public: rPriv.body.is_public,
    inserts: env.FEEDBACK_DB.inserts.slice(),
    fetches: fetchCalls.slice(before),
  };
}

// Magic-link whoami resolves pre-filled reviewer name without leaking reviews.
out.whoami_named = await call(baseEnv(), { method: "GET", path: "/v1/l1-review/whoami", invite: "aashish-key" });
out.whoami_plain = await call(baseEnv(), { method: "GET", path: "/v1/l1-review/whoami", invite: "plain-invite" });
out.whoami_bad = await call(baseEnv(), { method: "GET", path: "/v1/l1-review/whoami", invite: "nope" });
out.whoami_none = await call(baseEnv(), { method: "GET", path: "/v1/l1-review/whoami" });

// Feedback moderation: GET returns confirmation form without mutating D1; POST mutates.
{
  const modSecret = "mod-secret-key";
  const key = await crypto.subtle.importKey(
    "raw", new TextEncoder().encode(modSecret),
    { name: "HMAC", hash: "SHA-256" }, false, ["sign"],
  );
  const sigBuf = await crypto.subtle.sign("HMAC", key, new TextEncoder().encode("fb-1:discard"));
  const sig = Buffer.from(sigBuf).toString("base64url");
  const updates = [];
  const fbDb = {
    prepare(sql) {
      let args = [];
      return {
        bind(...v) { args = v; return this; },
        async first() {
          return { id: "fb-1", gene_symbol: "C11orf24", submitter_name: "Ada", comment: "hi", status: "pending" };
        },
        async run() { updates.push({ sql, args }); return { success: true }; },
      };
    },
  };
  const env = baseEnv({ FEEDBACK_DB: fbDb, MAGIC_LINK_SECRET: modSecret });
  const getRes = await worker.fetch(
    new Request(`https://api.test/v1/feedback/moderate?id=fb-1&action=discard&t=${sig}`, { method: "GET" }),
    env, ctx,
  );
  const getHtml = await getRes.text();
  const updatesAfterGet = updates.length;
  const postRes = await worker.fetch(
    new Request(`https://api.test/v1/feedback/moderate`, {
      method: "POST",
      headers: { "Content-Type": "application/x-www-form-urlencoded" },
      body: new URLSearchParams({ id: "fb-1", action: "discard", t: sig }).toString(),
    }),
    env, ctx,
  );
  const postHtml = await postRes.text();
  out.moderate = {
    get_status: getRes.status,
    get_has_form: getHtml.includes('method="POST"'),
    updates_after_get: updatesAfterGet,
    post_status: postRes.status,
    post_discarded: postHtml.includes("Discarded"),
    updates_after_post: updates.length,
  };
}

// Usage page classification covers /v1-review/, /v1-review/<slug>, and /surface-proteomics/.
out.usage = {
  v1_review: classifyUsagePage("/v1-review/"),
  v1_review_gene: classifyUsagePage("/v1-review/FCGRT"),
  v1_review_ortholog: classifyUsagePage("/v1-review/FAP-mouse/"),
  l1_review_gene: classifyUsagePage("/l1-review/egfr"),
  v1_review_deep: classifyUsagePage("/v1-review/FCGRT/extra"),
  surface_proteomics: classifyUsagePage("/surface-proteomics/"),
};

writeFileSync(outPath, JSON.stringify(out));
"""




@pytest.fixture(scope="module")
def results(tmp_path_factory: pytest.TempPathFactory) -> dict:
    node = shutil.which("node")
    if node is None:
        if os.environ.get("REQUIRE_WORKER_NODE") == "1":
            pytest.fail("Worker checks require Node; refusing to skip")
        pytest.skip("Node is required for Worker tests")
    tmp = tmp_path_factory.mktemp("l1_review_auth")
    stage_worker_for_node(tmp)
    (tmp / "harness.mjs").write_text(_HARNESS)
    result = subprocess.run(
        [node, "--no-warnings", str(tmp / "harness.mjs"), str(tmp / "out.json")],
        capture_output=True,
        text=True,
    )
    assert result.returncode == 0, result.stderr
    return json.loads((tmp / "out.json").read_text())


@pytest.mark.parametrize("case", ["missing_name", "long_name"])
def test_name_is_required_and_checked_before_rate_limit(
    results: dict, case: str
) -> None:
    r = results[case]
    assert r["status"] == 400
    assert r["body"] == {"error": "invalid_reviewer"}
    assert r["kv_keys"] == [], "a form error must not consume rate-limit quota"
    assert r["fetches"] == []
    assert r["inserts"] == []


def test_success_stores_the_name_as_typed_without_turnstile(results: dict) -> None:
    r = results["success_verdict"]
    assert r["status"] == 201
    assert r["fetches"] == []
    assert r["body"]["auth_method"] == "rate_limited"
    (row,) = r["inserts"]
    assert row["reviewer"] == "Dr. Ada Q. Reviewer"
    assert row["auth_method"] == "rate_limited"
    assert row["verdict"] == "good"
    a = results["success_alt"]
    assert a["status"] == 201
    assert a["fetches"] == []
    assert a["inserts"][0]["auth_method"] == "rate_limited"
    assert a["inserts"][0]["insert_after_residue"] == 60


def test_wrong_token_falls_back_to_rate_limited_path(results: dict) -> None:
    r = results["wrong_token"]
    assert r["status"] == 201
    assert r["body"]["auth_method"] == "rate_limited"
    assert r["kv_keys"] and all(
        k.startswith("l1rl:") or k.startswith("l1rl_global:") for k in r["kv_keys"]
    )


def test_token_path_skips_rate_limit(results: dict) -> None:
    for case in ("token_path", "token_only_deploy"):
        r = results[case]
        assert r["status"] == 201, case
        assert r["fetches"] == [], case
        assert r["kv_keys"] == [], case
        assert r["inserts"][0]["auth_method"] == "token", case


def test_invite_tokens_skip_rate_limit_and_tag_cohort(results: dict) -> None:
    plain = results["invite_plain"]
    assert plain["status"] == 201
    assert plain["kv_keys"] == []
    assert plain["inserts"][0]["auth_method"] == "invite"

    labeled = results["invite_labeled"]
    assert labeled["status"] == 201
    assert labeled["kv_keys"] == []
    assert labeled["inserts"][0]["auth_method"] == "invite:sab"

    prefill = results["invite_prefill_name"]
    assert prefill["status"] == 201
    assert prefill["kv_keys"] == []
    assert prefill["inserts"][0]["reviewer"] == "Dr. Aashish Manglik"
    assert prefill["inserts"][0]["auth_method"] == "invite:dr_aashish_manglik"

    plain_no_name = results["invite_plain_missing_name"]
    assert plain_no_name["status"] == 400
    assert plain_no_name["body"] == {"error": "invalid_reviewer"}
    assert plain_no_name["inserts"] == []

    wrong = results["invite_wrong"]
    assert wrong["status"] == 201
    assert wrong["body"]["auth_method"] == "rate_limited"


def test_magic_link_whoami_resolves_display_name(results: dict) -> None:
    assert results["whoami_named"]["status"] == 200
    assert results["whoami_named"]["body"] == {
        "valid": True,
        "reviewer": "Dr. Aashish Manglik",
        "auth_method": "invite:dr_aashish_manglik",
    }
    assert results["whoami_plain"]["status"] == 200
    assert results["whoami_plain"]["body"] == {
        "valid": True,
        "reviewer": None,
        "auth_method": "invite",
    }
    assert results["whoami_bad"]["status"] == 401
    assert results["whoami_none"]["status"] == 401


def test_origin_check_and_honeypot(results: dict) -> None:
    assert results["foreign_origin"]["status"] == 403
    assert results["foreign_origin"]["body"] == {"error": "forbidden_origin"}
    assert results["foreign_origin"]["inserts"] == []

    assert results["allowed_origin"]["status"] == 201
    assert len(results["allowed_origin"]["inserts"]) == 1

    hp = results["honeypot"]
    assert hp["status"] == 201
    assert hp["inserts"] == [], "honeypot submission must not write to D1"
    assert hp["kv_keys"] == []


def test_no_ratelimit_binding_and_no_token_is_closed(results: dict) -> None:
    r = results["no_ratelimit_no_token"]
    assert r["status"] == 503
    assert r["body"] == {"error": "review_disabled"}
    assert r["inserts"] == []


def test_worker_before_migration_v2_still_stores_the_review(results: dict) -> None:
    r = results["legacy_db"]
    assert r["status"] == 201
    (row,) = r["inserts"]
    assert "auth_method" not in row
    assert row["reviewer"] == "Dr. Ada Q. Reviewer"


def test_rate_limit_is_100_per_ip_per_hour(results: dict) -> None:
    rate = results["rate"]
    assert rate["statuses"][:100] == [201] * 100
    assert rate["statuses"][100] == 429
    assert rate["last"] == {"error": "rate_limited"}
    assert rate["other"] == 201, "another IP has its own counter"
    assert rate["via_token"] == 201, "the token path is not rate-limited"
    assert rate["via_invite"] == 201, "the invite path is not rate-limited"
    assert rate["stored"] == 103
    assert rate["keys"] and all(
        k.startswith("l1rl:") or k.startswith("l1rl_global:") for k in rate["keys"]
    ), "must not share the feedback form's rl: counter"


def test_global_daily_cap_and_atomic_burst_limiter(results: dict) -> None:
    gc = results["global_cap"]
    assert gc["s1"] == 201
    assert gc["s2"] == 201
    assert gc["s3_status"] == 429
    assert gc["s3_body"] == {"error": "daily_limit_reached"}
    assert gc["inv_status"] == 201, "invited reviewers bypass the public daily cap"

    assert results["burst_blocked"]["status"] == 429
    assert results["burst_blocked"]["body"] == {"error": "rate_limited"}


def test_reads_still_need_the_token(results: dict) -> None:
    assert results["read_no_token"]["status"] == 401
    assert results["read_invite_token"]["status"] == 401, "invite tokens must be write-only"
    assert results["export_no_token"]["status"] == 401
    assert results["read_token"]["status"] == 200


def test_feedback_moderation_requires_post(results: dict) -> None:
    mod = results["moderate"]
    assert mod["get_status"] == 200
    assert mod["get_has_form"] is True
    assert mod["updates_after_get"] == 0, "GET must never mutate D1"
    assert mod["post_status"] == 200
    assert mod["post_discarded"] is True
    assert mod["updates_after_post"] == 1


def test_usage_sections_classify_v1_review_and_surface_proteomics(results: dict) -> None:
    assert results["usage"]["v1_review"] == {"page": "v1-review", "gene": ""}
    assert results["usage"]["v1_review_gene"] == {"page": "v1-review", "gene": "FCGRT"}
    assert results["usage"]["v1_review_ortholog"] == {"page": "v1-review", "gene": "FAP-MOUSE"}
    assert results["usage"]["l1_review_gene"] == {"page": "l1-review", "gene": "EGFR"}
    assert results["usage"]["v1_review_deep"] == {"page": "other", "gene": ""}
    assert results["usage"]["surface_proteomics"] == {"page": "surface-proteomics", "gene": ""}


def test_public_opt_in_endpoint_filters_private_rows_and_omits_auth_method(results: dict) -> None:
    pub = results["public_read"]
    assert pub["status"] == 200
    assert [r["review_id"] for r in pub["body"]["reviews"]] == ["r-pub"]
    assert [a["suggestion_id"] for a in pub["body"]["alt_tags"]] == ["a-pub"]
    assert "auth_method" not in pub["body"]["reviews"][0]
    assert "auth_method" not in pub["body"]["alt_tags"][0]

    legacy = results["public_read_legacy"]
    assert legacy["status"] == 200
    assert legacy["body"] == {"reviews": [], "alt_tags": []}


def test_public_flag_and_resend_email_notification(results: dict) -> None:
    pr = results["public_and_resend"]
    assert pr["pub_status"] == 201
    assert pr["pub_is_public"] == 1
    assert pr["priv_status"] == 201
    assert pr["priv_is_public"] == 0
    assert pr["inserts"][0]["is_public"] == 1
    assert pr["inserts"][1]["is_public"] == 0
    assert len(pr["fetches"]) == 2
    assert pr["fetches"][0]["url"] == "https://api.resend.com/emails"
    assert "[L1 Review] GENEE" in pr["fetches"][0]["body"]["subject"]
    assert "(public)" in pr["fetches"][0]["body"]["subject"]
    assert "(private)" in pr["fetches"][1]["body"]["subject"]
