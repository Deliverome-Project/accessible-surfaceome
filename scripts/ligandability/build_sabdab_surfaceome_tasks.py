"""Build extra SAbDab PDB contact-extraction tasks for non-L1 canonical human surfaceome proteins."""

from __future__ import annotations

import argparse
import collections as C
import csv
import gzip
import json


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--manifest", required=True)
    ap.add_argument("--sabdab-csv", required=True)
    ap.add_argument("--sifts-gz", required=True)
    ap.add_argument("--existing-l1-contacts", required=True)
    ap.add_argument("--out-json", required=True)
    args = ap.parse_args()

    meta = json.load(open(args.manifest))["members"]
    surf_accs = {m["uniprot_acc"] for m in meta.values()}

    existing = json.load(open(args.existing_l1_contacts))
    done_pairs = {(r["pdb_id"].lower(), r["uniprot_acc"], r.get("target_chain", "")) for r in existing}
    done_accs = {r["uniprot_acc"] for r in existing}

    # Parse SIFTS: (pdb_id_4char, chain) -> set of uniprot_accs in surf_accs
    pdb_chain_to_acc: dict[tuple[str, str], set[str]] = C.defaultdict(set)
    with gzip.open(args.sifts_gz, "rt") as fh:
        for ln in fh:
            if ln.startswith("#") or ln.startswith("PDB,"):
                continue
            parts = ln.strip().split(",")
            if len(parts) < 3:
                continue
            pdb_id = parts[0].lower()
            ch = parts[1]
            acc = parts[2]
            if acc in surf_accs:
                pdb_chain_to_acc[(pdb_id, ch)].add(acc)

    # Parse SAbDab all-summary CSV
    # Deduplicate per (uniprot_acc, sabdab_id, modality) keeping highest-res PDB
    best_by_key: dict[tuple[str, str, str], tuple[float, dict]] = {}
    with open(args.sabdab_csv) as fh:
        for row in csv.DictReader(fh):
            pdb_raw = (row.get("PDB") or "").strip().lower()
            pdb_id = pdb_raw[-4:] if len(pdb_raw) >= 4 else pdb_raw
            if len(pdb_id) != 4:
                continue
            ag_chains = [c.strip() for c in (row.get("antigen_chain") or "").split("|") if c.strip() and c.strip() != "NA"]
            hch = (row.get("Hchain") or "").strip()
            lch = (row.get("Lchain") or "").strip()
            if hch in ("", "NA"):
                hch = ""
            if lch in ("", "NA"):
                lch = ""
            ab_chains = [c for c in (hch, lch) if c]
            if not ab_chains or not ag_chains:
                continue
            ab_type = (row.get("type") or "").strip().upper()
            if hch and not lch and ab_type in ("VHH", "VHH_ONLY", "NANOBODY", "SDAB", "VH", ""):
                modality = "vhh" if ("vhh" in ab_type.lower() or not lch) else "vhh"
            elif hch and lch:
                modality = "scfv" if "scfv" in (row.get("compound") or "").lower() else "fab"
            else:
                continue

            # Distinguish true VHH (camelid/llama/alpaca/nanobody or VHH type) from unpaired VH
            if modality == "vhh":
                hsp = (row.get("heavy_species") or "").lower()
                cmpd = (row.get("compound") or "").lower()
                if ab_type not in ("VHH", "NANOBODY") and not any(
                    k in hsp or k in cmpd for k in ("llama", "lama", "vicugna", "camelus", "alpaca", "nanobody", "vhh", "sybody", "sybody")
                ):
                    continue

            try:
                res = float(row.get("resolution") or 99.0)
            except ValueError:
                res = 99.0

            for tc in ag_chains:
                for acc in pdb_chain_to_acc.get((pdb_id, tc), ()):
                    if (pdb_id, acc, tc) in done_pairs or acc in done_accs:
                        continue
                    key = (acc, row.get("SABDAB_ID") or f"{pdb_id}_{hch}_{lch}", modality)
                    entry = {
                        "pdb_id": pdb_id,
                        "uniprot_acc": acc,
                        "target_chain": tc,
                        "ab_chains": ab_chains,
                        "modality": modality,
                        "sabdab_id": row.get("SABDAB_ID") or "",
                        "cdr_h3": row.get("CDR-H3") or "",
                        "resolution": res if res < 90 else None,
                        "compound": (row.get("compound") or "")[:120],
                    }
                    if key not in best_by_key or res < best_by_key[key][0]:
                        best_by_key[key] = (res, entry)

    by_pdb: dict[str, list[dict]] = C.defaultdict(list)
    mod_counts = C.Counter()
    new_accs = set()
    for _, entry in best_by_key.values():
        by_pdb[entry["pdb_id"]].append(entry)
        mod_counts[entry["modality"]] += 1
        new_accs.add(entry["uniprot_acc"])

    tasks = [{"pdb_id": p, "entries": es} for p, es in sorted(by_pdb.items())]
    with open(args.out_json, "w") as fh:
        json.dump(tasks, fh)
    print(f"[sabdab-extra] {len(tasks)} new PDBs, {sum(len(t['entries']) for t in tasks)} entries across {len(new_accs)} NEW non-L1 surfaceome accs: {dict(mod_counts)}")


if __name__ == "__main__":
    main()
