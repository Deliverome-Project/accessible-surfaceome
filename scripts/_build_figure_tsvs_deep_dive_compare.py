"""Deep-dive vs triage & benchmark comparison figure TSV builders.

Sibling helper module for ``scripts/build_figure_tsvs.py``.
"""

from __future__ import annotations

import sys
from pathlib import Path

import pandas as pd

_SCRIPT_DIR = str(Path(__file__).resolve().parent)
if _SCRIPT_DIR not in sys.path:
    sys.path.insert(0, _SCRIPT_DIR)

from _build_figure_tsvs_deep_dive import (  # noqa: E402  # ty: ignore[import-not-found]
    _dd_tier,
    _dd_v,
    _empty_deep_dive_frame,
)

ROOT = Path(__file__).resolve().parents[1]


def build_triage_vs_deep_dive_reason(src: dict[str, pd.DataFrame]) -> pd.DataFrame:
    """Per-gene comparison of the TRIAGE-stage call against the DEEP-DIVE call,
    for every gene with both. All three figure panels read this one TSV:

      • Panel b (verdict flow): ``triage_verdict`` (yes/contextual/no from the
        genome-wide Sonnet triage run) → ``deep_dive_tier`` (the 5-tier
        ``_dd_assign_bucket`` call).
      • Panel c (reason confusion): ``triage_reason`` × ``deep_dive_reason``
        (``surface_call_reason``), both drawn from the shared ``TriageReason``
        enum.
      • Panel a (DB concordance): per-DB surface membership (UniProt / GO /
        SURFY / CSPA / HPA), so the figure shows what fraction of
        deep-dive-surface genes each database — and the Sonnet triage stage —
        also calls surface. The two RECALIBRATED DBs (UniProt, CSPA) use their
        OPTIMIZED positive-list membership (``uniprot_optimized`` /
        ``cspa_optimized`` from ``db_optimized_cutoffs.tsv``), NOT the native
        ``*_surface_flag`` — figures outside Figure 1 must score the recalibrated
        DBs on the tuned cutoff (test_figures_use_optimized_cutoffs). GO / SURFY
        / HPA were never recalibrated, so their ``*_surface_flag`` is correct.

    The triage verdict/reason come from the committed ``triage_verdicts.tsv``
    companion (D1's ``genome_full_sonnet_ncbi_v2`` run), joined by gene_symbol;
    GO/SURFY/HPA flags from the catalog (candidate_universe), UniProt/CSPA
    optimized membership from ``opt``. Columns: ``gene_symbol, uniprot_acc,
    triage_verdict, triage_reason, deep_dive_reason, deep_dive_tier,
    go_surface_flag, surfy_surface_flag, hpa_surface_flag, uniprot_optimized,
    cspa_optimized, hpa_in_atlas``. ``hpa_in_atlas`` is 1 when HPA imaged the
    gene (it has a row in the raw subcellular-location table, matched by
    symbol); panel a scores HPA over those genes only, because HPA's absence
    is a missing antibody rather than a negative call.

    Real data over the completed deep-dive sweep (5,332 genes).
    """
    cols = [
        "gene_symbol",
        "uniprot_acc",
        "triage_verdict",
        "triage_reason",
        "deep_dive_reason",
        "deep_dive_tier",
    ]
    # Panel-c concordance columns. GO/SURFY/HPA were never recalibrated -> use
    # their native *_surface_flag. UniProt/CSPA ARE recalibrated -> use the
    # OPTIMIZED positive-list membership (uniprot_optimized / cspa_optimized);
    # test_figures_use_optimized_cutoffs forbids the native flags outside Fig 1.
    native_flags = ["go_surface_flag", "surfy_surface_flag", "hpa_surface_flag"]
    opt_flags = ["uniprot_optimized", "cspa_optimized"]
    db_flags = native_flags + opt_flags
    dd = src.get("deep_dive")
    tri = src.get("triage_verdicts")
    if dd is None or dd.empty or tri is None or tri.empty:
        return _empty_deep_dive_frame(cols + db_flags)
    tri_by_gene = tri.drop_duplicates("gene_symbol").set_index("gene_symbol")
    out = pd.DataFrame(
        {
            "gene_symbol": dd["gene_symbol"].astype(str),
            "uniprot_acc": dd["uniprot_acc"].astype(str),
            "deep_dive_reason": dd["surface_call_reason"].astype(str),
            "deep_dive_tier": [_dd_tier(r) for _, r in dd.iterrows()],
        }
    )
    out["triage_verdict"] = (
        out["gene_symbol"].map(tri_by_gene["triage_verdict"]).astype("object")
    )
    out["triage_reason"] = (
        out["gene_symbol"].map(tri_by_gene["triage_reason"]).astype("object")
    )
    # Panel c — per-DB surface concordance: what fraction of deep-dive-surface
    # genes each source also flags (the "agrees more with Sonnet triage or with
    # the databases?" comparison).
    cat = src.get("catalog")
    cat_by_gene = (
        cat.drop_duplicates("hgnc_symbol").set_index("hgnc_symbol")
        if cat is not None and "hgnc_symbol" in cat.columns
        else None
    )
    # GO/SURFY/HPA native surface flags, joined from the catalog by symbol.
    for c in native_flags:
        if cat_by_gene is not None and c in cat_by_gene.columns:
            out[c] = pd.to_numeric(
                out["gene_symbol"].map(cat_by_gene[c]), errors="coerce"
            ).astype("Int64")
        else:
            out[c] = pd.Series([pd.NA] * len(out), dtype="Int64")
    # UniProt/CSPA OPTIMIZED membership: canonical accession (catalog's
    # uniprot_acc, else the record's) in the `opt` positive list -> 1, else 0.
    opt = src.get("opt")
    acc = (
        out["gene_symbol"].map(cat_by_gene["uniprot_acc"])
        if cat_by_gene is not None and "uniprot_acc" in cat_by_gene.columns
        else out["uniprot_acc"]
    ).astype(str)
    for col in opt_flags:
        accs = (
            set(opt.loc[opt[col] == 1, "accession"].astype(str))
            if opt is not None and col in opt.columns
            else set()
        )
        out[col] = acc.isin(accs).astype("Int64")
    # Keep only genes we could match a triage call for.
    out = out.dropna(subset=["triage_verdict", "triage_reason"])
    # HPA coverage: same symbol match as the benchmark's _has_hpa_raw. A gene
    # HPA flags surface is covered by definition, whatever its symbol says.
    hpa_raw = src.get("hpa_raw")
    imaged = (
        set(hpa_raw["Gene name"].dropna().astype(str).str.strip().str.upper())
        if hpa_raw is not None and "Gene name" in hpa_raw.columns
        else set()
    )
    out["hpa_in_atlas"] = (
        out["gene_symbol"].str.upper().isin(imaged) | (out["hpa_surface_flag"] == 1)
    ).astype("Int64")
    out = out[cols + db_flags + ["hpa_in_atlas"]]
    return out.sort_values("gene_symbol", kind="stable").reset_index(drop=True)


def build_deep_dive_vs_sonnet_benchmark(src: dict[str, pd.DataFrame]) -> pd.DataFrame:
    """New Supp figure — how the DEEP DIVE does on SurfaceBench, for the bench
    genes deep-dived so far (the intersection), vs the Sonnet+NCBI triage on the
    SAME genes. Per-gene SOFT-CREDIT correctness (a contextually-surface protein
    is correct when called surface) for both predictors against the curated
    ground truth. The figure aggregates: overall accuracy + accuracy per
    ground-truth bucket (yes / contextual / no).

    ``deep_dive_surface`` = tier in {canonical, likely, low}; ``sonnet_surface``
    / ``gt_surface`` = verdict in {yes, contextual}. Columns: gene_symbol +
    stable IDs, ground_truth_verdict, sonnet_verdict, deep_dive_tier,
    evidence_grade_summary, gt_surface, sonnet_surface, deep_dive_surface,
    sonnet_correct, deep_dive_correct.

    ALL deep-dived bench genes are scored — the benchmark does NOT exclude
    holistic-``conflicting`` records. (An earlier revision dropped
    ``evidence_grade_summary == 'conflicting'`` genes — RPN1, TF — on the
    grounds that a single surface/not-surface score misrepresents a genuine
    A1/A2 contradiction; we relaxed that so every figure scores the full cohort
    uniformly. ``evidence_grade_summary`` is still carried as a column so a
    reader can filter conflicting records themselves.) On the current cohort the
    only remaining conflicting bench gene is RPN1 (a GT=no false positive), so
    including it costs the deep dive ~1 pp — it still leads Sonnet.
    """
    cols = [
        "gene_symbol",
        "hgnc_id",
        "uniprot_acc",
        "ensembl_gene",
        "ncbi_gene_id",
        "ground_truth_verdict",
        "sonnet_verdict",
        "deep_dive_tier",
        "evidence_grade_summary",
        "gt_surface",
        "sonnet_surface",
        "deep_dive_surface",
        "sonnet_correct",
        "deep_dive_correct",
        "sonnet_correct_r1",
        "sonnet_correct_r2",
        "sonnet_correct_r3",
    ]
    bench = src.get("bench")
    dd = src.get("deep_dive")
    if bench is None or dd is None or dd.empty:
        return _empty_deep_dive_frame(cols)
    yc = {"yes", "contextual"}
    dd_u = dd.drop_duplicates("gene_symbol").copy()
    dd_u["gene_symbol"] = dd_u["gene_symbol"].astype(str)
    dd_by_gene = dd_u.set_index("gene_symbol")
    dd_genes = set(dd_by_gene.index)
    # Per-replicate Sonnet+NCBI predictions (mainbench, 3 reps/gene) so the
    # figure shows one accuracy dot per replicate + SEM across them, not a
    # meaningless 0/1 dot per gene.
    rep_by_gene: dict[str, dict[int, str]] = {}
    rep_path = ROOT / "data/processed/deep_dive/benchmark_sonnet_replicates.tsv"
    if rep_path.is_file():
        reps = pd.read_csv(rep_path, sep="\t")
        for _, rr in reps.iterrows():
            rep_by_gene.setdefault(str(rr["gene_symbol"]), {})[int(rr["replicate"])] = (
                str(rr["predicted_verdict"])
            )
    rows = []
    for _, br in bench.iterrows():
        g = str(br["gene_symbol"])
        if g not in dd_genes:
            continue
        dd_row = dd_by_gene.loc[g]
        eg_sum = _dd_v(dd_row, "evidence_grade_summary")
        tier = _dd_tier(dd_row)
        gt_s = str(br["ground_truth_verdict"]) in yc
        son_s = str(br["sonnet_verdict"]) in yc
        dd_s = tier in ("canonical", "likely", "low")
        reps_g = rep_by_gene.get(g, {})
        rep_correct = {
            r: (int((reps_g[r] in yc) == gt_s) if r in reps_g else "")
            for r in (1, 2, 3)
        }
        rows.append(
            {
                "gene_symbol": g,
                "hgnc_id": br.get("hgnc_id", ""),
                "uniprot_acc": br.get("uniprot_acc", ""),
                "ensembl_gene": br.get("ensembl_gene", ""),
                "ncbi_gene_id": br.get("ncbi_gene_id", ""),
                "ground_truth_verdict": str(br["ground_truth_verdict"]),
                "sonnet_verdict": str(br["sonnet_verdict"]),
                "deep_dive_tier": tier,
                "evidence_grade_summary": eg_sum,
                "gt_surface": int(gt_s),
                "sonnet_surface": int(son_s),
                "deep_dive_surface": int(dd_s),
                "sonnet_correct": int(son_s == gt_s),
                "deep_dive_correct": int(dd_s == gt_s),
                "sonnet_correct_r1": rep_correct[1],
                "sonnet_correct_r2": rep_correct[2],
                "sonnet_correct_r3": rep_correct[3],
            }
        )
    return (
        pd.DataFrame(rows, columns=cols)
        .sort_values(["ground_truth_verdict", "gene_symbol"], kind="stable")
        .reset_index(drop=True)
    )
