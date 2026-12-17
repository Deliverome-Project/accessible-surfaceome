"""Analyze the 16-target x 2-epitope (32 runs) RFantibody cross-engine + within-protein
high-vs-low epitope validation benchmark.

Tests two publication-grade claims:
  1. Within-protein broad epitope validation: Do our v3.0 predicted HIGH epitopes yield
     better RFantibody outcomes (lower top5_iPAE, lower min_iPAE, higher membrane-valid
     docking, more iPAE<10/12 hits) than predicted LOW epitopes on the SAME 16 proteins?
     (Paired Wilcoxon signed-rank test + win rate).
  2. Cross-engine independence (RFantibody vs BoltzGen):
     - Does VHH maintain strong membrane-valid EC docking on intact multi-TM targets in
       RFantibody (independent of BoltzGen)?
     - Does RFantibody target-level performance correlate with BoltzGen VHH performance
       and our v3.0 epitope logit?
"""

from __future__ import annotations

import argparse
import collections as C
import csv
import glob
import json
from pathlib import Path

import numpy as np
from scipy import stats


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--rfab-dir", required=True)
    ap.add_argument("--boltzgen-48-tsv", default="data/analysis/ligandability_v2/boltzgen_paired_48.tsv")
    ap.add_argument("--out-dir", default="data/analysis/ligandability_v3")
    args = ap.parse_args()

    out_dir = Path(args.out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)

    bg_by_cid = {r["candidate_id"]: r for r in csv.DictReader(open(args.boltzgen_48_tsv), delimiter="\t")}

    by_cid: dict[str, dict[str, dict]] = C.defaultdict(dict)
    all_runs = []
    for fp in sorted(glob.glob(str(Path(args.rfab_dir) / "*.json"))):
        d = json.load(open(fp))
        if d.get("status") != "ok":
            continue
        by_cid[d["candidate_id"]][d["epitope_role"]] = d
        all_runs.append(d)

    # Export clean per-run TSV
    rows = []
    for d in sorted(all_runs, key=lambda x: (x["tm_class"], x["gene_symbol"], x["epitope_role"])):
        bg = bg_by_cid.get(d["candidate_id"], {})
        rows.append({
            "run_id": d["run_id"],
            "candidate_id": d["candidate_id"],
            "gene_symbol": d["gene_symbol"],
            "uniprot_acc": d["uniprot_acc"],
            "tm_class": d["tm_class"],
            "epitope_role": d["epitope_role"],
            "epitope_id": d.get("epitope_id", ""),
            "vhh_top5_logit": d.get("vhh_top5_logit", ""),
            "vhh_mean_pct": d.get("vhh_mean_pct", ""),
            "n_designs": d["n_designs"],
            "mem_valid_ec_frac": d["mem_valid_ec_frac"],
            "on_target_ec_frac": d["on_target_ec_frac"],
            "mean_lipid_clash": d["mean_lipid_clash"],
            "min_ipae_ec": d["min_ipae_ec"],
            "top5_ipae_ec": d["top5_ipae_ec"],
            "n_pass_ipae10_ec": d["n_pass_ipae10_ec"],
            "n_pass_ipae12_ec": d["n_pass_ipae12_ec"],
            "n_pass_strict_ec": d["n_pass_strict_ec"],
            "bg_vhh_top5_iptm_ec": bg.get("bg_vhh_top5_iptm_ec", ""),
            "bg_mb_top5_iptm_ec": bg.get("bg_mb_top5_iptm_ec", ""),
            "bg_vhh_ec_frac": bg.get("bg_vhh_ec_frac", ""),
            "bg_mb_ec_frac": bg.get("bg_mb_ec_frac", ""),
        })

    if rows:
        with open(out_dir / "rfantibody_cross_engine_32.tsv", "w", newline="") as fh:
            w = csv.DictWriter(fh, fieldnames=list(rows[0].keys()), delimiter="\t")
            w.writeheader()
            w.writerows(rows)

    # Paired within-protein analysis (HIGH vs LOW epitope on the SAME target)
    pairs = [(cid, pair["high"], pair["low"]) for cid, pair in sorted(by_cid.items()) if "high" in pair and "low" in pair]
    hi_ipae = np.array([hi["top5_ipae_ec"] for _, hi, _ in pairs])
    lo_ipae = np.array([lo["top5_ipae_ec"] for _, _, lo in pairs])
    hi_min = np.array([hi["min_ipae_ec"] for _, hi, _ in pairs])
    lo_min = np.array([lo["min_ipae_ec"] for _, _, lo in pairs])
    hi_mv = np.array([hi["mem_valid_ec_frac"] for _, hi, _ in pairs])
    lo_mv = np.array([lo["mem_valid_ec_frac"] for _, _, lo in pairs])
    hi_p10 = np.array([hi["n_pass_ipae10_ec"] for _, hi, _ in pairs])
    lo_p10 = np.array([lo["n_pass_ipae10_ec"] for _, _, lo in pairs])
    hi_p12 = np.array([hi["n_pass_ipae12_ec"] for _, hi, _ in pairs])
    lo_p12 = np.array([lo["n_pass_ipae12_ec"] for _, _, lo in pairs])

    def _wilcoxon(a, b):
        diff = a - b
        if np.all(diff == 0):
            return 1.0
        return float(stats.wilcoxon(a, b)[1])

    summary = {
        "n_completed_runs": len(all_runs),
        "n_paired_targets": len(pairs),
        "within_protein_high_vs_low": {
            "high_mean_top5_ipae": round(float(hi_ipae.mean()), 3),
            "low_mean_top5_ipae": round(float(lo_ipae.mean()), 3),
            "high_beats_low_top5_ipae": f"{int((hi_ipae < lo_ipae).sum())}/{len(pairs)}",
            "wilcoxon_p_top5_ipae": round(_wilcoxon(hi_ipae, lo_ipae), 4),
            "high_mean_min_ipae": round(float(hi_min.mean()), 3),
            "low_mean_min_ipae": round(float(lo_min.mean()), 3),
            "high_beats_low_min_ipae": f"{int((hi_min < lo_min).sum())}/{len(pairs)}",
            "high_mean_mem_valid_frac": round(float(hi_mv.mean()), 3),
            "low_mean_mem_valid_frac": round(float(lo_mv.mean()), 3),
            "wilcoxon_p_mem_valid": round(_wilcoxon(hi_mv, lo_mv), 4),
            "total_ipae10_hits_high": int(hi_p10.sum()),
            "total_ipae10_hits_low": int(lo_p10.sum()),
            "total_ipae12_hits_high": int(hi_p12.sum()),
            "total_ipae12_hits_low": int(lo_p12.sum()),
        },
        "by_tm_class": {},
    }

    for tmc in ("1-TM", "multi-TM"):
        sub = [d for d in all_runs if d["tm_class"] == tmc]
        sub_hi = [d for d in sub if d["epitope_role"] == "high"]
        if not sub:
            continue
        summary["by_tm_class"][tmc] = {
            "n_runs": len(sub),
            "mean_mem_valid_ec_frac": round(float(np.mean([d["mem_valid_ec_frac"] for d in sub])), 3),
            "mean_lipid_clash": round(float(np.mean([d["mean_lipid_clash"] for d in sub])), 3),
            "high_mean_mem_valid_ec_frac": round(float(np.mean([d["mem_valid_ec_frac"] for d in sub_hi])), 3) if sub_hi else None,
            "high_mean_top5_ipae": round(float(np.mean([d["top5_ipae_ec"] for d in sub_hi])), 3) if sub_hi else None,
            "targets_with_ipae10_hit": sum(1 for cid, p in by_cid.items() if any(r["tm_class"] == tmc and r["n_pass_ipae10_ec"] > 0 for r in p.values())),
        }

    # Cross-engine correlation: RFantibody best_top5_iPAE vs BoltzGen VHH top5_iptm_ec (expect negative rho since lower iPAE = better!)
    bg_v, rf_best = [], []
    for cid, p in by_cid.items():
        if cid in bg_by_cid:
            best_ipae = min(r["top5_ipae_ec"] for r in p.values())
            bg_v.append(float(bg_by_cid[cid]["bg_vhh_top5_iptm_ec"]))
            rf_best.append(best_ipae)
    if len(bg_v) >= 5:
        rho, pv = stats.spearmanr(bg_v, rf_best)
        summary["cross_engine_boltzgen_vs_rfab"] = {
            "n_targets": len(bg_v),
            "spearman_rho_bg_iptm_vs_rf2_ipae": round(float(rho), 3),
            "p_value": round(float(pv), 4),
        }

    with open(out_dir / "rfantibody_cross_engine_summary.json", "w") as fh:
        json.dump(summary, fh, indent=2)
    print(json.dumps(summary, indent=2))
    print("\n=== Per-Target High vs Low RFantibody Table ===")
    for cid, hi, lo in pairs:
        print(
            f"{hi['gene_symbol']:9s} {hi['tm_class']:8s} | "
            f"HIGH: mv={hi['mem_valid_ec_frac']:.2f} top5={hi['top5_ipae_ec']:5.2f} min={hi['min_ipae_ec']:5.2f} p10={hi['n_pass_ipae10_ec']:2d} | "
            f"LOW : mv={lo['mem_valid_ec_frac']:.2f} top5={lo['top5_ipae_ec']:5.2f} min={lo['min_ipae_ec']:5.2f} p10={lo['n_pass_ipae10_ec']:2d}"
        )


if __name__ == "__main__":
    main()
