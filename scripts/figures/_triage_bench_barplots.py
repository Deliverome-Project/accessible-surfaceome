"""By-class and overall accuracy barplot renderers for
``triage_bench_db_barplot.py``.
"""

from __future__ import annotations

import sys
from pathlib import Path
from typing import cast

import matplotlib.pyplot as plt
import pandas as pd
import seaborn as sns
from matplotlib.patches import Rectangle

from accessible_surfaceome.audit._plotting_config import (
    COLORS,
    save_figure,
    setup_plotting_style,
)

_SCRIPT_DIR = str(Path(__file__).resolve().parent)
if _SCRIPT_DIR not in sys.path:
    sys.path.insert(0, _SCRIPT_DIR)

from _triage_bench_data import (  # noqa: E402  # ty: ignore[import-not-found]
    DB_FLAGS_5,
    LLM_CELLS,
    LLM_LABEL,
    VERDICT_LABEL,
    VERDICT_ORDER,
    _all_callers,
    _caller_color,
    _per_rep_accuracy_by_cell,
    compute_correctness,
    overall_accuracy,
)


def _annotate_bars(ax: plt.Axes, df: pd.DataFrame, caller_order: list[str]) -> None:
    """Walk bar patches in seaborn's (hue-major, x-major) order and
    label each with n_correct/n_total."""
    n_v = len(VERDICT_ORDER)
    for i, caller_label in enumerate(caller_order):
        for j, verdict in enumerate(VERDICT_ORDER):
            bar = cast(Rectangle, ax.patches[i * n_v + j])
            row = df[(df.caller == caller_label) & (df.verdict == verdict)].iloc[0]
            ax.text(
                bar.get_x() + bar.get_width() / 2,
                bar.get_height() + 0.02,
                f"{row.n_correct}/{row.n_total}",
                ha="center",
                va="bottom",
                fontsize=7.5,
                color=COLORS["dark"],
            )


def _draw_group_separators(
    ax: plt.Axes,
    caller_order: list[str],
    bar_width: float,
    gap: float,
    n_callers_left: int,
) -> None:
    """Draw a faint vertical separator between the LLM and DB clusters
    for each verdict group. Patch layout is hue-major then x-major."""
    n_v = len(VERDICT_ORDER)
    for verdict_idx in range(n_v):
        # Right edge of last LLM bar in this verdict group:
        last_llm_patch = cast(
            Rectangle, ax.patches[(n_callers_left - 1) * n_v + verdict_idx]
        )
        sep_x = last_llm_patch.get_x() + bar_width + (gap / 2)
        ax.axvline(
            sep_x,
            ymin=0.02,
            ymax=0.92,
            color=COLORS["neutral"],
            linestyle=":",
            linewidth=0.8,
            alpha=0.5,
        )


def make_by_class_plot(
    out_dir: Path,
    *,
    filename: str = "db_correctness_by_class",
    use_optimized_cutoffs: bool | None = None,
) -> None:
    """Per-class accuracy of Sonnet + IDs vs the 5 M1 surface DBs.

    Compares one canonical LLM cell against the five classical
    surface-flag sources across four columns:
      - overall  : pooled accuracy across all 147 proteins
      - yes      : accuracy on ground_truth=yes proteins
      - contextual : accuracy on ground_truth=contextual
      - no       : accuracy on ground_truth=no
    """
    setup_plotting_style(style="whitegrid", context="notebook", font_scale=1.0)
    overall = overall_accuracy(use_optimized_cutoffs=use_optimized_cutoffs)
    fractions, totals, _, _ = compute_correctness(
        use_optimized_cutoffs=use_optimized_cutoffs
    )

    sonnet_ncbi_key = "_llm_sonnet_ncbi"
    sonnet_label = LLM_LABEL[sonnet_ncbi_key]
    db_labels_sorted = sorted(
        (label for _, label in DB_FLAGS_5),
        key=lambda lbl: -overall[lbl],
    )
    callers_in_plot = [sonnet_label, *db_labels_sorted]

    # Build a long DataFrame with 4 columns × n_callers rows.
    column_order = ["overall", "yes", "contextual", "no"]
    column_label = {
        "overall": "overall\n(all 147 proteins)",
        "yes": VERDICT_LABEL["yes"],
        "contextual": VERDICT_LABEL["contextual"],
        "no": VERDICT_LABEL["no"],
    }
    rows = []
    for caller in callers_in_plot:
        for col in column_order:
            frac = overall[caller] if col == "overall" else fractions[col][caller]
            rows.append(
                {
                    "caller": caller,
                    "column": col,
                    "column_label": column_label[col],
                    "fraction": frac,
                }
            )
    df = pd.DataFrame(rows)

    label_to_key = {label: key for key, label in _all_callers()}
    palette = [_caller_color(label, label_to_key) for label in callers_in_plot]

    fig, ax = plt.subplots(figsize=(11, 5.5))
    sns.barplot(
        data=df,
        x="column_label",
        y="fraction",
        hue="caller",
        order=[column_label[c] for c in column_order],
        hue_order=callers_in_plot,
        palette=palette,
        edgecolor="none",
        saturation=1.0,
        ax=ax,
    )

    # Insert a visible gap between the single LLM bar and the 5-DB
    # cluster within each column group. Seaborn lays patches hue-major
    # then x-major: each caller has len(column_order) patches in a row.
    n_col = len(column_order)
    n_callers = len(callers_in_plot)
    bar_width = cast(Rectangle, ax.patches[0]).get_width()
    gap = bar_width * 0.6
    # First caller (Sonnet/ncbi) stays where it is. Shift every other
    # caller to the right by `gap`.
    for caller_idx in range(1, n_callers):
        for j in range(n_col):
            patch = cast(Rectangle, ax.patches[caller_idx * n_col + j])
            patch.set_x(patch.get_x() + gap)

    # Per-bar percentage annotations.
    for i, caller in enumerate(callers_in_plot):
        for j, col in enumerate(column_order):
            patch = cast(Rectangle, ax.patches[i * n_col + j])
            frac = df[(df.caller == caller) & (df.column == col)].iloc[0].fraction
            ax.text(
                patch.get_x() + patch.get_width() / 2,
                patch.get_height() + 0.01,
                f"{frac:.0%}",
                ha="center",
                va="bottom",
                fontsize=9,
                color=COLORS["dark"],
            )

    ax.set_xlabel("")
    ax.set_ylabel("Fraction correctly classified")
    ax.set_ylim(0, 1.14)
    ax.yaxis.set_major_locator(plt.MaxNLocator(6))

    handles, _ = ax.get_legend_handles_labels()
    legend_labels = [f"{lbl}  ({overall[lbl]:.0%})" for lbl in callers_in_plot]
    ax.legend(
        handles,
        legend_labels,
        title="Caller (overall acc.)",
        loc="upper left",
        bbox_to_anchor=(1.02, 1.0),
        frameon=False,
        borderaxespad=0.0,
    )

    # n-per-class subtitle.
    subtitle_parts = [f"n({v}) = {totals[v]}" for v in VERDICT_ORDER]
    n_all = sum(totals.values())
    subtitle_parts.insert(0, f"n(overall) = {n_all}")
    ax.text(
        0.5,
        -0.16,
        "  ·  ".join(subtitle_parts),
        transform=ax.transAxes,
        ha="center",
        va="top",
        fontsize=10,
        color=COLORS["neutral"],
    )
    sns.despine(ax=ax, top=True, right=True)

    out_dir.mkdir(parents=True, exist_ok=True)
    save_figure(
        fig,
        filename=filename,
        output_dir=str(out_dir),
        formats=["pdf", "png"],
    )
    plt.close(fig)


def make_overall_plot(
    out_dir: Path, *, filename: str = "db_correctness_overall"
) -> None:
    """LLM-only overall accuracy on the 147-gene bench.

    Bar height = mean of per-replicate soft-credit accuracies. SEM error
    bars + individual per-rep scatter points overlaid so the run-to-run
    variability is visible (3 reps per cell). Color encodes the model;
    hatch pattern encodes the prompt variant.
    """
    setup_plotting_style(style="whitegrid", context="notebook", font_scale=1.0)
    rep_acc = _per_rep_accuracy_by_cell()

    variant_order = ["naive", "ncbi", "web_ncbi", "pubmed_ncbi"]
    variant_label = {
        "naive": "naive",
        "ncbi": "+ IDs",
        "web_ncbi": "+ IDs + web",
        "pubmed_ncbi": "+ IDs + PubMed",
    }
    variant_hatch = {
        "naive": "",
        "ncbi": "///",
        "web_ncbi": "xxx",
        "pubmed_ncbi": "...",
    }
    model_order = ["haiku-4-5", "sonnet-4-6", "sonnet-5", "opus-4-8"]
    model_label = {
        "haiku-4-5": "Haiku 4.5",
        "sonnet-4-6": "Sonnet 4.6",
        "sonnet-5": "Sonnet 5",
        "opus-4-8": "Opus 4.8",
    }
    model_color = {
        "haiku-4-5": "#f1c4ab",
        "sonnet-4-6": "#d87851",
        "sonnet-5": "#b35238",
        "opus-4-8": "#a85b3f",
    }
    cells_by_model: dict[str, list[tuple[str, str]]] = {m: [] for m in model_order}
    for vote_key, model_slug, variant in LLM_CELLS:
        if model_slug in cells_by_model:
            cells_by_model[model_slug].append((variant, vote_key))

    fig, ax = plt.subplots(figsize=(11, 5.2))

    # Manual bar placement so we can hatch + color each cell precisely.
    bar_width = 0.6
    inter_variant_gap = 0.05  # within-model spacing
    inter_model_gap = 0.9  # between-model spacing
    tick_positions: list[float] = []
    tick_labels: list[str] = []
    x = 0.0
    legend_seen_variants: set[str] = set()
    legend_handles: list = []
    legend_labels: list[str] = []

    for model_slug in model_order:
        cells = cells_by_model.get(model_slug, [])
        if not cells:
            continue
        cells_sorted = sorted(
            cells,
            key=lambda vk: variant_order.index(vk[0]) if vk[0] in variant_order else 99,
        )
        model_block_start = x
        model_full = f"claude-{model_slug}"
        n_drawn = 0
        for variant, _vote_key in cells_sorted:
            reps = rep_acc.get((model_full, variant), [])
            if not reps:
                continue
            mean_acc = sum(reps) / len(reps)
            color = model_color[model_slug]
            hatch = variant_hatch.get(variant, "")
            ax.bar(
                x,
                mean_acc,
                width=bar_width,
                color=color,
                edgecolor=COLORS["dark"],
                linewidth=0.6,
                hatch=hatch,
                zorder=3,
            )
            if len(reps) >= 2:
                sd = (sum((v - mean_acc) ** 2 for v in reps) / (len(reps) - 1)) ** 0.5
                sem = sd / (len(reps) ** 0.5)
                ax.errorbar(
                    x,
                    mean_acc,
                    yerr=sem,
                    fmt="none",
                    ecolor=COLORS["dark"],
                    elinewidth=1.0,
                    capsize=3,
                    capthick=1.0,
                    zorder=4,
                )
            for j, rv in enumerate(reps):
                jitter = (j - (len(reps) - 1) / 2) * (bar_width * 0.18)
                ax.scatter(
                    x + jitter,
                    rv,
                    s=18,
                    color=COLORS["dark"],
                    edgecolor="white",
                    linewidth=0.5,
                    zorder=5,
                    alpha=0.85,
                )
            ax.text(
                x,
                mean_acc + 0.018,
                f"{mean_acc:.1%}",
                ha="center",
                va="bottom",
                fontsize=10,
                color=COLORS["dark"],
            )
            if variant not in legend_seen_variants:
                legend_seen_variants.add(variant)
                legend_handles.append(
                    plt.Rectangle(
                        (0, 0),
                        1,
                        1,
                        facecolor="white",
                        edgecolor=COLORS["dark"],
                        hatch=hatch,
                        linewidth=0.6,
                    )
                )
                legend_labels.append(variant_label[variant])
            x += bar_width + inter_variant_gap
            n_drawn += 1
        if n_drawn > 0:
            block_end = x - inter_variant_gap - bar_width
            block_center = (model_block_start + block_end) / 2 + bar_width / 2
            tick_positions.append(block_center)
            tick_labels.append(model_label[model_slug])
        x += inter_model_gap

    ax.set_xticks(tick_positions)
    ax.set_xticklabels(tick_labels)
    ax.set_xlabel("")
    ax.set_ylabel("Overall accuracy on\n147-gene benchmark")
    ax.set_ylim(0, 1.05)
    ax.yaxis.set_major_locator(plt.MaxNLocator(6))

    ax.legend(
        legend_handles,
        legend_labels,
        title="Variant (hatch)",
        loc="upper left",
        bbox_to_anchor=(1.02, 1.0),
        frameon=False,
        borderaxespad=0.0,
    )

    sns.despine(ax=ax, top=True, right=True)

    save_figure(
        fig,
        filename=filename,
        output_dir=str(out_dir),
        formats=["pdf", "png"],
    )
    plt.close(fig)
