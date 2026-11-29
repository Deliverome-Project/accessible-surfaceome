"""Durable 4-bucket OA-fetch probe for paywall+bot-block analysis.

Per-gene incremental JSONL writer with resume capability. Supports two
source backends:

* ``--source production`` — production search chain (EuropePMC + PubTator +
  NCBI gene2pubmed + topic_search axes from the kickoff template).
* ``--source openalex`` — broader literature surface via OpenAlex (catches
  bioRxiv/medRxiv/Chemxiv preprints, non-PubMed journals, and grey lit
  that EuropePMC doesn't index).

Both backends run the same ``_fetch_body_drafts`` classifier against the
sampled papers, so the per-bucket counts are directly comparable.
Union analysis happens in ``scripts/union_oa_probes.py`` afterward.

Usage:
    uv run python scripts/probes/probe_oa_buckets.py --source production --n-genes 100 --papers-per-gene 10
    uv run python scripts/probes/probe_oa_buckets.py --source openalex   --n-genes 100 --papers-per-gene 10

Output goes to ``data/analysis/paywall_bot_block/probe_results/cohort{N}x{K}_{source}.jsonl``
— one JSON object per gene. Re-running with the same args resumes from
where it left off (genes already in the output file are skipped).
"""

from __future__ import annotations

import argparse
import csv
import json
import random
import sys
import threading
import time
from collections import Counter
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

import httpx

from accessible_surfaceome.cloud.harvested_paper import (
    HarvestedPaper,
    ensure_schema as ensure_harvested_paper_schema,
    publish_harvested_papers,
)
from accessible_surfaceome.env import load_env
from accessible_surfaceome.tools._shared.http import open_default_client
from accessible_surfaceome.tools._shared.retraction_watch import RetractionIndex
from accessible_surfaceome.tools.gene_lookup import resolve

_SCRIPT_DIR = str(Path(__file__).resolve().parent)
if _SCRIPT_DIR not in sys.path:
    sys.path.insert(0, _SCRIPT_DIR)

from _probe_oa_buckets_harvest import (  # noqa: E402  # ty: ignore[import-not-found]
    _A1_EVIDENCE_CATEGORIES,  # noqa: F401
    A1_TOPIC_AXES,  # noqa: F401
    BOT_BLOCKED,  # noqa: F401
    OPENALEX_BASE,  # noqa: F401
    STANDING_AXES,  # noqa: F401
    UNPAYWALL_EMAIL,  # noqa: F401
    _openalex_url,  # noqa: F401
    classify,
    fetch_unpaywall,  # noqa: F401
    harvest_europepmc,
    harvest_openalex,
)


def load_existing_genes(out_path):
    """Read the JSONL output file and return set of already-processed gene symbols."""
    if not out_path.exists():
        return set()
    seen = set()
    with out_path.open() as f:
        for line in f:
            try:
                row = json.loads(line)
                seen.add(row["gene"])
            except json.JSONDecodeError, KeyError:
                continue
    return seen


def _paper_id_from_row(row: dict) -> str | None:
    """Canonical source key for a per-paper row from the probe JSONL.

    Matches ``paper_source_id`` in ``abstract_triage`` so D1 rows in
    ``harvested_paper`` join cleanly to ``triage_run.paper_id``. Returns
    ``None`` if the row has no usable identifier (rare — most probe rows
    carry at least a DOI from OpenAlex / Europe PMC).
    """
    if row.get("pmc_id"):
        return f"PMC:{row['pmc_id']}"
    if row.get("pmid"):
        return f"PMID:{row['pmid']}"
    if row.get("doi"):
        return f"DOI:{row['doi']}"
    return None


def _harvested_papers_from_gene_row(
    gene_row: dict, *, run_id: str, source: str
) -> list[HarvestedPaper]:
    """Convert one probe JSONL gene row into HarvestedPaper instances."""
    out: list[HarvestedPaper] = []
    for p in gene_row.get("papers", []):
        paper_id = _paper_id_from_row(p)
        if paper_id is None:
            continue
        out.append(
            HarvestedPaper(
                run_id=run_id,
                gene_symbol=gene_row["gene"],
                paper_id=paper_id,
                source=source,
                axis_label=None,  # probe doesn't track per-paper axis attribution
                bucket=p.get("bucket"),
                body_source=None,  # probe's classify() collapses to bucket; full body_source TBD
                doi=p.get("doi"),
                pmid=p.get("pmid") or None,
                pmc_id=p.get("pmc_id"),
                year=p.get("year"),
                title=p.get("title"),
            )
        )
    return out


def _process_one_gene(
    sym,
    acc,
    source,
    papers_per_gene,
    http,
    retraction_index,
    oa_client,
    unpaywall_client,
    rng,
):
    """Single-gene worker: harvest + sample + classify. Returns the JSONL row dict.

    Per-thread http/oa/unpaywall clients should be passed in by the orchestrator
    — sharing one client across threads risks httpx race conditions and inflates
    rate-limit pressure on a single connection pool.
    """
    bundle = resolve(acc, http=http)
    if not bundle or not bundle.hgnc_id:
        return {
            "gene": sym,
            "uniprot_acc": acc,
            "n_avail": 0,
            "papers": [],
            "source": source,
            "_status": "resolve_fail",
        }
    if source == "production":
        papers = harvest_europepmc(bundle.hgnc_id, http, retraction_index)
    else:
        papers = harvest_openalex(
            bundle.hgnc_symbol,
            list(bundle.aliases),
            list(bundle.previous_symbols),
            oa_client,
        )
    if not papers:
        return {
            "gene": sym,
            "uniprot_acc": acc,
            "n_avail": 0,
            "papers": [],
            "source": source,
            "_status": "0_papers",
        }
    chosen = rng.sample(papers, min(papers_per_gene, len(papers)))
    paper_rows = []
    for p in chosen:
        bucket = classify(p, http, retraction_index, unpaywall_client)
        paper_rows.append(
            {
                "pmid": p.pmid,
                "pmc_id": p.pmc_id,
                "doi": p.doi,
                "year": p.year,
                "title": (p.title or "")[:100],
                "bucket": bucket,
            }
        )
    return {
        "gene": sym,
        "uniprot_acc": acc,
        "hgnc_id": bundle.hgnc_id,
        "n_avail": len(papers),
        "n_sampled": len(chosen),
        "source": source,
        "papers": paper_rows,
        "_status": "ok",
    }


def main():
    load_env()
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--source", choices=["production", "openalex"], required=True)
    ap.add_argument("--n-genes", type=int, default=100)
    ap.add_argument("--papers-per-gene", type=int, default=10)
    ap.add_argument("--seed", type=int, default=2024)
    ap.add_argument(
        "--workers",
        type=int,
        default=1,
        help="Concurrent gene-processing threads. Default 1 (serial). "
        "Set to 5-8 for OpenAlex (polite-pool can sustain ~100 req/sec, "
        "but per-axis OpenAlex rate-shaping doesn't like burstiness — "
        "5-8 stays comfortably under the limit while ~5x'ing throughput).",
    )
    ap.add_argument(
        "--d1-run-id",
        default=None,
        help="Opt-in: publish per-paper rows to the private D1 "
        "`harvested_paper` table under this run id. Resume-safe — "
        "re-running with the same run id INSERT OR REPLACEs per row. "
        "Requires CLOUDFLARE_* env vars; if missing, falls through "
        "with a warning so JSONL output still works.",
    )
    args = ap.parse_args()

    # Sample N random genes (same seed across sources → same gene set for comparable runs)
    cohort_path = (
        Path(__file__).resolve().parents[2]
        / "data/processed/candidate_universe/candidate_universe_v2.tsv"
    )
    cohort = []
    with cohort_path.open() as f:
        for row in csv.DictReader(f, delimiter="\t"):
            if row.get("uniprot_accession", "").strip():
                cohort.append((row["gene_symbol"], row["uniprot_accession"]))
    cohort = sorted(set(cohort))
    print(f"cohort with uniprot: {len(cohort)}")

    random.seed(args.seed)
    sample = random.sample(cohort, args.n_genes)
    print(
        f"Sampling {args.n_genes} genes × {args.papers_per_gene} papers each, source={args.source}"
    )

    out_dir = (
        Path(__file__).resolve().parents[2]
        / "data/analysis/paywall_bot_block/probe_results"
    )
    out_dir.mkdir(parents=True, exist_ok=True)
    out_path = (
        out_dir / f"cohort{args.n_genes}x{args.papers_per_gene}_{args.source}.jsonl"
    )

    # Opt-in D1 publish: bring up the harvested_paper table once at start,
    # then per-gene push happens after each JSONL write below. If creds
    # aren't set we soft-skip rather than failing — JSONL output is the
    # canonical artifact; D1 is an analytics convenience.
    d1_publish_enabled = bool(args.d1_run_id)
    if d1_publish_enabled:
        try:
            ensure_harvested_paper_schema()
            print(f"D1 publish: enabled, run_id={args.d1_run_id}", flush=True)
        except Exception as exc:  # noqa: BLE001
            print(
                f"D1 publish: DISABLED — schema bring-up failed ({type(exc).__name__}: {exc}). "
                f"Probe will continue, JSONL output unaffected.",
                file=sys.stderr,
                flush=True,
            )
            d1_publish_enabled = False

    def _push_to_d1(row: dict) -> None:
        """Best-effort: convert one gene row → HarvestedPaper × N, push to D1.
        Never raises — D1 mishaps are logged and swallowed so the probe
        keeps progressing."""
        if not d1_publish_enabled:
            return
        papers = _harvested_papers_from_gene_row(
            row,
            run_id=args.d1_run_id,
            source=f"probe_{args.source}",
        )
        if not papers:
            return
        try:
            publish_harvested_papers(papers)
        except Exception as exc:  # noqa: BLE001
            print(
                f"  D1 publish failed for {row.get('gene')}: {type(exc).__name__}: {exc}",
                file=sys.stderr,
                flush=True,
            )

    # Resume: skip genes already in the output file
    done = load_existing_genes(out_path)
    if done:
        print(f"Resume: {len(done)} genes already in {out_path.name}")
    remaining = [(s, a) for (s, a) in sample if s not in done]
    print(f"Remaining: {len(remaining)} genes to process")

    # Per-thread state so worker threads don't fight for httpx connection
    # pools, retraction index lookups, or random.sample sequencing. We give
    # each thread its own httpx clients + retraction index + per-gene RNG
    # seeded deterministically from (args.seed, sym) so sample selection is
    # reproducible regardless of worker count.
    thread_local = threading.local()
    file_lock = threading.Lock()

    def _thread_state():
        if not hasattr(thread_local, "http"):
            thread_local.http = open_default_client()
            thread_local.retraction_index = RetractionIndex()
            thread_local.unpaywall = httpx.Client(
                timeout=15.0,
                headers={"User-Agent": "accessible-surfaceome-probe/1.0"},
            )
        return thread_local

    def _worker(idx, sym, acc):
        s = _thread_state()
        # Deterministic per-gene RNG so sample selection is the same whether
        # we run serial or 16-wide. Falls back to args.seed if the symbol
        # is somehow empty.
        gene_rng = random.Random(f"{args.seed}|{sym}")
        t0 = time.time()
        try:
            row = _process_one_gene(
                sym,
                acc,
                args.source,
                args.papers_per_gene,
                s.http,
                s.retraction_index,
                s.unpaywall,
                s.unpaywall,
                gene_rng,
            )
        except SystemExit:
            raise  # OpenAlex 429 daily-budget exit — let it propagate
        except Exception as e:
            return (
                idx,
                sym,
                None,
                f"harvest fail {type(e).__name__}: {e}",
                time.time() - t0,
            )
        return idx, sym, row, row.get("_status", "ok"), time.time() - t0

    try:
        with out_path.open("a") as out_f:
            total = len(remaining)
            if args.workers <= 1:
                # Serial path — preserves original log ordering for production
                # which is mostly NCBI-rate-limited anyway.
                for i, (sym, acc) in enumerate(remaining):
                    idx, sym, row, status, elapsed = _worker(i, sym, acc)
                    if row is None:
                        print(f"  [{i + 1:3d}/{total}] {sym}: {status}", flush=True)
                        continue
                    row.pop("_status", None)
                    out_f.write(json.dumps(row) + "\n")
                    out_f.flush()
                    _push_to_d1(row)
                    if status == "ok":
                        c = Counter(p["bucket"] for p in row["papers"])
                        print(
                            f"  [{i + 1:3d}/{total}] {sym}: {row['n_avail']} avail, "
                            f"sampled {row['n_sampled']} ({elapsed:.0f}s) | {dict(c)}",
                            flush=True,
                        )
                    else:
                        print(f"  [{i + 1:3d}/{total}] {sym}: {status}", flush=True)
            else:
                # Parallel path — N gene-workers in flight at once.
                with ThreadPoolExecutor(max_workers=args.workers) as ex:
                    futures = [
                        ex.submit(_worker, i, sym, acc)
                        for i, (sym, acc) in enumerate(remaining)
                    ]
                    completed = 0
                    for fut in as_completed(futures):
                        idx, sym, row, status, elapsed = fut.result()
                        completed += 1
                        with file_lock:
                            if row is not None:
                                row.pop("_status", None)
                                out_f.write(json.dumps(row) + "\n")
                                out_f.flush()
                                _push_to_d1(row)
                            if row is None:
                                print(
                                    f"  [{completed:3d}/{total}] {sym}: {status}",
                                    flush=True,
                                )
                            elif status == "ok":
                                c = Counter(p["bucket"] for p in row["papers"])
                                print(
                                    f"  [{completed:3d}/{total}] {sym}: {row['n_avail']} avail, "
                                    f"sampled {row['n_sampled']} ({elapsed:.0f}s) | {dict(c)}",
                                    flush=True,
                                )
                            else:
                                print(
                                    f"  [{completed:3d}/{total}] {sym}: {status}",
                                    flush=True,
                                )
    finally:
        pass  # per-thread clients leak at process exit, acceptable for a one-shot probe

    # Final aggregate
    all_rows = []
    with out_path.open() as f:
        for line in f:
            try:
                all_rows.append(json.loads(line))
            except json.JSONDecodeError:
                continue
    all_papers = [p for row in all_rows for p in row["papers"]]
    c = Counter(p["bucket"] for p in all_papers)
    total = sum(c.values())
    print(
        f"\n=== Final: {len(all_rows)} genes, {total} papers (source={args.source}) ==="
    )
    for b in ("pmc", "unpaywall", "bot_blocked", "no_oa"):
        n = c.get(b, 0)
        print(f"  {b:15s}: {n:>4d} ({100 * n / max(total, 1):.1f}%)")
    print(
        f"  Full-body success: {100 * (c['pmc'] + c.get('unpaywall', 0)) / max(total, 1):.0f}%"
    )


if __name__ == "__main__":
    main()
