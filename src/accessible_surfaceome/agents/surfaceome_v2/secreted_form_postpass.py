"""Deterministic ``secreted_form`` upgrade — runs after the synthesizer.

The synthesizer authors ``accessibility_risks`` BEFORE isoform topology is
fetched from D1 (an ordering constraint of the v2 pipeline), so it cannot
see a TM-less splice isoform that implies a soluble species. This post-pass
closes that gap deterministically rather than "asking the LLM harder": if D1
topology shows any isoform that is TM-less with a substantial ectodomain
length, and the synthesizer did not already mark ``secreted_form`` present
from the literature, upgrade it to a weak, low-severity, alternative-splicing
call.

It only ever UPGRADES. A literature-backed ``present=True`` (possibly a
higher severity, with cited evidence) is never touched — the topology
inference is the weaker signal and must not overwrite a stronger one. This
mirrors the species post-pass's "agent wins" convention.
"""

from __future__ import annotations

import logging
from typing import Any

from accessible_surfaceome.agents._support.topology_gate import is_secreted_isoform
from accessible_surfaceome.tools._shared.models import (
    AccessibilityRisks,
    DeterministicFeatures,
)

logger = logging.getLogger(__name__)


def apply_secreted_form_post_pass(
    *,
    accessibility_risks: AccessibilityRisks,
    deterministic_features: DeterministicFeatures,
) -> bool:
    """Upgrade ``secreted_form`` in place when D1 shows a TM-less isoform.

    Returns ``True`` if an upgrade was applied. No-op (returns ``False``)
    when the synthesizer already marked ``secreted_form`` present, or when no
    isoform satisfies the secreted-isoform predicate (TM=0 with a ≥30 aa
    extracellular length).
    """
    secreted = accessibility_risks.secreted_form
    if secreted.present:
        # A literature-backed call already stands — never downgrade.
        return False

    has_secreted_isoform = any(
        is_secreted_isoform(iso.tm_helix_count, iso.ecd_length_residues)
        for iso in deterministic_features.isoform_topologies
    )
    if not has_secreted_isoform:
        return False

    secreted.present = True
    secreted.severity = "low"
    secreted.evidence_strength = "weak"
    secreted.source = "alternative_splicing"
    logger.info(
        "secreted_form upgraded from topology: a TM-less isoform with a "
        "substantial ectodomain implies a soluble species (weak / low)."
    )
    return True


def reconcile_secreted_only_shed_form(
    synth_draft: Any,
    deterministic_features: DeterministicFeatures,
) -> Any:
    """Clear ``shed_form.present`` on non-membrane ``secreted_only`` proteins.

    ``build_risks`` runs before the synthesizer chooses ``surface_call_reason``.
    If the synthesizer settles on ``surface_call_reason='secreted_only'`` on a
    TM-less protein (``tm_helix_count == 0``) whose risks block still carries
    ``shed_form.present=True``, clear ``shed_form`` deterministically and shift
    any ``proteolytic``/``both`` ``secreted_form.source`` to ``'unknown'`` so
    final ``SurfaceomeRecord`` validation stays consistent without forcing the
    synthesizer into a retry loop over a frozen risks block.
    """
    reason = getattr(synth_draft.executive_summary, "surface_call_reason", None)
    tm_count = deterministic_features.canonical_topology.tm_helix_count
    risks = synth_draft.accessibility_risks
    if reason != "secreted_only" or (tm_count or 0) > 0 or not risks.shed_form.present:
        return synth_draft

    logger.info(
        "reconcile_secreted_only_shed_form: clearing shed_form.present on "
        "secreted_only TM=0 record (extracellular cleavage of a constitutively "
        "secreted protein is not membrane-anchored ectodomain shedding)"
    )
    new_shed = risks.shed_form.model_copy(
        update={
            "present": False,
            "severity": "low",
            "evidence_strength": "weak",
            "mechanism": None,
            "sheddase_if_known": None,
            "rationale": (
                "Constitutively secreted protein with no membrane anchor "
                "(tm_helix_count=0); extracellular proteolytic processing is "
                "not membrane-anchored ectodomain shedding."
            ),
            "cited_evidence_ids": [],
        }
    )
    new_sec = risks.secreted_form
    if new_sec.present and new_sec.source in ("proteolytic", "both"):
        new_sec = new_sec.model_copy(update={"source": "unknown"})
    new_risks = risks.model_copy(
        update={"shed_form": new_shed, "secreted_form": new_sec}
    )
    headlines = [
        h for h in (synth_draft.executive_summary.headline_risks or []) if h != "shed_form"
    ]
    new_exec = synth_draft.executive_summary.model_copy(
        update={"headline_risks": headlines}
    )
    return synth_draft.model_copy(
        update={"accessibility_risks": new_risks, "executive_summary": new_exec}
    )


__all__ = ["apply_secreted_form_post_pass", "reconcile_secreted_only_shed_form"]
