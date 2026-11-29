"""Build a consolidated positive/negative control table for surfaceome QC.

This script builds a single deduplicated control panel with:
1) Positive controls from ADC benchmark targets.
2) Positive controls from Lycia/LYTAC handle targets.
3) Positive controls from the broader patent delivery-handle list.
4) Negative controls from user-specified genes plus an additional non-surface
   set selected from a parent 2,379-gene surfaceome list.

Alias resolution is done via one MyGene pass over a provided symbol universe
(for this project, typically the ~6.5k candidate universe symbols). No HGNC
fallback map is used in this resolver.

Inputs are intentionally passed as file arguments so this script can be reused
against updated control JSONs and updated parent surfaceome lists.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

import mygene
import pandas as pd

from accessible_surfaceome._controls_panel import (
    _build_record as _build_record,
    _csv_symbols as _csv_symbols,
    _extract_adc_rows as _extract_adc_rows,
    _extract_lytac_rows as _extract_lytac_rows,
    _extract_patent_handle_rows as _extract_patent_handle_rows,
    _row_aliases as _row_aliases,
    build_control_panel as build_control_panel,
)
from accessible_surfaceome.paths import REPO_ROOT as ROOT

DEFAULT_OUTPUT_TSV = (
    ROOT / "data" / "processed" / "controls" / "surfaceome_control_panel.tsv"
)
DEFAULT_OUTPUT_SUMMARY = (
    ROOT / "data" / "processed" / "controls" / "surfaceome_control_panel_summary.json"
)
DEFAULT_CANDIDATE_UNIVERSE_TSV = (
    ROOT / "data" / "processed" / "candidate_universe" / "candidate_universe.tsv"
)
DEFAULT_OPENCELL_NEGATIVE_TSV = (
    ROOT
    / "data"
    / "processed"
    / "controls"
    / "opencell_grade3_vesicles_non_membrane_in_m1.tsv"
)
DEFAULT_ADDITIONAL_NEGATIVE = (
    "RPN2,GALNT1,ST3GAL1,ST3GAL4,TMED4,EXTL2,DMXL2,GPR137B,LMAN2"
)
DEFAULT_SPECIFIED_NEGATIVE = "ABCB9,KRAS"


def _build_parse_args(argv: list[str] | None) -> argparse.Namespace:
    """Parse CLI arguments."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--controls-json",
        type=Path,
        required=True,
        help="Path to canonical delivery positive controls JSON.",
    )
    parser.add_argument(
        "--surfaceome-csv",
        type=Path,
        required=True,
        help="Path to parent surfaceome_expressed.csv (~2,379 genes).",
    )
    parser.add_argument(
        "--mygene-symbol-universe-tsv",
        type=Path,
        default=DEFAULT_CANDIDATE_UNIVERSE_TSV,
        help=(
            "TSV/CSV with `gene_symbol` column used to build one-pass MyGene "
            "alias index (default: candidate_universe.tsv)."
        ),
    )
    parser.add_argument(
        "--opencell-negative-tsv",
        type=Path,
        default=DEFAULT_OPENCELL_NEGATIVE_TSV,
        help=(
            "TSV with OpenCell-derived negative-control candidates. Expected "
            "columns: gene_symbol, proposed_negative_addition. Rows with "
            "proposed_negative_addition == yes are appended as negatives."
        ),
    )
    parser.add_argument(
        "--output-tsv",
        type=Path,
        default=DEFAULT_OUTPUT_TSV,
        help=f"Output TSV path (default: {DEFAULT_OUTPUT_TSV})",
    )
    parser.add_argument(
        "--output-summary",
        type=Path,
        default=DEFAULT_OUTPUT_SUMMARY,
        help=f"Output summary JSON path (default: {DEFAULT_OUTPUT_SUMMARY})",
    )
    parser.add_argument(
        "--additional-negative-genes",
        default=DEFAULT_ADDITIONAL_NEGATIVE,
        help=(
            "Comma-separated extra likely non-surface genes from the parent "
            "surfaceome list."
        ),
    )
    parser.add_argument(
        "--specified-negative-genes",
        default=DEFAULT_SPECIFIED_NEGATIVE,
        help="Comma-separated explicitly requested non-surface negatives.",
    )
    return parser.parse_args(argv)


def _load_gene_symbols(table_path: Path) -> list[str]:
    """Load uppercase gene symbols from a CSV/TSV table."""
    if table_path.suffix.lower() == ".tsv":
        table = pd.read_csv(table_path, sep="\t")
    else:
        table = pd.read_csv(table_path)
    if "gene_symbol" not in table.columns:
        raise ValueError(f"{table_path} missing required column: gene_symbol")
    symbols = sorted(
        {
            str(symbol).strip().upper()
            for symbol in table["gene_symbol"].astype(str)
            if str(symbol).strip()
        }
    )
    return symbols


def _load_opencell_negative_genes(table_path: Path) -> list[str]:
    """Load OpenCell-derived negative genes with proposed_negative_addition=yes."""
    if not table_path.exists():
        return []
    table = pd.read_csv(table_path, sep="\t")
    required = {"gene_symbol", "proposed_negative_addition"}
    missing = required.difference(table.columns)
    if missing:
        raise ValueError(
            f"{table_path} missing required columns: {', '.join(sorted(missing))}"
        )
    flagged = table[
        table["proposed_negative_addition"]
        .astype(str)
        .str.strip()
        .str.lower()
        .eq("yes")
    ]
    return sorted(
        {
            str(symbol).strip().upper()
            for symbol in flagged["gene_symbol"].astype(str)
            if str(symbol).strip()
        }
    )


def _build_mygene_alias_index(
    symbols: list[str],
) -> tuple[dict[str, str], dict[str, int]]:
    """Resolve aliases with one MyGene query pass over the symbol universe."""
    mg = mygene.MyGeneInfo()
    symbol_set = set(symbols)
    hits = mg.querymany(
        symbols,
        scopes="symbol,alias,prev_symbol",
        fields="symbol,alias,prev_symbol",
        species="human",
        as_dataframe=False,
        returnall=False,
        verbose=False,
    )

    alias_to_symbols: dict[str, set[str]] = {}
    resolved_hits = 0
    notfound_hits = 0
    for hit in hits:
        if not isinstance(hit, dict):
            continue
        query_symbol = str(hit.get("query", "")).strip().upper()
        if query_symbol not in symbol_set:
            continue
        if hit.get("notfound"):
            notfound_hits += 1
            continue
        symbol = str(hit.get("symbol", "")).strip().upper()
        if not symbol:
            continue
        resolved_hits += 1
        raw_aliases = hit.get("alias", [])
        if isinstance(raw_aliases, str):
            alias_values = [raw_aliases]
        elif isinstance(raw_aliases, list):
            alias_values = raw_aliases
        else:
            alias_values = []
        aliases = [symbol, *alias_values]
        for alias in aliases:
            alias_symbol = str(alias).strip().upper()
            if not alias_symbol:
                continue
            alias_to_symbols.setdefault(alias_symbol, set()).add(query_symbol)

    alias_to_symbol: dict[str, str] = {}
    ambiguous_aliases = 0
    for alias_symbol, mapped_symbols in alias_to_symbols.items():
        if len(mapped_symbols) == 1:
            alias_to_symbol[alias_symbol] = next(iter(mapped_symbols))
        else:
            ambiguous_aliases += 1

    stats = {
        "n_query_symbols": len(symbols),
        "n_hits_resolved": resolved_hits,
        "n_hits_notfound": notfound_hits,
        "n_aliases_unique": len(alias_to_symbol),
        "n_aliases_ambiguous": ambiguous_aliases,
    }
    return alias_to_symbol, stats


def build_main(argv: list[str] | None = None) -> None:
    """CLI entrypoint for the controls panel builder."""
    args = _build_parse_args(argv)
    controls_json = args.controls_json.expanduser().resolve()
    surfaceome_csv = args.surfaceome_csv.expanduser().resolve()
    mygene_symbol_universe_tsv = args.mygene_symbol_universe_tsv.expanduser().resolve()
    output_tsv = args.output_tsv.expanduser().resolve()
    output_summary = args.output_summary.expanduser().resolve()
    opencell_negative_tsv = args.opencell_negative_tsv.expanduser().resolve()
    additional_negative_genes = _csv_symbols(args.additional_negative_genes)
    opencell_negative_genes = _load_opencell_negative_genes(opencell_negative_tsv)
    specified_negative_genes = _csv_symbols(args.specified_negative_genes)
    mygene_symbols = _load_gene_symbols(mygene_symbol_universe_tsv)
    mygene_alias_to_symbol, mygene_stats = _build_mygene_alias_index(mygene_symbols)

    panel = build_control_panel(
        controls_json=controls_json,
        surfaceome_csv=surfaceome_csv,
        additional_negative_genes=additional_negative_genes,
        opencell_negative_genes=opencell_negative_genes,
        specified_negative_genes=specified_negative_genes,
        mygene_symbol_universe=mygene_symbols,
        mygene_alias_to_symbol=mygene_alias_to_symbol,
    )

    output_tsv.parent.mkdir(parents=True, exist_ok=True)
    panel.to_csv(output_tsv, sep="\t", index=False)

    summary = {
        "output": str(output_tsv),
        "n_rows": int(len(panel)),
        "n_positive_surfaceome": int(
            (panel["control_class"] == "positive_surfaceome").sum()
        ),
        "n_negative_non_surfaceome": int(
            (panel["control_class"] == "negative_non_surfaceome").sum()
        ),
        "n_missing_from_parent_surfaceome_2379": int(
            (panel["in_parent_surfaceome_2379"] == "no").sum()
        ),
        "n_present_in_m1_candidate_universe": int(
            (panel["in_m1_candidate_universe"] == "yes").sum()
        ),
        "n_pinned_specified_negative_controls": int(
            (panel["is_pinned_specified_negative"] == "yes").sum()
        ),
        "n_opencell_vesicles_grade3_negative_controls": int(
            panel["control_group"]
            .str.contains("opencell_grade3_vesicles_non_membrane_in_m1", regex=False)
            .sum()
        ),
        "opencell_negative_tsv": str(opencell_negative_tsv),
        "mygene_symbol_universe_tsv": str(mygene_symbol_universe_tsv),
        "mygene_stats": mygene_stats,
        "n_mygene_alias_matches": int(
            (panel["lookup_match_source"] == "mygene_alias").sum()
        ),
    }
    output_summary.write_text(json.dumps(summary, indent=2) + "\n")

    print(json.dumps(summary, indent=2))
    print(f"Wrote {output_tsv}")
    print(f"Wrote {output_summary}")


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("build", help="Build the snapshot for the M1 merge.", add_help=False)
    args, remainder = parser.parse_known_args(argv)
    if args.command == "build":
        build_main(remainder)


if __name__ == "__main__":
    main()
