"""Build the viewer's surface-proteomics study index and per-protein presence table.

Source: the S3E8 cross-method surfaceome study compendium (deliverome-analysis,
``analysis/sprint3/s3e8-cross-method-surfaceome/``). One published snapshot holds
every human-only study arm we ingested, with the review decision for each:

* ``manifest.json`` — one entry per study arm: paper, method family, cell/tissue
  context, review role (core / provisional / hold / below_adjusted_screen /
  complementary) and whether the labeling chemistry reached intact cells.
* ``detections_long.tsv`` — one row per (arm, current UniProt accession). The
  accessions are already mapped through UniProt's secondary-accession history.
* ``method_audit.json`` — the per-paper methods-section audit (committed in the
  analysis repo, not in the snapshot). Its ``intact_cell_labeling`` field
  overrides the manifest's ``surface_accessibility_evidence`` flag when present.
  An arm split out of a parent study (``recovery_parent_study``) inherits the
  parent's audit entry.
* ``sources.json`` — the analysis repo's study registry. An arm it lists that
  the snapshot manifest lacks is added from its banked source table (George
  2026 was wired in after the sweep and is missing from the sweep-v5 manifest).
  A registry id the snapshot split into several arms becomes an alias, so a
  link to the parent id (``?arm=vilen-2022``) opens all of its arms.
* the perturbed-state snapshot (``PERTURBED_SNAPSHOT``, built from the same sweep by
  the analysis repo's ``perturbed_arms.py``) — one arm per non-baseline condition of an
  input (senescent, infected, knockout, treated or diseased samples). Each is shown with
  status ``perturbed`` ("Other condition") and never counted, and it takes its parent's
  method audit, raw-data row, source files and cell-type group.

Outputs (committed; the viewer serves them as static files):

* ``viewer/public/data/surface-proteomics/studies.json`` — snapshot provenance
  plus one entry per arm (``arms[i]`` is the arm with index ``i``).
* ``viewer/public/data/surface-proteomics/presence/{NN}.json`` — the presence
  table, sharded by :func:`shard_of` so a gene page fetches one ~30 KB file
  instead of the whole table. Each shard maps a base UniProt accession to
  ``{"s": symbol, "d": 1 if it has a deep-dive page, "a": [arm indices],
  "n": HGNC full name, "v": number of the five source databases listing it,
  "t": deep-dive tier}`` (``n`` / ``v`` / ``t`` omitted when unknown). Reported
  accessions are first normalized to the gene's canonical accession through the
  HGNC-ID path (:func:`normalize_accessions`).

Only arms with an ``admitted`` review decision (core / provisional) count as
surface detections. Held arms (e.g. a fully imputed published matrix, where per-
sample detection can't be recovered), arms below the reference-overlap screen,
and comparators (membrane fractionation, inner-leaflet labeling) are kept and
labeled so the viewer can show them as "listed, not counted".

Whole-lysate arms are not published at all: an arm whose measurement is neither
on intact cells nor on a membrane fraction (per :func:`method_class` — for
example hydrazide or boronic-acid N-glycopeptide capture from whole-cell or
whole-tumor lysate) is dropped from both outputs. Their ids are recorded in
``studies.json`` under ``excluded_arms``.

Joins are on UniProt accession with isoform suffixes stripped, never on gene
symbols. Symbols are display-only, taken from the public catalog (falling back
to the study's own symbol column when the catalog has no row for the accession).

* ``methods.json`` and ``surface_proteomics_methods.tsv`` — per-arm methods and
  source detail (:func:`build_methods`): the source files with their public
  links, the method audit (labeling, beads, instrument), the extraction filters
  and sample-to-group mapping, and the review decision with its rationale.

Nothing from the analysis repo's ``outreach/`` prefix, and no author contact
details, are read or written. Internal storage keys (S3 paths) are never
written: a source file is named by its file name and linked only through a
public URL, or through the paper or repository accession.

Run (S3 credentials as in deliverome-analysis's ``.env``)::

    uv run python scripts/build/build_surface_proteomics_studies.py \\
        --env-file ~/git/deliverome-analysis/.env \\
        --analysis-repo ~/git/deliverome-analysis \\
        --analysis-ref <deliverome-analysis commit>

or from local copies of the three inputs with ``--source-dir DIR`` (holding
``manifest.json``, ``detections_long.tsv`` and ``method_audit.json``).
"""

from __future__ import annotations

import argparse
import hashlib
import json
import logging
import os
import shutil
import sys
from collections import defaultdict
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from accessible_surfaceome.env import load_env

_SCRIPT_DIR = str(Path(__file__).resolve().parent)
if _SCRIPT_DIR not in sys.path:
    sys.path.insert(0, _SCRIPT_DIR)

from _build_surface_proteomics_studies_config import (  # noqa: E402, F401  # ty: ignore[import-not-found]
    ACCESSION_COLUMNS,
    ANALYSIS_DIR,
    API_BASE,
    CELL_GROUPS,
    COUNT_COLUMNS,
    FAMILY_LABEL,
    GENE_COLUMNS,
    HGNC_TSV,
    METHOD_AUDIT_PATH,
    METHODS_TSV_COLS,
    MIN_MEMBRANE_VALUES,
    MIN_SURFACE_VALUES,
    N_SHARDS,
    OUT_DIR,
    PER_LINE_TABLES,
    PERTURBED_SNAPSHOT,
    PROCAN_KEY,
    PROCESSED_PREFIX,
    RAFT_PREPS,
    RAW_DATA_PATH,
    RAW_FLAGS,
    REPO_ROOT,
    SNAPSHOT,
    SOURCES_PATH,
    STATUS_BY_ROLE,
    STUDY_LIST,
    STUDY_LIST_KEY,
    base_accession,
    method_class,
    shard_of,
)
from _build_surface_proteomics_studies_io import (  # noqa: E402, F401  # ty: ignore[import-not-found]
    _get_json,
    _git_show,
    _pick,
    _read_external_table,
    _read_s3,
    add_perturbed_arms,
    drive_file_id_from_url,
    verify_drive_workbook_matches_s3,
    add_registry_arms,
    load_canonical,
    load_hgnc_xrefs,
    load_inputs,
    load_names,
    load_perturbed,
    load_pubmed,
    load_pubmed_authors,
    load_symbols,
    load_uniprot_hgnc,
    normalize_accessions,
)
from _build_surface_proteomics_studies_methods import (  # noqa: E402, F401  # ty: ignore[import-not-found]
    attach_sources,
    build_methods,
    extraction,
    instrument_source_sentence,
    load_raw_locations,
    method_source_sentence,
    public_wording,
    source_file,
    workbook_sheet_names,
    write_methods_tsv,
)
from _build_surface_proteomics_studies_quant import (  # noqa: E402, F401  # ty: ignore[import-not-found]
    cohort_hists,
    counted_hist,
    load_per_line,
    load_procan_percentiles,
    load_quant,
    membrane_medians,
    preference_auroc,
    quant_is_abundance,
    quant_unit,
    surface_preference,
    write_downloads,
)
from _build_surface_proteomics_studies_text import (  # noqa: E402, F401  # ty: ignore[import-not-found]
    _STORAGE_LEAK,
    CONDITION_LABELS,
    FILTER_UNIVERSE_LABEL,
    HELD_REASONS,
    STUDY_STEMS,
    _strip_citation,
    americanize,
    baseline_condition,
    scrub_storage,
    short_condition,
    status_reason,
    study_citation,
    study_stem,
)

logger = logging.getLogger(__name__)


def build_arms(
    manifest: dict,
    audit: dict,
    counts: dict[str, int],
    pubmed: dict[str, dict[str, Any]],
) -> list[dict[str, Any]]:
    audit_ds = audit.get("datasets", {})
    base_cutoff = float(
        (manifest.get("inclusion_policy") or {}).get("base_overlap_cutoff", 0.2)
    )
    arms: list[dict[str, Any]] = []
    for d in manifest["datasets"]:
        sid = d["study_id"]
        paper = dict(d.get("paper") or {})
        pmid = paper.get("pmid") or (
            str(d["publication_id"])
            if str(d.get("publication_id") or "").isdigit()
            else None
        )
        for k, v in pubmed.get(pmid or "", {}).items():
            if v is not None and (k != "doi" or not paper.get("doi")):
                paper[k] = v
        paper["pmid"] = pmid
        a = (
            audit_ds.get(sid)
            or audit_ds.get(d.get("recovery_parent_study") or "")
            or {}
        )
        icl = a.get("intact_cell_labeling")
        intact = (
            icl == "yes"
            if icl in ("yes", "no")
            else bool(d.get("surface_accessibility_evidence"))
        )
        role = d["review_role"]
        if role not in STATUS_BY_ROLE:
            raise SystemExit(
                f"{sid}: unknown review role {role!r}; add it to STATUS_BY_ROLE"
            )
        arms.append(
            {
                "id": sid,
                "name": americanize(_strip_citation(d["name"])),
                "publication": str(d.get("publication_id") or paper.get("pmid") or sid),
                "first_author": paper.get("first_author"),
                "citation": study_citation(paper),
                "n_authors": paper.get("n_authors"),
                "year": paper.get("year"),
                "journal": paper.get("journal"),
                "title": paper.get("title"),
                "pmid": paper.get("pmid"),
                "doi": paper.get("doi") or d.get("doi"),
                "family": d["method_group"],
                "family_label": FAMILY_LABEL.get(d["method_group"], d["method_group"]),
                "method_class": method_class(d, intact),
                "intact_cell_labeling": "yes" if intact else "no",
                "intact_cell_verified": icl in ("yes", "no"),
                "sample": americanize(
                    d.get("human_sample_type") or d.get("cell_or_tissue_type")
                ),
                "status": STATUS_BY_ROLE.get(role, role),
                # A perturbed-state arm: the arm whose baseline it departs from, the
                # condition, and its class ("infection", "genetic perturbation", ...).
                "parent": d.get("parent_study_id"),
                "condition": americanize(d.get("condition")),
                "perturbation": d.get("perturbation"),
                "status_reason": status_reason(
                    d, STATUS_BY_ROLE.get(role, role), base_cutoff
                ),
                "admitted": bool(d.get("admitted")),
                "n_proteins": counts.get(sid, 0),
                "reference_overlap": d.get("pct_in_surf"),
                # The abundance screen (2026-11-18-abundance-v1): datasets whose table
                # carries usable amounts are judged by the share of their length-corrected
                # amount in Canonical or Likely proteins; the rest by reference_overlap.
                "screen_basis": d.get("screen_basis"),
                "abundance_share": (
                    round(d["abundance_share"], 4)
                    if d.get("abundance_share") is not None
                    else None
                ),
                "abundance_cutoff": d.get("abundance_cutoff"),
                # The AUROC rescue (2026-11-22-abundance-v6): an arm under the amount cutoff
                # still counts when its length-corrected amounts rank Canonical or Likely
                # proteins first (within-table AUROC at or above auroc_rescue_cutoff).
                "abundance_auroc": (
                    round(d["abundance_auroc"], 4)
                    if d.get("abundance_auroc") is not None
                    else None
                ),
                "auroc_rescue_cutoff": d.get("auroc_rescue_cutoff"),
                "auroc_rescued": bool(d.get("auroc_rescued")),
                "repository": (d.get("accession") or {}).get("repository"),
                "repository_ids": (d.get("accession") or {}).get("ids") or [],
            }
        )
    # Newest first, then by name — the order the viewer lists arms in.
    return sorted(arms, key=lambda a: (-int(a["year"] or 0), str(a["name"])))


def main() -> None:
    p = argparse.ArgumentParser(description=(__doc__ or "").split("\n\n")[0])
    p.add_argument("--snapshot", default=SNAPSHOT)
    p.add_argument(
        "--source-dir",
        help="Local dir with manifest.json, detections_long.tsv, method_audit.json",
    )
    p.add_argument("--perturbed-snapshot", default=PERTURBED_SNAPSHOT)
    p.add_argument(
        "--perturbed-dir",
        help="Local dir with the perturbed snapshot's manifest.json and detections_long.tsv",
    )
    p.add_argument(
        "--no-perturbed", action="store_true", help="Leave the perturbed-state arms out"
    )
    p.add_argument("--env-file", type=Path, help=".env holding the S3_* credentials")
    p.add_argument(
        "--analysis-repo", default=str(Path.home() / "git" / "deliverome-analysis")
    )
    p.add_argument("--analysis-ref", default="origin/main")
    p.add_argument(
        "--raw-data-ref",
        help="analysis-repo ref holding raw_data_locations.tsv (default: --analysis-ref)",
    )
    p.add_argument("--api-base", default=API_BASE)
    p.add_argument(
        "--allow-stale-drive",
        action="store_true",
        help="Skip S3 <-> Google Drive SHA-256 workbook parity check (offline dev only)",
    )
    p.add_argument("--out", type=Path, default=OUT_DIR)
    args = p.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    load_env(args.env_file)

    manifest, detections, audit, sources = load_inputs(args)
    aliases = add_registry_arms(manifest, detections, sources, _read_external_table)
    canonical, resolver_version = load_canonical()
    mapping, norm_stats = normalize_accessions(
        {base_accession(r["uniprot_accession"]) for r in detections},
        canonical,
        load_hgnc_xrefs(HGNC_TSV),
        load_uniprot_hgnc,
    )
    norm_stats["resolver_version"] = resolver_version
    for row in detections:
        acc = base_accession(row["uniprot_accession"])
        row["uniprot_accession"] = mapping.get(acc, acc)
    logger.info("accession normalization: %s", norm_stats)
    counts: dict[str, set[str]] = defaultdict(set)
    for row in detections:
        counts[row["study_id"]].add(base_accession(row["uniprot_accession"]))
    pmids = [
        str(d.get("paper", {}).get("pmid") or d.get("publication_id") or "")
        for d in manifest["datasets"]
    ]
    pubmed = load_pubmed([p for p in pmids if p.isdigit()])
    for pmid, authors in load_pubmed_authors(list(pubmed)).items():
        pubmed[pmid].update(authors)
    built = build_arms(manifest, audit, {k: len(v) for k, v in counts.items()}, pubmed)
    # Whole-lysate arms measure neither intact cells nor a membrane fraction.
    excluded = sorted(a["id"] for a in built if a["method_class"] == "lysate")
    arms = [a for a in built if a["method_class"] != "lysate"]
    group_of = {sid: g for g, ids in CELL_GROUPS.items() for sid in ids}
    # A perturbed-state arm is in its parent's group.
    group_of.update(
        {a["id"]: group_of[a["parent"]] for a in arms if a["parent"] in group_of}
    )
    missing = [a["id"] for a in arms if a["id"] not in group_of]
    if missing:
        raise SystemExit(f"add these arms to CELL_GROUPS: {', '.join(missing)}")
    for a in arms:
        a["cell_group"] = group_of[a["id"]]
    parent_of = {
        d["study_id"]: d["recovery_parent_study"]
        for d in manifest["datasets"]
        if d.get("recovery_parent_study")
    }
    parent_of.update({c: k for k, v in aliases.items() for c in v})
    workbook_sha256: str | None = None
    if args.source_dir:
        raw_path = Path(args.source_dir) / "raw_data_locations.tsv"
        raw = load_raw_locations(raw_path.read_text()) if raw_path.exists() else {}
        tabs_path = Path(args.source_dir) / "study_list_tabs.json"
        tabs = set(json.loads(tabs_path.read_text())) if tabs_path.exists() else None
    else:
        raw = load_raw_locations(_git_show(args, RAW_DATA_PATH, args.raw_data_ref))
        s3_workbook = _read_s3(os.environ["S3_BUCKET_PROCESSED"], STUDY_LIST_KEY)
        workbook_sha256 = (
            hashlib.sha256(s3_workbook).hexdigest()
            if args.allow_stale_drive
            else verify_drive_workbook_matches_s3(s3_workbook, STUDY_LIST["url"])
        )
        tabs = set(workbook_sheet_names(s3_workbook))
    attach_sources(arms, parent_of, raw, tabs)
    no_raw = [a["id"] for a in arms if not a["raw_data"]]
    if raw and no_raw:
        raise SystemExit(f"no raw-data audit row for: {', '.join(no_raw)}")
    index = {a["id"]: i for i, a in enumerate(arms)}
    aliases.setdefault(
        "kuffa-crcpolar-2026",
        ["kuffa-crcpolar-peptide-2026", "kuffa-crcpolar-protein-2026"],
    )
    aliases = {k: [c for c in v if c in index] for k, v in aliases.items()}
    aliases = {k: v for k, v in aliases.items() if v}
    logger.info("excluded %d whole-lysate arms: %s", len(excluded), ", ".join(excluded))

    symbols, deep, votes, tiers = load_symbols(args.api_base)
    names = load_names(HGNC_TSV)
    presence: dict[str, set[int]] = defaultdict(set)
    fallback_symbol: dict[str, str] = {}
    for row in detections:
        if row["study_id"] not in index:
            continue
        acc = base_accession(row["uniprot_accession"])
        presence[acc].add(index[row["study_id"]])
        if row.get("gene_symbol"):
            fallback_symbol.setdefault(acc, row["gene_symbol"])

    per_line = load_per_line(arms, index, mapping, _read_external_table)
    quant = load_quant(manifest, arms, index, mapping, _read_external_table)
    procan = load_procan_percentiles(mapping)
    pref = surface_preference(quant, arms, procan)
    membrane = membrane_medians(quant, arms)

    shards: list[dict[str, Any]] = [{} for _ in range(N_SHARDS)]
    for acc in sorted(presence):
        entry: dict[str, Any] = {
            "s": symbols.get(acc) or fallback_symbol.get(acc) or "",
            "d": 1 if acc in deep else 0,
            "a": sorted(presence[acc]),
        }
        if acc in names:
            entry["n"] = names[acc]
        if acc in votes:
            entry["v"] = votes[acc]
        if acc in tiers:
            entry["t"] = tiers[acc]
        if acc in per_line:
            entry["l"] = per_line[acc]
        if acc in quant:
            entry["q"] = quant[acc]
        if acc in pref:
            entry["p"] = pref[acc]
        # References for per-dataset comparisons, kept for every protein that has
        # them (the overall score above needs MIN_SURFACE_VALUES).
        if acc in procan:
            entry["w"] = round(procan[acc])
        if acc in membrane:
            entry["m"] = membrane[acc]
        shards[shard_of(acc)][acc] = entry

    admitted = [a for a in arms if a["admitted"]]
    # The viewer counts by status; the totals above count by `admitted`.
    mismatch = [
        a["id"]
        for a in arms
        if a["admitted"] != (a["status"] in ("core", "provisional"))
    ]
    if mismatch:
        raise SystemExit(f"admitted disagrees with status for: {', '.join(mismatch)}")
    meta = {
        "_generated_by": "scripts/build/build_surface_proteomics_studies.py",
        "generated_at": datetime.now(UTC).strftime("%Y-%m-%d"),
        "snapshot": args.snapshot,
        "perturbed_snapshot": None if args.no_perturbed else args.perturbed_snapshot,
        "source": f"S3E8 cross-method surfaceome compendium, processed snapshot {args.snapshot}",
        "n_shards": N_SHARDS,
        "n_arms": len(arms),
        "n_publications": len({a["publication"] for a in arms}),
        "n_admitted_arms": len(admitted),
        "n_admitted_publications": len({a["publication"] for a in admitted}),
        "n_accessions": len(presence),
        "n_accessions_admitted": sum(
            1 for s in presence.values() if any(arms[i]["admitted"] for i in s)
        ),
        # counted_detection_hist[k] = proteins detected in exactly k counted arms
        # (k >= 1), so the viewer can say where one protein's count ranks.
        "counted_detection_hist": counted_hist(presence, arms),
        "surface_preference": {
            "reference": "ProCan (Goncalves et al. 2022, PMID 35839778), mean log2 intensity across 949 cancer cell lines",
            "min_surface_values": MIN_SURFACE_VALUES,
            "min_membrane_values": MIN_MEMBRANE_VALUES,
            "n_scored": len(pref),
            "auroc_canonical_vs_low_or_not": preference_auroc(pref, tiers),
        },
        # Same, over the deep-dived cohort including proteins no counted arm
        # detected (k = 0), overall and per deep-dive tier.
        "cohort_detection_hist": cohort_hists(presence, arms, deep, tiers),
        "accession_normalization": norm_stats,
        "aliases": aliases,
        "study_list": {
            **STUDY_LIST,
            **({"sha256": workbook_sha256} if workbook_sha256 else {}),
        },
        "excluded_arms": excluded,
        "arms": arms,
    }

    methods = build_methods(manifest, audit, arms)
    # Last line of defense for the "no storage paths in public output" rule.
    for label, blob in (("studies.json", meta), ("methods.json", methods)):
        leak = _STORAGE_LEAK.search(json.dumps(blob, ensure_ascii=False))
        if leak:
            raise SystemExit(
                f"{label} would publish a storage reference near {leak.group(0)!r}"
            )

    if args.out.exists():
        shutil.rmtree(args.out)
    (args.out / "presence").mkdir(parents=True)
    (args.out / "studies.json").write_text(
        json.dumps(meta, indent=1, ensure_ascii=False) + "\n"
    )
    for i, shard in enumerate(shards):
        (args.out / "presence" / f"{i:02d}.json").write_text(
            json.dumps(shard, separators=(",", ":"), ensure_ascii=False) + "\n"
        )
    write_downloads(args.out, arms, shards)
    (args.out / "methods.json").write_text(
        json.dumps(methods, separators=(",", ":"), ensure_ascii=False) + "\n"
    )
    write_methods_tsv(args.out, arms, methods)
    logger.info(
        "wrote %d arms (%d publications; %d admitted arms / %d publications), %d accessions (%d in admitted arms) → %s",
        meta["n_arms"],
        meta["n_publications"],
        meta["n_admitted_arms"],
        meta["n_admitted_publications"],
        meta["n_accessions"],
        meta["n_accessions_admitted"],
        args.out,
    )


if __name__ == "__main__":
    main()
