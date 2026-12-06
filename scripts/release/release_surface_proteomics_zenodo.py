"""Stage, verify, and upload a Zenodo dataset draft for the Surface-Proteomics Compendium.

Publishes the Deliverome Human Cell-Surface Proteomics Compendium as its own
standalone CC0 1.0 Zenodo dataset record (cross-linked to the main atlas record
``10.5281/zenodo.20805383``). Always stops at a **DRAFT** — a human reviews
files, README, and ``publication_date`` on Zenodo and clicks Publish.

Usage (dry-run by default — zero Zenodo writes until ``--execute`` is passed):

    # 1. Stage locally, verify workbook SHA-256 & SHA256SUMS, inspect README.md
    uv run --locked python scripts/release/release_surface_proteomics_zenodo.py --version 1.0.0

    # 2. Rehearse against Zenodo Sandbox (reads ZENODO_SANDBOX_TOKEN)
    uv run --locked python scripts/release/release_surface_proteomics_zenodo.py \\
        --version 1.0.0 --new --sandbox --execute

    # 3. Create the initial v1.0.0 production draft (reads ZENODO_TOKEN)
    uv run --locked python scripts/release/release_surface_proteomics_zenodo.py \\
        --version 1.0.0 --new --execute

    # 4. Subsequent versions (v1.1.0+) under the published concept record ID
    uv run --locked python scripts/release/release_surface_proteomics_zenodo.py \\
        --version 1.1.0 --concept-id <concept_recid> --execute

    # 5. Re-sync files/metadata onto an already-open draft in-place
    uv run --locked python scripts/release/release_surface_proteomics_zenodo.py \\
        --version 1.0.0 --deposit-id <draft_id> --execute
"""

from __future__ import annotations

import argparse
import gzip
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tarfile
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import Any

import httpx

from accessible_surfaceome.env import load_env

_SCRIPT_DIR = str(Path(__file__).resolve().parent)
if _SCRIPT_DIR not in sys.path:
    sys.path.insert(0, _SCRIPT_DIR)

from _surface_proteomics_zenodo_api import (  # noqa: E402, F401  # ty: ignore[import-not-found]
    USER_AGENT,
    ZENODO_API,
    ZENODO_SANDBOX_API,
    DraftSyncResult,
    sync_to_zenodo_draft,
)
from _surface_proteomics_zenodo_docs import (  # noqa: E402, F401  # ty: ignore[import-not-found]
    ATLAS_CODE_CONCEPT_DOI,
    ATLAS_DATA_CONCEPT_DOI,
    COMMITTED_FILES,
    COMPENDIUM_CREATORS,
    EXPLORER_URL,
    FILE_DESCRIPTIONS,
    KEYWORDS,
    MANAGED_FILENAMES,
    META_PREVIEW_NAME,
    PREPRINT_DOI,
    README_NAME,
    RECORD_TITLE,
    RELATED_IDENTIFIERS,
    SHARDS_TARBALL_NAME,
    SUMS_NAME,
    WORKBOOK_NAME,
    WORKBOOK_S3_KEY,
    build_rdm_metadata,
    format_size,
    md5_file,
    render_description_html,
    render_readme,
    sha256_file,
    verify_staged_release,
)

REPO_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_DATA_DIR = REPO_ROOT / "viewer" / "public" / "data" / "surface-proteomics"

# Concept record ID for the Deliverome Human Cell-Surface Proteomics Compendium
# (concept DOI 10.5281/zenodo.24885567). Future versions can omit --concept-id.
CONCEPT_RECID: str | None = "24885567"
SEMVER_RE = re.compile(r"^\d+\.\d+\.\d+(?:[-+][A-Za-z0-9.-]+)?$")


@dataclass(frozen=True)
class StagedRelease:
    """Result of staging and verifying a local release directory."""

    work_dir: Path
    version: str
    publication_date: str
    git_sha: str
    studies: dict[str, Any]
    files: dict[str, Path]
    sha256s: dict[str, str]
    md5s: dict[str, str]
    rdm_metadata: dict[str, Any]


def _head_sha(repo_root: Path = REPO_ROOT) -> str:
    try:
        out = subprocess.check_output(
            ["git", "-C", str(repo_root), "rev-parse", "--short=12", "HEAD"],
            text=True,
            stderr=subprocess.DEVNULL,
        )
        return out.strip()
    except OSError, subprocess.CalledProcessError:
        return "unknown"


def drive_file_id_from_url(url: str) -> str:
    m = re.search(r"/d/([A-Za-z0-9_-]{10,})", url)
    if not m:
        raise ValueError(f"cannot extract Google Drive file ID from {url!r}")
    return m.group(1)


def build_presence_shards_tarball(
    presence_dir: Path,
    out_path: Path,
    *,
    expected_shards: int = 32,
) -> Path:
    """Build a deterministic ``.tar.gz`` of ``presence/00.json..NN.json``."""
    expected_names = [f"{i:02d}.json" for i in range(expected_shards)]
    missing = [n for n in expected_names if not (presence_dir / n).is_file()]
    if missing:
        raise FileNotFoundError(
            f"missing presence shard(s) in {presence_dir}: {', '.join(missing)}"
        )

    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w", format=tarfile.PAX_FORMAT) as tar:
        for name in expected_names:
            raw = (presence_dir / name).read_bytes()
            info = tarfile.TarInfo(f"presence/{name}")
            info.size = len(raw)
            info.mtime = 0
            info.mode = 0o644
            info.uid = 0
            info.gid = 0
            info.uname = ""
            info.gname = ""
            tar.addfile(info, io.BytesIO(raw))

    out_path.parent.mkdir(parents=True, exist_ok=True)
    with out_path.open("wb") as fh:
        with gzip.GzipFile(filename="", mode="wb", fileobj=fh, mtime=0) as gz:
            gz.write(buf.getvalue())
    return out_path


def resolve_workbook(
    *,
    studies: dict[str, Any],
    dest: Path,
    workbook_path: Path | None = None,
    use_s3: bool = True,
    s3_fetcher: Any | None = None,
    http_fetcher: Any | None = None,
) -> str:
    """Obtain ``Deliverome_surface_proteomics_studies.xlsx`` and verify its SHA-256."""
    study_list = studies.get("study_list") or {}
    expected_sha = study_list.get("sha256")
    if not expected_sha:
        raise ValueError(
            "studies.json is missing study_list.sha256; cannot verify workbook"
        )

    if workbook_path is not None:
        if not workbook_path.is_file():
            raise FileNotFoundError(f"workbook not found: {workbook_path}")
        shutil.copy2(workbook_path, dest)
        source_desc = f"local:{workbook_path}"
    elif use_s3 and (s3_fetcher is not None or os.environ.get("S3_BUCKET_PROCESSED")):
        bucket = os.environ.get("S3_BUCKET_PROCESSED", "")
        if s3_fetcher is not None:
            raw = s3_fetcher(bucket, WORKBOOK_S3_KEY)
        else:
            import boto3

            raw = (
                boto3.client("s3")
                .get_object(Bucket=bucket, Key=WORKBOOK_S3_KEY)["Body"]
                .read()
            )
        dest.write_bytes(raw)
        source_desc = f"s3://{bucket}/{WORKBOOK_S3_KEY}"
    else:
        drive_url = study_list.get("url")
        if not drive_url:
            raise ValueError(
                "no --workbook, no S3_BUCKET_PROCESSED, and studies.json has no study_list.url"
            )
        file_id = drive_file_id_from_url(drive_url)
        dl_url = (
            f"https://drive.usercontent.google.com/download"
            f"?id={file_id}&export=download&confirm=t"
        )
        if http_fetcher is not None:
            raw = http_fetcher(dl_url)
        else:
            r = httpx.get(
                dl_url,
                headers={"User-Agent": USER_AGENT},
                follow_redirects=True,
                timeout=300,
            )
            r.raise_for_status()
            raw = r.content
        dest.write_bytes(raw)
        source_desc = f"drive:{file_id}"

    actual_sha = sha256_file(dest)
    if actual_sha != expected_sha:
        dest.unlink(missing_ok=True)
        raise ValueError(
            f"workbook SHA-256 mismatch from {source_desc}: "
            f"got {actual_sha}, expected {expected_sha} (from studies.json). "
            "Rebuild the viewer snapshot or re-sync the workbook before releasing."
        )
    return source_desc


def stage_release(
    *,
    version: str,
    data_dir: Path = DEFAULT_DATA_DIR,
    work_dir: Path | None = None,
    workbook_path: Path | None = None,
    use_s3: bool = True,
    s3_fetcher: Any | None = None,
    http_fetcher: Any | None = None,
    publication_date: str | None = None,
    git_sha: str | None = None,
) -> StagedRelease:
    """Assemble and verify all nine release files into ``work_dir``."""
    if not SEMVER_RE.match(version):
        raise ValueError(f"version must look like X.Y.Z (got {version!r})")

    pub_date = publication_date or date.today().isoformat()
    sha = git_sha or _head_sha()
    out_dir = work_dir or Path(f"/tmp/zenodo_surface_proteomics_{version}")
    out_dir.mkdir(parents=True, exist_ok=True)

    missing_src = [n for n in COMMITTED_FILES if not (data_dir / n).is_file()]
    if missing_src:
        raise FileNotFoundError(
            f"missing source file(s) in {data_dir}: {', '.join(missing_src)}"
        )

    studies = json.loads((data_dir / "studies.json").read_text(encoding="utf-8"))
    n_shards = int(studies.get("n_shards", 32))

    staged: dict[str, Path] = {}
    for name in COMMITTED_FILES:
        dest = out_dir / name
        shutil.copy2(data_dir / name, dest)
        staged[name] = dest

    wb_dest = out_dir / WORKBOOK_NAME
    resolve_workbook(
        studies=studies,
        dest=wb_dest,
        workbook_path=workbook_path,
        use_s3=use_s3,
        s3_fetcher=s3_fetcher,
        http_fetcher=http_fetcher,
    )
    staged[WORKBOOK_NAME] = wb_dest

    tar_dest = out_dir / SHARDS_TARBALL_NAME
    build_presence_shards_tarball(
        data_dir / "presence", tar_dest, expected_shards=n_shards
    )
    staged[SHARDS_TARBALL_NAME] = tar_dest

    data_sizes = {name: p.stat().st_size for name, p in staged.items()}
    data_shas = {name: sha256_file(p) for name, p in staged.items()}

    readme_dest = out_dir / README_NAME
    readme_dest.write_text(
        render_readme(
            version=version,
            publication_date=pub_date,
            git_sha=sha,
            studies=studies,
            file_sizes=data_sizes,
            file_sha256s=data_shas,
        ),
        encoding="utf-8",
    )
    staged[README_NAME] = readme_dest

    all_shas = {name: sha256_file(staged[name]) for name in sorted(staged)}
    sums_dest = out_dir / SUMS_NAME
    sums_dest.write_text(
        "".join(f"{digest}  {name}\n" for name, digest in all_shas.items()),
        encoding="utf-8",
    )
    staged[SUMS_NAME] = sums_dest
    all_shas[SUMS_NAME] = sha256_file(sums_dest)

    rdm_meta = build_rdm_metadata(
        version=version, publication_date=pub_date, studies=studies
    )
    (out_dir / META_PREVIEW_NAME).write_text(
        json.dumps({"metadata": rdm_meta}, indent=2) + "\n",
        encoding="utf-8",
    )

    verify_staged_release(out_dir)
    all_md5s = {name: md5_file(path) for name, path in staged.items()}
    return StagedRelease(
        work_dir=out_dir,
        version=version,
        publication_date=pub_date,
        git_sha=sha,
        studies=studies,
        files=staged,
        sha256s=all_shas,
        md5s=all_md5s,
        rdm_metadata=rdm_meta,
    )


def _parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    ap = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    ap.add_argument(
        "--version", required=True, help="Semantic release version (e.g. 1.0.0)"
    )
    ap.add_argument(
        "--data-dir",
        type=Path,
        default=DEFAULT_DATA_DIR,
        help=f"Built surface-proteomics data directory (default: {DEFAULT_DATA_DIR})",
    )
    ap.add_argument(
        "--work-dir",
        type=Path,
        default=None,
        help="Staging directory (default: /tmp/zenodo_surface_proteomics_<version>)",
    )
    ap.add_argument(
        "--workbook", type=Path, default=None, help="Optional local .xlsx override"
    )
    ap.add_argument(
        "--no-s3",
        action="store_true",
        help="Fetch workbook from Drive URL instead of S3",
    )

    mode = ap.add_mutually_exclusive_group()
    mode.add_argument(
        "--new",
        action="store_true",
        help="Create initial standalone Zenodo draft (v1.0.0)",
    )
    mode.add_argument(
        "--concept-id",
        default=None,
        help="Open new version draft under concept record ID",
    )
    mode.add_argument(
        "--deposit-id",
        default=None,
        help="Re-sync files/metadata onto an open draft ID",
    )

    ap.add_argument(
        "--sandbox",
        action="store_true",
        help="Target sandbox.zenodo.org (ZENODO_SANDBOX_TOKEN)",
    )
    ap.add_argument(
        "--execute",
        action="store_true",
        help="Write to Zenodo (default: local dry-run)",
    )
    return ap.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    load_env()
    args = _parse_args(argv)
    staged = stage_release(
        version=args.version,
        data_dir=args.data_dir,
        work_dir=args.work_dir,
        workbook_path=args.workbook,
        use_s3=not args.no_s3,
    )

    print(
        f"Staged surface-proteomics release v{staged.version} "
        f"(snapshot={staged.studies['snapshot']}, commit={staged.git_sha}) in {staged.work_dir}"
    )
    for name in MANAGED_FILENAMES:
        p = staged.files[name]
        print(
            f"  {name:46s}  {format_size(p.stat().st_size):>10s}  sha256={staged.sha256s[name][:16]}…"
        )
    print(f"  Verified {SUMS_NAME}, {README_NAME}, and workbook SHA-256 parity.")

    if not args.execute:
        print(
            "\nDry-run complete (no Zenodo API calls made). Inspect:\n"
            f"  {staged.work_dir / README_NAME}\n"
            f"  {staged.work_dir / META_PREVIEW_NAME}\n"
            "Re-run with --execute plus --new, --concept-id <id>, or --deposit-id <id> "
            "(and --sandbox first to rehearse)."
        )
        return 0

    concept_id = args.concept_id or (
        None if (args.new or args.deposit_id) else CONCEPT_RECID
    )
    if not (args.new or concept_id or args.deposit_id):
        sys.exit(
            "Error: --execute requires --new (v1.0.0), --concept-id <id>, or --deposit-id <id>."
        )

    token_env = "ZENODO_SANDBOX_TOKEN" if args.sandbox else "ZENODO_TOKEN"
    token = os.environ.get(token_env, "").strip()
    if not token:
        sys.exit(f"Error: {token_env} is not set in the environment.")

    api = ZENODO_SANDBOX_API if args.sandbox else ZENODO_API
    res = sync_to_zenodo_draft(
        staged,
        token=token,
        api=api,
        new_record=args.new,
        concept_recid=concept_id,
        deposit_id=args.deposit_id,
    )

    env_label = "Zenodo SANDBOX" if args.sandbox else "Zenodo PRODUCTION"
    print(f"\nDraft ready on {env_label}:")
    print(f"  Review URL:       {res.html_url}")
    print(f"  Deposition ID:    {res.deposition_id}")
    if res.concept_recid:
        print(f"  Concept record:   {res.concept_recid}")
    if res.prereserved_doi:
        print(f"  Reserved DOI:     {res.prereserved_doi}")
    print(
        f"  Files synced:     {len(res.uploaded)} uploaded, "
        f"{len(res.skipped)} unchanged, {len(res.deleted)} replaced"
    )
    print(
        "\nNext steps:\n"
        "  1. Open the Review URL and inspect files, README, creators, funders, CC0 1.0, and publication_date.\n"
        "  2. Click Publish on Zenodo to mint the permanent DOI.\n"
        "  3. After v1.0.0 is published, record the concept record ID in CONCEPT_RECID "
        "in scripts/release/release_surface_proteomics_zenodo.py."
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
