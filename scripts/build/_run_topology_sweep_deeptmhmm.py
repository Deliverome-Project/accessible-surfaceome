"""DeepTMHMM batch execution and .3line → JSONL parsing (Stage 4) for ``run_topology_sweep.py``."""

from __future__ import annotations

import json
import logging
import sys
from concurrent.futures import ProcessPoolExecutor, as_completed
from datetime import UTC, datetime
from pathlib import Path

from accessible_surfaceome.paths import REPO_ROOT
from accessible_surfaceome.sources.deeptmhmm import (
    DEEPTMHMM_MAX_SEQUENCE_LENGTH,
    DEEPTMHMM_TOOL_VERSION,
    assemble_batch_fasta,
    parse_3line,
    run_deeptmhmm_batch,
)

_SCRIPT_DIR = str(Path(__file__).resolve().parent)
if _SCRIPT_DIR not in sys.path:
    sys.path.insert(0, _SCRIPT_DIR)

from _run_topology_sweep_models import (  # noqa: E402  # ty: ignore[import-not-found]
    SPECIES_BY_COHORT,
    Candidate,
)

logger = logging.getLogger(__name__)


def _run_one_batch(args: tuple[Path, Path]) -> tuple[Path, str | None]:
    """ProcessPoolExecutor entry point. Returns (output_3line, error).

    The worker reads ``DEEPTMHMM_ROOT`` from the env (inherited from the
    parent process), so the orchestrator's ``--deeptmhmm-root`` arg has
    to be promoted to that env var before the pool fans out.
    """
    from accessible_surfaceome.sources.deeptmhmm import resolve_deeptmhmm_paths

    input_fasta, output_dir = args
    package_dir, venv_dir = resolve_deeptmhmm_paths()
    try:
        out_path = run_deeptmhmm_batch(
            input_fasta,
            output_dir=output_dir,
            package_dir=package_dir,
            venv_dir=venv_dir,
        )
        return out_path, None
    except Exception as exc:  # noqa: BLE001
        return output_dir / "predicted_topologies.3line", str(exc)


def run_cohort_deeptmhmm(
    *,
    cohort: str,
    cohort_dir: Path,
    fasta_paths: list[Path],
    max_workers: int,
    batch_size: int,
) -> tuple[list[Path], list[str]]:
    """Assemble batch FASTAs, run DeepTMHMM in parallel, return .3line paths + skips."""
    cohort_dir.mkdir(parents=True, exist_ok=True)
    skipped_too_long: list[str] = []

    # Build batch FASTAs (deterministic chunking by sorted path). Each batch
    # produces a pair (input_fasta_path, output_dir). The input FASTA lives
    # OUTSIDE output_dir so DeepTMHMM's predict.py can wipe + re-create
    # output_dir without nuking the input.
    inputs_dir = cohort_dir / "_inputs"
    inputs_dir.mkdir(parents=True, exist_ok=True)
    fasta_paths_sorted = sorted(fasta_paths)
    batches: list[tuple[Path, Path]] = []
    for batch_idx in range(0, len(fasta_paths_sorted), batch_size):
        batch_files = fasta_paths_sorted[batch_idx : batch_idx + batch_size]
        batch_n = batch_idx // batch_size
        batch_fasta = inputs_dir / f"batch_{batch_n:04d}.fasta"
        output_dir = cohort_dir / f"batch_{batch_n:04d}"
        n_written, batch_skips = assemble_batch_fasta(
            batch_files,
            batch_path=batch_fasta,
            max_seq_length=DEEPTMHMM_MAX_SEQUENCE_LENGTH,
        )
        skipped_too_long.extend(batch_skips)
        if n_written == 0:
            continue
        batches.append((batch_fasta, output_dir))

    logger.info("  %s: %d batches", cohort, len(batches))

    # Identify batches that already have output (resume).
    to_run = [
        (fa, od)
        for fa, od in batches
        if not (od / "predicted_topologies.3line").exists()
    ]
    if len(to_run) < len(batches):
        logger.info(
            "  %s: skipping %d already-done batches (resume)",
            cohort,
            len(batches) - len(to_run),
        )

    outputs: list[Path] = []
    errors: list[str] = []

    if to_run:
        with ProcessPoolExecutor(max_workers=max_workers) as pool:
            futures = {pool.submit(_run_one_batch, item): item for item in to_run}
            n_total = len(futures)
            for i, fut in enumerate(as_completed(futures), 1):
                out_path, err = fut.result()
                if err:
                    errors.append(f"{out_path.parent.name}: {err}")
                    logger.warning(
                        "  %s: batch %s FAILED: %s", cohort, out_path.parent.name, err
                    )
                else:
                    outputs.append(out_path)
                    logger.info(
                        "  %s: batch %s done (%d/%d)",
                        cohort,
                        out_path.parent.name,
                        i,
                        n_total,
                    )

    # Collect all batches' outputs (run + previously-cached).
    final_outputs = [
        od / "predicted_topologies.3line"
        for _, od in batches
        if (od / "predicted_topologies.3line").exists()
    ]
    return final_outputs, skipped_too_long


def parse_cohort_to_jsonl(
    *,
    cohort: str,
    output_3line_paths: list[Path],
    cohort_dir: Path,
    topology_version: str,
    candidate_by_acc: dict[str, Candidate],
    ortholog_human_hgnc_by_acc: dict[str, str] | None = None,
    ortholog_metadata_by_acc: dict[str, dict[str, str]] | None = None,
) -> Path:
    """Parse all .3line outputs into one topology_records.jsonl for the cohort.

    Stable-ID stamping per cohort type:

      * **Human cohorts** (``human_canonical``, ``human_isoforms``) — filter
        records to those whose base UniProt accession is a candidate; stamp
        ``hgnc_id`` from the candidate's gene_identifier-resolved HGNC ID.
        The legacy .3line is reused for accessions where DeepTMHMM has
        already run; pre-PR-30 mis-resolutions get filtered out implicitly
        because the candidate set was built from gene_identifier.

      * **Ortholog cohorts** (``mouse_ortholog``, ``cyno_ortholog``) — filter
        to records whose base UniProt accession is in
        ``ortholog_human_hgnc_by_acc`` (the mouse/cyno UniProt accs resolved
        via compara_ortholog joined to the candidate set's human Ensembl
        genes). Stamp ``hgnc_id`` with the HUMAN HGNC ID that triggered
        this ortholog's inclusion. Consumers join
        ``WHERE cohort='mouse_ortholog' AND hgnc_id='HGNC:4526'`` to get
        GPR75's mouse ortholog topology.
    """
    species = SPECIES_BY_COHORT[cohort]
    is_human_cohort = cohort in {"human_canonical", "human_isoforms"}
    is_ortholog_cohort = cohort in {"mouse_ortholog", "cyno_ortholog"}
    out_path = cohort_dir / "topology_records.jsonl"
    cohort_dir.mkdir(parents=True, exist_ok=True)
    n_written = 0
    n_filtered_out = 0
    seen_full_accs: set[str] = set()
    retrieved_at = datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
    with out_path.open("w", encoding="utf-8") as f:
        for src in output_3line_paths:
            for rec in parse_3line(src):
                base = rec["uniprot_accession"]
                # Cohort-specific filter
                if (
                    is_human_cohort
                    and candidate_by_acc
                    and base not in candidate_by_acc
                ):
                    n_filtered_out += 1
                    continue
                if is_ortholog_cohort and ortholog_human_hgnc_by_acc is not None:
                    if base not in ortholog_human_hgnc_by_acc:
                        n_filtered_out += 1
                        continue
                # Dedupe across multiple legacy + fresh .3line files.
                full = rec["uniprot_accession_full"]
                if full in seen_full_accs:
                    continue
                seen_full_accs.add(full)
                rec["topology_version"] = topology_version
                rec["cohort"] = cohort
                rec["species"] = species
                rec["isoform_id"] = rec["uniprot_accession_full"]
                rec["is_canonical"] = int(
                    cohort == "human_canonical"
                    or rec["uniprot_accession_full"].endswith("-1")
                    or "-" not in rec["uniprot_accession_full"]
                )
                # Stable IDs from gene_identifier (via the candidate set or the
                # ortholog→human map). hgnc_id is the canonical join key; on
                # ortholog rows it's the HUMAN gene's HGNC ID.
                if is_human_cohort:
                    cand = candidate_by_acc.get(base)
                    rec["hgnc_id"] = cand.hgnc_id if cand else None
                    rec["gene_symbol"] = cand.cohort_symbol if cand else ""
                elif is_ortholog_cohort and ortholog_human_hgnc_by_acc is not None:
                    rec["hgnc_id"] = ortholog_human_hgnc_by_acc.get(base)
                    # Prefer the real species gene symbol from BioMart
                    # (e.g. 'Gpr75' for mouse). Fall back to UniProt entry name
                    # if the metadata dict is absent (back-compat for older callers).
                    meta = (ortholog_metadata_by_acc or {}).get(base) or {}
                    rec["gene_symbol"] = meta.get("ortholog_gene_symbol") or rec.get(
                        "uniprot_entry_name", ""
                    )
                else:
                    rec["hgnc_id"] = None
                    rec["gene_symbol"] = rec.get("uniprot_entry_name", "")
                rec["tool_version"] = DEEPTMHMM_TOOL_VERSION
                rec["retrieved_at"] = retrieved_at
                f.write(json.dumps(rec, sort_keys=True) + "\n")
                n_written += 1
    logger.info(
        "  %s: wrote %d records (filtered out %d non-candidate) to %s",
        cohort,
        n_written,
        n_filtered_out,
        out_path.relative_to(REPO_ROOT),
    )
    return out_path
