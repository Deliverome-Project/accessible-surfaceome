"""Bottom-half section renderers (biology, deterministic, filters, risks, evidence)."""

from __future__ import annotations

import html
from typing import Any

from accessible_surfaceome.agents.surfaceome_v2._render_primitives import (
    _ACC_KIND,
    _CONFIDENCE_KIND,
    _DIRECTION_KIND,
    _GRADE_KIND,
    _MODULATION_KIND,
    _PRESENCE_KIND,
    _SEVERITY_KIND,
    _TIER_KIND,
    _badge,
    _evi_chip_row,
    _species_badge,
    _species_counter,
    _src_link,
)


# ---------------------------------------------------------------------------
# Section 2 — Biological context
# ---------------------------------------------------------------------------


def _render_expression(row: dict[str, Any]) -> str:
    cell_states = ", ".join(row.get("cell_states") or [])
    disease = row.get("disease_context", "—")
    label = row.get("disease_label")
    disease_disp = f"{disease} ({label})" if label else disease
    return (
        f"<tr>"
        f"<td><strong>{html.escape(row.get('tissue') or '—')}</strong></td>"
        f"<td class='small'>{html.escape(row.get('cell_type') or '—')}</td>"
        f"<td>{_species_badge(row)}</td>"
        f"<td>{_badge(row.get('present', '—'), _PRESENCE_KIND.get(row.get('present') or '', 'gray'))}</td>"
        f"<td>{_badge(disease_disp, 'gray')}</td>"
        f"<td class='small'>{html.escape(cell_states)}</td>"
        f"<td>{_evi_chip_row(row.get('cited_evidence_ids') or [])}</td>"
        f"</tr>"
    )


def _render_subcellular(s: dict[str, Any]) -> str:
    primary = s.get("primary_compartment") or "—"
    dual = s.get("dual_localization") or []
    subdomains = s.get("membrane_subdomains") or []
    dual_html = (
        "".join(
            f"<li>{html.escape(d.get('compartment', '—'))}"
            + (f" — {html.escape(d.get('condition'))}" if d.get("condition") else "")
            + (
                f" (fraction ~{d.get('fraction_estimate')})"
                if d.get("fraction_estimate") is not None
                else ""
            )
            + f" {_evi_chip_row(d.get('cited_evidence_ids') or [])}</li>"
            for d in dual
        )
        or "<li class='muted small'>none</li>"
    )
    sub_html = (
        "".join(
            f"<li>{html.escape(sd.get('subdomain', '—'))} "
            + f"{_evi_chip_row(sd.get('cited_evidence_ids') or [])}</li>"
            for sd in subdomains
        )
        or "<li class='muted small'>none</li>"
    )
    return f"""
    <div class="sub-grid">
      <div class="sub">
        <div class="sub-label">primary compartment</div>
        <div class="sub-val">{_badge(primary, "green" if primary == "plasma_membrane" else "amber")}</div>
      </div>
      <div class="sub wide">
        <div class="sub-label">dual localization</div>
        <ul class="compact-list">{dual_html}</ul>
      </div>
      <div class="sub wide">
        <div class="sub-label">membrane subdomains</div>
        <ul class="compact-list">{sub_html}</ul>
      </div>
    </div>
    """


def _render_anat(a: dict[str, Any]) -> str:
    return f"""
    <div class="anat-card">
      <div class="anat-head">
        {_badge(a.get("orientation", "—"), "blue")}
        {
        _badge(
            "access: " + str(a.get("accessibility_implication", "—")),
            _ACC_KIND.get(a.get("accessibility_implication") or "", "gray"),
        )
    }
      </div>
      <div class="prose-block"><strong>context:</strong> {
        html.escape(a.get("context") or "—")
    }</div>
      <div class="prose-block">{html.escape(a.get("rationale") or "—")}</div>
      <div class="citations">{_evi_chip_row(a.get("cited_evidence_ids") or [])}</div>
    </div>
    """


def _render_modulation(m: dict[str, Any]) -> str:
    category = m.get("category") or "—"
    sub_chips: list[str] = []
    if m.get("category_other_label"):
        sub_chips.append(_badge("other: " + m["category_other_label"], "gray"))
    if m.get("cell_state_trigger"):
        sub_chips.append(_badge("trigger: " + m["cell_state_trigger"], "lavender"))
    if m.get("restricted_lineage"):
        sub_chips.append(_badge("lineage: " + m["restricted_lineage"], "blue"))
    if m.get("dual_loc_partner_compartment"):
        sub_chips.append(
            _badge("partner: " + m["dual_loc_partner_compartment"], "amber")
        )
    return f"""
    <div class="mod-card">
      <div class="mod-head">
        {_badge(category, _MODULATION_KIND.get(category, "gray"))}
        {_species_badge(m)}
        {"".join(sub_chips)}
      </div>
      <div class="mod-states">
        <div class="state-cell">
          <div class="state-label">baseline</div>
          <div class="state-val">{html.escape(m.get("baseline_context") or "—")}</div>
        </div>
        <div class="state-arrow">→</div>
        <div class="state-cell">
          <div class="state-label">modulating state</div>
          <div class="state-val">{html.escape(m.get("modulating_state") or "—")}</div>
        </div>
      </div>
      <div class="quote-label">change</div>
      <div class="prose-block">{html.escape(m.get("change") or "—")}</div>
      <div class="quote-label">accessibility implication</div>
      <div class="prose-block">{html.escape(m.get("accessibility_implication") or "—")}</div>
      <div class="citations">{_evi_chip_row(m.get("cited_evidence_ids") or [])}</div>
    </div>
    """


def _render_biological_context(record: dict[str, Any]) -> str:
    bc = record.get("biological_context") or {}
    expression = bc.get("expression") or []
    sub = bc.get("subcellular_localization") or {}
    anat = bc.get("anatomical_accessibility") or []
    mods = bc.get("accessibility_modulation") or []

    expression_html = (
        "<table class='compact'><thead><tr><th>tissue</th><th>cell type</th>"
        "<th>species</th><th>presence</th><th>disease</th>"
        "<th>cell states</th><th>cites</th>"
        "</tr></thead><tbody>"
        + "".join(_render_expression(r) for r in expression)
        + "</tbody></table>"
        if expression
        else "<em class='muted'>no expression rows</em>"
    )
    # Schema 2.5.0 retired the standalone cell_states block — single-
    # context state observations now live inside accessibility_modulation
    # as rows with baseline_context=None + modulating_state=None. The
    # viewer no longer renders a separate "Cell states" subsection.
    anat_html = (
        "".join(_render_anat(a) for a in anat)
        if anat
        else "<em class='muted'>no anatomical-accessibility observations</em>"
    )
    mods_html = (
        "".join(_render_modulation(m) for m in mods)
        if mods
        else "<em class='muted'>no accessibility-modulation observations</em>"
    )

    return f"""
    <section class="block">
      <h2>Section 2 — Biological context</h2>

      <h3>Expression ({len(expression)})</h3>
      {_species_counter(expression)}
      {expression_html}

      <h3>Subcellular localization</h3>
      {_render_subcellular(sub)}

      <h3>Anatomical accessibility ({len(anat)})</h3>
      {anat_html}

      <h3>Accessibility modulation ({len(mods)})</h3>
      {_species_counter(mods)}
      {mods_html}
    </section>
    """


# ---------------------------------------------------------------------------
# Section 3 — Deterministic features
# ---------------------------------------------------------------------------


def _render_deterministic(record: dict[str, Any]) -> str:
    det = record.get("deterministic_features") or {}
    ct = det.get("canonical_topology") or {}
    struct = det.get("structure") or {}
    paralogs = det.get("paralogs") or []
    orthos = det.get("orthologs") or {}
    o_counts = {sp: len(orthos.get(sp) or []) for sp in ("mouse", "cynomolgus")}
    return f"""
    <section class="block">
      <h2>Section 3 — Deterministic features</h2>
      <div class="sub-grid">
        <div class="sub">
          <div class="sub-label">TM helix count</div>
          <div class="sub-val big">{ct.get("tm_helix_count", "—")}</div>
        </div>
        <div class="sub">
          <div class="sub-label">ECD length (aa)</div>
          <div class="sub-val big">{ct.get("ecd_length_residues", "—")}</div>
        </div>
        <div class="sub">
          <div class="sub-label">ICD length (aa)</div>
          <div class="sub-val big">{ct.get("icd_length_residues", "—")}</div>
        </div>
        <div class="sub">
          <div class="sub-label">N / C terminus</div>
          <div class="sub-val">
            {html.escape(ct.get("n_terminal_orientation", "—"))} /
            {html.escape(ct.get("c_terminal_orientation", "—"))}
          </div>
        </div>
        <div class="sub">
          <div class="sub-label">AFDB structure</div>
          <div class="sub-val">{html.escape(struct.get("afdb_id") or "—")}</div>
          <div class="sub-sub">
            mean pLDDT {struct.get("ecd_mean_plddt", "—")} ·
            disorder {struct.get("ecd_disordered_fraction", "—")}
          </div>
        </div>
        <div class="sub">
          <div class="sub-label">orthologs (m / c)</div>
          <div class="sub-val">{o_counts["mouse"]} / {o_counts["cynomolgus"]}</div>
        </div>
        <div class="sub">
          <div class="sub-label">paralogs</div>
          <div class="sub-val big">{len(paralogs)}</div>
        </div>
      </div>
    </section>
    """


# ---------------------------------------------------------------------------
# Section 4 — Filters
# ---------------------------------------------------------------------------


def _render_filters(record: dict[str, Any]) -> str:
    f = record.get("filters") or {}

    def _kv(k: str, v: Any, kind: str = "gray") -> str:
        return (
            f'<div class="filter-row">'
            f'<span class="filter-key">{html.escape(k)}</span>'
            f"{_badge(str(v) if v is not None else '—', kind)}"
            f"</div>"
        )

    rows = [
        _kv(
            "surface_accessibility",
            f.get("surface_accessibility"),
            _ACC_KIND.get(f.get("surface_accessibility") or "", "gray"),
        ),
        _kv(
            "evidence_grade",
            f.get("evidence_grade"),
            _GRADE_KIND.get(f.get("evidence_grade") or "", "gray"),
        ),
        _kv(
            "confidence",
            f.get("confidence"),
            _CONFIDENCE_KIND.get(f.get("confidence") or "", "gray"),
        ),
        _kv("subcategory", f.get("subcategory")),
        _kv("expression_level", f.get("expression_level")),
        _kv("expression_breadth", f.get("expression_breadth")),
        _kv("surface_specificity", f.get("surface_specificity")),
        _kv("evidence_density", f.get("evidence_density")),
        _kv("ecd_accessibility_class", f.get("ecd_accessibility_class")),
        _kv("has_shed_form", f.get("has_shed_form")),
        _kv("has_secreted_form", f.get("has_secreted_form")),
        _kv("has_restricted_subdomain", f.get("has_restricted_subdomain")),
        _kv("has_epitope_masking", f.get("has_epitope_masking")),
        _kv("requires_coreceptor", f.get("requires_coreceptor_for_expression")),
        _kv("n-term extracellular", f.get("n_term_extracellular")),
        _kv("c-term extracellular", f.get("c_term_extracellular")),
        _kv("mouse ECD %id", f.get("mouse_ortholog_ecd_pct_identity")),
        _kv("cyno ECD %id", f.get("cyno_ortholog_ecd_pct_identity")),
        _kv("max paralog ECD %id", f.get("max_paralog_ecd_pct_identity")),
    ]
    return f"""
    <section class="block">
      <h2>Section 4 — Filters (catalog rollups)</h2>
      <div class="filters-grid">{"".join(rows)}</div>
    </section>
    """


# ---------------------------------------------------------------------------
# Section 5 — Accessibility risks
# ---------------------------------------------------------------------------


def _render_risks(record: dict[str, Any]) -> str:
    r = record.get("accessibility_risks") or {}

    def _present_chip(rec: dict[str, Any], label: str) -> str:
        present = rec.get("present")
        sev = rec.get("severity") or "unclear"
        strength = rec.get("evidence_strength") or "unknown"
        kind = "red" if present else "gray"
        return (
            f"<div class='risk-row'>"
            f"<div class='risk-label'>{label}</div>"
            f"{_badge('present' if present else 'absent', kind)}"
            f"{_badge('severity: ' + sev, _SEVERITY_KIND.get(sev, 'gray'))}"
            f"{_badge('strength: ' + strength, 'gray')}"
            f"</div>"
            + (
                f"<div class='risk-detail'>{html.escape(rec.get('mechanism') or '')}</div>"
                if rec.get("mechanism")
                else ""
            )
            + (
                f"<div class='risk-detail'>sheddase: {html.escape(rec.get('sheddase_if_known') or '')}</div>"
                if rec.get("sheddase_if_known")
                else ""
            )
            + f"<div class='citations'>{_evi_chip_row(rec.get('cited_evidence_ids') or [])}</div>"
        )

    co = r.get("co_receptor_requirements") or {}
    co_html = (
        f"<div class='risk-row'>"
        f"<div class='risk-label'>co-receptor</div>"
        f"{_badge(co.get('surface_expression_dependency', '—'), 'amber')}"
        f"{_badge('basis: ' + str(co.get('evidence_basis', '—')), 'gray')}"
        f"</div>"
        f"<div class='risk-detail'>partners: {html.escape(', '.join(co.get('partners') or []) or '—')}</div>"
        f"<div class='risk-detail'>{html.escape(co.get('rationale') or '—')}</div>"
        f"<div class='citations'>{_evi_chip_row(co.get('cited_evidence_ids') or [])}</div>"
    )

    em = r.get("epitope_masking") or {}
    em_html = (
        f"<div class='risk-row'>"
        f"<div class='risk-label'>epitope masking</div>"
        f"{_badge('present' if em.get('present') else 'absent', 'red' if em.get('present') else 'gray')}"
        f"{_badge('mechanism: ' + str(em.get('mechanism_type', '—')), 'amber')}"
        f"{_badge('severity: ' + str(em.get('severity', '—')), _SEVERITY_KIND.get(em.get('severity') or '', 'gray'))}"
        f"</div>"
        + (
            f"<div class='risk-detail'>{html.escape(em.get('description') or '')}</div>"
            if em.get("description")
            else ""
        )
        + f"<div class='citations'>{_evi_chip_row(em.get('cited_evidence_ids') or [])}</div>"
    )

    rs = r.get("restricted_subdomain") or {}
    rs_html = (
        f"<div class='risk-row'>"
        f"<div class='risk-label'>restricted subdomain</div>"
        f"{_badge('present' if rs.get('present') else 'absent', 'red' if rs.get('present') else 'gray')}"
        f"{_badge('domain: ' + str(rs.get('domain', '—')), 'amber')}"
        f"{_badge('severity: ' + str(rs.get('severity', '—')), _SEVERITY_KIND.get(rs.get('severity') or '', 'gray'))}"
        f"</div>"
        + (
            f"<div class='risk-detail'>{html.escape(rs.get('rationale') or '')}</div>"
            if rs.get("rationale")
            else ""
        )
        + f"<div class='citations'>{_evi_chip_row(rs.get('cited_evidence_ids') or [])}</div>"
    )

    ecd = r.get("ecd_size_assessment") or {}
    ecd_html = (
        f"<div class='risk-row'>"
        f"<div class='risk-label'>ECD size assessment</div>"
        f"{_badge(ecd.get('class') or '—', 'blue')}"
        f"</div>"
        + (
            f"<div class='risk-detail'>{html.escape(ecd.get('rationale') or '')}</div>"
            if ecd.get("rationale")
            else ""
        )
    )

    return f"""
    <section class="block">
      <h2>Section 5 — Accessibility risks</h2>
      <div class="risks-grid">
        <div class="risk-card">{_present_chip(r.get("shed_form") or {}, "shed form")}</div>
        <div class="risk-card">{_present_chip(r.get("secreted_form") or {}, "secreted form")}</div>
        <div class="risk-card">{em_html}</div>
        <div class="risk-card">{rs_html}</div>
        <div class="risk-card">{co_html}</div>
        <div class="risk-card">{ecd_html}</div>
      </div>
    </section>
    """


# ---------------------------------------------------------------------------
# Section 6 — Evidence ledger
# ---------------------------------------------------------------------------


def _render_evidence_card(e: dict[str, Any], bundle: dict[str, Any] | None) -> str:
    """Render one promoted Evidence row.

    Post-promotion the verbatim quote(s) live under ``spans[]`` —
    ``EvidenceSpan`` objects with ``quote``, ``source.source_id``,
    ``section``, ``figure_or_table_id``. Most rows carry one span;
    multi-span Evidence (when one claim is anchored to multiple
    passages) gets each span rendered as its own quote block.
    """

    safe_id = html.escape(e.get("evidence_id", "—"))
    anchored = e.get("entailment_verified")
    anchored_badge = (
        _badge("anchored", "green") if anchored else _badge("UNANCHORED", "red")
    )
    badges = "".join(
        [
            _badge(e.get("claim_type", "—"), "blue"),
            _badge(e.get("evidence_type", "—"), "lavender"),
            _badge(
                e.get("evidence_tier", "—"),
                _TIER_KIND.get(e.get("evidence_tier") or "", "gray"),
            ),
            _badge(
                e.get("direction", "—"),
                _DIRECTION_KIND.get(e.get("direction") or "", "gray"),
            ),
            _badge(
                "conf: " + str(e.get("confidence", "—")),
                _CONFIDENCE_KIND.get(e.get("confidence") or "", "gray"),
            ),
            anchored_badge,
        ]
    )

    spans = e.get("spans") or []
    if not spans:
        # Defensive: surface the missing-span case explicitly rather than
        # silently rendering an empty quote block. Shouldn't happen post-
        # promote_claim, but check makes a broken record visible at QC time.
        spans_html = (
            "<div class='quote-label'>verbatim quote</div>"
            "<blockquote class='quote'><em>"
            "(no spans on this Evidence row — promote_claim may have "
            "produced an unanchored record)"
            "</em></blockquote>"
        )
        src_chip = (
            f"<span class='src'>{html.escape(str(e.get('source_id') or '—'))}</span>"
        )
        section_chip = html.escape(e.get("section") or "—")
    else:
        # One header chip per source — usually one, but allow multi-source.
        seen_sources: list[str] = []
        for sp in spans:
            sid = (sp.get("source") or {}).get("source_id") or "—"
            if sid not in seen_sources:
                seen_sources.append(sid)
        src_chip = " ".join(_src_link(sid, bundle=bundle) for sid in seen_sources)
        # Section / figure tag (use the first span's; rare to differ across spans).
        first = spans[0]
        section = first.get("section") or "—"
        figure = first.get("figure_or_table_id")
        section_chip = html.escape(section) + (
            f" · <code>{html.escape(str(figure))}</code>" if figure else ""
        )
        # Render each span as its own quote block (most Evidence has one).
        block_pieces: list[str] = []
        for i, sp in enumerate(spans, start=1):
            quote = html.escape(sp.get("quote") or "")
            label = (
                f"verbatim quote {i}/{len(spans)}"
                if len(spans) > 1
                else "verbatim quote"
            )
            block_pieces.append(
                f"<div class='quote-label'>{label}</div>"
                f"<blockquote class='quote'>{quote}</blockquote>"
            )
        spans_html = "\n".join(block_pieces)

    return f"""
    <article class="evidence-card" id="{safe_id}">
      <header class="evi-header">
        <div class="evi-id-row">
          <span class="evi-id">{safe_id}</span>
          {src_chip}
          <span class="section">{section_chip}</span>
        </div>
        <div class="badges">{badges}</div>
      </header>
      {spans_html}
      <div class="quote-label">agent's claim</div>
      <p class="claim-text">{html.escape(e.get("claim") or "—")}</p>
    </article>
    """


def _render_evidence_section(record: dict[str, Any]) -> str:
    evidence = record.get("evidence") or []
    bundle_proxy = record.get("gene") or {}  # for HPA URL bundle keys
    bundle = {
        "ensembl_gene": bundle_proxy.get("ensembl_gene"),
        "hgnc_symbol": bundle_proxy.get("hgnc_symbol"),
    }
    if not evidence:
        return "<section class='block'><h2>Section 6 — Evidence ledger</h2><em class='muted'>no evidence</em></section>"
    cards = "\n".join(_render_evidence_card(e, bundle) for e in evidence)
    return f"""
    <section class="block">
      <h2>Section 6 — Evidence ledger ({len(evidence)})</h2>
      {cards}
    </section>
    """
