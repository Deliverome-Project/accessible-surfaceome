"""Input loading, ID normalization, and HGNC resolution for Ensembl Compara."""

from __future__ import annotations

import csv
import re
from collections import defaultdict
from dataclasses import dataclass
from pathlib import Path

_ENSG_WITH_OPTIONAL_VERSION = re.compile(r"^(ENSG\d{11})(?:\.\d+)?$", re.IGNORECASE)

# Also accept the columns the topology-sweep candidate set
# (build_topology_candidate_set.py) emits — so the ortholog + paralog
# producers can be pointed at the union cohort
# (data/processed/topology_run_<v>/candidate_accessions.tsv) directly via
# --input-csv, not just the DB-surface candidate_universe.tsv. Appended last
# so existing inputs keep picking their canonical gene_symbol column.
_GENE_SYMBOL_COLS = (
    "gene_symbol",
    "gene_symbol_resolved",
    "gene_symbol_input",
    "symbol",
    "cohort_symbol",
    "hgnc_symbol",
)
_UNIPROT_COLS = ("uniprot_accession", "uniprot_acc", "uniprot_id")
_ENSEMBL_COLS = ("ensembl_gene_id", "ensembl_gene", "ensembl_gene_ids")


@dataclass(frozen=True)
class InputRecord:
    """One input row (one gene)."""

    gene_symbol: str
    input_uniprot_id: str
    input_ensembl_gene_ids: list[str]


@dataclass(frozen=True)
class ResolvedGene:
    """Resolved gene symbol + the Ensembl IDs we'll query against BioMart."""

    input_gene_symbol: str
    resolved_gene_symbol: str
    mapping_status: str
    resolver_ensembl_gene_ids: list[str]
    query_ensembl_gene_ids: list[str]
    input_records: list[InputRecord]


def normalize_symbol(symbol: str) -> str:
    return (symbol or "").strip().upper()


def normalize_ensembl_gene_id(value: str) -> str | None:
    """Normalize Ensembl gene ID by stripping optional ``.<version>`` suffix."""
    normalized = str(value or "").strip().upper()
    if not normalized:
        return None
    match = _ENSG_WITH_OPTIONAL_VERSION.fullmatch(normalized)
    if not match:
        return None
    return match.group(1)


def normalize_target_gene_id(value: str) -> str:
    """Normalize non-human target Ensembl gene IDs (ENSMUSG..., ENSMFAG...)."""
    return str(value or "").strip().upper()


def parse_ensembl_gene_ids(raw_value: str) -> list[str]:
    """Parse one or more Ensembl IDs from a delimited field."""
    tokens = re.split(r"[;,|\s]+", (raw_value or "").strip())
    parsed: list[str] = []
    seen: set[str] = set()
    for token in tokens:
        cleaned = token.strip().strip("[]'\"")
        if not cleaned:
            continue
        normalized = normalize_ensembl_gene_id(cleaned)
        if not normalized or normalized in seen:
            continue
        seen.add(normalized)
        parsed.append(normalized)
    return parsed


def parse_float(value: str) -> float | None:
    try:
        return float(value)
    except TypeError, ValueError:
        return None


def parse_confidence_one(value: str) -> bool:
    """True iff BioMart's orthology confidence column reads as Ensembl-high."""
    return (value or "").strip() in {"1", "1.0", "true", "TRUE", "True"}


def _detect_delimiter(path: Path) -> str:
    suffix = path.suffix.lower()
    if suffix in {".tsv", ".tab"}:
        return "\t"
    return ","


def _pick_col(fieldnames: list[str], candidates: tuple[str, ...]) -> str | None:
    for candidate in candidates:
        if candidate in fieldnames:
            return candidate
    return None


def load_input_records(path: Path) -> list[InputRecord]:
    """Load input rows from a candidate-universe TSV/CSV.

    Accepts either the M1 ``candidate_universe.tsv`` (``uniprot_accession``,
    ``gene_symbol``) or any TSV/CSV exposing a gene-symbol column and a
    UniProt-accession column. ``ensembl_gene_id`` is optional — if absent
    the HGNC resolver fills it in.
    """
    if not path.exists():
        raise FileNotFoundError(f"Input file not found: {path}")
    delimiter = _detect_delimiter(path)
    with path.open(newline="", encoding="utf-8") as handle:
        reader = csv.DictReader(handle, delimiter=delimiter)
        fieldnames = list(reader.fieldnames or [])
        if not fieldnames:
            raise ValueError(f"Input file has no header: {path}")
        gene_col = _pick_col(fieldnames, _GENE_SYMBOL_COLS)
        uniprot_col = _pick_col(fieldnames, _UNIPROT_COLS)
        ensembl_col = _pick_col(fieldnames, _ENSEMBL_COLS)
        if gene_col is None:
            raise ValueError(
                f"Input {path} missing a gene-symbol column (one of {list(_GENE_SYMBOL_COLS)})"
            )
        if uniprot_col is None:
            raise ValueError(
                f"Input {path} missing a UniProt column (one of {list(_UNIPROT_COLS)})"
            )

        records: list[InputRecord] = []
        for row in reader:
            gene_symbol = normalize_symbol(row.get(gene_col) or "")
            if not gene_symbol:
                continue
            uniprot = (row.get(uniprot_col) or "").strip().upper()
            ensembl_raw = (row.get(ensembl_col) or "") if ensembl_col else ""
            records.append(
                InputRecord(
                    gene_symbol=gene_symbol,
                    input_uniprot_id=uniprot,
                    input_ensembl_gene_ids=parse_ensembl_gene_ids(ensembl_raw),
                )
            )
        return records


def load_hgnc_maps(
    path: Path,
) -> tuple[dict[str, set[str]], dict[str, str], dict[str, str]]:
    """Build HGNC symbol/alias/previous-symbol → Ensembl-gene-ID maps."""
    if not path.exists():
        raise FileNotFoundError(f"HGNC TSV not found: {path}")

    symbol_to_ensg: dict[str, set[str]] = {}
    alias_to_symbol: dict[str, str] = {}
    prev_to_symbol: dict[str, str] = {}

    with path.open(newline="", encoding="utf-8") as handle:
        reader = csv.DictReader(handle, delimiter="\t")
        required = {"symbol", "alias_symbol", "prev_symbol", "ensembl_gene_id"}
        if not reader.fieldnames or not required.issubset(set(reader.fieldnames)):
            raise ValueError(
                "HGNC TSV missing required columns: symbol, alias_symbol, prev_symbol, ensembl_gene_id"
            )

        for row in reader:
            symbol = normalize_symbol(row.get("symbol") or "")
            if not symbol:
                continue

            ensg_values = {
                normalized
                for normalized in parse_ensembl_gene_ids(
                    row.get("ensembl_gene_id") or ""
                )
                if normalized
            }
            if ensg_values:
                symbol_to_ensg[symbol] = ensg_values
            else:
                symbol_to_ensg.setdefault(symbol, set())

            for alias in re.split(r"[|]", row.get("alias_symbol") or ""):
                alias_norm = normalize_symbol(alias)
                if alias_norm and alias_norm not in alias_to_symbol:
                    alias_to_symbol[alias_norm] = symbol
            for prev in re.split(r"[|]", row.get("prev_symbol") or ""):
                prev_norm = normalize_symbol(prev)
                if prev_norm and prev_norm not in prev_to_symbol:
                    prev_to_symbol[prev_norm] = symbol

    return symbol_to_ensg, alias_to_symbol, prev_to_symbol


def resolve_gene_symbol(
    input_gene_symbol: str,
    symbol_to_ensg: dict[str, set[str]],
    alias_to_symbol: dict[str, str],
    prev_to_symbol: dict[str, str],
) -> tuple[str, str, list[str]]:
    """Map symbol → (resolved_symbol, mapping_status, ensembl_ids)."""
    gene = normalize_symbol(input_gene_symbol)
    if gene in symbol_to_ensg:
        return gene, "exact", sorted(symbol_to_ensg.get(gene, set()))
    alias_hit = alias_to_symbol.get(gene)
    if alias_hit:
        return (
            alias_hit,
            "normalized_alias",
            sorted(symbol_to_ensg.get(alias_hit, set())),
        )
    prev_hit = prev_to_symbol.get(gene)
    if prev_hit:
        return (
            prev_hit,
            "normalized_previous",
            sorted(symbol_to_ensg.get(prev_hit, set())),
        )
    return gene, "unresolved", []


def build_resolved_genes(
    records: list[InputRecord],
    symbol_to_ensg: dict[str, set[str]],
    alias_to_symbol: dict[str, str],
    prev_to_symbol: dict[str, str],
) -> dict[str, ResolvedGene]:
    grouped: dict[str, list[InputRecord]] = defaultdict(list)
    for record in records:
        grouped[record.gene_symbol].append(record)

    resolved: dict[str, ResolvedGene] = {}
    for input_gene_symbol, input_group in grouped.items():
        resolved_symbol, mapping_status, resolver_ensg = resolve_gene_symbol(
            input_gene_symbol,
            symbol_to_ensg,
            alias_to_symbol,
            prev_to_symbol,
        )
        seed_ensg = {
            ensg
            for record in input_group
            for ensg in record.input_ensembl_gene_ids
            if ensg
        }
        query_ensg = sorted(seed_ensg.union(set(resolver_ensg)))
        resolved[input_gene_symbol] = ResolvedGene(
            input_gene_symbol=input_gene_symbol,
            resolved_gene_symbol=resolved_symbol,
            mapping_status=mapping_status,
            resolver_ensembl_gene_ids=resolver_ensg,
            query_ensembl_gene_ids=query_ensg,
            input_records=input_group,
        )
    return resolved


def chunked(values: list[str], chunk_size: int) -> list[list[str]]:
    size = max(1, int(chunk_size))
    return [values[i : i + size] for i in range(0, len(values), size)]
