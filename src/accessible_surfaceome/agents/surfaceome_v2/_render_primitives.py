"""Shared URL, badge, chip, and species-counter HTML primitives for v2 QC."""

from __future__ import annotations

import html
from typing import Any

# ---------------------------------------------------------------------------
# Source-id → external URL
# ---------------------------------------------------------------------------


def _source_url(source_id: str, *, bundle: dict[str, Any] | None = None) -> str | None:
    if source_id.startswith("PMID:"):
        return f"https://pubmed.ncbi.nlm.nih.gov/{source_id[5:].strip()}/"
    if source_id.startswith("PMC:"):
        # NCBI PMC's path requires the ``PMC`` prefix on the accession;
        # source_ids come in two flavors (``PMC:PMC12345`` and
        # ``PMC:12345``) so normalize before formatting. Linking to
        # ncbi.nlm.nih.gov rather than europepmc.org because the latter
        # has had availability issues.
        accession = source_id[4:].strip()
        if not accession.upper().startswith("PMC"):
            accession = f"PMC{accession}"
        return f"https://www.ncbi.nlm.nih.gov/pmc/articles/{accession}/"
    if source_id.startswith("HPA:"):
        ens = (bundle or {}).get("ensembl_gene")
        sym = (bundle or {}).get("hgnc_symbol") or source_id[4:].strip()
        if ens and sym:
            return f"https://www.proteinatlas.org/{ens}-{sym}"
        return f"https://www.proteinatlas.org/search/{sym}"
    if source_id.startswith("UniProt:"):
        return f"https://www.uniprot.org/uniprotkb/{source_id[8:].strip()}"
    if source_id.startswith("DOI:"):
        return f"https://doi.org/{source_id[4:].strip()}"
    if source_id.startswith("PDB:"):
        return f"https://www.rcsb.org/structure/{source_id[4:].strip()}"
    return None


def _src_link(source_id: str, *, bundle: dict[str, Any] | None = None) -> str:
    safe = html.escape(source_id)
    url = _source_url(source_id, bundle=bundle)
    if url is None:
        return f'<span class="src">{safe}</span>'
    return (
        f'<a class="src" href="{html.escape(url)}" '
        f'target="_blank" rel="noopener">{safe} ↗</a>'
    )


def _evi_chip(evi_id: str) -> str:
    """Cited-evidence-id chip that jumps to the evidence card in section 6."""
    safe = html.escape(evi_id)
    return f'<a class="evi-chip" href="#{safe}">{safe}</a>'


def _evi_chip_row(evi_ids: list[str]) -> str:
    if not evi_ids:
        return '<span class="muted small">(no citations)</span>'
    return (
        '<span class="evi-chips">'
        + "".join(_evi_chip(eid) for eid in evi_ids)
        + "</span>"
    )


# ---------------------------------------------------------------------------
# Generic badge
# ---------------------------------------------------------------------------


def _badge(text: str | None, kind: str) -> str:
    if text is None or text == "":
        text = "—"
    return (
        f'<span class="badge badge-{html.escape(kind)}">{html.escape(str(text))}</span>'
    )


_DIRECTION_KIND = {"supports": "green", "refutes": "red", "ambiguous": "amber"}
_TIER_KIND = {"primary": "green", "secondary": "amber"}
_CONFIDENCE_KIND = {
    "strong": "green",
    "moderate": "amber",
    "weak": "red",
    "high": "green",
    "low": "red",
    "unknown": "gray",
}
_GRADE_KIND = {
    "direct_multi_method": "green",
    "direct_single_method": "green",
    "supportive_but_indirect": "amber",
    "conflicting": "red",
    "weak": "red",
}
_ACC_KIND = {
    "high": "green",
    "moderate": "amber",
    "low": "red",
    "context_dependent": "amber",
    "unknown": "gray",
}
_RELEVANCE_KIND = {
    "direct_surface_accessibility": "green",
    "supports_surface_localization": "blue",
    "supports_membrane_association": "blue",
    "expression_only": "amber",
    "weak_or_ambiguous": "amber",
}
_SEVERITY_KIND = {"high": "red", "moderate": "amber", "low": "blue", "unclear": "gray"}
_PRESENCE_KIND = {
    "high": "green",
    "moderate": "blue",
    "low": "amber",
    "absent": "gray",
    "mixed": "amber",
    "unknown": "gray",
}
# Species → badge color. Human evidence is the headline; non-human is
# supportive context; "unspecified" means the agent didn't say AND the
# deterministic post-pass couldn't infer a cell-line token.
_SPECIES_KIND = {
    "human": "green",
    "mouse": "amber",
    "rat": "amber",
    "macaque": "amber",
    "dog": "amber",
    "other": "amber",
    "unspecified": "gray",
}


def _species_badge(row: dict[str, Any] | None) -> str:
    """Render a small species chip. Dim ("unspecified") doubles as the
    "agent didn't say AND no cell-line token matched" signal. Appends a
    tiny ``†`` superscript when the value was filled by the deterministic
    post-pass (``species_inferred=True``) so readers can tell it's a
    heuristic call, not an agent extraction."""
    if not row:
        return ""
    species = row.get("species") or "unspecified"
    if species == "unspecified":
        return _badge("sp?", "gray")
    label = species
    if row.get("species_inferred"):
        label = f"{species}†"
    return _badge(label, _SPECIES_KIND.get(species, "gray"))


def _species_counter(rows: list[dict[str, Any]]) -> str:
    """Header counter: 'Human: 3 · Mouse: 2 · Unspecified: 5'."""
    if not rows:
        return ""
    tally: dict[str, int] = {}
    for r in rows:
        sp = r.get("species") or "unspecified"
        tally[sp] = tally.get(sp, 0) + 1
    # Order: known species first by count, unspecified last.
    known = sorted(
        ((k, v) for k, v in tally.items() if k != "unspecified"),
        key=lambda kv: (-kv[1], kv[0]),
    )
    unspecified = tally.get("unspecified", 0)
    parts = [f"{k.capitalize()}: {v}" for k, v in known]
    if unspecified:
        parts.append(f"Unspecified: {unspecified}")
    if not parts:
        return ""
    return f"<div class='species-counter'>{' · '.join(parts)}</div>"


_MODULATION_KIND = {
    "cell_state_induced": "lavender",
    "tissue_restricted_surface": "blue",
    "lysosomal_exocytosis": "lavender",
    "dual_localization": "amber",
    "stable_surface_attachment": "green",
    "activation_induced": "lavender",
    "stress_induced": "lavender",
    "disease_state_induced": "red",
    "polarization_dependent": "amber",
    "post_translational_dependent": "lavender",
    "developmental_stage": "blue",
    "none": "gray",
    "other": "gray",
    "unknown": "gray",
}
