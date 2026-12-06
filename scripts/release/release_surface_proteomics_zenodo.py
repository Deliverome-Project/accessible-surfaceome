"""Stage, verify, and upload a Zenodo dataset draft for the Surface-Proteomics Compendium.

Publishes the Deliverome Human Cell-Surface Proteomics Compendium as its own
standalone CC0 1.0 Zenodo dataset record (separate from the main LLM surfaceome
atlas record ``10.5281/zenodo.20805383``, and cross-linked to it via
``related_identifiers``).

Every release bundle holds nine checksum-verified files:

1. ``Deliverome_surface_proteomics_studies.xlsx`` — full curated workbook
   (Read me, Studies summary, and one tab per dataset with reported + canonical
   UniProt accessions); hard-verified against ``studies.json["study_list"]["sha256"]``.
2. ``surface_proteomics_datasets.tsv`` — per-dataset metadata, screening metrics,
   and raw-data audit flags.
3. ``surface_proteomics_matrix.tsv`` — protein × dataset presence matrix with
   unique counted-publication totals.
4. ``surface_proteomics_methods.tsv`` — experimental-method and filtering audit.
5. ``studies.json`` — structured compendium index (snapshot, arms, histograms,
   surface-preference metadata, workbook SHA-256).
6. ``methods.json`` — structured method audit.
7. ``surface_proteomics_presence_shards.tar.gz`` — deterministic archive of the
   32 sharded presence/quantification/surface-preference JSONs (``presence/00.json``
   through ``presence/31.json``).
8. ``README.md`` — auto-generated release documentation (snapshot, counts,
   file table with sizes and SHA-256s, verification, citation, licensing).
9. ``SHA256SUMS`` — ``sha256sum -c`` checksum manifest of files 1–8.

This script **always stops at a DRAFT** — publishing on Zenodo is irreversible,
so a human reviews the files, README, and ``publication_date`` in the Zenodo UI
and clicks Publish.

Usage (dry-run by default — zero Zenodo writes until ``--execute`` is passed):

    # 1. Stage locally, verify workbook SHA-256 & SHA256SUMS, inspect README.md
    uv run --locked python scripts/release/release_surface_proteomics_zenodo.py \\
        --version 1.0.0

    # 2. Rehearse against Zenodo Sandbox first (uses ZENODO_SANDBOX_TOKEN)
    uv run --locked python scripts/release/release_surface_proteomics_zenodo.py \\
        --version 1.0.0 --new --sandbox --execute

    # 3. Create the initial v1.0.0 production draft (uses ZENODO_TOKEN)
    uv run --locked python scripts/release/release_surface_proteomics_zenodo.py \\
        --version 1.0.0 --new --execute

    # 4. Subsequent versions (v1.1.0+) under the published concept record ID
    uv run --locked python scripts/release/release_surface_proteomics_zenodo.py \\
        --version 1.1.0 --concept-id <concept_recid> --execute

    # 5. Re-sync files/metadata onto an already-open draft in-place
    uv run --locked python scripts/release/release_surface_proteomics_zenodo.py \\
        --version 1.0.0 --deposit-id <draft_id> --execute

Environment:
  ZENODO_TOKEN          Required for production ``--execute``
  ZENODO_SANDBOX_TOKEN  Required for ``--sandbox --execute``
  S3_BUCKET_PROCESSED   Optional; if set (and ``--workbook`` omitted), fetches
                        the workbook from S3 before falling back to Drive URL
"""

from __future__ import annotations

import argparse
import gzip
import hashlib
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
from html import escape as html_escape
from pathlib import Path
from typing import Any

import httpx

from accessible_surfaceome.cloud.record_history.zenodo import (
    DATA_LICENSE,
    FUNDERS,
)
from accessible_surfaceome.env import load_env

REPO_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_DATA_DIR = REPO_ROOT / "viewer" / "public" / "data" / "surface-proteomics"

ZENODO_API = "https://zenodo.org/api"
ZENODO_SANDBOX_API = "https://sandbox.zenodo.org/api"
USER_AGENT = "accessible-surfaceome surface-proteomics release (becca@deliverome.org)"

# Set this once v1.0.0 is published on Zenodo so future runs can omit --concept-id.
CONCEPT_RECID: str | None = None

RECORD_TITLE = "Deliverome Human Cell-Surface Proteomics Compendium"
WORKBOOK_NAME = "Deliverome_surface_proteomics_studies.xlsx"
WORKBOOK_S3_KEY = (
    "sprint3/s3e8-cross-method-surfaceome/study-list/"
    "Deliverome_surface_proteomics_studies.xlsx"
)
SHARDS_TARBALL_NAME = "surface_proteomics_presence_shards.tar.gz"
README_NAME = "README.md"
SUMS_NAME = "SHA256SUMS"
META_PREVIEW_NAME = "zenodo_rdm_metadata.json"

ATLAS_DATA_CONCEPT_DOI = "10.5281/zenodo.20805383"
ATLAS_CODE_CONCEPT_DOI = "10.5281/zenodo.22116981"
PREPRINT_DOI = "10.64898/2026.10.18.759859"
EXPLORER_URL = "https://surfaceome.deliverome.org/surface-proteomics/"

COMMITTED_FILES: tuple[str, ...] = (
    "surface_proteomics_datasets.tsv",
    "surface_proteomics_matrix.tsv",
    "surface_proteomics_methods.tsv",
    "studies.json",
    "methods.json",
)

MANAGED_FILENAMES: tuple[str, ...] = (
    WORKBOOK_NAME,
    *COMMITTED_FILES,
    SHARDS_TARBALL_NAME,
    README_NAME,
    SUMS_NAME,
)

# Creators in InvenioRDM shape (matching CITATION.cff preferred-citation authors).
COMPENDIUM_CREATORS: list[dict[str, Any]] = [
    {
        "person_or_org": {
            "type": "personal",
            "given_name": "Rebecca J.",
            "family_name": "Carlson",
            "identifiers": [
                {"scheme": "orcid", "identifier": "0000-0002-5423-9717"},
            ],
        },
        "affiliations": [{"name": "Deliverome Bio, Inc."}],
    },
    {
        "person_or_org": {
            "type": "personal",
            "given_name": "L. Robert",
            "family_name": "Hollingsworth",
            "identifiers": [
                {"scheme": "orcid", "identifier": "0000-0002-4130-3580"},
            ],
        },
        "affiliations": [{"name": "Deliverome Bio, Inc."}],
    },
]

KEYWORDS: tuple[str, ...] = (
    "surfaceome",
    "cell surface proteomics",
    "mass spectrometry",
    "plasma membrane",
    "cell surface capture",
    "biotinylation",
    "membrane proteomics",
    "human proteome",
)

RELATED_IDENTIFIERS: list[dict[str, Any]] = [
    {
        "identifier": ATLAS_DATA_CONCEPT_DOI,
        "scheme": "doi",
        "relation_type": {"id": "issupplementto"},
        "resource_type": {"id": "dataset"},
    },
    {
        "identifier": ATLAS_CODE_CONCEPT_DOI,
        "scheme": "doi",
        "relation_type": {"id": "isderivedfrom"},
        "resource_type": {"id": "software"},
    },
    {
        "identifier": PREPRINT_DOI,
        "scheme": "doi",
        "relation_type": {"id": "issupplementto"},
        "resource_type": {"id": "publication-preprint"},
    },
    {
        "identifier": EXPLORER_URL,
        "scheme": "url",
        "relation_type": {"id": "isdocumentedby"},
        "resource_type": {"id": "other"},
    },
]

FILE_DESCRIPTIONS: dict[str, str] = {
    WORKBOOK_NAME: (
        "Curated multi-tab Excel workbook (Read me, Studies summary, and one tab per "
        "dataset with canonical UniProt accessions in Column A, reported source "
        "accessions in Column B, and per-sample measurements)."
    ),
    "surface_proteomics_datasets.tsv": (
        "One row per audited dataset arm with publication metadata, labeling chemistry, "
        "cell/tissue group, protein count, surface-reference overlap, rank-based AUROC, "
        "review status, and raw-data availability."
    ),
    "surface_proteomics_matrix.tsv": (
        "Canonical UniProt accession × dataset detection matrix across the compendium, "
        "including 5-database surfaceome votes, deep-dive tier, and unique counted "
        "publication count (`n_counted_publications`)."
    ),
    "surface_proteomics_methods.tsv": (
        "Structured audit of experimental labeling methods, source table filters, "
        "and membrane-integrity/chemistry classifications for each study."
    ),
    "studies.json": (
        "Complete machine-readable compendium index powering the web explorer "
        "(snapshot identifiers, arm records, unique-publication detection histograms, "
        "surface-preference reference stats, URL aliases, and workbook SHA-256)."
    ),
    "methods.json": (
        "Structured JSON version of the per-study experimental method audit."
    ),
    SHARDS_TARBALL_NAME: (
        "Deterministic gzipped tar archive of the 32 sharded presence JSONs "
        "(`presence/00.json`–`31.json`) carrying per-protein dataset hits, per-line "
        "hits, quantitative percentiles, and surface-vs-background preference scores."
    ),
    README_NAME: (
        "Release overview, snapshot provenance, schema summary, file checksums, "
        "and verification/citation instructions."
    ),
    SUMS_NAME: (
        "SHA-256 checksums for verifying every deposited file (`sha256sum -c SHA256SUMS`)."
    ),
}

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


@dataclass(frozen=True)
class DraftSyncResult:
    """Summary returned after creating or updating a Zenodo draft."""

    deposition_id: str
    html_url: str
    prereserved_doi: str | None
    concept_recid: str | None
    uploaded: tuple[str, ...]
    skipped: tuple[str, ...]
    deleted: tuple[str, ...]


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def md5_file(path: Path) -> str:
    h = hashlib.md5()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def _format_size(n_bytes: int) -> str:
    if n_bytes >= 1 << 20:
        return f"{n_bytes / (1 << 20):.2f} MiB"
    if n_bytes >= 1 << 10:
        return f"{n_bytes / (1 << 10):.1f} KiB"
    return f"{n_bytes} B"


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
    """Build a deterministic ``.tar.gz`` of ``presence/00.json..NN.json``.

    Sorted members, zeroed mtime/uid/gid, fixed mode 0644, and gzip mtime 0 so
    identical shards produce byte-identical archives on every run.
    """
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
        with gzip.GzipFile(
            filename="",
            mode="wb",
            fileobj=fh,
            mtime=0,
        ) as gz:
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
    """Obtain ``Deliverome_surface_proteomics_studies.xlsx`` and verify its SHA-256.

    Resolution order:
      1. Explicit ``workbook_path`` on local disk.
      2. S3 ``processed://sprint3/s3e8-cross-method-surfaceome/study-list/...``
         when ``use_s3=True`` and ``S3_BUCKET_PROCESSED`` is configured.
      3. Public Google Drive URL recorded in ``studies["study_list"]["url"]``.

    Raises ``ValueError`` if the obtained workbook's SHA-256 does not match
    ``studies["study_list"]["sha256"]``.
    """
    study_list = studies.get("study_list") or {}
    expected_sha = study_list.get("sha256")
    if not expected_sha:
        raise ValueError(
            "studies.json is missing study_list.sha256; cannot verify workbook"
        )

    source_desc: str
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


def render_readme(
    *,
    version: str,
    publication_date: str,
    git_sha: str,
    studies: dict[str, Any],
    file_sizes: dict[str, int],
    file_sha256s: dict[str, str],
) -> str:
    """Render ``README.md`` for the Zenodo deposit directly from ``studies.json``."""
    snapshot = studies["snapshot"]
    perturbed = studies.get("perturbed_snapshot") or "none"
    n_arms = studies["n_arms"]
    n_pubs = studies["n_publications"]
    n_adm_arms = studies["n_admitted_arms"]
    n_adm_pubs = studies["n_admitted_publications"]
    n_acc = studies["n_accessions"]
    n_acc_adm = studies["n_accessions_admitted"]
    pref = studies.get("surface_preference") or {}
    n_scored = pref.get("n_scored")
    pref_auroc = pref.get("auroc_canonical_vs_low_or_not")

    lines = [
        f"# {RECORD_TITLE} (v{version})",
        "",
        f"- **Version:** `{version}`",
        f"- **Release date:** `{publication_date}`",
        f"- **Compendium snapshot:** `{snapshot}` (perturbed arms: `{perturbed}`)",
        f"- **Source commit (`accessible-surfaceome`):** `{git_sha}`",
        f"- **Interactive explorer:** {EXPLORER_URL}",
        "- **License:** CC0 1.0 Universal (Public Domain Dedication)",
        "",
        "## Overview",
        "",
        (
            "A curated, uniformly re-mapped compendium of published human cell-surface "
            "proteomics datasets built as part of the Deliverome Accessible Surfaceome "
            "project. Every study's reported UniProt accessions are mapped to canonical "
            "human UniProt entries via HGNC identifiers (preserving the reported source "
            "accession(s) alongside canonical accessions in the curated workbook), "
            "audited for labeling chemistry and membrane integrity, and screened for "
            "surface enrichment."
        ),
        "",
        "### Snapshot summary",
        "",
        f"- **Audited datasets:** {n_arms:,} dataset arms across {n_pubs:,} publications",
        (
            f"- **Counted intact-cell datasets:** {n_adm_arms:,} core/provisional arms "
            f"across **{n_adm_pubs:,} unique counted publications**"
        ),
        (
            f"- **Proteins detected:** {n_acc:,} canonical accessions overall "
            f"({n_acc_adm:,} detected in at least one counted publication)"
        ),
    ]
    if n_scored is not None and pref_auroc is not None:
        if isinstance(pref_auroc, dict):
            parts: list[str] = []
            if "vs_procan" in pref_auroc and pref_auroc["vs_procan"] is not None:
                parts.append(
                    f"{float(pref_auroc['vs_procan']):.3f} vs. ProCan whole proteome"
                )
            if "vs_membrane" in pref_auroc and pref_auroc["vs_membrane"] is not None:
                parts.append(
                    f"{float(pref_auroc['vs_membrane']):.3f} vs. membrane fractions"
                )
            auroc_str = ", ".join(parts)
        else:
            auroc_str = f"{float(pref_auroc):.3f}"
        if auroc_str:
            lines.append(
                f"- **Quantitative surface preference:** scored for {n_scored:,} proteins "
                f"(AUROC {auroc_str}, separating Canonical vs. Low/Not surface)"
            )

    lines.extend(
        [
            "",
            "Per-protein detection counts (`n_counted_publications` in "
            "`surface_proteomics_matrix.tsv`, and `counted_detection_hist` in "
            "`studies.json`) count **unique counted publications** so multi-arm papers "
            "count once per protein.",
            "",
            "## Files",
            "",
            "| File | Size | SHA-256 | Description |",
            "|---|---|---|---|",
        ]
    )
    for name in MANAGED_FILENAMES:
        if name == README_NAME:
            size_str = "generated"
            sha_str = "see `SHA256SUMS`"
        elif name == SUMS_NAME:
            size_str = "generated"
            sha_str = "checksum manifest"
        else:
            size_str = _format_size(file_sizes[name])
            sha_str = f"`{file_sha256s[name][:16]}…`"
        lines.append(
            f"| `{name}` | {size_str} | {sha_str} | {FILE_DESCRIPTIONS[name]} |"
        )

    lines.extend(
        [
            "",
            "## Verifying integrity",
            "",
            "```bash",
            "sha256sum -c SHA256SUMS",
            "```",
            "",
            "## Related resources",
            "",
            f"- Interactive surface-proteomics explorer: {EXPLORER_URL}",
            f"- Companion LLM-curated surfaceome atlas data (CC0 1.0): https://doi.org/{ATLAS_DATA_CONCEPT_DOI}",
            f"- Pipeline and viewer software archive (MIT): https://doi.org/{ATLAS_CODE_CONCEPT_DOI}",
            f"- Preprint: Carlson, R. J., Hollingsworth, L. R., & Smallegan, M. J. (2026). "
            f"*The accessible human surfaceome.* bioRxiv. https://doi.org/{PREPRINT_DOI}",
            "",
            "## Funding",
            "",
            "Supported by Anthropic (ROR 056y0v115), Radial (ROR 050rbg919), and "
            "Renaissance Philanthropy. Deliverome Bio received API credits through "
            "the Claude AI for Science program for this project.",
            "",
        ]
    )
    return "\n".join(lines)


def render_description_html(
    *,
    version: str,
    studies: dict[str, Any],
) -> str:
    """Render Zenodo HTML description from ``studies.json``."""
    snapshot = html_escape(str(studies["snapshot"]))
    perturbed = html_escape(str(studies.get("perturbed_snapshot") or "none"))
    n_arms = studies["n_arms"]
    n_pubs = studies["n_publications"]
    n_adm_arms = studies["n_admitted_arms"]
    n_adm_pubs = studies["n_admitted_publications"]
    n_acc = studies["n_accessions"]
    n_acc_adm = studies["n_accessions_admitted"]

    return (
        f"<p>A curated, uniformly re-mapped compendium of published human cell-surface "
        f'proteomics studies behind <a href="{EXPLORER_URL}">surfaceome.deliverome.org/surface-proteomics/</a> '
        f"(release v{html_escape(version)}, snapshot <code>{snapshot}</code>, perturbed snapshot "
        f"<code>{perturbed}</code>).</p>"
        f"<p>This release spans <strong>{n_arms:,} audited dataset arms across {n_pubs:,} publications</strong> "
        f"(<strong>{n_adm_arms:,} counted intact-cell datasets across {n_adm_pubs:,} unique counted "
        f"publications</strong>), covering {n_acc:,} canonical human UniProt accessions ({n_acc_adm:,} "
        f"detected in at least one counted publication). Per-protein consensus counts aggregate by "
        f"unique counted publications so multi-arm studies count once per protein.</p>"
        f"<p>Contents: the full multi-tab curated workbook (<code>{WORKBOOK_NAME}</code>, preserving "
        f"reported source accessions alongside canonical UniProt accessions), summary tables "
        f"(<code>surface_proteomics_datasets.tsv</code>, <code>surface_proteomics_matrix.tsv</code>, "
        f"<code>surface_proteomics_methods.tsv</code>), structured JSON indexes "
        f"(<code>studies.json</code>, <code>methods.json</code>), a deterministic tarball of the "
        f"32 presence/quantification shards (<code>{SHARDS_TARBALL_NAME}</code>), "
        f"<code>README.md</code>, and <code>SHA256SUMS</code>.</p>"
        f"<p>Companion resources: LLM-curated accessible surfaceome atlas data at "
        f'<a href="https://doi.org/{ATLAS_DATA_CONCEPT_DOI}">{ATLAS_DATA_CONCEPT_DOI}</a> (CC0 1.0), '
        f"code and viewer archive at "
        f'<a href="https://doi.org/{ATLAS_CODE_CONCEPT_DOI}">{ATLAS_CODE_CONCEPT_DOI}</a> (MIT), and '
        f'preprint at <a href="https://doi.org/{PREPRINT_DOI}">{PREPRINT_DOI}</a>.</p>'
        f"<p>Supported by Anthropic (ROR 056y0v115), Radial (ROR 050rbg919), and Renaissance Philanthropy. "
        f"Deliverome Bio received API credits through the Claude AI for Science program for this project.</p>"
    )


def build_rdm_metadata(
    *,
    version: str,
    publication_date: str,
    studies: dict[str, Any],
) -> dict[str, Any]:
    """Build the InvenioRDM ``metadata`` block for Zenodo ``PUT /api/records/{id}/draft``."""
    return {
        "resource_type": {"id": "dataset"},
        "title": RECORD_TITLE,
        "version": version,
        "publication_date": publication_date,
        "creators": COMPENDIUM_CREATORS,
        "description": render_description_html(version=version, studies=studies),
        "rights": [{"id": DATA_LICENSE}],
        "funding": FUNDERS,
        "languages": [{"id": "eng"}],
        "subjects": [{"subject": kw} for kw in KEYWORDS],
        "related_identifiers": RELATED_IDENTIFIERS,
    }


def verify_staged_release(work_dir: Path) -> dict[str, str]:
    """Verify ``SHA256SUMS``, every managed file, and README documentation coverage."""
    sums_path = work_dir / SUMS_NAME
    if not sums_path.is_file():
        raise FileNotFoundError(f"missing {sums_path}")

    recorded: dict[str, str] = {}
    problems: list[str] = []
    for line in sums_path.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        digest, name = line.split(None, 1)
        name = name.strip()
        target = work_dir / name
        if not target.is_file():
            problems.append(f"missing file listed in {SUMS_NAME}: {name}")
        elif sha256_file(target) != digest:
            problems.append(f"SHA-256 mismatch for {name}")
        recorded[name] = digest

    expected_in_sums = sorted(n for n in MANAGED_FILENAMES if n != SUMS_NAME)
    if sorted(recorded) != expected_in_sums:
        problems.append(
            f"{SUMS_NAME} entries {sorted(recorded)} != expected {expected_in_sums}"
        )

    readme_text = (work_dir / README_NAME).read_text(encoding="utf-8")
    for name in MANAGED_FILENAMES:
        if f"`{name}`" not in readme_text:
            problems.append(f"{README_NAME} does not document `{name}`")

    studies = json.loads((work_dir / "studies.json").read_text(encoding="utf-8"))
    expected_wb_sha = (studies.get("study_list") or {}).get("sha256")
    if expected_wb_sha and recorded.get(WORKBOOK_NAME) != expected_wb_sha:
        problems.append(
            f"{WORKBOOK_NAME} SHA-256 ({recorded.get(WORKBOOK_NAME)}) != "
            f"studies.json study_list.sha256 ({expected_wb_sha})"
        )

    if problems:
        raise ValueError(
            "staged release verification failed:\n  - " + "\n  - ".join(problems)
        )
    return recorded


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

    # 1. Copy committed TSVs and JSONs.
    staged: dict[str, Path] = {}
    for name in COMMITTED_FILES:
        dest = out_dir / name
        shutil.copy2(data_dir / name, dest)
        staged[name] = dest

    # 2. Fetch and SHA-256-verify the Excel workbook.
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

    # 3. Build deterministic presence-shards tarball.
    tar_dest = out_dir / SHARDS_TARBALL_NAME
    build_presence_shards_tarball(
        data_dir / "presence",
        tar_dest,
        expected_shards=n_shards,
    )
    staged[SHARDS_TARBALL_NAME] = tar_dest

    # Compute sizes + SHA-256s for the 7 data files so README.md embeds them.
    data_sizes = {name: p.stat().st_size for name, p in staged.items()}
    data_shas = {name: sha256_file(p) for name, p in staged.items()}

    # 4. Write README.md.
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

    # 5. Write SHA256SUMS covering files 1–8.
    all_shas = {name: sha256_file(staged[name]) for name in sorted(staged)}
    sums_dest = out_dir / SUMS_NAME
    sums_dest.write_text(
        "".join(f"{digest}  {name}\n" for name, digest in all_shas.items()),
        encoding="utf-8",
    )
    staged[SUMS_NAME] = sums_dest
    all_shas[SUMS_NAME] = sha256_file(sums_dest)

    # 6. Build and save an inspection copy of the RDM metadata (not uploaded as a file).
    rdm_meta = build_rdm_metadata(
        version=version,
        publication_date=pub_date,
        studies=studies,
    )
    (out_dir / META_PREVIEW_NAME).write_text(
        json.dumps({"metadata": rdm_meta}, indent=2) + "\n",
        encoding="utf-8",
    )

    # 7. Run self-verification before returning.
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


def _open_or_locate_draft(
    http: httpx.Client,
    *,
    api: str,
    headers: dict[str, str],
    new_record: bool,
    concept_recid: str | None,
    deposit_id: str | None,
) -> dict[str, Any]:
    """Create a brand-new draft, cut a new version draft, or load an existing draft."""
    if new_record:
        r = http.post(f"{api}/deposit/depositions", headers=headers, json={})
        r.raise_for_status()
        return r.json()

    if concept_recid:
        latest = http.get(
            f"{api}/records/{concept_recid}/versions/latest",
            follow_redirects=True,
        )
        latest.raise_for_status()
        latest_id = latest.json()["id"]
        nv = http.post(
            f"{api}/deposit/depositions/{latest_id}/actions/newversion",
            headers=headers,
        )
        if nv.status_code == 400:
            raise RuntimeError(
                "Zenodo refused to start a new version (HTTP 400) — an unpublished "
                "draft probably already exists for this concept record. Inspect or "
                "discard it in the Zenodo UI, or re-run with --deposit-id <draft_id>."
            )
        nv.raise_for_status()
        draft_url = (nv.json().get("links") or {}).get("latest_draft")
        if not draft_url:
            raise RuntimeError(
                "Zenodo newversion response did not include links.latest_draft."
            )
        draft = http.get(draft_url, headers=headers)
        draft.raise_for_status()
        return draft.json()

    assert deposit_id is not None
    r = http.get(f"{api}/deposit/depositions/{deposit_id}", headers=headers)
    r.raise_for_status()
    dep = r.json()
    if dep.get("submitted") or dep.get("state") == "done":
        raise RuntimeError(
            f"Deposition {deposit_id} is already published (immutable). "
            "Use --concept-id <concept_recid> to open a new version draft."
        )
    return dep


def sync_to_zenodo_draft(
    staged: StagedRelease,
    *,
    token: str,
    api: str = ZENODO_API,
    new_record: bool = False,
    concept_recid: str | None = None,
    deposit_id: str | None = None,
    http: httpx.Client | None = None,
) -> DraftSyncResult:
    """Upload staged files and apply InvenioRDM metadata onto a Zenodo DRAFT.

    Never calls ``/actions/publish`` — a human reviews and clicks Publish in the UI.
    """
    chosen = sum(bool(x) for x in (new_record, concept_recid, deposit_id))
    if chosen != 1:
        raise ValueError(
            "specify exactly one target mode: --new, --concept-id <id>, or --deposit-id <id>"
        )

    # Re-verify checksums immediately prior to network upload.
    verify_staged_release(staged.work_dir)

    auth_headers = {
        "Authorization": f"Bearer {token}",
        "User-Agent": USER_AGENT,
    }
    rdm_headers = {
        **auth_headers,
        "Accept": "application/vnd.inveniordm.v1+json",
        "Content-Type": "application/json",
    }

    owns_client = http is None
    client = http or httpx.Client(timeout=120)
    try:
        dep = _open_or_locate_draft(
            client,
            api=api,
            headers=auth_headers,
            new_record=new_record,
            concept_recid=concept_recid,
            deposit_id=deposit_id,
        )
        dep_id = str(
            dep.get("id") or dep["links"]["self"].rstrip("/").rsplit("/", 1)[-1]
        )
        bucket_url = dep["links"]["bucket"]

        # Map currently present draft files (inherited on newversion or prior sync).
        existing_files = {
            f["filename"]: f for f in (dep.get("files") or []) if f.get("filename")
        }

        uploaded: list[str] = []
        skipped: list[str] = []
        deleted: list[str] = []

        # Sync all managed files checksum-aware.
        for name in MANAGED_FILENAMES:
            local_path = staged.files[name]
            local_md5 = staged.md5s[name]
            remote = existing_files.get(name)
            remote_md5 = (remote or {}).get("checksum", "").removeprefix("md5:")
            if remote and remote_md5 == local_md5:
                skipped.append(name)
                continue
            if remote and (remote.get("links") or {}).get("self"):
                client.delete(
                    remote["links"]["self"], headers=auth_headers
                ).raise_for_status()
                deleted.append(name)
            with local_path.open("rb") as fh:
                put_resp = client.put(
                    f"{bucket_url}/{name}",
                    headers=auth_headers,
                    content=fh.read(),
                    timeout=900,
                )
            put_resp.raise_for_status()
            got_md5 = (put_resp.json().get("checksum") or "").removeprefix("md5:")
            if got_md5 and got_md5 != local_md5:
                raise RuntimeError(
                    f"Zenodo MD5 mismatch after uploading {name}: "
                    f"remote {got_md5} != local {local_md5}"
                )
            uploaded.append(name)

        # Apply full metadata (including creators with ORCIDs, funders, CC0, related IDs)
        # via the InvenioRDM draft endpoint so nothing gets dropped by the legacy API.
        rdm_url = f"{api}/records/{dep_id}/draft"
        draft_doc = client.get(rdm_url, headers=rdm_headers).raise_for_status().json()
        merged_meta = dict(draft_doc.get("metadata") or {})
        merged_meta.update(staged.rdm_metadata)
        draft_doc["metadata"] = merged_meta
        put_meta = client.put(rdm_url, headers=rdm_headers, json=draft_doc)
        put_meta.raise_for_status()
        saved = put_meta.json()
        if saved.get("errors"):
            raise RuntimeError(f"Zenodo rejected draft metadata: {saved['errors']}")

        pids = saved.get("pids") or {}
        prereserved_doi = (pids.get("doi") or {}).get("identifier") or (
            (dep.get("metadata") or {}).get("prereserve_doi") or {}
        ).get("doi")
        concept_id = (saved.get("parent") or {}).get("id") or dep.get("conceptrecid")
        html_url = (
            (saved.get("links") or {}).get("self_html")
            or (dep.get("links") or {}).get("html")
            or f"{api.removesuffix('/api')}/uploads/{dep_id}"
        )

        return DraftSyncResult(
            deposition_id=dep_id,
            html_url=str(html_url),
            prereserved_doi=str(prereserved_doi) if prereserved_doi else None,
            concept_recid=str(concept_id) if concept_id else None,
            uploaded=tuple(uploaded),
            skipped=tuple(skipped),
            deleted=tuple(deleted),
        )
    finally:
        if owns_client:
            client.close()


def _parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    ap = argparse.ArgumentParser(
        description=__doc__,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    ap.add_argument(
        "--version",
        required=True,
        help="Semantic release version for the compendium (e.g. 1.0.0)",
    )
    ap.add_argument(
        "--data-dir",
        type=Path,
        default=DEFAULT_DATA_DIR,
        help=f"Directory containing built surface-proteomics viewer files (default: {DEFAULT_DATA_DIR})",
    )
    ap.add_argument(
        "--work-dir",
        type=Path,
        default=None,
        help="Staging directory (default: /tmp/zenodo_surface_proteomics_<version>)",
    )
    ap.add_argument(
        "--workbook",
        type=Path,
        default=None,
        help="Optional local path to Deliverome_surface_proteomics_studies.xlsx",
    )
    ap.add_argument(
        "--no-s3",
        action="store_true",
        help="Skip S3 and fetch the workbook from the public Google Drive URL in studies.json",
    )

    mode = ap.add_mutually_exclusive_group()
    mode.add_argument(
        "--new",
        action="store_true",
        help="Create a brand-new standalone Zenodo record draft (use for v1.0.0)",
    )
    mode.add_argument(
        "--concept-id",
        default=None,
        help="Open a new version draft under an existing Zenodo concept record ID",
    )
    mode.add_argument(
        "--deposit-id",
        default=None,
        help="Re-sync staged files and metadata onto an already-open draft deposition ID",
    )

    ap.add_argument(
        "--sandbox",
        action="store_true",
        help="Target https://sandbox.zenodo.org (reads ZENODO_SANDBOX_TOKEN)",
    )
    ap.add_argument(
        "--execute",
        action="store_true",
        help="Write to Zenodo (default: dry-run — stage and verify locally only)",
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
        f"(snapshot={staged.studies['snapshot']}, commit={staged.git_sha}) "
        f"in {staged.work_dir}"
    )
    for name in MANAGED_FILENAMES:
        p = staged.files[name]
        print(
            f"  {name:46s}  {_format_size(p.stat().st_size):>10s}  "
            f"sha256={staged.sha256s[name][:16]}…"
        )
    print(f"  Verified {SUMS_NAME}, {README_NAME}, and workbook SHA-256 parity.")

    if not args.execute:
        print(
            "\nDry-run complete (no Zenodo API calls made). Inspect:\n"
            f"  {staged.work_dir / README_NAME}\n"
            f"  {staged.work_dir / META_PREVIEW_NAME}\n"
            "Re-run with --execute plus one of --new, --concept-id <id>, or --deposit-id <id> "
            "(and --sandbox first to rehearse)."
        )
        return 0

    concept_id = args.concept_id or (
        None if (args.new or args.deposit_id) else CONCEPT_RECID
    )
    if not (args.new or concept_id or args.deposit_id):
        sys.exit(
            "Error: --execute requires one of --new (initial v1.0.0), "
            "--concept-id <id> (subsequent version), or --deposit-id <id> (existing draft)."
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
        "  1. Open the Review URL above and inspect files, README, creators, funders, "
        "license (CC0 1.0), and publication_date.\n"
        "  2. Click Publish on Zenodo to mint the permanent DOI.\n"
        "  3. After v1.0.0 is published, record the concept record ID in CONCEPT_RECID "
        "in scripts/release/release_surface_proteomics_zenodo.py for future versions."
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
