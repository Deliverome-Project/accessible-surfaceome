"""Control-panel assembly, aggregation, and lookup matching helpers."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pandas as pd

_LOOKUP_COLS = [
    "gene_symbol",
    "surfaceome_label",
    "label_source",
    "uniprot_id",
    "uniprot_subcellular",
    "has_cell_membrane_uniprot",
    "passes_topology_gate",
]

_ORDERED_COLS = [
    "gene_symbol",
    "gene_symbol_aliases",
    "matched_surfaceome_gene_symbol",
    "lookup_match_source",
    "lookup_match_input_symbol",
    "target_name",
    "control_class",
    "control_group",
    "is_pinned_specified_negative",
    "in_m1_candidate_universe",
    "matched_m1_gene_symbol",
    "m1_match_source",
    "in_parent_surfaceome_2379",
    "surfaceome_label",
    "label_source",
    "uniprot_id",
    "has_cell_membrane_uniprot",
    "passes_topology_gate",
    "uniprot_subcellular",
    "provenance",
    "source_note",
]


def _csv_symbols(raw: str) -> list[str]:
    """Parse comma-separated symbols into uppercase tokens."""
    return [token.strip().upper() for token in raw.split(",") if token.strip()]


def _extract_adc_rows(positive_controls: dict[str, Any]) -> list[dict[str, Any]]:
    """Return ADC benchmark rows."""
    return list(positive_controls["tumor_adc_targets"])


def _extract_lytac_rows(positive_controls: dict[str, Any]) -> list[dict[str, Any]]:
    """Return Lycia/LYTAC handle rows plus IGF2R (CI-M6PR handle)."""
    patent_rows = list(positive_controls["patent_delivery_handles"])
    lycia_rows = [
        row
        for row in patent_rows
        if "lycia handle list" in str(row.get("notes", "")).lower()
    ]

    igf2r_rows = [
        row
        for row in positive_controls["bbb_rmt_targets"]
        if str(row.get("gene_symbol", "")).upper() == "IGF2R"
    ]
    return lycia_rows + igf2r_rows


def _extract_patent_handle_rows(
    positive_controls: dict[str, Any],
) -> list[dict[str, Any]]:
    """Return the full broader patent delivery-handle list."""
    return list(positive_controls["patent_delivery_handles"])


def _row_aliases(row: dict[str, Any]) -> list[str]:
    """Return normalized alias symbols from a control row."""
    raw_aliases = row.get("aliases", [])
    if isinstance(raw_aliases, str):
        return _csv_symbols(raw_aliases)
    if isinstance(raw_aliases, list):
        return [
            str(alias).strip().upper() for alias in raw_aliases if str(alias).strip()
        ]
    return []


def _build_record(
    *,
    gene_symbol: str,
    target_name: str,
    control_class: str,
    control_group: str,
    provenance: str,
    source_note: str,
    aliases: list[str] | None = None,
) -> dict[str, str]:
    """Create one control row."""
    alias_values = aliases or []
    alias_symbols = sorted(
        {alias.strip().upper() for alias in alias_values if alias and alias.strip()}
    )
    return {
        "gene_symbol": gene_symbol.upper(),
        "gene_symbol_aliases": ";".join(alias_symbols),
        "target_name": target_name,
        "control_class": control_class,
        "control_group": control_group,
        "provenance": provenance,
        "source_note": source_note,
    }


def _collect_positive_records(
    positive_controls: dict[str, Any],
) -> list[dict[str, str]]:
    """Collect positive control records from ADC, LYTAC, and patent lists."""
    records: list[dict[str, str]] = []
    for row in _extract_adc_rows(positive_controls):
        records.append(
            _build_record(
                gene_symbol=str(row.get("gene_symbol", "")),
                target_name=str(row.get("target_name", "")),
                control_class="positive_surfaceome",
                control_group="adc_benchmark",
                provenance=(
                    "canonical_delivery_positive_controls.controls.json:"
                    "positive_controls.tumor_adc_targets"
                ),
                source_note=str(row.get("notes", "")),
                aliases=_row_aliases(row),
            )
        )

    for row in _extract_lytac_rows(positive_controls):
        records.append(
            _build_record(
                gene_symbol=str(row.get("gene_symbol", "")),
                target_name=str(row.get("target_name", "")),
                control_class="positive_surfaceome",
                control_group="lytac_benchmark",
                provenance=(
                    "canonical_delivery_positive_controls.controls.json "
                    "(Lycia WO2024155750A1 handles + IGF2R/CI-M6PR handle)"
                ),
                source_note=str(row.get("notes", "")),
                aliases=_row_aliases(row),
            )
        )

    for row in _extract_patent_handle_rows(positive_controls):
        records.append(
            _build_record(
                gene_symbol=str(row.get("gene_symbol", "")),
                target_name=str(row.get("target_name", "")),
                control_class="positive_surfaceome",
                control_group="patent_delivery_handles",
                provenance=(
                    "canonical_delivery_positive_controls.controls.json:"
                    "positive_controls.patent_delivery_handles"
                ),
                source_note=str(row.get("notes", "")),
                aliases=_row_aliases(row),
            )
        )
    return records


def _collect_negative_records(
    *,
    additional_negative_genes: list[str],
    opencell_negative_genes: list[str],
    specified_negative_genes: list[str],
) -> list[dict[str, str]]:
    """Collect negative control records across all negative sources."""
    records: list[dict[str, str]] = []
    for gene in additional_negative_genes:
        records.append(
            _build_record(
                gene_symbol=gene,
                target_name=gene,
                control_class="negative_non_surfaceome",
                control_group="additional_negative_from_2379",
                provenance=(
                    "surfaceome_expressed.csv (parent repo) candidates with "
                    "nonsurface label and non-cell-membrane UniProt localization"
                ),
                source_note=(
                    "Added as likely non-surface negative control from "
                    "2,379-list request"
                ),
                aliases=[],
            )
        )

    for gene in opencell_negative_genes:
        records.append(
            _build_record(
                gene_symbol=gene,
                target_name=gene,
                control_class="negative_non_surfaceome",
                control_group="opencell_grade3_vesicles_non_membrane_in_m1",
                provenance=(
                    "OpenCell localization annotations: "
                    "data/processed/controls/opencell_grade3_vesicles_non_membrane_in_m1.tsv"
                ),
                source_note=(
                    "OpenCell annotations_grade_3 contains 'vesicles' and does not "
                    "contain 'membrane'; gene is in M1 candidate universe."
                ),
                aliases=[],
            )
        )

    for gene in specified_negative_genes:
        records.append(
            _build_record(
                gene_symbol=gene,
                target_name=gene,
                control_class="negative_non_surfaceome",
                control_group="specified_negative",
                provenance="User-specified negatives",
                source_note=(
                    "Explicitly requested as pinned non-surface control "
                    "(kept even if present in candidate universe)"
                ),
                aliases=[],
            )
        )
    return records


def _aggregate_control_records(records: list[dict[str, str]]) -> pd.DataFrame:
    """Deduplicate control rows by gene symbol across groups."""
    raw = pd.DataFrame.from_records(records)
    return raw.groupby("gene_symbol", as_index=False).agg(
        {
            "gene_symbol_aliases": lambda x: ";".join(
                sorted(
                    {token for value in x for token in str(value).split(";") if token}
                )
            ),
            "target_name": lambda x: "; ".join(sorted(set(v for v in x if v))),
            "control_class": lambda x: ";".join(sorted(set(x))),
            "control_group": lambda x: ";".join(sorted(set(x))),
            "provenance": lambda x: " | ".join(sorted(set(x))),
            "source_note": lambda x: " | ".join(sorted(set(v for v in x if v))),
        }
    )


def _load_surfaceome_lookup(surfaceome_csv: Path) -> pd.DataFrame:
    """Load deduplicated parent surfaceome lookup columns."""
    surfaceome = pd.read_csv(surfaceome_csv)
    surfaceome["gene_symbol"] = surfaceome["gene_symbol"].astype(str).str.upper()
    return (
        surfaceome[_LOOKUP_COLS]
        .sort_values("gene_symbol")
        .drop_duplicates("gene_symbol", keep="first")
    )


def _resolve_lookup_match(
    row: pd.Series,
    lookup_gene_set: set[str],
    mygene_alias_to_symbol: dict[str, str],
) -> pd.Series:
    """Resolve one aggregated control row against the parent surfaceome list."""
    candidates = [str(row["gene_symbol"]).upper()]
    aliases = [
        token for token in str(row.get("gene_symbol_aliases", "")).split(";") if token
    ]
    for symbol in candidates:
        if symbol in lookup_gene_set:
            return pd.Series(
                {
                    "matched_surfaceome_gene_symbol": symbol,
                    "lookup_match_source": "direct_symbol",
                    "lookup_match_input_symbol": symbol,
                }
            )
    for symbol in candidates + aliases:
        mapped_symbol = mygene_alias_to_symbol.get(symbol)
        if mapped_symbol and mapped_symbol in lookup_gene_set:
            return pd.Series(
                {
                    "matched_surfaceome_gene_symbol": mapped_symbol,
                    "lookup_match_source": "mygene_alias",
                    "lookup_match_input_symbol": symbol,
                }
            )
    return pd.Series(
        {
            "matched_surfaceome_gene_symbol": pd.NA,
            "lookup_match_source": "unmatched",
            "lookup_match_input_symbol": pd.NA,
        }
    )


def _resolve_m1_membership(
    row: pd.Series,
    mygene_symbol_set: set[str],
    mygene_alias_to_symbol: dict[str, str],
) -> pd.Series:
    """Resolve one aggregated control row against the M1 candidate universe."""
    candidates = [str(row["gene_symbol"]).upper()]
    aliases = [
        token for token in str(row.get("gene_symbol_aliases", "")).split(";") if token
    ]
    for symbol in candidates:
        if symbol in mygene_symbol_set:
            return pd.Series(
                {
                    "matched_m1_gene_symbol": symbol,
                    "m1_match_source": "direct_symbol",
                }
            )
    for symbol in candidates + aliases:
        mapped_symbol = mygene_alias_to_symbol.get(symbol)
        if mapped_symbol and mapped_symbol in mygene_symbol_set:
            return pd.Series(
                {
                    "matched_m1_gene_symbol": mapped_symbol,
                    "m1_match_source": "mygene_alias",
                }
            )
    return pd.Series(
        {
            "matched_m1_gene_symbol": pd.NA,
            "m1_match_source": "unmatched",
        }
    )


def build_control_panel(
    *,
    controls_json: Path,
    surfaceome_csv: Path,
    additional_negative_genes: list[str],
    opencell_negative_genes: list[str],
    specified_negative_genes: list[str],
    mygene_symbol_universe: list[str],
    mygene_alias_to_symbol: dict[str, str],
) -> pd.DataFrame:
    """Build the consolidated panel and annotate against the parent list."""
    controls_obj = json.loads(controls_json.read_text())
    positive_controls = controls_obj["positive_controls"]

    records = _collect_positive_records(positive_controls)
    records.extend(
        _collect_negative_records(
            additional_negative_genes=additional_negative_genes,
            opencell_negative_genes=opencell_negative_genes,
            specified_negative_genes=specified_negative_genes,
        )
    )

    agg = _aggregate_control_records(records)
    mygene_symbol_set = set(mygene_symbol_universe)
    lookup = _load_surfaceome_lookup(surfaceome_csv)
    lookup_gene_set = set(lookup["gene_symbol"])

    match_cols = agg.apply(
        lambda row: _resolve_lookup_match(row, lookup_gene_set, mygene_alias_to_symbol),
        axis=1,
    )
    agg = pd.concat([agg, match_cols], axis=1)

    m1_match_cols = agg.apply(
        lambda row: _resolve_m1_membership(
            row, mygene_symbol_set, mygene_alias_to_symbol
        ),
        axis=1,
    )
    agg = pd.concat([agg, m1_match_cols], axis=1)

    final = agg.merge(
        lookup.rename(columns={"gene_symbol": "matched_surfaceome_gene_symbol"}),
        on="matched_surfaceome_gene_symbol",
        how="left",
    )
    final["in_parent_surfaceome_2379"] = (
        final["surfaceome_label"].notna().map({True: "yes", False: "no"})
    )
    final["in_m1_candidate_universe"] = (
        final["matched_m1_gene_symbol"].notna().map({True: "yes", False: "no"})
    )
    final["is_pinned_specified_negative"] = (
        final["control_group"]
        .str.contains(
            "specified_negative",
            regex=False,
        )
        .map({True: "yes", False: "no"})
    )

    final["sort_order"] = (
        final["control_class"]
        .map(
            {
                "positive_surfaceome": 0,
                "negative_non_surfaceome": 1,
            }
        )
        .fillna(9)
    )
    final = final.sort_values(["sort_order", "control_group", "gene_symbol"]).drop(
        columns=["sort_order"]
    )
    return final[_ORDERED_COLS]
