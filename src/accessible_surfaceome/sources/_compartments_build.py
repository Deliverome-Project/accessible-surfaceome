"""JensenLab COMPARTMENTS normalization and snapshot-building helpers."""

from __future__ import annotations

from pathlib import Path
from typing import Any, cast

import pandas as pd

from accessible_surfaceome.paths import REPO_ROOT as ROOT
from accessible_surfaceome.sources._support.ensembl_mapping import (
    load_ensembl_mapping,
)
from accessible_surfaceome.sources._support.traceability import (
    sha256_file,
    utc_now_iso,
)

DATASET = "jensenlab_compartments"
INPUT_DIR = ROOT / "data" / "external" / "jensenlab_compartments"
ENSEMBL_XREF_DIR = ROOT / "data" / "external" / "uniprot_ensembl_xrefs"
DEFAULT_OUTPUT_DIR = ROOT / "data" / "processed" / "jensenlab_compartments"
OUTPUT_TSV = "jensenlab_compartments_human_snapshot.tsv"
SUMMARY_JSON = "jensenlab_compartments_build_summary.json"
MANIFEST_JSON = "jensenlab_compartments_build_traceability.json"

# Surface GO terms — strict subset, kept in lockstep with the GO source's
# pruned set in ``src/accessible_surfaceome/sources/go.py``. Dropped from an
# earlier version: ``GO:0005886`` (plasma membrane — too broad, includes
# cytoplasmic-face and lateral-PM proteins) and ``GO:0031225`` (anchored
# component of membrane — any membrane, not PM-specific). Each remaining
# term is unambiguously surface-exposed.
SURFACE_TERMS: set[str] = {
    "GO:0009986",  # cell surface
    "GO:0009897",  # external side of plasma membrane
    "GO:0005887",  # integral component of plasma membrane
}

# Pool-membership threshold. An ENSP enters the emitted snapshot iff
# max(experiments_stars_max, textmining_stars_max) >= POOL_STARS_THRESHOLD.
# Chosen to match JensenLab's "low-but-meaningful" star cutoff — stars
# of 1 are a single casual co-mention in any abstract (noise-tier for
# the tagger). stars=2 corresponds to z-score ~4, which the tagger
# considers above-background. Predictions / knowledge do NOT gate pool
# membership (both are provenance-only in the merge), so an ENSP
# supported only by PSORT or GO curation drops out here.
POOL_STARS_THRESHOLD = 2.0

# Column layouts (TSVs have no header).
INTEGRATED_COLS = ["ensp", "symbol", "go_id", "go_name", "stars"]
KNOWLEDGE_COLS = [
    "ensp",
    "symbol",
    "go_id",
    "go_name",
    "source",
    "evidence_code",
    "stars",
]
EXPERIMENTS_COLS = [
    "ensp",
    "symbol",
    "go_id",
    "go_name",
    "source",
    "evidence_desc",
    "stars",
]
TEXTMINING_COLS = ["ensp", "symbol", "go_id", "go_name", "zscore", "stars", "url"]
PREDICTIONS_COLS = ["ensp", "symbol", "go_id", "go_name", "method", "raw", "stars"]

_CHANNEL_FILES: list[tuple[str, str, list[str]]] = [
    ("integrated", "human_compartment_integrated_full.tsv", INTEGRATED_COLS),
    ("knowledge", "human_compartment_knowledge_full.tsv", KNOWLEDGE_COLS),
    ("experiments", "human_compartment_experiments_full.tsv", EXPERIMENTS_COLS),
    ("textmining", "human_compartment_textmining_full.tsv", TEXTMINING_COLS),
    ("predictions", "human_compartment_predictions_full.tsv", PREDICTIONS_COLS),
]

_OUTPUT_COLS = [
    "uniprot_accession",
    "ensembl_protein_id",
    "compartments_gene_symbol",
    "compartments_integrated_stars_max",
    "compartments_knowledge_stars_max",
    "compartments_experiments_stars_max",
    "compartments_textmining_stars_max",
    "compartments_predictions_stars_max",
    "compartments_surface_terms",
    "compartments_low_confidence_only",
    "compartments_surface_flag",
    "compartments_split_mapping_ambiguous",
]


def _read_channel(path: Path, columns: list[str]) -> pd.DataFrame:
    if not path.exists():
        raise FileNotFoundError(
            f"Missing {path.relative_to(ROOT)}. Run "
            "`uv run python src/accessible_surfaceome/candidates/download_jensenlab_compartments.py` first."
        )
    return pd.read_csv(path, sep="\t", dtype=str, header=None, names=columns).fillna("")


def _restrict_to_surface_terms(df: pd.DataFrame) -> pd.DataFrame:
    return df[df["go_id"].isin(SURFACE_TERMS)].copy()


def _per_ensp_max_stars(df: pd.DataFrame) -> pd.Series:
    """Return a Series keyed on ENSP with the max ``stars`` value."""
    if df.empty:
        return pd.Series(dtype=float)
    stars = pd.to_numeric(df["stars"], errors="coerce").fillna(0.0)
    return stars.groupby(df["ensp"]).max()


def _per_ensp_surface_terms(df: pd.DataFrame) -> pd.Series:
    """Return a Series keyed on ENSP with comma-joined surface GO IDs seen."""
    if df.empty:
        return pd.Series(dtype=str)
    # The lambda reduces each group to one string, so this is always a Series;
    # the cast tells the type checker, which infers ``DataFrame | Series``.
    return cast(
        pd.Series,
        df.groupby("ensp")["go_id"].apply(lambda s: ",".join(sorted(set(s)))),
    )


def _load_and_filter_channels(
    in_dir: Path,
) -> tuple[dict[str, int], dict[str, pd.DataFrame], int]:
    """Read all five COMPARTMENTS TSVs, restrict to SURFACE_TERMS, and drop HPA experiments."""
    raw_counts: dict[str, int] = {}
    filtered: dict[str, pd.DataFrame] = {}
    for name, fname, cols in _CHANNEL_FILES:
        df = _read_channel(in_dir / fname, cols)
        raw_counts[name] = int(len(df))
        filtered[name] = _restrict_to_surface_terms(df)

    print(
        f"  integrated={raw_counts['integrated']:,}  "
        f"knowledge={raw_counts['knowledge']:,}  "
        f"experiments={raw_counts['experiments']:,}  "
        f"textmining={raw_counts['textmining']:,}  "
        f"predictions={raw_counts['predictions']:,}"
    )

    # Drop HPA rows from the experiments channel — first-class HPA source
    # is ingested separately; retaining these would double-count HPA IF.
    experiments_s = filtered["experiments"]
    n_experiments_before = len(experiments_s)
    experiments_s = experiments_s[experiments_s["source"] != "HPA"].copy()
    filtered["experiments"] = experiments_s
    n_experiments_hpa_dropped = n_experiments_before - len(experiments_s)
    return raw_counts, filtered, n_experiments_hpa_dropped


def _build_per_ensp_table(
    filtered: dict[str, pd.DataFrame],
) -> tuple[pd.DataFrame, int, int]:
    """Aggregate per-ENSP stars, filter to the surface pool, and derive flags."""
    integrated_s = filtered["integrated"]
    knowledge_s = filtered["knowledge"]
    experiments_s = filtered["experiments"]
    textmining_s = filtered["textmining"]
    predictions_s = filtered["predictions"]

    integrated_max = _per_ensp_max_stars(integrated_s)
    knowledge_max = _per_ensp_max_stars(knowledge_s)
    experiments_max = _per_ensp_max_stars(experiments_s)
    textmining_max = _per_ensp_max_stars(textmining_s)
    predictions_max = _per_ensp_max_stars(predictions_s)

    eligible_ensps: set[str] = set()
    for ensp, stars in experiments_max.items():
        if float(stars or 0.0) >= POOL_STARS_THRESHOLD:
            eligible_ensps.add(str(ensp).strip())
    for ensp, stars in textmining_max.items():
        if float(stars or 0.0) >= POOL_STARS_THRESHOLD:
            eligible_ensps.add(str(ensp).strip())
    eligible_ensps.discard("")

    all_surface_term_ensps: set[str] = set()
    for series in (
        experiments_max,
        textmining_max,
        predictions_max,
        knowledge_max,
        integrated_max,
    ):
        all_surface_term_ensps.update(series.index)
    all_surface_term_ensps.discard("")
    n_dropped_below_pool = len(all_surface_term_ensps) - len(eligible_ensps)

    symbol_lookup: dict[str, str] = {}
    for channel_df in (
        integrated_s,
        knowledge_s,
        experiments_s,
        textmining_s,
        predictions_s,
    ):
        for ensp, sym in zip(channel_df["ensp"], channel_df["symbol"]):
            if ensp and ensp not in symbol_lookup and sym:
                symbol_lookup[ensp] = sym

    flag_terms = pd.concat([experiments_s, textmining_s], ignore_index=True)
    flag_surface_terms = _per_ensp_surface_terms(flag_terms)

    rows = []
    for ensp in sorted(eligible_ensps):
        ex = float(experiments_max.get(ensp, 0.0) or 0.0)
        tm = float(textmining_max.get(ensp, 0.0) or 0.0)
        pr = float(predictions_max.get(ensp, 0.0) or 0.0)
        kn = float(knowledge_max.get(ensp, 0.0) or 0.0)
        it = float(integrated_max.get(ensp, 0.0) or 0.0)
        flag_channel_max = max(ex, tm)
        surface_flag = int(flag_channel_max >= 3)
        low_conf = int(ex == 0 and 1 <= tm <= 2)
        rows.append(
            {
                "ensembl_protein_id": ensp,
                "compartments_gene_symbol": symbol_lookup.get(ensp, ""),
                "compartments_integrated_stars_max": it,
                "compartments_knowledge_stars_max": kn,
                "compartments_experiments_stars_max": ex,
                "compartments_textmining_stars_max": tm,
                "compartments_predictions_stars_max": pr,
                "compartments_surface_terms": flag_surface_terms.get(ensp, ""),
                "compartments_low_confidence_only": low_conf,
                "compartments_surface_flag": surface_flag,
            }
        )
    return pd.DataFrame(rows), len(all_surface_term_ensps), n_dropped_below_pool


def _map_ensps_to_uniprot(
    per_ensp: pd.DataFrame, xref_dir: Path
) -> tuple[pd.DataFrame, int, int]:
    """Map ENSP rows onto UniProt primary accessions and flag split mappings."""
    _ensg_map, ensp_map = load_ensembl_mapping(xref_dir)
    print(f"  loaded ENSP mapping ({len(ensp_map):,} ENSPs → UniProt)")

    mapped = per_ensp.copy()
    mapped["_primaries"] = mapped["ensembl_protein_id"].map(
        lambda e: list(ensp_map.get(str(e).strip(), []))
    )
    mapped["_n_primaries"] = mapped["_primaries"].map(len)
    n_unmapped = int((mapped["_n_primaries"] == 0).sum())
    n_split = int((mapped["_n_primaries"] >= 2).sum())
    mapped["compartments_split_mapping_ambiguous"] = (
        mapped["_n_primaries"] >= 2
    ).astype(int)

    mapped = mapped[mapped["_n_primaries"] >= 1].copy()
    mapped = mapped.explode("_primaries").reset_index(drop=True)
    mapped["uniprot_accession"] = mapped["_primaries"].astype(str)
    mapped = mapped.drop(columns=["_primaries", "_n_primaries"])

    df_out = (
        mapped[_OUTPUT_COLS]
        .sort_values(["uniprot_accession", "ensembl_protein_id"])
        .reset_index(drop=True)
    )
    return df_out, n_unmapped, n_split


def _build_compartments_summary(
    *,
    raw_counts: dict[str, int],
    filtered: dict[str, pd.DataFrame],
    n_experiments_hpa_dropped: int,
    n_all_surface_term_ensps: int,
    n_per_ensp: int,
    n_dropped_below_pool: int,
    n_unmapped: int,
    n_split: int,
    df_out: pd.DataFrame,
) -> dict[str, Any]:
    """Assemble the COMPARTMENTS build summary payload."""
    return {
        "generated_at_utc": utc_now_iso(),
        "n_input_rows_per_channel": {
            "integrated": raw_counts["integrated"],
            "knowledge": raw_counts["knowledge"],
            "experiments": raw_counts["experiments"],
            "textmining": raw_counts["textmining"],
            "predictions": raw_counts["predictions"],
        },
        "n_surface_term_rows_per_channel": {
            "integrated": int(len(filtered["integrated"])),
            "knowledge": int(len(filtered["knowledge"])),
            "experiments": int(len(filtered["experiments"])),
            "experiments_hpa_rows_dropped": int(n_experiments_hpa_dropped),
            "textmining": int(len(filtered["textmining"])),
            "predictions": int(len(filtered["predictions"])),
        },
        "n_ensps_with_any_surface_term_evidence": int(n_all_surface_term_ensps),
        "n_ensps_after_pool_filter": int(n_per_ensp),
        "n_dropped_below_pool_threshold": int(n_dropped_below_pool),
        "pool_threshold_stars": POOL_STARS_THRESHOLD,
        "pool_filter_rule": (
            "keep ENSP iff max(experiments_stars_max, textmining_stars_max) "
            f">= {POOL_STARS_THRESHOLD}"
        ),
        "n_unmapped_ensps": int(n_unmapped),
        "n_split_ensp_rows": int(n_split),
        "n_output_rows": int(len(df_out)),
        "n_unique_primaries": int(df_out["uniprot_accession"].nunique()),
        "n_surface_flag": int(df_out["compartments_surface_flag"].sum()),
        "n_low_confidence_only": int(df_out["compartments_low_confidence_only"].sum()),
        "n_split_mapping_ambiguous": int(
            df_out["compartments_split_mapping_ambiguous"].sum()
        ),
        "surface_terms": sorted(SURFACE_TERMS),
    }


def _build_compartments_manifest(
    *,
    in_dir: Path,
    xref_dir: Path,
    output_tsv: Path,
    n_output_rows: int,
    script_path: str,
) -> dict[str, Any]:
    """Assemble the COMPARTMENTS build traceability manifest."""
    channel_source_records = {}
    for name, fname, _cols in _CHANNEL_FILES:
        path = in_dir / fname
        channel_source_records[name] = {
            "local_path": str(path.relative_to(ROOT)),
            "sha256": sha256_file(path),
            "size_bytes": path.stat().st_size,
        }

    xref_path = xref_dir / "ensp_to_uniprot.tsv"
    return {
        "dataset": DATASET,
        "generated_at_utc": utc_now_iso(),
        "script": script_path,
        "source_channels": channel_source_records,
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
                "primary_key": "uniprot_accession + ensembl_protein_id",
            },
        },
        "surface_terms": sorted(SURFACE_TERMS),
        "derived_columns": [
            {
                "name": "compartments_surface_flag",
                "rule": "max(experiments_stars_max [HPA rows dropped], "
                "textmining_stars_max) >= 3",
            },
            {
                "name": "compartments_low_confidence_only",
                "rule": "experiments_stars_max == 0 AND textmining_stars_max in [1, 2]",
            },
            {
                "name": "compartments_split_mapping_ambiguous",
                "rule": "1 iff the source ENSP mapped to >=2 UniProt primaries",
            },
        ],
        "excluded_evidence": [
            {
                "channel": "experiments",
                "rule": "rows where source == 'HPA' are dropped to avoid "
                "double-counting the first-class HPA source",
            },
            {
                "channel": "knowledge",
                "rule": "knowledge stars max is carried as provenance but does "
                "NOT contribute to compartments_surface_flag — the "
                "knowledge channel re-ingests GO and UniProt-SubCell, "
                "and would triple-count GO evidence in the merge",
            },
            {
                "channel": "predictions",
                "rule": "predictions stars max is carried as provenance but does "
                "NOT contribute to compartments_surface_flag — the "
                "predictions channel wraps WoLF PSORT + YLoc, "
                "sequence-based predictors in the same family as SURFY "
                "and DeepTMHMM which are already first-class sources. "
                "Including it would triple-count ML-predictor evidence.",
            },
        ],
    }
