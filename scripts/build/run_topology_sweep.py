"""Run the full topology + paralog sweep, multithreaded, with checkpointing.

Stages:
    1. Load the candidate accession set (built by build_topology_candidate_set.py).
    2. Resolve per-cohort accessions:
         human_canonical → the candidate UniProt accessions
         human_isoforms  → all alternative isoforms of the candidate canonicals,
                           fetched fresh via UniProt search?includeIsoform=true
                           (see _resolve_isoforms_for_candidates). Skips any
                           isoform already in the legacy .3line via the
                           already_predicted check.
         mouse_ortholog  → one2one_highconf mouse orthologs from the existing
                           Compara CSV (no refresh — the orchestrator assumes
                           it is up-to-date; refresh via ensembl_compara
                           download separately)
         cyno_ortholog   → same, cyno
    3. Fetch FASTAs for every accession to disk cache (ThreadPoolExecutor).
    4. Per cohort: assemble batch FASTAs, run DeepTMHMM in a ProcessPoolExecutor,
       parse .3line into rich records, write topology_records.jsonl.
    5. Pull Compara paralogs once for the candidate set, compute ECD identity
       against the human_canonical topology, write paralog_records.jsonl.
    6. Upload to D1 (private + public) via upload_topology_to_d1.py and
       upload_paralogs_to_d1.py.

Per-batch checkpoint: existence of ``predicted_topologies.3line`` for a batch
under the run dir → skip that batch on resume. The orchestrator can be
``Ctrl-C``'d at any point and re-invoked with the same ``--topology-version``
to pick up where it left off.

Usage::

    uv run python scripts/build/run_topology_sweep.py \\
        --topology-version topo_2026_05_16 \\
        --cohorts human_canonical,human_isoforms,mouse_ortholog,cyno_ortholog \\
        --max-workers 6

For a 3-protein dry run::

    uv run python scripts/build/run_topology_sweep.py \\
        --topology-version topo_test \\
        --candidate-set data/processed/topology_run_topo_test/candidate_accessions.tsv \\
        --cohorts human_canonical \\
        --max-workers 2 \\
        --skip-paralogs \\
        --skip-upload
"""

from __future__ import annotations

import json
import logging
import os
import sys
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from accessible_surfaceome.env import load_env
from accessible_surfaceome.paths import REPO_ROOT
from accessible_surfaceome.sources.deeptmhmm import (
    DEEPTMHMM_MAX_SEQUENCE_LENGTH,  # noqa: F401
    DEEPTMHMM_TOOL_VERSION,  # noqa: F401
    SEQUENCE_CACHE_DIR,
    assemble_batch_fasta,  # noqa: F401
    fetch_text_with_retries,
    fetch_uniprot_fastas_to_cache,  # noqa: F401
    parse_3line,
    run_deeptmhmm_batch,  # noqa: F401
)

_SCRIPT_DIR = str(Path(__file__).resolve().parent)
if _SCRIPT_DIR not in sys.path:
    sys.path.insert(0, _SCRIPT_DIR)

from _run_topology_sweep_deeptmhmm import (  # noqa: E402, F401  # ty: ignore[import-not-found]
    _run_one_batch,
    parse_cohort_to_jsonl,
    run_cohort_deeptmhmm,
)
from _run_topology_sweep_ecd import (  # noqa: E402, F401  # ty: ignore[import-not-found]
    _expand_candidates_with_paralogs,
    _load_gene_identifier_for_paralog_lookup,
    compute_ortholog_ecd_records,
    compute_paralog_records,
    maybe_pull_paralogs,
    write_ortholog_ecd_jsonl,
    write_paralog_jsonl,
)
from _run_topology_sweep_models import (  # noqa: E402, F401  # ty: ignore[import-not-found]
    COMPARA_ORTHOLOG_CSV,
    COMPARA_PARALOG_BY_GENE_CSV,
    DEFAULT_BATCH_SIZE,
    ORTHOLOG_SPECIES,
    SPECIES_BY_COHORT,
    VALID_COHORTS,
    Candidate,
    IsoformSpec,
    OrthologTarget,
    _build_arg_parser,
    _existing_canonical_predictions,
    _read_fasta_sequence,
    fetch_sequences_for_accessions,
    load_candidate_set,
)
from _run_topology_sweep_provenance import (  # noqa: E402, F401  # ty: ignore[import-not-found]
    _capture_git_provenance,
    _capture_library_versions,
    _query_resolver_versions_in_cohort,
    _sha256_of_file,
    build_run_manifest,
    cleanup_run_intermediates,
    upload_sweep_outputs,
)
from _run_topology_sweep_resolve import (  # noqa: E402, F401  # ty: ignore[import-not-found]
    _parse_isoform_fasta_payload,
    _resolve_isoforms_for_candidates as _resolve_isoforms_for_candidates_impl,
    _resolve_ortholog_targets_from_d1,
    _resolve_ortholog_uniprots,
    _write_isoform_fastas_to_cache,
)

logger = logging.getLogger(__name__)


def _resolve_isoforms_for_candidates(
    candidates: list[Candidate],
    *,
    cache_path: Path,
    max_workers: int = 8,
) -> list[IsoformSpec]:
    """Resolve alternative human isoforms, binding this module's ``fetch_text_with_retries``."""
    return _resolve_isoforms_for_candidates_impl(
        candidates,
        cache_path=cache_path,
        max_workers=max_workers,
        fetch_fn=fetch_text_with_retries,
    )


def main() -> int:
    load_env()
    logging.basicConfig(
        level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s"
    )

    args = _build_arg_parser(__doc__).parse_args()

    cohorts = [c.strip() for c in args.cohorts.split(",") if c.strip()]
    bad = [c for c in cohorts if c not in VALID_COHORTS]
    if bad:
        raise SystemExit(f"unknown cohorts: {bad}; valid={sorted(VALID_COHORTS)}")

    if args.max_workers is None:
        args.max_workers = min(os.cpu_count() or 6, 8)

    # Promote --deeptmhmm-root to the env var so ProcessPool workers inherit it.
    if args.deeptmhmm_root is not None:
        os.environ["DEEPTMHMM_ROOT"] = str(args.deeptmhmm_root.expanduser().resolve())
        logger.info("DEEPTMHMM_ROOT set to %s", os.environ["DEEPTMHMM_ROOT"])

    # Resolve paths
    candidate_set_path = args.candidate_set or (
        REPO_ROOT
        / "data"
        / "processed"
        / f"topology_run_{args.topology_version}"
        / "candidate_accessions.tsv"
    )
    run_dir = (
        REPO_ROOT
        / "data"
        / "external"
        / f"deeptmhmm_topology_run_{args.topology_version}"
    )
    run_dir.mkdir(parents=True, exist_ok=True)
    jsonl_root = (
        REPO_ROOT / "data" / "processed" / f"topology_run_{args.topology_version}"
    )
    jsonl_root.mkdir(parents=True, exist_ok=True)

    events_log = jsonl_root / "events.jsonl"

    def event(stage: str, **kv: Any) -> None:
        line = {"ts": datetime.now(UTC).isoformat(), "stage": stage, **kv}
        with events_log.open("a", encoding="utf-8") as f:
            f.write(json.dumps(line) + "\n")
        logger.info("[%s] %s", stage, ", ".join(f"{k}={v}" for k, v in kv.items()))

    run_started_at = datetime.now(UTC)
    # Record git provenance at start so a Ctrl-C'd run still leaves an audit trail.
    _git_provenance = _capture_git_provenance()
    event(
        "start",
        topology_version=args.topology_version,
        cohorts=cohorts,
        max_workers=args.max_workers,
        git_sha=_git_provenance.get("sha"),
        git_branch=_git_provenance.get("branch"),
        git_dirty=_git_provenance.get("dirty"),
    )

    candidates = load_candidate_set(candidate_set_path)
    event(
        "candidate_set_loaded",
        n=len(candidates),
        source=str(candidate_set_path.relative_to(REPO_ROOT)),
    )

    # ----- Stage 1.5: paralog BioMart pull + candidate expansion (Option A) -----
    paralog_csv: Path | None = None
    if not args.skip_paralogs:
        override_ensembl_ids = [c.ensembl_gene for c in candidates if c.ensembl_gene]
        logger.info(
            "paralog pull: %d candidates → %d Ensembl gene IDs going to BioMart",
            len(candidates),
            len(override_ensembl_ids),
        )
        paralog_csv = maybe_pull_paralogs(
            override_ensembl_ids=override_ensembl_ids,
            compara_version=args.compara_version,
        )
        if paralog_csv is not None:
            n_before = len(candidates)
            candidates = _expand_candidates_with_paralogs(candidates, paralog_csv)
            event(
                "candidates_expanded_with_paralogs",
                n_before=n_before,
                n_after=len(candidates),
                n_paralog_added=len(candidates) - n_before,
            )

    candidate_by_acc = {c.uniprot_acc: c for c in candidates}

    # ----- Stage 2: Per-cohort accession lists -----
    cohort_accessions: dict[str, list[str]] = {}
    ortholog_human_hgnc_maps: dict[str, dict[str, str]] = {}
    ortholog_metadata_maps: dict[str, dict[str, dict[str, str]]] = {}
    if "human_canonical" in cohorts:
        cohort_accessions["human_canonical"] = [c.uniprot_acc for c in candidates]
    if "human_isoforms" in cohorts:
        isoform_cache = REPO_ROOT / "data" / "external" / "isoform_resolution.jsonl"
        isoform_specs = _resolve_isoforms_for_candidates(
            candidates,
            cache_path=isoform_cache,
            max_workers=args.fetch_workers,
        )
        isoform_fasta_cache = SEQUENCE_CACHE_DIR / "isoforms"
        isoform_fasta_paths = _write_isoform_fastas_to_cache(
            isoform_specs,
            cache_dir=isoform_fasta_cache,
        )
        cohort_accessions["human_isoforms"] = sorted(isoform_fasta_paths)
        logger.info(
            "  human_isoforms: resolved %d alt isoforms across %d candidates",
            len(isoform_specs),
            len({s.canonical_acc for s in isoform_specs}),
        )
    else:
        isoform_fasta_paths = {}

    human_seq_by_hgnc: dict[str, str] = {}
    if any(c in cohorts for c in ("mouse_ortholog", "cyno_ortholog")):
        human_acc_by_hgnc = {c.hgnc_id: c.uniprot_acc for c in candidates}
        human_fasta_paths = fetch_sequences_for_accessions(
            sorted(set(human_acc_by_hgnc.values())),
            cache_dir=SEQUENCE_CACHE_DIR,
            max_workers=args.fetch_workers,
        )
        for hgnc_id, h_acc in human_acc_by_hgnc.items():
            p = human_fasta_paths.get(h_acc)
            seq = _read_fasta_sequence(p) if p else ""
            if seq:
                human_seq_by_hgnc[hgnc_id] = seq
        event("human_seqs_for_ortholog_selection", n=len(human_seq_by_hgnc))

    for ortholog_cohort in ("mouse_ortholog", "cyno_ortholog"):
        if ortholog_cohort not in cohorts:
            continue
        targets = _resolve_ortholog_targets_from_d1(
            candidates, species_key=ortholog_cohort
        )
        if not targets:
            cohort_accessions[ortholog_cohort] = []
            ortholog_human_hgnc_maps[ortholog_cohort] = {}
            continue
        cache_path = (
            REPO_ROOT
            / "data"
            / "external"
            / "ortholog_uniprot_resolution_byidentity.tsv"
        )
        ensg_to_acc = _resolve_ortholog_uniprots(
            targets,
            cache_path=cache_path,
            max_workers=4,
            human_seq_by_hgnc=human_seq_by_hgnc,
        )
        ortholog_human_hgnc: dict[str, str] = {}
        ortholog_metadata: dict[str, dict[str, str]] = {}
        for t in targets:
            acc = ensg_to_acc.get(t.ortholog_ensembl_gene, "")
            if acc and acc not in ortholog_human_hgnc:
                ortholog_human_hgnc[acc] = t.human_hgnc_id
                ortholog_metadata[acc] = {
                    "ortholog_ensembl_gene": t.ortholog_ensembl_gene,
                    "ortholog_gene_symbol": t.ortholog_gene_symbol,
                }
        cohort_accessions[ortholog_cohort] = sorted(ortholog_human_hgnc)
        ortholog_human_hgnc_maps[ortholog_cohort] = ortholog_human_hgnc
        ortholog_metadata_maps[ortholog_cohort] = ortholog_metadata
        logger.info(
            "  %s: %d targets → %d resolved UniProt accs (cache hit + UniProt REST)",
            ortholog_cohort,
            len(targets),
            len(ortholog_human_hgnc),
        )

    # ----- Stage 3: Fetch FASTAs -----
    canonical_fasta_paths: dict[str, Path] = {}
    if "human_canonical" in cohorts:
        canonical_fasta_paths = fetch_sequences_for_accessions(
            cohort_accessions["human_canonical"],
            cache_dir=SEQUENCE_CACHE_DIR,
            max_workers=args.fetch_workers,
        )
        event(
            "fetch_complete",
            cohort="human_canonical",
            n_fetched=len(canonical_fasta_paths),
        )

    ortholog_fasta_paths_by_cohort: dict[str, dict[str, Path]] = {}
    for ortholog_cohort in ("mouse_ortholog", "cyno_ortholog"):
        if ortholog_cohort not in cohorts or not cohort_accessions.get(ortholog_cohort):
            continue
        paths = fetch_sequences_for_accessions(
            cohort_accessions[ortholog_cohort],
            cache_dir=SEQUENCE_CACHE_DIR,
            max_workers=args.fetch_workers,
        )
        ortholog_fasta_paths_by_cohort[ortholog_cohort] = paths
        event(
            "fetch_complete",
            cohort=ortholog_cohort,
            n_fetched=len(paths),
            n_requested=len(cohort_accessions[ortholog_cohort]),
        )

    # ----- Stage 4: DeepTMHMM run + parse, per cohort -----
    cohort_jsonl_paths: dict[str, Path] = {}
    cohort_map_legacy = {
        "human_canonical": "human_canonical_non_hla",
        "human_isoforms": "human_isoforms_from_afdb_non_hla",
        "mouse_ortholog": "mouse_ortholog_one2one_highconf_non_hla",
        "cyno_ortholog": "cyno_ortholog_one2one_highconf_non_hla",
    }
    for cohort in cohorts:
        cohort_dir = run_dir / cohort
        cohort_dir.mkdir(parents=True, exist_ok=True)
        legacy_3line = (
            REPO_ROOT
            / "data"
            / "external"
            / "deeptmhmm_surfaceome_predictions"
            / cohort_map_legacy[cohort]
            / "predicted_topologies.3line"
        )
        already_predicted: set[str] = set()
        if legacy_3line.exists():
            try:
                for rec in parse_3line(legacy_3line):
                    already_predicted.add(rec["uniprot_accession_full"])
            except Exception as exc:  # noqa: BLE001
                logger.warning("could not pre-scan legacy .3line %s: %s", cohort, exc)

        if cohort == "human_canonical":
            target_fasta_paths = canonical_fasta_paths
        elif cohort in ortholog_fasta_paths_by_cohort:
            target_fasta_paths = ortholog_fasta_paths_by_cohort[cohort]
        elif cohort == "human_isoforms":
            target_fasta_paths = isoform_fasta_paths
        else:
            target_fasta_paths = {}

        gap_fasta_paths = [
            p for acc, p in target_fasta_paths.items() if acc not in already_predicted
        ]
        logger.info(
            "  %s: %d FASTAs in scope, %d already in legacy .3line, %d going to DeepTMHMM",
            cohort,
            len(target_fasta_paths),
            len(target_fasta_paths) - len(gap_fasta_paths),
            len(gap_fasta_paths),
        )
        output_3line_paths: list[Path] = []
        if gap_fasta_paths:
            output_3line_paths, skipped = run_cohort_deeptmhmm(
                cohort=cohort,
                cohort_dir=cohort_dir,
                fasta_paths=gap_fasta_paths,
                max_workers=args.max_workers,
                batch_size=args.batch_size,
            )
            event(
                "deeptmhmm_done",
                cohort=cohort,
                n_batches=len(output_3line_paths),
                n_skipped_too_long=len(skipped),
                n_reused_from_legacy=len(target_fasta_paths) - len(gap_fasta_paths),
            )
        if legacy_3line.exists():
            output_3line_paths.append(legacy_3line)
            if not gap_fasta_paths:
                event(
                    "legacy_reuse",
                    cohort=cohort,
                    source=str(legacy_3line.relative_to(REPO_ROOT)),
                )
        if not output_3line_paths:
            logger.warning(
                "  %s: no .3line outputs (no fresh runs + no legacy) → 0 rows",
                cohort,
            )
            continue

        jsonl = parse_cohort_to_jsonl(
            cohort=cohort,
            output_3line_paths=output_3line_paths,
            cohort_dir=jsonl_root / cohort,
            topology_version=args.topology_version,
            candidate_by_acc=candidate_by_acc,
            ortholog_human_hgnc_by_acc=(
                ortholog_human_hgnc_maps.get(cohort)
                if cohort in ortholog_human_hgnc_maps
                else None
            ),
            ortholog_metadata_by_acc=ortholog_metadata_maps.get(cohort),
        )
        cohort_jsonl_paths[cohort] = jsonl
        event("cohort_parsed", cohort=cohort, jsonl=str(jsonl.relative_to(REPO_ROOT)))

    # ----- Stage 5: paralog ECD identity -----
    paralog_jsonl: Path | None = None
    if (
        not args.skip_paralogs
        and paralog_csv is not None
        and "human_canonical" in cohort_jsonl_paths
    ):
        paralog_version = args.paralog_version or f"paralog_{args.topology_version}"
        paralog_rows = compute_paralog_records(
            paralog_csv=paralog_csv,
            canonical_topology_jsonl=cohort_jsonl_paths["human_canonical"],
            paralog_version=paralog_version,
            compara_version=args.compara_version,
        )
        paralog_jsonl = jsonl_root / "paralog_records.jsonl"
        write_paralog_jsonl(paralog_jsonl, paralog_rows)
        n_with_ecd = sum(
            1 for r in paralog_rows if r.get("ecd_pct_identity") is not None
        )
        event(
            "paralog_records_written",
            jsonl=str(paralog_jsonl.relative_to(REPO_ROOT)),
            n=len(paralog_rows),
            n_with_ecd=n_with_ecd,
        )

    # ----- Stage 5b: ortholog ECD identity -----
    ortholog_ecd_jsonl: Path | None = None
    has_ortholog_cohort = any(
        c in cohort_jsonl_paths for c in ("mouse_ortholog", "cyno_ortholog")
    )
    if has_ortholog_cohort and "human_canonical" in cohort_jsonl_paths:
        ortholog_ecd_version = f"orthologecd_{args.topology_version}"
        ortholog_ecd_rows = compute_ortholog_ecd_records(
            candidates=candidates,
            cohort_jsonl_paths=cohort_jsonl_paths,
            ortholog_human_hgnc_maps=ortholog_human_hgnc_maps,
            ortholog_metadata_maps=ortholog_metadata_maps,
            ortholog_ecd_version=ortholog_ecd_version,
            compara_release=args.compara_version,
        )
        ortholog_ecd_jsonl = jsonl_root / "ortholog_ecd_records.jsonl"
        write_ortholog_ecd_jsonl(ortholog_ecd_jsonl, ortholog_ecd_rows)
        n_with_ecd = sum(
            1 for r in ortholog_ecd_rows if r.get("ecd_pct_identity") is not None
        )
        event(
            "ortholog_ecd_records_written",
            jsonl=str(ortholog_ecd_jsonl.relative_to(REPO_ROOT)),
            n=len(ortholog_ecd_rows),
            n_with_ecd=n_with_ecd,
        )

    # ----- Stage 6: D1 upload -----
    if not args.skip_upload:
        upload_sweep_outputs(
            args=args,
            git_provenance=_git_provenance,
            run_started_at=run_started_at,
            run_dir=run_dir,
            jsonl_root=jsonl_root,
            cohort_jsonl_paths=cohort_jsonl_paths,
            paralog_jsonl=paralog_jsonl,
            ortholog_ecd_jsonl=ortholog_ecd_jsonl,
            event=event,
        )

    # ----- Stage 7: write the run manifest BEFORE optional cleanup -----
    manifest = build_run_manifest(
        args=args,
        candidate_set_path=candidate_set_path,
        candidates=candidates,
        cohort_jsonl_paths=cohort_jsonl_paths,
        paralog_csv=paralog_csv,
        paralog_jsonl=paralog_jsonl,
        ortholog_ecd_jsonl=ortholog_ecd_jsonl,
        ortholog_human_hgnc_maps=ortholog_human_hgnc_maps,
        run_dir=run_dir,
        started_at=run_started_at,
    )
    manifest_path = jsonl_root / "run_manifest.json"
    manifest_path.write_text(
        json.dumps(manifest, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )
    event(
        "run_manifest_written",
        path=str(manifest_path.relative_to(REPO_ROOT)),
        sha256=_sha256_of_file(manifest_path),
    )
    logger.info("run manifest written to %s", manifest_path.relative_to(REPO_ROOT))

    # ----- Stage 8 (optional): clean up large local intermediates after upload -----
    if args.cleanup_after_upload and not args.skip_upload:
        cleanup_run_intermediates(run_dir, event=event)

    event(
        "end",
        topology_version=args.topology_version,
        run_manifest=str(manifest_path.relative_to(REPO_ROOT)),
    )
    logger.info("done — events log at %s", events_log.relative_to(REPO_ROOT))
    logger.info("run manifest at %s", manifest_path.relative_to(REPO_ROOT))
    return 0


if __name__ == "__main__":
    sys.exit(main())
