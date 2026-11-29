"""Feature table construction and constants for ``audit_db_vs_sonnet_inclusion.py``."""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pandas as pd

REPO = Path(__file__).resolve().parents[2]
V3 = REPO / "data/processed/candidate_universe/candidate_universe_v3.tsv"
# Final-figure output dir — every promoted figure lands here so the
# Zenodo deposit, the published gists, and the readers' figure
# folder are all the same path.
FIGURES_DIR = REPO / "data/analysis/figures"
V3_DROPPED = (
    REPO / "data/processed/candidate_universe/candidate_universe_v3_dropped.tsv"
)
V1 = REPO / "data/processed/candidate_universe/candidate_universe.tsv"
UNIPROT = (
    REPO
    / "data/external/uniprot_human_surface_candidates/uniprot_human_surface_candidates.tsv"
)
SCHWEKE = (
    REPO / "data/external/schweke_homomer_atlas/surfaceome_x_schweke_homomers_full.tsv"
)
HGNC = REPO / "data/external/hgnc/hgnc_complete_set.tsv"
OUT_DIR = REPO / "data/analysis/db_vs_sonnet_inclusion"


# HGNC gene-group → macro-family. Order = display order in the heatmap.
# Patterns are case-insensitive substrings matched against the
# pipe-delimited ``gene_group`` cell. A gene can match multiple
# macros (it has multiple groups), and that's fine: each macro is an
# independent binary feature.
HGNC_FAMILY_PATTERNS: list[tuple[str, list[str]]] = [
    ("fam_gpcr", ["G protein-coupled receptors", "Frizzled class receptors"]),
    ("fam_olfactory_receptor", ["Olfactory receptors"]),
    ("fam_slc_transporter", ["Solute carrier"]),
    ("fam_abc_transporter", ["ATP binding cassette"]),
    ("fam_cd_molecule", ["CD molecules"]),
    (
        "fam_ig_domain",
        [
            "Immunoglobulin like domain",
            "Ig-like cell adhesion molecule",
        ],
    ),
    ("fam_rtk", ["Receptor tyrosine kinases", "Eph receptors"]),
    ("fam_tetraspanin", ["Tetraspanins"]),
    ("fam_cadherin", ["Cadherins", "Protocadherins"]),
    ("fam_integrin", ["Integrins"]),
    ("fam_voltage_gated_channel", ["voltage-gated", "Voltage-gated"]),
    ("fam_ligand_gated_channel", ["Ligand-gated"]),
    ("fam_connexin", ["Connexins", "Gap junction"]),
    ("fam_claudin", ["Claudins"]),
    ("fam_mhc_hla", ["histocompatibility", "MHC class"]),
    ("fam_tnfrsf", ["Tumor necrosis factor receptor"]),
    ("fam_chemokine_ligand", ["Chemokine ligands"]),
    ("fam_chemokine_receptor", ["Chemokine receptors"]),
    # Inner-leaflet membrane-associated families. These are the
    # canonical "GO calls them surface, but they're cytoplasmic-face"
    # proteins (KRAS, SRC, RhoA, Gαi, etc). Expected pattern: strongly
    # positive in GO inclusion (GO's "plasma membrane" GO term doesn't
    # distinguish leaflet), negative in HPA / CSPA / SURFY and ideally
    # Sonnet.
    ("fam_ras_gtpase", ["RAS type GTPase family", "RAB, member RAS oncogene"]),
    ("fam_rho_gtpase", ["Rho family GTPases"]),
    ("fam_arf_gtpase", ["ARF GTPase family"]),
    ("fam_src_kinase", ["Src family tyrosine kinases"]),
    ("fam_g_protein_subunit", ["G protein subunits"]),
]

# Topology class — mutually exclusive bucket assigned per protein,
# then one-hot-encoded for the enrichment scoring. Priority order
# (first match wins) reflects what dominates surface presentation:
# GPI overrides "multi-pass TM" because a GPI-anchored protein with
# a stray TM-helix annotation is still GPI-anchored at the cell surface.
TOPOLOGY_CLASS_ORDER: list[str] = [
    "topo_gpi_anchored",  # outer leaflet, accessible
    "topo_intramembrane",
    "topo_gpcr_7tm",
    "topo_multi_pass_tm",
    "topo_single_pass_tm",
    "topo_signal_only_secreted",
    # Inner-leaflet lipid anchor: prenylated (KRAS, RhoA) or
    # myristoylated (SRC, LCK), no TM, no signal peptide. NOT cell
    # surface; broken out so we can see which DBs over-call it.
    "topo_inner_leaflet_lipidated",
    # Palmitoylation alone is leaflet-ambiguous; kept as its own
    # bucket so it doesn't contaminate either anchor class.
    "topo_palmitoylated_only",
    "topo_no_tm_no_signal",
]

# Feature catalog. Order is the row order in the heatmap (grouped by
# theme: topology numeric → topology class → HGNC family → orthogonal).
BINARY_FEATURES: list[str] = [
    "up_has_signal",
    "up_has_tm",
    "up_multi_pass",
    "up_has_extracellular_topo",
    "up_has_glyc",
    "up_has_lipidation",
    "deeptm_TM_NO_SP",
    "deeptm_SP_plus_TM",
    "deeptm_SP_only",
    "deeptm_BETA",
    "deeptm_GLOB",
    *TOPOLOGY_CLASS_ORDER,
    *(name for name, _ in HGNC_FAMILY_PATTERNS),
    "schweke_homomer",
]

CONTINUOUS_FEATURES: list[str] = [
    "up_length",
    "up_tm_count",
    "up_glyc_count",
    "up_lipidation_count",
    "up_topo_extracellular_count",
    # m1_n_db_votes (cohort meta — # of M1 DBs that voted "surface")
    # intentionally excluded: it's not biology, it's the cohort's own
    # consensus state. Including it would tautologically inflate each
    # source's effect because in-source membership ↔ vote ≥ 1.
]

INCLUSION_SOURCES: list[tuple[str, str]] = [
    ("uniprot", "src_uniprot"),
    ("go", "src_go"),
    ("hpa", "src_hpa"),
    ("surfy", "src_surfy"),
    ("cspa", "src_cspa"),
    # Single Sonnet column = sonnet_verdict in {"yes", "contextual"}.
    # The previous "sonnet_yes" strict variant correlated heavily with
    # m1_n_db_votes (sonnet only commits to strict-yes when DBs corroborate),
    # which is uninformative for biology — dropped.
    ("sonnet", "src_sonnet"),
]

# Feature provenance. Tied to row labels in the heatmap so a reader
# can see at a glance whether a row came from a sequence-level call
# (UniProt features), a predicted topology (DeepTMHMM), a curated
# gene group (HGNC), an experimental complex (Schweke), or the cohort
# meta itself. All five sources are deterministic — none are LLM-
# derived.
PROVENANCE_COLORS: dict[str, str] = {
    "UniProt (annotation count)": "#3D6B60",  # teal-mid
    "UniProt (keyword-derived)": "#7AAB9F",  # teal-light
    "DeepTMHMM (predicted topology)": "#F4AA28",  # amber-bright
    "HGNC (curated gene group)": "#8878C8",  # lavender-bright
    "Schweke 2024 (homomer atlas)": "#BC3C4C",  # maroon-light
}
FEATURE_PROVENANCE: dict[str, str] = {
    # UniProt feature-count columns from
    # data/external/uniprot_human_surface_candidates/uniprot_human_surface_candidates.tsv
    # (curated counts from the UniProt REST API features endpoint).
    "up_has_signal": "UniProt (annotation count)",
    "up_has_tm": "UniProt (annotation count)",
    "up_multi_pass": "UniProt (annotation count)",
    "up_has_extracellular_topo": "UniProt (annotation count)",
    "up_has_glyc": "UniProt (annotation count)",
    "up_has_lipidation": "UniProt (annotation count)",
    "up_length": "UniProt (annotation count)",
    "up_tm_count": "UniProt (annotation count)",
    "up_glyc_count": "UniProt (annotation count)",
    "up_lipidation_count": "UniProt (annotation count)",
    "up_topo_extracellular_count": "UniProt (annotation count)",
    # DeepTMHMM predicted-topology one-hots (canonical isoform, from
    # data/external/deeptmhmm_surfaceome_predictions/human_canonical_non_hla/
    # via the v1 candidate-universe TSV).
    "deeptm_TM_NO_SP": "DeepTMHMM (predicted topology)",
    "deeptm_SP_plus_TM": "DeepTMHMM (predicted topology)",
    "deeptm_SP_only": "DeepTMHMM (predicted topology)",
    "deeptm_BETA": "DeepTMHMM (predicted topology)",
    "deeptm_GLOB": "DeepTMHMM (predicted topology)",
    # Topology classes are derived from UniProt's `keywords` column —
    # see _derive_topology_class() for the exact rules. Specifically:
    #   topo_gpi_anchored     <- "GPI-anchor" keyword
    #   topo_intramembrane    <- "Intramembrane" keyword + 0 TM
    #   topo_gpcr_7tm         <- "G-protein coupled receptor" + tm>=5
    #   topo_multi_pass_tm    <- tm>=2 (after above buckets claim)
    #   topo_single_pass_tm   <- tm==1 (after above)
    #   topo_signal_only_*    <- sig>=1, tm==0
    #   topo_inner_leaflet_* <- "Prenylation" OR "Myristate", tm==0, sig==0
    #   topo_palmitoylated_* <- "Palmitate" (no prenyl/myr), tm==0, sig==0
    #   topo_no_tm_no_signal <- everything else with tm==0, sig==0
    "topo_gpi_anchored": "UniProt (keyword-derived)",
    "topo_intramembrane": "UniProt (keyword-derived)",
    "topo_gpcr_7tm": "UniProt (keyword-derived)",
    "topo_multi_pass_tm": "UniProt (keyword-derived)",
    "topo_single_pass_tm": "UniProt (keyword-derived)",
    "topo_signal_only_secreted": "UniProt (keyword-derived)",
    "topo_inner_leaflet_lipidated": "UniProt (keyword-derived)",
    "topo_palmitoylated_only": "UniProt (keyword-derived)",
    "topo_no_tm_no_signal": "UniProt (keyword-derived)",
    # HGNC curated `gene_group` (from data/external/hgnc/hgnc_complete_set.tsv).
    # See HGNC_FAMILY_PATTERNS for the macro -> substring-pattern map.
    **{name: "HGNC (curated gene group)" for name, _ in HGNC_FAMILY_PATTERNS},
    # Schweke 2024 homomer-prediction atlas.
    "schweke_homomer": "Schweke 2024 (homomer atlas)",
}


def _load_v3() -> pd.DataFrame:
    """Load v3-kept (5,150) + v3-dropped (1,500) = 6,650-row cohort-
    cleaned candidate universe (bench-optimized DB cutoffs).

    Why 6,650 and not 5,150: the dropped rows are still legitimate
    candidate-universe members — they just didn't survive the
    Sonnet=no/high-conf/1-DB rule. For the source-inclusion analysis
    we WANT them in the universe so the per-DB inclusion sets reflect
    each DB's actual contribution. Sonnet's inclusion set excludes
    them by construction (their sonnet_verdict is 'no'), which is the
    correct semantic.

    Base size depends on the DB cutoffs. Under the bench-optimized
    cutoffs (UniProt expanded to TM/signal, CSPA tightened to
    high-confidence) the gate (≥1-of-5-DB OR Sonnet-yc) ∩ the
    19,464-row protein-coding cohort admits 6,650 — vs 6,588 under the
    initial cutoffs. The optimized UniProt cutoff is what nets the +63
    (it admits TM/signal proteins the initial union missed), so the
    base is no longer exactly v2's union ∩ cohort.

    v3 schema changes vs v2 the loader projects across:
      * `uniprot_acc`        <-  `uniprot_accession`
      * `<db>_flag`          <-  `m1_<db>_flag`
      * `n_db_votes`         <-  `m1_n_db_votes`
      * new cols: `ncbi_gene_id`, `deeptmhmm_flag`, `compartments_flag`,
                  `pubmed_verdict`, `pubmed_confidence`
    """
    df_kept = pd.read_csv(V3, sep="\t", dtype=str).fillna("")
    df_dropped = pd.read_csv(V3_DROPPED, sep="\t", dtype=str).fillna("")
    df = pd.concat([df_kept, df_dropped], ignore_index=True)
    # Normalize the column the rest of the script joins on.
    if "uniprot_acc" in df.columns and "uniprot_accession" not in df.columns:
        df = df.rename(columns={"uniprot_acc": "uniprot_accession"})
    for c in [
        "uniprot_flag",
        "go_flag",
        "hpa_flag",
        "surfy_flag",
        "cspa_flag",
        "n_db_votes",
    ]:
        df[c] = pd.to_numeric(df[c], errors="coerce").fillna(0).astype(int)
    df["src_uniprot"] = (df["uniprot_flag"] == 1).astype(int)
    df["src_go"] = (df["go_flag"] == 1).astype(int)
    df["src_hpa"] = (df["hpa_flag"] == 1).astype(int)
    df["src_surfy"] = (df["surfy_flag"] == 1).astype(int)
    df["src_cspa"] = (df["cspa_flag"] == 1).astype(int)
    # Sonnet inclusion: verdict in {"yes", "contextual"}. v3 has already
    # trimmed Sonnet=no/high-conf rows that were in v2, so the "sonnet"
    # set is smaller here by construction.
    df["src_sonnet"] = df["sonnet_verdict"].isin(["yes", "contextual"]).astype(int)
    return df


def _join_uniprot_features(df: pd.DataFrame) -> pd.DataFrame:
    up = pd.read_csv(UNIPROT, sep="\t", dtype=str).fillna("")
    keep = {
        "accession": "uniprot_accession",
        "length": "up_length",
        "feature_transmembrane_count": "up_tm_count",
        "feature_signal_count": "up_signal_count",
        "feature_topo_extracellular_count": "up_topo_extracellular_count",
        "feature_lipidation_count": "up_lipidation_count",
        "feature_glycosylation_count": "up_glyc_count",
        "keywords": "up_keywords",
    }
    up = up[list(keep)].rename(columns=keep)
    for c in [
        "up_length",
        "up_tm_count",
        "up_signal_count",
        "up_topo_extracellular_count",
        "up_lipidation_count",
        "up_glyc_count",
    ]:
        up[c] = pd.to_numeric(up[c], errors="coerce")
    up = up.drop_duplicates(subset="uniprot_accession", keep="first")
    df = df.merge(up, on="uniprot_accession", how="left")

    # Derived binary topology features. NaN -> NaN (proteins not in the
    # UniProt surface-candidate file are treated as missing rather than
    # negative; the enrichment computation drops them).
    for col, src in [
        ("up_has_signal", "up_signal_count"),
        ("up_has_tm", "up_tm_count"),
        ("up_has_glyc", "up_glyc_count"),
        ("up_has_lipidation", "up_lipidation_count"),
        ("up_has_extracellular_topo", "up_topo_extracellular_count"),
    ]:
        df[col] = (df[src] > 0).astype("float")
        df.loc[df[src].isna(), col] = np.nan
    df["up_multi_pass"] = (df["up_tm_count"] > 1).astype("float")
    df.loc[df["up_tm_count"].isna(), "up_multi_pass"] = np.nan
    return df


def _derive_topology_class(df: pd.DataFrame) -> pd.DataFrame:
    """One-hot the mutually-exclusive topology buckets in TOPOLOGY_CLASS_ORDER.

    Priority order (first match wins): a GPI-anchored protein with a
    stray annotated TM still presents as GPI at the surface; a 7TM
    GPCR is grouped under the GPCR bucket rather than generic
    multi-pass-TM. Proteins outside the UniProt surface-candidate set
    (no keyword cell) get NaN across all topology classes — they fall
    into "missing" rather than being silently called negative.
    """
    kw = df["up_keywords"].fillna("")
    has_kw = kw.str.len() > 0
    kw_lower = kw.str.lower()

    is_gpi = kw_lower.str.contains("gpi-anchor", regex=False)
    is_gpcr_keyword = kw_lower.str.contains("g-protein coupled receptor", regex=False)
    is_intramembrane = kw_lower.str.contains("intramembrane", regex=False)
    is_secreted_kw = kw_lower.str.contains("secreted", regex=False)
    # Inner-leaflet lipid markers. Prenylation (farnesyl / geranylgeranyl,
    # C-terminal CAAX, e.g. KRAS, RhoA) and myristoylation (N-terminal
    # glycine, e.g. SRC, LCK) both anchor the protein to the cytoplasmic
    # leaflet of the plasma membrane — they are NOT surface-accessible.
    is_prenyl = kw_lower.str.contains("prenylation", regex=False)
    is_myristoyl = kw_lower.str.contains("myristate", regex=False)
    is_palmitoyl = kw_lower.str.contains("palmitate", regex=False)
    is_inner_leaflet_lipid = is_prenyl | is_myristoyl

    tm = df["up_tm_count"].fillna(0)
    sig = df["up_signal_count"].fillna(0)
    lip = df["up_lipidation_count"].fillna(0)

    klass = pd.Series([""] * len(df), index=df.index)
    # 1. GPI wins outright.
    klass = klass.mask((klass == "") & is_gpi, "topo_gpi_anchored")
    # 2. Intramembrane proteins (embedded but not crossing the bilayer).
    klass = klass.mask(
        (klass == "") & is_intramembrane & (tm == 0), "topo_intramembrane"
    )
    # 3. 7TM GPCR — multi-pass with the dedicated UniProt keyword.
    klass = klass.mask((klass == "") & is_gpcr_keyword & (tm >= 5), "topo_gpcr_7tm")
    # 4. Generic multi-pass TM.
    klass = klass.mask((klass == "") & (tm >= 2), "topo_multi_pass_tm")
    # 5. Single-pass TM (Type I/II/III).
    klass = klass.mask((klass == "") & (tm == 1), "topo_single_pass_tm")
    # 6. Signal peptide only — likely secreted.
    klass = klass.mask(
        (klass == "") & (sig >= 1) & (tm == 0) & (is_secreted_kw | (lip == 0)),
        "topo_signal_only_secreted",
    )
    # 7. Inner-leaflet lipid-anchored (prenyl / myristoyl, no TM, no signal).
    #    Captures the KRAS / SRC / RhoA / LCK class that GO over-calls
    #    as "surface" via the leaflet-agnostic "plasma membrane" GO term.
    klass = klass.mask(
        (klass == "") & is_inner_leaflet_lipid & (tm == 0) & (sig == 0),
        "topo_inner_leaflet_lipidated",
    )
    # 8. Palmitoylated-only (no prenyl / no myristoyl, no TM, no signal).
    #    Leaflet-ambiguous; kept as a separate bucket so it doesn't
    #    contaminate either anchor class.
    klass = klass.mask(
        (klass == "") & is_palmitoyl & (tm == 0) & (sig == 0),
        "topo_palmitoylated_only",
    )
    # 9. No TM, no signal, no lipid anchor → peripheral / intracellular.
    klass = klass.mask(
        (klass == "") & has_kw & (tm == 0) & (sig == 0), "topo_no_tm_no_signal"
    )

    # One-hot. Proteins without UniProt keyword data (~2,400 of v2)
    # get NaN across every topo_* column rather than zero.
    for name in TOPOLOGY_CLASS_ORDER:
        df[name] = (klass == name).astype("float")
        df.loc[~has_kw, name] = np.nan
    return df


def _join_deeptmhmm(df: pd.DataFrame) -> pd.DataFrame:
    """DeepTMHMM topology one-hot from the v1 candidate-universe TSV.

    v1 is the only source that already aligns DeepTMHMM predictions to
    uniprot_accession; pulling them here keeps the script self-contained
    instead of re-parsing the raw .3line file.
    """
    v1 = pd.read_csv(V1, sep="\t", dtype=str).fillna("")
    v1_subset = v1[["uniprot_accession", "deeptmhmm_label"]].drop_duplicates(
        subset="uniprot_accession", keep="first"
    )
    df = df.merge(v1_subset, on="uniprot_accession", how="left")
    for label, slug in [
        # DeepTMHMM "TM" class = TM without signal peptide. Renamed
        # to `deeptm_TM_NO_SP` so the feature label is unambiguous —
        # earlier `deeptm_TM` read as "any TM" which conflated with
        # `up_has_tm` (the broader UniProt-annotation flag that
        # covers BOTH TM-only and SP+TM proteins).
        ("TM", "deeptm_TM_NO_SP"),
        ("SP+TM", "deeptm_SP_plus_TM"),
        ("SP", "deeptm_SP_only"),
        ("BETA", "deeptm_BETA"),
        ("GLOB", "deeptm_GLOB"),
    ]:
        df[slug] = (df["deeptmhmm_label"] == label).astype("float")
        df.loc[df["deeptmhmm_label"].isna() | (df["deeptmhmm_label"] == ""), slug] = (
            np.nan
        )
    return df


def _join_hgnc_families(df: pd.DataFrame) -> pd.DataFrame:
    """Macro-family one-hots from HGNC ``gene_group``.

    HGNC ships ~700 fine-grained gene groups (e.g. "Olfactory receptors,
    family 4"). We collapse them into a handful of surface-relevant
    macros via case-insensitive substring patterns. A gene with multiple
    groups can be positive in multiple macros — each macro is its own
    independent binary feature.
    """
    hgnc = pd.read_csv(HGNC, sep="\t", dtype=str).fillna("")
    hgnc = hgnc[["hgnc_id", "gene_group"]].drop_duplicates(
        subset="hgnc_id", keep="first"
    )
    df = df.merge(hgnc, on="hgnc_id", how="left")
    gg = df["gene_group"].fillna("")
    gg_lower = gg.str.lower()
    has_hgnc = gg.str.len() > 0
    for name, patterns in HGNC_FAMILY_PATTERNS:
        hit = pd.Series(False, index=df.index)
        for pat in patterns:
            hit = hit | gg_lower.str.contains(pat.lower(), regex=False)
        df[name] = hit.astype("float")
        df.loc[~has_hgnc, name] = np.nan
    return df


def _join_schweke(df: pd.DataFrame) -> pd.DataFrame:
    sk = pd.read_csv(SCHWEKE, sep="\t", dtype=str).fillna("")
    sk = sk[["uniprot_accession", "schweke_homomer"]].copy()
    sk["schweke_homomer"] = (sk["schweke_homomer"] == "yes").astype(int)
    sk = sk.drop_duplicates(subset="uniprot_accession", keep="first")
    return df.merge(sk, on="uniprot_accession", how="left")


def build_features() -> pd.DataFrame:
    df = _load_v3()
    df = _join_uniprot_features(df)
    df = _derive_topology_class(df)
    df = _join_deeptmhmm(df)
    df = _join_hgnc_families(df)
    df = _join_schweke(df)
    return df
