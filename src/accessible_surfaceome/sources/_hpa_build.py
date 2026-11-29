"""HPA subcellular-location normalization and snapshot-building helpers."""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

import pandas as pd

from accessible_surfaceome.paths import REPO_ROOT as ROOT
from accessible_surfaceome.sources._support.traceability import (
    sha256_file,
    utc_now_iso,
)

DATASET = "hpa"
DOWNLOAD_DATASET = "hpa_subcellular_location"
DOWNLOAD_URL = "https://www.proteinatlas.org/download/tsv/subcellular_location.tsv.zip"
DOWNLOAD_DEFAULT_DIR = ROOT / "data" / "external" / "hpa_subcellular_location"
DOWNLOAD_ZIP_NAME = "subcellular_location.tsv.zip"
DOWNLOAD_TSV_NAME = "subcellular_location.tsv"

HPA_INPUT_TSV = DOWNLOAD_DEFAULT_DIR / DOWNLOAD_TSV_NAME
ENSEMBL_XREF_DIR = ROOT / "data" / "external" / "uniprot_ensembl_xrefs"
DEFAULT_OUTPUT_DIR = ROOT / "data" / "processed" / "hpa"
OUTPUT_TSV = "hpa_human_snapshot.tsv"
SUMMARY_JSON = "hpa_build_summary.json"
MANIFEST_JSON = "hpa_build_traceability.json"

GO_ID_RE = re.compile(r"GO:\d{7}")

TIER_COLS = ("Enhanced", "Supported", "Approved", "Uncertain")
TIER_KEYS = ("enhanced", "supported", "approved", "uncertain")
FLAG_ELIGIBLE_TIER_KEYS = ("enhanced", "supported", "approved")

TRAFFICKING_LOCATIONS = {"Vesicles", "Endosomes", "Lysosomes"}

_REQUIRED_INPUT_COLS = {
    "Gene",
    "Gene name",
    "Reliability",
    "Main location",
    "Additional location",
    "Extracellular location",
    "Enhanced",
    "Supported",
    "Approved",
    "Uncertain",
    "GO id",
}

_OUTPUT_COLS = [
    "uniprot_accession",
    "ensembl_gene_id",
    "hpa_gene_symbol",
    "hpa_reliability",
    # Core flag + low-confidence gate
    "hpa_surface_flag",
    "hpa_low_confidence_only",
    # Therapeutic-delivery-relevant state columns
    "hpa_pm_accessible",
    "hpa_junctional",
    "hpa_secreted_only",
    "hpa_trafficking_associated",
    # Per-tier PM booleans
    "hpa_pm_in_enhanced",
    "hpa_pm_in_supported",
    "hpa_pm_in_approved",
    "hpa_pm_in_uncertain",
    # Per-tier junction booleans
    "hpa_cj_in_enhanced",
    "hpa_cj_in_supported",
    "hpa_cj_in_approved",
    "hpa_cj_in_uncertain",
    # Tier summaries
    "hpa_pm_reliability",
    "hpa_junction_reliability",
    # Raw provenance
    "hpa_has_extracellular",
    "hpa_locations",
    "hpa_go_ids",
    # Split-mapping ambiguity
    "hpa_split_mapping_ambiguous",
]


def _has_location(value: str, target: str) -> bool:
    """Return True iff any semicolon-separated token in ``value`` equals ``target``."""
    if not isinstance(value, str) or not value:
        return False
    return any(p.strip() == target for p in value.split(";"))


def _has_any_location(value: str, targets: set[str]) -> bool:
    if not isinstance(value, str) or not value:
        return False
    return any(p.strip() in targets for p in value.split(";"))


def _combine_locations(row: pd.Series) -> str:
    """Semicolon-joined union of Main + Additional + Extracellular (deduped)."""
    out: list[str] = []
    seen: set[str] = set()
    for col in ("Main location", "Additional location", "Extracellular location"):
        value = row.get(col, "")
        if not isinstance(value, str):
            continue
        for part in value.split(";"):
            p = part.strip()
            if not p or p in seen:
                continue
            seen.add(p)
            out.append(p)
    return ";".join(out)


def _extract_go_ids(value: str) -> str:
    if not isinstance(value, str) or not value:
        return ""
    ids = sorted(set(GO_ID_RE.findall(value)))
    return "|".join(ids)


def _derive_per_tier(df: pd.DataFrame) -> pd.DataFrame:
    """Derive per-tier PM + Cell Junctions booleans from HPA tier columns."""
    for tier_col, tier_key in zip(TIER_COLS, TIER_KEYS, strict=True):
        df[f"hpa_pm_in_{tier_key}"] = (
            df[tier_col]
            .map(lambda v, _l="Plasma membrane": _has_location(v, _l))
            .astype(int)
        )
        df[f"hpa_cj_in_{tier_key}"] = (
            df[tier_col]
            .map(lambda v, _l="Cell Junctions": _has_location(v, _l))
            .astype(int)
        )
    return df


def _best_tier(row: pd.Series, prefix: str) -> str:
    for tier_key in TIER_KEYS:
        if row.get(f"{prefix}_in_{tier_key}", 0) == 1:
            return tier_key
    return ""


def _read_and_validate_hpa_input(input_path: Path) -> pd.DataFrame:
    """Load the HPA TSV and validate all expected columns are present."""
    print(f"reading {input_path.relative_to(ROOT)} ...")
    df = pd.read_csv(input_path, sep="\t", dtype=str).fillna("")
    print(f"  {len(df):,} input rows")

    missing = _REQUIRED_INPUT_COLS - set(df.columns)
    if missing:
        raise RuntimeError(f"HPA column drift; missing: {sorted(missing)}")
    return df


def _annotate_and_filter_hpa_pool(df: pd.DataFrame) -> tuple[pd.DataFrame, int, int]:
    """Derive per-tier/state surface flags and filter to the HPA surface pool."""
    df["hpa_reliability"] = df["Reliability"].str.strip()
    df = _derive_per_tier(df)

    df["hpa_has_extracellular"] = (
        df["Extracellular location"].str.strip() != ""
    ).astype(int)
    df["hpa_trafficking_associated"] = (
        df["Main location"].map(
            lambda v, _t=TRAFFICKING_LOCATIONS: _has_any_location(v, _t)
        )
        | df["Additional location"].map(
            lambda v, _t=TRAFFICKING_LOCATIONS: _has_any_location(v, _t)
        )
    ).astype(int)

    df["hpa_pm_reliability"] = df.apply(lambda r: _best_tier(r, "hpa_pm"), axis=1)
    df["hpa_junction_reliability"] = df.apply(lambda r: _best_tier(r, "hpa_cj"), axis=1)

    df["hpa_pm_accessible"] = (
        (df["hpa_pm_in_enhanced"] == 1)
        | (df["hpa_pm_in_supported"] == 1)
        | (df["hpa_pm_in_approved"] == 1)
    ).astype(int)
    df["hpa_junctional"] = (
        (df["hpa_cj_in_enhanced"] == 1)
        | (df["hpa_cj_in_supported"] == 1)
        | (df["hpa_cj_in_approved"] == 1)
    ).astype(int)
    df["hpa_has_pm_any_tier"] = (
        df["hpa_pm_accessible"] | (df["hpa_pm_in_uncertain"] == 1)
    ).astype(int)
    df["hpa_has_cj_any_tier"] = (
        df["hpa_junctional"] | (df["hpa_cj_in_uncertain"] == 1)
    ).astype(int)
    df["hpa_secreted_only"] = (
        (df["hpa_has_extracellular"] == 1)
        & (df["hpa_has_pm_any_tier"] == 0)
        & (df["hpa_has_cj_any_tier"] == 0)
    ).astype(int)

    df["hpa_locations"] = df.apply(_combine_locations, axis=1)
    df["hpa_go_ids"] = df["GO id"].map(_extract_go_ids)
    df["hpa_surface_flag"] = (
        (df["hpa_pm_accessible"] == 1) | (df["hpa_junctional"] == 1)
    ).astype(int)

    n_pre_pool_filter = len(df)
    pool_mask = (
        (df["hpa_has_pm_any_tier"] == 1)
        | (df["hpa_has_cj_any_tier"] == 1)
        | (df["hpa_has_extracellular"] == 1)
    )
    df = df[pool_mask].copy()
    n_dropped_non_surface = int(n_pre_pool_filter - len(df))
    df["hpa_low_confidence_only"] = (df["hpa_surface_flag"] == 0).astype(int)
    df = df.rename(columns={"Gene": "ensembl_gene_id", "Gene name": "hpa_gene_symbol"})
    return df, n_pre_pool_filter, n_dropped_non_surface


def _map_ensgs_to_uniprot(
    df: pd.DataFrame, ensg_map: dict[str, list[str]]
) -> tuple[pd.DataFrame, int, int]:
    """Map ENSG rows to UniProt primaries and flag split mappings."""
    mapped = df.copy()
    mapped["_primaries"] = mapped["ensembl_gene_id"].map(
        lambda e: list(ensg_map.get(str(e).strip(), []))
    )
    mapped["_n_primaries"] = mapped["_primaries"].map(len)
    n_unmapped = int((mapped["_n_primaries"] == 0).sum())
    n_split = int((mapped["_n_primaries"] >= 2).sum())
    mapped["hpa_split_mapping_ambiguous"] = (mapped["_n_primaries"] >= 2).astype(int)

    df_mapped = mapped[mapped["_n_primaries"] >= 1].copy()
    df_mapped = df_mapped.explode("_primaries").reset_index(drop=True)
    df_mapped["uniprot_accession"] = df_mapped["_primaries"].astype(str)
    df_mapped = df_mapped.drop(columns=["_primaries", "_n_primaries"])

    df_out = (
        df_mapped[_OUTPUT_COLS]
        .sort_values(["uniprot_accession", "ensembl_gene_id"])
        .reset_index(drop=True)
    )
    return df_out, n_unmapped, n_split


def _build_hpa_summary(
    *,
    input_path: Path,
    df_pool: pd.DataFrame,
    df_out: pd.DataFrame,
    n_pre_pool_filter: int,
    n_dropped_non_surface: int,
    n_unmapped: int,
    n_split: int,
) -> dict[str, Any]:
    """Assemble the HPA build summary payload."""
    return {
        "generated_at_utc": utc_now_iso(),
        "source_file": str(input_path.relative_to(ROOT)),
        "source_sha256": sha256_file(input_path),
        "source_size_bytes": input_path.stat().st_size,
        "n_input_rows_total": int(n_pre_pool_filter),
        "n_dropped_non_surface_pool": int(n_dropped_non_surface),
        "n_input_rows_after_pool_filter": int(len(df_pool)),
        "pool_filter_rule": (
            "keep row iff has PM in any tier OR has Cell Junctions in any tier "
            "OR Extracellular location is non-empty"
        ),
        "flag_rule": (
            "hpa_surface_flag = (hpa_pm_accessible OR hpa_junctional); "
            "hpa_pm_accessible = PM in Enhanced/Supported/Approved tier; "
            "hpa_junctional    = Cell Junctions in Enhanced/Supported/Approved tier"
        ),
        "n_unmapped_ensg": int(n_unmapped),
        "n_split_ensg_rows": int(n_split),
        "n_output_rows": int(len(df_out)),
        "n_unique_primaries": int(df_out["uniprot_accession"].nunique()),
        "reliability_counts": {
            str(k): int(v)
            for k, v in df_pool["hpa_reliability"].value_counts(dropna=False).items()
        },
        "n_surface_flag": int(df_out["hpa_surface_flag"].sum()),
        "n_pm_accessible": int(df_out["hpa_pm_accessible"].sum()),
        "n_junctional": int(df_out["hpa_junctional"].sum()),
        "n_secreted_only": int(df_out["hpa_secreted_only"].sum()),
        "n_trafficking_associated": int(df_out["hpa_trafficking_associated"].sum()),
        "n_low_confidence_only": int(df_out["hpa_low_confidence_only"].sum()),
        "n_split_mapping_ambiguous": int(df_out["hpa_split_mapping_ambiguous"].sum()),
        "pm_reliability_counts": {
            str(k): int(v)
            for k, v in df_out["hpa_pm_reliability"].value_counts(dropna=False).items()
        },
        "junction_reliability_counts": {
            str(k): int(v)
            for k, v in df_out["hpa_junction_reliability"]
            .value_counts(dropna=False)
            .items()
        },
    }


def _build_hpa_manifest(
    *,
    input_path: Path,
    xref_dir: Path,
    output_tsv: Path,
    n_output_rows: int,
    script_path: str,
) -> dict[str, Any]:
    """Assemble the HPA build traceability manifest."""
    xref_path = xref_dir / "ensg_to_uniprot.tsv"
    return {
        "dataset": DATASET,
        "generated_at_utc": utc_now_iso(),
        "script": script_path,
        "source": {
            "local_path": str(input_path.relative_to(ROOT)),
            "sha256": sha256_file(input_path),
            "size_bytes": input_path.stat().st_size,
            "license": "CC-BY-SA-3.0",
        },
        "ensembl_xref_mapping": {
            "local_path": str(xref_path.relative_to(ROOT)),
            "sha256": sha256_file(xref_path),
            "size_bytes": xref_path.stat().st_size,
        },
        "outputs": {
            OUTPUT_TSV: {
                "local_path": str(output_tsv.relative_to(ROOT)),
                "sha256": sha256_file(output_tsv),
                "size_bytes": output_tsv.stat().st_size,
                "n_rows": int(n_output_rows),
                "primary_key": "uniprot_accession + ensembl_gene_id (ENSG retained for provenance)",
            },
        },
        "derived_columns": [
            {
                "name": "hpa_pm_in_{tier}",
                "rule": "1 iff 'Plasma membrane' appears in the HPA '{tier}' column",
            },
            {
                "name": "hpa_cj_in_{tier}",
                "rule": "1 iff 'Cell Junctions' appears in the HPA '{tier}' column",
            },
            {
                "name": "hpa_pm_reliability",
                "rule": "highest tier (enhanced > supported > approved > uncertain) where PM appears, or ''",
            },
            {
                "name": "hpa_junction_reliability",
                "rule": "highest tier where Cell Junctions appears, or ''",
            },
            {
                "name": "hpa_pm_accessible",
                "rule": "1 iff PM is in Enhanced/Supported/Approved tier",
            },
            {
                "name": "hpa_junctional",
                "rule": "1 iff Cell Junctions is in Enhanced/Supported/Approved tier",
            },
            {
                "name": "hpa_secreted_only",
                "rule": "1 iff 'Extracellular location' is non-empty AND no PM/CJ evidence at any tier; HPA 'Extracellular location' is populated only by 'Predicted to be secreted' (SignalP-based), not IF evidence",
            },
            {
                "name": "hpa_trafficking_associated",
                "rule": "1 iff any of {Vesicles, Endosomes, Lysosomes} appears in Main/Additional location",
            },
            {"name": "hpa_surface_flag", "rule": "hpa_pm_accessible OR hpa_junctional"},
            {
                "name": "hpa_low_confidence_only",
                "rule": "1 iff hpa_surface_flag == 0 (row is in pool but not flagged; covers secreted-only and PM/CJ-only-in-Uncertain-tier cases)",
            },
            {
                "name": "hpa_split_mapping_ambiguous",
                "rule": "1 iff the source ENSG mapped to >=2 UniProt primaries",
            },
        ],
        "excluded_from_flag": [
            {
                "signal": "Extracellular location",
                "rule": "column is entirely populated by 'Predicted to be secreted' — a SignalP-based sequence prediction, not an HPA IF observation. Rows with only this signal (hpa_secreted_only == 1) stay in pool for provenance but do NOT set hpa_surface_flag",
            },
            {
                "signal": "Vesicles / Endosomes / Lysosomes",
                "rule": "carried via hpa_trafficking_associated for downstream LLM-stage adjudication; ABCB9-class false positives where these compartments appear as the ONLY signal are excluded from the pool entirely (no PM, no CJ)",
            },
            {
                "signal": "Focal adhesion sites",
                "rule": "inner-leaflet scaffold; not extracellularly accessible on intact cells; no pool admission",
            },
        ],
    }
