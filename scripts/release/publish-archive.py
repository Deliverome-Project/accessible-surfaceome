#!/usr/bin/env -S uv run --quiet
# /// script
# requires-python = ">=3.11"
# dependencies = ["httpx>=0.27"]
# ///
"""Publish accessible-surfaceome to Software Heritage + Zenodo.

A manual, run-when-ready release ritual. Each invocation:

  1. Submits this repo to Software Heritage Save Code Now (free,
     durable, content-addressed; gives you a snapshot SWHID).
  2. Submits each per-figure gist to Software Heritage (one SWHID per
     figure, all populated from FIGURE_PROVENANCE in
     scripts/embed_figure_gist_metadata.py).
  3. Polls SWH until each archive succeeds, prints the resulting SWHIDs.
  4. Audits every managed figure's embedded provenance (defers to
     tests/test_figure_provenance.py).
  5. Snapshots the repo as a tar.gz at HEAD.
  6. Creates a DRAFT Zenodo deposit (nothing is published) containing:
        - the repo tarball
        - extra heavy data files listed in EXTRA_FILES below
     The deposit is private until you click "Publish" in the Zenodo UI.

After publication in the Zenodo UI, you populate `doi` in
scripts/embed_figure_gist_metadata.py's FIGURE_PROVENANCE, re-run that
script to refresh embedded metadata, and commit. The figures then claim
durability via BOTH SWHID (per-figure) and Zenodo DOI (per-bundle).

Usage:
    # Dry run — describe what would happen, no API calls:
    ./scripts/release/publish-archive.py --dry-run

    # SWH only — submit + poll, no Zenodo activity:
    ./scripts/release/publish-archive.py --skip-zenodo

    # Full run (requires ZENODO_TOKEN):
    ZENODO_TOKEN='...' ./scripts/release/publish-archive.py

Environment:
    ZENODO_TOKEN     Required for the Zenodo phase. Generate at
                     https://zenodo.org/account/settings/applications/tokens/new/
                     with scope `deposit:write` (and `deposit:actions`
                     if you ever want to publish via API).

    ZENODO_SANDBOX   Set to "true" to use sandbox.zenodo.org instead of
                     zenodo.org. Fake DOIs (10.5072/zenodo.X), no
                     DataCite registration — safe for testing the
                     script end-to-end before doing it for real.

Safety:
    - SWH submissions are append-only — irreversible but never lossy.
      Software Heritage's mission is permanent archival; once your
      content is in, you can't take it out.
    - Zenodo deposits start as drafts. Drafts can be deleted from the
      UI before publishing. After publishing, the bytes are immutable
      (you can edit metadata, but not files).
    - --dry-run prints the planned actions and makes no API calls.

Single-record-with-everything model:
    This script bundles the repo tarball + extra heavy data files
    (triage runs with reasoning, benchmark runs with reasoning, deep
    dives) into ONE Zenodo record. One DOI covers everything.

    Alternative: enable the GitHub-release auto-archive feature on
    accessible-surfaceome and you get a SEPARATE record series for
    routine releases of just the repo (no heavy data). Then this
    script becomes "the heavy-data bundle" deposit, a second record
    series. Two DOIs.

    Pick one or the other. The single-record model (this script's
    default) is simpler.
"""

from __future__ import annotations

import os
import sys
from pathlib import Path
from typing import Any

_SCRIPT_DIR = str(Path(__file__).resolve().parent)
if _SCRIPT_DIR not in sys.path:
    sys.path.insert(0, _SCRIPT_DIR)

from _publish_archive_audit import (  # noqa: E402, F401  # ty: ignore[import-not-found]
    phase_audit_data_inputs,
    phase_audit_figures,
    phase_update_figure_swhids,
)
from _publish_archive_builders import (  # noqa: E402, F401  # ty: ignore[import-not-found]
    _build_deep_dives_bundle,
    _build_manuscript_bundle,
    _download_to_tempfile,
    _resolve_extra_file,
)
from _publish_archive_io import (  # noqa: E402, F401  # ty: ignore[import-not-found]
    REPO_ROOT,
    SWH_BASE,
    _http_get_with_retry,
    _swh_url_encoded,
    announce,
    bail,
    git_archive_repo,
    ok,
    poll_swh_until_done,
    submit_save_code_now,
    warn,
    zenodo_base,
    zenodo_create_deposit,
    zenodo_upload_file,
)
from _publish_archive_phases import (  # noqa: E402, F401  # ty: ignore[import-not-found]
    _print_release_hint,
    build_parser,
    phase_github_release,
    phase_swh,
    phase_zenodo,
)
from _publish_archive_readme import (  # noqa: E402, F401  # ty: ignore[import-not-found]
    _build_deposit_readme,
)

# ── Configuration ──────────────────────────────────────────────────────

# Repo origin to archive on Software Heritage.
REPO_ORIGIN = "https://github.com/Deliverome-Project/accessible-surfaceome"

# Per-figure gists to archive on Software Heritage. Mirrors
# FIGURE_PROVENANCE in scripts/embed_figure_gist_metadata.py — keep in
# sync as new figure gists are minted.
GIST_ORIGINS = [
    "https://gist.github.com/beccajcarlson/d655abfc9c7deeaff1cfbe584de96ffa",  # db_overlap_upset (Figure 1)
    # add more figure gists here as they're built and gain a slot in
    # FIGURE_PROVENANCE
]

# Heavy data outputs to include in the Zenodo deposit alongside the
# repo tarball. Each entry is either:
#
#   - a string starting with "https://" or "http://" — fetched from
#     the URL at upload time; saved into the Zenodo deposit as the
#     URL's basename (the last path segment)
#
#   - a dict {"url": "https://...", "filename": "name.ext"} — fetched
#     from the URL, saved into the Zenodo deposit under the explicit
#     filename. Use this when the URL doesn't end with a meaningful
#     filename (e.g., an API path) or when you want a different
#     destination name.
#
#   - any other string — treated as a path relative to REPO_ROOT;
#     read from the local filesystem
#
# The defaults below are the served-from-D1 endpoints of the surfaceome
# public API (cloudflare/workers/surfaceome_api/src/index.js), routed
# under `api.deliverome.org/surfaceome/v1/*`. Each entry below is a
# dict with an explicit destination filename so the resulting Zenodo
# record has readable file names instead of API path basenames.
#
# Comment out entries you don't want in a given deposit, or add local
# paths (relative to REPO_ROOT) for files that don't live behind the API.
# Three files, each answering a distinct reader question. All TSV or
# tar.gz; no nested JSON for analytics. Every join happens server-
# side in the Cloudflare Worker — the publish script just fetches
# pre-joined endpoints, so the deposit bytes are atomic snapshots
# rather than client-side stitched approximations.
#
#   1. triage-runs-with-reasoning.tsv  →  "what did Sonnet say about
#      every gene in the candidate universe, with reasoning + cost?"
#      Long format, one row per (gene × variant × replicate). Pinned
#      to run_id=genome_full_sonnet_ncbi_v1 (Sonnet on ~19k genes).
#      Server endpoint: /v1/triage/export.tsv — LEFT JOIN against
#      the latest candidate_universe_public for uniprot_acc + 5 DB
#      votes + n_db_surface, one SQL round-trip. The headline figures
#      pull from here.
#
#   2. triage-benchmark-with-reasoning.tsv  →  "for each of the 147
#      bench genes, what does every model variant say (Haiku / Sonnet /
#      Opus × naive / ncbi / web_ncbi / pubmed_ncbi), with reasoning?
#      And what does the curated truth say?"  Long format, one row per
#      (bench gene × model × variant). Server endpoint:
#      /v1/benchmark/export.tsv — bench-scoped, JOINs truth labels
#      from benchmark_version + DB votes from candidate_universe_public
#      + the majority over each cell's replicates from
#      triage_run_public (the paper's per-cell numbers). Haiku and
#      Opus only appear here — the broad triage in #1 is Sonnet-only.
#
#   3. deep_dives_all.tar.gz  →  "every published SurfaceomeRecord
#      with full evidence + reasoning."  Built at deposit time by
#      fetching the gene index + every per-gene endpoint and tarring
#      them. ~24 MB projected at 6k-gene full scale (GPR75 ~16 KB ×
#      ~6k, gzipped); ~120 MB even at 5× per-record growth. Tarball
#      members are <SYMBOL>.json so `tar -tf` doubles as the index.
#
# What's deliberately NOT here:
#   - the catalog (/v1/catalog): fully derivable from candidate_universe.tsv
#     (in-repo, augmented with sonnet_verdict + deep-dive flag + stable
#     IDs in PR #29) ∪ #1 above ∪ #3 above. Live API serves it for the
#     viewer.
#   - the matrix JSON: dropped in favour of #2's long TSV (same data,
#     consistent format with #1, no nested objects).
#   - the truth-labels-only TSV: every truth column is in #2 above
#     denormalized into each row.
#
# IMPORTANT: the enriched endpoints used by #1 and #2 must be deployed
# to the Worker BEFORE running this script. See scripts/release/README.md
# for the deploy step.
# Reserved DOI for the current data record on Zenodo. This is the
# RESERVED DOI — preserved across draft updates, activated on publish.
# Used to pre-populate FIGURE_PROVENANCE entries + cross-link
# downstream artifacts (gist READMEs, embedded figure metadata) BEFORE
# the record goes live. Update only on a fresh draft, not on edit.
ZENODO_DATA_DOI = "10.5281/zenodo.20805384"

# The CODE record DOI is minted by GitHub-Zenodo auto-archive on the
# next tagged release; until that happens, the related-identifiers
# link is a placeholder.
ZENODO_CODE_CONCEPT_DOI: str | None = (
    "10.5281/zenodo.22116981"  # concept DOI (all versions)
)

EXTRA_FILES: list[str | dict[str, Any]] = [
    # The active path today uses build_consolidated_deposit_tsvs.py +
    # update_zenodo_draft.py to produce a single consolidated genome-wide
    # TSV (ncbi + pubmed merged with a run_id column) and a multi-rep
    # benchmark TSV with truth labels joined. The entries below describe
    # the SAME files at the URL-per-file granularity for fresh-draft
    # creation; the consolidator builds the consolidated shape from
    # these two URLs + the benchmark endpoint. Keep both paths in sync.
    {
        # Canonical genome-wide Sonnet+ncbi sweep (~19k cells).
        "url": "https://api.deliverome.org/surfaceome/v1/triage/export.tsv?run_id=genome_full_sonnet_ncbi_v2",
        "filename": "triage-runs-genome-ncbi-with-reasoning.tsv",
    },
    # Four literature-rescue lanes, not one. Each widened the pool the one
    # before it left out, and the universe gate reconciles across all four —
    # prefer the more inclusive verdict. All four are needed to reproduce the
    # 5,332-gene cohort; the first two alone reproduce an older, smaller one.
    {
        # Lane 1 — ambiguous-reason zero-DB "no" calls (~2,626 cells).
        # Flips 177 (KLK2 et al).
        "url": "https://api.deliverome.org/surfaceome/v1/triage/export.tsv?run_id=genome_full_sonnet_pubmed_ncbi_v1",
        "filename": "triage-runs-genome-pubmed-rescue-with-reasoning.tsv",
    },
    {
        # Lane 2 — the confidently intracellular buckets lane 1 skipped
        # (cytoplasmic / nuclear / mitochondrial, 10,287 cells). Flips 148.
        "url": "https://api.deliverome.org/surfaceome/v1/triage/export.tsv?run_id=genome_intracellular_pubmed_ncbi_v1",
        "filename": "triage-runs-genome-intracellular-rescue-with-reasoning.tsv",
    },
    {
        # Lane 3 — "no" calls carried by exactly one database (1,417 cells),
        # the slice the conservative trim would otherwise drop unread.
        # Flips 53.
        "url": "https://api.deliverome.org/surfaceome/v1/triage/export.tsv?run_id=genome_1db_trim_pubmed_ncbi_v1",
        "filename": "triage-runs-genome-1db-trim-rescue-with-reasoning.tsv",
    },
    {
        # Lane 4 — zero-DB under the optimized cutoff only (74 cells).
        # Flips 1.
        "url": "https://api.deliverome.org/surfaceome/v1/triage/export.tsv?run_id=genome_optcut_zerodb_pubmed_ncbi_v1",
        "filename": "triage-runs-genome-optcut-zerodb-rescue-with-reasoning.tsv",
    },
    {
        # 147-gene mainbench: Haiku/Sonnet/Opus × 4 prompt variants,
        # joined with curated truth labels + 5-DB votes.
        "url": "https://api.deliverome.org/surfaceome/v1/benchmark/export.tsv",
        "filename": "triage-benchmark-with-reasoning.tsv",
    },
    # Numbered releases ship this file inside figure-source-data_X.Y.Z.tar.gz
    # (accessible_surfaceome.release.figure_source_data), not as a loose file.
    # Per-accession surface calls under both rules: each source's native
    # flag and the SurfaceBench-recalibrated one. Deposited because the
    # recalibrated rule now decides DB membership on the API, the viewer
    # and the benchmark table, not just in the figure scripts. A positive
    # list — an accession that isn't here is 0 under the optimized rule,
    # never its native flag.
    "data/processed/triage_bench/db_optimized_cutoffs.tsv",
    # ── PUBLICATION-WORKFLOW PLACEHOLDERS (per scripts/release/README.md) ──
    # Each is a known artifact that the publication ritual expects in
    # this Zenodo data record but isn't ready yet. Uncomment the
    # corresponding entry when its source is ready and re-run
    # update_zenodo_draft.py to push to the existing reserved DOI.
    #
    # 1. Deep dives bundle — every published SurfaceomeRecord, gzipped.
    #    Held back until deep-dive prompt + schema iteration converges.
    # {
    #     "deep_dives_bundle": True,
    #     "filename": "deep_dives_all.tar.gz",
    #     "index_url": "https://api.deliverome.org/surfaceome/v1/genes",
    #     "gene_url_template": "https://api.deliverome.org/surfaceome/v1/genes/{symbol}",
    # },
    #
    # 2. Manuscript bundle — DO NOT add here. The manuscript lives in a
    #    SEPARATE Zenodo record (registered under the bioRxiv DOI as an
    #    external DOI) so Unpaywall's OAI-PMH harvest indexes the Zenodo
    #    PDF as an oa_location under the bioRxiv DOI. Bundling the
    #    manuscript here would mix the data record's identity with the
    #    paper's. Procedure: see "Manuscript deposit" in
    #    scripts/release/README.md. The bundled-pattern code below
    #    (manuscript_pdf_jats_pair builder) is preserved for backwards
    #    compatibility but should NOT be activated for new deposits.
    {
        # In-deposit README — documents every column of every file
        # above and the live-API endpoint that produces them.
        # Travels WITH the data on Zenodo so the bytes are self-
        # explanatory.
        "deposit_readme": True,
        "filename": "README.md",
    },
    # ── Manuscript bundle ─────────────────────────────────────────────
    # **DEPRECATED FOR THIS DEPOSIT** — the manuscript is a separate
    # Zenodo record per the "Manuscript deposit" section in
    # scripts/release/README.md. Reason: hosting the manuscript at a
    # Zenodo URL but having the DOI resolve to bioRxiv lets Unpaywall's
    # OAI-PMH harvest add the Zenodo PDF as a bot-accessible
    # `oa_location` under the bioRxiv DOI. Bundling the manuscript into
    # the data deposit would mint a Zenodo DOI for the deposit-as-a-
    # whole, breaking that route.
    #
    # The builder below + the docs that follow are kept for backwards
    # compatibility (and in case a use case for bundled-pattern reappears
    # — e.g. a non-bioRxiv-mirrored supplementary technical report). New
    # publications should use the separate-record flow in the README.
    #
    # When the builder IS activated, it produces TWO files in the deposit:
    #   (a) the pre-built PDF you point at via `pdf_path` (verbatim copy)
    #   (b) JATS XML derived from `source` via pandoc — for PMC indexing,
    #       reference managers, and downstream text-mining
    #
    # `source` must be a pandoc-readable manuscript — markdown (`.md`),
    # LaTeX (`.tex`), or Word (`.docx`). Pandoc detects format by
    # extension. JATS conversion needs nothing beyond `pandoc` on PATH;
    # PDF rendering would need a LaTeX engine and gets skipped — the
    # PDF in the deposit is whatever you've already built (`pdf_path`),
    # so the deposit matches what readers actually citation-link.
    #
    # **Word (.docx) manuscripts** are well-supported by pandoc's JATS
    # writer — heading levels, lists, tables, and inline italic/bold
    # come through cleanly, and pandoc's `--citeproc` honors a
    # standalone `.bib` file even when the .docx uses Word's own
    # bibliography manager. Common pre-flight checklist for a .docx
    # → JATS run:
    #   - structure headings with Word's heading styles (H1/H2/H3),
    #     not bold-italic body text — pandoc maps styles to <sec>
    #     nesting
    #   - figure captions written as Word-style "Figure 1. <caption>"
    #     paragraphs render to <fig>/<caption>
    #   - tables can stay as native Word tables; pandoc emits
    #     <table-wrap>
    #   - inline gene-name italics from the .docx survive as <italic>
    #     in JATS — exactly the JATS convention
    #
    # `extra_pandoc_args` is empty in the default below. The script
    # always passes `--standalone --to jats`; you only need extras for
    # specific transformations (e.g. `--metadata title="…"` override).
    #
    # **Citations note** — if you're using Zotero in Word / Google
    # Docs, leave `extra_pandoc_args` empty. A `.docx` source goes
    # through paper/jats_build.py (the step paper/build.py runs), which
    # resolves Zotero's in-text citations to the reference list and
    # emits structured `<ref>` / `<xref>` elements without a `.bib`.
    #
    # Tooling install:
    #   macOS:   brew install pandoc
    #   Linux:   apt install pandoc   (or download from pandoc.org)
    # {
    #     "manuscript": True,
    #     "source": "paper/manuscript.docx",
    #     "pdf_path": "paper/build/manuscript.pdf",
    #     "jats_filename": "manuscript.xml",
    #     "extra_pandoc_args": [],
    # },
]

# Seed metadata for the Zenodo deposit. The Zenodo UI lets you edit
# every field before publishing — these are sensible defaults.
SEED_METADATA = {
    "metadata": {
        "upload_type": "dataset",
        "title": "accessible-surfaceome — benchmark + triage data outputs",
        "description": (
            "Triage + benchmark data outputs for the accessible-surfaceome "
            "project. Three data files plus an in-deposit README that "
            "documents every column and the source-join recipe used to "
            "construct each file. Deep-dive SurfaceomeRecords are NOT "
            "included in this deposit — they remain in active iteration "
            "and will be added in a subsequent record.<br><br>"
            "<b>triage-runs-genome-ncbi-with-reasoning.tsv</b> — Sonnet "
            "4.6 verdicts with full reasoning across the ~19k-gene M1 "
            "candidate universe under the canonical NCBI-context prompt, "
            "joined with per-source DB votes (UniProt / GO / SURFY / "
            "CSPA / HPA) from the catalog.<br><br>"
            "<b>triage-runs-genome-pubmed-rescue-with-reasoning.tsv</b> — "
            "Sonnet 4.6 verdicts under the PubMed-augmented prompt for "
            "the 2,626-gene ambiguous-reason zero-DB Sonnet-no slice (the "
            "rescue lane). Flips 177 ncbi-no calls to yes/contextual; the "
            "read-side reconciliation rule prefers the PubMed verdict when "
            "it is more inclusive than the NCBI verdict.<br><br>"
            "<b>triage-benchmark-with-reasoning.tsv</b> — Haiku 4.5 / "
            "Sonnet 4.6 / Opus 4.7 verdicts (4 prompt variants each) on "
            "the 147-gene curated benchmark, joined with the same DB "
            "votes plus curated truth labels.<br><br>"
            "All files are reproducible end-to-end from the public read-"
            "only API at https://api.deliverome.org/surfaceome/v1/ ; "
            "the included README.md documents the exact endpoint joins. "
            "The repository code itself is archived separately via the "
            "GitHub-Zenodo auto-archive (one DOI per tagged release) "
            "and via Software Heritage (continuous crawl, content-"
            "addressed SWHIDs). This record is the supplementary data "
            "layer; the related-identifiers field links the two."
        ),
        # Mirrors .zenodo.json (tests/test_release_author_metadata.py).
        "creators": [
            {
                "name": "Carlson, Rebecca J.",
                "affiliation": "Deliverome Bio, Inc.",
                "orcid": "0000-0002-5423-9717",
            },
            {
                "name": "Smallegan, Michael J.",
                "affiliation": "Coral Biosciences, LLC",
                "orcid": "0000-0002-5919-6736",
            },
        ],
        "access_right": "open",
        "license": "cc-zero",
        "keywords": [
            "surface proteome",
            "drug delivery",
            "reproducible figures",
            "open data",
        ],
        # Link this data record to the auto-archived code record(s).
        # The code-record concept DOI now exists and is set in
        # ZENODO_CODE_CONCEPT_DOI at the top of this file. Uncomment the
        # entry below to emit the link, which makes the relationship
        # explicit in CrossRef/DataCite and Zenodo's UI. Left commented so
        # enabling it stays a deliberate release decision.
        "related_identifiers": [
            # {
            #     "identifier": ZENODO_CODE_CONCEPT_DOI,
            #     "relation": "isSupplementTo",
            #     "scheme": "doi",
            # },
        ],
    },
}


# ── Main ───────────────────────────────────────────────────────────────


def main() -> int:
    args = build_parser().parse_args()

    swh_results: dict[str, str | None] = {}
    if not args.skip_swh:
        swh_results = phase_swh(
            dry_run=args.dry_run, origins=[REPO_ORIGIN, *GIST_ORIGINS]
        )
    else:
        warn("--skip-swh: skipping Software Heritage submissions")

    if args.update_figures and swh_results:
        phase_update_figure_swhids(swh_results, dry_run=args.dry_run)

    phase_audit_figures(dry_run=args.dry_run)
    phase_audit_data_inputs()

    if not args.skip_zenodo:
        phase_zenodo(
            dry_run=args.dry_run,
            token=os.environ.get("ZENODO_TOKEN"),
            include_repo_tarball=args.include_repo_tarball,
            seed_metadata=SEED_METADATA,
            extra_files=EXTRA_FILES,
        )
    else:
        warn("--skip-zenodo: skipping Zenodo deposit")

    if args.gh_release:
        phase_github_release(args.gh_release, dry_run=args.dry_run)
    else:
        _print_release_hint()

    # Final summary
    announce("DONE")
    if swh_results:
        print()
        print("  SWHIDs minted:")
        for origin, swhid in swh_results.items():
            label = origin.split("/")[-1] or origin
            status = (
                swhid
                if swhid
                else ("(dry-run)" if args.dry_run else "(failed / pending)")
            )
            print(f"    {label:48s} {status}")
        print()

    return 0


if __name__ == "__main__":
    sys.exit(main())
