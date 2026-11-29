"""HTML badge and section renderers for plan-trim-select QC output."""

from __future__ import annotations

import html
from typing import Any

# ---------------------------------------------------------------------------
# Source-id → external URL
# ---------------------------------------------------------------------------


def _source_url(source_id: str, *, bundle: dict[str, Any] | None = None) -> str | None:
    """Best-effort URL for a SourceRef id.

    ``bundle`` (the gene's IdentifierBundle dump) lets us construct
    identifier-shaped URLs for sources that need more than the
    source-id payload: HPA's gene page is
    ``proteinatlas.org/{ensembl_gene}-{hgnc_symbol}`` and needs both
    the Ensembl gene ID and the symbol; passing the bundle keeps the
    renderer source-agnostic. Falls back to a search-keyed URL when
    the bundle is missing or incomplete.
    """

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
        # Prefer the canonical {ensembl_gene}-{symbol} gene-page URL when
        # we have the resolved identifiers; the source_id's tail is just
        # the gene symbol (e.g. ``HPA:GPR75``) and isn't enough on its
        # own. Fall back to a symbol-keyed search URL.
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


# ---------------------------------------------------------------------------
# Classification → badge color
# ---------------------------------------------------------------------------


def _badge(text: str | None, kind: str) -> str:
    if text is None:
        text = "—"
    return (
        f'<span class="badge badge-{html.escape(kind)}">{html.escape(str(text))}</span>'
    )


_DIRECTION_KIND = {
    "supports": "green",
    "refutes": "red",
    "ambiguous": "amber",
}

_TIER_KIND = {
    "primary": "green",
    "secondary": "amber",
}

_CONFIDENCE_KIND = {
    "strong": "green",
    "moderate": "amber",
    "weak": "red",
}

# A1 vs A2 vs cross-bucket — colored so mistags pop visually.
_A1_CLAIM_TYPES = {
    "surface_expression",
    "topology",
    "methodological",
    "contradictory",
    "epitope_masking",
}
_A2_CLAIM_TYPES = {
    "tissue_expression",
    "cell_state",
    "subcellular_localization",
    "anatomical_accessibility",
    "accessibility_modulation",
}


def _claim_type_badge(claim_type: str, agent_focus: str) -> str:
    """Color claim_type by whether it fits the agent's declared focus."""

    if agent_focus == "a1":
        kind = "green" if claim_type in _A1_CLAIM_TYPES else "red"
    elif agent_focus == "a2":
        kind = "green" if claim_type in _A2_CLAIM_TYPES else "red"
    else:
        raise ValueError(f"unknown agent_focus={agent_focus!r}; expected 'a1' or 'a2'")
    return _badge(claim_type, kind)


# ---------------------------------------------------------------------------
# Per-claim card
# ---------------------------------------------------------------------------


def _render_assay_context(ac: dict[str, Any]) -> str:
    if not ac:
        return ""
    items: list[str] = []
    for key, val in ac.items():
        if val is None or val == "" or val == []:
            continue
        if isinstance(val, list):
            val_str = ", ".join(str(v) for v in val)
        else:
            val_str = str(val)
        items.append(
            f'<div class="ac-item"><span class="ac-key">{html.escape(key)}</span>'
            f'<span class="ac-val">{html.escape(val_str)}</span></div>'
        )
    if not items:
        return ""
    return f'<div class="assay-context">{"".join(items)}</div>'


def _render_claim(
    claim: dict[str, Any],
    agent_focus: str,
    *,
    bundle: dict[str, Any] | None = None,
) -> str:
    section = claim.get("section") or "—"
    figure = claim.get("figure_or_table_id")
    figure_html = (
        f' · <span class="fig">{html.escape(str(figure))}</span>' if figure else ""
    )

    badges = "".join(
        [
            _claim_type_badge(claim.get("claim_type", "—"), agent_focus),
            _badge(claim.get("evidence_type", "—"), "blue"),
            _badge(
                claim.get("evidence_tier", "—"),
                _TIER_KIND.get(claim.get("evidence_tier") or "", "gray"),
            ),
            _badge(
                claim.get("direction", "—"),
                _DIRECTION_KIND.get(claim.get("direction") or "", "gray"),
            ),
            _badge(
                f"conf: {claim.get('confidence', '—')}",
                _CONFIDENCE_KIND.get(claim.get("confidence") or "", "gray"),
            ),
        ]
    )

    quote = html.escape(claim.get("quote") or "")
    claim_text = html.escape(claim.get("claim") or "")

    return f"""
    <article class="claim">
      <header class="claim-header">
        <div class="claim-id-row">
          <span class="evidence-id">{html.escape(claim.get("evidence_id", "—"))}</span>
          {_src_link(claim.get("source_id", "—"), bundle=bundle)}
          <span class="section">{html.escape(section)}{figure_html}</span>
        </div>
        <div class="badges">{badges}</div>
      </header>

      <section class="quote-block">
        <div class="quote-label">verbatim quote (anchored to source body):</div>
        <blockquote class="quote">{quote}</blockquote>
      </section>

      <section class="agent-claim">
        <div class="quote-label">agent's interpretive claim:</div>
        <p class="claim-text">{claim_text}</p>
      </section>

      {_render_assay_context(claim.get("assay_context") or {})}
    </article>
    """


# ---------------------------------------------------------------------------
# Plan + search log + iteration trace
# ---------------------------------------------------------------------------


def _render_plan(plan: dict[str, Any] | None) -> str:
    if not plan:
        return '<p class="muted">no plan recorded</p>'
    rationale = html.escape(plan.get("rationale", "") or "(no rationale)")
    rows: list[str] = []
    for i, req in enumerate(plan.get("searches", []), start=1):
        params = ", ".join(
            f"{k}={v!r}"
            for k, v in req.items()
            if k not in ("tool", "intent") and v is not None
        )
        rows.append(
            f"<tr>"
            f"<td class='num'>{i}</td>"
            f"<td><code>{html.escape(req.get('tool', '—'))}</code></td>"
            f"<td><code>{html.escape(params)}</code></td>"
            f"<td class='intent'>{html.escape(req.get('intent', ''))}</td>"
            f"</tr>"
        )
    return (
        f'<p class="muted plan-rationale">{rationale}</p>'
        f'<table class="searches">'
        f"<thead><tr><th>#</th><th>tool</th><th>params</th><th>intent</th></tr></thead>"
        f"<tbody>{''.join(rows)}</tbody></table>"
    )


def _render_search_log(search_log: list[dict[str, Any]]) -> str:
    if not search_log:
        return '<p class="muted">no searches executed</p>'
    rows: list[str] = []
    for i, entry in enumerate(search_log, start=1):
        err = entry.get("error")
        cls = " row-error" if err else ""
        err_html = f"<div class='err-msg'>{html.escape(err)}</div>" if err else ""
        params_str = ", ".join(
            f"{k}={v!r}" for k, v in (entry.get("params") or {}).items()
        )
        rows.append(
            f"<tr class='{cls.strip()}'>"
            f"<td class='num'>{i}</td>"
            f"<td><code>{html.escape(entry.get('tool', '—'))}</code></td>"
            f"<td><code>{html.escape(params_str)}</code></td>"
            f"<td class='num'>{entry.get('n_drafts', 0)}</td>"
            f"<td class='num'>{entry.get('n_papers', 0)}</td>"
            f"<td class='num'>{entry.get('elapsed_s', 0):.2f}s</td>"
            f"<td class='intent'>{html.escape(entry.get('intent', ''))}"
            f"{err_html}</td>"
            f"</tr>"
        )
    return (
        f'<table class="search-log"><thead>'
        f"<tr><th>#</th><th>tool</th><th>params</th>"
        f"<th>drafts</th><th>papers</th><th>elapsed</th><th>intent / error</th></tr>"
        f"</thead><tbody>{''.join(rows)}</tbody></table>"
    )


def _render_iteration_log(iteration_log: list[dict[str, Any]]) -> str:
    if not iteration_log:
        return '<p class="muted">no iterations recorded</p>'
    rows: list[str] = []
    for e in iteration_log:
        more = (
            '<span class="badge badge-amber">YES</span>'
            if e.get("needs_more_searches")
            else '<span class="badge badge-gray">no</span>'
        )
        rows.append(
            f"<tr>"
            f"<td class='num'>{e.get('iteration', 0)}</td>"
            f"<td class='num'>+{e.get('new_searches', 0)}</td>"
            f"<td class='num'>+{e.get('new_drafts', 0)}</td>"
            f"<td class='num'>{e.get('n_drafts_after', 0)}</td>"
            f"<td class='num'>{e.get('n_papers_after', 0)}</td>"
            f"<td class='num'>{e.get('n_kept_after_trim', 0)}</td>"
            f"<td class='num'>{e.get('n_selections', 0)}</td>"
            f"<td>{more}</td>"
            f"</tr>"
        )
    return (
        f'<table class="iter-log"><thead>'
        f"<tr><th>iter</th><th>+searches</th><th>+drafts</th>"
        f"<th>pool drafts</th><th>pool papers</th>"
        f"<th>trim kept</th><th>selected</th><th>more?</th></tr>"
        f"</thead><tbody>{''.join(rows)}</tbody></table>"
    )


def _render_selector_followups(selection_response: dict[str, Any] | None) -> str:
    if not selection_response:
        return ""
    notes = selection_response.get("notes") or ""
    needs_more = selection_response.get("needs_more_searches", False)
    additional = selection_response.get("additional_searches") or []
    parts: list[str] = []
    if notes:
        parts.append(
            f'<div class="selector-notes"><div class="quote-label">selector notes:</div>'
            f"<p>{html.escape(notes)}</p></div>"
        )
    if needs_more and additional:
        rows = []
        for i, req in enumerate(additional, start=1):
            params = ", ".join(
                f"{k}={v!r}"
                for k, v in req.items()
                if k not in ("tool", "intent") and v is not None
            )
            rows.append(
                f"<tr><td class='num'>{i}</td>"
                f"<td><code>{html.escape(req.get('tool', '—'))}</code></td>"
                f"<td><code>{html.escape(params)}</code></td>"
                f"<td class='intent'>{html.escape(req.get('intent', ''))}</td></tr>"
            )
        parts.append(
            f'<div class="additional-searches">'
            f"<div class='quote-label'>final iteration's requested additional searches:</div>"
            f'<table class="searches">'
            f"<thead><tr><th>#</th><th>tool</th><th>params</th><th>intent</th></tr></thead>"
            f"<tbody>{''.join(rows)}</tbody></table></div>"
        )
    return "".join(parts)


# ---------------------------------------------------------------------------
# Top-of-page summary
# ---------------------------------------------------------------------------


def _render_summary(result: dict[str, Any]) -> str:
    gene = html.escape(result.get("gene", "—"))
    focus = result.get("agent_focus") or "—"
    focus_kind = "green" if focus == "a1" else "lavender" if focus == "a2" else "gray"
    uniprot = result.get("uniprot_acc") or "(unresolved)"
    pct_anchored = result.get("pct_anchored")
    anchored_kind = (
        "green"
        if pct_anchored is not None and pct_anchored >= 95.0
        else "red"
        if pct_anchored is not None and pct_anchored < 80.0
        else "amber"
    )
    anchored_text = (
        f"{result.get('n_anchored', 0)}/{result.get('n_claims', 0)}"
        f" ({pct_anchored:.1f}%)"
        if pct_anchored is not None
        else "—"
    )
    usage = result.get("usage") or {}
    total_cost = usage.get("total_cost_usd", 0.0)
    plan_c = (usage.get("plan") or {}).get("cost_usd", 0.0)
    trim_c = (usage.get("trim") or {}).get("cost_usd", 0.0)
    sel_c = (usage.get("select") or {}).get("cost_usd", 0.0)

    # Source-spread chip row.
    bundle = result.get("bundle")
    sources: dict[str, int] = {}
    for c in result.get("claims") or []:
        sid = c.get("source_id") or "?"
        sources[sid] = sources.get(sid, 0) + 1
    source_chips = "".join(
        f'<span class="src-chip">{_src_link(sid, bundle=bundle)}'
        f' <span class="count">×{n}</span></span>'
        for sid, n in sorted(sources.items(), key=lambda kv: -kv[1])
    )

    return f"""
    <header class="summary">
      <h1>{gene} <span class="uniprot">→ {html.escape(uniprot)}</span></h1>
      <div class="summary-row">
        <div class="stat">
          <div class="stat-label">focus</div>
          <div class="stat-val">{_badge(focus, focus_kind)}</div>
        </div>
        <div class="stat">
          <div class="stat-label">claims</div>
          <div class="stat-val big">{result.get("n_claims", 0)}</div>
        </div>
        <div class="stat">
          <div class="stat-label">anchored</div>
          <div class="stat-val">{_badge(anchored_text, anchored_kind)}</div>
        </div>
        <div class="stat">
          <div class="stat-label">iterations</div>
          <div class="stat-val big">{result.get("n_iterations_run", 0)}</div>
        </div>
        <div class="stat">
          <div class="stat-label">drafts pooled</div>
          <div class="stat-val big">{result.get("n_drafts_total", 0)}</div>
          <div class="stat-sub">across {result.get("n_papers_total", 0)} papers</div>
        </div>
        <div class="stat">
          <div class="stat-label">trim kept (final)</div>
          <div class="stat-val big">{result.get("n_kept_after_trim", 0)}</div>
        </div>
        <div class="stat">
          <div class="stat-label">elapsed</div>
          <div class="stat-val big">{result.get("elapsed_s", 0):.0f}s</div>
        </div>
        <div class="stat">
          <div class="stat-label">spend (info only)</div>
          <div class="stat-val big">${total_cost:.4f}</div>
          <div class="stat-sub">
            plan ${plan_c:.4f} · trim ${trim_c:.4f} · select ${sel_c:.4f}
          </div>
        </div>
      </div>
      <div class="sources-row">
        <div class="stat-label">sources used:</div>
        <div class="src-chips">{source_chips or "<em>none</em>"}</div>
      </div>
    </header>
    """
