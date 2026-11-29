"""Single-cell execution and resolver helpers for triage_runner.

Sibling helper module for ``scripts/triage_runner.py``.
"""

from __future__ import annotations

import logging
import sys
import threading
import time
from pathlib import Path
from typing import Any

from anthropic import Anthropic

from accessible_surfaceome.agents._support import client as _client_module
from accessible_surfaceome.agents.surface_triage.task import (
    render_task as _render_task,
)
from accessible_surfaceome.tools._shared.http import open_default_client
from accessible_surfaceome.tools.gene_lookup import resolve, resolve_by_hgnc_id

_SCRIPT_DIR = str(Path(__file__).resolve().parent)
if _SCRIPT_DIR not in sys.path:
    sys.path.insert(0, _SCRIPT_DIR)

from _triage_runner_config import (  # noqa: E402  # ty: ignore[import-not-found]
    VARIANTS,
    WEB_SEARCH_TOOL,
    RunRecord,
    _cost,
    _extract_text,
    _parse_json_response,
)

ROOT = Path(__file__).resolve().parents[1]
PROMPTS_DIR = ROOT / "src/accessible_surfaceome/agents/surface_triage/prompts"

_thread_local = threading.local()


def _client() -> Anthropic:
    if not hasattr(_thread_local, "client"):
        _thread_local.client = _client_module.get_client()
    return _thread_local.client


def _http():
    if not hasattr(_thread_local, "http"):
        _thread_local.http = open_default_client()
    return _thread_local.http


def _load_prompt(name: str, prompts_dir: Path = PROMPTS_DIR) -> str:
    return (prompts_dir / name).read_text()


def _resolve_task_text(
    gene: str,
    hgnc_id: str | None = None,
    uniprot_acc: str | None = None,
) -> str:
    """Use the orchestrator's _render_task to format the task message
    with HGNC + UniProt + NCBI + gene-group + CD designation context.

    Stable-identifier-keyed only. Symbol fallback was removed in
    resolver v3 — the legacy symbol-keyed path silently returned
    wrong-protein context for ~0.2% of cohort genes (see CLAUDE.md
    "Gene identifier resolution").

    Argument priority (most stable → least stable):
      1. **hgnc_id** — preferred. Cohort TSVs carry it for every
         row (100% coverage).
      2. **uniprot_acc** — used when hgnc_id is absent. Benchmark
         TSVs (`triage_benchmark_v1.tsv` etc.) historically carry
         uniprot_acc, not hgnc_id, so this path keeps bench reruns
         working without re-shaping their input TSV.

    Raises LookupError when neither identifier is supplied. Cohort
    rows missing hgnc_id usually indicate a stale cohort TSV — the
    fix is to regenerate the cohort, not to fall back to symbol
    search.
    """
    if hgnc_id:
        bundle = resolve_by_hgnc_id(hgnc_id, http=_http())
        return _render_task(bundle)
    if uniprot_acc:
        bundle = resolve(uniprot_acc, http=_http())
        return _render_task(bundle)
    raise LookupError(
        f"_resolve_task_text({gene!r}) called without hgnc_id OR uniprot_acc — "
        "symbol-only resolution was removed in resolver v3. The input row "
        "must supply at least one stable identifier; if a bench TSV is "
        "missing both, regenerate it from a stable-ID source."
    )


def _execute_single_cell(
    *,
    variant: str,
    model: str,
    gene_symbol: str,
    replicate: int,
    truth_verdict: str,
    truth_class: str,
    hgnc_id: str | None = None,
    uniprot_acc: str | None = None,
    prompts_dir: Path = PROMPTS_DIR,
) -> RunRecord:
    cfg = VARIANTS[variant]
    system_prompt = _load_prompt(str(cfg["prompt"]), prompts_dir=prompts_dir)

    if cfg["resolver"]:
        try:
            user_message = _resolve_task_text(
                gene_symbol, hgnc_id=hgnc_id, uniprot_acc=uniprot_acc
            )
        except Exception as exc:  # noqa: BLE001
            return RunRecord(
                variant=variant,
                model=model,
                gene_symbol=gene_symbol,
                replicate=replicate,
                truth_verdict=truth_verdict,
                truth_class=truth_class,
                predicted_verdict=None,
                predicted_reason=None,
                verdict_reasoning="",
                correct=False,
                prompt_tokens=0,
                completion_tokens=0,
                n_web_searches=0,
                cost_usd=0.0,
                latency_s=0.0,
                error=f"resolver failed: {exc}",
            )
    else:
        # Naive variants get only the bare gene symbol. No NCBI summary,
        # no HGNC family, no aliases.
        user_message = (
            f"Triage the human gene `{gene_symbol}`. Emit one "
            f"`TriageRecordDraft` JSON block as your final response. "
            f"You have {'one tool: web_search.' if cfg['web_search'] else 'no tools.'} "
            f"Reason from {'web evidence + your trained knowledge' if cfg['web_search'] else 'your trained knowledge'} "
            f"of this protein's biology."
        )

    # Pre-fetch and inject surface-context literature evidence for the
    # `pubmed_ncbi` variant. Quiet on failure — the agent still has the
    # resolver context and its trained knowledge to fall back on.
    if cfg.get("pubmed_evidence"):
        from accessible_surfaceome.tools.pubmed_lookup import (
            get_surface_evidence,
            render_evidence_block,
        )

        try:
            records = get_surface_evidence(gene_symbol, max_results=8)
            if records:
                user_message = (
                    user_message.rstrip() + "\n\n" + render_evidence_block(records)
                )
        except Exception as exc:  # noqa: BLE001
            logging.warning("pubmed evidence fetch failed for %s: %s", gene_symbol, exc)

    started = time.monotonic()
    # Build kwargs; omit `tools` entirely for no-tool variants — the API
    # rejects `tools=None` with "Input should be a valid array".
    #
    # Prompt caching: mark the system prompt as ephemeral so it's billed
    # at 1.25× input on first call but 0.10× input on subsequent calls
    # within the 5-minute cache TTL. For our sweeps (147+ calls landing
    # within seconds of each other), every call after the first reads
    # the cached 1.8-2K-token system prompt at a 90% discount. Also
    # helps inside multi-turn tool-use loops (web_search variants),
    # which re-include the system prompt on every turn.
    #
    # Per Anthropic's pricing, cache hits on Sonnet save ~$0.005 per
    # call; Haiku saves ~$0.0008. Free, no behaviour change.
    max_tokens = int(cfg.get("max_tokens", 4096))
    create_kwargs: dict[str, Any] = {
        "model": model,
        # Per-variant override for cost-reduced runs (e.g. web_ncbi_reduced
        # halves the per-turn output budget to 2048 to cut the dominant
        # output-token cost on Sonnet/Opus).
        "max_tokens": max_tokens,
        "system": [
            {
                "type": "text",
                "text": system_prompt,
                "cache_control": {"type": "ephemeral"},
            }
        ],
        "messages": [{"role": "user", "content": user_message}],
    }
    if cfg["web_search"]:
        # Per-variant override for max_uses (hard ceiling on web search
        # calls; the prompt also asks for at most 1, but the API enforces).
        web_tool = dict(WEB_SEARCH_TOOL)
        if "web_max_uses" in cfg:
            web_tool["max_uses"] = cfg["web_max_uses"]
        create_kwargs["tools"] = [web_tool]
    if "effort" in cfg:
        create_kwargs["output_config"] = {"effort": cfg["effort"]}
    # Snapshot the decoding params we'll send so they land in the
    # persisted record even on the error path below.
    temperature: float | None = create_kwargs.get("temperature")
    top_p: float | None = create_kwargs.get("top_p")
    try:
        response = _client().messages.create(**create_kwargs)
    except Exception as exc:  # noqa: BLE001
        latency = time.monotonic() - started
        return RunRecord(
            variant=variant,
            model=model,
            gene_symbol=gene_symbol,
            replicate=replicate,
            truth_verdict=truth_verdict,
            truth_class=truth_class,
            predicted_verdict=None,
            predicted_reason=None,
            verdict_reasoning="",
            correct=False,
            prompt_tokens=0,
            completion_tokens=0,
            n_web_searches=0,
            cost_usd=0.0,
            latency_s=latency,
            error=f"messages.create: {exc}",
            user_message=user_message,
            temperature=temperature,
            top_p=top_p,
            max_tokens=max_tokens,
        )
    latency = time.monotonic() - started

    raw_text, n_searches, search_log = _extract_text(response)
    usage = getattr(response, "usage", None)
    prompt_tokens = getattr(usage, "input_tokens", 0) or 0
    completion_tokens = getattr(usage, "output_tokens", 0) or 0
    # Prompt-caching fields — non-zero only when the request marks
    # parts of the prompt with cache_control. `input_tokens` excludes
    # both cache fields, so we count them separately at their tier rates.
    cache_creation_tokens = getattr(usage, "cache_creation_input_tokens", 0) or 0
    cache_read_tokens = getattr(usage, "cache_read_input_tokens", 0) or 0
    cost = _cost(
        model,
        prompt_tokens,
        completion_tokens,
        n_searches,
        cache_creation_tokens=cache_creation_tokens,
        cache_read_tokens=cache_read_tokens,
    )

    # Anthropic response metadata — small, durable, joinable.
    api_response_id: str | None = getattr(response, "id", None)
    api_stop_reason: str | None = getattr(response, "stop_reason", None)
    api_model: str | None = getattr(response, "model", None)

    parsed = _parse_json_response(raw_text)
    if parsed is None:
        return RunRecord(
            variant=variant,
            model=model,
            gene_symbol=gene_symbol,
            replicate=replicate,
            truth_verdict=truth_verdict,
            truth_class=truth_class,
            predicted_verdict=None,
            predicted_reason=None,
            verdict_reasoning="",
            correct=False,
            prompt_tokens=prompt_tokens,
            completion_tokens=completion_tokens,
            n_web_searches=n_searches,
            cost_usd=cost,
            latency_s=latency,
            # A refusal returns no JSON either; name it so downstream
            # scoring can tell a declined call from a malformed one.
            error=(
                "refusal"
                if api_stop_reason == "refusal"
                else "could not parse JSON from response"
            ),
            raw_text=raw_text[:1000],
            user_message=user_message,
            search_log=search_log,
            cache_creation_tokens=cache_creation_tokens,
            cache_read_tokens=cache_read_tokens,
            temperature=temperature,
            top_p=top_p,
            max_tokens=max_tokens,
            api_response_id=api_response_id,
            api_stop_reason=api_stop_reason,
            api_model=api_model,
        )
    pred_v = parsed.get("verdict")
    pred_r = parsed.get("reason")
    pred_c = parsed.get("confidence")
    pred_ku = parsed.get("key_uncertainty")
    reasoning = parsed.get("verdict_reasoning", "")
    # yes/contextual are equivalent for accuracy accounting (a
    # tissue/state-restricted hit is operationally the same as a
    # ubiquitous one); `no` is only correct against `no`. A missing
    # prediction is never correct, even if truth is also missing —
    # otherwise a parse failure on a None-truth gene would silently
    # score as a hit.
    _positive = {"yes", "contextual"}
    correct = (
        pred_v is not None
        and truth_verdict is not None
        and (
            pred_v == truth_verdict
            or (pred_v in _positive and truth_verdict in _positive)
        )
    )
    return RunRecord(
        variant=variant,
        model=model,
        gene_symbol=gene_symbol,
        replicate=replicate,
        truth_verdict=truth_verdict,
        truth_class=truth_class,
        predicted_verdict=pred_v,
        predicted_reason=pred_r,
        predicted_confidence=pred_c,
        predicted_key_uncertainty=pred_ku,
        verdict_reasoning=reasoning,
        correct=correct,
        prompt_tokens=prompt_tokens,
        completion_tokens=completion_tokens,
        n_web_searches=n_searches,
        cost_usd=cost,
        latency_s=latency,
        cache_creation_tokens=cache_creation_tokens,
        cache_read_tokens=cache_read_tokens,
        user_message=user_message,
        search_log=search_log,
        temperature=temperature,
        top_p=top_p,
        max_tokens=max_tokens,
        api_response_id=api_response_id,
        api_stop_reason=api_stop_reason,
        api_model=api_model,
    )
