#!/usr/bin/env python3
"""Review HTML: full prompt md shown always, with the diff vs main highlighted inline."""

from __future__ import annotations

import argparse
import html
import re
import subprocess
import sys
import typing
from pathlib import Path

from accessible_surfaceome.agents.plan_trim_select.kickoff_templates import (
    build_a1_kickoff,
    build_a2_kickoff,
)
from accessible_surfaceome.tools._shared import models as _models
from accessible_surfaceome.tools.evidence_retrieval import _CATEGORY_SPECS
from accessible_surfaceome.tools.gene_literature import _TOPIC_TERMS

_SCRIPT_DIR = str(Path(__file__).resolve().parent)
if _SCRIPT_DIR not in sys.path:
    sys.path.insert(0, _SCRIPT_DIR)

from _gen_prompt_review_css import REVIEW_CSS  # noqa: E402  # ty: ignore[import-not-found]
from _gen_prompt_review_data import (  # noqa: E402  # ty: ignore[import-not-found]
    DETERMINISTIC_GROUPS,
    ENUM_GROUPS,
    EXAMPLE_FLOW_STAGES,
    GATED,
    MASK_AXIS,
    NEW_ANCHORS,
    PIPELINE_BUILDERS,
)


def _search_sig(s):
    """Hashable identity for a search, so A1 and A2 sets can be compared."""
    if s.tool == "evidence_retrieval":
        return ("category", s.category)
    if s.mode == "topic_search":
        return ("topic", tuple(s.anchors or []))
    return ("mode", s.mode)


def _render_search_row(sig, badge_cls, badge_text):
    kind, val = sig
    tags = ""
    terms = ""
    if kind == "category":
        label = f"evidence_retrieval · {html.escape(val)}"
        spec = _CATEGORY_SPECS.get(val)
        if spec is not None:
            q = ' <span class="qand">AND</span> '.join(
                html.escape(c) for c in spec.query_clauses
            )
            terms = f'<div class="tterms"><span class="qlabel">EuropePMC query</span> {q}</div>'
            if spec.hallmark_patterns:
                hp = "".join(
                    f'<div class="hpat">{html.escape(p.pattern)}</div>'
                    for p in spec.hallmark_patterns
                )
                terms += (
                    '<div class="tterms hpwrap"><span class="qlabel">full-text '
                    f"hallmark regexes</span>{hp}</div>"
                )
    elif kind == "mode":
        label = f"gene_literature · {html.escape(val)}"
    else:  # topic_search
        anc = list(val)
        if any(a in GATED for a in anc):
            tags += '<span class="b gated">gated</span>'
        if any(a in NEW_ANCHORS for a in anc):
            tags += '<span class="b new">new</span>'
        label = " + ".join(html.escape(a) for a in anc)
        tt = sorted({t for a in anc for t in _TOPIC_TERMS.get(a, [])})
        if tt:
            terms = f'<div class="tterms">{", ".join(html.escape(t) for t in tt)}</div>'
    return (
        f'<div class="srow"><span class="b {badge_cls}">{badge_text}</span>'
        f'<div class="sbody"><div class="tanc"><code>{label}</code>{tags}</div>'
        f"{terms}</div></div>"
    )


def kickoff_section():
    # Align A1 and A2: every search either runs in BOTH (shared, single-source
    # helpers) or is an A1-only surface-evidence extra (topology/structure +
    # the heavier evidence_retrieval categories). A2 is a strict subset, so the
    # A1-only block is what "sticks out".
    a1 = build_a1_kickoff(1, 600)
    a2 = build_a2_kickoff(1, 600)
    a1_set = {_search_sig(s) for s in a1.searches}
    a2_set = {_search_sig(s) for s in a2.searches}
    shared = a1_set & a2_set
    a1_only = a1_set - a2_set
    a2_only = a2_set - a1_set

    def _order(sig):
        kind, val = sig
        return ({"mode": 0, "topic": 1, "category": 2}[kind], str(val))

    shared_rows = "".join(
        _render_search_row(sig, "shared", "A1 + A2")
        for sig in sorted(shared, key=_order)
    )
    a1_rows = "".join(
        _render_search_row(sig, "a1only", "A1 only")
        for sig in sorted(a1_only, key=_order)
    )
    a2_block = ""
    if a2_only:
        a2_rows = "".join(
            _render_search_row(sig, "a2only", "A2 only")
            for sig in sorted(a2_only, key=_order)
        )
        a2_block = (
            '<h3 class="kgrouphead"><span class="b a2only">A2 only</span> '
            f"surface-expression extras ({len(a2_only)})</h3>"
            f'<div class="srows">{a2_rows}</div>'
        )
    return f"""<section class="kick">
      <h2>Retrieval — A1 and A2 share most searches</h2>
      <p class="sub2">Deterministic kickoff (no LLM planner). The two foci run the SAME searches except for
      A1's surface-evidence extras. <span class="b shared">A1 + A2</span> = emitted identically by both via
      single-source helpers (<code>_surface_method_search</code> / <code>_shedding_ptm_search</code> /
      <code>_standing_axes</code>) so they can't drift; <span class="b a1only">A1 only</span> = surface-evidence
      searches A2 doesn't need (topology/structure + the heavier evidence_retrieval categories).
      <span class="b gated">gated</span> = topic axis emitted only for membrane+ECD (or unknown) topology;
      <span class="b new">new</span> = added in this PR.</p>
      <h3 class="kgrouphead"><span class="b shared">A1 + A2</span> shared searches ({len(shared)})</h3>
      <div class="srows">{shared_rows}</div>
      <h3 class="kgrouphead"><span class="b a1only">A1 only</span> extra searches — surface-evidence side ({len(a1_only)})</h3>
      <div class="srows a1">{a1_rows}</div>
      {a2_block}
    </section>"""


def _pipe_builder_card(name: str, out: str, sub: str, rollup: bool) -> str:
    cls = "pbcard pbrollup" if rollup else "pbcard"
    tag = '<span class="pbtag pbtag-rollup">ROLLUP</span>' if rollup else ""
    return (
        f'<div class="{cls}">'
        f'<div class="pbname"><code>{html.escape(name)}</code>{tag}</div>'
        f'<div class="pbout">&rarr; {html.escape(out)}</div>'
        f'<div class="pbsub">{html.escape(sub)}</div>'
        f"</div>"
    )


def pipeline_section() -> str:
    a1_cards = "".join(_pipe_builder_card(*b) for b in PIPELINE_BUILDERS["a1"])
    a2_cards = "".join(_pipe_builder_card(*b) for b in PIPELINE_BUILDERS["a2"])
    shared_cards = "".join(_pipe_builder_card(*b) for b in PIPELINE_BUILDERS["shared"])
    return f"""<section class="pipe" id="pipeline">
      <h2>Block-builder pipeline &mdash; how the deep-dive decomposes</h2>
      <p class="sub2">The map of the v2 deep-dive. Retrieval
      (<code>plan_trim_select</code>) lands two claim ledgers; the
      <span class="pbtag pbtag-a1">A1</span> (surface-evidence) and
      <span class="pbtag pbtag-a2">A2</span> (surface expression) builders each extract one
      structured block from their slice. <strong>10 builders</strong> total
      &mdash; 3 A1, 6 A2, 1 cross-focus &mdash; of which three are
      <span class="pbtag pbtag-rollup">ROLLUP</span> steps
      (<code>evidence_grade</code>, <code>biological_context_grade</code>, and
      the synthesizer) that aggregate across blocks rather than extract a
      single observation type. The cross-focus
      <span class="pbtag pbtag-shared">SHARED</span> <code>risks_builder</code>
      consumes the MERGED A1+A2 ledger plus the deterministic ECD /
      homo-oligomer signals, so it runs AFTER the fan-out (not on one focus's
      slice) and produces the canonical <code>accessibility_risks</code> block
      the synthesizer used to author. Use this to judge whether the split into
      per-observation builders + rollups hangs together.</p>
      <div class="pflow">

        <div class="pstage pretrieval">
          <div class="pstage-h">Retrieval &mdash; <code>plan_trim_select</code></div>
          <div class="pstage-b">PubMed + Europe PMC + PubTator &rarr; two
          deduplicated <code>EvidenceClaim</code> ledgers</div>
          <div class="pledgers">
            <span class="pledger pledger-a1">A1 ledger
            <span class="pln">surface-evidence claims</span></span>
            <span class="pledger pledger-a2">A2 ledger
            <span class="pln">surface expression claims</span></span>
          </div>
        </div>

        <div class="parrow">&darr; ledgers fan out to block builders &darr;</div>

        <div class="pbuilders">
          <div class="pbcol pbcol-a1">
            <div class="pbcol-h"><span class="pbtag pbtag-a1">A1</span>
              surface-evidence focus</div>
            {a1_cards}
          </div>
          <div class="pbcol pbcol-a2">
            <div class="pbcol-h"><span class="pbtag pbtag-a2">A2</span>
              surface expression focus</div>
            {a2_cards}
          </div>
        </div>

        <div class="parrow">&darr; merged A1+A2 ledger + deterministic ECD / homo-oligomer &darr;</div>

        <div class="pbuilders">
          <div class="pbcol pbcol-shared">
            <div class="pbcol-h"><span class="pbtag pbtag-shared">SHARED</span>
              cross-focus &mdash; merged ledger + deterministic</div>
            {shared_cards}
          </div>
        </div>

        <div class="parrow">&darr; all blocks + frozen risks + merged ledger &darr;</div>

        <div class="pstage psynth">
          <div class="pstage-h">Synthesizer
            <span class="pbtag pbtag-rollup">ROLLUP</span></div>
          <div class="pstage-b">Rolls up across all blocks + the merged ledger
          into the final record. CONSUMES the frozen
          <code>accessibility_risks</code> (copies it through verbatim, selects
          headline_risks + weighs confidence from it) &mdash; it no longer
          authors the risk calls.</div>
          <div class="psynth-out">
            <span class="poutchip">executive_summary</span>
            <span class="poutchip">filters</span>
            <span class="poutchip poutchip-frozen">accessibility_risks (frozen)</span>
            <span class="poutchip">confidence</span>
          </div>
        </div>

        <div class="parrow">&darr;</div>
        <div class="precord"><code>SurfaceomeRecord</code></div>

      </div>
    </section>"""


def enum_chip(enum_name: str, val: str) -> str:
    if enum_name == "EpitopeMaskingMechanism":
        axis, desc = MASK_AXIS.get(val, ("", ""))
        if axis:
            return (
                f'<span class="evchip ev-{axis}" title="{html.escape(axis.upper())} — {html.escape(desc)}">'
                f'{html.escape(val)}<span class="evaxis">{html.escape(axis)}</span></span>'
            )
    return f'<span class="evchip">{html.escape(val)}</span>'


def enum_section() -> str:
    groups = []
    for title, entries in ENUM_GROUPS:
        rows = []
        for enum_name, field in entries:
            obj = getattr(_models, enum_name, None)
            if obj is None:
                continue
            chips = "".join(enum_chip(enum_name, v) for v in typing.get_args(obj))
            rows.append(
                f'<div class="evrow"><div class="evmeta"><code>{html.escape(field)}</code>'
                f'<span class="evname">{html.escape(enum_name)}</span></div>'
                f'<div class="evchips">{chips}</div></div>'
            )
        groups.append(
            f'<div class="evgroup"><h3>{html.escape(title)}</h3>{"".join(rows)}</div>'
        )
    return f"""<section class="enums">
      <h2>Closed enums — the options the model must choose from</h2>
      <p class="sub2">Introspected live from <code>models.py</code> (the structured-output schema), so this
      never drifts from what ships. For <code>epitope_masking.mechanism</code> the
      <span class="evaxis ax-homo">homo</span> / <span class="evaxis ax-hetero">hetero</span> axis is annotated
      (everything else is monomer-level / other).</p>
      {"".join(groups)}
    </section>"""


def deterministic_section() -> str:
    shape_label = {
        "summarized": ("subset", "summarized"),
        "full": ("full", "full block"),
        "none": ("none", "claim-ledger only"),
        "identifiers-only": ("ids", "identifiers only"),
        "calibration-only": ("calibration-only", "triage + family tags only"),
    }
    cards = []
    for g in DETERMINISTIC_GROUPS:
        badge_class, badge_text = shape_label[g["shape"]]
        prompt_chips = "".join(
            f'<code class="dprompt">{html.escape(p)}</code>' for p in g["prompts"]
        )
        if g["fields"]:
            field_chips = "".join(
                f'<span class="dfield">{html.escape(f)}</span>' for f in g["fields"]
            )
            fields_block = f'<div class="dfields">{field_chips}</div>'
        else:
            fields_block = (
                '<div class="dnone">No <code>DeterministicFeatures</code> '
                "fields reach this prompt.</div>"
            )
        cards.append(f"""
          <div class="dcard">
            <div class="dhead">
              <h3>{html.escape(g["group"])}</h3>
              <span class="dbadge d-{badge_class}">{html.escape(badge_text)}</span>
            </div>
            <div class="dprompts">{prompt_chips}</div>
            <div class="dnote">{g["note"]}</div>
            {fields_block}
          </div>""")
    return f"""<section class="determ">
      <h2>Deterministic data flow &mdash; what each prompt actually receives</h2>
      <p class="sub2">From the runtime wiring: which fields of
      <code>DeterministicFeatures</code> (canonical / isoform topology, orthologs,
      paralogs, structure, SURFACE-Bind) the model can read in each agent's user
      message. The <em>shape</em> badge says how much of the block is exposed:
      <span class="dbadge d-full">full block</span> = the synthesizer gets
      everything; <span class="dbadge d-subset">summarized</span> = the
      plan-trim-select planners get a small JSON snapshot;
      <span class="dbadge d-none">claim-ledger only</span> = builders see only
      the gene symbol + extracted claims; <span class="dbadge d-ids">identifiers
      only</span> = triage runs before topology is even fetched.</p>
      <div class="dgrid">{"".join(cards)}</div>
    </section>"""


def flow_section() -> str:
    cards = []
    for i, s in enumerate(EXAMPLE_FLOW_STAGES):
        ins = "".join(f"<li>{x}</li>" for x in s["inputs"])
        outs = "".join(f"<li>{x}</li>" for x in s["outputs"])
        arrow = (
            '<div class="farrow">&darr;</div>'
            if i < len(EXAMPLE_FLOW_STAGES) - 1
            else ""
        )
        cards.append(f"""
          <div class="fcard">
            <div class="fhead"><h3>{s["stage"]}</h3><span class="factor">{s["actor"]}</span></div>
            <div class="fbody">
              <div class="fcol"><h4>Input</h4><ul>{ins}</ul></div>
              <div class="fcol fproc"><h4>Process</h4><div class="fproctxt">{s["process"]}</div></div>
              <div class="fcol"><h4>Output</h4><ul>{outs}</ul></div>
            </div>
          </div>
          {arrow}""")
    return f"""<section class="flow">
      <h2>Example flow for one gene &mdash; EGFR end-to-end</h2>
      <p class="sub2">Walks the v2 deep-dive pipeline stage by stage with the
      EGFR-shaped data each agent reads + emits, plus the prerequisites the
      deep-dive consumes as input (<code>surface_triage</code> runs
      separately, upstream, and persists to D1). The arrows mark the boundary
      between agents. Hand-curated reference &mdash; numbers are typical not
      exact (paralog count + AFDB pLDDT vary across resolver releases). To
      regenerate against fresh runtime data: run <code>uv run python
      scripts/annotate_gene.py EGFR --no-publish</code> and read the
      orchestrator log + the synthesizer&rsquo;s persisted task message.</p>
      <div class="fflow">{"".join(cards)}</div>
    </section>"""


REPO = Path(
    subprocess.run(
        ["git", "rev-parse", "--show-toplevel"], capture_output=True, text=True
    ).stdout.strip()
    or "."
)
# Diff base = where this branch forked from main (PR base). Falls back to main.
BASE = (
    subprocess.run(
        ["git", "merge-base", "origin/main", "HEAD"],
        cwd=REPO,
        capture_output=True,
        text=True,
    ).stdout.strip()
    or "main"
)
HEAD = "HEAD"
GLOB = "src/accessible_surfaceome/agents/**/prompts/*.md"
HUNK = re.compile(r"@@ -\d+(?:,\d+)? \+(\d+)")
SKIP = (
    "diff --git",
    "index ",
    "--- ",
    "+++ ",
    "new file",
    "deleted file",
    "similarity",
    "rename ",
)


def git(*a: str) -> str:
    return subprocess.run(["git", *a], cwd=REPO, capture_output=True, text=True).stdout


# Wholesale-removed deprecated v1 Managed-Agent prompts — excluded so the
# review stays focused on the live v2 deep-dive prompts the colleague works on.
EXCLUDE = ("biology_compiler/", "surface_evidence_compiler/")


def changed():
    out = git("diff", "--name-status", f"{BASE}...{HEAD}", "--", GLOB).strip()
    rows = [(ln.split("\t")[0], ln.split("\t")[-1]) for ln in out.splitlines()]
    return [(st, p) for st, p in rows if not any(x in p for x in EXCLUDE)]


def full_diff(path: str) -> str:
    # -U100000 → whole file as one hunk: every line is context, changes inline.
    return git("diff", "--no-color", "-U100000", BASE, HEAD, "--", path)


def counts(diff: str):
    a = sum(
        1 for ln in diff.splitlines() if ln.startswith("+") and not ln.startswith("+++")
    )
    r = sum(
        1 for ln in diff.splitlines() if ln.startswith("-") and not ln.startswith("---")
    )
    return a, r


def render(diff: str) -> str:
    rows, newno = [], 0
    for ln in diff.splitlines():
        if ln.startswith(SKIP):
            continue
        m = HUNK.match(ln)
        if m:
            newno = int(m.group(1))
            continue  # hide hunk header — full file is shown
        if ln.startswith("+"):
            cls, num, txt = "add", str(newno), ln[1:]
            newno += 1
        elif ln.startswith("-"):
            cls, num, txt = "del", "−", ln[1:]
        else:
            cls, num, txt = "ctx", str(newno), (ln[1:] if ln.startswith(" ") else ln)
            newno += 1
        rows.append(
            f'<div class="ln {cls}"><span class="num">{num}</span>'
            f'<span class="tx">{html.escape(txt) or "&nbsp;"}</span></div>'
        )
    return "".join(rows)


BADGE = {"M": ("modified", "mod"), "A": ("new", "new"), "D": ("deleted", "del")}


def main(argv: list[str] | None = None):
    argparse.ArgumentParser(description=__doc__).parse_args(argv)
    files = changed()
    nm = sum(s == "M" for s, _ in files)
    nn = sum(s == "A" for s, _ in files)
    nd = sum(s == "D" for s, _ in files)
    nav, secs = [], []
    for i, (st, path) in enumerate(files):
        label, badge = BADGE[st]
        name = path.split("/prompts/")[-1]
        grp = (
            "synthesizer"
            if "surfaceome_synthesizer" in path
            else "plan_trim_select"
            if "plan_trim_select" in path
            else "v2 builders"
        )
        d = full_diff(path)
        a, r = counts(d)
        nav.append(
            f'<a class="navitem" href="#f{i}"><span class="b {badge}">{label}</span>'
            f'<span class="nm">{html.escape(name)}</span><span class="grp">{grp}</span>'
            f'<span class="cnt"><span class="plus">+{a}</span> <span class="minus">−{r}</span></span></a>'
        )
        note = (
            " · deleted prompt (shown struck-through)"
            if st == "D"
            else (" · new prompt (all lines added)" if st == "A" else "")
        )
        secs.append(f"""
        <section class="card" id="f{i}">
          <div class="card-h"><span class="b {badge}">{label}</span>
            <code class="path">{html.escape(path)}</code>
            <span class="cnt"><span class="plus">+{a}</span> <span class="minus">−{r}</span></span></div>
          <div class="meta">Full prompt below; <span class="k add">added</span> /
            <span class="k del">removed</span> lines highlighted inline{note}.</div>
          <div class="doc">{render(d)}</div>
        </section>""")

    out = f"""<!doctype html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Deep-dive prompt review — PR #54</title><style>
{REVIEW_CSS}</style></head><body><div class="wrap">
<h1>Deep-dive prompt review</h1>
<p class="sub">PR&nbsp;#54 — full prompt text with the diff vs <b>main</b> (<code>{BASE[:7]}</code>) highlighted inline · {len(files)} files</p>
<div class="chips"><span class="chip"><b>{nm}</b> modified</span><span class="chip"><b>{nn}</b> new</span><span class="chip"><b>{nd}</b> deleted</span></div>
{kickoff_section()}
{pipeline_section()}
{deterministic_section()}
{flow_section()}
{enum_section()}
<h2 style="font-size:17px;margin:0 0 12px">Prompts</h2>
<nav class="nav">{"".join(nav)}</nav>
{"".join(secs)}
<footer>Each prompt shown in full (the verbatim system prompt the model receives), rendered from <code>git diff -U100000 {BASE[:7]}…HEAD</code>. Unchanged lines are plain; added=green, removed=struck red.</footer>
</div></body></html>"""
    dest = REPO / "docs" / "prompt_review.html"
    dest.write_text(out)
    print(f"wrote {dest}  ({len(files)} files, {len(out) // 1024} KB)")


if __name__ == "__main__":
    main()
