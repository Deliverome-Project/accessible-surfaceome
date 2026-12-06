#!/usr/bin/env python3
"""Ongoing live audit of Surfaceome API & site agent-friendliness.

Guards against regressions that silently block crawlers and AI agents —
specifically the Cloudflare Worker route/discovery failure mode where
``api.deliverome.org/robots.txt`` (and ``/``, ``/llms.txt``, ``/surfaceome``)
fell outside a narrow ``api.deliverome.org/surfaceome/*`` route and returned
HTTP 526. Per RFC 9309 §2.3.1.4, compliant bots MUST treat a 5xx response to
``/robots.txt`` as full temporary disallow (``Disallow: /``).

Three layers of checks:
1. **Worker platform hostname** (``workers.dev``, outside zone Bot Fight Mode):
   always deterministic from CI — verifies ``/robots.txt``, ``/llms.txt``,
   ``/``, ``/v1``, ``HEAD`` support, and case-insensitive ``.md`` lookup.
2. **Custom domains** (``api.deliverome.org``, ``surfaceome.deliverome.org``,
   ``data.deliverome.org``):
   verifies live root discovery paths, ``HEAD``, bot User-Agents (``GPTBot``,
   ``ClaudeBot``), and ``/llms.txt`` / ``/surfaceome-api.skill.md``. Any 5xx
   (including 526), 404, 405, or ``Disallow: /`` ALWAYS fails. With
   ``--allow-cf-challenge``, a Cloudflare Free-plan Bot Fight Mode 403
   challenge from a datacenter runner IP is reported as ``SKIP`` instead of a
   false failure.
3. **Cloudflare Zone Workers Route API** (when ``CLOUDFLARE_API_TOKEN`` and
   ``CLOUDFLARE_ZONE_ID`` are present in the environment): verifies that an
   active route ``api.deliverome.org/*`` is bound to ``surfaceome-api``.

Usage:
    uv run python scripts/probes/api_agent_audit.py
    uv run python scripts/probes/api_agent_audit.py --allow-cf-challenge --json

Exit code: 0 if all non-skipped checks pass, 1 otherwise.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
from dataclasses import dataclass
from typing import Callable

import httpx

WORKER_PLATFORM = "https://surfaceome-api.beccajcarlson.workers.dev"
API_ORIGIN = "https://api.deliverome.org"
SITE_ORIGIN = "https://surfaceome.deliverome.org"
DATA_ORIGIN = "https://data.deliverome.org"
EXPECTED_ROUTE_PATTERN = "api.deliverome.org/*"
EXPECTED_WORKER_SCRIPT = "surfaceome-api"
SAMPLE_GENE = "KLK2"

DEFAULT_UA = "surfaceome-agent-audit/1.0 (+monitoring)"
BOT_USER_AGENTS: tuple[tuple[str, str], ...] = (
    (
        "GPTBot",
        "Mozilla/5.0 AppleWebKit/537.36 (KHTML, like Gecko); compatible; "
        "GPTBot/1.2; +https://openai.com/gptbot",
    ),
    (
        "ClaudeBot",
        "Mozilla/5.0 AppleWebKit/537.36 (KHTML, like Gecko); compatible; "
        "ClaudeBot/1.0; +claudebot@anthropic.com",
    ),
)

_DISALLOW_VALUE_RE = re.compile(r"(?im)^\s*Disallow\s*:\s*(\S+)")
_ALLOW_ROOT_RE = re.compile(r"(?im)^\s*Allow\s*:\s*/\s*$")


@dataclass(frozen=True)
class Probe:
    label: str
    method: str
    url: str
    layer: str  # "worker" | "custom"
    validator: Callable[[httpx.Response], str | None]
    user_agent: str = DEFAULT_UA


@dataclass(frozen=True)
class CheckResult:
    label: str
    url: str
    method: str
    layer: str
    status: int
    outcome: str  # "PASS" | "FAIL" | "SKIP"
    detail: str


def is_cf_bot_challenge(resp: httpx.Response) -> bool:
    """True iff ``resp`` is a Cloudflare Bot Fight Mode / managed challenge 403."""
    if resp.status_code != 403:
        return False
    mitigated = (resp.headers.get("cf-mitigated") or "").lower()
    if "challenge" in mitigated:
        return True
    ct = (resp.headers.get("content-type") or "").lower()
    if "text/html" in ct:
        body = resp.text[:4096]
        if "Just a moment" in body or "cdn-cgi/challenge-platform" in body:
            return True
    return False


def validate_robots_txt(
    resp: httpx.Response, *, require_ai_bots: bool = True
) -> str | None:
    if resp.status_code != 200:
        return f"expected HTTP 200, got {resp.status_code}"
    ct = (resp.headers.get("content-type") or "").lower()
    if "text/plain" not in ct:
        return f"expected text/plain content-type, got {ct!r}"
    body = resp.text
    if not _ALLOW_ROOT_RE.search(body):
        return "missing 'Allow: /' directive"
    disallows = _DISALLOW_VALUE_RE.findall(body)
    if disallows:
        return f"unexpected Disallow directive(s): {disallows}"
    if require_ai_bots:
        for bot in ("GPTBot", "ClaudeBot"):
            if bot not in body:
                return f"missing explicit {bot} stanza"
    return None


def validate_llms_txt(resp: httpx.Response) -> str | None:
    if resp.status_code != 200:
        return f"expected HTTP 200, got {resp.status_code}"
    ct = (resp.headers.get("content-type") or "").lower()
    if "text/plain" not in ct and "text/markdown" not in ct:
        return f"expected text/plain or text/markdown, got {ct!r}"
    if "api.deliverome.org/surfaceome/v1" not in resp.text:
        return "missing link to api.deliverome.org/surfaceome/v1"
    return None


def validate_data_llms_txt(resp: httpx.Response) -> str | None:
    if resp.status_code != 200:
        return f"expected HTTP 200, got {resp.status_code}"
    ct = (resp.headers.get("content-type") or "").lower()
    if "text/plain" not in ct and "text/markdown" not in ct:
        return f"expected text/plain or text/markdown, got {ct!r}"
    if "data.deliverome.org" not in resp.text:
        return "missing reference to data.deliverome.org"
    return None


def validate_v1_index(resp: httpx.Response) -> str | None:
    if resp.status_code != 200:
        return f"expected HTTP 200, got {resp.status_code}"
    ct = (resp.headers.get("content-type") or "").lower()
    if "application/json" not in ct:
        return f"expected application/json, got {ct!r}"
    try:
        payload = resp.json()
    except ValueError as exc:
        return f"invalid JSON: {exc}"
    if not isinstance(payload, dict) or not payload.get("endpoints"):
        return "missing non-empty 'endpoints' list in /v1 index"
    return None


def validate_head_ok(expected_ct_prefix: str) -> Callable[[httpx.Response], str | None]:
    def _check(resp: httpx.Response) -> str | None:
        if resp.status_code != 200:
            return f"expected HTTP 200 on HEAD, got {resp.status_code}"
        ct = (resp.headers.get("content-type") or "").lower()
        if expected_ct_prefix not in ct:
            return f"expected {expected_ct_prefix!r} content-type, got {ct!r}"
        return None

    return _check


def validate_markdown_ok(resp: httpx.Response) -> str | None:
    if resp.status_code != 200:
        return f"expected HTTP 200, got {resp.status_code}"
    ct = (resp.headers.get("content-type") or "").lower()
    if "text/markdown" not in ct:
        return f"expected text/markdown, got {ct!r}"
    if not resp.text.strip():
        return "empty markdown body"
    return None


def validate_xml_ok(resp: httpx.Response) -> str | None:
    if resp.status_code != 200:
        return f"expected HTTP 200, got {resp.status_code}"
    ct = (resp.headers.get("content-type") or "").lower()
    if "xml" not in ct:
        return f"expected XML content-type, got {ct!r}"
    if "<loc>" not in resp.text:
        return "sitemap missing <loc> entries"
    return None


def build_probes(
    worker_base: str = WORKER_PLATFORM,
    api_origin: str = API_ORIGIN,
    site_origin: str = SITE_ORIGIN,
    data_origin: str = DATA_ORIGIN,
    gene: str = SAMPLE_GENE,
) -> list[Probe]:
    wb = worker_base.rstrip("/")
    api = api_origin.rstrip("/")
    site = site_origin.rstrip("/")
    data = data_origin.rstrip("/")
    gene_lower = gene.lower()

    probes: list[Probe] = [
        # Layer 1: Worker platform hostname (outside zone Bot Fight Mode).
        Probe("worker: GET /robots.txt", "GET", f"{wb}/robots.txt", "worker", validate_robots_txt),
        Probe("worker: GET /llms.txt", "GET", f"{wb}/llms.txt", "worker", validate_llms_txt),
        Probe("worker: GET /", "GET", f"{wb}/", "worker", validate_v1_index),
        Probe("worker: GET /v1", "GET", f"{wb}/v1", "worker", validate_v1_index),
        Probe(
            "worker: HEAD /robots.txt",
            "HEAD",
            f"{wb}/robots.txt",
            "worker",
            validate_head_ok("text/plain"),
        ),
        Probe(
            "worker: HEAD /v1",
            "HEAD",
            f"{wb}/v1",
            "worker",
            validate_head_ok("application/json"),
        ),
        Probe(
            f"worker: HEAD /v1/genes/{gene}",
            "HEAD",
            f"{wb}/v1/genes/{gene}",
            "worker",
            validate_head_ok("application/json"),
        ),
        Probe(
            f"worker: GET /v1/genes/{gene_lower}.md (lowercase)",
            "GET",
            f"{wb}/v1/genes/{gene_lower}.md",
            "worker",
            validate_markdown_ok,
        ),
        # Layer 2: Branded custom domains (catches 526 route fallthrough).
        Probe("api: GET /robots.txt", "GET", f"{api}/robots.txt", "custom", validate_robots_txt),
        Probe("api: GET /llms.txt", "GET", f"{api}/llms.txt", "custom", validate_llms_txt),
        Probe("api: GET /", "GET", f"{api}/", "custom", validate_v1_index),
        Probe(
            "api: GET /surfaceome (no slash)",
            "GET",
            f"{api}/surfaceome",
            "custom",
            validate_v1_index,
        ),
        Probe(
            "api: GET /surfaceome/v1",
            "GET",
            f"{api}/surfaceome/v1",
            "custom",
            validate_v1_index,
        ),
        Probe(
            f"api: HEAD /surfaceome/v1/genes/{gene}",
            "HEAD",
            f"{api}/surfaceome/v1/genes/{gene}",
            "custom",
            validate_head_ok("application/json"),
        ),
        Probe(
            "site: GET /robots.txt",
            "GET",
            f"{site}/robots.txt",
            "custom",
            lambda r: validate_robots_txt(r, require_ai_bots=False),
        ),
        Probe("site: GET /llms.txt", "GET", f"{site}/llms.txt", "custom", validate_llms_txt),
        Probe(
            "site: GET /surfaceome-api.skill.md",
            "GET",
            f"{site}/surfaceome-api.skill.md",
            "custom",
            validate_markdown_ok,
        ),
        Probe("site: GET /sitemap.xml", "GET", f"{site}/sitemap.xml", "custom", validate_xml_ok),
        Probe("data: GET /robots.txt", "GET", f"{data}/robots.txt", "custom", validate_robots_txt),
        Probe(
            "data: HEAD /robots.txt",
            "HEAD",
            f"{data}/robots.txt",
            "custom",
            validate_head_ok("text/plain"),
        ),
        Probe("data: GET /llms.txt", "GET", f"{data}/llms.txt", "custom", validate_data_llms_txt),
        Probe("data: GET /sitemap.xml", "GET", f"{data}/sitemap.xml", "custom", validate_xml_ok),
    ]

    for bot_name, bot_ua in BOT_USER_AGENTS:
        probes.append(
            Probe(
                f"api ({bot_name}): GET /robots.txt",
                "GET",
                f"{api}/robots.txt",
                "custom",
                validate_robots_txt,
                user_agent=bot_ua,
            )
        )
    return probes


def run_probe(
    client: httpx.Client,
    probe: Probe,
    *,
    allow_cf_challenge: bool,
) -> CheckResult:
    try:
        resp = client.request(
            probe.method,
            probe.url,
            headers={"User-Agent": probe.user_agent, "Accept": "*/*"},
        )
    except httpx.HTTPError as exc:
        return CheckResult(
            probe.label,
            probe.url,
            probe.method,
            probe.layer,
            0,
            "FAIL",
            f"{type(exc).__name__}: {exc}",
        )

    if allow_cf_challenge and probe.layer == "custom" and is_cf_bot_challenge(resp):
        return CheckResult(
            probe.label,
            probe.url,
            probe.method,
            probe.layer,
            resp.status_code,
            "SKIP",
            "Cloudflare Bot Fight Mode challenge from runner IP (403)",
        )

    err = probe.validator(resp)
    if err:
        return CheckResult(
            probe.label, probe.url, probe.method, probe.layer, resp.status_code, "FAIL", err
        )
    return CheckResult(
        probe.label, probe.url, probe.method, probe.layer, resp.status_code, "PASS", f"HTTP {resp.status_code}"
    )


def validate_cf_routes_payload(
    payload: dict,
    *,
    expected_pattern: str = EXPECTED_ROUTE_PATTERN,
    expected_script: str = EXPECTED_WORKER_SCRIPT,
) -> str | None:
    if not payload.get("success"):
        return f"Cloudflare API error: {payload.get('errors')}"
    routes = payload.get("result") or []
    for route in routes:
        if (
            route.get("pattern") == expected_pattern
            and route.get("script") == expected_script
        ):
            return None
    seen = [(r.get("pattern"), r.get("script")) for r in routes]
    return (
        f"missing Cloudflare Workers route ({expected_pattern!r} -> {expected_script!r}); "
        f"active routes: {seen}"
    )


def check_cf_zone_routes(
    client: httpx.Client,
    *,
    api_token: str,
    zone_id: str,
) -> CheckResult:
    url = f"https://api.cloudflare.com/client/v4/zones/{zone_id}/workers/routes"
    label = f"cf-api: route {EXPECTED_ROUTE_PATTERN} -> {EXPECTED_WORKER_SCRIPT}"
    try:
        resp = client.get(url, headers={"Authorization": f"Bearer {api_token}"})
    except httpx.HTTPError as exc:
        return CheckResult(label, url, "GET", "cf-api", 0, "FAIL", f"{type(exc).__name__}: {exc}")

    if resp.status_code in (401, 403):
        return CheckResult(
            label,
            url,
            "GET",
            "cf-api",
            resp.status_code,
            "SKIP",
            "CLOUDFLARE_API_TOKEN lacks Zone Workers Routes Read permission",
        )
    if resp.status_code != 200:
        return CheckResult(
            label, url, "GET", "cf-api", resp.status_code, "FAIL", f"HTTP {resp.status_code}"
        )
    err = validate_cf_routes_payload(resp.json())
    if err:
        return CheckResult(label, url, "GET", "cf-api", resp.status_code, "FAIL", err)
    return CheckResult(
        label, url, "GET", "cf-api", resp.status_code, "PASS", f"active route {EXPECTED_ROUTE_PATTERN}"
    )


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--worker-base", default=WORKER_PLATFORM)
    ap.add_argument("--api-origin", default=API_ORIGIN)
    ap.add_argument("--site-origin", default=SITE_ORIGIN)
    ap.add_argument("--gene", default=SAMPLE_GENE)
    ap.add_argument("--timeout", type=float, default=20.0)
    ap.add_argument(
        "--allow-cf-challenge",
        action="store_true",
        help="Treat Cloudflare Bot Fight Mode 403 challenges on custom domains as SKIP (never skips 5xx/526/404/405).",
    )
    ap.add_argument(
        "--skip-cf-routes",
        action="store_true",
        help="Skip the optional Cloudflare Zone Workers Routes API check even if credentials are set.",
    )
    ap.add_argument("--json", action="store_true", help="Emit JSON summary.")
    args = ap.parse_args(argv)

    probes = build_probes(
        worker_base=args.worker_base,
        api_origin=args.api_origin,
        site_origin=args.site_origin,
        gene=args.gene,
    )
    results: list[CheckResult] = []
    with httpx.Client(timeout=args.timeout, follow_redirects=True) as client:
        for probe in probes:
            results.append(run_probe(client, probe, allow_cf_challenge=args.allow_cf_challenge))

        cf_token = os.environ.get("CLOUDFLARE_API_TOKEN")
        cf_zone = os.environ.get("CLOUDFLARE_ZONE_ID")
        if not args.skip_cf_routes and cf_token and cf_zone:
            results.append(check_cf_zone_routes(client, api_token=cf_token, zone_id=cf_zone))

    failures = [r for r in results if r.outcome == "FAIL"]
    skips = [r for r in results if r.outcome == "SKIP"]

    if args.json:
        print(
            json.dumps(
                {
                    "passed": not failures,
                    "n_pass": sum(r.outcome == "PASS" for r in results),
                    "n_skip": len(skips),
                    "n_fail": len(failures),
                    "results": [r.__dict__ for r in results],
                },
                indent=2,
            )
        )
    else:
        width = max(len(r.label) for r in results)
        for r in results:
            print(f"  [{r.outcome:4s}] {r.label:<{width}}  {r.detail}")
        print()
        print(
            f"Summary: {sum(r.outcome == 'PASS' for r in results)} passed, "
            f"{len(skips)} skipped, {len(failures)} failed."
        )

    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
