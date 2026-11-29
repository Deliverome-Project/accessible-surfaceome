"""Sweep the surfaceome_v2 deep-dive annotator across a gene list.

Two phases, gated by CLI flags:

1. **Canary** (``--canary N``): annotate N genes stratified by triage
   verdict, report cost + latency histogram + projected full-sweep total,
   exit without launching the full sweep. Use this to decide whether the
   full sweep is affordable before paying for it.

2. **Full sweep** (``--confirm-full-sweep``): resume-aware sweep over the
   entire input list. Skips genes already in D1 under this ``--run-id``;
   aborts if the canary projection exceeds ``--max-total-cost-usd`` or if
   the running cost accrued so far does.

Local execution (this script): in-process ThreadPoolExecutor. Use it for
smoke tests and small (<200 gene) runs. For the full 5,680-gene sweep
use the Modal app at ``modal/deep_dive_app.py``, which imports the
helpers from this module.
"""

from __future__ import annotations

import logging
import sys
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

from accessible_surfaceome.agents.surfaceome_v2 import annotate
from accessible_surfaceome.agents.surfaceome_v2.orchestrator import (
    load_resumable_dual,
    set_pts_checkpoint_publisher,
)
from accessible_surfaceome.cloud.deep_dive_upload import D1DeepDiveSink
from accessible_surfaceome.cloud.intermediates import publish_intermediates
from accessible_surfaceome.cloud.surface_annotation import publish_record
from accessible_surfaceome.env import load_env
from accessible_surfaceome.tools._shared.http import open_default_client
from accessible_surfaceome.tools._shared.models import SurfaceomeRecord
from accessible_surfaceome.tools.gene_lookup import resolve_by_hgnc_id

_SCRIPT_DIR = str(Path(__file__).resolve().parent)
if _SCRIPT_DIR not in sys.path:
    sys.path.insert(0, _SCRIPT_DIR)

from _deep_dive_sweep_helpers import (  # noqa: E402  # ty: ignore[import-not-found]
    GeneResult,
    GeneRow,
    build_arg_parser,
    check_search_log_populated,
    filter_rows_for_d1,
    load_gene_list,
    print_canary_report,
    select_canary,
    summarize_canary,
)

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# one-gene worker (used by local executor; mirrored by Modal Function)
# ---------------------------------------------------------------------------


def _make_pts_checkpoint_publisher(cohort_id: str):
    """Build the durable mid-run PTS checkpoint publisher for this cohort.

    Installed into the orchestrator (gap-1) so a hard crash after plan-trim-
    select still leaves the dual in D1. Gene-agnostic: takes ``(gene, blob)``
    and writes a non-terminal ``pts_checkpoint`` intermediates row.
    ``publish_intermediates`` is itself best-effort (never raises).
    """
    schema_version = SurfaceomeRecord.model_fields["schema_version"].default

    def _publish(gene_symbol: str, blob: dict) -> None:
        publish_intermediates(
            gene_symbol=gene_symbol,
            intermediates=blob,
            schema_version=schema_version,
            record_valid=False,
            cohort_run_id=cohort_id,
            failure_mode="pts_checkpoint",
        )

    return _publish


def annotate_one(
    row: GeneRow,
    *,
    run_id: str,
    sink: D1DeepDiveSink | None,
    annotations_dir: Path,
    max_cost_per_gene_usd: float,
    cohort_run_id: str | None = None,
    publish_intermediates_enabled: bool = True,
) -> GeneResult:
    """Annotate one gene end-to-end. Used by both the local sweep loop and
    (importable) the Modal Function. Writes per-gene JSON to
    ``annotations_dir`` and best-effort streams to D1 via ``sink``.

    Also pushes the run's intermediates (PTS ledgers, builder outputs,
    synth raw JSON, deterministic blocks) into private D1's
    ``agent_run_intermediates`` table — same call shape as the
    single-gene driver ``scripts/annotate_gene.py``. Per the
    R2/reproducibility audit
    (``docs/audit/r2_and_reproducibility_2026_06_08.md``), the cohort
    sweep previously skipped this and lost every gene's diagnostic blob;
    wiring it here means the ~6,500 gene production sweep persists the
    forensic trail for free. The push is best-effort — a D1 outage logs
    a warning but never fails the gene. Set
    ``publish_intermediates_enabled=False`` to opt out (offline smoke
    runs).

    ``cohort_run_id`` is threaded through to ``publish_intermediates``
    and ``publish_record`` so post-sweep analytics can SELECT all rows
    from a given cohort in one query rather than via a fragile
    timestamp window. Defaults to ``run_id`` when not explicitly
    provided — same UUID the ``deep_dive_run.run_id`` carries, so the
    tables join cleanly.
    """
    http = open_default_client()
    t0 = time.monotonic()
    cohort_id = cohort_run_id or run_id
    # Install the durable mid-run PTS checkpoint publisher (gap-1) so a hard
    # crash after plan-trim-select still leaves the dual in D1 for a cheap
    # resume. Gene-agnostic + idempotent; cleared when intermediates publishing
    # is disabled (offline smoke runs) so no stray D1 writes happen.
    set_pts_checkpoint_publisher(
        _make_pts_checkpoint_publisher(cohort_id)
        if publish_intermediates_enabled
        else None
    )
    try:
        try:
            bundle = resolve_by_hgnc_id(row.hgnc_id, http=http)
        except Exception as exc:  # noqa: BLE001
            return GeneResult(
                hgnc_id=row.hgnc_id,
                hgnc_symbol=row.hgnc_symbol,
                cost_usd=0.0,
                latency_s=time.monotonic() - t0,
                blocks_used={},
                error=f"resolve failed: {exc}",
                record_valid=False,
            )

        # Resume (gap-2): reuse a prior attempt's plan-trim-select dual from
        # durable D1 intermediates when one exists for this gene at the current
        # schema + prompt-corpus version (graceful failure / mid-run checkpoint,
        # never an over-cap quarantine). Skips re-paying ~$1.35 of PTS spend.
        cached_dual = load_resumable_dual(bundle.hgnc_symbol)
        result = annotate(
            bundle.hgnc_symbol, http=http, persist=False, cached_dual=cached_dual
        )
        cost = float(result.total_cost_usd)
        latency = time.monotonic() - t0

        # Push intermediates to private D1 regardless of record validity —
        # failed runs are the highest-value case for the audit trail.
        # publish_intermediates never raises (D1 outage / missing creds
        # → skip with a warning). Best-effort, by design.
        if publish_intermediates_enabled and result.intermediates:
            sv = (
                result.record.schema_version
                if result.record is not None
                else SurfaceomeRecord.model_fields["schema_version"].default
            )
            try:
                publish_intermediates(
                    gene_symbol=bundle.hgnc_symbol,
                    intermediates=result.intermediates,
                    schema_version=sv,
                    record_valid=result.record is not None,
                    cohort_run_id=cohort_id,
                    failure_mode=result.failure_mode,
                )
            except Exception as exc:  # noqa: BLE001 — never break the sweep
                logger.warning(
                    "intermediates publish for %s failed: %s; sweep continues",
                    bundle.hgnc_symbol,
                    exc,
                )

        if result.record is None:
            # Pipeline didn't produce a valid record — nothing to save.
            return GeneResult(
                hgnc_id=row.hgnc_id,
                hgnc_symbol=row.hgnc_symbol,
                cost_usd=cost,
                latency_s=latency,
                blocks_used=result.blocks_used,
                error=result.error,
                record_valid=False,
            )

        # Cost-cap is a flag, NOT a discard. We paid for the work; we keep
        # the work. The operator surfaces the count in the summary and
        # decides whether to retain or rerun.
        cost_capped = cost > max_cost_per_gene_usd
        cap_message: str | None = None
        if cost_capped:
            cap_message = (
                f"cost_cap_exceeded ({cost:.2f} > {max_cost_per_gene_usd:.2f})"
            )

        # Canonical artifact: <annotations_dir>/<run_id>/<symbol>.json.
        # Scoping by run_id makes the JSON path unambiguous when two
        # drivers race the same gene under different run_ids — without
        # the run_id prefix, last-writer-win could store the record D1
        # intentionally skipped via ON CONFLICT DO NOTHING.
        gene_dir = annotations_dir / run_id
        gene_dir.mkdir(parents=True, exist_ok=True)
        out = gene_dir / f"{bundle.hgnc_symbol}.json"
        out.write_text(result.record.model_dump_json(indent=2))

        # Best-effort D1 mirror. Capture the return so silent D1 failures
        # bubble up into the sweep summary instead of dying as log
        # warnings.
        d1_mirror_ok = True
        if sink is not None:
            d1_mirror_ok = sink.insert(
                result.record,
                cost_usd=cost,
                latency_s=latency,
                n_tool_calls=len(result.timing),
            )

        # Publish-to-public-D1 for the viewer: also threads cohort_run_id
        # through so the public surface_annotation row carries the same
        # cohort grouping key as the private intermediates row. Best-effort;
        # a publish-side failure (regression / coherence / staleness guard,
        # or missing CLOUDFLARE_* env) does NOT fail the gene — the record
        # is already on disk + (likely) in the private deep_dive sink.
        try:
            publish_record(result.record, push_to_d1=True, cohort_run_id=cohort_id)
        except Exception as exc:  # noqa: BLE001 — never break the sweep
            logger.warning(
                "publish_record for %s failed: %s; sweep continues",
                bundle.hgnc_symbol,
                exc,
            )

        return GeneResult(
            hgnc_id=row.hgnc_id,
            hgnc_symbol=row.hgnc_symbol,
            cost_usd=cost,
            latency_s=latency,
            blocks_used=result.blocks_used,
            error=cap_message,  # informational; record is still valid
            record_valid=True,
            d1_mirror_ok=d1_mirror_ok,
            search_log_count=len(result.record.search_log),
            cost_capped=cost_capped,
        )
    except Exception as exc:  # noqa: BLE001
        # Per-gene isolation backstop. ANY unexpected exception from the
        # gene body (resolution edge case, an upstream API shape change,
        # a malformed record, ...) must fail THIS gene only — never
        # propagate out of the worker, through Modal's ``.map()``, and
        # kill the entire sweep. A 2026-07 1000-batch died at gene ~736
        # when a symbol that looks like a UniProt accession (P2RY11) 404'd
        # in resolution and the LookupError escaped this function. The
        # inner resolve-by-hgnc-id guard above only covered the first
        # resolution; the planner's internal re-resolution (+ every other
        # call) was unguarded. This catch-all makes gene failures
        # non-fatal: the driver counts it in ``failed`` and the gene
        # re-runs on the next launch via schema-aware dedup.
        logger.exception(
            "annotate_one crashed for %s (%s); failing this gene only, sweep continues",
            row.hgnc_symbol,
            row.hgnc_id,
        )
        return GeneResult(
            hgnc_id=row.hgnc_id,
            hgnc_symbol=row.hgnc_symbol,
            cost_usd=0.0,
            latency_s=time.monotonic() - t0,
            blocks_used={},
            error=f"annotate_one crashed: {exc}",
            record_valid=False,
        )
    finally:
        http.close()


# ---------------------------------------------------------------------------
# local executor
# ---------------------------------------------------------------------------


def run_local(
    rows: list[GeneRow],
    *,
    run_id: str,
    sink: D1DeepDiveSink | None,
    annotations_dir: Path,
    concurrency: int,
    max_cost_per_gene_usd: float,
    max_total_cost_usd: float | None,
    cohort_run_id: str | None = None,
    publish_intermediates_enabled: bool = True,
) -> list[GeneResult]:
    results: list[GeneResult] = []
    total_cost = 0.0
    with ThreadPoolExecutor(max_workers=concurrency) as ex:
        futures = {
            ex.submit(
                annotate_one,
                r,
                run_id=run_id,
                sink=sink,
                annotations_dir=annotations_dir,
                max_cost_per_gene_usd=max_cost_per_gene_usd,
                cohort_run_id=cohort_run_id,
                publish_intermediates_enabled=publish_intermediates_enabled,
            ): r
            for r in rows
        }
        for fut in as_completed(futures):
            r = futures[fut]
            try:
                res = fut.result()
            except Exception as exc:  # noqa: BLE001
                res = GeneResult(
                    hgnc_id=r.hgnc_id,
                    hgnc_symbol=r.hgnc_symbol,
                    cost_usd=0.0,
                    latency_s=0.0,
                    blocks_used={},
                    error=f"worker raised: {exc}",
                    record_valid=False,
                )
            results.append(res)
            total_cost += res.cost_usd
            if not res.record_valid:
                status = f"FAIL ({res.error})"
            elif not res.d1_mirror_ok:
                status = "OK (D1 MIRROR FAILED)"
            elif res.cost_capped:
                status = f"OK (COST CAP HIT: {res.error})"
            else:
                status = "OK"
            print(
                f"[{len(results):4d}/{len(rows)}] {res.hgnc_symbol:12s} "
                f"${res.cost_usd:6.3f}  {res.latency_s:6.1f}s  {status}",
                flush=True,
            )
            if max_total_cost_usd is not None and total_cost > max_total_cost_usd:
                print(
                    f"!! aborting: running cost ${total_cost:.2f} > "
                    f"--max-total-cost-usd ${max_total_cost_usd:.2f}",
                    flush=True,
                )
                for f2 in futures:
                    f2.cancel()
                break
    return results


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------


def main(argv: list[str] | None = None) -> int:
    load_env()
    logging.basicConfig(
        level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s — %(message)s"
    )

    args = build_arg_parser(__doc__).parse_args(argv)

    if args.canary and args.confirm_full_sweep:
        print(
            "error: pass either --canary OR --confirm-full-sweep, not both",
            file=sys.stderr,
        )
        return 2
    if not args.canary and not args.confirm_full_sweep:
        print(
            "error: pass --canary N for the first pass, or --confirm-full-sweep "
            "to launch the full sweep after canary review",
            file=sys.stderr,
        )
        return 2

    all_rows = load_gene_list(args.gene_list)
    print(f"loaded {len(all_rows)} genes from {args.gene_list}", flush=True)

    sink: D1DeepDiveSink | None = None
    if not args.no_d1:
        all_rows = filter_rows_for_d1(
            all_rows,
            run_id=args.run_id,
            cohort_run_id=args.cohort_run_id,
            force=bool(getattr(args, "force", False)),
            include_quarantined=bool(args.include_quarantined),
        )
        # Construct the sink LAST — after dedup + quarantine filtering — so a
        # fail-closed dedup query (genes_done_at_schema raising on a D1 outage)
        # aborts dispatch WITHOUT leaking the sink's D1Client. The sink is only
        # needed for the insert path below.
        sink = D1DeepDiveSink(run_id=args.run_id)

    if args.canary:
        canary_rows = select_canary(all_rows, args.canary)
        print(
            f"canary: {len(canary_rows)} genes stratified by sonnet_verdict", flush=True
        )
        results = run_local(
            canary_rows,
            run_id=args.run_id,
            sink=sink,
            annotations_dir=args.annotations_dir,
            concurrency=args.concurrency,
            max_cost_per_gene_usd=args.max_cost_per_gene_usd,
            max_total_cost_usd=None,  # canary has its own implicit budget (N × cap)
            cohort_run_id=args.cohort_run_id,
            publish_intermediates_enabled=not args.no_publish_intermediates,
        )
        summary = summarize_canary(results, total_genes=len(all_rows))
        print_canary_report(summary)
        err = check_search_log_populated(results)
        if err is not None:
            print(f"\n!! {err}", file=sys.stderr, flush=True)
            if sink is not None:
                sink.close()
            return 3
        if sink is not None:
            sink.close()
        return 0

    # full sweep
    rows = all_rows[: args.limit] if args.limit else all_rows
    print(
        f"full sweep: launching {len(rows)} genes with concurrency={args.concurrency}",
        flush=True,
    )
    results = run_local(
        rows,
        run_id=args.run_id,
        sink=sink,
        annotations_dir=args.annotations_dir,
        concurrency=args.concurrency,
        max_cost_per_gene_usd=args.max_cost_per_gene_usd,
        max_total_cost_usd=args.max_total_cost_usd,
        cohort_run_id=args.cohort_run_id,
        publish_intermediates_enabled=not args.no_publish_intermediates,
    )
    summary = summarize_canary(results, total_genes=len(rows))
    print_canary_report(summary)
    failed = [r for r in results if not r.record_valid]
    d1_failed = [r for r in results if r.record_valid and not r.d1_mirror_ok]
    cost_capped = [r for r in results if r.record_valid and r.cost_capped]
    print(
        f"\ntotals: valid={len(results) - len(failed)}  failed={len(failed)}",
        flush=True,
    )
    if d1_failed:
        print(
            f"!! d1 mirror failures: {len(d1_failed)}/{len(results) - len(failed)} "
            "(JSON files landed; D1 rows did NOT — backfill from JSON before re-running "
            "or the next resume will re-spend on these genes)",
            flush=True,
        )
    if cost_capped:
        capped_spend = sum(r.cost_usd for r in cost_capped)
        print(
            f"!! cost cap hit on {len(cost_capped)} genes "
            f"(${capped_spend:.2f} total over-cap spend). Records retained — "
            "review and decide whether to keep or rerun.",
            flush=True,
        )
    if sink is not None:
        sink.close()
    return 0 if not failed and not d1_failed else 1


if __name__ == "__main__":
    raise SystemExit(main())
