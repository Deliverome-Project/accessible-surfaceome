"""Document and draft-file consistency checks for update_zenodo_draft.py."""

from __future__ import annotations

import html
import re
import sys
from pathlib import Path

from accessible_surfaceome.release import figure_source_data as fsd

_SCRIPT_DIR = str(Path(__file__).resolve().parent)
if _SCRIPT_DIR not in sys.path:
    sys.path.insert(0, _SCRIPT_DIR)

from _update_zenodo_draft_docs import (  # noqa: E402  # ty: ignore[import-not-found]
    README_NAME,
    RETIRED_FILENAMES,
    TSV_FILENAMES,
    VERSIONED_PREFIXES,
    _mb,
    _n_data_files_word,
    deep_dive_tarball_name,
    release_filenames,
)

# Section headings name the deposit files: "## 1. `file` — …".
_README_FILE_HEADING = re.compile(r"^## \d+\. `([^`]+)`", re.MULTILINE)


def check_docs_file_list(readme: str, description: str, version: str) -> list[str]:
    """The README / description describe exactly the files the draft will hold.

    Every data file in ``release_filenames`` must have a numbered section in
    the README and be named in the description; every numbered README
    section must name a file in that list; the stated file count must match.
    This is what caught the README still documenting ``deep_dives_all.tar.gz``
    after releases switched to ``deep_dives_X.Y.Z.tar.gz``.
    """
    problems = []
    data_files = [n for n in release_filenames(version) if n != README_NAME]
    described = _README_FILE_HEADING.findall(readme)
    for name in data_files:
        if name not in described:
            problems.append(
                f"README has no section for {name}, which the draft will hold"
            )
        if name not in html.unescape(description):
            problems.append(f"description does not name {name}")
    for name in described:
        if name not in data_files:
            problems.append(f"README documents {name}, which the draft will not hold")
    if len(described) != len(set(described)):
        problems.append("README documents a file in more than one section")
    word = _n_data_files_word(version)
    if f"{word} data files" not in readme:
        problems.append(f"README does not say '{word} data files'")
    if f"{word.lower()} data files" not in description:
        problems.append(f"description does not say '{word.lower()} data files'")
    if version not in readme or version not in description:
        problems.append(f"README / description do not state release {version}")
    problems.extend(check_docs_figure_source(readme, description, version))
    return problems


def check_docs_figure_source(readme: str, description: str, version: str) -> list[str]:
    """The figure-source-data section states what a build of this checkout holds:
    its file and figure counts, every manifest column, the positive-list count."""
    s = fsd.summary(version)
    problems = []
    for doc_name, text in (
        ("README", readme),
        ("description", html.unescape(description)),
    ):
        for phrase in (
            f"{s.n_files} TSVs",
            f"{s.n_manuscript_figures} manuscript figures",
            _mb(s.compressed_bytes),
        ):
            if phrase not in text:
                problems.append(
                    f"{doc_name} does not state the figure source data's '{phrase}'"
                )
    for col in fsd.MANIFEST_COLUMNS:
        if f"`{col}`" not in readme:
            problems.append(f"README does not name the figure manifest column {col}")
    if f"{s.optimized_cutoffs_rows:,} accessions" not in readme:
        problems.append(
            "README does not state db_optimized_cutoffs.tsv's "
            f"{s.optimized_cutoffs_rows:,} accessions"
        )
    return problems


def check_docs_against_manifest(
    readme: str,
    description: str,
    manifest: dict,
    version: str,
) -> list[str]:
    """Problems with the README / description given the files actually built.

    The README and description state row counts in prose, and those went
    stale before (a deposit described 2,626 PubMed rows long after there were
    14,404, and 5,130 records after the cohort grew). Every count the
    manifest records has to appear in both, every built file has to be one
    this script uploads, and the file list has to match the draft's
    (check_docs_file_list).
    """
    problems = check_docs_file_list(readme, description, version)
    for name in manifest["files"]:
        if name not in TSV_FILENAMES:
            problems.append(
                f"{name} is built but not in TSV_FILENAMES, so it would not be uploaded"
            )
    totals = {
        "genome rows": manifest["genome_rows"],
        "benchmark rows": manifest["benchmark_rows"],
        "deep-dive records": manifest["deep_dive_records"],
    }
    # Written by builds since the PubMed lanes overlapped; older manifests lack them.
    for key, label in (
        ("genome_pubmed_rows", "PubMed-lane rows"),
        ("genome_pubmed_genes", "PubMed-lane distinct genes"),
    ):
        if key in manifest:
            totals[label] = manifest[key]
    for doc_name, text in (("README", readme), ("description", description)):
        for label, n in totals.items():
            if f"{n:,}" not in text:
                problems.append(f"{doc_name} does not state the {label} ({n:,})")
    # Per-run counts are listed in the README only.
    for run, n in manifest["genome_runs"].items():
        if f"{n:,}" not in readme:
            problems.append(f"README does not state {run}'s {n:,} rows")
    cells = f"{manifest['benchmark_cells']} (model × variant) cells"
    for doc_name, text in (("README", readme), ("description", description)):
        if cells not in text:
            problems.append(f"{doc_name} does not say '{cells}'")
    return problems


def prefix_of(name: str) -> str | None:
    """The VERSIONED_PREFIXES entry a release filename starts with, if any."""
    return next((p for p in VERSIONED_PREFIXES if name.startswith(p)), None)


def check_draft_files(
    existing: set[str], uploading: set[str], version: str
) -> tuple[list[str], list[str]]:
    """(problems, undocumented) for the draft's file set before any write.

    ``problems`` refuse the sync: a file the README documents that would
    still be missing afterwards, or a deep-dive / figure-source tarball for
    another version (cut_data_release.py deletes the inherited ones).
    ``undocumented`` are other files that would remain on the draft without a
    README section (inherited from an earlier version); they are reported so
    they can be removed in the Zenodo UI before publishing.
    """
    expected = set(release_filenames(version))
    after = (existing - set(RETIRED_FILENAMES)) | uploading
    problems = []
    for name in sorted(expected - after):
        hint = (
            " — cut_data_release.py uploads it; re-run it with --resume"
            if name == deep_dive_tarball_name(version)
            else ""
        )
        problems.append(
            f"{name} is documented in the README but would not be on the draft{hint}"
        )
    for name in sorted(after - expected):
        own = next(
            (n for n in expected if prefix_of(n) and prefix_of(n) == prefix_of(name)),
            None,
        )
        if own:
            problems.append(
                f"{name} is on the draft next to {own} — a release draft holds only its "
                "own version's tarball; delete it in the Zenodo UI"
            )
    undocumented = sorted(n for n in after - expected if not prefix_of(n))
    return problems, undocumented
