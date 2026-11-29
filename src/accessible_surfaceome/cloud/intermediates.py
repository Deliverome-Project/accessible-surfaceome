"""Push per-run intermediate artifacts to the private ``surfaceome_agents`` D1.

Companion to :mod:`cloud.surface_annotation` (which publishes the final
``SurfaceomeRecord`` to public D1). This module persists the heavier
behind-the-scenes artifacts an annotate run produces:

* the A1/A2 evidence ledgers + search logs from ``plan_trim_select``
* per-builder raw outputs (methods, evidence_grade, expression, etc.)
* pre- and post-postpass risks
* the synthesizer's raw JSON (pre-Pydantic-validation) + validation
  errors + repair-attempt counts

Why D1 and not local disk: the annotate driver runs on Modal in the
production sweep. Local files in ``.runs/`` don't survive container
shutdown, so we'd lose every post-mortem artifact for the
~$2-3/gene runs we just paid for. Writing intermediates to D1 keeps
them queryable forever from any worktree (or the viewer / a notebook)
without depending on a particular Modal worker's disk.

The bytes go into one row of ``agent_run_intermediates`` keyed by
``(gene_symbol, schema_version, prompt_corpus_version, created_at)`` —
preserves every re-run rather than overwriting. Apply the schema once
per fresh D1 via either ``wrangler d1 execute … --file=cloudflare/
d1_schema.sql`` or by calling ``ensure_schema()`` below from a one-off
script. The DDL is idempotent (``CREATE TABLE IF NOT EXISTS``).

Size guard: D1 caps a row at ~1 MB. A heavy gene's intermediates can
breach that on big ledgers + verbose synthesizer raw JSON. We emit a
warning and SKIP the push (rather than failing the whole annotate run)
when the serialized blob exceeds ``_MAX_INTERMEDIATES_BYTES`` — a
follow-up R2 spillover can land later when this surfaces in practice.
"""

from __future__ import annotations

import json
import logging
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

from accessible_surfaceome._version_guard import PROMPT_CORPUS_VERSION
from accessible_surfaceome.cloud._intermediates_read import (
    fetch_latest_intermediates_row as fetch_latest_intermediates_row,
    fetch_quarantined_genes as fetch_quarantined_genes,
    hydrate_search_logs as hydrate_search_logs,
    resumable_pts_blob as resumable_pts_blob,
)
from accessible_surfaceome.cloud._intermediates_schema import (
    _MAX_INTERMEDIATES_BYTES as _MAX_INTERMEDIATES_BYTES,
    _SCHEMA_SQL as _SCHEMA_SQL,
    _SPILL_TO_R2_BYTES as _SPILL_TO_R2_BYTES,
    _slim_intermediates_for_d1 as _slim_intermediates_for_d1,
    _spill_to_r2_and_slim,
)
from accessible_surfaceome.cloud.d1_client import D1Client, D1Config
from accessible_surfaceome.tools._shared.failure_modes import (
    QUARANTINE_FAILURE_MODES,
    RESUMABLE_FAILURE_MODES,
)

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class IntermediatesPushResult:
    """Outcome of one :func:`publish_intermediates` call."""

    gene_symbol: str
    pushed: bool
    skipped_reason: str | None
    intermediates_bytes: int
    created_at: str
    schema_version: str
    prompt_corpus_version: str
    # Cohort sweep tag stamped on the published row. ``None`` for the
    # single-gene CLI driver path (no cohort context); set by the
    # sweep driver to the per-sweep UUID — same value the matching
    # ``deep_dive_run.run_id`` carries, so the two tables join cleanly.
    cohort_run_id: str | None = None


def ensure_schema(d1: D1Client | None = None) -> None:
    """Apply the intermediates DDL to the private D1.

    Idempotent for the ``CREATE TABLE IF NOT EXISTS`` / ``CREATE INDEX IF
    NOT EXISTS`` statements. The ``ALTER TABLE ADD COLUMN cohort_run_id``
    needed for backfilling pre-cohort DBs has no ``IF NOT EXISTS``
    syntax in SQLite, so we swallow its "duplicate column" failure on
    DBs that already carry the column. Useful for one-off bring-up in a
    fresh worktree without needing wrangler.
    """
    owns_client = d1 is None
    client = d1 or D1Client()
    try:
        for stmt in _SCHEMA_SQL:
            try:
                client.query(stmt.strip(), [])
            except Exception as exc:  # noqa: BLE001 — ALTER may already be applied
                msg = str(exc).lower()
                if "duplicate column" in msg or "already exists" in msg:
                    logger.debug(
                        "intermediates schema stmt no-op (already applied): %s",
                        stmt.strip()[:60],
                    )
                    continue
                raise
        logger.info("agent_run_intermediates schema applied")
    finally:
        if owns_client:
            client.close()


def _stamp_reproducibility_metadata(intermediates: dict[str, Any]) -> dict[str, Any]:
    """Return a shallow copy of ``intermediates`` stamped with ``code_sha`` and ``model_id``.

    Lazy imports avoid racing the orchestrator's own import chain (since
    ``agents.surfaceome_v2.orchestrator`` imports ``cloud.*`` transitively).
    """
    from accessible_surfaceome.agents._support.run_metadata import code_sha
    from accessible_surfaceome.agents.surfaceome_v2.orchestrator import AGENT_MODEL

    return {
        **intermediates,
        "code_sha": code_sha(),
        "model_id": AGENT_MODEL,
    }


def _skipped_result(
    *,
    gene_symbol: str,
    skipped_reason: str,
    intermediates_bytes: int,
    created_at: str,
    schema_version: str,
    cohort_run_id: str | None,
) -> IntermediatesPushResult:
    return IntermediatesPushResult(
        gene_symbol=gene_symbol,
        pushed=False,
        skipped_reason=skipped_reason,
        intermediates_bytes=intermediates_bytes,
        created_at=created_at,
        schema_version=schema_version,
        prompt_corpus_version=PROMPT_CORPUS_VERSION,
        cohort_run_id=cohort_run_id,
    )


def _insert_intermediates_row(
    cfg: D1Config,
    *,
    gene_symbol: str,
    schema_version: str,
    stamp: str,
    record_valid: bool,
    n_bytes: int,
    blob: str,
    cohort_run_id: str | None,
    code_sha_col: Any,
    failure_mode: str | None,
) -> None:
    """Write one row into ``agent_run_intermediates`` via module-level ``D1Client``."""
    with D1Client(cfg, timeout_s=60.0) as client:
        client.query(
            "INSERT INTO agent_run_intermediates ("
            "gene_symbol, schema_version, prompt_corpus_version, "
            "created_at, record_valid, intermediates_bytes, "
            "intermediates_json, cohort_run_id, code_sha, failure_mode"
            ") VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            [
                gene_symbol,
                schema_version,
                PROMPT_CORPUS_VERSION,
                stamp,
                1 if record_valid else 0,
                n_bytes,
                blob,
                cohort_run_id,
                code_sha_col,
                failure_mode,
            ],
        )


def _prepare_intermediates_payload(
    intermediates: dict[str, Any],
    *,
    gene_symbol: str,
    schema_version: str,
    stamp: str,
) -> tuple[str, int, Any, str | None]:
    """Stamp, serialize, and spill/slim ``intermediates`` if above the R2 trigger.

    Returns ``(blob, n_bytes, code_sha_col, skip_reason)`` where ``skip_reason``
    is non-None only if the blob still exceeds ``_MAX_INTERMEDIATES_BYTES``
    after slimming.
    """
    stamped = _stamp_reproducibility_metadata(intermediates)
    blob = json.dumps(stamped, separators=(",", ":"))
    n_bytes = len(blob.encode("utf-8"))
    if n_bytes > _SPILL_TO_R2_BYTES:
        blob, n_bytes = _spill_to_r2_and_slim(
            stamped,
            blob,
            n_bytes,
            gene_symbol=gene_symbol,
            schema_version=schema_version,
            stamp=stamp,
        )
        if n_bytes > _MAX_INTERMEDIATES_BYTES:
            logger.warning(
                "intermediates for %s still exceed limit after slimming "
                "(%d bytes). Skipping push — review whether deterministic_"
                "features or claims need further compression.",
                gene_symbol,
                n_bytes,
            )
            return (
                blob,
                n_bytes,
                stamped.get("code_sha"),
                f"size {n_bytes} > limit even after slim",
            )
    return blob, n_bytes, stamped.get("code_sha"), None


def publish_intermediates(
    *,
    gene_symbol: str,
    intermediates: dict[str, Any],
    schema_version: str,
    record_valid: bool,
    push_to_d1: bool = True,
    created_at: str | None = None,
    cohort_run_id: str | None = None,
    failure_mode: str | None = None,
) -> IntermediatesPushResult:
    """Push one run's intermediates to private D1.

    Caller is the annotate driver; one call per annotate run, AFTER the
    canonical record publish (so a publish failure on the record side
    doesn't lose the diagnostic blob — pushing intermediates is its own
    network round-trip).

    ``record_valid`` reflects whether the annotate run produced a
    schema-validating ``SurfaceomeRecord``. Failed runs are still
    preserved here — that's the whole point of the audit trail.

    ``cohort_run_id`` (optional) stamps the row with the sweep tag —
    same UUID the matching ``deep_dive_run.run_id`` carries so post-sweep
    analytics can SELECT all rows from a given cohort in one query
    rather than via a fragile timestamp window. ``None`` for the
    single-gene CLI path; the cohort sweep driver supplies one per
    invocation.

    ``failure_mode`` (optional) denormalizes the
    :class:`AnnotateResultV2.failure_mode` tag onto the row's own column
    so cohort analytics can query ``WHERE failure_mode = 'cost_ceiling_pts'``
    without per-row JSON parsing. ``None`` for the back-compat CLI path
    or any caller that hasn't been threaded yet — that just falls through
    to the column default (NULL). See ``tools/_shared/failure_modes.py``
    for the enum.

    Returns an :class:`IntermediatesPushResult` with the bytes pushed
    and any skip reason. The function NEVER raises on a D1 / credentials
    miss; misses log + return a skipped result so the annotate driver
    can continue.
    """
    stamp = created_at or datetime.now(UTC).isoformat()
    blob, n_bytes, code_sha_col, size_skip = _prepare_intermediates_payload(
        intermediates,
        gene_symbol=gene_symbol,
        schema_version=schema_version,
        stamp=stamp,
    )
    if size_skip is not None:
        return _skipped_result(
            gene_symbol=gene_symbol,
            skipped_reason=size_skip,
            intermediates_bytes=n_bytes,
            created_at=stamp,
            schema_version=schema_version,
            cohort_run_id=cohort_run_id,
        )

    if not push_to_d1:
        return _skipped_result(
            gene_symbol=gene_symbol,
            skipped_reason="push_to_d1=False",
            intermediates_bytes=n_bytes,
            created_at=stamp,
            schema_version=schema_version,
            cohort_run_id=cohort_run_id,
        )

    try:
        cfg = D1Config.from_env()
    except Exception as exc:  # noqa: BLE001
        logger.warning(
            "intermediates push for %s skipped: private D1 config "
            "unavailable (%s). Set CLOUDFLARE_ACCOUNT_ID + "
            "CLOUDFLARE_D1_SURFACEOME_AGENTS_ID + "
            "CLOUDFLARE_API_TOKEN to enable.",
            gene_symbol,
            exc,
        )
        return _skipped_result(
            gene_symbol=gene_symbol,
            skipped_reason=f"D1 config missing: {exc}",
            intermediates_bytes=n_bytes,
            created_at=stamp,
            schema_version=schema_version,
            cohort_run_id=cohort_run_id,
        )

    try:
        _insert_intermediates_row(
            cfg,
            gene_symbol=gene_symbol,
            schema_version=schema_version,
            stamp=stamp,
            record_valid=record_valid,
            n_bytes=n_bytes,
            blob=blob,
            cohort_run_id=cohort_run_id,
            code_sha_col=code_sha_col,
            failure_mode=failure_mode,
        )
    except Exception as exc:  # noqa: BLE001
        logger.warning(
            "intermediates push for %s failed: %s. The record itself "
            "is unaffected; only the diagnostic blob is lost for this "
            "run.",
            gene_symbol,
            exc,
        )
        return _skipped_result(
            gene_symbol=gene_symbol,
            skipped_reason=f"D1 write failed: {exc}",
            intermediates_bytes=n_bytes,
            created_at=stamp,
            schema_version=schema_version,
            cohort_run_id=cohort_run_id,
        )

    logger.info(
        "intermediates pushed to private D1: %s @ %s "
        "(prompt_corpus=%s, cohort=%s, %d bytes)",
        gene_symbol,
        schema_version,
        PROMPT_CORPUS_VERSION,
        cohort_run_id or "<none>",
        n_bytes,
    )
    return IntermediatesPushResult(
        gene_symbol=gene_symbol,
        pushed=True,
        skipped_reason=None,
        intermediates_bytes=n_bytes,
        created_at=stamp,
        schema_version=schema_version,
        prompt_corpus_version=PROMPT_CORPUS_VERSION,
        cohort_run_id=cohort_run_id,
    )


__all__ = [
    "QUARANTINE_FAILURE_MODES",
    "RESUMABLE_FAILURE_MODES",
    "IntermediatesPushResult",
    "ensure_schema",
    "fetch_latest_intermediates_row",
    "fetch_quarantined_genes",
    "hydrate_search_logs",
    "publish_intermediates",
    "resumable_pts_blob",
]
