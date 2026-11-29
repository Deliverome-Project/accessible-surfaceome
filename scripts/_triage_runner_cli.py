"""CLI argument parser and post-sweep reporting for triage_runner.

Sibling helper module for ``scripts/triage_runner.py``.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

_SCRIPT_DIR = str(Path(__file__).resolve().parent)
if _SCRIPT_DIR not in sys.path:
    sys.path.insert(0, _SCRIPT_DIR)

from _triage_runner_config import (  # noqa: E402  # ty: ignore[import-not-found]
    MODEL_PRICING,
    VARIANTS,
    RunRecord,
    _model_slug,
)


def _build_arg_parser(
    description: str | None, bench_names: list[str]
) -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(
        description=description,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    ap.add_argument(
        "--model",
        nargs="+",
        default=["claude-haiku-4-5"],
        choices=list(MODEL_PRICING.keys()),
        help=(
            "Anthropic model id(s). Pass multiple to run all in one "
            "invocation under a shared thread pool — outputs separate "
            "per-model directories under the configured --out-root."
        ),
    )
    ap.add_argument(
        "--replicates",
        type=int,
        default=2,
        help="How many times to run each (variant, gene) cell.",
    )
    ap.add_argument(
        "--variants",
        nargs="+",
        default=list(VARIANTS.keys()),
        choices=list(VARIANTS.keys()),
        help="Which variants to run (default: all 4).",
    )
    ap.add_argument(
        "--genes",
        nargs="*",
        default=None,
        help="Optional gene-symbol subset (default: every row in the input).",
    )
    ap.add_argument(
        "--concurrency",
        type=int,
        default=8,
        help="ThreadPoolExecutor workers.",
    )
    ap.add_argument(
        "--dry-run",
        action="store_true",
        help="Print the planned cells and exit without API calls.",
    )
    ap.add_argument(
        "--bench",
        choices=bench_names,
        default="benchmark",
        help=(
            "Which benchmark to run. Currently only 'benchmark' (the "
            "147-gene triage_benchmark_v1) is wired up; the 17-row "
            "sub-bench was retired 2026-05-16. Ignored when "
            "--gene-list is provided."
        ),
    )
    ap.add_argument(
        "--gene-list",
        default=None,
        help=(
            "Path to a TSV with at least a 'gene_symbol' column — runs "
            "the triage agent on every gene listed, with no ground truth. "
            "Use for genome-wide / unlabeled sweeps (e.g. "
            "data/processed/whole_genome_minus_m1.tsv). Overrides --bench. "
            "When set, --out-root defaults to "
            "data/eval/triage_<basename>_v1/ unless explicitly overridden."
        ),
    )
    ap.add_argument(
        "--bench-tsv",
        default=None,
        help=(
            "Read the labeled benchmark from an explicit TSV path instead "
            "of the --bench default. Unlike --gene-list, ground-truth "
            "columns are preserved (so `correct` is scored). Use this to "
            "pin a sweep to a specific bench content SHA — e.g. extending "
            "or gap-filling an existing run_id whose bench_version "
            "(=sha256(tsv)[:12]) must stay stable. Mutually exclusive with "
            "--gene-list."
        ),
    )
    ap.add_argument(
        "--out-root",
        default=None,
        help=(
            "Directory for per-cell JSON records. Default: derived from "
            "--bench or --gene-list."
        ),
    )
    ap.add_argument(
        "--d1",
        action="store_true",
        help=(
            "Stream each completed cell to the surfaceome_agents D1 "
            "database in real time. Requires CLOUDFLARE_* env vars in "
            ".env (see cloudflare/README.md). The JSON write under "
            "data/eval/triage_*_v1/ remains the canonical record; "
            "the D1 mirror is for live dashboards + dropping the "
            "batch-upload step."
        ),
    )
    ap.add_argument(
        "--publish-public",
        action="store_true",
        help=(
            "With --d1, ALSO write each cell to the public mirror "
            "(triage_run_public) live, whitelisted (no raw_text / "
            "private-only columns). Lands results in public as the "
            "sweep runs — no separate sync_public_d1.py step. Private "
            "D1 stays the full-fidelity source of truth."
        ),
    )
    ap.add_argument(
        "--run-id",
        default=None,
        help=(
            "Tag for this sweep in D1's triage_run.run_id column. "
            "Default: a fresh uuid. Only meaningful with --d1."
        ),
    )
    ap.add_argument(
        "--smoke",
        action="store_true",
        help=(
            "Sandbox mode. Routes --out-root to "
            "data/eval/_smoke/<bench-or-list>_<timestamp>/ "
            "and --run-id to smoke_<timestamp>_<uuid8> so a "
            "smoke test can't clobber canonical run artifacts "
            "(today's HSPA1A loss exhibit A). Mutually "
            "exclusive with explicit --out-root."
        ),
    )
    return ap


def _print_summary_and_check_completeness(
    results: list[RunRecord],
    models: list[str],
    variants: list[str],
    wall: float,
) -> None:
    print(f"\nWallclock: {wall:.1f}s")
    print()

    # Per-(model, variant) summary.
    print(
        f"{'model':16s} {'variant':12s}  {'n':4s}  {'acc':8s}  {'cost':10s}  {'mean_lat':10s}  {'mean_web':10s}"
    )
    print("-" * 90)
    for model in models:
        for variant in variants:
            sub = [r for r in results if r.variant == variant and r.model == model]
            if not sub:
                continue
            n = len(sub)
            acc = sum(1 for r in sub if r.correct) / n
            cost = sum(r.cost_usd for r in sub)
            lat = sum(r.latency_s for r in sub) / n
            wsearch = sum(r.n_web_searches for r in sub) / n
            print(
                f"  {_model_slug(model):14s} {variant:10s}  {n:4d}  {acc:6.1%}  ${cost:8.3f}  {lat:7.1f}s    {wsearch:5.1f}"
            )

    # Per-model totals.
    print()
    for model in models:
        sub = [r for r in results if r.model == model]
        if not sub:
            continue
        print(
            f"  {_model_slug(model):14s} total: ${sum(r.cost_usd for r in sub):.3f}  "
            f"(n={len(sub)}, {sum(1 for r in sub if r.correct) / len(sub):.1%} verdict-correct)"
        )

    print()
    print(f"GRAND TOTAL COST: ${sum(r.cost_usd for r in results):.3f}")

    # ── Post-sweep completeness assertion ──────────────────────────────
    # The original 2026-05-12 mainbench sweep silently shipped a holey
    # matrix: 16 (gene × model × variant) cells never produced a valid
    # verdict (15 dropped without a row, 1 unparsed-JSON error), and it
    # went unnoticed because the headline sonnet/ncbi cell was complete
    # (issue #48). This check makes a holey sweep fail LOUDLY — every cell
    # this invocation executed must carry a non-null predicted_verdict, or
    # we exit non-zero with the offenders listed.
    #
    # Scope note: only cells run *this* invocation are checked. Resume-
    # skipped cells (already in D1 under --run-id) were validated by the
    # run that inserted them — re-validating them would require a network
    # read we deliberately avoid here.
    holes = [
        (r.model, r.variant, r.gene_symbol, r.replicate, r.error or "null verdict")
        for r in results
        if r.predicted_verdict is None
    ]
    if holes:
        print()
        print(
            f"❌ COMPLETENESS FAILURE: {len(holes)}/{len(results)} executed cells "
            "produced no valid verdict:"
        )
        for model, variant, gene, rep, why in sorted(holes):
            print(
                f"   {_model_slug(model):14s} {variant:12s} {gene:10s} r{rep}  — {why}"
            )
        print(
            "Re-run with the same --run-id to gap-fill (idempotent on the "
            "natural key); a persisted error row must be deleted first."
        )
        raise SystemExit(1)
    print(f"✓ Completeness: all {len(results)} executed cells carry a valid verdict.")
