"""Prompt assembly helpers for the Surfaceome Synthesizer (B).

Extracted from :mod:`accessible_surfaceome.agents.surfaceome_synthesizer.runner`
to keep the runner module concise while preserving byte-identical prompt
formatting and ``sort_keys=True`` cache-key determinism.
"""

from __future__ import annotations

import json
from typing import Any

from accessible_surfaceome.tools._shared.models import (
    DeterministicFeatures,
    OrthologEntry,
    SynthesizerDraft,
)


def _summarize_deterministic_for_synthesizer(
    features: DeterministicFeatures,
    *,
    hgnc_gene_groups: list[str] | None = None,
    uniprot_family: str | None = None,
) -> str:
    """Compact JSON summary of the deterministic block handed to B.

    Richer than ``_summarize_deterministic_for_planner`` (plan-trim-select's
    summarizer) because B's decisions weight more deterministic axes:

    * Threshold calls against ``canonical_topology.ecd_length_residues`` for
      the ``ecd_accessibility_class`` filter (``system.md`` L165-166).
    * Paralog cross-reactivity discussion in the methods evidence-grade
      section needs the close-paralog cluster (top by ECD identity).
    * SURFACE-Bind sites + scores anchor the structure-quality and
      binder-tractability prose B emits in ``executive_summary``.
    * AFDB pLDDT + experimental-structure availability gate the confidence
      modifiers B applies in ``confidence_reasoning``.
    * Mouse + cyno ortholog identity drives the cross-species translatability
      hint B can offer on ``key_uncertainty``.

    Curator-assigned family tags (``hgnc_gene_groups``, ``uniprot_family``)
    are NOT in ``DeterministicFeatures`` — they live on the resolved
    :class:`IdentifierBundle`. ``_attach_deterministic_families`` overwrites
    these on B's output AFTER synthesis, so showing them to B at decision
    time lets it cross-check its own ``llm_family`` call against curator
    ground truth rather than discover the mismatch only at post-pass.
    Optional kwargs so callers without a bundle (CLI re-runs from disk) can
    omit them.
    """
    canon = features.canonical_topology
    # Sort: numeric identity first (high → low), Nones last (sentinel -1
    # below any valid 0-100 identity).
    top_paralogs = sorted(
        features.paralogs,
        key=lambda p: p.ecd_pct_identity if p.ecd_pct_identity is not None else -1.0,
        reverse=True,
    )[:5]

    def _canonical(entries: list[OrthologEntry]) -> OrthologEntry | None:
        for entry in entries:
            if entry.is_canonical:
                return entry
        return entries[0] if entries else None

    mouse = _canonical(list(features.orthologs.mouse))
    cyno = _canonical(list(features.orthologs.cynomolgus))
    structure = features.structure
    surface_bind = features.surface_bind

    payload: dict[str, Any] = {
        "canonical_topology": {
            "tm_helix_count": canon.tm_helix_count,
            "n_terminal_orientation": canon.n_terminal_orientation,
            "c_terminal_orientation": canon.c_terminal_orientation,
            "ecd_length_residues": canon.ecd_length_residues,
            "icd_length_residues": canon.icd_length_residues,
            "signal_peptide_length": canon.signal_peptide_length,
        },
        "isoform_topologies": {
            "count": len(features.isoform_topologies),
            "checked": features.isoform_topologies_checked,
        },
        "paralogs": {
            "count": len(features.paralogs),
            "checked": features.paralogs_checked,
            "top_by_ecd_identity": [
                {
                    "symbol": p.paralog_symbol,
                    "ecd_pct_identity": p.ecd_pct_identity,
                    "tm_helix_count": p.tm_helix_count,
                    "ecd_length_residues": p.ecd_length_residues,
                }
                for p in top_paralogs
            ],
        },
        "orthologs": {
            "mouse": {
                "count": len(features.orthologs.mouse),
                "canonical_symbol": mouse.ortholog_symbol if mouse else None,
                "ecd_pct_identity_to_human": (
                    mouse.ecd_pct_identity_to_human_canonical if mouse else None
                ),
            },
            "cynomolgus": {
                "count": len(features.orthologs.cynomolgus),
                "canonical_symbol": cyno.ortholog_symbol if cyno else None,
                "ecd_pct_identity_to_human": (
                    cyno.ecd_pct_identity_to_human_canonical if cyno else None
                ),
            },
        },
        "structure": {
            "afdb_id": structure.afdb_id,
            "ecd_mean_plddt": structure.ecd_mean_plddt,
            "ecd_disordered_fraction": structure.ecd_disordered_fraction,
            "has_afdb_model_urls": structure.model_cif_url is not None,
        },
        "surface_bind": {
            "has_data": surface_bind.has_data,
            "n_sites": surface_bind.n_sites,
            "n_seeds_total": surface_bind.n_seeds_total,
            "n_seeds_alpha": surface_bind.n_seeds_alpha,
            "n_seeds_beta": surface_bind.n_seeds_beta,
            "representative_pdb_id": (
                surface_bind.representative_structure.pdb_id
                if surface_bind.representative_structure
                else None
            ),
        },
        "homo_oligomerization": {
            "is_homo_oligomer": features.homo_oligomerization.is_homo_oligomer,
            "stoichiometry": features.homo_oligomerization.stoichiometry,
        },
        "curator_family_tags": {
            "hgnc_gene_groups": hgnc_gene_groups or [],
            "uniprot_family": uniprot_family,
        },
    }
    return json.dumps(payload, indent=2, sort_keys=True)


def _build_task(
    gene: str,
    *,
    a1_draft: dict[str, Any],
    a2_draft: dict[str, Any] | None,
    triage_summary_json: str | None = None,
    deterministic_summary_json: str | None = None,
    accessibility_risks_json: str | None = None,
) -> str:
    schema = json.dumps(SynthesizerDraft.model_json_schema(), indent=2, sort_keys=True)
    a1_json = json.dumps(a1_draft, indent=2, sort_keys=True)
    a2_section: str
    if a2_draft is None:
        a2_section = (
            "## A2 (Biology Compiler) output\n\n"
            "(A2 is not yet built in this branch — ignore this section, use "
            "schema defaults / `present=false` for biology-driven risks, and "
            "do NOT cite any `a2_evi_*` ids.)\n"
        )
    else:
        a2_section = (
            "## A2 (Biology Compiler) output\n\n"
            "Full `BiologicalContextDraft` (including its evidence ledger slice):\n\n"
            f"```json\n{json.dumps(a2_draft, indent=2, sort_keys=True)}\n```\n"
        )
    triage_section = ""
    if triage_summary_json:
        triage_section = (
            "## Triage prior\n\n"
            "The genome-wide Haiku `surface_triage` agent's verdict on this "
            "gene — a first-pass decision made before any deep literature "
            "work. Carries `verdict` / `reason` / `verdict_reasoning` (prose) "
            "/ `key_uncertainty` / `confidence`. The "
            "`_check_triage_signal_consistency` model_validator on "
            "`SurfaceomeRecord` requires you to explain in "
            "`confidence_reasoning` when the triage verdict strongly "
            "conflicts with what the A1+A2 evidence shows; the triage "
            "prose in `verdict_reasoning` is often the first place to "
            "look for what went wrong — quote it if useful.\n\n"
            f"```json\n{triage_summary_json}\n```\n\n"
        )
    deterministic_section = ""
    if deterministic_summary_json:
        deterministic_section = (
            "## Deterministic features (read-only)\n\n"
            "Prefetched tool output the orchestrator computed for you — "
            "NOT something you're allowed to modify or cite as evidence. "
            "Use these as numeric thresholds and structural priors when "
            "your system prompt asks you to:\n\n"
            "* `canonical_topology.ecd_length_residues` → "
            "`filters.ecd_accessibility_class` thresholds (see system "
            "prompt §ECD accessibility).\n"
            "* `paralogs.top_by_ecd_identity` → antibody cross-reactivity "
            "discussion in the methods grade rationale + paralog-decoy "
            "headline risk.\n"
            "* `surface_bind.n_sites` / `n_seeds_total` → structure "
            "tractability prose in `executive_summary.one_paragraph`.\n"
            "* `structure.ecd_mean_plddt` → confidence modifier when "
            "antibody-finding rests on AFDB epitope geometry.\n"
            "* `orthologs.{mouse,cynomolgus}` ECD identity → "
            "`key_uncertainty` notes on cross-species translatability.\n"
            "* `curator_family_tags.{hgnc_gene_groups,uniprot_family}` → "
            "cross-check your `executive_summary.llm_family` call. These "
            "are curator ground truth (not model output); a strong "
            "disagreement should land in `confidence_reasoning`.\n\n"
            f"```json\n{deterministic_summary_json}\n```\n\n"
        )
    risks_section = ""
    if accessibility_risks_json:
        risks_section = (
            "## Accessibility risks (PROVIDED — frozen)\n\n"
            "The complete `accessibility_risks` block, already generated by "
            "the dedicated risks builder over the merged A1+A2 ledger (with "
            "per-risk citations). It is FROZEN: copy it through into your "
            "output's `accessibility_risks` field VERBATIM — do not "
            "regenerate, re-grade, re-cite, reword a rationale, flip a "
            "`present` flag, or change a severity. Then READ it to select "
            "`executive_summary.headline_risks` and to weigh `confidence` "
            "(a documented high-severity decoy / obligate co-receptor "
            "dependency is a confidence drag).\n\n"
            f"```json\n{accessibility_risks_json}\n```\n\n"
        )
    return (
        f"Synthesize the deep-dive top-line for the human gene **{gene}**.\n\n"
        "You receive the A1 (surface_evidence) and A2 (biological_context) "
        "outputs below. Integrate them into a `SynthesizerDraft`. Cite only "
        "from the merged evidence ledger (`a1_evi_*` plus `a2_evi_*` when "
        "A2 is present). Emit exactly one fenced ```json block as your final "
        "message — no prose around it — matching the schema at the end.\n\n"
        f"{triage_section}"
        f"{deterministic_section}"
        f"{risks_section}"
        "## A1 (Surface Evidence Compiler) output\n\n"
        "Full `SurfaceEvidenceDraft` (including its evidence ledger slice):\n\n"
        f"```json\n{a1_json}\n```\n\n"
        f"{a2_section}\n"
        "## SynthesizerDraft JSON schema\n\n"
        f"```json\n{schema}\n```\n"
    )
