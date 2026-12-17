"""Build the 10-target v3.0 BoltzGen stress-test panel:
  - 2x 24-TM therapeutic sodium channels (SCN9A/Nav1.7, SCN10A/Nav1.8):
      intact 4-domain S5-P-S6 pore + extracellular turret ring (chains A,B,C,D; ~600 aa)
  - 4x Real biological Schweke C4 tetramers (KCNN2_c4, TRPV3_c4, TRPV1_c4, KCNA3_c4):
      intact 6-TM + pore-turret C4 tetramer cores (chains A,B,C,D; ~970-1030 aa)
  - 4x Low-end calibration anchors:
      2 olfactory receptors (OR51E2, OR2H2: intact 7-TM cores) +
      2 disordered 1-TM ECDs (SDC1, ARMH4: cropped ECDs)

Outputs `<out_dir>/manifest.json` and `<out_dir>/pdbs/<target_id>.pdb`.
"""

from __future__ import annotations

import argparse
import collections as C
import json
import re
import urllib.request
from pathlib import Path
from typing import Any

from accessible_surfaceome.cloud.d1_client import D1Client

A3 = {
    "ALA": "A", "ARG": "R", "ASN": "N", "ASP": "D", "CYS": "C",
    "GLN": "Q", "GLU": "E", "GLY": "G", "HIS": "H", "ILE": "I",
    "LEU": "L", "LYS": "K", "MET": "M", "PHE": "F", "PRO": "P",
    "SER": "S", "THR": "T", "TRP": "W", "TYR": "Y", "VAL": "V",
    "MSE": "M",
}
UA = "accessible-surfaceome ligandability v3.0 (becca@deliverome.org)"


def _to_ranges(nums: list[int]) -> str:
    if not nums:
        return ""
    s = sorted(set(nums))
    out = []
    a = b = s[0]
    for x in s[1:]:
        if x == b + 1:
            b = x
        else:
            out.append(f"{a}..{b}" if b > a else f"{a}")
            a = b = x
    out.append(f"{a}..{b}" if b > a else f"{a}")
    return ",".join(out)


def _fetch_afdb_pdb(acc: str, cache_dir: Path) -> Path:
    cache_dir.mkdir(parents=True, exist_ok=True)
    dst = cache_dir / f"AF-{acc}-F1-model_v6.pdb"
    if dst.exists() and dst.stat().st_size > 500:
        return dst
    url = f"https://alphafold.ebi.ac.uk/files/AF-{acc}-F1-model_v6.pdb"
    req = urllib.request.Request(url, headers={"User-Agent": UA})
    data = urllib.request.urlopen(req, timeout=90).read()
    dst.write_bytes(data)
    return dst


def _crop_single_chain_pdb(
    src_pdb: Path,
    dst_pdb: Path,
    keep_ranges: list[tuple[int, int]],
    prt: str,
    split_into_chains: bool = False,
) -> dict[str, Any]:
    """Crop src PDB (chain A) to keep_ranges, renumbering each output chain 1-based."""
    chain_letters = ["A", "B", "C", "D", "E", "F"]
    lines = src_pdb.read_text().splitlines()

    # Group ATOM lines by original residue ID
    res_atoms: dict[int, list[str]] = C.defaultdict(list)
    for ln in lines:
        if ln.startswith("ATOM  ") and ln[21] == "A":
            rid = int(ln[22:26])
            res_atoms[rid].append(ln)

    out_lines: list[str] = []
    chains_meta: dict[str, dict[str, Any]] = {}
    atom_serial = 1

    if split_into_chains:
        groups = [(chain_letters[i], [rng]) for i, rng in enumerate(keep_ranges)]
    else:
        groups = [("A", keep_ranges)]

    for ch, rngs in groups:
        new_rid = 0
        ec_new: list[int] = []
        non_ec_new: list[int] = []
        new_to_orig: dict[int, int] = {}
        for st, en in rngs:
            for orig_rid in range(st, en + 1):
                if orig_rid not in res_atoms:
                    continue
                new_rid += 1
                new_to_orig[new_rid] = orig_rid
                t_ch = prt[orig_rid - 1] if 1 <= orig_rid <= len(prt) else "I"
                if t_ch == "O":
                    ec_new.append(new_rid)
                else:
                    non_ec_new.append(new_rid)
                for ln in res_atoms[orig_rid]:
                    new_ln = f"ATOM  {atom_serial:5d}{ln[11:21]}{ch}{new_rid:4d}{ln[26:]}"
                    out_lines.append(new_ln)
                    atom_serial += 1
        out_lines.append("TER")
        chains_meta[ch] = {
            "n_aa": new_rid,
            "n_ec": len(ec_new),
            "ec_ranges": _to_ranges(ec_new),
            "non_ec_ranges": _to_ranges(non_ec_new),
            "new_to_orig": new_to_orig,
        }
    out_lines.append("END")
    dst_pdb.write_text("\n".join(out_lines) + "\n")
    return chains_meta


def _crop_schweke_tetramer(
    src_pdb: Path,
    dst_pdb: Path,
    canonical_seq: str,
    prt: str,
    tm_lo: int,
    tm_hi: int,
) -> dict[str, Any]:
    """Crop all 4 chains (A,B,C,D) of a Schweke C4 tetramer to intact 6-TM + pore-turret core [tm_lo..tm_hi]."""
    lines = src_pdb.read_text().splitlines()
    # Map chain A PDB resids -> canonical UniProt pos (exact substring match)
    ch_res_atoms: dict[str, dict[int, list[str]]] = C.defaultdict(lambda: C.defaultdict(list))
    ch_a_seq_items: dict[int, str] = {}
    for ln in lines:
        if not ln.startswith("ATOM  "):
            continue
        ch = ln[21]
        rid = int(ln[22:26])
        ch_res_atoms[ch][rid].append(ln)
        if ch == "A" and rid not in ch_a_seq_items:
            ch_a_seq_items[rid] = A3.get(ln[17:20].strip().upper(), "X")

    a_sorted = sorted(ch_a_seq_items.items())
    aseq = "".join(aa for _, aa in a_sorted)
    pos = canonical_seq.find(aseq)
    if pos == -1:
        # Try 12-mer offset vote
        offs: C.Counter[int] = C.Counter()
        for j in range(0, len(aseq) - 12, 2):
            p = canonical_seq.find(aseq[j : j + 12])
            if p != -1:
                offs[p - j] += 1
        pos = offs.most_common(1)[0][0]
    rid_to_up = {rid: pos + j + 1 for j, (rid, _) in enumerate(a_sorted)}

    keep_rids = [rid for rid, up in sorted(rid_to_up.items()) if tm_lo <= up <= tm_hi]
    out_lines: list[str] = []
    chains_meta: dict[str, dict[str, Any]] = {}
    atom_serial = 1

    for ch in sorted(ch_res_atoms.keys()):
        new_rid = 0
        ec_new: list[int] = []
        non_ec_new: list[int] = []
        new_to_orig: dict[int, int] = {}
        for orig_pdb_rid in keep_rids:
            if orig_pdb_rid not in ch_res_atoms[ch]:
                continue
            up = rid_to_up[orig_pdb_rid]
            new_rid += 1
            new_to_orig[new_rid] = up
            t_ch = prt[up - 1] if 1 <= up <= len(prt) else "I"
            if t_ch == "O":
                ec_new.append(new_rid)
            else:
                non_ec_new.append(new_rid)
            for ln in ch_res_atoms[ch][orig_pdb_rid]:
                new_ln = f"ATOM  {atom_serial:5d}{ln[11:21]}{ch}{new_rid:4d}{ln[26:]}"
                out_lines.append(new_ln)
                atom_serial += 1
        out_lines.append("TER")
        chains_meta[ch] = {
            "n_aa": new_rid,
            "n_ec": len(ec_new),
            "ec_ranges": _to_ranges(ec_new),
            "non_ec_ranges": _to_ranges(non_ec_new),
            "new_to_orig": new_to_orig,
        }
    out_lines.append("END")
    dst_pdb.write_text("\n".join(out_lines) + "\n")
    return chains_meta


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--manifest-json", required=True)
    ap.add_argument("--schweke-pdb-dir", required=True)
    ap.add_argument("--afdb-cache-dir", required=True)
    ap.add_argument("--out-dir", required=True)
    args = ap.parse_args()

    man = json.load(open(args.manifest_json))["members"]
    by_sym = {m["hgnc_symbol"]: m for m in man.values()}

    d1 = D1Client.public()
    seq_rows = d1.query(
        "SELECT uniprot_acc, sequence FROM topology_public "
        "WHERE cohort='human_canonical' AND topology_version='topo_2026_05_16'"
    )
    seq_by_acc = {r["uniprot_acc"].split("-")[0]: r["sequence"] for r in seq_rows if r.get("sequence")}

    out_dir = Path(args.out_dir)
    pdb_dir = out_dir / "pdbs"
    pdb_dir.mkdir(parents=True, exist_ok=True)
    afdb_cache = Path(args.afdb_cache_dir)
    sch_dir = Path(args.schweke_pdb_dir)

    targets: list[dict[str, Any]] = []

    # 1. Nav1.7 (SCN9A) and Nav1.8 (SCN10A): intact 4-domain S5-P-S6 pore + EC turret ring (chains A,B,C,D)
    for sym, pore_ranges in [
        # S5-P-S6 pore + turret modules for DI, DII, DIII, DIV (from DeepTMHMM v1 TM boundaries + EC turrets)
        ("SCN9A", [(240, 412), (860, 975), (1310, 1465), (1635, 1765)]),
        ("SCN10A", [(240, 410), (780, 900), (1270, 1430), (1598, 1725)]),
    ]:
        m = by_sym[sym]
        acc = m["uniprot_acc"]
        src = _fetch_afdb_pdb(acc, afdb_cache)
        tid = f"stress-{sym}-pore4"
        cm = _crop_single_chain_pdb(src, pdb_dir / f"{tid}.pdb", pore_ranges, m["prt"], split_into_chains=True)
        tot_aa = sum(v["n_aa"] for v in cm.values())
        tot_ec = sum(v["n_ec"] for v in cm.values())
        targets.append({
            "target_id": tid,
            "gene_symbol": sym,
            "uniprot_acc": acc,
            "category": "nav_24tm_pore_ring",
            "tm_class": "multi-TM",
            "has_tm": True,
            "total_aa": tot_aa,
            "total_ec_aa": tot_ec,
            "chains": cm,
        })
        print(f"[stress] {tid:22s}: chains={list(cm.keys())} tot_aa={tot_aa} tot_ec={tot_ec}")

    # 2. 4 Real Schweke Biological C4 Tetramers (intact 6-TM + pore-turret cores)
    for sym, sch_fn, pad in [
        ("KCNN2", "Q9H2S1_V1_3_c4.pdb", 5),
        ("TRPV3", "Q8NET8_V1_4_c4.pdb", 5),
        ("TRPV1", "Q8NER1_V1_3_c4.pdb", 5),
        ("KCNA3", "P22001_V1_1_c4.pdb", 5),
    ]:
        m = by_sym[sym]
        acc = m["uniprot_acc"]
        prt = m["prt"]
        tms = [(x.start() + 1, x.end()) for x in re.finditer(r"M+", prt)]
        lo = max(1, tms[0][0] - pad)
        hi = min(len(prt), tms[-1][1] + pad)
        tid = f"stress-{sym}-c4"
        cm = _crop_schweke_tetramer(sch_dir / sch_fn, pdb_dir / f"{tid}.pdb", seq_by_acc[acc], prt, lo, hi)
        tot_aa = sum(v["n_aa"] for v in cm.values())
        tot_ec = sum(v["n_ec"] for v in cm.values())
        targets.append({
            "target_id": tid,
            "gene_symbol": sym,
            "uniprot_acc": acc,
            "category": "schweke_c4_tetramer",
            "tm_class": "multi-TM",
            "has_tm": True,
            "total_aa": tot_aa,
            "total_ec_aa": tot_ec,
            "chains": cm,
        })
        print(f"[stress] {tid:22s}: chains={list(cm.keys())} tot_aa={tot_aa} tot_ec={tot_ec}")

    # 3. 2 Olfactory Receptors (OR51E2, OR2H2: intact 7-TM cores)
    for sym in ["OR51E2", "OR2H2"]:
        m = by_sym[sym]
        acc = m["uniprot_acc"]
        prt = m["prt"]
        src = _fetch_afdb_pdb(acc, afdb_cache)
        tid = f"stress-{sym}"
        cm = _crop_single_chain_pdb(src, pdb_dir / f"{tid}.pdb", [(1, len(prt))], prt, split_into_chains=False)
        tot_aa = sum(v["n_aa"] for v in cm.values())
        tot_ec = sum(v["n_ec"] for v in cm.values())
        targets.append({
            "target_id": tid,
            "gene_symbol": sym,
            "uniprot_acc": acc,
            "category": "low_end_or_gpcr",
            "tm_class": "multi-TM",
            "has_tm": True,
            "total_aa": tot_aa,
            "total_ec_aa": tot_ec,
            "chains": cm,
        })
        print(f"[stress] {tid:22s}: chains={list(cm.keys())} tot_aa={tot_aa} tot_ec={tot_ec}")

    # 4. 2 Disordered 1-TM ECD anchors (SDC1, ARMH4)
    for sym, ec_rng in [("SDC1", [(23, 254)]), ("ARMH4", [(28, 377)])]:
        m = by_sym[sym]
        acc = m["uniprot_acc"]
        prt = m["prt"]
        src = _fetch_afdb_pdb(acc, afdb_cache)
        tid = f"stress-{sym}"
        cm = _crop_single_chain_pdb(src, pdb_dir / f"{tid}.pdb", ec_rng, prt, split_into_chains=False)
        tot_aa = sum(v["n_aa"] for v in cm.values())
        tot_ec = sum(v["n_ec"] for v in cm.values())
        targets.append({
            "target_id": tid,
            "gene_symbol": sym,
            "uniprot_acc": acc,
            "category": "low_end_disordered_1tm",
            "tm_class": "1-TM",
            "has_tm": False,
            "total_aa": tot_aa,
            "total_ec_aa": tot_ec,
            "chains": cm,
        })
        print(f"[stress] {tid:22s}: chains={list(cm.keys())} tot_aa={tot_aa} tot_ec={tot_ec}")

    with open(out_dir / "manifest.json", "w") as fh:
        json.dump({"targets": targets}, fh, indent=2)
    print(f"[stress] Built {len(targets)} stress-test targets -> {out_dir}")


if __name__ == "__main__":
    main()
