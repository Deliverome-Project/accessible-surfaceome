"""Publish-time guards, row projection, and family self-heal for ``cloud.surface_annotation``."""

from __future__ import annotations

import json
import logging
from datetime import UTC, datetime
from typing import Any

import httpx

from accessible_surfaceome.cloud.d1_client import D1Config

logger = logging.getLogger(__name__)

# Mirrors ``cloudflare/d1_public_schema.sql::surface_annotation``. Keep in
# sync with ``scripts/sync_public_d1.py::sync_surface_annotations``.
#
# ``prompt_corpus_version`` is denormalized from the record so two records
# at the same ``schema_version`` but different prompt-corpus versions
# don't collide on the (gene_symbol, schema_version) primary key.
# ``cohort_run_id`` is the cohort sweep tag — see ``publish_intermediates``'s
# same-named field; both tables carry it so a sweep's outputs can be
# SELECT-ed as a unit.
_COLS = [
    "gene_symbol",
    "uniprot_acc",
    "schema_version",
    "annotation_json",
    "confidence",
    "triage_signal",
    "surface_status",
    "model_path",
    "evidence_count",
    "primary_evidence_count",
    "annotated_at",
    "prompt_corpus_version",
    "cohort_run_id",
]

# Run-id priority for the triage-coherence guard. MUST stay in sync with
# ``surfaceome_v1.orchestrator._D1_TRIAGE_PRIORITY`` (we duplicate the list
# rather than import it to avoid a cloud↔agents import cycle). If you
# update one, update the other — the test in
# ``tests/test_d1_env_preflight.py`` enforces equality.
_TRIAGE_COHERENCE_PRIORITY: list[tuple[str, str]] = [
    ("mainbench_canonical_v2", "ncbi"),
    ("genome_full_sonnet_ncbi_v2", "ncbi"),
]


def _sa() -> Any:
    """Resolve the facade module dynamically so monkeypatches on it take effect."""
    import accessible_surfaceome.cloud.surface_annotation as sa

    return sa


def _existing_versions_for(
    cfg: D1Config, gene_symbol: str, *, client: httpx.Client
) -> list[str]:
    body = _sa()._post(
        cfg,
        "SELECT schema_version FROM surface_annotation WHERE gene_symbol = ?",
        [gene_symbol],
        client=client,
    )
    return [r["schema_version"] for r in body["result"][0].get("results", [])]


def _is_triage_signal_drift(
    rec_dict: dict[str, Any], cfg: D1Config, *, client: httpx.Client
) -> bool:
    """``True`` iff the record carries ``triage_signal=unknown`` AND D1
    has a Sonnet triage verdict for the gene under one of the priority
    run_ids.

    Returns ``False`` immediately when the record's triage signal is
    something other than ``unknown`` (the common case — no D1 round
    trip). On a transport failure, returns ``False`` to fail open —
    annotate must keep running even if the coherence query times out;
    other guards still apply and a true unknown-with-no-row case is
    legitimate (a brand-new gene the triage sweep hasn't covered yet).
    """
    if (rec_dict.get("triage_signal") or "").strip() != "unknown":
        return False
    sym = (rec_dict.get("gene") or {}).get("hgnc_symbol")
    if not sym:
        return False
    try:
        for run_id, variant in _TRIAGE_COHERENCE_PRIORITY:
            body = _sa()._post(
                cfg,
                """
                SELECT 1 FROM triage_run_public
                WHERE gene_symbol = ?
                  AND run_id = ?
                  AND prompt_variant = ?
                  AND model = 'claude-sonnet-4-6'  -- production triage model; the bench run also holds other Sonnets
                  AND predicted_verdict IS NOT NULL
                LIMIT 1
                """,
                [sym, run_id, variant],
                client=client,
            )
            rows = body.get("result", [{}])[0].get("results", [])
            if rows:
                return True
    except Exception as exc:  # noqa: BLE001 — fail open, never break publish
        logger.warning(
            "triage-coherence guard: D1 lookup for %s failed: %s; allowing "
            "publish (other guards still apply)",
            sym,
            exc,
        )
        return False
    return False


def _surface_bind_has_data(rec_dict: dict[str, Any]) -> bool | None:
    """``deterministic_features.surface_bind.has_data`` of a record dict.

    Returns ``None`` when the field is absent/malformed so the regression
    guard only fires on an explicit ``False``.
    """
    det = rec_dict.get("deterministic_features") or {}
    sb = det.get("surface_bind") or {}
    val = sb.get("has_data")
    return val if isinstance(val, bool) else None


def _family_populated(rec_dict: dict[str, Any]) -> bool:
    """True when the record carries any deterministic family tag —
    ``executive_summary.uniprot_family`` or ``hgnc_gene_groups``.

    These are curator-assigned ground truth injected from the resolved
    IdentifierBundle (NOT model output). A record with BOTH empty usually
    means a degraded resolution (HGNC/UniProt fetch failed at generation
    time), not a gene that genuinely has no family.
    """
    es = rec_dict.get("executive_summary") or {}
    return bool(es.get("uniprot_family")) or bool(es.get("hgnc_gene_groups"))


def _fetch_existing_record(
    cfg: D1Config, gene_symbol: str, *, client: httpx.Client
) -> dict[str, Any] | None:
    """The latest stored record dict for ``gene_symbol`` in D1, or ``None``
    when there's no row / the blob can't be parsed — the guard treats
    "unknown existing state" as "don't block".
    """
    body = _sa()._post(
        cfg,
        "SELECT annotation_json FROM surface_annotation WHERE gene_symbol = ? "
        "ORDER BY schema_version DESC LIMIT 1",
        [gene_symbol],
        client=client,
    )
    results = body["result"][0].get("results", [])
    if not results:
        return None
    try:
        return json.loads(results[0]["annotation_json"])
    except json.JSONDecodeError, KeyError, TypeError:
        return None


def _record_regressions(
    existing: dict[str, Any], incoming: dict[str, Any]
) -> list[str]:
    """Deterministic fields that would regress from populated → empty if
    ``incoming`` replaced ``existing`` in D1. Empty list = safe to publish.
    """
    out: list[str] = []
    if (
        _surface_bind_has_data(existing) is True
        and _surface_bind_has_data(incoming) is False
    ):
        out.append("surface_bind.has_data True→False")
    if _family_populated(existing) and not _family_populated(incoming):
        out.append(
            "deterministic family (uniprot_family / hgnc_gene_groups) populated→empty"
        )
    return out


def _record_generated_at(rec: dict[str, Any]) -> datetime | None:
    """Parse ``record_generated_at`` to a datetime, or None if absent/bad."""
    ts = rec.get("record_generated_at")
    if not isinstance(ts, str) or not ts:
        return None
    try:
        return datetime.fromisoformat(ts)
    except ValueError:
        return None


def _is_stale(incoming: dict[str, Any], existing: dict[str, Any]) -> bool:
    """True when the ``existing`` D1 record was generated more recently than
    ``incoming`` — i.e. publishing ``incoming`` would overwrite a newer run
    with an older snapshot.

    Conservative: returns False when either timestamp is missing/unparseable,
    so an ambiguous case never hard-blocks a legitimate publish (the
    regression guard still covers the populated→empty footgun separately).
    """
    inc = _record_generated_at(incoming)
    exi = _record_generated_at(existing)
    if inc is None or exi is None:
        return False
    return exi > inc


def _check_publish_guards(
    rec_dict: dict[str, Any],
    *,
    sym: str,
    cfg: D1Config,
    client: httpx.Client,
) -> str | None:
    """Run triage-coherence, staleness, and regression guards.

    Returns a non-empty refusal reason when publishing ``rec_dict`` should be
    blocked, or ``None`` when the record passes all guards.
    """
    sa = _sa()
    if sa._is_triage_signal_drift(rec_dict, cfg, client=client):
        logger.error(
            "REFUSING to publish %s: record has triage_signal=unknown "
            "but triage_run_public has a Sonnet verdict for this "
            "gene under one of the priority run_ids. This usually "
            "means the annotator's D1 triage fallback failed "
            "silently (partial/empty CLOUDFLARE_* env in the "
            "generating worktree). Re-run with healthy creds, or "
            "pass force=True to override.",
            sym,
        )
        return (
            "blocked by triage-coherence guard: record carries "
            "triage_signal=unknown but D1 has a Sonnet verdict"
        )
    existing = sa._fetch_existing_record(cfg, sym, client=client)
    if existing is None:
        return None
    if _is_stale(rec_dict, existing):
        logger.error(
            "REFUSING to publish %s: the D1 row was generated more "
            "recently (%s) than this record (%s) — the incoming "
            "snapshot is stale. Re-export it from a fresh run, or "
            "pass force=True to overwrite.",
            sym,
            existing.get("record_generated_at"),
            rec_dict.get("record_generated_at"),
        )
        return "blocked by staleness guard: D1 row is newer than the incoming record"
    if _surface_bind_has_data(rec_dict) is False or not _family_populated(rec_dict):
        regressions = _record_regressions(existing, rec_dict)
        if regressions:
            detail = "; ".join(regressions)
            logger.error(
                "REFUSING to publish %s: would regress %s. This "
                "usually means deterministic data wasn't hydrated "
                "/ resolved in the generating worktree (missing "
                "SURFACE-Bind summary, or HGNC/UniProt family "
                "fetch failed). Re-run generation with a healthy "
                "resolver and re-publish, or pass force=True to "
                "override.",
                sym,
                detail,
            )
            return f"blocked by regression guard: {detail}"
    return None


def _row_from_dict(
    rec_dict: dict[str, Any],
    *,
    annotated_at: str | None = None,
    cohort_run_id: str | None = None,
) -> list[Any]:
    """Project a raw record dict to the column tuple D1 expects.

    Operates on a dict (not a validated ``SurfaceomeRecord``) so the
    bulk-sync maintenance path can push historical snapshots whose
    schema has drifted from the current in-tree Pydantic model. The
    canonical source of truth for "what the viewer renders" is the
    JSON blob on disk; validation belongs at agent-write time, not at
    publish time.
    """
    from accessible_surfaceome._version_guard import PROMPT_CORPUS_VERSION

    gene = rec_dict.get("gene") or {}
    sb = rec_dict.get("surface_biology") or {}
    prompt_corpus = rec_dict.get("prompt_corpus_version") or PROMPT_CORPUS_VERSION
    return [
        gene.get("hgnc_symbol"),
        gene.get("uniprot_acc"),
        rec_dict.get("schema_version") or "1.0.0",
        # Re-encode without indentation — the D1 blob is read by JS only,
        # so we save bytes on the wire and at rest.
        json.dumps(rec_dict, separators=(",", ":")),
        rec_dict.get("confidence"),
        rec_dict.get("triage_signal"),
        sb.get("surface_status"),
        rec_dict.get("model_path"),
        rec_dict.get("evidence_count") or 0,
        rec_dict.get("primary_evidence_count") or 0,
        annotated_at or datetime.now(UTC).isoformat(),
        prompt_corpus,
        cohort_run_id,
    ]


def _heal_family_in_place(rec_dict: dict[str, Any]) -> bool:
    """Re-assert the deterministic, ``hgnc_id``-keyed family tags at publish time.

    ``hgnc_gene_groups`` / ``uniprot_family`` are curator-assigned ground truth
    resolved from the gene's stable identifier — not model output. A record
    generated under a degraded resolver, or an older snapshot pushed through the
    bulk-sync path, can carry empty family fields, which blanks the viewer's
    Family chip.

    Cheap by default: a record whose family fields are already populated is left
    untouched — no network. Only an empty field triggers a stable-ID re-resolve.
    The fill is guarded so a resolver miss never overwrites a populated value
    with an empty one, and any resolver failure is swallowed so publish never
    breaks. Returns ``True`` if a field was healed.
    """
    summary = rec_dict.get("executive_summary")
    if not isinstance(summary, dict):
        return False
    existing_groups = summary.get("hgnc_gene_groups") or []
    existing_family = summary.get("uniprot_family")
    if existing_groups and existing_family:
        return False  # healthy — skip the network re-resolve

    hgnc_id = (rec_dict.get("gene") or {}).get("hgnc_id")
    if not hgnc_id:
        return False

    try:
        from accessible_surfaceome.tools import gene_lookup
        from accessible_surfaceome.tools._shared.http import open_default_client

        bundle = gene_lookup.resolve_by_hgnc_id(hgnc_id, http=open_default_client())
    except Exception as exc:  # noqa: BLE001 — never break publish on a resolver miss
        logger.warning(
            "family self-heal: stable-ID resolve failed for %s (%s); "
            "leaving family fields as-is",
            hgnc_id,
            exc,
        )
        return False

    healed = False
    resolved_groups = list(bundle.hgnc_gene_groups)
    # Populated-to-empty guard: only fill an empty field with a non-empty
    # resolved value; never the reverse.
    if not existing_groups and resolved_groups:
        summary["hgnc_gene_groups"] = resolved_groups
        healed = True
    if existing_family is None and bundle.uniprot_family is not None:
        summary["uniprot_family"] = bundle.uniprot_family
        healed = True
    if healed:
        logger.info(
            "family self-heal: filled family tags for %s from %s",
            (rec_dict.get("gene") or {}).get("hgnc_symbol"),
            hgnc_id,
        )
    return healed
