"""BioMart query building, parsing, ortholog aggregation, and CSV/manifest writing."""

from __future__ import annotations

import csv
from collections import Counter, defaultdict
from collections.abc import Callable
from pathlib import Path
from typing import Any

from accessible_surfaceome.sources._ensembl_compara_inputs import (
    ResolvedGene,
    normalize_ensembl_gene_id,
    normalize_target_gene_id,
    parse_confidence_one,
    parse_float,
)
from accessible_surfaceome.sources._support.traceability import (
    build_file_record,
    relative_to_repo,
    write_manifest,
)

BIOMART_ATTRIBUTES = [
    "ensembl_gene_id",
    "external_gene_name",
    "mmusculus_homolog_ensembl_gene",
    "mmusculus_homolog_associated_gene_name",
    "mmusculus_homolog_orthology_type",
    "mmusculus_homolog_orthology_confidence",
    "mmusculus_homolog_perc_id",
    "mfascicularis_homolog_ensembl_gene",
    "mfascicularis_homolog_associated_gene_name",
    "mfascicularis_homolog_orthology_type",
    "mfascicularis_homolog_orthology_confidence",
    "mfascicularis_homolog_perc_id",
]

GENE_OUTPUT_FIELDNAMES = [
    "input_gene_symbol",
    "resolver_resolved_gene_symbol",
    "resolver_mapping_status",
    "resolver_ensembl_gene_ids",
    "query_ensembl_gene_ids",
    "n_query_ensembl_gene_ids",
    "n_input_rows_for_gene",
    "input_uniprot_ids",
    "mouse_has_one2one_high_confidence",
    "mouse_supporting_query_ensembl_ids",
    "n_mouse_supporting_query_ensembl_ids",
    "cyno_has_one2one_high_confidence",
    "cyno_supporting_query_ensembl_ids",
    "n_cyno_supporting_query_ensembl_ids",
    "has_one_or_both_species_pass",
    "has_both_species_pass",
]

QUERY_OUTPUT_FIELDNAMES = [
    "query_ensembl_gene_id",
    "query_input_gene_symbols",
    "n_input_genes_for_query_id",
    "n_biomart_rows_for_query_id",
    "mouse_has_one2one_high_confidence",
    "mouse_target_ensembl_gene_id",
    "mouse_target_gene_symbol",
    "mouse_target_percent_identity",
    "mouse_orthology_type",
    "mouse_orthology_confidence",
    "cyno_has_one2one_high_confidence",
    "cyno_target_ensembl_gene_id",
    "cyno_target_gene_symbol",
    "cyno_target_percent_identity",
    "cyno_orthology_type",
    "cyno_orthology_confidence",
    "has_one_or_both_species_pass",
    "has_both_species_pass",
]

RAW_OUTPUT_FIELDNAMES = [
    "human_ensembl_gene_id",
    "human_gene_symbol",
    "mouse_homolog_ensembl_gene_id",
    "mouse_homolog_gene_symbol",
    "mouse_homology_type",
    "mouse_homology_confidence",
    "mouse_target_percent_identity",
    "mouse_pass_one2one_high_confidence",
    "cyno_homolog_ensembl_gene_id",
    "cyno_homolog_gene_symbol",
    "cyno_homology_type",
    "cyno_homology_confidence",
    "cyno_target_percent_identity",
    "cyno_pass_one2one_high_confidence",
]


def build_biomart_query_xml(ensembl_ids: list[str]) -> str:
    attr_xml = "\n".join(
        [f'    <Attribute name="{attr}" />' for attr in BIOMART_ATTRIBUTES]
    )
    id_value = ",".join(ensembl_ids)
    return (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        "<!DOCTYPE Query>\n"
        '<Query virtualSchemaName="default" formatter="TSV" header="0" uniqueRows="0" datasetConfigVersion="0.6">\n'
        '  <Dataset name="hsapiens_gene_ensembl" interface="default">\n'
        f'    <Filter name="ensembl_gene_id" value="{id_value}" />\n'
        f"{attr_xml}\n"
        "  </Dataset>\n"
        "</Query>\n"
    )


def parse_biomart_tsv(payload: str) -> list[dict[str, str]]:
    """Parse a BioMart TSV chunk using the fixed attribute ordering."""
    rows: list[dict[str, str]] = []
    for line in payload.splitlines():
        if not line.strip():
            continue
        values = line.split("\t")
        if len(values) < len(BIOMART_ATTRIBUTES):
            values = values + [""] * (len(BIOMART_ATTRIBUTES) - len(values))
        if len(values) > len(BIOMART_ATTRIBUTES):
            values = values[: len(BIOMART_ATTRIBUTES)]
        row: dict[str, str] = {
            BIOMART_ATTRIBUTES[idx]: (values[idx] or "").strip()
            for idx in range(len(BIOMART_ATTRIBUTES))
        }
        row["ensembl_gene_id"] = (
            normalize_ensembl_gene_id(row.get("ensembl_gene_id") or "") or ""
        )
        rows.append(row)
    return rows


def choose_best_species_row(
    rows: list[dict[str, str]], prefix: str
) -> dict[str, str] | None:
    """Best one-to-one + high-confidence row for the species, ranked by % identity."""
    passing: list[dict[str, str]] = []
    for row in rows:
        orthology_type = (
            (row.get(f"{prefix}_homolog_orthology_type") or "").strip().lower()
        )
        confidence = row.get(f"{prefix}_homolog_orthology_confidence") or ""
        homolog_ensg = normalize_target_gene_id(
            row.get(f"{prefix}_homolog_ensembl_gene") or ""
        )
        if orthology_type != "ortholog_one2one":
            continue
        if not parse_confidence_one(confidence):
            continue
        if not homolog_ensg:
            continue
        passing.append(row)

    if not passing:
        return None

    passing.sort(
        key=lambda row: (
            -(parse_float(row.get(f"{prefix}_homolog_perc_id") or "") or -1.0),
            row.get(f"{prefix}_homolog_ensembl_gene") or "",
        )
    )
    return passing[0]


def write_csv(path: Path, fieldnames: list[str], rows: list[dict[str, Any]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=fieldnames, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(rows)


def fetch_all_biomart_rows(
    id_chunks: list[list[str]],
    *,
    timeout: int,
    retry_max_attempts: int,
    min_request_interval_ms: int,
    fetch_fn: Callable[..., str],
    parse_fn: Callable[[str], list[dict[str, str]]] = parse_biomart_tsv,
) -> list[dict[str, str]]:
    """Fetch and parse all BioMart chunks sequentially with progress logging."""
    biomart_rows: list[dict[str, str]] = []
    for idx, id_chunk in enumerate(id_chunks, start=1):
        payload = fetch_fn(
            ensembl_ids=id_chunk,
            timeout=timeout,
            retry_max_attempts=retry_max_attempts,
            min_request_interval_ms=min_request_interval_ms,
        )
        parsed = parse_fn(payload)
        biomart_rows.extend(parsed)
        print(
            f"Completed {idx}/{len(id_chunks)} BioMart chunks "
            f"({len(id_chunk)} IDs, {len(parsed)} rows)",
            flush=True,
        )
    return biomart_rows


def build_query_rows(
    unique_query_ensg: list[str],
    biomart_rows: list[dict[str, str]],
    resolved_genes: dict[str, ResolvedGene],
) -> tuple[list[dict[str, Any]], dict[str, dict[str, Any]]]:
    """Aggregate BioMart rows into per-query-Ensembl-ID rows and pass flags."""
    rows_by_human_ensg: dict[str, list[dict[str, str]]] = defaultdict(list)
    for row in biomart_rows:
        ensg = row.get("ensembl_gene_id") or ""
        if ensg:
            rows_by_human_ensg[ensg].append(row)

    query_to_input_genes: dict[str, set[str]] = defaultdict(set)
    for resolved in resolved_genes.values():
        for ensg in resolved.query_ensembl_gene_ids:
            query_to_input_genes[ensg].add(resolved.input_gene_symbol)

    query_rows: list[dict[str, Any]] = []
    query_pass_map: dict[str, dict[str, Any]] = {}

    for ensg in unique_query_ensg:
        qrows = rows_by_human_ensg.get(ensg, [])
        mouse_best = choose_best_species_row(qrows, "mmusculus")
        cyno_best = choose_best_species_row(qrows, "mfascicularis")

        mouse_pass = mouse_best is not None
        cyno_pass = cyno_best is not None
        query_pass_map[ensg] = {"mouse_pass": mouse_pass, "cyno_pass": cyno_pass}

        query_rows.append(
            {
                "query_ensembl_gene_id": ensg,
                "query_input_gene_symbols": "|".join(
                    sorted(query_to_input_genes.get(ensg, set()))
                ),
                "n_input_genes_for_query_id": len(
                    query_to_input_genes.get(ensg, set())
                ),
                "n_biomart_rows_for_query_id": len(qrows),
                "mouse_has_one2one_high_confidence": "1" if mouse_pass else "0",
                "mouse_target_ensembl_gene_id": (
                    normalize_target_gene_id(
                        mouse_best.get("mmusculus_homolog_ensembl_gene") or ""
                    )
                    if mouse_best
                    else ""
                ),
                "mouse_target_gene_symbol": (
                    (mouse_best.get("mmusculus_homolog_associated_gene_name") or "")
                    if mouse_best
                    else ""
                ),
                "mouse_target_percent_identity": (
                    (mouse_best.get("mmusculus_homolog_perc_id") or "")
                    if mouse_best
                    else ""
                ),
                "mouse_orthology_type": (
                    (mouse_best.get("mmusculus_homolog_orthology_type") or "")
                    if mouse_best
                    else ""
                ),
                "mouse_orthology_confidence": (
                    (mouse_best.get("mmusculus_homolog_orthology_confidence") or "")
                    if mouse_best
                    else ""
                ),
                "cyno_has_one2one_high_confidence": "1" if cyno_pass else "0",
                "cyno_target_ensembl_gene_id": (
                    normalize_target_gene_id(
                        cyno_best.get("mfascicularis_homolog_ensembl_gene") or ""
                    )
                    if cyno_best
                    else ""
                ),
                "cyno_target_gene_symbol": (
                    (cyno_best.get("mfascicularis_homolog_associated_gene_name") or "")
                    if cyno_best
                    else ""
                ),
                "cyno_target_percent_identity": (
                    (cyno_best.get("mfascicularis_homolog_perc_id") or "")
                    if cyno_best
                    else ""
                ),
                "cyno_orthology_type": (
                    (cyno_best.get("mfascicularis_homolog_orthology_type") or "")
                    if cyno_best
                    else ""
                ),
                "cyno_orthology_confidence": (
                    (cyno_best.get("mfascicularis_homolog_orthology_confidence") or "")
                    if cyno_best
                    else ""
                ),
                "has_one_or_both_species_pass": "1"
                if (mouse_pass or cyno_pass)
                else "0",
                "has_both_species_pass": "1" if (mouse_pass and cyno_pass) else "0",
            }
        )

    query_rows.sort(key=lambda row: row["query_ensembl_gene_id"])
    return query_rows, query_pass_map


def build_gene_rows(
    resolved_genes: dict[str, ResolvedGene],
    query_pass_map: dict[str, dict[str, Any]],
) -> tuple[list[dict[str, Any]], Counter[str]]:
    """Aggregate query pass flags into per-input-gene rows."""
    gene_rows: list[dict[str, Any]] = []
    mapping_status_counts: Counter[str] = Counter()

    for input_gene_symbol in sorted(resolved_genes.keys()):
        resolved = resolved_genes[input_gene_symbol]
        mapping_status_counts[resolved.mapping_status] += 1

        query_ids = resolved.query_ensembl_gene_ids
        mouse_supporting_ids = [
            ensg for ensg in query_ids if query_pass_map.get(ensg, {}).get("mouse_pass")
        ]
        cyno_supporting_ids = [
            ensg for ensg in query_ids if query_pass_map.get(ensg, {}).get("cyno_pass")
        ]

        mouse_has = bool(mouse_supporting_ids)
        cyno_has = bool(cyno_supporting_ids)
        input_uniprot_ids = sorted(
            {
                record.input_uniprot_id
                for record in resolved.input_records
                if record.input_uniprot_id
            }
        )

        gene_rows.append(
            {
                "input_gene_symbol": resolved.input_gene_symbol,
                "resolver_resolved_gene_symbol": resolved.resolved_gene_symbol,
                "resolver_mapping_status": resolved.mapping_status,
                "resolver_ensembl_gene_ids": "|".join(
                    resolved.resolver_ensembl_gene_ids
                ),
                "query_ensembl_gene_ids": "|".join(query_ids),
                "n_query_ensembl_gene_ids": len(query_ids),
                "n_input_rows_for_gene": len(resolved.input_records),
                "input_uniprot_ids": "|".join(input_uniprot_ids),
                "mouse_has_one2one_high_confidence": "1" if mouse_has else "0",
                "mouse_supporting_query_ensembl_ids": "|".join(mouse_supporting_ids),
                "n_mouse_supporting_query_ensembl_ids": len(mouse_supporting_ids),
                "cyno_has_one2one_high_confidence": "1" if cyno_has else "0",
                "cyno_supporting_query_ensembl_ids": "|".join(cyno_supporting_ids),
                "n_cyno_supporting_query_ensembl_ids": len(cyno_supporting_ids),
                "has_one_or_both_species_pass": "1" if (mouse_has or cyno_has) else "0",
                "has_both_species_pass": "1" if (mouse_has and cyno_has) else "0",
            }
        )

    gene_rows.sort(
        key=lambda row: (row["input_gene_symbol"], row["resolver_resolved_gene_symbol"])
    )
    return gene_rows, mapping_status_counts


def build_biomart_raw_rows(biomart_rows: list[dict[str, str]]) -> list[dict[str, Any]]:
    """Format and sort raw BioMart homology rows with per-row pass indicators."""
    biomart_raw_rows: list[dict[str, Any]] = []
    for row in biomart_rows:
        mouse_pass_row = (
            (row.get("mmusculus_homolog_orthology_type") or "").strip().lower()
            == "ortholog_one2one"
            and parse_confidence_one(
                row.get("mmusculus_homolog_orthology_confidence") or ""
            )
            and bool(
                normalize_target_gene_id(
                    row.get("mmusculus_homolog_ensembl_gene") or ""
                )
            )
        )
        cyno_pass_row = (
            (row.get("mfascicularis_homolog_orthology_type") or "").strip().lower()
            == "ortholog_one2one"
            and parse_confidence_one(
                row.get("mfascicularis_homolog_orthology_confidence") or ""
            )
            and bool(
                normalize_target_gene_id(
                    row.get("mfascicularis_homolog_ensembl_gene") or ""
                )
            )
        )
        biomart_raw_rows.append(
            {
                "human_ensembl_gene_id": row.get("ensembl_gene_id") or "",
                "human_gene_symbol": row.get("external_gene_name") or "",
                "mouse_homolog_ensembl_gene_id": normalize_target_gene_id(
                    row.get("mmusculus_homolog_ensembl_gene") or ""
                ),
                "mouse_homolog_gene_symbol": row.get(
                    "mmusculus_homolog_associated_gene_name"
                )
                or "",
                "mouse_homology_type": row.get("mmusculus_homolog_orthology_type")
                or "",
                "mouse_homology_confidence": row.get(
                    "mmusculus_homolog_orthology_confidence"
                )
                or "",
                "mouse_target_percent_identity": row.get("mmusculus_homolog_perc_id")
                or "",
                "mouse_pass_one2one_high_confidence": "1" if mouse_pass_row else "0",
                "cyno_homolog_ensembl_gene_id": normalize_target_gene_id(
                    row.get("mfascicularis_homolog_ensembl_gene") or ""
                ),
                "cyno_homolog_gene_symbol": row.get(
                    "mfascicularis_homolog_associated_gene_name"
                )
                or "",
                "cyno_homology_type": row.get("mfascicularis_homolog_orthology_type")
                or "",
                "cyno_homology_confidence": row.get(
                    "mfascicularis_homolog_orthology_confidence"
                )
                or "",
                "cyno_target_percent_identity": row.get("mfascicularis_homolog_perc_id")
                or "",
                "cyno_pass_one2one_high_confidence": "1" if cyno_pass_row else "0",
            }
        )

    biomart_raw_rows.sort(
        key=lambda row: (
            row["human_ensembl_gene_id"],
            row["mouse_homolog_ensembl_gene_id"],
            row["cyno_homolog_ensembl_gene_id"],
        )
    )
    return biomart_raw_rows


def build_summary_row(
    *,
    n_input_rows: int,
    n_unique_query_ensg: int,
    gene_rows: list[dict[str, Any]],
) -> dict[str, Any]:
    """Compute overall counts and pass proportions across resolved genes."""
    total_genes = len(gene_rows)
    genes_mouse = sum(
        row["mouse_has_one2one_high_confidence"] == "1" for row in gene_rows
    )
    genes_cyno = sum(
        row["cyno_has_one2one_high_confidence"] == "1" for row in gene_rows
    )
    genes_one_or_both = sum(
        row["has_one_or_both_species_pass"] == "1" for row in gene_rows
    )
    genes_both = sum(row["has_both_species_pass"] == "1" for row in gene_rows)
    genes_with_no_query_ids = sum(
        int(row["n_query_ensembl_gene_ids"]) == 0 for row in gene_rows
    )

    return {
        "total_input_rows": n_input_rows,
        "total_unique_genes": total_genes,
        "total_unique_query_ensembl_gene_ids": n_unique_query_ensg,
        "genes_with_no_query_ensembl_ids": genes_with_no_query_ids,
        "genes_with_mouse_one2one_high_confidence": genes_mouse,
        "genes_with_cyno_one2one_high_confidence": genes_cyno,
        "genes_with_one_or_both_species_pass": genes_one_or_both,
        "genes_with_both_species_pass": genes_both,
        "proportion_mouse": round(genes_mouse / total_genes, 6) if total_genes else 0.0,
        "proportion_cyno": round(genes_cyno / total_genes, 6) if total_genes else 0.0,
        "proportion_one_or_both": round(genes_one_or_both / total_genes, 6)
        if total_genes
        else 0.0,
        "proportion_both": round(genes_both / total_genes, 6) if total_genes else 0.0,
    }


def write_compara_outputs(
    *,
    root: Path,
    script_path: Path,
    dataset: str,
    biomart_url: str,
    mouse_taxon_id: int,
    cyno_taxon_id: int,
    input_csv: Path,
    hgnc_tsv: Path,
    gene_output: Path,
    query_output: Path,
    raw_output: Path,
    summary_output: Path,
    manifest_path: Path,
    gene_rows: list[dict[str, Any]],
    query_rows: list[dict[str, Any]],
    biomart_raw_rows: list[dict[str, Any]],
    summary_row: dict[str, Any],
    n_input_rows: int,
    n_unique_genes: int,
    mapping_status_counts: Counter[str],
    n_unique_query_ensg: int,
    n_biomart_rows: int,
    n_biomart_chunks: int,
    chunk_size: int,
) -> None:
    """Write all four CSV outputs and the traceability manifest."""
    write_csv(gene_output, GENE_OUTPUT_FIELDNAMES, gene_rows)
    write_csv(query_output, QUERY_OUTPUT_FIELDNAMES, query_rows)
    write_csv(raw_output, RAW_OUTPUT_FIELDNAMES, biomart_raw_rows)
    write_csv(summary_output, list(summary_row.keys()), [summary_row])

    manifest_records = [
        build_file_record(
            repo_root=root,
            file_path=gene_output,
            source_url=biomart_url,
            dataset=dataset,
            status="downloaded",
            note="Gene-level mouse/cyno ortholog pass flags (ortholog_one2one + confidence=1).",
        ),
        build_file_record(
            repo_root=root,
            file_path=query_output,
            source_url=biomart_url,
            dataset=dataset,
            status="downloaded",
            note="Per-Ensembl-query-ID ortholog pass flags for mouse/cyno.",
        ),
        build_file_record(
            repo_root=root,
            file_path=raw_output,
            source_url=biomart_url,
            dataset=dataset,
            status="downloaded",
            note="Raw BioMart homology rows for queried human Ensembl IDs.",
        ),
        build_file_record(
            repo_root=root,
            file_path=summary_output,
            source_url=biomart_url,
            dataset=dataset,
            status="downloaded",
            note="Summary proportions for mouse/cyno ortholog pass criteria.",
        ),
    ]
    write_manifest(
        manifest_path,
        dataset=dataset,
        script=script_path.as_posix(),
        records=manifest_records,
        extras={
            "input_csv": relative_to_repo(input_csv, root),
            "hgnc_tsv": relative_to_repo(hgnc_tsv, root),
            "input_rows": n_input_rows,
            "unique_input_genes": n_unique_genes,
            "resolver_mapping_status_counts": dict(mapping_status_counts),
            "unique_query_ensembl_gene_ids": n_unique_query_ensg,
            "biomart_rows_returned": n_biomart_rows,
            "biomart_chunk_count": n_biomart_chunks,
            "biomart_chunk_size": max(1, chunk_size),
            "mouse_taxon_id": mouse_taxon_id,
            "cyno_taxon_id": cyno_taxon_id,
            **summary_row,
        },
    )
