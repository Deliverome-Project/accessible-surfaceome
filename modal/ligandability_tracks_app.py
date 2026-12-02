"""Modular, versioned structural evidence tracks on Modal for surfaceome ligandability.

Architecture:
  - One shared PDB cache on `surfaceome-ligandability` volume (`/vol/pdbs/<cid>.pdb`),
    populated once from `masif-l1/l1_inputs_v4.json` (ColabFold copies + AFDB downloads).
  - Independent, resumable, versioned per-residue evidence tracks:
      1. `biophysics_v1`     (CPU): pLDDT, SASA/RSA, SSE, 10 A neighborhood chemistry
                                    (hydrophobicity, hydrophobic SASA, charge, polar, aromatic),
                                    3D geometry (CN10, CN14, HSE-up/down, protrusion CX),
                                    fpocket pocket/druggability/volume/alpha-spheres,
                                    accessibility masks (membrane clearance, N-glycan distance/counts,
                                    disulfide distance), and cached MaSIF-site vertex projections.
      2. `pesto_v4_1`        (GPU): LBM-EPFL PeSTo i_v4_1 (5 channels: protein, dna_rna,
                                    ion, ligand, lipid).
      3. `discotope3_v1`     (GPU): DiscoTope-3.0 (ESM-IF1 + 100-XGBoost + GAM calibration,
                                    alphafold mode) conformational antibody epitope propensity.
      4. `sabdab_contacts_v1`(CPU): Full SAbDab (VHH vs Fab vs scFv) exact <=5 A heavy-atom
                                    contacts via SIFTS XML + RCSB mmCIF across L1 human targets.

Usage:
    uv run --with modal modal run modal/ligandability_tracks_app.py::stage_pdbs_driver
    uv run --with modal modal run --detach modal/ligandability_tracks_app.py::biophysics_driver
    uv run --with modal modal run --detach modal/ligandability_tracks_app.py::pesto_driver
    uv run --with modal modal run --detach modal/ligandability_tracks_app.py::discotope_driver
    uv run --with modal modal run --detach modal/ligandability_tracks_app.py::sabdab_driver
"""

from __future__ import annotations

import os
from typing import Any

import modal

app = modal.App("surfaceome-ligandability-tracks")
vol = modal.Volume.from_name("surfaceome-ligandability", create_if_missing=True)
masif_vol = modal.Volume.from_name("masif-l1")


def _harden(img: modal.Image) -> modal.Image:
    if modal.is_local():
        from accessible_surfaceome.trust_store import harden

        return harden(img)
    return img


base_cpu_image = _harden(
    modal.Image.debian_slim(python_version="3.11").pip_install(
        "numpy>=1.26",
        "scipy>=1.12",
        "httpx>=0.27",
    )
)

biophysics_image = _harden(
    modal.Image.micromamba(python_version="3.11")
    .micromamba_install("fpocket", channels=["conda-forge"])
    .pip_install(
        "numpy>=1.26",
        "scipy>=1.12",
        "biotite>=1.0",
    )
)

pesto_image = _harden(
    modal.Image.debian_slim(python_version="3.11")
    .apt_install("git")
    .uv_pip_install("torch==2.5.1")
    .uv_pip_install(
        "numpy>=1.26,<2.2",
        "scipy>=1.12",
        "gemmi>=0.6.5",
        "h5py>=3.10",
    )
    .run_commands(
        "git clone --depth 1 https://github.com/LBM-EPFL/PeSTo.git /opt/PeSTo"
    )
)

discotope_image = _harden(
    modal.Image.debian_slim(python_version="3.11")
    .apt_install("git", "unzip", "curl")
    .uv_pip_install("torch==2.5.1")
    .uv_pip_install(
        "torch_geometric>=2.5",
        "biopython>=1.83",
        "biotite>=1.0",
        "xgboost>=2.1,<3.2",
        "pygam>=0.9",
        "numpy>=1.26,<2.3",
        "pandas>=2.2",
        "joblib>=1.4",
        "scikit-learn>=1.5",
        "requests>=2.31",
        "scipy>=1.12",
    )
    .run_commands(
        "git clone --depth 1 https://github.com/Magnushhoie/DiscoTope-3.0.git /opt/DiscoTope-3.0",
        "cd /opt/DiscoTope-3.0 && unzip -o models.zip && pip install --no-deps .",
        "mkdir -p /root/.cache/torch/hub/checkpoints && curl -fsSL https://dl.fbaipublicfiles.com/fair-esm/models/esm_if1_gvp4_t16_142M_UR50.pt -o /root/.cache/torch/hub/checkpoints/esm_if1_gvp4_t16_142M_UR50.pt",
    )
)

sabdab_image = _harden(
    modal.Image.debian_slim(python_version="3.11").pip_install(
        "numpy>=1.26",
        "scipy>=1.12",
        "biopython>=1.83",
        "httpx>=0.27",
    )
)

UA = "accessible-surfaceome ligandability pipeline (becca@deliverome.org)"


# ---------------------------------------------------------------------------
# 0. Stage proteoform-matched L1 PDBs once onto `surfaceome-ligandability`
# ---------------------------------------------------------------------------


@app.function(
    image=base_cpu_image,
    volumes={"/vol": vol, "/masif_vol": masif_vol},
    timeout=1800,
    cpu=1.0,
    max_containers=24,
)
def stage_pdb_batch(cids: list[str]) -> dict[str, int]:
    import json
    import shutil
    import time
    import urllib.request

    meta = json.load(open("/masif_vol/l1_inputs_v4.json"))["members"]
    os.makedirs("/vol/pdbs", exist_ok=True)
    ok = skip = err = 0
    for cid in cids:
        dst = f"/vol/pdbs/{cid}.pdb"
        if os.path.exists(dst) and os.path.getsize(dst) > 500:
            skip += 1
            continue
        info = meta[cid]
        if info.get("r2_key"):
            src = f"/masif_vol/colabfold/{cid}.pdb"
            if os.path.exists(src):
                shutil.copyfile(src, dst)
                ok += 1
            else:
                err += 1
        else:
            url = info["model_url"]
            fetched = False
            for attempt in range(3):
                try:
                    req = urllib.request.Request(url, headers={"User-Agent": UA})
                    data = urllib.request.urlopen(req, timeout=120).read()
                    if len(data) > 500:
                        with open(dst, "wb") as fh:
                            fh.write(data)
                        fetched = True
                        break
                except Exception:
                    time.sleep(2 * (attempt + 1))
            if fetched:
                ok += 1
            else:
                err += 1
    vol.commit()
    return {"ok": ok, "skip": skip, "err": err}


@app.function(
    image=base_cpu_image,
    volumes={"/vol": vol, "/masif_vol": masif_vol},
    timeout=3600,
)
def stage_pdbs_driver() -> dict[str, int]:
    import json
    import shutil

    shutil.copyfile("/masif_vol/l1_inputs_v4.json", "/vol/l1_inputs_v4.json")
    vol.commit()
    meta = json.load(open("/vol/l1_inputs_v4.json"))["members"]
    cids = sorted(meta.keys())
    chunk = 120
    batches = [cids[i : i + chunk] for i in range(0, len(cids), chunk)]
    tot = {"ok": 0, "skip": 0, "err": 0}
    for res in stage_pdb_batch.map(batches):
        for k in tot:
            tot[k] += res[k]
    print(f"stage_pdbs DONE: {tot}", flush=True)
    return tot


# ---------------------------------------------------------------------------
# 1. Track: biophysics_v1 (deterministic biophysics + 3D geometry + fpocket
#    + accessibility masks + cached MaSIF-site vertex projection)
# ---------------------------------------------------------------------------


@app.function(
    image=biophysics_image,
    volumes={"/vol": vol, "/masif_vol": masif_vol},
    timeout=3600,
    cpu=2.0,
    memory=4096,
    max_containers=40,
)
def run_biophysics_batch(cids: list[str]) -> dict[str, int]:
    import json
    import re
    import shutil
    import subprocess
    import tempfile

    import biotite.structure as struc
    import biotite.structure.io.pdb as b_pdb
    import numpy as np
    from scipy.spatial import cKDTree

    A3 = {
        "ALA": "A", "ARG": "R", "ASN": "N", "ASP": "D", "CYS": "C",
        "GLN": "Q", "GLU": "E", "GLY": "G", "HIS": "H", "ILE": "I",
        "LEU": "L", "LYS": "K", "MET": "M", "PHE": "F", "PRO": "P",
        "SER": "S", "THR": "T", "TRP": "W", "TYR": "Y", "VAL": "V",
        "MSE": "M",
    }
    SASA_MAX = {
        "A": 106.0, "R": 248.0, "N": 157.0, "D": 163.0, "C": 135.0,
        "Q": 198.0, "E": 194.0, "G": 84.0, "H": 184.0, "I": 169.0,
        "L": 164.0, "K": 205.0, "M": 188.0, "F": 197.0, "P": 136.0,
        "S": 130.0, "T": 142.0, "W": 227.0, "Y": 222.0, "V": 142.0,
        "X": 170.0,
    }
    KD = {
        "I": 4.5, "V": 4.2, "L": 3.8, "F": 2.8, "C": 2.5, "M": 1.9,
        "A": 1.8, "G": -0.4, "T": -0.7, "S": -0.8, "W": -0.9, "Y": -1.3,
        "P": -1.6, "H": -3.2, "E": -3.5, "Q": -3.5, "D": -3.5, "N": -3.5,
        "K": -3.9, "R": -4.5, "X": 0.0,
    }
    HYDRO_SET = set("AVILMFYWC")
    POLAR_SET = set("STNQHDEKR")
    AROM_SET = set("FYWH")
    CHARGE = {"K": 1.0, "R": 1.0, "H": 0.2, "D": -1.0, "E": -1.0}
    TOPO_MAP = {"O": 1, "I": 2, "M": 3, "S": 4, "B": 3}  # 0=unknown
    SSE_MAP = {"a": 1, "b": 2, "c": 0}  # 1=helix, 2=sheet, 0=coil

    meta = json.load(open("/vol/l1_inputs_v4.json"))["members"]
    out_dir = "/vol/tracks/biophysics_v1"
    os.makedirs(out_dir, exist_ok=True)

    ok = skip = err = 0
    for cid in cids:
        out_path = f"{out_dir}/{cid}.npz"
        if os.path.exists(out_path):
            skip += 1
            continue
        pdb_path = f"/vol/pdbs/{cid}.pdb"
        if not os.path.exists(pdb_path):
            err += 1
            continue
        try:
            pf = b_pdb.PDBFile.read(pdb_path)
            atoms = pf.get_structure(model=1, extra_fields=["b_factor"])
            atoms = atoms[struc.filter_amino_acids(atoms)]
            # Keep first chain if multiple
            chains = struc.get_chains(atoms)
            if len(chains) == 0:
                err += 1
                continue
            atoms = atoms[atoms.chain_id == chains[0]]
            # Strip hydrogens
            atoms = atoms[atoms.element != "H"]

            res_starts = struc.get_residue_starts(atoms)
            n_res = len(res_starts)
            res_ids = atoms.res_id[res_starts].astype(np.int32)
            res_names = atoms.res_name[res_starts]
            aa_list = [A3.get(str(r).upper(), "X") for r in res_names]
            seq_str = "".join(aa_list)

            # Atom-level SASA -> per-residue SASA & RSA
            atom_sasa = struc.sasa(atoms, probe_radius=1.4, point_number=200)
            atom_sasa = np.nan_to_num(atom_sasa, nan=0.0)
            res_sasa = np.zeros(n_res, dtype=np.float32)
            for i in range(n_res):
                s = res_starts[i]
                e = res_starts[i + 1] if i + 1 < n_res else len(atoms)
                res_sasa[i] = float(atom_sasa[s:e].sum())
            res_rsa = np.array(
                [min(1.5, res_sasa[i] / SASA_MAX.get(aa_list[i], 170.0)) for i in range(n_res)],
                dtype=np.float32,
            )

            # Secondary structure (P-SEA via biotite: 'a', 'b', 'c')
            try:
                sse_raw = struc.annotate_sse(atoms)
                sse = np.array([SSE_MAP.get(str(x), 0) for x in sse_raw], dtype=np.int8)
                if len(sse) != n_res:
                    sse = np.zeros(n_res, dtype=np.int8)
            except Exception:
                sse = np.zeros(n_res, dtype=np.int8)

            # Per-residue CA, CB (or virtual CB), N, C, SG, pLDDT
            ca_xyz = np.full((n_res, 3), np.nan, dtype=np.float32)
            cb_xyz = np.full((n_res, 3), np.nan, dtype=np.float32)
            sg_list = []
            sg_idx = []
            plddt = np.zeros(n_res, dtype=np.float32)
            res_to_idx = {int(r): i for i, r in enumerate(res_ids)}

            for i in range(n_res):
                s = res_starts[i]
                e = res_starts[i + 1] if i + 1 < n_res else len(atoms)
                sub = atoms[s:e]
                ca_m = sub.atom_name == "CA"
                if ca_m.any():
                    ca_xyz[i] = sub.coord[ca_m][0]
                    plddt[i] = float(sub.b_factor[ca_m][0])
                else:
                    ca_xyz[i] = sub.coord.mean(0)
                    plddt[i] = float(sub.b_factor.mean())
                cb_m = sub.atom_name == "CB"
                if cb_m.any():
                    cb_xyz[i] = sub.coord[cb_m][0]
                else:
                    # Virtual CB from N, CA, C if Glycine
                    n_m = sub.atom_name == "N"
                    c_m = sub.atom_name == "C"
                    if ca_m.any() and n_m.any() and c_m.any():
                        v1 = sub.coord[n_m][0] - ca_xyz[i]
                        v2 = sub.coord[c_m][0] - ca_xyz[i]
                        bis = -(v1 / (np.linalg.norm(v1) + 1e-6) + v2 / (np.linalg.norm(v2) + 1e-6))
                        bn = np.linalg.norm(bis)
                        if bn > 1e-6:
                            cb_xyz[i] = ca_xyz[i] + 1.52 * (bis / bn)
                        else:
                            cb_xyz[i] = ca_xyz[i]
                    else:
                        cb_xyz[i] = ca_xyz[i]
                if aa_list[i] == "C":
                    sg_m = sub.atom_name == "SG"
                    if sg_m.any():
                        sg_list.append(sub.coord[sg_m][0])
                        sg_idx.append(i)

            # Heavy-atom tree for Pintar protrusion index CX (10 A sphere)
            all_xyz = atoms.coord.astype(np.float32)
            atom_tree = cKDTree(all_xyz)
            # Atomic volume ~ 20.1 A^3; sphere r=10 A -> V_sphere = 4188.79 A^3
            atom_counts_10 = np.array(
                [len(x) for x in atom_tree.query_ball_point(ca_xyz, 10.0)], dtype=np.float32
            )
            v_int = atom_counts_10 * 20.1
            v_ext = np.maximum(0.0, 4188.79 - v_int)
            protrusion_cx = (v_ext / np.maximum(v_int, 20.1)).astype(np.float32)

            # CA tree for neighborhood chemistry, HSE, coordination number
            ca_tree = cKDTree(ca_xyz)
            nb10_list = ca_tree.query_ball_point(ca_xyz, 10.0)
            nb14_list = ca_tree.query_ball_point(ca_xyz, 14.0)

            cn_10 = np.array([len(x) - 1 for x in nb10_list], dtype=np.float32)
            cn_14 = np.array([len(x) - 1 for x in nb14_list], dtype=np.float32)

            kd_arr = np.array([KD.get(a, 0.0) for a in aa_list], dtype=np.float32)
            hydro_mask = np.array([1.0 if a in HYDRO_SET else 0.0 for a in aa_list], dtype=np.float32)
            polar_mask = np.array([1.0 if a in POLAR_SET else 0.0 for a in aa_list], dtype=np.float32)
            arom_mask = np.array([1.0 if a in AROM_SET else 0.0 for a in aa_list], dtype=np.float32)
            charge_arr = np.array([CHARGE.get(a, 0.0) for a in aa_list], dtype=np.float32)

            hse_up = np.zeros(n_res, dtype=np.float32)
            hse_down = np.zeros(n_res, dtype=np.float32)
            plddt_nb10 = np.zeros(n_res, dtype=np.float32)
            hydro_kd_nb10 = np.zeros(n_res, dtype=np.float32)
            hydro_sasa_nb10 = np.zeros(n_res, dtype=np.float32)
            total_sasa_nb10 = np.zeros(n_res, dtype=np.float32)
            polar_frac_nb10 = np.zeros(n_res, dtype=np.float32)
            arom_frac_nb10 = np.zeros(n_res, dtype=np.float32)
            charge_nb10 = np.zeros(n_res, dtype=np.float32)
            abs_charge_nb10 = np.zeros(n_res, dtype=np.float32)

            for i in range(n_res):
                nb10 = np.array(nb10_list[i], dtype=np.int32)
                plddt_nb10[i] = float(plddt[nb10].mean())
                w = res_sasa[nb10]
                wsum = float(w.sum())
                total_sasa_nb10[i] = wsum
                hydro_sasa_nb10[i] = float((w * hydro_mask[nb10]).sum())
                if wsum > 1e-3:
                    hydro_kd_nb10[i] = float((w * kd_arr[nb10]).sum() / wsum)
                    polar_frac_nb10[i] = float((w * polar_mask[nb10]).sum() / wsum)
                    arom_frac_nb10[i] = float((w * arom_mask[nb10]).sum() / wsum)
                    charge_nb10[i] = float((w * charge_arr[nb10]).sum() / wsum)
                    abs_charge_nb10[i] = float((w * np.abs(charge_arr[nb10])).sum() / wsum)
                # HSE at 13 A using CA->CB vector
                vec = cb_xyz[i] - ca_xyz[i]
                vn = float(np.linalg.norm(vec))
                nb14 = [j for j in nb14_list[i] if j != i]
                if vn > 1e-4 and nb14:
                    u = vec / vn
                    diffs = ca_xyz[nb14] - ca_xyz[i]
                    dots = diffs @ u
                    hse_up[i] = float((dots >= 0).sum())
                    hse_down[i] = float((dots < 0).sum())
                else:
                    hse_up[i] = 0.5 * len(nb14)
                    hse_down[i] = 0.5 * len(nb14)

            # DeepTMHMM v1 topology mapped with residue_offset
            info = meta[cid]
            prt = info.get("prt") or ""
            off = int(info.get("residue_offset") or 0)
            topo = np.zeros(n_res, dtype=np.int8)
            for i, rid in enumerate(res_ids):
                op = int(rid) - off
                if 1 <= op <= len(prt):
                    topo[i] = TOPO_MAP.get(prt[op - 1], 0)

            # Membrane clearance: 3D distance from each residue to nearest M/B residue
            tm_mask = topo == 3
            if tm_mask.any():
                tm_tree = cKDTree(ca_xyz[tm_mask])
                membrane_clearance = tm_tree.query(ca_xyz)[0].astype(np.float32)
            else:
                membrane_clearance = np.full(n_res, np.nan, dtype=np.float32)

            # Extracellular N-glycosylation sequons N-X-[S/T] (X != P)
            # Check in sequence along consecutive residue IDs
            nglycan_idx = []
            for i in range(n_res - 2):
                if (
                    aa_list[i] == "N"
                    and aa_list[i + 1] != "P"
                    and aa_list[i + 2] in ("S", "T")
                    and (res_ids[i + 1] == res_ids[i] + 1)
                    and (res_ids[i + 2] == res_ids[i] + 2)
                    and topo[i] == 1  # extracellular sequon
                ):
                    nglycan_idx.append(i)
            if nglycan_idx:
                gly_tree = cKDTree(ca_xyz[nglycan_idx])
                nearest_nglycan = gly_tree.query(ca_xyz)[0].astype(np.float32)
                nglycans_12 = np.array(
                    [len(x) for x in gly_tree.query_ball_point(ca_xyz, 12.0)], dtype=np.int16
                )
                nglycans_18 = np.array(
                    [len(x) for x in gly_tree.query_ball_point(ca_xyz, 18.0)], dtype=np.int16
                )
            else:
                nearest_nglycan = np.full(n_res, 999.0, dtype=np.float32)
                nglycans_12 = np.zeros(n_res, dtype=np.int16)
                nglycans_18 = np.zeros(n_res, dtype=np.int16)

            # Disulfide bridges (SG-SG < 2.5 A)
            disulf_res = set()
            if len(sg_list) >= 2:
                sg_arr = np.asarray(sg_list, dtype=np.float32)
                sg_tree = cKDTree(sg_arr)
                for a, b in sg_tree.query_pairs(2.5):
                    disulf_res.add(sg_idx[a])
                    disulf_res.add(sg_idx[b])
            if disulf_res:
                ds_tree = cKDTree(ca_xyz[sorted(disulf_res)])
                nearest_disulfide = ds_tree.query(ca_xyz)[0].astype(np.float32)
            else:
                nearest_disulfide = np.full(n_res, 999.0, dtype=np.float32)

            # fpocket pocket / cleft detection
            fp_score = np.zeros(n_res, dtype=np.float32)
            fp_drug = np.zeros(n_res, dtype=np.float32)
            fp_vol = np.zeros(n_res, dtype=np.float32)
            fp_alpha = np.zeros(n_res, dtype=np.float32)
            with tempfile.TemporaryDirectory() as td:
                tmp_pdb = os.path.join(td, "prot.pdb")
                shutil.copyfile(pdb_path, tmp_pdb)
                p = subprocess.run(
                    ["fpocket", "-f", tmp_pdb],
                    cwd=td,
                    capture_output=True,
                    text=True,
                    timeout=180,
                )
                out_fp = os.path.join(td, "prot_out")
                info_txt = os.path.join(out_fp, "prot_info.txt")
                pockets_dir = os.path.join(out_fp, "pockets")
                if p.returncode == 0 and os.path.exists(info_txt) and os.path.isdir(pockets_dir):
                    # Parse pocket scores/druggability/volume
                    pstats: dict[int, tuple[float, float, float, float]] = {}
                    cur_id = None
                    sc = dr = vl = al = 0.0
                    for ln in open(info_txt):
                        m = re.match(r"Pocket\s+(\d+)\s*:", ln)
                        if m:
                            if cur_id is not None:
                                pstats[cur_id] = (sc, dr, vl, al)
                            cur_id = int(m.group(1))
                            sc = dr = vl = al = 0.0
                        elif cur_id is not None:
                            if "Druggability Score" in ln:
                                dr = float(ln.split(":")[-1].strip())
                            elif "Score :" in ln or "\tScore" in ln:
                                try:
                                    sc = float(ln.split(":")[-1].strip())
                                except ValueError:
                                    pass
                            elif "Number of Alpha Spheres" in ln:
                                al = float(ln.split(":")[-1].strip())
                            elif "Volume" in ln and "Total" not in ln and "Apolar" not in ln and "Polar" not in ln:
                                try:
                                    vl = float(ln.split(":")[-1].strip())
                                except ValueError:
                                    pass
                    if cur_id is not None:
                        pstats[cur_id] = (sc, dr, vl, al)
                    # Map pocket residue contacts from pocketN_atm.pdb
                    for pid, (sc, dr, vl, al) in pstats.items():
                        ppdb = os.path.join(pockets_dir, f"pocket{pid}_atm.pdb")
                        if not os.path.exists(ppdb):
                            continue
                        touched = set()
                        for ln in open(ppdb):
                            if ln.startswith("ATOM"):
                                try:
                                    rid = int(ln[22:26])
                                    if rid in res_to_idx:
                                        touched.add(res_to_idx[rid])
                                except ValueError:
                                    pass
                        for idx in touched:
                            if sc > fp_score[idx]:
                                fp_score[idx] = sc
                            if dr > fp_drug[idx]:
                                fp_drug[idx] = dr
                            if vl > fp_vol[idx]:
                                fp_vol[idx] = vl
                            if al > fp_alpha[idx]:
                                fp_alpha[idx] = al

            # Cached MaSIF-site per-residue projection from `/masif_vol/verts/`
            masif_max = np.full(n_res, np.nan, dtype=np.float32)
            masif_mean = np.full(n_res, np.nan, dtype=np.float32)
            masif_n_verts = np.zeros(n_res, dtype=np.int16)
            ms_file = f"/masif_vol/verts/{cid}.s.npy"
            mr_file = f"/masif_vol/verts/{cid}.r.npy"
            if os.path.exists(ms_file) and os.path.exists(mr_file):
                ms = np.load(ms_file)
                mr = np.load(mr_file)
                buckets: dict[int, list[float]] = {}
                for r_val, s_val in zip(mr, ms):
                    idx = res_to_idx.get(int(r_val))
                    if idx is not None:
                        buckets.setdefault(idx, []).append(float(s_val))
                for idx, vals in buckets.items():
                    masif_max[idx] = max(vals)
                    masif_mean[idx] = sum(vals) / len(vals)
                    masif_n_verts[idx] = len(vals)

            np.savez_compressed(
                out_path,
                res_id=res_ids,
                residue_offset=np.int32(off),
                seq=np.array(seq_str),
                topo=topo,
                ca_xyz=ca_xyz,
                plddt=plddt,
                plddt_nb10=plddt_nb10,
                sasa=res_sasa,
                rsa=res_rsa,
                sse=sse,
                cn_10=cn_10,
                cn_14=cn_14,
                hse_up=hse_up,
                hse_down=hse_down,
                protrusion_cx=protrusion_cx,
                hydro_kd_nb10=hydro_kd_nb10,
                hydro_sasa_nb10=hydro_sasa_nb10,
                total_sasa_nb10=total_sasa_nb10,
                polar_frac_nb10=polar_frac_nb10,
                arom_frac_nb10=arom_frac_nb10,
                charge_nb10=charge_nb10,
                abs_charge_nb10=abs_charge_nb10,
                membrane_clearance=membrane_clearance,
                nearest_nglycan=nearest_nglycan,
                nglycans_12=nglycans_12,
                nglycans_18=nglycans_18,
                nearest_disulfide=nearest_disulfide,
                fpocket_score=fp_score,
                fpocket_drug=fp_drug,
                fpocket_vol=fp_vol,
                fpocket_alpha=fp_alpha,
                masif_max=masif_max,
                masif_mean=masif_mean,
                masif_n_verts=masif_n_verts,
            )
            ok += 1
        except Exception as exc:
            print(f"[biophysics] ERR {cid}: {exc}", flush=True)
            err += 1
    vol.commit()
    return {"ok": ok, "skip": skip, "err": err}


@app.function(
    image=base_cpu_image,
    volumes={"/vol": vol},
    timeout=3600,
)
def biophysics_driver() -> dict[str, int]:
    import json

    meta = json.load(open("/vol/l1_inputs_v4.json"))["members"]
    done = (
        {f[:-4] for f in os.listdir("/vol/tracks/biophysics_v1") if f.endswith(".npz")}
        if os.path.isdir("/vol/tracks/biophysics_v1")
        else set()
    )
    todo = [c for c in sorted(meta) if c not in done]
    print(f"biophysics_v1: {len(done)} done, {len(todo)} todo", flush=True)
    batches = [todo[i : i + 70] for i in range(0, len(todo), 70)]
    tot = {"ok": 0, "skip": 0, "err": 0}
    for res in run_biophysics_batch.map(batches):
        for k in tot:
            tot[k] += res[k]
        print(f"  progress: {tot}", flush=True)
    print(f"biophysics_v1 DONE: {tot}", flush=True)
    return tot


# ---------------------------------------------------------------------------
# 2. Track: pesto_v4_1 (GPU L4 — 5 interface channels)
# ---------------------------------------------------------------------------


@app.function(
    image=pesto_image,
    volumes={"/vol": vol},
    gpu="A10G",
    timeout=3600,
    memory=24576,
    max_containers=20,
    retries=2,
)
def run_pesto_batch(cids: list[str]) -> dict[str, int]:
    import sys

    import numpy as np
    import torch as pt

    if not pt.cuda.is_available():
        modal.experimental.stop_fetching_inputs()
        raise RuntimeError("CUDA unavailable on T4 container; evicting")
    try:
        _ = pt.zeros(1, device="cuda")
    except Exception as exc:
        modal.experimental.stop_fetching_inputs()
        raise RuntimeError(f"Broken CUDA device on T4 container: {exc}") from exc

    # PeSTo's 2021 src/structure.py uses deprecated NumPy aliases (np.object, etc.)
    for _alias, _builtin in [("object", object), ("bool", bool), ("int", int), ("float", float)]:
        if not hasattr(np, _alias):
            setattr(np, _alias, _builtin)

    sys.path.insert(0, "/opt/PeSTo")
    save_path = "/opt/PeSTo/model/save/i_v4_1_2021-09-07_11-21"
    sys.path.insert(0, save_path)

    from config import config_model
    from model import Model
    from src.data_encoding import encode_features, encode_structure, extract_topology
    from src.dataset import StructuresDataset, collate_batch_features
    from src.structure import concatenate_chains

    device = pt.device("cuda" if pt.cuda.is_available() else "cpu")
    model = Model(config_model)
    model.load_state_dict(
        pt.load(os.path.join(save_path, "model_ckpt.pt"), map_location="cpu", weights_only=False)
    )
    model = model.eval().to(device)

    out_dir = "/vol/tracks/pesto_v4_1"
    os.makedirs(out_dir, exist_ok=True)
    ok = skip = err = 0

    with pt.no_grad():
        for cid in cids:
            out_path = f"{out_dir}/{cid}.npz"
            if os.path.exists(out_path):
                skip += 1
                continue
            pdb_path = f"/vol/pdbs/{cid}.pdb"
            if not os.path.exists(pdb_path):
                err += 1
                continue
            try:
                subunits, _ = StructuresDataset([pdb_path], with_preprocessing=True)[0]
                if subunits is None:
                    err += 1
                    continue
                structure = concatenate_chains(subunits)

                X, M = encode_structure(structure)
                q = encode_features(structure)[0]
                ids_topk, _, _, _, _ = extract_topology(X, 64)
                Xb, ids_b, qb, Mb = collate_batch_features([[X, ids_topk, q, M]])

                try:
                    z = model(
                        Xb.to(device),
                        ids_b.to(device),
                        qb.to(device),
                        Mb.float().to(device),
                    )
                    probs = pt.sigmoid(z).cpu().numpy()  # (n_res_or_atoms, 5)
                except pt.cuda.OutOfMemoryError:
                    pt.cuda.empty_cache()
                    model_cpu = model.to("cpu")
                    z = model_cpu(Xb, ids_b, qb, Mb.float())
                    probs = pt.sigmoid(z).numpy()
                    model.to(device)

                # Map probs to unique PDB residue IDs
                names = structure["name"]
                elements = structure["element"]
                het_flags = structure["het_flag"]
                resids = structure["resid"]
                m_ca = (names == "CA") & (elements == "C") & (het_flags == "A")
                ca_resids = resids[m_ca]

                if probs.shape[0] == len(ca_resids):
                    out_resids = ca_resids.astype(np.int32)
                    out_probs = probs.astype(np.float32)
                elif probs.shape[0] == len(np.unique(resids)):
                    # Preserve order of appearance
                    _, first_idx = np.unique(resids, return_index=True)
                    order = np.sort(first_idx)
                    out_resids = resids[order].astype(np.int32)
                    out_probs = probs.astype(np.float32)
                else:
                    # Atom-level -> max per residue
                    _, first_idx = np.unique(resids, return_index=True)
                    order = np.sort(first_idx)
                    out_resids = resids[order].astype(np.int32)
                    out_probs = np.zeros((len(out_resids), probs.shape[1]), dtype=np.float32)
                    for k, rid in enumerate(out_resids):
                        out_probs[k] = probs[resids == rid].max(axis=0)

                np.savez_compressed(
                    out_path,
                    res_id=out_resids,
                    protein=out_probs[:, 0],
                    dna_rna=out_probs[:, 1],
                    ion=out_probs[:, 2],
                    ligand=out_probs[:, 3],
                    lipid=out_probs[:, 4],
                )
                ok += 1
                if ok % 25 == 0:
                    vol.commit()
            except Exception as exc:
                print(f"[pesto] ERR {cid}: {exc}", flush=True)
                err += 1
    vol.commit()
    return {"ok": ok, "skip": skip, "err": err}


@app.function(
    image=base_cpu_image,
    volumes={"/vol": vol},
    timeout=3600,
)
def pesto_driver() -> dict[str, int]:
    import json

    meta = json.load(open("/vol/l1_inputs_v4.json"))["members"]
    done = (
        {f[:-4] for f in os.listdir("/vol/tracks/pesto_v4_1") if f.endswith(".npz")}
        if os.path.isdir("/vol/tracks/pesto_v4_1")
        else set()
    )
    todo = [c for c in sorted(meta) if c not in done]
    print(f"pesto_v4_1: {len(done)} done, {len(todo)} todo", flush=True)
    batches = [todo[i : i + 250] for i in range(0, len(todo), 250)]
    tot = {"ok": 0, "skip": 0, "err": 0}
    for res in run_pesto_batch.map(batches):
        for k in tot:
            tot[k] += res[k]
        print(f"  progress: {tot}", flush=True)
    print(f"pesto_v4_1 DONE: {tot}", flush=True)
    return tot


# ---------------------------------------------------------------------------
# 3. Track: discotope3_v1 (GPU L4 — ESM-IF1 + 100 XGBoost + GAM calibration)
# ---------------------------------------------------------------------------


@app.function(
    image=discotope_image,
    volumes={"/vol": vol},
    gpu="A10G",
    timeout=3600,
    memory=24576,
    max_containers=14,
    retries=2,
)
def run_discotope_batch(cids: list[str]) -> dict[str, int]:
    import logging
    import sys
    import tempfile

    import numpy as np
    import pandas as pd
    import torch as pt

    if not pt.cuda.is_available():
        modal.experimental.stop_fetching_inputs()
        raise RuntimeError("CUDA unavailable on A10G container; evicting")
    try:
        _ = pt.zeros(1, device="cuda")
    except Exception as exc:
        modal.experimental.stop_fetching_inputs()
        raise RuntimeError(f"Broken CUDA device on A10G container: {exc}") from exc

    sys.path.insert(0, "/opt/DiscoTope-3.0")
    import discotope3.main as dt_main
    from discotope3.main import (
        load_gam_model,
        load_models,
        predict_and_save,
        save_clean_pdb_single_chains,
    )
    from discotope3.make_dataset import Discotope_Dataset_web

    dt_main.log = logging.getLogger("discotope3")

    models_dir = "/opt/DiscoTope-3.0/models"
    models = load_models(models_dir, num_models=100)
    gam_len = load_gam_model(f"{models_dir}/gam_len_to_mean.pkl")
    gam_std = load_gam_model(f"{models_dir}/gam_surface_to_std.pkl")

    out_dir = "/vol/tracks/discotope3_v1"
    os.makedirs(out_dir, exist_ok=True)
    ok = skip = err = 0

    # Filter already done
    todo = [c for c in cids if not os.path.exists(f"{out_dir}/{c}.npz")]
    skip = len(cids) - len(todo)
    if not todo:
        return {"ok": 0, "skip": skip, "err": 0}

    # Process in mini-batches of 25 so ESM-IF1 is loaded rarely & failures stay isolated
    for b_start in range(0, len(todo), 25):
        sub = todo[b_start : b_start + 25]
        with tempfile.TemporaryDirectory() as td:
            chains_dir = os.path.join(td, "chains")
            pred_dir = os.path.join(td, "preds")
            os.makedirs(chains_dir, exist_ok=True)
            os.makedirs(pred_dir, exist_ok=True)
            cid_to_chain_file: dict[str, str] = {}
            for cid in sub:
                pdb_path = f"/vol/pdbs/{cid}.pdb"
                if not os.path.exists(pdb_path):
                    err += 1
                    continue
                try:
                    save_clean_pdb_single_chains(
                        pdb_path, cid, 0, chains_dir, save_full_complex=False
                    )
                    # Find extracted chain file(s)
                    matches = sorted(
                        f for f in os.listdir(chains_dir) if f.startswith(f"{cid}_") and f.endswith(".pdb")
                    )
                    if matches:
                        # Keep first chain only
                        for extra in matches[1:]:
                            os.remove(os.path.join(chains_dir, extra))
                        cid_to_chain_file[cid] = matches[0][:-4]
                except Exception as exc:
                    print(f"[discotope] prep ERR {cid}: {exc}", flush=True)
                    err += 1

            if not cid_to_chain_file:
                continue

            try:
                ds = Discotope_Dataset_web(
                    chains_dir,
                    structure_type="alphafold",
                    check_existing_embeddings=False,
                    save_embeddings=False,
                    cpu_only=False,
                    max_gpu_pdb_length=1800,
                    verbose=0,
                )
                predict_and_save(
                    models,
                    ds,
                    chains_dir,
                    out_dir=pred_dir,
                    gam_len_to_mean=gam_len,
                    gam_surface_to_std=gam_std,
                    calibrated_score_epi_threshold=0.90,
                    no_calibrated_normalization=False,
                    verbose=0,
                )
                for cid, stem in cid_to_chain_file.items():
                    csv_path = os.path.join(pred_dir, f"{stem}_discotope3.csv")
                    if not os.path.exists(csv_path):
                        err += 1
                        continue
                    df = pd.read_csv(csv_path)
                    # Columns: pdb, chain, res_id, residue, pLDDTs, rsa, length, DiscoTope-3.0_score, epitope
                    res_id = df["res_id"].astype(int).to_numpy(dtype=np.int32)
                    score_col = [c for c in df.columns if "discotope" in c.lower()][0]
                    cal_score = df[score_col].to_numpy(dtype=np.float32)
                    dt_rsa = df["rsa"].to_numpy(dtype=np.float32) if "rsa" in df.columns else np.full(len(res_id), np.nan, dtype=np.float32)
                    np.savez_compressed(
                        f"{out_dir}/{cid}.npz",
                        res_id=res_id,
                        discotope_score=cal_score,
                        discotope_rsa=dt_rsa,
                    )
                    ok += 1
            except Exception as exc:
                print(f"[discotope] batch ERR ({len(sub)} pdbs): {exc}", flush=True)
                err += len(cid_to_chain_file)
        vol.commit()
    return {"ok": ok, "skip": skip, "err": err}


@app.function(
    image=base_cpu_image,
    volumes={"/vol": vol},
    timeout=3600,
)
def discotope_driver() -> dict[str, int]:
    import json

    meta = json.load(open("/vol/l1_inputs_v4.json"))["members"]
    done = (
        {f[:-4] for f in os.listdir("/vol/tracks/discotope3_v1") if f.endswith(".npz")}
        if os.path.isdir("/vol/tracks/discotope3_v1")
        else set()
    )
    todo = [c for c in sorted(meta) if c not in done]
    print(f"discotope3_v1: {len(done)} done, {len(todo)} todo", flush=True)
    batches = [todo[i : i + 200] for i in range(0, len(todo), 200)]
    tot = {"ok": 0, "skip": 0, "err": 0}
    for res in run_discotope_batch.map(batches):
        for k in tot:
            tot[k] += res[k]
        print(f"  progress: {tot}", flush=True)
    print(f"discotope3_v1 DONE: {tot}", flush=True)
    return tot


# ---------------------------------------------------------------------------
# 4. Track: sabdab_contacts_v1 (CPU — ALL SAbDab VHH vs Fab vs scFv complexes
#    targeting L1 human proteins, mapped via SIFTS XML + RCSB mmCIF)
# ---------------------------------------------------------------------------


@app.function(
    image=sabdab_image,
    volumes={"/vol": vol},
    timeout=3600,
    cpu=2.0,
    memory=4096,
    max_containers=20,
)
def run_sabdab_pdb_batch(pdb_tasks: list[dict[str, Any]]) -> list[dict[str, Any]]:
    import gzip
    import io
    import time
    import xml.etree.ElementTree as ET

    import httpx
    import numpy as np
    from Bio.PDB.MMCIF2Dict import MMCIF2Dict
    from scipy.spatial import cKDTree

    client = httpx.Client(
        timeout=90,
        follow_redirects=True,
        headers={"User-Agent": UA},
    )

    def fetch(url: str) -> bytes | None:
        for attempt in range(3):
            try:
                r = client.get(url)
                if r.status_code == 200:
                    return r.content
                if r.status_code == 404:
                    return None
            except Exception:
                pass
            time.sleep(1.5 * (attempt + 1))
        return None

    results: list[dict[str, Any]] = []
    for task in pdb_tasks:
        pdb_id = task["pdb_id"].lower()
        entries = task["entries"]  # list of {uniprot_acc, target_chain, ab_chains, modality, sabdab_id, cdr_h3, resolution, compound}
        xml_gz = fetch(f"https://ftp.ebi.ac.uk/pub/databases/msd/sifts/xml/{pdb_id}.xml.gz")
        cif_gz = fetch(f"https://files.rcsb.org/download/{pdb_id.upper()}.cif.gz")
        if not xml_gz or not cif_gz:
            for e in entries:
                results.append({**e, "pdb_id": pdb_id, "status": "fetch_failed", "contacts": []})
            continue
        try:
            root = ET.fromstring(gzip.decompress(xml_gz))
            # Build mapping: acc -> {(chain, pdb_resnum): uniprot_pos}
            acc_set = {e["uniprot_acc"] for e in entries}
            sifts_map: dict[str, dict[tuple[str, str], int]] = {a: {} for a in acc_set}
            for residue in root.findall(".//{*}residue"):
                refs = residue.findall("{*}crossRefDb")
                pdb_refs = [r for r in refs if r.get("dbSource") == "PDB"]
                if len(pdb_refs) != 1:
                    continue
                p_ch = pdb_refs[0].get("dbChainId", "")
                p_num = pdb_refs[0].get("dbResNum", "")
                for r in refs:
                    if r.get("dbSource") == "UniProt" and r.get("dbAccessionId") in acc_set:
                        try:
                            sifts_map[r.get("dbAccessionId")][(p_ch, p_num)] = int(r.attrib["dbResNum"])
                        except (KeyError, ValueError):
                            pass

            cif_text = gzip.decompress(cif_gz).decode("utf-8", "replace")
            cif = MMCIF2Dict(io.StringIO(cif_text))
            models = cif["_atom_site.pdbx_PDB_model_num"]
            first_model = models[0]
            chains = cif["_atom_site.auth_asym_id"]
            elems = cif["_atom_site.type_symbol"]
            groups = cif["_atom_site.group_PDB"]
            occs = cif["_atom_site.occupancy"]
            xs = cif["_atom_site.Cartn_x"]
            ys = cif["_atom_site.Cartn_y"]
            zs = cif["_atom_site.Cartn_z"]
            seq_ids = cif["_atom_site.auth_seq_id"]
            ins_codes = cif.get("_atom_site.pdbx_PDB_ins_code", ["?"] * len(chains))

            needed_chains = set()
            for e in entries:
                needed_chains.add(e["target_chain"])
                needed_chains.update(e["ab_chains"])

            chain_xyz: dict[str, list[tuple[float, float, float]]] = {c: [] for c in needed_chains}
            chain_res: dict[str, list[str]] = {c: [] for c in needed_chains}
            for i in range(len(chains)):
                c = chains[i]
                if c not in needed_chains:
                    continue
                if models[i] != first_model or groups[i] != "ATOM":
                    continue
                if elems[i] in ("H", "D"):
                    continue
                try:
                    if float(occs[i]) <= 0.0:
                        continue
                    xyz = (float(xs[i]), float(ys[i]), float(zs[i]))
                except ValueError:
                    continue
                ins = ins_codes[i]
                rnum = seq_ids[i] + (ins if ins not in ("?", ".") else "")
                chain_xyz[c].append(xyz)
                chain_res[c].append(rnum)

            for e in entries:
                tc = e["target_chain"]
                ab_pts = [pt for c in e["ab_chains"] for pt in chain_xyz.get(c, [])]
                t_pts = chain_xyz.get(tc, [])
                if not ab_pts or not t_pts:
                    results.append({**e, "pdb_id": pdb_id, "status": "empty_chains", "contacts": []})
                    continue
                tree = cKDTree(np.asarray(ab_pts, dtype=np.float32))
                dists, _ = tree.query(np.asarray(t_pts, dtype=np.float32), distance_upper_bound=5.0)
                mp = sifts_map.get(e["uniprot_acc"], {})
                hit = set()
                t_res = chain_res[tc]
                for idx, d in enumerate(dists):
                    if d <= 5.0:
                        up = mp.get((tc, t_res[idx]))
                        if up is not None:
                            hit.add(up)
                results.append(
                    {
                        **e,
                        "pdb_id": pdb_id,
                        "status": "ok" if hit else "no_mapped_contacts",
                        "contacts": sorted(hit),
                    }
                )
        except Exception as exc:
            for e in entries:
                results.append({**e, "pdb_id": pdb_id, "status": f"err:{str(exc)[:80]}", "contacts": []})
    client.close()
    return results


@app.function(
    image=base_cpu_image,
    volumes={"/vol": vol},
    timeout=3600,
)
def sabdab_driver() -> dict[str, int]:
    import json

    tasks = json.load(open("/vol/sabdab_l1_tasks.json"))
    print(f"sabdab_contacts_v1: {len(tasks)} unique PDBs", flush=True)
    batches = [tasks[i : i + 30] for i in range(0, len(tasks), 30)]
    all_res = []
    for batch_out in run_sabdab_pdb_batch.map(batches):
        all_res.extend(batch_out)
    os.makedirs("/vol/tracks/sabdab_contacts_v1", exist_ok=True)
    with open("/vol/tracks/sabdab_contacts_v1/all_contacts.json", "w") as fh:
        json.dump(all_res, fh)
    vol.commit()
    ok = sum(1 for r in all_res if r["status"] == "ok")
    print(f"sabdab_contacts_v1 DONE: {ok}/{len(all_res)} complexes with mapped contacts", flush=True)
    return {"total": len(all_res), "ok": ok}


# ---------------------------------------------------------------------------
# 5. Full-Surfaceome Expansion Drivers (reads /vol/full_surfaceome_inputs_v1.json)
#    Reuses existing L1 PDBs + PeSTo + DiscoTope-3.0 + unchanged biophysics tracks.
# ---------------------------------------------------------------------------


@app.function(
    image=base_cpu_image,
    volumes={"/vol": vol},
    timeout=1800,
    cpu=1.0,
    max_containers=24,
)
def stage_surfaceome_pdb_batch(items: list[dict[str, str]]) -> dict[str, int]:
    import json
    import time
    import urllib.request

    os.makedirs("/vol/pdbs", exist_ok=True)
    ok = skip = err = api_fallback = 0
    for it in items:
        pdb_key = it["pdb_key"]
        acc = it["uniprot_acc"]
        dst = f"/vol/pdbs/{pdb_key}.pdb"
        if os.path.exists(dst) and os.path.getsize(dst) > 500:
            skip += 1
            continue

        urls = [
            it.get("model_url") or f"https://alphafold.ebi.ac.uk/files/AF-{acc}-F1-model_v6.pdb",
            f"https://alphafold.ebi.ac.uk/files/AF-{acc}-F1-model_v4.pdb",
        ]
        fetched = False
        for url in urls:
            for attempt in range(2):
                try:
                    req = urllib.request.Request(url, headers={"User-Agent": UA})
                    data = urllib.request.urlopen(req, timeout=90).read()
                    if len(data) > 500 and b"ATOM  " in data:
                        with open(dst, "wb") as fh:
                            fh.write(data)
                        fetched = True
                        break
                except Exception:
                    time.sleep(1.0 * (attempt + 1))
            if fetched:
                break

        if not fetched:
            # Query AFDB REST API for exact canonical pdbUrl
            try:
                api_req = urllib.request.Request(
                    f"https://alphafold.ebi.ac.uk/api/prediction/{acc}",
                    headers={"User-Agent": UA},
                )
                preds = json.loads(urllib.request.urlopen(api_req, timeout=60).read().decode("utf-8"))
                if isinstance(preds, list) and preds:
                    pdb_url = preds[0].get("pdbUrl")
                    if pdb_url:
                        req = urllib.request.Request(pdb_url, headers={"User-Agent": UA})
                        data = urllib.request.urlopen(req, timeout=90).read()
                        if len(data) > 500 and b"ATOM  " in data:
                            with open(dst, "wb") as fh:
                                fh.write(data)
                            fetched = True
                            api_fallback += 1
            except Exception:
                pass

        if fetched:
            ok += 1
        else:
            err += 1
    vol.commit()
    return {"ok": ok, "skip": skip, "err": err, "api_fallback": api_fallback}


@app.function(
    image=base_cpu_image,
    volumes={"/vol": vol},
    timeout=3600,
)
def stage_surfaceome_pdbs_driver() -> dict[str, int]:
    import json

    meta = json.load(open("/vol/full_surfaceome_inputs_v1.json"))["members"]
    existing = set(os.listdir("/vol/pdbs")) if os.path.isdir("/vol/pdbs") else set()
    todo = []
    seen = set()
    for m in meta.values():
        pk = m["pdb_key"]
        if pk in seen or f"{pk}.pdb" in existing:
            continue
        seen.add(pk)
        todo.append({"pdb_key": pk, "uniprot_acc": m["uniprot_acc"], "model_url": m["model_url"]})
    print(f"stage_surfaceome_pdbs: {len(todo)} new PDBs to download (existing={len(existing)})", flush=True)
    batches = [todo[i : i + 120] for i in range(0, len(todo), 120)]
    tot = {"ok": 0, "skip": 0, "err": 0, "api_fallback": 0}
    for res in stage_surfaceome_pdb_batch.map(batches):
        for k in tot:
            tot[k] += res[k]
        print(f"  progress: {tot}", flush=True)
    print(f"stage_surfaceome_pdbs DONE: {tot}", flush=True)
    return tot


@app.function(
    image=biophysics_image,
    volumes={"/vol": vol},
    timeout=3600,
    cpu=2.0,
    memory=4096,
    max_containers=40,
)
def run_biophysics_surfaceome_batch(keys: list[str]) -> dict[str, int]:
    import json
    import re
    import shutil
    import subprocess
    import tempfile

    import biotite.structure as struc
    import biotite.structure.io.pdb as b_pdb
    import numpy as np
    from scipy.spatial import cKDTree

    A3 = {
        "ALA": "A", "ARG": "R", "ASN": "N", "ASP": "D", "CYS": "C",
        "GLN": "Q", "GLU": "E", "GLY": "G", "HIS": "H", "ILE": "I",
        "LEU": "L", "LYS": "K", "MET": "M", "PHE": "F", "PRO": "P",
        "SER": "S", "THR": "T", "TRP": "W", "TYR": "Y", "VAL": "V",
        "MSE": "M",
    }
    SASA_MAX = {
        "A": 106.0, "R": 248.0, "N": 157.0, "D": 163.0, "C": 135.0,
        "Q": 198.0, "E": 194.0, "G": 84.0, "H": 184.0, "I": 169.0,
        "L": 164.0, "K": 205.0, "M": 188.0, "F": 197.0, "P": 136.0,
        "S": 130.0, "T": 142.0, "W": 227.0, "Y": 222.0, "V": 142.0,
        "X": 170.0,
    }
    KD = {
        "I": 4.5, "V": 4.2, "L": 3.8, "F": 2.8, "C": 2.5, "M": 1.9,
        "A": 1.8, "G": -0.4, "T": -0.7, "S": -0.8, "W": -0.9, "Y": -1.3,
        "P": -1.6, "H": -3.2, "E": -3.5, "Q": -3.5, "D": -3.5, "N": -3.5,
        "K": -3.9, "R": -4.5, "X": 0.0,
    }
    HYDRO_SET = set("AVILMFYWC")
    POLAR_SET = set("STNQHDEKR")
    AROM_SET = set("FYWH")
    CHARGE = {"K": 1.0, "R": 1.0, "H": 0.2, "D": -1.0, "E": -1.0}
    TOPO_MAP = {"O": 1, "I": 2, "M": 3, "S": 4, "B": 3}
    SSE_MAP = {"a": 1, "b": 2, "c": 0}

    meta = json.load(open("/vol/full_surfaceome_inputs_v1.json"))["members"]
    out_dir = "/vol/tracks/biophysics_v1"
    os.makedirs(out_dir, exist_ok=True)

    ok = skip = err = 0
    for key in keys:
        info = meta[key]
        bkey = info["biophys_key"]
        pkey = info["pdb_key"]
        out_path = f"{out_dir}/{bkey}.npz"
        if os.path.exists(out_path):
            skip += 1
            continue
        pdb_path = f"/vol/pdbs/{pkey}.pdb"
        if not os.path.exists(pdb_path):
            err += 1
            continue
        try:
            pf = b_pdb.PDBFile.read(pdb_path)
            atoms = pf.get_structure(model=1, extra_fields=["b_factor"])
            atoms = atoms[struc.filter_amino_acids(atoms)]
            chains = struc.get_chains(atoms)
            if len(chains) == 0:
                err += 1
                continue
            atoms = atoms[atoms.chain_id == chains[0]]
            atoms = atoms[atoms.element != "H"]

            res_starts = struc.get_residue_starts(atoms)
            n_res = len(res_starts)
            res_ids = atoms.res_id[res_starts].astype(np.int32)
            res_names = atoms.res_name[res_starts]
            aa_list = [A3.get(str(r).upper(), "X") for r in res_names]
            seq_str = "".join(aa_list)

            atom_sasa = struc.sasa(atoms, probe_radius=1.4, point_number=200)
            atom_sasa = np.nan_to_num(atom_sasa, nan=0.0)
            res_sasa = np.zeros(n_res, dtype=np.float32)
            for i in range(n_res):
                s = res_starts[i]
                e = res_starts[i + 1] if i + 1 < n_res else len(atoms)
                res_sasa[i] = float(atom_sasa[s:e].sum())
            res_rsa = np.array(
                [min(1.5, res_sasa[i] / SASA_MAX.get(aa_list[i], 170.0)) for i in range(n_res)],
                dtype=np.float32,
            )

            try:
                sse_raw = struc.annotate_sse(atoms)
                sse = np.array([SSE_MAP.get(str(x), 0) for x in sse_raw], dtype=np.int8)
                if len(sse) != n_res:
                    sse = np.zeros(n_res, dtype=np.int8)
            except Exception:
                sse = np.zeros(n_res, dtype=np.int8)

            ca_xyz = np.full((n_res, 3), np.nan, dtype=np.float32)
            cb_xyz = np.full((n_res, 3), np.nan, dtype=np.float32)
            sg_list = []
            sg_idx = []
            plddt = np.zeros(n_res, dtype=np.float32)
            res_to_idx = {int(r): i for i, r in enumerate(res_ids)}

            for i in range(n_res):
                s = res_starts[i]
                e = res_starts[i + 1] if i + 1 < n_res else len(atoms)
                sub = atoms[s:e]
                ca_m = sub.atom_name == "CA"
                if ca_m.any():
                    ca_xyz[i] = sub.coord[ca_m][0]
                    plddt[i] = float(sub.b_factor[ca_m][0])
                else:
                    ca_xyz[i] = sub.coord.mean(0)
                    plddt[i] = float(sub.b_factor.mean())
                cb_m = sub.atom_name == "CB"
                if cb_m.any():
                    cb_xyz[i] = sub.coord[cb_m][0]
                else:
                    n_m = sub.atom_name == "N"
                    c_m = sub.atom_name == "C"
                    if ca_m.any() and n_m.any() and c_m.any():
                        v1 = sub.coord[n_m][0] - ca_xyz[i]
                        v2 = sub.coord[c_m][0] - ca_xyz[i]
                        bis = -(v1 / (np.linalg.norm(v1) + 1e-6) + v2 / (np.linalg.norm(v2) + 1e-6))
                        bn = np.linalg.norm(bis)
                        cb_xyz[i] = ca_xyz[i] + 1.52 * (bis / bn) if bn > 1e-6 else ca_xyz[i]
                    else:
                        cb_xyz[i] = ca_xyz[i]
                if aa_list[i] == "C":
                    sg_m = sub.atom_name == "SG"
                    if sg_m.any():
                        sg_list.append(sub.coord[sg_m][0])
                        sg_idx.append(i)

            all_xyz = atoms.coord.astype(np.float32)
            atom_tree = cKDTree(all_xyz)
            atom_counts_10 = np.array(
                [len(x) for x in atom_tree.query_ball_point(ca_xyz, 10.0)], dtype=np.float32
            )
            v_int = atom_counts_10 * 20.1
            v_ext = np.maximum(0.0, 4188.79 - v_int)
            protrusion_cx = (v_ext / np.maximum(v_int, 20.1)).astype(np.float32)

            ca_tree = cKDTree(ca_xyz)
            nb10_list = ca_tree.query_ball_point(ca_xyz, 10.0)
            nb14_list = ca_tree.query_ball_point(ca_xyz, 14.0)
            cn_10 = np.array([len(x) - 1 for x in nb10_list], dtype=np.float32)
            cn_14 = np.array([len(x) - 1 for x in nb14_list], dtype=np.float32)

            kd_arr = np.array([KD.get(a, 0.0) for a in aa_list], dtype=np.float32)
            hydro_mask = np.array([1.0 if a in HYDRO_SET else 0.0 for a in aa_list], dtype=np.float32)
            polar_mask = np.array([1.0 if a in POLAR_SET else 0.0 for a in aa_list], dtype=np.float32)
            arom_mask = np.array([1.0 if a in AROM_SET else 0.0 for a in aa_list], dtype=np.float32)
            charge_arr = np.array([CHARGE.get(a, 0.0) for a in aa_list], dtype=np.float32)

            hse_up = np.zeros(n_res, dtype=np.float32)
            hse_down = np.zeros(n_res, dtype=np.float32)
            plddt_nb10 = np.zeros(n_res, dtype=np.float32)
            hydro_kd_nb10 = np.zeros(n_res, dtype=np.float32)
            hydro_sasa_nb10 = np.zeros(n_res, dtype=np.float32)
            total_sasa_nb10 = np.zeros(n_res, dtype=np.float32)
            polar_frac_nb10 = np.zeros(n_res, dtype=np.float32)
            arom_frac_nb10 = np.zeros(n_res, dtype=np.float32)
            charge_nb10 = np.zeros(n_res, dtype=np.float32)
            abs_charge_nb10 = np.zeros(n_res, dtype=np.float32)

            for i in range(n_res):
                nb10 = np.array(nb10_list[i], dtype=np.int32)
                plddt_nb10[i] = float(plddt[nb10].mean())
                w = res_sasa[nb10]
                wsum = float(w.sum())
                total_sasa_nb10[i] = wsum
                hydro_sasa_nb10[i] = float((w * hydro_mask[nb10]).sum())
                if wsum > 1e-3:
                    hydro_kd_nb10[i] = float((w * kd_arr[nb10]).sum() / wsum)
                    polar_frac_nb10[i] = float((w * polar_mask[nb10]).sum() / wsum)
                    arom_frac_nb10[i] = float((w * arom_mask[nb10]).sum() / wsum)
                    charge_nb10[i] = float((w * charge_arr[nb10]).sum() / wsum)
                    abs_charge_nb10[i] = float((w * np.abs(charge_arr[nb10])).sum() / wsum)
                vec = cb_xyz[i] - ca_xyz[i]
                vn = float(np.linalg.norm(vec))
                nb14 = [j for j in nb14_list[i] if j != i]
                if vn > 1e-4 and nb14:
                    u = vec / vn
                    dots = (ca_xyz[nb14] - ca_xyz[i]) @ u
                    hse_up[i] = float((dots >= 0).sum())
                    hse_down[i] = float((dots < 0).sum())
                else:
                    hse_up[i] = 0.5 * len(nb14)
                    hse_down[i] = 0.5 * len(nb14)

            prt = info.get("prt") or ""
            topo = np.zeros(n_res, dtype=np.int8)
            for i, rid in enumerate(res_ids):
                op = int(rid)
                if 1 <= op <= len(prt):
                    topo[i] = TOPO_MAP.get(prt[op - 1], 0)

            tm_mask = topo == 3
            if tm_mask.any():
                tm_tree = cKDTree(ca_xyz[tm_mask])
                membrane_clearance = tm_tree.query(ca_xyz)[0].astype(np.float32)
            else:
                membrane_clearance = np.full(n_res, np.nan, dtype=np.float32)

            nglycan_idx = []
            for i in range(n_res - 2):
                if (
                    aa_list[i] == "N"
                    and aa_list[i + 1] != "P"
                    and aa_list[i + 2] in ("S", "T")
                    and (res_ids[i + 1] == res_ids[i] + 1)
                    and (res_ids[i + 2] == res_ids[i] + 2)
                    and topo[i] == 1
                ):
                    nglycan_idx.append(i)
            if nglycan_idx:
                gly_tree = cKDTree(ca_xyz[nglycan_idx])
                nearest_nglycan = gly_tree.query(ca_xyz)[0].astype(np.float32)
                nglycans_12 = np.array(
                    [len(x) for x in gly_tree.query_ball_point(ca_xyz, 12.0)], dtype=np.int16
                )
                nglycans_18 = np.array(
                    [len(x) for x in gly_tree.query_ball_point(ca_xyz, 18.0)], dtype=np.int16
                )
            else:
                nearest_nglycan = np.full(n_res, 999.0, dtype=np.float32)
                nglycans_12 = np.zeros(n_res, dtype=np.int16)
                nglycans_18 = np.zeros(n_res, dtype=np.int16)

            disulf_res = set()
            if len(sg_list) >= 2:
                sg_tree = cKDTree(np.asarray(sg_list, dtype=np.float32))
                for a, b in sg_tree.query_pairs(2.5):
                    disulf_res.add(sg_idx[a])
                    disulf_res.add(sg_idx[b])
            if disulf_res:
                ds_tree = cKDTree(ca_xyz[sorted(disulf_res)])
                nearest_disulfide = ds_tree.query(ca_xyz)[0].astype(np.float32)
            else:
                nearest_disulfide = np.full(n_res, 999.0, dtype=np.float32)

            fp_score = np.zeros(n_res, dtype=np.float32)
            fp_drug = np.zeros(n_res, dtype=np.float32)
            fp_vol = np.zeros(n_res, dtype=np.float32)
            fp_alpha = np.zeros(n_res, dtype=np.float32)
            with tempfile.TemporaryDirectory() as td:
                tmp_pdb = os.path.join(td, "prot.pdb")
                shutil.copyfile(pdb_path, tmp_pdb)
                p = subprocess.run(
                    ["fpocket", "-f", tmp_pdb],
                    cwd=td,
                    capture_output=True,
                    text=True,
                    timeout=180,
                )
                out_fp = os.path.join(td, "prot_out")
                info_txt = os.path.join(out_fp, "prot_info.txt")
                pockets_dir = os.path.join(out_fp, "pockets")
                if p.returncode == 0 and os.path.exists(info_txt) and os.path.isdir(pockets_dir):
                    pstats: dict[int, tuple[float, float, float, float]] = {}
                    cur_id = None
                    sc = dr = vl = al = 0.0
                    for ln in open(info_txt):
                        m = re.match(r"Pocket\s+(\d+)\s*:", ln)
                        if m:
                            if cur_id is not None:
                                pstats[cur_id] = (sc, dr, vl, al)
                            cur_id = int(m.group(1))
                            sc = dr = vl = al = 0.0
                        elif cur_id is not None:
                            if "Druggability Score" in ln:
                                dr = float(ln.split(":")[-1].strip())
                            elif "Score :" in ln or "\tScore" in ln:
                                try:
                                    sc = float(ln.split(":")[-1].strip())
                                except ValueError:
                                    pass
                            elif "Number of Alpha Spheres" in ln:
                                al = float(ln.split(":")[-1].strip())
                            elif "Volume" in ln and "Total" not in ln and "Apolar" not in ln and "Polar" not in ln:
                                try:
                                    vl = float(ln.split(":")[-1].strip())
                                except ValueError:
                                    pass
                    if cur_id is not None:
                        pstats[cur_id] = (sc, dr, vl, al)
                    for pid, (sc, dr, vl, al) in pstats.items():
                        ppdb = os.path.join(pockets_dir, f"pocket{pid}_atm.pdb")
                        if not os.path.exists(ppdb):
                            continue
                        touched = set()
                        for ln in open(ppdb):
                            if ln.startswith("ATOM"):
                                try:
                                    rid = int(ln[22:26])
                                    if rid in res_to_idx:
                                        touched.add(res_to_idx[rid])
                                except ValueError:
                                    pass
                        for idx in touched:
                            if sc > fp_score[idx]:
                                fp_score[idx] = sc
                            if dr > fp_drug[idx]:
                                fp_drug[idx] = dr
                            if vl > fp_vol[idx]:
                                fp_vol[idx] = vl
                            if al > fp_alpha[idx]:
                                fp_alpha[idx] = al

            masif_max = np.full(n_res, np.nan, dtype=np.float32)
            masif_mean = np.full(n_res, np.nan, dtype=np.float32)
            masif_n_verts = np.zeros(n_res, dtype=np.int16)

            np.savez_compressed(
                out_path,
                res_id=res_ids,
                residue_offset=np.int32(0),
                seq=np.array(seq_str),
                topo=topo,
                ca_xyz=ca_xyz,
                plddt=plddt,
                plddt_nb10=plddt_nb10,
                sasa=res_sasa,
                rsa=res_rsa,
                sse=sse,
                cn_10=cn_10,
                cn_14=cn_14,
                hse_up=hse_up,
                hse_down=hse_down,
                protrusion_cx=protrusion_cx,
                hydro_kd_nb10=hydro_kd_nb10,
                hydro_sasa_nb10=hydro_sasa_nb10,
                total_sasa_nb10=total_sasa_nb10,
                polar_frac_nb10=polar_frac_nb10,
                arom_frac_nb10=arom_frac_nb10,
                charge_nb10=charge_nb10,
                abs_charge_nb10=abs_charge_nb10,
                membrane_clearance=membrane_clearance,
                nearest_nglycan=nearest_nglycan,
                nglycans_12=nglycans_12,
                nglycans_18=nglycans_18,
                nearest_disulfide=nearest_disulfide,
                fpocket_score=fp_score,
                fpocket_drug=fp_drug,
                fpocket_vol=fp_vol,
                fpocket_alpha=fp_alpha,
                masif_max=masif_max,
                masif_mean=masif_mean,
                masif_n_verts=masif_n_verts,
            )
            ok += 1
        except Exception as exc:
            print(f"[biophysics-surf] ERR {key}: {exc}", flush=True)
            err += 1
    vol.commit()
    return {"ok": ok, "skip": skip, "err": err}


@app.function(
    image=base_cpu_image,
    volumes={"/vol": vol},
    timeout=3600,
)
def surfaceome_biophysics_driver() -> dict[str, int]:
    import json

    meta = json.load(open("/vol/full_surfaceome_inputs_v1.json"))["members"]
    done = (
        {f[:-4] for f in os.listdir("/vol/tracks/biophysics_v1") if f.endswith(".npz")}
        if os.path.isdir("/vol/tracks/biophysics_v1")
        else set()
    )
    pdbs = (
        {f[:-4] for f in os.listdir("/vol/pdbs") if f.endswith(".pdb")}
        if os.path.isdir("/vol/pdbs")
        else set()
    )
    todo = [k for k, m in sorted(meta.items()) if m["biophys_key"] not in done and m["pdb_key"] in pdbs]
    print(f"surfaceome biophysics_v1: {len(done)} done on disk, {len(todo)} todo", flush=True)
    batches = [todo[i : i + 75] for i in range(0, len(todo), 75)]
    tot = {"ok": 0, "skip": 0, "err": 0}
    for res in run_biophysics_surfaceome_batch.map(batches):
        for k in tot:
            tot[k] += res[k]
        print(f"  progress: {tot}", flush=True)
    print(f"surfaceome biophysics_v1 DONE: {tot}", flush=True)
    return tot


@app.function(
    image=base_cpu_image,
    volumes={"/vol": vol},
    timeout=3600,
)
def surfaceome_pesto_driver() -> dict[str, int]:
    import json

    meta = json.load(open("/vol/full_surfaceome_inputs_v1.json"))["members"]
    done = (
        {f[:-4] for f in os.listdir("/vol/tracks/pesto_v4_1") if f.endswith(".npz")}
        if os.path.isdir("/vol/tracks/pesto_v4_1")
        else set()
    )
    pdbs = (
        {f[:-4] for f in os.listdir("/vol/pdbs") if f.endswith(".pdb")}
        if os.path.isdir("/vol/pdbs")
        else set()
    )
    todo = sorted({m["struct_track_key"] for m in meta.values() if m["struct_track_key"] not in done and m["struct_track_key"] in pdbs})
    print(f"surfaceome pesto_v4_1: {len(done)} done on disk, {len(todo)} todo", flush=True)
    batches = [todo[i : i + 100] for i in range(0, len(todo), 100)]
    tot = {"ok": 0, "skip": 0, "err": 0}
    for res in run_pesto_batch.map(batches):
        for k in tot:
            tot[k] += res[k]
        print(f"  progress: {tot}", flush=True)
    print(f"surfaceome pesto_v4_1 DONE: {tot}", flush=True)
    return tot


@app.function(
    image=base_cpu_image,
    volumes={"/vol": vol},
    timeout=3600,
)
def surfaceome_discotope_driver() -> dict[str, int]:
    import json

    meta = json.load(open("/vol/full_surfaceome_inputs_v1.json"))["members"]
    done = (
        {f[:-4] for f in os.listdir("/vol/tracks/discotope3_v1") if f.endswith(".npz")}
        if os.path.isdir("/vol/tracks/discotope3_v1")
        else set()
    )
    pdbs = (
        {f[:-4] for f in os.listdir("/vol/pdbs") if f.endswith(".pdb")}
        if os.path.isdir("/vol/pdbs")
        else set()
    )
    todo = sorted({m["struct_track_key"] for m in meta.values() if m["struct_track_key"] not in done and m["struct_track_key"] in pdbs})
    print(f"surfaceome discotope3_v1: {len(done)} done on disk, {len(todo)} todo", flush=True)
    batches = [todo[i : i + 200] for i in range(0, len(todo), 200)]
    tot = {"ok": 0, "skip": 0, "err": 0}
    for res in run_discotope_batch.map(batches):
        for k in tot:
            tot[k] += res[k]
        print(f"  progress: {tot}", flush=True)
    print(f"surfaceome discotope3_v1 DONE: {tot}", flush=True)
    return tot


@app.function(
    image=base_cpu_image,
    volumes={"/vol": vol},
    timeout=3600,
)
def surfaceome_sabdab_driver() -> dict[str, int]:
    import json

    tasks = json.load(open("/vol/sabdab_surfaceome_extra_tasks.json"))
    existing = json.load(open("/vol/tracks/sabdab_contacts_v1/all_contacts.json"))
    print(f"surfaceome sabdab_contacts_v1: {len(existing)} existing L1 entries + {len(tasks)} new non-L1 PDBs", flush=True)
    new_res = []
    if tasks:
        batches = [tasks[i : i + 30] for i in range(0, len(tasks), 30)]
        for batch_out in run_sabdab_pdb_batch.map(batches):
            new_res.extend(batch_out)
    merged = existing + new_res
    with open("/vol/tracks/sabdab_contacts_v1/all_contacts_surfaceome.json", "w") as fh:
        json.dump(merged, fh)
    vol.commit()
    ok_new = sum(1 for r in new_res if r["status"] == "ok")
    ok_all = sum(1 for r in merged if r["status"] == "ok")
    print(f"surfaceome sabdab_contacts_v1 DONE: +{ok_new}/{len(new_res)} new, total ok={ok_all}/{len(merged)}", flush=True)
    return {"new_total": len(new_res), "new_ok": ok_new, "merged_ok": ok_all}
