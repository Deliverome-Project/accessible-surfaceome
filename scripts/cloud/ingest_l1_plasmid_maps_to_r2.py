#!/usr/bin/env python
"""Publish the L1 full-plasmid GenBank maps to public R2, with a site -> map index.

The maps are the assets of the library repository's release ``full-vectors-<date>``
(``l1_order_full_vectors_genbank.tar.gz``): every L1 order insert in the p0076 backbone,
annotated like the AXL example map. The /v1-review viewer offers each built site's map as
a download next to its protein FASTA.

**The index joins on sequence, never on numbering.** Each map carries one translated
``GENE (tagged, ...)`` CDS; its SHA-256 must equal a built site's ``tagged_protein_sha256``
in public D1 ``l1_tag_site_design_public`` for the current load, one-to-one. Joining on
(design_id, insert_after_residue) instead mislinks 172 of 3,341 sites, whose catalog and
viewer residue numbering differ. Any unmatched map or site stops the run before upload.

Objects go to ``surfaceome-structures`` under ``l1-plasmids/<release>/``:
``<plasmid_id>.gb`` (served as an attachment named ``<plasmid_id>_<GENE>.gb``),
``index.json`` (``{release, load_version, sites: {site_id: plasmid_id}}``), and the
mutable pointer ``l1-plasmids/latest.json`` (5-minute cache) so the viewer flips to
new releases atomically without a frontend deploy. Uploads use R2's S3-compatible API,
which keeps 3,000+ PUTs off the shared Cloudflare API budget, and skip keys already present.

    uv run python scripts/cloud/ingest_l1_plasmid_maps_to_r2.py \
        --maps-dir /tmp/full-vectors/genbank --release full-vectors-2026-12-09 --dry-run
    uv run python scripts/cloud/ingest_l1_plasmid_maps_to_r2.py \
        --maps-dir /tmp/full-vectors/genbank --release full-vectors-2026-12-09
"""

from __future__ import annotations

import argparse
import hashlib
import json
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from Bio import SeqIO

from accessible_surfaceome.cloud.d1_client import D1Client, D1Config
from accessible_surfaceome.cloud.r2_s3 import r2_s3_client
from accessible_surfaceome.env import load_env

BUCKET = "surfaceome-structures"
KEY_PREFIX = "l1-plasmids"
CACHE_CONTROL = "public, max-age=31536000, immutable"


def tagged_cds(path: Path) -> tuple[str, str]:
    """(gene symbol, translated protein) of the map's one tagged-protein CDS."""
    rec = SeqIO.read(path, "genbank")
    hits = [
        (f.qualifiers["label"][0].split(" (tagged,")[0], f.qualifiers["translation"][0])
        for f in rec.features
        if f.type == "CDS" and " (tagged," in f.qualifiers.get("label", [""])[0]
    ]
    if len(hits) != 1:
        raise SystemExit(f"{path.name}: expected one tagged CDS, found {len(hits)}")
    return hits[0]


def read_maps(maps_dir: Path) -> dict[str, dict]:
    """{protein sha256: {plasmid_id, gene, path}} for every ``*.gb`` in the directory."""
    out: dict[str, dict] = {}
    for path in sorted(maps_dir.glob("*.gb")):
        gene, protein = tagged_cds(path)
        sha = hashlib.sha256(protein.encode()).hexdigest()
        if sha in out:
            raise SystemExit(
                f"{path.name} and {out[sha]['path'].name} encode the same protein"
            )
        out[sha] = {"plasmid_id": path.stem, "gene": gene, "path": path}
    return out


def built_sites() -> tuple[str, list[dict]]:
    """(load_version, built sites) from public D1, paged."""
    with D1Client(D1Config.from_env_public()) as d1:
        load = d1.query(
            "SELECT load_version FROM l1_design_load_public ORDER BY rowid DESC LIMIT 1;",
            [],
        )[0]["load_version"]
        rows: list[dict] = []
        while True:
            page = d1.query(
                "SELECT site_id, gene_symbol, tagged_protein_sha256 FROM l1_tag_site_design_public "
                "WHERE load_version = ? AND status = 'built' ORDER BY site_id LIMIT 1000 OFFSET ?;",
                [load, len(rows)],
            )
            rows += page
            if len(page) < 1000:
                return load, rows


def build_index(maps: dict[str, dict], sites: list[dict]) -> dict[str, str]:
    """{site_id: plasmid_id}; exits unless sites and maps match one-to-one on protein."""
    index, missing = {}, []
    for s in sites:
        m = maps.get(s["tagged_protein_sha256"] or "")
        if m is None:
            missing.append(s["site_id"])
            continue
        if m["gene"] != s["gene_symbol"]:
            raise SystemExit(
                f"{s['site_id']}: map gene {m['gene']} != site gene {s['gene_symbol']}"
            )
        index[s["site_id"]] = m["plasmid_id"]
    unused = set(m["plasmid_id"] for m in maps.values()) - set(index.values())
    if missing or unused or len(set(index.values())) != len(index):
        raise SystemExit(
            f"site/map join is not one-to-one: {len(missing)} site(s) without a map "
            f"{missing[:5]}, {len(unused)} map(s) without a site {sorted(unused)[:5]}"
        )
    return index


def existing_keys(s3, prefix: str) -> set[str]:
    keys: set[str] = set()
    for page in s3.get_paginator("list_objects_v2").paginate(
        Bucket=BUCKET, Prefix=prefix
    ):
        keys.update(o["Key"] for o in page.get("Contents", []))
    return keys


def upload(
    s3, prefix: str, maps: dict[str, dict], index: dict, load: str, workers: int
) -> int:
    done = existing_keys(s3, prefix)
    todo = [m for m in maps.values() if f"{prefix}/{m['plasmid_id']}.gb" not in done]
    print(
        f"{len(maps)} maps; {len(maps) - len(todo)} already in R2; {len(todo)} to upload"
    )

    def put(m: dict) -> None:
        s3.put_object(
            Bucket=BUCKET,
            Key=f"{prefix}/{m['plasmid_id']}.gb",
            Body=m["path"].read_bytes(),
            ContentType="text/plain; charset=utf-8",
            ContentDisposition=f'attachment; filename="{m["plasmid_id"]}_{m["gene"]}.gb"',
            CacheControl=CACHE_CONTROL,
        )

    with ThreadPoolExecutor(max_workers=workers) as pool:
        list(pool.map(put, todo))
    body = {"release": prefix.rsplit("/", 1)[-1], "load_version": load, "sites": index}
    payload = json.dumps(body, sort_keys=True, separators=(",", ":")).encode()
    s3.put_object(
        Bucket=BUCKET,
        Key=f"{prefix}/index.json",
        Body=payload,
        ContentType="application/json",
        CacheControl="public, max-age=3600",
    )
    s3.put_object(
        Bucket=BUCKET,
        Key=f"{KEY_PREFIX}/latest.json",
        Body=payload,
        ContentType="application/json",
        CacheControl="public, max-age=300",
    )
    return len(todo)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--maps-dir", type=Path, required=True)
    ap.add_argument("--release", required=True, help="e.g. full-vectors-2026-12-09")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--workers", type=int, default=16)
    args = ap.parse_args(argv)

    load_env()
    maps = read_maps(args.maps_dir)
    load, sites = built_sites()
    index = build_index(maps, sites)
    print(f"load {load}: {len(sites)} built sites, {len(maps)} maps, joined one-to-one")
    if args.dry_run:
        return 0
    prefix = f"{KEY_PREFIX}/{args.release}"
    n = upload(r2_s3_client(), prefix, maps, index, load, args.workers)
    print(
        f"uploaded {n} map(s), {prefix}/index.json, and {KEY_PREFIX}/latest.json under {BUCKET}/"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
