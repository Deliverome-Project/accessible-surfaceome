"""Run the triage agent over a benchmark, sub-bench, or arbitrary gene list.

The triage agent answers a single binary question — is this protein
plausibly cell-surface in the way most therapeutics care about? — under
4 prompt variants:

  1. naive      — system_naive.md         (no resolver, no tools)
  2. ncbi       — system.md               (resolver only, no tools)
  3. web_naive  — system_web_naive.md     (web_search, no resolver)
  4. web_ncbi   — system_web.md           (web_search + resolver)

This script runs all (variant × model × gene × replicate) cells in
parallel and streams results both to per-cell JSON on disk and to D1's
``triage_run`` via :class:`D1RunSink`.

Input modes (mutually exclusive):

  * ``--bench benchmark`` (default) — 147-row labeled mainbench at
    ``data/eval/triage_benchmark_v1.tsv`` (the source of truth for
    the cost-vs-accuracy figures).
  * ``--gene-list <path>`` — arbitrary TSV with a ``gene_symbol``
    column. Used for genome-scale sweeps (e.g.
    ``data/processed/whole_genome_minus_m1.tsv``).

The 17-row sub-bench was retired on 2026-05-16 — the bench TSV +
output tree (``data/eval/triage_subbench_v1*``) were dropped from
the repo. The 4-variant × 3-model matrix that made the sub-bench
useful is now exercised against the 147-row mainbench instead.

CANONICAL PRODUCTION SWEEP: ``run_id=genome_full_sonnet_ncbi_v2``,
``model=claude-sonnet-4-6``, ``variant=ncbi``. This is the sweep that
backs the catalog's triage column and feeds the v2 deep-dive's
``_load_triage_record`` input — i.e., what "the triage" means when
the production pipeline refers to it. The constants
:data:`CANONICAL_TRIAGE_MODEL` and :data:`CANONICAL_TRIAGE_RUN_ID`
below are the single grep target for that attribution. The triage
agent is NOT a Managed Agent: this runner invokes the model directly
via :class:`anthropic.Anthropic`'s ``messages.create`` with prompts
loaded from :data:`PROMPTS_DIR`.

USAGE — note this script does NOT auto-execute. Invoke directly:

    # Production-shape run (single model, canonical variant):
    uv run python scripts/triage_runner.py --model claude-sonnet-4-6 --variants ncbi --replicates 1

    # Single model, cheap-tier sanity check:
    uv run python scripts/triage_runner.py --model claude-haiku-4-5 --replicates 2

    # All three model tiers in one shot (shared thread pool, single cost report):
    uv run python scripts/triage_runner.py \\
        --model claude-sonnet-4-6 claude-haiku-4-5 claude-opus-4-7 --replicates 2

For a smoke test of one variant on one gene:

    uv run python scripts/triage_runner.py \\
        --model claude-sonnet-4-6 --replicates 1 \\
        --variants naive --genes HSPA1A

CANONICAL BENCH SCOPE (run_id=mainbench_canonical_v1, bench_version
fc7ddee89155, replicate 1). The model × variant matrix is intentionally
ragged — not every model runs every variant:

  * claude-sonnet-4-6 — naive, ncbi, web_ncbi, pubmed_ncbi (the
    headline model; full variant spread; matches production triage).
  * claude-haiku-4-5  — naive, ncbi, web_ncbi, pubmed_ncbi (the
    cheap-model comparison).
  * claude-opus-4-7 / claude-opus-4-8 — naive + ncbi ONLY, by design.
    Opus is the accuracy ceiling probe; the web/pubmed-augmented
    variants exist to lift *weaker* models toward Opus-without-tools,
    so running them on Opus would be redundant and (at $15/$75 per MTok)
    not worth the spend. Extend deliberately if that changes.

To extend or gap-fill an existing run without drifting its
bench_version, pin the bench content with --bench-tsv (see below).
"""

from __future__ import annotations

import csv
import json
import logging
import sys
import time
import uuid as _uuid
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from accessible_surfaceome.env import load_env

_SCRIPT_DIR = str(Path(__file__).resolve().parent)
if _SCRIPT_DIR not in sys.path:
    sys.path.insert(0, _SCRIPT_DIR)

from _triage_runner_config import (  # noqa: E402  # ty: ignore[import-not-found]
    _REASONS_BY_VERDICT,  # noqa: F401
    _RESOLVER_NONRETRYABLE_PATTERN,  # noqa: F401
    _RETRYABLE_ERROR_PATTERNS,  # noqa: F401
    _VALID_VERDICTS,  # noqa: F401
    MODEL_PRICING,  # noqa: F401
    VARIANTS,  # noqa: F401
    WEB_SEARCH_TOOL,  # noqa: F401
    WEB_SEARCH_USD_PER_QUERY,  # noqa: F401
    RunRecord,
    _cost,  # noqa: F401
    _extract_text,  # noqa: F401
    _is_retryable,
    _is_schema_valid,
    _model_slug,
    _parse_json_response,  # noqa: F401
)
from _triage_runner_cli import (  # noqa: E402  # ty: ignore[import-not-found]
    _build_arg_parser,
    _print_summary_and_check_completeness,
)
from _triage_runner_exec import (  # noqa: E402  # ty: ignore[import-not-found]
    _client,  # noqa: F401
    _execute_single_cell,
    _http,  # noqa: F401
    _load_prompt,  # noqa: F401
    _resolve_task_text,  # noqa: F401
)

logger = logging.getLogger(__name__)
# Repo root, derived from this file's location (scripts/triage_runner.py →
# parents[1]). Must NOT be a hardcoded absolute path: the runner is invoked
# from agent-created worktrees, and a pinned path silently read the bench
# TSV + prompts + wrote outputs into a *different* worktree.
ROOT = Path(__file__).resolve().parents[1]
BENCH_TSV_BY_NAME = {
    "benchmark": (
        ROOT / "data/eval/triage_benchmark_v1.tsv",
        ROOT / "data/eval/triage_bench_v1",
    ),
}
# Defaults — overridable via --bench or --gene-list. Module-level globals
# because _persist() reads OUT_ROOT and we want a single source of truth.
BENCH_TSV = BENCH_TSV_BY_NAME["benchmark"][0]
OUT_ROOT = BENCH_TSV_BY_NAME["benchmark"][1]
PROMPTS_DIR = ROOT / "src/accessible_surfaceome/agents/surface_triage/prompts"

# Canonical production triage attribution. Single grep target — used by
# downstream scripts (audit_v2_deterministic_coverage.py, build_universe_v2,
# zero_db_rescues_by_triage, etc.) and referenced from CLAUDE.md. Bump when
# the production sweep moves; the surface_triage docstring + the prompt-
# review HTML's "Prereq" card both rely on this being correct.
CANONICAL_TRIAGE_MODEL = "claude-sonnet-4-6"
CANONICAL_TRIAGE_RUN_ID = "genome_full_sonnet_ncbi_v2"


def _run_one(
    *,
    variant: str,
    model: str,
    gene_symbol: str,
    replicate: int,
    truth_verdict: str,
    truth_class: str,
    hgnc_id: str | None = None,
    uniprot_acc: str | None = None,
) -> RunRecord:
    return _execute_single_cell(
        variant=variant,
        model=model,
        gene_symbol=gene_symbol,
        replicate=replicate,
        truth_verdict=truth_verdict,
        truth_class=truth_class,
        hgnc_id=hgnc_id,
        uniprot_acc=uniprot_acc,
        prompts_dir=PROMPTS_DIR,
    )


def _run_one_with_retry(
    *,
    variant: str,
    model: str,
    gene_symbol: str,
    replicate: int,
    truth_verdict: str,
    truth_class: str,
    hgnc_id: str | None = None,
    uniprot_acc: str | None = None,
) -> RunRecord:
    """``_run_one`` with one automatic retry for transient failures
    or schema-mismatch emissions, plus a refusal-fallback to the
    ``naive`` variant.

    Three retry / fallback triggers:
      * **Null verdict + transient error** (parse failure, resolver
        404, generic API error) → re-issue with the same variant.
      * **Schema-mismatch emission** (verdict/reason combo violates
        the Pydantic constraint, e.g. ``no + multipass_with_exposed_loops``)
        → re-issue with the same variant. A fresh sample usually
        emits a self-consistent combo.
      * **Anthropic refusal** (``stop_reason='refusal'``) on a
        resolver-context variant → fall back to the ``naive``
        variant. Empirically (CTXN1, FBRS in the 2026-05 genome-wide
        sweep), the refusal trigger lives in the resolver-injected
        task message; the naive prompt's bare gene symbol routes
        around it. The returned record carries ``variant='naive'``
        so audit queries can identify cells where the fallback fired.

    Refusals on the naive variant are NOT further retried — those
    really do refuse on the symbol alone.
    """
    first = _run_one(
        variant=variant,
        model=model,
        gene_symbol=gene_symbol,
        replicate=replicate,
        truth_verdict=truth_verdict,
        truth_class=truth_class,
        hgnc_id=hgnc_id,
        uniprot_acc=uniprot_acc,
    )

    # Refusal fallback: when a resolver-context variant gets refused,
    # try the naive variant whose bare-symbol prompt doesn't trip the
    # safety classifier.
    if first.api_stop_reason == "refusal" and variant != "naive":
        naive_attempt = _run_one(
            variant="naive",
            model=model,
            gene_symbol=gene_symbol,
            replicate=replicate,
            truth_verdict=truth_verdict,
            truth_class=truth_class,
            hgnc_id=hgnc_id,
            uniprot_acc=uniprot_acc,
        )
        if naive_attempt.predicted_verdict is not None:
            return naive_attempt
        # Naive also failed — return the original refusal record so
        # the persisted artifact reflects the user-requested variant.
        return first

    if not _is_retryable(first):
        return first
    second = _run_one(
        variant=variant,
        model=model,
        gene_symbol=gene_symbol,
        replicate=replicate,
        truth_verdict=truth_verdict,
        truth_class=truth_class,
        hgnc_id=hgnc_id,
        uniprot_acc=uniprot_acc,
    )
    # Persistent schema mismatch — the retry sample is ALSO invalid.
    # Null out the predicted fields and stamp a schema-mismatch error
    # rather than persisting an invalid (verdict, reason) combo to D1.
    # The original 2026-05-12 mainbench sweep wrote 15 rows to D1 past
    # this point (one Sonnet, fourteen Haiku); the Pydantic validator
    # at TriageRecord can't catch them because the runner never
    # constructs a TriageRecord — it operates on raw dict + RunRecord.
    # This null-out is the canonical enforcement leg for the runner
    # path. The D1RunSink belt-and-suspenders is at
    # cloud/triage_upload.py.
    if second.predicted_verdict is not None and not _is_schema_valid(
        second.predicted_verdict, second.predicted_reason
    ):
        second.error = (
            f"schema mismatch after retry: verdict="
            f"{second.predicted_verdict!r} reason={second.predicted_reason!r}"
        )
        second.predicted_verdict = None
        second.predicted_reason = None
    return second


def _persist(rec: RunRecord) -> Path:
    # Per-cell records are isolated by model so concurrent Haiku + Sonnet
    # runs don't clobber each other.
    out_dir = OUT_ROOT / _model_slug(rec.model) / rec.variant
    out_dir.mkdir(parents=True, exist_ok=True)
    path = out_dir / f"{rec.gene_symbol}_run{rec.replicate}.json"
    path.write_text(json.dumps(rec.__dict__, indent=2) + "\n")
    return path


def _commit_record(rec: RunRecord, sink: Any | None) -> str:
    """Persist a completed run record.

    Two modes:

    * **No D1 sink** — write the per-cell JSON under ``OUT_ROOT/`` as
      before. Returns "".

    * **D1 sink configured** — write to D1 first. On success, skip the
      local JSON write (D1 is canonical; local copies are clutter at
      genome-wide scale — 13,918 cells × ~3KB = ~42MB of throwaway files).
      On D1 failure, fall back to local JSON so we don't lose the cell —
      the batch uploader can replay it later. Returns ``"  d1=✓"`` or
      ``"  d1=✗(local-fallback)"``.

    Trade-off: under happy-path --d1 you can't grep the local JSON tree
    for results; everything lives in D1. That's the design intent —
    query via ``SELECT ... FROM triage_run``, not ``find data/eval/``.
    """
    if sink is None:
        _persist(rec)
        return ""
    ok = sink.insert(rec.__dict__)
    if ok:
        return "  d1=✓"
    # D1 hiccup — preserve the cell locally so it can be re-uploaded.
    _persist(rec)
    return "  d1=✗(local-fallback)"


def _smoke_routing(*, bench: str, gene_list: str | None) -> tuple[Path, str]:
    """Compute ``(out_root, run_id)`` for a ``--smoke`` invocation.

    The point of ``--smoke`` is operator-error prevention: when set, the
    runner writes per-cell JSON into ``data/eval/_smoke/...`` and tags
    the D1 ``run_id`` with the ``smoke_`` prefix, so a test invocation
    can't overwrite canonical artifacts the way today's HSPA1A loss did.

    Both paths are derived from a single timestamp (UTC, second-grained)
    so a sweep that finishes inside one second still gets a distinct
    directory thanks to the uuid8 suffix on ``run_id``. The
    ``data/eval/_smoke/`` prefix is gitignored.
    """
    timestamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
    stem = Path(gene_list).stem if gene_list else bench
    smoke_dir = ROOT / "data" / "eval" / "_smoke" / f"{stem}_{timestamp}"
    run_id = f"smoke_{timestamp}_{_uuid.uuid4().hex[:8]}"
    return smoke_dir, run_id


def main() -> None:
    ap = _build_arg_parser(__doc__, list(BENCH_TSV_BY_NAME.keys()))
    args = ap.parse_args()

    # Resolve --smoke routing BEFORE the per-bench --out-root defaulting
    # below, so the smoke path wins. Explicit --out-root is mutually
    # exclusive with --smoke (the flag's whole point is to refuse the
    # foot-gun, not enable a creative version of it).
    if args.smoke:
        if args.out_root:
            raise SystemExit(
                "--smoke and --out-root are mutually exclusive; --smoke "
                "pins out-root to data/eval/_smoke/... by design."
            )
        smoke_dir, smoke_run_id = _smoke_routing(
            bench=args.bench,
            gene_list=args.gene_list,
        )
        args.out_root = str(smoke_dir)
        if not args.run_id:
            args.run_id = smoke_run_id
        print(
            f"🔒 SMOKE MODE — out_root={smoke_dir.relative_to(ROOT)}  run_id={args.run_id}"
        )
        print()

    global BENCH_TSV, OUT_ROOT
    if args.gene_list and args.bench_tsv:
        raise SystemExit("--gene-list and --bench-tsv are mutually exclusive.")
    if args.gene_list:
        # Unlabeled sweep — the "input TSV" is the gene-list itself.
        BENCH_TSV = Path(args.gene_list)
        if not BENCH_TSV.exists():
            raise SystemExit(f"--gene-list path does not exist: {BENCH_TSV}")
        # Derive out-root from the gene-list filename (drop .tsv suffix).
        default_out = ROOT / "data" / "eval" / f"triage_{BENCH_TSV.stem}_v1"
        OUT_ROOT = Path(args.out_root) if args.out_root else default_out
    elif args.bench_tsv:
        # Labeled bench from an explicit TSV path — ground-truth columns
        # preserved (csv.DictReader keeps them; the setdefault below only
        # fills genuinely-absent truth fields). Lets a gap-fill / extend
        # run pin bench_version=sha256(tsv)[:12] to an existing run's SHA.
        BENCH_TSV = Path(args.bench_tsv)
        if not BENCH_TSV.exists():
            raise SystemExit(f"--bench-tsv path does not exist: {BENCH_TSV}")
        OUT_ROOT = (
            Path(args.out_root) if args.out_root else BENCH_TSV_BY_NAME["benchmark"][1]
        )
    else:
        BENCH_TSV, OUT_ROOT = BENCH_TSV_BY_NAME[args.bench]
        if args.out_root:
            OUT_ROOT = Path(args.out_root)

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s")
    # Pull ANTHROPIC_API_KEY (and NCBI_API_KEYS / NCBI_API_KEY if present)
    # from repo-root
    # .env so a freshly-bootstrapped worktree picks them up without a shell
    # export. Same precedence rules as the main CLI — see env.py.
    load_env()

    with BENCH_TSV.open() as f:
        rows = list(csv.DictReader(f, delimiter="\t"))
    if not rows:
        raise SystemExit(f"{BENCH_TSV} has no data rows")
    if "gene_symbol" not in rows[0]:
        raise SystemExit(f"{BENCH_TSV} missing required 'gene_symbol' column")
    if args.genes:
        rows = [r for r in rows if r["gene_symbol"] in set(args.genes)]
        if not rows:
            raise SystemExit(f"--genes {args.genes!r} matched no input rows")

    # Gene-list inputs don't have truth fields; default to empty strings so
    # _run_one's signature is happy and `correct` resolves to False (no
    # truth to match against).
    for r in rows:
        r.setdefault("ground_truth_verdict", "")
        r.setdefault("class", "")

    cells: list[tuple[str, str, dict, int]] = []
    for model in args.model:
        for variant in args.variants:
            for row in rows:
                for rep in range(1, args.replicates + 1):
                    cells.append((variant, model, row, rep))

    sweep_label = "Gene-list" if args.gene_list else f"{args.bench.capitalize()} bench"
    print(
        f"{sweep_label}: {len(rows)} proteins × {len(args.variants)} variants × "
        f"{args.replicates} replicates × {len(args.model)} model(s) = {len(cells)} cells"
    )
    print(f"Input:   {BENCH_TSV}")
    print(f"Models:  {', '.join(args.model)}")
    print(f"Output:  {OUT_ROOT}")
    if args.gene_list:
        print("Note:    unlabeled sweep — `correct` will be False for every cell")
    print()

    if args.dry_run:
        print("DRY RUN — printing planned cells, not calling API.")
        for variant, model, row, rep in cells[:20]:
            print(f"  {model:18s}  {variant:10s}  {row['gene_symbol']:10s}  run{rep}")
        if len(cells) > 20:
            print(f"  ... + {len(cells) - 20} more")
        return

    # Optional D1 streaming sink — initialized once before the worker
    # pool so prompts + benchmark snapshot are interned exactly once.
    d1_sink = None
    if args.d1:
        from accessible_surfaceome.cloud.triage_upload import D1RunSink

        run_id = (
            args.run_id
            or f"{datetime.now(UTC).strftime('%Y-%m-%dT%H%M%SZ')}_{_uuid.uuid4().hex[:8]}"
        )
        d1_sink = D1RunSink(
            run_id=run_id,
            bench_tsv=BENCH_TSV,
            publish_public=args.publish_public,
        )
        print(
            f"D1 streaming enabled: run_id={d1_sink.run_id}  bench_version={d1_sink.bench_version}"
            + ("  +PUBLIC-DIRECT" if args.publish_public else "")
        )
        print()

    # Resume semantics: when an explicit --run-id is reused and the sink
    # already has cells under it, skip those before submitting to the
    # worker pool. The sink's insert-side dedupe would catch them too,
    # but only after paying for the API call — for a 13k-gene sweep
    # that's the difference between a 5-second restart and a $500 one.
    if d1_sink is not None and args.run_id:
        before = len(cells)
        cells = [
            (v, m, row, rep)
            for (v, m, row, rep) in cells
            if not d1_sink.already_done(
                gene_symbol=row["gene_symbol"],
                model=m,
                variant=v,
                replicate=rep,
            )
        ]
        skipped = before - len(cells)
        if skipped:
            print(
                f"Resume: skipping {skipped}/{before} cells already in D1 under run_id={args.run_id}"
            )
            print()

    if not cells:
        print("Nothing to do — all planned cells already exist in D1.")
        if d1_sink is not None:
            d1_sink.close()
        return

    results: list[RunRecord] = []
    start = time.monotonic()
    with ThreadPoolExecutor(max_workers=args.concurrency) as ex:
        futures = {
            ex.submit(
                _run_one_with_retry,
                variant=v,
                model=m,
                gene_symbol=row["gene_symbol"],
                replicate=rep,
                truth_verdict=row["ground_truth_verdict"],
                truth_class=row["class"],
                # Pass-throughs to the resolver. Stable-identifier
                # priority per CLAUDE.md "Gene identifier resolution":
                # hgnc_id (cohort path) > uniprot_acc (bench TSV
                # path) > raise. Symbol-only resolution was removed
                # in resolver v3.
                hgnc_id=(row.get("hgnc_id") or None),
                uniprot_acc=(row.get("uniprot_acc") or None),
            ): (v, m, row["gene_symbol"], rep)
            for (v, m, row, rep) in cells
        }
        for i, fut in enumerate(as_completed(futures), start=1):
            rec = fut.result()
            d1_tag = _commit_record(rec, d1_sink)
            results.append(rec)
            marker = "✓" if rec.correct else ("✗" if rec.error is None else "!")
            err = f"  ERR={rec.error}" if rec.error else ""
            print(
                f"  [{i:3d}/{len(cells)}] {marker} {_model_slug(rec.model):14s} {rec.variant:10s}  {rec.gene_symbol:10s}  "
                f"r{rec.replicate}  truth={rec.truth_verdict:11s}  pred={rec.predicted_verdict or '—':12s}  "
                f"reason={rec.predicted_reason or '—':30s}  ${rec.cost_usd:.4f}  {rec.latency_s:5.1f}s{d1_tag}{err}"
            )

    if d1_sink is not None:
        d1_sink.close()
    wall = time.monotonic() - start
    _print_summary_and_check_completeness(results, args.model, args.variants, wall)


if __name__ == "__main__":
    main()
