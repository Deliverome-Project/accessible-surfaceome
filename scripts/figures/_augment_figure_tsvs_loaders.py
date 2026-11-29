"""D1 queries, index loaders, and TSV I/O helpers for
``augment_figure_tsvs_with_stable_ids.py``.
"""

from __future__ import annotations

import csv
import os
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import httpx

from accessible_surfaceome.paths import REPO_ROOT

CAND_TSV = REPO_ROOT / "data/processed/candidate_universe/candidate_universe.tsv"
BENCH_TSV = REPO_ROOT / "data/eval/triage_benchmark_v1.tsv"
MAINBENCH_TSV = REPO_ROOT / "data/processed/triage_bench/mainbench_canonical_v2.tsv"
# Per-replicate companion to MAINBENCH_TSV (one row per gene×model×variant×rep).
# Drives the SEM + individual-replicate-point overlays on the bar figures.
# Augmented with the same truth + is_match join as the majority TSV.
REPLICATES_TSV = REPO_ROOT / "data/processed/triage_bench/mainbench_replicates_v2.tsv"
CUTOFFS_TSV = REPO_ROOT / "data/processed/triage_bench/db_optimized_cutoffs.tsv"

SONNET_RUN_ID = "genome_full_sonnet_ncbi_v2"
SONNET_MODEL = "claude-sonnet-4-6"
SONNET_VARIANT = "ncbi"


# ------------------------------ D1 access ----------------------------------


def _query_public(sql: str, params: list[Any] | None = None) -> list[dict[str, Any]]:
    acct = os.environ.get("CLOUDFLARE_ACCOUNT_ID", "").strip()
    token = os.environ.get("CLOUDFLARE_API_TOKEN", "").strip()
    db = os.environ.get("CLOUDFLARE_D1_SURFACEOME_PUBLIC_ID", "").strip()
    missing = [
        k
        for k, v in [
            ("CLOUDFLARE_ACCOUNT_ID", acct),
            ("CLOUDFLARE_API_TOKEN", token),
            ("CLOUDFLARE_D1_SURFACEOME_PUBLIC_ID", db),
        ]
        if not v
    ]
    if missing:
        raise SystemExit("Missing env vars: " + ", ".join(missing))
    url = f"https://api.cloudflare.com/client/v4/accounts/{acct}/d1/database/{db}/query"
    resp = httpx.post(
        url,
        json={"sql": sql, "params": params or []},
        headers={"Authorization": f"Bearer {token}"},
        timeout=60,
    )
    data = resp.json()
    if not data.get("success"):
        raise RuntimeError(f"D1 error: {data}")
    result = data.get("result")
    if isinstance(result, list) and result:
        return list(result[0].get("results") or [])
    return []


# ------------------------------ Identifier index ---------------------------


@dataclass(slots=True)
class StableID:
    hgnc_id: str
    hgnc_symbol: str
    uniprot_acc: str
    ncbi_gene_id: str
    ensembl_gene: str
    ensembl_canonical_protein: str


def _load_gene_identifier_index() -> tuple[dict[str, StableID], dict[str, StableID]]:
    """Return (by_uniprot, by_symbol) views of ``gene_identifier_public``.

    The table is keyed by ``hgnc_id`` with at most one row per HGNC gene; we
    materialize two lookup dicts for ergonomic joins downstream. Symbol
    lookups use ``hgnc_symbol`` (the authoritative HGNC symbol), not the
    ``cohort_symbol`` field — the latter preserves cohort-input drift and
    isn't what a reanalyst would type.
    """
    rows = _query_public(
        "SELECT hgnc_id, hgnc_symbol, uniprot_acc, ncbi_gene_id, ensembl_gene, "
        "ensembl_canonical_protein FROM gene_identifier_public"
    )
    by_uniprot: dict[str, StableID] = {}
    by_symbol: dict[str, StableID] = {}
    for r in rows:
        sid = StableID(
            hgnc_id=str(r.get("hgnc_id") or ""),
            hgnc_symbol=str(r.get("hgnc_symbol") or ""),
            uniprot_acc=str(r.get("uniprot_acc") or ""),
            ncbi_gene_id=str(r.get("ncbi_gene_id") or ""),
            ensembl_gene=str(r.get("ensembl_gene") or ""),
            ensembl_canonical_protein=str(r.get("ensembl_canonical_protein") or ""),
        )
        if sid.uniprot_acc:
            by_uniprot.setdefault(sid.uniprot_acc, sid)
        if sid.hgnc_symbol:
            by_symbol.setdefault(sid.hgnc_symbol, sid)
    return by_uniprot, by_symbol


# ------------------------------ Sonnet verdict index -----------------------


def _load_sonnet_verdict_index() -> dict[str, tuple[str, str]]:
    """Return ``{gene_symbol: (predicted_verdict, predicted_reason)}`` for the
    canonical genome-wide Sonnet sweep. As of the SurfaceBench v2 cutover
    (commit 45fbaffdb), the live sweep is ``genome_full_sonnet_ncbi_v2``
    (19,324 rows, replicate=1 only) — v1 has been replaced in public D1
    rather than coexisting, so no COALESCE / preference logic is needed.
    """
    rows = _query_public(
        "SELECT gene_symbol, predicted_verdict, predicted_reason "
        "FROM triage_run_public "
        "WHERE run_id = ? AND model = ? AND prompt_variant = ? AND replicate = 1",
        [SONNET_RUN_ID, SONNET_MODEL, SONNET_VARIANT],
    )
    out: dict[str, tuple[str, str]] = {}
    for r in rows:
        sym = str(r.get("gene_symbol") or "").strip()
        if not sym:
            continue
        out[sym] = (
            str(r.get("predicted_verdict") or ""),
            str(r.get("predicted_reason") or ""),
        )
    return out


# ------------------------------ Deep-dive index ----------------------------


def _load_deep_dive_index() -> set[str]:
    """Return the set of gene_symbols with a published SurfaceomeRecord
    (any schema_version) in ``surface_annotation``."""
    rows = _query_public("SELECT DISTINCT gene_symbol FROM surface_annotation")
    return {
        str(r.get("gene_symbol") or "").strip() for r in rows if r.get("gene_symbol")
    }


# ------------------------------ Bench index --------------------------------


def _load_bench_index() -> dict[str, dict[str, str]]:
    """Return ``{gene_symbol: {class, ground_truth_verdict}}`` for the
    canonical benchmark.

    Truth labels are sourced from the **committed** working-tree TSV
    ``data/eval/triage_benchmark_v1.tsv`` — the human-curated, code-
    reviewed source of bench ground truth. Reading from D1's
    ``benchmark_version`` (the previous behavior) was an anti-pattern:
    D1 stores multiple historical versions of the bench, the picker
    heuristic was brittle (lex sort, row-count, recency all picked
    different winners at different times), and the figures' truth
    labels could silently regress on a stale D1 read — exactly what
    happened on 2026-06-30 when a heuristic picked an old
    ``fc7ddee89155`` snapshot and downgraded HMGB1 / DLL3 truth
    labels from the curator's intent. The committed TSV is git-
    tracked, code-reviewed, drift-guarded by
    ``tests/test_mainbench_truth_drift.py``, and is the canonical
    source per PR #86's "builder → committed TSV → consumers" spine.

    This function used to fall back to the local TSV only if D1
    failed; that fallback is now the primary (and only) path.
    """
    _, rows = _read_tsv(BENCH_TSV)
    out: dict[str, dict[str, str]] = {}
    for r in rows:
        sym = (r.get("gene_symbol") or "").strip()
        if not sym:
            continue
        out[sym] = {
            "class": r.get("class") or "",
            "ground_truth_verdict": r.get("ground_truth_verdict") or "",
        }
    print(f"  bench truth from committed {BENCH_TSV.name} ({len(out)} genes)")
    return out


def _is_soft_match(predicted: str, truth: str) -> int:
    """Soft-credit match rule used by the bench figures: predicted-yes
    matches truth-yes-or-contextual, predicted-contextual matches
    truth-yes-or-contextual, predicted-no matches truth-no only.
    Returns 1 on match, 0 otherwise.
    """
    p, t = (predicted or "").strip(), (truth or "").strip()
    if not p or not t:
        return 0
    if p == t:
        return 1
    if p in ("yes", "contextual") and t in ("yes", "contextual"):
        return 1
    return 0


# ------------------------------ TSV I/O helper -----------------------------


def _read_tsv(path: Path) -> tuple[list[str], list[dict[str, str]]]:
    with path.open() as fh:
        reader = csv.DictReader(fh, delimiter="\t")
        fields = list(reader.fieldnames or [])
        rows = [dict(r) for r in reader]
    return fields, rows


def _write_tsv(path: Path, fields: list[str], rows: list[dict[str, str]]) -> None:
    """Write with ``\\n`` line endings so the on-repo TSV survives diff
    cosmetic noise. Empty values stay empty strings (no ``"None"``)."""
    with path.open("w", newline="") as fh:
        w = csv.DictWriter(
            fh,
            fieldnames=fields,
            delimiter="\t",
            lineterminator="\n",
            extrasaction="ignore",
        )
        w.writeheader()
        for r in rows:
            w.writerow({k: ("" if r.get(k) is None else r.get(k, "")) for k in fields})


def _drop_stale(
    fields: list[str], rows: list[dict[str, str]], drop: list[str]
) -> list[str]:
    """Drop columns from the fieldnames + every row so re-runs are idempotent."""
    drop_set = set(drop)
    for r in rows:
        for k in drop_set:
            r.pop(k, None)
    return [f for f in fields if f not in drop_set]
