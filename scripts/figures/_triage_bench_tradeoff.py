"""Universe-size computation, canonical drift check, and cutoff-tradeoff
subplot figure for ``triage_bench_db_barplot.py``.
"""

from __future__ import annotations

import csv
import os
import sys
from collections import defaultdict
from pathlib import Path
from typing import Any

import matplotlib.pyplot as plt
import seaborn as sns
from matplotlib.lines import Line2D

from accessible_surfaceome.audit._plotting_config import (
    COLORS,
    save_figure,
    setup_plotting_style,
)

_SCRIPT_DIR = str(Path(__file__).resolve().parent)
if _SCRIPT_DIR not in sys.path:
    sys.path.insert(0, _SCRIPT_DIR)

from _triage_bench_raw_variants import (  # noqa: E402  # ty: ignore[import-not-found]
    CAND_TSV_PATH,
    CSPA_TSV,
    DB_VARIANTS,
    GO_RAW_TSV,
    GROUP_COVERAGE_FN,
    HPA_RAW_TSV,
    ROOT,
    SURFY_TSV,
    UNIPROT_RAW_TSV,
    _VARIANT_GROUP_PALETTE,
    _benchmark_with_universe_join,
    _hpa_pm_flag,
    _hpa_pm_in_tier,
    _inject_raw_source_flags,
    _uniprot_feat_int,
    _uniprot_has_strict_term,
)


def _universe_size_per_variant() -> dict[str, int]:
    """For each DB_VARIANTS entry, compute how many human proteins
    the filter would admit if used as a universe gate."""
    sizes: dict[str, int] = {}

    # UniProt — strict / canonical / TM+signal / permissive ladder.
    n_strict_only = n_canonical = n_perm = n_tm = 0
    with UNIPROT_RAW_TSV.open() as fh:
        for r in csv.DictReader(fh, delimiter="\t"):
            locs = r.get("subcellular_locations") or ""
            parts = set(locs.split("|")) if locs else set()
            strict = _uniprot_has_strict_term(locs)
            topo = _uniprot_feat_int(r, "feature_topo_extracellular_count") > 0
            canonical = strict or topo
            perm = canonical or "Cell membrane" in parts
            tm = (
                _uniprot_feat_int(r, "feature_transmembrane_count") > 0
                or _uniprot_feat_int(r, "feature_signal_count") > 0
                or strict
            )
            if strict:
                n_strict_only += 1
            if canonical:
                n_canonical += 1
            if perm:
                n_perm += 1
            if tm:
                n_tm += 1
    sizes["UniProt strict-only\n(4 subcell terms)"] = n_strict_only
    sizes["UniProt baseline"] = n_canonical
    sizes["UniProt TM-or-signal-or-surface\n(topology proxy)"] = n_tm
    sizes["UniProt permissive\n(incl. plain Cell membrane)"] = n_perm

    # GO — exp+curated / canonical (+sequence) / permissive (+IEA).
    n_go_strict = n_go_base = n_go_perm = 0
    with GO_RAW_TSV.open() as fh:
        for r in csv.DictReader(fh, delimiter="\t"):
            exp_only = int(r.get("has_experimental") or 0) + int(
                r.get("has_curated") or 0
            )
            seq = int(r.get("has_sequence") or 0)
            ele = int(r.get("has_electronic") or 0)
            if exp_only > 0:
                n_go_strict += 1
            if exp_only + seq > 0:
                n_go_base += 1
            if exp_only + seq + ele > 0:
                n_go_perm += 1
    sizes["GO experimental+curated"] = n_go_strict
    sizes["GO baseline"] = n_go_base
    sizes["GO permissive\n(incl. IEA-only)"] = n_go_perm

    # HPA — Enhanced / canonical (E+S+A) / + Uncertain.
    n_hpa_enh = n_hpa = n_hpa_unc = 0
    with HPA_RAW_TSV.open() as fh:
        for r in csv.DictReader(fh, delimiter="\t"):
            in_enh = _hpa_pm_in_tier(r, "Enhanced")
            in_canon = _hpa_pm_flag(r)
            in_unc = in_canon or _hpa_pm_in_tier(r, "Uncertain")
            if in_enh:
                n_hpa_enh += 1
            if in_canon:
                n_hpa += 1
            if in_unc:
                n_hpa_unc += 1
    sizes["HPA Enhanced-only\n(strictest tier)"] = n_hpa_enh
    sizes["HPA baseline"] = n_hpa
    sizes["HPA + Uncertain tier"] = n_hpa_unc

    # SURFY — score>0.9 / >0.7 / >0.5 / canonical.
    n_s = n_s05 = n_s07 = n_s09 = 0
    with SURFY_TSV.open() as fh:
        for r in csv.DictReader(fh, delimiter="\t"):
            if (r.get("surfy_label") or "").strip() == "surface":
                n_s += 1
                try:
                    score = float(r.get("surfy_ml_score") or 0)
                except ValueError:
                    score = 0.0
                if score > 0.5:
                    n_s05 += 1
                if score > 0.7:
                    n_s07 += 1
                if score > 0.9:
                    n_s09 += 1
    sizes["SURFY score>0.9"] = n_s09
    sizes["SURFY score>0.7"] = n_s07
    sizes["SURFY score>0.5"] = n_s05
    sizes["SURFY baseline"] = n_s

    # CSPA — HC-only / canonical / + unspecific.
    n_c_hc = n_c = n_c_uns = 0
    with CSPA_TSV.open() as fh:
        for r in csv.DictReader(fh, delimiter="\t"):
            hc = (r.get("cspa_is_high_confidence") or "").strip() == "1"
            pu = (r.get("cspa_is_putative") or "").strip() == "1"
            un = (r.get("cspa_is_unspecific") or "").strip() == "1"
            if hc:
                n_c_hc += 1
            if hc or pu:
                n_c += 1
            if hc or pu or un:
                n_c_uns += 1
    sizes["CSPA high-conf only"] = n_c_hc
    sizes["CSPA baseline"] = n_c
    sizes["CSPA + unspecific"] = n_c_uns

    # Consensus — ≥1 / ≥2 / ≥3 over candidate_universe.
    n_c1 = n_c2 = n_c3 = 0
    with CAND_TSV_PATH.open() as fh:
        for r in csv.DictReader(fh, delimiter="\t"):
            try:
                n = int(r.get("n_sources_surface") or 0)
            except TypeError, ValueError:
                continue
            if n >= 1:
                n_c1 += 1
            if n >= 2:
                n_c2 += 1
            if n >= 3:
                n_c3 += 1
    sizes["Consensus\n≥1 source (= universe)"] = n_c1
    sizes["Consensus\n≥2 sources"] = n_c2
    sizes["Consensus\n≥3 sources"] = n_c3

    return sizes


# Canonical baselines should reproduce candidate_universe.tsv flag counts
# within a small tolerance.
_CANONICAL_FLAG_COL = {
    "UniProt baseline": "uniprot_surface_flag",
    "GO baseline": "go_surface_flag",
    "HPA baseline": "hpa_surface_flag",
    "SURFY baseline": "surfy_surface_flag",
    "CSPA baseline": "cspa_surface_flag",
}


def _assert_canonical_sizes_match_universe(
    sizes: dict[str, int], tol: float = 0.15
) -> None:
    """Fail loud if a canonical recompute drifts from the universe flag
    count by more than ``tol`` (default 15%)."""
    univ_counts: dict[str, int] = dict.fromkeys(_CANONICAL_FLAG_COL.values(), 0)
    with CAND_TSV_PATH.open() as fh:
        for r in csv.DictReader(fh, delimiter="\t"):
            for col in univ_counts:
                if r.get(col) == "1":
                    univ_counts[col] += 1

    drifts: list[str] = []
    for variant_name, flag_col in _CANONICAL_FLAG_COL.items():
        recomputed = sizes.get(variant_name, 0)
        universe = univ_counts[flag_col]
        if universe == 0:
            continue
        drift = abs(recomputed - universe) / universe
        marker = "OK" if drift <= tol else "DRIFT"
        print(
            f"  [{marker}] {variant_name:<18s}  recompute={recomputed:5d}  "
            f"universe={universe:5d}  drift={drift * 100:.1f}%"
        )
        if drift > tol:
            drifts.append(
                f"{variant_name}: recompute={recomputed}, universe={universe} "
                f"(drift={drift * 100:.1f}% > tol={tol * 100:.0f}%)"
            )
    if drifts:
        raise AssertionError(
            "Canonical filter sizes diverge from candidate_universe.tsv — "
            "the analysis rule has drifted from the loader. Fix:\n  - "
            + "\n  - ".join(drifts)
        )


# Variant labels (long → short) for the cutoff trade-off scatter.
_VARIANT_SHORT_LABEL = {
    "UniProt strict-only\n(4 subcell terms)": "strict-4",
    "UniProt baseline": "canonical",
    "UniProt TM-or-signal-or-surface\n(topology proxy)": "TM+signal",
    "UniProt permissive\n(incl. plain Cell membrane)": "permissive",
    "GO experimental+curated": "exp+curated",
    "GO baseline": "canonical",
    "GO permissive\n(incl. IEA-only)": "+ IEA",
    "HPA Enhanced-only\n(strictest tier)": "Enhanced",
    "HPA baseline": "canonical",
    "HPA + Uncertain tier": "+ Uncertain",
    "SURFY score>0.9": ">0.9",
    "SURFY score>0.7": ">0.7",
    "SURFY score>0.5": ">0.5",
    "SURFY baseline": "canonical",
    "CSPA high-conf only": "HC-only",
    "CSPA baseline": "canonical",
    "CSPA + unspecific": "+ unspecific",
}

# Which variant in each group counts as "canonical" — gets the diamond marker.
_CANONICAL_VARIANT = {
    "UniProt": "UniProt baseline",
    "GO": "GO baseline",
    "HPA": "HPA baseline",
    "SURFY": "SURFY baseline",
    "CSPA": "CSPA baseline",
}

# Recommended-after-trade-off variant per source (star marker).
_RECOMMENDED_VARIANT: dict[str, str | None] = {
    "UniProt": "UniProt TM-or-signal-or-surface\n(topology proxy)",
    "GO": None,
    "HPA": None,
    "SURFY": None,
    "CSPA": "CSPA high-conf only",
}


def _dump_db_cutoff_tradeoff_points(
    points_by_group: dict[str, list[dict[str, Any]]],
) -> None:
    """Write the cutoff-trade-off precomputed points to a flat TSV.

    Path: ``data/processed/triage_bench/db_cutoff_tradeoff_points.tsv``.
    """
    out_tsv = ROOT / "data/processed/triage_bench/db_cutoff_tradeoff_points.tsv"
    out_tsv.parent.mkdir(parents=True, exist_ok=True)
    rows: list[dict[str, Any]] = []
    for group, pts in points_by_group.items():
        for p in pts:
            rows.append(
                {
                    "group": group,
                    "label": p["label"],
                    "size": p["size"],
                    "acc": p["acc"],
                    "pos": p["pos"],
                    "neg": p["neg"],
                    "canonical": int(p["label"] == _CANONICAL_VARIANT.get(group)),
                    "recommended": int(p["label"] == _RECOMMENDED_VARIANT.get(group)),
                }
            )
    with out_tsv.open("w", newline="") as fh:
        w = csv.DictWriter(
            fh,
            fieldnames=[
                "group",
                "label",
                "size",
                "acc",
                "pos",
                "neg",
                "canonical",
                "recommended",
            ],
            delimiter="\t",
        )
        w.writeheader()
        w.writerows(rows)


def make_db_tradeoff_plot(out_dir: Path) -> None:
    """Cutoff-strictness trade-off as five per-source subplots."""
    setup_plotting_style(style="whitegrid", context="notebook", font_scale=1.0)
    rows, bench_symbols = _benchmark_with_universe_join(include_outside_universe=True)
    _inject_raw_source_flags(rows, bench_symbols)

    sizes = _universe_size_per_variant()
    print("Canonical baseline sanity check (raw recompute vs universe flags):")
    _assert_canonical_sizes_match_universe(sizes)

    # Compute accuracy per variant.
    points_by_group: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for name, fn, group in DB_VARIANTS:
        if group == "consensus":
            continue  # consensus isn't a per-source cutoff knob
        cov = GROUP_COVERAGE_FN.get(group, lambda r: True)
        n_correct = n_pos_correct = n_pos_total = n_neg_correct = n_neg_total = 0
        n_scored = 0
        for r in rows:
            if not cov(r):
                continue
            n_scored += 1
            vote = bool(fn(r))
            is_pos = r["ground_truth_verdict"] in {"yes", "contextual"}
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
        points_by_group[group].append(
            {
                "label": name,
                "size": sizes.get(name, 0),
                "acc": n_correct / max(n_scored, 1),
                "pos": n_pos_correct / max(n_pos_total, 1),
                "neg": n_neg_correct / max(n_neg_total, 1),
            }
        )

    # NOTE: db_cutoff_tradeoff_points.tsv is a COMMITTED canonical artifact.
    # Regenerate deliberately by setting DUMP_CUTOFF_POINTS=1, never as a
    # render side effect.
    if os.environ.get("DUMP_CUTOFF_POINTS") == "1":
        _dump_db_cutoff_tradeoff_points(points_by_group)

    group_order = ["UniProt", "GO", "HPA", "SURFY", "CSPA"]
    fig, axes_grid = plt.subplots(2, 3, figsize=(14, 8.5), sharey=True)
    axes = axes_grid.flatten()

    label_layout = {
        "UniProt": [
            ("left", 10, 0),  # strict-4 (far left, label right)
            ("right", -10, -28),  # canonical (cluster; label below-left)
            ("left", 12, 18),  # TM+signal (cluster; label above-right)
            ("left", 12, -22),  # permissive (cluster; label below-right)
        ],
        "GO": [
            ("right", -10, 18),  # exp+curated → label up-left
            ("center", 0, -28),  # canonical → label below-center
            ("left", 10, 18),  # + IEA → label up-right
        ],
        "HPA": [
            ("left", 10, 0),  # Enhanced (far left)
            ("right", -10, 18),  # canonical
            ("left", 10, -22),  # + Uncertain
        ],
        "SURFY": [
            ("left", 10, 0),  # >0.9 (far left)
            ("center", 0, -28),  # >0.7
            ("right", -10, 22),  # >0.5 (near canonical)
            ("left", 12, -22),  # canonical
        ],
        "CSPA": [
            ("center", 0, 22),  # HC-only
            ("center", 0, -28),  # canonical
            ("left", 12, 0),  # + unspecific
        ],
    }

    for gi, group in enumerate(group_order):
        ax = axes[gi]
        pts = sorted(points_by_group[group], key=lambda p: p["size"])
        palette = _VARIANT_GROUP_PALETTE.get(group, ["#666666"])

        ax.plot(
            [p["size"] for p in pts],
            [p["acc"] * 100 for p in pts],
            color=palette[0],
            linewidth=1.6,
            alpha=0.5,
            zorder=2,
        )

        canonical_name = _CANONICAL_VARIANT.get(group)
        recommended_name = _RECOMMENDED_VARIANT.get(group)
        layout = label_layout.get(group, [("center", 0, 18)] * len(pts))

        for idx, p in enumerate(pts):
            color = palette[min(idx, len(palette) - 1)]
            is_canonical = p["label"] == canonical_name
            is_recommended = p["label"] == recommended_name
            if is_recommended:
                marker, msize, edge = "*", 420, "#1c4d2e"
            elif is_canonical:
                marker, msize, edge = "D", 180, "#222222"
            else:
                marker, msize, edge = "o", 110, "white"
            ax.scatter(
                p["size"],
                p["acc"] * 100,
                marker=marker,
                s=msize,
                color=color,
                edgecolor=edge,
                linewidth=1.6,
                zorder=4,
            )

            short = _VARIANT_SHORT_LABEL.get(p["label"], p["label"])
            ha, dx, dy = layout[min(idx, len(layout) - 1)]
            ax.annotate(
                f"{short}\nn={p['size']:,} • +{p['pos'] * 100:.0f}/-{p['neg'] * 100:.0f}",
                xy=(p["size"], p["acc"] * 100),
                xytext=(dx, dy),
                textcoords="offset points",
                ha=ha,
                va="center",
                fontsize=8,
                color=COLORS["dark"],
                bbox={
                    "boxstyle": "round,pad=0.3",
                    "fc": "white",
                    "ec": color,
                    "lw": 0.7,
                    "alpha": 0.94,
                },
            )

        ax.set_xscale("log")
        ax.text(
            0.02,
            0.97,
            group,
            transform=ax.transAxes,
            ha="left",
            va="top",
            fontsize=14,
            fontweight="bold",
            color=palette[0],
        )
        ax.set_ylim(25, 102)
        xs = [p["size"] for p in pts]
        x_lo = max(40, min(xs) / 1.8)
        x_hi = max(xs) * 1.8
        ax.set_xlim(x_lo, x_hi)
        ax.grid(True, which="major", alpha=0.25)
        sns.despine(ax=ax, top=True, right=True)

    # Shared axis labels via the sixth (empty) cell.
    legend_ax = axes[5]
    legend_ax.axis("off")
    legend_handles = [
        Line2D(
            [],
            [],
            marker="o",
            linestyle="",
            color="#8a8a8a",
            markersize=10,
            markeredgecolor="white",
            markeredgewidth=1.4,
            label="Alternative cutoff (not used)",
        ),
        Line2D(
            [],
            [],
            marker="D",
            linestyle="",
            color="#8a8a8a",
            markersize=11,
            markeredgecolor="#222222",
            markeredgewidth=1.4,
            label="Canonical (current merge rule)",
        ),
        Line2D(
            [],
            [],
            marker="*",
            linestyle="",
            color="#8a8a8a",
            markersize=18,
            markeredgecolor="#1c4d2e",
            markeredgewidth=1.4,
            label="Recommended after trade-off audit",
        ),
    ]
    legend_ax.legend(
        handles=legend_handles,
        loc="center",
        fontsize=11,
        frameon=True,
        framealpha=0.95,
        title="Marker shape",
        title_fontsize=12,
    )
    legend_ax.text(
        0.5,
        0.05,
        "Annotation per point: variant • universe size • +pos%/-neg% recall.\n"
        "Per-source missing rule: UniProt/GO/SURFY/CSPA absence → predict 'no'; "
        "HPA absence → abstain.",
        transform=legend_ax.transAxes,
        ha="center",
        va="bottom",
        fontsize=9,
        color=COLORS["neutral"],
    )

    fig.supxlabel(
        "Universe size — proteins this filter would admit "
        "(log scale; lower = stricter)",
        fontsize=11,
        y=0.02,
    )
    fig.supylabel("Accuracy on 147-gene benchmark (%)", fontsize=11, x=0.005)
    plt.tight_layout(rect=(0.015, 0.03, 1.0, 0.985))
    save_figure(
        fig,
        filename="db_cutoff_tradeoff",
        output_dir=str(out_dir),
        formats=["pdf", "png"],
    )
    plt.close(fig)
