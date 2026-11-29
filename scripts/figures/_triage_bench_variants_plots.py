"""Cost-vs-accuracy scatter and supplemental per-DB filter-variants barplot
for ``triage_bench_db_barplot.py``.
"""

from __future__ import annotations

import sys
from pathlib import Path

import matplotlib.pyplot as plt
import seaborn as sns

from accessible_surfaceome.audit._plotting_config import (
    COLORS,
    save_figure,
    setup_plotting_style,
)

_SCRIPT_DIR = str(Path(__file__).resolve().parent)
if _SCRIPT_DIR not in sys.path:
    sys.path.insert(0, _SCRIPT_DIR)

from _triage_bench_data import (  # noqa: E402  # ty: ignore[import-not-found]
    LLM_CELLS,
    LLM_LABEL,
    LLM_PALETTE,
    _load_llm_predictions,
    _per_rep_accuracy_by_cell,
)
from _triage_bench_raw_variants import (  # noqa: E402  # ty: ignore[import-not-found]
    DB_VARIANTS,
    GROUP_COVERAGE_FN,
    _VARIANT_GROUP_PALETTE,
    _benchmark_with_universe_join,
    _inject_raw_source_flags,
)

WHOLE_GENOME_N = 19_464  # NCBI protein-coding ∩ has HGNC xref

# Anthropic per-1M-token pricing. cache_write = 1.25× input (5-min TTL),
# cache_read = 0.10× input. https://docs.anthropic.com/.../prompt-caching
_PRICE: dict[str, dict[str, float]] = {
    "claude-haiku-4-5": {"in": 1.0, "cw": 1.25, "cr": 0.10, "out": 5.0},
    "claude-sonnet-4-6": {"in": 3.0, "cw": 3.75, "cr": 0.30, "out": 15.0},
    "claude-sonnet-5": {"in": 2.0, "cw": 2.50, "cr": 0.20, "out": 10.0},
    "claude-opus-4-7": {"in": 5.0, "cw": 6.25, "cr": 0.50, "out": 25.0},
    "claude-opus-4-8": {"in": 5.0, "cw": 6.25, "cr": 0.50, "out": 25.0},
}
_WEB_SEARCH_USD_PER_QUERY = 0.01

# Empirical system-prompt size (cached tokens observed when caching
# was actually engaged in a sister run). Used as the inferred
# split-point for legacy records that lack cache_read/cache_creation
# fields. Sonnet's system.md cached at ≈5670 tokens.
_INFERRED_SYS_PROMPT_DEFAULT = 5700


def _llm_cost_per_call() -> dict[str, float]:
    """Cache-normalized mean cost per gene for each LLM cell."""
    out: dict[str, float] = {}
    for vote_key, model, variant in LLM_CELLS:
        out[vote_key] = _cell_cost_per_call(model, variant)
    return out


def _cell_cost_per_call(model: str, variant: str) -> float:
    cell_records = _load_llm_predictions(model, variant)
    records = list(cell_records.values())
    if not records:
        return 0.0
    pt_total = cr_total = cw_total = ot_total = ws_total = 0
    for d in records:
        pt_total += int(d.get("prompt_tokens") or 0)
        cr_total += int(d.get("cache_read_tokens") or 0)
        cw_total += int(d.get("cache_creation_tokens") or 0)
        ot_total += int(d.get("completion_tokens") or 0)
        ws_total += int(d.get("n_web_searches") or 0)
    n = len(records)
    pt = pt_total / n
    cr = cr_total / n
    cw = cw_total / n
    ot = ot_total / n
    ws = ws_total / n

    pricing = _PRICE.get(f"claude-{model}")
    if pricing is None:
        return 0.0

    if cr > 0 or cw > 0:
        sys_size = max(cr, cw)
        user_size = pt
    else:
        sys_size = min(_INFERRED_SYS_PROMPT_DEFAULT, pt)
        user_size = max(0.0, pt - sys_size)

    sys_amortized_per_cell = (
        sys_size * pricing["cw"] + (n - 1) * sys_size * pricing["cr"]
    ) / (n * 1_000_000)
    user_per_cell = user_size * pricing["in"] / 1_000_000
    out_per_cell = ot * pricing["out"] / 1_000_000
    web_per_cell = ws * _WEB_SEARCH_USD_PER_QUERY
    return sys_amortized_per_cell + user_per_cell + out_per_cell + web_per_cell


def make_cost_vs_accuracy_plot(out_dir: Path) -> None:
    """Scatter LLM cells in ($/whole-genome, accuracy) space."""
    setup_plotting_style(style="whitegrid", context="notebook", font_scale=1.0)

    rep_acc = _per_rep_accuracy_by_cell()
    cost_per_call = _llm_cost_per_call()

    fig, ax = plt.subplots(figsize=(10.5, 5.5))

    label_offsets: dict[str, tuple[int, int]] = {
        "_llm_haiku_naive": (7, 6),
        "_llm_haiku_ncbi": (7, 10),
        "_llm_haiku_pubmed_ncbi": (7, -18),
        "_llm_haiku_web_ncbi": (7, 6),
        "_llm_sonnet_naive": (7, -18),
        "_llm_sonnet_ncbi": (7, 10),
        "_llm_sonnet_pubmed_ncbi": (7, -20),
        "_llm_sonnet_web_ncbi": (7, 6),
        "_llm_sonnet5_ncbi": (7, -36),
        "_llm_opus_naive": (7, -18),
        "_llm_opus_ncbi": (7, 10),
    }

    for vote_key, model_slug, variant in LLM_CELLS:
        label = LLM_LABEL[vote_key]
        reps = rep_acc.get((f"claude-{model_slug}", variant), [])
        if not reps:
            continue
        x = cost_per_call[vote_key] * WHOLE_GENOME_N
        y = (sum(reps) / len(reps)) * 100
        color = LLM_PALETTE[vote_key]
        ax.scatter(
            x,
            y,
            s=180,
            c=color,
            edgecolor=COLORS["dark"],
            linewidth=0.8,
            zorder=5,
        )
        dx, dy = label_offsets.get(vote_key, (7, 6))
        arrowprops = (
            dict(
                arrowstyle="-",
                color=COLORS["neutral"],
                linewidth=0.6,
                alpha=0.7,
                shrinkA=0,
                shrinkB=4,
            )
            if abs(dy) >= 16
            else None
        )
        ax.annotate(
            label,
            (x, y),
            xytext=(dx, dy),
            textcoords="offset points",
            fontsize=10,
            color=COLORS["dark"],
            arrowprops=arrowprops,
        )

    ax.set_xscale("log")
    ax.set_xlabel(
        f"Cost per whole-genome pass at 1 rep  ($, log scale; ×{WHOLE_GENOME_N:,} genes)"
    )
    ax.set_ylabel("Overall accuracy on 147-gene benchmark (%)")
    llm_means = [
        sum(reps) / len(reps) * 100 for (_, _), reps in rep_acc.items() if reps
    ]
    ymin = min(llm_means) if llm_means else 80.0
    ax.set_ylim(max(78, ymin - 2), 100)

    sns.despine(ax=ax, top=True, right=True)
    save_figure(
        fig,
        filename="benchmark_cost_vs_accuracy",
        output_dir=str(out_dir),
        formats=["pdf", "png"],
    )
    plt.close(fig)


def make_db_variants_plot(out_dir: Path) -> None:
    """Supplemental figure: per-DB filter variants vs benchmark truth."""
    setup_plotting_style(style="whitegrid", context="notebook", font_scale=1.0)
    rows, bench_symbols = _benchmark_with_universe_join()
    _inject_raw_source_flags(rows, bench_symbols)
    n_total = len(rows)

    bars: list[dict] = []
    for name, fn, group in DB_VARIANTS:
        cov = GROUP_COVERAGE_FN.get(group, lambda r: True)
        n_scored = 0
        n_correct = 0
        n_pos_correct = n_pos_total = 0
        n_neg_correct = n_neg_total = 0
        for r in rows:
            if not cov(r):
                continue
            n_scored += 1
            truth = r["ground_truth_verdict"]
            vote = bool(fn(r))
            is_pos = truth in {"yes", "contextual"}
            if is_pos:
                n_pos_total += 1
                if vote:
                    n_pos_correct += 1
                    n_correct += 1
            else:
                n_neg_total += 1
                if not vote:
                    n_neg_correct += 1
                    n_correct += 1
        bars.append(
            {
                "label": name,
                "group": group,
                "n_scored": n_scored,
                "acc": n_correct / max(n_scored, 1),
                "pos": n_pos_correct / max(n_pos_total, 1),
                "neg": n_neg_correct / max(n_neg_total, 1),
            }
        )

    group_counters: dict[str, int] = {}
    colors: list[str] = []
    for b in bars:
        idx = group_counters.get(b["group"], 0)
        palette = _VARIANT_GROUP_PALETTE.get(b["group"], ["#666666"])
        colors.append(palette[min(idx, len(palette) - 1)])
        group_counters[b["group"]] = idx + 1

    fig, ax = plt.subplots(figsize=(15, 6))
    xs = list(range(len(bars)))
    accs = [b["acc"] * 100 for b in bars]
    ax.bar(xs, accs, color=colors, edgecolor="none")

    for x, b in zip(xs, bars):
        ax.text(
            x,
            b["acc"] * 100 + 0.6,
            f"{b['acc'] * 100:.0f}",
            ha="center",
            va="bottom",
            fontsize=8.5,
            color=COLORS["dark"],
        )
        ax.text(
            x,
            max(b["acc"] * 100 - 6, 4),
            f"+{b['pos'] * 100:.0f}/-{b['neg'] * 100:.0f}",
            ha="center",
            va="bottom",
            fontsize=7,
            color="white",
            fontweight="bold",
        )

    last_group = bars[0]["group"]
    for i, b in enumerate(bars[1:], start=1):
        if b["group"] != last_group:
            ax.axvline(
                i - 0.5,
                color=COLORS["neutral"],
                linestyle=":",
                linewidth=0.8,
                alpha=0.5,
            )
            last_group = b["group"]

    ax.set_xticks(xs)
    ax.set_xticklabels(
        [f"{b['label']}\n(n={b['n_scored']})" for b in bars],
        rotation=35,
        ha="right",
        rotation_mode="anchor",
        fontsize=9,
    )
    ax.set_ylabel("Accuracy on covered benchmark proteins (%)")
    ax.set_ylim(0, 105)
    ax.set_title(
        "Supplemental: filter-variant accuracy per surface-source database\n"
        f"(soft-credit scoring; benchmark n={n_total} ∩ candidate_universe; "
        "each DB scored only on proteins it covers)"
    )
    ax.text(
        0.5,
        -0.38,
        "In-bar text: +pos% / -neg% — fraction of yes/contextual-truth and "
        "no-truth covered proteins each variant correctly classifies. "
        "Per-bar (n=) is the size of that source's coverage of the benchmark.",
        transform=ax.transAxes,
        ha="center",
        va="top",
        fontsize=9.5,
        color=COLORS["neutral"],
    )
    sns.despine(ax=ax, top=True, right=True)
    save_figure(
        fig,
        filename="db_variants_supplemental",
        output_dir=str(out_dir),
        formats=["pdf", "png"],
    )
    plt.close(fig)
