"""Panel drawing helpers for ``curator_vs_agent_reason.py`` (Supp. Fig. S4)."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any, cast

import matplotlib.pyplot as plt
import numpy as np
import seaborn as sns

from accessible_surfaceome.audit._plotting_config import COLORS


def _bucket(reason: str) -> str:
    yes = {
        "classical_surface_receptor",
        "gpi_anchored",
        "multipass_with_exposed_loops",
        "extracellular_face_protein",
        "stable_complex_partner",
    }
    ctx = {
        "cell_state_induced",
        "tissue_restricted_surface",
        "lysosomal_exocytosis",
        "dual_localization",
        "stable_surface_attachment",
        "other",
    }
    no = {
        "cytoplasmic",
        "nuclear",
        "mitochondrial_internal",
        "endomembrane_resident",
        "nuclear_envelope",
        "secreted_only",
        "inner_leaflet_anchored",
        "pmhc_only_intracellular",
    }
    if reason in yes:
        return "yes"
    if reason in ctx:
        return "ctx"
    if reason in no:
        return "no"
    return "?"


def _strict_bucket_match(pred_r: str, gt_r: str) -> bool:
    return _bucket(pred_r) == _bucket(gt_r)


def _draw_grouped(
    ax: plt.Axes,
    configs: list[tuple[str, str, str]],
    x_groups: list[str],
    group_acc: dict[tuple[str, str], dict[str, tuple[int, int]]],
    config_color_for: Callable[[str, str], str],
    *,
    bar_w: float | None = None,
    overall_idx: int = 0,
    label: str = "(%)",
    show_legend: bool = True,
    rep_acc: dict[tuple[str, str], dict[str, list[float]]] | None = None,
    legend_ncols: int | None = None,
    legend_order: list[int] | None = None,
) -> None:
    """Render one config-grouped bar chart.

    ``configs``: list of (model, variant, label) tuples — one bar
        per config per group.
    ``x_groups``: list of group labels (x-tick labels). The first
        element (index = overall_idx) is the "Overall" group; a
        dotted vertical separator gets drawn right after it.
    ``group_acc``: {config_key: {group_label: (n_match, n_total)}}.
        Pooled-across-reps fallback used when no per-rep data is
        supplied (or the cell has no replicates).
    ``rep_acc``: optional {(model, variant): {group_label:
        [pct_rep1, pct_rep2, pct_rep3]}}. When supplied, the bar
        HEIGHT is the mean of the per-rep accuracies (NOT the
        pooled-across-reps cell) — so the SEM cap + dots sit
        centred on the bar's top. Mirrors the recipe in
        ``make_db_correctness_by_class.py``.
    """
    n_cfg = len(configs)
    if bar_w is None:
        bar_w = 0.85 / n_cfg  # group width = 0.85 to leave room
    x = np.arange(len(x_groups))
    ink = COLORS["dark"]
    for i, (mod, var, lab) in enumerate(configs):
        vals = []
        for g in x_groups:
            rep_vals = (
                rep_acc[(mod, var)].get(g, [])
                if rep_acc is not None and (mod, var) in rep_acc
                else []
            )
            if rep_vals:
                # Mean-of-reps bar height so dots+SEM align.
                vals.append(float(np.mean(rep_vals)))
            else:
                m_, t_ = group_acc[(mod, var)].get(g, (0, 0))
                vals.append(100 * m_ / t_ if t_ else 0)
        bar_x = x + (i - (n_cfg - 1) / 2) * bar_w
        ax.bar(
            bar_x,
            vals,
            width=bar_w,
            label=lab,
            color=config_color_for(mod, var),
            edgecolor="none",
            zorder=2,
        )
        if rep_acc is not None and (mod, var) in rep_acc:
            # SEM error bar + per-rep dots overlaid on each bar.
            # Same recipe as make_db_correctness_by_class.
            for k, g in enumerate(x_groups):
                rep_vals = rep_acc[(mod, var)].get(g, [])
                if len(rep_vals) < 2:
                    continue
                arr = np.asarray(rep_vals, dtype=float)
                mean = float(arr.mean())
                sem = float(arr.std(ddof=1) / np.sqrt(len(arr)))
                bx = bar_x[k]
                ax.errorbar(
                    bx,
                    mean,
                    yerr=sem,
                    fmt="none",
                    ecolor=ink,
                    elinewidth=1.0,
                    capsize=2.5,
                    capthick=1.0,
                    zorder=5,
                )
                # Symmetric jitter — matches canonical formula
                # in db_correctness_by_class.
                n_arr = len(arr)
                for kp, av in enumerate(arr):
                    jitter = (kp - (n_arr - 1) / 2) * (bar_w * 0.22)
                    ax.scatter(
                        bx + jitter,
                        av,
                        s=14,
                        color=ink,
                        edgecolor="white",
                        linewidth=0.4,
                        zorder=6,
                        alpha=0.9,
                    )
    ax.set_xticks(x)
    ax.set_xticklabels(x_groups, fontsize=18)
    ax.set_ylim(0, 109)
    ax.set_ylabel(label)
    # Dotted separator between the Overall group and the per-
    # category bars — matches the pattern in
    # make_db_correctness_by_class.py.
    if 0 <= overall_idx < len(x_groups):
        sep_x = x[overall_idx] + 0.5
        ax.axvline(sep_x, color=COLORS["neutral"], lw=1.2, ls=":", alpha=0.8, zorder=0)
    sns.despine(ax=ax, top=True, right=True)
    if show_legend:
        # Above the axes: below, it collides with the tick labels.
        handles, labels = ax.get_legend_handles_labels()
        order = legend_order or list(range(len(handles)))
        ax.legend(
            [handles[k] for k in order],
            [labels[k] for k in order],
            loc="lower center",
            bbox_to_anchor=(0.5, 1.02),
            ncols=legend_ncols or n_cfg,
            frameon=False,
            fontsize=18,
            handlelength=1.2,
            columnspacing=1.5,
        )


def _draw_panel_a(
    ax_bucket: plt.Axes,
    curator: dict[str, str],
    all_preds: dict[tuple[str, str], dict[str, str]],
    rep_preds: dict[tuple[str, str, int], dict[str, str]],
    configs_a: list[tuple[str, str, str]],
    config_color_for: Callable[[str, str], str],
) -> None:
    """Render panel (a): per-bucket strict accuracy across all 10 configs."""
    buckets_pa = ["yes", "ctx", "no"]
    bucket_label_pa = {"yes": "Yes", "ctx": "Contextual", "no": "No"}

    def _bucket_acc_for_pred_map(
        pred_map: dict[str, str],
    ) -> dict[str, tuple[int, int]]:
        """One pass of bucket-strict accuracy bookkeeping for the
        given gene→predicted_reason map (used both for the pooled bar
        and for each individual replicate)."""
        acc = {"Overall": [0, 0]} | {bucket_label_pa[b]: [0, 0] for b in buckets_pa}
        for gene, gt_r in curator.items():
            if gene not in pred_map:
                continue
            pred_r = pred_map[gene]
            gt_b = _bucket(gt_r)
            if gt_b not in ("yes", "ctx", "no"):
                continue
            ok = _strict_bucket_match(pred_r, gt_r)
            acc["Overall"][1] += 1
            if ok:
                acc["Overall"][0] += 1
            lab = bucket_label_pa[gt_b]
            acc[lab][1] += 1
            if ok:
                acc[lab][0] += 1
        return {k: (v[0], v[1]) for k, v in acc.items()}

    # Compute overall + per-bucket accuracy for ALL 10 configs (pooled
    # across reps — same as the bar height).
    bucket_acc: dict[tuple[str, str], dict[str, tuple[int, int]]] = {}
    for mod, var, _label in configs_a:
        bucket_acc[(mod, var)] = _bucket_acc_for_pred_map(all_preds[(mod, var)])

    # Per-replicate bucket accuracy → drives the dot + SEM overlay
    # in _draw_grouped. {(model, variant): {group_label: [pct1, ...]}}
    rep_bucket_acc: dict[tuple[str, str], dict[str, list[float]]] = {}
    for mod, var, _label in configs_a:
        per_rep: dict[str, list[float]] = {}
        for (m_, v_, _rep), pmap in rep_preds.items():
            if (m_, v_) != (mod, var):
                continue
            acc = _bucket_acc_for_pred_map(pmap)
            for g, (n_match, n_total) in acc.items():
                per_rep.setdefault(g, []).append(
                    100.0 * n_match / n_total if n_total else 0.0
                )
        rep_bucket_acc[(mod, var)] = per_rep

    groups_a = ["Overall", "Yes", "Contextual", "No"]
    _draw_grouped(
        ax_bucket,
        configs_a,
        groups_a,
        bucket_acc,
        config_color_for,
        bar_w=0.08,
        overall_idx=0,
        label="Bucket-strict\naccuracy (%)",
        show_legend=True,
        legend_ncols=4,
        legend_order=[0, 4, 8, 1, 5, 9, 2, 6, 3, 7],
        rep_acc=rep_bucket_acc,
    )
    ax_bucket.text(
        -0.08,
        1.05,
        "a",
        transform=ax_bucket.transAxes,
        fontsize=27,
        fontweight=800,
        va="bottom",
    )


def _draw_panel_b(
    fig: plt.Figure,
    ax_perreason: plt.Axes,
    curator: dict[str, str],
    all_preds: dict[tuple[str, str], dict[str, str]],
    configs_b: list[tuple[str, str, str]],
    config_color_for: Callable[[str, str], str],
    reasons_ordered: list[str],
    label_short: dict[str, str],
    bucket_color: dict[str, str],
) -> None:
    """Render panel (b): per-reason exact-match accuracy across frontier configs."""
    reason_n: dict[str, int] = {}
    reason_acc: dict[tuple[str, str], dict[str, list[int]]] = {
        (m, v): {} for (m, v, _) in configs_b
    }
    overall_b: dict[tuple[str, str], list[int]] = {
        (m, v): [0, 0] for (m, v, _) in configs_b
    }
    for gene, gt_r in curator.items():
        reason_n[gt_r] = reason_n.get(gt_r, 0) + 1
        for mod, var, _label in configs_b:
            if gene not in all_preds[(mod, var)]:
                continue
            pred_r = all_preds[(mod, var)][gene]
            overall_b[(mod, var)][1] += 1
            if pred_r == gt_r:
                overall_b[(mod, var)][0] += 1
            row = reason_acc[(mod, var)].setdefault(gt_r, [0, 0])
            row[1] += 1
            if pred_r == gt_r:
                row[0] += 1
    # Show ALL reasons present on the bench (n ≥ 1). Order matches
    # panel c's confusion matrix: REASONS_ORDERED is the canonical
    # yes → contextual → no bucket order, so reading panel b
    # left-to-right walks the same bucket sequence as panel c's
    # rows/cols (and the panel-b x-tick labels are already colored by
    # bucket below to reinforce that grouping).
    reasons = [r for r in reasons_ordered if r in reason_n]
    enum_reasons = set(reasons_ordered)
    absent_from_bench = sorted(enum_reasons - set(reason_n.keys()))
    # Build group_acc for the renderer — "Overall" first, then one
    # entry per reason (label = short name + n).
    short = {r: label_short.get(r, r).replace("\n", " ") for r in reasons}
    reason_labels = [f"{short[r]} (n={reason_n[r]})" for r in reasons]
    groups_b = ["Overall (n=147)"] + reason_labels
    group_acc_b: dict[tuple[str, str], dict[str, tuple[int, int]]] = {}
    for mod, var, _label in configs_b:
        m_, t_ = overall_b[(mod, var)]
        gb: dict[str, tuple[int, int]] = {"Overall (n=147)": (m_, t_)}
        for r, label in zip(reasons, reason_labels, strict=True):
            row = reason_acc[(mod, var)].get(r, [0, 0])
            gb[label] = (row[0], row[1])
        group_acc_b[(mod, var)] = gb
    _draw_grouped(
        ax_perreason,
        configs_b,
        groups_b,
        group_acc_b,
        config_color_for,
        bar_w=0.16,
        overall_idx=0,
        label="Exact-reason\naccuracy (%)",
        show_legend=True,
    )
    # Re-rotate x-labels (per-reason labels are too long horizontally)
    # + color each label by its bucket (yes/contextual/no), matching
    # the tick coloring on panel c's confusion matrix.
    pb_tick_buckets = [None] + [_bucket(r) for r in reasons]
    bucket_to_color = {
        "yes": bucket_color["yes"],
        "ctx": bucket_color["contextual"],
        "no": bucket_color["no"],
    }
    for tick, b in zip(ax_perreason.get_xticklabels(), pb_tick_buckets, strict=True):
        tick.set_rotation(35)
        tick.set_horizontalalignment("right")
        tick.set_rotation_mode("anchor")
        tick.set_fontsize(18)
        if b in bucket_to_color:
            tick.set_color(bucket_to_color[b])
            tick.set_fontweight("semibold")
    # Annotation: explicit list of TriageReason enum values with no
    # bench representative. Stops the reader from wondering "where are
    # the missing 3?" — the closed enum has 19 values; this panel
    # shows the {len(reasons)} bench-present ones.
    n_present = len(reasons)
    n_enum = len(enum_reasons)
    absent_str = ", ".join(absent_from_bench) if absent_from_bench else "none"
    # Sit the footnote just under the rotated tick labels.
    fig.canvas.draw()
    renderer = cast(Any, fig.canvas).get_renderer()
    tick_bbox = ax_perreason.get_tightbbox(renderer)
    assert tick_bbox is not None
    foot_y = ax_perreason.transAxes.inverted().transform((0, tick_bbox.y0))[1] - 0.03
    ax_perreason.text(
        0.5,
        foot_y,
        f"Showing {n_present} of {n_enum} TriageReason enum values "
        f"(present on bench, n ≥ 1).\nAbsent from bench: {absent_str}.",
        transform=ax_perreason.transAxes,
        ha="center",
        va="top",
        fontsize=16,
        style="italic",
        color=COLORS["neutral"],
    )
    ax_perreason.text(
        -0.08,
        1.05,
        "b",
        transform=ax_perreason.transAxes,
        fontsize=27,
        fontweight=800,
        va="bottom",
    )


def _annotate_off_diagonal_genes(
    ax: plt.Axes, cell_genes: dict[tuple[int, int], list[str]]
) -> None:
    """Label off-diagonal non-zero cells with the specific bench gene names."""
    count_txt = {
        (round(t_.get_position()[1] - 0.5), round(t_.get_position()[0] - 0.5)): t_
        for t_ in ax.texts
        if t_.get_text()
    }
    swapped: set[tuple[int, int]] = set()
    for (i, j), genes in sorted(cell_genes.items()):
        if i == j or not genes:
            continue
        name_str = ", ".join(genes)
        if len(name_str) > 22:
            name_str = name_str.replace(", ", ",\n", 1) if len(genes) >= 2 else name_str
        left = (i, j - 1)
        swap = left in cell_genes and left[0] != left[1] and left not in swapped
        if swap:
            swapped.add((i, j))
        if (i, j) in count_txt:
            count_txt[(i, j)].set_y(i + (0.72 if swap else 0.30))
        ax.text(
            j + 0.5,
            i + (0.30 if swap else 0.72),
            name_str,
            ha="center",
            va="center",
            fontsize=16,
            color="#3a2122",
            fontstyle="italic",
            zorder=11,
        )
