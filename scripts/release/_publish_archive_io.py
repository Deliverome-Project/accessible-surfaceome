"""Output, HTTP retry, Software Heritage, git archive, and Zenodo I/O helpers."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import time
import urllib.parse
from pathlib import Path
from typing import Any

import httpx

REPO_ROOT = Path(__file__).resolve().parents[2]
SWH_BASE = "https://archive.softwareheritage.org/api/1"


# ── Output helpers ─────────────────────────────────────────────────────


def announce(msg: str) -> None:
    print(f"\n→ {msg}")


def ok(msg: str) -> None:
    print(f"  ✓ {msg}")


def warn(msg: str) -> None:
    print(f"  ⚠ {msg}")


def bail(msg: str) -> None:
    print(f"\nerror: {msg}", file=sys.stderr)
    sys.exit(1)


# ── Software Heritage ──────────────────────────────────────────────────


def _swh_url_encoded(origin: str) -> str:
    return urllib.parse.quote(origin, safe="")


def submit_save_code_now(origin: str, *, dry_run: bool) -> dict[str, Any] | None:
    if dry_run:
        ok(f"[dry-run] would POST Save Code Now for {origin}")
        return None
    url = f"{SWH_BASE}/origin/save/git/url/{_swh_url_encoded(origin)}/"
    r = httpx.post(url, headers={"Accept": "application/json"}, timeout=30)
    r.raise_for_status()
    return r.json()


def poll_swh_until_done(origin: str, *, max_wait_s: int = 1200) -> str | None:
    """Poll SWH until the most recent save_request for `origin` finishes.

    Returns the snapshot SWHID on success, or None on timeout/failure.
    """
    encoded = _swh_url_encoded(origin)
    deadline = time.time() + max_wait_s
    while time.time() < deadline:
        r = httpx.get(
            f"{SWH_BASE}/origin/save/git/url/{encoded}/",
            timeout=30,
        )
        if r.status_code != 200:
            time.sleep(30)
            continue
        data = r.json()
        entries = data if isinstance(data, list) else [data]
        latest = entries[-1]
        status = latest.get("save_task_status")
        if status == "succeeded":
            snp = latest.get("snapshot_swhid")
            if snp:
                return snp
            # Fall back: query the latest visit for this origin
            visits = httpx.get(
                f"{SWH_BASE}/origin/{encoded}/visits/latest/",
                timeout=30,
            ).json()
            if visits.get("snapshot"):
                return f"swh:1:snp:{visits['snapshot']}"
            return None
        if status == "failed":
            return None
        print(f"    {origin}: status={status}, waiting 30s …")
        time.sleep(30)
    return None


# ── HTTP + Repo snapshot ───────────────────────────────────────────────


def _http_get_with_retry(
    url: str,
    *,
    timeout: float = 120,
    attempts: int = 4,
) -> httpx.Response:
    """GET with exponential backoff on 5xx. The Worker can return
    transient 503s when a query warms a cold cache (especially the
    ~19k-row genome_full triage export); retrying after a short pause
    almost always succeeds.
    """
    last_err: Exception | None = None
    for i in range(attempts):
        try:
            r = httpx.get(url, timeout=timeout, follow_redirects=True)
            r.raise_for_status()
            return r
        except httpx.HTTPStatusError as e:
            code = e.response.status_code
            if code == 429 and i < attempts - 1:
                # Per-IP rate limit (the public Worker's limiter is 600/60s).
                # Respect Retry-After when the Worker sends it, else wait out a
                # conservative window — a 429 is transient, not a hard failure.
                ra = e.response.headers.get("retry-after")
                wait = int(ra) if (ra and str(ra).isdigit()) else 30
                warn(f"  429 rate-limited on {url}; waiting {wait}s")
                time.sleep(wait)
                last_err = e
                continue
            if code < 500 or i == attempts - 1:
                raise
            last_err = e
        except (httpx.TimeoutException, httpx.NetworkError) as e:
            if i == attempts - 1:
                raise
            last_err = e
        wait = 2**i  # 1s, 2s, 4s, 8s
        warn(f"  retrying {url} after {wait}s ({last_err})")
        time.sleep(wait)
    raise RuntimeError(f"unreachable: exhausted retries for {url}")


def git_archive_repo(out_path: Path, *, dry_run: bool) -> str:
    """Snapshot the repo at HEAD as a tar.gz. Returns the HEAD commit SHA."""
    head_sha = (
        subprocess.check_output(
            ["git", "rev-parse", "HEAD"],
            cwd=REPO_ROOT,
        )
        .decode()
        .strip()
    )
    if dry_run:
        ok(f"[dry-run] would `git archive` HEAD ({head_sha[:7]}) → {out_path.name}")
        return head_sha
    subprocess.run(
        [
            "git",
            "archive",
            "--format=tar.gz",
            f"--prefix=accessible-surfaceome-{head_sha[:7]}/",
            f"--output={out_path}",
            "HEAD",
        ],
        cwd=REPO_ROOT,
        check=True,
    )
    return head_sha


# ── Zenodo ─────────────────────────────────────────────────────────────


def zenodo_base() -> str:
    if os.environ.get("ZENODO_SANDBOX", "").lower() == "true":
        return "https://sandbox.zenodo.org/api"
    return "https://zenodo.org/api"


def zenodo_create_deposit(
    token: str, metadata: dict, *, dry_run: bool
) -> dict[str, Any]:
    if dry_run:
        ok("[dry-run] would create Zenodo draft with metadata:")
        for line in json.dumps(metadata["metadata"], indent=2).splitlines():
            print(f"    {line}")
        return {
            "id": "<dry-run>",
            "links": {
                "html": "<dry-run-edit-url>",
                "bucket": "<dry-run-bucket>",
                "self": "<dry-run-self>",
            },
            "metadata": {"prereserve_doi": {"doi": "<dry-run-doi>"}},
        }
    r = httpx.post(
        f"{zenodo_base()}/deposit/depositions",
        headers={
            "Authorization": f"Bearer {token}",
            "Content-Type": "application/json",
        },
        json=metadata,
        timeout=60,
    )
    if not r.is_success:
        bail(f"Zenodo create-deposit failed: HTTP {r.status_code}: {r.text}")
    return r.json()


def zenodo_upload_file(
    bucket_url: str,
    token: str,
    local_path: Path,
    *,
    dry_run: bool,
    destination_name: str | None = None,
) -> None:
    dest = destination_name or local_path.name
    if dry_run:
        size_str = (
            f"{local_path.stat().st_size / 1024 / 1024:.1f} MB"
            if local_path.exists()
            else "size unknown — file not yet created"
        )
        ok(
            f"[dry-run] would upload {local_path.name} ({size_str}) → {bucket_url}/{dest}"
        )
        return
    size_mb = local_path.stat().st_size / 1024 / 1024
    ok(f"uploading {local_path.name} ({size_mb:.1f} MB) → {bucket_url}/{dest}")
    with local_path.open("rb") as fh:
        r = httpx.put(
            f"{bucket_url}/{dest}",
            content=fh.read(),
            headers={"Authorization": f"Bearer {token}"},
            timeout=900,  # 15 min for large files
        )
    if not r.is_success:
        bail(
            f"Zenodo upload of {local_path.name} failed: HTTP {r.status_code}: {r.text}"
        )
