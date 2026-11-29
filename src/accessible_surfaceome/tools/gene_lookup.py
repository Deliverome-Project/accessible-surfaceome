"""``gene_lookup`` — identifier resolution, DB-vote panel, UniProt summary,
candidate-universe miss diagnosis. Four modes, one tool, called by the agent
through the Managed Agents custom-tool protocol.

Progressive-disclosure discipline:

* The four modes are themselves a disclosure ladder. ``resolve`` (~300 tok)
  anchors identifiers; ``db_panel`` (~400 tok) gives the M1 verdict;
  ``uniprot_summary`` (~500 tok) gives the canonical biology; ``miss_diagnosis``
  (~400 tok) is only useful when a control gene was *missed*. The agent picks
  the next rung; we never collapse them into a single "give me everything" call.
* Within each mode, return compact-by-default. Lists are capped, prose is
  truncated. The agent re-calls a narrower mode (or, for full text, escalates
  to ``gene_literature.fetch_fulltext``) when it needs more.
* Caches (UniProt, HGNC, NCBI) are aggressive so escalation is cheap.

See ``docs/tools-design.md`` for the protocol and ``docs/plans/2026-04-16-
surface-proteome-annotation.md`` for the surrounding annotation pipeline.
"""

from __future__ import annotations

from typing import Literal

from accessible_surfaceome.paths import DATA_PROCESSED_DIR as DATA_PROCESSED_DIR

from ._gene_lookup_panel import (
    _DB_SOURCES as _DB_SOURCES,
)
from ._gene_lookup_panel import (
    _MISS_RULE_EXPLANATIONS as _MISS_RULE_EXPLANATIONS,
)
from ._gene_lookup_panel import (
    _PATENT_HANDLES_CACHE as _PATENT_HANDLES_CACHE,
)
from ._gene_lookup_panel import (
    _PATENT_NUMBER_RE as _PATENT_NUMBER_RE,
)
from ._gene_lookup_panel import (
    _candidate_universe_path as _candidate_universe_path,
)
from ._gene_lookup_panel import (
    _controls_panel_path as _controls_panel_path,
)
from ._gene_lookup_panel import (
    _load_patent_handles as _load_patent_handles,
)
from ._gene_lookup_panel import (
    _load_universe_row as _load_universe_row,
)
from ._gene_lookup_panel import (
    _patent_handle_records as _patent_handle_records,
)
from ._gene_lookup_panel import (
    _str_or_empty as _str_or_empty,
)
from ._gene_lookup_panel import (
    _zero_support_path as _zero_support_path,
)
from ._gene_lookup_panel import (
    db_panel as db_panel,
)
from ._gene_lookup_panel import (
    miss_diagnosis as miss_diagnosis,
)
from ._gene_lookup_resolve import (
    _HGNC_UNIPROT_PIN as _HGNC_UNIPROT_PIN,
)
from ._gene_lookup_resolve import (
    _alias_collision_risk as _alias_collision_risk,
)
from ._gene_lookup_resolve import (
    _bundle_from_entry as _bundle_from_entry,
)
from ._gene_lookup_resolve import (
    _ensure_acc as _ensure_acc,
)
from ._gene_lookup_resolve import (
    _hgnc_record as _hgnc_record,
)
from ._gene_lookup_resolve import (
    _hgnc_record_by_id as _hgnc_record_by_id,
)
from ._gene_lookup_resolve import (
    _merge_aliases as _merge_aliases,
)
from ._gene_lookup_resolve import (
    _ncbi_gene_summary as _ncbi_gene_summary,
)
from ._gene_lookup_resolve import (
    _parse_ncbi_aliases as _parse_ncbi_aliases,
)
from ._gene_lookup_resolve import (
    _pick_canonical_uniprot as _pick_canonical_uniprot,
)
from ._gene_lookup_resolve import (
    resolve as resolve,
)
from ._gene_lookup_resolve import (
    resolve_by_hgnc_id as resolve_by_hgnc_id,
)
from ._gene_lookup_uniprot import (
    _FUNCTION_TEXT_CHARS as _FUNCTION_TEXT_CHARS,
)
from ._gene_lookup_uniprot import (
    _KEEP_XREF_DBS as _KEEP_XREF_DBS,
)
from ._gene_lookup_uniprot import (
    _MAX_CROSS_REFERENCES as _MAX_CROSS_REFERENCES,
)
from ._gene_lookup_uniprot import (
    _MAX_ISOFORMS as _MAX_ISOFORMS,
)
from ._gene_lookup_uniprot import (
    _MAX_PTMS as _MAX_PTMS,
)
from ._gene_lookup_uniprot import (
    _MAX_SUBCELLULAR_LOCATIONS as _MAX_SUBCELLULAR_LOCATIONS,
)
from ._gene_lookup_uniprot import (
    _MAX_TOP_PUBLICATIONS as _MAX_TOP_PUBLICATIONS,
)
from ._gene_lookup_uniprot import (
    _MAX_TOPOLOGY_FEATURES as _MAX_TOPOLOGY_FEATURES,
)
from ._gene_lookup_uniprot import (
    _NCBI_SUMMARY_CHARS as _NCBI_SUMMARY_CHARS,
)
from ._gene_lookup_uniprot import (
    _SIMILARITY_PREFIX_RE as _SIMILARITY_PREFIX_RE,
)
from ._gene_lookup_uniprot import (
    _TISSUE_TEXT_CHARS as _TISSUE_TEXT_CHARS,
)
from ._gene_lookup_uniprot import (
    _TOPOLOGY_FEATURE_TYPES as _TOPOLOGY_FEATURE_TYPES,
)
from ._gene_lookup_uniprot import (
    _TTL as _TTL,
)
from ._gene_lookup_uniprot import (
    _UNIPROT_ACC_RE as _UNIPROT_ACC_RE,
)
from ._gene_lookup_uniprot import (
    _TopologyKind as _TopologyKind,
)
from ._gene_lookup_uniprot import (
    _XrefKind as _XrefKind,
)
from ._gene_lookup_uniprot import (
    _distill_uniprot_entry as _distill_uniprot_entry,
)
from ._gene_lookup_uniprot import (
    _ensembl_canonical_protein as _ensembl_canonical_protein,
)
from ._gene_lookup_uniprot import (
    _entry_isoform_count as _entry_isoform_count,
)
from ._gene_lookup_uniprot import (
    _entry_primary_symbol as _entry_primary_symbol,
)
from ._gene_lookup_uniprot import (
    _entry_status as _entry_status,
)
from ._gene_lookup_uniprot import (
    _extract_cross_references as _extract_cross_references,
)
from ._gene_lookup_uniprot import (
    _extract_isoforms as _extract_isoforms,
)
from ._gene_lookup_uniprot import (
    _extract_ptms as _extract_ptms,
)
from ._gene_lookup_uniprot import (
    _extract_publications as _extract_publications,
)
from ._gene_lookup_uniprot import (
    _extract_subcellular_locations as _extract_subcellular_locations,
)
from ._gene_lookup_uniprot import (
    _extract_topology_features as _extract_topology_features,
)
from ._gene_lookup_uniprot import (
    _first_comment_text as _first_comment_text,
)
from ._gene_lookup_uniprot import (
    _index_xrefs as _index_xrefs,
)
from ._gene_lookup_uniprot import (
    _truncate as _truncate,
)
from ._gene_lookup_uniprot import (
    _truthy_flag as _truthy_flag,
)
from ._gene_lookup_uniprot import (
    _uniprot_entry as _uniprot_entry,
)
from ._gene_lookup_uniprot import (
    _uniprot_family as _uniprot_family,
)
from ._gene_lookup_uniprot import (
    _uniprot_search_by_symbol as _uniprot_search_by_symbol,
)
from ._gene_lookup_uniprot import (
    looks_like_uniprot_acc as looks_like_uniprot_acc,
)
from ._gene_lookup_uniprot import (
    uniprot_summary as uniprot_summary,
)
from ._shared.http import CachedHTTP, open_default_client
from ._shared.models import (
    AliasCollisionRisk as AliasCollisionRisk,
)
from ._shared.models import (
    CrossReference as CrossReference,
)
from ._shared.models import (
    DBVotePanel as DBVotePanel,
)
from ._shared.models import (
    IdentifierBundle as IdentifierBundle,
)
from ._shared.models import (
    IsoformRecord as IsoformRecord,
)
from ._shared.models import (
    MissDiagnosis as MissDiagnosis,
)
from ._shared.models import (
    PTMRecord as PTMRecord,
)
from ._shared.models import (
    PublicationStub as PublicationStub,
)
from ._shared.models import (
    SourceName as SourceName,
)
from ._shared.models import (
    SourceRuleResult as SourceRuleResult,
)
from ._shared.models import (
    SourceVote as SourceVote,
)
from ._shared.models import (
    SubcellularLocation as SubcellularLocation,
)
from ._shared.models import (
    SubcellularReliability as SubcellularReliability,
)
from ._shared.models import (
    TopologyFeature as TopologyFeature,
)
from ._shared.models import (
    UniProtStatus as UniProtStatus,
)
from ._shared.models import (
    UniProtSummary as UniProtSummary,
)

Mode = Literal["resolve", "db_panel", "uniprot_summary", "miss_diagnosis"]


# ---------------------------------------------------------------------------
# Public entry: dispatches by mode. Used by the orchestrator's tool registry.
# ---------------------------------------------------------------------------


def gene_lookup(
    *,
    mode: Mode,
    symbol_or_acc: str,
    http: CachedHTTP | None = None,
) -> IdentifierBundle | DBVotePanel | UniProtSummary | MissDiagnosis:
    """Single-entry dispatcher mirroring the registered tool schema.

    Construction of ``CachedHTTP`` is hidden by default for one-off scripts.
    Long-lived processes (orchestrator, batch jobs) should pass an explicit
    client so cache + connection pool are reused across calls.
    """

    own_client = http is None
    client = http or open_default_client()
    try:
        if mode == "resolve":
            return resolve(symbol_or_acc, http=client)
        # Tools-design.md says the agent should call ``resolve`` first to get the
        # acc, but accepting either keeps the tool robust to off-script use and
        # the cache means the implicit resolve is free on the second call.
        acc = _ensure_acc(symbol_or_acc, http=client)
        if mode == "db_panel":
            return db_panel(acc, http=client)
        if mode == "uniprot_summary":
            return uniprot_summary(acc, http=client)
        if mode == "miss_diagnosis":
            return miss_diagnosis(acc, http=client)
        raise ValueError(f"unknown mode: {mode!r}")
    finally:
        if own_client:
            client.close()


# ---------------------------------------------------------------------------
# SubcellularReliability is referenced through the model's Literal; importing it
# here keeps it in module scope for downstream type-checking and re-export.
# ---------------------------------------------------------------------------

__all__ = [
    "Mode",
    "gene_lookup",
    "resolve",
    "db_panel",
    "uniprot_summary",
    "miss_diagnosis",
    "looks_like_uniprot_acc",
    "SubcellularReliability",
]
