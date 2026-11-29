"""Gene-context resolution helpers for plan-trim-select.

Extracted from :mod:`accessible_surfaceome.agents.plan_trim_select.runner`.
Injectable lookup functions allow tests patching ``plan_trim_select.runner``
to intercept every resolution step.
"""

from __future__ import annotations

import logging
from collections.abc import Callable
from typing import Any

from accessible_surfaceome.agents.plan_trim_select._runner_types import (
    GeneContext,
    _summarize_deterministic_for_planner,
    _summarize_triage_for_planner,
)
from accessible_surfaceome.tools._shared.http import CachedHTTP
from accessible_surfaceome.tools._shared.retraction_watch import RetractionIndex
from accessible_surfaceome.tools.gene_lookup import looks_like_uniprot_acc

logger = logging.getLogger(__name__)


def _hgnc_id_for_symbol(symbol: str) -> str | None:
    """Look up the HGNC ID for a gene symbol from D1 ``gene_identifier``."""
    from accessible_surfaceome.cloud.d1_client import D1Client, D1Error

    try:
        d1 = D1Client()
    except D1Error:
        raise LookupError(
            f"cannot resolve symbol {symbol!r} without D1 credentials. "
            "Either set CLOUDFLARE_ACCOUNT_ID + CLOUDFLARE_API_TOKEN + "
            "CLOUDFLARE_D1_SURFACEOME_AGENTS_ID, or pass a UniProt "
            "accession (e.g. Q9UBP8) / HGNC ID (e.g. HGNC:4526) directly."
        ) from None
    rows = d1.query(
        "SELECT hgnc_id FROM gene_identifier "
        "WHERE hgnc_symbol = ? OR cohort_symbol = ? LIMIT 1;",
        [symbol, symbol],
    )
    if not rows:
        return None
    return rows[0]["hgnc_id"]


def build_gene_context(
    gene: str,
    *,
    http: CachedHTTP,
    retraction_index: RetractionIndex,
    hgnc_id_for_symbol_fn: Callable[[str], str | None],
    resolve_by_hgnc_id_fn: Callable[..., Any],
    resolve_fn: Callable[..., Any],
    uniprot_summary_fn: Callable[..., Any],
    db_panel_fn: Callable[..., Any],
) -> GeneContext:
    """Resolve gene + pull UniProt + DB-vote + deterministic + triage context."""
    _ = retraction_index
    raw = gene.strip()
    if raw.upper().startswith("HGNC:"):
        bundle = resolve_by_hgnc_id_fn(raw, http=http)
    else:
        from accessible_surfaceome.cloud.d1_client import D1Error

        try:
            hgnc_id = hgnc_id_for_symbol_fn(raw)
        except LookupError, D1Error:
            if not looks_like_uniprot_acc(raw):
                raise
            hgnc_id = None
        if hgnc_id is not None:
            bundle = resolve_by_hgnc_id_fn(hgnc_id, http=http)
        elif looks_like_uniprot_acc(raw):
            bundle = resolve_fn(symbol_or_acc=raw, http=http)
        else:
            raise LookupError(
                f"unknown gene symbol {raw!r}: not found in D1 "
                "gene_identifier.hgnc_symbol or cohort_symbol. If this is "
                "a recently-added gene, rerun "
                "scripts/build_gene_identifier_table.py to refresh the "
                "cache; if it's a typo or non-human gene, pass a UniProt "
                "accession or HGNC ID directly."
            )
    if not bundle.uniprot_acc:
        raise LookupError(f"could not resolve {gene} to a UniProt accession")

    uniprot = uniprot_summary_fn(uniprot_acc=bundle.uniprot_acc, http=http)
    db = db_panel_fn(uniprot_acc=bundle.uniprot_acc, http=http)

    deterministic_summary: str | None
    n_tmh: int | None = None
    ecd_aa: int | None = None
    try:
        from accessible_surfaceome.agents.surfaceome_v1.d1_deterministic import (
            fetch_deterministic_features,
        )

        features = fetch_deterministic_features(bundle.uniprot_acc)
        deterministic_summary = _summarize_deterministic_for_planner(features)
        canon = features.canonical_topology
        if canon.tool_version != "placeholder-no-d1-row":
            n_tmh = canon.tm_helix_count
            ecd_aa = canon.ecd_length_residues
    except Exception as exc:  # noqa: BLE001
        logger.warning(
            "deterministic-features D1 fetch failed for %s (%s); "
            "planner will run without the deterministic block",
            bundle.uniprot_acc,
            exc,
        )
        deterministic_summary = None

    triage_summary: str | None
    try:
        from accessible_surfaceome.agents.surfaceome_v1.orchestrator import (
            _load_triage_record,
        )

        triage_record = _load_triage_record(bundle.hgnc_symbol)
        triage_summary = (
            _summarize_triage_for_planner(triage_record)
            if triage_record is not None
            else None
        )
    except Exception as exc:  # noqa: BLE001
        logger.warning(
            "triage record load failed for %s (%s); "
            "planner will run without the triage prior",
            bundle.hgnc_symbol,
            exc,
        )
        triage_summary = None

    return GeneContext(
        gene=gene,
        bundle=bundle,
        uniprot_summary_json=uniprot.model_dump_json(indent=2),
        db_panel_json=db.model_dump_json(indent=2),
        deterministic_summary_json=deterministic_summary,
        triage_summary_json=triage_summary,
        n_tmh=n_tmh,
        ecd_aa=ecd_aa,
    )
