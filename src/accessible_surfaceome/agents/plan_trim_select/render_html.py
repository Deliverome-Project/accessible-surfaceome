"""Render a plan-trim-select run JSON as a single self-contained QC HTML.

Usage:

    uv run python -m accessible_surfaceome.agents.plan_trim_select.render_html \\
        .runs/plan_trim_select_HGNC:4526_a1.json

Writes ``<input>.html`` next to the input JSON. No external assets — open
it straight in a browser.

The viewer is organized for hand QC of the per-agent ledger:

* Top banner with run identity (gene, agent_focus, model spend).
* Per-claim cards: the verbatim quote pinned to the clip pool, the
  agent's interpretive ``claim`` prose underneath, classifications as
  badges, deep-link to the source paper.
* Iteration trace: planner output, search log, per-iteration trim+select
  stats, selector notes, any additional_searches the selector requested.
* Warnings + raw selector response below the fold.

The goal is to make every classification (``claim_type``,
``evidence_type``, ``evidence_tier``, ``direction``, ``confidence``)
visible at a glance so a human reviewer can spot mistags, missing
buckets, or selector behavior that wandered off-focus.
"""

from __future__ import annotations

import html
import json
import sys
from pathlib import Path
from typing import Any


from accessible_surfaceome.agents.plan_trim_select._render_css import (
    _CSS as _CSS,
)
from accessible_surfaceome.agents.plan_trim_select._render_sections import (
    _A1_CLAIM_TYPES as _A1_CLAIM_TYPES,
    _A2_CLAIM_TYPES as _A2_CLAIM_TYPES,
    _CONFIDENCE_KIND as _CONFIDENCE_KIND,
    _DIRECTION_KIND as _DIRECTION_KIND,
    _TIER_KIND as _TIER_KIND,
    _badge as _badge,
    _claim_type_badge as _claim_type_badge,
    _render_assay_context as _render_assay_context,
    _render_claim as _render_claim,
    _render_iteration_log as _render_iteration_log,
    _render_plan as _render_plan,
    _render_search_log as _render_search_log,
    _render_selector_followups as _render_selector_followups,
    _render_summary as _render_summary,
    _source_url as _source_url,
    _src_link as _src_link,
)


# ---------------------------------------------------------------------------
# Top-level render
# ---------------------------------------------------------------------------


def render_dual_html(dual: dict[str, Any]) -> str:
    """Render a DualPlanTrimSelectResult JSON dump as a single QC HTML
    showing A1 + A2 ledgers stacked, with a combined summary banner up
    top.

    The JSON shape is the one ``scripts/plan_trim_select_dual_run.py``
    emits: ``{gene, bundle, total_*, a1: {...}, a2: {...}}`` where each
    sub-object matches the single-focus result shape ``render_html``
    expects.
    """

    gene = html.escape(dual.get("gene", "—"))
    uniprot = html.escape(dual.get("uniprot_acc") or "(unresolved)")
    bundle = dual.get("bundle")
    pct = dual.get("pct_anchored")
    pct_kind = (
        "green"
        if pct is not None and pct >= 95.0
        else "red"
        if pct is not None and pct < 80.0
        else "amber"
    )
    pct_text = (
        f"{dual.get('total_anchored', 0)}/{dual.get('total_claims', 0)} ({pct:.1f}%)"
        if pct is not None
        else "—"
    )
    total_cost = dual.get("total_cost_usd", 0.0)
    a1 = dual.get("a1") or {}
    a2 = dual.get("a2") or {}
    a1_cost = (a1.get("usage") or {}).get("total_cost_usd", 0.0)
    a2_cost = (a2.get("usage") or {}).get("total_cost_usd", 0.0)

    # Shared-source view: which sources did BOTH agents pick from?
    a1_sources = {c.get("source_id") for c in (a1.get("claims") or [])}
    a2_sources = {c.get("source_id") for c in (a2.get("claims") or [])}
    a1_only = a1_sources - a2_sources
    a2_only = a2_sources - a1_sources
    shared = a1_sources & a2_sources

    def _source_chip_row(sids: set, css_kind: str) -> str:
        if not sids:
            return '<em class="muted">none</em>'
        return "".join(
            f'<span class="src-chip src-chip-{css_kind}">{_src_link(sid, bundle=bundle)}</span>'
            for sid in sorted(s for s in sids if s)
        )

    a1_html = (
        "\n".join(
            _render_claim(c, "a1", bundle=bundle) for c in (a1.get("claims") or [])
        )
        or '<p class="muted">A1 selected no claims</p>'
    )
    a2_html = (
        "\n".join(
            _render_claim(c, "a2", bundle=bundle) for c in (a2.get("claims") or [])
        )
        or '<p class="muted">A2 selected no claims</p>'
    )

    a1_pct = a1.get("pct_anchored")
    a1_pct_text = f"{a1_pct:.0f}%" if a1_pct is not None else "n/a"
    a2_pct = a2.get("pct_anchored")
    a2_pct_text = f"{a2_pct:.0f}%" if a2_pct is not None else "n/a"

    raw_json = html.escape(json.dumps(dual, indent=2))

    return f"""<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <title>plan-trim-select dual QC · {gene}</title>
  <style>{_CSS}</style>
</head>
<body>
<main>
  <header class="summary">
    <h1>{gene} <span class="uniprot">→ {uniprot}</span> · DUAL (A1 + A2)</h1>
    <div class="summary-row">
      <div class="stat">
        <div class="stat-label">total claims</div>
        <div class="stat-val big">{dual.get("total_claims", 0)}</div>
        <div class="stat-sub">A1: {a1.get("n_claims", 0)} · A2: {a2.get("n_claims", 0)}</div>
      </div>
      <div class="stat">
        <div class="stat-label">anchored</div>
        <div class="stat-val">{_badge(pct_text, pct_kind)}</div>
      </div>
      <div class="stat">
        <div class="stat-label">elapsed</div>
        <div class="stat-val big">{dual.get("elapsed_s", 0):.0f}s</div>
        <div class="stat-sub">
          A1 {a1.get("elapsed_s", 0):.0f}s · A2 {a2.get("elapsed_s", 0):.0f}s
        </div>
      </div>
      <div class="stat">
        <div class="stat-label">spend (info only)</div>
        <div class="stat-val big">${total_cost:.4f}</div>
        <div class="stat-sub">A1 ${a1_cost:.4f} · A2 ${a2_cost:.4f}</div>
      </div>
    </div>
    <div class="sources-row">
      <div class="stat-label">shared sources (both agents cited):</div>
      <div class="src-chips">{_source_chip_row(shared, "shared")}</div>
    </div>
    <div class="sources-row">
      <div class="stat-label">A1-only sources:</div>
      <div class="src-chips">{_source_chip_row(a1_only, "a1")}</div>
    </div>
    <div class="sources-row">
      <div class="stat-label">A2-only sources:</div>
      <div class="src-chips">{_source_chip_row(a2_only, "a2")}</div>
    </div>
  </header>

  <h2>A1 · Surface Evidence ({a1.get("n_claims", 0)} claims, {a1_pct_text} anchored)</h2>
  {a1_html}

  <h2>A2 · Biological Context ({a2.get("n_claims", 0)} claims, {a2_pct_text} anchored)</h2>
  {a2_html}

  <details>
    <summary>A1 iteration trace</summary>
    {_render_iteration_log(a1.get("iteration_log") or [])}
  </details>

  <details>
    <summary>A2 iteration trace</summary>
    {_render_iteration_log(a2.get("iteration_log") or [])}
  </details>

  <details>
    <summary>Raw dual JSON</summary>
    <pre><code>{raw_json}</code></pre>
  </details>

  <footer>
    plan-trim-select dual QC viewer · gene <code>{gene}</code> ·
    sequential A1 then A2, shared HTTP cache
  </footer>
</main>
</body>
</html>
"""


def render_html(result: dict[str, Any]) -> str:
    agent_focus = result.get("agent_focus") or "a1"
    gene = result.get("gene", "?")
    title = f"plan-trim-select QC · {gene} · {agent_focus}"

    bundle = result.get("bundle")
    claims = result.get("claims") or []
    claim_cards = (
        "\n".join(_render_claim(c, agent_focus, bundle=bundle) for c in claims)
        if claims
        else '<p class="muted">no claims selected</p>'
    )

    warnings = result.get("warnings") or []
    warnings_html = ""
    if warnings:
        items = "".join(f"<li>{html.escape(w)}</li>" for w in warnings)
        warnings_html = (
            f'<section class="warnings"><strong>warnings:</strong>'
            f"<ul>{items}</ul></section>"
        )

    raw_json = html.escape(json.dumps(result, indent=2))

    return f"""<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <title>{html.escape(title)}</title>
  <style>{_CSS}</style>
</head>
<body>
<main>
  {_render_summary(result)}
  {warnings_html}

  <h2>Claims ({len(claims)})</h2>
  {claim_cards}

  <h2>Iteration trace</h2>
  {_render_iteration_log(result.get("iteration_log") or [])}

  <details>
    <summary>Initial search plan ({len((result.get("plan") or {}).get("searches") or [])} requests)</summary>
    {_render_plan(result.get("plan"))}
  </details>

  <details>
    <summary>Full search log ({len(result.get("search_log") or [])} dispatched)</summary>
    {_render_search_log(result.get("search_log") or [])}
  </details>

  <details>
    <summary>Final selector response (notes + last-iteration additional_searches)</summary>
    {_render_selector_followups(result.get("selection_response"))}
  </details>

  <details>
    <summary>Raw result JSON</summary>
    <pre><code>{raw_json}</code></pre>
  </details>

  <footer>
    plan-trim-select QC viewer · generated from
    <code>{html.escape(result.get("gene", "?"))}</code> ·
    focus=<code>{html.escape(str(agent_focus))}</code>
  </footer>
</main>
</body>
</html>
"""


def main(argv: list[str] | None = None) -> int:
    args = sys.argv[1:] if argv is None else argv
    if not args:
        print(
            "usage: python -m accessible_surfaceome.agents.plan_trim_select.render_html "
            "<result.json> [<out.html>]",
            file=sys.stderr,
        )
        return 2
    in_path = Path(args[0])
    if not in_path.exists():
        print(f"input not found: {in_path}", file=sys.stderr)
        return 1
    out_path = Path(args[1]) if len(args) > 1 else in_path.with_suffix(".html")

    result = json.loads(in_path.read_text())
    # Auto-detect dual vs single: dual JSON has ``a1`` + ``a2`` sub-objects.
    if "a1" in result and "a2" in result:
        out_path.write_text(render_dual_html(result))
        print(f"wrote (dual) {out_path}")
    else:
        out_path.write_text(render_html(result))
        print(f"wrote {out_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
