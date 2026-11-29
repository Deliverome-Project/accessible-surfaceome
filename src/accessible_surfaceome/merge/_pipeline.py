"""Candidate-universe normalization, merge, gating, and validation pipeline."""

from __future__ import annotations

from typing import Any

import pandas as pd

from accessible_surfaceome.merge.gene_symbols import (
    consolidate_gene_symbol,
    resolve_gene_symbols_with_mygene,
)
from accessible_surfaceome.merge.loaders import (
    CSPA_HIGH_CONFIDENCE,
    CSPA_KNOWN_CATEGORIES,
    CSPA_PUTATIVE,
    CSPA_UNSPECIFIC,
    best_cspa_category,
    first_nonempty_symbol,
)
from accessible_surfaceome.merge.normalize import (
    NormalizeStats,
    normalize_accessions,
)
from accessible_surfaceome.paths import (
    DATA_EXTERNAL_DIR,
    DATA_PROCESSED_DIR,
)

DATASET = "candidate_universe"
DEFAULT_OUTPUT_DIR = DATA_PROCESSED_DIR / "candidate_universe"
OUTPUT_TSV = "candidate_universe.tsv"
ZERO_SUPPORT_TSV = "candidate_universe_zero_support.tsv"
SUMMARY_JSON = "candidate_universe_summary.json"
MANIFEST_JSON = "candidate_universe_traceability.json"

ACCESSION_HISTORY_DIR = DATA_EXTERNAL_DIR / "uniprot_accession_history"
SEC_AC_TXT = ACCESSION_HISTORY_DIR / "sec_ac.txt"
DELAC_SP_TXT = ACCESSION_HISTORY_DIR / "delac_sp.txt"

GATING_FLAG_COLUMNS = [
    "uniprot_surface_flag",
    "go_surface_flag",
    "surfy_surface_flag",
    "cspa_surface_flag",
    "hpa_surface_flag",
]
AUXILIARY_FLAG_COLUMNS = [
    "deeptmhmm_surface_flag",
    "compartments_surface_flag",
]
ALL_FLAG_COLUMNS = GATING_FLAG_COLUMNS + AUXILIARY_FLAG_COLUMNS

SOURCE_NAMES = (
    "uniprot",
    "go",
    "surfy",
    "cspa",
    "deeptmhmm",
    "hpa",
    "compartments",
)

FLAG_NAME_MAP = {
    "uniprot_surface_flag": "uniprot",
    "go_surface_flag": "go",
    "surfy_surface_flag": "surfy",
    "cspa_surface_flag": "cspa",
    "deeptmhmm_surface_flag": "deeptmhmm",
    "hpa_surface_flag": "hpa",
    "compartments_surface_flag": "compartments",
}

COMPARTMENTS_FLAG_THRESHOLD = 3.0

OUTPUT_COLUMNS = [
    "uniprot_accession",
    "gene_symbol_input",
    "gene_symbol",
    "gene_symbol_mapping_status",
    "gene_symbol_resolved",
    "gene_symbol_mygene_score",
    "uniprot_entry_name",
    *ALL_FLAG_COLUMNS,
    "n_sources_surface",
    "in_db_union",
    "ml_only_edge_case",
    "sources_present",
    "go_n_go_ids",
    "go_has_experimental",
    "go_has_curated",
    "go_has_sequence",
    "go_has_electronic",
    "go_low_confidence_only",
    "surfy_label",
    "surfy_ml_score",
    "cspa_category",
    "cspa_is_high_confidence",
    "cspa_is_putative",
    "cspa_is_unspecific",
    "cspa_category_missing",
    "cspa_any_high_confidence_precollapse",
    "cspa_any_putative_precollapse",
    "cspa_any_unspecific_precollapse",
    "cspa_any_missing_category_precollapse",
    "cspa_mixed_category_conflict",
    "uniprot_split_mapping_ambiguous",
    "go_split_mapping_ambiguous",
    "surfy_split_mapping_ambiguous",
    "cspa_split_mapping_ambiguous",
    "deeptmhmm_split_mapping_ambiguous",
    "hpa_split_mapping_ambiguous",
    "compartments_split_mapping_ambiguous",
    "split_mapping_ambiguous_any_source",
    "deeptmhmm_label",
    "deeptmhmm_label_source",
    # HPA provenance — therapeutic-delivery-relevant state columns
    "hpa_reliability",
    "hpa_pm_accessible",
    "hpa_junctional",
    "hpa_secreted_only",
    "hpa_trafficking_associated",
    "hpa_pm_reliability",
    "hpa_junction_reliability",
    "hpa_pm_in_enhanced",
    "hpa_pm_in_supported",
    "hpa_pm_in_approved",
    "hpa_pm_in_uncertain",
    "hpa_cj_in_enhanced",
    "hpa_cj_in_supported",
    "hpa_cj_in_approved",
    "hpa_cj_in_uncertain",
    "hpa_has_extracellular",
    "hpa_locations",
    "hpa_go_ids",
    "hpa_low_confidence_only",
    "hpa_ensembl_gene_id",
    # COMPARTMENTS provenance
    "compartments_integrated_stars_max",
    "compartments_knowledge_stars_max",
    "compartments_experiments_stars_max",
    "compartments_textmining_stars_max",
    "compartments_predictions_stars_max",
    "compartments_surface_terms",
    "compartments_low_confidence_only",
    "compartments_corroborated",
    "compartments_ensembl_protein_id",
]


def _recompute_cspa_flags(norm_df: pd.DataFrame) -> pd.DataFrame:
    """Re-derive headline CSPA flags and mixed-category conflict post-collapse."""
    cat = norm_df["cspa_category"].astype(str)
    norm_df["cspa_is_high_confidence"] = (cat == CSPA_HIGH_CONFIDENCE).astype(int)
    norm_df["cspa_is_putative"] = (cat == CSPA_PUTATIVE).astype(int)
    norm_df["cspa_is_unspecific"] = (cat == CSPA_UNSPECIFIC).astype(int)
    norm_df["cspa_category_missing"] = (~cat.isin(CSPA_KNOWN_CATEGORIES)).astype(int)
    # Flag cases where the headline category differs from the union of
    # pre-collapse evidence — i.e. at least two distinct categories were
    # observed before normalization. For unmerged primaries this is always 0.
    for col in (
        "cspa_any_high_confidence_precollapse",
        "cspa_any_putative_precollapse",
        "cspa_any_unspecific_precollapse",
        "cspa_any_missing_category_precollapse",
    ):
        norm_df[col] = (
            pd.to_numeric(norm_df[col], errors="coerce").fillna(0).astype(int)
        )
    n_distinct_precollapse = (
        norm_df["cspa_any_high_confidence_precollapse"]
        + norm_df["cspa_any_putative_precollapse"]
        + norm_df["cspa_any_unspecific_precollapse"]
        + norm_df["cspa_any_missing_category_precollapse"]
    )
    norm_df["cspa_mixed_category_conflict"] = (n_distinct_precollapse >= 2).astype(int)
    return norm_df


def _normalize_all_sources(
    raw_sources: dict[str, pd.DataFrame],
    *,
    sec_ac: dict[str, list[str]],
    delac_sp: set[str],
) -> tuple[dict[str, pd.DataFrame], list[NormalizeStats]]:
    """Reconcile accessions against UniProt history and collapse per-source duplicates."""
    source_agg_overrides: dict[str, dict[str, object]] = {
        "cspa": {
            "cspa_category": best_cspa_category,
            "cspa_gene_symbol": first_nonempty_symbol,
            # Default max reducer captures boolean-OR pre-collapse evidence
            # for the *_precollapse provenance columns added below.
        },
        "surfy": {
            "surfy_gene_symbol": first_nonempty_symbol,
        },
    }
    # Clone CSPA's raw category booleans into *_precollapse columns before
    # normalization so the default max reducer aggregates them faithfully
    # (the primary flags are re-derived from the category below).
    prepared = dict(raw_sources)
    prepared["cspa"] = prepared["cspa"].assign(
        cspa_any_high_confidence_precollapse=prepared["cspa"][
            "cspa_is_high_confidence"
        ],
        cspa_any_putative_precollapse=prepared["cspa"]["cspa_is_putative"],
        cspa_any_unspecific_precollapse=prepared["cspa"]["cspa_is_unspecific"],
        cspa_any_missing_category_precollapse=prepared["cspa"]["cspa_category_missing"],
    )

    normalized: dict[str, pd.DataFrame] = {}
    norm_stats: list[NormalizeStats] = []
    for name, df in prepared.items():
        norm_df, stats = normalize_accessions(
            df,
            sec_ac=sec_ac,
            delac_sp=delac_sp,
            source_name=name,
            agg_override=source_agg_overrides.get(name),
        )
        # Rename the per-source ambiguity flag so each source tracks its
        # own split-mapping quarantine (pre-merge); the merge below uses
        # these to gate per-source surface flags.
        norm_df = norm_df.rename(
            columns={"split_mapping_ambiguous": f"{name}_split_mapping_ambiguous"}
        )
        if name == "cspa":
            norm_df = _recompute_cspa_flags(norm_df)
        normalized[name] = norm_df
        norm_stats.append(stats)
        print(
            f"  {name:<10s} {stats['input_rows']:>5d} -> {stats['output_rows']:>5d}  "
            f"(rewrote {stats['secondary_rows_rewritten']} secondary, "
            f"dropped {stats['deleted_rows_dropped']} deleted, "
            f"{stats['split_duplications']} split-duplications)"
        )
    return normalized, norm_stats


def _merge_and_gate_sources(normalized: dict[str, pd.DataFrame]) -> pd.DataFrame:
    """Outer-join sources, quarantine split-history remaps, and corroborate COMPARTMENTS."""
    merged = normalized["uniprot"]
    for other_name in ("go", "surfy", "cspa", "deeptmhmm", "hpa", "compartments"):
        merged = merged.merge(
            normalized[other_name], on="uniprot_accession", how="outer"
        )

    for col in ALL_FLAG_COLUMNS:
        merged[col] = merged[col].fillna(0).astype(int)

    # Quarantine split-history remaps: zero out a source's surface flag if
    # its row arrived only via a split secondary so it does not inflate
    # n_sources_surface or pairwise overlap metrics.
    split_ambig_cols: list[str] = []
    for name in SOURCE_NAMES:
        ambig_col = f"{name}_split_mapping_ambiguous"
        flag_col = f"{name}_surface_flag"
        if ambig_col in merged.columns:
            merged[ambig_col] = merged[ambig_col].fillna(0).astype(int)
            merged.loc[merged[ambig_col] == 1, flag_col] = 0
            split_ambig_cols.append(ambig_col)
    merged["split_mapping_ambiguous_any_source"] = (
        (merged[split_ambig_cols].sum(axis=1) > 0).astype(int)
        if split_ambig_cols
        else 0
    )

    # COMPARTMENTS corroboration gate: only fire compartments_surface_flag
    # when another GATING source has independently flagged the protein.
    def _num(col: str) -> pd.Series:
        if col not in merged.columns:
            return pd.Series(0, index=merged.index)
        return pd.to_numeric(merged[col], errors="coerce").fillna(0)

    gating_corroborator = (
        (_num("uniprot_surface_flag") == 1)
        | (_num("go_surface_flag") == 1)
        | (_num("surfy_surface_flag") == 1)
        | (_num("cspa_surface_flag") == 1)
        | (_num("hpa_surface_flag") == 1)
    )
    merged["compartments_corroborated"] = gating_corroborator.astype(int)
    merged.loc[~gating_corroborator, "compartments_surface_flag"] = 0
    return merged


def _resolve_merged_gene_symbols(
    merged: pd.DataFrame,
) -> tuple[pd.DataFrame, dict[str, Any]]:
    """Consolidate per-source symbols and canonicalize with MyGene."""
    merged["gene_symbol_input"] = merged.apply(consolidate_gene_symbol, axis=1)
    merged["gene_symbol_query"] = (
        merged["gene_symbol_input"].astype(str).str.strip().str.upper()
    )
    gene_symbol_universe = sorted(
        {
            symbol
            for symbol in merged["gene_symbol_query"]
            if isinstance(symbol, str) and symbol
        }
    )
    gene_resolution, gene_resolution_stats = resolve_gene_symbols_with_mygene(
        gene_symbol_universe
    )
    merged = merged.merge(gene_resolution, on="gene_symbol_query", how="left")
    merged["gene_symbol_mapping_status"] = (
        merged["gene_symbol_mapping_status"].fillna("not_found").astype(str)
    )
    merged["gene_symbol_resolved"] = (
        merged["gene_symbol_resolved"].fillna("").astype(str).str.strip()
    )
    merged["gene_symbol"] = merged["gene_symbol_resolved"].where(
        merged["gene_symbol_resolved"] != "",
        merged["gene_symbol_input"].astype(str).str.strip(),
    )
    merged["gene_symbol_mygene_score"] = pd.to_numeric(
        merged["gene_symbol_mygene_score"], errors="coerce"
    ).fillna(0.0)
    merged = merged.drop(columns=["gene_symbol_query"])
    return merged, gene_resolution_stats


def _finalize_and_split_universe(
    merged: pd.DataFrame,
) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Compute union/agreement fields, order columns, and split zero-support rows."""
    merged["n_sources_surface"] = merged[GATING_FLAG_COLUMNS].sum(axis=1).astype(int)
    merged["in_db_union"] = (merged[GATING_FLAG_COLUMNS].sum(axis=1) > 0).astype(int)
    # ml_only_edge_case rows have deeptmhmm topology support but no
    # gating-source surface annotation.
    merged["ml_only_edge_case"] = (
        (merged["deeptmhmm_surface_flag"] == 1) & (merged["in_db_union"] == 0)
    ).astype(int)

    def _sources_present(row: pd.Series) -> str:
        return ",".join(FLAG_NAME_MAP[c] for c in ALL_FLAG_COLUMNS if row[c] == 1)

    merged["sources_present"] = merged.apply(_sources_present, axis=1)

    for col in OUTPUT_COLUMNS:
        if col not in merged.columns:
            merged[col] = ""
    merged = (
        merged[OUTPUT_COLUMNS]
        .sort_values(
            ["n_sources_surface", "uniprot_accession"], ascending=[False, True]
        )
        .reset_index(drop=True)
    )

    merged = merged[merged["uniprot_accession"].notna()].copy()
    merged["uniprot_accession"] = merged["uniprot_accession"].astype(str).str.strip()
    merged = merged[merged["uniprot_accession"] != ""].copy()

    universe = merged[merged["in_db_union"] == 1].copy().reset_index(drop=True)
    zero_support = merged[merged["in_db_union"] == 0].copy().reset_index(drop=True)
    return universe, zero_support


def _validate_flag_rules(merged: pd.DataFrame) -> None:
    """Assert that emitted surface flags match the documented flag_rules predicates."""

    def _int(col: str) -> pd.Series:
        return pd.to_numeric(merged[col], errors="coerce").fillna(0).astype(int)

    def _float(col: str) -> pd.Series:
        return pd.to_numeric(merged[col], errors="coerce").fillna(0.0).astype(float)

    expected = {
        "go_surface_flag": (
            (
                (_int("go_has_experimental") >= 1)
                | (_int("go_has_curated") >= 1)
                | (_int("go_has_sequence") >= 1)
            )
            & (_int("go_split_mapping_ambiguous") == 0)
        ).astype(int),
        "cspa_surface_flag": (
            (
                (_int("cspa_any_high_confidence_precollapse") == 1)
                | (_int("cspa_any_putative_precollapse") == 1)
            )
            & (_int("cspa_split_mapping_ambiguous") == 0)
        ).astype(int),
        "hpa_surface_flag": (
            ((_int("hpa_pm_accessible") == 1) | (_int("hpa_junctional") == 1))
            & (_int("hpa_split_mapping_ambiguous") == 0)
        ).astype(int),
        "compartments_surface_flag": (
            (
                pd.concat(
                    [
                        _float("compartments_experiments_stars_max"),
                        _float("compartments_textmining_stars_max"),
                    ],
                    axis=1,
                ).max(axis=1)
                >= COMPARTMENTS_FLAG_THRESHOLD
            )
            & (_int("compartments_split_mapping_ambiguous") == 0)
            & (_int("compartments_corroborated") == 1)
        ).astype(int),
    }
    for flag_col, derived in expected.items():
        mismatch = int((_int(flag_col) != derived).sum())
        if mismatch:
            raise RuntimeError(
                f"flag_rules drift: {flag_col} disagrees with documented "
                f"predicate on {mismatch} rows. Update flag_rules in the "
                f"manifest or the loader logic so they match."
            )
