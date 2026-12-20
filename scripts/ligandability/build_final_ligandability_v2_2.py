"""Build final calibrated Full-Surfaceome Ligandability v2.2 scores (5,317 canonical human genes).

Integrates:
  - Universal v2.2 site percentiles (`surfaceome_site_scores_v2_2.tsv`, zero MaSIF bias between L1 and non-L1)
  - Frozen 48-target paired BoltzGen VHH vs Minibinder benchmark (`boltzgen_paired_48.tsv`)
  - Empirical compact multi-TM homomer subunit-interface feature (`compact_mtm_homomer`), verified by LOO-CV
  - Refined v2.2 honest modality & difficulty tiers:
      * Dual-Tractable
      * VHH-Preferred
      * Minibinder-Preferred
      * Challenging          (scored proteins with max(L_vhh, L_mb) < 45)
      * Disordered_ECD       (n_ec >= 30 and n_ec_struct < 25, e.g. SPN, XG, SDC1, ARMH4, PTPRA)
      * Minimal_ECD          (n_ec < 30 and n_ec_struct < 15, e.g. TMEM169, SMIM7, TRPV1)
      * Needs_Topology_Review (dtm2 discordant or unverified Type-II flip with minimal EC)
      * No_AFDB_Structure    (missing structure on AFDB)
  - Updated evolvable `track_registry_v2_2.json`
"""

from __future__ import annotations

import argparse
import collections as C
import csv
import json
import math
from pathlib import Path

import numpy as np
from scipy import stats
from sklearn.linear_model import LogisticRegression, Ridge
from sklearn.metrics import roc_auc_score
from sklearn.model_selection import LeaveOneOut
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import StandardScaler


def _clip01(x: float) -> float:
    return max(0.0, min(1.0, x))


def _build_prot_features(r: dict[str, str]) -> np.ndarray:
    ntm = int(r["n_tm"])
    ec = float(r["n_ec"])
    vhh_p = float(r["vhh_pct"])
    mb_p = float(r["mb_pct"])
    mem = float(r["best_patch_mem_A"]) if r.get("best_patch_mem_A") else 60.0
    mem = min(mem, 60.0)
    compact_mtm = 1.0 if (ntm > 1 and ec < 150.0) else 0.0
    is_hom = (r.get("schweke_homomer") == "1") or (r.get("uniprot_homomer") == "1")
    compact_mtm_hom = 1.0 if (compact_mtm > 0.5 and is_hom) else 0.0
    return np.array([vhh_p, mb_p, math.log1p(ec), mem, compact_mtm, compact_mtm_hom], dtype=np.float64)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--site-scores-tsv", required=True)
    ap.add_argument("--boltzgen-paired-tsv", required=True)
    ap.add_argument("--site-report-json", required=True)
    ap.add_argument("--out-dir", default="data/analysis/ligandability_v2_2")
    args = ap.parse_args()

    out_dir = Path(args.out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)

    site_rows = list(csv.DictReader(open(args.site_scores_tsv), delimiter="\t"))
    site_by_acc = {r["uniprot_acc"]: r for r in site_rows}
    site_by_sym = {r["hgnc_symbol"]: r for r in site_rows if r.get("hgnc_symbol")}
    p48_raw = list(csv.DictReader(open(args.boltzgen_paired_tsv), delimiter="\t"))
    site_report = json.load(open(args.site_report_json))

    # Match all 48 BoltzGen targets to canonical v2.2 site rows (accession first, HGNC symbol fallback for isoforms like LSR)
    p48_rows = []
    bg_by_acc: dict[str, dict[str, str]] = {}
    matched_site_rows = []
    missing_48 = []
    for r in p48_raw:
        acc = r["uniprot_acc"].split("-")[0]
        sr = site_by_acc.get(acc) or site_by_sym.get(r["gene_symbol"])
        if sr and sr["vhh_pct"] != "":
            p48_rows.append(r)
            matched_site_rows.append(sr)
            bg_by_acc[sr["uniprot_acc"]] = r
        else:
            missing_48.append((r["gene_symbol"], acc))
    print(f"[v2.2] Matched {len(p48_rows)}/{len(p48_raw)} BoltzGen calibration targets (missing={missing_48})")

    X48 = np.vstack([_build_prot_features(sr) for sr in matched_site_rows])
    y_vhh = np.array([float(r["bg_vhh_top5_iptm_ec"]) for r in p48_rows])
    y_mb = np.array([float(r["bg_mb_top5_iptm_ec"]) for r in p48_rows])
    y_win = (y_vhh > y_mb).astype(int)
    y_mb_hit = np.array([1 if int(r["bg_mb_pass_mod_ec"]) > 0 else 0 for r in p48_rows])

    # Feature subsets:
    # 0: vhh_pct, 1: mb_pct, 2: log1p(n_ec), 3: mem_A, 4: compact_mtm, 5: compact_mtm_hom
    idx_vhh = [0, 3]
    idx_mb_base = [1, 2, 3, 4]
    idx_mb_hom = [1, 2, 3, 4, 5]
    idx_win = [0, 1, 2, 3, 4, 5]

    loo = LeaveOneOut()
    oof_v = np.zeros(len(p48_rows))
    oof_m_base = np.zeros(len(p48_rows))
    oof_m_hom = np.zeros(len(p48_rows))
    oof_w = np.zeros(len(p48_rows))
    oof_mhit = np.zeros(len(p48_rows))

    for tr, te in loo.split(X48):
        mv = Pipeline([("sc", StandardScaler()), ("rg", Ridge(alpha=10.0))]).fit(X48[tr][:, idx_vhh], y_vhh[tr])
        mm_b = Pipeline([("sc", StandardScaler()), ("rg", Ridge(alpha=5.0))]).fit(X48[tr][:, idx_mb_base], y_mb[tr])
        mm_h = Pipeline([("sc", StandardScaler()), ("rg", Ridge(alpha=5.0))]).fit(X48[tr][:, idx_mb_hom], y_mb[tr])
        mw = Pipeline([("sc", StandardScaler()), ("lr", LogisticRegression(C=0.5))]).fit(X48[tr][:, idx_win], y_win[tr])
        mh = Pipeline([("sc", StandardScaler()), ("lr", LogisticRegression(C=0.5))]).fit(X48[tr][:, idx_mb_hom], y_mb_hit[tr])
        oof_v[te] = mv.predict(X48[te][:, idx_vhh])
        oof_m_base[te] = mm_b.predict(X48[te][:, idx_mb_base])
        oof_m_hom[te] = mm_h.predict(X48[te][:, idx_mb_hom])
        oof_w[te] = mw.predict_proba(X48[te][:, idx_win])[:, 1]
        oof_mhit[te] = mh.predict_proba(X48[te][:, idx_mb_hom])[:, 1]

    mtm_mask = X48[:, 4] > 0.5
    cv_metrics = {
        "n_calibration_targets": len(p48_rows),
        "vhh_site_pct_spearman_all48": round(float(stats.spearmanr(y_vhh, X48[:, 0])[0]), 3),
        "vhh_site_pct_spearman_all48_p": float(f"{stats.spearmanr(y_vhh, X48[:, 0])[1]:.2e}"),
        "vhh_site_pct_spearman_compact_mtm": round(float(stats.spearmanr(y_vhh[mtm_mask], X48[mtm_mask, 0])[0]), 3),
        "vhh_site_pct_spearman_compact_mtm_p": float(f"{stats.spearmanr(y_vhh[mtm_mask], X48[mtm_mask, 0])[1]:.2e}"),
        "vhh_protein_iptm_loo_spearman": round(float(stats.spearmanr(y_vhh, oof_v)[0]), 3),
        "vhh_protein_iptm_loo_p": float(f"{stats.spearmanr(y_vhh, oof_v)[1]:.2e}"),
        "mb_base_iptm_loo_spearman": round(float(stats.spearmanr(y_mb, oof_m_base)[0]), 3),
        "mb_base_iptm_loo_pearson": round(float(stats.pearsonr(y_mb, oof_m_base)[0]), 3),
        "mb_hom_iptm_loo_spearman": round(float(stats.spearmanr(y_mb, oof_m_hom)[0]), 3),
        "mb_hom_iptm_loo_pearson": round(float(stats.pearsonr(y_mb, oof_m_hom)[0]), 3),
        "mb_hom_iptm_loo_p": float(f"{stats.spearmanr(y_mb, oof_m_hom)[1]:.2e}"),
        "mb_mod_hit_loo_auroc": round(float(roc_auc_score(y_mb_hit, oof_mhit)), 3),
        "vhh_beats_mb_loo_auroc": round(float(roc_auc_score(y_win, oof_w)), 3),
    }

    # Fit final protein-level models on all matched paired BoltzGen targets
    mod_v = Pipeline([("sc", StandardScaler()), ("rg", Ridge(alpha=10.0))]).fit(X48[:, idx_vhh], y_vhh)
    mod_m = Pipeline([("sc", StandardScaler()), ("rg", Ridge(alpha=5.0))]).fit(X48[:, idx_mb_hom], y_mb)
    mod_m_nohom = Pipeline([("sc", StandardScaler()), ("rg", Ridge(alpha=5.0))]).fit(X48[:, idx_mb_base], y_mb)
    mod_w = Pipeline([("sc", StandardScaler()), ("lr", LogisticRegression(C=0.5))]).fit(X48[:, idx_win], y_win)
    mod_mhit = Pipeline([("sc", StandardScaler()), ("lr", LogisticRegression(C=0.5))]).fit(X48[:, idx_mb_hom], y_mb_hit)

    # Extract transparent learned coefficients (standardized)
    mb_coef = dict(zip(["mb_pct", "log1p_ec", "mem_A", "compact_mtm", "compact_mtm_hom"], [round(float(c), 4) for c in mod_m.named_steps["rg"].coef_]))
    vhh_coef = dict(zip(["vhh_pct", "mem_A"], [round(float(c), 4) for c in mod_v.named_steps["rg"].coef_]))
    win_coef = dict(zip(["vhh_pct", "mb_pct", "log1p_ec", "mem_A", "compact_mtm", "compact_mtm_hom"], [round(float(c), 4) for c in mod_w.named_steps["lr"].coef_[0]]))

    # Score all 5,317 canonical human surfaceome proteins
    out_rows = []
    tier_counts = C.Counter()
    tier_by_tm = C.defaultdict(C.Counter)
    tier_l1 = C.Counter()
    tier_non_l1 = C.Counter()

    for r in site_rows:
        acc = r["uniprot_acc"]
        ntm = int(r["n_tm"])
        tmc = r["tm_class"]
        n_ec = int(r["n_ec"])
        n_ec_s = int(r["n_ec_struct"])
        has_struct = r["has_structure"] == "1"
        topo_src = r["topology_source"]
        topo_notes = r.get("topology_notes") or ""
        is_sch = r["schweke_homomer"] == "1"
        is_uph = r["uniprot_homomer"] == "1"
        is_hom = is_sch or is_uph
        is_compact_mtm_hom = (ntm > 1 and n_ec < 150 and is_hom)
        bg = bg_by_acc.get(acc)

        flags = []
        if topo_src == "deeptmhmm_v1_uniprot_type2_repaired":
            flags.append("type2_topology_repaired")
        elif topo_src == "deeptmhmm_v1_dtm2_discordant":
            flags.append("dtm2_orientation_discordant")
        elif topo_src == "deeptmhmm_v1_uniprot_discordant":
            flags.append("uniprot_multi_tm_discordant")
        if "possible_type2_flip_unverified" in topo_notes:
            flags.append("possible_type2_flip_unverified")
        if r.get("afdb_fragmented_gt2700") == "1":
            flags.append("afdb_fragmented_gt2700")
        if is_sch:
            flags.append("schweke_homomer")
        if is_compact_mtm_hom:
            flags.append("oligomeric_subunit_interface_risk")

        common = {
            "hgnc_id": r["hgnc_id"],
            "hgnc_symbol": r["hgnc_symbol"],
            "uniprot_acc": acc,
            "ensembl_gene": r["ensembl_gene"],
            "ncbi_gene_id": r["ncbi_gene_id"],
            "in_l1": r["in_l1"],
            "l1_cid": r["l1_cid"],
            "in_deep_dive_cohort": r["in_deep_dive_cohort"],
            "triage_surface_yes": r["triage_surface_yes"],
            "topology_source": topo_src,
            "tm_class": tmc,
            "n_tm": ntm,
            "protein_length": r["protein_length"],
            "n_ec": n_ec,
            "n_ec_struct": n_ec_s,
            "ec_struct_frac": r["ec_struct_frac"],
            "vhh_site_pct": r["vhh_pct"],
            "mb_site_pct": r["mb_pct"],
            "vhh_top_anchor": r["vhh_top_anchor"],
            "mb_top_anchor": r["mb_top_anchor"],
        }

        # Determine unscored / structurally disordered / minimal-ECD categories cleanly!
        unscored_tier = None
        if not has_struct:
            unscored_tier = "No_AFDB_Structure"
        elif tmc == "0-TM" and n_ec == 0:
            unscored_tier = "Globular_No_Signal_0TM"
        elif (topo_src == "deeptmhmm_v1_dtm2_discordant" or "possible_type2_flip_unverified" in topo_notes) and n_ec_s < 15:
            unscored_tier = "Needs_Topology_Review"
        elif n_ec < 30 and n_ec_s < 15:
            unscored_tier = "Minimal_ECD"
        elif n_ec >= 30 and n_ec_s < 25:
            if n_ec_s < 10 or r["vhh_pct"] == "":
                unscored_tier = "Disordered_ECD"

        if unscored_tier is not None:
            tier_counts[unscored_tier] += 1
            tier_by_tm[tmc][unscored_tier] += 1
            if r["in_l1"] == "1":
                tier_l1[unscored_tier] += 1
            else:
                tier_non_l1[unscored_tier] += 1
            out_rows.append({
                **common,
                "pred_vhh_iptm": "", "pred_mb_iptm": "",
                "L_vhh_score": "", "L_mb_score": "", "L_mb_raw_nohom": "",
                "p_vhh_beats_mb": "", "p_mb_hit_40": "",
                "recommended_modality": unscored_tier,
                "evidence_tier": unscored_tier,
                "risk_flags": ",".join(flags),
                "has_exp_vhh": r["has_exp_vhh"], "has_exp_fab": r["has_exp_fab"],
                "has_bindome": r["has_bindome"], "has_surface_bind": r["has_surface_bind"],
                "bg_vhh_top5_iptm_ec": bg["bg_vhh_top5_iptm_ec"] if bg else "",
                "bg_mb_top5_iptm_ec": bg["bg_mb_top5_iptm_ec"] if bg else "",
            })
            continue

        plddt = float(r["best_patch_plddt"]) if r.get("best_patch_plddt") else 80.0
        ngly = float(r["best_patch_nglycan_A"]) if r.get("best_patch_nglycan_A") else 25.0
        mem = float(r["best_patch_mem_A"]) if r.get("best_patch_mem_A") else 60.0

        if plddt < 75.0:
            flags.append("low_plddt_patch")
        if ngly < 12.0:
            flags.append("glycan_proximal")
        if ntm > 0 and mem < 15.0:
            flags.append("membrane_proximal")
        if n_ec >= 30 and n_ec_s < 25:
            flags.append("disordered_ecd")

        xf = _build_prot_features(r).reshape(1, -1)
        pred_v_ip = float(mod_v.predict(xf[:, idx_vhh])[0])
        pred_m_ip = float(mod_m.predict(xf[:, idx_mb_hom])[0])
        pred_m_raw = float(mod_m_nohom.predict(xf[:, idx_mb_base])[0])
        p_win = float(mod_w.predict_proba(xf[:, idx_win])[0, 1])
        p_mhit = float(mod_mhit.predict_proba(xf[:, idx_mb_hom])[0, 1])

        gly_pen = 8.0 if ngly < 12.0 else 0.0
        l_vhh = round(max(0.0, min(100.0, 100.0 * _clip01((pred_v_ip - 0.20) / 0.30) - gly_pen)), 1)
        l_mb = round(max(0.0, min(100.0, 100.0 * _clip01((pred_m_ip - 0.15) / 0.50) - gly_pen)), 1)
        l_mb_raw = round(max(0.0, min(100.0, 100.0 * _clip01((pred_m_raw - 0.15) / 0.50) - gly_pen)), 1)

        # Refined v2.2 honest modality & difficulty tiering:
        if n_ec >= 30 and n_ec_s < 25:
            rec_mod = "Disordered_ECD"
        elif max(l_vhh, l_mb) < 45.0:
            rec_mod = "Challenging"
        elif l_vhh >= 45.0 and l_mb >= 55.0:
            rec_mod = "Dual-Tractable"
        elif p_win >= 0.60 and l_vhh >= 45.0:
            rec_mod = "VHH-Preferred"
        elif p_win <= 0.40 and l_mb >= 45.0:
            rec_mod = "Minibinder-Preferred"
        else:
            rec_mod = "VHH-Preferred" if p_win >= 0.50 else "Minibinder-Preferred"

        if bg and (int(r["has_exp_vhh"]) or int(r["has_exp_fab"])):
            ev = "Experimental+BoltzGen"
        elif bg:
            ev = "BoltzGen-Calibrated"
        elif int(r["has_exp_vhh"]) or int(r["has_exp_fab"]) or int(r["has_bindome"]):
            ev = "Experimental/Bindome+Tracks"
        else:
            ev = "Structural-Tracks-Only"

        tier_counts[rec_mod] += 1
        tier_by_tm[tmc][rec_mod] += 1
        if r["in_l1"] == "1":
            tier_l1[rec_mod] += 1
        else:
            tier_non_l1[rec_mod] += 1

        out_rows.append({
            **common,
            "pred_vhh_iptm": round(pred_v_ip, 3),
            "pred_mb_iptm": round(pred_m_ip, 3),
            "L_vhh_score": l_vhh,
            "L_mb_score": l_mb,
            "L_mb_raw_nohom": l_mb_raw,
            "p_vhh_beats_mb": round(p_win, 3),
            "p_mb_hit_40": round(p_mhit, 3),
            "recommended_modality": rec_mod,
            "evidence_tier": ev,
            "risk_flags": ",".join(flags),
            "has_exp_vhh": r["has_exp_vhh"], "has_exp_fab": r["has_exp_fab"],
            "has_bindome": r["has_bindome"], "has_surface_bind": r["has_surface_bind"],
            "bg_vhh_top5_iptm_ec": bg["bg_vhh_top5_iptm_ec"] if bg else "",
            "bg_mb_top5_iptm_ec": bg["bg_mb_top5_iptm_ec"] if bg else "",
        })

    out_tsv = out_dir / "surfaceome_ligandability_v2_2.tsv"
    with open(out_tsv, "w", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=list(out_rows[0].keys()), delimiter="\t")
        w.writeheader()
        w.writerows(out_rows)

    registry = {
        "schema_version": "surfaceome-ligandability-v2.2",
        "scope": "Full canonical human surfaceome (5,317 genes: L1 + non-L1)",
        "updated_at": "2026-11-30",
        "site_calibration_report": site_report,
        "protein_calibration_loo_cv": cv_metrics,
        "protein_model_std_coefs": {
            "vhh_ridge": vhh_coef,
            "mb_ridge_with_homomer": mb_coef,
            "vhh_vs_mb_logreg": win_coef,
        },
        "tier_counts_all": dict(tier_counts),
        "tier_counts_by_tm": {k: dict(v) for k, v in tier_by_tm.items()},
        "tier_counts_l1": dict(tier_l1),
        "tier_counts_non_l1": dict(tier_non_l1),
        "tracks": [
            {"name": "biophysics_v1", "status": "active_universal", "coverage": f"{site_report['n_loaded_structures']}/{site_report['n_manifest']}", "cost_per_3000_usd": "~2.0"},
            {"name": "pesto_v4_1", "status": "active_universal", "coverage": f"{site_report['n_pesto_loaded']}/{site_report['n_manifest']}", "cost_per_3000_usd": "~2.0"},
            {"name": "discotope3_v1", "status": "active_universal", "coverage": f"{site_report['n_discotope_loaded']}/{site_report['n_manifest']}", "cost_per_3000_usd": "~5.0"},
            {"name": "sabdab_contacts_v1", "status": "ground_truth_universal", "coverage": f"{site_report['training_sets']['vhh_proteins']} VHH + {site_report['training_sets']['fab_proteins']} Fab targets"},
            {"name": "bindome_v1", "status": "ground_truth_universal", "coverage": f"{site_report['training_sets']['mb_proteins']} BindCraft targets"},
            {"name": "boltzgen_v1_paired_48", "status": "generative_calibration_anchor", "coverage": "48 paired 1-TM/multi-TM targets (3,840 Boltz-2 complexes)"},
            {"name": "masif_site_v1", "status": "optional_l1_only", "coverage": "2,698/2,699 L1 members (omitted from v2.2 universal score for L1/non-L1 parity)"},
        ],
    }
    with open(out_dir / "track_registry_v2_2.json", "w") as fh:
        json.dump(registry, fh, indent=2)

    print("=== Protein-Level LOO-CV (v2.2 Universal + Homomer) ===")
    print(json.dumps(cv_metrics, indent=2))
    print("=== Learned Standardized Coefs ===")
    print("  MB :", mb_coef)
    print("  VHH:", vhh_coef)
    print("  WIN:", win_coef)
    print("=== Tier Counts (All 5,317) ===")
    for k, v in tier_counts.most_common():
        print(f"  {k:24s}: {v:5d} (L1={tier_l1[k]:4d}, non-L1={tier_non_l1[k]:4d})")
    print("=== Tier Counts by TM Class ===")
    for tmc in ["1-TM", "multi-TM", "0-TM"]:
        print(f"  {tmc:8s}: {dict(tier_by_tm[tmc])}")


if __name__ == "__main__":
    main()
