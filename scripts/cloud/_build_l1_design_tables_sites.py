"""Terminal and multipass site builders for ``build_l1_design_tables.py``."""

from __future__ import annotations

import hashlib
import json
import re
import sys
from pathlib import Path

_SCRIPT_DIR = str(Path(__file__).resolve().parent)
if _SCRIPT_DIR not in sys.path:
    sys.path.insert(0, _SCRIPT_DIR)

from _build_l1_design_tables_schema import (  # noqa: E402  # ty: ignore[import-not-found]
    ALT_MAX_RANK,
    ALT_MIN_RANK,
    ALT_MIN_SEPARATION_AA,
    IGK_LEADER_AA,
    RULE_DECIDER,
    SITE_COLS,
    SNORKEL_PLACEMENT,
    STATUSES,
    _diff,
    _float,
    _int,
)


def _keep_alternatives(sites: list[dict]) -> tuple[list[dict], dict]:
    """Keep only the ranked runners-up a reviewer can act on.

    An ``alternative`` row survives when its rank is within
    ``ALT_MIN_RANK..ALT_MAX_RANK`` and its insert position is at least
    ``ALT_MIN_SEPARATION_AA`` from *every* pick the member carries. Every pick, not
    just one: a multi-arm member has several, and a runner-up that lands on top of any
    of them is that arm, not an alternative to it. Rows that are not alternatives are
    returned untouched, and a dropped row's rung and reason are counted for the
    manifest so a missing alternative is explainable without rebuilding.
    """
    picks: dict[str, set[int]] = {}
    for s in sites:
        if s["is_primary"] and s["insert_after_residue"] is not None:
            picks.setdefault(s["member_id"], set()).add(s["insert_after_residue"])
    kept, dropped = [], {}
    for s in sites:
        if s["status"] != "alternative":
            kept.append(s)
            continue
        rank, res = s["rank"], s["insert_after_residue"]
        if rank is None:
            why = "unranked"
        elif not (ALT_MIN_RANK <= rank <= ALT_MAX_RANK):
            why = f"rank {rank} outside {ALT_MIN_RANK}-{ALT_MAX_RANK}"
        elif res is None:
            why = "no insert position to compare"
        elif any(
            abs(res - p) < ALT_MIN_SEPARATION_AA for p in picks.get(s["member_id"], ())
        ):
            why = f"within {ALT_MIN_SEPARATION_AA} aa of a pick"
        else:
            kept.append(s)
            continue
        dropped[f"{s['site_source']}: {why}"] = (
            dropped.get(f"{s['site_source']}: {why}", 0) + 1
        )
    return kept, dropped


def _site(src_info: dict, **kw) -> dict:
    row = {c: None for c in SITE_COLS}
    row.update(
        source_pr=src_info.get("pr"),
        source_pr_state=src_info.get("pr_state"),
        source_commit=src_info.get("commit") or src_info.get("sha256"),
        source_path=src_info.get("path") or src_info.get("object"),
        site_source="rung_builder",
        is_primary=1,
    )
    row.update(kw)
    # A source the coordinator marked as about to be replaced (e.g. "pending #284"):
    # keep its rows visible, but never as a settled pick.
    if src_info.get("pending_note") and row["status"] != "alternative":
        row["status_detail"] = (
            f"{src_info['pending_note']}; was {row['status']}: {row['status_detail'] or ''}".rstrip(
                ": "
            )
        )
        row["status"] = "pending"
    if not row["decided_by"]:
        row["decided_by"] = RULE_DECIDER
    if not row["implemented_by"]:
        row["implemented_by"] = f"source builder (design PR {src_info.get('pr')})"
    if isinstance(row["rationale_json"], dict):
        clean = {
            k: v
            for k, v in row["rationale_json"].items()
            if v not in (None, "", [], {})
        }
        row["rationale_json"] = json.dumps(clean, sort_keys=True) if clean else None
    assert row["status"] in STATUSES, row
    return row


def _cterm_decisions(rows) -> dict[str, dict]:
    """Per-member C-terminal decisions, keyed by the design id inside ``scope``
    ("l1-m0474 (l1-p0156) ATP1B1 human")."""
    out = {}
    for r in rows:
        m = re.search(r"\((l1-p\d+)\)", r.get("scope", ""))
        if m:
            out[m.group(1)] = r
    return out


def _cterm(rows, info, R, decisions=None):
    """C-terminal arms: the C-terminal picks (incl. stalk and furin moves) and snorkels.

    A snorkel row is an arm of its own in the order of record (it carries an
    ``arm_id``): the construct appends a TM module and then the cassette after the
    native C-terminus, so the site is reported at the native C-terminus and the row's
    ``cassette_after_residue`` -- which counts the added module -- goes into the
    rationale instead. Until the 2026-11-15 per-arm order these rows were skipped
    here and folded into the internal member's single pick; a member whose arms are a
    loop and a snorkel now shows both.
    """
    decisions = decisions or {}
    out = []
    for r in rows:
        m = R.get("cterm", r["design_id"], gene=r["gene_symbol"])
        if not m:
            continue
        snorkel = r["placement"].startswith(SNORKEL_PLACEMENT)
        native = _int(r["native_aa"])
        res = native if snorkel else _int(r["cassette_after_residue"])
        d = decisions.get(m["design_id"], {})
        out.append(_site(
            info, site_id=r.get("arm_id") or f"{m['design_id']}-cterm-{res}", m=m,
            rung=m["rung"], insert_after_residue=res,
            cassette=(
                "snorkel: added TM module, then the 51-aa cassette" if snorkel
                else "p003 51-aa tandem (issued encoding)"
            ),
            cassette_aa=_diff(r["protein_aa"], r["native_aa"]),
            status="built", decision=d.get("decision") or r["placement"],
            status_detail=r["placement"] if res == native else f"{r['placement']}; native length {native}",
            rejected_alternative=d.get("rejected_alternatives") or None,
            tagged_protein_sha256=r["protein_sha256"] or None,
            rationale_json={
                "question": d.get("question"), "evidence": d.get("evidence"),
                "would_change_it": d.get("would_change_it"),
                "arm_id": r.get("arm_id") or None,
                "cassette_after_construct_residue": (
                    _int(r["cassette_after_residue"]) if snorkel else None
                ),
                "review_flags": r["review_flags"], "junction_edit": r["junction_edit"],
                "worst_partner_tract_nt": r["worst_partner_tract_nt"],
                "worst_partner": r["worst_partner"], "cassette_features": r["cassette_features"],
            },
            decided_by=d.get("decided_by") or r["decided_by"],
            implemented_by=d.get("implemented_by") or r["implemented_by"],
            reason=d.get("reason") or r["reason"] or r["review_flags"] or None,
        ))  # fmt: skip
    # A decision with no construct (e.g. "hold (not built)" after a failed refold) still
    # shows: the member has been decided, it just has no tag on this rung.
    built = {r["design_id"] for r in rows}
    for design_id, d in decisions.items():
        if design_id in built:
            continue
        m = R.get("cterm_decisions", design_id)
        if not m:
            continue
        out.append(_site(
            info, site_id=f"{m['design_id']}-cterm-held", m=m, rung=m["rung"],
            insert_after_residue=None, status="no_tag", decision=d.get("decision"),
            status_detail=d.get("question") or None,
            rejected_alternative=d.get("rejected_alternatives") or None,
            rationale_json={"evidence": d.get("evidence"), "would_change_it": d.get("would_change_it")},
            decided_by=d.get("decided_by"), implemented_by=d.get("implemented_by"), reason=d.get("reason") or None,
        ))  # fmt: skip
    return out


def _nterm_sp(rows, info, R):
    out = []
    for r in rows:
        m = R.get("nterm_sp", r["design_id"], gene=r["gene_symbol"])
        if not m:
            continue
        status = "built" if r["status"] == "ready" else "pending"
        res = _int(r["insert_after_residue"])
        out.append(_site(
            info, site_id=f"{m['design_id']}-nsp-{res if res is not None else 'none'}", m=m,
            rung="N after SP", insert_after_residue=res,
            residue_before=r["residue_before"] or None, residue_after=r["residue_after"] or None,
            cassette="p003 51-aa tandem" if status == "built" else None,
            status=status, decision=r["subgroup"],
            status_detail=f"{r['status']} ({r['subgroup']}); cleavage after {r['cleavage_site'] or '?'}",
            tagged_protein_sha256=r["tagged_protein_sha256"] or None,
            rationale_json={
                "cleavage_site": r["cleavage_site"], "offset_past_cleavage": r.get("offset_past_cleavage"),
                "inside_predicted_fold": r.get("inside_predicted_fold"),
                "native_cleavage_probability": r.get("native_cleavage_probability"),
                "tagged_cleavage_probability": r.get("tagged_cleavage_probability"),
                "softened_over_0_07": r.get("softened_over_0_07"),
            },
            decided_by=r["decided_by"], implemented_by=r["implemented_by"], reason=r["reason"] or None,
        ))  # fmt: skip
    return out


def _nterm_decisions(rows, info, R):
    """N-after-SP decisions (delegated 2026-11-12): one row per member, keyed by design id.

    ``arm`` is native_site / igk_swap (both built) or no_nterm_arm (no tag). The cassette
    follows ``native_after_residue`` in the member's own numbering; for an Igk swap the
    leader replaces the native signal peptide (``igk_replaces_residues``).
    """
    out = []
    for r in rows:
        m = R.get("nterm_decisions", r["design_id"], gene=r["gene_symbol"])
        if not m:
            continue
        arm = r["arm"]
        res = _int(r.get("native_after_residue") or r.get("insert_after_residue"))
        built = arm in ("native_site", "igk_swap")
        verdict = r.get("refold_verdict") or None
        out.append(_site(
            info, site_id=f"{m['design_id']}-nsp-{res if res is not None else arm}", m=m,
            rung="N after SP", insert_after_residue=res if built else None,
            leader="igk" if arm == "igk_swap" else None,
            cassette="p003 51-aa tandem" if built else None,
            status="built" if built else "no_tag", decision=arm,
            status_detail=f"{arm}; refold verdict {verdict or 'none'}",
            rejected_alternative=r.get("rejected_alternative") or None,
            tagged_protein_sha256=r.get("tagged_sha256") or None,
            rationale_json={
                "cleavage_site": r.get("cleavage_site"), "inside_predicted_fold": r.get("inside_predicted_fold"),
                "tagged_cleavage_probability": _float(r.get("tagged_cleavage_probability")),
                "igk_replaces_residues": r.get("igk_replaces_residues"), "evidence": r.get("evidence"),
                "refold_verdict": verdict,
            },
            decided_by=r["decided_by"], implemented_by=r["implemented_by"], reason=r.get("reason") or None,
        ))  # fmt: skip
    return out


def _type3(rows, info, R, proteins=None):
    """``proteins``: built protein sequences by sha256 (constructs_l1_type3_proteins.tsv
    ``precursor``), used to compute the mature (leader-cleaved) sha256 of Igk arms."""
    proteins = proteins or {}
    out = []
    for r in rows:
        m = R.get("type3", r["design_id"], gene=r["gene_symbol"])
        if not m:
            continue
        design = r["design"]
        built = design in ("tag_alone", "igk_tag")
        out.append(_site(
            # The cassette goes after Met1 (native[0] + cassette + native[1:]);
            # Igk + Asp is prepended for igk_tag.
            info, site_id=f"{m['design_id']}-type3-r1", m=m,
            rung="N at residue 1, single-pass (type III)",
            insert_after_residue=1 if built else None,
            leader="igk" if design == "igk_tag" else None, cassette=r["cassette"] or None,
            cassette_aa=_diff(r["mature_aa"], r["native_aa"]) if built else None,
            status="built" if built else "pending", decision=design,
            status_detail=f"{design} ({r['subgroup']})",
            tagged_protein_sha256=r["protein_sha256"] or None,
            rationale_json={"subgroup": r["subgroup"], "cassette_decided_by": r.get("cassette_decided_by"),
                            "reviewed_by": r.get("reviewed_by"),
                            "mature_sha256": hashlib.sha256(
                                proteins[r["protein_sha256"]][IGK_LEADER_AA:].encode()
                            ).hexdigest() if design == "igk_tag" and r["protein_sha256"] in proteins else None,
                            "mature_sha_basis": "computed: built protein minus the 20-aa Igk leader"
                            if design == "igk_tag" and r["protein_sha256"] in proteins else None},
            decided_by=r["decided_by"], implemented_by=r["implemented_by"], reason=r["reason"] or None,
        ))  # fmt: skip
    return out


def _multipass(rows, info, R, lane):
    out = []
    by_design: dict[str, list[dict]] = {}
    for r in rows:
        by_design.setdefault(r["design_id"], []).append(r)
    for design_id, rs in by_design.items():
        # One primary per member: a decided construct first, then Igk.
        rs.sort(key=lambda r: (r["status"] != "decided", r["design"] != "igk_tag"))
        chk = lane.get(design_id, {})
        for i, r in enumerate(rs):
            m = R.get(
                "multipass",
                design_id,
                sha=r.get("native_sha256"),
                gene=r["gene_symbol"],
            )
            if not m:
                continue
            built = r["design"] in ("igk_tag", "tag_alone")
            status = "built" if built and r["status"] == "decided" else "pending"
            if r["design"] == "moved" and r["status"] == "decided":
                status = "no_tag"  # moved to another rung; the reason names it
            out.append(_site(
                # nterm_res1_multipass.py: "The cassette goes after Met1".
                info, site_id=f"{design_id}-res1-{r['design']}", m=m,
                rung="N at residue 1, multipass", is_primary=1 if i == 0 else 0,
                insert_after_residue=1 if built else None,
                leader="igk" if r["design"] == "igk_tag" else None,
                cassette=r["cassette"] or None,
                cassette_aa=_diff(r["mature_aa"], r["native_aa"]) if built else None,
                status=status if i == 0 else "alternative", decision=r["design"],
                status_detail=f"{r['status']}; GPCR={r['gpcr']}",
                tagged_protein_sha256=r["protein_sha256"] or None,
                rejected_alternative=r.get("rejected_alternative") or None,
                rationale_json={
                    "sequence_change": r.get("sequence_change"),
                    "lane_check": {k: chk.get(k) for k in ("lane_ok", "recommended_lane", "confidence", "evidence")}
                    if chk else None,
                    "cassette_decided_by": r.get("cassette_decided_by"),
                    # The refold folds the mature protein (leader cleaved): its sha256.
                    "mature_sha256": r.get("mature_sha256"),
                },
                decided_by=r["decided_by"], implemented_by=r["implemented_by"], reason=r["reason"] or None,
            ))  # fmt: skip
    return out
