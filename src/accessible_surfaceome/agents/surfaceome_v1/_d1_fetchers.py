"""Per-table D1 fetchers and coercion helpers for ``d1_deterministic``.

Extracted from :mod:`accessible_surfaceome.agents.surfaceome_v1.d1_deterministic`.
Each fetcher accepts ``query_fn`` so callers (and monkeypatch-based tests on
``d1_deterministic._query_public``) retain full control over D1 execution.
"""

from __future__ import annotations

import logging
from collections.abc import Callable
from datetime import UTC, datetime
from typing import Any

from accessible_surfaceome.merge.canonical_frame_topology import (
    project_topology_onto_canonical_frame,
)
from accessible_surfaceome.merge.ortholog_topology_projection import (
    project_human_topology_onto_ortholog,
)
from accessible_surfaceome.tools._shared.models import (
    HomoOligomerizationFeatures,
    IsoformTopology,
    OrthologEntry,
    Orthologs,
    ParalogEntry,
    StructureFeatures,
    SurfaceBindFeatures,
    TerminalOrientation,
)

logger = logging.getLogger(__name__)

QueryFn = Callable[[str, list[Any]], list[dict[str, Any]]]

# Cap how many paralogs we materialize per gene — Compara families like
# IG / olfactory receptors have hundreds; the agent doesn't need them all
# and the rendered record would explode. Matches the per-gene cap in
# scripts/upload_paralogs_to_d1.py.
PARALOG_TOP_N = 50

# Full-length identity floor above which a paralog is "close" — it gets its
# ECD similarity (computed by scripts/compute_paralog_ecd_similarity.py) and
# its real DeepTMHMM topology threaded on so the viewer can render a full
# topology row, like the ortholog rows.
CLOSE_PARALOG_THRESHOLD = 80.0


def _opt_bool(v: Any) -> bool | None:
    return None if v is None else bool(int(v))


def _opt_int(v: Any) -> int | None:
    return None if v is None else int(v)


def _parse_iso(s: str | None) -> datetime:
    """Parse a SQLite-stored ISO-8601 timestamp; falls back to now()."""
    if not s:
        return datetime.now(UTC)
    s = s.replace("Z", "+00:00")
    try:
        return datetime.fromisoformat(s)
    except ValueError:
        return datetime.now(UTC)


def _coerce_orientation(s: str | None) -> TerminalOrientation:
    """Map DB orientation strings onto the TerminalOrientation Literal.

    The schema only allows ``extracellular`` / ``cytoplasmic``. Map
    ``indeterminate`` + NULL to ``cytoplasmic`` (the conservative default for
    soluble / non-membrane proteins).
    """
    if s == "extracellular":
        return "extracellular"
    return "cytoplasmic"


def _project_canonical_frame(
    *,
    canonical_sequence: str,
    variant_sequence: str | None,
    variant_topology: str | None,
) -> str | None:
    """Thin wrapper: project a variant's topology onto the canonical axis."""
    if not canonical_sequence or not variant_sequence or not variant_topology:
        return None
    return project_topology_onto_canonical_frame(
        canonical_sequence=canonical_sequence,
        variant_sequence=variant_sequence,
        variant_topology=variant_topology,
    )


def _stub_structure(uniprot_acc: str) -> StructureFeatures:
    """AlphaFold DB pLDDT extraction placeholder with labeled source."""
    return StructureFeatures(
        afdb_id=f"AF-{uniprot_acc}-F1-model_v6",
        afdb_version="v6",
        ecd_mean_plddt=0.0,
        ecd_disordered_fraction=0.0,
        source="AlphaFold DB (placeholder — pLDDT fetcher not yet wired)",
        license="CC BY 4.0",
        attribution="© DeepMind / EMBL-EBI",
        citations=["10.1038/s41586-021-03819-2", "10.1093/nar/gkad1011"],
    )


def _placeholder_canonical_topology(
    uniprot_acc: str, *, tool_version: str
) -> IsoformTopology:
    """Schema-valid placeholder when no ``human_canonical`` row exists in D1."""
    return IsoformTopology(
        isoform_id=f"{uniprot_acc}-1",
        uniprot_acc=uniprot_acc,
        tm_helix_count=0,
        n_terminal_orientation="cytoplasmic",
        c_terminal_orientation="cytoplasmic",
        signal_peptide_length=0,
        ecd_length_residues=0,
        icd_length_residues=0,
        per_residue_topology="",
        tool_version=tool_version,
        retrieved_at=datetime.now(UTC),
    )


def fetch_canonical_topology(
    uniprot_acc: str, topology_version: str, *, query_fn: QueryFn
) -> IsoformTopology | None:
    """The single ``human_canonical`` row for this UniProt acc."""
    rows = query_fn(
        "SELECT uniprot_acc_full, isoform_id, tm_helix_count, "
        "n_terminal_orientation, c_terminal_orientation, "
        "signal_peptide_length, ecd_length_residues, icd_length_residues, "
        "per_residue_topology, tool_version, retrieved_at, "
        "predicted_surface_membrane, predicted_secreted, beta_strand_count, protein_length "
        "FROM topology_public "
        "WHERE uniprot_acc = ? AND cohort = 'human_canonical' "
        "  AND topology_version = ? "
        "LIMIT 1",
        [uniprot_acc, topology_version],
    )
    if not rows:
        return None
    r = rows[0]
    return IsoformTopology(
        isoform_id=r.get("isoform_id") or f"{uniprot_acc}-1",
        uniprot_acc=r["uniprot_acc_full"] or uniprot_acc,
        tm_helix_count=int(r["tm_helix_count"] or 0),
        n_terminal_orientation=_coerce_orientation(r["n_terminal_orientation"]),
        c_terminal_orientation=_coerce_orientation(r["c_terminal_orientation"]),
        signal_peptide_length=int(r["signal_peptide_length"] or 0),
        ecd_length_residues=int(r["ecd_length_residues"] or 0),
        icd_length_residues=int(r["icd_length_residues"] or 0),
        per_residue_topology=r["per_residue_topology"] or "",
        tool_version=r["tool_version"] or "deeptmhmm-1.0.24",
        retrieved_at=_parse_iso(r["retrieved_at"]),
        predicted_surface_membrane=_opt_bool(r.get("predicted_surface_membrane")),
        predicted_secreted=_opt_bool(r.get("predicted_secreted")),
        beta_strand_count=_opt_int(r.get("beta_strand_count")),
        protein_length=_opt_int(r.get("protein_length")),
    )


def fetch_canonical_sequence(
    uniprot_acc: str, topology_version: str, *, query_fn: QueryFn
) -> str:
    """The human canonical row's input FASTA sequence."""
    rows = query_fn(
        "SELECT sequence FROM topology_public "
        "WHERE uniprot_acc = ? AND cohort = 'human_canonical' "
        "  AND topology_version = ? LIMIT 1",
        [uniprot_acc, topology_version],
    )
    return (rows[0].get("sequence") or "") if rows else ""


def fetch_isoform_topologies(
    uniprot_acc: str,
    topology_version: str,
    *,
    canonical_topology: str = "",
    canonical_sequence: str = "",
    query_fn: QueryFn,
) -> list[IsoformTopology]:
    """Non-canonical isoform topology rows (cohort = ``human_isoforms``)."""
    rows = query_fn(
        "SELECT uniprot_acc_full, isoform_id, tm_helix_count, "
        "n_terminal_orientation, c_terminal_orientation, "
        "signal_peptide_length, ecd_length_residues, icd_length_residues, "
        "per_residue_topology, sequence, tool_version, retrieved_at "
        "FROM topology_public "
        "WHERE uniprot_acc = ? AND cohort = 'human_isoforms' "
        "  AND topology_version = ? "
        "ORDER BY uniprot_acc_full ASC",
        [uniprot_acc, topology_version],
    )
    out: list[IsoformTopology] = []
    for r in rows:
        iso_topo = r["per_residue_topology"] or ""
        iso_seq = r.get("sequence") or ""
        full_pct: float | None = None
        ecd_pct: float | None = None
        ecd_sim: float | None = None
        if canonical_sequence and iso_seq:
            from accessible_surfaceome.merge.isoform_identity import (
                compute_isoform_identity,
            )

            ident = compute_isoform_identity(
                canonical_topology=canonical_topology,
                canonical_sequence=canonical_sequence,
                isoform_topology=iso_topo,
                isoform_sequence=iso_seq,
            )
            full_pct = ident.full_length_pct_identity
            ecd_pct = ident.ecd_pct_identity
            ecd_sim = ident.ecd_pct_similarity
        canon_frame = _project_canonical_frame(
            canonical_sequence=canonical_sequence,
            variant_sequence=iso_seq,
            variant_topology=iso_topo,
        )
        out.append(
            IsoformTopology(
                isoform_id=r.get("isoform_id") or r["uniprot_acc_full"],
                uniprot_acc=r["uniprot_acc_full"] or uniprot_acc,
                tm_helix_count=int(r["tm_helix_count"] or 0),
                n_terminal_orientation=_coerce_orientation(r["n_terminal_orientation"]),
                c_terminal_orientation=_coerce_orientation(r["c_terminal_orientation"]),
                signal_peptide_length=int(r["signal_peptide_length"] or 0),
                ecd_length_residues=int(r["ecd_length_residues"] or 0),
                icd_length_residues=int(r["icd_length_residues"] or 0),
                per_residue_topology=iso_topo,
                tool_version=r["tool_version"] or "deeptmhmm-1.0.24",
                retrieved_at=_parse_iso(r["retrieved_at"]),
                full_length_pct_identity_to_canonical=full_pct,
                ecd_pct_identity_to_canonical=ecd_pct,
                ecd_pct_similarity_to_canonical=ecd_sim,
                sequence=iso_seq or None,
                per_residue_topology_canonical_frame=canon_frame,
            )
        )
    return out


def fetch_paralogs(
    uniprot_acc: str,
    paralog_version: str,
    *,
    topology_version: str = "",
    canonical_sequence: str = "",
    query_fn: QueryFn,
) -> list[ParalogEntry]:
    """Top-N paralogs by ECD identity. NULLs sort last via ``rank_by_ecd_identity``."""
    rows = query_fn(
        "SELECT cp.paralog_gene_symbol, cp.paralog_uniprot_acc, cp.ecd_pct_identity, "
        "cp.ecd_pct_similarity, cp.biomart_percent_identity, cp.family_id, "
        "cp.compara_version, cp.rank_by_ecd_identity, "
        "tp.per_residue_topology, tp.deeptmhmm_label, tp.tm_helix_count, "
        "tp.ecd_length_residues, tp.icd_length_residues, "
        "tp.n_terminal_orientation, tp.c_terminal_orientation, "
        "tp.signal_peptide_length, tp.sequence "
        "FROM compara_paralog cp "
        "LEFT JOIN topology_public tp "
        "  ON tp.uniprot_acc = cp.paralog_uniprot_acc "
        "  AND tp.cohort = 'human_canonical' AND tp.topology_version = ? "
        "WHERE cp.human_uniprot_acc = ? AND cp.paralog_version = ? "
        "  AND cp.paralog_gene_symbol IS NOT NULL "
        "  AND cp.paralog_uniprot_acc IS NOT NULL "
        "ORDER BY cp.rank_by_ecd_identity ASC NULLS LAST LIMIT ?",
        [topology_version, uniprot_acc, paralog_version, PARALOG_TOP_N],
    )
    out: list[ParalogEntry] = []
    for r in rows:
        try:
            ecd_raw = r.get("ecd_pct_identity")
            ecd_id = float(ecd_raw) if ecd_raw is not None else None
            full_raw = r.get("biomart_percent_identity")
            full_id = float(full_raw) if full_raw is not None else None
            is_close = full_id is not None and full_id >= CLOSE_PARALOG_THRESHOLD
            topo = tmc = ecdl = seq = None
            canon_frame: str | None = None
            if is_close:
                topo = r.get("per_residue_topology") or None
                if topo:
                    seq = r.get("sequence") or None
                    tmc = (
                        int(r["tm_helix_count"])
                        if r.get("tm_helix_count") is not None
                        else None
                    )
                    ecdl = (
                        int(r["ecd_length_residues"])
                        if r.get("ecd_length_residues") is not None
                        else None
                    )
                    canon_frame = _project_canonical_frame(
                        canonical_sequence=canonical_sequence,
                        variant_sequence=seq,
                        variant_topology=topo,
                    )
            out.append(
                ParalogEntry(
                    paralog_symbol=r["paralog_gene_symbol"],
                    paralog_uniprot_acc=r["paralog_uniprot_acc"],
                    ecd_pct_identity=ecd_id,
                    full_length_pct_identity=full_id,
                    family_id=r.get("family_id") or "",
                    compara_version=r.get("compara_version") or "",
                    per_residue_topology=topo,
                    tm_helix_count=tmc,
                    ecd_length_residues=ecdl,
                    sequence=seq,
                    per_residue_topology_canonical_frame=canon_frame,
                )
            )
        except (TypeError, ValueError) as exc:
            logger.warning(
                "skipping malformed paralog row for %s: %s (%s)",
                uniprot_acc,
                r,
                exc,
            )
    return out


def fetch_orthologs(
    uniprot_acc: str,
    *,
    topology_version: str,
    ortholog_ecd_version: str,
    human_topology: str = "",
    human_sequence: str = "",
    query_fn: QueryFn,
) -> Orthologs:
    """Mouse + cyno ortholog entries with optional human topology projection."""
    rows = query_fn(
        "SELECT eo.species, eo.ortholog_uniprot_acc, eo.ortholog_ensembl_gene, "
        "eo.ortholog_gene_symbol, eo.ecd_pct_identity, "
        "co.percent_identity AS full_length_pct_identity, "
        "tp.tm_helix_count, tp.ecd_length_residues, "
        "tp.per_residue_topology, tp.deeptmhmm_label, "
        "tp.sequence AS ortholog_sequence, "
        "eo.compara_release "
        "FROM compara_ortholog_ecd eo "
        "LEFT JOIN topology_public tp "
        "  ON tp.uniprot_acc = eo.ortholog_uniprot_acc "
        "  AND tp.topology_version = ? "
        "  AND ( "
        "    (eo.species = 'mouse' AND tp.cohort = 'mouse_ortholog') OR "
        "    (eo.species IN ('cynomolgus','cyno') AND tp.cohort = 'cyno_ortholog') "
        "  ) "
        "LEFT JOIN compara_ortholog co "
        "  ON co.release_version = eo.compara_release "
        "  AND co.human_ensembl_gene = eo.human_ensembl_gene "
        "  AND co.species = eo.species "
        "  AND co.ortholog_ensembl_gene = eo.ortholog_ensembl_gene "
        "WHERE eo.human_uniprot_acc = ? "
        "  AND eo.ortholog_ecd_version = ? "
        "ORDER BY eo.species ASC",
        [topology_version, uniprot_acc, ortholog_ecd_version],
    )
    mouse: list[OrthologEntry] = []
    cyno: list[OrthologEntry] = []
    for r in rows:
        species = (r.get("species") or "").lower()
        ecd_raw = r.get("ecd_pct_identity")
        full_raw = r.get("full_length_pct_identity")
        per_res = r.get("per_residue_topology")
        label = r.get("deeptmhmm_label")
        ortholog_seq = r.get("ortholog_sequence")
        try:
            ecd_pct = float(ecd_raw) if ecd_raw is not None else None
            full_pct = float(full_raw) if full_raw is not None else None
            topo: str | None = str(per_res) if per_res is not None else None
            tm_count = int(r.get("tm_helix_count") or 0)
            ecd_len = int(r.get("ecd_length_residues") or 0)
            proj_source: str | None = None
            tm_absent = False
            n_absent = 0
            if human_topology and human_sequence and ortholog_seq:
                projected = project_human_topology_onto_ortholog(
                    human_topology=human_topology,
                    human_sequence=human_sequence,
                    ortholog_sequence=str(ortholog_seq),
                )
                if projected is not None:
                    topo = projected.per_residue_topology
                    tm_count = projected.tm_helix_count
                    ecd_len = projected.ecd_length_residues
                    tm_absent = projected.tm_absent_from_model
                    n_absent = projected.n_tm_regions_absent
                    proj_source = projected.source
            canon_frame = _project_canonical_frame(
                canonical_sequence=human_sequence,
                variant_sequence=str(ortholog_seq) if ortholog_seq else None,
                variant_topology=topo,
            )
            entry = OrthologEntry(
                is_canonical=True,
                isoform_id=r.get("ortholog_uniprot_acc") or "",
                ensembl_id=r.get("ortholog_ensembl_gene") or "",
                ortholog_uniprot_acc=r.get("ortholog_uniprot_acc") or "",
                ortholog_symbol=r.get("ortholog_gene_symbol") or "",
                type="one2one",
                ecd_pct_identity_to_human_canonical=ecd_pct,
                ecd_pct_similarity_to_human_canonical=ecd_pct,
                full_length_pct_identity_to_human_canonical=full_pct,
                ecd_length_residues=ecd_len,
                tm_helix_count=tm_count,
                compara_version=r.get("compara_release") or "",
                retrieved_at=datetime.now(UTC),
                per_residue_topology=topo,
                deeptmhmm_label=str(label) if label is not None else None,
                topology_projection_source=proj_source,
                tm_absent_from_model=tm_absent,
                n_tm_regions_absent=n_absent,
                sequence=str(ortholog_seq) if ortholog_seq else None,
                per_residue_topology_canonical_frame=canon_frame,
            )
        except (TypeError, ValueError) as exc:
            logger.warning(
                "skipping malformed ortholog row for %s: %s (%s)",
                uniprot_acc,
                r,
                exc,
            )
            continue
        if species == "mouse":
            mouse.append(entry)
        elif species in ("cynomolgus", "cyno"):
            cyno.append(entry)
    return Orthologs(mouse=mouse, cynomolgus=cyno, checked=True)


def fetch_structure_and_external_annotations(
    uniprot_acc: str, *, per_residue_topology: str | None
) -> tuple[StructureFeatures, SurfaceBindFeatures, HomoOligomerizationFeatures]:
    """Fetch AFDB pLDDT/model URLs, SURFACE-Bind summary, and Schweke homomer."""
    from accessible_surfaceome.tools.afdb_plddt import (
        fetch_afdb_plddt,
        read_afdb_model_links,
    )
    from accessible_surfaceome.tools.schweke_homomer import lookup as lookup_schweke
    from accessible_surfaceome.tools.surface_bind import lookup as lookup_surface_bind

    structure = fetch_afdb_plddt(
        uniprot_acc,
        per_residue_topology=per_residue_topology,
    )
    links = read_afdb_model_links(uniprot_acc)
    structure.model_cif_url = links["model_cif_url"]
    structure.model_pdb_url = links["model_pdb_url"]
    structure.model_pae_url = links["model_pae_url"]
    surface_bind = lookup_surface_bind(uniprot_acc)
    homo_oligomerization = lookup_schweke(uniprot_acc)
    return structure, surface_bind, homo_oligomerization
