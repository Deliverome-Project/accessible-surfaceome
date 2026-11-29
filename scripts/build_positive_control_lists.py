"""Build the three positive-control target lists for the surfaceome paper.

Sources:
  1. ADC = TheraSAbDab antibody-drug conjugates ∪ Open Targets MoA (all phases,
     antibody-binding rows; non-cytotoxic conjugates and family-expansion
     attributions filtered out).
  2. TCE = TheraSAbDab CD3-bispecifics + BiTE/DART platforms (derived; the
     resource has no TCE label of its own).
  3. ViralZone = human viral entry receptors (UniProt-anchored), pulled from
     the deliverome-internal repo's scrape.

For each list every target is resolved to a stable HGNC ID and joined against
candidate_universe_v3 to recover the per-DB surface flags + Sonnet verdicts.
Output: three augmented TSVs at ``data/processed/positive_controls/``, each
keyed on hgnc_id with hgnc_symbol/uniprot_acc/ensembl_gene/ncbi_gene_id +
5-DB flags + Sonnet (NCBI dual-pass) flag + per-target DETAIL columns so a
reader can evaluate WHAT each control is rather than only the yes/no flags:
ADC/TCE ``therapeutic`` (drug/antibody names), ADC ``adc_antigen`` +
``target_function`` (ADCdb), and viral ``viral_agent`` / ``viral_protein`` /
``viral_entry_mode`` (ViralZone).

Run (needs ``pyarrow`` to read the Open Targets parquets; not a project dep, so
pass it transiently):

    uv run --with pyarrow python scripts/build_positive_control_lists.py
"""

from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

import pandas as pd

from accessible_surfaceome.cloud.d1_client import D1Client
from accessible_surfaceome.env import load_env

_SCRIPT_DIR = str(Path(__file__).resolve().parent)
if _SCRIPT_DIR not in sys.path:
    sys.path.insert(0, _SCRIPT_DIR)

from _build_positive_control_lists_sources import (  # noqa: E402  # ty: ignore[import-not-found]
    _UNIPROT_RE,
    ADCDB_FN_NOISE,  # noqa: F401
    ADCDB_FUNCTIONS_TSV,
    ADCDB_NAME_NOISE,  # noqa: F401
    ADCDB_TSV,
    HALF_LIFE_BINDERS,
    NON_CYTOTOXIC_PAYLOADS,  # noqa: F401
    OT_BASE,  # noqa: F401
    OT_PAYLOAD_NAMES,
    OT_RELEASE,  # noqa: F401
    PREV_SYMBOL,  # noqa: F401
    THERA_URL,  # noqa: F401
    VZ_CSV,  # noqa: F401
    VZ_SOURCE_NOTE,  # noqa: F401
    _cluster_to_hgnc,
    _http_get,  # noqa: F401
    _is_consistent_target,  # noqa: F401
    _resolve_symbol,
    _target_clusters,
    _therasabdab_adc_mask,
    _therasabdab_tce_mask,
    collect_adcdb_hgncs,
    collect_open_targets_adc_hgncs,
    collect_therasabdab_hgncs,
    collect_viralzone_hgncs,
    pull_open_targets,
    pull_therasabdab,
    pull_viralzone,
)

REPO_ROOT = Path(__file__).resolve().parents[1]
CU_PATH = REPO_ROOT / "data/processed/candidate_universe/candidate_universe_v3.tsv"
COHORT_PATH = (
    REPO_ROOT / "data/external/ncbi_gene_info/Homo_sapiens.protein_coding.with_hgnc.tsv"
)
OUT_DIR = REPO_ROOT / "data/processed/positive_controls"
OUT_DIR.mkdir(parents=True, exist_ok=True)


def _load_cohort() -> tuple[pd.DataFrame, dict, dict, dict]:
    cohort = pd.read_csv(COHORT_PATH, sep="\t")
    nn = cohort.dropna(subset=["ensembl_gene"])
    sym_to_hgnc = dict(zip(cohort["gene_symbol"], cohort["hgnc_id"]))
    ensg_to_hgnc = dict(zip(nn["ensembl_gene"], nn["hgnc_id"]))
    ensg_to_sym = dict(zip(nn["ensembl_gene"], nn["gene_symbol"]))
    return cohort, sym_to_hgnc, ensg_to_hgnc, ensg_to_sym


# ----------------------------------------------------------------------
# Per-target DETAIL enrichment
# ----------------------------------------------------------------------
# The collect_* functions above return only the HGNC sets; the raw sources they
# read also carry the "what is this target" context (which drug / antigen /
# virus) that a reader needs to EVALUATE the positive-control list, not just see
# a yes/no DB flag. These helpers re-map the same raw rows to hgnc_id -> detail
# so ``main`` can attach the columns. Keyed on hgnc_id; a gene absent from a map
# just gets an empty cell. Values are de-duplicated + capped so cells stay sane.


def _uniq_join(values, *, limit: int = 6) -> str:
    """Join unique non-empty stripped values with '; ' (capped)."""
    seen: list[str] = []
    for v in values:
        if v is None or (isinstance(v, float) and pd.isna(v)):
            continue
        s = str(v).strip()
        if s and s.lower() != "nan" and s not in seen:
            seen.append(s)
    if len(seen) > limit:
        seen = seen[:limit] + [f"(+{len(seen) - limit} more)"]
    return "; ".join(seen)


def viralzone_detail(vz: pd.DataFrame, cu: pd.DataFrame) -> dict[str, dict]:
    """hgnc_id -> {viral_agent, viral_protein, viral_entry_mode} from ViralZone."""
    uni_to_hgnc = dict(zip(cu["uniprot_acc"].dropna(), cu["hgnc_id"]))
    acc: dict[str, dict[str, list]] = {}
    for _, r in vz.iterrows():
        for a in _UNIPROT_RE.findall(str(r.get("Receptor", ""))):
            h = uni_to_hgnc.get(a)
            if not h:
                continue
            d = acc.setdefault(
                h, {"viral_agent": [], "viral_protein": [], "viral_entry_mode": []}
            )
            d["viral_agent"].append(r.get("Virus"))
            # "VP1, P03089" -> keep the protein name, drop the accession suffix.
            d["viral_protein"].append(str(r.get("Viral protein", "")).split(",")[0])
            d["viral_entry_mode"].append(r.get("entry mode"))
    return {h: {k: _uniq_join(v) for k, v in d.items()} for h, d in acc.items()}


def therasabdab_detail(
    df: pd.DataFrame, mask: pd.Series, sym_to_hgnc: dict
) -> dict[str, list]:
    """hgnc_id -> [therapeutic name(s)] for the rows passing ``mask``. The
    drug/antibody name is in the 'Therapeutic' column; fall back if renamed."""
    name_col = next(
        (c for c in ("Therapeutic", "Therapeutic Name", "Name") if c in df.columns),
        None,
    )
    acc: dict[str, list] = {}
    for _, r in df.loc[mask].iterrows():
        thera = r.get(name_col) if name_col else None
        for cluster in _target_clusters(r.get("Target")):
            if cluster.split("/")[0].strip().upper() in HALF_LIFE_BINDERS:
                continue
            h = _cluster_to_hgnc(cluster, sym_to_hgnc)
            if h:
                acc.setdefault(h, []).append(thera)
    return acc


def adcdb_detail(sym_to_hgnc: dict) -> dict[str, dict]:
    """hgnc_id -> {adc_antigen, target_function} from ADCdb (antigen name +
    curator function text). Same first-parenthesized-symbol routing as
    ``collect_adcdb_hgncs`` so multi-target antigens map to the primary gene."""
    if not ADCDB_TSV.is_file():
        return {}
    df = pd.read_csv(ADCDB_TSV, sep="\t")
    multi_re = re.compile(r";\s")
    first_sym_re = re.compile(r"\(([A-Z0-9][A-Z0-9-]{1,12})\)")

    def first_sym(s):
        if not isinstance(s, str) or not multi_re.search(s):
            return None
        m = first_sym_re.search(multi_re.split(s, maxsplit=1)[0])
        return m.group(1) if m else None

    multi_mask = df["antigen_name"].fillna("").apply(lambda s: bool(multi_re.search(s)))
    df.loc[multi_mask, "gene_symbol_inline"] = df.loc[multi_mask, "antigen_name"].apply(
        first_sym
    )
    fn: dict = {}
    if ADCDB_FUNCTIONS_TSV.is_file():
        ff = pd.read_csv(ADCDB_FUNCTIONS_TSV, sep="\t")
        fn = dict(zip(ff["adcdb_tar_id"], ff["function_text"]))
    out: dict[str, dict] = {}
    for _, r in df.iterrows():
        sym = r.get("gene_symbol_inline")
        if pd.isna(sym):
            continue
        h = _resolve_symbol(str(sym).strip(), sym_to_hgnc)
        if not h:
            continue
        d = out.setdefault(h, {"adc_antigen": [], "target_function": []})
        d["adc_antigen"].append(r.get("antigen_name"))
        d["target_function"].append(fn.get(r.get("adcdb_tar_id")))
    return {
        h: {k: _uniq_join(v, limit=2) for k, v in d.items()} for h, d in out.items()
    }


def open_targets_drug_detail(
    mol: pd.DataFrame, moa: pd.DataFrame, ensg_to_hgnc: dict
) -> dict[str, list]:
    """hgnc_id -> [ADC drug name(s)] from Open Targets drug_molecule × MoA."""
    id_to_name = dict(zip(mol["id"], mol.get("name", pd.Series(dtype=str))))
    adcs = set(mol[mol["drugType"] == "Antibody drug conjugate"]["id"])
    moa_ab = moa[~moa["targetName"].isin(OT_PAYLOAD_NAMES)]
    acc: dict[str, list] = {}
    for _, row in moa_ab.iterrows():
        cids = row["chemblIds"]
        if cids is None or len(cids) == 0:
            continue
        adc_cids = [c for c in cids if c in adcs]
        if not adc_cids:
            continue
        for t in row["targets"] if row["targets"] is not None else []:
            h = ensg_to_hgnc.get(t)
            if not h:
                continue
            for cid in adc_cids:
                acc.setdefault(h, []).append(id_to_name.get(cid))
    return acc


# ----------------------------------------------------------------------
# Sonnet dual-pass via D1
# ----------------------------------------------------------------------


def fetch_sonnet_dual_positive() -> set[str]:
    """Return the set of gene symbols positive in any of the three full-genome
    Sonnet runs: NCBI v1, NCBI v2, OR the PubMed-augmented rescue pass.

    Positive = predicted_verdict in {yes, contextual}. Matches the universe
    v3 build's Sonnet inclusion rule exactly (see
    ``scripts/build_candidate_universe_v3.py``): a gene appears in v3
    as ``source='sonnet_only'`` whenever any of these three passes caught
    it — so we count it as a Sonnet positive here too.

    Earlier versions excluded the PubMed pass; that under-counted rescues
    (e.g. KLK2, which only the PubMed pass caught, was systematically
    omitted from the rescue list while still appearing in v3).
    """
    load_env()
    with D1Client() as d1:
        rows = d1.query(
            """
            SELECT DISTINCT gene_symbol FROM triage_run
            WHERE run_id IN ('genome_full_sonnet_ncbi_v1',
                             'genome_full_sonnet_ncbi_v2',
                             'genome_full_sonnet_pubmed_ncbi_v1')
              AND predicted_verdict IN ('yes', 'contextual');
            """,
            [],
        )
    return {r["gene_symbol"] for r in rows}


# ----------------------------------------------------------------------
# Output build
# ----------------------------------------------------------------------


def build_indicator_df(
    hgnc_set: set[str],
    cu: pd.DataFrame,
    cohort: pd.DataFrame,
    sonnet_pos_hgnc: set[str],
) -> pd.DataFrame:
    """Build the augmented indicator TSV for one category.

    All five per-DB flags (UniProt / GO / HPA / SURFY / CSPA) and
    ``n_db_votes`` are read directly from ``candidate_universe_v3``, whose
    ``*_flag`` columns already carry the SurfaceBench-optimized cutoffs (the
    optimization is applied upstream in the v3 build).
    """
    cu_by_hgnc = cu.set_index("hgnc_id")
    cohort_by_hgnc = cohort.set_index("hgnc_id")
    rows = []
    for h in sorted(hgnc_set):
        in_cu = h in cu_by_hgnc.index
        in_cohort = h in cohort_by_hgnc.index
        rec = {"hgnc_id": h}
        if in_cohort:
            cr = cohort_by_hgnc.loc[h]
            cr = cr.iloc[0] if isinstance(cr, pd.DataFrame) else cr
            rec["hgnc_symbol"] = cr.get("gene_symbol")
            rec["ensembl_gene"] = cr.get("ensembl_gene")
            rec["ncbi_gene_id"] = cr.get("ncbi_gene_id")
        if in_cu:
            cr = cu_by_hgnc.loc[h]
            cr = cr.iloc[0] if isinstance(cr, pd.DataFrame) else cr
            rec["uniprot_acc"] = cr.get("uniprot_acc")
            for db in ("uniprot", "go", "hpa", "surfy", "cspa"):
                rec[f"{db}_flag"] = int(cr.get(f"{db}_flag", 0))
            rec["n_db_votes"] = int(cr.get("n_db_votes", 0))
        else:
            rec.setdefault("uniprot_acc", None)
            for db in ("uniprot", "go", "hpa", "surfy", "cspa"):
                rec[f"{db}_flag"] = 0
            rec["n_db_votes"] = 0
        rec["sonnet_full_flag"] = int(h in sonnet_pos_hgnc)
        rows.append(rec)
    return pd.DataFrame(rows)


def main() -> None:
    argparse.ArgumentParser(
        description=__doc__,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    ).parse_args()  # no options; makes --help work and rejects stray argv
    print("=== Loading cohort + candidate universe ===")
    cohort, sym_to_hgnc, ensg_to_hgnc, ensg_to_sym = _load_cohort()
    cohort_desc = dict(zip(cohort["ensembl_gene"].dropna(), cohort["description"]))
    cu = pd.read_csv(CU_PATH, sep="\t")
    sym_to_hgnc_cu = dict(zip(cu["gene_symbol"], cu["hgnc_id"]))

    print("=== Sonnet dual-pass positives from D1 ===")
    sonnet_pos = fetch_sonnet_dual_positive()
    sonnet_pos_hgnc = {sym_to_hgnc_cu[s] for s in sonnet_pos if s in sym_to_hgnc_cu}
    sonnet_pos_hgnc |= {
        sym_to_hgnc[s]
        for s in sonnet_pos
        if s in sym_to_hgnc and s not in sym_to_hgnc_cu
    }
    print(f"  Sonnet dual-pass positive HGNCs: {len(sonnet_pos_hgnc)}")

    print("=== ADC ===")
    df_t = pull_therasabdab()
    mol, moa = pull_open_targets()
    adc_mask = _therasabdab_adc_mask(df_t)
    tdab_adc = collect_therasabdab_hgncs(df_t, adc_mask, sym_to_hgnc)
    ot_adc = collect_open_targets_adc_hgncs(
        mol, moa, ensg_to_hgnc, ensg_to_sym, cohort_desc
    )
    adcdb_adc = collect_adcdb_hgncs(sym_to_hgnc)
    adc_union = tdab_adc | ot_adc | adcdb_adc
    print(
        f"  TheraSAbDab ADC HGNCs: {len(tdab_adc)}; "
        f"Open Targets ADC HGNCs: {len(ot_adc)}; "
        f"ADCdb HGNCs: {len(adcdb_adc)};  union: {len(adc_union)}"
    )
    # Per-HGNC ADC-source provenance, priority TheraSAbDab > Open Targets > ADCdb.
    # Used by the figure script to stack each ADC bar by source.
    adc_source = {}
    for h in adc_union:
        if h in tdab_adc:
            adc_source[h] = "TheraSAbDab"
        elif h in ot_adc:
            adc_source[h] = "Open Targets"
        else:
            adc_source[h] = "ADCdb"

    print("=== TCE ===")
    tce_mask = _therasabdab_tce_mask(df_t)
    tce = collect_therasabdab_hgncs(df_t, tce_mask, sym_to_hgnc)
    print(f"  TheraSAbDab TCE HGNCs: {len(tce)}")

    print("=== ViralZone ===")
    vz = pd.DataFrame()
    try:
        vz = pull_viralzone()
        vz_set = collect_viralzone_hgncs(vz, cu)
    except Exception as e:
        print(f"  WARN: ViralZone fetch failed ({e}); skipping. The published")
        print("        TSV must be checked in manually — read from")
        print("        deliverome-internal LFS.")
        vz_set = set()
    print(f"  ViralZone HGNCs: {len(vz_set)}")

    print("=== Per-target detail (therapeutic / antigen / viral context) ===")
    vz_det = viralzone_detail(vz, cu) if vz_set else {}
    adcdb_det = adcdb_detail(sym_to_hgnc)
    ot_det = open_targets_drug_detail(mol, moa, ensg_to_hgnc)
    adc_thera = therasabdab_detail(df_t, adc_mask, sym_to_hgnc)
    tce_thera = therasabdab_detail(df_t, tce_mask, sym_to_hgnc)
    print(
        f"  detail maps — ADC therapeutic:{len(adc_thera)} ADCdb:{len(adcdb_det)} "
        f"OT:{len(ot_det)} TCE therapeutic:{len(tce_thera)} VZ:{len(vz_det)}"
    )

    per_set = {}
    for label, hgnc_set in [("ADC", adc_union), ("TCE", tce), ("VZ", vz_set)]:
        out = OUT_DIR / f"positive_control_{label}.tsv"
        df_out = build_indicator_df(hgnc_set, cu, cohort, sonnet_pos_hgnc)
        if label == "ADC":
            df_out["adc_source"] = df_out["hgnc_id"].map(adc_source)
            df_out["therapeutic"] = df_out["hgnc_id"].map(
                lambda h: _uniq_join(adc_thera.get(h, []) + ot_det.get(h, []))
            )
            df_out["adc_antigen"] = df_out["hgnc_id"].map(
                lambda h: adcdb_det.get(h, {}).get("adc_antigen", "")
            )
            df_out["target_function"] = df_out["hgnc_id"].map(
                lambda h: adcdb_det.get(h, {}).get("target_function", "")
            )
        elif label == "TCE":
            df_out["therapeutic"] = df_out["hgnc_id"].map(
                lambda h: _uniq_join(tce_thera.get(h, []))
            )
        elif label == "VZ":
            df_out["viral_agent"] = df_out["hgnc_id"].map(
                lambda h: vz_det.get(h, {}).get("viral_agent", "")
            )
            df_out["viral_protein"] = df_out["hgnc_id"].map(
                lambda h: vz_det.get(h, {}).get("viral_protein", "")
            )
            df_out["viral_entry_mode"] = df_out["hgnc_id"].map(
                lambda h: vz_det.get(h, {}).get("viral_entry_mode", "")
            )
        df_out.to_csv(out, sep="\t", index=False)
        per_set[label] = df_out
        print(f"  Wrote {out} ({len(df_out)} rows)")

    # Long-form combined TSV — one row per (category × gene) so the user can
    # grep / filter / sort across all three positive-control sets without
    # joining three files. Also useful for the figure's tidy seaborn pipeline.
    combined = pd.concat(
        [df.assign(category=label) for label, df in per_set.items()],
        ignore_index=True,
    )
    col_order = [
        "category",
        "hgnc_id",
        "hgnc_symbol",
        "uniprot_acc",
        "ensembl_gene",
        "ncbi_gene_id",
    ] + [
        "uniprot_flag",
        "go_flag",
        "hpa_flag",
        "surfy_flag",
        "cspa_flag",
        "n_db_votes",
        "sonnet_full_flag",
        "adc_source",
        # per-target detail so a reader can evaluate WHAT each control is,
        # not just the yes/no flags (ADC/TCE drug + antigen/function; viral
        # agent + entry mode). Category-specific: empty where not applicable.
        "therapeutic",
        "adc_antigen",
        "target_function",
        "viral_agent",
        "viral_protein",
        "viral_entry_mode",
    ]
    combined = combined[[c for c in col_order if c in combined.columns]]
    combined_path = OUT_DIR / "positive_control_long.tsv"
    combined.to_csv(combined_path, sep="\t", index=False)
    print(
        f"  Wrote {combined_path} ({len(combined)} rows across {combined['category'].nunique()} categories)"
    )

    # Per-(category, source) coverage summary — exactly the table the figure
    # renders. Keeps the headline numbers checked-in alongside the per-gene
    # data so a reviewer can verify counts without re-running anything.
    sources = {
        "UniProt": "uniprot_flag",
        "GO": "go_flag",
        "HPA": "hpa_flag",
        "SURFY": "surfy_flag",
        "CSPA": "cspa_flag",
        "Sonnet": "sonnet_full_flag",
    }
    summary_rows = []
    for label, df in per_set.items():
        n_total = len(df)
        for src, col in sources.items():
            n = int(df[col].astype(int).sum())
            summary_rows.append(
                {
                    "category": label,
                    "source": src,
                    "n_in_source": n,
                    "n_total": n_total,
                    "pct_in_source": round(n / n_total * 100, 1) if n_total else 0.0,
                }
            )
    summary_path = OUT_DIR / "positive_control_db_coverage_summary.tsv"
    pd.DataFrame(summary_rows).to_csv(summary_path, sep="\t", index=False)
    print(f"  Wrote {summary_path} ({len(summary_rows)} rows)")


if __name__ == "__main__":
    main()
