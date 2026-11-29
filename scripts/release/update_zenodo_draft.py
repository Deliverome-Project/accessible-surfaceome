"""Sync the consolidated TSVs, tarballs, README + description onto a release draft.

Step 2 of the numbered-release procedure (scripts/release/README.md,
"Numbered data release"). ``cut_data_release.py --version X.Y.Z --execute``
opens a DRAFT new version of the data record (concept DOI
10.5281/zenodo.20805383) carrying ``deep_dives_X.Y.Z.tar.gz`` and the
reproducibility-replicate bundle, and prints that draft's deposition id.
The draft inherits every other file, and the description, from the previous
version, so until this script runs it describes the previous release.
After ``build_consolidated_deposit_tsvs.py`` has written the TSVs:

    uv run python scripts/release/update_zenodo_draft.py --deposit-id <id> --dry-run
    uv run python scripts/release/update_zenodo_draft.py --deposit-id <id>

There is no default deposit: ``--deposit-id`` is required for anything that
talks to Zenodo, and the draft's metadata ``version`` must equal the release
version (``--version``, default pyproject.toml). ``--dry-run`` without
``--deposit-id`` renders the README + description into ``--work-dir`` and
runs the document checks with no network calls at all.

Zenodo deposit API used (edit-in-place on an unpublished draft):

  GET  /api/deposit/depositions/{id}              — fetch state + bucket URL
  GET  /api/deposit/depositions/{id}/files        — list files + checksums
  DELETE /api/deposit/depositions/{id}/files/{fid} — delete one file
  PUT  /api/files/{bucket}/{filename}             — upload (S3-style)
  PUT  /api/deposit/depositions/{id}              — patch metadata

The sync is NON-DESTRUCTIVE and checksum-aware, and touches only the files
this script manages (the three TSVs, the replicate tarball,
``figure-source-data_X.Y.Z.tar.gz``, README.md). Both tarballs are built here
from the checkout, deterministically, so syncing from a checkout at the release
commit always produces the same bytes:

  1. Managed files whose content changed (local MD5 != remote checksum)
     are overwritten in place via the bucket PUT. Unchanged ones are skipped.
  2. Files THIS script used to ship but no longer does are deleted ONLY if
     their exact names are listed in RETIRED_FILENAMES.
  3. Every other file on the draft (``deep_dives_X.Y.Z.tar.gz``, uploaded by
     cut_data_release.py) is left untouched and reported as preserved.
     (cut_data_release.py deletes the previous version's inherited
     ``deep_dives_*`` and ``figure-source-data_*`` tarballs when it opens the
     draft.)
  4. Description + title are refreshed only if they differ.

Before any write it checks the draft against ``release_filenames``, the list
the README documents: a documented file that is neither on the draft nor
uploaded by this run is a refusal (the README would describe a file the
record lacks), as is a ``deep_dives*`` or ``figure-source-data*`` tarball for
any other version; any other undocumented file left on the draft is reported
so it can be removed in the Zenodo UI before publishing.

Environment:
  ZENODO_TOKEN — required whenever --deposit-id is given
"""

from __future__ import annotations

import hashlib
import json
import os
import sys
import tomllib
from pathlib import Path

import httpx

from accessible_surfaceome.release import figure_source_data as fsd

_SCRIPT_DIR = str(Path(__file__).resolve().parent)
if _SCRIPT_DIR not in sys.path:
    sys.path.insert(0, _SCRIPT_DIR)

from _update_zenodo_draft_checks import (  # noqa: E402, F401  # ty: ignore[import-not-found]
    _README_FILE_HEADING,
    check_docs_against_manifest,
    check_docs_figure_source,
    check_docs_file_list,
    check_draft_files,
    prefix_of,
)
from _update_zenodo_draft_docs import (  # noqa: E402, F401  # ty: ignore[import-not-found]
    API_BASE,
    BENCH_TSV,
    CONCEPT_DOI,
    DESCRIPTION_NAME,
    GENOME_TSV,
    LICENSING_URL,
    MANIFEST_NAME,
    PRESETS_TSV,
    README_NAME,
    RECORD_TITLE,
    REPLICATES_TARBALL_NAME,
    RETIRED_FILENAMES,
    TSV_FILENAMES,
    VERSIONED_PREFIXES,
    _NUMBER_WORDS,
    _build_readme,
    _description_html,
    _figure_source_section,
    _head_sha,
    _mb,
    _n_data_files_word,
    deep_dive_tarball_name,
    figure_source_tarball_name,
    release_filenames,
)

REPO_ROOT = Path(__file__).resolve().parents[2]
# Matches build_consolidated_deposit_tsvs.py's default --out-dir.
DEFAULT_WORK_DIR = Path("/tmp/zenodo_deposit_consolidated")
PYPROJECT = REPO_ROOT / "pyproject.toml"
# Reproducibility replicates (Supplementary Figure 16): the frozen bundle, tarred
# deterministically so an unchanged bundle re-syncs as "unchanged".
REPLICATES_BUNDLE = REPO_ROOT / "data/processed/deep_dive_concordance_v1"
ZENODO_BASE = "https://zenodo.org/api"


def _md5(path: Path) -> str:
    """Streaming MD5 of a local file — matches Zenodo's stored checksum."""
    h = hashlib.md5()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def _remote_checksum(file_rec: dict) -> str | None:
    """Zenodo file checksum normalized to bare md5 hex.

    The deposit /files listing returns plain hex; the newer records API
    returns ``md5:<hex>``. Strip the optional algorithm prefix so a direct
    string compare against :func:`_md5` works either way."""
    c = file_rec.get("checksum")
    if not c:
        return None
    return c.split(":", 1)[1] if ":" in c else c


def _pyproject_version() -> str:
    return tomllib.loads(PYPROJECT.read_text())["project"]["version"]


def _build_replicates_tarball(work_dir: Path) -> Path:
    """Shared deterministic builder (record_history.zenodo) — one implementation."""
    from accessible_surfaceome.cloud.record_history.zenodo import (
        build_replicates_tarball,
    )

    return build_replicates_tarball(REPLICATES_BUNDLE, work_dir)


def _build_figure_source_tarball(work_dir: Path, version: str) -> Path:
    """Every figure's source table + the canonical inputs, from this checkout."""
    return fsd.build_figure_source_tarball(work_dir, version)


def _render_docs(work_dir: Path, version: str) -> tuple[Path, str]:
    """Write README.md + description.html into ``work_dir``; return (readme path, description)."""
    work_dir.mkdir(parents=True, exist_ok=True)
    readme_path = work_dir / README_NAME
    readme_path.write_text(_build_readme(version))
    description = _description_html(version)
    (work_dir / DESCRIPTION_NAME).write_text(description + "\n")
    print(f"→ wrote {readme_path} and {work_dir / DESCRIPTION_NAME}")
    return readme_path, description


def main(argv: list[str] | None = None) -> int:
    import argparse

    ap = argparse.ArgumentParser(
        description=(
            "Non-destructively sync the consolidated TSVs, the replicate and "
            "figure-source-data tarballs, README and description onto a release draft opened by "
            "cut_data_release.py. Only the files it manages are touched; "
            "deep_dives_X.Y.Z.tar.gz (uploaded by cut_data_release.py) is preserved."
        )
    )
    ap.add_argument(
        "--replicates-only",
        action="store_true",
        help="sync ONLY the reproducibility-replicate tarball + the "
        "README / description that document it; leave the TSVs "
        "and the figure-source-data tarball untouched",
    )
    ap.add_argument(
        "--deposit-id",
        help="Zenodo deposition to sync: the draft id cut_data_release.py "
        "prints when it opens a new version. Required except with "
        "--dry-run, where omitting it renders the README + "
        "description and runs the document checks offline.",
    )
    ap.add_argument(
        "--version",
        dest="release_version",
        default=None,
        help="release version the README describes and the draft must "
        "carry (default: pyproject.toml's version)",
    )
    ap.add_argument(
        "--work-dir",
        type=Path,
        default=DEFAULT_WORK_DIR,
        help="where the built TSVs + deposit_manifest.json are read from and "
        "README.md / description.html / the replicate and "
        "figure-source-data tarballs are written (default: %(default)s, build_consolidated_deposit_tsvs.py's "
        "default --out-dir)",
    )
    ap.add_argument(
        "--dry-run",
        action="store_true",
        help="print the sync plan; issue no PUT / DELETE / metadata write",
    )
    args = ap.parse_args(argv)
    deposit_id = args.deposit_id
    version = args.release_version or _pyproject_version()
    work_dir: Path = args.work_dir

    if not deposit_id and not args.dry_run:
        print(
            "--deposit-id is required (the draft id cut_data_release.py printed); "
            "there is deliberately no default deposit",
            file=sys.stderr,
        )
        return 1

    include_tsvs = not args.replicates_only

    readme_path, description = _render_docs(work_dir, version)
    readme = readme_path.read_text()
    problems = check_docs_file_list(readme, description, version)

    tsv_paths = [work_dir / n for n in TSV_FILENAMES]
    manifest_path = work_dir / MANIFEST_NAME
    if include_tsvs:
        missing = [p for p in tsv_paths if not p.exists()]
        if not manifest_path.exists():
            missing.append(manifest_path)
        if missing:
            msg = (
                "missing: "
                + ", ".join(str(p) for p in missing)
                + " — run scripts/release/build_consolidated_deposit_tsvs.py "
                f"--out-dir {work_dir} first"
            )
            if deposit_id:
                print(msg, file=sys.stderr)
                return 1
            print(f"→ [dry-run] {msg}; skipped the row-count check")
        else:
            problems = check_docs_against_manifest(
                readme,
                description,
                json.loads(manifest_path.read_text()),
                version,
            )
    if problems:
        print(
            "README / description disagree with the release — fix the text before "
            "syncing:\n  - " + "\n  - ".join(problems),
            file=sys.stderr,
        )
        return 1
    print(f"→ README / description checks passed for release {version}")

    if not deposit_id:
        fig = _build_figure_source_tarball(work_dir, version)
        print(f"→ built {fig} ({_mb(fig.stat().st_size)}) for review")
        print(
            "→ [dry-run] no --deposit-id: rendered + checked the docs only; "
            "no Zenodo calls made"
        )
        return 0

    token = os.environ.get("ZENODO_TOKEN")
    if not token:
        print("ZENODO_TOKEN env var required", file=sys.stderr)
        return 1
    auth = {"Authorization": f"Bearer {token}"}

    managed: list[Path] = [_build_replicates_tarball(work_dir)]
    if include_tsvs:
        managed.append(_build_figure_source_tarball(work_dir, version))
    for p in managed:
        print(f"→ built {p} ({_mb(p.stat().st_size)})")
    if include_tsvs:
        managed.extend(tsv_paths)
    managed.append(readme_path)

    with httpx.Client(timeout=900.0, headers=auth) as client:
        # 1. Fetch deposit state + bucket URL.
        r = client.get(f"{ZENODO_BASE}/deposit/depositions/{deposit_id}")
        r.raise_for_status()
        dep = r.json()
        state = dep.get("state")
        if state != "unsubmitted":
            print(
                f"⚠ deposit state is '{state}', not 'unsubmitted' — refusing "
                f"to modify a published / submitted deposit",
                file=sys.stderr,
            )
            return 1
        # The draft cut_data_release.py opens carries the release version;
        # syncing files for one release into a draft for another is the
        # mistake this catches (1.0.0 itself went out with no version set).
        draft_version = dep["metadata"].get("version")
        if draft_version != version:
            print(
                f"⚠ draft version is {draft_version!r} but this sync is for "
                f"{version!r} — refusing; cut the release with "
                "cut_data_release.py first",
                file=sys.stderr,
            )
            return 1
        bucket = dep["links"].get("bucket")
        if not bucket:
            print(
                "⚠ no bucket URL on deposit — older deposit API form?",
                file=sys.stderr,
            )
            return 1
        print(
            f"→ deposit {deposit_id} state=draft version={version} bucket={bucket}"
            + ("  [DRY RUN]" if args.dry_run else "")
        )

        r = client.get(f"{ZENODO_BASE}/deposit/depositions/{deposit_id}/files")
        r.raise_for_status()
        existing = {f["filename"]: f for f in r.json()}
        managed_names = {p.name for p in managed}

        # 2. The draft must end up holding exactly what the README documents.
        if include_tsvs:
            file_problems, undocumented = check_draft_files(
                set(existing), managed_names, version
            )
            if file_problems:
                print(
                    "draft files disagree with the README — refusing:\n  - "
                    + "\n  - ".join(file_problems),
                    file=sys.stderr,
                )
                return 1
            if undocumented:
                print(
                    f"⚠ {len(undocumented)} file(s) on the draft have no README section "
                    f"(inherited from an earlier version?): {', '.join(undocumented)} — "
                    "delete them in the Zenodo UI before publishing, or add them to "
                    "release_filenames + the README"
                )

        # 3a. Retire only this script's own obsolete outputs (name-scoped),
        # and only when syncing the TSVs.
        if include_tsvs:
            for name in RETIRED_FILENAMES:
                f = existing.get(name)
                if not f:
                    continue
                if args.dry_run:
                    print(f"  [dry-run] would retire {name}")
                    continue
                dr = client.delete(
                    f"{ZENODO_BASE}/deposit/depositions/{deposit_id}/files/{f['id']}"
                )
                if dr.status_code not in (204, 200):
                    print(
                        f"  ⚠ retire failed {name}: {dr.status_code} {dr.text[:200]}",
                        file=sys.stderr,
                    )
                    return 1
                print(f"  ✓ retired {name}")

        # 3b. Overwrite changed / new managed files; skip unchanged by MD5.
        uploaded = skipped = 0
        for p in managed:
            local_md5 = _md5(p)
            remote = existing.get(p.name)
            if remote is not None and _remote_checksum(remote) == local_md5:
                print(f"  = unchanged, skipped {p.name}")
                skipped += 1
                continue
            if args.dry_run:
                print(f"  [dry-run] would {'update' if remote else 'create'} {p.name}")
                continue
            data = p.read_bytes()
            ur = client.put(f"{bucket}/{p.name}", content=data)
            if ur.status_code not in (200, 201):
                print(
                    f"  ⚠ upload failed {p.name}: {ur.status_code} {ur.text[:200]}",
                    file=sys.stderr,
                )
                return 1
            verb = "updated" if remote is not None else "created"
            print(f"  ✓ {verb} {p.name} ({len(data) / 1024**2:.2f} MB)")
            uploaded += 1

        # 3c. Everything else on the deposit is preserved untouched.
        preserved = sorted(set(existing) - managed_names - set(RETIRED_FILENAMES))
        if preserved:
            print(
                f"→ preserved {len(preserved)} unmanaged file(s): "
                f"{', '.join(preserved)}"
            )
        print(
            f"→ file sync: {uploaded} uploaded, {skipped} unchanged, "
            f"{len(preserved)} preserved"
        )

        # 4. Update description + title, only if they actually differ.
        metadata = dep["metadata"]
        if (
            metadata.get("title") == RECORD_TITLE
            and metadata.get("description") == description
        ):
            print("→ metadata already current — skipped")
        elif args.dry_run:
            print("  [dry-run] would update description + title")
        else:
            metadata["title"] = RECORD_TITLE
            metadata["description"] = description
            mr = client.put(
                f"{ZENODO_BASE}/deposit/depositions/{deposit_id}",
                json={"metadata": metadata},
                headers={**auth, "Content-Type": "application/json"},
            )
            if mr.status_code not in (200, 201):
                print(
                    f"  ⚠ metadata update failed: {mr.status_code} {mr.text[:500]}",
                    file=sys.stderr,
                )
                return 1
            print("→ description + title updated")

    print(f"\n✓ Draft {deposit_id} {'plan (dry-run)' if args.dry_run else 'updated'}.")
    print(f"  https://zenodo.org/deposit/{deposit_id}")
    if not args.dry_run:
        print(
            "  Next: review the draft and click Publish, then\n"
            f"    uv run python scripts/release/cut_data_release.py --set-doi {version} "
            "10.5281/zenodo.<version-record-id>\n"
            f"    gh release create v{version} --generate-notes"
        )
    return 0


if __name__ == "__main__":
    sys.exit(main())
