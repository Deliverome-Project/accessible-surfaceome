"""Curator vs agent ``TriageReason`` agreement on SurfaceBench.

Per-gene comparison of the manual curator's ground-truth ``reason``
against the production triage agent's ``predicted_reason`` (model
``claude-sonnet-4-6``, ``prompt_variant=ncbi``, n=147 genes). Both come
from the per-replicate figure TSV
``data/processed/figures/curator_vs_agent_reason.tsv`` (built by
``scripts/build_figure_tsvs.py`` from ``data/eval/triage_benchmark_v1.tsv``
and ``mainbench_replicates_v2.tsv``); the 3 replicates per gene are
collapsed to one reason here by ``_representative_reason``.
Both reasons are drawn from the same closed 19-value ``TriageReason``
enum — so the diagonal of the matrix is exact-reason agreement, and
the within-bucket / cross-bucket off-diagonals tell different stories:

  * within-bucket reassignments (e.g. agent said ``gpi_anchored`` where
    curator said ``classical_surface_receptor``) — the agent and curator
    agree at the YES level but disagree at the reason level
  * cross-bucket flips (e.g. curator says ``cell_state_induced``
    (contextual), agent says ``cytoplasmic`` (no)) — verdict-level
    disagreement, the cells that matter most

Headline: 129/147 (87.8%) exact reason agreement for Sonnet 4.6 + NCBI
(panel c); the matrix shows which reason classes carry the 18
disagreements. Panels a and b compare the other model × variant
configs.

Run:
    uv run python scripts/figures/curator_vs_agent_reason.py
"""

from __future__ import annotations

import sys
from collections import Counter
from pathlib import Path
from typing import Any, cast

import matplotlib.patches as mpatches
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
import seaborn as sns

from accessible_surfaceome.audit._plotting_config import (
    COLORS,
    SEQUENTIAL_PALETTES,
    save_figure,
    setup_plotting_style,
)

_SCRIPT_DIR = str(Path(__file__).resolve().parent)
if _SCRIPT_DIR not in sys.path:
    sys.path.insert(0, _SCRIPT_DIR)

from _curator_vs_agent_panels import (  # noqa: E402  # ty: ignore[import-not-found]
    _annotate_off_diagonal_genes,
    _bucket,  # noqa: F401
    _draw_panel_a,
    _draw_panel_b,
)

ROOT = Path(__file__).resolve().parents[2]
OUT_DIR = ROOT / "data/analysis/figures"
SLUG = "curator_vs_agent_reason"

# Single committed figure TSV — produced by scripts/build_figure_tsvs.py.
# One row per (gene × model × prompt_variant × replicate) with
# ground_truth_reason + predicted_reason denormalized.
FIGURE_TSV = ROOT / "data/processed/figures/curator_vs_agent_reason.tsv"
PROD_MODEL = "claude-sonnet-4-6"
PROD_VARIANT = "ncbi"

# Display order — yes → contextual → no, matching the existing
# triage_vs_deep_dive_reason supp figure. Reasons absent from this
# audit (e.g. ``stable_complex_partner`` n=1) are still rendered so
# the axes match the rest of the figure family.
REASONS_ORDERED = [
    # YES
    "classical_surface_receptor",
    "multipass_with_exposed_loops",
    "gpi_anchored",
    "extracellular_face_protein",
    "stable_complex_partner",
    # CONTEXTUAL
    "stable_surface_attachment",
    "cell_state_induced",
    "tissue_restricted_surface",
    "lysosomal_exocytosis",
    "dual_localization",
    # NO
    "cytoplasmic",
    "nuclear",
    "mitochondrial_internal",
    "endomembrane_resident",
    "nuclear_envelope",
    "secreted_only",
    "inner_leaflet_anchored",
    "pmhc_only_intracellular",
    "other",
]
BUCKET = {r: "yes" for r in REASONS_ORDERED[:5]}
BUCKET.update({r: "contextual" for r in REASONS_ORDERED[5:10]})
BUCKET.update({r: "no" for r in REASONS_ORDERED[10:]})
BUCKET_COLOR = {"yes": "#2E7A55", "contextual": "#C07830", "no": "#6F5D5A"}
DIAGONAL_HIGHLIGHT = "#BC3C4C"

LABEL_SHORT = {
    "classical_surface_receptor": "single-pass",
    "multipass_with_exposed_loops": "multi-pass",
    "gpi_anchored": "GPI\nanchored",
    "extracellular_face_protein": "extracell. face\n(other YES)",
    "stable_complex_partner": "stable cplx\npartner",
    "stable_surface_attachment": "stable surf\nattachment",
    "cell_state_induced": "cell-state\ninduced",
    "tissue_restricted_surface": "tissue\nrestricted",
    "lysosomal_exocytosis": "lysosomal\nexocytosis",
    "dual_localization": "dual\nlocalization",
    "cytoplasmic": "cytoplasmic",
    "nuclear": "nuclear",
    "mitochondrial_internal": "mito\ninternal",
    "endomembrane_resident": "endomem\nresident",
    "nuclear_envelope": "nuclear\nenvelope",
    "secreted_only": "secreted\nonly",
    "inner_leaflet_anchored": "inner leaflet\nanchored",
    "pmhc_only_intracellular": "pMHC\nonly",
    "other": "other",
}


def _load_data() -> pd.DataFrame:
    """Load the committed figure TSV once; callers slice as needed."""
    return pd.read_csv(FIGURE_TSV, sep="\t", dtype=str)


def _surface_vote(verdict: str) -> bool | None:
    """Map a verdict string to a surface-positive boolean, or None if invalid.
    Mirrors the same function in scripts/tsv-export/export_mainbench_to_tsv.py — yes and
    contextual both count as surface-positive for majority voting, no is
    surface-negative."""
    if verdict in ("yes", "contextual"):
        return True
    if verdict == "no":
        return False
    return None


def _representative_reason(group: pd.DataFrame) -> str:
    """Collapse per-replicate rows to one representative predicted_reason,
    replicating mainbench_canonical_v2's majority-collapse logic exactly:
      1. Map each rep's predicted_verdict through _surface_vote (yes+contextual→True, no→False).
      2. Pick the majority surface-vote side (True/False) via Counter.most_common.
      3. Among reps in the winning side, pick the most-common predicted_verdict
         (Counter.most_common breaks ties by insertion/encounter order).
      4. Among the reps carrying THAT verdict, take the most-common reason.

    Step 4 used to take the *first* such rep in row order and use its reason.
    That was defensible when the reps disagreed on verdict — the earlier steps
    had already done the real work — but it silently degraded to "whatever
    replicate 1 said" in the common case where every rep agrees on the verdict
    and differs only on the reason. Three bench genes hit that and were scored
    on a MINORITY reason: JAK2 (1× cytoplasmic, 2× inner_leaflet_anchored) was
    counted correct, while FN1 and LAMP3 (each 2/3 correct) were counted wrong.
    Taking the mode scores all three on what the cell actually said.

    The mode is taken within the winning verdict, not across all winning-side
    reps, so the reason stays inside the verdict's bucket — a ``yes`` verdict
    can never come back carrying a NO-bucket reason. Counter breaks ties by
    first-encounter order, so a 1-1 split stays deterministic.

    Still diverges from a plain vote-on-reason for cells where the verdict
    majority and the reason mode disagree (ATG9A/haiku/web_ncbi: 1×no +
    1×contextual + 1×yes; surface-vote majority = True, so the ``no`` rep is
    excluded before any reason is counted)."""
    valid = group[group["predicted_verdict"].map(_surface_vote).notna()]
    if valid.empty:
        return group.iloc[0]["predicted_reason"]
    votes: Counter = Counter(valid["predicted_verdict"].map(_surface_vote).tolist())
    win_side = votes.most_common(1)[0][0]
    win_reps = valid[valid["predicted_verdict"].map(_surface_vote) == win_side]
    rep_verdict = Counter(win_reps["predicted_verdict"].tolist()).most_common(1)[0][0]
    same_verdict = win_reps[win_reps["predicted_verdict"] == rep_verdict]
    return Counter(same_verdict["predicted_reason"].tolist()).most_common(1)[0][0]


def _load_curator_reasons(data: pd.DataFrame) -> dict[str, str]:
    """One ground_truth_reason per gene (same value on every row for a gene)."""
    return (
        data.drop_duplicates("gene_symbol")
        .set_index("gene_symbol")["ground_truth_reason"]
        .to_dict()
    )


def _build_matrix(
    data: pd.DataFrame,
) -> tuple[np.ndarray, int, int, dict[tuple[int, int], list[str]]]:
    """Build the (curator_reason × agent_reason) count matrix AND
    a {(i, j): [gene, gene, ...]} index of which specific bench
    genes fell into each off-diagonal cell. Off-diagonal cells are
    the disagreements worth surfacing by name on the figure;
    diagonal cells often have 10+ genes and stay count-only."""
    sub = data[(data["model"] == PROD_MODEL) & (data["prompt_variant"] == PROD_VARIANT)]
    per_gene = (
        sub.groupby("gene_symbol")
        .apply(
            lambda g: pd.Series(
                {
                    "ground_truth_reason": g["ground_truth_reason"].iloc[0],
                    "predicted_reason": _representative_reason(g),
                }
            ),
            include_groups=False,
        )
        .dropna()
    )
    n = len(REASONS_ORDERED)
    m = np.zeros((n, n), dtype=int)
    cell_genes: dict[tuple[int, int], list[str]] = {}
    n_joined = 0
    n_match = 0
    idx_of = {r: i for i, r in enumerate(REASONS_ORDERED)}
    for gene, row in per_gene.iterrows():
        c_reason, a_reason = row["ground_truth_reason"], row["predicted_reason"]
        if c_reason not in idx_of or a_reason not in idx_of:
            continue
        i, j = idx_of[c_reason], idx_of[a_reason]
        m[i, j] += 1
        cell_genes.setdefault((i, j), []).append(str(gene))
        n_joined += 1
        if c_reason == a_reason:
            n_match += 1
    # Sort gene lists alphabetically for deterministic off-diagonal labels
    # regardless of iteration order (TSV gene order vs benchmark-TSV order).
    cell_genes = {k: sorted(v) for k, v in cell_genes.items()}
    return m, n_joined, n_match, cell_genes


def _bucket_boundaries() -> list[int]:
    bounds: list[int] = []
    prev = None
    for i, r in enumerate(REASONS_ORDERED):
        b = BUCKET[r]
        if prev is not None and b != prev:
            bounds.append(i)
        prev = b
    return bounds


# Panel-a configs — every (model, variant) cell available on
# mainbench. 10 total: Haiku×4 + Sonnet×4 + Opus×2.
CONFIGS_A = [
    ("claude-haiku-4-5", "naive", "Haiku 4.5 (naive)"),
    ("claude-haiku-4-5", "ncbi", "Haiku 4.5 (NCBI)"),
    ("claude-haiku-4-5", "pubmed_ncbi", "Haiku 4.5 (PubMed)"),
    ("claude-haiku-4-5", "web_ncbi", "Haiku 4.5 (web)"),
    ("claude-sonnet-4-6", "naive", "Sonnet 4.6 (naive)"),
    ("claude-sonnet-4-6", "ncbi", "Sonnet 4.6 (NCBI)"),
    ("claude-sonnet-4-6", "pubmed_ncbi", "Sonnet 4.6 (PubMed)"),
    ("claude-sonnet-4-6", "web_ncbi", "Sonnet 4.6 (web)"),
    ("claude-opus-4-8", "naive", "Opus 4.8 (naive)"),
    ("claude-opus-4-8", "ncbi", "Opus 4.8 (NCBI)"),
]
# Panel-b configs — 2 Sonnet variants + best Haiku + best Opus.
# Best Haiku = web_ncbi (76.2% exact reason; verified by inspecting all 4
# Haiku variants). Best Opus = ncbi (only naive + ncbi available for
# Opus).
CONFIGS_B = [
    ("claude-haiku-4-5", "web_ncbi", "Haiku 4.5 (web — best)"),
    ("claude-sonnet-4-6", "ncbi", "Sonnet 4.6 (NCBI)"),
    ("claude-sonnet-4-6", "pubmed_ncbi", "Sonnet 4.6 (PubMed)"),
    ("claude-opus-4-8", "ncbi", "Opus 4.8 (NCBI)"),
]


def _all_preds(data: pd.DataFrame) -> dict[tuple[str, str], dict[str, str]]:
    """One representative predicted_reason per (model, variant, gene) using
    the majority-verdict collapse rule. Mirrors what mainbench_canonical_v2
    stored as its ``predicted_reason``."""
    needed_models = {m for (m, v, _) in CONFIGS_A} | {m for (m, v, _) in CONFIGS_B}
    needed_variants = {v for (m, v, _) in CONFIGS_A} | {v for (m, v, _) in CONFIGS_B}
    needed = {(m, v) for (m, v, _) in CONFIGS_A} | {(m, v) for (m, v, _) in CONFIGS_B}
    sub = data[
        data["model"].isin(needed_models) & data["prompt_variant"].isin(needed_variants)
    ]
    out: dict[tuple[str, str], dict[str, str]] = {k: {} for k in needed}
    for (mod, var), grp in sub.groupby(["model", "prompt_variant"]):
        key = (str(mod), str(var))
        if key not in out:
            continue
        for gene, g in grp.groupby("gene_symbol"):
            out[key][str(gene)] = _representative_reason(g)
    return out


def _all_rep_preds(data: pd.DataFrame) -> dict[tuple[str, str, int], dict[str, str]]:
    """Per-replicate predictions: {(model, variant, replicate): {gene:
    predicted_reason}}. Drives the per-bar replicate dots + SEM error
    bars in panel a. Missing-cell guard in _draw_grouped yields fewer dots."""
    needed_models = {m for (m, v, _) in CONFIGS_A}
    needed_variants = {v for (m, v, _) in CONFIGS_A}
    needed = {(m, v) for (m, v, _) in CONFIGS_A}
    sub = data[
        data["model"].isin(needed_models) & data["prompt_variant"].isin(needed_variants)
    ]
    out: dict[tuple[str, str, int], dict[str, str]] = {}
    for _, r in sub.iterrows():
        key = (r["model"], r["prompt_variant"])
        if key not in needed:
            continue
        rep = int(r["replicate"])
        out.setdefault((*key, rep), {})[r["gene_symbol"]] = r["predicted_reason"]
    return out


# Brand-family ramps come from the project's plotting config
# (SEQUENTIAL_PALETTES[hue], deep → light). For 4 prompt variants
# (naive → ncbi → pubmed_ncbi → web_ncbi) we walk indices [4,3,2,1]
# (light → dark, skipping the very-darkest [0] and very-lightest [5]
# so contrast stays even across model groups). Opus has only 2
# variants → indices [3,2].
_HAIKU_RAMP = [SEQUENTIAL_PALETTES["amber"][i] for i in (4, 3, 2, 1)]
_SONNET_RAMP = [SEQUENTIAL_PALETTES["teal"][i] for i in (4, 3, 2, 1)]
_OPUS_RAMP = [SEQUENTIAL_PALETTES["lavender"][i] for i in (3, 2)]


def _config_color_for(model: str, variant: str, panel: str = "a") -> str:
    """Brand-family color per config: Haiku → amber ramp, Sonnet →
    teal ramp, Opus → lavender ramp — all from
    ``_plotting_config.SEQUENTIAL_PALETTES``. Each variant gets a
    darker step within its model family (naive → ncbi → pubmed → web)."""
    if model == "claude-haiku-4-5":
        idx = {"naive": 0, "ncbi": 1, "pubmed_ncbi": 2, "web_ncbi": 3}.get(variant, 1)
        return _HAIKU_RAMP[idx]
    if model == "claude-sonnet-4-6":
        idx = {"naive": 0, "ncbi": 1, "pubmed_ncbi": 2, "web_ncbi": 3}.get(variant, 1)
        return _SONNET_RAMP[idx]
    if model == "claude-opus-4-8":
        idx = {"naive": 0, "ncbi": 1}.get(variant, 1)
        return _OPUS_RAMP[idx]
    return COLORS["neutral"]


def make_plot() -> tuple[plt.Figure, list[plt.Axes]]:
    """3-subplot composite:
      (a) per-bucket strict accuracy across the 4 frontier configs
      (b) per-reason accuracy across the same 4 configs
      (c) the Sonnet/ncbi curator×agent confusion matrix (existing).

    Bucket-strict means: predicted reason's bucket must equal curator
    reason's bucket — no soft-credit for yes→contextual matches.
    """
    setup_plotting_style(style="whitegrid", context="notebook", font_scale=1.0)
    plt.rcParams.update(
        {
            "font.size": 18,
            "axes.labelsize": 20,
            "axes.titlesize": 0,
            "xtick.labelsize": 18,
            "ytick.labelsize": 18,
            "legend.fontsize": 18,
        }
    )
    data = _load_data()
    m, _n_joined, _n_match, cell_genes = _build_matrix(data)
    n = m.shape[0]
    curator = _load_curator_reasons(data)
    all_preds = _all_preds(data)
    rep_preds = _all_rep_preds(data)

    # 3-row layout: (a) bucket-strict accuracy, (b) per-reason
    # accuracy, (c) Sonnet/ncbi confusion matrix. Each row is its own
    # full-width axes so the per-bucket and per-reason bar groups have
    # room to breathe.
    fig = plt.figure(figsize=(18, 28))
    # Nested gridspec: outer separates the (a+b) cluster from c so we
    # can tune the a↔b and b↔c gaps independently. b↔c (outer hspace)
    # is kept tight so panel c sits close under panel b rather than
    # floating with a wide band of whitespace above it.
    outer = fig.add_gridspec(nrows=2, ncols=1, height_ratios=[1.7, 2.1], hspace=0.42)
    top = outer[0].subgridspec(nrows=2, ncols=1, height_ratios=[0.7, 1.0], hspace=0.55)
    ax_bucket = fig.add_subplot(top[0])
    ax_perreason = fig.add_subplot(top[1])
    ax_matrix = fig.add_subplot(outer[1])

    _draw_panel_a(
        ax_bucket, curator, all_preds, rep_preds, CONFIGS_A, _config_color_for
    )
    _draw_panel_b(
        fig,
        ax_perreason,
        curator,
        all_preds,
        CONFIGS_B,
        _config_color_for,
        REASONS_ORDERED,
        LABEL_SHORT,
        BUCKET_COLOR,
    )

    # ─────── (c) confusion matrix (Sonnet/ncbi) ───────
    ax = ax_matrix
    cmap = sns.light_palette("#3D6B60", as_cmap=True)
    sns.heatmap(
        m,
        ax=ax,
        cmap=cmap,
        square=False,
        linewidths=0.5,
        linecolor="#FFFFFF",
        annot=True,
        fmt="d",
        annot_kws={"fontsize": 17, "color": "#1F1718"},
        cbar_kws={"label": "genes", "shrink": 0.55, "pad": 0.02, "aspect": 25},
        # X-tick labels go to single-line (no internal "\n") since
        # we're rotating them to 40° below — wrapped + rotated reads
        # as a stair-step and overlaps with cells.
        xticklabels=[LABEL_SHORT[r].replace("\n", " ") for r in REASONS_ORDERED],
        yticklabels=[LABEL_SHORT[r] for r in REASONS_ORDERED],
    )
    # Hide zero cells so the eye lands on real agreement / disagreement.
    for txt in ax.texts:
        if txt.get_text() == "0":
            txt.set_text("")

    for tick, reason in zip(ax.get_xticklabels(), REASONS_ORDERED, strict=True):
        tick.set_color(BUCKET_COLOR[BUCKET[reason]])
        tick.set_fontweight("semibold")
    for tick, reason in zip(ax.get_yticklabels(), REASONS_ORDERED, strict=True):
        tick.set_color(BUCKET_COLOR[BUCKET[reason]])
        tick.set_fontweight("semibold")
        tick.set_fontsize(17)  # two-line labels must fit one row
        tick.set_linespacing(1.0)
    # X labels at 40° (slanted) so the wider single-line strings
    # don't collide with each other at column boundaries. Align
    # right-anchored so the rotation pivots on the tick line.
    for tick in ax.get_xticklabels():
        tick.set_rotation(40)
        tick.set_horizontalalignment("right")
        tick.set_rotation_mode("anchor")
    ax.tick_params(axis="x", pad=4)
    ax.tick_params(axis="y", rotation=0, pad=4)

    for b in _bucket_boundaries():
        ax.axhline(b, color="#1F1718", lw=2.0, alpha=0.85)
        ax.axvline(b, color="#1F1718", lw=2.0, alpha=0.85)

    for i in range(n):
        rect = mpatches.Rectangle(
            (i, i),
            1,
            1,
            fill=False,
            edgecolor=DIAGONAL_HIGHLIGHT,
            lw=2.5,
            zorder=10,
        )
        ax.add_patch(rect)

    _annotate_off_diagonal_genes(ax, cell_genes)

    ax.set_xlabel("Agent predicted_reason  (Sonnet 4.6 + NCBI)", labelpad=12)
    ax.set_ylabel("Curator\nground_truth_reason", labelpad=12)
    ax.text(
        -0.04,
        1.02,
        "c",
        transform=ax.transAxes,
        fontsize=27,
        fontweight=800,
        va="bottom",
    )

    handles = [
        mpatches.Patch(
            facecolor=BUCKET_COLOR[b], edgecolor="none", label=f"{b}-bucket reasons"
        )
        for b in ("yes", "contextual", "no")
    ]
    handles.append(
        mpatches.Patch(
            facecolor="none",
            edgecolor=DIAGONAL_HIGHLIGHT,
            lw=2.5,
            label="diagonal (reason agrees)",
        )
    )
    # Under the x-axis label, measured after layout.
    fig.canvas.draw()
    renderer = cast(Any, fig.canvas).get_renderer()
    xlab_bbox = ax.get_tightbbox(renderer)
    assert xlab_bbox is not None
    leg_y = ax.transAxes.inverted().transform((0, xlab_bbox.y0))[1] - 0.01
    ax.legend(
        handles=handles,
        loc="upper center",
        bbox_to_anchor=(0.5, leg_y),
        ncols=4,
        frameon=False,
        fontsize=18,
    )

    sns.despine(ax=ax, top=False, right=False, left=False, bottom=False)
    return fig, [ax_bucket, ax_perreason, ax_matrix]


def main() -> None:
    fig, _ = make_plot()
    save_figure(fig, SLUG, output_dir=OUT_DIR, formats=("pdf", "png"))


if __name__ == "__main__":
    main()
