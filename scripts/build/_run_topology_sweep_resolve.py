"""Ortholog and isoform resolution helpers (Stage 2) for ``run_topology_sweep.py``."""

from __future__ import annotations

import csv
import json
import logging
import os
import sys
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from typing import Any

from accessible_surfaceome.sources.deeptmhmm import fetch_text_with_retries

_SCRIPT_DIR = str(Path(__file__).resolve().parent)
if _SCRIPT_DIR not in sys.path:
    sys.path.insert(0, _SCRIPT_DIR)

from _run_topology_sweep_models import (  # noqa: E402  # ty: ignore[import-not-found]
    ORTHOLOG_SPECIES,
    Candidate,
    IsoformSpec,
    OrthologTarget,
)

logger = logging.getLogger(__name__)


def _resolve_ortholog_targets_from_d1(
    candidates: list[Candidate], *, species_key: str
) -> list[OrthologTarget]:
    """Query ``compara_ortholog`` (private D1) for orthologs of the candidate set.

    The public D1's compara_ortholog is populated (~9k rows, mouse+cyno,
    release ``ensembl_compara_2026_05_12``); the private D1 carries the
    same data. Filters to ``orthology_type='ortholog_one2one' AND
    is_high_confidence=1`` and joins to the candidate set on
    ``human_ensembl_gene`` (resolved via gene_identifier — the legitimate
    stable-ID join).

    Returns one ``OrthologTarget`` per (human_hgnc_id, ortholog_ensembl_gene);
    no symbol-keyed paths.
    """
    import httpx

    species, taxon_id = ORTHOLOG_SPECIES[species_key]

    # Build a {human_ensembl_gene → human_hgnc_id} map from the candidate set —
    # the only thing we need to project HGNC IDs onto the ortholog rows.
    ensg_to_hgnc: dict[str, str] = {}
    for c in candidates:
        if c.ensembl_gene and c.hgnc_id:
            ensg_to_hgnc[c.ensembl_gene.upper()] = c.hgnc_id
    if not ensg_to_hgnc:
        logger.warning(
            "no candidates have ensembl_gene → %s cohort will be empty", species_key
        )
        return []

    account = os.environ.get("CLOUDFLARE_ACCOUNT_ID", "").strip()
    token = os.environ.get("CLOUDFLARE_API_TOKEN", "").strip()
    db = os.environ.get("CLOUDFLARE_D1_SURFACEOME_AGENTS_ID", "").strip()
    if not (account and token and db):
        logger.warning("D1 env vars missing → %s cohort will be empty", species_key)
        return []

    # D1 has no IN-list size cap but per-statement payload is bounded; chunk to
    # keep each request small. 500 IDs per chunk is well under SQLite/D1 limits.
    url = f"https://api.cloudflare.com/client/v4/accounts/{account}/d1/database/{db}/query"
    ensg_list = sorted(ensg_to_hgnc)
    out: list[OrthologTarget] = []
    seen: set[tuple[str, str]] = set()
    chunk_size = 500
    with httpx.Client(timeout=120) as client:
        for start in range(0, len(ensg_list), chunk_size):
            chunk = ensg_list[start : start + chunk_size]
            quoted = ",".join(f"'{e}'" for e in chunk)
            sql = (
                "SELECT human_ensembl_gene, ortholog_ensembl_gene, "
                "ortholog_gene_symbol, percent_identity FROM compara_ortholog "
                f"WHERE species = '{species}' AND orthology_type = 'ortholog_one2one' "
                f"AND is_high_confidence = 1 AND human_ensembl_gene IN ({quoted})"
            )
            resp = client.post(
                url, json={"sql": sql}, headers={"Authorization": f"Bearer {token}"}
            )
            body = resp.json()
            if not body.get("success"):
                logger.warning("D1 compara_ortholog query failed: %s", body)
                continue
            result = body.get("result") or []
            if isinstance(result, dict):
                result = [result]
            for r in result:
                for row in r.get("results") or []:
                    h_ensg = (row.get("human_ensembl_gene") or "").upper()
                    o_ensg = (row.get("ortholog_ensembl_gene") or "").upper()
                    if not h_ensg or not o_ensg:
                        continue
                    h_hgnc = ensg_to_hgnc.get(h_ensg)
                    if not h_hgnc:
                        continue
                    key = (h_hgnc, o_ensg)
                    if key in seen:
                        continue
                    seen.add(key)
                    pct_raw = row.get("percent_identity")
                    pct = float(pct_raw) if pct_raw is not None else None
                    out.append(
                        OrthologTarget(
                            human_hgnc_id=h_hgnc,
                            human_ensembl_gene=h_ensg,
                            ortholog_ensembl_gene=o_ensg,
                            ortholog_gene_symbol=(
                                row.get("ortholog_gene_symbol") or ""
                            ).strip(),
                            species_taxon_id=taxon_id,
                            percent_identity=pct,
                        )
                    )
    logger.info(
        "compara_ortholog: %d %s targets for %d candidate Ensembl genes",
        len(out),
        species_key,
        len(ensg_list),
    )
    return out


def _resolve_ortholog_uniprots(
    targets: list[OrthologTarget],
    *,
    cache_path: Path,
    max_workers: int = 4,
    human_seq_by_hgnc: dict[str, str] | None = None,
) -> dict[str, str]:
    """Resolve ortholog Ensembl gene IDs to UniProt accessions via UniProt search.

    The ``compara_ortholog`` D1 table has ``ortholog_uniprot_acc IS NULL``
    everywhere — Compara only carries Ensembl xrefs. We resolve on demand
    by hitting UniProt's REST search.

    When ``human_seq_by_hgnc`` is supplied (mapping ``human_hgnc_id`` → the
    human canonical residue sequence) the resolver selects the ortholog
    isoform with the highest coverage-normalized identity to the human
    canonical — rejecting truncated TrEMBL fragments (e.g. cyno EGFR's 704-aa
    ECD-only ``A0A2K5WKD8``) in favour of the full-length true ortholog
    (``A0A2K5WK39``). Without it, the resolver falls back to its tiered
    longest-entry heuristic.

    Cached to disk at ``cache_path`` (TSV: ``ensembl_gene\\ttaxon_id\\tuniprot_acc``)
    so repeated runs don't re-hit UniProt for the same orthologs. Cache is
    keyed (ensembl_gene, taxon_id) so a follow-up run with a different
    species doesn't clobber an existing resolution. NOTE: switching the
    selection criterion invalidates old caches — use a fresh ``cache_path``
    (``ortholog_uniprot_resolution_byidentity.tsv``) so length-based picks
    don't carry over.
    """
    from accessible_surfaceome.sources.deeptmhmm import resolve_uniprot_by_ensembl_gene

    human_seq_by_hgnc = human_seq_by_hgnc or {}

    cache: dict[tuple[str, int], str] = {}
    if cache_path.exists():
        with cache_path.open() as f:
            reader = csv.DictReader(f, delimiter="\t")
            for r in reader:
                ensg = (r.get("ensembl_gene") or "").strip().upper()
                taxon_raw = (r.get("taxon_id") or "").strip()
                acc = (r.get("uniprot_acc") or "").strip().upper()
                if ensg and taxon_raw and acc:
                    cache[(ensg, int(taxon_raw))] = acc
    logger.info("ortholog UniProt cache: %d hits already on disk", len(cache))

    needed = [
        t for t in targets if (t.ortholog_ensembl_gene, t.species_taxon_id) not in cache
    ]
    if not needed:
        return {
            t.ortholog_ensembl_gene: cache[
                (t.ortholog_ensembl_gene, t.species_taxon_id)
            ]
            for t in targets
            if (t.ortholog_ensembl_gene, t.species_taxon_id) in cache
        }

    logger.info(
        "resolving %d ortholog Ensembl gene IDs → UniProt accs via REST", len(needed)
    )
    n_resolved = 0
    n_unresolved = 0

    def worker(target: OrthologTarget) -> tuple[OrthologTarget, str | None]:
        acc = resolve_uniprot_by_ensembl_gene(
            target.ortholog_ensembl_gene,
            organism_taxon_id=target.species_taxon_id,
            ortholog_gene_symbol=target.ortholog_gene_symbol,
            human_canonical_sequence=human_seq_by_hgnc.get(target.human_hgnc_id),
        )
        return target, acc

    cache_path.parent.mkdir(parents=True, exist_ok=True)
    # Append-mode write — preserves previously-resolved entries across cohorts/runs.
    write_header = not cache_path.exists()
    with cache_path.open("a", encoding="utf-8") as f:
        if write_header:
            f.write("ensembl_gene\ttaxon_id\tuniprot_acc\n")
        with ThreadPoolExecutor(max_workers=max_workers) as pool:
            for target, acc in pool.map(worker, needed):
                if acc:
                    cache[(target.ortholog_ensembl_gene, target.species_taxon_id)] = acc
                    f.write(
                        f"{target.ortholog_ensembl_gene}\t{target.species_taxon_id}\t{acc}\n"
                    )
                    n_resolved += 1
                else:
                    n_unresolved += 1
                if (n_resolved + n_unresolved) % 100 == 0:
                    f.flush()
    logger.info(
        "ortholog UniProt resolution: %d new resolved, %d unresolved",
        n_resolved,
        n_unresolved,
    )

    return {
        t.ortholog_ensembl_gene: cache.get(
            (t.ortholog_ensembl_gene, t.species_taxon_id), ""
        )
        for t in targets
    }


def _parse_isoform_fasta_payload(text: str) -> list[tuple[str, str]]:
    """Split a UniProt FASTA payload into ``[(isoform_acc_full, sequence), ...]``.

    UniProt's ``search?...&format=fasta&includeIsoform=true`` returns multiple
    records concatenated; we split on ``\\n>`` and parse each header to pull
    the second pipe-delimited field (the accession; canonical or
    isoform-suffixed). Records with empty sequence are dropped.
    """
    out: list[tuple[str, str]] = []
    if not text:
        return out
    # Strip leading whitespace so the first record starts with '>'.
    payload = text.lstrip()
    if not payload.startswith(">"):
        return out
    # Split on '\n>' so each chunk (except the first) loses its '>' prefix —
    # we re-attach below for uniform parsing.
    chunks = payload.split("\n>")
    for idx, chunk in enumerate(chunks):
        block = chunk if idx == 0 else ">" + chunk
        lines = [ln.rstrip() for ln in block.splitlines() if ln.strip()]
        if not lines or not lines[0].startswith(">"):
            continue
        header = lines[0]
        # 'sp|P12931-2|SRC_HUMAN ...' → ['sp', 'P12931-2', 'SRC_HUMAN ...']
        parts = header[1:].split("|")
        if len(parts) < 2:
            continue
        acc_full = parts[1].strip()
        if not acc_full:
            continue
        sequence = "".join(lines[1:]).strip().upper()
        if not sequence:
            continue
        out.append((acc_full, sequence))
    return out


def _resolve_isoforms_for_candidates(
    candidates: list[Candidate],
    *,
    cache_path: Path,
    max_workers: int = 8,
    fetch_fn: Callable[..., tuple[str, Any]] | None = None,
) -> list[IsoformSpec]:
    """Resolve all alternative isoforms for the human candidate set via UniProt.

    For each unique candidate ``uniprot_acc`` (the canonical), hit UniProt's
    ``search?query=accession:<acc>&format=fasta&includeIsoform=true`` endpoint,
    parse the multi-record FASTA, and emit one ``IsoformSpec`` per
    NON-CANONICAL isoform (i.e. accs containing a ``-`` suffix). Canonicals
    are skipped because they already live in the ``human_canonical`` cohort.

    Caches per-canonical results to ``cache_path`` as JSONL with one line per
    canonical_acc; status is ``ok`` (had alts), ``no_isoforms`` (only canonical
    returned), or ``error`` (UniProt fetch failed). On re-runs, candidates
    whose canonical has any status line are skipped.

    Parallelized with a ``ThreadPoolExecutor`` (default 8 workers) and a
    200ms per-request delay inside ``fetch_text_with_retries`` so we stay
    polite to the UniProt REST gateway.

    Each emitted ``IsoformSpec`` carries the parent candidate's
    ``cohort_symbol`` (→ ``gene_symbol``) and ``hgnc_id`` so the downstream
    orchestrator can stamp stable IDs onto topology_public rows.
    """
    fetcher = fetch_fn if fetch_fn is not None else fetch_text_with_retries
    cache_path.parent.mkdir(parents=True, exist_ok=True)

    # Load existing cache: {canonical_acc → {"status", "isoform_ids", "sequences"}}.
    cache: dict[str, dict[str, Any]] = {}
    if cache_path.exists():
        with cache_path.open(encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if not line:
                    continue
                try:
                    entry = json.loads(line)
                except json.JSONDecodeError:
                    continue
                acc = (entry.get("canonical_acc") or "").strip().upper()
                if acc:
                    cache[acc] = entry
    logger.info("isoform-resolution cache: %d canonicals already resolved", len(cache))

    # Unique candidate accs (preserve a back-map to the candidate row for
    # per-isoform gene_symbol / hgnc_id stamping). On collisions (multiple
    # candidates sharing one uniprot_acc — rare but possible across paralog
    # expansion), first wins for stamping.
    candidate_by_acc: dict[str, Candidate] = {}
    for c in candidates:
        if c.uniprot_acc and c.uniprot_acc not in candidate_by_acc:
            candidate_by_acc[c.uniprot_acc] = c
    unique_accs = sorted(candidate_by_acc)
    needed = [acc for acc in unique_accs if acc not in cache]
    logger.info(
        "isoform resolution: %d candidates, %d to fetch (%d cache hits)",
        len(unique_accs),
        len(needed),
        len(unique_accs) - len(needed),
    )

    def worker(canonical_acc: str) -> dict[str, Any]:
        url = (
            "https://rest.uniprot.org/uniprotkb/search"
            f"?query=accession:{canonical_acc}&format=fasta&includeIsoform=true"
        )
        try:
            text, _ = fetcher(
                url,
                timeout=30,
                retry_max_attempts=3,
                min_request_interval_ms=200,
            )
        except Exception as exc:  # noqa: BLE001 - cache the error and move on
            return {
                "canonical_acc": canonical_acc,
                "isoform_ids": [],
                "sequences": {},
                "status": "error",
                "error": str(exc)[:300],
            }
        records = _parse_isoform_fasta_payload(text)
        isoform_ids = [acc_full for acc_full, _ in records]
        # NON-canonical sequences only — the canonical lives in the
        # human_canonical FASTA cache already.
        sequences = {acc_full: seq for acc_full, seq in records if "-" in acc_full}
        if not sequences:
            return {
                "canonical_acc": canonical_acc,
                "isoform_ids": isoform_ids,
                "sequences": {},
                "status": "no_isoforms",
            }
        return {
            "canonical_acc": canonical_acc,
            "isoform_ids": isoform_ids,
            "sequences": sequences,
            "status": "ok",
        }

    # Append fresh entries to the cache file as they arrive so a crash mid-run
    # doesn't lose work.
    #
    # Durability policy (regression on 2026-05-26 reboot): open with
    # ``buffering=1`` (line-buffered) so each JSON line auto-flushes to
    # the kernel page cache on the trailing ``\n``. Without this, the
    # previous every-200-entries explicit flush left up to ~199 entries
    # in Python's user-space buffer at any moment; a SIGKILL or hard
    # reboot dropped them entirely (we lost ~6,000 / 6,400 fetches that
    # way). Line buffering gives kernel-page-cache durability per-write
    # — survives a process crash. Full disk-fsync per write would cost
    # ~50-100 ms each on SSD and isn't justified; the page cache is
    # durable across process crashes, which was the failure mode.
    if needed:
        n_done = 0
        with cache_path.open("a", encoding="utf-8", buffering=1) as cache_f:
            with ThreadPoolExecutor(max_workers=max_workers) as pool:
                futures = {pool.submit(worker, acc): acc for acc in needed}
                for fut in as_completed(futures):
                    entry = fut.result()
                    cache[entry["canonical_acc"]] = entry
                    # Line-buffered: this write auto-flushes on the
                    # trailing newline. No explicit flush() needed.
                    cache_f.write(json.dumps(entry, sort_keys=True) + "\n")
                    n_done += 1
                    if n_done % 200 == 0:
                        logger.info(
                            "  isoform resolution progress: %d/%d",
                            n_done,
                            len(needed),
                        )
        logger.info(
            "  isoform resolution complete: %d fetched, %d total cached",
            n_done,
            len(cache),
        )

    # Flatten cache → list[IsoformSpec], one entry per NON-canonical isoform.
    out: list[IsoformSpec] = []
    n_ok = 0
    n_no_iso = 0
    n_err = 0
    for canonical_acc in unique_accs:
        entry = cache.get(canonical_acc)
        if entry is None:
            continue
        status = entry.get("status")
        if status == "no_isoforms":
            n_no_iso += 1
            continue
        if status == "error":
            n_err += 1
            continue
        if status != "ok":
            continue
        cand = candidate_by_acc.get(canonical_acc)
        if cand is None:
            continue
        sequences = entry.get("sequences") or {}
        for isoform_acc_full, sequence in sequences.items():
            # Defensive: skip empty + skip the canonical if it slipped in.
            if not sequence or "-" not in isoform_acc_full:
                continue
            out.append(
                IsoformSpec(
                    canonical_acc=canonical_acc,
                    isoform_acc_full=isoform_acc_full,
                    gene_symbol=cand.cohort_symbol,
                    hgnc_id=cand.hgnc_id,
                    sequence=sequence,
                )
            )
        n_ok += 1
    logger.info(
        "  isoform resolution summary: %d canonicals with isoforms, "
        "%d with none, %d errored → %d total alt isoforms",
        n_ok,
        n_no_iso,
        n_err,
        len(out),
    )
    return out


def _write_isoform_fastas_to_cache(
    specs: list[IsoformSpec],
    *,
    cache_dir: Path,
) -> dict[str, Path]:
    """Write each isoform's FASTA to ``cache_dir`` keyed by ``isoform_acc_full``.

    Mirrors the canonical-FASTA cache pattern: skip if the file already exists
    and is non-empty. Header uses the UniProt-style ``sp|ACC|ENTRY_NAME …``
    layout so downstream parsers (``parse_3line``, ``assemble_batch_fasta``)
    Just Work. Sequence is wrapped at 60 characters per FASTA convention.
    """
    cache_dir.mkdir(parents=True, exist_ok=True)
    out: dict[str, Path] = {}
    for spec in specs:
        path = cache_dir / f"{spec.isoform_acc_full}.fasta"
        if path.exists() and path.stat().st_size > 0:
            out[spec.isoform_acc_full] = path
            continue
        header = f">sp|{spec.isoform_acc_full}|{spec.gene_symbol}_HUMAN isoform fetched from UniProt"
        seq = spec.sequence.strip().upper()
        wrapped = "\n".join(seq[i : i + 60] for i in range(0, len(seq), 60))
        path.write_text(header + "\n" + wrapped + "\n", encoding="utf-8")
        out[spec.isoform_acc_full] = path
    return out
