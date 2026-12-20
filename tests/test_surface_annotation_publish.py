"""Smoke-test the surface-annotation publish helpers without hitting D1.

Tests that:
- ``publish_record_dict`` writes a snapshot when asked and skips D1 cleanly
  when Cloudflare env vars are missing (the CI-without-secrets path).
- The dict-form path doesn't validate against the in-tree Pydantic model
  (so historical snapshots with drifted schemas still publish).
- The agent-side ``publish_record`` round-trips a real ``SurfaceomeRecord``
  by serializing the model and threading through the dict-form core.
- A missing ``gene.hgnc_symbol`` raises rather than silently writing a
  null-keyed D1 row.

D1 actually-pushing is exercised manually via
``scripts/upload_viewer_snapshots_to_d1.py --execute`` against the staging
DB; here we only test the in-process branches.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from accessible_surfaceome.cloud import surface_annotation as _sa
from accessible_surfaceome.cloud.surface_annotation import (
    PublishResult,
    _maybe_purge,
    _purge_urls_for,
    publish_record_dict,
)


@pytest.fixture(autouse=True)
def _pin_cache_epoch(monkeypatch):
    """Pin the deploy epoch so cache-key assertions don't depend on network.

    ``_cache_epoch()`` asks the live Worker (``/v1/health``) which epoch is
    deployed, falling back to ``"v0"`` when it can't reach it. That makes any
    test asserting a literal cache key pass offline and FAIL wherever
    production is reachable — which is how this suite went green in CI and
    red on a developer machine. Pinning the module-level cache takes the
    network out of the assertion entirely.
    """
    monkeypatch.setattr(_sa, "_EPOCH_CACHE", "v0")
    yield
    monkeypatch.setattr(_sa, "_EPOCH_CACHE", None)


@pytest.fixture(autouse=True)
def _block_dotenv_load(monkeypatch: pytest.MonkeyPatch) -> None:
    """Stub the in-helper ``.env`` reader so tests that ``delenv`` the
    CLOUDFLARE_* vars don't get them re-populated by the loader walking
    up to a symlinked ``.env`` at the repo root. Matches the pattern in
    ``tests/test_d1_env_preflight.py::_isolate_env``."""
    monkeypatch.setattr(
        "accessible_surfaceome.cloud.d1_env.load_env", lambda: None
    )


def test_publish_record_dict_writes_snapshot_and_skips_d1_when_no_env(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("CLOUDFLARE_ACCOUNT_ID", raising=False)
    monkeypatch.delenv("CLOUDFLARE_API_TOKEN", raising=False)
    monkeypatch.delenv("CLOUDFLARE_D1_SURFACEOME_PUBLIC_ID", raising=False)
    blob = {
        "gene": {"hgnc_symbol": "FAKE1", "uniprot_acc": "Q9XXXX"},
        "schema_version": "1.1.0",
        "confidence": "moderate",
    }
    result = publish_record_dict(
        blob, snapshot_dir=tmp_path, write_snapshot=True
    )
    assert isinstance(result, PublishResult)
    assert result.gene_symbol == "FAKE1"
    assert result.snapshot_path is not None
    assert result.snapshot_path == tmp_path / "FAKE1.json"
    assert result.snapshot_path.exists()
    written = json.loads(result.snapshot_path.read_text())
    assert written == blob
    assert result.d1_written is False
    assert result.skipped_reason == "missing CLOUDFLARE_* env vars"
    assert result.stale_versions_dropped == []


def test_publish_record_dict_skips_d1_when_push_to_d1_false(
    tmp_path: Path,
) -> None:
    blob = {
        "gene": {"hgnc_symbol": "FAKE2", "uniprot_acc": "Q9YYYY"},
        "schema_version": "1.0.0",
    }
    result = publish_record_dict(
        blob,
        snapshot_dir=tmp_path,
        write_snapshot=True,
        push_to_d1=False,
    )
    assert result.d1_written is False
    assert result.skipped_reason == "push_to_d1=False"
    assert result.snapshot_path is not None
    assert result.snapshot_path.exists()


def test_publish_record_dict_does_not_write_snapshot_by_default(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # The bulk-sync caller reads FROM the snapshot dir and wants to push
    # to D1 only — write_snapshot default-False matches that pattern.
    monkeypatch.delenv("CLOUDFLARE_ACCOUNT_ID", raising=False)
    blob = {
        "gene": {"hgnc_symbol": "FAKE3", "uniprot_acc": "Q9ZZZZ"},
        "schema_version": "1.0.0",
    }
    result = publish_record_dict(blob, snapshot_dir=tmp_path)
    assert result.snapshot_path is None
    assert not (tmp_path / "FAKE3.json").exists()


def test_publish_record_default_skips_snapshot(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The Pydantic-model entry point used to write the viewer snapshot
    by default. After the June-2026 fallback-removal, the viewer no
    longer reads from a per-gene JSON file — D1 is the only source — so
    ``publish_record`` now defaults to ``write_snapshot=False`` too.
    This test pins that default; flipping it back would silently
    reintroduce the fallback the viewer no longer needs."""
    monkeypatch.delenv("CLOUDFLARE_ACCOUNT_ID", raising=False)
    monkeypatch.delenv("CLOUDFLARE_API_TOKEN", raising=False)
    monkeypatch.delenv("CLOUDFLARE_D1_SURFACEOME_PUBLIC_ID", raising=False)
    from accessible_surfaceome.cloud.surface_annotation import publish_record
    from accessible_surfaceome.tools._shared.models import (
        ExecutiveSummary,
        GeneIdentifier,
        SurfaceomeRecord,
    )

    # Minimal-but-valid record; the model's defaults populate the rest.
    rec = SurfaceomeRecord.model_construct(
        schema_version="2.6.0",
        gene=GeneIdentifier(
            hgnc_symbol="FAKE4",
            hgnc_id="HGNC:1",
            uniprot_acc="P00001",
            ncbi_gene_id=1,
            ensembl_gene="ENSG00000000001",
        ),
        executive_summary=ExecutiveSummary.model_construct(),
    )
    # Stub out D1 path entirely — we only care about the snapshot default.
    result = publish_record(rec, snapshot_dir=tmp_path, push_to_d1=False)
    assert result.snapshot_path is None
    assert list(tmp_path.iterdir()) == [], (
        "publish_record default must not touch the snapshot dir — "
        "the viewer no longer reads JSON fallbacks"
    )


def test_publish_record_dict_rejects_missing_gene_symbol(tmp_path: Path) -> None:
    # A blob missing gene.hgnc_symbol would land in D1 with a null primary
    # key — refuse to publish rather than corrupt the table.
    blob: dict = {"gene": {}, "schema_version": "1.0.0"}
    with pytest.raises(ValueError, match="gene.hgnc_symbol"):
        publish_record_dict(
            blob, snapshot_dir=tmp_path, write_snapshot=True
        )


def test_publish_record_dict_accepts_drifted_schema(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # A historical snapshot may lack fields that the in-tree Pydantic
    # model now requires — the dict-form path should publish anyway.
    # The validation contract is at agent-write time, not at republish.
    monkeypatch.delenv("CLOUDFLARE_ACCOUNT_ID", raising=False)
    drifted = {
        "gene": {"hgnc_symbol": "OLDREC", "uniprot_acc": "P12345"},
        "schema_version": "0.5.0",
        # missing: executive_summary, filters, surface_evidence, etc.
        # The bulk-sync path must NOT validate this against the v1.1
        # SurfaceomeRecord model.
    }
    result = publish_record_dict(
        drifted, snapshot_dir=tmp_path, write_snapshot=True
    )
    assert result.gene_symbol == "OLDREC"
    assert result.snapshot_path is not None


# --- edge-cache purge-on-publish -------------------------------------------


def test_purge_urls_for_targets_record_evidence_catalog_and_list() -> None:
    # A surface_annotation write invalidates exactly four cached surfaces:
    # the per-gene record, its split-out evidence ledger, the genome-wide
    # catalog (carries the gene's ddf projection), and the gene-list index.
    # Nothing else (orthologs / triage / benchmark) — a tighter set avoids
    # disturbing the rest of the shared deliverome.org zone cache.
    #
    # The evidence URL is load-bearing: the ledger moved out of the record
    # but only its KV mirror was being purged, so the caches.default copy
    # (and with it the serve-time `papers` citation join) could serve a day
    # stale next to a freshly republished record.
    #
    # The Worker caches in caches.default under SYNTHETIC hosts, not the
    # public request host — purging the api.deliverome.org URL is a silent
    # no-op. These keys mirror index.js exactly: withEdgeCache uses
    # https://surfaceome-api.cache + the unstripped pathname (carries the
    # /surfaceome route prefix); handleCatalog uses https://catalog.cache.
    #
    # This assertion previously pinned ``https://cache.internal``, which is
    # a host the Worker has never used — so the test passed while the purge
    # evicted nothing and republished records served stale for up to their
    # full 24h TTL. Pinning a literal is only as good as the literal; the
    # companion test in tests/test_purge_cache_key_host.py now parses the
    # host out of index.js so the two cannot disagree again.
    # Four surfaces, each namespaced by the Worker's deploy epoch. With no
    # Worker reachable, _cache_epoch falls back to "v0" — the same fallback
    # the Worker uses when the version_metadata binding is absent — so the
    # shape is deterministic offline.
    urls = _purge_urls_for("EGFR")
    assert urls == [
        "https://surfaceome-api.cache/v0/surfaceome/v1/genes/EGFR",
        "https://surfaceome-api.cache/v0/surfaceome/v1/genes/EGFR/evidence",
        "https://catalog.cache/v0/v1/catalog",
        "https://surfaceome-api.cache/v0/surfaceome/v1/genes",
    ]


def test_purge_urls_are_query_string_free() -> None:
    # The cache rule makes the cache key query-string-insensitive, so the
    # bare URL is the canonical key — there must be no "?x=" variants to
    # chase, or the purge would miss the cached object.
    assert all("?" not in u for u in _purge_urls_for("CD19"))


def test_maybe_purge_soft_skips_without_zone_id(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # Missing CLOUDFLARE_ZONE_ID is a soft skip (returns None, no raise),
    # mirroring how a missing D1 config skips the push — CI / offline dev
    # must never crash on the purge step.
    monkeypatch.delenv("CLOUDFLARE_ZONE_ID", raising=False)
    out = _maybe_purge("EGFR", token="unused", client=None)  # type: ignore[arg-type]  # ty: ignore[invalid-argument-type]
    assert out is None


def test_maybe_purge_returns_false_on_http_error(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # A purge failure (network / auth / 5xx) must never break a publish —
    # it returns False and the record just goes live on TTL instead.
    monkeypatch.setenv("CLOUDFLARE_ZONE_ID", "zone123")

    class _BoomClient:
        def post(self, *_args, **_kwargs):
            raise RuntimeError("network down")

    out = _maybe_purge("EGFR", token="tok", client=_BoomClient())  # type: ignore[arg-type]  # ty: ignore[invalid-argument-type]
    assert out is False


def test_maybe_purge_returns_true_on_success(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("CLOUDFLARE_ZONE_ID", "zone123")
    captured: dict = {}

    class _Resp:
        def raise_for_status(self) -> None:
            return None

        def json(self) -> dict:
            return {"success": True}

    class _OKClient:
        def post(self, url, *, headers, json):  # noqa: A002 — match httpx kw
            captured["url"] = url
            captured["files"] = json["files"]
            captured["auth"] = headers["Authorization"]
            return _Resp()

    out = _maybe_purge("EGFR", token="tok", client=_OKClient())  # type: ignore[arg-type]  # ty: ignore[invalid-argument-type]
    assert out is True
    assert captured["url"].endswith("/zones/zone123/purge_cache")
    assert captured["auth"] == "Bearer tok"
    # Targeted file purge — never purge_everything (shared zone).
    assert captured["files"] == _purge_urls_for("EGFR")


# --- D1 upsert ordering & transient retry guards ---------------------------


def test_upsert_inserts_new_version_before_deleting_stale_versions(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """INSERT OR REPLACE must run BEFORE DELETE so a failed insert can never
    delete a live gene row from surface_annotation."""
    from accessible_surfaceome.cloud.d1_client import D1Config

    ops: list[tuple[str, list]] = []

    def fake_post(_cfg, sql: str, params: list, *, client):  # noqa: ARG001
        ops.append((sql.strip().split()[0].upper(), list(params)))
        return {"success": True, "result": [{"results": []}]}

    monkeypatch.setattr(_sa, "_existing_versions_for", lambda *a, **kw: ["2.14.2"])
    monkeypatch.setattr(_sa, "_post", fake_post)

    cfg = D1Config(account_id="acc", database_id="db", api_token="tok")
    row = ["CKAP4", "Q07065", "2.14.5"] + [None] * (len(_sa._COLS) - 3)
    stale = _sa._upsert_d1_record(cfg, "CKAP4", row, client=None)  # type: ignore[arg-type]  # ty: ignore[invalid-argument-type]

    assert stale == ["2.14.2"]
    assert [op for op, _ in ops] == ["INSERT", "DELETE"]
    assert ops[1][1] == ["CKAP4", "2.14.2"]


def test_upsert_failed_insert_never_deletes_existing_version(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """If INSERT OR REPLACE fails (e.g. HTTP 429 or TLS BAD_RECORD_MAC),
    no DELETE may execute — the existing schema_version row stays live."""
    from accessible_surfaceome.cloud.d1_client import D1Config

    ops: list[str] = []

    def fake_post(_cfg, sql: str, _params: list, *, client):  # noqa: ARG001
        verb = sql.strip().split()[0].upper()
        ops.append(verb)
        if verb == "INSERT":
            raise RuntimeError("transient 429")
        return {"success": True, "result": [{"results": []}]}

    monkeypatch.setattr(_sa, "_existing_versions_for", lambda *a, **kw: ["2.14.2"])
    monkeypatch.setattr(_sa, "_post", fake_post)

    cfg = D1Config(account_id="acc", database_id="db", api_token="tok")
    row = ["CKAP4", "Q07065", "2.14.5"] + [None] * (len(_sa._COLS) - 3)
    with pytest.raises(RuntimeError, match="transient 429"):
        _sa._upsert_d1_record(cfg, "CKAP4", row, client=None)  # type: ignore[arg-type]  # ty: ignore[invalid-argument-type]

    assert ops == ["INSERT"], f"DELETE ran despite failed INSERT: {ops}"


def test_post_retries_transient_429_and_transport_errors_but_not_400(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import httpx
    from accessible_surfaceome.cloud.d1_client import D1Config

    monkeypatch.setattr(_sa.time, "sleep", lambda _s: None)
    cfg = D1Config(account_id="acc", database_id="db", api_token="tok")

    def _resp(status: int, body: dict | None = None) -> httpx.Response:
        req = httpx.Request("POST", "https://api.cloudflare.com/test")
        return httpx.Response(status, request=req, json=body or {"success": True})

    # Transient 429 + TransportError -> succeeds on attempt 3.
    events: list[object] = [
        _resp(429, {"success": False}),
        httpx.ReadError("SSL BAD_RECORD_MAC"),
        _resp(200, {"success": True, "result": []}),
    ]
    calls = 0

    class _FlakyClient:
        def post(self, *_a, **_kw):
            nonlocal calls
            ev = events[calls]
            calls += 1
            if isinstance(ev, Exception):
                raise ev
            return ev

    out = _sa._post(cfg, "SELECT 1", [], client=_FlakyClient())  # type: ignore[arg-type]  # ty: ignore[invalid-argument-type]
    assert out["success"] is True
    assert calls == 3

    # Non-retryable 400 fails immediately on attempt 1.
    bad_calls = 0

    class _BadRequestClient:
        def post(self, *_a, **_kw):
            nonlocal bad_calls
            bad_calls += 1
            return _resp(400, {"success": False})

    with pytest.raises(httpx.HTTPStatusError):
        _sa._post(cfg, "BAD SQL", [], client=_BadRequestClient())  # type: ignore[arg-type]  # ty: ignore[invalid-argument-type]
    assert bad_calls == 1
