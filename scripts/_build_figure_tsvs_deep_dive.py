"""Deep-dive figure TSV builders and tier-assignment predicates.

Sibling helper module for ``scripts/build_figure_tsvs.py``.
"""

from __future__ import annotations

import pandas as pd

from accessible_surfaceome.release import catalog_presets

# Deep-dive surface-call bucket predicates — these DELEGATE to
# accessible_surfaceome.release.catalog_presets (the single source of truth,
# itself byte-mirrored to viewer/lib/catalog-presets.ts), so the figure's
# buckets ARE the catalog presets. They used to be a hand-maintained fourth
# copy; PR #130 changed the canonical rule in catalog_presets only and this
# clone silently kept the old rule, so it now imports instead of duplicating.
# Since PR #130, canonical is NOT a subset of likely (canonical admits
# evidence_grade='weak', likely does not), so _dd_assign_bucket tests
# canonical FIRST — see its docstring.
_DD_INDUCTION_NON_NONE = {
    "oncogenic",
    "immune",
    "stress_hypoxia",
    "cell_death",
    "infection",
}


def _dd_v(r: pd.Series, k: str):
    x = r.get(k)
    return None if pd.isna(x) else x


_DD_FILTER_FIELDS = (
    "evidence_grade",
    "evidence_grade_summary",
    "primary_compartment",
    "confidence",
    "surface_specificity",
    "state_dependence",
    "expression_level",
    "low_endogenous_expression",
    "surface_accessibility",
    "evidence_density",
    "surface_call_reason",
    "induction_trigger",
)


def _dd_filters(r: pd.Series) -> dict:
    """The ``annotation_json['filters']`` subset the catalog presets read,
    lifted off a deep-dive-records row (NaN → None). Delegating to
    ``catalog_presets`` keeps this builder byte-identical to the viewer +
    Zenodo membership — the three copies drifted before (PR #130 changed
    the canonical rule in ``catalog_presets`` only), so the tier figures
    must call the SAME predicate, not a fourth hand-maintained clone."""
    f = {k: _dd_v(r, k) for k in _DD_FILTER_FIELDS}
    # low_endogenous_expression is a JSON boolean, but D1 json_extract emits
    # it as 0/1 and the TSV round-trip reads it back as int. passes_canonical
    # tests it with `is False` (the constitutive-baseline disjunct), so a bare
    # 0 would silently never match — coerce to a real bool (None stays None).
    le = f["low_endogenous_expression"]
    if le is not None:
        f["low_endogenous_expression"] = (
            bool(int(le)) if str(le) in ("0", "1") else None
        )
    return f


def _dd_passes_canonical(r: pd.Series) -> bool:
    return catalog_presets.passes_canonical(_dd_filters(r))


def _dd_passes_likely(r: pd.Series) -> bool:
    return catalog_presets.passes_likely(_dd_filters(r))


def _dd_passes_induced(r: pd.Series) -> bool:
    return catalog_presets.passes_induced(_dd_filters(r))


def _dd_passes_cell_type_restricted(r: pd.Series) -> bool:
    return catalog_presets.passes_cell_type_restricted(_dd_filters(r))


def _dd_assign_bucket(r: pd.Series) -> tuple[str, str]:
    """(category, subcategory). FIVE top-level tiers, a confidence spectrum —
    `canonical` (strict) > `likely` > `low` > `uncertain` > `no`.

    `canonical`/`likely` are the frontend presets (canonical = passesCanonical;
    likely = passesLikely & !canonical, fanned out into cell_type_restricted +
    cell_state-by-trigger + the likely residual for Panel b). Everything that
    fails BOTH presets is split by the deep-dive's tentative
    `surface_accessibility` call rather than lumped into one "no": `no`
    (accessibility=no, leaned negative), `uncertain` (accessibility=uncertain),
    and `low` (accessibility low or moderate but below the evidence bar —
    "maybe surface, weak evidence").

    Canonical is tested FIRST, before likely. Since PR #130 canonical admits
    ``evidence_grade='weak'`` (the ICAM1 class — rich A2 context, empty A1
    ledger), but ``passes_likely`` still requires direct/supportive grade, so
    canonical is no longer a subset of likely. The canonical preset is what
    the paper + Zenodo deposit ship, so a gene that passes it belongs in the
    canonical tier regardless of likely — testing likely first would misfile
    those ~82 weak-but-canonical genes into `low`/`no`."""
    if _dd_passes_canonical(r):
        return ("canonical", "all")
    if not _dd_passes_likely(r):
        acc = _dd_v(r, "surface_accessibility")
        if acc == "uncertain":
            return ("uncertain", "all")
        if acc in ("low", "moderate"):
            return ("low", "all")
        return ("no", "all")  # accessibility == 'no' (the leaned-negative calls)
    if _dd_passes_cell_type_restricted(r):
        return ("likely", "cell_type_restricted")
    if _dd_passes_induced(r):
        trig = _dd_v(r, "induction_trigger")
        return (
            "likely",
            f"cell_state_{trig if trig in _DD_INDUCTION_NON_NONE else 'other'}",
        )
    return ("likely", "likely_other")


# Five top-level deep-dive tiers, best → worst, as the confidence spectrum
# `_dd_assign_bucket` returns for its `category`. Shared ordering so every
# deep-dive figure renders the tiers in the same left-to-right / top-to-bottom
# sequence.
DD_TIER_ORDER = ["canonical", "likely", "low", "uncertain", "no"]


def _dd_tier(r: pd.Series) -> str:
    """Top-level 5-tier deep-dive verdict (``category`` from
    ``_dd_assign_bucket``) for a single record — the per-gene tier every
    deep-dive figure keys on."""
    return _dd_assign_bucket(r)[0]


def _empty_deep_dive_frame(columns: list[str]) -> pd.DataFrame:
    """Correctly-typed empty frame for the deep-dive figures when the export
    isn't in this checkout (partial hydration) — keeps the pipeline
    reproducible without inventing rows."""
    return pd.DataFrame(columns=columns)


def build_deep_dive_final_categories(src: dict[str, pd.DataFrame]) -> pd.DataFrame:
    """PER-GENE table behind the final-categories figure — one row per
    deep-dived gene with its tier (``category``) + sub-bucket (``subcategory``),
    so readers can look through WHICH gene lands where, not just the bar totals.
    The figure aggregates these rows into the per-(category, subcategory) counts
    it plots (Panel a = per-category totals, Panel b = the ``likely``
    sub-buckets).

    ``_dd_assign_bucket`` gives (category, subcategory): the five tiers
    (``canonical`` / ``likely`` / ``low`` / ``uncertain`` / ``no``) with
    ``likely`` fanned out into its ``cell_type_restricted`` /
    ``cell_state_<trigger>`` / ``likely_other`` sub-buckets. Carries stable IDs
    (hgnc_id / ensembl_gene / ncbi_gene_id from the catalog, uniprot_acc from the
    record) per the figure-input-TSV conventions, plus the
    ``surface_call_reason`` + ``induction_trigger`` context that drove the call.

    Columns: gene_symbol, hgnc_id, uniprot_acc, ensembl_gene, ncbi_gene_id,
    category, subcategory, surface_call_reason, induction_trigger,
    low_endogenous_expression, state_dependence, confidence.

    ``low_endogenous_expression`` + ``state_dependence`` drive Panel b's
    cross-cutting cell-state view: state-dependence is a FACET (the "when is it
    surface"), not a tier, so it recurs across canonical / likely / low. Panel b
    splits each surface tier into state-gated (surface only when induced off a
    low/absent baseline, ``low_endogenous_expression`` True) vs constitutive
    baseline (False — the ICAM1 class that is surface at rest and further
    cell-state-modulated)."""
    cols = [
        "gene_symbol",
        "hgnc_id",
        "uniprot_acc",
        "ensembl_gene",
        "ncbi_gene_id",
        "category",
        "subcategory",
        "facet",
        "surface_call_reason",
        "induction_trigger",
        "low_endogenous_expression",
        "state_dependence",
        "confidence",
    ]
    dd = src.get("deep_dive")
    if dd is None or dd.empty:
        return _empty_deep_dive_frame(cols)
    buckets = [_dd_assign_bucket(r) for _, r in dd.iterrows()]
    # Cross-cutting facet (tier-independent): cell_type_restricted / induced /
    # none, from deep_dive_tier — Panel b of Figure 5 counts these directly
    # (851 cell-type-restricted, 444 cell-state-induced) rather than the
    # likely-tier-only subcategory fan-out.
    facets = [
        (catalog_presets.deep_dive_tier(_dd_filters(r))[1] or "none")
        for _, r in dd.iterrows()
    ]
    out = pd.DataFrame(
        {
            "gene_symbol": dd["gene_symbol"].astype(str),
            "uniprot_acc": dd["uniprot_acc"].astype(str),
            "category": [b[0] for b in buckets],
            "subcategory": [b[1] for b in buckets],
            "facet": facets,
            "surface_call_reason": dd["surface_call_reason"].astype(str),
            "induction_trigger": dd["induction_trigger"].astype(str),
            "low_endogenous_expression": pd.to_numeric(
                dd["low_endogenous_expression"], errors="coerce"
            ).astype("Int64"),
            "state_dependence": dd["state_dependence"].astype(str),
            # Certainty in the surface call, in either direction — panel a's
            # confidence strip. Distinct from the tier: a `no` call carries it too.
            "confidence": dd["confidence"].astype(str),
        }
    )
    # Stable IDs from the catalog (candidate_universe), keyed by symbol.
    cat = src.get("catalog")
    cat_by_gene = (
        cat.drop_duplicates("hgnc_symbol").set_index("hgnc_symbol")
        if cat is not None and "hgnc_symbol" in cat.columns
        else None
    )
    for idc in ["hgnc_id", "ensembl_gene", "ncbi_gene_id"]:
        out[idc] = (
            out["gene_symbol"].map(cat_by_gene[idc]).astype("string")
            if cat_by_gene is not None and idc in cat_by_gene.columns
            else pd.Series([pd.NA] * len(out), dtype="string")
        )
    return (
        out[cols]
        .sort_values(["category", "subcategory", "gene_symbol"], kind="stable")
        .reset_index(drop=True)
    )


def build_evidence_corpus_vs_selected(src: dict[str, pd.DataFrame]) -> pd.DataFrame:
    """Per-gene discovery→selection funnel: the size of the discovery corpus
    (``n_papers_found``) vs the papers the agent read full-text
    (``n_papers_selected``), tagged with the agent's ``evidence_grade`` and the
    deep-dive tier.

    One row per published deep-dive record with real gene symbols and real
    counts (was a MOCK lognormal draw before the sweep produced records).
    Any record with a null ``n_papers_found`` (unknown discovery corpus) is
    dropped from the funnel, since both axes must be present to plot a point;
    none do today. Columns:
    ``gene_symbol, uniprot_acc, papers_found, papers_selected, evidence_grade,
    tier``.

    Computed over the completed deep-dive sweep (5,332 genes).
    """
    cols = [
        "gene_symbol",
        "uniprot_acc",
        "papers_found",
        "papers_selected",
        "evidence_grade",
        "tier",
    ]
    dd = src.get("deep_dive")
    if dd is None or dd.empty:
        return _empty_deep_dive_frame(cols)
    out = pd.DataFrame(
        {
            "gene_symbol": dd["gene_symbol"].astype(str),
            "uniprot_acc": dd["uniprot_acc"].astype(str),
            "papers_found": pd.to_numeric(dd["n_papers_found"], errors="coerce"),
            "papers_selected": pd.to_numeric(dd["n_papers_selected"], errors="coerce"),
            "evidence_grade": dd["evidence_grade"].astype(str),
            "tier": [_dd_tier(r) for _, r in dd.iterrows()],
        }
    )
    # A point needs both axes; drop any record missing either count.
    out = out.dropna(subset=["papers_found", "papers_selected"])
    out["papers_found"] = out["papers_found"].astype(int)
    out["papers_selected"] = out["papers_selected"].astype(int)
    return out.sort_values("gene_symbol", kind="stable").reset_index(drop=True)


def build_deep_dive_record_richness(src: dict[str, pd.DataFrame]) -> pd.DataFrame:
    """Per-gene record richness across the five axes the figure draws, split by
    the deep-dive tier. One row per published deep-dive record with real values
    (was MOCK before the sweep). Columns:
    ``gene_symbol, tier, surface_verdict_bucket, papers_found, papers_selected,
    papers_with_ec, n_filters_evidence, n_det_features, evidence_grade``.

    Axes:
      • ``papers_found``       — discovery-corpus size (``n_papers_found``); now
        real (median ~240) — was fully synthesised while the field was unstored.
      • ``papers_selected``    — unique papers read full-text (``n_papers_selected``).
      • ``papers_with_ec``     — ``primary_evidence_count`` (the primary-tier,
        surface-method-tagged evidence — the "extracellular evidence" subset).
      • ``n_filters_evidence`` — ``n_llm_evidence`` (# of the 24 LLM filters with
        a positive/substantive finding — definitive negatives + "unknown" don't
        count, so this reads richness not schema completeness; LLM analogue of e).
      • ``n_det_features``     — how many of the 7 deterministic-feature
        categories carry data (topology / AF structure / surface-binding /
        homo-oligomer / orthologs / paralogs / alt-isoforms), 0–7; real per-gene
        value derived in the export from each record's ``deterministic_features``.

    ``surface_verdict_bucket`` (``no`` vs ``surface_yes``) is kept for
    back-compat; ``tier`` (the finer 5-tier call) is what the figure now facets
    every panel by (a/b: canonical/likely/low/no; c/d/e: canonical/likely/low).

    Computed over the completed deep-dive sweep (5,332 genes).
    """
    cols = [
        "gene_symbol",
        "tier",
        "surface_verdict_bucket",
        "papers_found",
        "papers_selected",
        "papers_with_ec",
        "n_filters_evidence",
        "n_det_features",
        "evidence_grade",
    ]
    dd = src.get("deep_dive")
    if dd is None or dd.empty:
        return _empty_deep_dive_frame(cols)
    tiers = [_dd_tier(r) for _, r in dd.iterrows()]
    acc = dd["surface_accessibility"].astype(str)
    # surface_yes-even-weak = any accessibility except 'no'.
    bucket = acc.map(lambda v: "no" if v == "no" else "surface_yes")
    out = pd.DataFrame(
        {
            "gene_symbol": dd["gene_symbol"].astype(str),
            "tier": tiers,
            "surface_verdict_bucket": bucket,
            "papers_found": pd.to_numeric(dd["n_papers_found"], errors="coerce"),
            "papers_selected": pd.to_numeric(dd["n_papers_selected"], errors="coerce"),
            "papers_with_ec": (
                pd.to_numeric(dd["n_papers_with_ec"], errors="coerce")
                if "n_papers_with_ec" in dd.columns
                else pd.to_numeric(dd["primary_evidence_count"], errors="coerce")
            ),
            "n_filters_evidence": (
                pd.to_numeric(dd["n_llm_evidence"], errors="coerce")
                if "n_llm_evidence" in dd.columns
                else pd.to_numeric(dd["evidence_count"], errors="coerce")
            ),
            "n_det_features": (
                pd.to_numeric(dd.get("n_det_features"), errors="coerce").astype("Int64")
                if "n_det_features" in dd.columns
                else pd.Series([pd.NA] * len(dd), dtype="Int64")
            ),
            "evidence_grade": dd["evidence_grade"].astype(str),
        }
    )
    return out.sort_values(
        ["surface_verdict_bucket", "gene_symbol"], kind="stable"
    ).reset_index(drop=True)
