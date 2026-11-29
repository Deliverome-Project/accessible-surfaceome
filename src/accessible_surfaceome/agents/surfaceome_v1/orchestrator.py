"""Shared deep-dive helpers (formerly the v1 deep-dive orchestrator).

The v1 Managed-Agent ``annotate`` entry point and its 3-agent topology
(Surface Evidence Compiler ∥ Biology Compiler → Synthesizer) were removed —
v1 is deprecated; the production deep-dive is ``surfaceome_v2``. What survives
here are the deterministic, agent-agnostic helpers that v2, the
plan-trim-select runner, the deterministic-feature backfill scripts, and the
tests still import:

* ``_derive_filters`` — the 14-field deterministic Filters rollup.
* ``_attach_deterministic_families`` — curator-assigned family tags from the
  resolved IdentifierBundle.
* ``scrub_headline_risks`` — drop unbacked headline-risk entries.
* ``_load_triage_record`` / ``_triage_signal_and_reasoning_from_record`` and
  the D1 triage loaders.
* ``_stub_deterministic_features`` — the no-D1 placeholder.

TODO (follow-up): relocate these out of the ``surfaceome_v1`` package (e.g.
to ``agents/_support/``) so the v1 package shell can be deleted.
"""

from __future__ import annotations

import logging
from datetime import UTC, datetime
from pathlib import Path


from accessible_surfaceome.agents.surfaceome_v1._v1_filters import (
    _attach_deterministic_families as _attach_deterministic_families,
    _count_unique_papers as _count_unique_papers,
    _derive_filters as _derive_filters,
    _evidence_density as _evidence_density,
    scrub_headline_risks as scrub_headline_risks,
)
from accessible_surfaceome.agents.surfaceome_v1.d1_deterministic import (
    STUB_TOPOLOGY_TOOL_VERSION,
)
from accessible_surfaceome.paths import DATA_DIR
from accessible_surfaceome.tools._shared.models import (
    DeterministicFeatures,
    IsoformTopology,
    Orthologs,
    StructureFeatures,
    TriageRecord,
    TriageSignal,
)

logger = logging.getLogger(__name__)

AGENT_MODEL = "claude-sonnet-4-6"  # all three agents currently run on Sonnet 4.6
SCHEMA_VERSION_LITERAL = "1.0.0"
RUNS_DIR = Path(".runs")


def _hgnc_id_for_symbol(symbol: str) -> str | None:
    """Look up the HGNC ID for a symbol from D1 ``gene_identifier``.

    Tries ``hgnc_symbol`` first (HGNC's official symbol) then
    ``cohort_symbol`` (the symbol the M1 cohort row used) — those
    sometimes diverge when HGNC has updated a symbol but the cohort
    TSV hasn't been regenerated. Returns ``None`` for an unknown
    symbol so the caller can raise its own ``LookupError`` with
    domain context.
    """
    # Local import keeps the D1 dependency out of import-time for code
    # paths that never need symbol lookup (most of the runner code).
    from accessible_surfaceome.cloud.d1_client import D1Client, D1Error

    try:
        d1 = D1Client()
    except D1Error:
        # D1 credentials not configured — annotation can still run if
        # the caller passes an accession or HGNC ID, so re-raise as
        # LookupError with a migration hint instead of crashing the
        # whole annotate() call.
        raise LookupError(
            f"cannot resolve symbol {symbol!r} without D1 credentials. "
            "Either set CLOUDFLARE_ACCOUNT_ID + CLOUDFLARE_API_TOKEN + "
            "CLOUDFLARE_D1_SURFACEOME_AGENTS_ID, or pass a UniProt accession "
            "(e.g. Q9UBP8) / HGNC ID (e.g. HGNC:4526) directly."
        ) from None
    rows = d1.query(
        "SELECT hgnc_id FROM gene_identifier "
        "WHERE hgnc_symbol = ? OR cohort_symbol = ? LIMIT 1;",
        [symbol, symbol],
    )
    if not rows:
        return None
    return rows[0]["hgnc_id"]


# ---------------------------------------------------------------------------
# helpers
# ---------------------------------------------------------------------------


_TRIAGE_VERDICT_TO_SIGNAL: dict[str, TriageSignal] = {
    "yes": "likely_accessible",
    "contextual": "possibly_accessible",
    "no": "unlikely",
}


def _load_triage_signal(symbol: str) -> TriageSignal:
    """Map the latest persisted triage record (if any) onto the record's
    ``triage_signal`` enum; default ``unknown`` when no triage exists.
    """
    record = _load_triage_record(symbol)
    if record is None:
        return "unknown"
    return _TRIAGE_VERDICT_TO_SIGNAL.get(record.verdict, "unknown")


def _triage_signal_and_reasoning_from_record(
    record: TriageRecord | None,
) -> tuple[TriageSignal, str | None]:
    """Derive the ``triage_signal`` enum and verdict prose from an
    already-loaded ``TriageRecord``.

    Mirrors :func:`_load_triage_signal` but operates on a record the
    caller already fetched, so the deep-dive orchestrator can carry the
    triage's "why" onto the ``SurfaceomeRecord`` without a second D1
    round-trip. The signal is the verdict-derived enum; the reasoning is
    the triage agent's ``verdict_reasoning`` prose. Returns
    ``("unknown", None)`` when no triage exists.
    """
    if record is None:
        return "unknown", None
    signal = _TRIAGE_VERDICT_TO_SIGNAL.get(record.verdict, "unknown")
    return signal, record.verdict_reasoning


def _load_triage_record(symbol: str) -> TriageRecord | None:
    """Return the full persisted ``TriageRecord`` (verdict +
    verdict_reasoning + reason taxonomy + key_uncertainty + confidence),
    or ``None`` when no triage exists.

    The deep-dive's planner + synthesizer read this so they can see the
    triage agent's prose justification + structured reason taxonomy,
    not just the verdict-derived ``triage_signal`` enum — per the
    original design's "common preamble" requirement (PR #23 design doc
    §1110-1116).

    Resolution order:

    1. Local file at ``data/triage/{symbol}.json`` (gitignored;
       populated when a local triage sweep runs against the gene).
    2. Public D1 ``triage_run_public`` Sonnet hit, preferring the
       canonical run / variant. This lets a one-off deep-dive on a
       gene that isn't in the local cache still see the genome-wide
       triage prior — without the user having to manually hydrate
       the local file first.

    Returns ``None`` only when neither source has a hit. D1 errors
    are logged and swallowed (annotate must keep running).
    """
    triage_path = DATA_DIR / "triage" / f"{symbol}.json"
    if triage_path.exists():
        try:
            return TriageRecord.model_validate_json(triage_path.read_text())
        except Exception as exc:  # noqa: BLE001 — best-effort; a malformed triage shouldn't fail annotate
            logger.warning("triage record for %s failed to parse: %s", symbol, exc)
            return None
    return _load_triage_record_from_d1(symbol)


# Priority list for the D1 fallback. We prefer the bench's canonical
# Sonnet variant (richest, most-trusted) over the genome-wide sweep,
# and fall back to "any Sonnet hit" if neither preferred run_id is
# present. The "ncbi" variant is the production prompt the cohort
# sweeps run with; the others (web_ncbi, pubmed_ncbi, recent_corpus)
# add tool-use variants we don't want to elevate to the headline
# triage_signal without explicit configuration.
#
# **Current as of 2026-06-07:** D1 carries only ``_v2`` run_ids
# (``mainbench_canonical_v2`` with 441 genes per variant, and
# ``genome_full_sonnet_ncbi_v2`` with all 19,324 protein-coding genes;
# verified via ``SELECT DISTINCT run_id FROM triage_run_public``). The
# earlier ``_v1`` + ``_resolver_v3_fix`` entries previously listed here
# matched nothing in public D1, so the fallback silently returned
# ``None`` — same observable failure mode as a credential bug. This
# was the June-2026 root cause for ``triage_signal=unknown`` on the
# 6 deep-dive records published that day. Update this list whenever a
# new genome-wide sweep replaces the canonical run_id.
#
# **Synchronization:** MUST stay equal to
# - ``surface_annotation._TRIAGE_COHERENCE_PRIORITY`` (the publish-time
#   coherence guard), AND
# - ``cloudflare/workers/surfaceome_api/src/index.js::TRIAGE_PRIORITY``
#   (the Worker per-gene enrichment).
# The Python-side equality is enforced by
# ``tests/test_d1_env_preflight.py::test_triage_coherence_priority_in_sync_with_orchestrator``.
# JS-side equality is on visual review.
_D1_TRIAGE_PRIORITY: list[tuple[str, str]] = [
    ("mainbench_canonical_v2", "ncbi"),
    ("genome_full_sonnet_ncbi_v2", "ncbi"),
]


def _load_triage_record_from_d1(symbol: str) -> TriageRecord | None:
    """Hydrate a ``TriageRecord`` from public D1 ``triage_run_public``.

    See ``_D1_TRIAGE_PRIORITY`` for the (run_id, variant) priority
    list. Each step queries D1 once; first hit wins.

    Credential handling goes through
    :func:`accessible_surfaceome.cloud.d1_env.public_d1_config_or_warn`:
    a fresh-checkout / CI miss returns ``None`` silently, a *partial*
    credential set (the June-2026 bug shape — empty token left a
    record with ``triage_signal=unknown`` despite the triage row
    existing in D1) returns ``None`` with a loud warning, and any
    miss-or-partial state under ``ACCESSIBLE_SURFACEOME_REQUIRE_D1=1``
    raises :class:`D1AuthError` so a production sweep fails fast rather
    than accumulating silent unknowns.

    Transport / D1-query failures (timeout, 500, malformed JSON) are
    caught and logged at warning level — annotate still proceeds with
    ``triage_signal=unknown`` because the local fallback is the same
    behavior we had before this D1 hydrate existed.
    """

    from accessible_surfaceome.cloud.d1_client import D1Client
    from accessible_surfaceome.cloud.d1_env import public_d1_config_or_warn

    # ``public_d1_config_or_warn`` raises ``D1AuthError`` under REQUIRE_D1;
    # that propagates uncaught (the try below only wraps the D1 transport
    # path). Soft-skip otherwise — ``None`` cfg means CI / fresh-checkout.
    cfg = public_d1_config_or_warn(operation="triage D1 fallback", symbol=symbol)
    if cfg is None:
        return None

    try:
        with D1Client(cfg) as d1:
            for run_id, variant in _D1_TRIAGE_PRIORITY:
                rows = d1.query(
                    """
                    SELECT predicted_verdict, predicted_reason,
                           predicted_confidence, predicted_key_uncertainty,
                           verdict_reasoning, uniprot_acc,
                           model, prompt_variant, run_id, replicate
                    FROM triage_run_public
                    WHERE gene_symbol = ?
                      AND run_id = ?
                      AND prompt_variant = ?
                      AND model = 'claude-sonnet-4-6'  -- production triage model; the bench run also holds other Sonnets
                      AND predicted_verdict IS NOT NULL
                    ORDER BY replicate ASC, created_at DESC
                    LIMIT 1;
                    """,
                    [symbol, run_id, variant],
                )
                if rows:
                    # Companion query against gene_identifier_public to fill
                    # the full GeneIdentifier bundle (hgnc_id / ncbi_gene_id /
                    # ensembl_gene) — the triage_run_public row only carries
                    # uniprot_acc + gene_symbol. Failure is non-fatal; the
                    # loader falls back to empty placeholders.
                    identifier_row: dict[str, object] | None = None
                    try:
                        id_rows = d1.query(
                            """
                            SELECT hgnc_id, ncbi_gene_id, ensembl_gene
                            FROM gene_identifier_public
                            WHERE uniprot_acc = ?
                            LIMIT 1;
                            """,
                            [rows[0].get("uniprot_acc")],
                        )
                        if id_rows:
                            identifier_row = id_rows[0]
                    except Exception as exc:  # noqa: BLE001 — keep going on identifier-lookup failure
                        logger.warning(
                            "gene_identifier_public lookup for %s failed: %s; "
                            "triage record will have empty hgnc_id / ncbi_gene_id / ensembl_gene",
                            symbol,
                            exc,
                        )
                    return _triage_record_from_d1_row(
                        symbol, rows[0], identifier_row=identifier_row
                    )
    except Exception as exc:  # noqa: BLE001 — never fail annotate over a triage miss
        logger.warning(
            "triage D1 fallback for %s failed: %s; using triage_signal=unknown",
            symbol,
            exc,
        )
        return None
    return None


def _triage_record_from_d1_row(
    symbol: str,
    row: dict[str, object],
    *,
    identifier_row: dict[str, object] | None = None,
) -> TriageRecord | None:
    """Construct a ``TriageRecord`` from one ``triage_run_public`` row.

    When ``identifier_row`` is supplied (the caller paired the triage
    query with a ``gene_identifier_public`` lookup), the resulting
    ``GeneIdentifier`` carries the full bundle; otherwise the per-gene
    IDs default to empty placeholders. Either way, the synthesizer only
    reads ``verdict_reasoning`` / ``reason`` / ``confidence`` /
    ``key_uncertainty``, so a placeholder-only record still annotates
    correctly — the IDs matter for audit + downstream analytics.

    Returns ``None`` if the row can't be schema-validated (e.g. the
    D1 reason taxonomy drifted from the v1 verdict-vs-reason
    cross-check the model enforces). Logged at WARNING so drift
    becomes visible rather than silently masking the triage.

    D1's ``predicted_confidence`` and the schema's ``TriageConfidence``
    both use the same ``low|medium|high`` alphabet, so no remapping is
    needed — pass the value through and let Pydantic catch any drift.
    """

    verdict = row.get("predicted_verdict")
    reason = row.get("predicted_reason")
    conf_raw = row.get("predicted_confidence")
    reasoning = row.get("verdict_reasoning") or ""
    key_uncertainty = row.get("predicted_key_uncertainty")
    uniprot_acc = row.get("uniprot_acc") or ""

    confidence = str(conf_raw).lower() if conf_raw else "medium"

    # Identifier fields: prefer the companion gene_identifier_public row
    # when the caller passed it; fall back to empty placeholders.
    hgnc_id = ""
    ncbi_gene_id = 0
    ensembl_gene = ""
    if identifier_row is not None:
        hgnc_id = str(identifier_row.get("hgnc_id") or "")
        ncbi_raw = identifier_row.get("ncbi_gene_id")
        try:
            ncbi_gene_id = int(ncbi_raw) if ncbi_raw is not None else 0  # ty:ignore[invalid-argument-type]
        except TypeError, ValueError:
            ncbi_gene_id = 0
        ensembl_gene = str(identifier_row.get("ensembl_gene") or "")

    try:
        from accessible_surfaceome.tools._shared.models import (
            GeneIdentifier,
            TriageProvenance,
            TriageRecord,
        )

        provenance: TriageProvenance | None = None
        model_id = row.get("model")
        prompt_variant = row.get("prompt_variant")
        run_id = row.get("run_id")
        if model_id and prompt_variant and run_id:
            replicate_raw = row.get("replicate")
            replicate: int | None
            if replicate_raw is None:
                replicate = None
            else:
                try:
                    replicate = int(replicate_raw)  # ty:ignore[invalid-argument-type]
                except TypeError, ValueError:
                    replicate = None
            provenance = TriageProvenance(
                model=str(model_id),
                prompt_variant=str(prompt_variant),
                run_id=str(run_id),
                replicate=replicate,
            )

        return TriageRecord(
            gene=GeneIdentifier(
                hgnc_symbol=symbol,
                hgnc_id=hgnc_id,
                uniprot_acc=str(uniprot_acc),
                ncbi_gene_id=ncbi_gene_id,
                ensembl_gene=ensembl_gene,
            ),
            # The verdict / reason / confidence values come straight from D1
            # as strings; their *runtime* validity is what the TriageRecord
            # constructor enforces (the `_check_reason_matches_verdict`
            # model-validator + the Literal type narrowing). Static checkers
            # can't see the narrowing, so silence the literal-mismatch.
            verdict=str(verdict),  # ty:ignore[invalid-argument-type]
            verdict_reasoning=str(reasoning),
            reason=str(reason),  # ty:ignore[invalid-argument-type]
            confidence=confidence,  # ty:ignore[invalid-argument-type]
            key_uncertainty=str(key_uncertainty) if key_uncertainty else None,
            provenance=provenance,
        )
    except Exception as exc:  # noqa: BLE001
        logger.warning(
            "triage D1 row for %s failed schema validation: %s; "
            "verdict=%r reason=%r conf=%r",
            symbol,
            exc,
            verdict,
            reason,
            conf_raw,
        )
        return None


def _stub_deterministic_features(uniprot_acc: str) -> DeterministicFeatures:
    """Minimal valid ``DeterministicFeatures`` for sub-step 1.

    The DeepTMHMM / Ensembl Compara / AlphaFold DB fetchers are deferred until
    the broader v1.0.0 cutover lands. Until then we emit a schema-valid
    placeholder so the assembled record validates and downstream consumers
    (viewer, D1) can wire against the real shape. The placeholder is
    explicitly labeled in ``structure.source`` so a reader doesn't mistake
    zero-pLDDT for a real measurement.
    """
    now = datetime.now(UTC)
    canonical = IsoformTopology(
        isoform_id=f"{uniprot_acc}-1",
        uniprot_acc=uniprot_acc,
        tm_helix_count=0,
        n_terminal_orientation="extracellular",
        c_terminal_orientation="cytoplasmic",
        signal_peptide_length=0,
        ecd_length_residues=0,
        icd_length_residues=0,
        per_residue_topology="",
        tool_version=STUB_TOPOLOGY_TOOL_VERSION,
        retrieved_at=now,
    )
    structure = StructureFeatures(
        # Placeholders track LATEST_KNOWN_AFDB_VERSION (viewer/lib/
        # structure-viewer-types.ts). Mirror the d1_deterministic
        # stub so a future v6 → v7 bump only needs a grep for "v6"
        # to find all the cosmetic defaults.
        afdb_id=f"AF-{uniprot_acc}-F1-model_v6",
        afdb_version="v6",
        ecd_mean_plddt=0.0,
        ecd_disordered_fraction=0.0,
        source="AlphaFold DB (STUB — fetchers not yet built)",
        license="CC BY 4.0",
        attribution="© DeepMind / EMBL-EBI",
        citations=["10.1038/s41586-021-03819-2", "10.1093/nar/gkad1011"],
    )
    return DeterministicFeatures(
        canonical_topology=canonical,
        isoform_topologies=[],
        orthologs=Orthologs(),
        paralogs=[],
        structure=structure,
    )
