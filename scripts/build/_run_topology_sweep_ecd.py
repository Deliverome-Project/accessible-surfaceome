"""Paralog pull, candidate expansion, and paralog/ortholog ECD identity (Stage 5) for ``run_topology_sweep.py``."""

from __future__ import annotations

import csv
import json
import logging
import os
import shutil
import sys
from collections import defaultdict
from pathlib import Path
from typing import Any

_SCRIPT_DIR = str(Path(__file__).resolve().parent)
if _SCRIPT_DIR not in sys.path:
    sys.path.insert(0, _SCRIPT_DIR)

from _run_topology_sweep_models import (  # noqa: E402  # ty: ignore[import-not-found]
    COMPARA_PARALOG_BY_GENE_CSV,
    SPECIES_BY_COHORT,
    Candidate,
)

logger = logging.getLogger(__name__)


def _expand_candidates_with_paralogs(
    candidates: list[Candidate],
    paralog_csv: Path,
) -> list[Candidate]:
    """Augment the candidate list with paralog UniProt accs not already in it.

    Drives the "Option A" coverage decision: every distinct paralog from the
    BioMart pull gets DeepTMHMM topology so ECD identity is computable for
    every (human, paralog) pair, regardless of full-length percent_identity
    (which is the wrong metric to threshold on for surface proteins anyway).

    Pipeline:
      1. Read paralog_ensembl_gene values from the Compara CSV
      2. Resolve each via ``gene_identifier`` (D1) → (hgnc_id, uniprot_acc,
         ensembl_gene, ncbi_gene_id) — the same stable-ID flow as the
         human_canonical cohort
      3. Filter to UniProt accs not already in the candidate set
      4. Append as virtual Candidate rows with ``selection_reason='paralog'``
         and ``triage_verdict=None``

    The returned list is the augmented set; the original ``candidates`` is
    NOT mutated. ``parse_cohort_to_jsonl`` looks up each new entry via
    ``candidate_by_acc[paralog_uniprot]`` and stamps the paralog's OWN
    HGNC ID (not the human's), so topology_public has a row per protein.
    """
    import httpx

    existing_uniprots = {c.uniprot_acc for c in candidates}
    existing_hgnc_ids = {c.hgnc_id for c in candidates}

    # Read all distinct paralog Ensembl genes from the BioMart CSV.
    paralog_ensgs: set[str] = set()
    if not paralog_csv.exists():
        logger.warning("paralog CSV missing at %s; no expansion possible", paralog_csv)
        return candidates
    with paralog_csv.open() as f:
        reader = csv.DictReader(f)
        for row in reader:
            ensg = (row.get("paralog_ensembl_gene") or "").strip().upper()
            if ensg:
                paralog_ensgs.add(ensg)
    if not paralog_ensgs:
        return candidates
    logger.info(
        "paralog expansion: %d distinct paralog Ensembl genes in BioMart CSV",
        len(paralog_ensgs),
    )

    # Bulk-resolve via gene_identifier (D1, private agents DB).
    account = os.environ.get("CLOUDFLARE_ACCOUNT_ID", "").strip()
    token = os.environ.get("CLOUDFLARE_API_TOKEN", "").strip()
    db = os.environ.get("CLOUDFLARE_D1_SURFACEOME_AGENTS_ID", "").strip()
    if not (account and token and db):
        logger.warning(
            "D1 env missing → paralog expansion skipped (rows will land with NULL "
            "ecd_pct_identity for non-candidate paralogs)"
        )
        return candidates
    url = f"https://api.cloudflare.com/client/v4/accounts/{account}/d1/database/{db}/query"
    ensg_list = sorted(paralog_ensgs)
    gi_by_ensg: dict[str, dict[str, Any]] = {}
    chunk_size = 500
    with httpx.Client(timeout=120) as client:
        for start in range(0, len(ensg_list), chunk_size):
            chunk = ensg_list[start : start + chunk_size]
            quoted = ",".join(f"'{e}'" for e in chunk)
            sql = (
                "SELECT hgnc_id, hgnc_symbol, cohort_symbol, uniprot_acc, "
                "ncbi_gene_id, ensembl_gene FROM gene_identifier "
                f"WHERE ensembl_gene IN ({quoted}) AND uniprot_acc IS NOT NULL "
                "AND uniprot_acc != ''"
            )
            resp = client.post(
                url, json={"sql": sql}, headers={"Authorization": f"Bearer {token}"}
            )
            body = resp.json()
            if not body.get("success"):
                logger.warning("gene_identifier expansion query failed: %s", body)
                continue
            result = body.get("result") or []
            if isinstance(result, dict):
                result = [result]
            for r in result:
                for row in r.get("results") or []:
                    ensg = (row.get("ensembl_gene") or "").strip().upper()
                    if ensg:
                        gi_by_ensg[ensg] = row

    # Build virtual Candidate rows for paralogs not already in the set.
    new_candidates: list[Candidate] = []
    seen_uniprots: set[str] = set()
    n_already_in_set = 0
    n_no_gi_entry = 0
    for ensg in ensg_list:
        gi = gi_by_ensg.get(ensg)
        if gi is None:
            n_no_gi_entry += 1
            continue
        hgnc_id = (gi.get("hgnc_id") or "").strip()
        uniprot_acc = (gi.get("uniprot_acc") or "").strip().upper()
        if not hgnc_id or not uniprot_acc:
            n_no_gi_entry += 1
            continue
        if uniprot_acc in existing_uniprots or hgnc_id in existing_hgnc_ids:
            n_already_in_set += 1
            continue
        if uniprot_acc in seen_uniprots:
            continue
        seen_uniprots.add(uniprot_acc)
        ncbi_raw = gi.get("ncbi_gene_id")
        new_candidates.append(
            Candidate(
                hgnc_id=hgnc_id,
                cohort_symbol=(gi.get("cohort_symbol") or gi.get("hgnc_symbol") or ""),
                uniprot_acc=uniprot_acc,
                ensembl_gene=(gi.get("ensembl_gene") or None) or None,
                ncbi_gene_id=(int(ncbi_raw) if ncbi_raw else None),
                selection_reason="paralog",
                triage_verdict=None,
            )
        )
    logger.info(
        "paralog expansion: %d new candidates added (skipped %d already in set, "
        "%d no gene_identifier entry)",
        len(new_candidates),
        n_already_in_set,
        n_no_gi_entry,
    )
    return list(candidates) + new_candidates


def maybe_pull_paralogs(
    *, override_ensembl_ids: list[str], compara_version: str
) -> Path | None:
    """Pull paralogs from BioMart, reusing the cached CSV only if it covers
    all requested Ensembl IDs.

    Coverage check: read the cached CSV's ``query_ensembl_gene`` column;
    if every override_ensembl_id appears as a query in that CSV, the
    cache is valid (same or bigger input set). Otherwise wipe the
    cached output dir and re-pull fresh. Prevents the "cached from a
    smaller dry-run input" failure mode where the orchestrator would
    happily reuse a 3-protein paralog CSV for a 6,415-protein sweep.

    The downstream ``ensembl_compara_paralogs.download_main`` understands
    ``--override-ensembl-ids`` and bypasses the HGNC TSV path entirely.
    """
    if COMPARA_PARALOG_BY_GENE_CSV.exists() and override_ensembl_ids:
        cached_ensgs: set[str] = set()
        # Prefer the download manifest's QUERIED id list over the output CSV's
        # query column. A gene with no paralogs yields no output row, so the
        # CSV alone cannot distinguish "never pulled" from "pulled, genuinely
        # has none" — and the difference decides whether we wipe a complete
        # cache. That mistake destroyed a valid 1,066-row pull over 25
        # paralog-free genes. Falls back to the CSV for manifests written
        # before ``queried_ensembl_gene_ids`` existed.
        manifest = COMPARA_PARALOG_BY_GENE_CSV.parent / "download_traceability.json"
        if manifest.exists():
            try:
                queried = (
                    json.loads(manifest.read_text())
                    .get("extras", {})
                    .get("queried_ensembl_gene_ids")
                )
                if queried:
                    cached_ensgs = {str(e).strip().upper() for e in queried if e}
            except (OSError, ValueError) as exc:
                logger.warning("could not read paralog manifest: %s", exc)
        if not cached_ensgs:
            try:
                with COMPARA_PARALOG_BY_GENE_CSV.open() as f:
                    reader = csv.DictReader(f)
                    for row in reader:
                        ensg = (row.get("query_ensembl_gene") or "").strip().upper()
                        if ensg:
                            cached_ensgs.add(ensg)
            except OSError as exc:
                logger.warning("could not read cached paralog CSV: %s", exc)
                cached_ensgs = set()
        wanted = {e.upper() for e in override_ensembl_ids if e}
        missing = wanted - cached_ensgs
        if not missing:
            logger.info(
                "paralog CSV cache valid (%d / %d requested ENSGs present); reusing",
                len(wanted & cached_ensgs),
                len(wanted),
            )
            return COMPARA_PARALOG_BY_GENE_CSV
        logger.info(
            "paralog CSV cache STALE — %d of %d requested ENSGs missing "
            "(e.g. %s); wiping and re-pulling",
            len(missing),
            len(wanted),
            sorted(missing)[:5],
        )
        shutil.rmtree(COMPARA_PARALOG_BY_GENE_CSV.parent)
    elif COMPARA_PARALOG_BY_GENE_CSV.exists():
        # No override list passed → trust the cache.
        return COMPARA_PARALOG_BY_GENE_CSV

    logger.info(
        "running ensembl_compara_paralogs download (%d Ensembl IDs)",
        len(override_ensembl_ids),
    )
    from accessible_surfaceome.sources.ensembl_compara_paralogs import download_main

    args: list[str] = ["--compara-version", compara_version]
    if override_ensembl_ids:
        args += ["--override-ensembl-ids", ",".join(override_ensembl_ids)]
    download_main(args)
    if not COMPARA_PARALOG_BY_GENE_CSV.exists():
        logger.warning("paralog CSV still missing after download attempt")
        return None
    return COMPARA_PARALOG_BY_GENE_CSV


def _load_gene_identifier_for_paralog_lookup() -> dict[str, dict[str, Any]]:
    """Index ``gene_identifier`` by Ensembl gene for paralog-side lookup.

    Both sides of a Compara paralog pair come back keyed on Ensembl gene IDs;
    we need to map those to (hgnc_id, uniprot_acc) to (a) stamp paralog_hgnc_id
    on every output row and (b) find the paralog's DeepTMHMM topology via
    its UniProt accession.
    """
    import httpx

    account = os.environ.get("CLOUDFLARE_ACCOUNT_ID", "").strip()
    token = os.environ.get("CLOUDFLARE_API_TOKEN", "").strip()
    db = os.environ.get("CLOUDFLARE_D1_SURFACEOME_AGENTS_ID", "").strip()
    if not (account and token and db):
        logger.warning(
            "gene_identifier lookup unavailable (missing D1 env vars); "
            "paralog_hgnc_id columns will be NULL"
        )
        return {}
    url = f"https://api.cloudflare.com/client/v4/accounts/{account}/d1/database/{db}/query"
    out: dict[str, dict[str, Any]] = {}
    with httpx.Client(timeout=120) as client:
        resp = client.post(
            url,
            json={
                "sql": "SELECT hgnc_id, hgnc_symbol, uniprot_acc, ensembl_gene, "
                "ncbi_gene_id FROM gene_identifier "
                "WHERE ensembl_gene IS NOT NULL AND ensembl_gene != ''",
            },
            headers={"Authorization": f"Bearer {token}"},
        )
        body = resp.json()
        if not body.get("success"):
            logger.warning("gene_identifier query failed: %s", body)
            return {}
        result = body.get("result") or []
        if isinstance(result, dict):
            result = [result]
        for r in result:
            for row in r.get("results") or []:
                ensg = (row.get("ensembl_gene") or "").strip().upper()
                if ensg:
                    out[ensg] = row
    return out


def compute_paralog_records(
    *,
    paralog_csv: Path,
    canonical_topology_jsonl: Path,
    paralog_version: str,
    compara_version: str,
) -> list[dict[str, Any]]:
    """Compute ECD identity for every (human, paralog) pair in the CSV.

    Pipeline (HGNC-keyed end to end):

      * The Compara CSV gives us paralog Ensembl gene IDs (the BioMart key).
      * ``gene_identifier`` resolves each Ensembl ID → (hgnc_id, uniprot_acc).
      * Topology lookup goes through ``topology_records.jsonl`` indexed by
        UniProt accession (stable across resolver versions).
      * Output rows carry both ``human_hgnc_id`` and ``paralog_hgnc_id`` —
        the stable join keys for the public mirror.

    For v1 we DON'T re-run DeepTMHMM on paralogs that aren't in our candidate
    universe — ``ecd_pct_identity`` is NULL for those and consumers rank
    by ``biomart_percent_identity`` instead. The orchestrator assumes the
    cohort sweep has already covered the universe's canonical isoforms.
    """
    from accessible_surfaceome.merge.paralog_ecd_identity import compute_ecd_identity

    # 1. Topology index — keyed by base UniProt accession (the stable ID,
    #    not gene_symbol, since the resolver fix is the whole point of this PR).
    topo_by_acc: dict[str, dict[str, Any]] = {}
    with canonical_topology_jsonl.open() as f:
        for line in f:
            rec = json.loads(line)
            topo_by_acc[rec["uniprot_accession"]] = rec

    # 2. gene_identifier index — keyed by Ensembl gene (the join key on the
    #    BioMart side). Lets us turn paralog_ensembl_gene → hgnc_id +
    #    uniprot_acc without re-resolving from symbol.
    gi_by_ensg = _load_gene_identifier_for_paralog_lookup()
    logger.info(
        "gene_identifier loaded for paralog ENSG-resolution: %d rows", len(gi_by_ensg)
    )

    out: list[dict[str, Any]] = []
    by_human_gene: dict[str, list[dict[str, Any]]] = defaultdict(list)

    with paralog_csv.open() as f:
        reader = csv.DictReader(f)
        for row in reader:
            # Compara CSV (output of ensembl_compara_paralogs.download_main)
            human_ensg = (row.get("query_ensembl_gene") or "").strip().upper()
            paralog_ensg = (row.get("paralog_ensembl_gene") or "").strip().upper()
            family_id = (row.get("family_id") or "").strip()
            paralogy_type = (row.get("paralogy_type") or "").strip()
            biomart_pct_raw = (row.get("percent_identity") or "").strip()
            biomart_pct = float(biomart_pct_raw) if biomart_pct_raw else None
            is_high_conf = int((row.get("is_high_confidence") or "0").strip() or "0")

            # Stable-ID lookup via gene_identifier (HGNC-keyed). Symbol
            # fallbacks to the Compara CSV were removed after PR #30 landed
            # — if gene_identifier doesn't resolve an Ensembl gene, the row
            # ends up with NULL stable IDs and gets dropped downstream by
            # the upload script. That's correct: pre-PR-30 symbol fallbacks
            # were a known mis-resolution vector.
            human_gi = gi_by_ensg.get(human_ensg) or {}
            paralog_gi = gi_by_ensg.get(paralog_ensg) or {}

            human_hgnc_id = (human_gi.get("hgnc_id") or "").strip() or None
            human_uniprot = (human_gi.get("uniprot_acc") or "").strip().upper() or None
            human_sym = (human_gi.get("hgnc_symbol") or "").strip() or None

            paralog_hgnc_id = (paralog_gi.get("hgnc_id") or "").strip() or None
            paralog_uniprot = (
                paralog_gi.get("uniprot_acc") or ""
            ).strip().upper() or None
            paralog_sym = (paralog_gi.get("hgnc_symbol") or "").strip() or None

            human_record = topo_by_acc.get(human_uniprot) if human_uniprot else None
            paralog_record = (
                topo_by_acc.get(paralog_uniprot) if paralog_uniprot else None
            )

            ecd_result = None
            if human_record is not None and paralog_record is not None:
                ecd_result = compute_ecd_identity(
                    human_topology=human_record["per_residue_topology"],
                    human_sequence=human_record["sequence"],
                    paralog_topology=paralog_record["per_residue_topology"],
                    paralog_sequence=paralog_record["sequence"],
                )

            row_out = {
                "paralog_version": paralog_version,
                "human_hgnc_id": human_hgnc_id,
                "human_ensembl_gene": human_ensg,
                "human_uniprot_acc": human_uniprot or None,
                "human_gene_symbol": human_sym or None,
                "paralog_hgnc_id": paralog_hgnc_id,
                "paralog_ensembl_gene": paralog_ensg,
                "paralog_uniprot_acc": paralog_uniprot or None,
                "paralog_gene_symbol": paralog_sym or None,
                "family_id": family_id or None,
                "biomart_percent_identity": biomart_pct,
                "ecd_pct_identity": ecd_result.ecd_pct_identity if ecd_result else None,
                "n_ecd_loops_compared": ecd_result.n_ecd_loops_compared
                if ecd_result
                else 0,
                "paralogy_type": paralogy_type or None,
                "is_high_confidence": is_high_conf,
                "compara_version": compara_version,
            }
            out.append(row_out)
            by_human_gene[human_ensg].append(row_out)

    # Assign rank_by_ecd_identity per human gene (1 = closest; NULLs last).
    for _human_ensg, group in by_human_gene.items():
        ranked = sorted(
            group,
            key=lambda r: (
                r["ecd_pct_identity"] is None,  # False (has value) sorts first
                -(r["ecd_pct_identity"] or 0.0),
            ),
        )
        for i, r in enumerate(ranked, 1):
            r["rank_by_ecd_identity"] = i if r["ecd_pct_identity"] is not None else None
    return out


def compute_ortholog_ecd_records(
    *,
    candidates: list[Candidate],
    cohort_jsonl_paths: dict[str, Path],
    ortholog_human_hgnc_maps: dict[str, dict[str, str]],
    ortholog_metadata_maps: dict[str, dict[str, dict[str, str]]] | None = None,
    ortholog_ecd_version: str,
    compara_release: str,
) -> list[dict[str, Any]]:
    """Compute per-loop BLOSUM62 ECD identity between each human canonical
    and its mouse/cyno one2one ortholog.

    Mirrors ``compute_paralog_records`` — same per-loop alignment algorithm,
    same length-weighted aggregation. Input here is the cross-species join
    rather than the within-species paralog pairs:

      * human topology+sequence from cohort_jsonl_paths['human_canonical']
        (keyed by uniprot_acc)
      * ortholog topology+sequence from cohort_jsonl_paths[<ortholog_cohort>]
        (keyed by uniprot_acc)
      * ortholog→human mapping from ``ortholog_human_hgnc_maps`` (the
        same dict the parser uses to stamp hgnc_id on ortholog topology rows)

    Returns one row per (human_hgnc_id, species, ortholog_uniprot_acc). The
    biomart_percent_identity column is left NULL here — that value lives
    in the existing ``compara_ortholog`` row and can be joined on
    (species, human_ensembl_gene, ortholog_ensembl_gene) at query time.
    Storing it here would duplicate Compara state without adding info.
    """
    from accessible_surfaceome.merge.paralog_ecd_identity import compute_ecd_identity

    # Build human topology index keyed by uniprot_acc.
    human_topo: dict[str, dict[str, Any]] = {}
    human_jsonl = cohort_jsonl_paths.get("human_canonical")
    if human_jsonl is None or not human_jsonl.exists():
        logger.warning("human_canonical JSONL missing — ortholog ECD = no rows")
        return []
    # Also index by hgnc_id for the human-side metadata (uniprot_acc, ensembl_gene)
    human_topo_by_hgnc: dict[str, dict[str, Any]] = {}
    with human_jsonl.open() as f:
        for line in f:
            rec = json.loads(line)
            human_topo[rec["uniprot_accession"]] = rec
            if rec.get("hgnc_id"):
                human_topo_by_hgnc[rec["hgnc_id"]] = rec

    # candidate hgnc_id → ensembl_gene + uniprot_acc (for output denormalization)
    cand_by_hgnc: dict[str, Candidate] = {c.hgnc_id: c for c in candidates}

    out: list[dict[str, Any]] = []
    for ortholog_cohort, hgnc_map in ortholog_human_hgnc_maps.items():
        if not hgnc_map:
            continue
        species = SPECIES_BY_COHORT[ortholog_cohort]  # 'mouse' or 'cynomolgus'
        meta_map = (ortholog_metadata_maps or {}).get(ortholog_cohort, {})
        ortholog_jsonl = cohort_jsonl_paths.get(ortholog_cohort)
        if ortholog_jsonl is None or not ortholog_jsonl.exists():
            logger.warning("%s JSONL missing — skipping for ECD", ortholog_cohort)
            continue
        # Build ortholog topology index keyed by uniprot_acc.
        ortho_topo: dict[str, dict[str, Any]] = {}
        with ortholog_jsonl.open() as f:
            for line in f:
                rec = json.loads(line)
                ortho_topo[rec["uniprot_accession"]] = rec

        n_with_ecd = 0
        n_no_topology = 0
        for ortho_uniprot, human_hgnc in hgnc_map.items():
            ortho_rec = ortho_topo.get(ortho_uniprot)
            human_rec = human_topo_by_hgnc.get(human_hgnc)
            cand = cand_by_hgnc.get(human_hgnc)

            ecd_pct = None
            n_loops = 0
            if ortho_rec is not None and human_rec is not None:
                result = compute_ecd_identity(
                    human_topology=human_rec["per_residue_topology"],
                    human_sequence=human_rec["sequence"],
                    paralog_topology=ortho_rec["per_residue_topology"],
                    paralog_sequence=ortho_rec["sequence"],
                )
                ecd_pct = result.ecd_pct_identity
                n_loops = result.n_ecd_loops_compared
                if ecd_pct is not None:
                    n_with_ecd += 1
            else:
                n_no_topology += 1

            meta = meta_map.get(ortho_uniprot, {})
            out.append(
                {
                    "ortholog_ecd_version": ortholog_ecd_version,
                    "human_hgnc_id": human_hgnc,
                    "human_uniprot_acc": (cand.uniprot_acc if cand else None),
                    "human_ensembl_gene": (cand.ensembl_gene if cand else None),
                    "human_gene_symbol": (cand.cohort_symbol if cand else None),
                    "species": species,
                    "ortholog_uniprot_acc": ortho_uniprot,
                    # Real species Ensembl gene ID + gene symbol from BioMart
                    # (via compara_ortholog → OrthologTarget). The .3line header's
                    # uniprot_entry_name (e.g. SRC_MOUSE) is NOT a gene symbol —
                    # using it caused the FK to compara_ortholog to never join.
                    "ortholog_ensembl_gene": meta.get("ortholog_ensembl_gene"),
                    "ortholog_gene_symbol": meta.get("ortholog_gene_symbol"),
                    "biomart_percent_identity": None,  # joined from compara_ortholog at query time
                    "ecd_pct_identity": ecd_pct,
                    "n_ecd_loops_compared": n_loops,
                    "compara_release": compara_release,
                }
            )
        logger.info(
            "ortholog ECD %s: %d rows, %d with ECD, %d missing topology",
            ortholog_cohort,
            len(hgnc_map),
            n_with_ecd,
            n_no_topology,
        )
    return out


def write_ortholog_ecd_jsonl(path: Path, rows: list[dict[str, Any]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8") as f:
        for r in rows:
            f.write(json.dumps(r, sort_keys=True) + "\n")


def write_paralog_jsonl(path: Path, rows: list[dict[str, Any]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8") as f:
        for r in rows:
            f.write(json.dumps(r, sort_keys=True) + "\n")
