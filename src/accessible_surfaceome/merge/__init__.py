"""Merge the seven M1 sources into one candidate-universe table.

Sources (each loaded by a ``load_*`` function in ``loaders.py``):

Five **gating** sources — each independently admits proteins to the universe
under its own evidence rule:

1. **UniProt** — pre-filtered surface-candidate query
2. **GO** — annotations under the surface GO roots
3. **SURFY** — Bausch-Fluck 2018 SurfaceomeMasterTable
4. **CSPA** — Cell Surface Protein Atlas (Bausch-Fluck 2015)
5. **HPA** — Human Protein Atlas subcellular_location IF

Two **auxiliary** sources — emitted per row but do not contribute to
universe membership or to the k-of-5 agreement count:

6. **DeepTMHMM** — predicted membrane topology (run on a partial cohort)
7. **JensenLab COMPARTMENTS** — text-mining + experiments stars
   (corroboration-gated; contributes 0 unique members by construction)

The join key is the base ``uniprot_accession``. Before joining, each
source's accessions are reconciled against the current UniProt accession
history (``sec_ac.txt`` + ``delac_sp.txt``) so that, e.g., per-allele HLA
accessions that UniProt has since merged collapse onto the right
canonical primary. That step lives in ``normalize.py``.

Each source produces a boolean ``<source>_surface_flag`` derived from
its own evidence rule. The exact predicates are documented once in the
manifest's ``flag_rules`` block (assembled in ``main`` below) and in
``docs/reports/2026-04-17-m1-candidate-universe-onepager.md``.

Outputs (all under ``data/processed/candidate_universe/``):

- ``candidate_universe.tsv``               — rows with ``in_db_union == 1``
  (at least one of uniprot/go/surfy/cspa/hpa flags surface; DeepTMHMM and
  COMPARTMENTS do not contribute to universe membership but their columns
  are emitted as auxiliary evidence for downstream agent assessment)
- ``candidate_universe_zero_support.tsv``  — present in some source but
  filtered out of every positive-flag rule (kept for traceability)
- ``candidate_universe_summary.json``      — per-source counts, agreement
  histogram, pairwise Jaccard
- ``candidate_universe_traceability.json`` — input SHA256s + flag_rules prose
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from accessible_surfaceome.merge._pipeline import (
    ACCESSION_HISTORY_DIR as ACCESSION_HISTORY_DIR,
    ALL_FLAG_COLUMNS as ALL_FLAG_COLUMNS,
    AUXILIARY_FLAG_COLUMNS as AUXILIARY_FLAG_COLUMNS,
    DATASET as DATASET,
    DEFAULT_OUTPUT_DIR as DEFAULT_OUTPUT_DIR,
    DELAC_SP_TXT as DELAC_SP_TXT,
    GATING_FLAG_COLUMNS as GATING_FLAG_COLUMNS,
    MANIFEST_JSON as MANIFEST_JSON,
    OUTPUT_TSV as OUTPUT_TSV,
    SEC_AC_TXT as SEC_AC_TXT,
    SUMMARY_JSON as SUMMARY_JSON,
    ZERO_SUPPORT_TSV as ZERO_SUPPORT_TSV,
    _finalize_and_split_universe,
    _merge_and_gate_sources,
    _normalize_all_sources,
    _resolve_merged_gene_symbols,
    _validate_flag_rules,
)
from accessible_surfaceome.merge._reporting import (
    _build_manifest,
    _build_summary,
)
from accessible_surfaceome.merge.gene_symbols import (
    consolidate_gene_symbol as consolidate_gene_symbol,
    resolve_gene_symbols_with_mygene as resolve_gene_symbols_with_mygene,
)
from accessible_surfaceome.merge.loaders import (
    COMPARTMENTS_TSV as COMPARTMENTS_TSV,
    CSPA_HIGH_CONFIDENCE as CSPA_HIGH_CONFIDENCE,
    CSPA_KNOWN_CATEGORIES as CSPA_KNOWN_CATEGORIES,
    CSPA_PUTATIVE as CSPA_PUTATIVE,
    CSPA_TSV as CSPA_TSV,
    CSPA_UNSPECIFIC as CSPA_UNSPECIFIC,
    DEEPTMHMM_CAN_TSV as DEEPTMHMM_CAN_TSV,
    DEEPTMHMM_ISO_TSV as DEEPTMHMM_ISO_TSV,
    GO_TSV as GO_TSV,
    HPA_TSV as HPA_TSV,
    SURFY_TSV as SURFY_TSV,
    UNIPROT_TSV as UNIPROT_TSV,
    best_cspa_category as best_cspa_category,
    first_nonempty_symbol as first_nonempty_symbol,
    load_compartments as load_compartments,
    load_cspa as load_cspa,
    load_deeptmhmm as load_deeptmhmm,
    load_go as load_go,
    load_hpa as load_hpa,
    load_surfy as load_surfy,
    load_uniprot as load_uniprot,
)
from accessible_surfaceome.merge.normalize import (
    NormalizeStats as NormalizeStats,
    normalize_accessions as normalize_accessions,
)
from accessible_surfaceome.paths import (
    DATA_EXTERNAL_DIR as DATA_EXTERNAL_DIR,
    DATA_PROCESSED_DIR as DATA_PROCESSED_DIR,
    REPO_ROOT as REPO_ROOT,
)
from accessible_surfaceome.sources._support.accession_history import (
    load_accession_history as load_accession_history,
)
from accessible_surfaceome.sources._support.traceability import (
    sha256_file as sha256_file,
    utc_now_iso as utc_now_iso,
)


def build_arg_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--output-dir", type=Path, default=DEFAULT_OUTPUT_DIR)
    return p


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    return build_arg_parser().parse_args(argv)


def main(argv: list[str] | None = None) -> None:
    args = parse_args(argv)
    out_dir: Path = args.output_dir
    out_dir.mkdir(parents=True, exist_ok=True)

    print("loading UniProt accession-history reference ...")
    sec_ac, delac_sp = load_accession_history(ACCESSION_HISTORY_DIR)
    print(f"  sec_ac entries={len(sec_ac):,}  delac_sp entries={len(delac_sp):,}")

    print("loading sources ...")
    raw_sources = {
        "uniprot": load_uniprot(),
        "go": load_go(),
        "surfy": load_surfy(),
        "cspa": load_cspa(),
        "deeptmhmm": load_deeptmhmm(),
        "hpa": load_hpa(),
        "compartments": load_compartments(),
    }

    normalized, norm_stats = _normalize_all_sources(
        raw_sources, sec_ac=sec_ac, delac_sp=delac_sp
    )
    merged = _merge_and_gate_sources(normalized)
    merged, gene_resolution_stats = _resolve_merged_gene_symbols(merged)
    merged, zero_support = _finalize_and_split_universe(merged)
    _validate_flag_rules(merged)

    # Write each output to a sibling ``*.tmp`` file, then ``replace`` it
    # over the published name once everything (summary + manifest) is
    # assembled.
    out_tsv = out_dir / OUTPUT_TSV
    tmp_tsv = out_tsv.with_suffix(out_tsv.suffix + ".tmp")
    merged.to_csv(tmp_tsv, sep="\t", index=False)
    out_zero_tsv = out_dir / ZERO_SUPPORT_TSV
    tmp_zero_tsv = out_zero_tsv.with_suffix(out_zero_tsv.suffix + ".tmp")
    zero_support.to_csv(tmp_zero_tsv, sep="\t", index=False)

    summary = _build_summary(
        merged=merged,
        zero_support=zero_support,
        gene_resolution_stats=gene_resolution_stats,
        norm_stats=norm_stats,
    )
    summary_path = out_dir / SUMMARY_JSON
    tmp_summary = summary_path.with_suffix(summary_path.suffix + ".tmp")
    tmp_summary.write_text(
        json.dumps(summary, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )

    manifest = _build_manifest(
        script_path=Path(__file__).relative_to(REPO_ROOT).as_posix(),
        out_tsv=out_tsv,
        tmp_tsv=tmp_tsv,
        out_zero_tsv=out_zero_tsv,
        tmp_zero_tsv=tmp_zero_tsv,
        n_merged=len(merged),
        n_zero_support=len(zero_support),
        gene_resolution_stats=gene_resolution_stats,
    )
    manifest_path = out_dir / MANIFEST_JSON
    tmp_manifest = manifest_path.with_suffix(manifest_path.suffix + ".tmp")
    tmp_manifest.write_text(
        json.dumps(manifest, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )

    for src, dst in (
        (tmp_tsv, out_tsv),
        (tmp_zero_tsv, out_zero_tsv),
        (tmp_summary, summary_path),
        (tmp_manifest, manifest_path),
    ):
        src.replace(dst)

    n_gating_sources = summary["n_gating_sources"]
    all_gating = summary[f"n_with_all_{n_gating_sources}_gating_sources"]
    print(f"wrote {out_tsv.relative_to(REPO_ROOT)}  n_rows={len(merged):,}")
    print(f"  per-source surface counts: {summary['per_source_counts']}")
    print(
        f"  agreement (k/{n_gating_sources} gating sources): "
        f"{summary['agreement_counts']}"
    )
    print(f"  all {n_gating_sources} gating sources agree: {all_gating:,}")
    print(
        f"  COMPARTMENTS (auxiliary): supported={summary['n_compartments_supported']:,} "
        f"unique={summary['n_compartments_unique']}"
    )


if __name__ == "__main__":
    main()
