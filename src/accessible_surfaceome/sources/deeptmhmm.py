"""DeepTMHMM: build input FASTAs and parse output `.3line` predictions.

Two subcommands::

    python -m accessible_surfaceome.sources.deeptmhmm download
    python -m accessible_surfaceome.sources.deeptmhmm build

``download`` builds the per-cohort FASTA input sets that get fed into
the third-party DeepTMHMM 1.0.24 pipeline (see
``src/accessible_surfaceome/tools/install_deeptmhmm_academic.py``). The
actual prediction step is run out-of-band by that tool; its
``predicted_topologies.3line`` outputs land under
``data/external/deeptmhmm_surfaceome_predictions/<cohort>/``.

``build`` parses those .3line files into per-cohort TSVs for the M1
candidate-universe merge. (See the ``build_main`` docstring below for
the row schema.)

Build phase details (parsed by ``build_main``):

Inputs: per-cohort `predicted_topologies.3line` files under
``data/external/deeptmhmm_surfaceome_predictions/<cohort>/`` produced by the
DeepTMHMM 1.0.24 pipeline. The 3-line format is::

    >sp|ACCESSION|ENTRY_NAME | LABEL
    <amino acid sequence>
    <per-residue topology string over alphabet {S, O, M, I, B}>

DeepTMHMM emits one of five class labels per protein:
``TM`` (alpha-helical transmembrane), ``SP`` (signal peptide only, predicted
secreted), ``SP+TM`` (signal peptide + TM helices), ``BETA`` (beta-barrel
transmembrane), ``GLOB`` (globular / soluble, no TM or SP).

Outputs: per-cohort TSVs under ``data/processed/deeptmhmm/`` with one row per
UniProt accession as it appears in the 3-line header (isoform suffix
preserved in ``uniprot_accession_full``; the base accession is written to
``uniprot_accession`` for join convenience). Columns:

- identifiers: ``uniprot_accession``, ``uniprot_accession_full``,
  ``uniprot_entry_name``
- classification: ``deeptmhmm_label`` (one of TM/SP/SP+TM/BETA/GLOB)
- topology summaries: ``protein_length``, ``tm_helix_count``,
  ``beta_strand_count``, ``has_signal_peptide``, ``signal_peptide_length``
- terminal orientation (ignoring SP residues):
  ``n_term_side``, ``c_term_side`` (each ``I``/``O``/``M``/``B`` or empty),
  ``n_term_extracellular``, ``c_term_extracellular``,
  ``n_term_intracellular``, ``c_term_intracellular``
- derived flags: ``predicted_surface_membrane`` (1 iff label in
  {TM, SP+TM}), ``predicted_secreted`` (1 iff label == SP).
  BETA is deliberately excluded: human beta-barrel membrane proteins
  are essentially mitochondrial outer membrane (VDAC1/2/3, TOMM40,
  SAMM50, MTX1/2), not plasma-membrane / cell-surface proteins.

Also writes:
- ``deeptmhmm_build_summary.json`` — per-cohort row counts, label
  distributions, union accession coverage
- ``deeptmhmm_build_traceability.json`` — source file SHA256s and
  capture time

The terminal-orientation logic matches
``annotate_afdb_with_deeptmhmm_orientation.py``: the first/last topology
character *after skipping leading/trailing ``S`` residues* defines the
mature-chain termini side.
"""

from __future__ import annotations

import argparse
from pathlib import Path

from accessible_surfaceome.sources._deeptmhmm_cohorts import (
    DEFAULT_AFDB_BY_GENE_CSV as DEFAULT_AFDB_BY_GENE_CSV,
    DEFAULT_MANIFEST as DEFAULT_MANIFEST,
    DEFAULT_ORTHOLOG_QUERY_CSV as DEFAULT_ORTHOLOG_QUERY_CSV,
    DEFAULT_OUTPUT_DIR as DEFAULT_OUTPUT_DIR,
    DEFAULT_SURFACEOME_CSV as DEFAULT_SURFACEOME_CSV,
    DOWNLOAD_DATASET as DOWNLOAD_DATASET,
    SPECIES_CONFIG as SPECIES_CONFIG,
    OrthologTarget as OrthologTarget,
    _download_parse_args as _download_parse_args,
    build_human_fasta_set as build_human_fasta_set,
    build_ortholog_fasta_set as build_ortholog_fasta_set,
    load_human_canonical_targets as load_human_canonical_targets,
    load_human_isoform_targets as load_human_isoform_targets,
    load_non_hla_gene_set as load_non_hla_gene_set,
    load_ortholog_targets as load_ortholog_targets,
    read_dict_rows as read_dict_rows,
    run_download,
    summarize_status as summarize_status,
    write_csv as write_csv,
    write_fasta as write_fasta,
)
from accessible_surfaceome.sources._deeptmhmm_parse import (
    COHORTS as COHORTS,
    DATASET as DATASET,
    DEFAULT_INPUT_DIR as DEFAULT_INPUT_DIR,
    JSONL_EXTRA_COLUMNS as JSONL_EXTRA_COLUMNS,
    MANIFEST_JSON as MANIFEST_JSON,
    OUTPUT_COLUMNS as OUTPUT_COLUMNS,
    ROOT as ROOT,
    SUMMARY_JSON as SUMMARY_JSON,
    SURFACE_MEMBRANE_LABELS as SURFACE_MEMBRANE_LABELS,
    VALID_LABELS as VALID_LABELS,
    _build_parse_args as _build_parse_args,
    _count_runs as _count_runs,
    _split_base_accession as _split_base_accession,
    _terminal_state as _terminal_state,
    _translate_orientation as _translate_orientation,
    parse_3line as parse_3line,
    run_build,
    write_jsonl as write_jsonl,
    write_tsv as write_tsv,
)
from accessible_surfaceome.sources._deeptmhmm_sweep import (
    DEEPTMHMM_MAX_SEQUENCE_LENGTH as DEEPTMHMM_MAX_SEQUENCE_LENGTH,
    DEEPTMHMM_PACKAGE_DIR as DEEPTMHMM_PACKAGE_DIR,
    DEEPTMHMM_TOOL_VERSION as DEEPTMHMM_TOOL_VERSION,
    DEEPTMHMM_VENV as DEEPTMHMM_VENV,
    SEQUENCE_CACHE_DIR as SEQUENCE_CACHE_DIR,
    _ensure_thread_patched_predict as _ensure_thread_patched_predict,
    assemble_batch_fasta as assemble_batch_fasta,
    fasta_cache_path as fasta_cache_path,
    fetch_uniprot_fastas_to_cache as fetch_uniprot_fastas_to_cache,
    resolve_deeptmhmm_paths as resolve_deeptmhmm_paths,
    run_deeptmhmm_batch as run_deeptmhmm_batch,
)
from accessible_surfaceome.sources._deeptmhmm_uniprot import (
    _BLOSUM_NONSTANDARD as _BLOSUM_NONSTANDARD,
    _FASTA_SEQ_LINE_RE as _FASTA_SEQ_LINE_RE,
    RETRYABLE_HTTP_CODES as RETRYABLE_HTTP_CODES,
    UNIPROT_FASTA_TEMPLATE as UNIPROT_FASTA_TEMPLATE,
    UNIPROT_SEARCH_URL as UNIPROT_SEARCH_URL,
    FastaRecord as FastaRecord,
    _sanitize_for_blosum as _sanitize_for_blosum,
    canonicalize_uniprot_id as canonicalize_uniprot_id,
    choose_best_candidate as choose_best_candidate,
    coverage_normalized_identity as coverage_normalized_identity,
    fetch_text_with_retries as fetch_text_with_retries,
    fetch_uniprot_fasta as fetch_uniprot_fasta,
    is_hla_gene as is_hla_gene,
    normalize_gene_name_tokens as normalize_gene_name_tokens,
    normalize_symbol as normalize_symbol,
    parse_bool_token as parse_bool_token,
    parse_fasta as parse_fasta,
    parse_tsv_rows as parse_tsv_rows,
    resolve_uniprot_by_ensembl_gene as resolve_uniprot_by_ensembl_gene,
    search_uniprot_gene_candidates as search_uniprot_gene_candidates,
    split_pipe as split_pipe,
)
from accessible_surfaceome.sources._support.traceability import (
    USER_AGENT as USER_AGENT,
    build_file_record as build_file_record,
    relative_to_repo as relative_to_repo,
    sha256_file as sha256_file,
    utc_now_iso as utc_now_iso,
    write_manifest as write_manifest,
)


def build_main(argv: list[str] | None = None) -> None:
    run_build(
        argv,
        script_path=Path(__file__),
        default_output_dir=DEFAULT_OUTPUT_DIR,
        parse_fn=parse_3line,
    )


def download_main(argv: list[str] | None = None) -> None:
    """Build cohort FASTA files and metadata with traceability manifest."""
    run_download(argv, script_path=Path(__file__))


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser(
        "download", help="Build DeepTMHMM input FASTA cohorts.", add_help=False
    )
    sub.add_parser(
        "build",
        help="Parse DeepTMHMM .3line predictions for the M1 merge.",
        add_help=False,
    )
    args, remainder = parser.parse_known_args(argv)
    if args.command == "download":
        download_main(remainder)
    elif args.command == "build":
        build_main(remainder)


if __name__ == "__main__":
    main()
