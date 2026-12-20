"""Full-surfaceome v3.0 Broad Epitope Atlas, 3D Schweke Homomer Burial Masking,
Empirical BoltzGen Per-Epitope Hit-Rate Mapping, and Multi-Epitope SAbDab Validation.

Key upgrades over v2.2/v2.3:
  1. Exhaustive non-overlapping epitope tiling (r = 12 A footprint, >= 15 A center-to-center
     separation, min 6 structured EC residues) across ALL 5,112 structured canonical human
     surfaceome proteins — zero arbitrary top-3 cap.
  2. Exact 3D residue-level Schweke homomer burial (`schweke_burial_v1.json`, 994 complexes)
     applied directly to each epitope (`homomer_buried_frac`, `homomer_contact_frac`).
  3. Un-saturated per-epitope scores (raw probabilities, log-odds logits, surfaceome
     percentiles, exposed SASA, local EC loop/domain length, membrane & N-glycan clearance).
  4. Maps all 3,840 refolded Boltz-2 complexes (48 targets x 2 modalities x 40 designs)
     to individual tiled epitopes so we directly measure empirical per-epitope hit rates
     and design convergence/breadth.
  5. Benchmarks multi-epitope recall & epitope-level AUROC across all SAbDab antigens with
     >= 2 spatially distinct solved antibody epitopes.

Usage:
    uv run --with modal modal run --detach modal/epitope_atlas_v3_app.py::build_epitope_atlas_v3
"""

from __future__ import annotations

import os
from typing import Any

import modal

app = modal.App("surfaceome-epitope-atlas-v3")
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
def build_epitope_atlas_v3() -> dict[str, Any]:
    import collections as C
    from concurrent.futures import ThreadPoolExecutor
    import csv
    import json
    import re
    import time

    import numpy as np
    from scipy.spatial import cKDTree
    from sklearn.ensemble import HistGradientBoostingClassifier
    from sklearn.impute import SimpleImputer
    from sklearn.linear_model import LogisticRegression
    from sklearn.metrics import roc_auc_score
    from sklearn.pipeline import Pipeline
    from sklearn.preprocessing import StandardScaler

    t0 = time.time()
    print("[v3.0] Loading manifest, SAbDab, Schweke burial, Bindome, BoltzGen...", flush=True)

    manifest = json.load(open("/vol/full_surfaceome_inputs_v1.json"))
    meta = manifest["members"]

    sabdab_all = json.load(open("/vol/tracks/sabdab_contacts_v1/all_contacts_surfaceome.json"))
    schweke_burial = json.load(open("/vol/tracks/schweke_burial_v1.json"))
    bindome_meta = json.load(open("/bindome_vol/bindome_meta.json"))

    # Load Bindome records in parallel
    bindome_recs: dict[str, dict] = {}
    rec_dir = "/bindome_vol/records"
    if os.path.isdir(rec_dir):
        rec_files = [os.path.join(rec_dir, fn) for fn in os.listdir(rec_dir) if fn.endswith(".json")]
        with ThreadPoolExecutor(max_workers=48) as ex:
            for d in ex.map(lambda fp: json.load(open(fp)), rec_files):
                bindome_recs[d["acc"].split("-")[0]] = d

    bindome_windows: dict[str, list[tuple[int, int]]] = {}
    for acc, bm in bindome_meta.items():
        wins = {
            (int(m["uniprot_start"]), int(m["uniprot_end"]))
            for m in (bm.get("metrics") or [])
            if m.get("uniprot_start") is not None and m.get("uniprot_end") is not None
        }
        if wins:
            bindome_windows[acc.split("-")[0]] = sorted(wins)

    # SAbDab: both union residue sets (for site model training) AND per-complex footprints (for multi-epitope validation!)
    vhh_res: dict[str, set[int]] = C.defaultdict(set)
    fab_res: dict[str, set[int]] = C.defaultdict(set)
    sabdab_complexes_by_acc: dict[str, list[dict[str, Any]]] = C.defaultdict(list)
    for r in sabdab_all:
        if r.get("status") != "ok" or not r.get("contacts"):
            continue
        acc = r["uniprot_acc"].split("-")[0]
        cts = {int(x) for x in r["contacts"]}
        if len(cts) < 4:
            continue
        mod = r["modality"]
        if mod == "vhh":
            vhh_res[acc] |= cts
        elif mod == "fab":
            fab_res[acc] |= cts
        if mod in ("vhh", "fab", "scfv"):
            sabdab_complexes_by_acc[acc].append({"modality": mod, "pdb_id": r["pdb_id"], "contacts": cts})

    # Load all 96 BoltzGen v1 JSONs (mapping canonical uniprot_acc -> {vhh: ..., minibinder: ...})
    bg_by_acc: dict[str, dict[str, dict[str, Any]]] = C.defaultdict(dict)
    bg_root = "/vol/boltzgen_v1"
    for mod in ("vhh", "minibinder"):
        mdir = os.path.join(bg_root, mod)
        if not os.path.isdir(mdir):
            continue
        for fn in os.listdir(mdir):
            if not fn.endswith(".json"):
                continue
            d = json.load(open(os.path.join(mdir, fn)))
            acc = (d.get("uniprot_acc") or "").split("-")[0]
            if acc:
                bg_by_acc[acc][mod] = d
    # Also allow symbol fallback for LSR (A0A8Z5DL71 -> Q86X29)
    sym_to_acc = {m["hgnc_symbol"]: m["uniprot_acc"] for m in meta.values() if m.get("hgnc_symbol")}
    for mod in ("vhh", "minibinder"):
        mdir = os.path.join(bg_root, mod)
        if not os.path.isdir(mdir):
            continue
        for fn in os.listdir(mdir):
            if not fn.endswith(".json"):
                continue
            d = json.load(open(os.path.join(mdir, fn)))
            acc = (d.get("uniprot_acc") or "").split("-")[0]
            sym = d.get("gene_symbol") or ""
            if acc not in {m["uniprot_acc"] for m in meta.values()} and sym in sym_to_acc:
                bg_by_acc[sym_to_acc[sym]][mod] = d

    print(f"[v3.0] Loaded {len(bindome_recs)} Bindome, {len(bg_by_acc)} BoltzGen paired targets ({time.time()-t0:.1f}s)", flush=True)

    bio_dir = "/vol/tracks/biophysics_v1"
    pesto_dir = "/vol/tracks/pesto_v4_1"
    dt_dir = "/vol/tracks/discotope3_v1"
    bio_present = {f[:-4] for f in os.listdir(bio_dir) if f.endswith(".npz")}
    pesto_present = {f[:-4] for f in os.listdir(pesto_dir) if f.endswith(".npz")}
    dt_present = {f[:-4] for f in os.listdir(dt_dir) if f.endswith(".npz")}

    def _align_res(target_ids: np.ndarray, src_ids: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
        order = np.argsort(target_ids)
        t_sorted = target_ids[order]
        pos = np.searchsorted(t_sorted, src_ids)
        valid = (pos < len(t_sorted)) & (t_sorted[np.minimum(pos, len(t_sorted) - 1)] == src_ids)
        src_idx = np.nonzero(valid)[0]
        tgt_idx = order[pos[src_idx]]
        return tgt_idx, src_idx

    def _ec_segment_map(prt: str) -> dict[int, int]:
        """Map 1-based residue pos -> length of continuous 'O' segment containing it."""
        mp: dict[int, int] = {}
        for m in re.finditer(r"O+", prt or ""):
            st, en = m.start(), m.end()
            seg_len = en - st
            for p in range(st + 1, en + 1):
                mp[p] = seg_len
        return mp

    def load_member_item(item: tuple[str, dict[str, Any]]):
        skey, info = item
        bkey = info["biophys_key"]
        skey_tr = info["struct_track_key"]
        if bkey not in bio_present:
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
        if skey_tr in pesto_present:
            with np.load(f"{pesto_dir}/{skey_tr}.npz", allow_pickle=False) as pz:
                t_idx, s_idx = _align_res(res_id, pz["res_id"].astype(np.int32))
                p_prot[t_idx] = pz["protein"][s_idx]
                p_lig[t_idx] = pz["ligand"][s_idx]
                p_ion[t_idx] = pz["ion"][s_idx]
                p_lip[t_idx] = pz["lipid"][s_idx]
                p_dna[t_idx] = pz["dna_rna"][s_idx]

        dt_sc = np.full(n, np.nan, dtype=np.float32)
        if skey_tr in dt_present:
            with np.load(f"{dt_dir}/{skey_tr}.npz", allow_pickle=False) as dz:
                t_idx, s_idx = _align_res(res_id, dz["res_id"].astype(np.int32))
                dt_sc[t_idx] = dz["discotope_score"][s_idx]

        hse_ratio = hse_u / np.maximum(hse_u + hse_d, 1.0)
        tot_sasa10 = np.maximum(total_sasa_nb10, 1.0)
        hydro_frac10 = hydro_sasa_nb10 / tot_sasa10
        ngly_clip = np.clip(nearest_nglycan, 0.0, 40.0).astype(np.float32)
        ds_clip = np.clip(nearest_disulfide, 0.0, 40.0).astype(np.float32)
        fp_vol_log = np.log1p(np.maximum(fp_vol, 0.0)).astype(np.float32)

        n_ec = int((topo == 1).sum())
        ec_s = (topo == 1) & (rsa >= 0.05) & (plddt >= 70.0)
        n_ec_struct = int(ec_s.sum())

        if n_ec_struct == 0:
            return skey, {"n_ec": n_ec, "n_ec_struct": 0, "X_ec": None}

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
            "ec_rsa": rsa[ec_s],
            "ec_sasa": sasa[ec_s],
            "ec_ngly": ngly_clip[ec_s],
            "ec_ngly18": nglycans_18[ec_s],
            "ec_mem": mem[ec_s],
            "ec_fp": fp_score[ec_s],
            "ec_hydro": hydro_sasa_nb10[ec_s],
            "ec_cx": protrusion_cx[ec_s],
            "ec_pesto": p_prot[ec_s],
            "ec_dt": dt_sc[ec_s],
            "X_ec": X_ec,
        }

    # Load all 5,317 proteins in parallel
    ds_vhh = {"X": [], "y": []}
    ds_fab = {"X": [], "y": []}
    ds_mb = {"X": [], "y": []}
    loaded: dict[str, dict[str, Any]] = {}
    items = sorted(meta.items())
    with ThreadPoolExecutor(max_workers=48) as ex:
        for i, (skey, m) in enumerate(ex.map(load_member_item, items), start=1):
            if i % 1000 == 0 or i == len(items):
                print(f"[v3.0] Loaded {i}/{len(items)} ({time.time()-t0:.1f}s)", flush=True)
            if m is None:
                continue
            loaded[skey] = m
            if m["n_ec_struct"] == 0:
                continue
            acc = meta[skey]["uniprot_acc"]
            ec_res = m["ec_res_id"]
            X_ec = m["X_ec"]

            if acc in vhh_res:
                yv_arr = np.array([1 if int(r) in vhh_res[acc] else 0 for r in ec_res], dtype=np.int8)
                if yv_arr.sum() >= 3 and (yv_arr == 0).sum() >= 10:
                    ds_vhh["X"].append(X_ec)
                    ds_vhh["y"].append(yv_arr)

            if acc in fab_res:
                yf_arr = np.array([1 if int(r) in fab_res[acc] else 0 for r in ec_res], dtype=np.int8)
                if yf_arr.sum() >= 3 and (yf_arr == 0).sum() >= 10:
                    ds_fab["X"].append(X_ec)
                    ds_fab["y"].append(yf_arr)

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

    Xv, yv = np.vstack(ds_vhh["X"]), np.concatenate(ds_vhh["y"])
    Xf, yf = np.vstack(ds_fab["X"]), np.concatenate(ds_fab["y"])
    Xm, ym = np.vstack(ds_mb["X"]), np.concatenate(ds_mb["y"])

    print(f"[v3.0] Fitting universal site models ({time.time()-t0:.1f}s)...", flush=True)
    lr_vhh, gb_vhh = _fit_blend(np.vstack([Xv, Xf]), np.concatenate([yv, yf]))
    lr_mb, gb_mb = _fit_blend(Xm, ym)

    # Batch-score all 782k structured EC residues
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
    raw_preds = {skey: (pv_all[s:e], pm_all[s:e]) for skey, s, e in slices}

    def to_pct(vals: np.ndarray, ref_sorted: np.ndarray) -> np.ndarray:
        return 100.0 * np.searchsorted(ref_sorted, vals, side="right") / len(ref_sorted)

    def to_logit(p: np.ndarray) -> np.ndarray:
        pc = np.clip(p, 1e-4, 1.0 - 1e-4)
        return np.log(pc / (1.0 - pc))

    # -----------------------------------------------------------------------
    # Exhaustive Non-Overlapping Epitope Tiling (r=12 A footprint, >=15 A sep)
    # -----------------------------------------------------------------------
    print(f"[v3.0] Tiling non-overlapping EC epitopes across {len(score_keys)} proteins...", flush=True)
    epitope_rows: list[dict[str, Any]] = []
    bg_epitope_rows: list[dict[str, Any]] = []
    multi_ep_eval = {
        "n_multi_ep_antigens": 0,
        "n_total_distinct_exp_epitopes": 0,
        "exp_epitopes_hit_any": 0,
        "exp_epitopes_hit_top3_vhh": 0,
        "exp_epitopes_hit_top5_vhh": 0,
        "within_prot_epitope_auroc_vhh": [],
        "within_prot_epitope_auroc_mb": [],
        "multiplicity_pairs": [],  # (n_exp_distinct, n_tiled_accessible, n_tiled_total)
    }

    for skey in sorted(meta.keys()):
        m = loaded.get(skey)
        if m is None or skey not in raw_preds or m["n_ec_struct"] < 6:
            continue
        info = meta[skey]
        acc = info["uniprot_acc"]
        sym = info["hgnc_symbol"]
        ntm = int(info["n_tm"])
        tm_class = "0-TM" if ntm == 0 else ("1-TM" if ntm == 1 else "multi-TM")
        ec_seg_mp = _ec_segment_map(info.get("prt") or "")

        pv, pm = raw_preds[skey]
        pv_pct = to_pct(pv, ref_vhh_sorted)
        pm_pct = to_pct(pm, ref_mb_sorted)
        pv_log = to_logit(pv)
        pm_log = to_logit(pm)

        res_ids = m["ec_res_id"]
        xyz = m["ec_xyz"]
        rsa = m["ec_rsa"]
        sasa = m["ec_sasa"]
        plddt = m["ec_plddt"]
        ngly = m["ec_ngly"]
        ngly18 = m["ec_ngly18"]
        mem = m["ec_mem"]
        fp = m["ec_fp"]
        hydro = m["ec_hydro"]
        cx = m["ec_cx"]
        pesto = m["ec_pesto"]
        dt = m["ec_dt"]

        # Exact Schweke 3D homomer burial sets for this protein
        sch = schweke_burial.get(acc) or {}
        sch_ok = sch.get("status") == "ok"
        sch_c45 = set(sch.get("contact_4_5A") or []) if sch_ok else set()
        sch_occ7 = set(sch.get("occluded_7A") or []) if sch_ok else set()

        # Greedy non-overlapping tiling: seed at highest max(pv_pct, pm_pct) exposed (rsa>=0.15) center
        # separated by >= 15.0 A from all prior centers; footprint = all structured EC residues within 12.0 A
        tree = cKDTree(xyz)
        priority = np.maximum(pv_pct, pm_pct)
        cand_order = np.argsort(-priority)
        centers_idx: list[int] = []
        centers_xyz: list[np.ndarray] = []

        for idx in cand_order:
            if rsa[idx] < 0.15:
                continue
            pt = xyz[idx]
            if centers_xyz:
                d_min = min(float(np.linalg.norm(pt - c)) for c in centers_xyz)
                if d_min < 15.0:
                    continue
            nb = tree.query_ball_point(pt, 12.0)
            if len(nb) < 6:
                continue
            centers_idx.append(int(idx))
            centers_xyz.append(pt)

        # Fallback for tiny structured loops (6..15 aa) where rsa>=0.15 didn't yield 6 neighbors within 12 A
        if not centers_idx and len(res_ids) >= 6:
            idx = int(cand_order[0])
            nb = tree.query_ball_point(xyz[idx], 15.0)
            if len(nb) >= 6:
                centers_idx.append(idx)
                centers_xyz.append(xyz[idx])

        if not centers_idx:
            continue

        # Bindome residue set
        brec = bindome_recs.get(acc)
        mb_emp_set: set[int] = set()
        if brec and (brec.get("n_designs_used") or 0) >= 3:
            floor = max(1, int(0.20 * int(brec["n_designs_used"])))
            mb_emp_set = {int(k) for k, v in (brec.get("iface") or {}).items() if int(v) >= floor}

        # BoltzGen per-design contacts (if in 48-target benchmark)
        bg_pair = bg_by_acc.get(acc, {})

        prot_eps = []
        for ep_num, c_idx in enumerate(centers_idx, start=1):
            nb = np.array(tree.query_ball_point(xyz[c_idx], 12.0), dtype=np.int32)
            if len(nb) < 6:
                nb = np.array(tree.query_ball_point(xyz[c_idx], 15.0), dtype=np.int32)
            ep_res = res_ids[nb]
            ep_res_set = {int(r) for r in ep_res}
            anchor_res = int(res_ids[c_idx])
            seg_len = int(ec_seg_mp.get(anchor_res, min(len(res_ids), info["n_ec"])))

            mem_vals = mem[nb]
            mem_valid = mem_vals[~np.isnan(mem_vals)]
            med_mem = float(np.median(mem_valid)) if len(mem_valid) else 60.0
            med_ngly = float(np.nanmedian(ngly[nb]))
            med_plddt = float(np.nanmedian(plddt[nb]))
            n_gly_15 = int(ngly18[c_idx])
            exp_sasa = float(sasa[nb].sum())

            hom_occ_frac = (sum(1 for r in ep_res_set if r in sch_occ7) / len(ep_res_set)) if sch_ok else 0.0
            hom_c45_frac = (sum(1 for r in ep_res_set if r in sch_c45) / len(ep_res_set)) if sch_ok else 0.0

            # Steric flags per epitope
            st_flags = []
            if hom_occ_frac >= 0.35:
                st_flags.append("homomer_buried")
            elif hom_occ_frac >= 0.15:
                st_flags.append("homomer_partial")
            if ntm > 0 and med_mem < 11.0:
                st_flags.append("membrane_occluded")
            elif ntm > 0 and med_mem < 15.0:
                st_flags.append("membrane_proximal")
            if med_ngly < 10.0:
                st_flags.append("glycan_shielded")
            elif med_ngly < 14.0:
                st_flags.append("glycan_proximal")
            if med_plddt < 75.0:
                st_flags.append("low_plddt")

            # Empirical overlap
            ov_vhh = len(ep_res_set & vhh_res.get(acc, set()))
            ov_fab = len(ep_res_set & fab_res.get(acc, set()))
            ov_bd = len(ep_res_set & mb_emp_set)

            # Top-5 residues inside this epitope for peak-patch summary (un-saturated!)
            k5 = min(5, len(nb))
            vhh_top5_log = float(np.sort(pv_log[nb])[-k5:].mean())
            mb_top5_log = float(np.sort(pm_log[nb])[-k5:].mean())
            vhh_mean_log = float(pv_log[nb].mean())
            mb_mean_log = float(pm_log[nb].mean())
            vhh_mean_pct = float(pv_pct[nb].mean())
            mb_mean_pct = float(pm_pct[nb].mean())
            vhh_peak_pct = float(pv_pct[nb].max())
            mb_peak_pct = float(pm_pct[nb].max())

            ep_id = f"{acc}_E{ep_num:02d}"
            row = {
                "epitope_id": ep_id,
                "hgnc_id": info["hgnc_id"],
                "hgnc_symbol": sym,
                "uniprot_acc": acc,
                "in_l1": int(info["in_l1"]),
                "tm_class": tm_class,
                "n_tm": ntm,
                "n_ec": m["n_ec"],
                "n_ec_struct": m["n_ec_struct"],
                "ec_segment_len": seg_len,
                "anchor_res": anchor_res,
                "n_res": len(ep_res_set),
                "exposed_sasa_A2": round(exp_sasa, 1),
                "median_plddt": round(med_plddt, 1),
                "mem_clearance_A": round(min(med_mem, 99.9), 1),
                "nglycan_clearance_A": round(med_ngly, 1),
                "nglycans_18A": n_gly_15,
                "schweke_has_3d": int(sch_ok),
                "homomer_buried_frac": round(hom_occ_frac, 3),
                "homomer_contact_frac": round(hom_c45_frac, 3),
                "vhh_top5_logit": round(vhh_top5_log, 3),
                "vhh_mean_logit": round(vhh_mean_log, 3),
                "vhh_mean_pct": round(vhh_mean_pct, 2),
                "vhh_peak_pct": round(vhh_peak_pct, 2),
                "mb_top5_logit": round(mb_top5_log, 3),
                "mb_mean_logit": round(mb_mean_log, 3),
                "mb_mean_pct": round(mb_mean_pct, 2),
                "mb_peak_pct": round(mb_peak_pct, 2),
                "pesto_prot_mean": round(float(np.nanmean(pesto[nb])), 3) if not np.all(np.isnan(pesto[nb])) else "",
                "discotope_mean": round(float(np.nanmean(dt[nb])), 3) if not np.all(np.isnan(dt[nb])) else "",
                "fpocket_max": round(float(fp[nb].max()), 3),
                "hydro_sasa_mean": round(float(hydro[nb].mean()), 1),
                "protrusion_mean": round(float(cx[nb].mean()), 2),
                "steric_flags": ",".join(st_flags),
                "exp_vhh_ov": ov_vhh,
                "exp_fab_ov": ov_fab,
                "bindome_ov": ov_bd,
                "residues": ",".join(str(int(r)) for r in sorted(ep_res_set)),
            }
            epitope_rows.append(row)
            prot_eps.append((row, ep_res_set))

            # If this protein is in the 48-target BoltzGen benchmark, compute empirical per-epitope design hit rate!
            if bg_pair:
                bg_row = {
                    "epitope_id": ep_id,
                    "hgnc_symbol": sym,
                    "uniprot_acc": acc,
                    "tm_class": tm_class,
                    "n_tm": ntm,
                    "ec_segment_len": seg_len,
                    "n_res": len(ep_res_set),
                    "exposed_sasa_A2": round(exp_sasa, 1),
                    "median_plddt": round(med_plddt, 1),
                    "mem_clearance_A": round(min(med_mem, 99.9), 1),
                    "nglycan_clearance_A": round(med_ngly, 1),
                    "homomer_buried_frac": round(hom_occ_frac, 3),
                    "vhh_top5_logit": round(vhh_top5_log, 3),
                    "mb_top5_logit": round(mb_top5_log, 3),
                    "vhh_mean_pct": round(vhh_mean_pct, 2),
                    "mb_mean_pct": round(mb_mean_pct, 2),
                    "steric_flags": ",".join(st_flags),
                }
                for mod_key, pref in [("vhh", "bg_vhh"), ("minibinder", "bg_mb")]:
                    d = bg_pair.get(mod_key)
                    if not d:
                        continue
                    designs = d.get("designs") or []
                    n_tot = len(designs)
                    # A design targets this epitope if it is membrane-valid EC and shares >=3 EC contact residues
                    n_targeted = 0
                    n_mod = 0
                    n_strict = 0
                    iptms = []
                    for des in designs:
                        if not des.get("membrane_valid_ec"):
                            continue
                        ec_cts = set(des.get("ec_contacts_orig") or [])
                        if len(ec_cts & ep_res_set) >= 3:
                            n_targeted += 1
                            ip = float(des.get("iptm") or 0.0)
                            iptms.append(ip)
                            if ip >= 0.40:
                                n_mod += 1
                            if ip >= 0.60:
                                n_strict += 1
                    bg_row[f"{pref}_n_total"] = n_tot
                    bg_row[f"{pref}_n_docked"] = n_targeted
                    bg_row[f"{pref}_n_mod_hit"] = n_mod
                    bg_row[f"{pref}_n_strict_hit"] = n_strict
                    bg_row[f"{pref}_mod_rate"] = round(n_mod / max(1, n_tot), 4)
                    bg_row[f"{pref}_max_iptm"] = round(max(iptms), 4) if iptms else 0.0
                    bg_row[f"{pref}_top3_iptm"] = round(float(np.mean(sorted(iptms)[-3:])), 4) if iptms else 0.0
                bg_epitope_rows.append(bg_row)

        # Multi-epitope SAbDab validation on antigens with >= 2 spatially distinct solved antibody epitopes!
        cpx_list = sabdab_complexes_by_acc.get(acc, [])
        if len(cpx_list) >= 2 and len(prot_eps) >= 3:
            # Cluster distinct SAbDab complexes into non-overlapping experimental epitopes (Jaccard < 0.25)
            # Only keep complexes with >= 4 contacts inside structured EC
            ec_all_set = {int(r) for r in res_ids}
            valid_cpx = []
            for cx_item in cpx_list:
                ec_ov = cx_item["contacts"] & ec_all_set
                if len(ec_ov) >= 4:
                    valid_cpx.append(ec_ov)
            # Greedy deduplication by Jaccard >= 0.25
            exp_clusters: list[set[int]] = []
            for cts in sorted(valid_cpx, key=lambda s: -len(s)):
                if not any(len(cts & ex) / len(cts | ex) >= 0.25 for ex in exp_clusters):
                    exp_clusters.append(cts)
            if len(exp_clusters) >= 2:
                multi_ep_eval["n_multi_ep_antigens"] += 1
                multi_ep_eval["n_total_distinct_exp_epitopes"] += len(exp_clusters)
                # Rank our tiled epitopes by VHH score (and MB score)
                ep_by_vhh = sorted(prot_eps, key=lambda pair: -pair[0]["vhh_top5_logit"])
                top3_sets = [s for _, s in ep_by_vhh[:3]]
                top5_sets = [s for _, s in ep_by_vhh[:5]]
                all_sets = [s for _, s in ep_by_vhh]
                for exc in exp_clusters:
                    if any(len(exc & s) >= 3 for s in all_sets):
                        multi_ep_eval["exp_epitopes_hit_any"] += 1
                    if any(len(exc & s) >= 3 for s in top3_sets):
                        multi_ep_eval["exp_epitopes_hit_top3_vhh"] += 1
                    if any(len(exc & s) >= 3 for s in top5_sets):
                        multi_ep_eval["exp_epitopes_hit_top5_vhh"] += 1
                # Within-protein epitope-level AUROC (positives = tiled epitopes overlapping any exp cluster by >= 3 res)
                y_ep = np.array([1 if any(len(s & exc) >= 3 for exc in exp_clusters) else 0 for _, s in prot_eps])
                if y_ep.sum() >= 1 and (y_ep == 0).sum() >= 1:
                    sc_v = np.array([r["vhh_top5_logit"] for r, _ in prot_eps])
                    sc_m = np.array([r["mb_top5_logit"] for r, _ in prot_eps])
                    multi_ep_eval["within_prot_epitope_auroc_vhh"].append(float(roc_auc_score(y_ep, sc_v)))
                    multi_ep_eval["within_prot_epitope_auroc_mb"].append(float(roc_auc_score(y_ep, sc_m)))
                n_acc = sum(1 for r, _ in prot_eps if "homomer_buried" not in r["steric_flags"] and "membrane_occluded" not in r["steric_flags"])
                multi_ep_eval["multiplicity_pairs"].append((len(exp_clusters), n_acc, len(prot_eps)))

    # Summarize multi-epitope SAbDab validation
    from scipy import stats as sp_stats
    mpairs = multi_ep_eval["multiplicity_pairs"]
    mult_rho, mult_p = (
        sp_stats.spearmanr([p[0] for p in mpairs], [p[1] for p in mpairs]) if len(mpairs) >= 5 else (0.0, 1.0)
    )
    multi_ep_summary = {
        "n_multi_epitope_antigens": multi_ep_eval["n_multi_ep_antigens"],
        "n_total_distinct_exp_epitopes": multi_ep_eval["n_total_distinct_exp_epitopes"],
        "tiling_coverage_any": round(multi_ep_eval["exp_epitopes_hit_any"] / max(1, multi_ep_eval["n_total_distinct_exp_epitopes"]), 3),
        "recall_top3_vhh": round(multi_ep_eval["exp_epitopes_hit_top3_vhh"] / max(1, multi_ep_eval["n_total_distinct_exp_epitopes"]), 3),
        "recall_top5_vhh": round(multi_ep_eval["exp_epitopes_hit_top5_vhh"] / max(1, multi_ep_eval["n_total_distinct_exp_epitopes"]), 3),
        "median_within_prot_epitope_auroc_vhh": round(float(np.median(multi_ep_eval["within_prot_epitope_auroc_vhh"])), 4) if multi_ep_eval["within_prot_epitope_auroc_vhh"] else None,
        "median_within_prot_epitope_auroc_mb": round(float(np.median(multi_ep_eval["within_prot_epitope_auroc_mb"])), 4) if multi_ep_eval["within_prot_epitope_auroc_mb"] else None,
        "multiplicity_spearman_rho": round(float(mult_rho), 3),
        "multiplicity_spearman_p": float(f"{mult_p:.2e}"),
    }

    # Save outputs to /vol/atlas_v3/
    out_dir = "/vol/atlas_v3"
    os.makedirs(out_dir, exist_ok=True)
    with open(f"{out_dir}/surfaceome_epitopes_raw_v3.tsv", "w", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=list(epitope_rows[0].keys()), delimiter="\t")
        w.writeheader()
        w.writerows(epitope_rows)
    if bg_epitope_rows:
        with open(f"{out_dir}/boltzgen_epitope_calibration_v3.tsv", "w", newline="") as fh:
            w = csv.DictWriter(fh, fieldnames=list(bg_epitope_rows[0].keys()), delimiter="\t")
            w.writeheader()
            w.writerows(bg_epitope_rows)

    summary = {
        "n_proteins_tiled": len({r["uniprot_acc"] for r in epitope_rows}),
        "n_epitopes_total": len(epitope_rows),
        "n_epitopes_homomer_buried": sum(1 for r in epitope_rows if "homomer_buried" in r["steric_flags"]),
        "n_epitopes_membrane_occluded": sum(1 for r in epitope_rows if "membrane_occluded" in r["steric_flags"]),
        "n_epitopes_glycan_shielded": sum(1 for r in epitope_rows if "glycan_shielded" in r["steric_flags"]),
        "n_bg_calibration_epitopes": len(bg_epitope_rows),
        "sabdab_multi_epitope_validation": multi_ep_summary,
        "elapsed_s": round(time.time() - t0, 1),
    }
    with open(f"{out_dir}/atlas_v3_raw_summary.json", "w") as fh:
        json.dump(summary, fh, indent=2)
    vol.commit()
    print(f"[v3.0] DONE: {json.dumps(summary, indent=2)}", flush=True)
    return summary
