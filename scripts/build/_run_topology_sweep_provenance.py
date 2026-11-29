"""Provenance manifest, D1 upload, and cleanup helpers (Stages 6–8) for ``run_topology_sweep.py``."""

from __future__ import annotations

import argparse
import hashlib
import importlib
import json
import logging
import os
import shutil
import subprocess
import sys
from collections import Counter
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from accessible_surfaceome.paths import REPO_ROOT
from accessible_surfaceome.sources.deeptmhmm import (
    DEEPTMHMM_MAX_SEQUENCE_LENGTH,
    DEEPTMHMM_TOOL_VERSION,
)

_SCRIPT_DIR = str(Path(__file__).resolve().parent)
if _SCRIPT_DIR not in sys.path:
    sys.path.insert(0, _SCRIPT_DIR)

from _run_topology_sweep_models import (  # noqa: E402  # ty: ignore[import-not-found]
    ORTHOLOG_SPECIES,
    Candidate,
)

logger = logging.getLogger(__name__)


def _sha256_of_file(p: Path, chunk_size: int = 65536) -> str | None:
    """Return SHA256 hex digest of a file, or None if it doesn't exist."""
    if not p.exists():
        return None
    h = hashlib.sha256()
    with p.open("rb") as f:
        while True:
            chunk = f.read(chunk_size)
            if not chunk:
                break
            h.update(chunk)
    return h.hexdigest()


def _capture_git_provenance() -> dict[str, Any]:
    """Capture git SHA, branch, and dirty-tree state for the manifest."""

    def _run(cmd: list[str]) -> str:
        try:
            return subprocess.run(
                cmd, capture_output=True, text=True, cwd=REPO_ROOT, timeout=15
            ).stdout.strip()
        except subprocess.SubprocessError, OSError:
            return ""

    sha = _run(["git", "rev-parse", "HEAD"])
    branch = _run(["git", "rev-parse", "--abbrev-ref", "HEAD"])
    dirty = bool(_run(["git", "status", "--porcelain"]))
    upstream = _run(
        ["git", "rev-parse", "--abbrev-ref", "--symbolic-full-name", "@{u}"]
    )
    return {
        "sha": sha,
        "branch": branch,
        "upstream": upstream,
        "dirty": dirty,
        "remote_url": _run(["git", "config", "--get", "remote.origin.url"]),
    }


def _capture_library_versions() -> dict[str, str]:
    """Versions of key external libraries embedded in the pipeline."""
    versions: dict[str, str] = {"python": sys.version.split()[0]}
    for mod_name in ("Bio", "httpx", "biopython"):
        try:
            mod = importlib.import_module(mod_name)
            versions[mod_name] = getattr(mod, "__version__", "")
        except Exception:  # noqa: BLE001
            pass
    return versions


def _query_resolver_versions_in_cohort(candidates: list[Candidate]) -> dict[str, int]:
    """Aggregate resolver_version counts across the gene_identifier rows that
    backed this candidate set. Captures which resolver SHA(s) the pipeline
    consumed — if the cohort spans multiple resolver versions (e.g. after a
    partial backfill), this row count surfaces it.
    """
    import httpx

    hgnc_ids = [c.hgnc_id for c in candidates if c.hgnc_id]
    if not hgnc_ids:
        return {}

    account = os.environ.get("CLOUDFLARE_ACCOUNT_ID", "").strip()
    token = os.environ.get("CLOUDFLARE_API_TOKEN", "").strip()
    db = os.environ.get("CLOUDFLARE_D1_SURFACEOME_AGENTS_ID", "").strip()
    if not (account and token and db):
        return {}
    url = f"https://api.cloudflare.com/client/v4/accounts/{account}/d1/database/{db}/query"
    counter: Counter[str] = Counter()
    chunk_size = 500
    with httpx.Client(timeout=120) as client:
        for start in range(0, len(hgnc_ids), chunk_size):
            chunk = hgnc_ids[start : start + chunk_size]
            quoted = ",".join(f"'{h}'" for h in chunk)
            sql = (
                "SELECT resolver_version, COUNT(*) AS n FROM gene_identifier "
                f"WHERE hgnc_id IN ({quoted}) GROUP BY resolver_version"
            )
            resp = client.post(
                url, json={"sql": sql}, headers={"Authorization": f"Bearer {token}"}
            )
            body = resp.json()
            if not body.get("success"):
                continue
            result = body.get("result") or []
            if isinstance(result, dict):
                result = [result]
            for r in result:
                for row in r.get("results") or []:
                    rv = (row.get("resolver_version") or "").strip()
                    counter[rv] += int(row.get("n") or 0)
    return dict(counter)


def build_run_manifest(
    *,
    args: argparse.Namespace,
    candidate_set_path: Path,
    candidates: list[Candidate],
    cohort_jsonl_paths: dict[str, Path],
    paralog_csv: Path | None,
    paralog_jsonl: Path | None,
    ortholog_ecd_jsonl: Path | None,
    ortholog_human_hgnc_maps: dict[str, dict[str, str]],
    run_dir: Path,
    started_at: datetime,
) -> dict[str, Any]:
    """Build the cross-cutting provenance manifest for this sweep run.

    Captures every piece of state a future reader needs to reproduce the
    sweep: git SHA the code ran from, gene_identifier resolver versions,
    Compara release, BioMart/UniProt source URLs, candidate set hash,
    per-cohort JSONL counts + hashes, library versions, taxon IDs,
    cleanup setting. Mirrored into ``topology_release.notes`` so the
    manifest is queryable from D1.
    """
    git = _capture_git_provenance()
    versions = _capture_library_versions()
    resolver_versions = _query_resolver_versions_in_cohort(candidates)

    by_reason: dict[str, int] = {}
    by_verdict: dict[str, int] = {}
    n_needs_review = 0
    for c in candidates:
        by_reason[c.selection_reason] = by_reason.get(c.selection_reason, 0) + 1
        key = c.triage_verdict or "_no_triage"
        by_verdict[key] = by_verdict.get(key, 0) + 1

    cohort_summary: dict[str, dict[str, Any]] = {}
    for cohort, jsonl_path in cohort_jsonl_paths.items():
        n = 0
        if jsonl_path.exists():
            with jsonl_path.open() as f:
                n = sum(1 for _ in f)
        cohort_summary[cohort] = {
            "jsonl_path": str(jsonl_path.relative_to(REPO_ROOT)),
            "jsonl_sha256": _sha256_of_file(jsonl_path),
            "n_rows": n,
        }

    paralog_summary: dict[str, Any] = {
        "biomart_csv": str(paralog_csv.relative_to(REPO_ROOT)) if paralog_csv else None,
        "biomart_csv_sha256": _sha256_of_file(paralog_csv) if paralog_csv else None,
        "ecd_jsonl": str(paralog_jsonl.relative_to(REPO_ROOT))
        if paralog_jsonl
        else None,
        "ecd_jsonl_sha256": _sha256_of_file(paralog_jsonl) if paralog_jsonl else None,
        "top_n_per_gene_cap": 50,  # default in ensembl_compara_paralogs.DEFAULT_TOP_N_PER_GENE
    }
    if paralog_jsonl and paralog_jsonl.exists():
        with paralog_jsonl.open() as f:
            rows = [json.loads(line) for line in f if line.strip()]
            paralog_summary["n_pairs"] = len(rows)
            paralog_summary["n_with_ecd"] = sum(
                1 for r in rows if r.get("ecd_pct_identity") is not None
            )

    ortholog_summary: dict[str, Any] = {
        "ecd_jsonl": (
            str(ortholog_ecd_jsonl.relative_to(REPO_ROOT))
            if ortholog_ecd_jsonl
            else None
        ),
        "ecd_jsonl_sha256": (
            _sha256_of_file(ortholog_ecd_jsonl) if ortholog_ecd_jsonl else None
        ),
        "by_cohort": {},
    }
    for cohort, hgnc_map in ortholog_human_hgnc_maps.items():
        taxon = ORTHOLOG_SPECIES[cohort][1]
        ortholog_summary["by_cohort"][cohort] = {
            "n_resolved_orthologs": len(hgnc_map),
            "taxon_id": taxon,
        }

    return {
        "topology_version": args.topology_version,
        "paralog_version": args.paralog_version or f"paralog_{args.topology_version}",
        "ortholog_ecd_version": f"orthologecd_{args.topology_version}",
        "run_started_at": started_at.isoformat(),
        "run_ended_at": datetime.now(UTC).isoformat(),
        "wall_time_seconds": (datetime.now(UTC) - started_at).total_seconds(),
        "git": git,
        "library_versions": versions,
        "deeptmhmm": {
            "tool_version": DEEPTMHMM_TOOL_VERSION,
            "root": os.environ.get("DEEPTMHMM_ROOT", ""),
            "attribution": "DeepTMHMM 1.0.24 (DTU)",
            "license_url": "https://dtu.biolib.com/DeepTMHMM/",
            "max_sequence_length": DEEPTMHMM_MAX_SEQUENCE_LENGTH,
        },
        "compara": {
            "release": args.compara_version,
            "biomart_url": "https://www.ensembl.org/biomart/martservice",
        },
        "uniprot": {
            "rest_url": "https://rest.uniprot.org/uniprotkb/",
        },
        "candidate_set": {
            "tsv_path": str(candidate_set_path.relative_to(REPO_ROOT)),
            "tsv_sha256": _sha256_of_file(candidate_set_path),
            "n_candidates_before_paralog_expansion": "<see candidates_expanded_with_paralogs event>",
            "n_candidates_total": len(candidates),
            "by_selection_reason": by_reason,
            "by_triage_verdict": by_verdict,
            "n_needs_review": n_needs_review,
        },
        "resolver": {
            "gene_identifier_resolver_versions": resolver_versions,
            "note": (
                "Counts of distinct resolver_version values across the "
                "gene_identifier rows that backed this candidate set. "
                "Single value = uniform resolver; multiple = cohort spans "
                "a resolver upgrade and you may want to re-resolve."
            ),
        },
        "cohorts": cohort_summary,
        "paralog": paralog_summary,
        "orthologs": ortholog_summary,
        "run_dir": str(run_dir.relative_to(REPO_ROOT)),
        "events_log": str(
            (
                run_dir.parent
                / f"topology_run_{args.topology_version}"
                / "events.jsonl"
            ).relative_to(REPO_ROOT)
        ),
        "cleanup_after_upload": args.cleanup_after_upload,
    }


def upload_sweep_outputs(
    *,
    args: argparse.Namespace,
    git_provenance: dict[str, Any],
    run_started_at: datetime,
    run_dir: Path,
    jsonl_root: Path,
    cohort_jsonl_paths: dict[str, Path],
    paralog_jsonl: Path | None,
    ortholog_ecd_jsonl: Path | None,
    event: Callable[..., None],
) -> None:
    """Stage 6: upload topology, paralog, and ortholog-ECD JSONLs to D1."""
    # Build a compact provenance JSON to stamp into each release row's
    # ``notes`` column. Lets D1 queriers see git SHA + manifest path
    # without having to read the run dir off disk.
    notes_payload = {
        "manifest_path": str((jsonl_root / "run_manifest.json").relative_to(REPO_ROOT)),
        "git_sha": git_provenance.get("sha", ""),
        "git_branch": git_provenance.get("branch", ""),
        "git_dirty": git_provenance.get("dirty", False),
        "deeptmhmm_version": DEEPTMHMM_TOOL_VERSION,
        "compara_release": args.compara_version,
        "topology_version": args.topology_version,
        "run_started_at": run_started_at.isoformat(),
    }
    notes_json = json.dumps(notes_payload, sort_keys=True)

    jsonl_args: list[str] = []
    for j in cohort_jsonl_paths.values():
        jsonl_args.extend(["--jsonl", str(j)])
    cmd = [
        "uv",
        "run",
        "python",
        "scripts/cloud/upload_topology_to_d1.py",
        "--topology-version",
        args.topology_version,
        "--cohorts-present",
        ",".join(cohort_jsonl_paths.keys()),
        "--source-run-dir",
        str(run_dir.relative_to(REPO_ROOT)),
        "--notes",
        notes_json,
        *jsonl_args,
    ]
    logger.info("uploading topology")
    subprocess.run(cmd, cwd=REPO_ROOT, check=True)
    event("topology_uploaded", n_jsonl=len(cohort_jsonl_paths))

    if paralog_jsonl is not None:
        paralog_version = args.paralog_version or f"paralog_{args.topology_version}"
        cmd = [
            "uv",
            "run",
            "python",
            "scripts/cloud/upload_paralogs_to_d1.py",
            "--paralog-version",
            paralog_version,
            "--compara-release",
            args.compara_version,
            "--jsonl",
            str(paralog_jsonl),
            "--notes",
            notes_json,
        ]
        logger.info("uploading paralogs")
        subprocess.run(cmd, cwd=REPO_ROOT, check=True)
        event("paralogs_uploaded", paralog_version=paralog_version)

    if ortholog_ecd_jsonl is not None:
        ortholog_ecd_version = f"orthologecd_{args.topology_version}"
        cmd = [
            "uv",
            "run",
            "python",
            "scripts/upload_ortholog_ecd_to_d1.py",
            "--ortholog-ecd-version",
            ortholog_ecd_version,
            "--compara-release",
            args.compara_version,
            "--jsonl",
            str(ortholog_ecd_jsonl),
            "--notes",
            notes_json,
        ]
        logger.info("uploading ortholog ECD")
        subprocess.run(cmd, cwd=REPO_ROOT, check=True)
        event("ortholog_ecd_uploaded", ortholog_ecd_version=ortholog_ecd_version)


def cleanup_run_intermediates(run_dir: Path, *, event: Callable[..., None]) -> None:
    """Stage 8: clean up large local intermediates after upload, keeping provenance files."""
    # PRESERVED for provenance:
    #   predicted_topologies.3line   — the raw DeepTMHMM output strings
    #   TMRs.gff3                    — per-protein TM-region coordinates (small)
    #   deeptmhmm_results.md         — DeepTMHMM's per-batch summary report
    # REMOVED (rebuildable from DeepTMHMM + sequences):
    #   embeddings/                  — per-residue ESM embeddings (~50 KB/protein, big)
    #   plot.png                     — per-batch plot (visual, redundant with .3line)
    #   _inputs/                     — batch FASTA inputs (rebuildable from sequence cache)
    keep_files = {"predicted_topologies.3line", "TMRs.gff3", "deeptmhmm_results.md"}
    bytes_removed = 0
    for cohort_dir in run_dir.iterdir():
        if not cohort_dir.is_dir():
            continue
        for batch_dir in cohort_dir.iterdir():
            if not batch_dir.is_dir():
                continue
            if batch_dir.name == "_inputs":
                try:
                    size = sum(
                        f.stat().st_size for f in batch_dir.rglob("*") if f.is_file()
                    )
                except OSError:
                    size = 0
                shutil.rmtree(batch_dir)
                bytes_removed += size
                continue
            three_line = batch_dir / "predicted_topologies.3line"
            if three_line.exists():
                for child in batch_dir.iterdir():
                    if child.name in keep_files:
                        continue
                    try:
                        size = (
                            sum(
                                f.stat().st_size
                                for f in child.rglob("*")
                                if f.is_file()
                            )
                            if child.is_dir()
                            else child.stat().st_size
                        )
                    except OSError:
                        size = 0
                    if child.is_dir():
                        shutil.rmtree(child)
                    else:
                        child.unlink()
                    bytes_removed += size
            else:
                try:
                    size = sum(
                        f.stat().st_size for f in batch_dir.rglob("*") if f.is_file()
                    )
                except OSError:
                    size = 0
                shutil.rmtree(batch_dir)
                bytes_removed += size
    event(
        "cleanup_after_upload",
        run_dir=str(run_dir.relative_to(REPO_ROOT)),
        bytes_removed=bytes_removed,
        kept=sorted(keep_files),
    )
    logger.info(
        "cleanup: kept .3line + TMRs.gff3 + deeptmhmm_results.md per batch; "
        "removed embeddings + plot + _inputs (%.1f MB freed)",
        bytes_removed / 1024 / 1024,
    )
