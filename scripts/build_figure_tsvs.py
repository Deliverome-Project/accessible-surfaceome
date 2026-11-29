"""Build per-figure consolidated TSVs from canonical sources.

Each published gist (``data/analysis/figures/gist_map.json``) gets
ONE bundled TSV that carries everything its mirror script needs.
This is the invariant the gist single-TSV pattern enforces — see
``tests/test_gist_single_tsv.py``.

Sources read (idempotent, no LLM, no D1):
  • ``data/eval/triage_benchmark_v1.tsv`` — 147-gene SurfaceBench
  • ``data/processed/triage_bench/mainbench_canonical_v2.tsv`` — per-cell preds + truth + 5 per-DB flags
  • ``data/processed/triage_bench/mainbench_replicates_v2.tsv`` — per-rep is_match + truth
  • ``data/processed/triage_bench/db_optimized_cutoffs.tsv`` — uniprot_optimized / cspa_optimized per UniProt
  • ``data/processed/catalog/whole_proteome_catalog.tsv`` — genome-wide DB-vote table

Outputs (one per non-compliant figure today, written to
``data/processed/figures/<slug>.tsv``):
  • ``benchmark_cost_vs_accuracy.tsv``
  • ``db_correctness_by_class.tsv``
  • ``db_correctness_overall.tsv``
  • ``db_vs_sonnet_whole_proteome.tsv``
  • ``ensemble_vs_best_db_vs_sonnet.tsv``
  • ``deep_dive_final_categories.tsv``

The full set of per-figure TSVs this script writes is the ``BUILDERS`` map
at the bottom; a few gists (``db_cutoff_tradeoff``,
``paywall_bot_block_compare``) bundle a canonical TSV that lives elsewhere
and is not rebuilt here.

Run::

    uv run python scripts/build_figure_tsvs.py [--out data/processed/figures]
"""

from __future__ import annotations

import argparse
import sys
from collections import Counter
from collections.abc import Callable
from pathlib import Path

import pandas as pd

_SCRIPT_DIR = str(Path(__file__).resolve().parent)
if _SCRIPT_DIR not in sys.path:
    sys.path.insert(0, _SCRIPT_DIR)

from _build_figure_tsvs_bench import (  # noqa: E402  # ty: ignore[import-not-found]
    _DB_FLAG_COLS,  # noqa: F401
    POS_LONG_TSV,  # noqa: F401
    _join_optimized_cutoffs,  # noqa: F401
    _join_truth_into_preds,  # noqa: F401
    _join_truth_into_reps,  # noqa: F401
    _optimized_membership,  # noqa: F401
    _stamp_optimized_cutoffs,  # noqa: F401
    _with_verdict_source,  # noqa: F401
    build_bench_topology_vs_universe,
    build_cost_vs_accuracy,
    build_curator_vs_agent_reason,
    build_db_correctness_by_class,
    build_db_correctness_overall,
    build_db_overlap_venn,
    build_db_vs_sonnet_whole_proteome,
    build_ensemble,
    build_positive_control_db_coverage_bars,
    build_topology_coverage_by_source,
    build_zero_db_rescues,
)
from _build_figure_tsvs_deep_dive import (  # noqa: E402  # ty: ignore[import-not-found]
    DD_TIER_ORDER,  # noqa: F401
    _dd_assign_bucket,  # noqa: F401
    _dd_filters,  # noqa: F401
    _dd_passes_canonical,  # noqa: F401
    _dd_passes_cell_type_restricted,  # noqa: F401
    _dd_passes_induced,  # noqa: F401
    _dd_passes_likely,  # noqa: F401
    _dd_tier,
    _dd_v,  # noqa: F401
    _empty_deep_dive_frame,
    build_deep_dive_final_categories,
    build_deep_dive_record_richness,
    build_evidence_corpus_vs_selected,
)
from _build_figure_tsvs_deep_dive_compare import (  # noqa: E402  # ty: ignore[import-not-found]
    build_deep_dive_vs_sonnet_benchmark,
    build_triage_vs_deep_dive_reason,
)

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_OUT = ROOT / "data/processed/figures"

BENCH_TSV = ROOT / "data/eval/triage_benchmark_v1.tsv"
PREDS_TSV = ROOT / "data/processed/triage_bench/mainbench_canonical_v2.tsv"
REPS_TSV = ROOT / "data/processed/triage_bench/mainbench_replicates_v2.tsv"
OPT_CUTOFFS_TSV = ROOT / "data/processed/triage_bench/db_optimized_cutoffs.tsv"
CATALOG_TSV = ROOT / "data/processed/catalog/whole_proteome_catalog.tsv"
FEATURES_TSV = ROOT / "data/analysis/db_vs_sonnet_inclusion/per_protein_features.tsv"
# S9's FULL any-yes-vote universe (1,108 sonnet_only) with genome-wide topology,
# built by scripts/tsv-export/export_s9_full_universe_features.py (UniProt + D1 pulls). The
# S9 builder reads THIS offline so the figure TSV stays reproducible-from-builder
# while the network pulls live in the export. Supersedes the M1-limited FEATURES_TSV
# for S9 (which under-covered the zero-DB Sonnet rescues and lacked their topology).
FEATURES_FULL_TSV = (
    ROOT
    / "data/processed/db_vs_sonnet_inclusion/per_protein_features_topology_full.tsv"
)
SURFACE_METHODS_TSV = ROOT / "data/processed/deep_dive/surface_evidence_methods.tsv"
# Per-gene deep-dive record facets, exported from public D1 by
# scripts/export_deep_dive_figure_source.py. Re-run that after a sweep batch to
# refresh the deep-dive figures. Present only once the sweep has published rows;
# the deep-dive builders below no-op gracefully if it's absent (partial checkout).
DEEP_DIVE_TSV = ROOT / "data/processed/deep_dive/deep_dive_records.tsv"
# Companion triage-verdict source (one row per gene: triage_verdict +
# triage_reason from the genome-wide Sonnet triage run), also exported by
# scripts/export_deep_dive_figure_source.py. The S13 figure joins it against
# the deep-dive export; kept separate so the deep-dive export stays purely
# deep-dive-side.
TRIAGE_VERDICTS_TSV = ROOT / "data/processed/deep_dive/triage_verdicts.tsv"
# Sonnet dual-triage surface universe det-features (one row per Sonnet-flagged
# gene, det features from the genome-wide D1 tables), exported by
# scripts/export_sonnet_universe_det_features.py. S14 unions it in as its fifth
# facet — the full triage-surface pool alongside the deep-dive tiers.
SONNET_DET_TSV = ROOT / "data/processed/deep_dive/sonnet_universe_det_features.tsv"
# Quantitative magnitude behind the S14 boolean det-feature flags (ortholog %
# identity, homomer stoichiometry, top paralog + ECD % id, EC surface-bind site
# count), from the genome-wide D1 tables. Exported by
# scripts/export_det_feature_detail.py; LEFT-joined into both S14 facets by
# gene_symbol so a reader can see the magnitude, not just the yes/no flag.
DET_DETAIL_TSV = ROOT / "data/processed/deep_dive/det_feature_detail.tsv"
# Raw HPA subcellular-location table (one row per imaged gene). Read only for
# WHICH genes HPA imaged: HPA abstains on genes it has no antibody data for,
# so S14 scores HPA over the imaged genes, as the benchmark does
# (scripts/figures/triage_bench_db_barplot.py:_has_hpa_raw).
HPA_RAW_TSV = ROOT / "data/external/hpa_subcellular_location/subcellular_location.tsv"


def _load_sources() -> dict[str, pd.DataFrame]:
    src = {
        "bench": pd.read_csv(BENCH_TSV, sep="\t"),
        "preds": pd.read_csv(PREDS_TSV, sep="\t"),
        "reps": pd.read_csv(REPS_TSV, sep="\t"),
        "opt": pd.read_csv(OPT_CUTOFFS_TSV, sep="\t"),
        "catalog": pd.read_csv(CATALOG_TSV, sep="\t"),
        "features": pd.read_csv(FEATURES_TSV, sep="\t"),
    }
    if DEEP_DIVE_TSV.is_file():
        src["deep_dive"] = pd.read_csv(DEEP_DIVE_TSV, sep="\t")
    if TRIAGE_VERDICTS_TSV.is_file():
        src["triage_verdicts"] = pd.read_csv(TRIAGE_VERDICTS_TSV, sep="\t")
    if SONNET_DET_TSV.is_file():
        src["sonnet_det"] = pd.read_csv(SONNET_DET_TSV, sep="\t")
    if DET_DETAIL_TSV.is_file():
        src["det_detail"] = pd.read_csv(DET_DETAIL_TSV, sep="\t")
    if FEATURES_FULL_TSV.is_file():
        src["features_full"] = pd.read_csv(FEATURES_FULL_TSV, sep="\t")
    if SURFACE_METHODS_TSV.is_file():
        src["surface_methods"] = pd.read_csv(SURFACE_METHODS_TSV, sep="\t")
    if HPA_RAW_TSV.is_file():
        # No usecols: on a checkout without `git lfs pull` this is a pointer
        # stub, which must load as a 1-column frame so the reproducibility
        # test can recognise it and skip rather than error.
        src["hpa_raw"] = pd.read_csv(HPA_RAW_TSV, sep="\t")
    return src


def build_surfaceome_deterministic_features(
    src: dict[str, pd.DataFrame],
) -> pd.DataFrame:
    """Per-gene deterministic features for Supp Fig 15, faceted by the REAL
    deep-dive tier — sourced from the deep-dive RECORDS so every deep-dived
    gene has full coverage.

    This used to join the standalone ``deeptmhmm_human_canonical.tsv``, which
    only covers the M1 candidate universe (~2,359 surface candidates). That left
    topology tier-correlated MISSING (canonical ~83% covered → 'no' ~6%),
    biasing every per-feature fraction on exactly the low/uncertain/no tiers we
    want to break out. Each deep-dived gene carries its OWN DeepTMHMM run in its
    record, so the export (``deep_dive_records.tsv``) now derives the
    deterministic-feature columns from ``deterministic_features`` — full
    coverage, no bias.

    ``group`` is the 5-tier ``_dd_tier`` call (canonical / likely / low /
    uncertain / no); the figure combines uncertain+no onto a single facet.
    ``pending`` (not-yet-deep-dived) genes are excluded by construction — the
    export holds only published records.

    Feature columns (all real per-gene, from the record): ``tm_helix_count``,
    ``protein_length``, ``has_signal_peptide``, ``n_term_extracellular``,
    ``c_term_extracellular``, ``mouse_has_one2one`` / ``cyno_has_one2one`` (has a
    one-to-one ortholog — the record stores Compara orthology ``type`` but not
    its separate high-confidence flag, so this is looser than the old
    ``*_high_confidence`` column and renamed to match), ``schweke_homomer``,
    ``alt_iso_diff_topo``.

    Mirrors ``scripts/surfaceome_deterministic_features.py``
    ``load_data()`` — it reads this bundled single TSV.

    Computed over the completed deep-dive sweep (5,332 genes).
    """
    feature_cols = [
        "tm_helix_count",
        "protein_length",
        "ecd_length_residues",
        "has_signal_peptide",
        "n_term_extracellular",
        "c_term_extracellular",
        "mouse_has_one2one",
        "cyno_has_one2one",
        "schweke_homomer",
        "alt_iso_diff_topo",
        "has_ec_surface_bind_site",
        "has_concerning_paralog",
    ]
    cols = ["gene_symbol", "group", *feature_cols]
    dd = src.get("deep_dive")
    if dd is None or dd.empty:
        return _empty_deep_dive_frame(cols)
    out = pd.DataFrame({"gene_symbol": dd["gene_symbol"].astype(str)})
    out["group"] = [_dd_tier(r) for _, r in dd.iterrows()]
    for c in feature_cols:
        out[c] = pd.to_numeric(dd[c], errors="coerce") if c in dd.columns else pd.NA
    frames = [out[cols]]

    # Fifth facet: the FULL Sonnet dual-triage surface pool (every gene the
    # two-stage Sonnet triage, incl. the four PubMed rescue lanes, called
    # yes/contextual: 4,612 with topology).
    # Its det features come from the genome-wide D1 tables, not the records
    # (those genes are mostly not deep-dived) — same DeepTMHMM/Compara/Schweke
    # computation, ~100% topology coverage. group='sonnet_dual_triage'.
    son = src.get("sonnet_det")
    if son is not None and not son.empty:
        son_out = pd.DataFrame({"gene_symbol": son["gene_symbol"].astype(str)})
        son_out["group"] = (
            son["group"].astype(str) if "group" in son.columns else "sonnet_dual_triage"
        )
        for c in feature_cols:
            son_out[c] = (
                pd.to_numeric(son[c], errors="coerce") if c in son.columns else pd.NA
            )
        frames.append(son_out[cols])

    result = pd.concat(frames, ignore_index=True)

    # Quantitative magnitude behind the boolean flags (ortholog % id, homomer
    # stoichiometry, top paralog + ECD % id, EC surface-bind site count) —
    # left-joined by gene_symbol into BOTH facets from the same D1-sourced
    # det_feature_detail export, so the columns are uniform across tiers +
    # Sonnet. Not plotted; carried for reader analysis of the flags' magnitude.
    detail = src.get("det_detail")
    if detail is not None and not detail.empty:
        result = result.merge(detail, on="gene_symbol", how="left")

    return result.sort_values(["group", "gene_symbol"], kind="stable").reset_index(
        drop=True
    )


# Method categories for the surface-evidence figure and the catalog's
# surface-method filter. The record's ``method_family`` and
# ``method_subclass`` overlap (a cell-surface-capture experiment is filed
# under the biotinylation, glycoproteomics or mass-spec family depending on
# the paper's wording), so the rules are tried in order and the first match
# wins: the subclass decides where it does and the family breaks ties.
# Proximity labeling comes first — it uses biotin chemistry too, but is a
# distinct method readers look for by name. Anything unmatched is "other".
#
# The same ordered table is copied verbatim into the Worker
# (cloudflare/workers/surfaceome_api/src/index.js) and the viewer
# (viewer/lib/deep-dive-fields.ts); tests/test_surface_method_rules_sync.py
# fails if the three copies drift.
SURFACE_METHOD_RULES: list[tuple[str, str, str]] = [
    ("family", "proximity_labeling", "proximity_labeling"),
    ("subclass", "surface_biotinylation", "surface_biotin_pulldown"),
    ("subclass", "cell_surface_capture", "cell_surface_capture_ms"),
    ("subclass", "N_glycoproteomics", "cell_surface_capture_ms"),
    ("family", "glycoproteomics", "cell_surface_capture_ms"),
    ("subclass", "live_cell_flow", "flow_cytometry"),
    ("subclass", "fixed_cell_flow", "flow_cytometry"),
    ("family", "flow_cytometry", "flow_cytometry"),
    ("subclass", "nonpermeabilized_IF", "immunofluorescence"),
    ("subclass", "permeabilized_IF", "immunofluorescence"),
    ("family", "immunofluorescence", "immunofluorescence"),
    ("subclass", "IHC", "immunohistochemistry"),
    ("subclass", "IHC_membranous", "immunohistochemistry"),
    ("family", "immunohistochemistry", "immunohistochemistry"),
    ("family", "functional_surface_assay", "functional_surface_assay"),
]

_SURFACE_METHOD_FAMILY = {
    "functional_surface_assay": "functional",
    "flow_cytometry": "imaging_cytometry",
    "immunofluorescence": "imaging_cytometry",
    "immunohistochemistry": "imaging_cytometry",
    "surface_biotin_pulldown": "labeling_capture",
    "proximity_labeling": "labeling_capture",
    "cell_surface_capture_ms": "labeling_capture",
    "other": "other",
}


def _surface_method(family: str, subclass: str) -> str:
    for field, value, method in SURFACE_METHOD_RULES:
        if (family if field == "family" else subclass) == value:
            return method
    return "other"


def build_surface_evidence_assay_types(src: dict[str, pd.DataFrame]) -> pd.DataFrame:
    """Per-method surface evidence, split into direct and supporting.

    Source is the record's ``surface_evidence.methods`` block: one row per
    experiment, each judged by the methods builder as
    ``direct_surface_accessibility`` (an antibody or probe reached the
    protein from outside an intact cell) or ``supports_surface_localization``
    (places it at the plasma membrane without showing the outside is
    reachable). Rows judged membrane-association, expression-only or weak
    are left out. The evidence grade is graded from the same block, so a gene
    counted as direct here almost always carries a ``direct_*`` grade.

    Restricted to genes in the canonical or likely deep-dive tier — the
    surface calls the catalog presets return. ``low`` is left out: it is
    low or moderate accessibility on weak evidence, i.e. unlikely surface,
    so counting it would mix maybe-surface genes into "what established the
    surface calls". One row per method category:

    * ``genes_direct`` — genes with at least one direct row of this method.
    * ``genes_supporting_only`` — genes with a supporting row of this method
      and no direct one.
    * ``genes_sole_direct`` — genes where this is the ONLY method with a
      direct row: remove it and the gene has no direct surface evidence left.
    * ``pct_sole_direct`` — ``genes_sole_direct / genes_direct``.

    Columns: ``method, family, genes_direct, genes_supporting_only,
    genes_sole_direct, pct_sole_direct, n_surface_genes,
    n_genes_any_direct``.
    """
    cols = [
        "method",
        "family",
        "genes_direct",
        "genes_supporting_only",
        "genes_sole_direct",
        "pct_sole_direct",
        "n_surface_genes",
        "n_genes_any_direct",
    ]
    m = src.get("surface_methods")
    dd = src.get("deep_dive")
    if m is None or m.empty or dd is None or dd.empty:
        return pd.DataFrame(columns=cols)

    surface = {
        str(r["gene_symbol"])
        for _, r in dd.iterrows()
        if _dd_tier(r) in {"canonical", "likely"}
    }
    direct_rel, supports_rel = (
        "direct_surface_accessibility",
        "supports_surface_localization",
    )
    m = m[
        m["gene_symbol"].astype(str).isin(surface)
        & m["accessibility_relevance"].isin([direct_rel, supports_rel])
    ].copy()
    m["method"] = [
        _surface_method(f, s)
        for f, s in zip(m["method_family"], m["method_subclass"], strict=True)
    ]
    m["is_direct"] = m["accessibility_relevance"] == direct_rel

    per_gene = m.groupby(["gene_symbol", "method"])["is_direct"].any().reset_index()
    direct_sets = (
        per_gene[per_gene["is_direct"]].groupby("gene_symbol")["method"].apply(set)
    )
    sole = Counter(next(iter(s)) for s in direct_sets if len(s) == 1)

    rows = []
    for method, grp in per_gene.groupby("method"):
        n_direct = int(grp["is_direct"].sum())
        rows.append(
            {
                "method": method,
                "family": _SURFACE_METHOD_FAMILY[method],
                "genes_direct": n_direct,
                "genes_supporting_only": int((~grp["is_direct"]).sum()),
                "genes_sole_direct": sole.get(method, 0),
                "pct_sole_direct": (
                    round(100.0 * sole.get(method, 0) / n_direct, 2)
                    if n_direct
                    else 0.0
                ),
                "n_surface_genes": len(surface),
                "n_genes_any_direct": len(direct_sets),
            }
        )
    out = pd.DataFrame(rows, columns=cols)
    return out.sort_values("genes_direct", ascending=False).reset_index(drop=True)


BUILDERS: dict[str, Callable[[dict[str, pd.DataFrame]], pd.DataFrame]] = {
    # One builder, two live consumers: Figure 1 is an UpSet over the five
    # native flags, and the Venn of the same five was demoted to a blog
    # figure. The standalone ``db_overlap_venn`` slug was retired along with
    # its generator — it emitted a third byte-identical copy of this table
    # that nothing read.
    "db_overlap_upset": build_db_overlap_venn,
    "blog_db_overlap_venn": build_db_overlap_venn,
    "benchmark_cost_vs_accuracy": build_cost_vs_accuracy,
    "db_correctness_by_class": build_db_correctness_by_class,
    "db_correctness_overall": build_db_correctness_overall,
    "db_vs_sonnet_whole_proteome": build_db_vs_sonnet_whole_proteome,
    "ensemble_vs_best_db_vs_sonnet": build_ensemble,
    "deep_dive_final_categories": build_deep_dive_final_categories,
    "evidence_corpus_vs_selected": build_evidence_corpus_vs_selected,
    "deep_dive_record_richness": build_deep_dive_record_richness,
    "triage_vs_deep_dive_reason": build_triage_vs_deep_dive_reason,
    "deep_dive_vs_sonnet_benchmark": build_deep_dive_vs_sonnet_benchmark,
    "curator_vs_agent_reason": build_curator_vs_agent_reason,
    "zero_db_rescues_by_triage": build_zero_db_rescues,
    "topology_coverage_by_source": build_topology_coverage_by_source,
    "bench_topology_vs_universe": build_bench_topology_vs_universe,
    "positive_control_db_coverage_bars": build_positive_control_db_coverage_bars,
    "surfaceome_deterministic_features": build_surfaceome_deterministic_features,
    "surface_evidence_assay_types": build_surface_evidence_assay_types,
}


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument(
        "--out",
        type=Path,
        default=DEFAULT_OUT,
        help=f"output dir (default: {DEFAULT_OUT.relative_to(ROOT)})",
    )
    args = ap.parse_args()

    args.out.mkdir(parents=True, exist_ok=True)
    print("  loading canonical sources …")
    src = _load_sources()
    for slug, builder in BUILDERS.items():
        df = builder(src)
        out_path = args.out / f"{slug}.tsv"
        df.to_csv(out_path, sep="\t", index=False)
        size_kb = out_path.stat().st_size / 1024
        print(
            f"  wrote {out_path.relative_to(ROOT)}  ({len(df):>5} rows, {size_kb:>6.1f} KB)"
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
