#!/usr/bin/env python3
"""Live API & D1 integrity check for the Surfaceome v1-review viewer.

Catches deployment and data-publish regressions that unit tests cannot see:
  1. Missing DeepTMHMM v1 `library_designed_topology` on `/v1/genes/{SYMBOL}`
     (e.g. dangling `library_topology_public` -> `topology_public` joins like FCGR2C).
  2. Internal pipeline jargon leaks (`pre_freeze`, `weak_sp.py`, `Opus 5 Tier A`, etc.)
     in public `/v1/l1-design/{SYMBOL}` prose.
  3. Protein-level Pick-1 scores copied onto secondary internal arms (`loop_2` / `loop_3`).
  4. Optional direct D1 SQL check (`--check-d1`) asserting 0 dangling topology pointers
     and 100% L1 member topology coverage across the entire `surfaceome_public` database.

Usage:
    uv run python scripts/cloud/check_live_viewer_integrity.py
    uv run python scripts/cloud/check_live_viewer_integrity.py --check-d1
"""

from __future__ import annotations

import argparse
import json
import os
import random
import re
import urllib.request
from typing import Any

DEFAULT_API = "https://api.deliverome.org/surfaceome"
USER_AGENT = "deliverome-ci-integrity/1.0"

# Sentinel genes covering all 6 post-Nov-5 topology batches + multi-arm internal + homomer.
SENTINEL_GENES = (
    "BST2",
    "PRND",
    "FCGR2C",
    "KCNC3",
    "MS4A1",
    "AQP4",
    "OR4Q2",
    "FAP",
    "SLC6A15",
    "ACVR2A",
    "CHRM3",
    "ADGRL3",
    "OR8J2",
    "SIGLEC16",
    "CRB3",
)

PROSE_LEAK_RES = (
    ("pre_freeze", re.compile(r"\bpre[-_]freeze", re.IGNORECASE)),
    ("weak_sp_py", re.compile(r"\bweak_sp\.py\b", re.IGNORECASE)),
    ("opus_phase", re.compile(r"\bOpus\s*5\s+(?:Tier\s*A|Phase\s*\d+)\b", re.IGNORECASE)),
    ("colabfold_hash", re.compile(r"\b(?:o5|r3|i7)\.[0-9a-f]{10,20}\b")),
    ("r3_bucket", re.compile(r"\br3\s+(?:dossier\s+review|Bucket\s+\S+)\b", re.IGNORECASE)),
)


def _get_json(url: str) -> Any:
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(req, timeout=30) as resp:
        if resp.status != 200:
            raise RuntimeError(f"HTTP {resp.status} for {url}")
        return json.loads(resp.read().decode())


def _d1_query(sql: str) -> list[dict[str, Any]]:
    acct = os.environ["CLOUDFLARE_ACCOUNT_ID"]
    db = os.environ["CLOUDFLARE_D1_SURFACEOME_PUBLIC_ID"]
    tok = os.environ["CLOUDFLARE_API_TOKEN"]
    req = urllib.request.Request(
        f"https://api.cloudflare.com/client/v4/accounts/{acct}/d1/database/{db}/query",
        data=json.dumps({"sql": sql}).encode(),
        headers={
            "Authorization": f"Bearer {tok}",
            "Content-Type": "application/json",
            "User-Agent": USER_AGENT,
        },
    )
    with urllib.request.urlopen(req, timeout=60) as resp:
        body = json.loads(resp.read().decode())
    if not body.get("success"):
        raise RuntimeError(f"D1 query failed: {body.get('errors')}")
    return body["result"][0]["results"]


def check_live_api(api_base: str, sample_size: int) -> list[str]:
    errors: list[str] = []
    idx = _get_json(f"{api_base}/v1/l1-design")
    members = idx.get("members") or []
    if len(members) < 2500:
        errors.append(f"/v1/l1-design returned unexpectedly few members: {len(members)}")
        return errors

    by_gene: dict[str, list[dict[str, Any]]] = {}
    for m in members:
        by_gene.setdefault(m["gene_symbol"], []).append(m)

    genes_to_check = [g for g in SENTINEL_GENES if g in by_gene]
    pool = sorted(set(by_gene) - set(genes_to_check))
    rng = random.Random(20261209)
    genes_to_check.extend(rng.sample(pool, min(sample_size, len(pool))))

    for gene in genes_to_check:
        gene_rec = _get_json(f"{api_base}/v1/genes/{gene}")
        df = gene_rec.get("deterministic_features") or {}
        lib_topos = df.get("library_designed_topology") or []
        topo_by_id = {
            r.get("candidate_id"): r
            for r in lib_topos
            if isinstance(r, dict) and r.get("per_residue_topology")
        }
        topo_by_sha = {
            r.get("sequence_sha256"): r
            for r in lib_topos
            if isinstance(r, dict) and r.get("per_residue_topology")
        }
        canon = df.get("canonical_topology") or {}
        has_canon_topo = bool(canon.get("per_residue_topology"))

        design = _get_json(f"{api_base}/v1/l1-design/{gene}")
        for m in design.get("members") or []:
            did = m.get("design_id") or m.get("member_id")
            sha = m.get("sequence_sha256")
            if did not in topo_by_id and sha not in topo_by_sha and not has_canon_topo:
                errors.append(
                    f"{gene} ({did}): missing DeepTMHMM v1 topology on /v1/genes/{gene}"
                )
            for st in m.get("structures") or []:
                if st.get("kind") == "tagged" and (
                    st.get("model_length_aa") is None
                    or st.get("cassette_first_model_residue") is None
                    or st.get("cassette_last_model_residue") is None
                ):
                    errors.append(
                        f"{gene} ({st.get('structure_id')}): tagged structure missing model_length_aa or cassette bounds"
                    )
            for s in m.get("sites") or []:
                rat = s.get("rationale") or {}
                if (
                    rat.get("arm_role") in ("loop_2", "loop_3")
                    and "best_region_pct_of_published_regions" in rat
                ):
                    errors.append(
                        f"{gene} ({s.get('site_id')}): secondary arm carries copied Pick-1 loop percentile"
                    )
                for field in ("reason", "status_detail", "rejected_alternative"):
                    val = s.get(field) or ""
                    for label, pat in PROSE_LEAK_RES:
                        if pat.search(val):
                            errors.append(
                                f"{gene} ({s.get('site_id')}): jargon leak ({label}) in {field}: {val[:80]!r}"
                            )
    return errors


def check_d1_topology_joins() -> list[str]:
    errors: list[str] = []
    dangling = _d1_query(
        """
        SELECT COUNT(*) AS n
        FROM library_topology_public lt
        LEFT JOIN topology_public t
          ON t.topology_version = lt.topology_version
         AND t.cohort = lt.topology_cohort
         AND t.uniprot_acc_full = lt.topology_acc
        WHERE lt.library = 'l1'
          AND (t.per_residue_topology IS NULL OR LENGTH(t.per_residue_topology) != lt.ordered_length_aa)
        """
    )
    n_dangling = int(dangling[0]["n"])
    if n_dangling > 0:
        errors.append(
            f"D1 surfaceome_public has {n_dangling} dangling or length-mismatched library_topology_public -> topology_public rows"
        )

    missing_l1 = _d1_query(
        """
        SELECT COUNT(*) AS n
        FROM l1_member_public m
        LEFT JOIN library_topology_public lt
          ON lt.candidate_id = m.design_id
        WHERE m.load_version = (
            SELECT load_version FROM l1_design_load_public ORDER BY created_at DESC LIMIT 1
        )
          AND (lt.candidate_id IS NULL OR lt.sequence_sha256 != m.sequence_sha256)
        """
    )
    n_missing = int(missing_l1[0]["n"])
    if n_missing > 0:
        errors.append(
            f"D1 surfaceome_public has {n_missing} active L1 design members missing from library_topology_public"
        )

    null_tagged_ml = _d1_query(
        """
        SELECT COUNT(*) AS n
        FROM l1_structure_design_public
        WHERE load_version = (
            SELECT load_version FROM l1_design_load_public ORDER BY created_at DESC LIMIT 1
        )
          AND kind = 'tagged'
          AND (
            model_length_aa IS NULL
            OR cassette_first_model_residue IS NULL
            OR cassette_last_model_residue IS NULL
          )
        """
    )
    n_null_ml = int(null_tagged_ml[0]["n"])
    if n_null_ml > 0:
        errors.append(
            f"D1 surfaceome_public has {n_null_ml} active tagged structures missing model_length_aa or cassette bounds"
        )
    return errors


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--api-base", default=os.environ.get("SURFACEOME_API_BASE", DEFAULT_API))
    ap.add_argument("--sample", type=int, default=20, help="Additional random L1 genes to audit")
    ap.add_argument("--check-d1", action="store_true", help="Also run full D1 join integrity SQL")
    args = ap.parse_args()

    errors = check_live_api(args.api_base.rstrip("/"), args.sample)
    if args.check_d1:
        errors.extend(check_d1_topology_joins())

    if errors:
        print("LIVE VIEWER INTEGRITY CHECK FAILED:")
        for e in errors:
            print(f"  - {e}")
        return 1
    print(
        f"LIVE VIEWER INTEGRITY CHECK PASS ({len(SENTINEL_GENES)} sentinels + {args.sample} sampled L1 genes"
        + (", D1 join verified" if args.check_d1 else "")
        + ")."
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
