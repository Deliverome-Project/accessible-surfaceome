"""Edge-cache and Workers KV invalidation helpers for ``cloud.surface_annotation``."""

from __future__ import annotations

import logging
import os
from collections.abc import Iterable
from typing import Any
from urllib.parse import quote, urlparse

import httpx

from accessible_surfaceome.cloud.d1_client import D1Config

logger = logging.getLogger(__name__)

API_ROOT = "https://api.cloudflare.com/client/v4"

# Public base the Worker route serves under. Used only to build the exact
# URLs to purge from Cloudflare's edge cache after a D1 write — see
# ``_purge_urls_for``. Matches the ``[[routes]]`` pattern in
# ``cloudflare/workers/surfaceome_api/wrangler.toml``
# (``api.deliverome.org/surfaceome/*``).
PUBLIC_API_BASE = "https://api.deliverome.org/surfaceome"

# The public Worker stores every cacheable response in ``caches.default``
# under a SYNTHETIC cache-key host, NOT the request host — so a purge of
# the public ``api.deliverome.org`` URL never matches the cached object.
# (Cloudflare accepts the purge and returns ``success=true``, but evicts
# nothing; the record then serves stale until its Cache-Control TTL — up
# to 24h for per-gene records.) We must mirror the Worker's cache-key
# schemes byte-for-byte. MUST stay in sync with
# ``cloudflare/workers/surfaceome_api/src/index.js``:
#   * ``withEdgeCache`` (per-gene record + gene-list index): the key is
#     ``https://surfaceome-api.cache`` + the UNSTRIPPED ``url.pathname``,
#     which in production carries the ``PUBLIC_API_BASE`` path prefix
#     (``/surfaceome``). Derived from ``PUBLIC_API_BASE`` here so the two
#     stay pinned to the same route.
#   * ``handleCatalog`` (genome-wide ``/v1/catalog``): its own synthetic
#     host ``https://catalog.cache`` + a HARDCODED ``/v1/catalog`` path
#     (no route prefix).
_EDGE_CACHE_HOST = "https://surfaceome-api.cache"
_ROUTE_PREFIX = urlparse(PUBLIC_API_BASE).path.rstrip("/")
# Epoch goes between host and route prefix, matching the Worker's
# `new URL(`/${cacheEpoch(env)}${keyPath}`, ...)` — keyPath is the
# UNSTRIPPED pathname, so the prefix comes after the epoch, not before.
_EDGE_CACHE_BASE = f"{_EDGE_CACHE_HOST}{_ROUTE_PREFIX}"  # unepoched; reference only
_CATALOG_CACHE_BASE = "https://catalog.cache"
_CATALOG_CACHE_URL = (
    f"{_CATALOG_CACHE_BASE}/v1/catalog"  # unepoched; kept for reference
)

# Base for the Worker's KV (``RECORD_CACHE``) mirror keys. Both tiers key
# on the same synthetic host, so this is an alias rather than a second
# source of truth.
_KV_CACHE_BASE = _EDGE_CACHE_BASE


def _sa() -> Any:
    """Resolve the facade module dynamically so monkeypatches on it take effect."""
    import accessible_surfaceome.cloud.surface_annotation as sa

    return sa


def _kv_keys_for(sym: str) -> list[str]:
    """The Worker ``RECORD_CACHE`` (KV) keys a republish of ``sym`` invalidates.

    The evidence-ledger split means a per-gene publish now backs TWO cached
    surfaces in KV: the record itself (``/v1/genes/{SYMBOL}`` — evidence
    stripped) and the split-out evidence ledger
    (``/v1/genes/{SYMBOL}/evidence``). Both must be purged so a republish is
    live immediately rather than on the KV entry's expiration TTL (1 day).
    """
    epoch = _sa()._cache_epoch()
    return [
        f"{_EDGE_CACHE_HOST}/{epoch}{_ROUTE_PREFIX}/v1/genes/{sym}",
        f"{_EDGE_CACHE_HOST}/{epoch}{_ROUTE_PREFIX}/v1/genes/{sym}/evidence",
    ]


def _purge_urls_for(sym: str) -> list[str]:
    """The exact ``caches.default`` keys a republish of ``sym`` invalidates.

    A ``surface_annotation`` write changes four cached surfaces:

    * the per-gene record (``/v1/genes/{SYMBOL}``),
    * the split-out evidence ledger (``/v1/genes/{SYMBOL}/evidence`` —
      on the same synthetic host), which carries the verbatim quotes AND the
      serve-time ``papers`` citation-metadata join,
    * the genome-wide catalog (``/v1/catalog`` — carries a slimmed
      ``ddf`` projection of every deep-dived gene's filters —
      ``catalog.cache``), and
    * the gene-list index (``/v1/genes``).

    Every key is namespaced by the Worker's deploy epoch (see
    :func:`_cache_epoch`), so these are only valid against the
    currently-deployed Worker — which is the only one whose cache
    entries exist.

    Orthologs, triage, and benchmark endpoints are NOT touched by a
    record publish, so they're deliberately excluded — a tighter purge
    set means we never disturb the rest of the shared ``deliverome.org``
    zone cache.
    """
    epoch = _sa()._cache_epoch()
    return [
        f"{_EDGE_CACHE_HOST}/{epoch}{_ROUTE_PREFIX}/v1/genes/{sym}",
        f"{_EDGE_CACHE_HOST}/{epoch}{_ROUTE_PREFIX}/v1/genes/{sym}/evidence",
        f"{_CATALOG_CACHE_BASE}/{epoch}/v1/catalog",
        f"{_EDGE_CACHE_HOST}/{epoch}{_ROUTE_PREFIX}/v1/genes",
    ]


# ---------------------------------------------------------------------------
# Cohort-level cache surfaces (invalidated by a public-D1 SYNC, not a publish)
# ---------------------------------------------------------------------------
_COHORT_SURFACES_BY_TABLE: dict[str, tuple[str, ...]] = {
    # ``/v1/catalog`` joins triage_run_public, but at 60s TTL — omitted.
    # ``export.tsv`` is the 1-day surface.
    "triage_run": (
        "/v1/triage/export.tsv",
        # ``handleTriageExport`` is the ONE route wrapped with
        # ``includeQuery: true``, so each query string is its own cache
        # key and the bare path does not cover them. These are the
        # variants the Worker's own ``/v1/meta/sizes`` examples publish,
        # i.e. the ones readers actually have URLs for.
        "/v1/triage/export.tsv?run_id=genome_full_sonnet_ncbi_v1",
        "/v1/triage/export.tsv?run_id=genome_full_sonnet_ncbi_v1&with_reasoning=1",
    ),
    "benchmark": (
        "/v1/benchmark",
        "/v1/benchmark/matrix",
        "/v1/benchmark/export.tsv",
    ),
    # ``compara`` backs ``/v1/orthologs/{SYMBOL}`` and ``gene_identifier``
    # backs no cached cohort endpoint.
}


def cohort_purge_paths(tables: Iterable[str]) -> list[str]:
    """Cohort endpoint paths invalidated by syncing ``tables``.

    ``tables`` are ``sync_public_d1.py`` group names (``triage_run``,
    ``benchmark``, ``compara``, ``gene_identifier``). Unknown or
    no-cached-surface groups contribute nothing.
    """
    out: list[str] = []
    for t in tables:
        for path in _COHORT_SURFACES_BY_TABLE.get(t, ()):
            if path not in out:
                out.append(path)
    return out


def _cohort_cache_key(path: str) -> str:
    """The Worker's synthetic cache key for a cohort endpoint ``path``.

    Mirrors ``withEdgeCache`` in ``index.js``: the key is the deploy epoch
    plus the request pathname (plus the query string on the one route that
    sets ``includeQuery``), hung off the synthetic ``surfaceome-api.cache``
    host. Both the ``caches.default`` entry and the KV mirror use this same
    string, so one builder serves both tiers.
    """
    return f"{_EDGE_CACHE_HOST}/{_sa()._cache_epoch()}{_ROUTE_PREFIX}{path}"


def purge_paths(paths: list[str], *, client: httpx.Client | None = None) -> bool | None:
    """Best-effort purge of Worker cache surfaces by API path (edge + KV).

    ``paths`` are route paths like ``/v1/releases`` (no ``/surfaceome``
    prefix). Soft-skips with a warning when the Cloudflare config is
    absent (CI / offline dev), never raises, and a failure only means
    readers see the previous response until its TTL expires. Returns
    ``True`` on a clean purge of both tiers, ``False`` on a partial /
    failed purge, and ``None`` when there was nothing to do or the
    config was missing.
    """
    if not paths:
        return None
    sa = _sa()
    cfg = sa._public_config_from_env()
    if cfg is None:
        logger.warning(
            "Cloudflare config missing — skipping cache purge for %s. "
            "Readers keep the previous copy until the Worker's TTL.",
            ", ".join(paths),
        )
        return None
    zone = os.environ.get("CLOUDFLARE_ZONE_ID", "").strip()
    ns_id = os.environ.get("CLOUDFLARE_KV_RECORD_CACHE_ID", "").strip()
    if not zone and not ns_id:
        logger.warning(
            "neither CLOUDFLARE_ZONE_ID nor CLOUDFLARE_KV_RECORD_CACHE_ID is "
            "set — skipping cache purge for %s.",
            ", ".join(paths),
        )
        return None

    own = client is None
    c = client or httpx.Client(timeout=30)
    ok = True
    try:
        keys = [_cohort_cache_key(p) for p in paths]
        if zone:
            try:
                ok &= sa._purge_cf_cache(
                    keys,
                    zone_id=zone,
                    token=cfg.api_token,
                    client=c,
                )
            except Exception as exc:  # noqa: BLE001 — best-effort
                logger.warning("path edge purge failed (%s)", exc)
                ok = False
        if ns_id:
            try:
                ok &= all(
                    sa._delete_kv_key(
                        key,
                        account_id=cfg.account_id,
                        namespace_id=ns_id,
                        token=cfg.api_token,
                        client=c,
                    )
                    for key in keys
                )
            except Exception as exc:  # noqa: BLE001 — best-effort
                logger.warning("path KV purge failed (%s)", exc)
                ok = False
        if ok:
            logger.info("path cache purged: %s", ", ".join(paths))
        else:
            logger.warning(
                "path cache purge incomplete for %s — stale until TTL",
                ", ".join(paths),
            )
        return ok
    finally:
        if own:
            c.close()


def purge_cohort_surfaces(
    tables: Iterable[str], *, client: httpx.Client | None = None
) -> bool | None:
    """Best-effort purge of the cohort surfaces a public-D1 sync invalidated.

    Same posture as :func:`_maybe_purge` — soft-skips with a warning when
    the Cloudflare config is absent (CI / offline dev), never raises, and
    a failure only means readers see the previous export until its 1-day
    TTL expires. Returns ``True`` on a clean purge of both tiers, ``False``
    on a partial / failed purge, and ``None`` when there was nothing to do
    or the config was missing.
    """
    return _sa().purge_paths(cohort_purge_paths(tables), client=client)


def _purge_cf_cache(
    urls: list[str], *, zone_id: str, token: str, client: httpx.Client
) -> bool:
    """Targeted Cloudflare ``purge_cache`` by URL. Returns success bool.

    Deliberately a *file* purge, never ``purge_everything`` — the Worker
    shares the ``deliverome.org`` zone with the main site, so a blanket
    purge would evict unrelated production assets. Cloudflare's by-URL
    purge is available on every plan.
    """
    resp = client.post(
        f"{API_ROOT}/zones/{zone_id}/purge_cache",
        headers={
            "Authorization": f"Bearer {token}",
            "Content-Type": "application/json",
        },
        json={"files": list(urls)},
    )
    resp.raise_for_status()
    body = resp.json()
    return bool(body.get("success"))


def _maybe_purge(sym: str, *, token: str, client: httpx.Client) -> bool | None:
    """Best-effort edge-cache purge after a D1 write.

    Soft-skips (returns ``None``, warns) when ``CLOUDFLARE_ZONE_ID`` is
    unset — same posture as the D1 push itself, so CI / offline dev never
    breaks. Never raises: a purge failure just means the record goes live
    on the Worker's Cache-Control TTL (up to a day for per-gene records)
    instead of immediately.
    """
    zone = os.environ.get("CLOUDFLARE_ZONE_ID", "").strip()
    if not zone:
        logger.warning(
            "CLOUDFLARE_ZONE_ID not set — skipping edge-cache purge for %s. "
            "The new record goes live on the Worker's Cache-Control TTL "
            "(up to 1 day for per-gene records) rather than immediately.",
            sym,
        )
        return None
    sa = _sa()
    try:
        ok = sa._purge_cf_cache(
            sa._purge_urls_for(sym), zone_id=zone, token=token, client=client
        )
        if ok:
            logger.info("edge-cache purged for %s (per-gene + catalog + list)", sym)
        else:
            logger.warning(
                "edge-cache purge for %s returned success=false — stale until TTL",
                sym,
            )
        return ok
    except Exception as exc:  # noqa: BLE001 — purge is best-effort, never fatal
        logger.warning(
            "edge-cache purge failed for %s (%s) — record stale until TTL",
            sym,
            exc,
        )
        return False


def _delete_kv_key(
    key: str, *, account_id: str, namespace_id: str, token: str, client: httpx.Client
) -> bool:
    """Delete one ``RECORD_CACHE`` KV key. Returns success bool.

    Single-key delete (``DELETE .../values/{key}``) with the key URL-encoded
    into the path — the key contains ``:`` and ``/`` (it's the Worker's
    synthetic cache-key URL), so ``quote(..., safe="")`` is required.
    """
    resp = client.delete(
        f"{API_ROOT}/accounts/{account_id}/storage/kv/namespaces/"
        f"{namespace_id}/values/{quote(key, safe='')}",
        headers={"Authorization": f"Bearer {token}"},
    )
    resp.raise_for_status()
    return bool(resp.json().get("success"))


def _maybe_purge_kv(sym: str, *, cfg: D1Config, client: httpx.Client) -> bool | None:
    """Best-effort delete of ``sym``'s Worker KV mirror keys (core + evidence).

    The Worker's ``withEdgeCache`` reads through a shared-global KV mirror
    (``RECORD_CACHE``) behind ``caches.default``; a republish must evict the
    gene's KV entries or the new record serves stale until the KV
    expiration TTL (1 day). Deletes both the record key and the split-out
    ``/evidence`` key (see :func:`_kv_keys_for`).

    Soft-skips (returns ``None``, warns) when
    ``CLOUDFLARE_KV_RECORD_CACHE_ID`` (the ``RECORD_CACHE`` namespace id) is
    unset. Never raises.
    """
    ns_id = os.environ.get("CLOUDFLARE_KV_RECORD_CACHE_ID", "").strip()
    if not ns_id:
        logger.warning(
            "CLOUDFLARE_KV_RECORD_CACHE_ID not set — skipping KV purge for %s. "
            "The new record goes live on the KV entry's expiration TTL (1 day) "
            "rather than immediately. (Expected until the RECORD_CACHE namespace "
            "is created and bound.)",
            sym,
        )
        return None
    sa = _sa()
    try:
        ok = all(
            sa._delete_kv_key(
                key,
                account_id=cfg.account_id,
                namespace_id=ns_id,
                token=cfg.api_token,
                client=client,
            )
            for key in sa._kv_keys_for(sym)
        )
        if ok:
            logger.info("KV mirror purged for %s (record + evidence)", sym)
        else:
            logger.warning(
                "KV purge for %s returned success=false — stale until TTL", sym
            )
        return ok
    except Exception as exc:  # noqa: BLE001 — KV purge is best-effort, never fatal
        logger.warning(
            "KV purge failed for %s (%s) — record stale until KV TTL", sym, exc
        )
        return False
