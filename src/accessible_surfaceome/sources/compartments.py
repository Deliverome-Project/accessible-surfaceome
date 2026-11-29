"""JensenLab COMPARTMENTS: download channel TSVs and normalize them.

Two subcommands::

    python -m accessible_surfaceome.sources.compartments download
    python -m accessible_surfaceome.sources.compartments build

``download`` fetches the five channel TSVs (integrated, knowledge,
experiments, textmining, predictions) for taxon 9606 from
https://download.jensenlab.org/. The ``textmining`` channel is filtered
at download time to surface-relevant GO terms (the raw upstream is
~850 MB and dominated by non-surface terms). License: CC-BY-4.0.
Reference: Binder et al., Database (Oxford), 2014, 10.1093/database/bau012.

``build`` normalizes those TSVs for the M1 candidate-universe merge.

Input (all under ``data/external/jensenlab_compartments/``):

- ``human_compartment_integrated_full.tsv``   — columns
  ``ensp, symbol, go_id, go_name, stars`` (stars float 0-5)
- ``human_compartment_knowledge_full.tsv``    — columns
  ``ensp, symbol, go_id, go_name, source, evidence_code, stars``
- ``human_compartment_experiments_full.tsv``  — columns
  ``ensp, symbol, go_id, go_name, source, evidence_desc, stars``
  **rows with ``source == "HPA"`` are dropped here** to avoid
  double-counting the first-class HPA source in the candidate-universe
  merge. (First-5-row inspection on 2026-04-17 confirmed HPA rows are
  inline in this channel.)
- ``human_compartment_textmining_full.tsv``   — filter-at-download to
  surface terms; columns
  ``ensp, symbol, go_id, go_name, zscore, stars, url``
- ``human_compartment_predictions_full.tsv``  — columns
  ``ensp, symbol, go_id, go_name, method, raw, stars``

Plus the shared ENSP mapping under
``data/external/uniprot_ensembl_xrefs/ensp_to_uniprot.tsv``.

Output: ``data/processed/jensenlab_compartments/jensenlab_compartments_human_snapshot.tsv``
with one row per (UniProt primary, ENSP) pair, restricted to the
**surface-candidate pool**: ENSPs where
``max(compartments_experiments_stars_max, compartments_textmining_stars_max)
>= POOL_STARS_THRESHOLD`` (default 2, JensenLab's "low-but-meaningful"
cutoff). ENSPs that only have noise-tier stars=1 textmining hits — the
JensenLab tagger lights up on any casual abstract co-mention — or are
supported only by knowledge / predictions (both provenance-only in the
merge) are dropped before they reach the candidate-universe merge,
matching how SURFY / CSPA / DeepTMHMM pool their inputs upstream. The
flag threshold (``compartments_surface_flag``) stays at stars >= 3
within this pool.

Columns:

- identifiers: ``uniprot_accession``, ``ensembl_protein_id``,
  ``compartments_gene_symbol``
- per-channel max stars across the configured SURFACE_TERMS:
  ``compartments_integrated_stars_max``,
  ``compartments_knowledge_stars_max``,
  ``compartments_experiments_stars_max`` (HPA rows excluded),
  ``compartments_textmining_stars_max``,
  ``compartments_predictions_stars_max``
- ``compartments_surface_terms`` — comma-joined GO IDs that contributed
  any surface-term support across the flag-eligible channels
  (experiments ∖ HPA ∪ textmining)
- derived: ``compartments_low_confidence_only`` (1 iff only textmining
  stars ≤ 2 support it, with no experiments support), ``compartments_surface_flag``
  (1 iff ``max(experiments[∖HPA], textmining)`` ≥ 3)
- provenance: ``compartments_split_mapping_ambiguous``

Flag rule mirror (kept in sync with ``build_candidate_universe.py``'s
pre-publish assertion):

    compartments_surface_flag = 1 iff
      max(experiments_stars_max, textmining_stars_max) >= 3
      AND compartments_split_mapping_ambiguous == 0
      AND compartments_corroborated == 1    (set at merge time)

**The ``compartments_corroborated`` gate is applied at the merge step
in build_candidate_universe.py**, NOT here — this script emits the
flag at its pre-corroboration value (``max(experiments, textmining) >=
3 AND split_mapping_ambiguous == 0``). The corroboration requirement
suppresses ~66 text-mining-only lone-COMPARTMENTS calls on non-surface
proteins (TP53, MYC, ALB, INS, IFNG, IL1B, BCL2 etc.) that would
otherwise enter the universe. See build_candidate_universe.py and
docs/reports/2026-04-17-jensenlab-compartments-integration.md.

Note: the final split-ambiguity zero-out and the corroboration gate
are both applied in the merge. This script emits the flag at its
pre-merge value.

**Why predictions is excluded from the flag.** COMPARTMENTS's
predictions channel wraps WoLF PSORT + YLoc-HighRes — sequence-based
localization predictors in the same family as SURFY (ML surfaceome
classifier) and DeepTMHMM (TM topology predictor), both of which are
already first-class sources in the candidate-universe merge. Empirically
the predictions channel drives ~73% of the pre-filter hits at stars ≥ 3
and is 100% PSORT-on-GO:0005886 (as of 2026-04-17), so including it
would effectively give the sequence-predictor family a third vote.
``compartments_predictions_stars_max`` is preserved as a provenance
column. See ``docs/reports/2026-04-17-jensenlab-compartments-integration.md``
for the full analysis.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from urllib.request import Request, urlopen

from accessible_surfaceome.paths import REPO_ROOT as ROOT
from accessible_surfaceome.sources._compartments_build import (
    DATASET as DATASET,
    DEFAULT_OUTPUT_DIR as DEFAULT_OUTPUT_DIR,
    ENSEMBL_XREF_DIR as ENSEMBL_XREF_DIR,
    EXPERIMENTS_COLS as EXPERIMENTS_COLS,
    INPUT_DIR as INPUT_DIR,
    INTEGRATED_COLS as INTEGRATED_COLS,
    KNOWLEDGE_COLS as KNOWLEDGE_COLS,
    MANIFEST_JSON as MANIFEST_JSON,
    OUTPUT_TSV as OUTPUT_TSV,
    POOL_STARS_THRESHOLD as POOL_STARS_THRESHOLD,
    PREDICTIONS_COLS as PREDICTIONS_COLS,
    SUMMARY_JSON as SUMMARY_JSON,
    SURFACE_TERMS as SURFACE_TERMS,
    TEXTMINING_COLS as TEXTMINING_COLS,
    _build_compartments_manifest,
    _build_compartments_summary,
    _build_per_ensp_table,
    _load_and_filter_channels,
    _map_ensps_to_uniprot,
    _per_ensp_max_stars as _per_ensp_max_stars,
    _per_ensp_surface_terms as _per_ensp_surface_terms,
    _read_channel as _read_channel,
    _restrict_to_surface_terms as _restrict_to_surface_terms,
)
from accessible_surfaceome.sources._support.ensembl_mapping import (
    load_ensembl_mapping as load_ensembl_mapping,
)
from accessible_surfaceome.sources._support.traceability import (
    USER_AGENT,
    build_file_record,
    download_binary,
    sha256_file as sha256_file,
    utc_now_iso as utc_now_iso,
    write_manifest,
)


def _build_parse_args(argv: list[str] | None) -> argparse.Namespace:
    p = argparse.ArgumentParser(
        description="Build COMPARTMENTS snapshot for the M1 merge."
    )
    p.add_argument("--input-dir", type=Path, default=INPUT_DIR)
    p.add_argument("--xref-dir", type=Path, default=ENSEMBL_XREF_DIR)
    p.add_argument("--output-dir", type=Path, default=DEFAULT_OUTPUT_DIR)
    return p.parse_args(argv)


def build_main(argv: list[str] | None = None) -> None:
    args = _build_parse_args(argv)
    in_dir: Path = args.input_dir
    out_dir: Path = args.output_dir
    out_dir.mkdir(parents=True, exist_ok=True)

    print(f"reading COMPARTMENTS channels from {in_dir.relative_to(ROOT)} ...")
    raw_counts, filtered, n_experiments_hpa_dropped = _load_and_filter_channels(in_dir)
    per_ensp, n_all_surface_term_ensps, n_dropped_below_pool = _build_per_ensp_table(
        filtered
    )
    df_out, n_unmapped, n_split = _map_ensps_to_uniprot(per_ensp, args.xref_dir)

    output_tsv = out_dir / OUTPUT_TSV
    df_out.to_csv(output_tsv, sep="\t", index=False)

    summary = _build_compartments_summary(
        raw_counts=raw_counts,
        filtered=filtered,
        n_experiments_hpa_dropped=n_experiments_hpa_dropped,
        n_all_surface_term_ensps=n_all_surface_term_ensps,
        n_per_ensp=len(per_ensp),
        n_dropped_below_pool=n_dropped_below_pool,
        n_unmapped=n_unmapped,
        n_split=n_split,
        df_out=df_out,
    )
    (out_dir / SUMMARY_JSON).write_text(
        json.dumps(summary, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )

    manifest = _build_compartments_manifest(
        in_dir=in_dir,
        xref_dir=args.xref_dir,
        output_tsv=output_tsv,
        n_output_rows=len(df_out),
        script_path=Path(__file__).relative_to(ROOT).as_posix(),
    )
    (out_dir / MANIFEST_JSON).write_text(
        json.dumps(manifest, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )

    print(
        f"wrote {output_tsv.relative_to(ROOT)}  ({len(df_out):,} rows, "
        f"{df_out['uniprot_accession'].nunique():,} unique UP primaries)"
    )
    print(
        f"  unmapped ENSPs: {n_unmapped:,}  split-ambiguous rows: {n_split:,}  "
        f"HPA experiments rows dropped: {n_experiments_hpa_dropped:,}"
    )
    print(
        f"  n_surface_flag={summary['n_surface_flag']:,}  "
        f"n_low_confidence_only={summary['n_low_confidence_only']:,}"
    )


# ---- download ----

DOWNLOAD_BASE_URL = "https://download.jensenlab.org/"
DOWNLOAD_DEFAULT_DIR = INPUT_DIR

# (filename, filter-mode, note). filter-mode "none" saves the raw bytes;
# "surface_terms" streams line-by-line and keeps rows whose go_id
# (TSV column 3, 0-indexed 2) is in SURFACE_TERMS.
DOWNLOAD_FILES: list[tuple[str, str, str]] = [
    (
        "human_compartment_integrated_full.tsv",
        "none",
        "Integrated score (0-5 stars) across all four channels per GO term.",
    ),
    (
        "human_compartment_knowledge_full.tsv",
        "none",
        "Knowledge channel: curated-literature + DB annotations (re-ingests GO / UniProt-SubCell).",
    ),
    (
        "human_compartment_experiments_full.tsv",
        "none",
        "Experiments channel (human-only); includes HPA IF rows with source=='HPA'.",
    ),
    (
        "human_compartment_textmining_full.tsv",
        "surface_terms",
        "Textmining channel: filter-at-download to SURFACE_TERMS GO IDs.",
    ),
    (
        "human_compartment_predictions_full.tsv",
        "none",
        "Predictions channel: WoLF PSORT + YLoc-HighRes. Carried as "
        "provenance only — sequence-based predictors are redundant with "
        "SURFY + DeepTMHMM in the M1 merge.",
    ),
]


def _download_fetch_raw(
    url: str, out_path: Path, force: bool
) -> tuple[str, dict[str, str]]:
    if out_path.exists() and not force:
        return "reused", {}
    data, headers = download_binary(url, timeout=600)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_bytes(data)
    return "downloaded", headers


def _download_fetch_filtered(
    url: str,
    out_path: Path,
    *,
    surface_terms: set[str],
    force: bool,
) -> tuple[str, dict[str, str], int, int]:
    """Stream ``url``, write only rows whose go_id is in ``surface_terms``.

    Returns (status, response_headers, n_upstream_rows, n_kept_rows).
    """
    if out_path.exists() and not force:
        return "reused", {}, 0, 0
    out_path.parent.mkdir(parents=True, exist_ok=True)
    req = Request(url, headers={"User-Agent": USER_AGENT})
    kept = 0
    total = 0
    with urlopen(req, timeout=1800) as response:  # noqa: S310
        headers = {
            "content_type": response.headers.get("Content-Type", ""),
            "content_length_header": response.headers.get("Content-Length", ""),
            "etag": response.headers.get("ETag", ""),
            "last_modified": response.headers.get("Last-Modified", ""),
        }
        with out_path.open("wb") as dst:
            while True:
                line_bytes = response.readline()
                if not line_bytes:
                    break
                total += 1
                try:
                    line = line_bytes.decode("utf-8")
                except UnicodeDecodeError:
                    line = line_bytes.decode("utf-8", errors="replace")
                parts = line.rstrip("\n").split("\t")
                if len(parts) < 4:
                    continue
                go_id = parts[2]
                if go_id in surface_terms:
                    dst.write(line_bytes)
                    kept += 1
    return "downloaded", headers, total, kept


def _download_parse_args(argv: list[str] | None) -> argparse.Namespace:
    p = argparse.ArgumentParser(
        description="Download JensenLab COMPARTMENTS human TSVs."
    )
    p.add_argument("--output-dir", type=Path, default=DOWNLOAD_DEFAULT_DIR)
    p.add_argument("--force", action="store_true")
    return p.parse_args(argv)


def download_main(argv: list[str] | None = None) -> None:
    args = _download_parse_args(argv)
    out_dir: Path = args.output_dir
    out_dir.mkdir(parents=True, exist_ok=True)

    records = []
    filter_stats: dict[str, dict[str, int]] = {}
    for filename, mode, note in DOWNLOAD_FILES:
        url = DOWNLOAD_BASE_URL + filename
        out_path = out_dir / filename
        if mode == "surface_terms":
            status, headers, n_upstream, n_kept = _download_fetch_filtered(
                url,
                out_path,
                surface_terms=SURFACE_TERMS,
                force=args.force,
            )
            if status == "downloaded":
                print(
                    f"{filename}: {status}  kept {n_kept:,} / {n_upstream:,} rows "
                    f"(surface GO terms only)"
                )
                filter_stats[filename] = {
                    "n_upstream_rows": n_upstream,
                    "n_kept_rows": n_kept,
                }
            else:
                print(f"{filename}: {status}  ({out_path.stat().st_size:,} bytes)")
        else:
            status, headers = _download_fetch_raw(url, out_path, args.force)
            print(f"{filename}: {status}  ({out_path.stat().st_size:,} bytes)")
        record = build_file_record(
            repo_root=ROOT,
            file_path=out_path,
            source_url=url,
            dataset=DATASET,
            taxid="9606",
            species="Homo sapiens",
            status=status,
            response_headers=headers or None,
            note=note,
        )
        if filename in filter_stats:
            record["filter"] = {
                "mode": "surface_terms",
                "surface_terms": sorted(SURFACE_TERMS),
                "n_upstream_rows": filter_stats[filename]["n_upstream_rows"],
                "n_kept_rows": filter_stats[filename]["n_kept_rows"],
                "rule": "keep line iff TSV column 3 (go_id) is in surface_terms",
            }
        records.append(record)

    manifest_path = out_dir / "download_traceability.json"
    write_manifest(
        manifest_path,
        dataset=DATASET,
        script=Path(__file__).relative_to(ROOT).as_posix(),
        records=records,
        extras={
            "base_url": DOWNLOAD_BASE_URL,
            "license": "CC-BY-4.0",
            "citation": "Binder et al., Database (Oxford), 2014, DOI: 10.1093/database/bau012",
            "star_scale": "integer 1-5; higher = more confident",
            "surface_terms": sorted(SURFACE_TERMS),
        },
    )
    print(f"wrote {manifest_path.relative_to(ROOT)}")


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser(
        "download", help="Fetch JensenLab COMPARTMENTS channel TSVs.", add_help=False
    )
    sub.add_parser(
        "build",
        help="Normalize the COMPARTMENTS snapshot for the M1 merge.",
        add_help=False,
    )
    args, remainder = parser.parse_known_args(argv)
    if args.command == "download":
        download_main(remainder)
    elif args.command == "build":
        build_main(remainder)


if __name__ == "__main__":
    main()
