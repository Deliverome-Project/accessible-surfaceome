"""Render a v2 SurfaceomeRecord JSON dump as a single self-contained QC HTML.

Usage:

    uv run python -m accessible_surfaceome.agents.surfaceome_v2.render_html \\
        .runs/surfaceome_v2_GPR75.json

Writes ``<input>.html`` next to the input JSON. No external assets.

The viewer is organized as a full QC pass over a v1.0.0 SurfaceomeRecord:

* Top banner: gene + identifiers + verdict (surface_accessibility,
  evidence_grade, confidence, subcategory) + total spend (info only).
* Section 0 — Executive summary (B synthesizer prose).
* Section 1 — Surface Evidence: evidence_grade + grade_rationale,
  methods[] cards (with antibody table + expression_observations),
  non_surface_expression[] (the RNA / bulk-protein bucket that prevents
  expression from being misread as accessibility),
  contradicting_evidence[].
* Section 2 — Biological Context: expression[], cell_states[],
  subcellular_localization (primary_compartment + dual_localization[]
  + membrane_subdomains[]), anatomical_accessibility[],
  accessibility_modulation[] (the heaviest — colored by ModulationCategory).
* Section 3 — Deterministic features (canonical_topology, structure,
  orthologs/paralogs counts).
* Section 4 — Filters rollups (catalog-facing flat fields).
* Section 5 — Accessibility risks (shed, secreted, epitope masking,
  restricted subdomain, co-receptor, ECD assessment).
* Section 6 — Evidence ledger (one card per Evidence row with the
  verbatim quote, classifications, and source link).
* Confidence + reasoning footer.

Every ``cited_evidence_ids`` chip is a hyperlink to the matching
Evidence card in Section 6, so the user can click through from any
block-level field straight to the supporting quote.
"""

from __future__ import annotations

import html
import json
import sys
from pathlib import Path
from typing import Any


from accessible_surfaceome.agents.surfaceome_v2._render_css import (
    _CSS as _CSS,
)
from accessible_surfaceome.agents.surfaceome_v2._render_primitives import (
    _ACC_KIND as _ACC_KIND,
    _CONFIDENCE_KIND as _CONFIDENCE_KIND,
    _DIRECTION_KIND as _DIRECTION_KIND,
    _GRADE_KIND as _GRADE_KIND,
    _MODULATION_KIND as _MODULATION_KIND,
    _PRESENCE_KIND as _PRESENCE_KIND,
    _RELEVANCE_KIND as _RELEVANCE_KIND,
    _SEVERITY_KIND as _SEVERITY_KIND,
    _SPECIES_KIND as _SPECIES_KIND,
    _TIER_KIND as _TIER_KIND,
    _badge as _badge,
    _evi_chip as _evi_chip,
    _evi_chip_row as _evi_chip_row,
    _source_url as _source_url,
    _species_badge as _species_badge,
    _species_counter as _species_counter,
    _src_link as _src_link,
)
from accessible_surfaceome.agents.surfaceome_v2._render_sections_bottom import (
    _render_anat as _render_anat,
    _render_biological_context as _render_biological_context,
    _render_deterministic as _render_deterministic,
    _render_evidence_card as _render_evidence_card,
    _render_evidence_section as _render_evidence_section,
    _render_expression as _render_expression,
    _render_filters as _render_filters,
    _render_modulation as _render_modulation,
    _render_risks as _render_risks,
    _render_subcellular as _render_subcellular,
)
from accessible_surfaceome.agents.surfaceome_v2._render_sections_top import (
    _EXPRESSION_SYSTEM_KIND as _EXPRESSION_SYSTEM_KIND,
    _PHASE_KIND as _PHASE_KIND,
    _SP_SOURCE_KIND as _SP_SOURCE_KIND,
    _render_antibody as _render_antibody,
    _render_banner as _render_banner,
    _render_confidence as _render_confidence,
    _render_contradiction as _render_contradiction,
    _render_executive_summary as _render_executive_summary,
    _render_method_card as _render_method_card,
    _render_nse as _render_nse,
    _render_overexpression as _render_overexpression,
    _render_surface_evidence as _render_surface_evidence,
    _render_timing_section as _render_timing_section,
)


# ---------------------------------------------------------------------------
# Top-level render
# ---------------------------------------------------------------------------


def render_html(record: dict[str, Any]) -> str:
    gene = record.get("gene") or {}
    title = f"surfaceome_v2 · {gene.get('hgnc_symbol', '?')}"
    body = "\n".join(
        [
            _render_banner(record),
            _render_executive_summary(record),
            _render_confidence(record),
            _render_timing_section(record),
            _render_surface_evidence(record),
            _render_biological_context(record),
            _render_deterministic(record),
            _render_filters(record),
            _render_risks(record),
            _render_evidence_section(record),
        ]
    )
    return f"""<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <title>{html.escape(title)}</title>
  <style>{_CSS}</style>
</head>
<body>
<main>
  {body}
  <footer>
    surfaceome_v2 QC viewer · schema {html.escape(record.get("schema_version", "—"))} ·
    {len(record.get("evidence") or [])} evidence rows
  </footer>
</main>
</body>
</html>
"""


def main(argv: list[str] | None = None) -> int:
    args = sys.argv[1:] if argv is None else argv
    if not args:
        print(
            "usage: python -m accessible_surfaceome.agents.surfaceome_v2.render_html "
            "<surfaceome_v2_record.json> [<out.html>]",
            file=sys.stderr,
        )
        return 2
    in_path = Path(args[0])
    if not in_path.exists():
        print(f"input not found: {in_path}", file=sys.stderr)
        return 1
    out_path = Path(args[1]) if len(args) > 1 else in_path.with_suffix(".html")
    record = json.loads(in_path.read_text())
    out_path.write_text(render_html(record))
    print(f"wrote {out_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
