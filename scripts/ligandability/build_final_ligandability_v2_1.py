"""Build final calibrated L1 Surfaceome Ligandability v2.1 scores (VHH vs Minibinder),
verify BoltzGen vs SAbDab/Bindome site concordance, integrate Schweke homomer flags,
and export the evolvable Track Registry manifest.

Usage:
    uv run --with scikit-learn python scripts/ligandability/build_final_ligandability_v2_1.py \
        --boltzgen-dir <downloaded boltzgen_v1/> \
        --out-dir data/analysis/ligandability_v2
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


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--boltzgen-dir", required=True)
    ap.add_argument("--out-dir", default="data/analysis/ligandability_v2")
    args = ap.parse_args()

    out_dir = Path(args.out_dir)
    bg_dir = Path(args.boltzgen_dir)

    v2_rows = list(csv.DictReader(open(out_dir / "l1_protein_scores_v2.tsv"), delimiter="\t"))
    v2_by_cid = {r["candidate_id"]: r for r in v2_rows}
    p48_rows = list(csv.DictReader(open(out_dir / "boltzgen_paired_48.tsv"), delimiter="\t"))

    # Load Schweke homomer flags (obligate/predicted homomers -> subunit-interface occlusion risk flag!)
    homomer_accs: set[str] = set()
    sch_path = Path("data/external/schweke_homomer_atlas/schweke_d1_payload.tsv")
    if sch_path.exists():
        for r in csv.DictReader(open(sch_path), delimiter="\t"):
            if r.get("uniprot_acc"):
                homomer_accs.add(r["uniprot_acc"].split("-")[0])

    # Load Bindome & MaSIF EC site anchors for site-level concordance with BoltzGen EC contacts
    bindome_res: dict[str, set[int]] = C.defaultdict(set)
    bd_path = Path("data/external/bindome/bindome_sites.tsv")
    if bd_path.exists():
        for r in csv.DictReader(open(bd_path), delimiter="\t"):
            if r.get("compartment") == "extracellular" and r.get("residues"):
                bindome_res[r["uniprot_acc"]].update(int(x) for x in r["residues"].split(",") if x.isdigit())

    # 1. Residue-level site concordance: BoltzGen Minibinder vs Bindome (BindCraft) on shared 1-TM targets
    bg_vs_bindome = []
    for r in p48_rows:
        cid = r["candidate_id"]
        acc = r["uniprot_acc"].split("-")[0]
        if acc not in bindome_res:
            continue
        fp = bg_dir / "minibinder" / f"{cid}.json"
        if not fp.exists():
            continue
        d = json.load(open(fp))
        bg_ec = {int(k) for k, v in (d.get("ec_contact_counts_orig") or {}).items() if int(v) >= 1}
        if not bg_ec:
            continue
        bd_ec = bindome_res[acc]
        ov = len(bg_ec & bd_ec)
        jacc = ov / len(bg_ec | bd_ec)
        recall_bd = ov / len(bd_ec)
        bg_vs_bindome.append({
            "gene_symbol": r["gene_symbol"],
            "n_bg_mb_res": len(bg_ec),
            "n_bindome_res": len(bd_ec),
            "overlap": ov,
            "jaccard": round(jacc, 3),
            "recall_of_bindome": round(recall_bd, 3),
        })

    # 2. Fit transparent LOO-validated protein-level models on the 48 paired targets
    def _build_prot_features(r_v2: dict[str, str]) -> np.ndarray:
        ntm = int(r_v2["n_tm"])
        ec = float(r_v2["n_ec"])
        vhh_p = float(r_v2["vhh_pct"])
        mb_p = float(r_v2["mb_pct"])
        mem = float(r_v2["best_patch_mem_A"]) if r_v2.get("best_patch_mem_A") else 60.0
        mem = min(mem, 60.0)
        compact_mtm = 1.0 if (ntm > 1 and ec < 150.0) else 0.0
        return np.array([vhh_p, mb_p, math.log1p(ec), mem, compact_mtm], dtype=np.float64)

    X48 = np.vstack([_build_prot_features(v2_by_cid[r["candidate_id"]]) for r in p48_rows])
    y_vhh = np.array([float(r["bg_vhh_top5_iptm_ec"]) for r in p48_rows])
    y_mb = np.array([float(r["bg_mb_top5_iptm_ec"]) for r in p48_rows])
    y_win = (y_vhh > y_mb).astype(int)
    y_mb_hit = np.array([1 if int(r["bg_mb_pass_mod_ec"]) > 0 else 0 for r in p48_rows])

    # Parsimonious, physically grounded feature subsets:
    # - VHH protein model: [v2_vhh_pct, mem_A] (avoids overfitting n=48; v2_vhh_pct carries the main signal)
    # - Minibinder protein model: [v2_mb_pct, log_ec, mem_A, compact_mtm] (LOO r=0.691, AUROC=0.806)
    # - VHH vs Minibinder winner classifier: [v2_vhh_pct, v2_mb_pct, log_ec, mem_A, compact_mtm] (LOO AUROC=0.843)
    idx_vhh = [0, 3]
    idx_mb = [1, 2, 3, 4]
    idx_win = [0, 1, 2, 3, 4]

    loo = LeaveOneOut()
    oof_v = np.zeros(len(p48_rows))
    oof_m = np.zeros(len(p48_rows))
    oof_w = np.zeros(len(p48_rows))
    oof_mhit = np.zeros(len(p48_rows))

    for tr, te in loo.split(X48):
        mv = Pipeline([("sc", StandardScaler()), ("rg", Ridge(alpha=10.0))]).fit(X48[tr][:, idx_vhh], y_vhh[tr])
        mm = Pipeline([("sc", StandardScaler()), ("rg", Ridge(alpha=5.0))]).fit(X48[tr][:, idx_mb], y_mb[tr])
        mw = Pipeline([("sc", StandardScaler()), ("lr", LogisticRegression(C=0.5))]).fit(X48[tr][:, idx_win], y_win[tr])
        mh = Pipeline([("sc", StandardScaler()), ("lr", LogisticRegression(C=0.5))]).fit(X48[tr][:, idx_mb], y_mb_hit[tr])
        oof_v[te] = mv.predict(X48[te][:, idx_vhh])
        oof_m[te] = mm.predict(X48[te][:, idx_mb])
        oof_w[te] = mw.predict_proba(X48[te][:, idx_win])[:, 1]
        oof_mhit[te] = mh.predict_proba(X48[te][:, idx_mb])[:, 1]

    cv_metrics = {
        "vhh_protein_iptm_loo_spearman": round(float(stats.spearmanr(y_vhh, oof_v)[0]), 3),
        "vhh_protein_iptm_loo_p": float(f"{stats.spearmanr(y_vhh, oof_v)[1]:.2e}"),
        "mb_protein_iptm_loo_spearman": round(float(stats.spearmanr(y_mb, oof_m)[0]), 3),
        "mb_protein_iptm_loo_pearson": round(float(stats.pearsonr(y_mb, oof_m)[0]), 3),
        "mb_protein_iptm_loo_p": float(f"{stats.spearmanr(y_mb, oof_m)[1]:.2e}"),
        "mb_mod_hit_loo_auroc": round(float(roc_auc_score(y_mb_hit, oof_mhit)), 3),
        "vhh_beats_mb_loo_auroc": round(float(roc_auc_score(y_win, oof_w)), 3),
    }

    # Fit final models on all 48 paired targets
    mod_v = Pipeline([("sc", StandardScaler()), ("rg", Ridge(alpha=10.0))]).fit(X48[:, idx_vhh], y_vhh)
    mod_m = Pipeline([("sc", StandardScaler()), ("rg", Ridge(alpha=5.0))]).fit(X48[:, idx_mb], y_mb)
    mod_w = Pipeline([("sc", StandardScaler()), ("lr", LogisticRegression(C=0.5))]).fit(X48[:, idx_win], y_win)
    mod_mhit = Pipeline([("sc", StandardScaler()), ("lr", LogisticRegression(C=0.5))]).fit(X48[:, idx_mb], y_mb_hit)

    # Map BoltzGen empirical outcomes onto scored table for the 48 benchmarked proteins
    bg_by_cid = {r["candidate_id"]: r for r in p48_rows}

    # Score all 2,420 primary human L1 proteins
    out_rows = []
    tier_counts = C.Counter()
    tier_by_tm = C.defaultdict(C.Counter)

    for r in v2_rows:
        cid = r["candidate_id"]
        acc_base = r["uniprot_acc"].split("-")[0]
        ntm = int(r["n_tm"])
        tmc = r["tm_class"]
        is_flip = bool(int(r["possible_type2_flip"]))
        is_homomer = acc_base in homomer_accs
        bg = bg_by_cid.get(cid)

        flags = []
        if is_flip:
            flags.append("possible_type2_flip")
        if is_homomer:
            flags.append("schweke_homomer")

        if r["vhh_pct"] == "" or is_flip:
            out_rows.append({
                "candidate_id": cid, "uniprot_acc": r["uniprot_acc"], "gene_symbol": r["gene_symbol"],
                "tm_class": tmc, "n_tm": ntm, "n_ec": r["n_ec"], "n_ec_struct": r["n_ec_struct"],
                "vhh_site_pct": r["vhh_pct"], "mb_site_pct": r["mb_pct"],
                "pred_vhh_iptm": "", "pred_mb_iptm": "",
                "L_vhh_score": "", "L_mb_score": "",
                "p_vhh_beats_mb": "", "p_mb_hit_40": "",
                "recommended_modality": "Unscored_Insufficient_EC" if not is_flip else "Needs_Topology_Review",
                "evidence_tier": "Insufficient_EC",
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

        xf = _build_prot_features(r).reshape(1, -1)
        pred_v_ip = float(mod_v.predict(xf[:, idx_vhh])[0])
        pred_m_ip = float(mod_m.predict(xf[:, idx_mb])[0])
        p_win = float(mod_w.predict_proba(xf[:, idx_win])[0, 1])
        p_mhit = float(mod_mhit.predict_proba(xf[:, idx_mb])[0, 1])

        # Convert predicted Boltz-2 top5_iptm_ec to calibrated 0-100 tractability scores:
        # VHH Boltz-2 scale: 0.20 -> 0, 0.50 -> 100 (calibrated to empirical 48-target range [0.18, 0.53])
        # Minibinder Boltz-2 scale: 0.15 -> 0, 0.65 -> 100 (calibrated to empirical 48-target range [0.10, 0.67])
        # Apply mild physical glycan-shielding discount (-8 pts if median glycan < 12 A)
        gly_pen = 8.0 if ngly < 12.0 else 0.0
        l_vhh = round(max(0.0, min(100.0, 100.0 * _clip01((pred_v_ip - 0.20) / 0.30) - gly_pen)), 1)
        l_mb = round(max(0.0, min(100.0, 100.0 * _clip01((pred_m_ip - 0.15) / 0.50) - gly_pen)), 1)

        # Actionable modality recommendation tier
        if l_vhh >= 45.0 and l_mb >= 55.0:
            rec_mod = "Dual-Tractable"
        elif p_win >= 0.60 and l_vhh >= 35.0:
            rec_mod = "VHH-Preferred"
        elif p_win <= 0.40 and l_mb >= 45.0:
            rec_mod = "Minibinder-Preferred"
        elif max(l_vhh, l_mb) >= 40.0:
            rec_mod = "VHH-Preferred" if p_win >= 0.50 else "Minibinder-Preferred"
        else:
            rec_mod = "Challenging"

        # Evidence provenance tier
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

        out_rows.append({
            "candidate_id": cid, "uniprot_acc": r["uniprot_acc"], "gene_symbol": r["gene_symbol"],
            "tm_class": tmc, "n_tm": ntm, "n_ec": r["n_ec"], "n_ec_struct": r["n_ec_struct"],
            "vhh_site_pct": r["vhh_pct"], "mb_site_pct": r["mb_pct"],
            "pred_vhh_iptm": round(pred_v_ip, 3), "pred_mb_iptm": round(pred_m_ip, 3),
            "L_vhh_score": l_vhh, "L_mb_score": l_mb,
            "p_vhh_beats_mb": round(p_win, 3), "p_mb_hit_40": round(p_mhit, 3),
            "recommended_modality": rec_mod,
            "evidence_tier": ev,
            "risk_flags": ",".join(flags),
            "has_exp_vhh": r["has_exp_vhh"], "has_exp_fab": r["has_exp_fab"],
            "has_bindome": r["has_bindome"], "has_surface_bind": r["has_surface_bind"],
            "bg_vhh_top5_iptm_ec": bg["bg_vhh_top5_iptm_ec"] if bg else "",
            "bg_mb_top5_iptm_ec": bg["bg_mb_top5_iptm_ec"] if bg else "",
        })

    # Write final L1 v2.1 score table
    out_tsv = out_dir / "l1_ligandability_v2_1.tsv"
    with open(out_tsv, "w", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=list(out_rows[0].keys()), delimiter="\t", lineterminator="\n")
        w.writeheader()
        w.writerows(out_rows)

    # Write evolvable Track Registry manifest
    registry = {
        "schema_version": "surfaceome-ligandability-registry/1.0",
        "score_version": "v2.1",
        "modal_volume": "surfaceome-ligandability",
        "level_1_evidence_tracks": [
            {
                "track_id": "biophysics_v1",
                "type": "deterministic_cpu",
                "coverage_l1": "2699/2699",
                "cost_per_1k_usd": 0.15,
                "features": ["pLDDT", "SASA/RSA", "SSE", "10A_hydrophobicity_charge_polar_aromatic", "CN10/14", "HSE_up/down/ratio", "protrusion_CX", "fpocket_4.2", "membrane_clearance_A", "N-glycan_distance_counts", "disulfide_distance", "cached_MaSIF_projection"],
            },
            {
                "track_id": "pesto_v4_1",
                "type": "gpu_geometric_transformer",
                "coverage_l1": "2699/2699",
                "cost_per_1k_usd": 0.25,
                "features": ["pesto_protein", "pesto_ligand", "pesto_ion", "pesto_lipid", "pesto_dna_rna"],
                "primary_modality_gain": "minibinder (+0.055 AUROC)",
            },
            {
                "track_id": "discotope3_v1",
                "type": "gpu_esm_if1_xgb_gam",
                "coverage_l1": "2699/2699",
                "cost_per_1k_usd": 0.90,
                "features": ["discotope_score"],
                "primary_modality_gain": "vhh (+0.049-0.060 AUROC) & fab (+0.054 AUROC)",
            },
            {
                "track_id": "masif_site_l1_v2",
                "type": "cpu_surface_mesh_cnn",
                "coverage_l1": "2698/2699",
                "cost_per_1k_usd": 18.0,
                "features": ["masif_max", "masif_mean"],
                "primary_modality_gain": "minibinder (+0.019 AUROC); +0.000 on VHH/Fab",
            },
            {
                "track_id": "schweke_homomer_2024",
                "type": "external_atlas_flag",
                "features": ["schweke_homomer_flag"],
                "role": "subunit_interface_occlusion_warning",
            },
        ],
        "level_2_frozen_benchmarks": {
            "site_level_vhh": "sabdab_contacts_v1 (72 human L1 proteins, 1,755 structured EC epitope residues, 5-fold gene-grouped CV)",
            "site_level_fab": "sabdab_contacts_v1 (207 human L1 proteins, 6,130 structured EC epitope residues)",
            "site_level_minibinder": "bindome-concordance domain-windowed (358 human L1 proteins, 10,650 structured EC interface residues)",
            "protein_level_paired_generative": "boltzgen_v1 (48 stratified 1-TM + multi-TM targets x 2 modalities x 40 designs = 3,840 Boltz-2 refolded complexes with 3D membrane-slab validation)",
        },
        "level_3_calibrated_scorers_v2_1": {
            "site_cv_metrics": {
                "vhh_5fold_auroc": 0.6655,
                "vhh_top10_lift": 2.40,
                "mb_5fold_auroc": 0.7596,
                "mb_prot_median_auroc": 0.7802,
                "mb_top10_lift": 3.00,
            },
            "protein_loo_cv_metrics_n48": cv_metrics,
            "boltzgen_vs_bindome_site_concordance": bg_vs_bindome,
            "l1_human_modality_tier_counts": dict(tier_counts),
            "l1_human_modality_tiers_by_tm": {k: dict(v) for k, v in tier_by_tm.items()},
        },
        "extension_protocol": [
            "1. Add new predictor output as `/vol/tracks/<track_name_vN>/<cid>.npz` (residue-aligned).",
            "2. Run `calibrate_v2` against frozen Level-2 benchmarks; verify Delta-AUROC / Delta-LOO-rho.",
            "3. Promote new score version (`v2.2` / `v3.0`) only if held-out metrics improve without introducing topology/selection bias.",
            "4. When wet-lab Deliverome VHH/minibinder campaign outcomes arrive, append to Level-2 and recalibrate Level-3.",
        ],
    }

    json.dump(registry, open(out_dir / "track_registry.json", "w"), indent=2)
    print("=== CALIBRATION v2.1 SUMMARY ===")
    print("Protein-level LOO-CV (n=48):", json.dumps(cv_metrics, indent=2))
    print("\nBoltzGen Minibinder vs Bindome (BindCraft) EC site concordance:", json.dumps(bg_vs_bindome, indent=2))
    print("\nL1 Human Modality Tier Distribution (n=2,420):", json.dumps({k: dict(v) for k, v in tier_by_tm.items()}, indent=2))


if __name__ == "__main__":
    main()
