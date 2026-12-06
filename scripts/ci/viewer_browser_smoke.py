"""Headless Chromium smoke test against a built static viewer (`viewer/out/`).

Serves `viewer/out/` on an ephemeral localhost port and opens key static routes
and client-hydrated query-string views in Playwright Chromium, failing on:
  - any uncaught JS exception (`pageerror`, including React #310/#418/#423),
  - any `console.error` from the app itself (React hydration/render errors),
  - any rendered Next.js/viewer error boundary ("This page couldn't load", etc.),
  - any HTTP 4xx/5xx response for local assets or presence shards, or
  - missing expected hydrated content (e.g. protein rows on `?arm=` / `?view=`).

Run after `SURFACEOME_API_BASE=local npm run build` in `viewer/`:

    uv run --frozen python scripts/ci/viewer_browser_smoke.py --out-dir viewer/out
"""

from __future__ import annotations

import argparse
import functools
import http.server
import sys
import threading
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlsplit

from playwright.sync_api import sync_playwright

ERROR_BOUNDARY_MARKERS: tuple[str, ...] = (
    "This page couldn’t load",
    "This page couldn't load",
    "Application error: a client-side exception",
)

# When built offline (`SURFACEOME_API_BASE=local`), background pings to external
# hosts (analytics/API) are expected to fail or be blocked in sandboxed CI.
IGNORED_CONSOLE_SUBSTRINGS: tuple[str, ...] = (
    "api.deliverome.org",
    "Failed to load resource: net::ERR_FAILED",
    "Failed to load resource: net::ERR_NAME_NOT_RESOLVED",
)


@dataclass(frozen=True)
class SmokeRoute:
    path: str
    wait_selector: str | None = None
    must_contain: str | None = None
    optional: bool = False


ROUTES: tuple[SmokeRoute, ...] = (
    SmokeRoute("/"),
    SmokeRoute("/surface-proteomics/", wait_selector="table"),
    SmokeRoute(
        "/surface-proteomics/?arm=kuffa-crcpolar-peptide-2026",
        wait_selector="section[aria-label='Selected studies'] tbody tr",
        must_contain="%",
    ),
    SmokeRoute(
        "/surface-proteomics/?arm=kuffa-crcpolar-2026",
        wait_selector="section[aria-label='Selected studies'] tbody tr",
        must_contain="Comparing 2 datasets",
    ),
    SmokeRoute(
        "/surface-proteomics/?view=consensus",
        wait_selector="section[aria-label='Selected studies'] tbody tr",
        must_contain="Consensus surface list",
    ),
    SmokeRoute(
        "/surface-proteomics/?view=novel",
        wait_selector="section[aria-label='Selected studies'] h2",
        must_contain="New surface candidates",
    ),
    SmokeRoute("/compare/", optional=True),
    SmokeRoute("/benchmark/", optional=True),
    SmokeRoute("/methods/", optional=True),
    SmokeRoute("/reproducibility/", optional=True),
    SmokeRoute("/prompts/", optional=True),
)


class _QuietStaticHandler(http.server.SimpleHTTPRequestHandler):
    def log_message(self, format: str, *args: object) -> None:  # noqa: A002
        pass

    def translate_path(self, path: str) -> str:
        clean = urlsplit(path).path
        translated = Path(super().translate_path(clean))
        if translated.is_dir() and (translated / "index.html").is_file():
            return str(translated / "index.html")
        if not translated.exists() and (translated.with_suffix(".html")).is_file():
            return str(translated.with_suffix(".html"))
        return str(translated)


def _route_exists_in_out(out_dir: Path, route_path: str) -> bool:
    clean = urlsplit(route_path).path.strip("/")
    if not clean:
        return (out_dir / "index.html").is_file()
    return (out_dir / clean / "index.html").is_file() or (
        out_dir / f"{clean}.html"
    ).is_file()


def _start_server(out_dir: Path) -> tuple[http.server.ThreadingHTTPServer, str]:
    handler = functools.partial(_QuietStaticHandler, directory=str(out_dir))
    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), handler)
    port = server.server_address[1]
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    return server, f"http://127.0.0.1:{port}"


def run_smoke(out_dir: Path, *, timeout_ms: int = 20_000) -> list[str]:
    if not (out_dir / "index.html").is_file():
        raise FileNotFoundError(
            f"{out_dir}/index.html not found — run `npm run build` in viewer/ first"
        )

    server, base_url = _start_server(out_dir)
    failures: list[str] = []
    try:
        with sync_playwright() as p:
            browser = p.chromium.launch(headless=True)
            context = browser.new_context()
            # Abort outbound non-localhost requests so tests never depend on external network.
            context.route(
                "**/*",
                lambda route: (
                    route.continue_()
                    if route.request.url.startswith(base_url)
                    else route.abort()
                ),
            )
            page = context.new_page()

            for spec in ROUTES:
                if spec.optional and not _route_exists_in_out(out_dir, spec.path):
                    continue

                page_errors: list[str] = []
                console_errors: list[str] = []
                bad_local: list[str] = []

                def _on_pageerror(err: Exception) -> None:
                    page_errors.append(str(err))

                def _on_console(msg: object) -> None:
                    if getattr(msg, "type", None) != "error":
                        return
                    text = str(getattr(msg, "text", ""))
                    if any(s in text for s in IGNORED_CONSOLE_SUBSTRINGS):
                        return
                    console_errors.append(text)

                def _on_response(resp: object) -> None:
                    url = str(getattr(resp, "url", ""))
                    status = int(getattr(resp, "status", 200))
                    if url.startswith(base_url) and status >= 400:
                        bad_local.append(f"HTTP {status} {url.removeprefix(base_url)}")

                page.on("pageerror", _on_pageerror)
                page.on("console", _on_console)
                page.on("response", _on_response)
                try:
                    url = f"{base_url}{spec.path}"
                    resp = page.goto(url, wait_until="networkidle", timeout=timeout_ms)
                    if resp is None or resp.status >= 400:
                        failures.append(
                            f"{spec.path}: navigation returned {resp.status if resp else 'no response'}"
                        )
                    if spec.wait_selector:
                        page.wait_for_selector(spec.wait_selector, timeout=timeout_ms)
                    # Let any post-mount effects settle briefly.
                    page.wait_for_timeout(300)
                    body_text = page.inner_text("body")
                    for marker in ERROR_BOUNDARY_MARKERS:
                        if marker in body_text:
                            failures.append(
                                f"{spec.path}: rendered error boundary ({marker!r})"
                            )
                    if spec.must_contain and spec.must_contain not in body_text:
                        failures.append(
                            f"{spec.path}: expected text {spec.must_contain!r} not found"
                        )
                except Exception as exc:  # noqa: BLE001
                    failures.append(f"{spec.path}: {type(exc).__name__}: {exc}")
                finally:
                    page.remove_listener("pageerror", _on_pageerror)
                    page.remove_listener("console", _on_console)
                    page.remove_listener("response", _on_response)

                for err in page_errors:
                    failures.append(f"{spec.path}: pageerror: {err}")
                for err in console_errors:
                    failures.append(f"{spec.path}: console.error: {err}")
                for err in bad_local:
                    failures.append(f"{spec.path}: {err}")

                status_tag = (
                    "FAIL" if (page_errors or console_errors or bad_local) else "OK"
                )
                print(f"[{status_tag}] {spec.path}")

            browser.close()
    finally:
        server.shutdown()
        server.server_close()

    return failures


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument(
        "--out-dir",
        type=Path,
        default=Path("viewer/out"),
        help="Path to Next.js static export directory (default: viewer/out)",
    )
    ap.add_argument("--timeout-ms", type=int, default=20_000)
    args = ap.parse_args(argv)

    failures = run_smoke(args.out_dir.resolve(), timeout_ms=args.timeout_ms)
    if failures:
        print("\nBrowser smoke test FAILED:", file=sys.stderr)
        for item in failures:
            print(f"  - {item}", file=sys.stderr)
        return 1
    print(f"\nBrowser smoke test PASSED ({len(ROUTES)} routes checked, 0 errors).")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
