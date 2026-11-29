"""Fetch DeterministicFeatures for the v1 orchestrator from public D1.

The DeepTMHMM / Compara / Compara-ortholog-ECD sweep
(``scripts/run_topology_sweep.py``) lands the three deterministic-side
tables in D1:

* ``topology_public`` — per-isoform topology (per-residue string,
  TM/SP counts, terminal orientations) for human canonical + isoforms +
  mouse/cyno orthologs.
* ``compara_paralog`` — within-species paralog pairs with BLOSUM62
  ECD identity.
* ``compara_ortholog_ecd`` — cross-species ortholog ECD identity
  (mouse, cynomolgus).

This module reads those rows and assembles them into a
:class:`DeterministicFeatures` Pydantic model that the orchestrator can
slot directly into the ``SurfaceomeRecord`` it builds for a gene.
"""

from __future__ import annotations

import logging
import os
from typing import Any

import httpx

from accessible_surfaceome.agents.surfaceome_v1._d1_fetchers import (
    CLOSE_PARALOG_THRESHOLD as CLOSE_PARALOG_THRESHOLD,
    PARALOG_TOP_N as PARALOG_TOP_N,
    _coerce_orientation as _coerce_orientation,
    _opt_bool as _opt_bool,
    _opt_int as _opt_int,
    _parse_iso as _parse_iso,
    _placeholder_canonical_topology,
    _project_canonical_frame as _project_canonical_frame,
    _stub_structure as _stub_structure,
    fetch_canonical_sequence,
    fetch_canonical_topology,
    fetch_isoform_topologies,
    fetch_orthologs,
    fetch_paralogs,
    fetch_structure_and_external_annotations,
)
from accessible_surfaceome.tools._shared.models import (
    DeterministicFeatures,
    IsoformTopology,
    Orthologs,
    ParalogEntry,
)

logger = logging.getLogger(__name__)

# ``tool_version`` markers meaning "these numbers were NOT measured".
# Use :func:`topology_is_measured` to gate on this rather than comparing
# strings at call sites.
PLACEHOLDER_TOPOLOGY_TOOL_VERSION = "placeholder-no-d1-row"
STUB_TOPOLOGY_TOOL_VERSION = "stub-no-fetchers-v1.0.0"
UNMEASURED_TOPOLOGY_TOOL_VERSIONS = frozenset(
    {PLACEHOLDER_TOPOLOGY_TOOL_VERSION, STUB_TOPOLOGY_TOOL_VERSION}
)


def topology_is_measured(topology: Any) -> bool:
    """True when ``topology`` carries a real DeepTMHMM measurement."""
    return (
        getattr(topology, "tool_version", None) not in UNMEASURED_TOPOLOGY_TOOL_VERSIONS
    )


def _query_public(sql: str, params: list[Any]) -> list[dict[str, Any]]:
    """Single-statement query against the public D1."""
    acct = os.environ.get("CLOUDFLARE_ACCOUNT_ID", "").strip()
    token = os.environ.get("CLOUDFLARE_API_TOKEN", "").strip()
    db = os.environ.get("CLOUDFLARE_D1_SURFACEOME_PUBLIC_ID", "").strip()
    if not (acct and token and db):
        raise RuntimeError(
            "Missing CLOUDFLARE_* env vars; add them to .env "
            "(CLOUDFLARE_ACCOUNT_ID, CLOUDFLARE_API_TOKEN, "
            "CLOUDFLARE_D1_SURFACEOME_PUBLIC_ID)."
        )
    url = f"https://api.cloudflare.com/client/v4/accounts/{acct}/d1/database/{db}/query"
    resp = httpx.post(
        url,
        json={"sql": sql, "params": params},
        headers={"Authorization": f"Bearer {token}"},
        timeout=30.0,
    )
    data = resp.json()
    if not data.get("success"):
        raise RuntimeError(f"D1 error: {data}")
    result = data.get("result")
    if isinstance(result, list) and result:
        return list(result[0].get("results") or [])
    if isinstance(result, dict):
        return list(result.get("results") or [])
    return []


# ---------------------------------------------------------------------
# Version resolvers
# ---------------------------------------------------------------------


def _latest_topology_version() -> str:
    """Resolve the freshest topology_version pointer from topology_release."""
    rows = _query_public(
        "SELECT topology_version FROM topology_release ORDER BY loaded_at DESC LIMIT 1",
        [],
    )
    return rows[0]["topology_version"] if rows else ""


def _latest_topology_version_for_cohort(cohort: str) -> str:
    """Resolve the freshest topology_version that has rows for the given cohort."""
    rows = _query_public(
        "SELECT DISTINCT topology_version FROM topology_public WHERE cohort = ?",
        [cohort],
    )
    versions = {r["topology_version"] for r in rows if r.get("topology_version")}
    if not versions:
        return ""
    rel_rows = _query_public(
        "SELECT topology_version FROM topology_release ORDER BY loaded_at DESC",
        [],
    )
    for r in rel_rows:
        if r["topology_version"] in versions:
            return r["topology_version"]
    return sorted(versions)[-1]


def _latest_paralog_version() -> str:
    """Paralog version with the WIDEST actual coverage, not merely the newest."""
    counts = _query_public(
        "SELECT paralog_version AS v, "
        "COUNT(DISTINCT human_ensembl_gene) AS n "
        "FROM compara_paralog GROUP BY paralog_version",
        [],
    )
    if not counts:
        return ""
    fetched_at = {
        r["paralog_version"]: (r.get("fetched_at") or "")
        for r in _query_public(
            "SELECT paralog_version, fetched_at FROM compara_paralog_release",
            [],
        )
    }
    counts.sort(
        key=lambda r: (int(r["n"] or 0), fetched_at.get(r["v"], "")),
        reverse=True,
    )
    return counts[0]["v"]


def _latest_ortholog_ecd_version() -> str:
    """Ortholog-ECD version with the WIDEST actual coverage, not merely the newest."""
    counts = _query_public(
        "SELECT ortholog_ecd_version AS v, "
        "COUNT(DISTINCT human_ensembl_gene) AS n "
        "FROM compara_ortholog_ecd GROUP BY ortholog_ecd_version",
        [],
    )
    if not counts:
        return ""
    computed_at = {
        r["ortholog_ecd_version"]: (r.get("computed_at") or "")
        for r in _query_public(
            "SELECT ortholog_ecd_version, computed_at "
            "FROM compara_ortholog_ecd_release",
            [],
        )
    }
    counts.sort(
        key=lambda r: (int(r["n"] or 0), computed_at.get(r["v"], "")),
        reverse=True,
    )
    return counts[0]["v"]


# ---------------------------------------------------------------------
# Per-table wrappers (bind local `_query_public` for monkeypatch support)
# ---------------------------------------------------------------------


def _fetch_canonical_topology(
    uniprot_acc: str, topology_version: str
) -> IsoformTopology | None:
    return fetch_canonical_topology(
        uniprot_acc, topology_version, query_fn=_query_public
    )


def _fetch_canonical_sequence(uniprot_acc: str, topology_version: str) -> str:
    return fetch_canonical_sequence(
        uniprot_acc, topology_version, query_fn=_query_public
    )


def _fetch_isoform_topologies(
    uniprot_acc: str,
    topology_version: str,
    *,
    canonical_topology: str = "",
    canonical_sequence: str = "",
) -> list[IsoformTopology]:
    return fetch_isoform_topologies(
        uniprot_acc,
        topology_version,
        canonical_topology=canonical_topology,
        canonical_sequence=canonical_sequence,
        query_fn=_query_public,
    )


def _fetch_paralogs(
    uniprot_acc: str,
    paralog_version: str,
    *,
    topology_version: str = "",
    canonical_sequence: str = "",
) -> list[ParalogEntry]:
    return fetch_paralogs(
        uniprot_acc,
        paralog_version,
        topology_version=topology_version,
        canonical_sequence=canonical_sequence,
        query_fn=_query_public,
    )


def _fetch_orthologs(
    uniprot_acc: str,
    *,
    topology_version: str,
    ortholog_ecd_version: str,
    human_topology: str = "",
    human_sequence: str = "",
) -> Orthologs:
    return fetch_orthologs(
        uniprot_acc,
        topology_version=topology_version,
        ortholog_ecd_version=ortholog_ecd_version,
        human_topology=human_topology,
        human_sequence=human_sequence,
        query_fn=_query_public,
    )


# ---------------------------------------------------------------------
# Public entry point
# ---------------------------------------------------------------------


def fetch_deterministic_features(uniprot_acc: str) -> DeterministicFeatures:
    """Assemble the orchestrator's ``DeterministicFeatures`` from public D1.

    Always returns a schema-valid model: canonical topology (real or labeled
    placeholder), isoform topologies, orthologs, top-50 paralogs, AFDB
    structure, SURFACE-Bind summary, and Schweke homo-oligomer prediction.
    """
    canonical_topo_version = _latest_topology_version_for_cohort("human_canonical")
    isoform_topo_version = _latest_topology_version_for_cohort("human_isoforms")
    mouse_topo_version = _latest_topology_version_for_cohort("mouse_ortholog")
    paralog_version = _latest_paralog_version()
    ortholog_ecd_version = _latest_ortholog_ecd_version()

    if not canonical_topo_version:
        logger.warning(
            "no human_canonical rows in topology_public; falling back to "
            "placeholder for %s",
            uniprot_acc,
        )
    canonical = (
        _fetch_canonical_topology(uniprot_acc, canonical_topo_version)
        if canonical_topo_version
        else None
    )
    if canonical is None:
        logger.warning(
            "no canonical topology row in D1 for %s; using placeholder",
            uniprot_acc,
        )
        canonical = _placeholder_canonical_topology(
            uniprot_acc, tool_version=PLACEHOLDER_TOPOLOGY_TOOL_VERSION
        )

    canonical_sequence = (
        _fetch_canonical_sequence(uniprot_acc, canonical_topo_version)
        if canonical_topo_version
        else ""
    )
    if canonical_sequence and not canonical.sequence:
        canonical.sequence = canonical_sequence

    isoforms = (
        _fetch_isoform_topologies(
            uniprot_acc,
            isoform_topo_version,
            canonical_topology=canonical.per_residue_topology,
            canonical_sequence=canonical_sequence,
        )
        if isoform_topo_version
        else []
    )
    orthologs = (
        _fetch_orthologs(
            uniprot_acc,
            topology_version=mouse_topo_version,
            ortholog_ecd_version=ortholog_ecd_version,
            human_topology=canonical.per_residue_topology or "",
            human_sequence=canonical_sequence,
        )
        if mouse_topo_version and ortholog_ecd_version
        else Orthologs()
    )
    paralogs = (
        _fetch_paralogs(
            uniprot_acc,
            paralog_version,
            topology_version=canonical_topo_version,
            canonical_sequence=canonical_sequence,
        )
        if paralog_version
        else []
    )
    structure, surface_bind, homo_oligomerization = (
        fetch_structure_and_external_annotations(
            uniprot_acc,
            per_residue_topology=canonical.per_residue_topology or None,
        )
    )
    return DeterministicFeatures(
        canonical_topology=canonical,
        isoform_topologies=isoforms,
        orthologs=orthologs,
        paralogs=paralogs,
        paralogs_checked=bool(paralog_version),
        isoform_topologies_checked=bool(isoform_topo_version),
        structure=structure,
        surface_bind=surface_bind,
        homo_oligomerization=homo_oligomerization,
    )
