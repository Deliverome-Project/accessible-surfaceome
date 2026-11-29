"""Schema DDL, slimming, and R2 spillover helpers for ``cloud.intermediates``."""

from __future__ import annotations

import json
import logging
from typing import Any

from accessible_surfaceome._version_guard import PROMPT_CORPUS_VERSION

logger = logging.getLogger(__name__)


# D1 row size HARD cap. Cloudflare documents a hard 1 MB row limit;
# 900 KB leaves headroom for the per-cell + per-column overhead the
# REST layer adds. A blob still above this *after* slimming is skipped
# with a warning rather than crashing the publish path.
_MAX_INTERMEDIATES_BYTES = 900 * 1024

# R2 spill TRIGGER. The full intermediates blob is the forensic audit
# trail (per-iteration search_log + per-paper triage_actions +
# pretrim_audits) — reproducibility data, never read on the dedup /
# viewer / resume hot paths. Those audit fields are ~80% of a typical
# blob (measured: full avg ~655 KB → slim avg ~158 KB), so leaving them
# in D1 piles up ~1.8 MB/gene and blows past the D1 size cap at cohort
# scale (~12.7 GB projected over 5k genes). Above this trigger we move
# the FULL blob to R2 and keep only the slim resume-critical blob in D1
# (claims, builder outputs, synthesizer raw_json, deterministic_features
# — what the synth-retry / pts_checkpoint resume path reads), with the
# R2 key stitched in as a pointer. Set well below the hard cap so the
# spill is the DEFAULT, not the rare >900 KB exception; genuinely small
# blobs (already near-slim) stay wholly in D1 to avoid a pointless R2
# round-trip. Projected D1 footprint over 5k genes drops to ~3.3 GB.
_SPILL_TO_R2_BYTES = 256 * 1024


# Idempotent DDL — mirrors the block at the tail of
# ``cloudflare/d1_schema.sql``. Kept here too so ``ensure_schema()`` can
# bring up a fresh private D1 from Python without needing wrangler.
#
# ``cohort_run_id`` is added as a nullable column (back-compat with rows
# written before the column existed) — sweep drivers stamp it on every
# row so "all rows from cohort sweep X" is a single SELECT rather than a
# fragile timestamp-window query (per the R2/reproducibility audit).
_SCHEMA_SQL = [
    # The intermediates row. PRIMARY KEY includes ``created_at`` so a
    # re-run on the same (gene, schema_version, prompt_corpus_version)
    # appends a new audit row rather than overwriting — preserving the
    # full re-annotation history for post-mortem.
    """
    CREATE TABLE IF NOT EXISTS agent_run_intermediates (
        gene_symbol           TEXT NOT NULL,
        schema_version        TEXT NOT NULL,
        prompt_corpus_version TEXT NOT NULL,
        created_at            TEXT NOT NULL,
        record_valid          INTEGER NOT NULL,
        intermediates_bytes   INTEGER NOT NULL,
        intermediates_json    TEXT NOT NULL,
        cohort_run_id         TEXT,
        code_sha              TEXT,
        failure_mode          TEXT,
        PRIMARY KEY (gene_symbol, schema_version, prompt_corpus_version, created_at)
    );
    """,
    # Idempotent ALTER for DBs created before ``cohort_run_id`` landed.
    # SQLite has no ``ADD COLUMN IF NOT EXISTS``, so ``ensure_schema``
    # swallows the duplicate-column failure when this is a no-op.
    """
    ALTER TABLE agent_run_intermediates ADD COLUMN cohort_run_id TEXT;
    """,
    # Tier-3 reproducibility columns (Wave 2 follow-up — see
    # ``docs/audit/reproducibility_followup_2026_06_09.md``). Both are
    # nullable so pre-Tier-3 rows back-compat cleanly; new rows always
    # populate them via ``publish_intermediates``.
    """
    ALTER TABLE agent_run_intermediates ADD COLUMN code_sha TEXT;
    """,
    """
    ALTER TABLE agent_run_intermediates ADD COLUMN failure_mode TEXT;
    """,
    # Most common lookup: latest intermediates for a gene.
    """
    CREATE INDEX IF NOT EXISTS idx_agent_run_intermediates_gene
        ON agent_run_intermediates (gene_symbol, created_at DESC);
    """,
    # Cross-cohort sweeps: "all runs in the last N days" /
    # "everything under prompt_corpus 2.7.0".
    """
    CREATE INDEX IF NOT EXISTS idx_agent_run_intermediates_created
        ON agent_run_intermediates (created_at DESC);
    """,
    """
    CREATE INDEX IF NOT EXISTS idx_agent_run_intermediates_prompt_corpus
        ON agent_run_intermediates (prompt_corpus_version, created_at DESC);
    """,
    # Cohort scope: "all rows from sweep X" — the analytic query the
    # audit identified as the single biggest reproducibility gap.
    """
    CREATE INDEX IF NOT EXISTS idx_agent_run_intermediates_cohort
        ON agent_run_intermediates (cohort_run_id, created_at DESC);
    """,
    # Failure-mode analytics: "how many runs hit cost_ceiling_pts in this
    # sweep" should be a single SELECT, not a per-row JSON parse.
    """
    CREATE INDEX IF NOT EXISTS idx_agent_run_intermediates_failure_mode
        ON agent_run_intermediates (failure_mode, created_at DESC);
    """,
]


def _slim_intermediates_for_d1(blob: dict[str, Any]) -> dict[str, Any]:
    """Return a copy of `blob` with the bulkiest audit-only fields removed.

    Preserves everything the synth-only / builders-only retry path needs:
      * `plan_trim_select.{a1,a2}.claims` (the trimmed evidence ledger)
      * `plan_trim_select.{a1,a2}.{n_claims, n_anchored, ...}` summary
      * `builders.*` (all builder outputs)
      * `risks_builder`, `canonical_risks`, `deterministic_features`
      * `synthesizer.{draft, raw_json, validation_error, n_repair_attempts}`
      * `bundle`, `triage_summary` (when present)
      * `cost_total_usd`, `cost_per_builder` (when present)

    Drops audit-only bulk:
      * `plan_trim_select.{a1,a2}.search_log` (per-iteration search results)
      * `plan_trim_select.{a1,a2}.triage_actions` (per-paper triage decisions)
      * `plan_trim_select.{a1,a2}.pretrim_audits` (pretrim filter decisions)
      * Paper metadata (`paper_abstract`) on any remaining audit list

    The forensic audit (which papers triaged + dropped) goes to R2 in
    a follow-up — D1 keeps the slim retry-path payload only.
    """
    out: dict[str, Any] = {}
    for k, v in blob.items():
        if k == "plan_trim_select" and isinstance(v, dict):
            pts: dict[str, Any] = {}
            for side, side_blob in v.items():
                if not isinstance(side_blob, dict):
                    pts[side] = side_blob
                    continue
                pts[side] = {
                    sk: sv
                    for sk, sv in side_blob.items()
                    if sk
                    not in (
                        "search_log",
                        "triage_actions",
                        "pretrim_audits",
                        "iteration_log",
                    )
                }
            out[k] = pts
        else:
            out[k] = v
    return out


def _spill_to_r2_and_slim(
    intermediates: dict[str, Any],
    blob: str,
    n_bytes: int,
    *,
    gene_symbol: str,
    schema_version: str,
    stamp: str,
) -> tuple[str, int]:
    """Upload full intermediates to R2 and return ``(slim_blob, n_bytes_slim)``.

    R2 upload is best-effort: outages log a warning and still return the slim
    payload so D1 publishing can proceed.
    """
    logger.info(
        "intermediates for %s exceed the R2-spill trigger "
        "(%d bytes > %d). Spilling the full audit blob "
        "(search_log + triage_actions + pretrim_audits) to R2 and "
        "keeping the slim resume blob in D1.",
        gene_symbol,
        n_bytes,
        _SPILL_TO_R2_BYTES,
    )
    from accessible_surfaceome.cloud import r2_client

    try:
        r2_key = r2_client.intermediates_object_key(
            gene_symbol=gene_symbol,
            schema_version=schema_version,
            prompt_corpus_version=PROMPT_CORPUS_VERSION,
            created_at=stamp,
        )
        r2_ok = r2_client.put_object(key=r2_key, body=blob)
    except Exception as exc:  # noqa: BLE001
        logger.warning(
            "R2 spillover for %s skipped (%s); slim D1 will publish "
            "without an audit-blob pointer",
            gene_symbol,
            exc,
        )
        r2_key = None
        r2_ok = False
    # Slim AFTER the R2 upload — preserves the original blob shape
    # for the audit copy.
    slim = _slim_intermediates_for_d1(intermediates)
    if r2_ok:
        slim["_r2_full_audit_key"] = r2_key
        slim["_r2_full_audit_bucket"] = r2_client.R2Config.from_env().bucket
    elif r2_key:
        slim["_r2_full_audit_attempted_key"] = r2_key
        slim["_r2_full_audit_status"] = "upload_failed"
    slim_blob = json.dumps(slim, separators=(",", ":"))
    n_bytes_slim = len(slim_blob.encode("utf-8"))
    logger.info(
        "intermediates slimmed for %s: %d → %d bytes (%.1f%% saved); R2 audit blob: %s",
        gene_symbol,
        n_bytes,
        n_bytes_slim,
        100.0 * (1 - n_bytes_slim / n_bytes),
        "uploaded" if r2_ok else "skipped",
    )
    return slim_blob, n_bytes_slim
