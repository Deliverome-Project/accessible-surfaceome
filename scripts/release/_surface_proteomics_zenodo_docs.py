"""Metadata, README/HTML rendering, and checksum verification for the surface-proteomics Zenodo deposit."""

from __future__ import annotations

import hashlib
import json
from html import escape as html_escape
from pathlib import Path
from typing import Any

from accessible_surfaceome.cloud.record_history.zenodo import (
    DATA_LICENSE,
    FUNDERS,
)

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


def format_size(n_bytes: int) -> str:
    if n_bytes >= 1 << 20:
        return f"{n_bytes / (1 << 20):.2f} MiB"
    if n_bytes >= 1 << 10:
        return f"{n_bytes / (1 << 10):.1f} KiB"
    return f"{n_bytes} B"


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
        f"- **Audited datasets:** {studies['n_arms']:,} dataset arms across {studies['n_publications']:,} publications",
        (
            f"- **Counted intact-cell datasets:** {studies['n_admitted_arms']:,} core/provisional arms "
            f"across **{studies['n_admitted_publications']:,} unique counted publications**"
        ),
        (
            f"- **Proteins detected:** {studies['n_accessions']:,} canonical accessions overall "
            f"({studies['n_accessions_admitted']:,} detected in at least one counted publication)"
        ),
    ]
    if n_scored is not None and pref_auroc is not None:
        if isinstance(pref_auroc, dict):
            parts: list[str] = []
            if pref_auroc.get("vs_procan") is not None:
                parts.append(
                    f"{float(pref_auroc['vs_procan']):.3f} vs. ProCan whole proteome"
                )
            if pref_auroc.get("vs_membrane") is not None:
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
            size_str, sha_str = "generated", "see `SHA256SUMS`"
        elif name == SUMS_NAME:
            size_str, sha_str = "generated", "checksum manifest"
        else:
            size_str = format_size(file_sizes[name])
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


def render_description_html(*, version: str, studies: dict[str, Any]) -> str:
    """Render Zenodo HTML description from ``studies.json``."""
    snapshot = html_escape(str(studies["snapshot"]))
    perturbed = html_escape(str(studies.get("perturbed_snapshot") or "none"))
    return (
        f"<p>A curated, uniformly re-mapped compendium of published human cell-surface "
        f'proteomics studies behind <a href="{EXPLORER_URL}">surfaceome.deliverome.org/surface-proteomics/</a> '
        f"(release v{html_escape(version)}, snapshot <code>{snapshot}</code>, perturbed snapshot "
        f"<code>{perturbed}</code>).</p>"
        f"<p>This release spans <strong>{studies['n_arms']:,} audited dataset arms across "
        f"{studies['n_publications']:,} publications</strong> "
        f"(<strong>{studies['n_admitted_arms']:,} counted intact-cell datasets across "
        f"{studies['n_admitted_publications']:,} unique counted publications</strong>), covering "
        f"{studies['n_accessions']:,} canonical human UniProt accessions "
        f"({studies['n_accessions_admitted']:,} detected in at least one counted publication). "
        f"Per-protein consensus counts aggregate by unique counted publications so multi-arm "
        f"studies count once per protein.</p>"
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
        "publisher": "Zenodo",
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
