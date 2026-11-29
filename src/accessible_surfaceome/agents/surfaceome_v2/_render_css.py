"""CSS stylesheet for v2 SurfaceomeRecord QC HTML rendering."""

from __future__ import annotations

_CSS = r"""
:root {
  --bg: #fafaf7;
  --bg-card: #ffffff;
  --bg-muted: #f1f0eb;
  --fg: #222;
  --fg-muted: #6b6b6b;
  --border: #e2e0d8;
  --accent: #7a1d3f;
  --accent-soft: #f3e2e8;
  --quote-bg: #f7f4ee;
  --quote-border: #c8a35e;
  --ok: #2c6e4b; --ok-bg: #e0f0e6;
  --warn: #8a5a00; --warn-bg: #fbeed1;
  --bad: #8a1d1d; --bad-bg: #f7d8d8;
  --info: #1d4f8a; --info-bg: #d8e6f7;
  --gray: #555; --gray-bg: #e8e8e3;
  --lav: #4e3c8a; --lav-bg: #e5dcf7;
}
* { box-sizing: border-box; }
body {
  font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif;
  background: var(--bg); color: var(--fg);
  margin: 0; padding: 1.5rem; line-height: 1.5;
}
main { max-width: 1200px; margin: 0 auto; }

/* ---- Banner ---- */
.record-banner {
  background: var(--bg-card); border: 1px solid var(--border);
  border-radius: 8px; padding: 1.25rem 1.5rem; margin-bottom: 1.5rem;
}
.record-banner h1 { font-size: 2rem; margin: 0; color: var(--accent); }
.id-row {
  display: flex; flex-wrap: wrap; gap: 1rem;
  margin: 0.5rem 0 1rem; font-size: 0.88rem; color: var(--fg-muted);
}
.id-key {
  color: var(--fg-muted); font-size: 0.72rem;
  text-transform: uppercase; letter-spacing: 0.05em; margin-right: 0.3rem;
}
.id { font-family: ui-monospace, "SF Mono", Menlo, monospace; }
.verdict-row {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(140px, 1fr));
  gap: 1rem; padding-top: 0.75rem; border-top: 1px solid var(--border);
}
.verdict .verdict-label {
  font-size: 0.72rem; text-transform: uppercase; letter-spacing: 0.05em;
  color: var(--fg-muted); margin-bottom: 0.25rem;
}
.verdict .verdict-val { font-size: 0.95rem; }
.verdict .verdict-val.big { font-size: 1.5rem; font-weight: 600; }
.verdict .verdict-val.small { font-size: 0.82rem; }
.verdict .verdict-sub {
  font-size: 0.74rem; color: var(--fg-muted); margin-top: 0.2rem;
}

/* ---- Section block ---- */
section.block {
  background: var(--bg-card); border: 1px solid var(--border);
  border-radius: 8px; padding: 1rem 1.5rem 1.5rem; margin-bottom: 1.25rem;
}
section.block > h2 {
  font-size: 1.2rem; color: var(--accent); margin: 0.5rem 0 1rem;
  padding-bottom: 0.4rem; border-bottom: 2px solid var(--accent-soft);
}
section.block > h3 {
  font-size: 1rem; margin: 1.25rem 0 0.5rem;
  color: var(--fg); font-weight: 600;
}

/* ---- Generic badge ---- */
.badge {
  display: inline-block;
  font-size: 0.74rem; padding: 0.1rem 0.5rem;
  border-radius: 3px; font-weight: 500;
  font-family: ui-monospace, "SF Mono", Menlo, monospace;
}
.badge-green { background: var(--ok-bg); color: var(--ok); }
.badge-amber { background: var(--warn-bg); color: var(--warn); }
.badge-red { background: var(--bad-bg); color: var(--bad); }
.badge-blue { background: var(--info-bg); color: var(--info); }
.badge-gray { background: var(--gray-bg); color: var(--gray); }
.badge-lavender { background: var(--lav-bg); color: var(--lav); }

/* ---- Species counter (above tissue / cell-type / modulation tables) ---- */
.species-counter {
  font-size: 0.78rem; color: var(--fg-muted);
  margin: 0.25rem 0 0.5rem 0; letter-spacing: 0.01em;
}

/* ---- Sub-grid (used in multiple sections) ---- */
.sub-grid {
  display: grid; grid-template-columns: repeat(auto-fit, minmax(220px, 1fr));
  gap: 0.75rem; margin-bottom: 1rem;
}
.sub.wide { grid-column: span 2; }
.sub-label, .verdict-label {
  font-size: 0.72rem; text-transform: uppercase; letter-spacing: 0.05em;
  color: var(--fg-muted); margin-bottom: 0.25rem;
}
.sub-val { font-size: 0.95rem; }
.sub-val.big { font-size: 1.4rem; font-weight: 600; }
.sub-sub { font-size: 0.78rem; color: var(--fg-muted); margin-top: 0.2rem; }

/* ---- Prose block ---- */
.prose-block {
  background: var(--bg-muted); padding: 0.6rem 0.9rem;
  border-radius: 4px; font-size: 0.92rem; margin: 0.3rem 0;
}
.prose-block .reasoning { margin-left: 0.5rem; }
.quote-label {
  font-size: 0.72rem; text-transform: uppercase; letter-spacing: 0.05em;
  color: var(--fg-muted); margin: 0.5rem 0 0.2rem;
}
blockquote.quote {
  margin: 0; padding: 0.6rem 0.9rem;
  background: var(--quote-bg); border-left: 3px solid var(--quote-border);
  border-radius: 0 4px 4px 0;
  font-family: Georgia, "Times New Roman", serif;
  font-size: 0.94rem; white-space: pre-wrap; word-wrap: break-word;
}
.claim-text { margin: 0.3rem 0 0; }

/* ---- Tables ---- */
table.compact {
  width: 100%; border-collapse: collapse;
  background: var(--bg-card); border: 1px solid var(--border);
  border-radius: 4px; overflow: hidden;
  font-size: 0.86rem; margin: 0.5rem 0;
}
table.compact th, table.compact td {
  text-align: left; padding: 0.4rem 0.6rem;
  border-bottom: 1px solid var(--border); vertical-align: top;
}
table.compact th {
  background: var(--bg-muted); font-weight: 600;
  font-size: 0.74rem; text-transform: uppercase;
  letter-spacing: 0.04em; color: var(--fg-muted);
}
table.compact tbody tr:last-child td { border-bottom: 0; }
table.compact td.small, td.small { font-size: 0.82rem; color: var(--fg-muted); }
.compact-list { margin: 0.3rem 0 0; padding-left: 1.2rem; }
.compact-list li { font-size: 0.88rem; margin-bottom: 0.25rem; }

/* ---- Method cards ---- */
.method-card {
  background: var(--bg-card); border: 1px solid var(--border);
  border-left: 4px solid var(--info); border-radius: 4px;
  padding: 0.75rem 1rem; margin-bottom: 0.75rem;
}
.method-head, .te-head, .contra-head, .anat-head, .mod-head {
  display: flex; flex-wrap: wrap; gap: 0.4rem; margin-bottom: 0.6rem;
}
.abs { margin: 0.5rem 0; }
.ab {
  font-size: 0.85rem; padding: 0.3rem 0.5rem;
  background: var(--bg-muted); border-radius: 3px;
  margin-bottom: 0.25rem;
}
.obs { margin: 0.4rem 0; }
.te-card {
  background: var(--bg-card); border: 1px solid var(--border);
  border-left: 4px solid var(--warn); border-radius: 4px;
  padding: 0.75rem 1rem; margin: 0.5rem 0;
}
.contra-card {
  background: var(--bg-card); border: 1px solid var(--border);
  border-left: 4px solid var(--bad); border-radius: 4px;
  padding: 0.75rem 1rem; margin-bottom: 0.5rem;
}
.anat-card {
  background: var(--bg-card); border: 1px solid var(--border);
  border-left: 4px solid var(--info); border-radius: 4px;
  padding: 0.75rem 1rem; margin-bottom: 0.5rem;
}
.mod-card {
  background: var(--bg-card); border: 1px solid var(--border);
  border-left: 4px solid var(--lav); border-radius: 4px;
  padding: 0.75rem 1rem; margin-bottom: 0.75rem;
}
.mod-states {
  display: grid;
  grid-template-columns: 1fr auto 1fr;
  align-items: center; gap: 0.6rem; margin: 0.5rem 0;
}
.state-cell {
  background: var(--bg-muted); padding: 0.45rem 0.7rem; border-radius: 4px;
}
.state-label {
  font-size: 0.7rem; text-transform: uppercase; letter-spacing: 0.05em;
  color: var(--fg-muted); margin-bottom: 0.2rem;
}
.state-val { font-size: 0.88rem; }
.state-arrow { font-size: 1.5rem; color: var(--accent); text-align: center; }

/* ---- Filters ---- */
.filters-grid {
  display: grid; grid-template-columns: repeat(auto-fit, minmax(260px, 1fr));
  gap: 0.4rem 1rem;
}
.filter-row {
  display: flex; justify-content: space-between;
  padding: 0.3rem 0.5rem;
  border-bottom: 1px dashed var(--border); align-items: center;
  font-size: 0.85rem;
}
.filter-key { color: var(--fg-muted); font-family: ui-monospace, monospace; }

/* ---- Risks ---- */
.risks-grid {
  display: grid; grid-template-columns: repeat(auto-fit, minmax(280px, 1fr));
  gap: 0.75rem;
}
.risk-card {
  background: var(--bg-muted); border-radius: 4px;
  padding: 0.75rem 1rem;
}
.risk-row {
  display: flex; flex-wrap: wrap; gap: 0.4rem; align-items: center;
  margin-bottom: 0.4rem;
}
.risk-label { font-weight: 600; font-size: 0.92rem; }
.risk-detail {
  font-size: 0.82rem; color: var(--fg); margin: 0.3rem 0;
}

/* ---- Evidence cards ---- */
.evidence-card {
  background: var(--bg-card); border: 1px solid var(--border);
  border-left: 4px solid var(--accent); border-radius: 6px;
  padding: 0.9rem 1.2rem; margin-bottom: 1rem;
  scroll-margin-top: 1.5rem;
}
.evi-header { display: flex; flex-direction: column; gap: 0.4rem; margin-bottom: 0.6rem; }
.evi-id-row {
  display: flex; flex-wrap: wrap; gap: 0.5rem;
  align-items: center; font-size: 0.9rem;
}
.evi-id {
  font-family: ui-monospace, monospace; font-weight: 600;
  background: var(--accent-soft); color: var(--accent);
  padding: 0.1rem 0.4rem; border-radius: 3px; font-size: 0.85rem;
}
.section {
  color: var(--fg-muted); font-size: 0.83rem; font-style: italic;
}
.section code { font-style: normal; font-family: ui-monospace, monospace; }
.badges { display: flex; flex-wrap: wrap; gap: 0.3rem; }
a.src {
  text-decoration: none; color: var(--accent);
  font-family: ui-monospace, monospace; font-size: 0.85rem;
}
a.src:hover { text-decoration: underline; }
span.src {
  font-family: ui-monospace, monospace; font-size: 0.85rem;
  color: var(--fg-muted);
}

/* ---- Citation chips ---- */
.evi-chips { display: inline-flex; flex-wrap: wrap; gap: 0.2rem; }
a.evi-chip {
  background: var(--accent-soft); color: var(--accent);
  font-family: ui-monospace, monospace; font-size: 0.74rem;
  padding: 0.05rem 0.35rem; border-radius: 3px;
  text-decoration: none;
}
a.evi-chip:hover { background: var(--accent); color: white; }
.citations { margin-top: 0.4rem; }
.muted { color: var(--fg-muted); }
.muted.small, .small { font-size: 0.82rem; }

/* ---- Risks list ---- */
ul.risks { margin: 0.3rem 0 0; padding-left: 1.2rem; }
ul.risks li { font-size: 0.88rem; margin-bottom: 0.2rem; }

/* ---- Timing section ---- */
.timing-bar {
  display: flex; width: 100%; height: 28px;
  border-radius: 4px; overflow: hidden;
  background: var(--bg-muted);
  border: 1px solid var(--border);
  margin: 0.5rem 0 0.4rem;
}
.bar-seg { height: 100%; }
.bar-legend-row {
  display: flex; flex-wrap: wrap; gap: 0.6rem 1rem;
  margin-bottom: 0.4rem;
  align-items: center;
}
.bar-legend { display: inline-flex; align-items: center; gap: 0.3rem; }
details.timing-detail { margin-top: 0.5rem; }
details.timing-detail summary {
  cursor: pointer; color: var(--fg-muted);
  font-size: 0.86rem; padding: 0.3rem 0;
}
table.timing-table td.num, table.timing-table th.num {
  text-align: right; font-variant-numeric: tabular-nums;
}
table.timing-table code {
  font-family: ui-monospace, monospace; font-size: 0.78rem;
}

footer {
  margin-top: 2rem; padding-top: 1rem;
  border-top: 1px solid var(--border);
  color: var(--fg-muted); font-size: 0.78rem; text-align: center;
}
"""
