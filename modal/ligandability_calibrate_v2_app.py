"""De-biased v2 L1 surfaceome ligandability calibration (VHH vs Minibinder) and
stratified 48-target 1-TM + multi-TM generative calibration panel builder.

Fixes all four v1 caveats:
  1. Drops `has_tm` and `membrane_clearance_clip` from the intrinsic site scorer
     (eliminates SAbDab GPCR crystallization selection bias; membrane clearance is
     retained strictly as a physical steric flag/penalty).
  2. Gates training and patch calling on structured EC residues (`pLDDT >= 70`,
     `RSA >= 0.05`, `DeepTMHMM v1 == O`) to eliminate AF2 disordered-loop artifacts.
  3. Uses balanced sample weighting in BOTH LR and GBDT + empirical percentile
     calibration (0-100 scale) so `L_vhh` and `L_minibinder` are apples-to-apples.
  4. Tests joint Fab+VHH training (`vhh_only` vs `fab_vhh_joint` vs `fab_vhh_2x`)
     evaluated strictly on held-out VHH proteins via 5-fold gene-grouped CV.
  5. Flags possible DeepTMHMM v1 Type-II topology flips (`n_tm==1`, `n_ec<30`, `n_ic>150`)
     and selects a clean 48-target panel (24 x 1-TM, 24 x multi-TM; NO 0-TM) with
     ready-to-run cropped PDBs and explicit EC `binding` / TM+IC `not_binding` masks
     saved to `/vol/panel_v2/` for paired BoltzGen VHH vs Minibinder sweeps.

Usage:
    uv run --with modal modal run modal/ligandability_calibrate_v2_app.py::calibrate_v2
"""

from __future__ import annotations

import os
from typing import Any

import modal

app = modal.App("surfaceome-ligandability-calibrate-v2")
vol = modal.Volume.from_name("surfaceome-ligandability")
bindome_vol = modal.Volume.from_name("bindome-concordance")


def _harden(img: modal.Image) -> modal.Image:
    if modal.is_local():
        from accessible_surfaceome.trust_store import harden

        return harden(img)
    return img


cal_image = _harden(
    modal.Image.debian_slim(python_version="3.11").uv_pip_install(
        "numpy>=1.26",
        "scipy>=1.12",
        "pandas>=2.2",
        "scikit-learn>=1.5",
    )
)


@app.function(
    image=cal_image,
    volumes={"/vol": vol, "/bindome_vol": bindome_vol},
    timeout=3600,
    cpu=4.0,
    memory=16384,
)
def calibrate_v2() -> dict[str, Any]:
    import collections as C
    import csv
    import json

    import numpy as np
    from sklearn.ensemble import HistGradientBoostingClassifier
    from sklearn.impute import SimpleImputer
    from sklearn.linear_model import LogisticRegression
    from sklearn.metrics import average_precision_score, roc_auc_score
    from sklearn.model_selection import GroupKFold
    from sklearn.pipeline import Pipeline
    from sklearn.preprocessing import StandardScaler

    meta = json.load(open("/vol/l1_inputs_v4.json"))["members"]
    sabdab_all = json.load(open("/vol/tracks/sabdab_contacts_v1/all_contacts.json"))
    bindome_meta = json.load(open("/bindome_vol/bindome_meta.json"))
    sb_data = json.load(open("/bindome_vol/sb.json"))

    # SAbDab ground truth
    vhh_res: dict[str, set[int]] = C.defaultdict(set)
    fab_res: dict[str, set[int]] = C.defaultdict(set)
    for r in sabdab_all:
        if r.get("status") != "ok" or not r.get("contacts"):
            continue
        acc = r["uniprot_acc"]
        cts = set(int(x) for x in r["contacts"])
        if r["modality"] == "vhh":
            vhh_res[acc] |= cts
        elif r["modality"] == "fab":
            fab_res[acc] |= cts

    # Bindome ground truth
    bindome_recs: dict[str, dict] = {}
    rec_dir = "/bindome_vol/records"
    if os.path.isdir(rec_dir):
        for fn in os.listdir(rec_dir):
            if fn.endswith(".json"):
                d = json.load(open(os.path.join(rec_dir, fn)))
                bindome_recs[d["acc"]] = d

    bindome_windows: dict[str, list[tuple[int, int]]] = {}
    for acc, bm in bindome_meta.items():
        wins = {
            (int(m["uniprot_start"]), int(m["uniprot_end"]))
            for m in (bm.get("metrics") or [])
            if m.get("uniprot_start") is not None and m.get("uniprot_end") is not None
        }
        if wins:
            bindome_windows[acc] = sorted(wins)

    sb_anchors: dict[str, list[int]] = C.defaultdict(list)
    for s in sb_data.get("sites", []):
        sb_anchors[s["uniprot_acc"]].append(int(s["anchor_residue"]))

    bio_dir = "/vol/tracks/biophysics_v1"
    pesto_dir = "/vol/tracks/pesto_v4_1"
    dt_dir = "/vol/tracks/discotope3_v1"

    # Intrinsic de-biased features (NO has_tm, NO membrane_clearance_clip!)
    # Membrane clearance & N-glycans remain explicit physical accessibility flags.
    FEAT_INTRINSIC = [
        "plddt", "plddt_nb10", "rsa", "sasa",
        "cn_10", "cn_14", "hse_up", "hse_down", "hse_ratio", "protrusion_cx",
        "hydro_kd_nb10", "hydro_sasa_nb10", "hydro_sasa_frac_nb10",
        "polar_frac_nb10", "arom_frac_nb10", "charge_nb10", "abs_charge_nb10",
        "is_helix", "is_sheet",
        "fpocket_score", "fpocket_drug", "fpocket_vol_log", "fpocket_alpha",
        "nearest_nglycan_clip", "nglycans_12", "nglycans_18",
        "nearest_disulfide_clip",
        "pesto_protein", "pesto_ligand", "pesto_ion", "pesto_lipid", "pesto_dna_rna",
        "discotope_score",
    ]
    FEAT_WITH_MASIF = FEAT_INTRINSIC + ["masif_max", "masif_mean"]

    def load_member(cid: str):
        bp = f"{bio_dir}/{cid}.npz"
        if not os.path.exists(bp):
            return None
        b = np.load(bp, allow_pickle=False)
        res_id = b["res_id"].astype(np.int32)
        off = int(b["residue_offset"])
        n = len(res_id)
        r2i = {int(r): i for i, r in enumerate(res_id)}

        p_prot = np.full(n, np.nan, dtype=np.float32)
        p_lig = np.full(n, np.nan, dtype=np.float32)
        p_ion = np.full(n, np.nan, dtype=np.float32)
        p_lip = np.full(n, np.nan, dtype=np.float32)
        p_dna = np.full(n, np.nan, dtype=np.float32)
        pp = f"{pesto_dir}/{cid}.npz"
        if os.path.exists(pp):
            pz = np.load(pp, allow_pickle=False)
            for k, r in enumerate(pz["res_id"]):
                idx = r2i.get(int(r))
                if idx is not None:
                    p_prot[idx] = pz["protein"][k]
                    p_lig[idx] = pz["ligand"][k]
                    p_ion[idx] = pz["ion"][k]
                    p_lip[idx] = pz["lipid"][k]
                    p_dna[idx] = pz["dna_rna"][k]

        dt_sc = np.full(n, np.nan, dtype=np.float32)
        dp = f"{dt_dir}/{cid}.npz"
        if os.path.exists(dp):
            dz = np.load(dp, allow_pickle=False)
            for k, r in enumerate(dz["res_id"]):
                idx = r2i.get(int(r))
                if idx is not None:
                    dt_sc[idx] = dz["discotope_score"][k]

        hse_u = b["hse_up"]
        hse_d = b["hse_down"]
        hse_ratio = hse_u / np.maximum(hse_u + hse_d, 1.0)
        tot_sasa10 = np.maximum(b["total_sasa_nb10"], 1.0)
        hydro_frac10 = b["hydro_sasa_nb10"] / tot_sasa10
        sse = b["sse"]
        ngly_clip = np.clip(b["nearest_nglycan"], 0.0, 40.0).astype(np.float32)
        ds_clip = np.clip(b["nearest_disulfide"], 0.0, 40.0).astype(np.float32)
        fp_vol_log = np.log1p(np.maximum(b["fpocket_vol"], 0.0)).astype(np.float32)

        X = np.column_stack([
            b["plddt"], b["plddt_nb10"], b["rsa"], b["sasa"],
            b["cn_10"], b["cn_14"], hse_u, hse_d, hse_ratio, b["protrusion_cx"],
            b["hydro_kd_nb10"], b["hydro_sasa_nb10"], hydro_frac10,
            b["polar_frac_nb10"], b["arom_frac_nb10"], b["charge_nb10"], b["abs_charge_nb10"],
            (sse == 1).astype(np.float32), (sse == 2).astype(np.float32),
            b["fpocket_score"], b["fpocket_drug"], fp_vol_log, b["fpocket_alpha"],
            ngly_clip, b["nglycans_12"].astype(np.float32), b["nglycans_18"].astype(np.float32),
            ds_clip,
            p_prot, p_lig, p_ion, p_lip, p_dna,
            dt_sc,
            b["masif_max"], b["masif_mean"],
        ]).astype(np.float32)

        return {
            "cid": cid,
            "res_id": res_id,
            "ordered_pos": res_id - off,
            "topo": b["topo"],
            "ca_xyz": b["ca_xyz"],
            "plddt": b["plddt"],
            "rsa": b["rsa"],
            "mem": b["membrane_clearance"],
            "ngly": ngly_clip,
            "fpocket": b["fpocket_score"],
            "hydro10": b["hydro_sasa_nb10"],
            "X": X,
        }

    # Primary human L1 members (2,420 unique base accessions)
    human_by_base: dict[str, list[str]] = C.defaultdict(list)
    for cid, info in meta.items():
        if info.get("species") == "human":
            human_by_base[info["acc"].split("-")[0]].append(cid)

    primary_cids = [
        sorted(cids, key=lambda c: (0 if "-" not in meta[c]["acc"] else 1, -int(meta[c].get("ordered_length_aa") or 0), c))[0]
        for _, cids in sorted(human_by_base.items())
    ]

    # Collect structured exposed EC datasets (`topo==1`, `rsa>=0.05`, `plddt>=70`)
    ds_vhh = {"X": [], "y": [], "g": []}
    ds_fab = {"X": [], "y": [], "g": []}
    ds_mb = {"X": [], "y": [], "g": []}
    loaded = {}

    for cid in primary_cids:
        m = load_member(cid)
        if m is None:
            continue
        loaded[cid] = m
        base = meta[cid]["acc"].split("-")[0]
        res_id = m["res_id"]
        ec_struct = (m["topo"] == 1) & (m["rsa"] >= 0.05) & (m["plddt"] >= 70.0)
        if not ec_struct.any():
            continue

        if base in vhh_res:
            yv = np.array([1 if int(r) in vhh_res[base] else 0 for r in res_id[ec_struct]], dtype=np.int8)
            if yv.sum() >= 3 and (yv == 0).sum() >= 10:
                ds_vhh["X"].append(m["X"][ec_struct])
                ds_vhh["y"].append(yv)
                ds_vhh["g"].extend([base] * len(yv))

        if base in fab_res:
            yf = np.array([1 if int(r) in fab_res[base] else 0 for r in res_id[ec_struct]], dtype=np.int8)
            if yf.sum() >= 3 and (yf == 0).sum() >= 10:
                ds_fab["X"].append(m["X"][ec_struct])
                ds_fab["y"].append(yf)
                ds_fab["g"].extend([base] * len(yf))

        brec = bindome_recs.get(base)
        bwins = bindome_windows.get(base)
        if brec and bwins and (brec.get("n_designs_used") or 0) >= 3:
            n_des = int(brec["n_designs_used"])
            iface = {int(k): int(v) for k, v in (brec.get("iface") or {}).items()}
            floor = max(1, int(0.20 * n_des))
            mb_set = {r for r, cnt in iface.items() if cnt >= floor}
            in_win = np.array([any(s <= int(r) <= e for (s, e) in bwins) for r in res_id], dtype=bool)
            mask_mb = ec_struct & in_win
            if mask_mb.sum() >= 20:
                ym = np.array([1 if int(r) in mb_set else 0 for r in res_id[mask_mb]], dtype=np.int8)
                if ym.sum() >= 3 and (ym == 0).sum() >= 10:
                    ds_mb["X"].append(m["X"][mask_mb])
                    ds_mb["y"].append(ym)
                    ds_mb["g"].extend([base] * len(ym))

    Xv, yv, gv = np.vstack(ds_vhh["X"]), np.concatenate(ds_vhh["y"]), np.array(ds_vhh["g"])
    Xf, yf, gf = np.vstack(ds_fab["X"]), np.concatenate(ds_fab["y"]), np.array(ds_fab["g"])
    Xm, ym, gm = np.vstack(ds_mb["X"]), np.concatenate(ds_mb["y"]), np.array(ds_mb["g"])

    print(f"Structured EC (pLDDT>=70): VHH={len(set(gv))} prots ({int(yv.sum())}/{len(yv)} pos), Fab={len(set(gf))} prots ({int(yf.sum())}/{len(yf)} pos), MB={len(set(gm))} prots ({int(ym.sum())}/{len(ym)} pos)", flush=True)

    # Helper: balanced GBDT + balanced LR blend
    def _balanced_weights(y_arr, extra_w=None):
        p = y_arr.mean()
        w = np.where(y_arr == 1, 0.5 / max(p, 1e-6), 0.5 / max(1.0 - p, 1e-6))
        if extra_w is not None:
            w = w * extra_w
        return w

    def _fit_blend(X_tr, y_tr, extra_w=None):
        sw = _balanced_weights(y_tr, extra_w)
        lr = Pipeline([
            ("imp", SimpleImputer(strategy="median")),
            ("sc", StandardScaler()),
            ("lr", LogisticRegression(C=0.3, max_iter=500)),
        ])
        lr.fit(X_tr, y_tr, lr__sample_weight=sw)
        gb = HistGradientBoostingClassifier(
            max_iter=150, max_depth=4, learning_rate=0.05, min_samples_leaf=50,
            l2_regularization=5.0, random_state=42,
        )
        gb.fit(X_tr, y_tr, sample_weight=sw)
        return lr, gb

    def _pred_blend(lr, gb, X_te):
        return 0.5 * lr.predict_proba(X_te)[:, 1] + 0.5 * gb.predict_proba(X_te)[:, 1]

    n_uni = len(FEAT_INTRINSIC)

    # 5-fold gene-grouped CV for VHH: compare vhh_only vs fab_vhh_joint vs fab_vhh_2x
    gkf = GroupKFold(n_splits=5)
    vhh_cv_variants = {}
    for variant, vhh_mult in [("vhh_only", None), ("fab_vhh_1x", 1.0), ("fab_vhh_2x", 2.0)]:
        oof = np.zeros(len(yv), dtype=np.float64)
        p_aucs = []
        for tr, te in gkf.split(Xv[:, :n_uni], yv, gv):
            te_genes = set(gv[te])
            if vhh_mult is None:
                lr, gb = _fit_blend(Xv[tr, :n_uni], yv[tr])
            else:
                # Add Fab proteins NOT in test VHH fold
                keep_f = np.array([g not in te_genes for g in gf], dtype=bool)
                X_tr = np.vstack([Xv[tr, :n_uni], Xf[keep_f, :n_uni]])
                y_tr = np.concatenate([yv[tr], yf[keep_f]])
                ew = np.concatenate([np.full(len(tr), vhh_mult), np.ones(int(keep_f.sum()))])
                lr, gb = _fit_blend(X_tr, y_tr, extra_w=ew)
            oof[te] = _pred_blend(lr, gb, Xv[te, :n_uni])
            for g in te_genes:
                mg = gv[te] == g
                if yv[te][mg].sum() >= 3 and (yv[te][mg] == 0).sum() >= 5:
                    p_aucs.append(float(roc_auc_score(yv[te][mg], oof[te][mg])))
        br = float(yv.mean())
        thr = np.quantile(oof, 0.90)
        vhh_cv_variants[variant] = {
            "auroc_pooled": round(float(roc_auc_score(yv, oof)), 4),
            "auroc_prot_median": round(float(np.median(p_aucs)), 4),
            "pr_auc": round(float(average_precision_score(yv, oof)), 4),
            "pr_lift": round(float(average_precision_score(yv, oof) / br), 2),
            "top10_enrichment": round(float(yv[oof >= thr].mean() / br), 2),
        }
        print(f"  VHH CV [{variant:12s}]: {vhh_cv_variants[variant]}", flush=True)

    # 5-fold gene-grouped CV for Minibinder (de-biased, structured EC, universal vs +MaSIF)
    mb_cv_variants = {}
    for variant, ncols in [("mb_universal", n_uni), ("mb_with_masif", len(FEAT_WITH_MASIF))]:
        oof = np.zeros(len(ym), dtype=np.float64)
        p_aucs = []
        for tr, te in gkf.split(Xm[:, :ncols], ym, gm):
            lr, gb = _fit_blend(Xm[tr, :ncols], ym[tr])
            oof[te] = _pred_blend(lr, gb, Xm[te, :ncols])
            for g in set(gm[te]):
                mg = gm[te] == g
                if ym[te][mg].sum() >= 3 and (ym[te][mg] == 0).sum() >= 5:
                    p_aucs.append(float(roc_auc_score(ym[te][mg], oof[te][mg])))
        br = float(ym.mean())
        thr = np.quantile(oof, 0.90)
        mb_cv_variants[variant] = {
            "auroc_pooled": round(float(roc_auc_score(ym, oof)), 4),
            "auroc_prot_median": round(float(np.median(p_aucs)), 4),
            "pr_auc": round(float(average_precision_score(ym, oof)), 4),
            "pr_lift": round(float(average_precision_score(ym, oof) / br), 2),
            "top10_enrichment": round(float(ym[oof >= thr].mean() / br), 2),
        }
        print(f"  MB  CV [{variant:12s}]: {mb_cv_variants[variant]}", flush=True)

    # Fit final de-biased v2 models:
    # - VHH: best joint Fab+VHH variant (highest pooled AUROC)
    best_vhh_var = max(vhh_cv_variants, key=lambda k: vhh_cv_variants[k]["auroc_pooled"])
    if best_vhh_var == "vhh_only":
        lr_vhh, gb_vhh = _fit_blend(Xv[:, :n_uni], yv)
    else:
        mult = 2.0 if best_vhh_var == "fab_vhh_2x" else 1.0
        X_tr_v = np.vstack([Xv[:, :n_uni], Xf[:, :n_uni]])
        y_tr_v = np.concatenate([yv, yf])
        ew_v = np.concatenate([np.full(len(yv), mult), np.ones(len(yf))])
        lr_vhh, gb_vhh = _fit_blend(X_tr_v, y_tr_v, extra_w=ew_v)

    # - Minibinder: use universal + MaSIF (L1 has 2698/2699 MaSIF) AND also keep universal-only reference
    lr_mb, gb_mb = _fit_blend(Xm, ym)
    lr_mb_uni, gb_mb_uni = _fit_blend(Xm[:, :n_uni], ym)

    # Compute empirical CDF reference distributions over ALL human L1 structured exposed EC residues
    ref_vhh_list, ref_mb_list = [], []
    raw_preds: dict[str, tuple[np.ndarray, np.ndarray, np.ndarray]] = {}
    for cid, m in loaded.items():
        ec_s = (m["topo"] == 1) & (m["rsa"] >= 0.05) & (m["plddt"] >= 70.0)
        if not ec_s.any():
            continue
        pv = _pred_blend(lr_vhh, gb_vhh, m["X"][ec_s, :n_uni])
        pm = _pred_blend(lr_mb, gb_mb, m["X"][ec_s])
        raw_preds[cid] = (ec_s, pv, pm)
        ref_vhh_list.append(pv)
        ref_mb_list.append(pm)

    ref_vhh_sorted = np.sort(np.concatenate(ref_vhh_list))
    ref_mb_sorted = np.sort(np.concatenate(ref_mb_list))

    def to_pct(vals: np.ndarray, ref_sorted: np.ndarray) -> np.ndarray:
        return 100.0 * np.searchsorted(ref_sorted, vals, side="right") / len(ref_sorted)

    # Score all primary human L1 proteins + detect possible Type-II flips
    prot_rows = []
    n_type2_flips = 0
    for cid in primary_cids:
        m = loaded.get(cid)
        if m is None:
            continue
        info = meta[cid]
        base = info["acc"].split("-")[0]
        prt = info.get("prt") or ""
        n_tm = 0
        in_m = False
        for ch in prt:
            if ch in ("M", "B"):
                if not in_m:
                    n_tm += 1
                    in_m = True
            else:
                in_m = False
        n_ec = int((m["topo"] == 1).sum())
        n_ic = int((m["topo"] == 2).sum())
        n_ec_struct = int(((m["topo"] == 1) & (m["rsa"] >= 0.05) & (m["plddt"] >= 70.0)).sum())
        possible_flip = (n_tm == 1 and n_ec < 30 and n_ic > 150)
        if possible_flip:
            n_type2_flips += 1

        if cid not in raw_preds or n_ec_struct < 10:
            prot_rows.append({
                "candidate_id": cid, "uniprot_acc": info["acc"], "gene_symbol": info.get("sym") or "",
                "n_tm": n_tm, "tm_class": "0-TM" if n_tm == 0 else ("1-TM" if n_tm == 1 else "multi-TM"),
                "possible_type2_flip": int(possible_flip),
                "total_aa": len(m["res_id"]), "n_ec": n_ec, "n_ec_struct": n_ec_struct,
                "vhh_pct": "", "mb_pct": "", "vhh_minus_mb_pct": "",
                "vhh_top10_raw": "", "mb_top10_raw": "",
                "best_patch_plddt": "", "best_patch_nglycan_A": "", "best_patch_mem_A": "",
                "has_exp_vhh": int(base in vhh_res), "has_exp_fab": int(base in fab_res),
                "has_bindome": int(base in bindome_recs and (bindome_recs[base].get("n_designs_used") or 0) >= 3),
                "has_surface_bind": int(base in sb_anchors),
            })
            continue

        ec_s, pv, pm = raw_preds[cid]
        pv_pct = to_pct(pv, ref_vhh_sorted)
        pm_pct = to_pct(pm, ref_mb_sorted)
        k10 = min(10, len(pv_pct))
        v_top_idx = np.argsort(pv_pct)[-k10:]
        m_top_idx = np.argsort(pm_pct)[-k10:]
        vhh_pct = float(pv_pct[v_top_idx].mean())
        mb_pct = float(pm_pct[m_top_idx].mean())

        # Biophysical context of top structured EC patch
        top_union = np.unique(np.concatenate([v_top_idx, m_top_idx]))
        ec_plddt = m["plddt"][ec_s]
        ec_ngly = m["ngly"][ec_s]
        ec_mem = m["mem"][ec_s]

        prot_rows.append({
            "candidate_id": cid, "uniprot_acc": info["acc"], "gene_symbol": info.get("sym") or "",
            "n_tm": n_tm, "tm_class": "0-TM" if n_tm == 0 else ("1-TM" if n_tm == 1 else "multi-TM"),
            "possible_type2_flip": int(possible_flip),
            "total_aa": len(m["res_id"]), "n_ec": n_ec, "n_ec_struct": n_ec_struct,
            "vhh_pct": round(vhh_pct, 2),
            "mb_pct": round(mb_pct, 2),
            "vhh_minus_mb_pct": round(vhh_pct - mb_pct, 2),
            "vhh_top10_raw": round(float(pv[v_top_idx].mean()), 4),
            "mb_top10_raw": round(float(pm[m_top_idx].mean()), 4),
            "best_patch_plddt": round(float(ec_plddt[top_union].mean()), 1),
            "best_patch_nglycan_A": round(float(np.median(ec_ngly[top_union])), 1),
            "best_patch_mem_A": round(float(np.nanmedian(ec_mem[top_union])), 1) if n_tm > 0 and not np.isnan(ec_mem[top_union]).all() else "",
            "has_exp_vhh": int(base in vhh_res), "has_exp_fab": int(base in fab_res),
            "has_bindome": int(base in bindome_recs and (bindome_recs[base].get("n_designs_used") or 0) >= 3),
            "has_surface_bind": int(base in sb_anchors),
        })

    # Topology distribution check (should NO LONGER have GPCR bias!)
    topo_summary_v2 = {}
    for tmc in ("0-TM", "1-TM", "multi-TM"):
        sub = [r for r in prot_rows if r["tm_class"] == tmc and r["vhh_pct"] != "" and not r["possible_type2_flip"]]
        if sub:
            topo_summary_v2[tmc] = {
                "n_proteins": len(sub),
                "med_vhh_pct": round(float(np.median([r["vhh_pct"] for r in sub])), 2),
                "med_mb_pct": round(float(np.median([r["mb_pct"] for r in sub])), 2),
                "med_diff_pct": round(float(np.median([r["vhh_minus_mb_pct"] for r in sub])), 2),
            }

    # ------------------------------------------------------------------
    # Build clean 48-target stratified panel: 24 x 1-TM, 24 x multi-TM (NO 0-TM!)
    # AND prepare cropped PDBs + exact EC binding / TM+IC not_binding masks!
    # ------------------------------------------------------------------
    def _cropped_span(cid: str, n_tm: int):
        """Return (keep_res_ids, ec_res_ids, non_ec_res_ids) for fast, realistic BoltzGen input."""
        m = loaded[cid]
        res_id = m["res_id"]
        topo = m["topo"]
        plddt = m["plddt"]
        if n_tm == 1:
            # Keep extracellular residues (trim disordered N/C termini with pLDDT < 50)
            ec_idx = np.where(topo == 1)[0]
            if len(ec_idx) == 0:
                return None
            # Find contiguous structured EC span
            good = ec_idx[plddt[ec_idx] >= 55.0]
            if len(good) < 40:
                good = ec_idx
            lo, hi = int(good[0]), int(good[-1])
            keep_idx = np.arange(lo, hi + 1)
            # Only keep EC residues inside [lo..hi]
            keep_idx = keep_idx[topo[keep_idx] == 1]
            if len(keep_idx) > 360:
                return None  # prefer compact ECDs for fast apples-to-apples design
            keep_r = res_id[keep_idx]
            ec_r = keep_r
            non_ec_r = np.array([], dtype=np.int32)
            return keep_r, ec_r, non_ec_r
        else:
            # Multi-TM: keep intact folded TM+ECL core (from first structured/TM residue to last)
            core = np.where((topo == 3) | ((topo == 1) & (plddt >= 55.0)))[0]
            if len(core) == 0:
                return None
            lo = max(0, int(core[0]) - 5)
            hi = min(len(res_id) - 1, int(core[-1]) + 5)
            keep_idx = np.arange(lo, hi + 1)
            if len(keep_idx) > 420:
                return None
            keep_r = res_id[keep_idx]
            ec_r = keep_r[topo[keep_idx] == 1]
            non_ec_r = keep_r[topo[keep_idx] != 1]
            if len(ec_r) < 30:
                return None
            return keep_r, ec_r, non_ec_r

    def _to_ranges(nums: list[int]) -> str:
        if not nums:
            return ""
        nums = sorted(set(int(x) for x in nums))
        ranges = []
        s = e = nums[0]
        for x in nums[1:]:
            if x == e + 1:
                e = x
            else:
                ranges.append(f"{s}..{e}" if e > s else f"{s}")
                s = e = x
        ranges.append(f"{s}..{e}" if e > s else f"{s}")
        return ",".join(ranges)

    elig_1tm = []
    elig_mtm = []
    spans_cache = {}
    for r in prot_rows:
        if r["vhh_pct"] == "" or r["possible_type2_flip"] or "-" in r["uniprot_acc"]:
            continue
        if r["tm_class"] == "0-TM":
            continue
        if r["n_ec_struct"] < 35:
            continue
        sp = _cropped_span(r["candidate_id"], r["n_tm"])
        if sp is None:
            continue
        keep_r, ec_r, non_ec_r = sp
        spans_cache[r["candidate_id"]] = (keep_r, ec_r, non_ec_r)
        r_ext = {**r, "cropped_aa": len(keep_r), "cropped_ec_aa": len(ec_r)}
        if r["tm_class"] == "1-TM":
            elig_1tm.append(r_ext)
        else:
            elig_mtm.append(r_ext)

    panel = []
    seen = set()

    def _pick(cands, stratum, n_pick, prefer_syms=None):
        picked = 0
        ordered = list(cands)
        if prefer_syms:
            pref_set = set(prefer_syms)
            ordered = [r for r in ordered if r["gene_symbol"] in pref_set] + [r for r in ordered if r["gene_symbol"] not in pref_set]
        for r in ordered:
            if r["candidate_id"] in seen:
                continue
            seen.add(r["candidate_id"])
            panel.append({**r, "panel_stratum": stratum})
            picked += 1
            if picked >= n_pick:
                break

    # --- 24 x 1-TM ---
    # 6 known controls (mix of VHH + wet-lab minibinder + Bindome anchors!)
    _pick(
        sorted([r for r in elig_1tm if r["has_exp_vhh"] or r["has_bindome"]], key=lambda x: -(x["vhh_pct"] + x["mb_pct"])),
        "1TM_known_ctrl",
        6,
        prefer_syms=["CD274", "CTLA4", "IL2RA", "IL7R", "CD38", "IFNAR2", "TIGIT", "TNFRSF1A"],
    )
    # 6 VHH-favored 1-TM
    _pick(sorted(elig_1tm, key=lambda x: -x["vhh_minus_mb_pct"]), "1TM_vhh_favored", 6)
    # 6 Minibinder-favored 1-TM
    _pick(sorted(elig_1tm, key=lambda x: x["vhh_minus_mb_pct"]), "1TM_mb_favored", 6)
    # 6 Hard / dual-low 1-TM (still folded, pLDDT>=75, to test true failures vs easy)
    _pick(
        sorted([r for r in elig_1tm if float(r["best_patch_plddt"]) >= 75.0], key=lambda x: (x["vhh_pct"] + x["mb_pct"])),
        "1TM_dual_low",
        6,
    )

    # --- 24 x multi-TM ---
    # 6 known VHH GPCR/multi-TM controls
    _pick(
        sorted([r for r in elig_mtm if r["has_exp_vhh"]], key=lambda x: -x["vhh_pct"]),
        "multiTM_known_vhh",
        6,
        prefer_syms=["ADRB2", "OXTR", "OPRK1", "AGTR1", "MC4R", "APLNR", "TAAR1"],
    )
    # 6 VHH-favored multi-TM
    _pick(sorted(elig_mtm, key=lambda x: -x["vhh_minus_mb_pct"]), "multiTM_vhh_favored", 6)
    # 6 Minibinder-favored multi-TM
    _pick(sorted(elig_mtm, key=lambda x: x["vhh_minus_mb_pct"]), "multiTM_mb_favored", 6)
    # 6 Hard / dual-low multi-TM (folded, pLDDT>=75)
    _pick(
        sorted([r for r in elig_mtm if float(r["best_patch_plddt"]) >= 75.0], key=lambda x: (x["vhh_pct"] + x["mb_pct"])),
        "multiTM_dual_low",
        6,
    )

    # Write cropped PDBs (renumbered 1..N_crop cleanly on chain A!) + manifest JSON for BoltzGen
    panel_dir = "/vol/panel_v2"
    pdb_out_dir = f"{panel_dir}/pdbs"
    os.makedirs(pdb_out_dir, exist_ok=True)
    panel_manifest = []

    for r in panel:
        cid = r["candidate_id"]
        keep_r, ec_r, non_ec_r = spans_cache[cid]
        keep_set = set(int(x) for x in keep_r)
        ec_set = set(int(x) for x in ec_r)
        # Map old resnum -> new 1-based contiguous resnum
        sorted_keep = sorted(keep_set)
        old_to_new = {old: i + 1 for i, old in enumerate(sorted_keep)}

        src_pdb = f"/vol/pdbs/{cid}.pdb"
        dst_pdb = f"{pdb_out_dir}/{cid}.pdb"
        atom_serial = 1
        with open(src_pdb) as fin, open(dst_pdb, "w") as fout:
            for ln in fin:
                if not ln.startswith("ATOM"):
                    continue
                try:
                    rid = int(ln[22:26])
                except ValueError:
                    continue
                if rid not in old_to_new:
                    continue
                # Force chain A and contiguous 1-based residue numbering for BoltzGen clarity
                new_rid = old_to_new[rid]
                new_ln = f"{ln[:6]}{atom_serial:5d}{ln[11:21]}A{new_rid:4d} {ln[27:]}"
                fout.write(new_ln)
                atom_serial += 1
            fout.write("END\n")

        ec_new = [old_to_new[x] for x in sorted_keep if x in ec_set]
        non_ec_new = [old_to_new[x] for x in sorted_keep if x not in ec_set]
        # Structured exposed EC subset inside cropped PDB (for reference / analysis)
        m = loaded[cid]
        ec_struct_old = {
            int(m["res_id"][i])
            for i in range(len(m["res_id"]))
            if m["topo"][i] == 1 and m["rsa"][i] >= 0.05 and m["plddt"][i] >= 70.0
        }
        ec_struct_new = [old_to_new[x] for x in sorted_keep if x in ec_struct_old]

        panel_manifest.append({
            **r,
            "cropped_pdb": dst_pdb,
            "n_cropped_res": len(sorted_keep),
            "ec_ranges_new": _to_ranges(ec_new),
            "non_ec_ranges_new": _to_ranges(non_ec_new),
            "ec_struct_ranges_new": _to_ranges(ec_struct_new),
            "old_to_new_offset_min": sorted_keep[0],
            "new_to_old": {str(v): int(k) for k, v in old_to_new.items()},
        })

    # Save v2 outputs
    out_dir = "/vol/calibration/v2"
    os.makedirs(out_dir, exist_ok=True)

    def write_tsv(path, rows, drop_keys=()):
        if not rows:
            return
        keys = [k for k in rows[0].keys() if k not in drop_keys]
        with open(path, "w", newline="") as fh:
            w = csv.DictWriter(fh, fieldnames=keys, delimiter="\t", lineterminator="\n")
            w.writeheader()
            for r in rows:
                w.writerow({k: r[k] for k in keys})

    write_tsv(f"{out_dir}/l1_protein_scores_v2.tsv", prot_rows)
    write_tsv(f"{out_dir}/panel_48_v2.tsv", panel_manifest, drop_keys=("new_to_old", "cropped_pdb"))
    json.dump(panel_manifest, open(f"{panel_dir}/manifest.json", "w"), indent=2)

    report_v2 = {
        "best_vhh_variant": best_vhh_var,
        "vhh_cv_5fold_structured_ec": vhh_cv_variants,
        "minibinder_cv_5fold_structured_ec": mb_cv_variants,
        "n_possible_type2_flips_flagged": n_type2_flips,
        "topology_score_summary_v2": topo_summary_v2,
        "panel_48_strata_counts": dict(C.Counter(r["panel_stratum"] for r in panel_manifest)),
        "panel_48_tm_counts": dict(C.Counter(r["tm_class"] for r in panel_manifest)),
        "panel_48_preview": [
            {k: r[k] for k in ("candidate_id", "gene_symbol", "tm_class", "n_tm", "panel_stratum", "cropped_aa", "cropped_ec_aa", "vhh_pct", "mb_pct", "vhh_minus_mb_pct", "has_exp_vhh", "has_bindome")}
            for r in panel_manifest
        ],
    }
    json.dump(report_v2, open(f"{out_dir}/report_v2.json", "w"), indent=2)
    vol.commit()
    print(f"Calibration v2 COMPLETE -> {len(panel_manifest)} panel targets staged in {panel_dir}", flush=True)
    return report_v2
