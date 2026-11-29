"""Figure provenance audit and SWHID writeback phases for publish-archive.py."""

from __future__ import annotations

import json
import re
import subprocess
import sys
import urllib.parse
from pathlib import Path
from typing import Any

_SCRIPT_DIR = str(Path(__file__).resolve().parent)
if _SCRIPT_DIR not in sys.path:
    sys.path.insert(0, _SCRIPT_DIR)

from _publish_archive_io import (  # noqa: E402  # ty: ignore[import-not-found]
    REPO_ROOT,
    announce,
    ok,
    warn,
)


def phase_audit_figures(*, dry_run: bool) -> bool:
    """Run the figure-provenance test suite. Returns True if pass."""
    announce("PHASE 2 — Audit every figure's embedded provenance")
    if dry_run:
        ok("[dry-run] would run: uv run pytest tests/test_figure_provenance.py")
        return True
    try:
        subprocess.run(
            ["uv", "run", "pytest", "tests/test_figure_provenance.py", "-q"],
            cwd=REPO_ROOT,
            check=True,
        )
        ok("all figure provenance checks pass")
        return True
    except subprocess.CalledProcessError:
        warn("figure provenance audit failed — see pytest output above")
        warn("consider re-running scripts/embed_figure_gist_metadata.py before Zenodo")
        return False


def phase_audit_data_inputs() -> None:
    """Surface every data input referenced by a managed figure's
    provenance, so the operator can decide which to include in the
    Zenodo deposit.

    Reads ``FIGURE_PROVENANCE`` from ``scripts/embed_figure_gist_metadata.py``
    (the source of truth for which data sources back which figures).
    For each ``data[]`` entry:

    * If the URL is already on a durable archive (Zenodo, Figshare,
      OSF, archive.softwareheritage.org), report it as already-deposited.
    * If the URL is on a mutable host (raw.githubusercontent.com without
      a pinned commit SHA, etc.), flag it as a candidate for deposit.
    * If a ``swhid`` or ``doi`` is already set on the entry, treat it
      as durably referenced and skip.

    This phase doesn't ADD anything to EXTRA_FILES — it just
    surfaces a checklist for the operator. Adding to the deposit is a
    deliberate human step.
    """
    announce("PHASE 2.5 — Audit data inputs referenced by figure gists")

    # Read FIGURE_PROVENANCE from the project venv via subprocess, so this
    # PEP 723 script's isolated venv (which doesn't know about the
    # accessible_surfaceome package) can still see the canonical
    # registry of which data inputs back which figures.
    try:
        out = subprocess.check_output(
            [
                "uv",
                "run",
                "--project",
                str(REPO_ROOT),
                "python",
                "-c",
                "import json, sys; "
                "sys.path.insert(0, 'scripts'); "
                "from embed_figure_gist_metadata import FIGURE_PROVENANCE; "
                "print(json.dumps(FIGURE_PROVENANCE))",
            ],
            cwd=REPO_ROOT,
            text=True,
        )
        FIGURE_PROVENANCE: dict[str, dict[str, Any]] = json.loads(out)
    except (subprocess.CalledProcessError, json.JSONDecodeError) as exc:
        warn(f"could not load FIGURE_PROVENANCE for audit: {exc}")
        return

    durable_hosts = {
        "zenodo.org",
        "sandbox.zenodo.org",
        "figshare.com",
        "ndownloader.figshare.com",
        "osf.io",
        "datadryad.org",
        "archive.softwareheritage.org",
    }

    rows: list[tuple[str, str, str, str]] = []  # (slug, url, status, note)
    for slug, prov in FIGURE_PROVENANCE.items():
        for i, entry in enumerate(prov.get("data") or []):
            url = entry.get("url") or ""
            sha = entry.get("sha256") or ""
            swhid = entry.get("swhid") or ""
            doi = entry.get("doi") or ""
            try:
                host = urllib.parse.urlparse(url).hostname or ""
            except Exception:
                host = ""
            if doi:
                rows.append((slug, url, "DOI", f"deposited (doi={doi})"))
            elif swhid:
                rows.append((slug, url, "SWHID", f"archived (swhid={swhid[:24]}…)"))
            elif host in durable_hosts:
                rows.append((slug, url, "durable host", host))
            elif "raw.githubusercontent.com" in host and "/main/" not in url:
                # Pinned to a commit SHA — content-verifiable but storage-fragile.
                rows.append(
                    (
                        slug,
                        f"data[{i}]: {url}",
                        "review",
                        f"pinned to commit SHA; sha256={'set' if sha else 'MISSING'}; "
                        "consider Zenodo deposit",
                    )
                )
            else:
                rows.append(
                    (
                        slug,
                        f"data[{i}]: {url}",
                        "review",
                        "mutable URL — needs Zenodo deposit",
                    )
                )

    if not rows:
        warn("FIGURE_PROVENANCE has no data[] entries — nothing to audit")
        return

    print()
    print("  Data inputs referenced by figure gists:")
    print()
    for slug, url, status, note in rows:
        flag = "  ✓" if status in {"DOI", "SWHID", "durable host"} else "  ⚠"
        print(f"  {flag} [{slug}] {status}: {note}")
        print(f"      url: {url[:96]}…" if len(url) > 96 else f"      url: {url}")
    print()
    print(
        "  Review: any '⚠ review' rows above should probably be added to "
        "EXTRA_FILES (or deposited separately) before publishing.\n"
        "  Edit the top of this script and re-run."
    )
    print()


def phase_update_figure_swhids(
    swhid_results: dict[str, str | None],
    *,
    dry_run: bool,
) -> None:
    """Bake the newly-minted gist SWHIDs back into the figures.

    Two side effects:

      1. Edits ``scripts/embed_figure_gist_metadata.py`` in place,
         replacing each managed figure's top-level ``"swhid"`` field
         in FIGURE_PROVENANCE with the SWHID just minted by SWH for
         that figure's gist. (Idempotent — same SWHID = no-op.)

      2. Re-runs ``scripts/embed_figure_gist_metadata.py`` to refresh
         the embedded ``provenance`` JSON in every managed figure's
         PNG/PDF. This DOES NOT regenerate the figure pixels — only
         the metadata chunks change (PIL/pikepdf opens, swaps the
         chunk, writes back).

    Skips silently if no gist URL in swhid_results matches a figure
    in FIGURE_PROVENANCE.
    """
    announce("PHASE 1.5 — Bake new SWHIDs back into figure metadata")

    target = REPO_ROOT / "scripts" / "embed_figure_gist_metadata.py"
    if not target.is_file():
        warn(f"can't find {target}; skipping")
        return

    source = target.read_text()
    new_source = source
    updates: list[tuple[str, str, str]] = []  # (gist_url, old, new)

    for origin, new_swhid in swhid_results.items():
        if not new_swhid:
            continue
        if not origin.startswith("https://gist.github.com/"):
            continue  # repo SWHID isn't in FIGURE_PROVENANCE per-figure

        # Locate the figure entry whose gist_url matches this origin.
        url_pattern = re.escape(origin)
        url_match = re.search(rf'"gist_url":\s*"{url_pattern}"', new_source)
        if not url_match:
            warn(f"  no FIGURE_PROVENANCE entry with gist_url = {origin}")
            continue

        # From the gist_url line, scan forward for the next "swhid":
        # line within the same figure's entry. The pattern matches
        # either `None` (no SWHID yet) or `"swh:..."` (existing SWHID).
        after = new_source[url_match.end() :]
        swhid_match = re.search(r'("swhid":\s*)(None|"[^"]*")', after)
        if not swhid_match:
            warn(f"  found gist_url but no swhid field nearby for {origin}")
            continue

        old_literal = swhid_match.group(2)
        new_literal = f'"{new_swhid}"'
        if old_literal == new_literal:
            ok(f"  swhid already up to date for {origin[:64]}…")
            continue

        # Splice in the new value at the absolute offset.
        start = url_match.end() + swhid_match.start()
        end = url_match.end() + swhid_match.end()
        new_source = (
            new_source[:start] + swhid_match.group(1) + new_literal + new_source[end:]
        )
        updates.append((origin, old_literal, new_swhid))

    if not updates:
        ok("no FIGURE_PROVENANCE swhid changes needed")
        return

    print()
    print("  Updates to FIGURE_PROVENANCE.swhid:")
    for origin, old, new in updates:
        gist_id = origin.rsplit("/", 1)[-1]
        print(f'    {gist_id}: {old}  →  "{new}"')
    print()

    if dry_run:
        ok("[dry-run] would write the updated source file + re-embed")
        return

    target.write_text(new_source)
    ok(f"wrote {target.relative_to(REPO_ROOT)} ({len(updates)} figure(s) updated)")

    # Re-run the embed script to refresh PNG/PDF metadata chunks. This
    # doesn't re-render the figures; PIL/pikepdf only modify the
    # metadata chunks of the existing files.
    announce("Re-running embed_figure_gist_metadata.py to refresh PNG/PDF metadata")
    try:
        subprocess.run(
            ["uv", "run", "python", "scripts/embed_figure_gist_metadata.py"],
            cwd=REPO_ROOT,
            check=True,
        )
        ok("PNG/PDF metadata refreshed")
    except subprocess.CalledProcessError as exc:
        warn(f"embed re-run failed: {exc}")
