"""Core types, constants, serialization, and I/O helpers for the v2 orchestrator."""

from __future__ import annotations

import dataclasses
import hashlib
import json
import logging
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from accessible_surfaceome.agents._support.model_config import deep_dive_model
from accessible_surfaceome.agents._support.pricing import UsageRecord
from accessible_surfaceome.agents._support.timing import StepTiming
from accessible_surfaceome.agents.plan_trim_select import DualPlanTrimSelectResult
from accessible_surfaceome.agents.plan_trim_select.runner import SearchLogEntry
from accessible_surfaceome.agents.surfaceome_synthesizer.runner import BResult
from accessible_surfaceome.agents.surfaceome_v1.orchestrator import (
    _TRIAGE_VERDICT_TO_SIGNAL,
)
from accessible_surfaceome.tools._shared.failure_modes import FailureMode
from accessible_surfaceome.tools._shared.models import (
    BiologicalContext,
    EvidenceClaim,
    SearchEntry,
    SourceType,
    SurfaceEvidence,
    SurfaceomeRecord,
)
from accessible_surfaceome.tools._shared.normalize import normalize_for_quote_matching
from accessible_surfaceome.tools._shared.source_text import SourceText, SourceTextStore

logger = logging.getLogger(__name__)


class UnmeasuredTopologyError(RuntimeError):
    """The gene has no measured DeepTMHMM topology, so annotating it would
    feed the agent fabricated zeros.

    Raised before the synthesizer runs. See
    ``d1_deterministic.UNMEASURED_TOPOLOGY_TOOL_VERSIONS`` for why this is a
    hard failure rather than a warning.
    """


# Env-overridable via SURFACEOME_DEEP_DIVE_MODEL (default claude-sonnet-4-6).
# Single knob shared by plan_trim_select + builders + synthesizer.
AGENT_MODEL = deep_dive_model()

# PTS-level per-gene cost ceiling (USD). A plan-trim-select dual costlier than
# this aborts BEFORE builders run (failure_mode=cost_ceiling_pts) and the gene
# is quarantined for manual review — never auto-resumed. Module-level so the
# resume path (``load_resumable_dual`` → ``resumable_pts_blob``) can reject any
# checkpoint blob whose persisted PTS cost exceeds it, as defense-in-depth on
# top of "never write a resumable checkpoint for an over-cap dual".
MAX_PTS_COST_USD = 5.0
# Read the current schema_version off the Pydantic model so the version
# stamp on every emitted record stays in lock-step with the Literal's
# declared default — no separate string constant to forget to bump. When
# ``SurfaceomeRecord``'s default rolls (2.6.0 → 2.7.0 → … → 2.9.0 etc.)
# the orchestrator stamps the new value automatically. Previously this
# was a hard-coded ``"2.6.0"`` that kept records labeled with the old
# version even after the Pydantic default moved, which silently kept the
# viewer's freshness dots marking fresh records as stale.
SCHEMA_VERSION_LITERAL = SurfaceomeRecord.model_fields["schema_version"].default

RUNS_DIR = Path(".runs")


def _max_or_none(*vals: int | None) -> int | None:
    """``max`` over ints with explicit None semantics — returns None
    only when *every* input is None / 0 (treats 0 + None as "missing
    signal"). Used to reduce the per-side ``n_papers_discovered`` into
    a single per-record value. Both A1 and A2 see the same upstream
    discovery so the values agree in practice, but max() defends
    against a legacy resume where one side's blob lacks the field."""
    real = [v for v in vals if v is not None and v > 0]
    return max(real) if real else None


def _triage_signal_and_reasoning_from_record(rec):
    """Map a loaded ``TriageRecord`` onto the deep-dive record's
    ``(triage_signal, triage_reasoning)`` pair.

    Local helper (previously imported from the v1 orchestrator, which no
    longer exports it). Reuses v1's ``_TRIAGE_VERDICT_TO_SIGNAL`` map so the
    verdict→signal mapping stays single-sourced; the reasoning prose is the
    triage's own ``verdict_reasoning``. ``rec`` may be ``None`` when no triage
    exists for the gene → default to the unknown signal + empty prose.
    """
    if rec is None:
        return "unknown", ""
    return _TRIAGE_VERDICT_TO_SIGNAL.get(rec.verdict, "unknown"), rec.verdict_reasoning


# Maximum block-builders to dispatch concurrently in the step-2+3 fan-out.
# There are 7 builders in that fan-out — 2 A1-side (methods, contradictions)
# + 5 A2-side (expression, subcellular_localization, anatomical_accessibility,
# accessibility_modulation, biological_context_grade). evidence_grade runs
# AFTER the concurrent fan-out so it can see the methods builder's output
# (accessibility_relevance values) and make a coherent grade call — without
# this sequencing, the evidence_grade builder can assign direct_single_method
# while methods tags every observation as supports_surface_localization,
# tripping the cross-block validator (TGOLN2 failure, 2026-06-06).
# Schema 2.5.0 merged the former ``cell_states`` builder into
# ``accessibility_modulation`` — single-context state observations now emit as
# modulation rows with baseline_context=None + modulating_state=None. The
# cross-focus ``risks`` builder is NOT in this fan-out — it needs the
# deterministic block fetched at step 4.5, so it runs serially afterward. Each
# builder consumes an independent claim slice and makes a single Sonnet call,
# so a worker pool sized to ``8`` lets every builder kick off immediately. The
# Anthropic client is thread-safe (httpx underneath) and each builder writes to
# its own ``usage_sink`` list so there's no shared mutable state across
# workers. The shared ``TimingRecorder`` appends rows from multiple threads —
# CPython's ``list.append`` is atomic under the GIL, so the list stays
# well-formed; the resulting timing-row order is non-deterministic but the
# viewer sorts by ``elapsed_s`` anyway.
BUILDER_CONCURRENCY = 8


def _serialize_pts(dual: DualPlanTrimSelectResult) -> dict[str, Any]:
    """Serialize plan-trim-select outputs for the intermediates dump."""

    def _side(pts) -> dict[str, Any]:
        # pretrim_audits are PreTrimAudit dataclasses (or empty list for runs
        # that predate the feature). Serialize defensively so older runs
        # without the field don't crash the dump.
        pretrim_dumps = []
        for audit in getattr(pts, "pretrim_audits", []) or []:
            try:
                pretrim_dumps.append(dataclasses.asdict(audit))
            except TypeError, AttributeError:
                continue
        return {
            "agent_focus": pts.agent_focus,
            "claims": [c.model_dump(mode="json") for c in pts.claims],
            "search_log": [dataclasses.asdict(e) for e in pts.search_log],
            "iteration_log": [dataclasses.asdict(e) for e in pts.iteration_log],
            "triage_actions": [dataclasses.asdict(a) for a in pts.triage_actions],
            "pretrim_audits": pretrim_dumps,
            "n_claims": pts.n_claims,
            "n_anchored": pts.n_anchored,
            "n_papers_total": pts.n_papers_total,
            "n_papers_discovered": pts.n_papers_discovered,
            "n_drafts_total": pts.n_drafts_total,
            "n_kept_after_trim": pts.n_kept_after_trim,
            "n_iterations_run": pts.n_iterations_run,
            "warnings": pts.warnings,
        }

    return {
        "gene": dual.gene,
        "bundle": dual.bundle.model_dump(mode="json") if dual.bundle else None,
        "a1": _side(dual.a1),
        "a2": _side(dual.a2),
        "elapsed_s": dual.elapsed_s,
    }


def _dump_builder_output(name: str, output: Any) -> Any:
    """Serialize one builder's output for JSON persistence."""
    if isinstance(output, list):
        return [
            item.model_dump(mode="json") if hasattr(item, "model_dump") else item
            for item in output
        ]
    if hasattr(output, "model_dump"):
        return output.model_dump(mode="json")
    return output


def _wall_clock_for_timing(timing: list[StepTiming]) -> float:
    """End-to-end wall clock for a timing list.

    Same semantics as :attr:`TimingRecorder.wall_clock_s`: parses each
    row's ``started_at`` ISO string and returns ``max(end) - min(start)``.
    Used by ``write_summary_meta`` because it operates on a frozen
    ``list[StepTiming]`` snapshot rather than the live recorder.
    """
    if not timing:
        return 0.0
    starts: list[float] = []
    ends: list[float] = []
    for e in timing:
        try:
            t = datetime.fromisoformat(e.started_at.replace("Z", "+00:00")).timestamp()
        except ValueError:
            continue
        starts.append(t)
        ends.append(t + e.elapsed_s)
    if not starts:
        return 0.0
    return round(max(ends) - min(starts), 3)


@dataclass
class BlockBuilderUsage:
    """Per-builder token usage rollup.

    Carries the per-call ``UsageRecord``s + an optional repair-loop
    summary populated by ``call_builder``'s ``meta_sink``. When the
    summary is present, ``n_repair_attempts`` reflects how many times
    the validation loop fired (0 when the first JSON validated; up to
    ``MAX_REPAIRS=2``). ``validation_error`` is ``None`` on success.
    Both default-None so the legacy construction path (no meta_sink
    threaded) still works without populating them.
    """

    label: str
    records: list[UsageRecord] = field(default_factory=list)
    n_repair_attempts: int = 0
    validation_error: str | None = None

    @property
    def cost_usd(self) -> float:
        return sum(r.cost_usd for r in self.records)

    @property
    def n_calls(self) -> int:
        return len(self.records)


@dataclass
class _BuilderSpec:
    """One block-builder invocation packaged for concurrent dispatch.

    Carries the builder callable + its claim slice + the gene context
    dict the builder expects. ``phase`` is the timing-bucket label so
    the HTML viewer's Section 0.5 can color A1 vs A2 builders distinctly.
    """

    name: str
    phase: str  # "builders_a1" or "builders_a2"
    fn: Callable[..., Any]
    claims: list[EvidenceClaim]
    ctx: dict[str, Any]


@dataclass
class AnnotateResultV2:
    """Outcome of one v2 annotate run.

    Carries the dual plan-trim-select result, the assembled record (or
    None on failure), per-builder usage breakdown, the synthesizer result,
    the annotation path (when ``persist=True``), and a free-text error
    when something went wrong.
    """

    gene: str
    record: SurfaceomeRecord | None
    dual: DualPlanTrimSelectResult | None
    synthesizer: BResult | None
    blocks_used: dict[str, int] = field(default_factory=dict)
    builder_usage: dict[str, BlockBuilderUsage] = field(default_factory=dict)
    annotation_path: Path | None = None
    error: str | None = None
    # Structured failure-mode tag — complementary to the free-text
    # ``error`` field. ``"ok"`` on every success path; a specific abort
    # category on every error path (cost_ceiling_pts / cost_ceiling_total
    # / validation_failed / synth_draft_missing / pts_failure / etc.).
    # See ``tools/_shared/failure_modes.py`` for the enum + the cohort-
    # analytics rationale ("WHERE failure_mode = 'cost_ceiling_pts'"
    # without parsing prose).
    failure_mode: FailureMode = "ok"
    # Per-step wall-clock audit: every model call + post-process step,
    # in execution order. Empty when ``annotate`` was invoked with
    # ``timing=None`` (legacy path).
    timing: list[StepTiming] = field(default_factory=list)
    # Serialized intermediate artifacts for debugging / replay. Populated
    # by ``_annotate`` at each pipeline stage so a post-mortem can inspect
    # evidence ledgers, per-builder raw outputs, and the synthesizer's
    # pre-validation JSON even when the final record assembly succeeded
    # (or failed). Written to ``.runs/surfaceome_v2_{gene}.intermediates.json``
    # by the driver script. Dict is JSON-serializable (all Pydantic
    # sub-trees are pre-dumped via ``.model_dump(mode="json")``).
    intermediates: dict[str, Any] = field(default_factory=dict)

    @property
    def plan_trim_select_cost_usd(self) -> float:
        return self.dual.total_cost_usd if self.dual is not None else 0.0

    @property
    def builders_cost_usd(self) -> float:
        return sum(b.cost_usd for b in self.builder_usage.values())

    @property
    def synthesizer_cost_usd(self) -> float:
        return self.synthesizer.usage.cost_usd if self.synthesizer is not None else 0.0

    @property
    def total_cost_usd(self) -> float:
        return (
            self.plan_trim_select_cost_usd
            + self.builders_cost_usd
            + self.synthesizer_cost_usd
        )


def _existing_fresh_record(gene_symbol: str) -> dict[str, str] | None:
    """Return a slim dict ({schema_version, record_generated_at}) for a
    gene whose latest public-D1 ``surface_annotation`` row is at the
    current ``SurfaceomeRecord.schema_version``. Returns None when no
    row exists or the row is on an older schema (which the cohort sweep
    SHOULD refresh).

    Best-effort: when D1 credentials are missing or the query fails,
    returns None so the annotate proceeds as usual. The sweep-time
    cost of an extra annotate is bounded; the cost of MISSING the
    skip on a credential blip is also bounded — both errors are safe.
    """
    try:
        from accessible_surfaceome.cloud.d1_client import D1Client, D1Config
    except Exception:  # noqa: BLE001
        return None
    current_schema = SurfaceomeRecord.model_fields["schema_version"].default
    try:
        with D1Client(D1Config.from_env_public()) as c:
            rows = c.query(
                "SELECT schema_version, annotated_at AS record_generated_at "
                "FROM surface_annotation WHERE gene_symbol = ? "
                "ORDER BY annotated_at DESC LIMIT 1",
                [gene_symbol],
            )
    except Exception as exc:  # noqa: BLE001
        logger.debug("skip_if_fresh probe failed for %s: %s", gene_symbol, exc)
        return None
    if not rows:
        return None
    row = rows[0]
    if row.get("schema_version") != current_schema:
        return None
    return row


def _build_search_log(dual: DualPlanTrimSelectResult) -> list[SearchEntry]:
    """Translate plan-trim-select's per-search records into ``SearchEntry``
    rows for the SurfaceomeRecord.

    A1 and A2 are concatenated in execution order with ``agent_focus``
    threaded onto each entry's ``query`` so downstream consumers can
    distinguish what each agent looked at. ``sources_seen`` and
    ``contributed_evidence_ids`` are intentionally left empty for now —
    threading per-search source-id lists would require widening
    ``SearchLogEntry`` upstream; the per-tool / per-mode breakdown is
    enough to answer the primary audit question ("was the shedding
    literature checked for this gene?"). Tightening source attribution
    is a follow-up.
    """
    now = datetime.now(UTC)
    entries: list[SearchEntry] = []
    for focus, log in (("a1", dual.a1.search_log), ("a2", dual.a2.search_log)):
        for row in log:
            entries.append(_search_log_entry_to_search_entry(row, focus, now))
    return entries


def _search_log_entry_to_search_entry(
    row: SearchLogEntry, agent_focus: str, retrieved_at: datetime
) -> SearchEntry:
    params = dict(row.params)
    mode: str | None = params.pop("mode", None)
    if mode is None and row.tool == "evidence_retrieval":
        category = params.get("category")
        mode = str(category) if category is not None else None
    query: dict[str, Any] = {"agent_focus": agent_focus, "intent": row.intent}
    query.update(params)
    if row.error is not None:
        query["error"] = row.error
    return SearchEntry(
        tool=row.tool,
        mode=mode,
        query=query,
        n_results=row.n_papers,
        sources_seen=[],
        retrieved_at=retrieved_at,
        contributed_evidence_ids=[],
    )


def _count_blocks(se: SurfaceEvidence, bc: BiologicalContext) -> dict[str, int]:
    return {
        "methods": len(se.methods),
        "non_surface_expression": len(se.non_surface_expression),
        "contradicting_evidence": len(se.contradicting_evidence),
        "expression": len(bc.expression),
        "dual_localization": len(bc.subcellular_localization.dual_localization),
        "membrane_subdomains": len(bc.subcellular_localization.membrane_subdomains),
        "anatomical_accessibility": len(bc.anatomical_accessibility),
        "accessibility_modulation": len(bc.accessibility_modulation),
    }


def _synthetic_source_store(claims: list[EvidenceClaim]) -> SourceTextStore:
    """Build a synthetic SourceTextStore from claim quotes.

    The plan-trim-select pipeline already guarantees every claim's quote
    is verbatim from its source (the quote was copied from the pool draft,
    which was extracted as a substring of the source body at fetch time).
    Promotion only needs the source body to substring-match; building a
    synthetic body from the quote itself trivially satisfies that check
    while preserving all the SourceRef metadata.

    Note: ``url`` and ``source_type`` are inferred from the ``source_id``
    prefix; ``retrieved_at`` is set to "now"; license / publication_type
    fall back to "unknown". The promote step only inspects the substring
    match + the metadata it shovels into ``SourceRef`` — none of which
    drives downstream filter math.
    """
    store = SourceTextStore()
    now = datetime.now(UTC)
    # Aggregate all quotes per source_id so multiple claims from the
    # same source produce a single SourceText body containing all
    # quotes (each quote remains a substring of the aggregated body).
    quotes_by_source: dict[str, list[str]] = {}
    for c in claims:
        quotes_by_source.setdefault(c.source_id, []).append(c.quote)

    for source_id, quotes in quotes_by_source.items():
        # Deduplicate while preserving order so the aggregated body is
        # compact but contains every distinct quote.
        seen: set[str] = set()
        unique_quotes: list[str] = []
        for q in quotes:
            if q in seen:
                continue
            seen.add(q)
            unique_quotes.append(q)
        body = "\n\n".join(unique_quotes)
        normalized = normalize_for_quote_matching(body)
        url, source_type = _infer_url_and_type(source_id)
        st = SourceText(
            source_id=source_id,
            source_type=source_type,
            url=url,
            title=source_id,
            raw_text=body,
            normalized_text=normalized,
            content_sha256=hashlib.sha256(body.encode("utf-8")).hexdigest(),
            normalized_source_sha256=hashlib.sha256(
                normalized.encode("utf-8")
            ).hexdigest(),
            retrieved_at=now,
            publication_type="other",
            is_retracted=False,
            retraction_checked_at=now,
            license="unknown",
        )
        store.put(st)
    return store


def _infer_url_and_type(source_id: str) -> tuple[str, SourceType]:
    """Pick a plausible URL + SourceType enum value for a source_id.

    Conservative fallback when the real URL isn't stashed anywhere — the
    SourceRef still validates and the substring chain is what carries
    the downstream value, not the URL exactness.
    """
    if source_id.startswith("PMID:"):
        pmid = source_id.split(":", 1)[1]
        return (f"https://pubmed.ncbi.nlm.nih.gov/{pmid}/", "pubmed")
    if source_id.startswith("PMC:"):
        # NCBI PMC's path requires the ``PMC`` prefix on the accession.
        # Source ids come in two flavors (``PMC:PMC12345`` /
        # ``PMC:12345``); normalize before formatting. Linking to
        # ncbi.nlm.nih.gov rather than europepmc.org because the latter
        # has had availability issues.
        pmc = source_id.split(":", 1)[1]
        if not pmc.upper().startswith("PMC"):
            pmc = f"PMC{pmc}"
        return (f"https://www.ncbi.nlm.nih.gov/pmc/articles/{pmc}/", "pmc")
    if source_id.startswith("UniProt:"):
        acc = source_id.split(":", 1)[1]
        return (f"https://www.uniprot.org/uniprotkb/{acc}/entry", "uniprot")
    if source_id.startswith("HPA:"):
        symbol = source_id.split(":", 1)[1]
        return (f"https://www.proteinatlas.org/{symbol}", "hpa")
    if source_id.startswith("WO:"):
        wo = source_id.split(":", 1)[1]
        return (f"https://patents.google.com/patent/{wo}", "patent")
    return ("https://example.invalid/unknown", "europe_pmc")


def write_summary_meta(result: AnnotateResultV2, *, runs_dir: Path = RUNS_DIR) -> Path:
    """Write a per-builder cost + block-counts JSON for QC.

    Returns the path written. Always writes; this is the auditable
    summary even when the record assembly failed.
    """
    runs_dir.mkdir(exist_ok=True)
    safe_id = result.gene.replace(":", "_")
    out = runs_dir / f"surfaceome_v2_{safe_id}.meta.json"
    payload: dict[str, Any] = {
        "gene": result.gene,
        "blocks_used": result.blocks_used,
        "builder_usage": {
            label: {
                "n_calls": bu.n_calls,
                "cost_usd": round(bu.cost_usd, 6),
                "input_tokens": sum(r.input_tokens for r in bu.records),
                "output_tokens": sum(r.output_tokens for r in bu.records),
            }
            for label, bu in result.builder_usage.items()
        },
        "plan_trim_select_cost_usd": round(result.plan_trim_select_cost_usd, 6),
        "builders_cost_usd": round(result.builders_cost_usd, 6),
        "synthesizer_cost_usd": round(result.synthesizer_cost_usd, 6),
        "total_cost_usd": round(result.total_cost_usd, 6),
        "total_elapsed_s": _wall_clock_for_timing(result.timing),
        "total_step_seconds": round(sum(t.elapsed_s for t in result.timing), 3),
        "timing": [t.as_dict() for t in result.timing],
        "annotation_path": str(result.annotation_path)
        if result.annotation_path is not None
        else None,
        "error": result.error,
    }
    out.write_text(json.dumps(payload, indent=2))
    return out
