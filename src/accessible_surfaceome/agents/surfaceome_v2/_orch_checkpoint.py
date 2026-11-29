"""Mid-gene PTS checkpointing (local disk + durable D1) and resume reconstruction."""

from __future__ import annotations

import json
import logging
from collections.abc import Callable
from pathlib import Path
from typing import Any

from accessible_surfaceome.agents._support.timing import TimingRecorder
from accessible_surfaceome.agents.plan_trim_select import DualPlanTrimSelectResult
from accessible_surfaceome.agents.surfaceome_v2._orch_types import (
    AGENT_MODEL,
    MAX_PTS_COST_USD,
    _serialize_pts,
)
from accessible_surfaceome.tools._shared.models import SurfaceomeRecord

logger = logging.getLogger(__name__)

_PTS_CHECKPOINT_PUBLISHER: Callable[[str, dict[str, Any]], None] | None = None


def set_pts_checkpoint_publisher(
    fn: Callable[[str, dict[str, Any]], None] | None,
) -> None:
    """Install (or clear) the durable mid-run PTS checkpoint publisher."""
    global _PTS_CHECKPOINT_PUBLISHER
    _PTS_CHECKPOINT_PUBLISHER = fn


def _checkpoint_path_in_dir(gene: str, checkpoint_dir: Path) -> Path:
    """Per-gene PTS checkpoint file under ``checkpoint_dir``.

    Filename keys on the colon-substituted gene id so HGNC:1234 and
    GENESYM both produce stable filesystem-safe paths.
    """
    safe_id = gene.replace(":", "_")
    return checkpoint_dir / f"{safe_id}.pts.json"


def _save_pts_checkpoint_in_dir(
    gene: str, dual: DualPlanTrimSelectResult, checkpoint_dir: Path
) -> None:
    """Persist the PTS dual result for mid-gene resume (best-effort)."""
    try:
        checkpoint_dir.mkdir(parents=True, exist_ok=True)
        payload = _serialize_pts(dual)
        _checkpoint_path_in_dir(gene, checkpoint_dir).write_text(
            json.dumps(payload, indent=2)
        )
        logger.info(
            "v2 orchestrator: PTS checkpoint saved for %s (%d A1 + %d A2 claims)",
            gene,
            len(dual.a1.claims),
            len(dual.a2.claims),
        )
    except Exception as exc:  # noqa: BLE001 — best-effort, never raise
        logger.warning(
            "v2 orchestrator: PTS checkpoint write failed for %s: %s "
            "(continuing — next retry will re-pay PTS cost)",
            gene,
            exc,
        )


def _load_pts_checkpoint_in_dir(
    gene: str, checkpoint_dir: Path
) -> DualPlanTrimSelectResult | None:
    """Re-hydrate a saved PTS dual, or return ``None`` on miss / parse failure."""
    path = _checkpoint_path_in_dir(gene, checkpoint_dir)
    if not path.exists():
        return None
    try:
        blob = json.loads(path.read_text())
    except Exception as exc:  # noqa: BLE001
        logger.warning(
            "v2 orchestrator: PTS checkpoint read failed for %s: %s "
            "(falling back to fresh PTS dual)",
            gene,
            exc,
        )
        return None
    try:
        return _dual_from_serialized(gene, blob)
    except Exception as exc:  # noqa: BLE001
        logger.warning(
            "v2 orchestrator: PTS checkpoint deserialize failed for %s: %s "
            "(falling back to fresh PTS dual)",
            gene,
            exc,
        )
        return None


def _delete_pts_checkpoint_in_dir(gene: str, checkpoint_dir: Path) -> None:
    """Remove a per-gene checkpoint after a successful annotate run (best-effort)."""
    path = _checkpoint_path_in_dir(gene, checkpoint_dir)
    if not path.exists():
        return
    try:
        path.unlink()
        logger.info(
            "v2 orchestrator: PTS checkpoint cleared for %s (gene completed)",
            gene,
        )
    except Exception as exc:  # noqa: BLE001
        logger.warning(
            "v2 orchestrator: PTS checkpoint delete failed for %s: %s "
            "(harmless — next run will overwrite or reuse it)",
            gene,
            exc,
        )


def _publish_pts_checkpoint_with(
    gene: str,
    dual: DualPlanTrimSelectResult,
    timing: TimingRecorder,
    build_intermediates: Callable[
        [DualPlanTrimSelectResult, TimingRecorder], dict[str, Any]
    ],
) -> None:
    """Best-effort durable publish of the PTS checkpoint (gap-1)."""
    publisher = _PTS_CHECKPOINT_PUBLISHER
    if publisher is None:
        return
    try:
        publisher(gene, build_intermediates(dual, timing))
    except Exception as exc:  # noqa: BLE001 — best-effort, never break a gene
        logger.warning(
            "v2 orchestrator: durable PTS checkpoint publish failed for %s: %s",
            gene,
            exc,
        )


def _pts_only_intermediates(
    dual: DualPlanTrimSelectResult, timing: TimingRecorder
) -> dict[str, Any]:
    """Minimal intermediates blob carrying a reconstruct-able PTS dual.

    Shared by the PTS-level cost-ceiling abort and the mid-run checkpoint
    publish so both persist an identically-shaped payload that
    :func:`load_resumable_dual` can rebuild.
    """
    return {
        "plan_trim_select": _serialize_pts(dual),
        "bundle": dual.bundle.model_dump(mode="json")
        if dual.bundle is not None
        else None,
        "cost_total_usd": dual.total_cost_usd,
        "cost_per_pipeline": {
            "plan_trim_select": dual.total_cost_usd,
            "builders": 0.0,
            "synthesizer": 0.0,
        },
        "timing": [t.as_dict() for t in list(timing.entries)],
    }


def load_resumable_dual(gene_symbol: str) -> DualPlanTrimSelectResult | None:
    """Reconstruct a cached PTS dual from durable D1 intermediates, or ``None``.

    The cohort resume path (gap-2): if the gene's latest intermediates row is a
    graceful failure / mid-run checkpoint (NOT an over-cap quarantine) at the
    current schema + prompt-corpus version, rebuild the dual so a re-run skips
    re-paying plan-trim-select. Over-cap genes are deliberately never returned
    — they are quarantined for manual review. Best-effort: any miss returns
    ``None`` and the gene runs fresh.
    """
    try:
        from accessible_surfaceome.cloud.d1_client import D1Client
        from accessible_surfaceome.cloud.intermediates import (
            fetch_latest_intermediates_row,
            resumable_pts_blob,
        )
    except Exception:  # noqa: BLE001
        return None
    current_schema = SurfaceomeRecord.model_fields["schema_version"].default
    try:
        with D1Client() as d1:
            row = fetch_latest_intermediates_row(d1, gene_symbol)
    except Exception as exc:  # noqa: BLE001 — resume is an optimization
        logger.debug("resume probe failed for %s: %s", gene_symbol, exc)
        return None
    blob = resumable_pts_blob(
        row,
        current_schema_version=current_schema,
        current_model_id=AGENT_MODEL,
        max_resumable_cost_usd=MAX_PTS_COST_USD,
    )
    if blob is None:
        return None
    try:
        dual = _dual_from_serialized(gene_symbol, blob["plan_trim_select"])
    except Exception as exc:  # noqa: BLE001
        logger.warning(
            "resume reconstruct failed for %s: %s; running fresh",
            gene_symbol,
            exc,
        )
        return None
    logger.info(
        "v2 orchestrator: resuming %s from durable PTS intermediates "
        "(skipping ~$1.35 of plan-trim-select spend)",
        gene_symbol,
    )
    return dual


def _dual_from_serialized(gene: str, blob: dict[str, Any]) -> DualPlanTrimSelectResult:
    """Reconstruct a :class:`DualPlanTrimSelectResult` from the same blob
    shape :func:`_serialize_pts` emits.

    Mirrors ``scripts/surfaceome_v2_replay_builders._reconstruct_dual``
    — kept inline here so the orchestrator's checkpoint resume path
    doesn't depend on the script being importable. The downstream
    pipeline reads: ``dual.bundle``, ``dual.a1``, ``dual.a2``,
    ``dual.total_cost_usd``, ``dual.elapsed_s``. The reconstructed
    sides hold zero cost (a replay incurs no PTS spend — that's the
    whole point). ``search_log`` is carried over — it becomes the record's
    ``search_log`` — while the other audit logs stay empty. A slim
    intermediates blob has no log until
    :func:`cloud.intermediates.hydrate_search_logs` restores it from R2.
    """
    from accessible_surfaceome.agents.plan_trim_select.runner import (
        PlanTrimSelectResult,
        search_log_from_dicts,
    )
    from accessible_surfaceome.tools._shared.models import (
        EvidenceClaim,
        IdentifierBundle,
    )

    bundle_dict = blob.get("bundle")
    if not bundle_dict:
        raise ValueError(
            "PTS checkpoint has no bundle — incompatible with the "
            "current schema. Falling back to fresh PTS dual."
        )
    bundle = IdentifierBundle.model_validate(bundle_dict)

    def _side(side_blob: dict[str, Any]) -> PlanTrimSelectResult:
        claims = [
            EvidenceClaim.model_validate(c) for c in side_blob.get("claims") or []
        ]
        # plan + selection_response are required by the dataclass init
        # but the orchestrator's downstream pipeline doesn't read them
        # off the replayed dual — None marks "no replay state" (the
        # surfaceome_v2_replay_builders driver uses the same shape).
        return PlanTrimSelectResult(
            gene=blob.get("gene") or gene,
            bundle=bundle,
            plan=None,
            selection_response=None,
            agent_focus=side_blob.get("agent_focus") or "a1",
            claims=claims,
            search_log=search_log_from_dicts(side_blob.get("search_log")),
            iteration_log=[],
            triage_actions=[],
            pretrim_audits=[],
            n_claims=len(claims),
            n_anchored=side_blob.get("n_anchored") or len(claims),
            n_papers_total=side_blob.get("n_papers_total") or 0,
            n_papers_discovered=side_blob.get("n_papers_discovered") or 0,
            n_drafts_total=side_blob.get("n_drafts_total") or 0,
            n_kept_after_trim=side_blob.get("n_kept_after_trim") or 0,
            n_iterations_run=side_blob.get("n_iterations_run") or 0,
            elapsed_s=0.0,
            warnings=[],
        )

    return DualPlanTrimSelectResult(
        gene=blob.get("gene") or gene,
        bundle=bundle,
        a1=_side(blob.get("a1") or {}),
        a2=_side(blob.get("a2") or {}),
        elapsed_s=0.0,
    )
