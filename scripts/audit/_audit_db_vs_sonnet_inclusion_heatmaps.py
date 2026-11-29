"""Heatmap renderers (archived reference variants) for ``audit_db_vs_sonnet_inclusion.py``."""

from __future__ import annotations

import sys
from pathlib import Path

import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
import seaborn as sns
from matplotlib.patches import Patch

from accessible_surfaceome.audit._plotting_config import (
    DIVERGING_PALETTE,
    save_figure,
    setup_plotting_style,
)

_SCRIPT_DIR = str(Path(__file__).resolve().parent)
if _SCRIPT_DIR not in sys.path:
    sys.path.insert(0, _SCRIPT_DIR)

from _audit_db_vs_sonnet_inclusion_features import (  # noqa: E402  # ty: ignore[import-not-found]
    BINARY_FEATURES,
    CONTINUOUS_FEATURES,
    FEATURE_PROVENANCE,
    INCLUSION_SOURCES,
    PROVENANCE_COLORS,
)


def _star(qval: float) -> str:
    if not np.isfinite(qval):
        return ""
    if qval < 0.001:
        return "***"
    if qval < 0.01:
        return "**"
    if qval < 0.05:
        return "*"
    return ""


def make_heatmap(enrichment: pd.DataFrame, out_dir: Path) -> None:
    """Signed-effect heatmap: rows=features, cols=sources, cell=effect.

    Drops feature rows where max |effect| across sources < 0.20 — uninformative
    rows (every DB scores near zero) crowded the figure without contributing
    signal. The full 49-row matrix is still in the enrichment TSV; we trim
    only at the rendering step.
    """
    setup_plotting_style(font_scale=1.0)
    full_order = BINARY_FEATURES + CONTINUOUS_FEATURES
    source_order = [name for name, _ in INCLUSION_SOURCES]

    effect = enrichment.pivot(
        index="feature", columns="source", values="effect"
    ).reindex(index=full_order, columns=source_order)
    qvals = enrichment.pivot(
        index="feature", columns="source", values="q_value"
    ).reindex(index=full_order, columns=source_order)
    annot = qvals.map(_star)

    # Filter: keep only rows that move SOMEWHERE in the heatmap. A row
    # whose largest absolute effect across all 6 sources is below 0.20
    # is, by construction, a row of near-white cells — visually dead
    # space. We keep the BINARY vs CONTINUOUS split intact so the
    # post-filter dividers + provenance grouping still read correctly.
    max_abs = effect.abs().max(axis=1).fillna(0)
    keep = max_abs >= 0.20
    binary_kept = [f for f in BINARY_FEATURES if bool(keep.get(f, False))]
    continuous_kept = [f for f in CONTINUOUS_FEATURES if bool(keep.get(f, False))]
    feature_order = binary_kept + continuous_kept
    effect = effect.reindex(index=feature_order)
    qvals = qvals.reindex(index=feature_order)
    annot = annot.reindex(index=feature_order)
    n_dropped = len(full_order) - len(feature_order)
    print(
        f"      Heatmap: kept {len(feature_order)}/{len(full_order)} rows "
        f"(dropped {n_dropped} with max |effect| < 0.20)"
    )

    # Two-panel layout: a thin left strip colored by feature provenance
    # (UniProt / DeepTMHMM / HGNC / Schweke / cohort meta) + the main
    # enrichment heatmap. The strip is the answer to "where does each
    # row come from?" at a glance.
    fig = plt.figure(figsize=(11.5, 17))
    gs = fig.add_gridspec(
        1,
        2,
        width_ratios=[0.55, 12],
        wspace=0.05,
        left=0.18,
        right=0.92,
        top=0.96,
        bottom=0.08,
    )
    prov_ax = fig.add_subplot(gs[0, 0])
    ax = fig.add_subplot(gs[0, 1], sharey=prov_ax)

    # Provenance strip: one colored cell per row in feature_order.
    prov_index = list(range(len(feature_order)))
    prov_colors = [PROVENANCE_COLORS[FEATURE_PROVENANCE[f]] for f in feature_order]
    for i, c in enumerate(prov_colors):
        prov_ax.add_patch(
            plt.Rectangle((0, i), 1, 1, facecolor=c, edgecolor="white", linewidth=0.5)
        )
    prov_ax.set_xlim(0, 1)
    prov_ax.set_ylim(len(feature_order), 0)
    prov_ax.set_xticks([])
    prov_ax.set_yticks([])
    prov_ax.set_xlabel("Source", labelpad=8, fontsize=13)
    for spine in prov_ax.spines.values():
        spine.set_visible(False)

    sns.heatmap(
        effect,
        cmap=DIVERGING_PALETTE,
        center=0.0,
        vmin=-0.6,
        vmax=0.6,
        annot=annot,
        fmt="",
        # Project min font size = 13 (matches xtick/ytick.labelsize
        # in _plotting_config). Star annotations were 11; bumped.
        annot_kws={"size": 13, "weight": "bold"},
        cbar_kws={
            "label": (
                "Signed effect, range [−1, +1]\n"
                "(binary: p_in − p_out;\n"
                " continuous: Cliff's δ)\n"
                "stars: BH q-value tiers"
            ),
            "shrink": 0.55,
            # Pad bumped 0.06 → 0.14 so the colorbar steps fully
            # outside the heatmap's right edge — including its
            # rightmost source column's x-tick text — instead of
            # crowding the sonnet column. Tradeoff: ~8% wider canvas
            # for the heatmap+cbar pair.
            "pad": 0.14,
        },
        linewidths=0.5,
        linecolor="white",
        ax=ax,
    )
    ax.set_xlabel("Inclusion source")
    ax.set_ylabel("")
    ax.tick_params(axis="x", rotation=35)
    for tick in ax.get_xticklabels():
        tick.set_horizontalalignment("right")
    # Mirror y-axis tick labels to the left panel so they sit next to
    # the provenance strip.
    ax.tick_params(axis="y", labelleft=False, labelright=False)
    prov_ax.set_yticks([i + 0.5 for i in prov_index])
    prov_ax.set_yticklabels(feature_order, fontsize=13)
    prov_ax.tick_params(axis="y", left=False, pad=2)

    # Section divider between binary and continuous blocks — the only
    # divider that survives once we filter rows to max |effect| ≥ 0.20
    # (the per-theme anchor features like `topo_gpi_anchored` get
    # dropped at the filter step, breaking the per-section dividers
    # that used them as anchors).
    ax.axhline(len(binary_kept), color="black", linewidth=1.5)

    # Build a provenance legend below the figure.
    legend_handles = [
        Patch(facecolor=color, label=name) for name, color in PROVENANCE_COLORS.items()
    ]
    # Legend below the heatmap. -0.09 lands just below the rotated
    # x-tick labels without leaving a wasteful gap (earlier -0.12 was
    # visibly disconnected). subplots_adjust(bottom=0.10) reserves
    # exactly enough vertical space for the two-line legend block.
    ax.legend(
        handles=legend_handles,
        loc="upper center",
        bbox_to_anchor=(0.5, -0.09),
        ncol=3,
        fontsize=13,
        frameon=False,
        title="Feature provenance (all deterministic)",
        title_fontsize=14,
    )
    fig.subplots_adjust(bottom=0.10)

    save_figure(fig, "inclusion_heatmap", output_dir=out_dir, formats=("pdf", "png"))
    plt.close(fig)


def make_clustered_heatmap(enrichment: pd.DataFrame, out_dir: Path) -> None:
    """Hierarchically-clustered heatmap of the same signed effects.

    Both axes are clustered (average linkage on correlation distance);
    features and sources are reordered so blocks with similar inclusion
    patterns sit together. Loses the manually-curated section grouping
    that the un-clustered heatmap has, but surfaces patterns the manual
    order can't (e.g. "GO clusters with HPA's bias", "sonnet is closest
    to UniProt").
    """
    # font_scale=1.0 so per-element fontsizes are read literally from
    # the project min (13) — earlier 0.85 was shrinking everything
    # below the floor.
    setup_plotting_style(font_scale=1.0)
    feature_order = BINARY_FEATURES + CONTINUOUS_FEATURES
    source_order = [name for name, _ in INCLUSION_SOURCES]

    effect = enrichment.pivot(
        index="feature", columns="source", values="effect"
    ).reindex(index=feature_order, columns=source_order)
    qvals = enrichment.pivot(
        index="feature", columns="source", values="q_value"
    ).reindex(index=feature_order, columns=source_order)

    # Same row filter as the unclustered main heatmap (now retired):
    # drop features whose max |effect| across all sources < 0.20.
    # Uninformative rows crowd the dendrogram + slow the linkage step
    # without contributing meaningful clusters.
    max_abs = effect.abs().max(axis=1).fillna(0)
    keep_threshold = max_abs >= 0.20
    n_below_threshold = int((~keep_threshold).sum())
    if n_below_threshold:
        print(
            f"      Clustermap: dropping {n_below_threshold} feature(s) "
            f"with max |effect| < 0.20"
        )

    # NaN handling: scipy's linkage refuses NaNs. Fill with 0 (no
    # effect) for the linkage step only; pass the original (with NaNs)
    # to the heatmap so empty cells stay visually missing.
    effect_for_link = effect.fillna(0.0)

    # Also drop zero-variance rows — features whose effect is ≈ 0
    # across every source. Their pairwise correlation distance is
    # undefined, which crashes scipy.linkage.
    keep_variance = effect_for_link.var(axis=1) > 1e-12

    keep_rows = keep_threshold & keep_variance
    effect_for_link = effect_for_link.loc[keep_rows]
    effect_for_plot = effect.loc[keep_rows]
    feature_order_kept = effect_for_link.index.tolist()

    # Provenance row colors (one cell per row, same palette as the
    # retired main heatmap's left strip). Strip name is "Provenance"
    # so it doesn't collide with the column strip below (both used
    # to be "Source", which was visually confusing).
    row_colors = pd.Series(
        {f: PROVENANCE_COLORS[FEATURE_PROVENANCE[f]] for f in feature_order_kept},
        name="Provenance",
    )
    # Column colors: one distinct color per source, matching the
    # palette used in `make_surfy_topology_coverage` (the per-DB
    # bar chart) so a reader scanning between the heatmap and the
    # bars gets the SAME color for the SAME source. Was: 2-tone
    # M1-DB-teal vs Sonnet-maroon, which obscured per-DB identity.
    col_color_map = {
        "sonnet": "#d87851",  # Claude-orange (BRAND_CLAUDE_ORANGE)
        "uniprot": "#BC3C4C",  # maroon-light
        "go": "#3D6B60",  # teal-mid
        "hpa": "#F4AA28",  # amber-bright
        "surfy": "#8878C8",  # lavender-bright
        "cspa": "#6E1428",  # maroon-dark
    }
    col_colors = pd.Series(
        {name: col_color_map[name] for name, _ in INCLUSION_SOURCES},
        name="Source",
    )

    g = sns.clustermap(
        effect_for_link,
        cmap=DIVERGING_PALETTE,
        center=0.0,
        vmin=-0.6,
        vmax=0.6,
        method="average",
        metric="correlation",
        row_colors=row_colors,
        col_colors=col_colors,
        linewidths=0.4,
        linecolor="white",
        # Narrower canvas (was 14 × 8 → 9 × 8). With 6 columns the
        # 14"-wide heatmap was rendering each column ~2" wide;
        # squeezing to 9" gives ~1.2" per column — thinner data cells
        # AND room on the right for the colorbar without overlap.
        figsize=(9, 8),
        # Colorbar at x=0.93 — clear of the heatmap which now ends
        # around x=0.88 because the narrower canvas forces the
        # clustermap layout to leave the rightmost ~12% as margin.
        # Height 0.55, in the y-middle of the heatmap area.
        cbar_pos=(0.93, 0.18, 0.020, 0.55),
        cbar_kws={"label": "Signed effect [−1, +1]"},
        dendrogram_ratio=(0.10, 0.13),
        # Thicker color strips (was 0.018; now 0.035) so the per-row
        # provenance and per-column source-coloring bands actually
        # read at a glance instead of being hairline annotations.
        colors_ratio=0.035,
        xticklabels=True,
        yticklabels=True,
    )

    # Star annotation on the reordered grid (clustermap.ax_heatmap is
    # the actual data axes, with rows/cols permuted to dendrogram order).
    row_order = g.dendrogram_row.reordered_ind
    col_order = g.dendrogram_col.reordered_ind
    feat_reordered = [feature_order_kept[i] for i in row_order]
    src_reordered = [source_order[i] for i in col_order]
    for ri, feat in enumerate(feat_reordered):
        for ci, src in enumerate(src_reordered):
            star = _star(float(qvals.loc[feat, src]))
            if star and not np.isnan(effect_for_plot.loc[feat, src]):
                g.ax_heatmap.text(
                    ci + 0.5,
                    ri + 0.5,
                    star,
                    ha="center",
                    va="center",
                    fontsize=13,
                    weight="bold",
                    color="black",
                )

    g.ax_heatmap.set_xlabel("Inclusion source")
    g.ax_heatmap.set_ylabel("")
    g.ax_heatmap.tick_params(axis="x", rotation=35)
    for tick in g.ax_heatmap.get_xticklabels():
        tick.set_horizontalalignment("right")

    # Legends for the two color strips, placed below the figure.
    prov_handles = [
        Patch(facecolor=color, label=name) for name, color in PROVENANCE_COLORS.items()
    ]
    # Per-source legend handles, in the same order the topology
    # coverage bars render (sonnet first as reference, then DBs).
    source_handles = [
        Patch(facecolor=col_color_map[k], label=k)
        for k in ("sonnet", "uniprot", "surfy", "cspa", "go", "hpa")
    ]
    # Legends pulled further down (y was 0.02; now −0.08) so they
    # sit well below the x-tick labels of the heatmap with breathing
    # room. subplots_adjust(bottom=0.20) reserves more vertical space
    # than the previous 0.13 to absorb the negative-y legend coords.
    prov_legend = g.fig.legend(
        handles=prov_handles,
        loc="lower left",
        bbox_to_anchor=(0.08, -0.08),
        ncol=2,
        fontsize=13,
        frameon=False,
        title="Row strip — feature provenance",
        title_fontsize=14,
    )
    src_legend = g.fig.legend(
        handles=source_handles,
        loc="lower right",
        bbox_to_anchor=(0.92, -0.08),
        ncol=2,
        fontsize=13,
        frameon=False,
        title="Col strip — inclusion source",
        title_fontsize=14,
    )
    g.fig.subplots_adjust(bottom=0.20)

    # Force matplotlib's tight-bbox calculation to INCLUDE the
    # figure-level legends. The default save_figure helper passes
    # bbox_inches='tight' but the auto-discovered extra-artists
    # list misses figure.legend() output because it isn't attached
    # to an axes — so the legends were getting CLIPPED below the
    # figure boundary on the saved PNG/PDF even though they
    # rendered correctly on screen. Passing them explicitly via
    # bbox_extra_artists is the matplotlib-blessed fix.
    for ext in ("pdf", "png"):
        path = out_dir / f"inclusion_heatmap_clustered.{ext}"
        g.fig.savefig(
            path,
            dpi=600,
            bbox_inches="tight",
            bbox_extra_artists=[prov_legend, src_legend],
        )
        print(f"  Saved: {path}")
    plt.close(g.fig)
