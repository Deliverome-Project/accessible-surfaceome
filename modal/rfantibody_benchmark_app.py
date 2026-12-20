"""Cross-engine VHH benchmark using RosettaCommons/RFantibody (RFdiffusion-Ab + ProteinMPNN + RF2-Ab).

Validates two publication-grade claims independently of BoltzGen:
  1. Cross-engine modality & ranking independence: VHH designability across 1-TM and multi-TM
     targets reproduces BoltzGen + SAbDab patterns on a completely different architecture
     (SE(3) diffusion + ProteinMPNN + RoseTTAFold2-Ab).
  2. Within-protein broad epitope validation: On each target protein, runs hotspot-directed
     RFantibody against BOTH a high-scored predicted epitope AND a low-scored/secondary
     predicted epitope on the SAME protein — directly testing whether our per-epitope
     ligandability/difficulty score predicts real generative hit rate within-target.

Every RF2-Ab refolded complex is audited with the exact same 3D membrane-slab geometry check
used in our BoltzGen benchmark (`>= 4` EC contacts, `lipid_clash_frac <= 0.05`, `in_slab_frac <= 0.15`),
combined with standard Bennett et al. (Nature 2025) RFantibody metrics (`interaction_pae < 10`,
`target_aligned_antibody_rmsd < 2.0 A`).

Usage:
    # 1. Cache ~3 GB RFantibody weights once onto `rfantibody-cache` volume
    uv run --with modal modal run modal/rfantibody_benchmark_app.py::cache_weights

    # 2. Run 1-target (2-epitope) canary to verify end-to-end speed & outputs
    uv run --with modal modal run modal/rfantibody_benchmark_app.py::canary_driver

    # 3. Run full 16-target x 2-epitope (32 runs) paired sweep (resumable)
    uv run --with modal modal run --detach modal/rfantibody_benchmark_app.py::sweep_driver
"""

from __future__ import annotations

import os
from typing import Any

import modal

app = modal.App("surfaceome-rfantibody-benchmark")
vol = modal.Volume.from_name("surfaceome-ligandability")
rfab_cache = modal.Volume.from_name("rfantibody-cache", create_if_missing=True)


def _harden(img: modal.Image) -> modal.Image:
    if modal.is_local():
        from accessible_surfaceome.trust_store import harden

        return harden(img)
    return img


rfab_image = _harden(
    modal.Image.debian_slim(python_version="3.10")
    .apt_install("git", "wget", "curl", "build-essential")
    .pip_install("uv>=0.5", "scipy>=1.11", "numpy>=1.24,<2.0")
    .run_commands(
        "git clone --depth 1 https://github.com/RosettaCommons/RFantibody.git /opt/RFantibody",
        "cd /opt/RFantibody && uv sync",
    )
)


@app.function(
    image=rfab_image,
    volumes={"/rfab_cache": rfab_cache},
    timeout=1800,
    cpu=4.0,
    memory=8192,
)
def cache_weights() -> dict[str, int]:
    import subprocess

    wdir = "/rfab_cache/weights"
    os.makedirs(wdir, exist_ok=True)
    files = {
        "RFdiffusion_Ab.pt": "https://files.ipd.uw.edu/pub/RFantibody/RFdiffusion_Ab.pt",
        "ProteinMPNN_v48_noise_0.2.pt": "https://files.ipd.uw.edu/pub/RFantibody/ProteinMPNN_v48_noise_0.2.pt",
        "RF2_ab.pt": "https://files.ipd.uw.edu/pub/RFantibody/RF2_ab.pt",
    }
    sizes: dict[str, int] = {}
    for fn, url in files.items():
        dst = os.path.join(wdir, fn)
        if not os.path.exists(dst) or os.path.getsize(dst) < 1_000_000:
            print(f"[rfab-cache] Downloading {fn}...", flush=True)
            subprocess.run(["curl", "-fsSL", url, "-o", dst], check=True)
        sizes[fn] = os.path.getsize(dst)
    rfab_cache.commit()
    print(f"[rfab-cache] DONE: {sizes}", flush=True)
    return sizes


def _parse_rf2_pdb(
    pdb_path: str,
    ec_res_set: set[int],
    target_ep_set: set[int],
    has_tm: bool,
) -> dict[str, Any]:
    """Parse RF2-Ab output PDB scores, <=5 A heavy-atom contacts, and 3D membrane-slab clearance."""
    import numpy as np
    from scipy.spatial import cKDTree

    scores: dict[str, float] = {}
    t_xyz, t_res = [], []
    b_xyz = []
    t_ec_ca, t_tm_ca, b_ca = [], [], []

    with open(pdb_path) as fh:
        for ln in fh:
            if ln.startswith("SCORE ") or ln.startswith("REMARK "):
                # RF2 writes lines like: "REMARK   ... interaction_pae: 8.42" or "SCORE ..."
                parts = ln.replace(":", " ").replace("=", " ").split()
                for i, tok in enumerate(parts[:-1]):
                    if tok in (
                        "interaction_pae",
                        "pae",
                        "pred_lddt",
                        "target_aligned_antibody_rmsd",
                        "target_aligned_cdr_rmsd",
                        "framework_aligned_antibody_rmsd",
                        "framework_aligned_cdr_rmsd",
                        "ddg",
                    ):
                        try:
                            scores[tok] = float(parts[i + 1])
                        except ValueError:
                            pass
            elif ln.startswith("ATOM  "):
                elem = ln[76:78].strip() if len(ln) >= 78 else ""
                aname = ln[12:16].strip()
                if elem in ("H", "D") or (not elem and aname.startswith("H")):
                    continue
                ch = ln[21]
                try:
                    rnum = int(ln[22:26])
                    pos = (float(ln[30:38]), float(ln[38:46]), float(ln[46:54]))
                except ValueError:
                    continue
                if ch == "T":
                    t_xyz.append(pos)
                    t_res.append(rnum)
                    if aname == "CA":
                        (t_ec_ca if rnum in ec_res_set else t_tm_ca).append(pos)
                else:
                    b_xyz.append(pos)
                    if aname == "CA":
                        b_ca.append(pos)

    if not t_xyz or not b_xyz:
        return {
            **scores,
            "n_contacts": 0, "n_ec_contacts": 0, "n_on_target_contacts": 0,
            "frac_ec": 0.0, "ec_contacts": [],
            "in_slab_frac": 0.0, "lipid_clash_frac": 0.0, "membrane_valid_ec": False,
        }

    tree = cKDTree(np.asarray(b_xyz, dtype=np.float32))
    dists, _ = tree.query(np.asarray(t_xyz, dtype=np.float32), distance_upper_bound=5.0)
    hit = {t_res[i] for i, d in enumerate(dists) if d <= 5.0}
    ec_hit = sorted(r for r in hit if r in ec_res_set)
    on_target = sorted(r for r in hit if r in target_ep_set)
    frac_ec = len(ec_hit) / len(hit) if hit else 0.0

    in_slab_frac = 0.0
    lipid_clash_frac = 0.0
    if has_tm and len(t_ec_ca) >= 5 and len(t_tm_ca) >= 20 and len(b_ca) >= 5:
        ec_arr = np.asarray(t_ec_ca, dtype=np.float32)
        tm_arr = np.asarray(t_tm_ca, dtype=np.float32)
        b_arr = np.asarray(b_ca, dtype=np.float32)
        tm_cen = tm_arr.mean(0)
        axis = ec_arr.mean(0) - tm_cen
        anorm = float(np.linalg.norm(axis))
        if anorm > 1e-3:
            axis = axis / anorm
            z_tm = (tm_arr - tm_cen) @ axis
            z_b = (b_arr - tm_cen) @ axis
            z_upper = float(np.quantile(z_tm, 0.85))
            z_lower = float(np.quantile(z_tm, 0.15))
            r_tm = np.linalg.norm((tm_arr - tm_cen) - np.outer(z_tm, axis), axis=1)
            r_b = np.linalg.norm((b_arr - tm_cen) - np.outer(z_b, axis), axis=1)
            in_slab = (z_b < z_upper - 2.0) & (z_b > z_lower - 2.0)
            lipid_clash = in_slab & (r_b > float(np.quantile(r_tm, 0.65)))
            in_slab_frac = float(in_slab.mean())
            lipid_clash_frac = float(lipid_clash.mean())

    if has_tm:
        mem_valid = bool(len(ec_hit) >= 4 and lipid_clash_frac <= 0.05 and in_slab_frac <= 0.15)
    else:
        mem_valid = bool(len(ec_hit) >= 4)

    return {
        **scores,
        "n_contacts": len(hit),
        "n_ec_contacts": len(ec_hit),
        "n_on_target_contacts": len(on_target),
        "frac_ec": round(frac_ec, 3),
        "ec_contacts": ec_hit,
        "in_slab_frac": round(in_slab_frac, 3),
        "lipid_clash_frac": round(lipid_clash_frac, 3),
        "membrane_valid_ec": mem_valid,
    }


def _rewrite_chain_to_T(src_pdb: str, dst_pdb: str) -> None:
    """Copy ATOM lines rewriting chain A -> chain T as expected by RFantibody."""
    with open(src_pdb) as fin, open(dst_pdb, "w") as fout:
        for ln in fin:
            if ln.startswith("ATOM  "):
                fout.write(ln[:21] + "T" + ln[22:])
            elif ln.startswith("TER") or ln.startswith("END"):
                fout.write(ln)


@app.function(
    image=rfab_image,
    volumes={"/vol": vol, "/rfab_cache": rfab_cache},
    gpu="L40S",
    timeout=3600,
    cpu=4.0,
    memory=24576,
    max_containers=16,
    retries=2,
)
def run_rfantibody_epitope(task: dict[str, Any], num_backbones: int = 20, seqs_per_bb: int = 2, force: bool = False) -> dict[str, Any]:
    import json
    import subprocess
    import tempfile
    import time

    import numpy as np

    # Upfront CUDA health check using RFantibody's uv venv
    chk = subprocess.run(
        ["uv", "run", "python", "-c", "import torch; assert torch.cuda.is_available(); _ = torch.zeros(1, device='cuda')"],
        cwd="/opt/RFantibody",
        capture_output=True,
        text=True,
    )
    if chk.returncode != 0:
        modal.experimental.stop_fetching_inputs()
        raise RuntimeError(f"Broken CUDA container on L40S: {chk.stderr[-300:]}")

    run_id = task["run_id"]  # e.g. "<cid>__high" or "<cid>__low"
    out_dir = "/vol/rfantibody_v1"
    os.makedirs(out_dir, exist_ok=True)
    out_json = f"{out_dir}/{run_id}.json"
    if not force and os.path.exists(out_json):
        d = json.load(open(out_json))
        if d.get("status") == "ok" and d.get("n_designs", 0) >= num_backbones * seqs_per_bb // 2:
            return {"run_id": run_id, "status": "cached", "n_designs": d["n_designs"]}

    t0 = time.time()
    src_pdb = f"/vol/panel_v2/pdbs/{task['candidate_id']}.pdb"
    if not os.path.exists(src_pdb):
        return {"run_id": run_id, "status": "missing_pdb"}

    hotspots_str = ",".join(f"T{r}" for r in task["hotspot_res_cropped"])
    ec_res_set = set(task["ec_res_cropped"])
    target_ep_set = set(task["epitope_res_cropped"])
    has_tm = task["tm_class"] != "1-TM"

    w_rfd = "/rfab_cache/weights/RFdiffusion_Ab.pt"
    w_mpnn = "/rfab_cache/weights/ProteinMPNN_v48_noise_0.2.pt"
    w_rf2 = "/rfab_cache/weights/RF2_ab.pt"
    fw_pdb = "/opt/RFantibody/scripts/examples/example_inputs/h-NbBCII10.pdb"

    with tempfile.TemporaryDirectory() as td:
        tgt_pdb = os.path.join(td, "target_T.pdb")
        _rewrite_chain_to_T(src_pdb, tgt_pdb)

        rfd_dir = os.path.join(td, "rfd")
        mpnn_dir = os.path.join(td, "mpnn")
        rf2_dir = os.path.join(td, "rf2")
        os.makedirs(rfd_dir, exist_ok=True)
        os.makedirs(mpnn_dir, exist_ok=True)
        os.makedirs(rf2_dir, exist_ok=True)

        # 1. RFdiffusion-Ab (nanobody mode: H1, H2, H3 loops)
        cmd_rfd = [
            "uv", "run", "rfdiffusion",
            "--target", tgt_pdb,
            "--framework", fw_pdb,
            "--output", os.path.join(rfd_dir, "nb"),
            "--num-designs", str(num_backbones),
            "--design-loops", "H1:7,H2:6,H3:5-13",
            "--hotspots", hotspots_str,
            "--weights", w_rfd,
            "--diffuser-t", "50",
            "--no-trajectory",
        ]
        p1 = subprocess.run(cmd_rfd, cwd="/opt/RFantibody", capture_output=True, text=True)
        if p1.returncode != 0:
            return {"run_id": run_id, "status": "rfd_failed", "err": (p1.stderr or p1.stdout)[-1200:]}

        # 2. ProteinMPNN (CDR loops H1,H2,H3)
        cmd_mpnn = [
            "uv", "run", "proteinmpnn",
            "--input-dir", rfd_dir,
            "--output-dir", mpnn_dir,
            "--loops", "H1,H2,H3",
            "--seqs-per-struct", str(seqs_per_bb),
            "--temperature", "0.1",
            "--weights", w_mpnn,
        ]
        p2 = subprocess.run(cmd_mpnn, cwd="/opt/RFantibody", capture_output=True, text=True)
        if p2.returncode != 0:
            return {"run_id": run_id, "status": "mpnn_failed", "err": (p2.stderr or p2.stdout)[-1200:]}

        # 3. RF2-Ab structure prediction & confidence scoring
        cmd_rf2 = [
            "uv", "run", "rf2",
            "--input-dir", mpnn_dir,
            "--output-dir", rf2_dir,
            "--num-recycles", "10",
            "--weights", w_rf2,
            "--hotspot-show-prop", "0.1",
        ]
        p3 = subprocess.run(cmd_rf2, cwd="/opt/RFantibody", capture_output=True, text=True)
        if p3.returncode != 0:
            return {"run_id": run_id, "status": "rf2_failed", "err": (p3.stderr or p3.stdout)[-1200:]}

        # 4. Parse ALL RF2 output PDBs + 3D membrane-slab geometry check
        rf2_pdbs = sorted(f for f in os.listdir(rf2_dir) if f.endswith(".pdb"))
        designs = []
        for fn in rf2_pdbs:
            rec = _parse_rf2_pdb(
                os.path.join(rf2_dir, fn),
                ec_res_set=ec_res_set,
                target_ep_set=target_ep_set,
                has_tm=has_tm,
            )
            rec["design_id"] = fn[:-4]
            designs.append(rec)

    n_des = len(designs)
    valid_ec = [d for d in designs if d.get("membrane_valid_ec")]
    on_target = [d for d in valid_ec if d.get("n_on_target_contacts", 0) >= 3]
    ipaes_ec = sorted(d["interaction_pae"] for d in valid_ec if "interaction_pae" in d)
    ipaes_on = sorted(d["interaction_pae"] for d in on_target if "interaction_pae" in d)

    # Standard RFantibody success definitions (Bennett et al. Nature 2025):
    # - Strict: membrane_valid_ec & iPAE < 10.0 & target_aligned_antibody_rmsd < 2.0
    # - Moderate: membrane_valid_ec & iPAE < 12.0 & target_aligned_antibody_rmsd < 3.0
    # - Loose / iPAE-only: membrane_valid_ec & iPAE < 10.0
    n_strict = sum(
        1 for d in valid_ec
        if d.get("interaction_pae", 99.0) < 10.0 and d.get("target_aligned_antibody_rmsd", 99.0) < 2.0
    )
    n_mod = sum(
        1 for d in valid_ec
        if d.get("interaction_pae", 99.0) < 12.0 and d.get("target_aligned_antibody_rmsd", 99.0) < 3.0
    )
    n_ipae10 = sum(1 for d in valid_ec if d.get("interaction_pae", 99.0) < 10.0)
    n_ipae12 = sum(1 for d in valid_ec if d.get("interaction_pae", 99.0) < 12.0)

    summary = {
        **task,
        "status": "ok",
        "secs": round(time.time() - t0, 1),
        "n_designs": n_des,
        "n_mem_valid_ec": len(valid_ec),
        "mem_valid_ec_frac": round(len(valid_ec) / max(1, n_des), 3),
        "n_on_target_ec": len(on_target),
        "on_target_ec_frac": round(len(on_target) / max(1, n_des), 3),
        "mean_lipid_clash": round(float(np.mean([d["lipid_clash_frac"] for d in designs])), 3) if designs else 0.0,
        "n_pass_strict_ec": n_strict,
        "n_pass_mod_ec": n_mod,
        "n_pass_ipae10_ec": n_ipae10,
        "n_pass_ipae12_ec": n_ipae12,
        "min_ipae_ec": round(ipaes_ec[0], 3) if ipaes_ec else 30.0,
        "top5_ipae_ec": round(float(np.mean(ipaes_ec[:5])), 3) if ipaes_ec else 30.0,
        "top5_ipae_on_target": round(float(np.mean(ipaes_on[:5])), 3) if ipaes_on else 30.0,
        "designs": designs,
    }
    with open(out_json, "w") as fh:
        json.dump(summary, fh)
    vol.commit()
    print(
        f"[rfab] {run_id:24s} ({task['gene_symbol']:8s} {task['epitope_role']:4s} {task['tm_class']:8s}) "
        f"n={n_des} ec={len(valid_ec)} on_tgt={len(on_target)} "
        f"top5_iPAE={summary['top5_ipae_ec']:.2f} ipae<10={n_ipae10} strict={n_strict} ({summary['secs']}s)",
        flush=True,
    )
    return {k: v for k, v in summary.items() if k != "designs"}


@app.function(
    image=rfab_image,
    volumes={"/vol": vol, "/rfab_cache": rfab_cache},
    timeout=7200,
)
def canary_driver() -> list[dict[str, Any]]:
    import json

    tasks = json.load(open("/vol/rfantibody_tasks_v1.json"))[:2]
    res = list(run_rfantibody_epitope.map(tasks, kwargs={"num_backbones": 10, "seqs_per_bb": 2, "force": True}))
    print(f"[rfab-canary] DONE: {json.dumps(res, indent=2)}", flush=True)
    return res


@app.function(
    image=rfab_image,
    volumes={"/vol": vol, "/rfab_cache": rfab_cache},
    timeout=7200,
)
def sweep_driver(num_backbones: int = 20, seqs_per_bb: int = 2) -> dict[str, Any]:
    import json

    tasks = json.load(open("/vol/rfantibody_tasks_v1.json"))
    print(f"[rfab-sweep] Dispatching {len(tasks)} epitope-targeted RFantibody runs ({num_backbones}x{seqs_per_bb} designs each)...", flush=True)
    results = []
    for res in run_rfantibody_epitope.map(
        tasks,
        kwargs={"num_backbones": num_backbones, "seqs_per_bb": seqs_per_bb, "force": False},
        return_exceptions=True,
    ):
        if isinstance(res, Exception):
            results.append({"status": f"exc:{str(res)[:120]}"})
        else:
            results.append(res)
    ok = sum(1 for r in results if r.get("status") in ("ok", "cached"))
    print(f"[rfab-sweep] DONE: ok={ok}/{len(tasks)}", flush=True)
    return {"total": len(tasks), "ok": ok, "results": results}
