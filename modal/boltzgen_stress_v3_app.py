"""Paired BoltzGen v0.2.0 VHH vs Minibinder stress-test benchmark on multi-chain quaternary
ion channels & low-end calibration anchors (10 targets x 2 modalities x 40 designs = 800 complexes):
  - Nav1.7 (SCN9A) & Nav1.8 (SCN10A) intact 4-domain S5-P-S6 pore + EC turret rings
  - 4 biological Schweke C4 tetramers (KCNN2, TRPV3, TRPV1, KCNA3)
  - 2 olfactory receptors (OR51E2, OR2H2) + 2 disordered 1-TM ECDs (SDC1, ARMH4)

Uses L40S for <=700 aa targets and A100-80GB for ~1,000+ aa C4 tetramer complexes.

Usage:
    uv run --with modal modal run --detach modal/boltzgen_stress_v3_app.py::stress_sweep_driver
"""

from __future__ import annotations

import os
from typing import Any

import modal

app = modal.App("surfaceome-boltzgen-stress-v3")
vol = modal.Volume.from_name("surfaceome-ligandability")
bg_cache = modal.Volume.from_name("boltzgen-cache")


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


def _build_multichain_yaml(target_pdb: str, modality: str, chains_meta: dict[str, dict[str, Any]], has_tm: bool) -> str:
    lines = ["entities:"]
    if modality == "minibinder":
        lines += [
            "  - protein:",
            "      id: Z",
            "      sequence: 65..100",
        ]
    lines += [
        "  - file:",
        f"      path: {target_pdb}",
        "      include:",
    ]
    for ch in sorted(chains_meta.keys()):
        lines += [
            "        - chain:",
            f"            id: {ch}",
        ]
    if has_tm:
        bt_lines = []
        for ch in sorted(chains_meta.keys()):
            ec_r = chains_meta[ch].get("ec_ranges") or ""
            non_r = chains_meta[ch].get("non_ec_ranges") or ""
            if ec_r and non_r:
                bt_lines += [
                    "        - chain:",
                    f"            id: {ch}",
                    f"            binding: {ec_r}",
                    f"            not_binding: {non_r}",
                ]
        if bt_lines:
            lines.append("      binding_types:")
            lines.extend(bt_lines)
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


def _parse_multichain_cif(
    cif_path: str,
    chains_meta: dict[str, dict[str, Any]],
    has_tm: bool,
) -> dict[str, Any]:
    import gemmi
    import numpy as np
    from scipy.spatial import cKDTree

    target_chains = set(chains_meta.keys())
    ec_pairs: set[tuple[str, int]] = set()
    for ch, cm in chains_meta.items():
        for r in _expand_ranges(cm.get("ec_ranges") or ""):
            ec_pairs.add((ch, r))

    st = gemmi.read_structure(cif_path)
    model = st[0]
    t_xyz, t_key = [], []
    b_xyz = []
    t_ec_ca, t_tm_ca, b_ca = [], [], []
    for ch in model:
        is_target = ch.name in target_chains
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
                    t_key.append((ch.name, rnum))
                    if atom.name == "CA":
                        (t_ec_ca if (ch.name, rnum) in ec_pairs else t_tm_ca).append(pos)
                else:
                    b_xyz.append(pos)
                    if atom.name == "CA":
                        b_ca.append(pos)
    if not t_xyz or not b_xyz:
        return {
            "n_contacts": 0, "n_ec_contacts": 0, "frac_ec": 0.0, "ec_contacts_orig": [],
            "in_slab_frac": 0.0, "lipid_clash_frac": 0.0, "membrane_valid": False,
        }

    tree = cKDTree(np.asarray(b_xyz, dtype=np.float32))
    dists, _ = tree.query(np.asarray(t_xyz, dtype=np.float32), distance_upper_bound=5.0)
    hit = {t_key[i] for i, d in enumerate(dists) if d <= 5.0}
    ec_hit = sorted(k for k in hit if k in ec_pairs)
    frac_ec = len(ec_hit) / len(hit) if hit else 0.0

    ec_orig = sorted({
        int(chains_meta[ch]["new_to_orig"][str(r)])
        for ch, r in ec_hit
        if str(r) in (chains_meta[ch].get("new_to_orig") or {})
    })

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

    mem_valid = bool(len(ec_hit) >= 4 and lipid_clash_frac <= 0.05 and in_slab_frac <= 0.15) if has_tm else bool(len(ec_hit) >= 4)
    return {
        "n_contacts": len(hit),
        "n_ec_contacts": len(ec_hit),
        "frac_ec": round(frac_ec, 3),
        "ec_contacts_orig": ec_orig,
        "in_slab_frac": round(in_slab_frac, 3),
        "lipid_clash_frac": round(lipid_clash_frac, 3),
        "membrane_valid": mem_valid,
    }


def _execute_stress_target(entry: dict[str, Any], modality: str, num_designs: int = 40) -> dict[str, Any]:
    import glob
    import json
    import shutil
    import subprocess
    import tempfile
    import time

    import numpy as np
    import pandas as pd
    import torch

    try:
        if not torch.cuda.is_available():
            raise RuntimeError("CUDA unavailable")
        _ = torch.zeros(1, device="cuda")
    except Exception as exc:
        try:
            modal.experimental.stop_fetching_inputs()
        except Exception:
            pass
        raise RuntimeError(f"Broken CUDA container: {exc}") from exc

    tid = entry["target_id"]
    out_dir = f"/vol/boltzgen_stress_v3/{modality}"
    os.makedirs(out_dir, exist_ok=True)
    out_json = f"{out_dir}/{tid}.json"
    if os.path.exists(out_json):
        d = json.load(open(out_json))
        if d.get("status") == "ok":
            return {k: v for k, v in d.items() if k != "designs"}

    protocol = "nanobody-anything" if modality == "vhh" else "protein-anything"
    t0 = time.time()
    src_pdb = f"/vol/stress_panel_v3/pdbs/{tid}.pdb"
    chains_meta = entry["chains"]
    has_tm = bool(entry["has_tm"])

    with tempfile.TemporaryDirectory() as td:
        local_pdb = os.path.join(td, f"{tid}.pdb")
        shutil.copyfile(src_pdb, local_pdb)
        yaml_path = os.path.join(td, "design.yaml")
        open(yaml_path, "w").write(_build_multichain_yaml(local_pdb, modality, chains_meta, has_tm))
        run_out = os.path.join(td, "out")

        cmd = [
            "boltzgen", "run", yaml_path,
            "--output", run_out,
            "--protocol", protocol,
            "--num_designs", str(num_designs),
            "--budget", "10",
            "--cache", "/cache/boltzgen",
            "--devices", "1",
            "--num_workers", "2",
        ]
        p = subprocess.run(cmd, capture_output=True, text=True)
        secs = round(time.time() - t0, 1)

        csv_cands = (
            glob.glob(f"{run_out}/final_ranked_designs/all_designs_metrics.csv")
            + glob.glob(f"{run_out}/**/all_designs_metrics.csv", recursive=True)
            + glob.glob(f"{run_out}/**/aggregate_metrics_analyze.csv", recursive=True)
        )
        if p.returncode != 0 and not csv_cands:
            rec = {
                "target_id": tid, "gene_symbol": entry["gene_symbol"], "modality": modality,
                "category": entry["category"], "status": "error", "rc": p.returncode,
                "secs": secs, "stderr_tail": (p.stdout + "\n" + p.stderr)[-1500:],
            }
            json.dump(rec, open(out_json, "w"), indent=2)
            vol.commit()
            print(f"[stress ERR] {tid} {modality} rc={p.returncode} {secs}s", flush=True)
            return rec

        df = pd.read_csv(csv_cands[0])
        refold_cifs = {}
        for cif in glob.glob(f"{run_out}/intermediate_designs_inverse_folded/refold_cif/*.cif"):
            refold_cifs[os.path.splitext(os.path.basename(cif))[0]] = cif
        if not refold_cifs:
            for cif in glob.glob(f"{run_out}/final_ranked_designs/**/*.cif", recursive=True):
                refold_cifs[os.path.splitext(os.path.basename(cif))[0]] = cif

        id_col = next((c for c in ("id", "file_name", "design_id") if c in df.columns), None)
        iptm_col = next((c for c in ("design_to_target_iptm", "iptm", "iptm_design_to_target") if c in df.columns), None)
        pae_col = next((c for c in ("min_design_to_target_pae", "min_interaction_pae", "interaction_pae") if c in df.columns), None)
        rmsd_des_col = next((c for c in ("filter_rmsd_design", "design_rmsd") if c in df.columns), None)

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
            ct = _parse_multichain_cif(cif_p, chains_meta, has_tm) if cif_p else {
                "n_contacts": 0, "n_ec_contacts": 0, "frac_ec": 0.0, "ec_contacts_orig": [],
                "in_slab_frac": 0.0, "lipid_clash_frac": 0.0, "membrane_valid": False,
            }
            iptm = float(row[iptm_col]) if iptm_col and pd.notna(row[iptm_col]) else float("nan")
            pae = float(row[pae_col]) if pae_col and pd.notna(row[pae_col]) else float("nan")
            rmsd_d = float(row[rmsd_des_col]) if rmsd_des_col and pd.notna(row[rmsd_des_col]) else float("nan")

            is_ec = bool(ct["membrane_valid"])
            pass_strict = (iptm >= 0.60) and (pae <= 6.0) and (np.isnan(rmsd_d) or rmsd_d <= 2.5)
            pass_mod = (iptm >= 0.50) and (pae <= 8.0) and (np.isnan(rmsd_d) or rmsd_d <= 3.0)
            pass_ip40 = (iptm >= 0.40) and is_ec
            if pass_ip40:
                for r_o in ct["ec_contacts_orig"]:
                    ec_contact_counts[r_o] = ec_contact_counts.get(r_o, 0) + 1

            designs.append({
                "id": did,
                "iptm": round(iptm, 4) if not np.isnan(iptm) else None,
                "min_pae": round(pae, 3) if not np.isnan(pae) else None,
                "rmsd_design": round(rmsd_d, 3) if not np.isnan(rmsd_d) else None,
                "n_contacts": ct["n_contacts"],
                "n_ec_contacts": ct["n_ec_contacts"],
                "frac_ec": ct["frac_ec"],
                "ec_contacts_orig": ct["ec_contacts_orig"],
                "in_slab_frac": ct["in_slab_frac"],
                "lipid_clash_frac": ct["lipid_clash_frac"],
                "is_ec": is_ec,
                "pass_strict_ec": bool(pass_strict and is_ec),
                "pass_mod_ec": bool(pass_mod and is_ec),
                "pass_ip40_ec": pass_ip40,
            })

    ec_valid = [d for d in designs if d["is_ec"] and d["iptm"] is not None]
    iptms_ec = sorted([d["iptm"] for d in ec_valid], reverse=True)
    iptms_all = sorted([d["iptm"] for d in designs if d["iptm"] is not None], reverse=True)

    rec = {
        "target_id": tid,
        "gene_symbol": entry["gene_symbol"],
        "uniprot_acc": entry["uniprot_acc"],
        "category": entry["category"],
        "tm_class": entry["tm_class"],
        "total_aa": entry["total_aa"],
        "total_ec_aa": entry["total_ec_aa"],
        "modality": modality,
        "status": "ok",
        "secs": secs,
        "n_designs": len(designs),
        "n_ec_valid": len(ec_valid),
        "ec_valid_frac": round(len(ec_valid) / max(1, len(designs)), 3),
        "mean_lipid_clash": round(float(np.mean([d["lipid_clash_frac"] for d in designs])), 3) if designs else 0.0,
        "n_pass_ip40_ec": sum(1 for d in designs if d["pass_ip40_ec"]),
        "n_pass_mod_ec": sum(1 for d in designs if d["pass_mod_ec"]),
        "n_pass_strict_ec": sum(1 for d in designs if d["pass_strict_ec"]),
        "max_iptm_all": round(iptms_all[0], 4) if iptms_all else 0.0,
        "max_iptm_ec": round(iptms_ec[0], 4) if iptms_ec else 0.0,
        "top5_iptm_ec": round(float(np.mean(iptms_ec[:5])), 4) if iptms_ec else 0.0,
        "ec_contact_counts_orig": ec_contact_counts,
        "designs": designs,
    }
    json.dump(rec, open(out_json, "w"))
    vol.commit()
    print(
        f"[stress OK] {tid:20s} {modality:10s} n={len(designs)} ec_valid={len(ec_valid)} "
        f"clash={rec['mean_lipid_clash']:.2f} top5_ec={rec['top5_iptm_ec']:.3f} "
        f"ip40={rec['n_pass_ip40_ec']} mod={rec['n_pass_mod_ec']} strict={rec['n_pass_strict_ec']} ({secs}s)",
        flush=True,
    )
    return {k: v for k, v in rec.items() if k != "designs"}


@app.function(
    image=bg_image,
    volumes={"/vol": vol, "/cache": bg_cache},
    gpu="L40S",
    timeout=7200,
    cpu=4.0,
    memory=32768,
    max_containers=14,
    retries=2,
)
def run_stress_l40s(job: tuple[dict[str, Any], str, int]) -> dict[str, Any]:
    return _execute_stress_target(job[0], job[1], job[2])


@app.function(
    image=bg_image,
    volumes={"/vol": vol, "/cache": bg_cache},
    gpu="A100-80GB",
    timeout=7200,
    cpu=4.0,
    memory=49152,
    max_containers=10,
    retries=2,
)
def run_stress_a100(job: tuple[dict[str, Any], str, int]) -> dict[str, Any]:
    return _execute_stress_target(job[0], job[1], job[2])


@app.function(
    image=bg_image,
    volumes={"/vol": vol},
    timeout=7200,
)
def stress_sweep_driver(num_designs: int = 40) -> dict[str, Any]:
    import json

    targets = json.load(open("/vol/stress_panel_v3/manifest.json"))["targets"]
    jobs_l40s = []
    jobs_a100 = []
    for t in targets:
        for mod in ("vhh", "minibinder"):
            if t["total_aa"] >= 700:
                jobs_a100.append((t, mod, num_designs))
            else:
                jobs_l40s.append((t, mod, num_designs))

    print(f"[stress-driver] Dispatching {len(jobs_l40s)} L40S jobs + {len(jobs_a100)} A100-80GB jobs...", flush=True)
    # Run both pools in parallel via spawn/get
    h_l40s = [run_stress_l40s.spawn(j) for j in jobs_l40s]
    h_a100 = [run_stress_a100.spawn(j) for j in jobs_a100]
    results = []
    for h in h_l40s + h_a100:
        try:
            results.append(h.get())
        except Exception as exc:
            results.append({"status": f"exc:{str(exc)[:120]}"})
    ok = sum(1 for r in results if r.get("status") == "ok")
    print(f"[stress-driver] DONE: ok={ok}/{len(results)}", flush=True)
    return {"total": len(results), "ok": ok, "results": results}


@app.function(
    image=bg_image,
    volumes={"/vol": vol},
    timeout=7200,
)
def tetramer_pair_driver(num_designs: int = 20) -> dict[str, Any]:
    """Run paired VHH vs Minibinder BoltzGen (20 designs each) on the two full 6-TM C4 tetramers
    that directly match our monomeric 48-target benchmark: KCNN2-c4 and TRPV3-c4 (4 runs total)."""
    import json

    targets = [
        t for t in json.load(open("/vol/stress_panel_v3/manifest.json"))["targets"]
        if t["target_id"] in ("stress-KCNN2-c4", "stress-TRPV3-c4")
    ]
    jobs = [(t, mod, num_designs) for t in targets for mod in ("vhh", "minibinder")]
    print(f"[tetramer-pair] Dispatching {len(jobs)} A100-80GB jobs ({num_designs} designs each)...", flush=True)
    handles = [run_stress_a100.spawn(j) for j in jobs]
    results = []
    for h in handles:
        try:
            results.append(h.get())
        except Exception as exc:
            results.append({"status": f"exc:{str(exc)[:120]}"})
    ok = sum(1 for r in results if r.get("status") == "ok")
    print(f"[tetramer-pair] DONE: ok={ok}/{len(results)}", flush=True)
    return {"total": len(results), "ok": ok, "results": results}
