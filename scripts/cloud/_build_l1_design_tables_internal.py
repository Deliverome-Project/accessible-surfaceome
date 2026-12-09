"""Internal-loop, built-loop-arm, and agent-proposer site builders for ``build_l1_design_tables.py``."""

from __future__ import annotations

import sys
from pathlib import Path

_SCRIPT_DIR = str(Path(__file__).resolve().parent)
if _SCRIPT_DIR not in sys.path:
    sys.path.insert(0, _SCRIPT_DIR)

from _build_l1_design_tables_schema import (  # noqa: E402  # ty: ignore[import-not-found]
    ALT_MAX_RANK,
    _bool,
    _diff,
    _float,
    _int,
)
from _build_l1_design_tables_sites import (  # noqa: E402  # ty: ignore[import-not-found]
    _site,
)

INTERNAL_DECISION_STATUS = {
    "internal_loop": "decided_not_built",
    "internal_loop_transferred": "decided_not_built",
    "internal_loop_orientation_unconfirmed": "decided_not_built",
    "snorkel": "decided_not_built",
    "route_to_nterm_after_sp": "no_tag",
}
LOOP_KEEP = (
    "segment_index", "start", "end", "segment_rank", "segment_score", "best_residue",
    "glycan_n", "disulfide_cys", "functional_sites", "ligand_contacts",
    "ligand_contacts_transferred", "partner_interface", "antibody_epitopes",
    "screen_intolerant", "median_plddt", "buried_fraction", "hard_negative_fraction",
    "membrane_side_eligible", "published_sites",
)  # fmt: skip


def _loop_evidence(loops: list[dict], residue: int | None) -> dict | None:
    if residue is None:
        return None
    for seg in loops:
        start, end = _int(seg["start"]), _int(seg["end"])
        if start is not None and end is not None and start <= residue <= end:
            return {k: seg[k] for k in LOOP_KEEP if seg.get(k) not in (None, "")}
    return None


def _ranker_scores(r: dict) -> dict:
    return {
        "rank_score": _float(r["rank_score"]),
        "absolute_score": _float(r["absolute_score"]),
        "best_region_pct_of_published_regions": _float(
            r["best_region_pct_of_published_regions"]
        ),
        "this_region_length": _int(r["this_region_length"]),
        "snorkel_candidate": _bool(r["snorkel_candidate"]),
    }


#: Internal-rung arm roles in the order the builder numbers them; the rank a site row
#: carries, so a reviewer reads a member's arms best-first.
ARM_ROLE_RANK = {"loop_best": 1, "loop_2": 2, "loop_3": 3}


def _internal(
    arms,
    decisions,
    proposed,
    info_arms,
    info_dec,
    info_prop,
    R,
    loops_by_design,
    snorkels=None,
    snorkel_built=None,
):
    """Internal-loop arms: one primary site per ordered arm, plus the ranked runners-up.

    The order of record is per arm (``l1-pNNNN-aK``) and a member carries up to three,
    so each built arm is its own site, with its own residue, junction, refold verdict
    and order-rule verdict. Until 2026-11-15 this emitted one site per *design* from
    the decisions table, which showed a three-arm member as a one-site member and hid
    every arm but one.

    A design the decisions table covers but the order gave no arm on this rung (a hold,
    or a snorkel whose only construct is the C-terminal one that ``_cterm`` emits) still
    gets one non-built row, so the member shows with its decision rather than vanishing.
    """
    out = []
    # The decisions table carries no junction letters; the ranked table does, for the
    # same (design, residue).
    junction = {
        (r["design_id"], _int(r["insert_after_residue"])): r.get("junction") or ""
        for r in proposed
    }
    armed: dict[str, list[int | None]] = {}
    dec_by_design = {r["design_id"]: r for r in decisions}
    for r in arms:
        # The arm columns (arm_id, arm_role, order_verdict, flag, native_sha256,
        # construct_key) arrived with the per-arm order; read them softly so an
        # earlier revision of this table still builds, one arm per design.
        m = R.get(
            "internal_constructs",
            r["design_id"],
            sha=r.get("native_sha256"),
            gene=r.get("gene_symbol"),
        )
        if not m:
            continue
        res = _int(r["cassette_after_residue"])
        armed.setdefault(m["design_id"], []).append(res)
        d = dec_by_design.get(r["design_id"], {})
        role = r.get("arm_role") or ""
        before, _, after = (r["junction"] or "").partition("|")
        detail = "; ".join(x for x in (
            role.replace("_", " ") or None,
            r.get("decision") or d.get("decision") or None,
            f"refold verdict {r.get('refold_verdict') or d.get('refold_verdict') or 'none'}",
            f"order rule {r['order_verdict']}" if r.get("order_verdict") else None,
            r.get("flag") or None,
        ) if x)  # fmt: skip
        out.append(_site(
            info_arms, site_id=r.get("arm_id") or f"{m['design_id']}-internal-{res}", m=m,
            rung=m["rung"], site_source="ranker",
            insert_after_residue=res,
            residue_before=before[:1] or None, residue_after=after[:1] or None,
            cassette="p003 51-aa tandem (internal loop arm)",
            cassette_aa=_diff(r["protein_aa"], r["native_aa"]),
            tagged_protein_sha256=r["protein_sha256"] or None,
            rank=ARM_ROLE_RANK.get(role), status="built",
            decision=r.get("decision") or d.get("decision"), status_detail=detail,
            confidence=r.get("confidence") or d.get("confidence") or None,
            rejected_alternative=d.get("rejected_alternative") or None,
            rationale_json={
                # Protein-level ranker scores from l1_internal_decisions describe the top loop
                # pick only; never copy them onto secondary arms (loop_2 / loop_3).
                **(_ranker_scores(d) if d and role not in ("loop_2", "loop_3") else {}),
                "arm_id": r.get("arm_id") or None, "arm_role": role or None,
                "construct_key": r.get("construct_key") or None,
                # Who built the DNA: internal, so it rides in the rationale, which
                # --redact-internal drops. Never in status_detail, which is public.
                "built_by": r.get("built_by") or None,
                "order_verdict": r.get("order_verdict") or None,
                "flag": r.get("flag") or None,
                "refold_verdict": r.get("refold_verdict") or d.get("refold_verdict") or None,
                "decided_on": d.get("decided_on"),
                "loop_evidence": _loop_evidence(loops_by_design.get(m["design_id"], []), res),
            },
            decided_by=r.get("decided_by") or d.get("decided_by"),
            implemented_by=r.get("implemented_by") or d.get("implemented_by"),
            reason=r.get("reason") or d.get("reason") or None,
        ))  # fmt: skip
    for r in decisions:
        m = R.get(
            "internal_decisions",
            r["design_id"],
            sha=r["sequence_sha256"],
            gene=r["gene"],
        )
        if not m or m["design_id"] in armed:
            continue
        res = _int(r["insert_after_residue"])
        dec = r["decision"]
        # A snorkel whose construct is the C-terminal one: that arm loads through
        # _cterm, and emitting it here too would double-count the member's arms.
        if dec == "snorkel" and (snorkel_built or {}).get(m["design_id"]):
            continue
        # A snorkel construct appends a module (linker + an added TM helix + the
        # cassette) after the native C-terminus, which puts the tag outside the cell.
        snork = (snorkels or {}).get(m["design_id"]) if dec == "snorkel" else None
        if snork and snork.get("sequence_sha256") not in (
            None,
            "",
            m["sequence_sha256"],
        ):
            R.dropped.setdefault("snorkel_designs", []).append(
                f"{m['design_id']}: snorkel design is stale"
            )
            snork = None
        status = INTERNAL_DECISION_STATUS.get(dec, "pending")
        detail = (
            f"{dec}; refold verdict {r.get('refold_verdict') or 'none'}; "
            "no arm on this rung in the order of record"
        )
        if dec == "snorkel" and info_dec.get("snorkel_pending_note"):
            status, detail = (
                "pending",
                f"{info_dec['snorkel_pending_note']}; was {status}: {detail}",
            )
        out.append(_site(
            info_dec, site_id=f"{m['design_id']}-internal-{res if res is not None else dec}", m=m,
            rung=m["rung"], site_source="ranker",
            insert_after_residue=(
                # Member numbering: the module (and the cassette after it) follows the
                # native C-terminus.
                _int(snork["native_length"]) if snork else res
            ),
            cassette=(
                f"snorkel module, {snork['module_length']} aa (added TM helix + linkers + 51-aa cassette)"
                if snork else None
            ),
            cassette_aa=_int(snork["module_length"]) if snork else None,
            tagged_protein_sha256=(snork or {}).get("snorkel_protein_sha256") or None,
            residue_before=junction.get((r["design_id"], res), "").partition("|")[0][:1] or None,
            residue_after=junction.get((r["design_id"], res), "").partition("|")[2][:1] or None,
            rank=_int(r["pick_rank"]), status=status,
            decision=dec, status_detail=detail,
            confidence=r["confidence"] or None, rejected_alternative=r["rejected_alternative"] or None,
            rationale_json={
                **_ranker_scores(r), "refold_verdict": r.get("refold_verdict"),
                "decided_on": r.get("decided_on"),
                "snorkel_design": {k: snork.get(k) for k in ("components", "status", "reason", "rejected_alternative",
                                                            "decided_by", "implemented_by")} if snork else None,
                "loop_evidence": _loop_evidence(loops_by_design.get(m["design_id"], []), res),
            },
            decided_by=r["decided_by"], implemented_by=r["implemented_by"], reason=r["reason"] or None,
        ))  # fmt: skip
    for r in proposed:
        m = R.get(
            "internal_proposed",
            r["design_id"],
            sha=r["sequence_sha256"],
            gene=r["gene"],
        )
        if not m:
            continue
        res = _int(r["insert_after_residue"])
        rank = _int(r["rank"])
        if (
            rank is None
            or rank > ALT_MAX_RANK
            or res in (armed.get(m["design_id"]) or ())
        ):
            continue  # ranked runners-up only, and never an ordered arm twice
        before, _, after = (r.get("junction") or "").partition("|")
        out.append(_site(
            info_prop, site_id=f"{m['design_id']}-v5-r{rank}", m=m, rung=m["rung"],
            site_source="ranker", is_primary=0, insert_after_residue=res, rank=rank,
            residue_before=before[:1] or None, residue_after=after[:1] or None,
            status="alternative", decision="ranked proposal",
            status_detail=f"ranker rank {rank}" + ("; snorkel candidate" if _bool(r["snorkel_candidate"]) else ""),
            rationale_json={
                **_ranker_scores(r), "refold_priority": r.get("refold_priority"),
                "loop_evidence": _loop_evidence(loops_by_design.get(m["design_id"], []), res),
            },
            decided_by=r["decided_by"], implemented_by=r["implemented_by"], reason=r["why"] or None,
        ))  # fmt: skip
    return out


def _built_loop_arms(rows, info, R):
    """Loop arms built for the earlier panel (membrane-side gate table, built_loop_arm).

    Shown as alternatives, not as the member's current pick: the current pick is the
    member's rung decision. They are real constructs, so the detail says so."""
    out = []
    for r in rows:
        if r["source"] != "built_loop_arm" or r["shipped"] != "1":
            continue
        m = R.get("built_loop_arms", r["design_id"], gene=r["gene_symbol"])
        if not m:
            continue
        out.append(_site(
            info, site_id=r["site_id"], m=m, rung=m["rung"], is_primary=0,
            insert_after_residue=_int(r["insert_after_residue"]),
            residue_before=r["residue_before"] or None, residue_after=r["residue_after"] or None,
            status="alternative", decision="built loop arm (earlier panel construct)",
            status_detail=f"membrane-side gate: {r['verdict']}",
            rationale_json={"height_A": _float(r["height_A"]), "plddt": _float(r["plddt"]),
                            "gate_verdict": r["verdict"]},
            decided_by=r["decided_by"], implemented_by=r["implemented_by"], reason=r["reason"] or None,
        ))  # fmt: skip
    return out


def _agent_picks(rows, info, members_by_design, canonical_sha):
    """Agent-proposer picks (arm 'full' only), numbered on the UniProt canonical.

    Loaded only for members whose ordered protein IS the canonical (sha256 equal), so
    canonical numbering is member numbering; every other member is skipped rather than
    mapped by position.
    """
    by_gene: dict[str, list[dict]] = {}
    for m in members_by_design.values():
        if (
            canonical_sha.get(m["design_id"]) == m["sequence_sha256"]
            and m["candidate_set"] != "ortholog"
        ):
            by_gene.setdefault(m["gene_symbol"], []).append(m)
    out, skipped = [], 0
    for r in rows:
        if r["arm"] != "full" or _bool(r.get("abstained")):
            continue
        ms = by_gene.get(r["gene"], [])
        if not ms:
            skipped += 1
            continue
        for m in ms:
            out.append(_site(
                info, site_id=f"{m['design_id']}-agent-r{r['rank']}", m=m, rung=m["rung"],
                site_source="agent_proposer", is_primary=0,
                insert_after_residue=_int(r["insert_after_residue"]),
                rank=_int(r["rank"]), residue_before=r["residue_before"] or None,
                residue_after=r["residue_after"] or None, status="alternative",
                decision="agent proposal (experimental)", confidence=r["confidence"] or None,
                status_detail="agentic tag-site proposer, full dossier; benchmark top-3 0.71 vs ranker 0.73",
                rationale_json={"loop_index": r.get("loop_index"), "fields_used": r.get("fields_used"),
                                "validation": r.get("validation"), "n_rejected_loops": r.get("n_rejected_loops")},
                decided_by="no decision taken: proposal only",
                implemented_by="agentic tag-site proposer", reason=r["reason"] or None,
            ))  # fmt: skip
    return out, skipped
