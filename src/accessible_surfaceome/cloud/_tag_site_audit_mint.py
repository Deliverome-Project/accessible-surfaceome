"""Recovered-site minting and reporting helpers for ``cloud.tag_site_audit``."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from accessible_surfaceome.cloud._tag_site_audit_data import (
    AUDIT_REF,
    COLUMNS,
    Correction,
    _frame,
    flanks,
    lowered_validation_level,
)


def _mint_added(
    added: list[dict[str, str]],
    sequences: dict[str, str],
    topologies: dict[str, str],
    *,
    version: str,
    synced_at: str,
    taken: set[str],
) -> list[Correction]:
    by_site: dict[str, list[dict[str, str]]] = {}
    for a in added:
        if not a["verdict"].strip().startswith("confirmed"):
            continue
        sid = f"{a['gene']}-internal-{int(a['insert_after_residue'])}-lit"
        by_site.setdefault(sid, []).append(a)
    out: list[Correction] = []
    for sid, group in by_site.items():
        a = group[0]
        acc, residue = a["uniprot_acc"], int(a["insert_after_residue"])
        if sid in taken:
            out.append(
                Correction(
                    site_id=sid,
                    uniprot_acc=acc,
                    gene_symbol=a["gene"],
                    verdict=a["verdict"],
                    action="skip_existing",
                    residue_before_audit=None,
                    residue_after_audit=residue,
                    validation_before=None,
                    validation_after=None,
                    row=None,
                )
            )
            continue
        seq = sequences.get(acc)
        if not seq:
            raise KeyError(f"{sid}: no canonical sequence for {acc}")
        before, after, label = flanks(seq, residue)
        if (before, after) != (a["residue_before"], a["residue_after"]):
            raise ValueError(
                f"{sid}: audit flanks {a['residue_before']}|{a['residue_after']} do not "
                f"match canonical {before}|{after}"
            )
        topo = topologies.get(acc, "")
        state = topo[residue - 1] if len(topo) >= residue else None
        vl = lowered_validation_level(
            "surface_and_function",
            surface=a["surface_shown"],
            function=a["function_shown"],
        )
        tags = " / ".join(dict.fromkeys(g["tag_type"].strip() for g in group))
        pmids = sorted({g["pmid"].strip() for g in group})
        sources = [
            {
                "pmid": int(g["pmid"]),
                "citation": f"PMID {g['pmid']}",
                "claim": g["paper_quote"],
            }
            for g in group[:1]
        ]
        recovered = ", ".join(dict.fromkeys(g["recovered_from"] for g in group))
        rationale = (
            f"[Literature audit 2026-11-05 ({AUDIT_REF}): site added. The paper (PMID "
            f"{', '.join(pmids)}) was cited by {recovered}, which filed it under the "
            f"wrong gene; the audit recovered the real site on {a['gene']} at "
            f"{label}|{after or '-'} (numbering: {a['paper_numbering_basis']}; construct "
            f"species: {a['species_of_construct']}; paper reports surface: "
            f"{a['surface_shown']}, function: {a['function_shown']}). Paper: "
            f'"{a["paper_quote"].strip()}". Audit note: {a["notes"].strip()}]'
        )
        row: dict[str, Any] = {c: None for c in COLUMNS}
        row.update(
            gene_symbol=a["gene"],
            uniprot_acc=acc,
            site_id=sid,
            provenance="literature_retrieved",
            site_kind="internal",
            insert_after_residue=residue,
            residue_before=before,
            residue_after=after,
            residue_label=label,
            topology_state=state,
            extracellular=1 if state == "O" else 0,
            compartment=(
                "extracellular"
                if state == "O"
                else "intracellular"
                if state == "I"
                else "unknown"
            ),
            tag_type=tags,
            evidence_type="published tag insertion at this exact site",
            functional_impact_measured=(
                f"Surface display: {a['surface_shown']}; function of the tagged "
                f"construct: {a['function_shown']} (literature audit)"
            ),
            confidence="high"
            if a["verdict"].strip() == "confirmed_exact"
            else "medium",
            rationale=rationale,
            sources_json=json.dumps(sources),
            tag_sites_version=version,
            synced_at=synced_at,
            validation_level=vl,
            position_evidence="validated",
            source_tier="paper",
            position_frame=_frame(a["paper_numbering_basis"]),
        )
        out.append(
            Correction(
                site_id=sid,
                uniprot_acc=acc,
                gene_symbol=a["gene"],
                verdict=a["verdict"],
                action="add",
                residue_before_audit=None,
                residue_after_audit=residue,
                validation_before=None,
                validation_after=vl,
                row=row,
            )
        )
    return out


def summarize(corrections: list[Correction]) -> dict[str, Any]:
    """Counts a report needs: per verdict, per action, validation drops, biggest shifts."""
    by_verdict: dict[str, int] = {}
    by_action: dict[str, int] = {}
    vl_changes: dict[str, int] = {}
    for c in corrections:
        by_action[c.action] = by_action.get(c.action, 0) + 1
        if c.action in ("add", "skip_existing"):
            continue  # recovered sites are not audit verdicts on served rows
        by_verdict[c.verdict] = by_verdict.get(c.verdict, 0) + 1
        if c.action in ("update", "keep") and c.validation_after != c.validation_before:
            k = f"{c.validation_before} -> {c.validation_after}"
            vl_changes[k] = vl_changes.get(k, 0) + 1
    shifts = sorted(
        (c for c in corrections if c.verdict == "confirmed_shifted"),
        key=lambda c: abs(c.shift or 0),
        reverse=True,
    )
    return {
        "n_audited": sum(
            1 for c in corrections if c.action not in ("add", "skip_existing")
        ),
        "by_verdict": dict(sorted(by_verdict.items())),
        "by_action": dict(sorted(by_action.items())),
        "validation_level_changes": dict(sorted(vl_changes.items())),
        "largest_shifts": [
            {
                "site_id": c.site_id,
                "from": c.residue_before_audit,
                "to": c.residue_after_audit,
                "shift": c.shift,
            }
            for c in shifts[:5]
        ],
        "deleted": sorted(c.site_id for c in corrections if c.action == "delete"),
        "added": sorted(c.site_id for c in corrections if c.action == "add"),
        "added_skipped_existing": sorted(
            c.site_id for c in corrections if c.action == "skip_existing"
        ),
    }


def dump_rows(rows: list[dict[str, Any]], path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(rows, indent=1, sort_keys=True) + "\n", encoding="utf-8")
