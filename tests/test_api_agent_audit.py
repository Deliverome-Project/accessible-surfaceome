"""Unit tests for the ongoing live API/site agent discovery audit script."""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

import httpx

REPO_ROOT = Path(__file__).resolve().parents[1]
SCRIPT_PATH = REPO_ROOT / "scripts" / "probes" / "api_agent_audit.py"


def _load_mod():
    spec = importlib.util.spec_from_file_location("api_agent_audit", SCRIPT_PATH)
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = mod
    spec.loader.exec_module(mod)
    return mod


def test_validate_robots_txt_accepts_open_policy_and_rejects_526_or_disallow() -> None:
    mod = _load_mod()
    good = httpx.Response(
        200,
        headers={"Content-Type": "text/plain; charset=utf-8"},
        text="User-agent: *\nAllow: /\n\nUser-agent: GPTBot\nAllow: /\n\nUser-agent: ClaudeBot\nAllow: /\n",
    )
    assert mod.validate_robots_txt(good) is None

    err_526 = httpx.Response(526, headers={"Content-Type": "text/html"}, text="Invalid SSL")
    assert mod.validate_robots_txt(err_526) is not None

    disallowed = httpx.Response(
        200,
        headers={"Content-Type": "text/plain"},
        text="User-agent: *\nAllow: /\nDisallow: /v1/\nUser-agent: GPTBot\nUser-agent: ClaudeBot\n",
    )
    assert mod.validate_robots_txt(disallowed) is not None


def test_run_probe_never_skips_526_even_with_allow_cf_challenge() -> None:
    mod = _load_mod()

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/robots.txt":
            return httpx.Response(526, headers={"Content-Type": "text/html"}, text="Invalid SSL")
        if request.url.path == "/llms.txt":
            return httpx.Response(
                403,
                headers={"Content-Type": "text/html", "cf-mitigated": "challenge"},
                text="<html>Just a moment...</html>",
            )
        return httpx.Response(404)

    transport = httpx.MockTransport(handler)
    with httpx.Client(transport=transport) as client:
        p_526 = mod.Probe(
            "api: /robots.txt", "GET", "https://api.deliverome.org/robots.txt", "custom", mod.validate_robots_txt
        )
        res_526 = mod.run_probe(client, p_526, allow_cf_challenge=True)
        assert res_526.outcome == "FAIL"
        assert res_526.status == 526

        p_cf = mod.Probe(
            "api: /llms.txt", "GET", "https://api.deliverome.org/llms.txt", "custom", mod.validate_llms_txt
        )
        res_cf_skip = mod.run_probe(client, p_cf, allow_cf_challenge=True)
        assert res_cf_skip.outcome == "SKIP"

        res_cf_strict = mod.run_probe(client, p_cf, allow_cf_challenge=False)
        assert res_cf_strict.outcome == "FAIL"


def test_validate_cf_routes_payload() -> None:
    mod = _load_mod()
    ok = {
        "success": True,
        "result": [{"pattern": "api.deliverome.org/*", "script": "surfaceome-api"}],
    }
    assert mod.validate_cf_routes_payload(ok) is None

    narrow = {
        "success": True,
        "result": [{"pattern": "api.deliverome.org/surfaceome/*", "script": "surfaceome-api"}],
    }
    assert mod.validate_cf_routes_payload(narrow) is not None


def test_validate_data_llms_txt_and_data_probes() -> None:
    mod = _load_mod()
    ok = httpx.Response(
        200,
        headers={"Content-Type": "text/plain; charset=utf-8"},
        text="# Deliverome Open Data\nhttps://data.deliverome.org/\n",
    )
    assert mod.validate_data_llms_txt(ok) is None

    bad = httpx.Response(
        200,
        headers={"Content-Type": "text/plain; charset=utf-8"},
        text="# Wrong site\n",
    )
    assert mod.validate_data_llms_txt(bad) is not None

    urls = {p.url for p in mod.build_probes()}
    assert "https://data.deliverome.org/robots.txt" in urls
    assert "https://data.deliverome.org/llms.txt" in urls
    assert "https://data.deliverome.org/sitemap.xml" in urls
