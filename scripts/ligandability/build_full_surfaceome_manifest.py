"""Build the canonical full human surfaceome manifest (~5,317 proteins) for Ligandability v2.2.

Combines:
  - D1 `surface_annotation` + `data/analysis/deep_dive_binding_sites/cohort.tsv`
  - D1 `gene_identifier_public` (stable HGNC / Ensembl / NCBI IDs)
  - D1 `topology_public` (DeepTMHMM v1 `topo_2026_05_16` + DeepTMHMM v2 `topo_2026_09_27_dtm2`)
  - D1 `schweke_homomer_public` + local `schweke_d1_payload.tsv`
  - D1 `gpi_curation_record`
  - UniProt REST API (`ft_topo_dom`, `ft_transmem`, `ft_signal`, `ft_carbohyd`, `ft_lipid`)
  - L1 `l1_inputs_v4.json` (to reuse already-computed PDBs + PeSTo + DiscoTope-3.0 + biophysics tracks)

Performs auditable Type-II orientation flip repair (DeepTMHMM v1 + UniProt TOPOLOGICAL_DOMAIN
consensus) and saves:
  - `<out_json>` (for Modal upload to `/full_surfaceome_inputs_v1.json`)
  - `<audit_tsv>` (human-readable topology & Type-II repair audit)
"""

from __future__ import annotations

import argparse
import collections as C
import csv
import hashlib
import json
import sys
import time
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any

from accessible_surfaceome.cloud.d1_client import D1Client

UA = "accessible-surfaceome ligandability v2.2 (becca@deliverome.org)"


def fetch_uniprot_features(accs: list[str], cache_path: Path) -> dict[str, dict[str, Any]]:
    """Fetch UniProt JSON features in batches of 80 accessions with local JSON cache."""
    if cache_path.exists():
        cached = json.load(open(cache_path))
        missing = [a for a in accs if a not in cached]
        if not missing:
            print(f"[uniprot] Loaded {len(cached)} cached entries from {cache_path}")
            return cached
        print(f"[uniprot] Loaded {len(cached)} cached, fetching {len(missing)} remaining...")
        out = dict(cached)
        to_fetch = missing
    else:
        out = {}
        to_fetch = list(accs)

    batch_size = 80
    for i in range(0, len(to_fetch), batch_size):
        batch = to_fetch[i : i + batch_size]
        query = " OR ".join(f"accession:{a}" for a in batch)
        params = urllib.parse.urlencode({
            "query": query,
            "format": "json",
            "fields": "accession,length,ft_topo_dom,ft_transmem,ft_signal,ft_carbohyd,ft_lipid,cc_subunit",
            "size": str(len(batch) + 10),
        })
        url = f"https://rest.uniprot.org/uniprotkb/search?{params}"
        data = None
        for attempt in range(4):
            try:
                req = urllib.request.Request(url, headers={"User-Agent": UA})
                with urllib.request.urlopen(req, timeout=60) as resp:
                    data = json.loads(resp.read().decode("utf-8"))
                break
            except Exception as exc:
                if attempt == 3:
                    print(f"[uniprot] WARN batch {i} failed: {exc}", file=sys.stderr)
                time.sleep(1.5 * (attempt + 1))

        if data and "results" in data:
            for entry in data["results"]:
                acc = entry.get("primaryAccession", "")
                if not acc:
                    continue
                ec_ranges: list[list[int]] = []
                ic_ranges: list[list[int]] = []
                tm_ranges: list[list[int]] = []
                sig_ranges: list[list[int]] = []
                nglycan_pos: list[int] = []
                gpi_pos: list[int] = []
                for ft in entry.get("features", []):
                    ftype = ft.get("type", "")
                    desc = (ft.get("description") or "").lower()
                    loc = ft.get("location", {})
                    st = (loc.get("start") or {}).get("value")
                    en = (loc.get("end") or {}).get("value")
                    if st is None or en is None:
                        continue
                    st, en = int(st), int(en)
                    if ftype == "Topological domain":
                        if "extracellular" in desc:
                            ec_ranges.append([st, en])
                        elif "cytoplasmic" in desc:
                            ic_ranges.append([st, en])
                    elif ftype == "Transmembrane":
                        tm_ranges.append([st, en])
                    elif ftype == "Signal":
                        sig_ranges.append([st, en])
                    elif ftype == "Glycosylation" and "n-linked" in desc:
                        nglycan_pos.append(st)
                    elif ftype == "Lipidation" and "gpi" in desc:
                        gpi_pos.append(st)

                subunit_txt = ""
                for cc in entry.get("comments", []):
                    if cc.get("commentType") == "SUBUNIT":
                        txts = [t.get("value", "") for t in cc.get("texts", [])]
                        subunit_txt = " ".join(txts)
                        break

                out[acc] = {
                    "length": (entry.get("sequence") or {}).get("length"),
                    "ec_ranges": ec_ranges,
                    "ic_ranges": ic_ranges,
                    "tm_ranges": tm_ranges,
                    "sig_ranges": sig_ranges,
                    "nglycan_pos": sorted(set(nglycan_pos)),
                    "gpi_pos": sorted(set(gpi_pos)),
                    "subunit_text": subunit_txt[:400],
                }
        # Mark any accessions in batch not returned (obsolete/merged) as empty dict
        for a in batch:
            out.setdefault(a, {})
        if (i // batch_size) % 10 == 0 or i + batch_size >= len(to_fetch):
            print(f"[uniprot] fetched {min(i + batch_size, len(to_fetch))}/{len(to_fetch)}")
        time.sleep(0.15)

    cache_path.parent.mkdir(parents=True, exist_ok=True)
    with open(cache_path, "w") as fh:
        json.dump(out, fh)
    return out


def flip_io(prt: str) -> str:
    return prt.translate(str.maketrans({"I": "O", "O": "I"}))


def repair_topology(
    prt_v1: str,
    n_tm_v1: int,
    prt_v2: str | None,
    up: dict[str, Any],
    is_gpi_curated: bool,
) -> tuple[str, str, list[str]]:
    """Return (repaired_prt, topology_source, audit_notes)."""
    L = len(prt_v1)
    n_ec = prt_v1.count("O")
    n_ic = prt_v1.count("I")
    notes: list[str] = []

    # Compute UniProt EC overlap with DeepTMHMM v1 'I' vs 'O'
    up_ec_res: set[int] = set()
    for st, en in up.get("ec_ranges") or []:
        for pos in range(max(1, st), min(L, en) + 1):
            up_ec_res.add(pos - 1)  # 0-based
    up_ec_n = len(up_ec_res)
    up_ec_in_I = sum(1 for idx in up_ec_res if prt_v1[idx] == "I")
    up_ec_in_O = sum(1 for idx in up_ec_res if prt_v1[idx] == "O")

    up_ic_res: set[int] = set()
    for st, en in up.get("ic_ranges") or []:
        for pos in range(max(1, st), min(L, en) + 1):
            up_ic_res.add(pos - 1)
    up_ic_n = len(up_ic_res)
    up_ic_in_O = sum(1 for idx in up_ic_res if prt_v1[idx] == "O")

    # 1. Single-pass (1-TM) Type-I/Type-II orientation inversion confirmed by UniProt.
    #    Restricted strictly to n_tm_v1 == 1 because multi-TM proteins (e.g. ANO4, SLC26A11)
    #    often carry legacy automated UniProt TM counts that disagree with cryo-EM / DeepTMHMM.
    if n_tm_v1 >= 1 and up_ec_n >= 40 and (up_ec_in_I / up_ec_n) >= 0.65 and (up_ec_in_O / up_ec_n) < 0.25:
        up_ic_in_I = sum(1 for idx in up_ic_res if prt_v1[idx] == "I")
        ic_agrees_with_flip = (up_ic_n < 20) or ((up_ic_in_O / max(1, up_ic_n)) >= 0.50) or (up_ic_in_I / max(1, up_ic_n) < 0.50)
        if ic_agrees_with_flip:
            if n_tm_v1 == 1:
                repaired = flip_io(prt_v1)
                notes.append(f"type2_uniprot_flip:up_ec={up_ec_n},in_I={up_ec_in_I},old_ec={n_ec}->new_ec={repaired.count('O')}")
                return repaired, "deeptmhmm_v1_uniprot_type2_repaired", notes
            else:
                notes.append(f"multi_tm_uniprot_discordant:n_tm={n_tm_v1},up_ec={up_ec_n},in_I={up_ec_in_I}")
                return prt_v1, "deeptmhmm_v1_uniprot_discordant", notes

    # 2. Check 0-TM GPI-anchored proteins miscalled as all-'I' (GLOB) by DeepTMHMM v1
    has_gpi = is_gpi_curated or bool(up.get("gpi_pos"))
    if n_tm_v1 == 0 and n_ec == 0 and has_gpi and L > 30:
        sig_end = max([en for _, en in (up.get("sig_ranges") or [])], default=0)
        gpi_cut = min(up.get("gpi_pos") or [L])
        # Convert mature ectodomain (between signal peptide and GPI omega site) to 'O'
        arr = list(prt_v1)
        for idx in range(L):
            if idx < sig_end:
                arr[idx] = "S"
            elif idx < gpi_cut:
                arr[idx] = "O"
            else:
                arr[idx] = "M"
        repaired = "".join(arr)
        notes.append(f"gpi_0tm_repaired:sig={sig_end},gpi={gpi_cut},new_ec={repaired.count('O')}")
        return repaired, "deeptmhmm_v1_gpi_repaired", notes

    # 3. Check DeepTMHMM v2 orientation discordance on suspicious 1-TM (n_ec < 40, n_ic > 80) when UniProt has no EC domain
    if n_tm_v1 == 1 and n_ec < 40 and n_ic > 80:
        dtm2_ec = prt_v2.count("O") if prt_v2 else 0
        if dtm2_ec >= 80 and up_ec_n == 0:
            notes.append(f"dtm2_orientation_discordant:v1_ec={n_ec},v2_ec={dtm2_ec}")
            return prt_v1, "deeptmhmm_v1_dtm2_discordant", notes
        if up_ec_n == 0 and up_ic_n == 0:
            notes.append(f"possible_type2_flip_unverified:v1_ec={n_ec},v1_ic={n_ic}")

    return prt_v1, "deeptmhmm_v1", notes


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--l1-json", required=True)
    ap.add_argument("--uniprot-cache", required=True)
    ap.add_argument("--out-json", required=True)
    ap.add_argument("--audit-tsv", required=True)
    args = ap.parse_args()

    d1 = D1Client.public()

    # 1. Load cohort.tsv
    cohort_by_acc: dict[str, dict[str, str]] = {}
    for r in csv.DictReader(open("data/analysis/deep_dive_binding_sites/cohort.tsv"), delimiter="\t"):
        acc = (r.get("uniprot_acc") or "").split("-")[0]
        if acc and acc not in cohort_by_acc:
            cohort_by_acc[acc] = r

    # 2. Load D1 surface_annotation
    sa_rows = d1.query("SELECT gene_symbol, uniprot_acc, triage_signal, confidence FROM surface_annotation")
    sa_by_acc: dict[str, dict[str, Any]] = {}
    for r in sa_rows:
        acc = (r.get("uniprot_acc") or "").split("-")[0]
        if acc and acc not in sa_by_acc:
            sa_by_acc[acc] = r

    # 3. Load D1 gene_identifier_public
    gid_rows = d1.query(
        "SELECT hgnc_id, hgnc_symbol, cohort_symbol, uniprot_acc, ncbi_gene_id, ensembl_gene FROM gene_identifier_public"
    )
    gid_by_acc: dict[str, dict[str, Any]] = {}
    for r in gid_rows:
        acc = (r.get("uniprot_acc") or "").split("-")[0]
        if acc and acc not in gid_by_acc:
            gid_by_acc[acc] = r

    # 4. Load D1 topology_public (v1 + v2 for human_canonical)
    print("[d1] Fetching human_canonical DeepTMHMM v1 & v2 topologies...")
    topo_v1_rows = d1.query(
        "SELECT uniprot_acc, gene_symbol, sequence, protein_length, deeptmhmm_label, tm_helix_count, "
        "ecd_length_residues, icd_length_residues, per_residue_topology, topology_version "
        "FROM topology_public WHERE cohort='human_canonical' AND topology_version IN ('topo_2026_05_16', 'topo_2026_09_rescue')"
    )
    topo_v1: dict[str, dict[str, Any]] = {}
    for r in topo_v1_rows:
        acc = (r.get("uniprot_acc") or "").split("-")[0]
        if acc and (acc not in topo_v1 or r["topology_version"] == "topo_2026_05_16"):
            topo_v1[acc] = r

    topo_v2_rows = d1.query(
        "SELECT uniprot_acc, per_residue_topology, tm_helix_count, ecd_length_residues, dtm2_structural_type "
        "FROM topology_public WHERE cohort='human_canonical' AND topology_version='topo_2026_09_27_dtm2'"
    )
    topo_v2: dict[str, dict[str, Any]] = {}
    for r in topo_v2_rows:
        acc = (r.get("uniprot_acc") or "").split("-")[0]
        if acc and acc not in topo_v2:
            topo_v2[acc] = r

    # 5. Load Schweke homomer (GPI anchor status comes directly from UniProt ft_lipid)
    gpi_confirmed: set[str] = set()
    schweke_by_acc: dict[str, dict[str, Any]] = {}
    sch_path = Path("data/external/schweke_homomer_atlas/schweke_d1_payload.tsv")
    if sch_path.exists():
        for r in csv.DictReader(open(sch_path), delimiter="\t"):
            acc = (r.get("uniprot_acc") or "").split("-")[0]
            if acc:
                schweke_by_acc[acc] = {
                    "stoichiometry": int(r["stoichiometry"]) if r.get("stoichiometry", "").isdigit() else 2,
                    "has_higher_order": r.get("has_higher_order_complex") == "1",
                    "is_ecd_only": r.get("is_ecd_only") == "1",
                }

    # 6. Load L1 inputs (to reuse identical canonical L1 PDBs and track NPZs!)
    l1_members = json.load(open(args.l1_json))["members"]
    l1_by_acc_sha: dict[tuple[str, str], str] = {}
    l1_by_acc_any: dict[str, str] = {}
    for cid, m in l1_members.items():
        if m.get("species") != "human":
            continue
        acc_exact = m["acc"]
        acc_base = acc_exact.split("-")[0]
        sha = m.get("sequence_sha256", "")
        if acc_exact == acc_base:
            if sha:
                l1_by_acc_sha[(acc_base, sha)] = cid
            l1_by_acc_any.setdefault(acc_base, cid)

    # 7. Assemble union canonical surfaceome (5,317 unique human accessions)
    union_accs = sorted(set(cohort_by_acc.keys()) | set(sa_by_acc.keys()))
    print(f"[manifest] Total canonical human surfaceome accessions: {len(union_accs)}")

    # 8. Fetch UniProt features for all 5,317 accessions
    up_feats = fetch_uniprot_features(union_accs, Path(args.uniprot_cache))

    # 9. Build manifest members + topology audit
    members: dict[str, dict[str, Any]] = {}
    audit_rows: list[dict[str, Any]] = []
    source_counts = C.Counter()
    reuse_full = 0
    reuse_struct_only = 0
    new_stage = 0
    gt2700 = 0

    for acc in union_accs:
        tv1 = topo_v1.get(acc)
        if not tv1 or not tv1.get("per_residue_topology"):
            continue
        seq = tv1["sequence"] or ""
        sha = hashlib.sha256(seq.encode("utf-8")).hexdigest() if seq else ""
        prt_v1 = tv1["per_residue_topology"]
        n_tm_v1 = int(tv1.get("tm_helix_count") or 0)
        tv2 = topo_v2.get(acc)
        prt_v2 = tv2.get("per_residue_topology") if tv2 else None
        up = up_feats.get(acc, {})

        repaired_prt, topo_source, notes = repair_topology(
            prt_v1=prt_v1,
            n_tm_v1=n_tm_v1,
            prt_v2=prt_v2,
            up=up,
            is_gpi_curated=(acc in gpi_confirmed),
        )
        source_counts[topo_source] += 1

        # Stable IDs
        coh = cohort_by_acc.get(acc, {})
        gid = gid_by_acc.get(acc, {})
        sa = sa_by_acc.get(acc, {})
        sym = coh.get("hgnc_symbol") or gid.get("hgnc_symbol") or sa.get("gene_symbol") or tv1.get("gene_symbol") or acc
        hgnc_id = coh.get("hgnc_id") or gid.get("hgnc_id") or ""
        ensembl_gene = coh.get("ensembl_gene") or gid.get("ensembl_gene") or ""
        ncbi_gene_id = coh.get("ncbi_gene_id") or (str(gid["ncbi_gene_id"]) if gid.get("ncbi_gene_id") else "")

        # Reuse check against L1
        l1_cid = l1_by_acc_sha.get((acc, sha))
        if l1_cid and topo_source == "deeptmhmm_v1" and l1_members[l1_cid].get("prt") == repaired_prt:
            # Exact sequence + exact topology match -> reuse PDB + biophysics + pesto + discotope3!
            pdb_key = l1_cid
            biophys_key = l1_cid
            struct_track_key = l1_cid
            reuse_full += 1
        elif l1_cid:
            # Exact sequence/PDB already staged & PeSTo/DiscoTope-3.0 computed, ONLY topology changed!
            pdb_key = l1_cid
            biophys_key = f"surf-{acc}"
            struct_track_key = l1_cid
            reuse_struct_only += 1
        else:
            pdb_key = f"surf-{acc}"
            biophys_key = f"surf-{acc}"
            struct_track_key = f"surf-{acc}"
            new_stage += 1

        L = len(repaired_prt)
        if L > 2700:
            gt2700 += 1

        sch = schweke_by_acc.get(acc)
        # Also detect homomeric channel/complex keyword in UniProt SUBUNIT text
        sub_txt = (up.get("subunit_text") or "").lower()
        up_homomer = any(k in sub_txt for k in ("homodimer", "homotrimer", "homotetramer", "homopentamer", "homohexamer", "homooligomer", "homo-oligomer", "homomultimer"))

        key = f"surf-{acc}"
        members[key] = {
            "surface_key": key,
            "uniprot_acc": acc,
            "hgnc_id": hgnc_id,
            "hgnc_symbol": sym,
            "ensembl_gene": ensembl_gene,
            "ncbi_gene_id": ncbi_gene_id,
            "in_l1": bool(l1_cid or acc in l1_by_acc_any),
            "l1_cid": l1_cid or l1_by_acc_any.get(acc, ""),
            "in_deep_dive_cohort": acc in cohort_by_acc,
            "triage_surface_yes": coh.get("triage_surface_yes", ""),
            "triage_signal": sa.get("triage_signal", ""),
            "protein_length": L,
            "sequence_sha256": sha,
            "prt": repaired_prt,
            "prt_v1_raw": prt_v1 if topo_source != "deeptmhmm_v1" else "",
            "n_tm": n_tm_v1,
            "n_ec": repaired_prt.count("O"),
            "n_ic": repaired_prt.count("I"),
            "topology_source": topo_source,
            "topology_notes": ";".join(notes),
            "dtm2_structural_type": (tv2 or {}).get("dtm2_structural_type") or "",
            "uniprot_nglycan_pos": up.get("nglycan_pos") or [],
            "uniprot_gpi": bool(up.get("gpi_pos")) or (acc in gpi_confirmed),
            "schweke_homomer": sch is not None,
            "schweke_stoich": sch["stoichiometry"] if sch else 0,
            "uniprot_homomer": up_homomer,
            "afdb_fragmented_gt2700": L > 2700,
            "pdb_key": pdb_key,
            "biophys_key": biophys_key,
            "struct_track_key": struct_track_key,
            "model_url": f"https://alphafold.ebi.ac.uk/files/AF-{acc}-F1-model_v6.pdb",
        }

        if topo_source != "deeptmhmm_v1" or notes:
            audit_rows.append({
                "uniprot_acc": acc,
                "hgnc_symbol": sym,
                "in_l1": int(bool(l1_cid or acc in l1_by_acc_any)),
                "protein_length": L,
                "n_tm": n_tm_v1,
                "v1_ec": prt_v1.count("O"),
                "v1_ic": prt_v1.count("I"),
                "repaired_ec": repaired_prt.count("O"),
                "repaired_ic": repaired_prt.count("I"),
                "up_ec_aa": sum(en - st + 1 for st, en in (up.get("ec_ranges") or [])),
                "dtm2_ec": prt_v2.count("O") if prt_v2 else 0,
                "topology_source": topo_source,
                "notes": ";".join(notes),
            })

    summary = {
        "n_total": len(members),
        "reuse_full_from_l1": reuse_full,
        "reuse_pdb_and_gpu_tracks_recompute_biophys": reuse_struct_only,
        "new_stage_and_compute": new_stage,
        "gt2700_aa": gt2700,
        "topology_sources": dict(source_counts),
        "n_audit_rows": len(audit_rows),
    }
    print("[manifest] Summary:", json.dumps(summary, indent=2))

    out_path = Path(args.out_json)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    with open(out_path, "w") as fh:
        json.dump({"summary": summary, "members": members}, fh)

    audit_path = Path(args.audit_tsv)
    audit_path.parent.mkdir(parents=True, exist_ok=True)
    if audit_rows:
        with open(audit_path, "w", newline="") as fh:
            w = csv.DictWriter(fh, fieldnames=list(audit_rows[0].keys()), delimiter="\t")
            w.writeheader()
            w.writerows(audit_rows)
    print(f"[manifest] Wrote {out_path} and {audit_path} ({len(audit_rows)} audit rows)")


if __name__ == "__main__":
    main()
