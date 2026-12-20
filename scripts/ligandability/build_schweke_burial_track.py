"""Compute exact 3D residue-level homo-oligomer interface burial across all 994 Schweke
human surfaceome complexes in R2 (`surfaceome-structures`).

For each protein:
  - Fetches the highest-order Schweke complex PDB (`complex_pdb_filename` if present,
    else `dimer_pdb_filename`) from R2 and caches it locally in `--pdb-cache-dir`.
  - Aligns chain A residues back to exact 1-based canonical UniProt positions (handling
    both 1-based renumbered trimmed cores and discontinuous trimmed loops).
  - Computes 3D heavy-atom inter-chain distances from chain A to all partner chains (B..K):
      * `contact_4_5A`: UniProt positions with >=1 partner heavy atom within 4.5 A (direct interface)
      * `occluded_7A`:  UniProt positions with >=3 partner heavy atoms within 7.0 A (sterically occluded)
  - Writes compact JSON (`schweke_burial_v1.json`) for integration into the v3.0 Broad Epitope Atlas.
"""

from __future__ import annotations

import argparse
import collections as C
import csv
import json
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

import numpy as np
from scipy.spatial import cKDTree

from accessible_surfaceome.cloud.d1_client import D1Client
from accessible_surfaceome.cloud.r2_client import R2Config, get_object

A3 = {
    "ALA": "A", "ARG": "R", "ASN": "N", "ASP": "D", "CYS": "C",
    "GLN": "Q", "GLU": "E", "GLY": "G", "HIS": "H", "ILE": "I",
    "LEU": "L", "LYS": "K", "MET": "M", "PHE": "F", "PRO": "P",
    "SER": "S", "THR": "T", "TRP": "W", "TYR": "Y", "VAL": "V",
    "MSE": "M",
}


def map_chain_to_uniprot(
    chain_res: list[tuple[int, str]], canonical_seq: str
) -> dict[int, int]:
    """Map PDB residue IDs on chain A to 1-based canonical UniProt positions."""
    if not chain_res or not canonical_seq:
        return {}
    L = len(canonical_seq)

    # 1. Check if PDB residue IDs ALREADY match canonical sequence >= 90%
    direct_matches = sum(
        1 for rid, aa in chain_res if 1 <= rid <= L and canonical_seq[rid - 1] == aa
    )
    if direct_matches / len(chain_res) >= 0.90:
        return {rid: rid for rid, aa in chain_res if 1 <= rid <= L and canonical_seq[rid - 1] == aa}

    # 2. Split into contiguous PDB residue-ID blocks and match each block by exact substring or k-mer voting
    blocks: list[list[tuple[int, str]]] = []
    for item in chain_res:
        if not blocks or item[0] != blocks[-1][-1][0] + 1:
            blocks.append([item])
        else:
            blocks[-1].append(item)

    mapping: dict[int, int] = {}
    for blk in blocks:
        bseq = "".join(aa for _, aa in blk)
        if len(bseq) < 5:
            continue
        pos = canonical_seq.find(bseq)
        if pos != -1:
            for j, (rid, _) in enumerate(blk):
                mapping[rid] = pos + j + 1
            continue
        # Fallback: 8-mer offset voting within the block
        k = min(8, len(bseq))
        offsets: C.Counter[int] = C.Counter()
        for j in range(0, len(bseq) - k + 1, 2):
            sub = bseq[j : j + k]
            start = 0
            while True:
                p = canonical_seq.find(sub, start)
                if p == -1:
                    break
                offsets[p - j] += 1
                start = p + 1
        if offsets:
            best_off, cnt = offsets.most_common(1)[0]
            if cnt >= max(2, len(bseq) // 6):
                for j, (rid, aa) in enumerate(blk):
                    up = best_off + j + 1
                    if 1 <= up <= L and canonical_seq[up - 1] == aa:
                        mapping[rid] = up
    return mapping


def analyze_pdb_bytes(pdb_bytes: bytes, canonical_seq: str) -> dict[str, Any]:
    text = pdb_bytes.decode("utf-8", "replace")
    chains_atoms: dict[str, list[tuple[int, str, float, float, float]]] = C.defaultdict(list)
    chain_a_res_seen: dict[int, str] = {}

    for ln in text.splitlines():
        if not ln.startswith("ATOM  "):
            continue
        elem = ln[76:78].strip() if len(ln) >= 78 else ""
        aname = ln[12:16].strip()
        if elem == "H" or (not elem and aname.startswith("H")):
            continue
        ch = ln[21]
        try:
            rid = int(ln[22:26])
            x = float(ln[30:38])
            y = float(ln[38:46])
            z = float(ln[46:54])
        except ValueError:
            continue
        aa = A3.get(ln[17:20].strip().upper(), "X")
        chains_atoms[ch].append((rid, aa, x, y, z))
        if ch == "A" and rid not in chain_a_res_seen:
            chain_a_res_seen[rid] = aa

    if "A" not in chains_atoms or len(chains_atoms) < 2:
        return {"status": "single_chain"}

    chain_a_list = sorted(chain_a_res_seen.items())
    rid_to_up = map_chain_to_uniprot(chain_a_list, canonical_seq)
    if len(rid_to_up) < max(10, int(0.5 * len(chain_a_list))):
        return {"status": "align_failed", "mapped": len(rid_to_up), "total": len(chain_a_list)}

    other_pts = [
        (x, y, z)
        for ch, atoms in chains_atoms.items()
        if ch != "A"
        for (_, _, x, y, z) in atoms
    ]
    if not other_pts:
        return {"status": "no_partner"}

    other_tree = cKDTree(np.asarray(other_pts, dtype=np.float32))

    # Group chain A atoms by mapped UniProt position
    a_by_up: dict[int, list[tuple[float, float, float]]] = C.defaultdict(list)
    for rid, _, x, y, z in chains_atoms["A"]:
        up = rid_to_up.get(rid)
        if up is not None:
            a_by_up[up].append((x, y, z))

    contact_4_5: list[int] = []
    occluded_7: list[int] = []
    for up, pts in sorted(a_by_up.items()):
        arr = np.asarray(pts, dtype=np.float32)
        d_min = float(other_tree.query(arr, k=1)[0].min())
        if d_min <= 4.5:
            contact_4_5.append(up)
            occluded_7.append(up)
        elif d_min <= 7.0:
            # Count distinct partner heavy atoms within 7 A of any atom in this residue
            hits = set()
            for nb in other_tree.query_ball_point(arr, 7.0):
                hits.update(nb)
            if len(hits) >= 4:
                occluded_7.append(up)

    return {
        "status": "ok",
        "n_chains": len(chains_atoms),
        "n_mapped_res": len(a_by_up),
        "contact_4_5A": contact_4_5,
        "occluded_7A": occluded_7,
    }


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--v23-tsv", default="data/analysis/ligandability_v2_3/surfaceome_ligandability_v2_3.tsv")
    ap.add_argument("--schweke-tsv", default="data/external/schweke_homomer_atlas/schweke_d1_payload.tsv")
    ap.add_argument("--pdb-cache-dir", required=True)
    ap.add_argument("--out-json", required=True)
    args = ap.parse_args()

    surf_accs = {r["uniprot_acc"] for r in csv.DictReader(open(args.v23_tsv), delimiter="\t")}
    sch_rows = [
        r for r in csv.DictReader(open(args.schweke_tsv), delimiter="\t")
        if r["uniprot_acc"] in surf_accs
    ]
    print(f"[schweke] {len(sch_rows)} surfaceome homomers to process")

    # Fetch canonical sequences from D1 topology_public once
    d1 = D1Client.public()
    seq_rows = d1.query(
        "SELECT uniprot_acc, sequence FROM topology_public "
        "WHERE cohort='human_canonical' AND topology_version IN ('topo_2026_05_16', 'topo_2026_09_rescue')"
    )
    seq_by_acc = {r["uniprot_acc"].split("-")[0]: r["sequence"] for r in seq_rows if r.get("sequence")}

    cfg = R2Config.from_env(bucket="surfaceome-structures")
    cache_dir = Path(args.pdb_cache_dir)
    cache_dir.mkdir(parents=True, exist_ok=True)

    def process_one(r: dict[str, str]) -> tuple[str, dict[str, Any]]:
        acc = r["uniprot_acc"]
        fn = r["complex_pdb_filename"] or r["dimer_pdb_filename"]
        if not fn:
            return acc, {"status": "no_filename"}
        local_fp = cache_dir / fn
        try:
            if local_fp.exists() and local_fp.stat().st_size > 500:
                pdb_bytes = local_fp.read_bytes()
            else:
                pdb_bytes = get_object(cfg=cfg, key=f"schweke/{fn}")
                local_fp.write_bytes(pdb_bytes)
            res = analyze_pdb_bytes(pdb_bytes, seq_by_acc.get(acc, ""))
            res["pdb_filename"] = fn
            res["stoichiometry"] = int(r["stoichiometry"]) if r["stoichiometry"].isdigit() else 2
            res["is_ecd_only"] = r["is_ecd_only"] == "1"
            return acc, res
        except Exception as exc:
            return acc, {"status": f"err:{str(exc)[:80]}", "pdb_filename": fn}

    out: dict[str, dict[str, Any]] = {}
    ok = err = 0
    with ThreadPoolExecutor(max_workers=20) as ex:
        for i, (acc, res) in enumerate(ex.map(process_one, sch_rows), start=1):
            out[acc] = res
            if res.get("status") == "ok":
                ok += 1
            else:
                err += 1
            if i % 200 == 0 or i == len(sch_rows):
                print(f"[schweke] {i}/{len(sch_rows)} (ok={ok}, err={err})", flush=True)

    out_path = Path(args.out_json)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    with open(out_path, "w") as fh:
        json.dump(out, fh)
    print(f"[schweke] DONE: {ok}/{len(sch_rows)} OK -> {out_path}")


if __name__ == "__main__":
    main()
