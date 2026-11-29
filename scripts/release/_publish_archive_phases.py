"""Release orchestration phases and CLI parser for publish-archive.py."""

from __future__ import annotations

import argparse
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

_SCRIPT_DIR = str(Path(__file__).resolve().parent)
if _SCRIPT_DIR not in sys.path:
    sys.path.insert(0, _SCRIPT_DIR)

from _publish_archive_builders import (  # noqa: E402  # ty: ignore[import-not-found]
    _resolve_extra_file,
)
from _publish_archive_io import (  # noqa: E402  # ty: ignore[import-not-found]
    REPO_ROOT,
    announce,
    bail,
    git_archive_repo,
    ok,
    poll_swh_until_done,
    submit_save_code_now,
    warn,
    zenodo_create_deposit,
    zenodo_upload_file,
)


def phase_swh(*, dry_run: bool, origins: list[str]) -> dict[str, str | None]:
    """Submit repo + all figure gists to SWH; poll for SWHIDs."""
    announce("PHASE 1 — Software Heritage: submit repo + figure gists")

    for origin in origins:
        resp = submit_save_code_now(origin, dry_run=dry_run)
        if resp is not None:
            ok(
                f"submitted {origin} (request id={resp.get('id')}, "
                f"status={resp.get('save_task_status')})"
            )

    if dry_run:
        return {origin: None for origin in origins}

    announce("Polling SWH for each archive (1–15 min each)…")
    results: dict[str, str | None] = {}
    for origin in origins:
        print(f"  ↻ {origin}")
        swhid = poll_swh_until_done(origin)
        results[origin] = swhid
        if swhid:
            ok(f"SWHID: {swhid}")
        else:
            warn(f"timed out / failed: {origin}")
    return results


def phase_zenodo(
    *,
    dry_run: bool,
    token: str | None,
    include_repo_tarball: bool,
    seed_metadata: dict[str, Any],
    extra_files: list[str | dict[str, Any]],
) -> None:
    """Create Zenodo draft and upload artifacts.

    By default this is a HEAVY-DATA deposit: just the files in
    EXTRA_FILES. The repo tarball is omitted because the
    GitHub-Zenodo auto-archive handles routine code-release deposits
    in a separate record series.

    Pass --include-repo-tarball if you've DISABLED auto-archive and
    want this script to be the single bundled record (code + data).
    """
    announce("PHASE 3 — Zenodo: create draft deposit + upload artifacts")

    if not token and not dry_run:
        bail("ZENODO_TOKEN env var required for the Zenodo phase (or pass --dry-run)")

    tarball: Path | None = None
    head_sha: str | None = None
    if include_repo_tarball:
        timestamp = time.strftime("%Y%m%d-%H%M%S")
        tarball = REPO_ROOT / f"_release-snapshot-{timestamp}.tar.gz"
        head_sha = git_archive_repo(tarball, dry_run=dry_run)
        ok(f"repo tarball: {tarball.name} @ HEAD={head_sha[:12]}")
    else:
        ok(
            "skipping repo tarball (auto-archive handles code-release "
            "deposits — pass --include-repo-tarball to override)"
        )

    deposit = zenodo_create_deposit(token or "", seed_metadata, dry_run=dry_run)
    deposit_id = deposit["id"]
    bucket = deposit.get("links", {}).get("bucket", "")
    edit_url = deposit.get("links", {}).get("html", "")
    reserved_doi = (
        deposit.get("metadata", {}).get("prereserve_doi", {}).get("doi")
        or "(no DOI reserved)"
    )

    ok(f"draft created: id={deposit_id} doi={reserved_doi}")

    # Upload repo tarball if requested
    if include_repo_tarball and tarball is not None:
        announce(f"Uploading repo tarball to deposit {deposit_id}")
        zenodo_upload_file(bucket, token or "", tarball, dry_run=dry_run)

    # Upload extra heavy data files. Each entry in EXTRA_FILES is
    # either a local path, a bare URL, or a {url, filename} dict.
    announce("Uploading heavy data files (EXTRA_FILES)")
    if not extra_files:
        warn(
            "EXTRA_FILES is empty — uncomment / add entries in the "
            "config block at the top of this script to bundle heavy data."
        )
    for entry in extra_files:
        try:
            resolved = _resolve_extra_file(entry, dry_run=dry_run)
        except Exception as exc:
            warn(f"skipping entry {entry!r}: {exc}")
            continue
        if not resolved:
            continue  # already warned (missing local file)
        # `resolved` is a list so one entry (e.g. the manuscript bundle)
        # can yield multiple files — PDF + JATS XML — from a single
        # config block.
        for local_path, cleanup in resolved:
            try:
                zenodo_upload_file(
                    bucket,
                    token or "",
                    local_path,
                    dry_run=dry_run,
                    destination_name=local_path.name,
                )
            finally:
                if cleanup:
                    try:
                        local_path.unlink()
                    except FileNotFoundError:
                        pass

    # Cleanup local tarball (if we created one)
    if tarball is not None and not dry_run and tarball.exists():
        tarball.unlink()
        ok(f"removed local snapshot {tarball.name}")

    # Summary
    announce("Zenodo phase complete")
    print()
    print(f"  Zenodo draft URL:   {edit_url}")
    print(f"  Reserved DOI:       {reserved_doi}")
    print(f"  Deposit ID:         {deposit_id}")
    print()
    print("  Next steps:")
    print("    1. Open the draft in the Zenodo UI to review metadata + files")
    print("    2. Add ORCID IDs, affiliations, related identifiers, etc.")
    print("    3. When ready, click Publish")
    print(
        "    4. After publishing, populate `doi` in FIGURE_PROVENANCE "
        "in scripts/embed_figure_gist_metadata.py and re-run that script"
    )
    print()


def phase_github_release(tag: str, *, dry_run: bool) -> None:
    """Tag HEAD, push the tag, and create a GitHub Release.

    Once the GitHub Release is published, the Zenodo GitHub-archive
    integration (assumed enabled) auto-deposits the repo tarball at
    that tag as a new version in the code record series.

    Pre-conditions checked:
      - working tree is clean (or in dry-run mode)
      - `gh` CLI is authenticated
      - tag doesn't already exist locally (refuse to overwrite)
    """
    announce(f"PHASE 4 — Tag + GitHub Release: {tag}")

    if dry_run:
        ok(f"[dry-run] would run: git tag -a {tag} -m '<auto-generated>'")
        ok(f"[dry-run] would run: git push origin {tag}")
        ok(f"[dry-run] would run: gh release create {tag} --generate-notes")
        ok("[dry-run] Zenodo auto-archive would fire on the release event")
        return

    # Working tree must be clean — refuse to tag on top of dirty state
    status = (
        subprocess.check_output(
            ["git", "status", "--porcelain"],
            cwd=REPO_ROOT,
        )
        .decode()
        .strip()
    )
    if status:
        bail(
            f"working tree not clean — refusing to tag.\n"
            f"  modified: {status.splitlines()[:5]}"
        )

    # Tag must not already exist
    existing = subprocess.run(
        ["git", "rev-parse", "--verify", "--quiet", f"refs/tags/{tag}"],
        cwd=REPO_ROOT,
        capture_output=True,
    )
    if existing.returncode == 0:
        bail(
            f"tag {tag} already exists locally — refusing to overwrite.\n"
            f"  delete it first with `git tag -d {tag}` if intentional."
        )

    # gh must be authed
    gh_auth = subprocess.run(
        ["gh", "auth", "status"],
        cwd=REPO_ROOT,
        capture_output=True,
    )
    if gh_auth.returncode != 0:
        bail("`gh` CLI is not authenticated — run `gh auth login` first.")

    # Tag and push
    subprocess.run(
        ["git", "tag", "-a", tag, "-m", f"Release {tag}"],
        cwd=REPO_ROOT,
        check=True,
    )
    ok(f"tagged {tag}")
    subprocess.run(
        ["git", "push", "origin", tag],
        cwd=REPO_ROOT,
        check=True,
    )
    ok(f"pushed {tag} to origin")

    # Create the GitHub Release with auto-generated notes
    subprocess.run(
        ["gh", "release", "create", tag, "--generate-notes"],
        cwd=REPO_ROOT,
        check=True,
    )
    ok(f"created GitHub Release {tag}")
    print()
    print(
        "  Zenodo GitHub-archive integration should fire within a few "
        "minutes. Visit https://zenodo.org/account/settings/github/ "
        "to confirm, or watch for the new code-record DOI."
    )
    print()


def _print_release_hint() -> None:
    """If --gh-release wasn't passed, remind the operator how to do it."""
    announce("Next step (optional): GitHub Release → Zenodo code-record")
    print()
    print(
        "  To refresh the code-record DOI series, tag a release in this repo.\n"
        "  Zenodo's GitHub-archive integration (must be enabled) auto-deposits.\n"
    )
    print("    git tag -a vX.Y.Z -m 'Release vX.Y.Z'")
    print("    git push origin vX.Y.Z")
    print("    gh release create vX.Y.Z --generate-notes")
    print()
    print("  Or re-run this script with --gh-release vX.Y.Z to do it automatically.")
    print()


def build_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(
        description="Publish accessible-surfaceome to Software Heritage + Zenodo",
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    ap.add_argument(
        "--dry-run",
        action="store_true",
        help="describe what would happen without making API calls",
    )
    ap.add_argument(
        "--skip-zenodo",
        action="store_true",
        help="run SWH phase only (no deposit / draft created)",
    )
    ap.add_argument(
        "--skip-swh",
        action="store_true",
        help="skip Software Heritage submissions; only run audit + Zenodo phases",
    )
    ap.add_argument(
        "--include-repo-tarball",
        action="store_true",
        help=(
            "snapshot the repo at HEAD as a tar.gz and include it in the Zenodo "
            "deposit. OFF by default: assumes GitHub-Zenodo auto-archive handles "
            "code-release deposits in a separate record series. Pass this flag "
            "if you've disabled auto-archive and want one bundled record."
        ),
    )
    ap.add_argument(
        "--gh-release",
        metavar="TAG",
        help=(
            "after the Zenodo phase finishes, tag HEAD as TAG (e.g. v1.2.0), "
            "push the tag, and create a GitHub Release with auto-generated notes. "
            "Triggers the GitHub-Zenodo auto-archive to mint a code-record DOI. "
            "OFF by default — the script prints the commands instead and lets "
            "you decide when to tag."
        ),
    )
    ap.add_argument(
        "--update-figures",
        action="store_true",
        help=(
            "after Phase 1 mints SWHIDs, edit FIGURE_PROVENANCE in "
            "scripts/embed_figure_gist_metadata.py to set the new "
            "swhid for each managed figure's gist, then re-run that "
            "script to refresh the PNG/PDF provenance metadata in "
            "place. No figure pixels are re-rendered. OFF by default "
            "(idempotent — same SWHID = no-op anyway)."
        ),
    )
    return ap
