"""Ensembl Compara mouse + cynomolgus orthology pull (BioMart REST).

Ported from ``Deliverome-Project/deliverome-internal``'s
``scripts/data_collection/download_ensembl_compara_surfaceome_orthologs.py``.

Why BioMart and not the Ensembl REST homology endpoint: the REST homology
payload doesn't expose Ensembl's orthology confidence flag, and we want the
strict ``ortholog_one2one`` + ``confidence=1`` filter for preclinical-model
selection.

One subcommand::

    python -m accessible_surfaceome.sources.ensembl_compara download

Default input: the M1 candidate-universe TSV
(``data/processed/candidate_universe/candidate_universe.tsv``). Default HGNC
TSV: ``data/raw/hgnc_complete_set.tsv``. Both are overridable via CLI flags.

Outputs (under ``data/external/ensembl_compara_surfaceome_expressed/``):

* ``compara_mouse_cyno_one2one_highconf_by_ensembl_query.csv`` — per query
  Ensembl-ID rows with pass flags for mouse + cyno. This is the file
  ``sources.deeptmhmm`` consumes via ``--ortholog-query-csv``.
* ``compara_mouse_cyno_one2one_highconf_by_gene.csv`` — per gene-symbol rows.
* ``compara_mouse_cyno_biomart_raw_rows.csv`` — raw BioMart payload rows.
* ``compara_mouse_cyno_one2one_highconf_summary.csv`` — proportions summary.
* ``download_traceability.json`` — manifest with SHA256s + capture time.
"""

from __future__ import annotations

import argparse
import sys
import time
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import quote
from urllib.request import Request, urlopen

from accessible_surfaceome.paths import REPO_ROOT as ROOT
from accessible_surfaceome.sources._ensembl_compara_biomart import (
    BIOMART_ATTRIBUTES as BIOMART_ATTRIBUTES,
    build_biomart_query_xml as build_biomart_query_xml,
    build_biomart_raw_rows,
    build_gene_rows,
    build_query_rows,
    build_summary_row,
    choose_best_species_row as choose_best_species_row,
    fetch_all_biomart_rows,
    parse_biomart_tsv as parse_biomart_tsv,
    write_compara_outputs,
    write_csv as write_csv,
)
from accessible_surfaceome.sources._ensembl_compara_inputs import (
    _ENSEMBL_COLS as _ENSEMBL_COLS,
    _ENSG_WITH_OPTIONAL_VERSION as _ENSG_WITH_OPTIONAL_VERSION,
    _GENE_SYMBOL_COLS as _GENE_SYMBOL_COLS,
    _UNIPROT_COLS as _UNIPROT_COLS,
    InputRecord as InputRecord,
    ResolvedGene as ResolvedGene,
    _detect_delimiter as _detect_delimiter,
    _pick_col as _pick_col,
    build_resolved_genes as build_resolved_genes,
    chunked as chunked,
    load_hgnc_maps as load_hgnc_maps,
    load_input_records as load_input_records,
    normalize_ensembl_gene_id as normalize_ensembl_gene_id,
    normalize_symbol as normalize_symbol,
    normalize_target_gene_id as normalize_target_gene_id,
    parse_confidence_one as parse_confidence_one,
    parse_ensembl_gene_ids as parse_ensembl_gene_ids,
    parse_float as parse_float,
    resolve_gene_symbol as resolve_gene_symbol,
)
from accessible_surfaceome.sources._support.traceability import (
    USER_AGENT as USER_AGENT,
    build_file_record as build_file_record,
    relative_to_repo as relative_to_repo,
    write_manifest as write_manifest,
)

DATASET = "Ensembl_Compara_surfaceome_mouse_cyno"
BIOMART_URL = "https://www.ensembl.org/biomart/martservice"

MOUSE_TAXON_ID = 10090
CYNO_TAXON_ID = 9544

RETRYABLE_HTTP_CODES = {408, 409, 425, 429, 500, 502, 503, 504}

DEFAULT_INPUT = (
    ROOT / "data" / "processed" / "candidate_universe" / "candidate_universe.tsv"
)
DEFAULT_HGNC = ROOT / "data" / "raw" / "hgnc_complete_set.tsv"
DEFAULT_OUTPUT_DIR = ROOT / "data" / "external" / "ensembl_compara_surfaceome_expressed"
DEFAULT_GENE_OUTPUT = (
    DEFAULT_OUTPUT_DIR / "compara_mouse_cyno_one2one_highconf_by_gene.csv"
)
DEFAULT_QUERY_OUTPUT = (
    DEFAULT_OUTPUT_DIR / "compara_mouse_cyno_one2one_highconf_by_ensembl_query.csv"
)
DEFAULT_RAW_OUTPUT = DEFAULT_OUTPUT_DIR / "compara_mouse_cyno_biomart_raw_rows.csv"
DEFAULT_SUMMARY_OUTPUT = (
    DEFAULT_OUTPUT_DIR / "compara_mouse_cyno_one2one_highconf_summary.csv"
)
DEFAULT_MANIFEST = DEFAULT_OUTPUT_DIR / "download_traceability.json"


def fetch_biomart_chunk(
    *,
    ensembl_ids: list[str],
    timeout: int,
    retry_max_attempts: int,
    min_request_interval_ms: int,
) -> str:
    """Fetch one BioMart chunk's TSV payload, retrying on transient failures."""
    query_xml = build_biomart_query_xml(ensembl_ids)
    query_url = f"{BIOMART_URL}?query={quote(query_xml)}"

    for attempt in range(1, max(1, retry_max_attempts) + 1):
        if attempt > 1:
            min_interval_s = max(0.0, min_request_interval_ms / 1000.0)
            backoff_s = float(2 ** (attempt - 2))
            time.sleep(max(min_interval_s, backoff_s))

        request = Request(
            query_url,
            headers={"User-Agent": USER_AGENT, "Accept": "text/plain"},
        )
        try:
            with urlopen(request, timeout=timeout) as response:  # noqa: S310
                payload = response.read().decode("utf-8", errors="replace")
        except HTTPError as exc:
            if exc.code in RETRYABLE_HTTP_CODES and attempt < retry_max_attempts:
                continue
            body = exc.read().decode("utf-8", errors="replace")[:300]
            raise RuntimeError(
                f"BioMart HTTP {exc.code} for chunk ({len(ensembl_ids)} IDs): {body}"
            ) from exc
        except URLError as exc:
            if attempt < retry_max_attempts:
                continue
            raise RuntimeError(
                f"BioMart request error for chunk ({len(ensembl_ids)} IDs): {exc!s}"
            ) from exc

        if payload.lstrip().startswith("Query ERROR"):
            if attempt < retry_max_attempts:
                continue
            raise RuntimeError(
                f"BioMart query error for chunk ({len(ensembl_ids)} IDs): {payload.strip()[:300]}"
            )

        return payload

    raise RuntimeError(f"BioMart retries exhausted for chunk ({len(ensembl_ids)} IDs)")


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input-csv", type=Path, default=DEFAULT_INPUT)
    parser.add_argument("--hgnc-tsv", type=Path, default=DEFAULT_HGNC)
    parser.add_argument("--gene-output-csv", type=Path, default=DEFAULT_GENE_OUTPUT)
    parser.add_argument("--query-output-csv", type=Path, default=DEFAULT_QUERY_OUTPUT)
    parser.add_argument("--raw-output-csv", type=Path, default=DEFAULT_RAW_OUTPUT)
    parser.add_argument(
        "--summary-output-csv", type=Path, default=DEFAULT_SUMMARY_OUTPUT
    )
    parser.add_argument("--manifest", type=Path, default=DEFAULT_MANIFEST)
    parser.add_argument("--chunk-size", type=int, default=250)
    parser.add_argument("--timeout", type=int, default=60)
    parser.add_argument("--retry-max-attempts", type=int, default=3)
    parser.add_argument("--min-request-interval-ms", type=int, default=200)
    parser.add_argument(
        "--limit",
        type=int,
        default=0,
        help="If >0, only query the first N unique Ensembl IDs (smoke-testing).",
    )
    return parser.parse_args(argv)


def download_main(argv: list[str] | None = None) -> None:
    """Run the BioMart pull and write all outputs + traceability manifest."""
    args = parse_args(argv)
    input_csv = args.input_csv.expanduser().resolve()
    hgnc_tsv = args.hgnc_tsv.expanduser().resolve()

    records = load_input_records(input_csv)
    symbol_to_ensg, alias_to_symbol, prev_to_symbol = load_hgnc_maps(hgnc_tsv)
    resolved_genes = build_resolved_genes(
        records, symbol_to_ensg, alias_to_symbol, prev_to_symbol
    )

    unique_query_ensg = sorted(
        {
            ensg
            for resolved in resolved_genes.values()
            for ensg in resolved.query_ensembl_gene_ids
            if ensg
        }
    )
    if args.limit and args.limit > 0:
        unique_query_ensg = unique_query_ensg[: args.limit]

    print(f"Input rows: {len(records)}")
    print(f"Unique genes: {len(resolved_genes)}")
    print(f"Unique Ensembl query IDs: {len(unique_query_ensg)}")

    id_chunks = chunked(unique_query_ensg, args.chunk_size)
    biomart_rows = fetch_all_biomart_rows(
        id_chunks,
        timeout=max(1, args.timeout),
        retry_max_attempts=max(1, args.retry_max_attempts),
        min_request_interval_ms=max(0, args.min_request_interval_ms),
        fetch_fn=fetch_biomart_chunk,
        parse_fn=parse_biomart_tsv,
    )

    query_rows, query_pass_map = build_query_rows(
        unique_query_ensg, biomart_rows, resolved_genes
    )
    gene_rows, mapping_status_counts = build_gene_rows(resolved_genes, query_pass_map)
    biomart_raw_rows = build_biomart_raw_rows(biomart_rows)
    summary_row = build_summary_row(
        n_input_rows=len(records),
        n_unique_query_ensg=len(unique_query_ensg),
        gene_rows=gene_rows,
    )

    gene_output = args.gene_output_csv.expanduser().resolve()
    query_output = args.query_output_csv.expanduser().resolve()
    raw_output = args.raw_output_csv.expanduser().resolve()
    summary_output = args.summary_output_csv.expanduser().resolve()
    manifest_path = args.manifest.expanduser().resolve()

    write_compara_outputs(
        root=ROOT,
        script_path=Path(__file__),
        dataset=DATASET,
        biomart_url=BIOMART_URL,
        mouse_taxon_id=MOUSE_TAXON_ID,
        cyno_taxon_id=CYNO_TAXON_ID,
        input_csv=input_csv,
        hgnc_tsv=hgnc_tsv,
        gene_output=gene_output,
        query_output=query_output,
        raw_output=raw_output,
        summary_output=summary_output,
        manifest_path=manifest_path,
        gene_rows=gene_rows,
        query_rows=query_rows,
        biomart_raw_rows=biomart_raw_rows,
        summary_row=summary_row,
        n_input_rows=len(records),
        n_unique_genes=len(resolved_genes),
        mapping_status_counts=mapping_status_counts,
        n_unique_query_ensg=len(unique_query_ensg),
        n_biomart_rows=len(biomart_rows),
        n_biomart_chunks=len(id_chunks),
        chunk_size=args.chunk_size,
    )

    print(str(gene_output))
    print(str(query_output))
    print(str(raw_output))
    print(str(summary_output))
    print(str(manifest_path))
    total_genes = summary_row["total_unique_genes"]
    if total_genes:
        genes_mouse = summary_row["genes_with_mouse_one2one_high_confidence"]
        genes_cyno = summary_row["genes_with_cyno_one2one_high_confidence"]
        print(
            f"Mouse one2one+high-confidence: {genes_mouse}/{total_genes} "
            f"({genes_mouse / total_genes * 100.0:.2f}%)"
        )
        print(
            f"Cyno one2one+high-confidence: {genes_cyno}/{total_genes} "
            f"({genes_cyno / total_genes * 100.0:.2f}%)"
        )


def main(argv: list[str] | None = None) -> None:
    """CLI dispatch: only ``download`` is supported today."""
    parser = argparse.ArgumentParser(prog="ensembl_compara", description=__doc__)
    parser.add_argument("subcommand", choices=["download"])
    args, rest = parser.parse_known_args(argv)
    if args.subcommand == "download":
        download_main(rest)


if __name__ == "__main__":
    main(sys.argv[1:])
