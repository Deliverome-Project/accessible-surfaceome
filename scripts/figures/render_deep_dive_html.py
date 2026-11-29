"""Render a single-file HTML viewer for one surface-annotator record.

Mirrors the look-and-feel of ``docs/evals/triage_agent_reference.html``
(Manrope + Playfair Display + project palette) but reads a real
record from ``data/annotations/<SYMBOL>.json`` and renders the key
fields as sections.

Usage:
    uv run python scripts/figures/render_deep_dive_html.py TGOLN2

Output: ``docs/evals/deep_dive_<symbol>.html`` (single self-contained
file, JSON embedded inline, no external requests except CDN fonts).
"""

from __future__ import annotations

import argparse
import html
import json
import sys
from pathlib import Path

_SCRIPT_DIR = str(Path(__file__).resolve().parent)
if _SCRIPT_DIR not in sys.path:
    sys.path.insert(0, _SCRIPT_DIR)

from _render_deep_dive_template import (  # noqa: E402  # ty: ignore[import-not-found]
    HTML_TEMPLATE,
)

ROOT = Path(__file__).resolve().parents[2]


def _e(s: object) -> str:
    """HTML-escape an arbitrary scalar value."""
    if s is None:
        return "<span class='nil'>—</span>"
    if isinstance(s, bool):
        return "yes" if s else "no"
    return html.escape(str(s))


def _source_link(src: dict) -> str:
    """Build a hyperlink for an evidence span's source."""
    kind = (src.get("source_type") or "").lower()
    sid = src.get("source_id") or ""
    label = f"{kind}:{sid}" if sid else kind
    if kind == "pubmed" and sid:
        url = f"https://pubmed.ncbi.nlm.nih.gov/{sid}/"
    elif kind == "pmc" and sid:
        url = f"https://www.ncbi.nlm.nih.gov/pmc/articles/{sid}/"
    elif kind == "uniprot" and sid:
        url = f"https://www.uniprot.org/uniprotkb/{sid}"
    else:
        return _e(label)
    return f"<a href='{url}' target='_blank' rel='noopener'>{_e(label)}</a>"


def _render_evidence(evidence_list: list[dict]) -> str:
    parts = []
    for ev in evidence_list:
        eid = ev.get("evidence_id", "")
        claim = ev.get("claim", "")
        direction = ev.get("direction", "")
        tier = ev.get("evidence_tier", "")
        etype = ev.get("evidence_type", "")
        confidence = ev.get("confidence", "")
        verified = ev.get("entailment_verified")
        audit_passed = ev.get("entailment_audit_passed")
        warnings = ev.get("validation_warnings") or []
        spans = ev.get("spans") or []
        chips = [
            f"<span class='chip chip-{tier}'>{_e(tier)}</span>",
            f"<span class='chip chip-{direction}'>{_e(direction)}</span>",
            f"<span class='chip'>{_e(etype)}</span>",
            f"<span class='chip'>conf: {_e(confidence)}</span>",
        ]
        # Provenance-status chip — verified / unverified / audit-failed.
        # Unverified primary evidence (spans empty, agent flagged the
        # substring miss in validation_warnings) is the case the TGOLN2
        # record's evi_009 surfaces; treat it as a warning, not a pass.
        if verified is True and audit_passed is False:
            chips.append("<span class='chip chip-warning'>audit failed</span>")
        elif verified is False:
            chips.append("<span class='chip chip-warning'>unverified</span>")
        elif verified is True:
            chips.append("<span class='chip chip-verified'>verified</span>")
        span_links = " · ".join(
            _source_link(sp.get("source") or {})
            for sp in spans
            if (sp.get("source") or {}).get("source_id")
        )
        warning_html = ""
        if warnings:
            warning_html = (
                "<div class='evi-warnings'>"
                + "<strong>Validation warnings:</strong><ul>"
                + "".join(f"<li>{_e(w)}</li>" for w in warnings)
                + "</ul></div>"
            )
        parts.append(f"""
        <div class='evi'>
          <div class='evi-head'>
            <span class='evi-id'>{_e(eid)}</span>
            {" ".join(chips)}
          </div>
          <div class='evi-claim'>{_e(claim)}</div>
          {f"<div class='evi-spans'>Sources: {span_links}</div>" if span_links else "<div class='evi-spans nil'>(no anchored sources)</div>"}
          {warning_html}
        </div>""")
    return "\n".join(parts)


def _render_induced(items: list[dict]) -> str:
    if not items:
        return "<p class='nil'>none documented</p>"
    parts = []
    for it in items:
        kind = it.get("context_kind") or "—"
        desc = it.get("description") or ""
        cells = it.get("cell_context") or "any"
        cited = ", ".join(it.get("cited_evidence_ids") or []) or "—"
        parts.append(f"""
        <div class='induced'>
          <div class='induced-head'><strong>{_e(kind)}</strong> <span class='nil'>· cell context: {_e(cells)}</span></div>
          <p>{_e(desc)}</p>
          <div class='cited'>cited evidence: {_e(cited)}</div>
        </div>""")
    return "\n".join(parts)


def _render_assays(items: list[dict]) -> str:
    if not items:
        return "<p class='nil'>none documented</p>"
    parts = []
    for it in items:
        assay = it.get("assay") or "—"
        species = (it.get("assay_context") or {}).get("species") or "—"
        result = it.get("result") or "—"
        cited = ", ".join(it.get("cited_evidence_ids") or []) or "—"
        parts.append(f"""
        <div class='assay'>
          <div><strong>{_e(assay)}</strong> <span class='nil'>· {_e(species)}</span></div>
          <div>{_e(result)}</div>
          <div class='cited'>cited evidence: {_e(cited)}</div>
        </div>""")
    return "\n".join(parts)


def _format_query(q: object) -> str:
    """Pretty-format a search-log `query` field.

    The schema stores `query` as a structured dict (e.g.
    ``{"symbol_or_acc": "TGOLN2"}`` or ``{"topic_anchors": [...],
    "uniprot_acc": "O43493"}``); render it as readable `key=value` pairs
    rather than Python repr. Pass-through any scalar value as-is.
    """
    if isinstance(q, dict):
        return ", ".join(
            f"{_e(k)}={_e(v) if not isinstance(v, list) else _e('[' + ', '.join(str(x) for x in v) + ']')}"
            for k, v in q.items()
        )
    return _e(q) if q is not None else "—"


def _render_search_log(items: list[dict]) -> str:
    if not items:
        return "<p class='nil'>none</p>"
    rows = []
    for it in items:
        q = it.get("query")
        n = it.get("n_results") if it.get("n_results") is not None else "—"
        # `tool` is the SearchEntry contract field
        # ("gene_lookup" / "gene_literature"). `mode` is the per-tool
        # sub-mode (e.g. "gene2pubmed", "topic_search"). Both are
        # cleaner than the no-op `source` column the earlier renderer
        # dropped in.
        tool = it.get("tool") or "—"
        mode = it.get("mode") or "—"
        rows.append(
            f"<tr><td>{_e(tool)}</td><td>{_e(mode)}</td>"
            f"<td><code>{_format_query(q)}</code></td><td>{_e(n)}</td></tr>"
        )
    return f"""
    <table class='searchlog'>
      <thead><tr><th>tool</th><th>mode</th><th>query</th><th>n_results</th></tr></thead>
      <tbody>{"".join(rows)}</tbody>
    </table>"""


def _render_isoforms(items: list[dict]) -> str:
    if not items:
        return "<p class='nil'>no isoform-level data</p>"
    parts = []
    for it in items:
        iso_id = it.get("isoform_id", "")
        name = it.get("name") or ""
        canonical = "canonical" if it.get("is_canonical") else "alternative"
        length = it.get("length_aa")
        surface = it.get("surface_status", "")
        exposure = it.get("exposure_class", "")
        diff = it.get("differential_from_canonical")
        rationale = it.get("rationale") or ""
        cited = ", ".join(it.get("cited_evidence_ids") or []) or "—"
        diff_chip = (
            "<span class='chip chip-warning'>differs from canonical</span>"
            if diff
            else ""
        )
        parts.append(f"""
        <div class='induced'>
          <div class='induced-head'>
            <strong>{_e(name) or _e(iso_id)}</strong>
            <span class='chip'>{_e(iso_id)}</span>
            <span class='chip'>{_e(canonical)}</span>
            <span class='chip'>{_e(length) if length is not None else "—"} aa</span>
            <span class='chip'>{_e(surface)}</span>
            <span class='chip'>{_e(exposure)}</span>
            {diff_chip}
          </div>
          <p>{_e(rationale)}</p>
          <div class='cited'>cited evidence: {_e(cited)}</div>
        </div>""")
    return "\n".join(parts)


def _render_orthology(items: list[dict]) -> str:
    if not items:
        return "<p class='nil'>no ortholog records</p>"
    parts = []
    for it in items:
        species = it.get("species", "")
        sym = it.get("ortholog_gene_symbol") or "—"
        acc = it.get("ortholog_uniprot_acc") or "—"
        pid = it.get("percent_identity")
        otype = it.get("orthology_type") or "—"
        concordant = it.get("surface_concordant_with_human")
        notes = it.get("notes") or ""
        cited = ", ".join(it.get("cited_evidence_ids") or []) or "—"
        concordant_label = (
            "concordant"
            if concordant is True
            else "discordant"
            if concordant is False
            else "unknown"
        )
        parts.append(f"""
        <div class='induced'>
          <div class='induced-head'>
            <strong>{_e(species)}</strong>
            <span class='chip'>{_e(sym)} ({_e(acc)})</span>
            <span class='chip'>{_e(otype)}</span>
            <span class='chip'>{_e(pid) if pid is not None else "—"}% id</span>
            <span class='chip chip-{concordant_label}'>{_e(concordant_label)}</span>
          </div>
          <p>{_e(notes)}</p>
          <div class='cited'>cited evidence: {_e(cited)}</div>
        </div>""")
    return "\n".join(parts)


def _render_risk_flags(items: list[dict]) -> str:
    if not items:
        return "<p class='nil'>no risk flags documented</p>"
    parts = []
    for it in items:
        kind = it.get("kind", "")
        severity = it.get("severity", "")
        desc = it.get("description") or ""
        cited = ", ".join(it.get("cited_evidence_ids") or []) or "—"
        parts.append(f"""
        <div class='induced'>
          <div class='induced-head'>
            <strong>{_e(kind)}</strong>
            <span class='chip chip-warning'>{_e(severity)}</span>
          </div>
          <p>{_e(desc)}</p>
          <div class='cited'>cited evidence: {_e(cited)}</div>
        </div>""")
    return "\n".join(parts)


def _render_db_comparison(d: dict, in_universe: object) -> str:
    rows = []
    for col in (
        "uniprot_query",
        "go",
        "hpa",
        "surfy",
        "cspa",
        "deeptmhmm",
        "compartments",
        "patent_handle",
    ):
        v = d.get(col)
        if v is True:
            cell = "<span class='chip chip-supports'>yes</span>"
        elif v is False:
            cell = "<span class='chip chip-refutes'>no</span>"
        else:
            cell = "<span class='nil'>—</span>"
        rows.append(f"<tr><td>{_e(col)}</td><td>{cell}</td></tr>")
    n_votes = d.get("n_sources_voting_surface")
    universe_chip = (
        "<span class='chip chip-supports'>yes</span>"
        if in_universe is True
        else "<span class='chip chip-refutes'>no</span>"
        if in_universe is False
        else "<span class='nil'>unknown</span>"
    )
    return f"""
    <dl class='kv'>
      <dt>n_sources_voting_surface</dt><dd>{_e(n_votes)}</dd>
      <dt>in_candidate_universe</dt><dd>{universe_chip}</dd>
    </dl>
    <table class='searchlog' style='margin-top:14px;'>
      <thead><tr><th>source</th><th>vote</th></tr></thead>
      <tbody>{"".join(rows)}</tbody>
    </table>"""


def render(symbol: str) -> str:
    json_path = ROOT / "data" / "annotations" / f"{symbol}.json"
    if not json_path.exists():
        raise FileNotFoundError(json_path)
    d = json.loads(json_path.read_text())

    gene = d["gene"]
    pf = d["protein_features"]
    tb = d["targetability"]
    sb = d["surface_biology"]
    ecd = sb.get("extracellular_domain") or {}

    return HTML_TEMPLATE.format(
        symbol=_e(gene["hgnc_symbol"]),
        schema_version=_e(d.get("schema_version", "")),
        uniprot_acc=_e(gene.get("uniprot_acc", "")),
        hgnc_id=_e(gene.get("hgnc_id", "")),
        ncbi_gene_id=_e(gene.get("ncbi_gene_id", "")),
        ensembl_gene=_e(gene.get("ensembl_gene", "")),
        canonical_isoform=_e(d.get("canonical_isoform", "")),
        tier=_e(tb.get("tier", "")),
        tldr=_e(tb.get("tldr", "")),
        confidence=_e(d.get("confidence", "")),
        triage_signal=_e(d.get("triage_signal", "")),
        model_path=_e(d.get("model_path", "")),
        n_evi=len(d.get("evidence") or []),
        n_primary=_e(d.get("primary_evidence_count", 0)),
        n_secondary=_e(d.get("secondary_evidence_count", 0)),
        rationale=_e(d.get("rationale", "")),
        confidence_reasoning=_e(d.get("confidence_reasoning", "")),
        surface_status=_e(sb.get("surface_status", "")),
        topology=_e(sb.get("topology", "")),
        anchor_type=_e(sb.get("anchor_type", "")),
        exposure_class=_e(sb.get("exposure_class", "")),
        ecd_size=_e(ecd.get("size_aa")),
        ecd_access=_e(ecd.get("accessibility")),
        ecd_notes=_e(ecd.get("notes", "")),
        shedding=_e(sb.get("shedding_documented")),
        induced_html=_render_induced(sb.get("induced_presentation") or []),
        assays_html=_render_assays(sb.get("surface_localization_assays") or []),
        protein_length=_e(pf.get("protein_length_aa")),
        tm_count=_e(pf.get("tm_domain_count")),
        signal_peptide=_e(pf.get("signal_peptide")),
        topology_string=_e(pf.get("topology_string", "")),
        uniprot_keywords=_e(", ".join(pf.get("uniprot_keywords") or [])),
        surfy_score=_e(pf.get("surfy_ml_score")),
        almen=_e(pf.get("almen_main_class", "")),
        cd_designation=_e(pf.get("cd_designation")),
        evidence_html=_render_evidence(d.get("evidence") or []),
        search_html=_render_search_log(d.get("search_log") or []),
        isoforms_html=_render_isoforms(d.get("isoform_accessibility") or []),
        orthology_html=_render_orthology(d.get("orthology") or []),
        risk_html=_render_risk_flags(d.get("risk_flags") or []),
        db_compare_html=_render_db_comparison(
            sb.get("db_comparison") or {},
            d.get("in_candidate_universe"),
        ),
        raw_json=_e(json.dumps(d, indent=2)),
        n_chars=len(json.dumps(d)),
    )


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("symbol", help="HGNC symbol (e.g. TGOLN2)")
    p.add_argument(
        "-o",
        "--output",
        type=Path,
        default=None,
        help="Output HTML path (default: docs/evals/deep_dive_<symbol>.html)",
    )
    args = p.parse_args()

    out = args.output or (
        ROOT / "docs" / "evals" / f"deep_dive_{args.symbol.lower()}.html"
    )
    out.parent.mkdir(parents=True, exist_ok=True)
    # Strip trailing whitespace per-line to satisfy the pre-commit
    # trailing-whitespace hook — easier than chasing every f-string
    # interpolation that leaves a stray space at end-of-line.
    rendered = (
        "\n".join(line.rstrip() for line in render(args.symbol).splitlines()) + "\n"
    )
    out.write_text(rendered)
    print(f"wrote {out}")


if __name__ == "__main__":
    main()
