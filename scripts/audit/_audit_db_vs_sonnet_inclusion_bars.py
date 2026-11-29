"""Per-source bar and topology-coverage figure renderers for ``audit_db_vs_sonnet_inclusion.py``."""

from __future__ import annotations

import sys
from pathlib import Path

import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
import seaborn as sns

from accessible_surfaceome.audit._plotting_config import (
    save_figure,
    setup_plotting_style,
)

_SCRIPT_DIR = str(Path(__file__).resolve().parent)
if _SCRIPT_DIR not in sys.path:
    sys.path.insert(0, _SCRIPT_DIR)

from _audit_db_vs_sonnet_inclusion_features import (  # noqa: E402  # ty: ignore[import-not-found]
    FIGURES_DIR,
    INCLUSION_SOURCES,
    OUT_DIR,
)
from _audit_db_vs_sonnet_inclusion_heatmaps import (  # noqa: E402  # ty: ignore[import-not-found]
    _star,
)


def make_per_source_bars(enrichment: pd.DataFrame, out_dir: Path) -> None:
    """Per-DB top-feature bar plot vs Sonnet.

    NOT the same enrichment as the heatmap. Each DB panel renders the
    top-12 features by |signed effect| where the effect is
    p(feature | DB-included) - p(feature | Sonnet-included)
    (continuous: Cliff's δ on DB's distribution vs Sonnet's). Sonnet
    itself isn't a panel — it IS the reference.

    Positive bar = feature is over-represented in the DB's call set
    relative to Sonnet's (e.g. CSPA's strong positive on `up_has_glyc`
    reflects CSPA's cell-surface-capture chemistry biasing toward
    glycoproteins more than Sonnet does). Negative bar = under-
    represented relative to Sonnet (e.g. CSPA's negative on `topo_
    gpcr_7tm` reflects the GPCR-glycosylation blind spot).

    Feature pool is the same as the heatmap (BINARY_FEATURES +
    CONTINUOUS_FEATURES). The selection rule within each panel is
    top-12 by |effect| with the q-value star surfaced on the bar tip,
    so a reader's eye lands on the LARGEST and CONFIDENT
    differentiators rather than the full ~50-feature row.
    """
    # font_scale=1.0 (was 0.9) so rcParams-derived tick labels meet
    # project floor 13pt.
    setup_plotting_style(font_scale=1.0)
    # `enrichment` here is the DB-vs-Sonnet table, which omits a
    # Sonnet-vs-Sonnet row by construction — derive the source order
    # from what's actually in the table so the layout stays in sync
    # if INCLUSION_SOURCES ever grows.
    source_order = list(dict.fromkeys(enrichment["source"].tolist()))

    # Pick a GLOBAL top-N feature set, ranked by the spread of effects
    # across DBs+Sonnet on the main (vs-universe) enrichment table —
    # i.e. the features that most strongly differentiate sources.
    # Using the same features in every panel means rows align across
    # panels and the reader can scan a feature horizontally to compare
    # DBs directly. Was: top-12 by |effect| WITHIN each panel — easier
    # for a per-DB story but impossible to compare across panels.
    universe_enrichment = pd.read_csv(OUT_DIR / "inclusion_enrichment.tsv", sep="\t")
    piv = universe_enrichment.pivot(index="feature", columns="source", values="effect")
    discriminator_rank = (piv.max(axis=1) - piv.min(axis=1)).sort_values(
        ascending=False
    )
    # Global top-8 by range. The per-DB-top-2 gate is intentionally
    # gone — verified that today's top-8 already covers every DB's
    # top-2 except CSPA's secondary `up_has_signal`. Skipping the gate
    # keeps the panel symmetric (every DB renders the SAME 8 rows)
    # and lets the topology-coverage figure absorb CSPA's signal-
    # peptide signal via `up_has_signal` being part of its 12-row
    # binary set instead.
    feature_row_order = list(discriminator_rank.head(8).index)

    n_src = len(source_order)
    # 3-column layout so the 5 DBs land 3 + 2 across two rows. Was
    # 2 cols × 3 rows; the extra column ratio gives each panel a
    # squatter aspect that makes the 12-row bar chart less stretched.
    ncols = 3
    nrows = (n_src + ncols - 1) // ncols
    fig, axes = plt.subplots(nrows, ncols, figsize=(16, 4.2 * nrows))
    axes = np.array(axes).reshape(-1)
    for ax, source in zip(axes, source_order):
        sub = (
            enrichment[
                (enrichment["source"] == source)
                & enrichment["feature"].isin(feature_row_order)
                & enrichment["effect"].notna()
            ]
            .set_index("feature")
            .reindex(feature_row_order)
            .reset_index()
        )
        features = sub["feature"].tolist()
        effects = sub["effect"].astype(float).tolist()
        qvals = sub["q_value"].astype(float).tolist()
        y_pos = list(range(len(features)))
        colors = ["#BC3C4C" if v > 0 else "#3D6B60" for v in effects]
        ax.barh(y_pos, effects, color=colors, edgecolor="white")
        ax.set_yticks(y_pos)
        ax.set_yticklabels(features)
        ax.axvline(0, color="black", linewidth=0.8)
        ax.set_xlim(-0.7, 0.7)
        ax.set_xlabel(f"{source}: effect ({source} − Sonnet)")
        sns.despine(ax=ax, top=True, right=True)
        for i, (effect, qval) in enumerate(zip(effects, qvals)):
            star = _star(qval)
            if star:
                xpos = effect + (0.02 if effect > 0 else -0.02)
                ax.text(
                    xpos,
                    i,
                    star,
                    va="center",
                    ha="left" if effect > 0 else "right",
                    fontsize=13,
                    weight="bold",
                )
    for ax in axes[n_src:]:
        ax.axis("off")
    fig.tight_layout()
    save_figure(
        fig, "inclusion_per_source_bars", output_dir=out_dir, formats=("pdf", "png")
    )
    plt.close(fig)


SURFY_FOCUS_FEATURES: list[tuple[str, str]] = [
    # 12 binary features → 4 rows × 3 cols. Dropped from the previous
    # set:
    #   - `up_has_tm` — redundant with single-pass + multi-pass + 7TM
    #     panels (it's just their disjunction).
    #   - `up_multi_pass` — redundant with multi-pass-TM + 7TM (same).
    # Added in their place:
    #   - `up_has_signal` — any UniProt signal peptide annotation.
    #     Independent of TM presence, so distinct from
    #     topo_signal_only_secreted (which requires no TM).
    #   - `deeptm_SP_only` — DeepTMHMM secreted classification.
    #     Pairs visually with deeptm_TM_NO_SP so the reader sees
    #     parallel "no SP, TM only" vs "SP only, no TM" calls.
    # `up_has_extracellular_topo` survives despite being a subset of
    # `up_has_tm` because it requires curator-resolved orientation
    # (UniProt "Topological domain — Extracellular" annotation), which
    # the architecture-class panels don't directly assert.
    # Schweke-predicted homomer remains dropped (no DB filters on it,
    # panel was always flat). The flag still lives in the main heatmap.
    ("topo_gpi_anchored", "GPI-anchored\n(outer leaflet)"),
    ("topo_gpcr_7tm", "7TM GPCR"),
    ("topo_multi_pass_tm", "Multi-pass TM\n(non-GPCR)"),
    ("topo_single_pass_tm", "Single-pass TM\n(Type I/II/III)"),
    ("topo_signal_only_secreted", "Likely secreted\n(SP + no TM + no anchor)"),
    (
        "topo_inner_leaflet_lipidated",
        "Inner-leaflet lipidated\n(prenyl/myristoyl + no TM/SP)",
    ),
    ("topo_no_tm_no_signal", "No TM, no signal\n(peripheral / cytosolic)"),
    # `up_has_extracellular_topo` removed — single-pass and multi-pass
    # TM proteins by definition have extracellular topology, so the
    # signal it carried was already in those architecture panels.
    # `up_has_signal` removed — its signal is split across
    # `topo_signal_only_secreted` (SP only, no TM) and
    # `topo_single_pass_tm` (most Type I receptors carry SP), and it
    # was the lowest-range discriminator of the surviving set.
    ("up_has_glyc", "Glycosylation site\n(UniProt feature)"),
    ("deeptm_TM_NO_SP", "TM without signal peptide\n(DeepTMHMM class)"),
    # `deeptm_SP_only` was here to balance `deeptm_TM_NO_SP` as
    # parallel DeepTMHMM classes — but in this surface-candidate
    # universe almost every DeepTMHMM "SP-only" call is actually a
    # GPI-anchored protein (ACHE, ALPL, BST1, CA4 — the C-terminal
    # GPI signal gets cleaved and replaced by the anchor, so
    # DeepTMHMM sees just the N-terminal SP and no TM). The panel
    # was therefore redundant with the GPI-anchored panel above.
]


def make_surfy_topology_coverage(df: pd.DataFrame, out_dir: Path) -> None:
    """For each topology class, the inclusion rate of every source.

    Answers: "is SURFY mostly catching TM proteins?" Yes — SURFY's
    bars are tall for 7TM-GPCR, multi-pass TM, and single-pass TM,
    short for GPI / signal-only / peripheral. By plotting all sources
    side-by-side the reader can also see which sources over-call
    inner-leaflet proteins (GO + HPA), correctly under-call them
    (UniProt / SURFY / CSPA / Sonnet), and where the surface-DB
    coverage gaps are (e.g. CSPA's GPCR blind spot).
    """
    # font_scale=1.0 (was 0.9) so rcParams-derived tick labels stay
    # at the project floor of 13pt; 0.9 scaled them to 11.7pt below
    # the min. Per-element overrides further down already at 13/14.
    setup_plotting_style(font_scale=1.0)
    # Explicit source order for this panel — Sonnet first as the
    # implicit reference, then the 5 DBs in
    # uniprot / surfy / cspa / go / hpa order so the figure renders
    # the same source-axis as `data/analysis/figures/
    # make_db_correctness_by_class.py`. Colors come from the
    # BRAND_PALETTE used there so a reader scanning back and forth
    # between the two figures gets the SAME color for the SAME source.
    # ``sonnet_only`` = the n=1,042 zero-DB rescue subset — genes
    # Sonnet flagged yes/contextual where NO classical surface DB
    # agreed. Computed inline as (src_sonnet == 1 AND all DB src_*
    # == 0), separate from the regular INCLUSION_SOURCES mapping
    # because its mask is a conjunction across all sources rather
    # than a single column lookup. Sits right after ``sonnet`` so
    # the rescue subset reads as a visible delta off the full Sonnet
    # bar; uses success-green to signal "rescue surfacing the DBs
    # missed" (same hue family as the zero_db_rescues_by_triage
    # figure's YES-bucket palette).
    source_order = ["sonnet", "sonnet_only", "uniprot", "surfy", "cspa", "go", "hpa"]
    source_colors = {
        # Sonnet = Claude-orange (BRAND_CLAUDE_ORANGE = "#d87851") —
        # same color used for Sonnet in
        # data/analysis/figures/make_db_correctness_by_class.py so
        # a reader gets the SAME color for Sonnet across both
        # figures. Earlier teal-dark choice was wrong.
        "sonnet": "#d87851",
        "sonnet_only": "#2E7A55",  # success green — zero-DB rescue subset
        # 5 DB colors, indexed identically to BRAND_PALETTE[0..4] in
        # make_db_correctness_by_class.py (UniProt, GO CC, HPA,
        # SURFY, CSPA — by ORIGINAL palette assignment, not panel
        # order).
        "uniprot": "#BC3C4C",  # maroon-light
        "go": "#3D6B60",  # teal-mid
        "hpa": "#F4AA28",  # amber-bright
        "surfy": "#8878C8",  # lavender-bright
        "cspa": "#6E1428",  # maroon-dark
    }

    n_feat = len(SURFY_FOCUS_FEATURES)
    # 9 features → clean 3×3 grid. Was 4×3 with 12 features; the
    # redundant trim (drop has_signal, has_extracellular_topo,
    # deeptm_SP_only) takes us to 9 which fits a perfect square.
    ncols = 3
    nrows = (n_feat + ncols - 1) // ncols
    fig, axes = plt.subplots(nrows, ncols, figsize=(16, 3.6 * nrows))
    axes = np.array(axes).reshape(-1)

    for ax, (feat_col, pretty) in zip(axes, SURFY_FOCUS_FEATURES):
        # Denominator = the full v3-input universe (= ANY positive
        # vote across uniprot, go, hpa, surfy, cspa, OR sonnet).
        # The bar height for source S on feature F reads:
        #   (# proteins where S-included AND F-positive)
        #   / |universe|  (= 6,650)
        #
        # The v3 universe was BUILT from "any DB yes OR Sonnet
        # yes/contextual", so every member already has at least one
        # positive vote — "% of any yes vote across all sources" is
        # the same as "% of universe". Was: 5,546 = strict-DB union
        # only (the 5-DB-yes intersection of the universe).
        any_yes_size = int(len(df))
        # Walk source_order (the panel order) explicitly — the
        # iteration order has to match `source_order` so the bar
        # rate-list lines up with the color list and the x-tick
        # labels below. Previous version iterated INCLUSION_SOURCES
        # and silently mis-paired bars with colors when the two
        # orders diverged.
        src_col_by_name = dict(INCLUSION_SOURCES)
        # Special mask for ``sonnet_only``: Sonnet positive AND no DB
        # voted yes. Computed once per panel since the mask doesn't
        # depend on the feature column.
        db_src_cols = [
            src_col_by_name[s] for s in ("uniprot", "surfy", "cspa", "go", "hpa")
        ]
        sonnet_only_mask = (df[src_col_by_name["sonnet"]] == 1) & (
            df[db_src_cols].sum(axis=1) == 0
        )
        rates_pct = []
        for src_name in source_order:
            if src_name == "sonnet_only":
                mask = sonnet_only_mask
            else:
                mask = df[src_col_by_name[src_name]] == 1
            feat = pd.to_numeric(df.loc[mask, feat_col], errors="coerce")
            n_pos = int((feat == 1).sum())
            rates_pct.append(100.0 * n_pos / any_yes_size)
        colors = [source_colors[s] for s in source_order]
        ax.bar(range(len(source_order)), rates_pct, color=colors, edgecolor="white")
        # Cohort-average reference line removed — the bars are
        # already comparable to each other within a panel, and the
        # dashed average line was crowding the top of the canvas on
        # high-prevalence features (e.g. up_has_tm where bars hit ~95%
        # and the line sat squashed against the panel ceiling).
        ax.set_xticks(range(len(source_order)))
        ax.set_xticklabels(source_order, rotation=35, ha="right")
        # Y-axis label = denominator. The full v3-input universe
        # (6,650 proteins) is the reference — every universe member
        # has ≥1 yes vote across the 6 sources by construction, so
        # "% of any yes vote" reads cleanly as "% of universe."
        ax.set_ylabel("% of any-yes-vote\nuniverse")
        ax.set_xlabel("")
        ax.text(
            0.0,
            1.04,
            pretty,
            transform=ax.transAxes,
            ha="left",
            va="bottom",
            fontsize=14,
            weight="bold",
        )
        plt.setp(ax.get_yticklabels(), fontsize=13)
        sns.despine(ax=ax, top=True, right=True)
    for ax in axes[n_feat:]:
        ax.axis("off")
    fig.tight_layout()
    # Embed the published reproduction-gist URL into the figure
    # metadata (PNG Source tEXt chunk, PDF Subject info field) so
    # the citation travels with the file across slide decks /
    # blog posts. Reader extracts with `exiftool figure.png | grep
    # Source` or PIL's Image.open(p).info["Source"].
    # Published figure → data/analysis/figures/ (not the audit's
    # OUT_DIR). Convention: only PROMOTED figures live in the
    # figures folder; audit intermediates stay in their analysis
    # subdir.
    save_figure(
        fig,
        "topology_coverage_by_source",
        output_dir=FIGURES_DIR,
        formats=("pdf", "png"),
        gist_url="https://gist.github.com/beccajcarlson/95b0f4cdcaf6a6b91f57539cd1515a25",
    )
    plt.close(fig)
