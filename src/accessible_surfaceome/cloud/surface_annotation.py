"""Publish a v2 deep-dive ``SurfaceomeRecord`` to the surfaces that serve it.

The viewer reads per-gene records from two surfaces:

* ``viewer/public/data/surfaceome/{SYMBOL}.json`` — committed snapshot, used
  as the offline / Worker-down fallback.
* Public Cloudflare D1 ``surface_annotation.annotation_json`` — what the
  ``api.deliverome.org/surfaceome/v1/genes/:symbol`` Worker serves on each
  per-gene page load.

After a v2 annotate run completes, both surfaces need to receive the new
record. If only the local file is written, the viewer keeps serving the
stale (often field-incomplete) D1 row and the page either crashes or
silently renders missing sections.

:func:`publish_record` writes both surfaces atomically (snapshot first,
then D1). The D1 push is skipped with a clear log when Cloudflare env
vars aren't set (CI without secrets, offline dev), so callers can wire
it into their default path without breaking those environments.

This module is the canonical "publish a record" path — both the v2
annotate driver and the maintenance script
(``scripts/upload_viewer_snapshots_to_d1.py``) call into it so the two
surfaces never drift.
"""

from __future__ import annotations

import json
import logging
import os
import time
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Any

import httpx

from accessible_surfaceome.cloud._surface_annotation_cache import (
    _CATALOG_CACHE_BASE as _CATALOG_CACHE_BASE,
    _CATALOG_CACHE_URL as _CATALOG_CACHE_URL,
    _COHORT_SURFACES_BY_TABLE as _COHORT_SURFACES_BY_TABLE,
    _EDGE_CACHE_BASE as _EDGE_CACHE_BASE,
    _EDGE_CACHE_HOST as _EDGE_CACHE_HOST,
    _KV_CACHE_BASE as _KV_CACHE_BASE,
    _ROUTE_PREFIX as _ROUTE_PREFIX,
    API_ROOT as API_ROOT,
    PUBLIC_API_BASE as PUBLIC_API_BASE,
    _cohort_cache_key as _cohort_cache_key,
    _delete_kv_key as _delete_kv_key,
    _kv_keys_for as _kv_keys_for,
    _maybe_purge as _maybe_purge,
    _maybe_purge_kv as _maybe_purge_kv,
    _purge_cf_cache as _purge_cf_cache,
    _purge_urls_for as _purge_urls_for,
    cohort_purge_paths as cohort_purge_paths,
    purge_cohort_surfaces as purge_cohort_surfaces,
    purge_paths as purge_paths,
)
from accessible_surfaceome.cloud._surface_annotation_guards import (
    _COLS as _COLS,
    _TRIAGE_COHERENCE_PRIORITY as _TRIAGE_COHERENCE_PRIORITY,
    _check_publish_guards as _check_publish_guards,
    _existing_versions_for as _existing_versions_for,
    _family_populated as _family_populated,
    _fetch_existing_record as _fetch_existing_record,
    _heal_family_in_place as _heal_family_in_place,
    _is_stale as _is_stale,
    _is_triage_signal_drift as _is_triage_signal_drift,
    _record_generated_at as _record_generated_at,
    _record_regressions as _record_regressions,
    _row_from_dict as _row_from_dict,
    _surface_bind_has_data as _surface_bind_has_data,
)
from accessible_surfaceome.cloud.d1_client import D1Config
from accessible_surfaceome.paths import REPO_ROOT
from accessible_surfaceome.tools._shared.models import SurfaceomeRecord

if TYPE_CHECKING:
    from accessible_surfaceome.cloud.record_history.store import CloudRevisionStore

logger = logging.getLogger(__name__)

DEFAULT_SNAPSHOT_DIR = REPO_ROOT / "viewer" / "public" / "data" / "surfaceome"


@dataclass
class PublishResult:
    """Outcome of one :func:`publish_record` call."""

    gene_symbol: str
    snapshot_path: Path | None
    d1_written: bool
    d1_database_id: str | None
    stale_versions_dropped: list[str]
    skipped_reason: str | None = None
    # Edge-cache purge outcome after the D1 write:
    #   None  — not attempted (no D1 write, or CLOUDFLARE_ZONE_ID unset)
    #   True  — purge_cache POST succeeded; new record is live immediately
    #   False — purge attempted but failed; record goes live on TTL instead
    cache_purged: bool | None = None
    # Record-history archive after the D1 write:
    #   None       — not attempted (no D1 write, or ARCHIVE_BYPASS_TOKEN unset)
    #   "created" / "unchanged" / "not_annotated" — archive_gene's status
    #   "failed"   — archiving raised; the next sweep captures the revision
    archive_status: str | None = None


def _public_config_from_env(symbol: str | None = None) -> D1Config | None:
    """Build a public-DB :class:`D1Config` from env, or return ``None`` on miss.

    Delegates to
    :func:`accessible_surfaceome.cloud.d1_env.public_d1_config_or_warn`,
    which routes the three credential states (all-set, all-missing,
    partial) to the right log level + enforcement. Missing creds is a soft
    skip by default; partial creds emit a *loud* warning that named the
    missing var (the June-2026 bug where an empty token shipped 6 records
    with ``triage_signal=unknown``), and any miss-or-partial state under
    ``ACCESSIBLE_SURFACEOME_REQUIRE_D1=1`` raises ``D1AuthError`` so prod
    sweeps fail fast.
    """
    from accessible_surfaceome.cloud.d1_env import public_d1_config_or_warn

    return public_d1_config_or_warn(operation="publish_record", symbol=symbol)


_POST_MAX_ATTEMPTS = 4
_POST_BACKOFF_BASE_S = 1.0
_RETRYABLE_STATUS_CODES = frozenset({429, 500, 502, 503, 504})


def _post(
    cfg: D1Config, sql: str, params: list[Any], *, client: httpx.Client
) -> dict[str, Any]:
    url = f"{API_ROOT}/accounts/{cfg.account_id}/d1/database/{cfg.database_id}/query"
    headers = {
        "Authorization": f"Bearer {cfg.api_token}",
        "Content-Type": "application/json",
    }
    payload = {"sql": sql, "params": params}
    for attempt in range(1, _POST_MAX_ATTEMPTS + 1):
        try:
            resp = client.post(url, headers=headers, json=payload)
            if (
                resp.status_code in _RETRYABLE_STATUS_CODES
                and attempt < _POST_MAX_ATTEMPTS
            ):
                delay = _POST_BACKOFF_BASE_S * (2 ** (attempt - 1))
                logger.warning(
                    "D1 _post HTTP %d (attempt %d/%d); retrying in %.1fs",
                    resp.status_code,
                    attempt,
                    _POST_MAX_ATTEMPTS,
                    delay,
                )
                time.sleep(delay)
                continue
            resp.raise_for_status()
            body = resp.json()
            if not body.get("success"):
                raise RuntimeError(f"D1 query failed: {body}")
            return body
        except httpx.TransportError as exc:
            if attempt >= _POST_MAX_ATTEMPTS:
                raise
            delay = _POST_BACKOFF_BASE_S * (2 ** (attempt - 1))
            logger.warning(
                "D1 _post transport error %s (attempt %d/%d); retrying in %.1fs",
                exc,
                attempt,
                _POST_MAX_ATTEMPTS,
                delay,
            )
            time.sleep(delay)
    raise RuntimeError("D1 _post exhausted retries")  # unreachable


_EPOCH_CACHE: str | None = None


def _cache_epoch(client: httpx.Client | None = None) -> str:
    """The deploy token the Worker namespaces every cache key by.

    Both cache keys are prefixed with the Worker's version id (see
    ``cacheEpoch`` in index.js) so a deploy that changes the response shape
    starts a clean cache namespace. That means this side can no longer
    derive a key from the URL alone — it has to ask the Worker which epoch
    is live, which ``/v1/health`` reports.

    Cached for the process: a publish run purges many genes and the epoch
    cannot change mid-run without a deploy. Falls back to ``"v0"`` — the
    Worker's own fallback when the ``version_metadata`` binding is absent —
    so an unreachable Worker or an older deploy degrades to the previous
    behaviour instead of raising inside a best-effort purge.
    """
    global _EPOCH_CACHE
    if _EPOCH_CACHE is not None:
        return _EPOCH_CACHE
    own = client is None
    c = client or httpx.Client(timeout=10)
    try:
        resp = c.get(f"{PUBLIC_API_BASE}/v1/health")
        resp.raise_for_status()
        _EPOCH_CACHE = str(resp.json().get("cache_epoch") or "v0")
    except Exception:  # noqa: BLE001 — purge is best-effort, never fatal
        _EPOCH_CACHE = "v0"
    finally:
        if own:
            c.close()
    return _EPOCH_CACHE


def _open_revision_store() -> CloudRevisionStore:  # indirection so tests can stub it
    from accessible_surfaceome.cloud.record_history.store import CloudRevisionStore

    return CloudRevisionStore.from_env()


def _maybe_archive(sym: str, *, client: httpx.Client) -> str | None:
    """Best-effort record-history archive after a publish.

    Never fails the publish: a miss is backstopped by
    ``scripts/cloud/sweep_record_history.py``.
    """
    token = os.environ.get("ARCHIVE_BYPASS_TOKEN", "").strip()
    if not token:
        logger.warning(
            "ARCHIVE_BYPASS_TOKEN not set — %s not archived to record history; "
            "run scripts/cloud/sweep_record_history.py to catch up.",
            sym,
        )
        return None
    try:
        from accessible_surfaceome.cloud.record_history import archive as arch

        with _open_revision_store() as store:
            result = arch.archive_gene(
                sym,
                source="publish",
                http=client,
                store=store,
                token=token,
                purge=purge_paths,
            )
        return result.status
    except Exception as exc:  # noqa: BLE001 — archiving is best-effort here
        logger.warning(
            "record-history archive failed for %s (%s) — the next sweep captures it",
            sym,
            exc,
        )
        return "failed"


def _upsert_d1_record(
    cfg: D1Config, sym: str, row: list[Any], *, client: httpx.Client
) -> list[str]:
    """Upsert the new D1 row FIRST, then drop any stale ``schema_version`` rows.

    Order is load-bearing: the primary key is ``(gene_symbol, schema_version)``,
    so inserting the new version before deleting older ones guarantees a
    transient HTTP 429 / TLS failure on the insert can NEVER leave a published
    gene absent from ``surface_annotation`` (as happened on 2026-12-20 when
    DELETE preceded INSERT). If the post-insert DELETE fails, ``MAX(schema_version)``
    still serves the new row cleanly.
    """
    new_version = row[2]
    existing = _existing_versions_for(cfg, sym, client=client)
    stale = [v for v in existing if v != new_version]

    cols_sql = ", ".join(_COLS)
    placeholders = "(" + ", ".join(["?"] * len(_COLS)) + ")"
    sql = (
        f"INSERT OR REPLACE INTO surface_annotation ({cols_sql}) VALUES {placeholders}"
    )
    _post(cfg, sql, row, client=client)
    logger.info("D1 upserted: %s@%s -> %s", sym, new_version, cfg.database_id)

    for ver in stale:
        _post(
            cfg,
            "DELETE FROM surface_annotation WHERE gene_symbol = ? AND schema_version = ?",
            [sym, ver],
            client=client,
        )
        logger.info("dropped stale %s@%s from D1", sym, ver)

    return stale


def _publish_dict(
    rec_dict: dict[str, Any],
    *,
    snapshot_dir: Path | None,
    write_snapshot: bool,
    push_to_d1: bool,
    pretty_snapshot: bool,
    force: bool = False,
    cohort_run_id: str | None = None,
) -> PublishResult:
    """Shared core: write the snapshot + push to D1 from a raw record dict.

    ``cohort_run_id`` (optional) is stamped on the published D1 row and
    is propagated through to ``_row_from_dict``. ``None`` for ad-hoc
    single-gene publishes; set by the cohort sweep driver.
    """
    gene = rec_dict.get("gene") or {}
    sym = gene.get("hgnc_symbol")
    if not sym:
        raise ValueError("record dict missing required gene.hgnc_symbol")

    # Self-heal deterministic, stable-ID-keyed tags before BOTH surfaces get
    # written, so the snapshot and D1 can never carry divergent family fields.
    _heal_family_in_place(rec_dict)

    snap_dir = snapshot_dir or DEFAULT_SNAPSHOT_DIR
    snap_path: Path | None = None
    if write_snapshot:
        snap_dir.mkdir(parents=True, exist_ok=True)
        snap_path = snap_dir / f"{sym}.json"
        snap_path.write_text(
            json.dumps(rec_dict, indent=2 if pretty_snapshot else None)
        )
        logger.info("snapshot written: %s", snap_path)

    if not push_to_d1:
        return PublishResult(
            gene_symbol=sym,
            snapshot_path=snap_path,
            d1_written=False,
            d1_database_id=None,
            stale_versions_dropped=[],
            skipped_reason="push_to_d1=False",
        )

    cfg = _public_config_from_env(symbol=sym)
    if cfg is None:
        return PublishResult(
            gene_symbol=sym,
            snapshot_path=snap_path,
            d1_written=False,
            d1_database_id=None,
            stale_versions_dropped=[],
            skipped_reason="missing CLOUDFLARE_* env vars",
        )

    row = _row_from_dict(rec_dict, cohort_run_id=cohort_run_id)
    archive_status: str | None = None
    with httpx.Client(timeout=60) as client:
        if not force:
            refusal = _check_publish_guards(rec_dict, sym=sym, cfg=cfg, client=client)
            if refusal is not None:
                return PublishResult(
                    gene_symbol=sym,
                    snapshot_path=snap_path,
                    d1_written=False,
                    d1_database_id=cfg.database_id,
                    stale_versions_dropped=[],
                    skipped_reason=refusal,
                )

        stale = _upsert_d1_record(cfg, sym, row, client=client)
        cache_purged = _maybe_purge(sym, token=cfg.api_token, client=client)
        _maybe_purge_kv(sym, cfg=cfg, client=client)
        archive_status = _maybe_archive(sym, client=client)

    return PublishResult(
        gene_symbol=sym,
        snapshot_path=snap_path,
        d1_written=True,
        d1_database_id=cfg.database_id,
        stale_versions_dropped=stale,
        skipped_reason=None,
        cache_purged=cache_purged,
        archive_status=archive_status,
    )


def publish_record(
    record: SurfaceomeRecord,
    *,
    snapshot_dir: Path | None = None,
    write_snapshot: bool = False,
    push_to_d1: bool = True,
    force: bool = False,
    cohort_run_id: str | None = None,
) -> PublishResult:
    """Write a freshly-validated ``SurfaceomeRecord`` to public D1.

    The standard agent-side entry point: takes a validated Pydantic model
    (so the record is known good) and pushes to public D1. Returns a
    :class:`PublishResult` describing what landed.

    **D1 is now the only authoritative source the viewer reads.** The
    viewer-snapshot write (``viewer/public/data/surfaceome/{SYMBOL}.json``)
    used to be a Worker-down fallback — a stale local copy could mask the
    authoritative D1 row, so the fallback was removed and ``write_snapshot``
    now defaults to ``False``. Pass ``write_snapshot=True`` to opt in to an
    ad-hoc operator dump (used by ``scripts/upload_viewer_snapshots_to_d1.py``
    for the reverse-sync maintenance path); nothing else should set it.

    Agent-side disk artifacts live at ``data/annotations/{symbol}.json``;
    that's written by the annotate driver itself, not here.

    For pushing arbitrary on-disk JSON (the bulk-sync maintenance path)
    use :func:`publish_record_dict` — it skips validation so older
    snapshots whose schema has drifted can still be published.
    """
    rec_dict = json.loads(record.model_dump_json())
    return _publish_dict(
        rec_dict,
        snapshot_dir=snapshot_dir,
        write_snapshot=write_snapshot,
        push_to_d1=push_to_d1,
        pretty_snapshot=True,
        force=force,
        cohort_run_id=cohort_run_id,
    )


def publish_record_dict(
    rec_dict: dict[str, Any],
    *,
    snapshot_dir: Path | None = None,
    write_snapshot: bool = False,
    push_to_d1: bool = True,
    pretty_snapshot: bool = True,
    force: bool = False,
    cohort_run_id: str | None = None,
) -> PublishResult:
    """Push a raw record dict — no Pydantic validation.

    Companion to :func:`publish_record` for the bulk-sync path
    (``scripts/upload_viewer_snapshots_to_d1.py``) where on-disk
    snapshots may predate field additions in the current Pydantic model.

    Defaults to ``write_snapshot=False`` because the typical caller for
    this entry point is reading FROM the snapshot dir and just wants to
    push that content to D1.

    ``cohort_run_id`` is the optional sweep tag — see :func:`publish_record`.
    """
    return _publish_dict(
        rec_dict,
        snapshot_dir=snapshot_dir,
        write_snapshot=write_snapshot,
        push_to_d1=push_to_d1,
        pretty_snapshot=pretty_snapshot,
        force=force,
        cohort_run_id=cohort_run_id,
    )
