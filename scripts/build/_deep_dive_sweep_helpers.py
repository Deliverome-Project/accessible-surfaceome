"""Data models, gene list loading, canary reporting, and CLI helpers for ``deep_dive_sweep.py``."""

from __future__ import annotations

import argparse
import csv
import json
import random
import statistics
from dataclasses import dataclass
from pathlib import Path

from accessible_surfaceome.paths import DATA_DIR

# ---------------------------------------------------------------------------
# data models
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class GeneRow:
    hgnc_id: str
    hgnc_symbol: str
    sonnet_verdict: str  # "yes" | "borderline" | "no" | "unresolved" | "" (unlabeled)


@dataclass
class GeneResult:
    hgnc_id: str
    hgnc_symbol: str
    cost_usd: float
    latency_s: float
    blocks_used: dict[str, int]
    error: str | None
    record_valid: bool
    # True iff the D1 sink reported a successful insert (or was skipped
    # because --no-d1). False only when sink.insert() returned False —
    # i.e. JSON wrote but the D1 mirror failed. Default True so worker
    # exceptions don't double-count as D1 failures.
    d1_mirror_ok: bool = True
    # Number of SearchEntry rows on the record's search_log. Used by the
    # canary gate to fail fast on a regression where every record ships
    # with an empty search_log.
    search_log_count: int = 0
    # True iff the gene's total cost exceeded --max-cost-per-gene-usd.
    # Even when set, the record + JSON + D1 row are still produced — we
    # paid for the work, we keep the work. The operator can decide later
    # whether to retain or rerun.
    cost_capped: bool = False


# ---------------------------------------------------------------------------
# gene list loading + canary selection
# ---------------------------------------------------------------------------


def load_gene_list(tsv: Path) -> list[GeneRow]:
    with tsv.open() as f:
        reader = csv.DictReader(f, delimiter="\t")
        out: list[GeneRow] = []
        for r in reader:
            hgnc_id = (r.get("hgnc_id") or "").strip()
            symbol = (r.get("hgnc_symbol") or r.get("gene_symbol") or "").strip()
            if not hgnc_id or not symbol:
                continue
            out.append(
                GeneRow(
                    hgnc_id=hgnc_id,
                    hgnc_symbol=symbol,
                    sonnet_verdict=(r.get("sonnet_verdict") or "").strip(),
                )
            )
    return out


def select_canary(rows: list[GeneRow], n: int, seed: int = 0) -> list[GeneRow]:
    """Stratified sample by sonnet_verdict so we exercise the cost
    distribution, not just the easy genes.
    """
    rng = random.Random(seed)
    buckets: dict[str, list[GeneRow]] = {}
    for r in rows:
        buckets.setdefault(r.sonnet_verdict or "unlabeled", []).append(r)
    # Take proportional slice per bucket, then top up from the largest
    # bucket if rounding leaves us short.
    per_bucket: dict[str, int] = {}
    total = len(rows)
    for k, v in buckets.items():
        per_bucket[k] = max(1, round(n * len(v) / total)) if v else 0
    while sum(per_bucket.values()) > n:
        k = max(per_bucket, key=lambda x: per_bucket[x])
        per_bucket[k] -= 1
    while sum(per_bucket.values()) < n:
        k = max(buckets, key=lambda x: len(buckets[x]))
        per_bucket[k] += 1
    out: list[GeneRow] = []
    for k, take in per_bucket.items():
        pool = buckets.get(k, [])
        rng.shuffle(pool)
        out.extend(pool[:take])
    return out


# ---------------------------------------------------------------------------
# canary summary + full-sweep gate
# ---------------------------------------------------------------------------


def summarize_canary(results: list[GeneResult], total_genes: int) -> dict:
    costs = [r.cost_usd for r in results if r.record_valid]
    latencies = [r.latency_s for r in results if r.record_valid]
    if not costs:
        return {"valid": 0, "failed": len(results), "projection": None}

    def pct(xs: list[float], q: float) -> float:
        xs = sorted(xs)
        i = max(0, min(len(xs) - 1, int(round(q * (len(xs) - 1)))))
        return xs[i]

    median = statistics.median(costs)
    p95 = pct(costs, 0.95)
    mx = max(costs)
    summary = {
        "valid": len(costs),
        "failed": len(results) - len(costs),
        "cost_median_usd": median,
        "cost_p95_usd": p95,
        "cost_max_usd": mx,
        "latency_median_s": statistics.median(latencies),
        "latency_p95_s": pct(latencies, 0.95),
        "projection": {
            "total_genes": total_genes,
            "projected_total_usd_median_extrap": median * total_genes,
            "projected_total_usd_p95_extrap": p95 * total_genes,
        },
    }
    return summary


def check_search_log_populated(results: list[GeneResult]) -> str | None:
    """Return an error message if every valid record in the canary has an
    empty ``search_log``, else None.

    The v2 orchestrator builds ``record.search_log`` from
    ``DualPlanTrimSelectResult.{a1,a2}.search_log``. A regression that
    leaves the field empty silently loses per-gene provenance — a class
    of bug expensive to detect after the full sweep finishes. Fail the
    canary loudly instead.
    """
    valid = [r for r in results if r.record_valid]
    if not valid:
        return None
    if max(r.search_log_count for r in valid) == 0:
        return (
            f"canary aborted: {len(valid)} valid records but every one has "
            "search_log=[]. The v2 orchestrator's search-log translation is "
            "broken — re-running the full sweep would silently lose "
            "per-gene provenance for every gene. Fix the regression in "
            "src/accessible_surfaceome/agents/surfaceome_v2/orchestrator.py "
            "before launching."
        )
    return None


def print_canary_report(summary: dict) -> None:
    print()
    print("=== canary report ===")
    print(json.dumps(summary, indent=2))
    print()
    proj = summary.get("projection")
    if proj:
        print(
            "Projected full-sweep cost (extrapolated from canary):\n"
            f"  median × {proj['total_genes']} = ${proj['projected_total_usd_median_extrap']:.2f}\n"
            f"  p95    × {proj['total_genes']} = ${proj['projected_total_usd_p95_extrap']:.2f}",
            flush=True,
        )


# ---------------------------------------------------------------------------
# CLI parser + D1 resume/quarantine filtering
# ---------------------------------------------------------------------------


def build_arg_parser(description: str | None) -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description=description)
    p.add_argument(
        "--gene-list",
        required=True,
        type=Path,
        help="TSV with hgnc_id + hgnc_symbol columns (e.g. candidate_universe.tsv)",
    )
    p.add_argument(
        "--run-id", required=True, help="Sweep tag (used as deep_dive_run.run_id)"
    )
    p.add_argument(
        "--canary",
        type=int,
        default=0,
        help="If >0, run a stratified N-gene canary and exit without launching full sweep",
    )
    p.add_argument(
        "--confirm-full-sweep",
        action="store_true",
        help="Required to launch the full sweep after canary review",
    )
    p.add_argument(
        "--concurrency",
        type=int,
        default=4,
        help="Local ThreadPoolExecutor size (Modal app uses its own concurrency knobs)",
    )
    p.add_argument(
        "--max-cost-per-gene-usd",
        type=float,
        default=10.0,
        help="Per-gene cost cap; aborts the gene if exceeded",
    )
    p.add_argument(
        "--max-total-cost-usd",
        type=float,
        default=18000.0,
        help="Sweep-wide cost cap; aborts the sweep when running cost crosses this",
    )
    p.add_argument(
        "--annotations-dir",
        type=Path,
        default=DATA_DIR / "annotations",
        help="Where per-gene JSON lands (canonical artifact)",
    )
    p.add_argument(
        "--no-d1",
        action="store_true",
        help="Skip the D1 sink (JSON only); useful for offline smoke tests",
    )
    p.add_argument(
        "--limit",
        type=int,
        default=None,
        help="Process at most N rows after resume filtering — the "
        "batch-size knob for an incremental rollout (re-run to continue)",
    )
    p.add_argument(
        "--force",
        action="store_true",
        help=(
            "Bypass the schema-aware global dedup: re-run genes even if they "
            "already have a completed record at the current schema_version "
            "(re-spends). Off by default — successful current-schema genes are "
            "skipped across ALL run_ids so an incremental rollout never repeats."
        ),
    )
    p.add_argument(
        "--cohort-run-id",
        default=None,
        help=(
            "UUID-like tag stamped on every published intermediates / "
            "surface_annotation row produced by this sweep — lets a "
            "post-sweep query say 'all rows from THIS run' without a "
            "fragile timestamp window. Defaults to --run-id (matching "
            "deep_dive_run.run_id) so the tables join trivially."
        ),
    )
    p.add_argument(
        "--no-publish-intermediates",
        action="store_true",
        help=(
            "Skip publishing intermediates (PTS ledgers, builder outputs, "
            "synth raw JSON) to private D1. On by default — the sweep's "
            "diagnostic blob is high-value and the publish never fails the "
            "gene. Useful only for offline smoke tests where private D1 "
            "isn't reachable."
        ),
    )
    p.add_argument(
        "--include-quarantined",
        action="store_true",
        help=(
            "Re-run genes quarantined on a prior attempt for exceeding the "
            "per-gene cost cap. Off by default — over-cap genes are skipped and "
            "surfaced for manual review. Pass this only after deliberately "
            "deciding to retry them (e.g. with a raised ceiling)."
        ),
    )
    return p


def filter_rows_for_d1(
    all_rows: list[GeneRow],
    *,
    run_id: str,
    cohort_run_id: str | None,
    force: bool,
    include_quarantined: bool,
) -> list[GeneRow]:
    """Filter out already-completed (current schema) and quarantined genes via D1."""
    if force:
        print(
            "--force: skipping schema-aware dedup — already-complete genes "
            "WILL be re-run (and re-spend).",
            flush=True,
        )
    else:
        # Global, schema-aware resume: skip genes already complete at the
        # current schema in ANY run_id (a schema bump re-opens stale genes).
        from accessible_surfaceome.cloud.d1_client import D1Client
        from accessible_surfaceome.cloud.deep_dive_upload import (
            genes_done_at_schema,
        )
        from accessible_surfaceome.tools._shared.models import SurfaceomeRecord

        schema = SurfaceomeRecord.model_fields["schema_version"].default
        before = len(all_rows)
        with D1Client() as d1:
            done = genes_done_at_schema(d1, schema)
        all_rows = [r for r in all_rows if r.hgnc_symbol not in done]
        print(
            f"resume: {before - len(all_rows)} gene(s) already complete at "
            f"schema {schema} (any run_id) — skipping; {len(all_rows)} remaining",
            flush=True,
        )
    if not include_quarantined:
        from accessible_surfaceome.cloud.d1_client import D1Client
        from accessible_surfaceome.cloud.intermediates import (
            fetch_quarantined_genes,
        )

        cohort = cohort_run_id or run_id
        try:
            with D1Client() as d1:
                quarantined = fetch_quarantined_genes(d1, cohort_run_id=cohort)
        except Exception as exc:  # noqa: BLE001 — never block the sweep
            print(
                f"warning: quarantine lookup failed ({exc}); proceeding without quarantine filter",
                flush=True,
            )
            quarantined = set()
        if quarantined:
            before_q = len(all_rows)
            all_rows = [r for r in all_rows if r.hgnc_symbol not in quarantined]
            preview = ", ".join(sorted(quarantined)[:20])
            more = " …" if len(quarantined) > 20 else ""
            print(
                f"quarantine: skipping {before_q - len(all_rows)} over-cap "
                f"gene(s) flagged for MANUAL REVIEW: {preview}{more}",
                flush=True,
            )
    return all_rows
