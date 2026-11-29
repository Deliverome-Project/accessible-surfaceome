"""Benchmark, catalog, topology, and DB-overlap figure TSV builders.

Sibling helper module for ``scripts/build_figure_tsvs.py``.
"""

from __future__ import annotations

from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
POS_LONG_TSV = ROOT / "data/processed/positive_controls/positive_control_long.tsv"

_DB_FLAG_COLS = [
    "uniprot_surface_flag",
    "go_surface_flag",
    "hpa_surface_flag",
    "surfy_surface_flag",
    "cspa_surface_flag",
]


def _optimized_membership(
    df: pd.DataFrame, opt: pd.DataFrame, acc_col: str
) -> pd.DataFrame:
    """Return a copy of ``df`` with optimized-cutoff DB membership +
    ``n_sources_optimized`` (the 5-DB vote under the SurfaceBench-tuned
    cutoffs: UniProt and CSPA use their recalibrated rule; GO CC, HPA,
    and SURFY use their unchanged ``*_surface_flag``). This is the
    downstream-canonical DB membership the accuracy figures already use;
    F3 (zero-DB rescues) and S9 (per-source coverage) join it so they
    stop using the pre-recalibration initial flags."""
    out = df.copy()
    uniprot_opt = set(opt.loc[opt["uniprot_optimized"] == 1, "accession"].astype(str))
    cspa_opt = set(opt.loc[opt["cspa_optimized"] == 1, "accession"].astype(str))
    acc = out[acc_col].astype(str)
    out["uniprot_optimized"] = acc.isin(uniprot_opt).astype(int)
    out["cspa_optimized"] = acc.isin(cspa_opt).astype(int)
    return out


def _join_truth_into_preds(preds: pd.DataFrame, bench: pd.DataFrame) -> pd.DataFrame:
    """Denormalize ground_truth_verdict onto preds. The canonical
    mainbench_canonical_v2 already has this per CLAUDE.md — we
    no-op when the column is already there."""
    out = preds.copy()
    if "ground_truth_verdict" not in out.columns:
        truth = bench.set_index("gene_symbol")["ground_truth_verdict"]
        out["ground_truth_verdict"] = out["gene_symbol"].map(truth)
    return out


def _stamp_optimized_cutoffs(df: pd.DataFrame, opt: pd.DataFrame) -> pd.DataFrame:
    """Add uniprot/cspa optimized-cutoff flags, keyed on uniprot_acc.

    POSITIVE LIST: an accession absent from ``opt`` is 0 for both, never a
    fallback to the native flag — the tightened CSPA rule exists to drop
    exactly those members.
    """
    out = df.copy()
    acc = out["uniprot_acc"].astype(str)
    for col in ("uniprot_optimized", "cspa_optimized"):
        positives = set(opt.loc[opt[col] == 1, "accession"].astype(str))
        out[col] = acc.isin(positives).astype(int)
    return out


def _join_truth_into_reps(reps: pd.DataFrame, bench: pd.DataFrame) -> pd.DataFrame:
    out = reps.copy()
    if "ground_truth_verdict" not in out.columns:
        truth = bench.set_index("gene_symbol")["ground_truth_verdict"]
        out["ground_truth_verdict"] = out["gene_symbol"].map(truth)
    # has_deep_dive rides in from mainbench_replicates_v2 but is not a
    # reanalysis dimension for any benchmark accuracy/cost figure (those are
    # about triage calls, not deep-dive coverage), and no figure script reads
    # it — drop it so the four bench figure TSVs stay lean.
    out = out.drop(columns=["has_deep_dive"], errors="ignore")
    return out


def _join_optimized_cutoffs(catalog: pd.DataFrame, opt: pd.DataFrame) -> pd.DataFrame:
    """Denormalize the two ``*_optimized`` flags from db_optimized_cutoffs
    onto each candidate row, keyed on uniprot_acc/accession. Genes
    outside the optimized-cutoff set get 0 for both flags."""
    out = catalog.copy()
    uniprot_opt = set(opt.loc[opt["uniprot_optimized"] == 1, "accession"].astype(str))
    cspa_opt = set(opt.loc[opt["cspa_optimized"] == 1, "accession"].astype(str))
    out["uniprot_optimized"] = (
        out["uniprot_acc"].astype(str).isin(uniprot_opt).astype(int)
    )
    out["cspa_optimized"] = out["uniprot_acc"].astype(str).isin(cspa_opt).astype(int)
    # Drop internal-only columns that leaked through from the catalog —
    # `universe_version` is provenance bookkeeping, not figure-input data.
    out = out.drop(columns=["universe_version"], errors="ignore")
    return out


def _with_verdict_source(df: pd.DataFrame, catalog: pd.DataFrame) -> pd.DataFrame:
    """Join the catalog's ``verdict_source`` / ``rescue_run`` onto ``df`` by
    ``hgnc_id``. The catalog's only repeated keys are the blank-HGNC
    mitochondrial genes, dropped here so a NaN key can never match."""
    tag = (
        catalog[["hgnc_id", "verdict_source", "rescue_run"]]
        .dropna(subset=["hgnc_id"])
        .drop_duplicates("hgnc_id")
    )
    out = df.drop(columns=["verdict_source", "rescue_run"], errors="ignore").merge(
        tag, on="hgnc_id", how="left", validate="many_to_one"
    )
    assert len(out) == len(df), "verdict_source join changed the row count"
    return out


def build_cost_vs_accuracy(src: dict[str, pd.DataFrame]) -> pd.DataFrame:
    """One row per (gene, model, prompt_variant, replicate). Carries
    tokens (per-rep, may be aggregated across reps depending on upstream)
    + ground_truth_verdict + is_match. The figure plots cost vs accuracy
    per (model, variant) cell — accuracy = mean(is_match), cost =
    aggregate(tokens). All columns it needs live on mainbench_replicates_v2
    once truth is denormalized in."""
    return _join_truth_into_reps(src["reps"], src["bench"])


def build_db_correctness_by_class(src: dict[str, pd.DataFrame]) -> pd.DataFrame:
    """One row per (gene, model, prompt_variant, replicate) on the bench.
    Carries truth + 5 per-DB flags + uniprot/cspa optimized-cutoff flags +
    is_match. The figure: per-bucket accuracy of Sonnet/ncbi vs the 5 DBs.

    We start from mainbench_replicates_v2 (per-rep), join in optimized
    cutoffs by uniprot_acc."""
    return _stamp_optimized_cutoffs(
        _join_truth_into_reps(src["reps"], src["bench"]), src["opt"]
    )


def build_db_correctness_overall(src: dict[str, pd.DataFrame]) -> pd.DataFrame:
    """Same shape as by_class but the figure only needs the overall
    accuracy, no per-bucket breakdown. Same TSV works.

    Carries the optimized-cutoff flags even though this figure plots model
    accuracy from ``is_match`` and never reads a DB column. Its sibling
    by_class does score the DBs, and both ship their TSV as a bundled gist —
    a reanalyst picking this one up would otherwise get the native flags and
    silently reproduce a different comparison than the paper's."""
    return _stamp_optimized_cutoffs(
        _join_truth_into_reps(src["reps"], src["bench"]), src["opt"]
    )


def build_db_vs_sonnet_whole_proteome(src: dict[str, pd.DataFrame]) -> pd.DataFrame:
    """Genome-wide DB-vote + Sonnet-vote table. The catalog already has
    the per-DB flags + sonnet_verdict denormalized; we just join in the
    two optimized-cutoff columns."""
    return _join_optimized_cutoffs(src["catalog"], src["opt"])


def build_zero_db_rescues(src: dict[str, pd.DataFrame]) -> pd.DataFrame:
    """Figure 3 — zero-DB rescues, defined under the OPTIMIZED cutoffs
    (consistent with the accuracy figures). Per genome-wide gene: the
    Sonnet verdict + reason, the 5 per-DB flags with UniProt/CSPA on
    their recalibrated rule, and ``n_sources_optimized`` so the figure
    selects the zero-DB slice as ``n_sources_optimized == 0`` rather
    than the pre-recalibration ``n_sources_surface == 0``."""
    df = _optimized_membership(src["catalog"], src["opt"], "uniprot_acc")
    # n_sources_optimized = the 5-DB vote under optimized cutoffs:
    # UniProt + CSPA recalibrated, GO/HPA/SURFY unchanged surface_flag.
    df["n_sources_optimized"] = (
        df["uniprot_optimized"].fillna(0).astype(int)
        + df["cspa_optimized"].fillna(0).astype(int)
        + df["go_surface_flag"].fillna(0).astype(int)
        + df["hpa_surface_flag"].fillna(0).astype(int)
        + df["surfy_surface_flag"].fillna(0).astype(int)
    )
    return df.drop(columns=["universe_version"], errors="ignore")


def build_topology_coverage_by_source(src: dict[str, pd.DataFrame]) -> pd.DataFrame:
    """Supp S9 — per-source topology coverage under the OPTIMIZED cutoffs.
    Starts from the per-protein-features table (topology classes + the
    initial ``src_*`` source flags) and joins UniProt/CSPA optimized
    membership so the figure renders UniProt and CSPA at their
    recalibrated cutoffs (GO/HPA/SURFY/Sonnet unchanged). Also carries
    ``n_sources_optimized`` so the Sonnet-only (zero-DB) subset is
    defined against the optimized DB vote, matching Figure 3.

    Also carries ``verdict_source`` (``ncbi`` = the first-pass triage on the
    NCBI gene summary, no literature; ``pubmed_rescue`` = called yes /
    contextual only by a PubMed rescue lane) and ``rescue_run`` (which lane),
    joined from the catalog on ``hgnc_id``, so S9 can split the Sonnet-only
    row into its no-literature and PubMed-rescue halves the way Figure 3 does."""
    # Prefer the FULL any-yes-vote universe (1,108 sonnet_only, genome-wide
    # topology) from scripts/tsv-export/export_s9_full_universe_features.py — it already
    # carries the src_* flags, optimized cutoffs, n_sources_optimized, and the
    # 9 topology features on full coverage (fixing the M1-limited undercount
    # and the topology-missing empty Sonnet-only row). Fall back to the
    # legacy per_protein_features path only if the full export isn't present.
    full = src.get("features_full")
    if full is not None and not full.empty:
        return _with_verdict_source(full, src["catalog"])
    feat = _optimized_membership(src["features"], src["opt"], "uniprot_accession")
    # GO/HPA/SURFY keep their initial src flags (not recalibrated).
    feat["n_sources_optimized"] = (
        feat["uniprot_optimized"].fillna(0).astype(int)
        + feat["cspa_optimized"].fillna(0).astype(int)
        + feat["src_go"].fillna(0).astype(int)
        + feat["src_hpa"].fillna(0).astype(int)
        + feat["src_surfy"].fillna(0).astype(int)
    )
    return _with_verdict_source(feat, src["catalog"])


def build_bench_topology_vs_universe(src: dict[str, pd.DataFrame]) -> pd.DataFrame:
    """bench_topology_vs_universe — topology composition of the SurfaceBench
    benchmark vs the Sonnet 2-tier yes/contextual universe. The TSV is the UNION
    of the two cohorts with ``in_universe`` + ``is_bench`` flags so the figure
    plots each cohort's per-class topology:
      • universe (in_universe=True) — sonnet/pubmed yes/contextual (~4,426).
      • bench    (is_bench=True)    — the benchmark's GROUND-TRUTH yes/contextual
        genes (99), keyed by ``ground_truth_verdict`` — NOT conditioned on
        Sonnet's call. The 3 ground-truth-yc genes Sonnet miscalled (C3, SRC,
        TGOLN2) sit outside the universe but stay in the bench cohort, so they
        ride the union. (The old "bench acc in universe" tag both dropped these
        3 and let Sonnet false-positives on ground-truth-no genes leak in.)
    NOT cutoff-dependent — scores no DB membership."""
    yc = {"yes", "contextual"}
    # Prefer the FULL any-yes-vote export, same as S9 does. ``features``
    # carries only sonnet_verdict + pubmed_verdict — the canonical run and
    # the FIRST rescue lane — so its universe froze at 4,426 and misses
    # every gene the later lanes rescued. ``features_full``'s src_sonnet
    # is rebuilt from the catalog each time it is exported, so it tracks
    # all lanes. Fall back to the two-column form only if the full export
    # is absent (partial checkout).
    full = src.get("features_full")
    if full is not None and "src_sonnet" in full.columns:
        feat = full
        in_universe = feat["src_sonnet"].fillna(0).astype(int) == 1
    else:
        feat = src["features"]
        in_universe = feat["sonnet_verdict"].isin(yc) | feat["pubmed_verdict"].isin(yc)
    bench = src["bench"]
    gt_col = (
        "ground_truth_verdict" if "ground_truth_verdict" in bench.columns else "verdict"
    )
    bench_yc = set(
        bench.loc[
            bench[gt_col].astype(str).str.strip().str.lower().isin(yc), "uniprot_acc"
        ]
        .dropna()
        .astype(str)
    )
    is_bench = feat["uniprot_accession"].astype(str).isin(bench_yc)
    mask = in_universe | is_bench
    keep = feat[mask]
    feature_cols = [
        "topo_gpi_anchored",
        "topo_gpcr_7tm",
        "topo_multi_pass_tm",
        "topo_single_pass_tm",
        "topo_signal_only_secreted",
        "topo_inner_leaflet_lipidated",
        "topo_no_tm_no_signal",
        "up_has_glyc",
        "deeptm_TM_NO_SP",
    ]

    def _int01(col: pd.Series) -> pd.Series:
        return col.map(lambda v: 1 if str(v).strip() in ("1", "1.0") else 0)

    out = pd.DataFrame(
        {
            "gene_symbol": keep["gene_symbol"].to_numpy(),
            "uniprot_acc": keep["uniprot_accession"].to_numpy(),
            "in_universe": in_universe[mask].to_numpy(),
            "is_bench": is_bench[mask].to_numpy(),
        }
    )
    for col in feature_cols:
        out[col] = _int01(keep[col]).to_numpy()
    return out.sort_values("gene_symbol", kind="stable", ignore_index=True)


def build_ensemble(src: dict[str, pd.DataFrame]) -> pd.DataFrame:
    """Bench + 5-DB flags + Sonnet ncbi vote + per-rep is_match. Same
    shape as db_correctness_by_class — one consolidated TSV serves both
    figures conceptually but each gist gets its own copy for the
    single-TSV-per-gist invariant."""
    return build_db_correctness_by_class(src)


def build_curator_vs_agent_reason(src: dict[str, pd.DataFrame]) -> pd.DataFrame:
    """Per-gene curator-vs-agent reason comparison. The figure is a
    3-panel composite (panel a: bucket-strict accuracy across 10 model
    variants; panel b: per-reason accuracy across 4 frontier configs;
    panel c: Sonnet/ncbi confusion matrix). Needs all (model, variant)
    predictions, so we start from the per-rep TSV (10 model variants ×
    147 genes × 3 reps + per-cell preds collapsed across reps for
    panel c).

    Per-rep TSV already has ground_truth_reason + ground_truth_verdict
    denormalized; predicted_reason comes from the per-cell collapse
    when we keep one row per (gene, model, variant, replicate).
    Slim the columns we don't need (tokens, cost, latency) to keep
    the TSV under the 5 MB practical cap."""
    keep = [
        "gene_symbol",
        "uniprot_acc",
        "hgnc_id",
        "model",
        "prompt_variant",
        "replicate",
        "predicted_verdict",
        "predicted_reason",
        "is_match",
        "ground_truth_verdict",
        "ground_truth_reason",
    ]
    reps = src["reps"]
    # ground_truth_reason isn't on mainbench_replicates_v2 — join from bench
    if "ground_truth_reason" not in reps.columns:
        reason_lookup = src["bench"].set_index("gene_symbol")["ground_truth_reason"]
        reps = reps.assign(ground_truth_reason=reps["gene_symbol"].map(reason_lookup))
    return reps[keep]


def build_db_overlap_venn(src: dict[str, pd.DataFrame]) -> pd.DataFrame:
    """Figure 1 — the five databases' surface-membership overlap under
    each source's INITIAL (pre-recalibration) cutoff.

    This is a databases-overlap figure, NOT a whole-proteome view, so it
    gets its own minimal per-figure TSV rather than reusing the big
    whole_proteome_catalog.tsv. Columns: stable identifiers + the five
    initial ``*_surface_flag`` columns. Restricted to the union (rows
    where at least one source flags surface), since proteins no source
    calls aren't part of any Venn region. Deliberately DROPS:
      • ``universe_version`` — internal provenance, too technical for a
        figure-input TSV (per the figure-input-TSV conventions).
      • the optimized-cutoff columns + ``n_sources_surface`` — Figure 1
        is about the native/initial source definitions only.
      • ``sonnet_verdict`` / ``sonnet_reason`` / ``verdict_source`` —
        the triage agent isn't part of this DB-overlap figure.
    """
    cat = src["catalog"]
    keep_ids = ["hgnc_id", "hgnc_symbol", "uniprot_acc", "ensembl_gene", "ncbi_gene_id"]
    cols = [c for c in keep_ids if c in cat.columns] + _DB_FLAG_COLS
    out = cat[cols].copy()
    # Union members only: at least one source flags surface.
    flag_any = (
        out[_DB_FLAG_COLS]
        .apply(lambda s: s.astype(str).isin(["1", "1.0"]).astype(int))
        .sum(axis=1)
    )
    out = out[flag_any > 0].reset_index(drop=True)
    return out


def build_positive_control_db_coverage_bars(
    src: dict[str, pd.DataFrame],
) -> pd.DataFrame:
    """Long-form positive-control coverage. Pass-through copy of the
    canonical ``positive_control_long.tsv`` — one row per (category × gene)
    with the per-DB flags + sonnet_full_flag + adc_source already
    denormalized. The figure groups by (category, source) and sums the
    flags from this single TSV without any joins."""
    return pd.read_csv(POS_LONG_TSV, sep="\t")
