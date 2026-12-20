"""Build the publication-grade v3.0 Full-Surfaceome Broad Epitope Atlas & Protein Summary
(57,320 non-overlapping EC epitopes across 4,075 structured proteins; 5,317 canonical human genes).

Upgrades over v2.3:
  1. Broad Epitope-Level Scoring: Scores EVERY non-overlapping structured EC footprint
     (r = 12 A, >= 15 A center-to-center separation) rather than only the single #1 site.
  2. Real 3D Schweke Homomer Burial Masking: Masks inter-subunit buried residues at atomic
     resolution across 994 biological homomers (`homomer_buried_frac >= 0.35`).
  3. Un-saturated Protein & Epitope Calibration across ALL 54 Paired BoltzGen Targets
     (48 original panel + 6 v3 stress-test: Nav1.7, Nav1.8, OR51E2, OR2H2, SDC1, ARMH4 =
     4,320 refolded Boltz-2 complexes) using raw log-odds logits (`vhh_top5_logit`, `mb_top5_logit`),
     `max_ec_seg`, `mem_clearance_A`, `n_ec_struct`, and `homomer_buried_frac`.
  4. Shared Absolute Tractability Scale (`[0.15, 0.65]` Boltz-2 iPTM -> `[0, 100]` for BOTH
     `L_vhh_abs` and `L_mb_abs`), eliminating the separate-rescaling distortion while keeping
     `p_vhh_beats_mb` as the dedicated modality-choice probability.
  5. Per-Epitope Hit-Difficulty Tiers (`Easy`, `Moderate`, `Hard`, `Blocked_or_LowYield`) and
     Protein-Level Viable Epitope Breadth Counts (`n_epitopes_vhh_*`, `n_epitopes_mb_*`,
     `n_epitopes_union_viable`).
"""

from __future__ import annotations

import argparse
import collections as C
import csv
import glob
import json
import math
import re
from pathlib import Path
from typing import Any

import numpy as np
from scipy import stats
from sklearn.linear_model import LogisticRegression, Ridge
from sklearn.metrics import roc_auc_score
from sklearn.model_selection import LeaveOneOut
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import StandardScaler


def _clip01(x: float) -> float:
    return max(0.0, min(1.0, x))


def _iptm_to_shared_100(iptm: float) -> float:
    """Shared honest 0-100 absolute tractability scale for BOTH VHH and Minibinder:
    Boltz-2 top5_iptm_ec 0.15 -> 0, 0.65 -> 100."""
    return round(100.0 * _clip01((iptm - 0.15) / 0.50), 1)


def _max_ec_seg(prt: str, max_len: int | None = None) -> int:
    s = prt[:max_len] if (max_len is not None and len(prt) > max_len) else prt
    runs = [len(m.group(0)) for m in re.finditer(r"O+", s or "")]
    return max(runs) if runs else 0


def _difficulty_tier(pred_iptm: float, blocked: bool) -> str:
    if blocked or pred_iptm < 0.25:
        return "Blocked_or_LowYield"
    if pred_iptm >= 0.45:
        return "Easy"
    if pred_iptm >= 0.35:
        return "Moderate"
    return "Hard"


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--manifest-json", required=True)
    ap.add_argument("--epitopes-raw-tsv", required=True)
    ap.add_argument("--site-scores-tsv", required=True)
    ap.add_argument("--boltzgen-48-tsv", required=True)
    ap.add_argument("--stress-out-dir", required=True)
    ap.add_argument("--atlas-summary-json", required=True)
    ap.add_argument("--out-dir", default="data/analysis/ligandability_v3")
    args = ap.parse_args()

    out_dir = Path(args.out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)

    man = json.load(open(args.manifest_json))["members"]
    man_by_acc = {m["uniprot_acc"]: m for m in man.values()}
    site_rows = list(csv.DictReader(open(args.site_scores_tsv), delimiter="\t"))
    site_by_acc = {r["uniprot_acc"]: r for r in site_rows}
    site_by_sym = {r["hgnc_symbol"]: r for r in site_rows if r.get("hgnc_symbol")}

    # 1. Load all 57,320 raw tiled epitopes grouped by uniprot_acc
    eps_raw = list(csv.DictReader(open(args.epitopes_raw_tsv), delimiter="\t"))
    eps_by_acc: dict[str, list[dict[str, str]]] = C.defaultdict(list)
    for e in eps_raw:
        eps_by_acc[e["uniprot_acc"]].append(e)
    print(f"[v3.0] Loaded {len(eps_raw):,} tiled epitopes across {len(eps_by_acc):,} proteins")

    # Helper to compute modality-specific steric flags and protein-level un-saturated feature vector
    def ep_vhh_blocked(e: dict[str, str]) -> bool:
        ntm = int(e["n_tm"])
        mem = float(e["mem_clearance_A"])
        hom = float(e["homomer_buried_frac"])
        plddt = float(e["median_plddt"])
        return (hom >= 0.35) or (ntm > 0 and mem < 6.5) or (plddt < 70.0)

    def ep_mb_blocked(e: dict[str, str]) -> bool:
        ntm = int(e["n_tm"])
        mem = float(e["mem_clearance_A"])
        hom = float(e["homomer_buried_frac"])
        seg = int(e["ec_segment_len"])
        plddt = float(e["median_plddt"])
        return (hom >= 0.35) or (ntm > 0 and mem < 13.0) or (ntm > 1 and seg < 150) or (plddt < 70.0)

    # Precompute modeled max_ec_seg per protein
    max_seg_by_acc: dict[str, int] = {}
    for r in site_rows:
        acc = r["uniprot_acc"]
        prt = (man_by_acc.get(acc) or {}).get("prt") or ""
        is_frag = r.get("afdb_fragmented_gt2700") == "1"
        mseg = _max_ec_seg(prt, max_len=1400 if is_frag else None)
        n_ec_obs = int(r["n_ec"])
        if n_ec_obs > 0:
            mseg = min(mseg, n_ec_obs) if mseg > 0 else n_ec_obs
        max_seg_by_acc[acc] = mseg

    def build_prot_x(acc: str) -> tuple[np.ndarray, dict[str, Any]] | tuple[None, None]:
        r = site_by_acc.get(acc)
        el = eps_by_acc.get(acc)
        if not r or not el:
            return None, None
        ntm = int(r["n_tm"])
        n_ec = int(r["n_ec"])
        n_ec_s = int(r["n_ec_struct"])
        mseg = max_seg_by_acc.get(acc, n_ec)
        is_disordered_ecd = 1.0 if (n_ec >= 30 and n_ec_s < 25) else 0.0
        compact_mtm = 1.0 if (ntm > 1 and mseg < 150) else 0.0
        is_hom = (r.get("schweke_homomer") == "1") or (r.get("uniprot_homomer") == "1")
        compact_mtm_hom = 1.0 if (compact_mtm > 0.5 and is_hom) else 0.0

        # Pick best non-buried VHH & MB epitopes (fallback to all if every epitope is blocked)
        vhh_pool = [e for e in el if not ep_vhh_blocked(e)] or el
        mb_pool = [e for e in el if not ep_mb_blocked(e)] or el

        # Effective epitope score accounts for glycan proximity (-0.25 logit if < 10 A)
        best_v = max(vhh_pool, key=lambda e: float(e["vhh_top5_logit"]) - (0.25 if float(e["nglycan_clearance_A"]) < 10.0 else 0.0))
        best_m = max(mb_pool, key=lambda e: float(e["mb_top5_logit"]) - (0.25 if float(e["nglycan_clearance_A"]) < 10.0 else 0.0))

        v_log = float(best_v["vhh_top5_logit"])
        m_log = float(best_m["mb_top5_logit"])
        v_mem = min(60.0, float(best_v["mem_clearance_A"]))
        m_mem = min(60.0, float(best_m["mem_clearance_A"]))
        v_ngly = min(40.0, float(best_v["nglycan_clearance_A"]))
        m_ngly = min(40.0, float(best_m["nglycan_clearance_A"]))
        v_hom_bur = float(best_v["homomer_buried_frac"])
        m_hom_bur = float(best_m["homomer_buried_frac"])

        # Feature vector (10 clean, un-saturated physical features):
        # 0: best_vhh_logit, 1: best_mb_logit, 2: v_mem, 3: m_mem,
        # 4: log1p(n_ec_struct), 5: log1p(mseg), 6: compact_mtm, 7: compact_mtm_hom,
        # 8: is_disordered_ecd, 9: m_hom_bur
        x = np.array([
            v_log, m_log, v_mem, m_mem,
            math.log1p(n_ec_s), math.log1p(mseg), compact_mtm, compact_mtm_hom,
            is_disordered_ecd, m_hom_bur,
        ], dtype=np.float64)
        ctx = {
            "best_vhh_ep": best_v["epitope_id"],
            "best_mb_ep": best_m["epitope_id"],
            "v_log": v_log, "m_log": m_log,
            "v_mem": v_mem, "m_mem": m_mem,
            "v_ngly": v_ngly, "m_ngly": m_ngly,
            "v_hom_bur": v_hom_bur, "m_hom_bur": m_hom_bur,
            "is_disordered_ecd": bool(is_disordered_ecd > 0.5),
            "compact_mtm": bool(compact_mtm > 0.5),
            "compact_mtm_hom": bool(compact_mtm_hom > 0.5),
        }
        return x, ctx

    # 2. Assemble ALL 54 paired BoltzGen calibration targets (48 original + 6 v3 stress-test!)
    cal_targets: list[dict[str, Any]] = []
    seen_accs: set[str] = set()

    for r in csv.DictReader(open(args.boltzgen_48_tsv), delimiter="\t"):
        acc = r["uniprot_acc"].split("-")[0]
        sr = site_by_acc.get(acc) or site_by_sym.get(r["gene_symbol"])
        if not sr:
            continue
        acc_c = sr["uniprot_acc"]
        x, _ = build_prot_x(acc_c)
        if x is None:
            continue
        seen_accs.add(acc_c)
        cal_targets.append({
            "source": "panel_48",
            "gene_symbol": sr["hgnc_symbol"],
            "uniprot_acc": acc_c,
            "tm_class": sr["tm_class"],
            "x": x,
            "y_vhh": float(r["bg_vhh_top5_iptm_ec"]),
            "y_mb": float(r["bg_mb_top5_iptm_ec"]),
            "vhh_hit40": 1 if float(r["bg_vhh_max_iptm_ec"]) >= 0.40 else 0,
            "mb_hit40": 1 if float(r["bg_mb_max_iptm_ec"]) >= 0.40 else 0,
        })

    # Add completed stress-test paired targets (SCN9A, SCN10A, OR2H2, OR51E2, SDC1, ARMH4)
    stress_by_tid: dict[str, dict[str, dict]] = C.defaultdict(dict)
    for fp in glob.glob(str(Path(args.stress_out_dir) / "**" / "*.json"), recursive=True):
        d = json.load(open(fp))
        if d.get("status") == "ok" and d.get("target_id"):
            stress_by_tid[d["target_id"]][d["modality"]] = d

    for tid, pair in sorted(stress_by_tid.items()):
        if "vhh" not in pair or "minibinder" not in pair:
            continue
        dv, dm = pair["vhh"], pair["minibinder"]
        acc_c = dv["uniprot_acc"].split("-")[0]
        if acc_c in seen_accs:
            continue
        x, _ = build_prot_x(acc_c)
        if x is None:
            continue
        seen_accs.add(acc_c)
        cal_targets.append({
            "source": f"stress_{dv['category']}",
            "gene_symbol": dv["gene_symbol"],
            "uniprot_acc": acc_c,
            "tm_class": dv["tm_class"],
            "x": x,
            "y_vhh": float(dv["top5_iptm_ec"]),
            "y_mb": float(dm["top5_iptm_ec"]),
            "vhh_hit40": 1 if int(dv.get("n_pass_ip40_ec", 0)) > 0 else 0,
            "mb_hit40": 1 if int(dm.get("n_pass_ip40_ec", 0)) > 0 else 0,
        })

    n_cal = len(cal_targets)
    print(f"[v3.0] Calibration set: {n_cal} paired BoltzGen targets ({sum(1 for t in cal_targets if t['source']=='panel_48')} panel_48 + {sum(1 for t in cal_targets if t['source']!='panel_48')} v3 stress)")

    X_cal = np.vstack([t["x"] for t in cal_targets])
    y_vhh = np.array([t["y_vhh"] for t in cal_targets])
    y_mb = np.array([t["y_mb"] for t in cal_targets])
    y_win = (y_vhh > y_mb).astype(int)
    y_vhit = np.array([t["vhh_hit40"] for t in cal_targets])
    y_mhit = np.array([t["mb_hit40"] for t in cal_targets])

    # Feature subsets (parsimonious, physically grounded):
    # - VHH: [v_log, v_mem, log1p(n_ec_struct), is_disordered_ecd]
    # - MB : [m_log, m_mem, log1p(mseg), compact_mtm, compact_mtm_hom, is_disordered_ecd]
    # - WIN: [v_log, m_log, v_mem, m_mem, compact_mtm, compact_mtm_hom]
    idx_v = [0, 2, 4, 8]
    idx_m = [1, 3, 5, 6, 7, 8]
    idx_w = [0, 1, 2, 3, 6, 7]

    loo = LeaveOneOut()
    oof_v = np.zeros(n_cal)
    oof_m = np.zeros(n_cal)
    oof_w = np.zeros(n_cal)
    oof_vh = np.zeros(n_cal)
    oof_mh = np.zeros(n_cal)

    for tr, te in loo.split(X_cal):
        mv = Pipeline([("sc", StandardScaler()), ("rg", Ridge(alpha=8.0))]).fit(X_cal[tr][:, idx_v], y_vhh[tr])
        mm = Pipeline([("sc", StandardScaler()), ("rg", Ridge(alpha=5.0))]).fit(X_cal[tr][:, idx_m], y_mb[tr])
        mw = Pipeline([("sc", StandardScaler()), ("lr", LogisticRegression(C=0.5))]).fit(X_cal[tr][:, idx_w], y_win[tr])
        mvh = Pipeline([("sc", StandardScaler()), ("lr", LogisticRegression(C=0.5))]).fit(X_cal[tr][:, idx_v], y_vhit[tr])
        mmh = Pipeline([("sc", StandardScaler()), ("lr", LogisticRegression(C=0.5))]).fit(X_cal[tr][:, idx_m], y_mhit[tr])
        oof_v[te] = mv.predict(X_cal[te][:, idx_v])
        oof_m[te] = mm.predict(X_cal[te][:, idx_m])
        oof_w[te] = mw.predict_proba(X_cal[te][:, idx_w])[:, 1]
        oof_vh[te] = mvh.predict_proba(X_cal[te][:, idx_v])[:, 1]
        oof_mh[te] = mmh.predict_proba(X_cal[te][:, idx_m])[:, 1]

    loo_metrics = {
        "n_paired_boltzgen_targets": n_cal,
        "vhh_iptm_loo_spearman": round(float(stats.spearmanr(y_vhh, oof_v)[0]), 3),
        "vhh_iptm_loo_pearson": round(float(stats.pearsonr(y_vhh, oof_v)[0]), 3),
        "vhh_iptm_loo_p": float(f"{stats.spearmanr(y_vhh, oof_v)[1]:.2e}"),
        "vhh_hit40_loo_auroc": round(float(roc_auc_score(y_vhit, oof_vh)), 3),
        "mb_iptm_loo_spearman": round(float(stats.spearmanr(y_mb, oof_m)[0]), 3),
        "mb_iptm_loo_pearson": round(float(stats.pearsonr(y_mb, oof_m)[0]), 3),
        "mb_iptm_loo_p": float(f"{stats.spearmanr(y_mb, oof_m)[1]:.2e}"),
        "mb_hit40_loo_auroc": round(float(roc_auc_score(y_mhit, oof_mh)), 3),
        "vhh_beats_mb_loo_auroc": round(float(roc_auc_score(y_win, oof_w)), 3),
    }
    print("=== v3.0 Protein-Level LOO-CV (54 Paired BoltzGen Targets, Un-Saturated Logits) ===")
    print(json.dumps(loo_metrics, indent=2))

    # Fit final models on all 54 paired targets
    mod_v = Pipeline([("sc", StandardScaler()), ("rg", Ridge(alpha=8.0))]).fit(X_cal[:, idx_v], y_vhh)
    mod_m = Pipeline([("sc", StandardScaler()), ("rg", Ridge(alpha=5.0))]).fit(X_cal[:, idx_m], y_mb)
    mod_w = Pipeline([("sc", StandardScaler()), ("lr", LogisticRegression(C=0.5))]).fit(X_cal[:, idx_w], y_win)
    mod_vh = Pipeline([("sc", StandardScaler()), ("lr", LogisticRegression(C=0.5))]).fit(X_cal[:, idx_v], y_vhit)
    mod_mh = Pipeline([("sc", StandardScaler()), ("lr", LogisticRegression(C=0.5))]).fit(X_cal[:, idx_m], y_mhit)

    # 3. Score EVERY ONE of the 57,320 tiled epitopes with per-epitope predicted iPTM, shared 0-100 score, & difficulty tier!
    ep_out_rows: list[dict[str, Any]] = []
    ep_counts_by_acc: dict[str, dict[str, int]] = {}
    ep_diff_totals_vhh = C.Counter()
    ep_diff_totals_mb = C.Counter()

    for acc, el in sorted(eps_by_acc.items()):
        r = site_by_acc[acc]
        ntm = int(r["n_tm"])
        n_ec = int(r["n_ec"])
        n_ec_s = int(r["n_ec_struct"])
        is_dis = 1.0 if (n_ec >= 30 and n_ec_s < 25) else 0.0
        is_hom = (r.get("schweke_homomer") == "1") or (r.get("uniprot_homomer") == "1")

        # Batch-build feature matrix for all epitopes on this protein
        Xe = np.zeros((len(el), 10), dtype=np.float64)
        for i, e in enumerate(el):
            seg = int(e["ec_segment_len"])
            cmtm = 1.0 if (ntm > 1 and seg < 150) else 0.0
            cmtm_h = 1.0 if (cmtm > 0.5 and is_hom) else 0.0
            mem = min(60.0, float(e["mem_clearance_A"]))
            Xe[i] = [
                float(e["vhh_top5_logit"]),
                float(e["mb_top5_logit"]),
                mem,
                mem,
                math.log1p(max(n_ec_s, int(e["n_res"]))),
                math.log1p(seg),
                cmtm,
                cmtm_h,
                is_dis,
                float(e["homomer_buried_frac"]),
            ]

        pv_ip = mod_v.predict(Xe[:, idx_v])
        pm_ip = mod_m.predict(Xe[:, idx_m])
        pw = mod_w.predict_proba(Xe[:, idx_w])[:, 1]

        cnt = {
            "tot": len(el), "hom_bur": 0,
            "v_easy": 0, "v_mod": 0, "v_hard": 0, "v_blk": 0,
            "m_easy": 0, "m_mod": 0, "m_hard": 0, "m_blk": 0,
            "union_viable": 0,
        }

        for i, e in enumerate(el):
            ngly = float(e["nglycan_clearance_A"])
            hom_b = float(e["homomer_buried_frac"])
            gly_pen = 0.05 if ngly < 10.0 else (0.02 if ngly < 14.0 else 0.0)
            hom_pen = 0.08 * hom_b  # continuous partial homomer-edge penalty; >=0.35 is hard-blocked

            v_blk = ep_vhh_blocked(e)
            m_blk = ep_mb_blocked(e)
            if hom_b >= 0.35:
                cnt["hom_bur"] += 1

            vip = max(0.0, float(pv_ip[i]) - gly_pen - hom_pen) if not v_blk else 0.0
            mip = max(0.0, float(pm_ip[i]) - gly_pen - hom_pen) if not m_blk else 0.0
            vt = _difficulty_tier(vip, v_blk)
            mt = _difficulty_tier(mip, m_blk)

            ep_diff_totals_vhh[vt] += 1
            ep_diff_totals_mb[mt] += 1
            if vt == "Easy":
                cnt["v_easy"] += 1
            elif vt == "Moderate":
                cnt["v_mod"] += 1
            elif vt == "Hard":
                cnt["v_hard"] += 1
            else:
                cnt["v_blk"] += 1

            if mt == "Easy":
                cnt["m_easy"] += 1
            elif mt == "Moderate":
                cnt["m_mod"] += 1
            elif mt == "Hard":
                cnt["m_hard"] += 1
            else:
                cnt["m_blk"] += 1

            if vt != "Blocked_or_LowYield" or mt != "Blocked_or_LowYield":
                cnt["union_viable"] += 1

            # Per-epitope best modality
            if vt == "Blocked_or_LowYield" and mt == "Blocked_or_LowYield":
                ep_mod = "Blocked_or_LowYield"
            elif mt == "Blocked_or_LowYield":
                ep_mod = "VHH-Only"
            elif vt == "Blocked_or_LowYield":
                ep_mod = "Minibinder-Only"
            elif vip >= 0.35 and mip >= 0.40:
                ep_mod = "Dual-Tractable"
            else:
                ep_mod = "VHH-Preferred" if pw[i] >= 0.55 else "Minibinder-Preferred"

            ep_out_rows.append({
                "epitope_id": e["epitope_id"],
                "hgnc_id": e["hgnc_id"],
                "hgnc_symbol": e["hgnc_symbol"],
                "uniprot_acc": acc,
                "in_l1": e["in_l1"],
                "tm_class": e["tm_class"],
                "ec_segment_len": e["ec_segment_len"],
                "anchor_res": e["anchor_res"],
                "n_res": e["n_res"],
                "exposed_sasa_A2": e["exposed_sasa_A2"],
                "median_plddt": e["median_plddt"],
                "mem_clearance_A": e["mem_clearance_A"],
                "nglycan_clearance_A": e["nglycan_clearance_A"],
                "homomer_buried_frac": e["homomer_buried_frac"],
                "vhh_top5_logit": e["vhh_top5_logit"],
                "mb_top5_logit": e["mb_top5_logit"],
                "pred_ep_vhh_iptm": round(vip, 3),
                "pred_ep_mb_iptm": round(mip, 3),
                "E_vhh_abs": _iptm_to_shared_100(vip) if not v_blk else 0.0,
                "E_mb_abs": _iptm_to_shared_100(mip) if not m_blk else 0.0,
                "vhh_difficulty": vt,
                "mb_difficulty": mt,
                "epitope_modality": ep_mod,
                "steric_flags": e["steric_flags"],
                "exp_vhh_ov": e["exp_vhh_ov"],
                "exp_fab_ov": e["exp_fab_ov"],
                "bindome_ov": e["bindome_ov"],
                "residues": e["residues"],
            })
        ep_counts_by_acc[acc] = cnt

    # 4. Build protein-level summary table across ALL 5,317 canonical human genes
    cal_by_acc = {t["uniprot_acc"]: t for t in cal_targets}
    prot_out_rows: list[dict[str, Any]] = []
    tier_counts = C.Counter()
    tier_by_tm = C.defaultdict(C.Counter)

    for r in site_rows:
        acc = r["uniprot_acc"]
        ntm = int(r["n_tm"])
        tmc = r["tm_class"]
        n_ec = int(r["n_ec"])
        n_ec_s = int(r["n_ec_struct"])
        mseg = max_seg_by_acc.get(acc, n_ec)
        has_struct = r["has_structure"] == "1"
        topo_src = r["topology_source"]
        topo_notes = r.get("topology_notes") or ""
        cnt = ep_counts_by_acc.get(acc) or {
            "tot": 0, "hom_bur": 0,
            "v_easy": 0, "v_mod": 0, "v_hard": 0, "v_blk": 0,
            "m_easy": 0, "m_mod": 0, "m_hard": 0, "m_blk": 0,
            "union_viable": 0,
        }
        v_viable = cnt["v_easy"] + cnt["v_mod"] + cnt["v_hard"]
        m_viable = cnt["m_easy"] + cnt["m_mod"] + cnt["m_hard"]
        bg = cal_by_acc.get(acc)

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
        if ntm > 1 and n_ec >= 150 and mseg < 150:
            flags.append("multi_repeat_compact_loops")
        if r.get("schweke_homomer") == "1":
            flags.append("schweke_homomer")
        if cnt["hom_bur"] > 0:
            flags.append(f"homomer_buried_eps={cnt['hom_bur']}")

        base = {
            "hgnc_id": r["hgnc_id"],
            "hgnc_symbol": r["hgnc_symbol"],
            "uniprot_acc": acc,
            "ensembl_gene": r["ensembl_gene"],
            "ncbi_gene_id": r["ncbi_gene_id"],
            "in_l1": r["in_l1"],
            "l1_cid": r["l1_cid"],
            "topology_source": topo_src,
            "tm_class": tmc,
            "n_tm": ntm,
            "protein_length": r["protein_length"],
            "n_ec": n_ec,
            "max_ec_seg": mseg,
            "n_ec_struct": n_ec_s,
            "n_epitopes_total": cnt["tot"],
            "n_epitopes_homomer_buried": cnt["hom_bur"],
            "n_epitopes_vhh_easy": cnt["v_easy"],
            "n_epitopes_vhh_mod": cnt["v_mod"],
            "n_epitopes_vhh_hard": cnt["v_hard"],
            "n_epitopes_vhh_viable": v_viable,
            "n_epitopes_mb_easy": cnt["m_easy"],
            "n_epitopes_mb_mod": cnt["m_mod"],
            "n_epitopes_mb_hard": cnt["m_hard"],
            "n_epitopes_mb_viable": m_viable,
            "n_epitopes_union_viable": cnt["union_viable"],
        }

        x, ctx = build_prot_x(acc)
        unscored_tier = None
        if not has_struct:
            unscored_tier = "No_AFDB_Structure"
        elif tmc == "0-TM" and n_ec == 0:
            unscored_tier = "Globular_No_Signal_0TM"
        elif (topo_src == "deeptmhmm_v1_dtm2_discordant" or "possible_type2_flip_unverified" in topo_notes) and n_ec_s < 15:
            unscored_tier = "Needs_Topology_Review"
        elif n_ec < 30 and n_ec_s < 15:
            unscored_tier = "Minimal_ECD"
        elif x is None or (n_ec >= 30 and n_ec_s < 25):
            unscored_tier = "Disordered_ECD"

        if unscored_tier is not None:
            tier_counts[unscored_tier] += 1
            tier_by_tm[tmc][unscored_tier] += 1
            prot_out_rows.append({
                **base,
                "best_vhh_ep": ctx["best_vhh_ep"] if ctx else "",
                "best_mb_ep": ctx["best_mb_ep"] if ctx else "",
                "pred_vhh_iptm": "", "pred_mb_iptm": "",
                "L_vhh_abs": "", "L_mb_abs": "",
                "p_vhh_beats_mb": "", "p_vhh_hit40": "", "p_mb_hit40": "",
                "best_site_difficulty": unscored_tier,
                "recommended_modality": unscored_tier,
                "risk_flags": ",".join(flags),
                "has_exp_vhh": r["has_exp_vhh"], "has_exp_fab": r["has_exp_fab"], "has_bindome": r["has_bindome"],
                "bg_vhh_top5_iptm_ec": round(bg["y_vhh"], 3) if bg else "",
                "bg_mb_top5_iptm_ec": round(bg["y_mb"], 3) if bg else "",
            })
            continue

        assert ctx is not None
        xr = x.reshape(1, -1)
        pv_ip = float(mod_v.predict(xr[:, idx_v])[0])
        pm_ip = float(mod_m.predict(xr[:, idx_m])[0])
        # Glycan discount on best site
        if ctx["v_ngly"] < 10.0:
            pv_ip -= 0.05
            flags.append("glycan_shielded_vhh_site")
        if ctx["m_ngly"] < 10.0:
            pm_ip -= 0.05
            flags.append("glycan_shielded_mb_site")
        if ntm > 0 and ctx["m_mem"] < 14.0:
            flags.append("membrane_proximal")

        pv_ip = max(0.0, pv_ip)
        pm_ip = max(0.0, pm_ip)
        l_vhh = _iptm_to_shared_100(pv_ip)
        l_mb = _iptm_to_shared_100(pm_ip)
        p_win = float(mod_w.predict_proba(xr[:, idx_w])[0, 1])
        p_vh = float(mod_vh.predict_proba(xr[:, idx_v])[0, 1])
        p_mh = float(mod_mh.predict_proba(xr[:, idx_m])[0, 1])

        best_ip = max(pv_ip, pm_ip)
        best_diff = _difficulty_tier(best_ip, blocked=(cnt["union_viable"] == 0))

        # Actionable modality recommendation on the SHARED honest scale:
        if cnt["union_viable"] == 0 or best_ip < 0.30:
            rec_mod = "Challenging"
        elif pv_ip >= 0.34 and pm_ip >= 0.40 and m_viable > 0:
            rec_mod = "Dual-Tractable"
        elif p_win >= 0.60 or m_viable == 0:
            rec_mod = "VHH-Preferred" if pv_ip >= 0.32 else "Challenging"
        elif p_win <= 0.40 and pm_ip >= 0.35:
            rec_mod = "Minibinder-Preferred"
        else:
            rec_mod = "VHH-Preferred" if p_win >= 0.50 else "Minibinder-Preferred"

        tier_counts[rec_mod] += 1
        tier_by_tm[tmc][rec_mod] += 1

        prot_out_rows.append({
            **base,
            "best_vhh_ep": ctx["best_vhh_ep"],
            "best_mb_ep": ctx["best_mb_ep"],
            "pred_vhh_iptm": round(pv_ip, 3),
            "pred_mb_iptm": round(pm_ip, 3),
            "L_vhh_abs": l_vhh,
            "L_mb_abs": l_mb,
            "p_vhh_beats_mb": round(p_win, 3),
            "p_vhh_hit40": round(p_vh, 3),
            "p_mb_hit40": round(p_mh, 3),
            "best_site_difficulty": best_diff,
            "recommended_modality": rec_mod,
            "risk_flags": ",".join(flags),
            "has_exp_vhh": r["has_exp_vhh"], "has_exp_fab": r["has_exp_fab"], "has_bindome": r["has_bindome"],
            "bg_vhh_top5_iptm_ec": round(bg["y_vhh"], 3) if bg else "",
            "bg_mb_top5_iptm_ec": round(bg["y_mb"], 3) if bg else "",
        })

    # Write Epitope Atlas (gzipped TSV to keep git lean: 57,320 rows ~ 2 MB .tsv.gz!) and Protein Summary TSV
    import gzip

    ep_gz = out_dir / "surfaceome_epitope_atlas_v3_0.tsv.gz"
    with gzip.open(ep_gz, "wt", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=list(ep_out_rows[0].keys()), delimiter="\t")
        w.writeheader()
        w.writerows(ep_out_rows)

    prot_tsv = out_dir / "surfaceome_ligandability_v3_0.tsv"
    with open(prot_tsv, "w", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=list(prot_out_rows[0].keys()), delimiter="\t")
        w.writeheader()
        w.writerows(prot_out_rows)

    atlas_raw_sum = json.load(open(args.atlas_summary_json))
    reg = {
        "schema_version": "surfaceome-epitope-atlas-v3.0",
        "updated_at": "2026-12-16",
        "n_genes": len(prot_out_rows),
        "n_epitopes_total": len(ep_out_rows),
        "epitope_difficulty_counts_vhh": dict(ep_diff_totals_vhh),
        "epitope_difficulty_counts_mb": dict(ep_diff_totals_mb),
        "protein_calibration_loo_cv_54": loo_metrics,
        "sabdab_multi_epitope_validation": atlas_raw_sum["sabdab_multi_epitope_validation"],
        "tier_counts_all": dict(tier_counts),
        "tier_counts_by_tm": {k: dict(v) for k, v in tier_by_tm.items()},
    }
    with open(out_dir / "atlas_v3_0_registry.json", "w") as fh:
        json.dump(reg, fh, indent=2)

    print("=== Epitope Difficulty Census (57,320 Non-Overlapping EC Epitopes) ===")
    print("  VHH:", dict(ep_diff_totals_vhh))
    print("  MB :", dict(ep_diff_totals_mb))
    print("=== Protein Tier Counts (5,317 Genes) ===")
    for k, v in tier_counts.most_common():
        print(f"  {k:24s}: {v:5d}")
    print("=== By TM Class ===")
    for tmc in ("1-TM", "multi-TM", "0-TM"):
        print(f"  {tmc:8s}: {dict(tier_by_tm[tmc])}")


if __name__ == "__main__":
    main()
