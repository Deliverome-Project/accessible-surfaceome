"""Core constants, D1 mainbench loader, and benchmark correctness scoring
for ``triage_bench_db_barplot.py``.
"""

from __future__ import annotations

import csv
import sys
from collections import defaultdict
from pathlib import Path
from typing import Any

import pandas as pd

from accessible_surfaceome.audit._plotting_config import CATEGORICAL_PALETTE, COLORS

_SCRIPT_DIR = str(Path(__file__).resolve().parent)
if _SCRIPT_DIR not in sys.path:
    sys.path.insert(0, _SCRIPT_DIR)

from _triage_bench_raw_variants import (  # noqa: E402  # ty: ignore[import-not-found]
    BENCH_TSV,
    CAND_TSV,
    _optimized_cspa_accs,
    _optimized_uniprot_accs,
)

DB_FLAGS_5: list[tuple[str, str]] = [
    ("uniprot_surface_flag", "UniProt"),
    ("go_surface_flag", "GO CC"),
    ("hpa_surface_flag", "HPA"),
    ("surfy_surface_flag", "SURFY"),
    ("cspa_surface_flag", "CSPA"),
]

# LLM cells run under the v0.9.0 prompts. Each entry maps a vote-key →
# (model, variant) directory under data/eval/triage_bench_v1/. The
# vote-key carries through the per-protein votes dict alongside the DB
# flags so the per-class correctness logic can treat them uniformly.
LLM_CELLS: list[tuple[str, str, str]] = [
    # (vote_key, model_slug, variant). Order = canonical display order
    # for the LLM-block of the bar charts: per-model light-to-dark
    # context augmentation walk.
    ("_llm_haiku_naive", "haiku-4-5", "naive"),
    ("_llm_haiku_ncbi", "haiku-4-5", "ncbi"),
    ("_llm_haiku_pubmed_ncbi", "haiku-4-5", "pubmed_ncbi"),
    ("_llm_haiku_web_ncbi", "haiku-4-5", "web_ncbi"),
    ("_llm_sonnet_naive", "sonnet-4-6", "naive"),
    ("_llm_sonnet_ncbi", "sonnet-4-6", "ncbi"),
    ("_llm_sonnet_pubmed_ncbi", "sonnet-4-6", "pubmed_ncbi"),
    ("_llm_sonnet_web_ncbi", "sonnet-4-6", "web_ncbi"),
    # Sonnet 5 added 2026-06-30 — ncbi only (head-to-head model compare
    # with Sonnet 4.6's canonical ncbi cell). No naive/pubmed/web variants
    # sampled yet.
    ("_llm_sonnet5_ncbi", "sonnet-5", "ncbi"),
    ("_llm_opus_naive", "opus-4-8", "naive"),
    ("_llm_opus_ncbi", "opus-4-8", "ncbi"),
]
LLM_LABEL = {
    "_llm_haiku_naive": "Haiku (naive)",
    "_llm_haiku_ncbi": "Haiku (+ IDs)",
    "_llm_haiku_pubmed_ncbi": "Haiku (+ IDs + PubMed)",
    "_llm_haiku_web_ncbi": "Haiku (+ IDs + web)",
    "_llm_sonnet_naive": "Sonnet 4.6 (naive)",
    "_llm_sonnet_ncbi": "Sonnet 4.6 (+ IDs)",
    "_llm_sonnet_pubmed_ncbi": "Sonnet 4.6 (+ IDs + PubMed)",
    "_llm_sonnet_web_ncbi": "Sonnet 4.6 (+ IDs + web)",
    "_llm_sonnet5_ncbi": "Sonnet 5 (+ IDs)",
    "_llm_opus_naive": "Opus (naive)",
    "_llm_opus_ncbi": "Opus (+ IDs)",
    "_llm_combined": "Combined (Haiku→Sonnet)",
}

# Combined cell: confidence-routed Haiku+NCBI → Sonnet+NCBI. Accept
# Haiku when it emits `confidence == "high"`, otherwise escalate to
# Sonnet. Mirrors the triage bench by-variant Combined group.
COMBINED_KEY = "_llm_combined"
COMBINED_PRIMARY = ("_llm_haiku_ncbi", "_llm_sonnet_ncbi")  # (cheap, escalation)

LLM_KEYS = [k for k, _, _ in LLM_CELLS] + [COMBINED_KEY]

# Palette — DBs use the brand categorical palette (5 distinct colors).
# LLM cells get a sequential Claude-orange walk: lighter = less context /
# smaller model, darker = more context / larger model. Same family as the
# triage bench by-variant plot. Base Claude orange is #d87851.
DB_PALETTE = {label: CATEGORICAL_PALETTE[i] for i, (_, label) in enumerate(DB_FLAGS_5)}
LLM_PALETTE = {
    "_llm_haiku_naive": "#f7d8c4",  # tint 65%
    "_llm_haiku_ncbi": "#f1c4ab",  # tint 50%
    "_llm_haiku_pubmed_ncbi": "#eab695",  # tint 42% — fits between ncbi and web
    "_llm_haiku_web_ncbi": "#ec9e7d",  # tint 38%
    "_llm_sonnet_naive": "#e3a07d",  # tint 25%
    "_llm_sonnet_ncbi": "#d87851",  # base Claude
    "_llm_sonnet_pubmed_ncbi": "#cb6f4a",  # base+, sits between ncbi and web
    "_llm_sonnet_web_ncbi": "#c46139",  # shade 12%
    "_llm_sonnet5_ncbi": "#b35238",  # Sonnet 5 — between sonnet_web_ncbi and opus_naive
    "_llm_opus_naive": "#b66547",  # shade 18% — sits before opus_ncbi
    "_llm_opus_ncbi": "#a85b3f",  # shade 25%
    "_llm_combined": "#7a3b25",  # shade 50%
}

VERDICT_ORDER = ["yes", "contextual", "no"]
VERDICT_LABEL = {
    "yes": "yes",
    "contextual": "contextual\n(yes-vote = correct)",
    "no": "no",
}

# Per-cell LLM predictions sourced from D1 under this run_id.
MAINBENCH_D1_RUN_ID = "mainbench_canonical_v2"

# When True, ``load_benchmark_with_votes`` rewrites the per-benchmark
# UniProt and CSPA flags using the optimized cutoffs surfaced by the
# trade-off audit (UniProt → TM+signal, CSPA → HC-only).
_USE_OPTIMIZED_CUTOFFS = False


def _load_all_mainbench_records() -> list[dict[str, Any]]:
    """Pull every per-cell main-bench record from D1 in a single round-trip.

    Returns ALL replicates (3 per cell). Lazy-cached via ``_MAINBENCH_CACHE``.
    """
    from accessible_surfaceome.cloud.d1_client import D1Client
    from accessible_surfaceome.env import load_env

    load_env()
    with D1Client() as d1:
        return d1.query(
            "SELECT gene_symbol, model, prompt_variant, replicate, "
            "       predicted_verdict, predicted_reason, "
            "       predicted_confidence, predicted_key_uncertainty, "
            "       verdict_reasoning, "
            "       prompt_tokens, completion_tokens, "
            "       cache_creation_tokens, cache_read_tokens, "
            "       n_web_searches, cost_usd, latency_s "
            "FROM triage_run WHERE run_id = ?;",
            [MAINBENCH_D1_RUN_ID],
        )


_MAINBENCH_CACHE: list[dict[str, Any]] | None = None


def _mainbench_records() -> list[dict[str, Any]]:
    """Memoised wrapper around ``_load_all_mainbench_records``."""
    global _MAINBENCH_CACHE
    if _MAINBENCH_CACHE is None:
        _MAINBENCH_CACHE = _load_all_mainbench_records()
    return _MAINBENCH_CACHE


def _load_llm_predictions(model: str, variant: str) -> dict[str, dict[str, Any]]:
    """Return ``{gene_symbol: run_record_dict}`` for one (model, variant) cell."""
    model_full = f"claude-{model}"
    return {
        r["gene_symbol"]: r
        for r in _mainbench_records()
        if r["model"] == model_full
        and r["prompt_variant"] == variant
        and r["replicate"] == 1
    }


def _surface_vote(verdict: str | None) -> bool:
    """LLM 'surface' vote = True iff verdict is yes or contextual."""
    return verdict in ("yes", "contextual")


def _route_combined(
    haiku_rec: dict[str, Any] | None, sonnet_rec: dict[str, Any] | None
) -> tuple[str | None, dict[str, Any] | None]:
    """Return (chosen_verdict, source_record) under the
    confidence-routing rule: accept Haiku when confidence == 'high',
    else escalate to Sonnet (fall back to Haiku if Sonnet is missing)."""
    if haiku_rec is None:
        return None, None
    hv = haiku_rec.get("predicted_verdict")
    hconf = haiku_rec.get("predicted_confidence") or haiku_rec.get("confidence")
    if hconf == "high":
        return hv, haiku_rec
    if sonnet_rec is None:
        return hv, haiku_rec
    return sonnet_rec.get("predicted_verdict"), sonnet_rec


def load_benchmark_with_votes(
    *, use_optimized_cutoffs: bool | None = None
) -> tuple[list[dict[str, Any]], dict[str, int]]:
    use_opt = (
        _USE_OPTIMIZED_CUTOFFS
        if use_optimized_cutoffs is None
        else use_optimized_cutoffs
    )
    bench = []
    with BENCH_TSV.open() as fh:
        for r in csv.DictReader(fh, delimiter="\t"):
            bench.append(r)

    votes_by_acc: dict[str, dict[str, bool]] = {}
    with CAND_TSV.open() as fh:
        for r in csv.DictReader(fh, delimiter="\t"):
            acc = r["uniprot_accession"]
            votes_by_acc[acc] = {
                flag: (r.get(flag, "0") == "1") for flag, _ in DB_FLAGS_5
            }

    if use_opt:
        opt_up = _optimized_uniprot_accs()
        opt_cspa = _optimized_cspa_accs()
        for acc, votes in votes_by_acc.items():
            votes["uniprot_surface_flag"] = acc in opt_up
            votes["cspa_surface_flag"] = acc in opt_cspa
        bench_accs = {r["uniprot_acc"] for r in bench}
        for acc in (bench_accs & opt_up) - set(votes_by_acc):
            votes_by_acc[acc] = {flag: False for flag, _ in DB_FLAGS_5}
            votes_by_acc[acc]["uniprot_surface_flag"] = True

    llm_runs_by_cell = {
        vote_key: _load_llm_predictions(model, variant)
        for vote_key, model, variant in LLM_CELLS
    }
    haiku_ncbi_runs = llm_runs_by_cell.get(COMBINED_PRIMARY[0], {})
    sonnet_ncbi_runs = llm_runs_by_cell.get(COMBINED_PRIMARY[1], {})

    out: list[dict[str, Any]] = []
    n_escalated = 0
    for r in bench:
        acc = r["uniprot_acc"]
        gene = r["gene_symbol"]
        votes = votes_by_acc.get(acc, {flag: False for flag, _ in DB_FLAGS_5}).copy()
        for vote_key, _, _ in LLM_CELLS:
            rec = llm_runs_by_cell[vote_key].get(gene)
            votes[vote_key] = _surface_vote((rec or {}).get("predicted_verdict"))
        h_rec = haiku_ncbi_runs.get(gene)
        s_rec = sonnet_ncbi_runs.get(gene)
        routed_verdict, source_rec = _route_combined(h_rec, s_rec)
        votes[COMBINED_KEY] = _surface_vote(routed_verdict)
        if source_rec is s_rec and s_rec is not None:
            n_escalated += 1
        out.append(
            {
                "gene": gene,
                "uniprot_acc": acc,
                "verdict": r["ground_truth_verdict"],
                "votes": votes,
                "in_m1": acc in votes_by_acc,
            }
        )
    out_meta = {"n_escalated": n_escalated, "n_total": len(out)}
    return out, out_meta


def _all_callers() -> list[tuple[str, str]]:
    """Vote-key + display-label for every caller in plot order."""
    out: list[tuple[str, str]] = []
    for vote_key, _, _ in LLM_CELLS:
        out.append((vote_key, LLM_LABEL[vote_key]))
    out.extend(DB_FLAGS_5)
    return out


def _display_order(overall: dict[str, float]) -> list[tuple[str, str]]:
    """Return the (vote_key, label) caller list in display order."""
    callers = _all_callers()
    n_llm = len(LLM_CELLS)
    llm_part = callers[:n_llm]
    db_part = sorted(callers[n_llm:], key=lambda kv: -overall[kv[1]])
    return llm_part + db_part


def _caller_color(label: str, label_to_key: dict[str, str]) -> str:
    """Look up the brand color for a caller."""
    key = label_to_key.get(label, label)
    if key in LLM_PALETTE:
        return LLM_PALETTE[key]
    return DB_PALETTE.get(label, COLORS["neutral"])


def compute_correctness(
    *, use_optimized_cutoffs: bool | None = None
) -> tuple[
    dict[str, dict[str, float]],
    dict[str, int],
    dict[str, dict[str, int]],
    dict[str, int],
]:
    """Per-(verdict, caller-label) correctness fraction, per-verdict n,
    per-(verdict, caller-label) correct counts, and meta (escalation count)."""
    bench, meta = load_benchmark_with_votes(use_optimized_cutoffs=use_optimized_cutoffs)
    by_verdict: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for entry in bench:
        by_verdict[entry["verdict"]].append(entry)

    fractions: dict[str, dict[str, float]] = {}
    counts_correct: dict[str, dict[str, int]] = {}
    counts_total: dict[str, int] = {}
    callers = _all_callers()
    for verdict in VERDICT_ORDER:
        proteins = by_verdict.get(verdict, [])
        counts_total[verdict] = len(proteins)
        fractions[verdict] = {}
        counts_correct[verdict] = {}
        for vote_key, label in callers:
            if not proteins:
                fractions[verdict][label] = 0.0
                counts_correct[verdict][label] = 0
                continue
            n_correct = 0
            for p in proteins:
                vote = p["votes"][vote_key]
                is_correct = vote if verdict in ("yes", "contextual") else (not vote)
                if is_correct:
                    n_correct += 1
            fractions[verdict][label] = n_correct / len(proteins)
            counts_correct[verdict][label] = n_correct
    return fractions, counts_total, counts_correct, meta


def overall_accuracy(*, use_optimized_cutoffs: bool | None = None) -> dict[str, float]:
    """Pooled fraction correct per caller across every benchmark protein."""
    bench, _ = load_benchmark_with_votes(use_optimized_cutoffs=use_optimized_cutoffs)
    by_caller_correct: dict[str, int] = defaultdict(int)
    callers = _all_callers()
    for p in bench:
        for vote_key, label in callers:
            vote = p["votes"][vote_key]
            if p["verdict"] in ("yes", "contextual"):
                if vote:
                    by_caller_correct[label] += 1
            else:
                if not vote:
                    by_caller_correct[label] += 1
    n = len(bench)
    return {label: by_caller_correct[label] / n for _, label in callers}


def _long_dataframe() -> tuple[pd.DataFrame, dict[str, int]]:
    fractions, totals, correct_counts, meta = compute_correctness()
    rows = []
    for verdict in VERDICT_ORDER:
        for _, caller_label in _all_callers():
            rows.append(
                {
                    "verdict": verdict,
                    "verdict_label": VERDICT_LABEL[verdict],
                    "caller": caller_label,
                    "fraction": fractions[verdict][caller_label],
                    "n_correct": correct_counts[verdict][caller_label],
                    "n_total": totals[verdict],
                }
            )
    return pd.DataFrame(rows), meta


def _per_rep_accuracy_by_cell() -> dict[tuple[str, str], list[float]]:
    """Soft-credit accuracy per replicate for every D1 (model_full, variant) cell."""
    bench, _ = load_benchmark_with_votes()
    truth_by_gene = {p["gene"]: p["verdict"] for p in bench}

    correct_total: dict[tuple[str, str, int], list[int]] = defaultdict(lambda: [0, 0])
    for r in _mainbench_records():
        truth = truth_by_gene.get(r["gene_symbol"])
        if truth is None:
            continue
        pv = (r.get("predicted_verdict") or "").strip()
        is_match = 0
        if pv and truth:
            if pv == truth or (
                pv in ("yes", "contextual") and truth in ("yes", "contextual")
            ):
                is_match = 1
        key = (r["model"], r["prompt_variant"], r["replicate"])
        correct_total[key][0] += is_match
        correct_total[key][1] += 1

    out: dict[tuple[str, str], list[float]] = defaultdict(list)
    for (model_full, variant, _rep), (n_correct, n_total) in sorted(
        correct_total.items()
    ):
        if n_total > 0:
            out[(model_full, variant)].append(n_correct / n_total)
    return dict(out)
