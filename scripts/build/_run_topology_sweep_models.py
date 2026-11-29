"""Constants, dataclasses, candidate loading, and sequence-fetch helpers for ``run_topology_sweep.py``."""

from __future__ import annotations

import argparse
import csv
import logging
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from accessible_surfaceome.paths import REPO_ROOT
from accessible_surfaceome.sources.deeptmhmm import (
    fetch_uniprot_fastas_to_cache,
    parse_3line,
)

logger = logging.getLogger(__name__)

VALID_COHORTS = {"human_canonical", "human_isoforms", "mouse_ortholog", "cyno_ortholog"}
SPECIES_BY_COHORT = {
    "human_canonical": "human",
    "human_isoforms": "human",
    "mouse_ortholog": "mouse",
    "cyno_ortholog": "cynomolgus",
}

DEFAULT_BATCH_SIZE = 50
# --compara-version is now REQUIRED — no default. See the Compara-release-tag
# comment in src/accessible_surfaceome/sources/ensembl_compara_paralogs.py for
# the full rationale: the BioMart endpoint is unversioned, so a hard-coded
# default rots silently as Ensembl bumps releases. Downstream consumers
# (rerun_changed_ortholog_topology.py) that used to inherit this default now
# require the same explicit --compara-release argument.

# Where the existing Compara ortholog CSV lives — produced by
# ensembl_compara.py download. The orchestrator reads it for mouse/cyno
# accessions; it does NOT refresh it (refresh is a manual prereq step
# documented in CLAUDE.md / the plan).
COMPARA_ORTHOLOG_CSV = (
    REPO_ROOT
    / "data"
    / "external"
    / "ensembl_compara_surfaceome_expressed"
    / "compara_mouse_cyno_one2one_highconf_by_ensembl_query.csv"
)
COMPARA_PARALOG_BY_GENE_CSV = (
    REPO_ROOT
    / "data"
    / "external"
    / "ensembl_compara_paralogs"
    / "compara_paralogs_by_gene.csv"
)

# Cohort → (D1 compara_ortholog.species value, UniProt organism_id).
# NCBI taxon IDs:
#   * Mus musculus (mouse) = 10090
#   * Macaca fascicularis (cynomolgus, crab-eating macaque) = 9541
#     NOT 9544 — that's Macaca mulatta (rhesus). Compara's "cynomolgus"
#     species value refers to M. fascicularis (ENSMFAG Ensembl IDs).
ORTHOLOG_SPECIES: dict[str, tuple[str, int]] = {
    "mouse_ortholog": ("mouse", 10090),
    "cyno_ortholog": ("cynomolgus", 9541),
}


@dataclass(frozen=True)
class Candidate:
    """One candidate row — HGNC-ID-keyed, stable IDs from gene_identifier.

    ``hgnc_id`` is the canonical join key; ``uniprot_acc`` and ``ensembl_gene``
    are the resolved stable IDs the orchestrator hands to UniProt (FASTA
    fetch) and BioMart (paralog/ortholog pulls) respectively.
    ``cohort_symbol`` is the only symbol kept on the dataclass — it joins
    against legacy symbol-keyed sources (``triage_run.gene_symbol``, the
    Compara orthologs CSV's ``input_gene_symbol``) and is the resolver's
    snapshot of the cohort symbol at build time, NOT a free-text symbol
    lookup. ``hgnc_symbol`` lives in the TSV for human reading but isn't
    threaded as a Python attribute to avoid accidental use as a join key.
    """

    hgnc_id: str
    cohort_symbol: str
    uniprot_acc: str
    ensembl_gene: str | None
    ncbi_gene_id: int | None
    selection_reason: str  # db_only | triage_only | both | override
    triage_verdict: str | None  # yes | contextual | None


@dataclass(frozen=True)
class IsoformSpec:
    """One human alternative-isoform target.

    ``canonical_acc`` is the bare UniProt acc (P12931); ``isoform_acc_full``
    is the dashed isoform form (P12931-2). ``sequence`` is the residue
    string fetched from UniProt's FASTA endpoint. ``gene_symbol`` and
    ``hgnc_id`` are stamped from the parent candidate so the orchestrator
    has a back-pointer for the topology_public row.
    """

    canonical_acc: str
    isoform_acc_full: str
    gene_symbol: str
    hgnc_id: str
    sequence: str


@dataclass(frozen=True)
class OrthologTarget:
    """One ortholog target: ``(human_hgnc_id, ortholog_ensembl_gene)``.

    The human HGNC ID is the join key that lets every ortholog topology
    row link back to the human gene the prediction was triggered by.
    Stamped onto the ortholog topology_public rows so a consumer can do
    ``SELECT * FROM topology_public WHERE cohort='mouse_ortholog' AND
    hgnc_id='HGNC:4526'`` to get GPR75's mouse ortholog topology.
    """

    human_hgnc_id: str
    human_ensembl_gene: str
    ortholog_ensembl_gene: str
    ortholog_gene_symbol: str
    species_taxon_id: int  # 10090=mouse, 9544=cynomolgus
    percent_identity: float | None


def load_candidate_set(path: Path) -> list[Candidate]:
    """Read the HGNC-keyed candidate accessions TSV emitted by
    ``scripts/build_topology_candidate_set.py``.

    Hard-fails on rows that are missing ``hgnc_id`` or ``uniprot_acc`` —
    the symbol-fallback codepath was deliberately removed after PR #30
    landed. Every candidate must be resolved through ``gene_identifier``
    upstream; the orchestrator never re-resolves from a free-text symbol.
    """
    if not path.exists():
        raise SystemExit(
            f"candidate set not found at {path}; run scripts/build_topology_candidate_set.py first"
        )
    rows: list[Candidate] = []
    with path.open() as f:
        reader = csv.DictReader(f, delimiter="\t")
        for r in reader:
            hgnc_id = (r.get("hgnc_id") or "").strip()
            acc = (r.get("uniprot_acc") or "").strip().upper()
            if not hgnc_id:
                raise SystemExit(
                    f"candidate row missing hgnc_id in {path}; rebuild with "
                    "the HGNC-first scripts/build_topology_candidate_set.py"
                )
            if not acc:
                continue  # gene_identifier didn't resolve a uniprot_acc — drop, not a bug
            ncbi_raw = (r.get("ncbi_gene_id") or "").strip()
            try:
                ncbi = int(ncbi_raw) if ncbi_raw else None
            except ValueError:
                ncbi = None
            rows.append(
                Candidate(
                    hgnc_id=hgnc_id,
                    cohort_symbol=(r.get("cohort_symbol") or "").strip(),
                    uniprot_acc=acc,
                    ensembl_gene=(r.get("ensembl_gene") or None) or None,
                    ncbi_gene_id=ncbi,
                    selection_reason=(r.get("selection_reason") or "").strip(),
                    triage_verdict=(r.get("triage_verdict") or None) or None,
                )
            )
    return rows


def _existing_canonical_predictions() -> set[str]:
    """Set of uniprot_accession_full strings already predicted (human canonical)."""
    src = (
        REPO_ROOT
        / "data"
        / "external"
        / "deeptmhmm_surfaceome_predictions"
        / "human_canonical_non_hla"
        / "predicted_topologies.3line"
    )
    if not src.exists():
        return set()
    try:
        recs = parse_3line(src)
    except Exception as exc:  # noqa: BLE001
        logger.warning("could not parse existing canonical .3line: %s", exc)
        return set()
    return {r["uniprot_accession_full"] for r in recs}


def fetch_sequences_for_accessions(
    accessions: list[str],
    *,
    cache_dir: Path,
    max_workers: int,
) -> dict[str, Path]:
    if not accessions:
        return {}
    logger.info(
        "fetching %d FASTAs (cache=%s, workers=%d)",
        len(accessions),
        cache_dir,
        max_workers,
    )

    n_done = 0

    def progress(kind: str, acc: str, info: Any) -> None:
        nonlocal n_done
        if kind == "fetch_progress":
            n_done = int(str(info).split("/")[0])
            logger.info("  progress: %s", info)
        elif kind == "fetch_error":
            logger.warning("  fetch failed for %s: %s", acc, info)

    paths = fetch_uniprot_fastas_to_cache(
        accessions,
        cache_dir=cache_dir,
        max_workers=max_workers,
        on_progress=progress,
    )
    logger.info("  fetched %d/%d sequences successfully", len(paths), len(accessions))
    return paths


def _read_fasta_sequence(path: Path) -> str:
    """Read a single-record cached FASTA and return its residue string."""
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except OSError:
        return ""
    return "".join(ln.strip() for ln in lines if ln and not ln.startswith(">")).upper()


def _build_arg_parser(description: str | None) -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(description=description)
    ap.add_argument("--topology-version", required=True)
    ap.add_argument(
        "--cohorts",
        default="human_canonical,human_isoforms,mouse_ortholog,cyno_ortholog",
        help="Comma-separated cohort list",
    )
    ap.add_argument(
        "--candidate-set",
        type=Path,
        default=None,
        help="Path to candidate_accessions.tsv. Defaults to "
        "data/processed/topology_run_<topology_version>/candidate_accessions.tsv",
    )
    ap.add_argument(
        "--max-workers",
        type=int,
        default=None,
        help="ProcessPool workers for DeepTMHMM (default: min(cpu, 8))",
    )
    ap.add_argument(
        "--fetch-workers", type=int, default=8, help="Threads for UniProt FASTA fetch"
    )
    ap.add_argument("--batch-size", type=int, default=DEFAULT_BATCH_SIZE)
    ap.add_argument(
        "--skip-paralogs",
        action="store_true",
        help="Skip paralog pull + ECD identity stage (faster dry runs)",
    )
    ap.add_argument(
        "--skip-upload",
        action="store_true",
        help="Skip D1 upload (just produce JSONL on disk)",
    )
    ap.add_argument(
        "--deeptmhmm-root",
        type=Path,
        default=None,
        help="Override the DeepTMHMM install root (parent of "
        "DeepTMHMM-Academic-License-v1.0/predict.py and the .venv-deeptmhmm "
        "venv). Falls back to DEEPTMHMM_ROOT env var, then to the default "
        "in src/accessible_surfaceome/sources/deeptmhmm.py.",
    )
    ap.add_argument(
        "--paralog-version",
        default=None,
        help="paralog_version stamp; defaults to paralog_<topology_version>",
    )
    ap.add_argument(
        "--compara-version",
        required=True,
        help="Compara release label — must be supplied explicitly; see the "
        "module-level comment for rationale. Preferred shape: dated "
        "snapshot tag (e.g. 'ensembl_compara_2026_06_01').",
    )
    ap.add_argument(
        "--cleanup-after-upload",
        action="store_true",
        help="After D1 upload completes, delete intermediate batch directories "
        "(embeddings, plot.png, TMRs.gff3, deeptmhmm_results.md, _inputs/) "
        "but keep predicted_topologies.3line as provenance. Keeps disk "
        "usage to ~100 MB instead of ~2 GB peak.",
    )
    return ap
