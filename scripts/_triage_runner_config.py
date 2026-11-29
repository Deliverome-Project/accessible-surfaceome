"""Configuration constants, RunRecord model, parsing, and retry/schema predicates.

Sibling helper module for ``scripts/triage_runner.py``.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from typing import Any

# Per-million-token list pricing for input + output. Update as Anthropic
# adjusts. Web search is billed separately at $10 / 1000 searches across
# all Claude models. Ordered with the canonical production model first so
# a reader scanning the dict sees the right answer up top.
MODEL_PRICING: dict[str, tuple[float, float]] = {
    "claude-sonnet-4-6": (3.0, 15.0),  # canonical production triage model
    "claude-sonnet-5": (3.0, 15.0),
    "claude-haiku-4-5": (1.0, 5.0),
    "claude-opus-4-7": (15.0, 75.0),
    "claude-opus-4-8": (15.0, 75.0),  # same list price as 4-7
    "claude-opus-5": (5.0, 25.0),
    "claude-opus-5-5": (4.0, 20.0),
    "claude-sonnet-5-5": (2.0, 10.0),
    "claude-haiku-5-5": (0.10, 0.50),  # prompts <=100K tokens
}
WEB_SEARCH_USD_PER_QUERY = 0.01  # $10 / 1000 searches

# Web search tool block — Anthropic builtin. The exact `type` slug rolls
# forward periodically; update if the API returns a `tool_use_id` you can't
# match. As of 2025-Q4 the supported variant is "web_search_20250305".
WEB_SEARCH_TOOL: dict[str, Any] = {
    "type": "web_search_20250305",
    "name": "web_search",
    "max_uses": 4,
}

VARIANTS: dict[str, dict[str, Any]] = {
    # All 5 variants now use the slim-style prompt body — same verdict
    # logic, same reason enums, same Pre-`no` framing. They only differ
    # in the per-variant "tools / context" paragraph at the top of each
    # prompt. The pre-2026-05 long-form prompts were promoted to the
    # slim style on 2026-05-11 (commit `next` — see git log).
    "naive": {"prompt": "system_naive.md", "resolver": False, "web_search": False},
    "ncbi": {"prompt": "system.md", "resolver": True, "web_search": False},
    "web_naive": {
        "prompt": "system_web_naive.md",
        "resolver": False,
        "web_search": True,
    },
    "web_ncbi": {"prompt": "system_web.md", "resolver": True, "web_search": True},
    # Cost-reduced variant of web_ncbi. Same prompt (system_web.md) as
    # web_ncbi — only API-level knobs change:
    #   * max_uses=2 on the web_search tool (hard cap, was 4).
    #   * max_tokens=2048 per turn (was 4096) to bound runaway output.
    # Prompt is intentionally unmodified so the comparison isolates the
    # effect of the API caps alone.
    "web_ncbi_reduced": {
        "prompt": "system_web.md",
        "resolver": True,
        "web_search": True,
        "max_tokens": 2048,
        "web_max_uses": 2,
    },
    # Reasoning-effort variant of ncbi: same prompt and resolver context,
    # output_config.effort="low". Exists for models whose thinking cannot be
    # disabled (Opus 5.5): at its default effort Opus 5.5 over-calls
    # contextual on the mainbench, and low effort is the closest it gets to
    # answering directly. A separate variant label keeps these rows from
    # colliding with default-effort ncbi rows on the D1 natural key.
    "ncbi_effort_low": {
        "prompt": "system.md",
        "resolver": True,
        "web_search": False,
        "effort": "low",
    },
    # PubMed evidence variant: NCBI resolver + relevance-ranked PubMed
    # esearch (gene × surface terms) + efetch abstracts, sentence-filtered
    # to those mentioning both the gene and a surface keyword. No
    # web_search tool — all literature evidence is pre-fetched and
    # injected into the task message before the LLM call.
    "pubmed_ncbi": {
        "prompt": "system_pubmed.md",
        "resolver": True,
        "web_search": False,
        "pubmed_evidence": True,
    },
}


@dataclass
class RunRecord:
    variant: str
    model: str
    gene_symbol: str
    replicate: int
    truth_verdict: str
    truth_class: str
    predicted_verdict: str | None
    predicted_reason: str | None
    verdict_reasoning: str
    correct: bool
    prompt_tokens: int
    completion_tokens: int
    n_web_searches: int
    cost_usd: float
    latency_s: float
    predicted_confidence: str | None = None
    predicted_key_uncertainty: str | None = None
    cache_creation_tokens: int = 0
    cache_read_tokens: int = 0
    error: str | None = None
    raw_text: str = ""
    # Provenance — full inputs the agent saw. SHA-versioning happens at
    # upload time (see triage_upload._intern_resolver_context).
    user_message: str = ""
    # Decoding params — record explicitly so a future runner-default
    # tweak doesn't silently change historical comparability.
    temperature: float | None = None
    top_p: float | None = None
    max_tokens: int | None = None
    # Anthropic API response metadata.
    api_response_id: str | None = None
    api_stop_reason: str | None = None
    api_model: str | None = None
    # One entry per tool call (web_search / pubmed_lookup / etc.):
    # {"step_index": int, "tool": str, "query": str|None,
    #  "n_results": int|None, "top_results": list[dict]|None}
    search_log: list[dict] = field(default_factory=list)


# Error substrings that indicate a transient or retryable failure.
# When ``_run_one`` returns a record whose ``error`` field matches any
# of these AND ``predicted_verdict`` is null, the wrapper tries the
# call once more before giving up. Catches:
#   * stochastic JSON malformations the parser couldn't recover from
#   * resolver 404s that the resolver's own symbol-search fallback
#     might race against an upstream rate-limit window
#   * generic API errors (rate limits, transient network)
_RETRYABLE_ERROR_PATTERNS: tuple[str, ...] = (
    "could not parse JSON from response",
    "404 Not Found",
    "resolver failed:",
    "messages.create:",
)

# Resolver-LookupError sub-pattern: when the resolver raises with
# "out of study scope", the gene symbol fundamentally has no human
# reviewed UniProt entry (deprecated HGNC symbol, withdrawn entry,
# etc.). These are NOT transient — retrying just wastes UniProt
# round-trips. Carve this out of the generic ``resolver failed:``
# bucket so the wrapper short-circuits to a NULL D1 row in one shot.
_RESOLVER_NONRETRYABLE_PATTERN = "out of study scope"

# Schema validity: each verdict literal allows a small set of `reason`
# literals. Mirrors ``_REASONS_BY_VERDICT`` in
# accessible_surfaceome.tools._shared.models.TriageRecordDraft —
# duplicated here so the runner can reject mismatched emissions before
# they reach D1, and trigger an automatic retry. Keep in sync with the
# Pydantic schema; the prompt-parity test catches the most common
# drift by fingerprinting each reason enum line.
_VALID_VERDICTS: frozenset[str] = frozenset({"yes", "contextual", "no"})
_REASONS_BY_VERDICT: dict[str, frozenset[str]] = {
    "yes": frozenset(
        {
            "classical_surface_receptor",
            "gpi_anchored",
            "multipass_with_exposed_loops",
            "extracellular_face_protein",
            "stable_complex_partner",
            "other",
        }
    ),
    "contextual": frozenset(
        {
            "cell_state_induced",
            "tissue_restricted_surface",
            "lysosomal_exocytosis",
            "dual_localization",
            "stable_surface_attachment",
            "other",
        }
    ),
    "no": frozenset(
        {
            "cytoplasmic",
            "nuclear",
            "mitochondrial_internal",
            "endomembrane_resident",
            "nuclear_envelope",
            "inner_leaflet_anchored",
            "secreted_only",
            "pmhc_only_intracellular",
            "other",
        }
    ),
}


def _is_schema_valid(verdict: str | None, reason: str | None) -> bool:
    """Mirror of TriageRecordDraft._check_reason_matches_verdict."""
    if verdict not in _VALID_VERDICTS:
        return False
    return reason in _REASONS_BY_VERDICT[verdict]


def _is_retryable(rec: RunRecord) -> bool:
    """A record is retryable if:
      (a) ``predicted_verdict`` is null AND ``error`` matches a known
          transient pattern (parse failure, resolver 404, API error), OR
      (b) ``predicted_verdict`` is set but the ``(verdict, reason)``
          combo violates the Pydantic schema's per-verdict reason
          enumeration. A fresh model sample often emits a self-
          consistent combo on the second try.

    Refusal-stop-reason records are NOT retried — those are stable
    safety-classifier blocks (see CTXN1/FBRS on
    genome_full_sonnet_ncbi_v1) and another sample just refuses again.
    """
    # Schema mismatch: model emitted a valid-looking record that
    # violates the Pydantic verdict↔reason constraint.
    if rec.predicted_verdict is not None and not _is_schema_valid(
        rec.predicted_verdict, rec.predicted_reason
    ):
        return True

    # Null verdict: only retry on known transient error patterns.
    if rec.predicted_verdict is None:
        err = rec.error or ""
        # Resolver-out-of-study-scope is a stable, structural miss —
        # the symbol has no reviewed human UniProt entry and never
        # will under the current resolver. Don't burn retries on it.
        if _RESOLVER_NONRETRYABLE_PATTERN in err:
            return False
        if any(pat in err for pat in _RETRYABLE_ERROR_PATTERNS):
            return True

    return False


def _parse_json_response(text: str) -> dict[str, Any] | None:
    """Pull a single JSON object out of the model's text response.

    Tolerates: bare JSON, JSON inside ```json fences, JSON with leading
    prose. Returns None on parse failure.
    """
    fenced = re.search(r"```(?:json)?\s*(\{.*?\})\s*```", text, re.DOTALL)
    if fenced:
        try:
            return json.loads(fenced.group(1))
        except json.JSONDecodeError:
            pass
    # Try to find a top-level {…} block.
    start = text.find("{")
    while start != -1:
        depth = 0
        for i in range(start, len(text)):
            if text[i] == "{":
                depth += 1
            elif text[i] == "}":
                depth -= 1
                if depth == 0:
                    snippet = text[start : i + 1]
                    try:
                        return json.loads(snippet)
                    except json.JSONDecodeError:
                        break
        start = text.find("{", start + 1)
    return None


def _extract_text(response: Any) -> tuple[str, int, list[dict]]:
    """Collect text content, count web_search tool uses, AND assemble a
    structured search log from interleaved server_tool_use and
    web_search_tool_result blocks.

    Anthropic streams these as a paired sequence:

        ... server_tool_use(name=web_search, input={"query": ...}) ...
        ... web_search_tool_result(content=[{title, url, page_age, ...}, ...]) ...

    We collect them in order and pair adjacent (use, result) blocks.
    The result content is truncated per-entry to keep persisted records
    compact (~1KB per entry: title + URL + 240-char snippet).
    """
    parts: list[str] = []
    n_searches = 0
    search_uses: list[dict] = []
    last_use_idx: int | None = None

    for block in getattr(response, "content", []) or []:
        btype = getattr(block, "type", None)
        if btype == "text":
            txt = getattr(block, "text", None)
            if isinstance(txt, str):
                parts.append(txt)
        elif btype == "server_tool_use":
            tool_name = getattr(block, "name", "") or ""
            if tool_name == "web_search":
                n_searches += 1
                inp = getattr(block, "input", None) or {}
                if not isinstance(inp, dict):
                    inp = {}
                search_uses.append(
                    {
                        "step_index": len(search_uses),
                        "tool": "web_search",
                        "query": inp.get("query"),
                        "n_results": None,
                        "top_results": None,
                    }
                )
                last_use_idx = len(search_uses) - 1
        elif btype == "web_search_tool_result" and last_use_idx is not None:
            results = getattr(block, "content", []) or []
            normed: list[dict] = []
            try:
                iterable = results if isinstance(results, list) else []
            except Exception:  # noqa: BLE001
                iterable = []
            for r in iterable[:5]:  # cap at 5 results / search to bound row size
                title = getattr(r, "title", None) or (
                    r.get("title") if isinstance(r, dict) else None
                )
                url = getattr(r, "url", None) or (
                    r.get("url") if isinstance(r, dict) else None
                )
                text = getattr(r, "encrypted_content", None) or getattr(
                    r, "snippet", None
                )
                if text is None and isinstance(r, dict):
                    text = r.get("snippet") or r.get("encrypted_content")
                if isinstance(text, str) and len(text) > 240:
                    text = text[:240] + "…"
                normed.append({"title": title, "url": url, "snippet": text})
            search_uses[last_use_idx]["n_results"] = len(normed)
            search_uses[last_use_idx]["top_results"] = normed
            last_use_idx = None

    return "\n".join(parts), n_searches, search_uses


def _cost(
    model: str,
    prompt_tokens: int,
    completion_tokens: int,
    n_web_searches: int,
    cache_creation_tokens: int = 0,
    cache_read_tokens: int = 0,
) -> float:
    """Total $ cost for one API call.

    Anthropic prompt caching pricing (as of 2026-Q1):
      * `cache_creation_input_tokens` — billed at 1.25× the base input rate
        (the system prompt being written to the cache).
      * `cache_read_input_tokens` — billed at 0.10× the base input rate
        (cache hits — every call after the first within the 5-min TTL).
      * `input_tokens` (what the SDK calls just "input") excludes both
        cache fields, so we add them as separate weighted components.
    """
    in_price, out_price = MODEL_PRICING.get(model, (0.0, 0.0))
    uncached_in = prompt_tokens * in_price
    cache_write = cache_creation_tokens * in_price * 1.25
    cache_read = cache_read_tokens * in_price * 0.10
    output = completion_tokens * out_price
    token_cost = (uncached_in + cache_write + cache_read + output) / 1_000_000
    search_cost = n_web_searches * WEB_SEARCH_USD_PER_QUERY
    return token_cost + search_cost


def _model_slug(model: str) -> str:
    return model.replace("claude-", "").replace("anthropic-", "")
