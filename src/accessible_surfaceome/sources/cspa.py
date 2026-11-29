"""Normalize the CSPA (Cell Surface Protein Atlas) snapshot for M1 merge.

Input: ``data/raw/S1_File.xlsx`` — the PLOS ONE 2015 supplementary workbook
from Bausch-Fluck et al., containing six tables. This script uses:

- ``Table_A`` — per-experiment detection rows (24,445 rows for human + mouse);
  collapsed here to one row per (organism, UniProt accession).
- ``Table_B`` — 1,492 human proteins with CSPA category
  (``1 - high confidence`` / ``2 - putative`` / ``3 - unspecific``), CD number,
  ENTREZ gene ID, and a 47-column cell-type detection matrix.

Output: ``data/processed/cspa/cspa_human_snapshot.tsv`` — one row per human
UniProt primary accession with:

- identifiers: ``uniprot_accession``, ``uniprot_entry_name`` (from Table_A),
  ``gene_symbol`` (ENTREZ), ``entrez_gene_id``, ``cd_number``
- detection summary: ``cspa_n_experiments`` (rows in Table_A),
  ``cspa_max_protein_probability``, ``cspa_max_unique_peps``,
  ``cspa_cell_type_count`` (from Table_B "Protein count")
- classification: ``cspa_category`` + derived boolean flags
  ``cspa_is_high_confidence``, ``cspa_is_putative``, ``cspa_is_unspecific``,
  ``cspa_is_detected``

A mouse counterpart is emitted as ``cspa_mouse_snapshot.tsv`` for future
cross-species work. Mouse rows use Table_A only (Table_B in this workbook is
human-scoped).

Also writes:
- ``cspa_build_summary.json`` — row counts, category distributions
- ``cspa_build_traceability.json`` — source file SHA256, capture time
"""

from __future__ import annotations

import argparse
import json
import warnings
from pathlib import Path
from typing import Any

import pandas as pd

from accessible_surfaceome.paths import REPO_ROOT as ROOT
from accessible_surfaceome.sources._support.traceability import (
    sha256_file,
    utc_now_iso,
)

DATASET = "cspa"
DEFAULT_INPUT = ROOT / "data" / "raw" / "S1_File.xlsx"
DEFAULT_OUTPUT_DIR = ROOT / "data" / "processed" / "cspa"
HUMAN_TSV = "cspa_human_snapshot.tsv"
MOUSE_TSV = "cspa_mouse_snapshot.tsv"
SUMMARY_JSON = "cspa_build_summary.json"
MANIFEST_JSON = "cspa_build_traceability.json"
SOURCE_URL = (
    "https://journals.plos.org/plosone/article/file?id=10.1371/journal.pone.0121314.s002"
    "&type=supplementary"
)

_EXPECTED_TABLE_A_COLS = {
    "organism",
    "Experiment tag",
    "ID_link",
    "CD",
    "ENTREZ ac",
    "ENTREZ gene symbol",
    "UP_entry_name",
    "count detection in different cell types",
    "protein probability",
    "num unique peps",
}

_EXPECTED_TABLE_B_COLS = {
    "Organisme",
    "ID_link",
    "CSPA category",
    "CD",
    "ENTREZ geneID",
    "Protein count",
}

_OUTPUT_COLS = [
    "uniprot_accession",
    "uniprot_entry_name",
    "gene_symbol",
    "entrez_gene_id",
    "cd_number",
    "cspa_category",
    "cspa_is_detected",
    "cspa_is_high_confidence",
    "cspa_is_putative",
    "cspa_is_unspecific",
    "cspa_n_experiments",
    "cspa_n_unique_experiments",
    "cspa_max_protein_probability",
    "cspa_max_unique_peps",
    "cspa_cell_type_count",
]


def _collapse_table_a(a: pd.DataFrame, organism: str) -> pd.DataFrame:
    """Collapse Table_A to one row per UniProt accession for a given organism."""
    sub = a[a["organism"] == organism].copy()
    grouped = (
        sub.groupby("ID_link", as_index=False)
        .agg(
            cspa_n_experiments=("Experiment tag", "count"),
            cspa_n_unique_experiments=("Experiment tag", "nunique"),
            cspa_max_protein_probability=("protein probability", "max"),
            cspa_max_unique_peps=("num unique peps", "max"),
            gene_symbol=("ENTREZ gene symbol", "first"),
            uniprot_entry_name=("UP_entry_name", "first"),
            entrez_gene_id=("ENTREZ ac", "first"),
        )
        .rename(columns={"ID_link": "uniprot_accession"})
    )
    return grouped


def _categorize(cat_str: str) -> dict[str, int]:
    low = str(cat_str or "").lower()
    return {
        "cspa_is_high_confidence": int("high" in low and "confidence" in low),
        "cspa_is_putative": int("putative" in low),
        "cspa_is_unspecific": int("unspecific" in low),
    }


def _read_and_validate_workbook(input_path: Path) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Read Table_A and Table_B from the CSPA workbook and validate schema."""
    print(f"reading {input_path} (Table_A, Table_B) ...")
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        a = pd.read_excel(input_path, sheet_name="Table_A")
        b = pd.read_excel(input_path, sheet_name="Table_B")

    # Normalize column names (Table_B has a few with embedded newlines/whitespace)
    b.columns = [str(c).strip() for c in b.columns]

    missing_a = _EXPECTED_TABLE_A_COLS - set(a.columns)
    if missing_a:
        raise RuntimeError(f"Table_A column drift; missing: {sorted(missing_a)}")

    missing_b = _EXPECTED_TABLE_B_COLS - set(b.columns)
    if missing_b:
        raise RuntimeError(f"Table_B column drift; missing: {sorted(missing_b)}")
    return a, b


def _build_human_snapshot(a: pd.DataFrame, b: pd.DataFrame) -> pd.DataFrame:
    """Collapse Table_A for human and join Table_B category metadata."""
    human = _collapse_table_a(a, "Human")
    b_meta = b.rename(
        columns={
            "ID_link": "uniprot_accession",
            "CSPA category": "cspa_category",
            "CD": "cd_number",
            "ENTREZ geneID": "entrez_gene_id_table_b",
            "Protein count": "cspa_cell_type_count",
        }
    )[
        [
            "uniprot_accession",
            "cspa_category",
            "cd_number",
            "entrez_gene_id_table_b",
            "cspa_cell_type_count",
        ]
    ]

    human = human.merge(b_meta, on="uniprot_accession", how="left")

    # prefer Table_B entrez when present (canonical in category table)
    human["entrez_gene_id"] = human["entrez_gene_id_table_b"].combine_first(
        human["entrez_gene_id"]
    )
    human = human.drop(columns=["entrez_gene_id_table_b"])

    for col in ["cspa_category", "cd_number", "uniprot_entry_name", "gene_symbol"]:
        human[col] = human[col].astype(object).where(human[col].notna(), "")

    derived = human["cspa_category"].apply(_categorize).apply(pd.Series)
    human = pd.concat([human, derived], axis=1)
    human["cspa_is_detected"] = 1

    return human[_OUTPUT_COLS].sort_values("uniprot_accession").reset_index(drop=True)


def _build_mouse_snapshot(a: pd.DataFrame) -> pd.DataFrame:
    """Collapse Table_A for mouse (detection only; no category table in workbook)."""
    mouse = _collapse_table_a(a, "Mouse")
    mouse["cspa_category"] = ""
    mouse["cd_number"] = ""
    mouse["cspa_cell_type_count"] = pd.NA
    mouse["cspa_is_detected"] = 1
    mouse["cspa_is_high_confidence"] = 0
    mouse["cspa_is_putative"] = 0
    mouse["cspa_is_unspecific"] = 0
    return mouse[_OUTPUT_COLS].sort_values("uniprot_accession").reset_index(drop=True)


def _build_cspa_summary(
    *,
    input_path: Path,
    human: pd.DataFrame,
    mouse: pd.DataFrame,
    n_table_a: int,
    n_table_b: int,
    human_cat_counts: dict[Any, int],
) -> dict[str, Any]:
    """Assemble the CSPA build summary payload."""
    return {
        "source_file": str(input_path.relative_to(ROOT)),
        "source_url": SOURCE_URL,
        "source_sha256": sha256_file(input_path),
        "source_size_bytes": input_path.stat().st_size,
        "human": {
            "n_proteins": int(len(human)),
            "n_unique_accession": int(human["uniprot_accession"].nunique()),
            "n_with_category": int((human["cspa_category"] != "").sum()),
            "n_high_confidence": int(human["cspa_is_high_confidence"].sum()),
            "n_putative": int(human["cspa_is_putative"].sum()),
            "n_unspecific": int(human["cspa_is_unspecific"].sum()),
            "cspa_category_counts": human_cat_counts,
        },
        "mouse": {
            "n_proteins": int(len(mouse)),
            "n_unique_accession": int(mouse["uniprot_accession"].nunique()),
        },
        "table_a_rows_total": int(n_table_a),
        "table_b_rows_total": int(n_table_b),
        "generated_at_utc": utc_now_iso(),
    }


def _build_cspa_manifest(
    *,
    input_path: Path,
    human_tsv: Path,
    mouse_tsv: Path,
    n_human: int,
    n_mouse: int,
    script_path: str,
) -> dict[str, Any]:
    """Assemble the CSPA build traceability manifest."""
    return {
        "dataset": DATASET,
        "generated_at_utc": utc_now_iso(),
        "script": script_path,
        "source": {
            "url": SOURCE_URL,
            "local_path": str(input_path.relative_to(ROOT)),
            "sheets_used": ["Table_A", "Table_B"],
            "sha256": sha256_file(input_path),
            "size_bytes": input_path.stat().st_size,
        },
        "outputs": {
            HUMAN_TSV: {
                "local_path": str(human_tsv.relative_to(ROOT)),
                "sha256": sha256_file(human_tsv),
                "size_bytes": human_tsv.stat().st_size,
                "n_rows": int(n_human),
                "primary_key": "uniprot_accession",
            },
            MOUSE_TSV: {
                "local_path": str(mouse_tsv.relative_to(ROOT)),
                "sha256": sha256_file(mouse_tsv),
                "size_bytes": mouse_tsv.stat().st_size,
                "n_rows": int(n_mouse),
                "primary_key": "uniprot_accession",
            },
        },
        "derived_columns": [
            {
                "name": "cspa_is_detected",
                "rule": "1 for all rows (presence in Table_A)",
            },
            {
                "name": "cspa_is_high_confidence",
                "rule": "1 iff 'high confidence' in cspa_category",
            },
            {"name": "cspa_is_putative", "rule": "1 iff 'putative' in cspa_category"},
            {
                "name": "cspa_is_unspecific",
                "rule": "1 iff 'unspecific' in cspa_category",
            },
        ],
    }


def _build_parse_args(argv: list[str] | None) -> argparse.Namespace:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--input", type=Path, default=DEFAULT_INPUT)
    p.add_argument("--output-dir", type=Path, default=DEFAULT_OUTPUT_DIR)
    return p.parse_args(argv)


def build_main(argv: list[str] | None = None) -> None:
    args = _build_parse_args(argv)
    input_path: Path = args.input
    out_dir: Path = args.output_dir
    out_dir.mkdir(parents=True, exist_ok=True)

    if not input_path.exists():
        raise FileNotFoundError(f"CSPA source not found: {input_path}")

    a, b = _read_and_validate_workbook(input_path)
    human = _build_human_snapshot(a, b)
    mouse = _build_mouse_snapshot(a)

    human_tsv = out_dir / HUMAN_TSV
    human.to_csv(human_tsv, sep="\t", index=False)
    mouse_tsv = out_dir / MOUSE_TSV
    mouse.to_csv(mouse_tsv, sep="\t", index=False)

    human_cat_counts = {
        k: int(v)
        for k, v in human["cspa_category"].value_counts(dropna=False).to_dict().items()
    }
    summary = _build_cspa_summary(
        input_path=input_path,
        human=human,
        mouse=mouse,
        n_table_a=len(a),
        n_table_b=len(b),
        human_cat_counts=human_cat_counts,
    )
    (out_dir / SUMMARY_JSON).write_text(
        json.dumps(summary, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )

    manifest = _build_cspa_manifest(
        input_path=input_path,
        human_tsv=human_tsv,
        mouse_tsv=mouse_tsv,
        n_human=len(human),
        n_mouse=len(mouse),
        script_path=Path(__file__).relative_to(ROOT).as_posix(),
    )
    (out_dir / MANIFEST_JSON).write_text(
        json.dumps(manifest, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )

    print(f"wrote {human_tsv}  ({len(human):,} proteins)")
    print(f"wrote {mouse_tsv}  ({len(mouse):,} proteins)")
    print(f"  human category counts: {human_cat_counts}")
    print(
        f"  high_confidence={summary['human']['n_high_confidence']:,}  "
        f"putative={summary['human']['n_putative']:,}  "
        f"unspecific={summary['human']['n_unspecific']:,}"
    )


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("build", help="Build the snapshot for the M1 merge.", add_help=False)
    args, remainder = parser.parse_known_args(argv)
    if args.command == "build":
        build_main(remainder)


if __name__ == "__main__":
    main()
