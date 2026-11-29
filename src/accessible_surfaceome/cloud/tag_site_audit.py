"""Apply the tag-site literature audit to ``tag_site_public`` rows (pure logic).

Background. Rows with ``provenance = 'literature_retrieved'`` and
``site_kind = 'internal'`` were written by an LLM literature agent (prompt
1.4.0) and served unchecked. Every one of the 176 such rows used to train the
S5E13 tag-site ranker was audited by hand against its cited paper
(deliverome-analysis PR 236, ``scratch/becca/tag-site-corpus-audit/audit.tsv``).
This module turns that audit TSV plus a snapshot of the rows as served into
the corrected rows and the list of rows to withdraw. It is deliberately pure:
no D1, no network. ``scripts/cloud/apply_tag_site_audit.py`` does the I/O.

Per-verdict rule
----------------
``confirmed_exact``
    Residue unchanged. Only ``validation_level`` may change (below). A region
    row (``insert_after_residue`` NULL) whose paper the audit could read down
    to a junction gains that residue (``corrected_residue``), with flanks,
    label and topology state derived as for a shift.
``confirmed_shifted``
    ``insert_after_residue`` becomes ``corrected_residue``;
    ``residue_before`` / ``residue_after`` / ``residue_label`` are recomputed
    from the human canonical sequence; ``position_frame`` records the frame
    the paper numbered in (``ortholog:mouse``, ``mature``, ``isoform:...``).
``region_only``
    The paper names a loop or domain, not a junction. ``insert_after_residue``
    becomes NULL, ``residue_label`` names the region (the shape the existing
    ``*-internal-None-lit`` rows already have), ``residue_range`` carries the
    candidate junction span when the audit could narrow it to one.
``not_supported`` / ``wrong_species_numbering`` / ``terminal_misfiled``
    Withdrawn from the served set. The table keys on ``(uniprot_acc, site_id)``
    with no version axis, so withdrawal is a DELETE; the pre-change rows are
    kept beside the corrected ones (committed snapshot + dated S3 export).

Validation level. ``surface_shown`` / ``function_shown`` are what the paper
actually reports (``yes`` / ``no`` / ``not_reported``); anything but ``yes``
means the paper lacks the assay, and the level is lowered to what it does
support: a surface claim without a surface assay drops, a function claim
without a function assay drops, and a row left with neither becomes
``detected_only``. Levels the audit does not grade (``not_measured``,
``detected_only``) are untouched.

``site_id`` is kept on every surviving row, including shifted ones, so the
audit TSV, the ranker's training set and the served table stay joinable on
one key. The rationale prefix records the original residue.
"""

from __future__ import annotations

from typing import Any

from accessible_surfaceome.cloud._tag_site_audit_data import (
    AUDIT_REF as AUDIT_REF,
    COLUMNS as COLUMNS,
    DROP_VERDICTS as DROP_VERDICTS,
    KEEP_VERDICTS as KEEP_VERDICTS,
    REGION_LABELS as REGION_LABELS,
    Correction as Correction,
    _audit_note as _audit_note,
    _frame as _frame,
    _range_label as _range_label,
    _shown as _shown,
    flanks as flanks,
    lowered_validation_level as lowered_validation_level,
    read_audit as read_audit,
    read_tsv as read_tsv,
)
from accessible_surfaceome.cloud._tag_site_audit_mint import (
    _mint_added as _mint_added,
    dump_rows as dump_rows,
    summarize as summarize,
)


def _apply_shifted_or_pinned(
    row: dict[str, Any],
    a: dict[str, str],
    src: dict[str, Any],
    *,
    sid: str,
    orig_i: int | None,
    gains_residue: bool,
    sequences: dict[str, str],
    topologies: dict[str, str],
    notes: list[str],
) -> int:
    """Update ``row`` in place for a ``confirmed_shifted`` or pinned region row."""
    seq = sequences.get(src["uniprot_acc"])
    if not seq:
        raise KeyError(f"{sid}: no canonical sequence for {src['uniprot_acc']}")
    new_residue = int(a["corrected_residue"])
    before, after, label = flanks(seq, new_residue)
    row.update(
        insert_after_residue=new_residue,
        residue_before=before,
        residue_after=after,
        residue_label=label,
        position_frame=_frame(a["paper_numbering_basis"]),
    )
    if gains_residue:
        topo = topologies.get(src["uniprot_acc"], "")
        state = topo[new_residue - 1] if len(topo) >= new_residue else None
        row.update(
            residue_range=None,
            position_evidence="validated",
            cited_tag_residue=None,
            topology_state=state,
            extracellular=1 if state == "O" else 0,
            compartment=(
                "extracellular"
                if state == "O"
                else "intracellular"
                if state == "I"
                else "unknown"
            ),
        )
        notes.insert(
            0,
            (
                f"insert_after_residue NULL -> {new_residue}: the paper pins the "
                f"junction on human canonical {src['uniprot_acc']} (paper numbering: "
                f"{a['paper_numbering_basis']}, construct species: "
                f"{a['species_of_construct']})."
            ),
        )
    else:
        notes.insert(
            0,
            (
                f"insert_after_residue {orig_i} -> {new_residue} on human canonical "
                f"{src['uniprot_acc']} (paper numbering: {a['paper_numbering_basis']}, "
                f"construct species: {a['species_of_construct']})."
            ),
        )
    return new_residue


def _apply_region_only(
    row: dict[str, Any],
    a: dict[str, str],
    src: dict[str, Any],
    *,
    sid: str,
    orig_i: int,
    sequences: dict[str, str],
    notes: list[str],
) -> None:
    """Convert a residue-bearing row to a ``region_only`` row in place."""
    if sid not in REGION_LABELS:
        raise KeyError(f"{sid}: region_only row has no entry in REGION_LABELS")
    label, span = REGION_LABELS[sid]
    seq = sequences.get(src["uniprot_acc"])
    row.update(
        insert_after_residue=None,
        residue_before="",
        residue_after="",
        residue_label=label,
        residue_range=_range_label(seq, span) if (span and seq) else None,
        topology_state=None,
        extracellular=0,
        compartment="unknown",
        evidence_type="published tag insertion in the same loop or domain",
        position_evidence="inferred",
        cited_tag_residue=orig_i,
        position_frame=_frame(a["paper_numbering_basis"]),
    )
    notes.insert(
        0,
        (
            f"insert_after_residue {orig_i} -> NULL; the paper names a region, not "
            f"a junction (region: {label})."
        ),
    )


def _apply_audited_row(
    a: dict[str, str],
    src: dict[str, Any],
    *,
    sequences: dict[str, str],
    topologies: dict[str, str],
    failed: dict[str, str],
    version: str,
    synced_at: str,
) -> Correction:
    """Compute the :class:`Correction` for one audited row."""
    sid = a["site_id"]
    verdict = a["verdict"].strip()
    orig = src.get("insert_after_residue")
    orig_i = int(orig) if orig not in (None, "") else None
    if verdict in DROP_VERDICTS:
        return Correction(
            site_id=sid,
            uniprot_acc=src["uniprot_acc"],
            gene_symbol=src["gene_symbol"],
            verdict=verdict,
            action="delete",
            residue_before_audit=orig_i,
            residue_after_audit=None,
            validation_before=src.get("validation_level"),
            validation_after=None,
            row=None,
        )
    if verdict not in KEEP_VERDICTS:
        raise ValueError(f"{sid}: unknown verdict {verdict!r}")

    row = {c: src.get(c) for c in COLUMNS}
    row["tag_sites_version"] = version
    row["synced_at"] = synced_at
    notes: list[str] = []

    vl_before = src.get("validation_level")
    vl_after = lowered_validation_level(
        vl_before, surface=a["surface_shown"], function=a["function_shown"]
    )
    if vl_after != vl_before:
        row["validation_level"] = vl_after
        notes.append(
            f"validation_level {vl_before} -> {vl_after} (paper reports "
            f"surface: {a['surface_shown']}, function: {a['function_shown']})."
        )

    new_residue: int | None = orig_i
    gains_residue = (
        orig_i is None
        and verdict in ("confirmed_exact", "confirmed_shifted")
        and a["corrected_residue"].strip() != ""
    )
    if verdict == "confirmed_shifted" or gains_residue:
        new_residue = _apply_shifted_or_pinned(
            row,
            a,
            src,
            sid=sid,
            orig_i=orig_i,
            gains_residue=gains_residue,
            sequences=sequences,
            topologies=topologies,
            notes=notes,
        )
    elif verdict == "region_only" and orig_i is None:
        if notes:
            notes.insert(0, "region-level site confirmed; no junction recoverable.")
    elif verdict == "region_only":
        assert orig_i is not None
        new_residue = None
        _apply_region_only(
            row, a, src, sid=sid, orig_i=orig_i, sequences=sequences, notes=notes
        )
    elif notes:
        notes.insert(0, "position confirmed at this residue.")

    if sid in failed:
        row["validation_level"] = "function_perturbed"
        vl_after = "function_perturbed"
        notes.insert(
            0,
            f"NOT TOLERATED: {failed[sid].strip().rstrip('.')}. validation_level "
            f"{vl_before} -> function_perturbed.",
        )

    if notes:
        row["rationale"] = (
            _audit_note(a, extra=" ".join(notes)) + " " + (src.get("rationale") or "")
        )
    changed = any(
        row[c] != src.get(c)
        for c in COLUMNS
        if c not in ("tag_sites_version", "synced_at")
    )
    return Correction(
        site_id=sid,
        uniprot_acc=src["uniprot_acc"],
        gene_symbol=src["gene_symbol"],
        verdict=verdict,
        action="update" if changed else "keep",
        residue_before_audit=orig_i,
        residue_after_audit=new_residue,
        validation_before=vl_before,
        validation_after=vl_after,
        row=row,
    )


def build_corrections(
    before_rows: list[dict[str, Any]],
    audit_rows: list[dict[str, str]],
    sequences: dict[str, str],
    *,
    version: str,
    synced_at: str,
    topologies: dict[str, str] | None = None,
    failed: dict[str, str] | None = None,
    added: list[dict[str, str]] | None = None,
    existing_site_ids: set[str] | None = None,
) -> list[Correction]:
    """Apply the audit to ``before_rows`` (the rows as served, keyed by site_id).

    Returns one :class:`Correction` per audited row. ``action`` is ``delete``
    for withdrawn verdicts, ``update`` when any served column changes, and
    ``keep`` otherwise (``row`` is still the full row so a re-run can rewrite
    it under the new version). Raises on an audit row with no served row, a
    missing sequence, or a verdict this module does not know.

    ``topologies`` maps accession -> per-residue DeepTMHMM string (``I`` /
    ``M`` / ``O``). It is read only when a region row gains a residue: such a
    row was served with ``extracellular = 0`` / ``compartment = 'unknown'``
    (the region shape), and the pinned junction needs the topology state the
    residue rows carry.

    ``failed`` maps site_id -> why the paper shows the construct failed
    (``failed_sites.tsv``): the position stands, ``validation_level`` becomes
    ``function_perturbed`` and the failure sentence leads the rationale.

    ``added`` are sites the audit recovered from papers the agent had filed
    under the wrong gene (``added_sites.tsv``, ``confirmed_*`` rows only).
    Each is minted as a new ``literature_retrieved`` internal row
    (``<GENE>-internal-<N>-lit``); two tags at one junction share a row. A
    minted id that already exists (in the snapshot or ``existing_site_ids``)
    is skipped and reported through :func:`summarize`.
    """
    topologies = topologies or {}
    failed = failed or {}
    existing_site_ids = set(existing_site_ids or ())
    by_id = {r["site_id"]: r for r in before_rows}
    out: list[Correction] = []
    for a in audit_rows:
        sid = a["site_id"]
        if sid not in by_id:
            raise KeyError(f"audit row {sid} has no served row in the snapshot")
        out.append(
            _apply_audited_row(
                a,
                by_id[sid],
                sequences=sequences,
                topologies=topologies,
                failed=failed,
                version=version,
                synced_at=synced_at,
            )
        )
    out.extend(
        _mint_added(
            added or [],
            sequences,
            topologies,
            version=version,
            synced_at=synced_at,
            taken={r["site_id"] for r in before_rows} | existing_site_ids,
        )
    )
    return out
