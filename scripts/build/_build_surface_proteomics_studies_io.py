"""Input loading, accession normalization, and external metadata lookups for ``build_surface_proteomics_studies.py``."""

from __future__ import annotations

import argparse
import csv
import hashlib
import io
import json
import logging
import os
import re
import subprocess
import sys
import time
import xml.etree.ElementTree as ET
from collections import defaultdict
from pathlib import Path
from typing import Any

import httpx

_SCRIPT_DIR = str(Path(__file__).resolve().parent)
if _SCRIPT_DIR not in sys.path:
    sys.path.insert(0, _SCRIPT_DIR)

from _build_surface_proteomics_studies_config import (  # noqa: E402  # ty: ignore[import-not-found]
    ACCESSION_COLUMNS,
    GENE_COLUMNS,
    METHOD_AUDIT_PATH,
    PROCESSED_PREFIX,
    SOURCES_PATH,
    STATUS_BY_ROLE,
    base_accession,
)
from _build_surface_proteomics_studies_text import (  # noqa: E402  # ty: ignore[import-not-found]
    CONDITION_LABELS,
    baseline_condition,
    short_condition,
    study_stem,
)

logger = logging.getLogger(__name__)

csv.field_size_limit(1 << 30)  # some banked tables carry very long free-text cells


def _read_s3(bucket: str, key: str) -> bytes:
    import boto3

    s3 = boto3.client(
        "s3",
        endpoint_url=os.environ.get("S3_ENDPOINT_URL") or None,
        region_name=os.environ.get("S3_REGION") or None,
        aws_access_key_id=os.environ["S3_ACCESS_KEY_ID"],
        aws_secret_access_key=os.environ["S3_SECRET_ACCESS_KEY"],
    )
    return s3.get_object(Bucket=bucket, Key=key)["Body"].read()


def _git_show(args: argparse.Namespace, path: str, ref: str | None = None) -> str:
    return subprocess.run(
        ["git", "-C", args.analysis_repo, "show", f"{ref or args.analysis_ref}:{path}"],
        check=True,
        capture_output=True,
        text=True,
    ).stdout


def load_perturbed(
    args: argparse.Namespace, base: str | None = None
) -> tuple[dict, list[dict]]:
    """The perturbed-state snapshot's manifest and detections (empty with --no-perturbed)."""
    if args.no_perturbed:
        return {"datasets": []}, []
    if args.perturbed_dir:
        src = Path(args.perturbed_dir)
        manifest = json.loads((src / "manifest.json").read_text())
        text = (src / "detections_long.tsv").read_text()
    else:
        bucket = os.environ["S3_BUCKET_PROCESSED"]
        prefix = f"{PROCESSED_PREFIX}/{args.perturbed_snapshot}"
        manifest = json.loads(_read_s3(bucket, f"{prefix}/manifest.json"))
        text = _read_s3(bucket, f"{prefix}/detections_long.tsv").decode()
    # The main snapshot may itself be an overlay of a sweep (the abundance screen);
    # the perturbed arms are then built from that same sweep.
    if manifest.get("derived_from") not in (None, args.snapshot, base):
        raise SystemExit(
            f"perturbed snapshot was built from {manifest['derived_from']}, not {args.snapshot}"
        )
    return manifest, list(csv.DictReader(io.StringIO(text), delimiter="\t"))


def add_perturbed_arms(
    manifest: dict, detections: list[dict], perturbed: dict, rows: list[dict]
) -> None:
    """Append each perturbed-state arm to ``manifest``/``detections``.

    The arm takes its parent's place in the method audit, raw-data audit and cell-type
    groups (through ``recovery_parent_study``) and lists the parent's source files. Its
    own protein table is not read for quantities (it carries none), so it has no
    ``control_tsv_key`` here.
    """
    by_id = {d["study_id"]: d for d in manifest["datasets"]}
    # Name every arm of a study that has other conditions "<study> · <its own condition>",
    # baseline included, so four arms of one paper don't all read "X, A vs B".
    seen: dict[tuple[str, str], int] = defaultdict(int)
    for d in perturbed["datasets"]:
        seen[(d["parent_study_id"], short_condition(d["condition"]))] += 1
    for d in perturbed["datasets"]:
        parent = by_id.get(d["parent_study_id"])
        if parent is None:
            raise SystemExit(
                f"{d['study_id']}: parent {d['parent_study_id']} not in snapshot"
            )
        entry = {
            k: v
            for k, v in d.items()
            if k not in ("control_tsv_key", "control_tsv_sha256")
        }
        entry["recovery_parent_study"] = d["parent_study_id"]
        label = CONDITION_LABELS.get(d["study_id"]) or short_condition(d["condition"])
        if (
            d["study_id"] not in CONDITION_LABELS
            and seen[(d["parent_study_id"], short_condition(d["condition"]))] > 1
        ):
            label = f"{d['cell_or_tissue_type']}, {label}"
        entry["name"] = f"{study_stem(parent['name'], d['parent_study_id'])} · {label}"
        entry["sources"] = parent.get("sources") or []
        manifest["datasets"].append(entry)
    for sid in {d["parent_study_id"] for d in perturbed["datasets"]}:
        parent = by_id[sid]
        label = CONDITION_LABELS.get(sid) or baseline_condition(parent)
        parent["name"] = f"{study_stem(parent['name'], sid)} · {label} (baseline)"
    detections.extend(
        {
            "uniprot_accession": r["uniprot_accession"],
            "gene_symbol": r.get("gene_symbol") or "",
            "study_id": r["study_id"],
        }
        for r in rows
    )


def load_inputs(args: argparse.Namespace) -> tuple[dict, list[dict], dict, dict]:
    if args.source_dir:
        src = Path(args.source_dir)
        manifest = json.loads((src / "manifest.json").read_text())
        detections_text = (src / "detections_long.tsv").read_text()
        audit = json.loads((src / "method_audit.json").read_text())
        sources_path = src / "sources.json"
        sources = json.loads(sources_path.read_text()) if sources_path.exists() else {}
    else:
        bucket = os.environ["S3_BUCKET_PROCESSED"]
        prefix = f"{PROCESSED_PREFIX}/{args.snapshot}"
        manifest = json.loads(_read_s3(bucket, f"{prefix}/manifest.json"))
        detections_text = _read_s3(bucket, f"{prefix}/detections_long.tsv").decode()
        audit = json.loads(_git_show(args, METHOD_AUDIT_PATH))
        sources = json.loads(_git_show(args, SOURCES_PATH))
    detections = list(csv.DictReader(io.StringIO(detections_text), delimiter="\t"))
    base = (manifest.get("derived_from") or {}).get("snapshot")
    add_perturbed_arms(manifest, detections, *load_perturbed(args, base))
    return manifest, detections, audit, sources


def _pick(columns: list[str], wanted: tuple[str, ...], first: str | None) -> str | None:
    for c in ((first,) if first else ()) + wanted:
        if c in columns:
            return c
    return None


def add_registry_arms(
    manifest: dict,
    detections: list[dict],
    sources: dict,
    read_table: Any,
) -> dict[str, list[str]]:
    """Fold registry arms the snapshot manifest lacks into ``manifest``/``detections``.

    Returns ``{parent_id: [arm ids]}`` for registry ids the snapshot split into
    several arms; those are aliases, not arms of their own.
    """
    in_manifest = {d["study_id"] for d in manifest["datasets"]}
    children: dict[str, list[str]] = defaultdict(list)
    for d in manifest["datasets"]:
        if d.get("recovery_parent_study"):
            children[d["recovery_parent_study"]].append(d["study_id"])
    aliases: dict[str, list[str]] = {}
    cutoff = (manifest.get("inclusion_policy") or {}).get("base_overlap_cutoff", 0.2)
    for e in sources.get("datasets", []):
        sid = e["study_id"]
        if sid in in_manifest:
            continue
        if children.get(sid):
            aliases[sid] = sorted(children[sid])
            continue
        if not e.get("sources") or not e.get("extractions"):
            logger.warning("registry arm %s has no banked source table; skipped", sid)
            continue
        ext = e["extractions"][0]
        rows = read_table(e["sources"][ext.get("source", 0)]["key"])
        cols = list(rows[0]) if rows else []
        acc_col = _pick(cols, ACCESSION_COLUMNS, ext.get("accession"))
        gene_col = _pick(cols, GENE_COLUMNS, ext.get("gene"))
        if not acc_col:
            raise RuntimeError(f"{sid}: no accession column in {cols[:6]}")
        accs: dict[str, str] = {}
        for r in rows:
            acc = base_accession(r[acc_col] or "")
            if re.fullmatch(r"[A-Z][A-Z0-9]{5,9}", acc):
                accs.setdefault(acc, (r.get(gene_col) or "") if gene_col else "")
        role = e.get("review_role") or "hold"
        entry = dict(e)
        entry["admitted"] = (
            STATUS_BY_ROLE.get(role) in ("core", "provisional")
            and bool(e.get("surface_accessibility_evidence"))
            and float(e.get("pct_in_surf") or 0) >= cutoff
        )
        entry["paper"] = dict(e.get("paper") or {})
        manifest["datasets"].append(entry)
        for acc, gene in accs.items():
            detections.append(
                {"uniprot_accession": acc, "gene_symbol": gene, "study_id": sid}
            )
        logger.info("added registry arm %s: %d proteins", sid, len(accs))
    return aliases


def _read_external_table(key: str) -> list[dict[str, str]]:
    text = _read_s3(os.environ["S3_BUCKET_EXTERNAL"], key).decode()
    return list(csv.DictReader(io.StringIO(text), delimiter="\t"))


def _get_json(client: httpx.Client, url: str) -> Any:
    for attempt in range(6):
        r = client.get(url)
        if r.status_code == 200:
            return r.json()
        wait = float(r.headers.get("retry-after") or 10 * (attempt + 1))
        logger.warning("GET %s → %s; retrying in %.0fs", url, r.status_code, wait)
        time.sleep(wait)
    raise RuntimeError(f"GET {url} kept failing")


def load_symbols(
    api_base: str,
) -> tuple[dict[str, str], set[str], dict[str, int], dict[str, str]]:
    """Accession → display symbol, the deep-dived set, accession → 5-DB votes,
    and accession → deep-dive tier (the Worker's ``deep_dive_tier``)."""
    headers = {"User-Agent": "accessible-surfaceome build (surface-proteomics studies)"}
    with httpx.Client(timeout=120, headers=headers) as client:
        catalog = _get_json(client, f"{api_base}/v1/catalog")
        genes = _get_json(client, f"{api_base}/v1/genes")
    symbols: dict[str, str] = {}
    votes: dict[str, int] = {}
    tiers: dict[str, str] = {}
    for row in catalog["rows"]:
        acc = base_accession(row.get("uniprot") or "")
        if acc and acc not in symbols:
            symbols[acc] = row["symbol"]
            if isinstance(row.get("n_sources"), int):
                votes[acc] = row["n_sources"]
            if row.get("deep_dive") and row.get("deep_dive_tier"):
                tiers[acc] = row["deep_dive_tier"]
    deep: set[str] = set()
    for g in genes["genes"]:
        acc = base_accession(g.get("uniprot_acc") or "")
        if acc:
            deep.add(acc)
            symbols[acc] = g["gene_symbol"]
    return symbols, deep, votes, tiers


def load_canonical() -> tuple[dict[str, str], str]:
    """hgnc_id → canonical UniProt accession, from public D1 ``gene_identifier_public``.

    This is the stable-ID cache the HGNC-ID resolver (``resolve_by_hgnc_id``)
    writes, and the only sanctioned source for a gene's canonical accession.
    """
    from accessible_surfaceome.cloud.d1_client import D1Client

    rows: list[dict[str, Any]] = []
    with D1Client.public() as d1:
        offset = 0
        while True:
            page = d1.query(
                "SELECT hgnc_id, uniprot_acc, resolver_version FROM gene_identifier_public"
                " ORDER BY hgnc_id LIMIT 2000 OFFSET ?;",
                [offset],
            )
            rows += page
            offset += 2000
            if len(page) < 2000:
                break
    versions = sorted(
        {r["resolver_version"] for r in rows if r.get("resolver_version")}
    )
    canonical = {
        r["hgnc_id"]: base_accession(r["uniprot_acc"])
        for r in rows
        if r.get("uniprot_acc")
    }
    return canonical, ",".join(versions)


def load_hgnc_xrefs(path: Path) -> dict[str, set[str]]:
    """UniProt accession → HGNC ids that cross-reference it (HGNC ``uniprot_ids``)."""
    out: dict[str, set[str]] = defaultdict(set)
    with path.open(newline="") as fh:
        for row in csv.DictReader(fh, delimiter="\t"):
            for acc in (row.get("uniprot_ids") or "").split("|"):
                if acc.strip():
                    out[base_accession(acc)].add(row["hgnc_id"])
    return out


def load_uniprot_hgnc(accs: list[str]) -> tuple[dict[str, set[str]], str | None]:
    """UniProt's own HGNC cross-reference for accessions HGNC doesn't list.

    Mostly unreviewed TrEMBL entries for a gene whose canonical entry differs.
    Human entries only.
    """
    out: dict[str, set[str]] = {}
    release = None
    headers = {"User-Agent": "accessible-surfaceome build (surface-proteomics studies)"}
    url = "https://rest.uniprot.org/uniprotkb/accessions"
    with httpx.Client(timeout=120, headers=headers) as client:
        for i in range(0, len(accs), 500):
            batch = accs[i : i + 500]
            r = client.get(
                url,
                params={
                    "accessions": ",".join(batch),
                    "fields": "accession,organism_id,xref_hgnc",
                    "format": "tsv",
                    "size": 500,
                },
            )
            r.raise_for_status()
            release = r.headers.get("x-uniprot-release") or release
            for row in csv.DictReader(io.StringIO(r.text), delimiter="\t"):
                if row.get("Organism (ID)") != "9606":
                    continue
                ids = {x for x in (row.get("HGNC") or "").split(";") if x.strip()}
                if ids:
                    out[row["Entry"]] = ids
    return out, release


def normalize_accessions(
    accs: set[str],
    canonical: dict[str, str],
    hgnc_xrefs: dict[str, set[str]],
    uniprot_hgnc: Any,
) -> tuple[dict[str, str], dict[str, Any]]:
    """Map each reported accession to its gene's canonical accession.

    Accession → HGNC id (HGNC's own ``uniprot_ids`` xref first, then UniProt's
    HGNC xref) → canonical accession from ``gene_identifier_public``. Never via a
    symbol. An accession that reaches no gene, or more than one, is kept as
    reported.
    """
    canonical_accs = set(canonical.values())
    hgnc_of: dict[str, set[str]] = {}
    for acc in accs:
        if acc not in canonical_accs and acc in hgnc_xrefs:
            hgnc_of[acc] = hgnc_xrefs[acc]
    rest = sorted(a for a in accs if a not in canonical_accs and a not in hgnc_of)
    from_uniprot, release = uniprot_hgnc(rest) if rest else ({}, None)
    hgnc_of.update(from_uniprot)
    mapping: dict[str, str] = {}
    n_mapped = n_ambiguous = 0
    for acc in accs:
        if acc in canonical_accs:
            continue
        targets = {canonical[h] for h in hgnc_of.get(acc, ()) if h in canonical}
        if len(targets) == 1:
            mapping[acc] = targets.pop()
            n_mapped += 1
        elif len(targets) > 1:
            n_ambiguous += 1
    stats = {
        "n_reported": len(accs),
        "n_already_canonical": len(accs & canonical_accs),
        "n_mapped_to_canonical": n_mapped,
        "n_ambiguous_kept": n_ambiguous,
        "n_unmapped_kept": len(accs)
        - len(accs & canonical_accs)
        - n_mapped
        - n_ambiguous,
        "uniprot_release": release,
    }
    return mapping, stats


def load_names(path: Path) -> dict[str, str]:
    """Accession → approved full name, from HGNC's ``uniprot_ids`` column.

    Keyed on the accession HGNC cross-references, never on a symbol. Display only.
    """
    names: dict[str, str] = {}
    with path.open(newline="") as fh:
        for row in csv.DictReader(fh, delimiter="\t"):
            for acc in (row.get("uniprot_ids") or "").split("|"):
                acc = base_accession(acc)
                if acc and row.get("name"):
                    names.setdefault(acc, row["name"])
    return names


def load_pubmed(pmids: list[str]) -> dict[str, dict[str, Any]]:
    """First author, year, journal and title from NCBI esummary (one batched call).

    The manifest's paper block uses mixed author formats and is missing for a few
    older inputs, so PubMed is the single citation source whenever it has the PMID.
    """
    if not pmids:
        return {}
    url = "https://eutils.ncbi.nlm.nih.gov/entrez/eutils/esummary.fcgi"
    params = {"db": "pubmed", "retmode": "json", "id": ",".join(sorted(set(pmids)))}
    headers = {"User-Agent": "accessible-surfaceome build (surface-proteomics studies)"}
    r = httpx.post(url, data=params, headers=headers, timeout=120)
    r.raise_for_status()
    result = r.json()["result"]
    out: dict[str, dict[str, Any]] = {}
    for pmid in result.get("uids", []):
        e = result[pmid]
        year = (e.get("pubdate") or "")[:4]
        out[pmid] = {
            "first_author": e.get("sortfirstauthor") or None,
            "year": int(year) if year.isdigit() else None,
            "journal": e.get("source") or None,
            "title": (e.get("title") or "").rstrip(".") or None,
            "doi": next(
                (
                    i["value"]
                    for i in e.get("articleids", [])
                    if i.get("idtype") == "doi"
                ),
                None,
            ),
        }
    return out


def load_pubmed_authors(pmids: list[str]) -> dict[str, dict[str, Any]]:
    """First author's surname and the author count, from the PubMed record.

    esummary's ``sortfirstauthor`` is "Surname Initials", and a surname can
    have several words ("Cohen Yaron K"), so the surname comes from the
    efetch XML's ``LastName`` (or ``CollectiveName`` for a consortium).
    """
    if not pmids:
        return {}
    url = "https://eutils.ncbi.nlm.nih.gov/entrez/eutils/efetch.fcgi"
    params = {"db": "pubmed", "retmode": "xml", "id": ",".join(sorted(set(pmids)))}
    headers = {"User-Agent": "accessible-surfaceome build (surface-proteomics studies)"}
    r = httpx.post(url, data=params, headers=headers, timeout=120)
    r.raise_for_status()
    out: dict[str, dict[str, Any]] = {}
    for art in ET.fromstring(r.content).iter("PubmedArticle"):
        pmid = art.findtext("MedlineCitation/PMID")
        authors = [
            a
            for a in art.findall("MedlineCitation/Article/AuthorList/Author")
            if a.get("ValidYN", "Y") == "Y"
        ]
        if not pmid or not authors:
            continue
        surnames = [
            a.findtext("LastName") or a.findtext("CollectiveName") for a in authors[:2]
        ]
        out[pmid] = {
            "author_surname": surnames[0],
            "second_author_surname": surnames[1] if len(authors) == 2 else None,
            "n_authors": len(authors),
        }
    return out


def drive_file_id_from_url(url: str) -> str:
    """Extract a Google Drive file ID from a ``/file/d/<id>/`` or ``/d/<id>/`` URL."""
    m = re.search(r"/d/([A-Za-z0-9_-]{10,})", url)
    if not m:
        raise ValueError(f"cannot extract Google Drive file ID from {url!r}")
    return m.group(1)


def verify_drive_workbook_matches_s3(
    s3_bytes: bytes, drive_url: str, fetcher: Any = None
) -> str:
    """Fail if the public Google Drive workbook bytes differ from the S3 workbook."""
    s3_sha = hashlib.sha256(s3_bytes).hexdigest()
    file_id = drive_file_id_from_url(drive_url)
    dl_url = f"https://drive.usercontent.google.com/download?id={file_id}&export=download&confirm=t"
    if fetcher is None:
        r = httpx.get(dl_url, follow_redirects=True, timeout=180)
        r.raise_for_status()
        drive_bytes = r.content
    else:
        drive_bytes = fetcher(dl_url)
    drive_sha = hashlib.sha256(drive_bytes).hexdigest()
    if drive_sha != s3_sha:
        raise SystemExit(
            f"Google Drive workbook ({file_id}) is out of sync with S3: "
            f"Drive sha256={drive_sha[:16]} != S3 sha256={s3_sha[:16]}. "
            "Run `study_list.py --upload --sync-drive` in deliverome-analysis first "
            "(or pass --allow-stale-drive for local offline dev)."
        )
    return s3_sha
