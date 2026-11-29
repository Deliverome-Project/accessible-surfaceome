"""Haiku trim and Sonnet selector stages for plan-trim-select.

Extracted from :mod:`accessible_surfaceome.agents.plan_trim_select.runner`.
Accepts injectable ``text_block_cls`` / ``call_with_repair_fn`` hooks so
monkeypatches on ``plan_trim_select.runner`` continue to work transparently.
"""

from __future__ import annotations

import json
import logging
import time
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, cast

from anthropic import Anthropic
from anthropic.types import TextBlock
from pydantic import ValidationError

from accessible_surfaceome.agents._support.api_retry import (
    messages_create_with_backoff,
)
from accessible_surfaceome.agents._support.payload import cached_system
from accessible_surfaceome.agents._support.pricing import (
    UsageRecord,
    record_from_response,
)
from accessible_surfaceome.agents._support.timing import StepTiming, TimingRecorder
from accessible_surfaceome.agents.plan_trim_select._runner_cache_pad import (
    _split_trim_template,
)
from accessible_surfaceome.agents.plan_trim_select._runner_types import (
    HAIKU_MODEL,
    HAIKU_PRICING_KEY,
    MAX_CLIPS_PER_TRIM_CALL,
    MAX_TOKENS_SELECT,
    MAX_TOKENS_TRIM,
    SONNET_MODEL,
    TRIM_CONCURRENCY,
    TRIM_PREVIEW_CHARS,
    GeneContext,
    _extract_json,
    _TrimOutcome,
)
from accessible_surfaceome.agents.plan_trim_select.schemas import (
    SelectionResponse,
    TrimResponse,
)
from accessible_surfaceome.tools._shared.models import EvidenceClaimDraft

logger = logging.getLogger(__name__)


def _format_clips_for_trim(clips: list[EvidenceClaimDraft]) -> str:
    lines: list[str] = []
    for c in clips:
        preview = (
            c.quote
            if len(c.quote) <= TRIM_PREVIEW_CHARS
            else c.quote[:TRIM_PREVIEW_CHARS] + " […]"
        )
        meta = f"section={c.section}, score={c.score:.1f}, hallmark={c.hallmark_phrase}"
        lines.append(f"--- {c.suggested_evidence_id} ({meta}) ---\n{preview}")
    return "\n\n".join(lines)


def _parse_trim_response(
    resp: Any,
    *,
    source_id: str,
    bounded: list[EvidenceClaimDraft],
    text_block_cls: Any,
) -> TrimResponse:
    text = "\n".join(
        b.text for b in resp.content if isinstance(b, text_block_cls)
    ).strip()
    raw = _extract_json(text)
    if raw is None:
        logger.warning("trim for %s emitted no JSON; treating as no keeps", source_id)
        return TrimResponse(paper_id=source_id, kept=[])
    try:
        tr = TrimResponse.model_validate(raw)
        tr = tr.model_copy(update={"paper_id": source_id})
        known_ids = {c.suggested_evidence_id for c in bounded}
        return tr.model_copy(
            update={"kept": [k for k in tr.kept if k.clip_id in known_ids]}
        )
    except ValidationError as exc:
        logger.warning("trim validation failed for %s: %s", source_id, exc)
        return TrimResponse(paper_id=source_id, kept=[])


def trim_one_paper(
    client: Anthropic,
    *,
    source_id: str,
    clips: list[EvidenceClaimDraft],
    gene: str,
    schema_str: str,
    trim_prompt_template: str,
    timing_phase: str,
    timing_iteration: int,
    emit_timing: bool,
    text_block_cls: Any = TextBlock,
) -> _TrimOutcome:
    """Worker: trim one paper's clip pool via a single Haiku call."""
    bounded = sorted(clips, key=lambda c: c.score, reverse=True)[
        :MAX_CLIPS_PER_TRIM_CALL
    ]
    cached_system_text, user_template = _split_trim_template(
        trim_prompt_template, schema_str
    )
    user_msg = f"Target gene: {gene}\n\n" + user_template.format(
        gene=gene,
        paper_id=source_id,
        n_clips=len(bounded),
        numbered_clips=_format_clips_for_trim(bounded),
        schema=schema_str,
    )
    started_at = datetime.now(UTC)
    t0 = time.perf_counter()
    try:
        if cached_system_text:
            resp = messages_create_with_backoff(
                client,
                model=HAIKU_MODEL,
                max_tokens=MAX_TOKENS_TRIM,
                system=cast("Any", cached_system(cached_system_text)),
                messages=cast("Any", [{"role": "user", "content": user_msg}]),
            )
        else:
            legacy_prompt = trim_prompt_template.format(
                gene=gene,
                paper_id=source_id,
                n_clips=len(bounded),
                numbered_clips=_format_clips_for_trim(bounded),
                schema=schema_str,
            )
            resp = messages_create_with_backoff(
                client,
                model=HAIKU_MODEL,
                max_tokens=MAX_TOKENS_TRIM,
                messages=cast("Any", [{"role": "user", "content": legacy_prompt}]),
            )
    except Exception as exc:  # noqa: BLE001
        logger.warning("trim call failed for %s: %s", source_id, exc)
        timing_row = (
            StepTiming(
                step_name=f"trim:iter{timing_iteration}:{source_id}",
                phase=timing_phase,
                started_at=started_at.isoformat().replace("+00:00", "Z"),
                elapsed_s=round(time.perf_counter() - t0, 3),
                n_items=len(bounded),
                model=HAIKU_PRICING_KEY,
            )
            if emit_timing
            else None
        )
        return _TrimOutcome(
            source_id=source_id,
            response=TrimResponse(paper_id=source_id, kept=[]),
            usage_record=None,
            timing_row=timing_row,
        )

    rec = record_from_response(resp.usage, HAIKU_PRICING_KEY, response=resp)
    elapsed = round(time.perf_counter() - t0, 3)
    timing_row = (
        StepTiming(
            step_name=f"trim:iter{timing_iteration}:{source_id}",
            phase=timing_phase,
            started_at=started_at.isoformat().replace("+00:00", "Z"),
            elapsed_s=elapsed,
            n_items=len(bounded),
            model=HAIKU_PRICING_KEY,
            input_tokens=rec.input_tokens,
            output_tokens=rec.output_tokens,
            cache_creation_input_tokens=rec.cache_creation_input_tokens,
            cache_read_input_tokens=rec.cache_read_input_tokens,
            cost_usd=round(rec.cost_usd, 6),
        )
        if emit_timing
        else None
    )
    response = _parse_trim_response(
        resp,
        source_id=source_id,
        bounded=bounded,
        text_block_cls=text_block_cls,
    )
    return _TrimOutcome(
        source_id=source_id,
        response=response,
        usage_record=rec,
        timing_row=timing_row,
    )


def run_trim(
    client: Anthropic,
    *,
    clips_by_source: dict[str, list[EvidenceClaimDraft]],
    gene: str,
    usage_sink: list[UsageRecord],
    trim_prompt_path: Path,
    timing: TimingRecorder | None = None,
    timing_phase: str = "plan_trim_select",
    timing_iteration: int = 0,
    trim_one_fn: Callable[..., _TrimOutcome] = trim_one_paper,
) -> dict[str, TrimResponse]:
    """One Haiku call per paper, fanned out across a thread pool."""
    schema_str = json.dumps(TrimResponse.model_json_schema(), indent=2, sort_keys=True)
    trim_prompt_template = trim_prompt_path.read_text()
    results: dict[str, TrimResponse] = {}
    non_empty = [(sid, clips) for sid, clips in clips_by_source.items() if clips]
    if not non_empty:
        return results

    emit_timing = timing is not None
    with ThreadPoolExecutor(max_workers=TRIM_CONCURRENCY) as executor:
        futures = [
            executor.submit(
                trim_one_fn,
                client,
                source_id=sid,
                clips=clips,
                gene=gene,
                schema_str=schema_str,
                trim_prompt_template=trim_prompt_template,
                timing_phase=timing_phase,
                timing_iteration=timing_iteration,
                emit_timing=emit_timing,
            )
            for sid, clips in non_empty
        ]
        for fut in futures:
            outcome = fut.result()
            if outcome.usage_record is not None:
                usage_sink.append(outcome.usage_record)
            if outcome.timing_row is not None and timing is not None:
                timing.add(outcome.timing_row)
            results[outcome.source_id] = outcome.response

    return results


def _format_menu_for_selector(
    pool: dict[str, EvidenceClaimDraft], trim_results: dict[str, TrimResponse]
) -> str:
    """Render kept clips as a single markdown menu the selector reads."""
    blocks: list[str] = []
    for source_id, tr in sorted(trim_results.items()):
        if not tr.kept:
            continue
        blocks.append(f"## {source_id}\n")
        for kept in tr.kept:
            draft = pool.get(kept.clip_id)
            if draft is None:
                continue
            reason = f"  _Haiku reason:_ {kept.reason}" if kept.reason else ""
            blocks.append(
                f"### clip_id: `{kept.clip_id}`\n"
                f"_section:_ {draft.section} · _hallmark:_ {draft.hallmark_phrase}\n"
                f"{reason}\n\n"
                f"> {draft.quote}\n"
            )
    return "\n".join(blocks)


def run_selector(
    client: Anthropic,
    *,
    context: GeneContext,
    menu_markdown: str,
    n_kept: int,
    usage_sink: list[UsageRecord],
    select_prompt_path: Path,
    call_with_repair_fn: Callable[..., Any],
    timing: TimingRecorder | None = None,
    timing_phase: str = "plan_trim_select",
) -> SelectionResponse | None:
    """Run the Sonnet selector over the trimmed clip menu."""
    system_prompt = select_prompt_path.read_text()
    schema_str = json.dumps(
        SelectionResponse.model_json_schema(), indent=2, sort_keys=True
    )
    deterministic_block = ""
    if context.deterministic_summary_json:
        deterministic_block = (
            "Deterministic inputs (DeepTMHMM topology + Compara paralogs + "
            "cross-species ortholog ECD identity, for context):\n"
            f"```json\n{context.deterministic_summary_json}\n```\n\n"
        )
    triage_block = ""
    if context.triage_summary_json:
        triage_block = (
            "Triage prior (from the genome-wide Haiku surface_triage agent, "
            "treat as a prior to confirm or refute):\n"
            f"```json\n{context.triage_summary_json}\n```\n\n"
        )
    user_prompt = (
        f"# Gene: {context.gene}\n\n"
        f"UniProt summary (for context):\n```json\n{context.uniprot_summary_json}\n```\n\n"
        f"DB vote panel (5-database surface vote, for context):\n"
        f"```json\n{context.db_panel_json}\n```\n\n"
        f"{deterministic_block}"
        f"{triage_block}"
        f"## Trimmed clip menu ({n_kept} clips across multiple sources)\n\n"
        f"{menu_markdown}\n\n"
        "Pick the clips that should become evidence rows. Use the clip_id as it "
        "appears above. Emit one fenced ```json block matching this "
        "SelectionResponse schema:\n\n"
        f"```json\n{schema_str}\n```\n"
    )
    if timing is None:
        parsed, _, _ = call_with_repair_fn(
            client,
            model=SONNET_MODEL,
            system_prompt=system_prompt,
            user_prompt=user_prompt,
            schema=SelectionResponse,
            max_tokens=MAX_TOKENS_SELECT,
            usage_sink=usage_sink,
            label="selector",
        )
    else:
        call_sink: list[UsageRecord] = []
        with timing.step(
            "selector",
            phase=timing_phase,
            n_items=n_kept,
            model=SONNET_MODEL,
        ) as h:
            parsed, _, _ = call_with_repair_fn(
                client,
                model=SONNET_MODEL,
                system_prompt=system_prompt,
                user_prompt=user_prompt,
                schema=SelectionResponse,
                max_tokens=MAX_TOKENS_SELECT,
                usage_sink=call_sink,
                label="selector",
            )
            h.set_usage(call_sink, model=SONNET_MODEL)
        usage_sink.extend(call_sink)
    return parsed if isinstance(parsed, SelectionResponse) else None
