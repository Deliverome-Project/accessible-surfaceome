# Surfaceome public API (Cloudflare Worker)

Read-only public API serving the `surfaceome_public` D1 mirror.

## Endpoints

Grouped by scope: **SurfaceBench** (labeled eval) → **genome-wide** sweep → per-gene **deep dive**.

### SurfaceBench (147-gene labeled eval)

| Method | Path | Returns |
|---|---|---|
| `GET` | `/v1/benchmark` | Full benchmark truth labels (latest bench_version) |
| `GET` | `/v1/benchmark/:symbol` | Single gene's truth label |
| `GET` | `/v1/benchmark/export.tsv` | Long-format TSV: bench-restricted multi-model sweep, one row per (gene × model × variant) cell, 34 cols including truth labels + per-source DB votes joined in. Flat shape of `/v1/benchmark/matrix`: the verdict is the cell's 3-replicate majority, plus `n_reps`, `majority_agreement`, `is_match` and replicate-summed `*_total` telemetry. |
| `GET` | `/v1/benchmark/matrix` | Wide nested JSON: per-gene truth + DB votes + per-model verdicts across all prompt variants. Each cell is the majority over its replicates (refused replicates excluded), the same per-cell numbers as the paper and `mainbench_canonical_v2.tsv`. |

### Genome-wide (~19k human protein-coding genes)

| Method | Path | Returns |
|---|---|---|
| `GET` | `/v1/catalog` | Genome-wide table — candidate-universe rows × DB flags × latest triage × deep-dive flag (drives the viewer's index) |
| `GET` | `/v1/catalog/:symbol` | One catalog row |
| `GET` | `/v1/genes/:symbol.md` | The record as Markdown, served from R2 |
| `GET` | `/v1/meta/sizes` | Payload sizes per endpoint |
| `GET` | `/v1/triage/:symbol` | Triage agent verdicts across (model × variant × replicate) — no costs |
| `GET` | `/v1/triage/export.tsv` | Long-format TSV of every triage run for one `run_id`, 21 cols including DB votes + `uniprot_acc` joined server-side. Default `run_id=mainbench_canonical_v2`; pass `run_id=genome_full_sonnet_ncbi_v2` for the full ~19k-gene sweep. |

### Deep dive (per-gene)

| Method | Path | Returns |
|---|---|---|
| `GET` | `/v1/internalization/:symbol` | Saved sequence-prior and literature internalization tracks; `null` when no analysis exists. Catalog rows carry `intern_summary` / `intern_summary_source` (literature-first rollup), `intern_lit_grade`, `intern_lit`, `intl`, and `intern` (sequence-only prior). |
| `GET` | `/v1/tag-sites/:symbol` | Engineered tag insertion sites from `tag_site_public`. |
| `GET` | `/v1/genes/:symbol` | `SurfaceomeRecord` JSON (latest schema_version): executive summary, evidence-grade rationale, per-method observations, deterministic features, accessibility risks. The citation ledger is **no longer inlined** here (moved to `/evidence`; record ~45% smaller). |
| `GET` | `/v1/genes/:symbol/evidence` | The citation ledger for one gene — verbatim quotes + provenance as `{ gene, evidence[], papers{} }`, split out of the core record and served via KV read-through. `papers` is NCBI citation metadata (title, byline, journal, year) joined in from `paper_metadata` and keyed by the same `source_id` the spans carry; the stored records hold only an accession, so this is where a readable reference line comes from. Empty `{}` when the join finds nothing — consumers must treat every field as optional. |
| `GET` | `/v1/orthologs/:symbol` | Mouse + cyno high-confidence 1:1 orthologs for any gene from latest Compara release (`ortholog_one2one` + `is_high_confidence = 1`, full-length identity; distinct from the deep ECD/topology orthologs inside the per-gene record) |
| `GET` | `/v1/genes` | List of annotated genes (summary fields) |
| `GET` | `/v1/health` | `{ ok, n_annotations }` — confirms DB binding |

All responses are JSON (or TSV where noted). CORS open (`*`). Cache-Control: `public, max-age=60` on list endpoints, `public, max-age=86400` on per-gene records and exports, each with `stale-while-revalidate` + `stale-if-error` so the edge serves a stale copy instantly on a miss/revalidate and keeps serving it if the Worker errors (this is what absorbs the catalog's historical CPU-budget 503s).

## Caching & abuse protection

The API is intentionally public + unauthenticated — the data is
publish-intended. The risk it guards against is **cost / availability**
(D1 bills per row read; the catalog handler is CPU-heavy), not access.
Four layers:

1. **Aggressive edge caching** carries the load (the TTLs above). Don't
   shorten them to chase freshness — see purge below.
2. **Cache rule** (apply once / after a TTL change with
   [`scripts/cloud/apply_cf_edge_rules.py`](../../../scripts/cloud/apply_cf_edge_rules.py)
   — dry-run by default, `--execute` to apply) that makes the cache key
   **ignore the query string**, so `?_=<random>` can't bust the cache and
   amplify D1 load. Cache Rules are available on every plan.
3. **Per-IP rate limiting in the Worker** via the native Workers Rate
   Limiting binding (`env.RATE_LIMITER` / `RATE_LIMITER_HEAVY`, configured
   in `wrangler.toml`). In-colo, free on every plan, **not KV** (no
   per-request storage cost). A generous ceiling on the route + a tighter
   one on `/v1/catalog` + the `*.tsv` exports; over-limit → `429`. We use
   the Worker binding because Cloudflare's zone-level **WAF Rate Limiting
   Rules** are a Pro/Business+ feature — `apply_cf_edge_rules.py --only
   ratelimit` applies those instead, for zones that have them.
   Cloudflare's always-on L7 DDoS protection (free) handles volumetric
   attacks underneath either one.
4. **Purge-on-publish.** `cloud/surface_annotation.publish_record` purges
   the per-gene + `/v1/catalog` + `/v1/genes` cache entries (targeted
   by-URL, never `purge_everything` — this Worker shares the
   `deliverome.org` zone) right after the D1 write. That's what lets the
   TTLs stay long *and* a republished record go live immediately, instead
   of being stale for up to a day. Needs `CLOUDFLARE_ZONE_ID` + a Cache
   Purge scope on the token; missing either soft-skips with a warning.

## Deploy

Pre-reqs (one-time):

1. The `surfaceome_public` D1 exists on the account. Its UUID lives in
   your `.env` as `CLOUDFLARE_D1_SURFACEOME_PUBLIC_ID` — **not** in the
   repo. The committed `wrangler.toml.example` is a template with a
   placeholder.
2. Schema applied: `cloudflare/d1_public_schema.sql` has been executed
   against it.
3. Wrangler CLI installed locally: `npm i -g wrangler`, or use `npx
   wrangler ...`.

Bootstrap the local `wrangler.toml` from the template (gitignored):

```bash
cd cloudflare/workers/surfaceome_api

# pull the UUID out of the repo-root .env
set -a; source ../../../.env; set +a
sed "s/REPLACE_WITH_PUBLIC_D1_UUID/${CLOUDFLARE_D1_SURFACEOME_PUBLIC_ID}/" \
  wrangler.toml.example > wrangler.toml
```

Deploy:

```bash
npx wrangler deploy
```

Custom domain (one-time, on Cloudflare dashboard):
- Workers & Pages → `surfaceome-api` → Settings → Triggers → Custom Domains → add `api.deliverome.org/surfaceome/*` (or `surfaceome-api.deliverome.org`).

Local dev:

```bash
npx wrangler dev
# → http://localhost:8787/v1/health
```

## How records reach this Worker

This Worker reads what the **sync script** writes. It only ever reads `surfaceome_public`. To refresh data:

```bash
uv run python scripts/cloud/sync_public_d1.py
```

That script reads `surfaceome_agents` (private, contains costs/tokens/prompt text) and writes the column-whitelisted subset to `surfaceome_public`.

## What does NOT live here

- The full prompt text (`prompt_version.text`). Sync script keeps only the SHA + filename.
- Token counts, dollar costs, cache_creation / cache_read tokens — operational, not useful to consumers.
- Cached source bodies (`data/sources/*.json`). Those go to Cloudflare R2 / CDN in a separate sync if/when we want them public.

## Integration with the deliverome Pages project

If you'd rather attach this Worker to the existing `deliverome` Pages project (single deploy umbrella) instead of running it standalone, copy the `[[d1_databases]]` binding from `wrangler.toml` here into the Pages project's `wrangler.toml`, then point the routes block at `api.deliverome.org/surfaceome/*`. The Worker code in `src/index.js` is portable.

## Feedback flow (per-gene reader submissions)

Three endpoints added 2026-05-25, driven by docs/superpowers/specs/2026-05-25-feedback-button-design.md.

### `POST /v1/feedback/submit`

Submitter sends from the gene-page modal. Server-side: validates input,
verifies the Turnstile token via siteverify, applies a 5-per-IP-per-hour
rate limit (Workers KV), inserts the row into `surfaceome_agents.feedback`
(private DB), and sends a Resend notification email to the maintainer
containing the submission details + magic-link approval buttons.

Body (JSON):
```json
{
  "gene":             "SRC",
  "uniprot_acc":      "P12931",
  "name":             "...",
  "email":            "...",
  "subject":          "Surfaceome SRC (P12931) entry update request",
  "comment":          "...",
  "public_requested": false,
  "referrer":         "https://surfaceome.deliverome.org/SRC",
  "user_agent":       "Mozilla/5.0 ...",
  "site_version":     "8faeb338",
  "turnstile_token":  "..."
}
```

Responses: 200 `{ ok: true, id }`, 400 `{ error: "invalid_*" | "invalid_json" | "turnstile_failed" }`, 429 `{ error: "rate_limited" }`.

### `GET /v1/feedback/moderate?id=<id>&action=<public|discard>&t=<hmac>`

The magic-link approval endpoint. Verifies the HMAC-signed token, updates
the row's status, and (on `action=public`) copies a sanitized subset to
`surfaceome_public.feedback_public`. Returns a small HTML confirmation
page. Idempotent — re-clicking a link after moderation returns "Already
handled".

### `GET /v1/feedback/public?gene=<SYMBOL>`

Returns the approved-only community notes for a gene, used by the
`<CommunityNotesCard>` at the bottom of each gene page.

Response shape: `{ "gene": "SYMBOL", "notes": [{ id, submitter_name, comment, approved_at }, ...] }`.

Required bindings (`wrangler.toml`):
- `DB` — public D1 (`surfaceome_public`) — already present.
- `FEEDBACK_DB` — `surfaceome_agents` for submissions + audit.
- `FEEDBACK_RATELIMIT` — KV namespace for per-IP rate-limit counters.

Required secrets (`wrangler secret put`):
- `RESEND_API_KEY` — Resend API key for outbound notifications.
- `TURNSTILE_SECRET_KEY` — Cloudflare Turnstile secret for token verification.
- `MAGIC_LINK_SECRET` — 32-byte secret used as HMAC key for magic links.
- `MAINTAINER_EMAIL` — destination + From address for notification e-mails.

### L1 review page writes

`POST /v1/l1-review` stores a reviewer verdict or alternative-tag suggestion in the
private `surfaceome_agents` D1 (`l1_review`, `l1_alt_tag`; migrations
`cloudflare/migrations/l1_review_v1.sql` then `l1_review_v2.sql`). A write needs a
non-empty `reviewer` (at most 80 characters, stored as typed) and is rate-limited to
30 per IP per hour in `FEEDBACK_RATELIMIT` (or header `X-L1-Review-Token` matching
the optional `L1_REVIEW_TOKEN` secret to skip the rate limit). Each row records
`auth_method` (`rate_limited` or `token`).
Errors: `invalid_reviewer` (400), `rate_limited` (429),
`review_disabled` (503: no KV binding and no matching token). Reads
(`GET /v1/l1-review`, `/v1/l1-review/export.tsv`) still need the token.

### Versioned contact evidence

`/v1/contact-sites/releases/current` returns the active release manifest. Pin its
`release_id` when requesting `/v1/contact-sites/releases/{release}/proteins/{uniprot}`.
This summary contains named ligand identities, reference-sequence hash/length,
category/source metadata, evidence counts and representative residue footprints.
Default scope is `extracellular`; `?scope=all` includes other compartments.

Fetch `/v1/contact-sites/releases/{release}/proteins/{uniprot}/ligands/{ligandId}/evidence`
for original observations. Pages contain at most 100 observations and a
`next_cursor`; repeat the same scope/release with `?cursor=...` until null.
Omit `ligands/{ligandId}/` to retrieve all observations, including unresolved names.
Audit statuses are `mapped`, `no_mapped_evidence`, or `not_audited`. Unknown stable
identifiers/releases return 404; storage failures return 503, never empty evidence.

These initial routes use `Cache-Control: no-store` to avoid the existing zone rule
that ignores query strings. Summaries include a scope-specific ETag. The active
release pointer is uncached, so activation/rollback needs no edge/KV purge. Rate
limiting remains in place. Add immutable response caching only with a verified
query-aware edge rule; do not wrap these routes in the current default cache.

Publish (from repository root):

```sh
node scripts/audit/export_contact_release.mjs /private/tmp/contact-release.json
uv run python scripts/publish_contact_sites.py /private/tmp/contact-release.json
uv run python scripts/publish_contact_sites.py /private/tmp/contact-release.json --execute --activate
# Roll back only to a previously validated release:
uv run python scripts/publish_contact_sites.py --execute --rollback RELEASE_ID
```

The exporter validates residue bounds against the audit's cached canonical
sequences, records sequence hashes, reuses the viewer's identity/representative
rules, and writes `api-release.json` for the matching static fallback. Run it after
rebuilding contact assets. Raw source labels/construct strings remain in evidence;
a named ligand ID denotes the audited browsing identity, not a claim that every
construct is an identical molecule. Existing source sampling limitations remain.

The publisher uses resumable INSERT OR IGNORE batches, reads back every payload
in all four data tables, and activates with a single pointer write only after
validation. It never deletes the current release. `contact_release` and
`contact_active_release` provide version metadata and activation. The public D1
backup workflow exports these tables with the rest of the database.

Development API: `https://surfaceome-contact-api-dev.beccajcarlson.workers.dev`.
The isolated `contact-preview.js` Worker exposes only read-only contact routes
and is rate limited. Build the local viewer with
`NEXT_PUBLIC_CONTACT_API_BASE=https://surfaceome-contact-api-dev.beccajcarlson.workers.dev`.
The normal viewer default remains `https://api.deliverome.org/surfaceome`; deploy
the main Worker route before rolling out that viewer build. Do not deploy the
preview entry point over the main Worker.

### Internalization citations

`GET /v1/internalization/{symbol}` includes a `papers` metadata map keyed by
the source IDs in `literature.sources`, matching the deep-dive evidence
endpoint. The map carries title, authors, journal/repository, and year;
missing metadata leaves the original source link available. DOI-only
preprints retain their cited version and are labeled as preprints.

Refresh missing citation metadata with
`uv run python scripts/build/build_paper_metadata_table.py --internalization-only --execute`
(omit `--execute` to preview). Existing analysis grades and evidence are unchanged.
