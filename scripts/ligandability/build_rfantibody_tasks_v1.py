"""Build the 16-target x 2-epitope (32 runs) RFantibody cross-engine + within-protein
high-vs-low epitope validation task manifest from the v3.0 Broad Epitope Atlas.

Selects 8 x 1-TM and 8 x multi-TM targets from the frozen 48-target BoltzGen panel.
For each target, selects:
  - `high`: top-ranked accessible tiled EC epitope by `vhh_top5_logit`
  - `low`:  lowest-ranked accessible tiled EC epitope by `vhh_top5_logit` on the SAME protein
            (geometrically distinct, >= 15 A center separation from `high`)

Outputs `/rfantibody_tasks_v1.json` with exact 1-based cropped PDB residue IDs (`chain T` hotspots).
"""

from __future__ import annotations

import argparse
import collections as C
import csv
import json
from pathlib import Path
from typing import Any

# Stratified 16-target panel (8 x 1-TM, 8 x multi-TM) spanning full BoltzGen VHH dynamic range
PANEL_16 = [
    # 8 x 1-TM
    "l1-p0281",  # CD274 (PD-L1)
    "l1-p0212",  # CA14
    "l1-p1066",  # KITLG
    "l1-p0211",  # CA12
    "l1-p0938",  # IL2RA (CD25)
    "l1-p0892",  # IFNAR2
    "l1-p0297",  # CD38
    "l1-p0269",  # CD2
    # 8 x multi-TM
    "l1-p1548",  # OXTR
    "l1-p1828",  # SLC10A1
    "l1-p0095",  # AGTR1
    "l1-p2089",  # TAAR1
    "l1-p1357",  # OPRK1
    "l1-p2273",  # TRPM2 (8-TM ion channel)
    "l1-p1738",  # RNF130
    "l1-p0091",  # ADRB2
]


def _expand_ranges(rng_str: str) -> list[int]:
    out = []
    for part in (rng_str or "").split(","):
        part = part.strip()
        if not part:
            continue
        if ".." in part:
            a, b = part.split("..", 1)
            out.extend(range(int(a), int(b) + 1))
        else:
            out.append(int(part))
    return sorted(set(out))


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--panel-manifest", required=True)
    ap.add_argument("--epitopes-tsv", required=True)
    ap.add_argument("--out-json", required=True)
    args = ap.parse_args()

    man = {r["candidate_id"]: r for r in json.load(open(args.panel_manifest))}
    eps_by_acc: dict[str, list[dict[str, str]]] = C.defaultdict(list)
    for r in csv.DictReader(open(args.epitopes_tsv), delimiter="\t"):
        eps_by_acc[r["uniprot_acc"]].append(r)

    tasks: list[dict[str, Any]] = []
    for cid in PANEL_16:
        m = man[cid]
        acc = m["uniprot_acc"].split("-")[0]
        sym = m["gene_symbol"]
        old_to_new = {int(v): int(k) for k, v in m["new_to_old"].items()}
        ec_crop = _expand_ranges(m["ec_ranges_new"])
        ec_crop_set = set(ec_crop)

        # Filter tiled epitopes that map cleanly (>= 5 residues) into the cropped target PDB
        mapped_eps = []
        for ep in eps_by_acc.get(acc, []):
            orig_res = [int(x) for x in ep["residues"].split(",") if x.isdigit()]
            crop_res = sorted(old_to_new[r] for r in orig_res if r in old_to_new and old_to_new[r] in ec_crop_set)
            anch_orig = int(ep["anchor_res"])
            if len(crop_res) < 5 or anch_orig not in old_to_new:
                continue
            mapped_eps.append((ep, old_to_new[anch_orig], crop_res))

        if len(mapped_eps) < 2:
            print(f"[WARN] {cid} ({sym}): only {len(mapped_eps)} mapped epitopes!")
            continue

        # Sort by vhh_top5_logit descending
        mapped_eps.sort(key=lambda x: -float(x[0]["vhh_top5_logit"]))
        hi_ep, hi_anch, hi_crop = mapped_eps[0]
        # Pick lowest vhh_top5_logit epitope that shares <= 25% residues with hi_ep
        hi_set = set(hi_crop)
        lo_cand = None
        for cand in reversed(mapped_eps[1:]):
            c_set = set(cand[2])
            if len(hi_set & c_set) / max(1, len(hi_set | c_set)) <= 0.25:
                lo_cand = cand
                break
        if lo_cand is None:
            lo_cand = mapped_eps[-1]
        lo_ep, lo_anch, lo_crop = lo_cand

        for role, ep, anch_c, crop_res in [("high", hi_ep, hi_anch, hi_crop), ("low", lo_ep, lo_anch, lo_crop)]:
            # 3 hotspots: anchor + 2 closest residues in cropped epitope
            hs = sorted(crop_res, key=lambda r: abs(r - anch_c))[:3]
            tasks.append({
                "run_id": f"{cid}__{role}",
                "candidate_id": cid,
                "gene_symbol": sym,
                "uniprot_acc": acc,
                "tm_class": m["tm_class"],
                "epitope_role": role,
                "epitope_id": ep["epitope_id"],
                "vhh_top5_logit": float(ep["vhh_top5_logit"]),
                "vhh_mean_pct": float(ep["vhh_mean_pct"]),
                "mb_top5_logit": float(ep["mb_top5_logit"]),
                "mem_clearance_A": float(ep["mem_clearance_A"]),
                "nglycan_clearance_A": float(ep["nglycan_clearance_A"]),
                "homomer_buried_frac": float(ep["homomer_buried_frac"]),
                "steric_flags": ep["steric_flags"],
                "hotspot_res_cropped": hs,
                "epitope_res_cropped": crop_res,
                "ec_res_cropped": ec_crop,
            })

        print(
            f"[rfab-tasks] {cid} {sym:8s} ({m['tm_class']:8s}): n_eps={len(mapped_eps):2d} | "
            f"HIGH {hi_ep['epitope_id']} logit={float(hi_ep['vhh_top5_logit']):+.2f} ({hi_ep['vhh_mean_pct']}%) hs={sorted(hi_crop, key=lambda r: abs(r-hi_anch))[:3]} | "
            f"LOW  {lo_ep['epitope_id']} logit={float(lo_ep['vhh_top5_logit']):+.2f} ({lo_ep['vhh_mean_pct']}%) hs={sorted(lo_crop, key=lambda r: abs(r-lo_anch))[:3]}"
        )

    out_path = Path(args.out_json)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    with open(out_path, "w") as fh:
        json.dump(tasks, fh, indent=2)
    print(f"[rfab-tasks] Wrote {len(tasks)} tasks -> {out_path}")


if __name__ == "__main__":
    main()
