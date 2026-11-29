"""Core types, constants, context summarizers, and pool/promotion helpers.

Extracted from :mod:`accessible_surfaceome.agents.plan_trim_select.runner`.
"""

from __future__ import annotations

import json
import re
from collections import defaultdict
from dataclasses import dataclass, field, fields
from typing import Any, Literal

from accessible_surfaceome.agents._support.model_config import deep_dive_model
from accessible_surfaceome.agents._support.pricing import UsageRecord, UsageSummary
from accessible_surfaceome.agents._support.timing import StepTiming
from accessible_surfaceome.agents.plan_trim_select.abstract_triage import TriageAction
from accessible_surfaceome.agents.plan_trim_select.schemas import (
    SearchPlan,
    SelectionResponse,
    TrimResponse,
)
from accessible_surfaceome.tools._shared.models import (
    DeterministicFeatures,
    EvidenceClaim,
    EvidenceClaimDraft,
    IdentifierBundle,
    OrthologEntry,
    TriageRecord,
)
from accessible_surfaceome.tools._shared.normalize import (
    find_quote_in_normalized,
    normalize_for_quote_matching,
)

AgentFocus = Literal["a1", "a2"]

_EVIDENCE_ID_PREFIX: dict[str, str] = {
    "a1": "a1_evi_",
    "a2": "a2_evi_",
}

SONNET_MODEL = deep_dive_model()  # SURFACEOME_DEEP_DIVE_MODEL override
HAIKU_MODEL = "claude-haiku-4-5-20251001"
HAIKU_PRICING_KEY = "claude-haiku-4-5"

MAX_TOKENS_TRIM = 4_000
MAX_TOKENS_SELECT = 20_000
MAX_REPAIRS = 2
TRIM_PREVIEW_CHARS = 700
MAX_CLIPS_PER_TRIM_CALL = 60
TRIM_CONCURRENCY = 10
MAX_PLAN_ITERATIONS = 1

_FENCED_JSON_RE = re.compile(r"```(?:json)?\s*(\{.*\})\s*```", re.DOTALL)


@dataclass
class SearchLogEntry:
    """One executed search with its outcome (for audit + cost attribution)."""

    tool: str
    params: dict[str, Any]
    intent: str
    n_drafts: int
    n_papers: int
    elapsed_s: float
    error: str | None = None


def search_log_from_dicts(rows: list[dict[str, Any]] | None) -> list[SearchLogEntry]:
    """Rebuild ``SearchLogEntry`` rows from their ``dataclasses.asdict`` form."""
    names = {f.name for f in fields(SearchLogEntry)}
    return [
        SearchLogEntry(**{k: v for k, v in r.items() if k in names}) for r in rows or []
    ]


@dataclass
class IterationLogEntry:
    """One kickoff→execute→triage→trim→select cycle's headline stats."""

    iteration: int
    new_searches: int
    new_drafts: int
    n_papers_after: int
    n_drafts_after: int
    n_kept_after_trim: int
    n_selections: int


@dataclass
class PlanTrimSelectResult:
    """Output of one end-to-end run."""

    gene: str
    bundle: IdentifierBundle | None
    plan: SearchPlan | None
    selection_response: SelectionResponse | None
    agent_focus: AgentFocus = "a1"
    claims: list[EvidenceClaim] = field(default_factory=list)
    search_log: list[SearchLogEntry] = field(default_factory=list)
    iteration_log: list[IterationLogEntry] = field(default_factory=list)
    triage_actions: list[TriageAction] = field(default_factory=list)
    n_claims: int = 0
    n_anchored: int = 0
    plan_usage: UsageSummary = field(
        default_factory=lambda: UsageSummary(model=SONNET_MODEL)
    )
    triage_usage: UsageSummary = field(
        default_factory=lambda: UsageSummary(model=HAIKU_PRICING_KEY)
    )
    trim_usage: UsageSummary = field(
        default_factory=lambda: UsageSummary(model=HAIKU_PRICING_KEY)
    )
    select_usage: UsageSummary = field(
        default_factory=lambda: UsageSummary(model=SONNET_MODEL)
    )
    n_drafts_total: int = 0
    n_papers_total: int = 0
    n_papers_discovered: int = 0
    n_kept_after_trim: int = 0
    n_iterations_run: int = 0
    warnings: list[str] = field(default_factory=list)
    elapsed_s: float = 0.0
    timing: list[StepTiming] = field(default_factory=list)
    pretrim_audits: list[Any] = field(default_factory=list)

    @property
    def total_cost_usd(self) -> float:
        return (
            self.plan_usage.cost_usd
            + self.triage_usage.cost_usd
            + self.trim_usage.cost_usd
            + self.select_usage.cost_usd
        )

    @property
    def pct_anchored(self) -> float | None:
        if not self.n_claims:
            return None
        return 100.0 * self.n_anchored / self.n_claims


@dataclass
class GeneContext:
    """Bundled gene context the planner + selector both read."""

    gene: str
    bundle: IdentifierBundle
    uniprot_summary_json: str
    db_panel_json: str
    deterministic_summary_json: str | None = None
    triage_summary_json: str | None = None
    n_tmh: int | None = None
    ecd_aa: int | None = None


@dataclass
class _TrimOutcome:
    """One paper's trim result + token usage + timing row."""

    source_id: str
    response: TrimResponse
    usage_record: UsageRecord | None
    timing_row: StepTiming | None


@dataclass
class DualPlanTrimSelectResult:
    """Output of one sequential dual run: A1 first, then A2 over the same HTTP cache."""

    gene: str
    bundle: IdentifierBundle | None
    a1: PlanTrimSelectResult
    a2: PlanTrimSelectResult
    elapsed_s: float = 0.0

    @property
    def total_cost_usd(self) -> float:
        return self.a1.total_cost_usd + self.a2.total_cost_usd

    @property
    def total_claims(self) -> int:
        return self.a1.n_claims + self.a2.n_claims

    @property
    def total_anchored(self) -> int:
        return self.a1.n_anchored + self.a2.n_anchored

    @property
    def pct_anchored(self) -> float | None:
        if not self.total_claims:
            return None
        return 100.0 * self.total_anchored / self.total_claims


def _summarize_deterministic_for_planner(features: DeterministicFeatures) -> str:
    """Compact JSON summary handed to the A1/A2 planners."""
    canon = features.canonical_topology
    top = sorted(
        features.paralogs,
        key=lambda p: p.ecd_pct_identity if p.ecd_pct_identity is not None else -1.0,
        reverse=True,
    )[:5]

    def _canonical(entries: list[OrthologEntry]) -> OrthologEntry | None:
        for entry in entries:
            if entry.is_canonical:
                return entry
        return entries[0] if entries else None

    mouse = _canonical(list(features.orthologs.mouse))
    cyno = _canonical(list(features.orthologs.cynomolgus))
    payload: dict[str, Any] = {
        "tm_helix_count": canon.tm_helix_count,
        "n_terminal_orientation": canon.n_terminal_orientation,
        "c_terminal_orientation": canon.c_terminal_orientation,
        "ecd_length_residues": canon.ecd_length_residues,
        "icd_length_residues": canon.icd_length_residues,
        "signal_peptide_length": canon.signal_peptide_length,
        "paralog_count": len(features.paralogs),
        "top_paralogs": [
            {"symbol": p.paralog_symbol, "ecd_pct_identity": p.ecd_pct_identity}
            for p in top
        ],
        "mouse_ortholog_count": len(features.orthologs.mouse),
        "cyno_ortholog_count": len(features.orthologs.cynomolgus),
        "mouse_ortholog_symbol": mouse.ortholog_symbol if mouse else None,
        "mouse_ortholog_ecd_pct_identity": (
            mouse.ecd_pct_identity_to_human_canonical if mouse else None
        ),
        "cyno_ortholog_symbol": cyno.ortholog_symbol if cyno else None,
        "cyno_ortholog_ecd_pct_identity": (
            cyno.ecd_pct_identity_to_human_canonical if cyno else None
        ),
    }
    return json.dumps(payload, indent=2, sort_keys=True)


def _summarize_triage_for_planner(record: TriageRecord) -> str:
    """Compact JSON summary of the triage prior handed to A1/A2 planners + B."""
    payload: dict[str, Any] = {
        "verdict": record.verdict,
        "reason": record.reason,
        "verdict_reasoning": record.verdict_reasoning,
        "key_uncertainty": record.key_uncertainty,
        "confidence": record.confidence,
    }
    return json.dumps(payload, indent=2, sort_keys=True)


def _extract_json(text: str) -> dict[str, Any] | None:
    matches = _FENCED_JSON_RE.findall(text)
    if not matches:
        return None
    try:
        return json.loads(matches[-1])
    except json.JSONDecodeError:
        return None


def _add_to_pool(
    draft: EvidenceClaimDraft,
    pool: dict[str, EvidenceClaimDraft],
    by_source: dict[str, list[EvidenceClaimDraft]],
) -> None:
    """Insert draft into the pool with a globally-unique clip_id (content-deduped)."""
    normalized = normalize_for_quote_matching(draft.quote)
    for existing in by_source.get(draft.source_id, []):
        if normalize_for_quote_matching(existing.quote) == normalized:
            return

    clip_id = draft.suggested_evidence_id
    if clip_id in pool:
        k = 2
        while f"{clip_id}_{k}" in pool:
            k += 1
        clip_id = f"{clip_id}_{k}"
    redrafted = draft.model_copy(update={"suggested_evidence_id": clip_id})
    pool[clip_id] = redrafted
    by_source[redrafted.source_id].append(redrafted)


def _normalize_clip_id(clip_id: str) -> str:
    """Normalize a clip_id for tolerant matching (drops PMID/PMC token drift)."""
    s = re.sub(r"[^a-z0-9]", "", clip_id.lower())
    return re.sub(r"pmid|pmc", "", s)


def _promote_selections(
    selection_response: SelectionResponse,
    *,
    pool: dict[str, EvidenceClaimDraft],
    evidence_id_prefix: str = "pts_evi_",
) -> tuple[list[EvidenceClaim], list[str]]:
    """Build EvidenceClaim records from selections with verbatim quotes from pool."""
    norm_index: dict[str, list[str]] = defaultdict(list)
    for cid in pool:
        norm_index[_normalize_clip_id(cid)].append(cid)

    claims: list[EvidenceClaim] = []
    warnings: list[str] = []
    seq = 1
    for sel in selection_response.selections:
        draft = pool.get(sel.clip_id)
        if draft is None:
            candidates = norm_index.get(_normalize_clip_id(sel.clip_id), [])
            if len(candidates) == 1:
                draft = pool[candidates[0]]
            else:
                detail = (
                    f"{len(candidates)} normalized matches"
                    if candidates
                    else "no match"
                )
                warnings.append(
                    f"selector picked unknown clip_id={sel.clip_id!r} "
                    f"({detail}); skipping"
                )
                continue
        claim = EvidenceClaim(
            evidence_id=f"{evidence_id_prefix}{seq:02d}",
            claim=sel.claim,
            claim_type=sel.claim_type,
            direction=sel.direction,
            evidence_type=sel.evidence_type,
            evidence_tier=sel.evidence_tier,
            confidence=sel.confidence,
            assay_context=sel.assay_context,
            source_id=draft.source_id,
            quote=draft.quote,
            section=draft.section,
            figure_or_table_id=draft.figure_or_table_id,
        )
        claims.append(claim)
        seq += 1
    return claims, warnings


def _is_anchored(claim: EvidenceClaim, pool: dict[str, EvidenceClaimDraft]) -> bool:
    """Confirm the claim's quote is a verbatim substring of its source body."""
    for draft in pool.values():
        if draft.source_id == claim.source_id and draft.quote == claim.quote:
            return True
    nq = normalize_for_quote_matching(claim.quote)
    for draft in pool.values():
        if draft.source_id != claim.source_id:
            continue
        nb = normalize_for_quote_matching(draft.quote)
        if find_quote_in_normalized(nq, nb) is not None:
            return True
    return False
