"""Paired BoltzGen VHH (`nanobody-anything`) vs Minibinder (`protein-anything`)
calibration benchmark across the stratified 48-target 1-TM + multi-TM L1 panel.

Design principles:
  - Apples-to-apples engine & oracle: both VHH and minibinder use BoltzGen v0.2.0
    (Boltz-2 diffusion + BoltzIF/SolubleMPNN + Boltz-2 complex refolding).
  - Membrane-realistic target conditioning:
      * 1-TM targets use clean cropped extracellular domains (SP/TM/IC removed).
      * multi-TM targets keep the intact folded TM+ECL core so extracellular
        loops maintain native geometry, with explicit `binding:` (EC) and
        `not_binding:` (TM+IC) constraints in the BoltzGen YAML.
  - Post-hoc geometric audit on EVERY refolded complex CIF: verifies exact <=5 A
    heavy-atom target contacts and records `frac_ec_contacts` so any TM leakage
    is detected explicitly rather than counted as an EC hit.

Usage:
    # 1. Cache ~6 GB BoltzGen checkpoints once onto `boltzgen-cache` volume
    uv run --with modal modal run modal/boltzgen_benchmark_app.py::cache_weights

    # 2. Run 2-target canary (1-TM + multi-TM x 2 modalities x 20 designs) to benchmark speed/cost
    uv run --with modal modal run modal/boltzgen_benchmark_app.py::canary_driver

    # 3. Run full 48-target paired sweep (resumable)
    uv run --with modal modal run --detach modal/boltzgen_benchmark_app.py::sweep_driver --num-designs 60
"""

from __future__ import annotations

import os
from typing import Any

import modal

app = modal.App("surfaceome-boltzgen-benchmark")
vol = modal.Volume.from_name("surfaceome-ligandability")
bg_cache = modal.Volume.from_name("boltzgen-cache", create_if_missing=True)


def _harden(img: modal.Image) -> modal.Image:
    if modal.is_local():
        from accessible_surfaceome.trust_store import harden

        return harden(img)
    return img


bg_image = _harden(
    modal.Image.debian_slim(python_version="3.11")
    .apt_install("git", "build-essential", "curl")
    .uv_pip_install("torch==2.5.1")
    .uv_pip_install("boltzgen==0.2.0")
    .run_commands(
        "git clone --depth 1 --branch v0.2.0 https://github.com/HannesStark/boltzgen.git /opt/boltzgen"
    )
)


@app.function(
    image=bg_image,
    volumes={"/cache": bg_cache},
    timeout=1800,
    cpu=4.0,
    memory=16384,
)
def cache_weights() -> str:
    import subprocess

    os.makedirs("/cache/boltzgen", exist_ok=True)
    cmd = ["boltzgen", "download", "all", "--cache", "/cache/boltzgen"]
    p = subprocess.run(cmd, capture_output=True, text=True)
    print(p.stdout[-2000:], flush=True)
    if p.returncode != 0:
        print(p.stderr[-2000:], flush=True)
        raise RuntimeError(f"boltzgen download failed: rc={p.returncode}")
    bg_cache.commit()
    return "ok"


def _build_yaml(target_pdb: str, modality: str, ec_ranges: str, non_ec_ranges: str) -> str:
    lines = ["entities:"]
    if modality == "minibinder":
        lines += [
            "  - protein:",
            "      id: B",
            "      sequence: 65..100",
        ]
    lines += [
        "  - file:",
        f"      path: {target_pdb}",
        "      include:",
        "        - chain:",
        "            id: A",
    ]
    if non_ec_ranges and ec_ranges:
        lines += [
            "      binding_types:",
            "        - chain:",
            "            id: A",
            f"            binding: {ec_ranges}",
            f"            not_binding: {non_ec_ranges}",
        ]
    if modality == "vhh":
        lines += [
            "  - file:",
            "      path:",
            "        - /opt/boltzgen/example/nanobody_scaffolds/7eow.yaml",
            "        - /opt/boltzgen/example/nanobody_scaffolds/7xl0.yaml",
            "        - /opt/boltzgen/example/nanobody_scaffolds/8coh.yaml",
            "        - /opt/boltzgen/example/nanobody_scaffolds/8z8v.yaml",
        ]
    return "\n".join(lines) + "\n"


def _parse_cif_contacts(cif_path: str, ec_res_set: set[int], has_tm: bool) -> dict[str, Any]:
    """Compute <=5 A heavy-atom contacts and 3D membrane-slab clearance on multi-TM targets."""
    import gemmi
    import numpy as np
    from scipy.spatial import cKDTree

    st = gemmi.read_structure(cif_path)
    model = st[0]
    t_xyz, t_res = [], []
    b_xyz = []
    t_ec_ca, t_tm_ca, b_ca = [], [], []
    for ch in model:
        is_target = ch.name == "A"
        for res in ch:
            if res.het_flag == "H":
                continue
            rnum = res.seqid.num
            for atom in res:
                if atom.element.name in ("H", "D"):
                    continue
                pos = (atom.pos.x, atom.pos.y, atom.pos.z)
                if is_target:
                    t_xyz.append(pos)
                    t_res.append(rnum)
                    if atom.name == "CA":
                        (t_ec_ca if rnum in ec_res_set else t_tm_ca).append(pos)
                else:
                    b_xyz.append(pos)
                    if atom.name == "CA":
                        b_ca.append(pos)
    if not t_xyz or not b_xyz:
        return {
            "n_contacts": 0, "n_ec_contacts": 0, "frac_ec": 0.0, "ec_contacts": [],
            "in_slab_frac": 0.0, "lipid_clash_frac": 0.0, "membrane_valid": False,
        }
    tree = cKDTree(np.asarray(b_xyz, dtype=np.float32))
    dists, _ = tree.query(np.asarray(t_xyz, dtype=np.float32), distance_upper_bound=5.0)
    hit = {t_res[i] for i, d in enumerate(dists) if d <= 5.0}
    ec_hit = sorted(r for r in hit if r in ec_res_set)
    frac_ec = len(ec_hit) / len(hit) if hit else 0.0

    # 3D membrane-slab check for multi-TM targets using TM->EC axis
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

    # Valid extracellular binding:
    # - 1-TM (cropped ECD): >=4 EC contacts
    # - multi-TM: >=4 EC contacts, <=5% lipid-facing slab clash, <=15% total slab penetration
    if has_tm:
        mem_valid = bool(len(ec_hit) >= 4 and lipid_clash_frac <= 0.05 and in_slab_frac <= 0.15)
    else:
        mem_valid = bool(len(ec_hit) >= 4)

    return {
        "n_contacts": len(hit),
        "n_ec_contacts": len(ec_hit),
        "frac_ec": round(frac_ec, 3),
        "ec_contacts": ec_hit,
        "in_slab_frac": round(in_slab_frac, 3),
        "lipid_clash_frac": round(lipid_clash_frac, 3),
        "membrane_valid": mem_valid,
    }


def _expand_ranges(rng_str: str) -> set[int]:
    out = set()
    if not rng_str:
        return out
    for part in rng_str.split(","):
        part = part.strip()
        if not part:
            continue
        if ".." in part:
            a, b = part.split("..", 1)
            out.update(range(int(a), int(b) + 1))
        else:
            out.add(int(part))
    return out


@app.function(
    image=bg_image,
    volumes={"/vol": vol, "/cache": bg_cache},
    gpu="L40S",
    timeout=7200,
    cpu=4.0,
    memory=32768,
    max_containers=32,
    retries=2,
)
def run_boltzgen_one(
    entry: dict[str, Any],
    modality: str,
    num_designs: int = 40,
    budget: int = 10,
    out_tag: str = "v1",
) -> dict[str, Any]:
    import glob
    import json
    import shutil
    import subprocess
    import tempfile
    import time

    import numpy as np
    import pandas as pd
    import torch

    # Fail fast & evict container if Modal scheduled us onto a host with wedged CUDA
    try:
        if not torch.cuda.is_available():
            raise RuntimeError("torch.cuda.is_available() is False")
        _ = torch.zeros(1, device="cuda")
    except Exception as exc:
        try:
            modal.experimental.stop_fetching_inputs()
        except Exception:
            pass
        raise RuntimeError(f"Broken CUDA container, evicting for retry: {exc}") from exc

    cid = entry["candidate_id"]
    sym = entry["gene_symbol"]
    out_dir = f"/vol/boltzgen_{out_tag}/{modality}"
    os.makedirs(out_dir, exist_ok=True)
    out_json = f"{out_dir}/{cid}.json"
    if os.path.exists(out_json):
        existing = json.load(open(out_json))
        if existing.get("status") == "ok":
            return existing

    protocol = "nanobody-anything" if modality == "vhh" else "protein-anything"
    t0 = time.time()

    with tempfile.TemporaryDirectory() as td:
        local_pdb = os.path.join(td, f"{cid}.pdb")
        shutil.copyfile(entry["cropped_pdb"], local_pdb)
        yaml_path = os.path.join(td, "design.yaml")
        yaml_str = _build_yaml(
            local_pdb,
            modality,
            entry.get("ec_ranges_new", ""),
            entry.get("non_ec_ranges_new", ""),
        )
        open(yaml_path, "w").write(yaml_str)
        run_out = os.path.join(td, "out")

        cmd = [
            "boltzgen",
            "run",
            yaml_path,
            "--output",
            run_out,
            "--protocol",
            protocol,
            "--num_designs",
            str(num_designs),
            "--budget",
            str(min(budget, num_designs)),
            "--cache",
            "/cache/boltzgen",
            "--devices",
            "1",
            "--num_workers",
            "2",
        ]
        # For multi-TM, also enforce binding-site contact in filtering if supported
        p = subprocess.run(cmd, capture_output=True, text=True)
        secs = round(time.time() - t0, 1)

        # Locate metrics CSV (all_designs_metrics.csv or aggregate_metrics_analyze.csv)
        csv_cands = (
            glob.glob(f"{run_out}/final_ranked_designs/all_designs_metrics.csv")
            + glob.glob(f"{run_out}/**/all_designs_metrics.csv", recursive=True)
            + glob.glob(f"{run_out}/**/aggregate_metrics_analyze.csv", recursive=True)
        )
        if p.returncode != 0 and not csv_cands:
            rec = {
                "candidate_id": cid,
                "gene_symbol": sym,
                "modality": modality,
                "tm_class": entry.get("tm_class"),
                "panel_stratum": entry.get("panel_stratum"),
                "status": "error",
                "rc": p.returncode,
                "secs": secs,
                "stderr_tail": (p.stdout + "\n" + p.stderr)[-1500:],
            }
            json.dump(rec, open(out_json, "w"), indent=2)
            vol.commit()
            print(f"[boltzgen ERR] {cid} ({sym}) {modality} rc={p.returncode} {secs}s", flush=True)
            return rec

        df = pd.read_csv(csv_cands[0])
        cols = list(df.columns)

        # Locate refolded complex CIFs for exact post-hoc EC contact verification
        refold_cifs = {}
        for cif in glob.glob(f"{run_out}/intermediate_designs_inverse_folded/refold_cif/*.cif"):
            stem = os.path.splitext(os.path.basename(cif))[0]
            refold_cifs[stem] = cif
        if not refold_cifs:
            for cif in glob.glob(f"{run_out}/final_ranked_designs/**/*.cif", recursive=True):
                stem = os.path.splitext(os.path.basename(cif))[0]
                refold_cifs[stem] = cif

        ec_set = _expand_ranges(entry.get("ec_ranges_new", ""))
        has_tm = bool(entry.get("non_ec_ranges_new"))
        new_to_old = entry.get("new_to_old") or {}

        # Extract per-design records
        id_col = next((c for c in ("id", "file_name", "design_id") if c in df.columns), None)
        iptm_col = next((c for c in ("design_to_target_iptm", "iptm", "iptm_design_to_target") if c in df.columns), None)
        pae_col = next((c for c in ("min_design_to_target_pae", "min_interaction_pae", "interaction_pae") if c in df.columns), None)
        ptm_col = next((c for c in ("design_ptm", "ptm") if c in df.columns), None)
        rmsd_col = next((c for c in ("filter_rmsd", "bb_rmsd") if c in df.columns), None)
        rmsd_des_col = next((c for c in ("filter_rmsd_design", "design_rmsd") if c in df.columns), None)
        sasa_col = next((c for c in ("delta_sasa_refolded", "delta_sasa_original") if c in df.columns), None)
        hb_col = next((c for c in ("plip_hbonds_refolded", "plip_hbonds") if c in df.columns), None)
        bg_pass_col = "pass_filters" if "pass_filters" in df.columns else None

        designs = []
        ec_contact_counts: dict[int, int] = {}
        for idx_row, row in df.iterrows():
            did = str(row[id_col]) if id_col else str(idx_row)
            cif_p = refold_cifs.get(did)
            if cif_p is None:
                for st_name, path in refold_cifs.items():
                    if did in st_name or st_name in did:
                        cif_p = path
                        break
            ct = (
                _parse_cif_contacts(cif_p, ec_set, has_tm)
                if cif_p
                else {
                    "n_contacts": 0, "n_ec_contacts": 0, "frac_ec": 0.0, "ec_contacts": [],
                    "in_slab_frac": 0.0, "lipid_clash_frac": 0.0, "membrane_valid": False,
                }
            )
            ec_orig = [int(new_to_old[str(r)]) for r in ct["ec_contacts"] if str(r) in new_to_old]

            iptm = float(row[iptm_col]) if iptm_col and pd.notna(row[iptm_col]) else float("nan")
            pae = float(row[pae_col]) if pae_col and pd.notna(row[pae_col]) else float("nan")
            ptm = float(row[ptm_col]) if ptm_col and pd.notna(row[ptm_col]) else float("nan")
            rmsd = float(row[rmsd_col]) if rmsd_col and pd.notna(row[rmsd_col]) else float("nan")
            rmsd_d = float(row[rmsd_des_col]) if rmsd_des_col and pd.notna(row[rmsd_des_col]) else float("nan")
            sasa = float(row[sasa_col]) if sasa_col and pd.notna(row[sasa_col]) else float("nan")
            hb = float(row[hb_col]) if hb_col and pd.notna(row[hb_col]) else float("nan")
            bg_pass = bool(row[bg_pass_col]) if bg_pass_col and pd.notna(row[bg_pass_col]) else False

            is_ec = bool(ct["membrane_valid"])
            # Boltz-2 calibrated quality tiers (VHH iptm averages ~0.10 lower than minibinders,
            # so we track BOTH iptm>=0.50/pae<=8.0 and iptm>=0.60/pae<=6.0 AND continuous top-5 metrics!)
            pass_strict = (iptm >= 0.60) and (pae <= 6.0) and (np.isnan(rmsd_d) or rmsd_d <= 2.5)
            pass_mod = (iptm >= 0.50) and (pae <= 8.0) and (np.isnan(rmsd_d) or rmsd_d <= 3.0)
            if pass_mod and is_ec:
                for r_o in ec_orig:
                    ec_contact_counts[r_o] = ec_contact_counts.get(r_o, 0) + 1

            designs.append({
                "id": did,
                "iptm": round(iptm, 4) if not np.isnan(iptm) else None,
                "min_pae": round(pae, 3) if not np.isnan(pae) else None,
                "design_ptm": round(ptm, 4) if not np.isnan(ptm) else None,
                "rmsd": round(rmsd, 3) if not np.isnan(rmsd) else None,
                "rmsd_design": round(rmsd_d, 3) if not np.isnan(rmsd_d) else None,
                "delta_sasa": round(sasa, 1) if not np.isnan(sasa) else None,
                "hbonds": round(hb, 1) if not np.isnan(hb) else None,
                "bg_pass": bg_pass,
                "n_contacts": ct["n_contacts"],
                "n_ec_contacts": ct["n_ec_contacts"],
                "frac_ec": ct["frac_ec"],
                "in_slab_frac": ct["in_slab_frac"],
                "lipid_clash_frac": ct["lipid_clash_frac"],
                "is_ec": is_ec,
                "pass_strict": pass_strict,
                "pass_mod": pass_mod,
                "pass_strict_ec": bool(pass_strict and is_ec),
                "pass_mod_ec": bool(pass_mod and is_ec),
                "pass_bg_ec": bool(bg_pass and is_ec),
            })

        # Save top 3 EC-passing (or top 3 overall) refolded CIFs for visual/structural inspection
        cifs_out = f"{out_dir}/top_cifs"
        os.makedirs(cifs_out, exist_ok=True)
        ranked_d = sorted(
            designs,
            key=lambda d: (1 if d["is_ec"] else 0, d["iptm"] if d["iptm"] is not None else -1.0),
            reverse=True,
        )
        for rank_i, d in enumerate(ranked_d[:3]):
            cif_p = refold_cifs.get(d["id"])
            if cif_p and os.path.exists(cif_p):
                shutil.copyfile(cif_p, f"{cifs_out}/{cid}_{modality}_top{rank_i+1}.cif")

        ec_iptms = sorted([d["iptm"] for d in designs if d["is_ec"] and d["iptm"] is not None], reverse=True)
        all_iptms = sorted([d["iptm"] for d in designs if d["iptm"] is not None], reverse=True)
        ec_paes = sorted([d["min_pae"] for d in designs if d["is_ec"] and d["min_pae"] is not None])
        n_tot = len(designs)

        rec = {
            "candidate_id": cid,
            "uniprot_acc": entry.get("uniprot_acc"),
            "gene_symbol": sym,
            "modality": modality,
            "tm_class": entry.get("tm_class"),
            "n_tm": entry.get("n_tm"),
            "panel_stratum": entry.get("panel_stratum"),
            "cropped_aa": entry.get("n_cropped_res"),
            "vhh_pct_v2": entry.get("vhh_pct"),
            "mb_pct_v2": entry.get("mb_pct"),
            "status": "ok",
            "secs": secs,
            "n_designs": n_tot,
            "n_ec_contacting": sum(1 for d in designs if d["is_ec"]),
            "n_pass_strict": sum(1 for d in designs if d["pass_strict"]),
            "n_pass_strict_ec": sum(1 for d in designs if d["pass_strict_ec"]),
            "n_pass_mod_ec": sum(1 for d in designs if d["pass_mod_ec"]),
            "n_pass_bg_ec": sum(1 for d in designs if d["pass_bg_ec"]),
            "mean_lipid_clash": round(float(np.mean([d["lipid_clash_frac"] for d in designs])), 3) if designs else 0.0,
            "mean_in_slab": round(float(np.mean([d["in_slab_frac"] for d in designs])), 3) if designs else 0.0,
            "pass_rate_strict_ec": round(sum(1 for d in designs if d["pass_strict_ec"]) / max(n_tot, 1), 4),
            "pass_rate_mod_ec": round(sum(1 for d in designs if d["pass_mod_ec"]) / max(n_tot, 1), 4),
            "max_iptm_ec": round(ec_iptms[0], 4) if ec_iptms else 0.0,
            "top5_iptm_ec": round(float(np.mean(ec_iptms[:5])), 4) if ec_iptms else 0.0,
            "max_iptm_all": round(all_iptms[0], 4) if all_iptms else 0.0,
            "min_pae_ec": round(ec_paes[0], 3) if ec_paes else 99.0,
            "top5_pae_ec": round(float(np.mean(ec_paes[:5])), 3) if ec_paes else 99.0,
            "ec_contact_counts_orig": {str(k): v for k, v in sorted(ec_contact_counts.items())},
            "metrics_columns": cols,
            "designs": designs,
        }
        json.dump(rec, open(out_json, "w"), indent=2)
        vol.commit()
        print(
            f"[boltzgen OK] {cid} ({sym:8s} {entry.get('tm_class'):8s}) {modality:10s} | "
            f"{secs:5.1f}s | n={n_tot} ec={rec['n_ec_contacting']} "
            f"strictEC={rec['n_pass_strict_ec']} modEC={rec['n_pass_mod_ec']} "
            f"top5_iptm_ec={rec['top5_iptm_ec']:.3f} top5_pae_ec={rec['top5_pae_ec']:.2f}",
            flush=True,
        )
        return rec


@app.function(
    image=bg_image,
    volumes={"/vol": vol, "/cache": bg_cache},
    timeout=7200,
)
def canary_driver(num_designs: int = 20) -> list[dict[str, Any]]:
    import json

    manifest = json.load(open("/vol/panel_v2/manifest.json"))
    # Pick 1 known 1-TM control (CD274 if present) and 1 known multi-TM control (ADRB2 or OXTR)
    one_tm = next((e for e in manifest if e["gene_symbol"] == "CD274"), next(e for e in manifest if e["tm_class"] == "1-TM"))
    multi_tm = next((e for e in manifest if e["gene_symbol"] in ("ADRB2", "OXTR")), next(e for e in manifest if e["tm_class"] == "multi-TM"))
    jobs = [(e, m) for e in (one_tm, multi_tm) for m in ("vhh", "minibinder")]
    print(f"Canary: {[(e['gene_symbol'], e['tm_class'], e['n_cropped_res'], m) for e, m in jobs]}", flush=True)
    out = []
    for res in run_boltzgen_one.starmap([(e, m, num_designs, 10, "canary") for e, m in jobs]):
        out.append({k: v for k, v in res.items() if k not in ("designs", "metrics_columns", "ec_contact_counts_orig")})
    return out


@app.function(
    image=bg_image,
    volumes={"/vol": vol, "/cache": bg_cache},
    timeout=14400,
)
def sweep_driver(num_designs: int = 60, budget: int = 15, out_tag: str = "v1") -> dict[str, Any]:
    import json

    manifest = json.load(open("/vol/panel_v2/manifest.json"))
    all_jobs = [(e, m, num_designs, budget, out_tag) for e in manifest for m in ("vhh", "minibinder")]
    todo = []
    already_ok = 0
    for e, m, nd, bg, tag in all_jobs:
        p = f"/vol/boltzgen_{tag}/{m}/{e['candidate_id']}.json"
        if os.path.exists(p):
            try:
                if json.load(open(p)).get("status") == "ok":
                    already_ok += 1
                    continue
            except Exception:
                pass
        todo.append((e, m, nd, bg, tag))
    print(f"Sweep {out_tag}: {already_ok} already ok, {len(todo)} todo @ {num_designs} designs", flush=True)
    ok = err = 0
    for res in run_boltzgen_one.starmap(todo, return_exceptions=True):
        if isinstance(res, Exception) or (isinstance(res, dict) and res.get("status") != "ok"):
            err += 1
            print(f"  ERR: {res if isinstance(res, Exception) else res.get('candidate_id')}", flush=True)
        else:
            ok += 1
        if (ok + err) % 8 == 0:
            print(f"  progress: {ok+err}/{len(todo)} ok={ok} err={err} (total ok={already_ok+ok}/{len(all_jobs)})", flush=True)
    # Rebuild combined summary across all ok JSONs
    summaries = []
    for e, m, _, _, tag in all_jobs:
        p = f"/vol/boltzgen_{tag}/{m}/{e['candidate_id']}.json"
        if os.path.exists(p):
            d = json.load(open(p))
            if d.get("status") == "ok":
                summaries.append({k: v for k, v in d.items() if k not in ("designs", "metrics_columns", "ec_contact_counts_orig")})
    json.dump(summaries, open(f"/vol/boltzgen_{out_tag}/summary.json", "w"), indent=2)
    vol.commit()
    print(f"SWEEP {out_tag} DONE: new_ok={ok} err={err} total_ok={len(summaries)}/{len(all_jobs)}", flush=True)
    return {"new_ok": ok, "err": err, "total_ok": len(summaries)}
