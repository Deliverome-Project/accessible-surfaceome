"""Per-class caller-correctness barplot — 5 M1 surface DBs + 5 LLM cells.

For each ground-truth class (`yes`, `contextual`, `no`), shows the
fraction of benchmark proteins each caller correctly classifies.
Callers covered:

* **5 M1 surface databases** — UniProt, GO CC, HPA, SURFY, CSPA — from
  the boolean flag columns in ``candidate_universe.tsv``.
* **4 LLM cells** — haiku/naive, haiku/ncbi, sonnet/naive, sonnet/ncbi
  — from per-gene run JSONs under
  ``data/eval/triage_bench_v1/<model>/<variant>/``.
* **1 routed LLM cell** — ``haiku/ncbi → sonnet/ncbi``: accept haiku's
  verdict when ``confidence == "high"``, otherwise escalate to
  sonnet/ncbi. Mirrors the lazy-ensemble Combined column in the
  triage bench by-variant plot.

Correctness convention (binary: surface vs not-surface):

* truth = `yes`        → caller correct iff vote = True
* truth = `contextual` → caller correct iff vote = True
* truth = `no`         → caller correct iff vote = False

LLM vote = True iff the emitted verdict is ``yes`` or ``contextual``
(yes/contextual interchangeable for surface accessibility).

Outputs (PDF + PNG via the brand plotting config):

* ``data/analysis/triage_bench/db_correctness_by_class.{pdf,png}``
* ``data/analysis/triage_bench/db_correctness_overall.{pdf,png}``

# Reproduction: per-figure standalone gists (secret; minimal PyPA
# inline-script-metadata scripts fetching canonical TSVs via
# raw.githubusercontent.com).
# Mirrors live in data/analysis/figures/make_*.py (canonical
# source-of-truth; the gists are the readers' minimal-dep mirror).
#
#   db_correctness_by_class:
#     https://gist.github.com/beccajcarlson/2bb4f7aac629535982c142bc2032e04d
#   db_cutoff_tradeoff:
#     https://gist.github.com/beccajcarlson/f9319af882e372194bd30640c0cbf2ed
#   db_correctness_overall:
#     https://gist.github.com/beccajcarlson/9c765ed9673d7bd845c3ac091ad2204d
#   benchmark_cost_vs_accuracy:
#     https://gist.github.com/beccajcarlson/d7f764d2de288ae31cf44173bc396d41
#
# See Final-Figure Gist Convention in CLAUDE.md / AGENTS.md.
"""

from __future__ import annotations

import os
import sys
from pathlib import Path
from typing import Any

_SCRIPT_DIR = str(Path(__file__).resolve().parent)
if _SCRIPT_DIR not in sys.path:
    sys.path.insert(0, _SCRIPT_DIR)

import _triage_bench_barplots as _barplots  # noqa: E402  # ty: ignore[import-not-found]
import _triage_bench_data as _data  # noqa: E402  # ty: ignore[import-not-found]
from _triage_bench_barplots import (  # noqa: E402, F401  # ty: ignore[import-not-found]
    _annotate_bars,
    _draw_group_separators,
    make_overall_plot,
)
from _triage_bench_data import (  # noqa: E402, F401  # ty: ignore[import-not-found]
    COMBINED_KEY,
    COMBINED_PRIMARY,
    DB_FLAGS_5,
    DB_PALETTE,
    LLM_CELLS,
    LLM_KEYS,
    LLM_LABEL,
    LLM_PALETTE,
    MAINBENCH_D1_RUN_ID,
    VERDICT_LABEL,
    VERDICT_ORDER,
    _all_callers,
    _caller_color,
    _display_order,
    _load_all_mainbench_records,
    _load_llm_predictions,
    _long_dataframe,
    _mainbench_records,
    _per_rep_accuracy_by_cell,
    _route_combined,
    _surface_vote,
)
from _triage_bench_raw_variants import (  # noqa: E402, F401  # ty: ignore[import-not-found]
    BENCH_TSV,
    CAND_TSV,
    CAND_TSV_PATH,
    CSPA_TSV,
    DB_VARIANTS,
    GO_RAW_TSV,
    GROUP_COVERAGE_FN,
    HPA_RAW_TSV,
    ROOT,
    SURFY_TSV,
    UNIPROT_RAW_TSV,
    _UNIPROT_PERMISSIVE_TERMS,
    _VARIANT_GROUP_PALETTE,
    _b,
    _benchmark_with_universe_join,
    _dump_db_optimized_cutoffs,
    _dump_optimized_db_accs,
    _f,
    _go_evidence_count,
    _has_hpa_raw,
    _hpa_pm_flag,
    _hpa_pm_in_tier,
    _inject_raw_source_flags,
    _load_raw_go,
    _load_raw_hpa,
    _load_raw_uniprot,
    _optimized_cspa_accs,
    _optimized_uniprot_accs,
    _uniprot_feat_int,
    _uniprot_has_strict_term,
)
from _triage_bench_tradeoff import (  # noqa: E402, F401  # ty: ignore[import-not-found]
    _CANONICAL_FLAG_COL,
    _CANONICAL_VARIANT,
    _RECOMMENDED_VARIANT,
    _VARIANT_SHORT_LABEL,
    _assert_canonical_sizes_match_universe,
    _dump_db_cutoff_tradeoff_points,
    _universe_size_per_variant,
    make_db_tradeoff_plot,
)
from _triage_bench_variants_plots import (  # noqa: E402, F401  # ty: ignore[import-not-found]
    WHOLE_GENOME_N,
    _INFERRED_SYS_PROMPT_DEFAULT,
    _PRICE,
    _WEB_SEARCH_USD_PER_QUERY,
    _cell_cost_per_call,
    _llm_cost_per_call,
    make_cost_vs_accuracy_plot,
    make_db_variants_plot,
)

# When True, ``load_benchmark_with_votes`` rewrites the per-benchmark
# UniProt and CSPA flags using the optimized cutoffs surfaced by the
# trade-off audit (UniProt → TM+signal, CSPA → HC-only). All other
# sources use their canonical rule. Toggled by main() so by-class and
# overall plots can be re-rendered under both rule sets.
_USE_OPTIMIZED_CUTOFFS = False


def load_benchmark_with_votes(
    *, use_optimized_cutoffs: bool | None = None
) -> tuple[list[dict[str, Any]], dict[str, int]]:
    flag = (
        _USE_OPTIMIZED_CUTOFFS
        if use_optimized_cutoffs is None
        else use_optimized_cutoffs
    )
    return _data.load_benchmark_with_votes(use_optimized_cutoffs=flag)


def compute_correctness(
    *, use_optimized_cutoffs: bool | None = None
) -> tuple[
    dict[str, dict[str, float]],
    dict[str, int],
    dict[str, dict[str, int]],
    dict[str, int],
]:
    flag = (
        _USE_OPTIMIZED_CUTOFFS
        if use_optimized_cutoffs is None
        else use_optimized_cutoffs
    )
    return _data.compute_correctness(use_optimized_cutoffs=flag)


def overall_accuracy(*, use_optimized_cutoffs: bool | None = None) -> dict[str, float]:
    flag = (
        _USE_OPTIMIZED_CUTOFFS
        if use_optimized_cutoffs is None
        else use_optimized_cutoffs
    )
    return _data.overall_accuracy(use_optimized_cutoffs=flag)


def make_by_class_plot(
    out_dir: Path,
    *,
    filename: str = "db_correctness_by_class",
    use_optimized_cutoffs: bool | None = None,
) -> None:
    flag = (
        _USE_OPTIMIZED_CUTOFFS
        if use_optimized_cutoffs is None
        else use_optimized_cutoffs
    )
    _barplots.make_by_class_plot(out_dir, filename=filename, use_optimized_cutoffs=flag)


def main() -> None:
    # Output dir overridable via DB_BARPLOT_OUT_DIR env var so the same
    # script can render into staging vs the "final" rendering folder
    # (data/analysis/triage_bench_final/) without code edits.
    out_dir = Path(
        os.environ.get(
            "DB_BARPLOT_OUT_DIR",
            str(ROOT / "data/analysis/triage_bench"),
        )
    )
    # db_correctness_by_class is Figure 2 and must ship on the benchmark-
    # OPTIMIZED cutoffs (UniProt TM+signal, CSPA HC-only) — the same membership
    # the figures/ gist and the accuracy claims use. Render that as the PRIMARY
    # (unsuffixed) output; keep the native pre-recalibration variant alongside
    # under a `_native_cutoffs` suffix for comparison.
    global _USE_OPTIMIZED_CUTOFFS
    _USE_OPTIMIZED_CUTOFFS = True
    try:
        # Side-effect: dump the optimized accession sets so the figures/ gist
        # for db_correctness_by_class can apply the same cutoffs without
        # re-loading the raw UniProt + CSPA dumps.
        _dump_optimized_db_accs()
        make_by_class_plot(out_dir)  # db_correctness_by_class — OPTIMIZED (published)
    finally:
        _USE_OPTIMIZED_CUTOFFS = False
    make_by_class_plot(out_dir, filename="db_correctness_by_class_native_cutoffs")

    # db_correctness_overall (Supp Fig 2) is now its own canonical generator,
    # scripts/db_correctness_overall.py.
    make_cost_vs_accuracy_plot(out_dir)
    make_db_variants_plot(out_dir)
    make_db_tradeoff_plot(out_dir)


if __name__ == "__main__":
    main()
