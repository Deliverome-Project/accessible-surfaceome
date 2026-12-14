"""Unit tests for D1 library index staged replacement and topology loader CLI."""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

import pytest

SCRIPTS_CLOUD = Path(__file__).resolve().parents[1] / "scripts" / "cloud"


def _load_module(name: str):
    path = SCRIPTS_CLOUD / f"{name}.py"
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


def test_staged_replace_replace_all_deletes_without_release_filter(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    d1_idx = _load_module("_d1_library_index")
    sql_log: list[str] = []

    def fake_query(_acct, _db, _tok, sql, params=None, **_kwargs):
        sql_log.append(sql)
        if sql.startswith("SELECT COUNT(*) AS n FROM "):
            return {"success": True, "result": [{"results": [{"n": 2}]}]}
        return {"success": True, "result": [{"results": []}]}

    monkeypatch.setattr(d1_idx, "query", fake_query)

    rows = [
        {"release": "2026-12-13-cut", "candidate_id": "l1-p0001"},
        {"release": "2026-12-13-cut", "candidate_id": "l1-p0002"},
    ]
    d1_idx.staged_replace(
        "acct",
        "db",
        "tok",
        table="library_topology_public",
        cols=["release", "candidate_id"],
        rows=rows,
        releases=["2026-12-13-cut"],
        replace_all=True,
        progress=False,
    )

    swap_sql = sql_log[-1]
    assert "DELETE FROM library_topology_public;\n" in swap_sql
    assert "WHERE release =" not in swap_sql
    assert "INSERT INTO library_topology_public" in swap_sql
    assert "DROP TABLE library_topology_public__stage" in swap_sql


def test_staged_replace_scoped_keeps_release_filter(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    d1_idx = _load_module("_d1_library_index")
    sql_log: list[str] = []

    def fake_query(_acct, _db, _tok, sql, params=None, **_kwargs):
        sql_log.append(sql)
        if sql.startswith("SELECT COUNT(*) AS n FROM "):
            return {"success": True, "result": [{"results": [{"n": 1}]}]}
        return {"success": True, "result": [{"results": []}]}

    monkeypatch.setattr(d1_idx, "query", fake_query)

    d1_idx.staged_replace(
        "acct",
        "db",
        "tok",
        table="library_topology_public",
        cols=["release", "candidate_id"],
        rows=[{"release": "r1", "candidate_id": "l1-p0001"}],
        releases=["r1"],
        replace_all=False,
        progress=False,
    )

    swap_sql = sql_log[-1]
    assert "DELETE FROM library_topology_public WHERE release = 'r1';" in swap_sql


def test_upload_library_topology_accepts_payload_arg(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    if str(SCRIPTS_CLOUD) not in sys.path:
        sys.path.insert(0, str(SCRIPTS_CLOUD))
    mod = _load_module("upload_library_topology_to_d1")

    payload = tmp_path / "custom_topology.tsv"
    payload.write_text(
        "\t".join(mod.COLS)
        + "\n"
        + "\t".join(
            [
                "2026-12-13-cut",
                "l1-p0001",
                "l1",
                "library_reference",
                "human",
                "EGFR",
                "deeptmhmm_v1",
                "human_canonical",
                "dtm1-v1",
                "P00533",
                "1210",
                "abc123",
            ]
        )
        + "\n",
        encoding="utf-8",
    )

    monkeypatch.setenv("CLOUDFLARE_ACCOUNT_ID", "acct")
    monkeypatch.setenv("CLOUDFLARE_API_TOKEN", "tok")
    monkeypatch.setenv("CLOUDFLARE_D1_SURFACEOME_PUBLIC_ID", "db")
    monkeypatch.setattr(
        mod,
        "query",
        lambda *_a, **_kw: {"success": True, "result": [{"results": []}]},
    )

    rc = mod.main(["--payload", str(payload), "--dry-run"])
    assert rc == 0
