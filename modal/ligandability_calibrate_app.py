"""Cross-validated calibration & modality-contrast suite (VHH vs Minibinder vs Fab)
over the L1 surfaceome library.

Mounts:
  - `/vol`         -> `surfaceome-ligandability` (biophysics_v1, pesto_v4_1, discotope3_v1, sabdab_contacts_v1)
  - `/bindome_vol` -> `bindome-concordance`      (records/<acc>.json, bindome_meta.json, sb.json)
  - `/masif_vol`   -> `masif-l1`                 (sites_v2/<cid>.json)

Outputs saved to `/vol/calibration/v1/`:
  - `report.json`            (complete metrics, ablations, feature importances, modality contrasts)
  - `l1_protein_scores.tsv`  (per-member L_vhh, L_minibinder, L_fab scores, topology, risk flags)
  - `l1_patch_scores.tsv`    (discrete EC candidate patches for VHH and Minibinder with flags)
  - `calibration_panel_60.tsv` (stratified 60-target panel for paired BindCraft vs BoltzGen-VHH)

Usage:
    uv run --with modal modal run modal/ligandability_calibrate_app.py::calibrate_v1
"""

from __future__ import annotations

import os
from typing import Any

import modal

app = modal.App("surfaceome-ligandability-calibrate")
vol = modal.Volume.from_name("surfaceome-ligandability")
bindome_vol = modal.Volume.from_name("bindome-concordance")
masif_vol = modal.Volume.from_name("masif-l1")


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
    volumes={"/vol": vol, "/bindome_vol": bindome_vol, "/masif_vol": masif_vol},
    timeout=3600,
    cpu=4.0,
    memory=16384,
)
def calibrate_v1() -> dict[str, Any]:
    import collections as C
    import csv
    import json
    import math

    import numpy as np
    from scipy import stats
    from scipy.spatial import cKDTree
    from sklearn.cluster import DBSCAN
    from sklearn.ensemble import HistGradientBoostingClassifier
    from sklearn.impute import SimpleImputer
    from sklearn.linear_model import LogisticRegression
    from sklearn.metrics import average_precision_score, roc_auc_score
    from sklearn.model_selection import GroupKFold
    from sklearn.pipeline import Pipeline
    from sklearn.preprocessing import StandardScaler

    # ------------------------------------------------------------------
    # 1. Load metadata, SAbDab ground truth, Bindome records & metadata
    # ------------------------------------------------------------------
    meta = json.load(open("/vol/l1_inputs_v4.json"))["members"]
    sabdab_all = json.load(open("/vol/tracks/sabdab_contacts_v1/all_contacts.json"))
    bindome_meta = json.load(open("/bindome_vol/bindome_meta.json"))
    sb_data = json.load(open("/bindome_vol/sb.json"))

    # Group SAbDab contacts by base uniprot_acc and modality
    vhh_res: dict[str, set[int]] = C.defaultdict(set)
    fab_res: dict[str, set[int]] = C.defaultdict(set)
    scfv_res: dict[str, set[int]] = C.defaultdict(set)
    vhh_n_complexes: dict[str, int] = C.Counter()
    fab_n_complexes: dict[str, int] = C.Counter()
    vhh_cdrh3_lens: list[int] = []
    fab_cdrh3_lens: list[int] = []

    for r in sabdab_all:
        if r.get("status") != "ok" or not r.get("contacts"):
            continue
        acc = r["uniprot_acc"]
        mod = r["modality"]
        cts = set(int(x) for x in r["contacts"])
        if mod == "vhh":
            vhh_res[acc] |= cts
            vhh_n_complexes[acc] += 1
            if r.get("cdr_h3_len"):
                vhh_cdrh3_lens.append(int(r["cdr_h3_len"]))
        elif mod == "fab":
            fab_res[acc] |= cts
            fab_n_complexes[acc] += 1
            if r.get("cdr_h3_len"):
                fab_cdrh3_lens.append(int(r["cdr_h3_len"]))
        elif mod == "scfv":
            scfv_res[acc] |= cts

    # Load ALL expanded Bindome records from `/bindome_vol/records/*.json`
    bindome_recs: dict[str, dict] = {}
    rec_dir = "/bindome_vol/records"
    if os.path.isdir(rec_dir):
        for fn in os.listdir(rec_dir):
            if fn.endswith(".json"):
                d = json.load(open(os.path.join(rec_dir, fn)))
                bindome_recs[d["acc"]] = d

    # Compute Bindome domain windows & quality stats per accession
    bindome_windows: dict[str, list[tuple[int, int]]] = {}
    bindome_quality: dict[str, dict[str, float]] = {}
    for acc, bm in bindome_meta.items():
        ms = bm.get("metrics") or []
        wins = set()
        ipsaes, iptms, ipaes = [], [], []
        for m in ms:
            s, e = m.get("uniprot_start"), m.get("uniprot_end")
            if s is not None and e is not None:
                wins.add((int(s), int(e)))
            if m.get("average_ipSAE") is not None:
                ipsaes.append(float(m["average_ipSAE"]))
            if m.get("average_i_pTM") is not None:
                iptms.append(float(m["average_i_pTM"]))
            if m.get("average_i_pAE") is not None:
                ipaes.append(float(m["average_i_pAE"]))
        if wins:
            bindome_windows[acc] = sorted(wins)
        if ipsaes:
            s_ip = sorted(ipsaes, reverse=True)
            bindome_quality[acc] = {
                "n_listed": len(ms),
                "max_ipsae": s_ip[0],
                "top5_ipsae": float(np.mean(s_ip[:5])),
                "max_iptm": max(iptms) if iptms else float("nan"),
                "min_ipae": min(ipaes) if ipaes else float("nan"),
            }

    # SURFACE-Bind published EC anchors per accession
    sb_anchors: dict[str, list[int]] = C.defaultdict(list)
    for s in sb_data.get("sites", []):
        sb_anchors[s["uniprot_acc"]].append(int(s["anchor_residue"]))

    # ------------------------------------------------------------------
    # 2. Load per-residue tracks across all L1 members
    # ------------------------------------------------------------------
    bio_dir = "/vol/tracks/biophysics_v1"
    pesto_dir = "/vol/tracks/pesto_v4_1"
    dt_dir = "/vol/tracks/discotope3_v1"

    FEAT_BIO = [
        "plddt", "plddt_nb10", "rsa", "sasa",
        "cn_10", "cn_14", "hse_up", "hse_down", "hse_ratio", "protrusion_cx",
        "hydro_kd_nb10", "hydro_sasa_nb10", "hydro_sasa_frac_nb10",
        "polar_frac_nb10", "arom_frac_nb10", "charge_nb10", "abs_charge_nb10",
        "is_helix", "is_sheet",
        "fpocket_score", "fpocket_drug", "fpocket_vol_log", "fpocket_alpha",
        "membrane_clearance_clip", "has_tm",
        "nearest_nglycan_clip", "nglycans_12", "nglycans_18",
        "nearest_disulfide_clip",
    ]
    FEAT_PESTO = ["pesto_protein", "pesto_ligand", "pesto_ion", "pesto_lipid", "pesto_dna_rna"]
    FEAT_DT = ["discotope_score"]
    FEAT_MASIF = ["masif_max", "masif_mean"]
    ALL_FEATS = FEAT_BIO + FEAT_PESTO + FEAT_DT + FEAT_MASIF

    # Helper to load aligned residue table for one cid
    def load_member(cid: str):
        bp = f"{bio_dir}/{cid}.npz"
        if not os.path.exists(bp):
            return None
        b = np.load(bp, allow_pickle=False)
        res_id = b["res_id"].astype(np.int32)
        off = int(b["residue_offset"])
        n = len(res_id)
        r2i = {int(r): i for i, r in enumerate(res_id)}

        # PeSTo
        pp = f"{pesto_dir}/{cid}.npz"
        p_prot = np.full(n, np.nan, dtype=np.float32)
        p_lig = np.full(n, np.nan, dtype=np.float32)
        p_ion = np.full(n, np.nan, dtype=np.float32)
        p_lip = np.full(n, np.nan, dtype=np.float32)
        p_dna = np.full(n, np.nan, dtype=np.float32)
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

        # DiscoTope-3.0
        dp = f"{dt_dir}/{cid}.npz"
        dt_sc = np.full(n, np.nan, dtype=np.float32)
        if os.path.exists(dp):
            dz = np.load(dp, allow_pickle=False)
            for k, r in enumerate(dz["res_id"]):
                idx = r2i.get(int(r))
                if idx is not None:
                    dt_sc[idx] = dz["discotope_score"][k]

        # Derived features
        hse_u = b["hse_up"]
        hse_d = b["hse_down"]
        hse_ratio = hse_u / np.maximum(hse_u + hse_d, 1.0)
        tot_sasa10 = np.maximum(b["total_sasa_nb10"], 1.0)
        hydro_frac10 = b["hydro_sasa_nb10"] / tot_sasa10
        sse = b["sse"]
        mem = b["membrane_clearance"]
        has_tm = np.full(n, 0.0 if np.isnan(mem).all() else 1.0, dtype=np.float32)
        mem_clip = np.where(np.isnan(mem), 80.0, np.clip(mem, 0.0, 80.0)).astype(np.float32)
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
            mem_clip, has_tm,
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
            "offset": off,
            "topo": b["topo"],
            "ca_xyz": b["ca_xyz"],
            "X": X,
            "has_pesto": os.path.exists(pp),
            "has_dt": os.path.exists(dp),
            "has_masif": not np.isnan(b["masif_max"]).all(),
        }

    # Select canonical/primary human member per base_acc for unbiased CV
    human_by_base: dict[str, list[str]] = C.defaultdict(list)
    for cid, info in meta.items():
        if info.get("species") == "human":
            base = info["acc"].split("-")[0]
            human_by_base[base].append(cid)

    primary_human_cids: list[str] = []
    for base, cids in sorted(human_by_base.items()):
        # Prefer exact canonical accession (no '-' suffix), then longest ordered_length_aa
        cids_sorted = sorted(
            cids,
            key=lambda c: (0 if "-" not in meta[c]["acc"] else 1, -int(meta[c].get("ordered_length_aa") or 0), c),
        )
        primary_human_cids.append(cids_sorted[0])

    # Load all primary human members & assemble modality datasets
    track_cov = C.Counter()
    # Datasets for CV: exposed EC residues (topo==1 & rsa>=0.05)
    # Each modality stores (X_rows, y_rows, groups, meta_rows)
    mod_data = {
        "vhh": {"X": [], "y": [], "g": [], "res": []},
        "fab": {"X": [], "y": [], "g": [], "res": []},
        "minibinder": {"X": [], "y": [], "g": [], "res": []},
    }

    # Also collect shared VHH ∩ Minibinder overlap & anti-ligandability stats
    shared_vhh_mb = []
    bg_samples = []
    pos_samples = {"vhh": [], "fab": [], "minibinder": []}
    protein_bindome_rows = []

    idx_rsa = ALL_FEATS.index("rsa")
    idx_plddt = ALL_FEATS.index("plddt")
    idx_ngly = ALL_FEATS.index("nearest_nglycan_clip")
    idx_mem = ALL_FEATS.index("membrane_clearance_clip")
    idx_hastm = ALL_FEATS.index("has_tm")

    loaded_primary = {}
    for cid in primary_human_cids:
        m = load_member(cid)
        if m is None:
            track_cov["missing_bio"] += 1
            continue
        track_cov["bio_ok"] += 1
        track_cov["pesto_ok"] += int(m["has_pesto"])
        track_cov["dt_ok"] += int(m["has_dt"])
        track_cov["masif_ok"] += int(m["has_masif"])
        loaded_primary[cid] = m

        info = meta[cid]
        base = info["acc"].split("-")[0]
        X = m["X"]
        topo = m["topo"]
        res_id = m["res_id"]  # model numbering == UniProt canonical for canonical AFDB
        ec_exp = (topo == 1) & (X[:, idx_rsa] >= 0.05)
        if not ec_exp.any():
            continue

        # Sample background exposed EC residues (up to 40 per protein)
        ec_idx = np.where(ec_exp)[0]
        if len(ec_idx) > 40:
            step = max(1, len(ec_idx) // 40)
            bg_samples.append(X[ec_idx[::step][:40]])
        else:
            bg_samples.append(X[ec_idx])

        # 1) VHH ground truth
        vhh_set = vhh_res.get(base, set())
        if vhh_set:
            y_v = np.array([1 if int(r) in vhh_set else 0 for r in res_id[ec_exp]], dtype=np.int8)
            if y_v.sum() >= 3 and (y_v == 0).sum() >= 10:
                mod_data["vhh"]["X"].append(X[ec_exp])
                mod_data["vhh"]["y"].append(y_v)
                mod_data["vhh"]["g"].extend([base] * len(y_v))
                pos_samples["vhh"].append(X[ec_exp][y_v == 1])

        # 2) Fab ground truth
        fab_set = fab_res.get(base, set())
        if fab_set:
            y_f = np.array([1 if int(r) in fab_set else 0 for r in res_id[ec_exp]], dtype=np.int8)
            if y_f.sum() >= 3 and (y_f == 0).sum() >= 10:
                mod_data["fab"]["X"].append(X[ec_exp])
                mod_data["fab"]["y"].append(y_f)
                mod_data["fab"]["g"].extend([base] * len(y_f))
                pos_samples["fab"].append(X[ec_exp][y_f == 1])

        # 3) Bindome (Minibinder) ground truth — STRICTLY inside Bindome designed domain windows!
        brec = bindome_recs.get(base)
        bwins = bindome_windows.get(base)
        if brec and bwins and (brec.get("n_designs_used") or 0) >= 3:
            n_des = int(brec["n_designs_used"])
            iface = {int(k): int(v) for k, v in (brec.get("iface") or {}).items()}
            floor = max(1, int(0.20 * n_des))
            mb_set = {r for r, cnt in iface.items() if cnt >= floor}
            # Restrict evaluation strictly to exposed EC residues inside designed domain windows
            in_win = np.array(
                [any(s <= int(r) <= e for (s, e) in bwins) for r in res_id], dtype=bool
            )
            mask_mb = ec_exp & in_win
            if mask_mb.sum() >= 20:
                y_m = np.array([1 if int(r) in mb_set else 0 for r in res_id[mask_mb]], dtype=np.int8)
                if y_m.sum() >= 3 and (y_m == 0).sum() >= 10:
                    mod_data["minibinder"]["X"].append(X[mask_mb])
                    mod_data["minibinder"]["y"].append(y_m)
                    mod_data["minibinder"]["g"].extend([base] * len(y_m))
                    pos_samples["minibinder"].append(X[mask_mb][y_m == 1])

            # Protein-level Bindome designability correlation record
            bq = bindome_quality.get(base, {})
            if bq and mask_mb.any():
                Xw = X[mask_mb]
                protein_bindome_rows.append({
                    "acc": base,
                    "sym": info.get("sym"),
                    "n_designs_used": n_des,
                    "n_listed": bq.get("n_listed", 0),
                    "max_ipsae": bq.get("max_ipsae", float("nan")),
                    "top5_ipsae": bq.get("top5_ipsae", float("nan")),
                    "max_pesto_prot": float(np.nanmax(Xw[:, ALL_FEATS.index("pesto_protein")])) if not np.isnan(Xw[:, ALL_FEATS.index("pesto_protein")]).all() else float("nan"),
                    "max_masif": float(np.nanmax(Xw[:, ALL_FEATS.index("masif_max")])) if not np.isnan(Xw[:, ALL_FEATS.index("masif_max")]).all() else float("nan"),
                    "max_dt": float(np.nanmax(Xw[:, ALL_FEATS.index("discotope_score")])) if not np.isnan(Xw[:, ALL_FEATS.index("discotope_score")]).all() else float("nan"),
                    "max_hydro_sasa10": float(np.nanmax(Xw[:, ALL_FEATS.index("hydro_sasa_nb10")])),
                })

            # Shared VHH ∩ Minibinder spatial & residue overlap!
            if vhh_set and mb_set and mask_mb.any():
                vhh_ec_in = [i for i in np.where(mask_mb)[0] if int(res_id[i]) in vhh_set]
                mb_ec_in = [i for i in np.where(mask_mb)[0] if int(res_id[i]) in mb_set]
                if len(vhh_ec_in) >= 3 and len(mb_ec_in) >= 3:
                    v_set = set(vhh_ec_in)
                    m_set = set(mb_ec_in)
                    jacc = len(v_set & m_set) / len(v_set | m_set)
                    v_xyz = m["ca_xyz"][vhh_ec_in]
                    m_xyz = m["ca_xyz"][mb_ec_in]
                    # Centroid distance & min-edge distance
                    c_dist = float(np.linalg.norm(v_xyz.mean(0) - m_xyz.mean(0)))
                    min_dist = float(cKDTree(m_xyz).query(v_xyz)[0].min())
                    shared_vhh_mb.append({
                        "acc": base,
                        "sym": info.get("sym"),
                        "n_vhh_res": len(v_set),
                        "n_mb_res": len(m_set),
                        "n_overlap": len(v_set & m_set),
                        "jaccard": round(jacc, 3),
                        "centroid_dist_A": round(c_dist, 1),
                        "min_ca_dist_A": round(min_dist, 1),
                    })

    # Stack modality matrices
    stacked = {}
    for mod in ("vhh", "fab", "minibinder"):
        Xm = np.vstack(mod_data[mod]["X"])
        ym = np.concatenate(mod_data[mod]["y"])
        gm = np.array(mod_data[mod]["g"])
        stacked[mod] = (Xm, ym, gm)
        print(
            f"[{mod}] proteins={len(set(gm))} exposed_EC_res={len(ym)} pos={int(ym.sum())} ({100*ym.mean():.1f}%)",
            flush=True,
        )

    # ------------------------------------------------------------------
    # 3. Single-feature benchmarks (AUROC, PR-AUC, Top-10% enrichment)
    # ------------------------------------------------------------------
    single_feat: dict[str, dict[str, Any]] = {}
    for fi, fname in enumerate(ALL_FEATS):
        row = {}
        for mod in ("vhh", "minibinder", "fab"):
            Xm, ym, _ = stacked[mod]
            v = Xm[:, fi]
            ok = ~np.isnan(v)
            if ok.sum() < 100 or ym[ok].sum() < 10:
                row[mod] = None
                continue
            auc = float(roc_auc_score(ym[ok], v[ok]))
            ap = float(average_precision_score(ym[ok], v[ok]))
            base_rate = float(ym[ok].mean())
            # Top 10% enrichment (in direction of AUC >= 0.5)
            sign = 1.0 if auc >= 0.5 else -1.0
            thr = np.quantile(sign * v[ok], 0.90)
            top_rate = float(ym[ok][sign * v[ok] >= thr].mean())
            row[mod] = {
                "auroc": round(auc, 4),
                "ap": round(ap, 4),
                "ap_lift": round(ap / base_rate, 2),
                "top10_enrichment": round(top_rate / base_rate, 2),
            }
        single_feat[fname] = row

    # ------------------------------------------------------------------
    # 4. Direct Biophysical Contrast: VHH vs Minibinder vs Fab vs EC bg
    # ------------------------------------------------------------------
    X_bg = np.vstack(bg_samples)
    X_vhh_pos = np.vstack(pos_samples["vhh"])
    X_mb_pos = np.vstack(pos_samples["minibinder"])
    X_fab_pos = np.vstack(pos_samples["fab"])

    contrast_feats = [
        "plddt", "rsa", "protrusion_cx", "hse_up", "hse_ratio", "cn_10",
        "hydro_kd_nb10", "hydro_sasa_nb10", "hydro_sasa_frac_nb10",
        "polar_frac_nb10", "arom_frac_nb10", "abs_charge_nb10",
        "fpocket_score", "fpocket_drug", "fpocket_alpha",
        "membrane_clearance_clip", "nearest_nglycan_clip", "nglycans_12",
        "pesto_protein", "pesto_ligand", "pesto_lipid", "discotope_score", "masif_max",
    ]
    modality_contrast = {}
    for fname in contrast_feats:
        fi = ALL_FEATS.index(fname)
        def _med(arr):
            v = arr[:, fi]
            v = v[~np.isnan(v)]
            return round(float(np.median(v)), 3) if len(v) else None
        v1 = X_vhh_pos[:, fi]
        v1 = v1[~np.isnan(v1)]
        v2 = X_mb_pos[:, fi]
        v2 = v2[~np.isnan(v2)]
        # Mann-Whitney U + rank-biserial correlation (Cliff's delta equivalent: >0 means VHH > Minibinder)
        if len(v1) > 20 and len(v2) > 20:
            u, pval = stats.mannwhitneyu(v1, v2, alternative="two-sided")
            cliffs_d = (2.0 * u / (len(v1) * len(v2))) - 1.0
        else:
            cliffs_d, pval = 0.0, 1.0
        modality_contrast[fname] = {
            "bg_med": _med(X_bg),
            "vhh_med": _med(X_vhh_pos),
            "minibinder_med": _med(X_mb_pos),
            "fab_med": _med(X_fab_pos),
            "vhh_vs_mb_cliffs_d": round(float(cliffs_d), 3),
            "vhh_vs_mb_p": float(f"{pval:.2e}"),
        }

    # Anti-ligandability / accessibility audit on positive sets vs background
    def _risk_rates(arr):
        tm = arr[:, idx_hastm] > 0.5
        return {
            "n_res": int(len(arr)),
            "frac_plddt_lt_70": round(float((arr[:, idx_plddt] < 70).mean()), 3),
            "frac_nglycan_lt_12A": round(float((arr[:, idx_ngly] < 12.0).mean()), 3),
            "frac_mem_lt_15A_given_TM": round(float((arr[tm, idx_mem] < 15.0).mean()), 3) if tm.any() else None,
        }

    accessibility_audit = {
        "exposed_ec_bg": _risk_rates(X_bg),
        "vhh_epitopes": _risk_rates(X_vhh_pos),
        "minibinder_sites": _risk_rates(X_mb_pos),
        "fab_epitopes": _risk_rates(X_fab_pos),
    }

    # ------------------------------------------------------------------
    # 5. Track-addition Ablations & Cross-Modality Transfer (5-fold GroupKFold)
    # ------------------------------------------------------------------
    track_sets = {
        "1_masif_only": FEAT_MASIF,
        "2_biophysics_fpocket": FEAT_BIO,
        "3_bio_plus_pesto": FEAT_BIO + FEAT_PESTO,
        "4_bio_pesto_discotope": FEAT_BIO + FEAT_PESTO + FEAT_DT,
        "5_all_with_masif": ALL_FEATS,
    }

    def eval_cv(mod: str, feat_names: list[str], model_kind: str = "lr"):
        Xm, ym, gm = stacked[mod]
        fidx = [ALL_FEATS.index(f) for f in feat_names]
        Xs = Xm[:, fidx]
        gkf = GroupKFold(n_splits=5)
        oof = np.zeros(len(ym), dtype=np.float64)
        per_prot_aucs = []
        for tr, te in gkf.split(Xs, ym, gm):
            if model_kind == "lr":
                clf = Pipeline([
                    ("imp", SimpleImputer(strategy="median")),
                    ("sc", StandardScaler()),
                    ("lr", LogisticRegression(C=0.3, max_iter=500, class_weight="balanced")),
                ])
            else:
                clf = HistGradientBoostingClassifier(
                    max_iter=150, max_depth=4, learning_rate=0.05, min_samples_leaf=50,
                    l2_regularization=5.0, random_state=42,
                )
            clf.fit(Xs[tr], ym[tr])
            oof[te] = clf.predict_proba(Xs[te])[:, 1]
            # Per-protein AUROC inside test fold
            for g in np.unique(gm[te]):
                m_g = gm[te] == g
                if ym[te][m_g].sum() >= 3 and (ym[te][m_g] == 0).sum() >= 5:
                    per_prot_aucs.append(float(roc_auc_score(ym[te][m_g], oof[te][m_g])))

        auc = float(roc_auc_score(ym, oof))
        ap = float(average_precision_score(ym, oof))
        br = float(ym.mean())
        thr = np.quantile(oof, 0.90)
        top10 = float(ym[oof >= thr].mean() / br)
        return {
            "auroc_pooled": round(auc, 4),
            "auroc_per_protein_median": round(float(np.median(per_prot_aucs)), 4),
            "auroc_per_protein_mean": round(float(np.mean(per_prot_aucs)), 4),
            "pr_auc": round(ap, 4),
            "pr_lift": round(ap / br, 2),
            "top10_enrichment": round(top10, 2),
        }, oof

    ablations: dict[str, dict[str, Any]] = {}
    for tname, fnames in track_sets.items():
        ablations[tname] = {}
        for mod in ("vhh", "minibinder", "fab"):
            lr_res, _ = eval_cv(mod, fnames, "lr")
            gb_res, _ = eval_cv(mod, fnames, "gbdt")
            ablations[tname][mod] = {"lr": lr_res, "gbdt": gb_res}
            print(
                f"  ablation {tname:24s} {mod:10s} | LR AUROC={lr_res['auroc_pooled']:.4f} (prot med {lr_res['auroc_per_protein_median']:.4f}) | GBDT AUROC={gb_res['auroc_pooled']:.4f} (prot med {gb_res['auroc_per_protein_median']:.4f})",
                flush=True,
            )

    # Fit final interpretable LR & GBDT models on `4_bio_pesto_discotope` (universal, no MaSIF dependency!)
    # AND on `5_all_with_masif` to compare weights & cross-modality transfer
    UNI_FEATS = FEAT_BIO + FEAT_PESTO + FEAT_DT
    uni_idx = [ALL_FEATS.index(f) for f in UNI_FEATS]

    final_lr = {}
    final_gbdt = {}
    lr_weights = {}
    for mod in ("vhh", "minibinder", "fab"):
        Xm, ym, _ = stacked[mod]
        lr_pipe = Pipeline([
            ("imp", SimpleImputer(strategy="median")),
            ("sc", StandardScaler()),
            ("lr", LogisticRegression(C=0.3, max_iter=500, class_weight="balanced")),
        ])
        lr_pipe.fit(Xm[:, uni_idx], ym)
        final_lr[mod] = lr_pipe
        coefs = lr_pipe.named_steps["lr"].coef_[0]
        lr_weights[mod] = {
            f: round(float(c), 4)
            for f, c in sorted(zip(UNI_FEATS, coefs), key=lambda x: -abs(x[1]))
        }

        gb = HistGradientBoostingClassifier(
            max_iter=150, max_depth=4, learning_rate=0.05, min_samples_leaf=50,
            l2_regularization=5.0, random_state=42,
        )
        gb.fit(Xm[:, uni_idx], ym)
        final_gbdt[mod] = gb

    # Cross-modality transfer matrix (5-fold group-safe: exclude overlapping target proteins!)
    transfer_matrix = {}
    for src_mod in ("vhh", "minibinder", "fab"):
        transfer_matrix[src_mod] = {}
        X_tr, y_tr, g_tr = stacked[src_mod]
        for dst_mod in ("vhh", "minibinder", "fab"):
            if src_mod == dst_mod:
                transfer_matrix[src_mod][dst_mod] = ablations["4_bio_pesto_discotope"][dst_mod]["gbdt"]["auroc_pooled"]
                continue
            X_te, y_te, g_te = stacked[dst_mod]
            # Remove any target proteins present in dst_mod from src_mod training to prevent leakage
            te_genes = set(g_te)
            keep_tr = np.array([g not in te_genes for g in g_tr], dtype=bool)
            gb = HistGradientBoostingClassifier(
                max_iter=150, max_depth=4, learning_rate=0.05, min_samples_leaf=50,
                l2_regularization=5.0, random_state=42,
            )
            gb.fit(X_tr[keep_tr][:, uni_idx], y_tr[keep_tr])
            preds = gb.predict_proba(X_te[:, uni_idx])[:, 1]
            transfer_matrix[src_mod][dst_mod] = round(float(roc_auc_score(y_te, preds)), 4)

    # ------------------------------------------------------------------
    # 6. Score ALL L1 members (2,699) -> discrete patches & protein scores
    # ------------------------------------------------------------------
    out_dir = "/vol/calibration/v1"
    os.makedirs(out_dir, exist_ok=True)

    prot_rows = []
    patch_rows = []

    for cid in sorted(meta.keys()):
        m = loaded_primary.get(cid) or load_member(cid)
        if m is None:
            continue
        info = meta[cid]
        base = info["acc"].split("-")[0]
        X = m["X"]
        topo = m["topo"]
        res_id = m["res_id"]
        ca = m["ca_xyz"]
        ec_exp = (topo == 1) & (X[:, idx_rsa] >= 0.05)
        n_ec_total = int((topo == 1).sum())
        n_ec_exp = int(ec_exp.sum())
        # Count TM segments from DeepTMHMM string
        prt = info.get("prt") or ""
        n_tm_helices = 0
        in_m = False
        for ch in prt:
            if ch in ("M", "B"):
                if not in_m:
                    n_tm_helices += 1
                    in_m = True
            else:
                in_m = False

        if n_ec_exp < 5:
            prot_rows.append({
                "candidate_id": cid, "uniprot_acc": info["acc"], "gene_symbol": info.get("sym") or "",
                "species": info.get("species") or "", "n_tm_helices": n_tm_helices,
                "n_ec_res": n_ec_total, "n_ec_exp": n_ec_exp,
                "vhh_top10_score": "", "mb_top10_score": "", "fab_top10_score": "",
                "vhh_best_patch_score": "", "mb_best_patch_score": "",
                "vhh_minus_mb": "", "n_vhh_patches": 0, "n_mb_patches": 0,
                "has_exp_vhh": int(base in vhh_res), "has_exp_fab": int(base in fab_res),
                "has_bindome": int(base in bindome_recs and (bindome_recs[base].get("n_designs_used") or 0) >= 3),
                "has_surface_bind": int(base in sb_anchors),
                "best_patch_plddt": "", "best_patch_nglycan_A": "", "best_patch_mem_A": "",
            })
            continue

        Xe = X[ec_exp][:, uni_idx]
        # Blend 50/50 LR + GBDT calibrated probabilities for robustness & smoothness
        p_vhh = 0.5 * final_lr["vhh"].predict_proba(Xe)[:, 1] + 0.5 * final_gbdt["vhh"].predict_proba(Xe)[:, 1]
        p_mb = 0.5 * final_lr["minibinder"].predict_proba(Xe)[:, 1] + 0.5 * final_gbdt["minibinder"].predict_proba(Xe)[:, 1]
        p_fab = 0.5 * final_lr["fab"].predict_proba(Xe)[:, 1] + 0.5 * final_gbdt["fab"].predict_proba(Xe)[:, 1]

        ec_res_ids = res_id[ec_exp]
        ec_ca = ca[ec_exp]
        ec_plddt = X[ec_exp, idx_plddt]
        ec_ngly = X[ec_exp, idx_ngly]
        ec_mem = X[ec_exp, idx_mem]
        ec_fp = X[ec_exp, ALL_FEATS.index("fpocket_score")]
        ec_hydro = X[ec_exp, ALL_FEATS.index("hydro_sasa_nb10")]

        def extract_patches(probs, modality_name):
            # Candidate hot residues: top quantile or above 0.55 (calibrated), clustered via 8 A CA DBSCAN
            hot = probs >= 0.50
            if hot.sum() < 4:
                return []
            labs = DBSCAN(eps=8.0, min_samples=3).fit_predict(ec_ca[hot])
            h_idx = np.where(hot)[0]
            patches = []
            for k in set(labs):
                if k < 0:
                    continue
                sel = h_idx[labs == k]
                if len(sel) < 4:
                    continue
                pts = ec_ca[sel]
                cen = pts.mean(0)
                anc_local = sel[int(np.argmin(((pts - cen) ** 2).sum(1)))]
                mean_p = float(probs[sel].mean())
                top5_p = float(np.sort(probs[sel])[-5:].mean())
                mean_plddt = float(ec_plddt[sel].mean())
                med_ngly = float(np.median(ec_ngly[sel]))
                med_mem = float(np.median(ec_mem[sel])) if n_tm_helices > 0 else float("nan")
                # Explicit biophysical accessibility flags
                flags = []
                if mean_plddt < 70.0:
                    flags.append("low_plddt")
                if med_ngly < 12.0:
                    flags.append("glycan_proximal")
                if n_tm_helices > 0 and med_mem < 15.0:
                    flags.append("membrane_proximal")
                # Accessibility-adjusted score (keeps raw score visible too!)
                acc_mult = 1.0
                if mean_plddt < 70.0:
                    acc_mult *= max(0.3, mean_plddt / 70.0)
                if med_ngly < 12.0:
                    acc_mult *= 0.80
                if n_tm_helices > 0 and med_mem < 15.0:
                    acc_mult *= 0.85
                adj_score = top5_p * acc_mult
                patches.append({
                    "candidate_id": cid, "uniprot_acc": info["acc"], "gene_symbol": info.get("sym") or "",
                    "species": info.get("species") or "", "modality": modality_name,
                    "anchor_residue": int(ec_res_ids[anc_local]),
                    "n_residues": int(len(sel)),
                    "raw_top5_prob": round(top5_p, 4),
                    "raw_mean_prob": round(mean_p, 4),
                    "adj_score": round(adj_score, 4),
                    "mean_plddt": round(mean_plddt, 1),
                    "med_nglycan_A": round(med_ngly, 1),
                    "med_mem_clearance_A": round(med_mem, 1) if not math.isnan(med_mem) else "",
                    "max_fpocket": round(float(ec_fp[sel].max()), 3),
                    "mean_hydro_sasa10": round(float(ec_hydro[sel].mean()), 1),
                    "flags": ",".join(flags),
                    "residues": ",".join(str(int(x)) for x in sorted(ec_res_ids[sel])),
                })
            patches.sort(key=lambda d: -d["adj_score"])
            return patches

        vp = extract_patches(p_vhh, "vhh")
        mp = extract_patches(p_mb, "minibinder")
        patch_rows.extend(vp[:3])
        patch_rows.extend(mp[:3])

        # Protein-level top-10 exposed EC residue mean (captures tractability even on small ECLs)
        k10 = min(10, len(p_vhh))
        vhh_t10 = float(np.sort(p_vhh)[-k10:].mean())
        mb_t10 = float(np.sort(p_mb)[-k10:].mean())
        fab_t10 = float(np.sort(p_fab)[-k10:].mean())
        v_best = vp[0]["adj_score"] if vp else 0.0
        m_best = mp[0]["adj_score"] if mp else 0.0
        ref_p = vp[0] if v_best >= m_best and vp else (mp[0] if mp else None)

        prot_rows.append({
            "candidate_id": cid, "uniprot_acc": info["acc"], "gene_symbol": info.get("sym") or "",
            "species": info.get("species") or "", "n_tm_helices": n_tm_helices,
            "n_ec_res": n_ec_total, "n_ec_exp": n_ec_exp,
            "vhh_top10_score": round(vhh_t10, 4),
            "mb_top10_score": round(mb_t10, 4),
            "fab_top10_score": round(fab_t10, 4),
            "vhh_best_patch_score": round(v_best, 4),
            "mb_best_patch_score": round(m_best, 4),
            "vhh_minus_mb": round(vhh_t10 - mb_t10, 4),
            "n_vhh_patches": len(vp),
            "n_mb_patches": len(mp),
            "has_exp_vhh": int(base in vhh_res),
            "has_exp_fab": int(base in fab_res),
            "has_bindome": int(base in bindome_recs and (bindome_recs[base].get("n_designs_used") or 0) >= 3),
            "has_surface_bind": int(base in sb_anchors),
            "best_patch_plddt": ref_p["mean_plddt"] if ref_p else "",
            "best_patch_nglycan_A": ref_p["med_nglycan_A"] if ref_p else "",
            "best_patch_mem_A": ref_p["med_mem_clearance_A"] if ref_p else "",
        })

    # Write TSVs
    def write_tsv(path, rows):
        if not rows:
            return
        with open(path, "w", newline="") as fh:
            w = csv.DictWriter(fh, fieldnames=list(rows[0].keys()), delimiter="\t", lineterminator="\n")
            w.writeheader()
            w.writerows(rows)

    write_tsv(f"{out_dir}/l1_protein_scores.tsv", prot_rows)
    write_tsv(f"{out_dir}/l1_patch_scores.tsv", patch_rows)

    # Build stratified 60-target calibration panel (human canonical, reasonable ECD 60-450 aa for fast generative design)
    human_scored = [
        r for r in prot_rows
        if r["species"] == "human"
        and "-" not in r["uniprot_acc"]
        and r["vhh_top10_score"] != ""
        and 60 <= r["n_ec_res"] <= 500
    ]
    def _tm_bin(r):
        if r["n_tm_helices"] == 0:
            return "0-TM"
        if r["n_tm_helices"] == 1:
            return "1-TM"
        return "multi-TM"

    panel = []
    seen_cids = set()
    def _pick(cands, label, n_pick):
        picked = 0
        for r in cands:
            if r["candidate_id"] in seen_cids:
                continue
            seen_cids.add(r["candidate_id"])
            panel.append({**r, "panel_stratum": label, "tm_class": _tm_bin(r)})
            picked += 1
            if picked >= n_pick:
                break

    # 1) Known VHH positives (10 across TM classes)
    _pick(sorted([r for r in human_scored if r["has_exp_vhh"]], key=lambda x: -x["vhh_top10_score"]), "known_vhh_pos", 10)
    # 2) VHH-favored vs Minibinder (largest positive vhh_minus_mb, 15 across TM classes)
    for tmc, k in [("multi-TM", 6), ("1-TM", 6), ("0-TM", 3)]:
        _pick(sorted([r for r in human_scored if _tm_bin(r) == tmc], key=lambda x: -x["vhh_minus_mb"]), f"vhh_favored_{tmc}", k)
    # 3) Minibinder-favored vs VHH (most negative vhh_minus_mb, 15 across TM classes)
    for tmc, k in [("multi-TM", 5), ("1-TM", 6), ("0-TM", 4)]:
        _pick(sorted([r for r in human_scored if _tm_bin(r) == tmc], key=lambda x: x["vhh_minus_mb"]), f"mb_favored_{tmc}", k)
    # 4) High-both (easy dual-tractable, 10)
    _pick(sorted(human_scored, key=lambda x: -(x["vhh_top10_score"] + x["mb_top10_score"])), "dual_high", 10)
    # 5) Low-both / hard controls (10)
    _pick(sorted(human_scored, key=lambda x: (x["vhh_top10_score"] + x["mb_top10_score"])), "dual_low_hard", 10)

    write_tsv(f"{out_dir}/calibration_panel_60.tsv", panel)

    # Protein-level Bindome correlation summary
    bm_corrs = {}
    if len(protein_bindome_rows) >= 30:
        for col in ("max_pesto_prot", "max_masif", "max_dt", "max_hydro_sasa10"):
            xs = [r[col] for r in protein_bindome_rows]
            ys_n = [r["n_designs_used"] for r in protein_bindome_rows]
            ys_ip = [r["max_ipsae"] for r in protein_bindome_rows]
            ok = [i for i in range(len(xs)) if not math.isnan(xs[i]) and not math.isnan(ys_ip[i])]
            rho_n, p_n = stats.spearmanr([xs[i] for i in ok], [ys_n[i] for i in ok])
            rho_ip, p_ip = stats.spearmanr([xs[i] for i in ok], [ys_ip[i] for i in ok])
            bm_corrs[col] = {
                "n": len(ok),
                "spearman_n_designs": round(float(rho_n), 3),
                "p_n": float(f"{p_n:.2e}"),
                "spearman_max_ipsae": round(float(rho_ip), 3),
                "p_ipsae": float(f"{p_ip:.2e}"),
            }

    # Summarize topology breakdown of scores across human L1
    topo_summary = {}
    for tmc in ("0-TM", "1-TM", "multi-TM"):
        sub = [r for r in prot_rows if r["species"] == "human" and r["vhh_top10_score"] != "" and _tm_bin(r) == tmc]
        if sub:
            topo_summary[tmc] = {
                "n_proteins": len(sub),
                "med_ec_res": int(np.median([r["n_ec_res"] for r in sub])),
                "med_vhh_score": round(float(np.median([r["vhh_top10_score"] for r in sub])), 3),
                "med_mb_score": round(float(np.median([r["mb_top10_score"] for r in sub])), 3),
                "pct_with_vhh_patch": round(100.0 * np.mean([r["n_vhh_patches"] > 0 for r in sub]), 1),
                "pct_with_mb_patch": round(100.0 * np.mean([r["n_mb_patches"] > 0 for r in sub]), 1),
                "pct_bindome_covered": round(100.0 * np.mean([r["has_bindome"] > 0 for r in sub]), 1),
            }

    report = {
        "track_coverage_primary_human": dict(track_cov),
        "modality_dataset_sizes": {
            mod: {
                "n_proteins": int(len(set(stacked[mod][2]))),
                "n_exposed_ec_res": int(len(stacked[mod][1])),
                "n_pos_res": int(stacked[mod][1].sum()),
                "pos_rate": round(float(stacked[mod][1].mean()), 4),
            }
            for mod in ("vhh", "minibinder", "fab")
        },
        "cdrh3_length_median": {
            "vhh": round(float(np.median(vhh_cdrh3_lens)), 1) if vhh_cdrh3_lens else None,
            "fab": round(float(np.median(fab_cdrh3_lens)), 1) if fab_cdrh3_lens else None,
        },
        "shared_vhh_vs_minibinder_targets": {
            "n_targets": len(shared_vhh_mb),
            "median_jaccard": round(float(np.median([x["jaccard"] for x in shared_vhh_mb])), 3) if shared_vhh_mb else None,
            "median_centroid_dist_A": round(float(np.median([x["centroid_dist_A"] for x in shared_vhh_mb])), 1) if shared_vhh_mb else None,
            "frac_zero_overlap": round(float(np.mean([x["n_overlap"] == 0 for x in shared_vhh_mb])), 3) if shared_vhh_mb else None,
            "examples": sorted(shared_vhh_mb, key=lambda x: x["jaccard"])[:15],
        },
        "single_feature_benchmarks": single_feat,
        "modality_biophysical_contrast": modality_contrast,
        "accessibility_audit": accessibility_audit,
        "track_ablations_5fold_group_cv": ablations,
        "cross_modality_transfer_auroc": transfer_matrix,
        "interpretable_lr_weights_universal": lr_weights,
        "protein_level_bindome_correlations": bm_corrs,
        "topology_score_summary": topo_summary,
        "n_l1_proteins_scored": len(prot_rows),
        "n_l1_patches_exported": len(patch_rows),
        "n_panel_targets": len(panel),
    }

    with open(f"{out_dir}/report.json", "w") as fh:
        json.dump(report, fh, indent=2)
    vol.commit()
    print(f"Calibration v1 COMPLETE -> {out_dir}", flush=True)
    return report
