"""HPA: download the bulk subcellular-location TSV and normalize it.

Two subcommands::

    python -m accessible_surfaceome.sources.hpa download
    python -m accessible_surfaceome.sources.hpa build

``download`` fetches https://www.proteinatlas.org/download/tsv/subcellular_location.tsv.zip
(v25.0, ~250 KB zipped, 13,604 rows) into
``data/external/hpa_subcellular_location/`` (raw zip + extracted TSV +
download_traceability.json). License: CC-BY-SA-3.0.

``build`` normalizes that snapshot for the M1 candidate-universe merge.

Scoped to **therapeutic-delivery-relevant surface annotations** (ADC /
CAR-T / mRNA-LNP targeting). See the companion report
``docs/reports/2026-04-17-hpa-therapeutic-delivery-refinement.md`` for
the design rationale and the Codex-review findings that motivated it.

Input:
- ``data/external/hpa_subcellular_location/subcellular_location.tsv``
  (fetched by ``download_hpa_subcellular_location.py``; v25.0, 13,603 rows)
- ``data/external/uniprot_ensembl_xrefs/ensg_to_uniprot.tsv``
  (fetched by ``download_uniprot_ensembl_xrefs.py``)

Output: ``data/processed/hpa/hpa_human_snapshot.tsv`` — one row per
(UniProt primary accession, ENSG) pair, restricted to the
**surface-candidate pool**.

Pool admission (row is kept in the snapshot) — mirrors how ``_load_surfy``
drops non-surface rows before the merge:

- "Plasma membrane" in ``Main location`` / ``Additional location``, OR
- "Cell Junctions" in ``Main location`` / ``Additional location`` — ADC-
  accessible epithelial junction proteins (cadherins, claudins, JAM,
  occludin, desmosomal cadherins) have legitimate extracellular domains
  and would otherwise be under-represented at M1, OR
- Non-empty ``Extracellular location`` — retained for provenance only
  (secreted predictions; flag=0 unless corroborated by PM/junction).

Focal adhesion, Vesicles, Endosomes, Lysosomes **alone** do NOT admit a
row to the pool — those are the ABCB9-class false positives the project
was built to avoid. When they co-occur with PM or junction evidence they
are surfaced via ``hpa_trafficking_associated = 1`` for downstream LLM
adjudication.

Flag rule (``hpa_surface_flag = 1``) — uses per-tier PM/junction
reliability, NOT the gene-wide ``Reliability`` column (which can report
e.g. "Supported" for a gene whose strong localization is nuclear while
the PM call lands only in ``Uncertain``):

    hpa_surface_flag = (hpa_pm_accessible == 1 OR hpa_junctional == 1)

with

    hpa_pm_accessible  = PM appears in Enhanced / Supported / Approved tier
    hpa_junctional     = Cell Junctions appears in Enhanced / Supported / Approved tier

Secreted-only rows (non-empty ``Extracellular location`` with no PM and
no junction evidence) are explicitly **not flagged** — HPA's
"Extracellular location" column is populated entirely by
"Predicted to be secreted" (sequence-based, not IF evidence), so every
row there is a signal-peptide prediction recapitulated, not an
experimental surface call. Secreted-only rows stay in the pool with
``hpa_secreted_only = 1`` for provenance.

Per-row derived columns (emitted verbatim as provenance):

- **Per-tier PM booleans**: ``hpa_pm_in_{enhanced,supported,approved,uncertain}``
- **Per-tier junction booleans**: ``hpa_cj_in_{enhanced,supported,approved,uncertain}``
- **Summaries**: ``hpa_pm_reliability``, ``hpa_junction_reliability``
  — enum {"enhanced","supported","approved","uncertain",""} picked from
  the highest tier where the respective location appears
- **States for downstream LLM pipeline**: ``hpa_pm_accessible``,
  ``hpa_junctional``, ``hpa_secreted_only``,
  ``hpa_trafficking_associated``
- **Gene-wide**: ``hpa_reliability``, ``hpa_low_confidence_only``
  (1 iff in pool but ``hpa_surface_flag = 0``), ``hpa_locations``,
  ``hpa_go_ids``
- **Split-mapping ambiguity**: ``hpa_split_mapping_ambiguous``
"""

from __future__ import annotations

import argparse
import json
import zipfile
from pathlib import Path

from accessible_surfaceome.paths import REPO_ROOT as ROOT
from accessible_surfaceome.sources._hpa_build import (
    DATASET as DATASET,
    DEFAULT_OUTPUT_DIR as DEFAULT_OUTPUT_DIR,
    DOWNLOAD_DATASET as DOWNLOAD_DATASET,
    DOWNLOAD_DEFAULT_DIR as DOWNLOAD_DEFAULT_DIR,
    DOWNLOAD_TSV_NAME as DOWNLOAD_TSV_NAME,
    DOWNLOAD_URL as DOWNLOAD_URL,
    DOWNLOAD_ZIP_NAME as DOWNLOAD_ZIP_NAME,
    ENSEMBL_XREF_DIR as ENSEMBL_XREF_DIR,
    FLAG_ELIGIBLE_TIER_KEYS as FLAG_ELIGIBLE_TIER_KEYS,
    GO_ID_RE as GO_ID_RE,
    HPA_INPUT_TSV as HPA_INPUT_TSV,
    MANIFEST_JSON as MANIFEST_JSON,
    OUTPUT_TSV as OUTPUT_TSV,
    SUMMARY_JSON as SUMMARY_JSON,
    TIER_COLS as TIER_COLS,
    TIER_KEYS as TIER_KEYS,
    TRAFFICKING_LOCATIONS as TRAFFICKING_LOCATIONS,
    _annotate_and_filter_hpa_pool,
    _best_tier as _best_tier,
    _build_hpa_manifest,
    _build_hpa_summary,
    _combine_locations as _combine_locations,
    _derive_per_tier as _derive_per_tier,
    _extract_go_ids as _extract_go_ids,
    _has_any_location as _has_any_location,
    _has_location as _has_location,
    _map_ensgs_to_uniprot,
    _read_and_validate_hpa_input,
)
from accessible_surfaceome.sources._support.ensembl_mapping import (
    load_ensembl_mapping as load_ensembl_mapping,
)
from accessible_surfaceome.sources._support.traceability import (
    build_file_record as build_file_record,
    download_binary as download_binary,
    sha256_file as sha256_file,
    utc_now_iso as utc_now_iso,
    write_manifest as write_manifest,
)


def _build_parse_args(argv: list[str] | None) -> argparse.Namespace:
    p = argparse.ArgumentParser(description="Build HPA snapshot for the M1 merge.")
    p.add_argument("--input-tsv", type=Path, default=HPA_INPUT_TSV)
    p.add_argument("--xref-dir", type=Path, default=ENSEMBL_XREF_DIR)
    p.add_argument("--output-dir", type=Path, default=DEFAULT_OUTPUT_DIR)
    return p.parse_args(argv)


def build_main(argv: list[str] | None = None) -> None:
    args = _build_parse_args(argv)
    input_path: Path = args.input_tsv
    out_dir: Path = args.output_dir
    out_dir.mkdir(parents=True, exist_ok=True)

    if not input_path.exists():
        raise FileNotFoundError(
            f"HPA input missing: {input_path}. Run "
            "`uv run python -m accessible_surfaceome.sources.hpa download` first."
        )

    df = _read_and_validate_hpa_input(input_path)
    ensg_map, _ensp_map = load_ensembl_mapping(args.xref_dir)
    print(f"  loaded ENSG mapping ({len(ensg_map):,} ENSGs → UniProt)")

    df_pool, n_pre_pool_filter, n_dropped_non_surface = _annotate_and_filter_hpa_pool(
        df
    )
    df_out, n_unmapped, n_split = _map_ensgs_to_uniprot(df_pool, ensg_map)

    output_tsv = out_dir / OUTPUT_TSV
    df_out.to_csv(output_tsv, sep="\t", index=False)

    summary = _build_hpa_summary(
        input_path=input_path,
        df_pool=df_pool,
        df_out=df_out,
        n_pre_pool_filter=n_pre_pool_filter,
        n_dropped_non_surface=n_dropped_non_surface,
        n_unmapped=n_unmapped,
        n_split=n_split,
    )
    (out_dir / SUMMARY_JSON).write_text(
        json.dumps(summary, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )

    manifest = _build_hpa_manifest(
        input_path=input_path,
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
    print(f"  unmapped ENSGs: {n_unmapped:,}  split-ambiguous rows: {n_split:,}")
    print(
        f"  n_surface_flag={summary['n_surface_flag']:,}  "
        f"n_pm_accessible={summary['n_pm_accessible']:,}  "
        f"n_junctional={summary['n_junctional']:,}  "
        f"n_secreted_only={summary['n_secreted_only']:,}  "
        f"n_trafficking_associated={summary['n_trafficking_associated']:,}"
    )


def _download_fetch(
    url: str, out_path: Path, force: bool
) -> tuple[str, dict[str, str]]:
    if out_path.exists() and not force:
        return "reused", {}
    data, headers = download_binary(url, timeout=300)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_bytes(data)
    return "downloaded", headers


def _download_extract_zip(zip_path: Path, out_dir: Path) -> Path:
    """Extract the single TSV member of the zip to ``out_dir``."""
    with zipfile.ZipFile(zip_path, "r") as zf:
        members = [n for n in zf.namelist() if n.endswith(".tsv")]
        if len(members) != 1:
            raise RuntimeError(
                f"Expected exactly one .tsv member in {zip_path}; got {members}"
            )
        member = members[0]
        target = out_dir / DOWNLOAD_TSV_NAME
        with zf.open(member) as src, target.open("wb") as dst:
            dst.write(src.read())
        return target


def _download_parse_args(argv: list[str] | None) -> argparse.Namespace:
    p = argparse.ArgumentParser(
        description="Download HPA subcellular-location bulk file."
    )
    p.add_argument("--output-dir", type=Path, default=DOWNLOAD_DEFAULT_DIR)
    p.add_argument("--force", action="store_true")
    return p.parse_args(argv)


def download_main(argv: list[str] | None = None) -> None:
    args = _download_parse_args(argv)
    out_dir: Path = args.output_dir
    out_dir.mkdir(parents=True, exist_ok=True)

    zip_path = out_dir / DOWNLOAD_ZIP_NAME
    status, headers = _download_fetch(DOWNLOAD_URL, zip_path, args.force)
    print(f"{DOWNLOAD_ZIP_NAME}: {status}  ({zip_path.stat().st_size:,} bytes)")

    tsv_path = _download_extract_zip(zip_path, out_dir)
    print(f"extracted {DOWNLOAD_TSV_NAME}  ({tsv_path.stat().st_size:,} bytes)")

    records = [
        build_file_record(
            repo_root=ROOT,
            file_path=zip_path,
            source_url=DOWNLOAD_URL,
            dataset=DOWNLOAD_DATASET,
            taxid="9606",
            species="Homo sapiens",
            status=status,
            response_headers=headers or None,
            note="Raw HPA subcellular-location bulk file (CC-BY-SA-3.0).",
        ),
        build_file_record(
            repo_root=ROOT,
            file_path=tsv_path,
            source_url=DOWNLOAD_URL,
            dataset=DOWNLOAD_DATASET,
            taxid="9606",
            species="Homo sapiens",
            status="derived",
            note=f"Extracted from {DOWNLOAD_ZIP_NAME} for direct downstream reads.",
        ),
    ]
    manifest_path = out_dir / "download_traceability.json"
    write_manifest(
        manifest_path,
        dataset=DOWNLOAD_DATASET,
        script=Path(__file__).relative_to(ROOT).as_posix(),
        records=records,
        extras={
            "source_url": DOWNLOAD_URL,
            "license": "CC-BY-SA-3.0",
        },
    )
    print(f"wrote {manifest_path.relative_to(ROOT)}")


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser(
        "download", help="Fetch HPA subcellular-location bulk file.", add_help=False
    )
    sub.add_parser(
        "build", help="Normalize the HPA snapshot for the M1 merge.", add_help=False
    )
    args, remainder = parser.parse_known_args(argv)
    if args.command == "download":
        download_main(remainder)
    elif args.command == "build":
        build_main(remainder)


if __name__ == "__main__":
    main()
