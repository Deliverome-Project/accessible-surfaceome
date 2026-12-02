"""Analyze the paired 48-target BoltzGen VHH vs Minibinder calibration sweep
against v2 L1 structural tracks, SAbDab ground truth, and Bindome (BindCraft).

Usage:
    uv run python scripts/ligandability/analyze_boltzgen_benchmark.py \
        --boltzgen-dir <downloaded boltzgen_v1/> \
        --panel data/analysis/ligandability_v2/panel_48_v2.tsv \
        --out-dir data/analysis/ligandability_v2
"""

from __future__ import annotations

import argparse
import csv
import glob
import json
import math
from pathlib import Path
from typing import Any

import numpy as np
from scipy import stats


def _safe_spearman(xs: list[float], ys: list[float]) -> dict[str, Any]:
    pairs = [(x, y) for x, y in zip(xs, ys) if not (math.isnan(x) or math.isnan(y))]
    if len(pairs) < 5:
        return {"n": len(pairs), "rho": None, "p": None}
    a, b = zip(*pairs)
    if len(set(a)) < 2 or len(set(b)) < 2:
        return {"n": len(pairs), "rho": None, "p": None}
    rho, p = stats.spearmanr(a, b)
    return {"n": len(pairs), "rho": round(float(rho), 3), "p": float(f"{p:.2e}")}


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--boltzgen-dir", required=True)
    ap.add_argument("--panel", required=True)
    ap.add_argument("--out-dir", required=True)
    args = ap.parse_args()

    bg_dir = Path(args.boltzgen_dir)
    out_dir = Path(args.out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)

    panel = {
        r["candidate_id"]: r
        for r in csv.DictReader(open(args.panel), delimiter="\t")
    }

    # Load all completed BoltzGen JSONs
    recs: dict[tuple[str, str], dict[str, Any]] = {}
    for mod in ("vhh", "minibinder"):
        for fp in sorted(glob.glob(str(bg_dir / mod / "*.json"))):
            d = json.load(open(fp))
            if d.get("status") == "ok":
                recs[(d["candidate_id"], mod)] = d

    paired_rows = []
    for cid, p in sorted(panel.items()):
        rv = recs.get((cid, "vhh"))
        rm = recs.get((cid, "minibinder"))
        if not rv and not rm:
            continue
        row = {
            "candidate_id": cid,
            "uniprot_acc": p["uniprot_acc"],
            "gene_symbol": p["gene_symbol"],
            "tm_class": p["tm_class"],
            "n_tm": int(p["n_tm"]),
            "panel_stratum": p["panel_stratum"],
            "cropped_aa": int(p["cropped_aa"]),
            "cropped_ec_aa": int(p["cropped_ec_aa"]),
            "v2_vhh_pct": float(p["vhh_pct"]),
            "v2_mb_pct": float(p["mb_pct"]),
            "v2_vhh_minus_mb_pct": float(p["vhh_minus_mb_pct"]),
            "has_exp_vhh": int(p["has_exp_vhh"]),
            "has_exp_fab": int(p["has_exp_fab"]),
            "has_bindome": int(p["has_bindome"]),
            "has_surface_bind": int(p["has_surface_bind"]),
            "best_patch_plddt": float(p["best_patch_plddt"]) if p.get("best_patch_plddt") else float("nan"),
            "best_patch_nglycan_A": float(p["best_patch_nglycan_A"]) if p.get("best_patch_nglycan_A") else float("nan"),
            # VHH BoltzGen outcomes
            "bg_vhh_n": rv["n_designs"] if rv else "",
            "bg_vhh_ec_frac": round(rv["n_ec_contacting"] / max(rv["n_designs"], 1), 3) if rv else "",
            "bg_vhh_lipid_clash": rv.get("mean_lipid_clash", "") if rv else "",
            "bg_vhh_top5_iptm_ec": rv["top5_iptm_ec"] if rv else "",
            "bg_vhh_max_iptm_ec": rv["max_iptm_ec"] if rv else "",
            "bg_vhh_top5_pae_ec": rv["top5_pae_ec"] if rv else "",
            "bg_vhh_pass_mod_ec": rv["n_pass_mod_ec"] if rv else "",
            "bg_vhh_pass_strict_ec": rv["n_pass_strict_ec"] if rv else "",
            "bg_vhh_secs": rv["secs"] if rv else "",
            # Minibinder BoltzGen outcomes
            "bg_mb_n": rm["n_designs"] if rm else "",
            "bg_mb_ec_frac": round(rm["n_ec_contacting"] / max(rm["n_designs"], 1), 3) if rm else "",
            "bg_mb_lipid_clash": rm.get("mean_lipid_clash", "") if rm else "",
            "bg_mb_top5_iptm_ec": rm["top5_iptm_ec"] if rm else "",
            "bg_mb_max_iptm_ec": rm["max_iptm_ec"] if rm else "",
            "bg_mb_top5_pae_ec": rm["top5_pae_ec"] if rm else "",
            "bg_mb_pass_mod_ec": rm["n_pass_mod_ec"] if rm else "",
            "bg_mb_pass_strict_ec": rm["n_pass_strict_ec"] if rm else "",
            "bg_mb_secs": rm["secs"] if rm else "",
        }
        # Also compute EC contact overlap between BoltzGen VHH and BoltzGen Minibinder!
        if rv and rm:
            vc = set(int(k) for k in (rv.get("ec_contact_counts_orig") or {}))
            mc = set(int(k) for k in (rm.get("ec_contact_counts_orig") or {}))
            row["bg_vhh_vs_mb_jaccard"] = round(len(vc & mc) / len(vc | mc), 3) if (vc and mc) else ""
        else:
            row["bg_vhh_vs_mb_jaccard"] = ""
        paired_rows.append(row)

    # Save paired table
    tsv_path = out_dir / "boltzgen_paired_48.tsv"
    if paired_rows:
        with open(tsv_path, "w", newline="") as fh:
            w = csv.DictWriter(fh, fieldnames=list(paired_rows[0].keys()), delimiter="\t", lineterminator="\n")
            w.writeheader()
            w.writerows(paired_rows)

    # Compute summary statistics by topology class and stratum
    both = [r for r in paired_rows if r["bg_vhh_top5_iptm_ec"] != "" and r["bg_mb_top5_iptm_ec"] != ""]
    summary: dict[str, Any] = {
        "n_paired_complete": len(both),
        "total_gpu_hours": round(
            sum(float(r["bg_vhh_secs"]) + float(r["bg_mb_secs"]) for r in both) / 3600.0, 2
        ),
        "est_modal_l40s_usd": round(
            1.95 * sum(float(r["bg_vhh_secs"]) + float(r["bg_mb_secs"]) for r in both) / 3600.0, 2
        ),
        "by_tm_class": {},
        "by_stratum": {},
        "predictive_correlations": {},
    }

    for tmc in ("1-TM", "multi-TM"):
        sub = [r for r in both if r["tm_class"] == tmc]
        if not sub:
            continue
        summary["by_tm_class"][tmc] = {
            "n": len(sub),
            "vhh_med_ec_frac": round(float(np.median([r["bg_vhh_ec_frac"] for r in sub])), 3),
            "mb_med_ec_frac": round(float(np.median([r["bg_mb_ec_frac"] for r in sub])), 3),
            "vhh_med_lipid_clash": round(float(np.median([r["bg_vhh_lipid_clash"] for r in sub])), 3),
            "mb_med_lipid_clash": round(float(np.median([r["bg_mb_lipid_clash"] for r in sub])), 3),
            "vhh_med_top5_iptm_ec": round(float(np.median([r["bg_vhh_top5_iptm_ec"] for r in sub])), 3),
            "mb_med_top5_iptm_ec": round(float(np.median([r["bg_mb_top5_iptm_ec"] for r in sub])), 3),
            "vhh_med_top5_pae_ec": round(float(np.median([r["bg_vhh_top5_pae_ec"] for r in sub])), 2),
            "mb_med_top5_pae_ec": round(float(np.median([r["bg_mb_top5_pae_ec"] for r in sub])), 2),
            "vhh_pct_targets_with_mod_hit": round(100.0 * float(np.mean([r["bg_vhh_pass_mod_ec"] > 0 for r in sub])), 1),
            "mb_pct_targets_with_mod_hit": round(100.0 * float(np.mean([r["bg_mb_pass_mod_ec"] > 0 for r in sub])), 1),
            "vhh_pct_targets_with_strict_hit": round(100.0 * float(np.mean([r["bg_vhh_pass_strict_ec"] > 0 for r in sub])), 1),
            "mb_pct_targets_with_strict_hit": round(100.0 * float(np.mean([r["bg_mb_pass_strict_ec"] > 0 for r in sub])), 1),
            "pct_targets_vhh_beats_mb_iptm": round(100.0 * float(np.mean([r["bg_vhh_top5_iptm_ec"] > r["bg_mb_top5_iptm_ec"] for r in sub])), 1),
        }

    for strat in sorted({r["panel_stratum"] for r in both}):
        sub = [r for r in both if r["panel_stratum"] == strat]
        summary["by_stratum"][strat] = {
            "n": len(sub),
            "vhh_med_top5_iptm_ec": round(float(np.median([r["bg_vhh_top5_iptm_ec"] for r in sub])), 3),
            "mb_med_top5_iptm_ec": round(float(np.median([r["bg_mb_top5_iptm_ec"] for r in sub])), 3),
            "vhh_med_ec_frac": round(float(np.median([r["bg_vhh_ec_frac"] for r in sub])), 3),
            "mb_med_ec_frac": round(float(np.median([r["bg_mb_ec_frac"] for r in sub])), 3),
            "vhh_targets_mod_hit": int(sum(r["bg_vhh_pass_mod_ec"] > 0 for r in sub)),
            "mb_targets_mod_hit": int(sum(r["bg_mb_pass_mod_ec"] > 0 for r in sub)),
        }

    # Predictive correlations: how well do our v2 fast scores predict BoltzGen outcomes?
    for scope_name, sub in [("all", both), ("1-TM", [r for r in both if r["tm_class"] == "1-TM"]), ("multi-TM", [r for r in both if r["tm_class"] == "multi-TM"])]:
        summary["predictive_correlations"][scope_name] = {
            "v2_vhh_pct_vs_bg_vhh_iptm": _safe_spearman([r["v2_vhh_pct"] for r in sub], [r["bg_vhh_top5_iptm_ec"] for r in sub]),
            "v2_mb_pct_vs_bg_mb_iptm": _safe_spearman([r["v2_mb_pct"] for r in sub], [r["bg_mb_top5_iptm_ec"] for r in sub]),
            "v2_diff_vs_bg_vhh_minus_mb_iptm": _safe_spearman(
                [r["v2_vhh_minus_mb_pct"] for r in sub],
                [r["bg_vhh_top5_iptm_ec"] - r["bg_mb_top5_iptm_ec"] for r in sub],
            ),
            "ec_aa_vs_bg_vhh_iptm": _safe_spearman([r["cropped_ec_aa"] for r in sub], [r["bg_vhh_top5_iptm_ec"] for r in sub]),
            "ec_aa_vs_bg_mb_iptm": _safe_spearman([r["cropped_ec_aa"] for r in sub], [r["bg_mb_top5_iptm_ec"] for r in sub]),
            "plddt_vs_bg_vhh_iptm": _safe_spearman([r["best_patch_plddt"] for r in sub], [r["bg_vhh_top5_iptm_ec"] for r in sub]),
            "plddt_vs_bg_mb_iptm": _safe_spearman([r["best_patch_plddt"] for r in sub], [r["bg_mb_top5_iptm_ec"] for r in sub]),
        }

    json.dump(summary, open(out_dir / "boltzgen_benchmark_summary.json", "w"), indent=2)
    print(json.dumps(summary, indent=2))


if __name__ == "__main__":
    main()
