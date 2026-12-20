"""Full-surfaceome v2.2 universal site calibration & patch calling (5,317 canonical human genes).

Uses strictly universal structural tracks (`biophysics_v1` + `pesto_v4_1` + `discotope3_v1`,
NO `has_tm`, NO `membrane_clearance`, NO MaSIF required) so L1 and non-L1 human surfaceome
proteins are scored on the exact same feature basis and empirical CDF percentile scale.

Also incorporates:
  - UniProt Type-II topology repairs from `/vol/full_surfaceome_inputs_v1.json`
  - Full-surfaceome SAbDab VHH + Fab contacts (`/vol/tracks/sabdab_contacts_v1/all_contacts_surfaceome.json`)
  - Full-surfaceome Bindome + SURFACE-Bind annotations
  - Structured exposed EC DBSCAN patch calling (VHH & Minibinder candidate epitopes)

Usage:
    uv run --with modal modal run --detach modal/ligandability_calibrate_v2_2_app.py::calibrate_v2_2
"""

from __future__ import annotations

import os
from typing import Any

import modal

app = modal.App("surfaceome-ligandability-calibrate-v2-2")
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
    cpu=8.0,
    memory=32768,
)
def calibrate_v2_2() -> dict[str, Any]:
    import collections as C
    from concurrent.futures import ThreadPoolExecutor
    import csv
    import json
    import time

    import numpy as np
    from sklearn.cluster import DBSCAN
    from sklearn.ensemble import HistGradientBoostingClassifier
    from sklearn.impute import SimpleImputer
    from sklearn.linear_model import LogisticRegression
    from sklearn.metrics import average_precision_score, roc_auc_score
    from sklearn.model_selection import GroupKFold
    from sklearn.pipeline import Pipeline
    from sklearn.preprocessing import StandardScaler

    t0 = time.time()
    print("[v2.2] Loading manifest, SAbDab, Bindome metadata...", flush=True)
    manifest = json.load(open("/vol/full_surfaceome_inputs_v1.json"))
    meta = manifest["members"]

    sab_path = "/vol/tracks/sabdab_contacts_v1/all_contacts_surfaceome.json"
    if not os.path.exists(sab_path):
        sab_path = "/vol/tracks/sabdab_contacts_v1/all_contacts.json"
    sabdab_all = json.load(open(sab_path))

    bindome_meta = json.load(open("/bindome_vol/bindome_meta.json"))
    sb_data = json.load(open("/bindome_vol/sb.json"))

    # 1. Empirical ground truth across full surfaceome
    vhh_res: dict[str, set[int]] = C.defaultdict(set)
    fab_res: dict[str, set[int]] = C.defaultdict(set)
    for r in sabdab_all:
        if r.get("status") != "ok" or not r.get("contacts"):
            continue
        acc = r["uniprot_acc"].split("-")[0]
        cts = {int(x) for x in r["contacts"]}
        if r["modality"] == "vhh":
            vhh_res[acc] |= cts
        elif r["modality"] == "fab":
            fab_res[acc] |= cts

    bindome_recs: dict[str, dict] = {}
    rec_dir = "/bindome_vol/records"
    if os.path.isdir(rec_dir):
        rec_files = [os.path.join(rec_dir, fn) for fn in os.listdir(rec_dir) if fn.endswith(".json")]
        def _load_json(fp: str):
            with open(fp) as fh:
                return json.load(fh)
        with ThreadPoolExecutor(max_workers=48) as ex:
            for d in ex.map(_load_json, rec_files):
                bindome_recs[d["acc"].split("-")[0]] = d
    print(f"[v2.2] Loaded {len(bindome_recs)} Bindome records in {time.time()-t0:.1f}s", flush=True)

    bindome_windows: dict[str, list[tuple[int, int]]] = {}
    for acc, bm in bindome_meta.items():
        wins = {
            (int(m["uniprot_start"]), int(m["uniprot_end"]))
            for m in (bm.get("metrics") or [])
            if m.get("uniprot_start") is not None and m.get("uniprot_end") is not None
        }
        if wins:
            bindome_windows[acc.split("-")[0]] = sorted(wins)

    sb_anchors: dict[str, list[int]] = C.defaultdict(list)
    for s in sb_data.get("sites", []):
        sb_anchors[s["uniprot_acc"].split("-")[0]].append(int(s["anchor_residue"]))

    bio_dir = "/vol/tracks/biophysics_v1"
    pesto_dir = "/vol/tracks/pesto_v4_1"
    dt_dir = "/vol/tracks/discotope3_v1"

    # Pre-list directories ONCE (avoids 15,000 FUSE stat() calls)
    bio_present = {f[:-4] for f in os.listdir(bio_dir) if f.endswith(".npz")}
    pesto_present = {f[:-4] for f in os.listdir(pesto_dir) if f.endswith(".npz")}
    dt_present = {f[:-4] for f in os.listdir(dt_dir) if f.endswith(".npz")}
    print(f"[v2.2] Indexed volume dirs: bio={len(bio_present)}, pesto={len(pesto_present)}, dt={len(dt_present)} ({time.time()-t0:.1f}s)", flush=True)

    # 33 strictly universal intrinsic features (NO has_tm, NO membrane_clearance, NO MaSIF)
    FEAT_UNIVERSAL = [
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

    def _align_res(target_ids: np.ndarray, src_ids: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
        """Vectorized alignment returning (target_idx, src_idx) pairs for matching residue IDs."""
        order = np.argsort(target_ids)
        t_sorted = target_ids[order]
        pos = np.searchsorted(t_sorted, src_ids)
        valid = (pos < len(t_sorted)) & (t_sorted[np.minimum(pos, len(t_sorted) - 1)] == src_ids)
        src_idx = np.nonzero(valid)[0]
        tgt_idx = order[pos[src_idx]]
        return tgt_idx, src_idx

    def load_member_item(item: tuple[str, dict[str, Any]]):
        skey, info = item
        bkey = info["biophys_key"]
        skey_tr = info["struct_track_key"]
        if bkey not in bio_present:
            # Fallback to L1 proteoform-matched ColabFold structure when canonical AFDB model is absent (e.g. F2RL1, CCR2, CD200, CD96)
            l1_cid = info.get("l1_cid") or ""
            if l1_cid and l1_cid in bio_present:
                bkey = l1_cid
                skey_tr = l1_cid
            else:
                return skey, None
        with np.load(f"{bio_dir}/{bkey}.npz", allow_pickle=False) as b:
            res_id = b["res_id"].astype(np.int32)
            n = len(res_id)
            topo = b["topo"]
            ca_xyz = b["ca_xyz"]
            plddt = b["plddt"]
            plddt_nb10 = b["plddt_nb10"]
            rsa = b["rsa"]
            sasa = b["sasa"]
            cn_10 = b["cn_10"]
            cn_14 = b["cn_14"]
            hse_u = b["hse_up"]
            hse_d = b["hse_down"]
            protrusion_cx = b["protrusion_cx"]
            hydro_kd_nb10 = b["hydro_kd_nb10"]
            hydro_sasa_nb10 = b["hydro_sasa_nb10"]
            total_sasa_nb10 = b["total_sasa_nb10"]
            polar_frac_nb10 = b["polar_frac_nb10"]
            arom_frac_nb10 = b["arom_frac_nb10"]
            charge_nb10 = b["charge_nb10"]
            abs_charge_nb10 = b["abs_charge_nb10"]
            sse = b["sse"]
            fp_score = b["fpocket_score"]
            fp_drug = b["fpocket_drug"]
            fp_vol = b["fpocket_vol"]
            fp_alpha = b["fpocket_alpha"]
            nearest_nglycan = b["nearest_nglycan"]
            nglycans_12 = b["nglycans_12"]
            nglycans_18 = b["nglycans_18"]
            nearest_disulfide = b["nearest_disulfide"]
            mem = b["membrane_clearance"]

        p_prot = np.full(n, np.nan, dtype=np.float32)
        p_lig = np.full(n, np.nan, dtype=np.float32)
        p_ion = np.full(n, np.nan, dtype=np.float32)
        p_lip = np.full(n, np.nan, dtype=np.float32)
        p_dna = np.full(n, np.nan, dtype=np.float32)
        has_pesto = skey_tr in pesto_present
        if has_pesto:
            with np.load(f"{pesto_dir}/{skey_tr}.npz", allow_pickle=False) as pz:
                t_idx, s_idx = _align_res(res_id, pz["res_id"].astype(np.int32))
                p_prot[t_idx] = pz["protein"][s_idx]
                p_lig[t_idx] = pz["ligand"][s_idx]
                p_ion[t_idx] = pz["ion"][s_idx]
                p_lip[t_idx] = pz["lipid"][s_idx]
                p_dna[t_idx] = pz["dna_rna"][s_idx]

        dt_sc = np.full(n, np.nan, dtype=np.float32)
        has_dt = skey_tr in dt_present
        if has_dt:
            with np.load(f"{dt_dir}/{skey_tr}.npz", allow_pickle=False) as dz:
                t_idx, s_idx = _align_res(res_id, dz["res_id"].astype(np.int32))
                dt_sc[t_idx] = dz["discotope_score"][s_idx]

        hse_ratio = hse_u / np.maximum(hse_u + hse_d, 1.0)
        tot_sasa10 = np.maximum(total_sasa_nb10, 1.0)
        hydro_frac10 = hydro_sasa_nb10 / tot_sasa10
        ngly_clip = np.clip(nearest_nglycan, 0.0, 40.0).astype(np.float32)
        ds_clip = np.clip(nearest_disulfide, 0.0, 40.0).astype(np.float32)
        fp_vol_log = np.log1p(np.maximum(fp_vol, 0.0)).astype(np.float32)

        # Only store structured EC rows (saves 75% RAM + speeds scoring!) plus lightweight EC counts
        n_ec = int((topo == 1).sum())
        ec_s = (topo == 1) & (rsa >= 0.05) & (plddt >= 70.0)
        n_ec_struct = int(ec_s.sum())

        if n_ec_struct > 0:
            X_ec = np.column_stack([
                plddt[ec_s], plddt_nb10[ec_s], rsa[ec_s], sasa[ec_s],
                cn_10[ec_s], cn_14[ec_s], hse_u[ec_s], hse_d[ec_s], hse_ratio[ec_s], protrusion_cx[ec_s],
                hydro_kd_nb10[ec_s], hydro_sasa_nb10[ec_s], hydro_frac10[ec_s],
                polar_frac_nb10[ec_s], arom_frac_nb10[ec_s], charge_nb10[ec_s], abs_charge_nb10[ec_s],
                (sse[ec_s] == 1).astype(np.float32), (sse[ec_s] == 2).astype(np.float32),
                fp_score[ec_s], fp_drug[ec_s], fp_vol_log[ec_s], fp_alpha[ec_s],
                ngly_clip[ec_s], nglycans_12[ec_s].astype(np.float32), nglycans_18[ec_s].astype(np.float32),
                ds_clip[ec_s],
                p_prot[ec_s], p_lig[ec_s], p_ion[ec_s], p_lip[ec_s], p_dna[ec_s],
                dt_sc[ec_s],
            ]).astype(np.float32)
            return skey, {
                "n_ec": n_ec,
                "n_ec_struct": n_ec_struct,
                "ec_res_id": res_id[ec_s],
                "ec_xyz": ca_xyz[ec_s],
                "ec_plddt": plddt[ec_s],
                "ec_ngly": ngly_clip[ec_s],
                "ec_mem": mem[ec_s],
                "has_pesto": has_pesto,
                "has_dt": has_dt,
                "X_ec": X_ec,
            }
        return skey, {
            "n_ec": n_ec,
            "n_ec_struct": 0,
            "has_pesto": has_pesto,
            "has_dt": has_dt,
            "X_ec": None,
        }

    # 2. Load all 5,317 canonical surfaceome proteins in parallel (48 threads)
    ds_vhh = {"X": [], "y": [], "g": []}
    ds_fab = {"X": [], "y": [], "g": []}
    ds_mb = {"X": [], "y": [], "g": []}
    loaded: dict[str, dict[str, Any]] = {}
    missing_struct = 0
    n_pesto_ok = 0
    n_dt_ok = 0

    items = sorted(meta.items())
    with ThreadPoolExecutor(max_workers=48) as ex:
        for i, (skey, m) in enumerate(ex.map(load_member_item, items), start=1):
            if i % 1000 == 0 or i == len(items):
                print(f"[v2.2] Loaded {i}/{len(items)} proteins ({time.time()-t0:.1f}s)", flush=True)
            if m is None:
                missing_struct += 1
                continue
            loaded[skey] = m
            if m["has_pesto"]:
                n_pesto_ok += 1
            if m["has_dt"]:
                n_dt_ok += 1

            if m["n_ec_struct"] == 0:
                continue
            info = meta[skey]
            acc = info["uniprot_acc"]
            ec_res = m["ec_res_id"]
            X_ec = m["X_ec"]

            if acc in vhh_res:
                yv_arr = np.array([1 if int(r) in vhh_res[acc] else 0 for r in ec_res], dtype=np.int8)
                if yv_arr.sum() >= 3 and (yv_arr == 0).sum() >= 10:
                    ds_vhh["X"].append(X_ec)
                    ds_vhh["y"].append(yv_arr)
                    ds_vhh["g"].extend([acc] * len(yv_arr))

            if acc in fab_res:
                yf_arr = np.array([1 if int(r) in fab_res[acc] else 0 for r in ec_res], dtype=np.int8)
                if yf_arr.sum() >= 3 and (yf_arr == 0).sum() >= 10:
                    ds_fab["X"].append(X_ec)
                    ds_fab["y"].append(yf_arr)
                    ds_fab["g"].extend([acc] * len(yf_arr))

            brec = bindome_recs.get(acc)
            bwins = bindome_windows.get(acc)
            if brec and bwins and (brec.get("n_designs_used") or 0) >= 3:
                n_des = int(brec["n_designs_used"])
                iface = {int(k): int(v) for k, v in (brec.get("iface") or {}).items()}
                floor = max(1, int(0.20 * n_des))
                mb_set = {r for r, cnt in iface.items() if cnt >= floor}
                in_win = np.array([any(s <= int(r) <= e for (s, e) in bwins) for r in ec_res], dtype=bool)
                if in_win.sum() >= 20:
                    ym_arr = np.array([1 if int(r) in mb_set else 0 for r in ec_res[in_win]], dtype=np.int8)
                    if ym_arr.sum() >= 3 and (ym_arr == 0).sum() >= 10:
                        ds_mb["X"].append(X_ec[in_win])
                        ds_mb["y"].append(ym_arr)
                        ds_mb["g"].extend([acc] * len(ym_arr))

    Xv, yv, gv = np.vstack(ds_vhh["X"]), np.concatenate(ds_vhh["y"]), np.array(ds_vhh["g"])
    Xf, yf, gf = np.vstack(ds_fab["X"]), np.concatenate(ds_fab["y"]), np.array(ds_fab["g"])
    Xm, ym, gm = np.vstack(ds_mb["X"]), np.concatenate(ds_mb["y"]), np.array(ds_mb["g"])

    print(
        f"Loaded {len(loaded)}/{len(meta)} structures (missing={missing_struct}, pesto={n_pesto_ok}, dt={n_dt_ok}).\n"
        f"Structured EC labels: VHH={len(set(gv))} prots ({int(yv.sum())}/{len(yv)} pos), "
        f"Fab={len(set(gf))} prots ({int(yf.sum())}/{len(yf)} pos), "
        f"MB={len(set(gm))} prots ({int(ym.sum())}/{len(ym)} pos)",
        flush=True,
    )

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

    # 3. 5-fold gene-grouped CV (VHH, Fab, Minibinder)
    gkf = GroupKFold(n_splits=5)
    vhh_cv_variants = {}
    for variant, vhh_mult in [("vhh_only", None), ("fab_vhh_1x", 1.0), ("fab_vhh_2x", 2.0)]:
        oof = np.zeros(len(yv), dtype=np.float64)
        p_aucs = []
        for tr, te in gkf.split(Xv, yv, gv):
            te_genes = set(gv[te])
            if vhh_mult is None:
                lr, gb = _fit_blend(Xv[tr], yv[tr])
            else:
                keep_f = np.array([g not in te_genes for g in gf], dtype=bool)
                X_tr = np.vstack([Xv[tr], Xf[keep_f]])
                y_tr = np.concatenate([yv[tr], yf[keep_f]])
                ew = np.concatenate([np.full(len(tr), vhh_mult), np.ones(int(keep_f.sum()))])
                lr, gb = _fit_blend(X_tr, y_tr, extra_w=ew)
            oof[te] = _pred_blend(lr, gb, Xv[te])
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
        print(f"  VHH CV [{variant:10s}]: {vhh_cv_variants[variant]}", flush=True)

    # Fab 5-fold CV
    oof_f = np.zeros(len(yf), dtype=np.float64)
    p_aucs_f = []
    for tr, te in gkf.split(Xf, yf, gf):
        lr, gb = _fit_blend(Xf[tr], yf[tr])
        oof_f[te] = _pred_blend(lr, gb, Xf[te])
        for g in set(gf[te]):
            mg = gf[te] == g
            if yf[te][mg].sum() >= 3 and (yf[te][mg] == 0).sum() >= 5:
                p_aucs_f.append(float(roc_auc_score(yf[te][mg], oof_f[te][mg])))
    br_f = float(yf.mean())
    thr_f = np.quantile(oof_f, 0.90)
    fab_cv = {
        "auroc_pooled": round(float(roc_auc_score(yf, oof_f)), 4),
        "auroc_prot_median": round(float(np.median(p_aucs_f)), 4),
        "pr_auc": round(float(average_precision_score(yf, oof_f)), 4),
        "pr_lift": round(float(average_precision_score(yf, oof_f) / br_f), 2),
        "top10_enrichment": round(float(yf[oof_f >= thr_f].mean() / br_f), 2),
    }
    print(f"  Fab CV [universal ]: {fab_cv}", flush=True)

    # Minibinder 5-fold CV (universal)
    oof_m = np.zeros(len(ym), dtype=np.float64)
    p_aucs_m = []
    for tr, te in gkf.split(Xm, ym, gm):
        lr, gb = _fit_blend(Xm[tr], ym[tr])
        oof_m[te] = _pred_blend(lr, gb, Xm[te])
        for g in set(gm[te]):
            mg = gm[te] == g
            if ym[te][mg].sum() >= 3 and (ym[te][mg] == 0).sum() >= 5:
                p_aucs_m.append(float(roc_auc_score(ym[te][mg], oof_m[te][mg])))
    br_m = float(ym.mean())
    thr_m = np.quantile(oof_m, 0.90)
    mb_cv = {
        "auroc_pooled": round(float(roc_auc_score(ym, oof_m)), 4),
        "auroc_prot_median": round(float(np.median(p_aucs_m)), 4),
        "pr_auc": round(float(average_precision_score(ym, oof_m)), 4),
        "pr_lift": round(float(average_precision_score(ym, oof_m) / br_m), 2),
        "top10_enrichment": round(float(ym[oof_m >= thr_m].mean() / br_m), 2),
    }
    print(f"  MB  CV [universal ]: {mb_cv}", flush=True)

    # 4. Fit final universal site models
    best_vhh_var = max(vhh_cv_variants, key=lambda k: vhh_cv_variants[k]["auroc_pooled"])
    if best_vhh_var == "vhh_only":
        lr_vhh, gb_vhh = _fit_blend(Xv, yv)
    else:
        mult = 2.0 if best_vhh_var == "fab_vhh_2x" else 1.0
        X_tr_v = np.vstack([Xv, Xf])
        y_tr_v = np.concatenate([yv, yf])
        ew_v = np.concatenate([np.full(len(yv), mult), np.ones(len(yf))])
        lr_vhh, gb_vhh = _fit_blend(X_tr_v, y_tr_v, extra_w=ew_v)

    lr_mb, gb_mb = _fit_blend(Xm, ym)

    # 5. Score ALL structured exposed EC residues across the entire 5,317 surfaceome in one batch
    print(f"[v2.2] Scoring all structured exposed EC residues ({time.time()-t0:.1f}s)...", flush=True)
    score_keys = [skey for skey, m in loaded.items() if m["n_ec_struct"] > 0]
    slices = []
    X_all_list = []
    offset = 0
    for skey in score_keys:
        X_ec = loaded[skey]["X_ec"]
        X_all_list.append(X_ec)
        slices.append((skey, offset, offset + len(X_ec)))
        offset += len(X_ec)
    X_all = np.vstack(X_all_list)
    pv_all = _pred_blend(lr_vhh, gb_vhh, X_all)
    pm_all = _pred_blend(lr_mb, gb_mb, X_all)
    ref_vhh_sorted = np.sort(pv_all)
    ref_mb_sorted = np.sort(pm_all)
    raw_preds: dict[str, tuple[np.ndarray, np.ndarray]] = {
        skey: (pv_all[s:e], pm_all[s:e]) for skey, s, e in slices
    }
    print(f"[v2.2] Scored {len(X_all):,} EC residues across {len(score_keys)} proteins ({time.time()-t0:.1f}s)", flush=True)

    def to_pct(vals: np.ndarray, ref_sorted: np.ndarray) -> np.ndarray:
        return 100.0 * np.searchsorted(ref_sorted, vals, side="right") / len(ref_sorted)

    # 6. Protein-level summary + top-3 DBSCAN EC patches per modality
    prot_rows = []
    patch_rows = []

    for skey, info in sorted(meta.items()):
        acc = info["uniprot_acc"]
        ntm = int(info["n_tm"])
        tm_class = "0-TM" if ntm == 0 else ("1-TM" if ntm == 1 else "multi-TM")
        m = loaded.get(skey)
        base_fields = {
            "surface_key": skey,
            "hgnc_id": info["hgnc_id"],
            "hgnc_symbol": info["hgnc_symbol"],
            "uniprot_acc": acc,
            "ensembl_gene": info["ensembl_gene"],
            "ncbi_gene_id": info["ncbi_gene_id"],
            "in_l1": int(info["in_l1"]),
            "l1_cid": info["l1_cid"],
            "in_deep_dive_cohort": int(info["in_deep_dive_cohort"]),
            "triage_surface_yes": info["triage_surface_yes"],
            "topology_source": info["topology_source"],
            "topology_notes": info["topology_notes"],
            "tm_class": tm_class,
            "n_tm": ntm,
            "protein_length": info["protein_length"],
            "afdb_fragmented_gt2700": int(info["afdb_fragmented_gt2700"]),
            "uniprot_gpi": int(info["uniprot_gpi"]),
            "schweke_homomer": int(info["schweke_homomer"]),
            "schweke_stoich": info["schweke_stoich"],
            "uniprot_homomer": int(info["uniprot_homomer"]),
            "has_exp_vhh": int(acc in vhh_res),
            "has_exp_fab": int(acc in fab_res),
            "has_bindome": int(acc in bindome_recs and (bindome_recs[acc].get("n_designs_used") or 0) >= 3),
            "has_surface_bind": int(acc in sb_anchors),
        }

        if m is None:
            prot_rows.append({
                **base_fields,
                "has_structure": 0,
                "n_ec": info["n_ec"],
                "n_ec_struct": 0,
                "ec_struct_frac": 0.0,
                "vhh_pct": "", "mb_pct": "", "vhh_minus_mb_pct": "",
                "best_patch_plddt": "", "best_patch_nglycan_A": "", "best_patch_mem_A": "",
                "vhh_top_anchor": "", "mb_top_anchor": "",
            })
            continue

        n_ec = int(m["n_ec"])
        n_ec_struct = int(m["n_ec_struct"])
        ec_struct_frac = round(n_ec_struct / max(1, n_ec), 3)

        if skey not in raw_preds or n_ec_struct < 10:
            prot_rows.append({
                **base_fields,
                "has_structure": 1,
                "n_ec": n_ec,
                "n_ec_struct": n_ec_struct,
                "ec_struct_frac": ec_struct_frac,
                "vhh_pct": "", "mb_pct": "", "vhh_minus_mb_pct": "",
                "best_patch_plddt": "", "best_patch_nglycan_A": "", "best_patch_mem_A": "",
                "vhh_top_anchor": "", "mb_top_anchor": "",
            })
            continue

        pv, pm = raw_preds[skey]
        pv_pct = to_pct(pv, ref_vhh_sorted)
        pm_pct = to_pct(pm, ref_mb_sorted)
        k10 = min(10, len(pv_pct))
        v_top_idx = np.argsort(pv_pct)[-k10:]
        m_top_idx = np.argsort(pm_pct)[-k10:]
        vhh_pct = float(pv_pct[v_top_idx].mean())
        mb_pct = float(pm_pct[m_top_idx].mean())

        ec_res_ids = m["ec_res_id"]
        ec_xyz = m["ec_xyz"]
        ec_plddt = m["ec_plddt"]
        ec_ngly = m["ec_ngly"]
        ec_mem = m["ec_mem"]

        top_union = np.unique(np.concatenate([v_top_idx, m_top_idx]))
        best_plddt = float(np.nanmedian(ec_plddt[top_union]))
        best_ngly = float(np.nanmedian(ec_ngly[top_union]))
        mem_vals = ec_mem[top_union]
        mem_valid = mem_vals[~np.isnan(mem_vals)]
        best_mem = float(np.median(mem_valid)) if len(mem_valid) else 60.0

        vhh_anchor = int(ec_res_ids[int(np.argmax(pv_pct))])
        mb_anchor = int(ec_res_ids[int(np.argmax(pm_pct))])

        prot_rows.append({
            **base_fields,
            "has_structure": 1,
            "n_ec": n_ec,
            "n_ec_struct": n_ec_struct,
            "ec_struct_frac": ec_struct_frac,
            "vhh_pct": round(vhh_pct, 2),
            "mb_pct": round(mb_pct, 2),
            "vhh_minus_mb_pct": round(vhh_pct - mb_pct, 2),
            "best_patch_plddt": round(best_plddt, 1),
            "best_patch_nglycan_A": round(best_ngly, 1),
            "best_patch_mem_A": round(min(best_mem, 99.9), 1),
            "vhh_top_anchor": vhh_anchor,
            "mb_top_anchor": mb_anchor,
        })

        # Candidate patch calling (DBSCAN eps=9.0 A, min_samples=3 on residues >= 75th pct; fallback top-8)
        for mod_name, pct_arr in [("vhh", pv_pct), ("minibinder", pm_pct)]:
            hi = np.where(pct_arr >= 75.0)[0]
            if len(hi) < 4:
                continue
            labels = DBSCAN(eps=9.0, min_samples=3).fit_predict(ec_xyz[hi])
            clusters = []
            for lab in sorted(set(labels)):
                if lab == -1:
                    continue
                c_idx = hi[labels == lab]
                if len(c_idx) < 4:
                    continue
                c_pcts = pct_arr[c_idx]
                anchor_i = c_idx[int(np.argmax(c_pcts))]
                c_mem = ec_mem[c_idx]
                c_mem_v = c_mem[~np.isnan(c_mem)]
                clusters.append({
                    "mean_pct": float(c_pcts.mean()),
                    "peak_pct": float(c_pcts.max()),
                    "n_res": len(c_idx),
                    "anchor_res": int(ec_res_ids[anchor_i]),
                    "residues": ",".join(str(int(r)) for r in sorted(ec_res_ids[c_idx])),
                    "median_plddt": round(float(np.nanmedian(ec_plddt[c_idx])), 1),
                    "median_nglycan_A": round(float(np.nanmedian(ec_ngly[c_idx])), 1),
                    "median_mem_A": round(float(min(np.median(c_mem_v), 99.9)), 1) if len(c_mem_v) else 60.0,
                })
            clusters.sort(key=lambda d: (-d["mean_pct"], -d["n_res"]))
            for rank, cl in enumerate(clusters[:3], start=1):
                patch_rows.append({
                    "hgnc_id": info["hgnc_id"],
                    "hgnc_symbol": info["hgnc_symbol"],
                    "uniprot_acc": acc,
                    "tm_class": tm_class,
                    "modality": mod_name,
                    "patch_rank": rank,
                    "n_res": cl["n_res"],
                    "mean_pct": round(cl["mean_pct"], 2),
                    "peak_pct": round(cl["peak_pct"], 2),
                    "anchor_res": cl["anchor_res"],
                    "median_plddt": cl["median_plddt"],
                    "median_nglycan_A": cl["median_nglycan_A"],
                    "median_mem_A": cl["median_mem_A"],
                    "residues": cl["residues"],
                })

    # 7. Save outputs to /vol/cal_v2_2/
    out_dir = "/vol/cal_v2_2"
    os.makedirs(out_dir, exist_ok=True)

    with open(f"{out_dir}/surfaceome_site_scores_v2_2.tsv", "w", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=list(prot_rows[0].keys()), delimiter="\t")
        w.writeheader()
        w.writerows(prot_rows)

    with open(f"{out_dir}/surfaceome_top_patches_v2_2.tsv", "w", newline="") as fh:
        if patch_rows:
            w = csv.DictWriter(fh, fieldnames=list(patch_rows[0].keys()), delimiter="\t")
            w.writeheader()
            w.writerows(patch_rows)

    report = {
        "n_manifest": len(meta),
        "n_loaded_structures": len(loaded),
        "n_missing_structures": missing_struct,
        "n_pesto_loaded": n_pesto_ok,
        "n_discotope_loaded": n_dt_ok,
        "n_scored_ec_ge10": sum(1 for r in prot_rows if r["vhh_pct"] != ""),
        "n_patches_called": len(patch_rows),
        "training_sets": {
            "vhh_proteins": len(set(gv)),
            "vhh_pos_res": int(yv.sum()),
            "vhh_total_res": len(yv),
            "fab_proteins": len(set(gf)),
            "fab_pos_res": int(yf.sum()),
            "fab_total_res": len(yf),
            "mb_proteins": len(set(gm)),
            "mb_pos_res": int(ym.sum()),
            "mb_total_res": len(ym),
        },
        "best_vhh_variant": best_vhh_var,
        "vhh_cv": vhh_cv_variants,
        "fab_cv": fab_cv,
        "mb_cv": mb_cv,
        "n_ref_ec_struct_residues": int(len(ref_vhh_sorted)),
        "features": FEAT_UNIVERSAL,
    }
    with open(f"{out_dir}/report_v2_2.json", "w") as fh:
        json.dump(report, fh, indent=2)
    vol.commit()
    print(f"calibrate_v2_2 DONE: {json.dumps(report, indent=2)}", flush=True)
    return report
