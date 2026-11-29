"""Summary statistics and traceability manifest assembly for the M1 merge."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pandas as pd

from accessible_surfaceome.merge._pipeline import (
    ALL_FLAG_COLUMNS,
    AUXILIARY_FLAG_COLUMNS,
    DATASET,
    DELAC_SP_TXT,
    FLAG_NAME_MAP,
    GATING_FLAG_COLUMNS,
    OUTPUT_TSV,
    SEC_AC_TXT,
    ZERO_SUPPORT_TSV,
)
from accessible_surfaceome.merge.loaders import (
    COMPARTMENTS_TSV,
    CSPA_TSV,
    DEEPTMHMM_CAN_TSV,
    DEEPTMHMM_ISO_TSV,
    GO_TSV,
    HPA_TSV,
    SURFY_TSV,
    UNIPROT_TSV,
)
from accessible_surfaceome.merge.normalize import NormalizeStats
from accessible_surfaceome.paths import REPO_ROOT
from accessible_surfaceome.sources._support.traceability import (
    sha256_file,
    utc_now_iso,
)

FLAG_RULES: dict[str, str] = {
    "uniprot_surface_flag": "1 iff accession present in UniProt surface-candidate snapshot AND uniprot_split_mapping_ambiguous == 0",
    "go_surface_flag": "1 iff NOT go_low_confidence_only (i.e., has_experimental OR has_curated OR has_sequence; pure-IEA rows kept for provenance but do not count) AND go_split_mapping_ambiguous == 0",
    "surfy_surface_flag": "1 iff surfy_is_surface == 1 (label == 'surface') AND surfy_split_mapping_ambiguous == 0",
    "cspa_surface_flag": "1 iff cspa_any_high_confidence_precollapse == 1 OR cspa_any_putative_precollapse == 1 (boolean-OR of pre-collapse evidence; unspecific and blank-category detections stay with flag=0 for provenance) AND cspa_split_mapping_ambiguous == 0",
    "cspa_mixed_category_conflict": "1 iff 2+ distinct CSPA categories were observed across pre-collapse rows that reconciled to the same current primary (headline cspa_category uses priority: high > putative > unspecific > blank; full pre-collapse evidence preserved in cspa_any_*_precollapse)",
    "deeptmhmm_surface_flag": "1 iff any DeepTMHMM cohort row has predicted_surface_membrane == 1 (label in {TM, SP+TM}; BETA excluded — human beta-barrels are mitochondrial outer membrane, not plasma-membrane) AND deeptmhmm_split_mapping_ambiguous == 0",
    "hpa_surface_flag": "1 iff (hpa_pm_accessible == 1 OR hpa_junctional == 1) AND hpa_split_mapping_ambiguous == 0. hpa_pm_accessible = 'Plasma membrane' appears in Enhanced / Supported / Approved tier (per-tier-specific reliability, NOT gene-wide Reliability — avoids overcalls where the gene's strong localization is nuclear/cytosolic while the PM call lands in Uncertain). hpa_junctional = 'Cell Junctions' appears in Enhanced / Supported / Approved tier (admits ADC-accessible epithelial junction proteins: cadherins, claudins, JAM, occludin, desmosomal cadherins). HPA's 'Extracellular location' column is populated entirely by 'Predicted to be secreted' (SignalP-based sequence prediction, not IF evidence) and does NOT contribute to the flag; secreted-only rows stay in the pool with hpa_secreted_only = 1 for provenance. Vesicles/Endosomes/Lysosomes are surfaced via hpa_trafficking_associated (provenance only; never a pool-admission signal on their own — that would reintroduce ABCB9-class false positives). See docs/reports/2026-04-17-hpa-therapeutic-delivery-refinement.md.",
    "compartments_surface_flag": "1 iff max(compartments_experiments_stars_max, compartments_textmining_stars_max) >= 3 over the surface GO terms {GO:0005886, GO:0009986, GO:0031225, GO:0005887} AND compartments_split_mapping_ambiguous == 0 AND compartments_corroborated == 1. Corroboration requires at least one of the five gating sources (uniprot, go, surfy, cspa, hpa) to have independently set its OWN surface_flag == 1 — see the compartments_corroborated entry for details. COMPARTMENTS is auxiliary in this milestone: its flag is emitted on every universe row but does not contribute to in_db_union, n_sources_surface, or the k-of-5 agreement count. Rationale: the JensenLab tagger's dictionary-based NER over Medline picks up literature co-occurrences with 'plasma membrane' for many contextually-mentioned non-surface proteins (TP53, MYC, ALB, INS, IFNG, IL1B, IL13, IL17A, NGF, FGF4, FGF8, BCL2, NFE2L2 etc.) that are not therapeutic-delivery targets. Requiring another gating source to have passed its own surface-flag bar is the tightest available corroboration and prevents these lone-textmining calls from entering the universe; looser predicates (raw pool membership, GO-IEA-only, HPA-Uncertain-tier) were tried and leaked false positives. Three of the four COMPARTMENTS channels are carried as provenance only: (a) knowledge re-ingests GO + UniProt-SubCell (would triple-count existing first-class GO evidence); (b) predictions wraps WoLF PSORT + YLoc, sequence-based predictors in the same family as SURFY + DeepTMHMM (would triple-count ML-predictor evidence; empirically drives ~73%% of pre-filter hits); (c) experiments rows with source == 'HPA' are dropped upstream to avoid double-counting first-class HPA IF evidence. See docs/reports/2026-04-17-jensenlab-compartments-integration.md.",
    "compartments_corroborated": "1 iff at least one of the five gating sources has independently flagged the protein as surface — i.e. uniprot_surface_flag OR go_surface_flag OR surfy_surface_flag OR cspa_surface_flag OR hpa_surface_flag equals 1. DeepTMHMM (also auxiliary in this milestone) is intentionally excluded from the corroborator set: an auxiliary source must not rescue another auxiliary source. Each gating source's own surface-flag rule encodes its 'this protein is membrane-accessible' predicate (go_surface_flag excludes pure-IEA, hpa_surface_flag requires PM/junctional at Enhanced/Supported/Approved tier, cspa_surface_flag requires high-confidence/putative, etc.), so requiring a gating source to have passed its own surface-flag bar is the correct corroboration threshold for therapeutic-delivery purposes. Looser predicates (raw pool membership, GO-IEA-only, HPA-Uncertain-tier) were tried and leaked false positives on cytokines / transcription factors / secreted proteins. Gates compartments_surface_flag.",
    "<source>_split_mapping_ambiguous": "1 iff the source's row for this primary arrived only via an accession-history split (one historical accession -> multiple current primaries) or, for HPA/compartments, via an ambiguous ENSG/ENSP -> UniProt mapping. Evidence may apply to at most one of the derived primaries; excluded from the per-source surface flag to avoid inflating agreement until manually resolved.",
    "split_mapping_ambiguous_any_source": "1 iff any of the per-source split_mapping_ambiguous flags is set for this primary.",
}


def _compute_pairwise_overlap(
    merged: pd.DataFrame,
) -> dict[str, dict[str, int | float]]:
    """Compute pairwise Jaccard overlap across every flag pair."""
    pairwise: dict[str, dict[str, int | float]] = {}
    for i, a in enumerate(ALL_FLAG_COLUMNS):
        for b in ALL_FLAG_COLUMNS[i + 1 :]:
            set_a = set(merged.loc[merged[a] == 1, "uniprot_accession"])
            set_b = set(merged.loc[merged[b] == 1, "uniprot_accession"])
            union = set_a | set_b
            inter = set_a & set_b
            pairwise[f"{FLAG_NAME_MAP[a]}__{FLAG_NAME_MAP[b]}"] = {
                "n_a": len(set_a),
                "n_b": len(set_b),
                "n_intersect": len(inter),
                "n_union": len(union),
                "jaccard": (len(inter) / len(union)) if union else 0.0,
            }
    return pairwise


def _build_summary(
    *,
    merged: pd.DataFrame,
    zero_support: pd.DataFrame,
    gene_resolution_stats: dict[str, Any],
    norm_stats: list[NormalizeStats],
) -> dict[str, Any]:
    """Assemble summary counts and enforce the COMPARTMENTS uniqueness invariant."""
    per_source_counts = {
        FLAG_NAME_MAP[c]: int(merged[c].sum()) for c in ALL_FLAG_COLUMNS
    }
    n_gating_sources = len(GATING_FLAG_COLUMNS)
    agreement_counts = {
        f"{k}_of_{n_gating_sources}": int((merged["n_sources_surface"] == k).sum())
        for k in range(0, n_gating_sources + 1)
    }
    pairwise = _compute_pairwise_overlap(merged)
    all_gating = int(
        (merged[GATING_FLAG_COLUMNS].sum(axis=1) == n_gating_sources).sum()
    )
    n_compartments_supported = int(merged["compartments_surface_flag"].sum())
    n_compartments_unique = int(
        (
            (merged["compartments_surface_flag"] == 1)
            & (merged[GATING_FLAG_COLUMNS].sum(axis=1) == 0)
        ).sum()
    )

    if n_compartments_unique:
        raise RuntimeError(
            f"COMPARTMENTS auxiliary invariant violated: "
            f"{n_compartments_unique} rows have compartments_surface_flag == 1 "
            f"but zero gating-source flags. The corroboration gate (or the "
            f"GATING_FLAG_COLUMNS list) has drifted. Refusing to publish."
        )

    return {
        "generated_at_utc": utc_now_iso(),
        "n_rows_total": int(len(merged)),
        "n_zero_support_rows_excluded": int(len(zero_support)),
        "n_in_db_union": int(merged["in_db_union"].sum()),
        "n_ml_only_edge_cases": int(merged["ml_only_edge_case"].sum()),
        "gene_symbol_resolution": gene_resolution_stats,
        "gating_sources": [FLAG_NAME_MAP[c] for c in GATING_FLAG_COLUMNS],
        "auxiliary_sources": [FLAG_NAME_MAP[c] for c in AUXILIARY_FLAG_COLUMNS],
        "n_gating_sources": n_gating_sources,
        "per_source_counts": per_source_counts,
        "agreement_counts": agreement_counts,
        f"n_with_all_{n_gating_sources}_gating_sources": all_gating,
        "n_compartments_supported": n_compartments_supported,
        "n_compartments_unique": n_compartments_unique,
        "pairwise_overlap": pairwise,
        "accession_normalization": norm_stats,
    }


def _src_record(path: Path, label: str) -> dict[str, Any]:
    return {
        "label": label,
        "local_path": str(path.relative_to(REPO_ROOT)),
        "sha256": sha256_file(path),
        "size_bytes": path.stat().st_size,
    }


def _build_manifest(
    *,
    script_path: str,
    out_tsv: Path,
    tmp_tsv: Path,
    out_zero_tsv: Path,
    tmp_zero_tsv: Path,
    n_merged: int,
    n_zero_support: int,
    gene_resolution_stats: dict[str, Any],
) -> dict[str, Any]:
    """Assemble the traceability manifest for the candidate-universe outputs."""
    return {
        "dataset": DATASET,
        "generated_at_utc": utc_now_iso(),
        "script": script_path,
        "sources": [
            _src_record(UNIPROT_TSV, "uniprot"),
            _src_record(GO_TSV, "go"),
            _src_record(SURFY_TSV, "surfy"),
            _src_record(CSPA_TSV, "cspa"),
            _src_record(DEEPTMHMM_CAN_TSV, "deeptmhmm_human_canonical"),
            _src_record(DEEPTMHMM_ISO_TSV, "deeptmhmm_human_isoforms"),
            _src_record(HPA_TSV, "hpa"),
            _src_record(COMPARTMENTS_TSV, "jensenlab_compartments"),
            _src_record(SEC_AC_TXT, "uniprot_sec_ac"),
            _src_record(DELAC_SP_TXT, "uniprot_delac_sp"),
        ],
        "outputs": {
            OUTPUT_TSV: {
                "local_path": str(out_tsv.relative_to(REPO_ROOT)),
                "sha256": sha256_file(tmp_tsv),
                "size_bytes": tmp_tsv.stat().st_size,
                "n_rows": int(n_merged),
                "primary_key": "uniprot_accession",
                "filter": "in_db_union == 1 (at least one of uniprot/go/surfy/cspa/hpa flags surface; DeepTMHMM and COMPARTMENTS evidence is emitted on each row but does not contribute to universe membership)",
            },
            ZERO_SUPPORT_TSV: {
                "local_path": str(out_zero_tsv.relative_to(REPO_ROOT)),
                "sha256": sha256_file(tmp_zero_tsv),
                "size_bytes": tmp_zero_tsv.stat().st_size,
                "n_rows": int(n_zero_support),
                "primary_key": "uniprot_accession",
                "filter": "in_db_union == 0 (accession present in a raw source but filtered out of every gating positive-flag rule, including ml_only_edge_case = DeepTMHMM-only rows and COMPARTMENTS-only-uncorroborated rows — retained for traceability only)",
            },
        },
        "gene_symbol_resolution": {
            "method": "MyGene querymany over merged-symbol universe",
            "scopes": "symbol,alias,prev_symbol",
            "fields": "symbol,alias,prev_symbol",
            "species": "human",
            "fallback": "none",
            "stats": gene_resolution_stats,
        },
        "flag_rules": FLAG_RULES,
    }
