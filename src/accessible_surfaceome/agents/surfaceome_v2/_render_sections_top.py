"""Top-half section renderers (banner, summary, timing, surface evidence)."""

from __future__ import annotations

import html
from datetime import datetime
from typing import Any

from accessible_surfaceome.agents.surfaceome_v2._render_primitives import (
    _ACC_KIND,
    _CONFIDENCE_KIND,
    _GRADE_KIND,
    _PRESENCE_KIND,
    _RELEVANCE_KIND,
    _SEVERITY_KIND,
    _badge,
    _evi_chip_row,
    _species_badge,
)


# ---------------------------------------------------------------------------
# Top banner
# ---------------------------------------------------------------------------


def _render_banner(record: dict[str, Any]) -> str:
    gene = record.get("gene") or {}
    symbol = html.escape(gene.get("hgnc_symbol") or "—")
    uniprot = html.escape(gene.get("uniprot_acc") or "—")
    hgnc = html.escape(gene.get("hgnc_id") or "—")
    ensembl = html.escape(gene.get("ensembl_gene") or "—")
    ncbi = html.escape(str(gene.get("ncbi_gene_id") or "—"))

    es = record.get("executive_summary") or {}
    accessibility = es.get("surface_accessibility") or "unknown"
    subcategory = es.get("subcategory") or "—"
    conf = record.get("confidence") or "unknown"
    se = record.get("surface_evidence") or {}
    grade = se.get("evidence_grade") or "—"

    n_evi = record.get("evidence_count", 0)
    n_primary = record.get("primary_evidence_count", 0)
    n_secondary = record.get("secondary_evidence_count", 0)

    ts_raw = record.get("record_generated_at") or ""
    try:
        ts_disp = datetime.fromisoformat(ts_raw.replace("Z", "+00:00")).strftime(
            "%Y-%m-%d %H:%M UTC"
        )
    except ValueError, AttributeError:
        ts_disp = ts_raw or "—"

    return f"""
    <header class="record-banner">
      <h1>{symbol}</h1>
      <div class="id-row">
        <span class="id"><span class="id-key">UniProt</span> {uniprot}</span>
        <span class="id"><span class="id-key">HGNC</span> {hgnc}</span>
        <span class="id"><span class="id-key">Ensembl</span> {ensembl}</span>
        <span class="id"><span class="id-key">NCBI</span> {ncbi}</span>
      </div>
      <div class="verdict-row">
        <div class="verdict">
          <div class="verdict-label">surface accessibility</div>
          <div class="verdict-val">{_badge(accessibility, _ACC_KIND.get(accessibility, "gray"))}</div>
        </div>
        <div class="verdict">
          <div class="verdict-label">evidence grade</div>
          <div class="verdict-val">{_badge(grade, _GRADE_KIND.get(grade, "gray"))}</div>
        </div>
        <div class="verdict">
          <div class="verdict-label">confidence</div>
          <div class="verdict-val">{_badge(conf, _CONFIDENCE_KIND.get(conf, "gray"))}</div>
        </div>
        <div class="verdict">
          <div class="verdict-label">subcategory</div>
          <div class="verdict-val">{_badge(subcategory, "blue")}</div>
        </div>
        <div class="verdict">
          <div class="verdict-label">evidence rows</div>
          <div class="verdict-val big">{n_evi}</div>
          <div class="verdict-sub">{n_primary} primary · {n_secondary} secondary</div>
        </div>
        <div class="verdict">
          <div class="verdict-label">generated</div>
          <div class="verdict-val small">{html.escape(ts_disp)}</div>
          <div class="verdict-sub">{html.escape(record.get("model_path", "—"))}</div>
        </div>
      </div>
    </header>
    """


# ---------------------------------------------------------------------------
# Section 0 — Executive summary
# ---------------------------------------------------------------------------


def _render_executive_summary(record: dict[str, Any]) -> str:
    es = record.get("executive_summary") or {}
    if not es:
        return ""
    body_paragraph = html.escape(es.get("one_paragraph") or "—")
    state = html.escape(es.get("state_dependence") or "—")
    grade_summary = html.escape(es.get("evidence_grade_summary") or "—")
    headline_risks = es.get("headline_risks") or []
    risks_html = (
        "<ul class='risks'>"
        + "".join(f"<li>{html.escape(r)}</li>" for r in headline_risks)
        + "</ul>"
        if headline_risks
        else "<em class='muted'>none flagged</em>"
    )
    cited = es.get("cited_evidence_ids") or []
    return f"""
    <section class="block">
      <h2>Executive summary</h2>
      <div class="prose-block">{body_paragraph}</div>
      <div class="sub-grid">
        <div class="sub">
          <div class="sub-label">state dependence</div>
          <div class="sub-val">{state}</div>
        </div>
        <div class="sub">
          <div class="sub-label">evidence grade summary</div>
          <div class="sub-val">{grade_summary}</div>
        </div>
        <div class="sub">
          <div class="sub-label">headline risks</div>
          <div class="sub-val">{risks_html}</div>
        </div>
      </div>
      <div class="citations">{_evi_chip_row(cited)}</div>
    </section>
    """


def _render_confidence(record: dict[str, Any]) -> str:
    conf = record.get("confidence") or "unknown"
    reasoning = html.escape(record.get("confidence_reasoning") or "—")
    return f"""
    <section class="block">
      <h2>Confidence reasoning</h2>
      <div class="prose-block">
        {_badge(conf, _CONFIDENCE_KIND.get(conf, "gray"))}
        <span class="reasoning">{reasoning}</span>
      </div>
    </section>
    """


# ---------------------------------------------------------------------------
# Section 0.5 — Step timeline (per-step wall clock)
# ---------------------------------------------------------------------------


_PHASE_KIND = {
    "plan_trim_select_a1": "blue",
    "plan_trim_select_a2": "lavender",
    "plan_trim_select": "blue",
    "builders_a1": "green",
    "builders_a2": "amber",
    "synthesizer": "red",
    "post": "gray",
}


def _render_timing_section(record: dict[str, Any]) -> str:
    """Section 0.5 — per-step wall-clock breakdown.

    Reads ``record["timing"]`` (list of dicts emitted by
    :class:`TimingRecorder`). Renders a stacked-bar overview (one row
    per phase) above a detail table sorted by elapsed_s descending so
    the bottleneck step is on top. Skips silently when no timing data
    is present.
    """
    rows = record.get("timing") or []
    if not rows:
        return ""

    # Two distinct totals to surface honestly:
    # * sum_steps = sum(elapsed_s) — what we use to compute "% of work"
    #   per phase in the stacked bar (each pixel represents one second
    #   of model/CPU work, regardless of who was waiting on whom).
    # * wall_clock = max(end) - min(start) over all rows — what the
    #   user actually waited for. With concurrency this is < sum_steps.
    sum_steps = sum(float(r.get("elapsed_s", 0.0)) for r in rows) or 1e-9
    wall_clock = float(
        record.get("total_elapsed_s") or record.get("total_step_seconds") or sum_steps
    )
    sum_step_seconds = float(record.get("total_step_seconds") or sum_steps)
    parallelism = (sum_step_seconds / wall_clock) if wall_clock > 0 else 0.0
    # The bar segments use sum_steps as the denominator so phase
    # percentages reflect work allocation; the title shows wall clock.
    total = sum_steps
    total_disp = wall_clock

    # Roll up per phase for the stacked bar — track BOTH elapsed work
    # (for the % bar) AND cost in USD (for the legend) so the reader
    # sees seconds + spend side by side. ``cost_usd`` may be None on
    # non-LLM rows (search/promotion/features/filters), which sum to $0.
    by_phase_seconds: dict[str, float] = {}
    by_phase_cost: dict[str, float] = {}
    for r in rows:
        phase = r.get("phase") or "other"
        by_phase_seconds[phase] = by_phase_seconds.get(phase, 0.0) + float(
            r.get("elapsed_s", 0.0)
        )
        by_phase_cost[phase] = by_phase_cost.get(phase, 0.0) + float(
            r.get("cost_usd") or 0.0
        )
    total_cost = sum(by_phase_cost.values())

    bar_segments: list[str] = []
    legend_items: list[str] = []
    for phase, seconds in sorted(by_phase_seconds.items(), key=lambda kv: -kv[1]):
        pct = 100.0 * seconds / total
        cost = by_phase_cost.get(phase, 0.0)
        cost_pct = (100.0 * cost / total_cost) if total_cost > 0 else 0.0
        kind = _PHASE_KIND.get(phase, "gray")
        bar_segments.append(
            f'<div class="bar-seg badge-{kind}" '
            f'style="width:{pct:.2f}%" '
            f'title="{html.escape(phase)} — {seconds:.1f}s '
            f'({pct:.1f}%) · ${cost:.4f}"></div>'
        )
        legend_items.append(
            f'<span class="bar-legend">'
            f"{_badge(phase, kind)} "
            f'<span class="muted small">{seconds:.1f}s · {pct:.1f}% · '
            f"${cost:.4f}"
            + (f" ({cost_pct:.1f}%)" if total_cost > 0 else "")
            + "</span>"
            "</span>"
        )

    # Detail table — sort slowest first.
    detail_rows: list[str] = []
    for r in sorted(rows, key=lambda x: -float(x.get("elapsed_s", 0.0))):
        elapsed = float(r.get("elapsed_s", 0.0))
        pct = 100.0 * elapsed / total
        n_items = r.get("n_items")
        model = r.get("model") or "—"
        out_tok = r.get("output_tokens")
        in_tok = r.get("input_tokens")
        cost = r.get("cost_usd")
        token_disp = (
            f"{in_tok:,} → {out_tok:,}"
            if (in_tok is not None and out_tok is not None)
            else "—"
        )
        cost_disp = f"${cost:.4f}" if cost is not None else "—"
        items_disp = f"{n_items}" if n_items is not None else "—"
        phase = r.get("phase") or "other"
        phase_kind = _PHASE_KIND.get(phase, "gray")
        detail_rows.append(
            "<tr>"
            f"<td><code>{html.escape(str(r.get('step_name', '?')))}</code></td>"
            f"<td>{_badge(phase, phase_kind)}</td>"
            f"<td class='num'>{elapsed:.2f}s</td>"
            f"<td class='num small'>{pct:.1f}%</td>"
            f"<td class='num small'>{items_disp}</td>"
            f"<td class='small'>{html.escape(model)}</td>"
            f"<td class='num small'>{token_disp}</td>"
            f"<td class='num small'>{cost_disp}</td>"
            "</tr>"
        )

    return f"""
    <section class="block timing-block">
      <h2>Step timeline · {total_disp:.1f}s wall clock · ${total_cost:.4f}
          <span class="muted small">
            (sum-of-steps {sum_step_seconds:.1f}s · parallelism {parallelism:.1f}×)
          </span>
      </h2>
      <div class="timing-bar" role="img"
           aria-label="phase breakdown of {total_disp:.1f}s total runtime">
        {"".join(bar_segments)}
      </div>
      <div class="bar-legend-row">{"".join(legend_items)}</div>
      <details class="timing-detail">
        <summary>per-step detail ({len(rows)} steps, sorted by elapsed)</summary>
        <table class="compact timing-table">
          <thead>
            <tr>
              <th>Step</th><th>Phase</th><th>Elapsed</th><th>%</th>
              <th>Items</th><th>Model</th><th>Tokens (in→out)</th><th>Cost</th>
            </tr>
          </thead>
          <tbody>
            {"".join(detail_rows)}
          </tbody>
        </table>
      </details>
    </section>
    """


# ---------------------------------------------------------------------------
# Section 1 — Surface Evidence
# ---------------------------------------------------------------------------


def _render_antibody(ab: dict[str, Any]) -> str:
    pieces: list[str] = []
    pieces.append(f"<strong>{html.escape(ab.get('name', '—'))}</strong>")
    if ab.get("clone"):
        pieces.append(f"clone {html.escape(ab['clone'])}")
    if ab.get("vendor"):
        pieces.append(html.escape(ab["vendor"]))
    if ab.get("rrid"):
        pieces.append(f"<code>{html.escape(ab['rrid'])}</code>")
    if (
        ab.get("monoclonal_or_polyclonal")
        and ab["monoclonal_or_polyclonal"] != "unknown"
    ):
        pieces.append(html.escape(ab["monoclonal_or_polyclonal"]))
    if ab.get("antibody_epitope_region") and ab["antibody_epitope_region"] != "unknown":
        pieces.append(f"epitope: {html.escape(ab['antibody_epitope_region'])}")
    if ab.get("validation_strategy") and ab["validation_strategy"] not in (
        "none",
        "unknown",
    ):
        pieces.append(
            f"validation: {html.escape(ab['validation_strategy'])} "
            f"({html.escape(ab.get('validation_strength', '—'))})"
        )
    if ab.get("cross_reactivity_notes"):
        pieces.append(f"x-react: {html.escape(ab['cross_reactivity_notes'])}")
    return "<div class='ab'>" + " · ".join(pieces) + "</div>"


# Expression system → badge color. ``endogenous`` is the gold standard
# (green); overexpression and knock-in tag are real but require scrutiny
# (amber); ``mixed`` includes both endogenous and OE in the same panel.
_EXPRESSION_SYSTEM_KIND = {
    "endogenous": "green",
    "overexpression": "amber",
    "knock_in_tag": "amber",
    "mixed": "amber",
    "unknown": "gray",
}

# Overexpression signal peptide source → badge color. Native is real
# evidence (green); exogenous is a known artifact pathway and gets the
# red alarm (a foreign SP forces secretory entry regardless of native
# trafficking — csGRP78 / cell-surface-vimentin failure mode); unspecified
# is the "we don't know" amber default.
_SP_SOURCE_KIND = {
    "native": "green",
    "exogenous": "red",
    "unspecified": "amber",
}


def _render_overexpression(oe: dict[str, Any] | None) -> str:
    """Render the overexpression construct block — visible only when
    a method's expression_system is overexpression / mixed."""
    if oe is None:
        return ""
    sp_source = oe.get("signal_peptide_source") or "unspecified"
    sp_kind = _SP_SOURCE_KIND.get(sp_source, "gray")
    detail_pieces: list[str] = [f"{_badge('SP: ' + sp_source, sp_kind)}"]
    if oe.get("signal_peptide_detail"):
        detail_pieces.append(
            f"<span class='small'>{html.escape(oe['signal_peptide_detail'])}</span>"
        )
    if oe.get("cell_line"):
        detail_pieces.append(
            f"<span class='small'>cell line: <strong>{html.escape(oe['cell_line'])}</strong></span>"
        )
    if oe.get("construct_tag"):
        detail_pieces.append(
            f"<span class='small'>tag: {html.escape(oe['construct_tag'])}</span>"
        )
    return (
        "<div class='oe-block' style='margin-top:.4rem;padding:.4rem .6rem;"
        "border-left:3px solid var(--accent-amber, #c08a3a);"
        "background:rgba(192,138,58,.06);font-size:.88rem;'>"
        "<strong>Overexpression construct:</strong> "
        + " · ".join(detail_pieces)
        + "</div>"
    )


def _render_method_card(m: dict[str, Any]) -> str:
    abs_html = "".join(_render_antibody(ab) for ab in (m.get("antibodies") or []))
    obs_rows = ""
    for obs in m.get("expression_observations") or []:
        obs_rows += (
            f"<tr><td>{html.escape(obs.get('context', '—'))}</td>"
            f"<td>{_species_badge(obs)}</td>"
            f"<td>{_badge(obs.get('sample_type', '—'), 'gray')}</td>"
            f"<td>{_badge(obs.get('level', '—'), _PRESENCE_KIND.get(obs.get('level') or '', 'gray'))}</td>"
            f"<td>{_evi_chip_row(obs.get('cited_evidence_ids') or [])}</td></tr>"
        )
    obs_table = (
        f"<table class='compact'><thead><tr><th>context</th><th>species</th>"
        f"<th>sample</th><th>level</th><th>cites</th></tr></thead>"
        f"<tbody>{obs_rows}</tbody></table>"
        if obs_rows
        else "<em class='muted small'>no expression observations</em>"
    )
    expression_system = m.get("expression_system") or "unknown"
    expression_kind = _EXPRESSION_SYSTEM_KIND.get(expression_system, "gray")
    oe_block = _render_overexpression(m.get("overexpression"))
    return f"""
    <div class="method-card">
      <div class="method-head">
        {_badge(m.get("method_family", "—"), "blue")}
        {_badge(m.get("method_subclass", "—"), "blue")}
        {_badge("perm: " + str(m.get("permeabilization", "—")), "gray")}
        {_badge("system: " + str(expression_system), expression_kind)}
        {_badge(m.get("accessibility_relevance", "—"), _RELEVANCE_KIND.get(m.get("accessibility_relevance") or "", "gray"))}
        {_badge("claim: " + str(m.get("surface_claim_type", "—")), "amber")}
      </div>
      {oe_block}
      <div class="abs">{abs_html or "<em class='muted small'>no antibodies recorded</em>"}</div>
      <div class="obs">{obs_table}</div>
      <div class="citations">{_evi_chip_row(m.get("cited_evidence_ids") or [])}</div>
    </div>
    """


def _render_nse(nse: dict[str, Any]) -> str:
    return (
        f"<tr>"
        f"<td>{html.escape(nse.get('context', '—'))}</td>"
        f"<td>{_badge(nse.get('sample_type', '—'), 'gray')}</td>"
        f"<td>{_badge(nse.get('measurement_type', '—'), 'lavender')}</td>"
        f"<td>{_badge(nse.get('level', '—'), _PRESENCE_KIND.get(nse.get('level') or '', 'gray'))}</td>"
        f"<td>{_evi_chip_row(nse.get('cited_evidence_ids') or [])}</td>"
        f"</tr>"
    )


def _render_contradiction(c: dict[str, Any]) -> str:
    return f"""
    <div class="contra-card">
      <div class="contra-head">
        {_badge(c.get("contradiction_type", "—"), "red")}
        {
        _badge(
            "severity: " + str(c.get("severity_for_surface_accessibility", "—")),
            _SEVERITY_KIND.get(
                c.get("severity_for_surface_accessibility") or "", "gray"
            ),
        )
    }
      </div>
      <div class="prose-block">{html.escape(c.get("claim") or "—")}</div>
      {
        f"<div class='quote-label'>likely explanation</div><div class='prose-block'>{html.escape(c.get('likely_explanation') or '')}</div>"
        if c.get("likely_explanation")
        else ""
    }
      <div class="citations">{_evi_chip_row(c.get("cited_evidence_ids") or [])}</div>
    </div>
    """


def _render_surface_evidence(record: dict[str, Any]) -> str:
    se = record.get("surface_evidence") or {}
    grade = se.get("evidence_grade") or "—"
    rationale = html.escape(se.get("grade_rationale") or "—")
    methods = se.get("methods") or []
    nse = se.get("non_surface_expression") or []
    contras = se.get("contradicting_evidence") or []

    methods_html = (
        "".join(_render_method_card(m) for m in methods)
        if methods
        else "<em class='muted'>no method observations</em>"
    )
    nse_table = (
        "<table class='compact'><thead><tr><th>context</th><th>sample</th>"
        "<th>measurement</th><th>level</th><th>cites</th></tr></thead><tbody>"
        + "".join(_render_nse(n) for n in nse)
        + "</tbody></table>"
        if nse
        else "<em class='muted'>no non-surface expression rows</em>"
    )
    contras_html = (
        "".join(_render_contradiction(c) for c in contras)
        if contras
        else "<em class='muted'>no contradictions recorded</em>"
    )

    return f"""
    <section class="block">
      <h2>Section 1 — Surface evidence</h2>
      <div class="sub-grid">
        <div class="sub">
          <div class="sub-label">evidence grade</div>
          <div class="sub-val">{_badge(grade, _GRADE_KIND.get(grade, "gray"))}</div>
        </div>
        <div class="sub wide">
          <div class="sub-label">grade rationale</div>
          <div class="sub-val">{rationale}</div>
        </div>
      </div>

      <h3>Methods ({len(methods)})</h3>
      {methods_html}

      <h3>Non-surface expression ({len(nse)})</h3>
      <div class="muted small">RNA / bulk-protein / non-fractionated observations — held
      separately so expression isn't read as accessibility.</div>
      {nse_table}

      <h3>Contradicting evidence ({len(contras)})</h3>
      {contras_html}
    </section>
    """
