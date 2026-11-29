"""CSS stylesheet for plan-trim-select QC HTML rendering."""

from __future__ import annotations

_CSS = r"""
:root {
  --bg: #fafaf7;
  --bg-card: #ffffff;
  --bg-muted: #f1f0eb;
  --fg: #222;
  --fg-muted: #6b6b6b;
  --border: #e2e0d8;
  --accent: #7a1d3f;        /* maroon */
  --accent-soft: #f3e2e8;
  --quote-bg: #f7f4ee;
  --quote-border: #c8a35e;  /* amber */
  --ok: #2c6e4b;
  --ok-bg: #e0f0e6;
  --warn: #8a5a00;
  --warn-bg: #fbeed1;
  --bad: #8a1d1d;
  --bad-bg: #f7d8d8;
  --info: #1d4f8a;
  --info-bg: #d8e6f7;
  --gray: #555;
  --gray-bg: #e8e8e3;
  --lav: #4e3c8a;
  --lav-bg: #e5dcf7;
}

* { box-sizing: border-box; }

body {
  font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif;
  background: var(--bg);
  color: var(--fg);
  margin: 0;
  padding: 1.5rem;
  line-height: 1.5;
}

main { max-width: 1100px; margin: 0 auto; }

header.summary {
  background: var(--bg-card);
  border: 1px solid var(--border);
  border-radius: 8px;
  padding: 1.25rem 1.5rem;
  margin-bottom: 1.5rem;
}
header.summary h1 {
  font-size: 1.5rem;
  margin: 0 0 0.5rem;
  color: var(--accent);
}
header.summary .uniprot {
  color: var(--fg-muted);
  font-weight: 400;
  font-size: 1rem;
  font-family: ui-monospace, "SF Mono", Menlo, monospace;
}
.summary-row {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(120px, 1fr));
  gap: 1rem;
  margin-top: 0.5rem;
}
.stat .stat-label {
  font-size: 0.72rem;
  text-transform: uppercase;
  letter-spacing: 0.05em;
  color: var(--fg-muted);
  margin-bottom: 0.2rem;
}
.stat .stat-val { font-size: 1rem; }
.stat .stat-val.big { font-size: 1.4rem; font-weight: 600; }
.stat .stat-sub {
  font-size: 0.75rem;
  color: var(--fg-muted);
  margin-top: 0.15rem;
}
.sources-row {
  margin-top: 1rem;
  padding-top: 0.75rem;
  border-top: 1px solid var(--border);
}
.src-chips { margin-top: 0.4rem; display: flex; flex-wrap: wrap; gap: 0.5rem; }
.src-chip {
  display: inline-flex;
  align-items: center;
  gap: 0.3rem;
  background: var(--bg-muted);
  padding: 0.15rem 0.5rem;
  border-radius: 4px;
  font-size: 0.85rem;
}
.src-chip .count { color: var(--fg-muted); font-size: 0.8rem; }
.src-chip-shared { background: var(--ok-bg); }
.src-chip-a1     { background: var(--accent-soft); }
.src-chip-a2     { background: var(--lav-bg); }

h2 {
  font-size: 1.15rem;
  color: var(--accent);
  margin: 1.5rem 0 0.5rem;
  padding-bottom: 0.25rem;
  border-bottom: 2px solid var(--accent-soft);
}

article.claim {
  background: var(--bg-card);
  border: 1px solid var(--border);
  border-left: 4px solid var(--accent);
  border-radius: 6px;
  padding: 1rem 1.25rem;
  margin-bottom: 1rem;
}
.claim-header {
  display: flex;
  flex-direction: column;
  gap: 0.4rem;
  margin-bottom: 0.75rem;
}
.claim-id-row {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 0.6rem;
  font-size: 0.9rem;
}
.evidence-id {
  font-family: ui-monospace, "SF Mono", Menlo, monospace;
  font-weight: 600;
  background: var(--accent-soft);
  color: var(--accent);
  padding: 0.1rem 0.4rem;
  border-radius: 3px;
  font-size: 0.85rem;
}
.section {
  color: var(--fg-muted);
  font-size: 0.85rem;
  font-style: italic;
}
.fig { font-style: normal; font-family: ui-monospace, monospace; }
.badges { display: flex; flex-wrap: wrap; gap: 0.35rem; }
.badge {
  font-size: 0.74rem;
  padding: 0.1rem 0.5rem;
  border-radius: 3px;
  font-weight: 500;
  font-family: ui-monospace, "SF Mono", Menlo, monospace;
}
.badge-green   { background: var(--ok-bg);   color: var(--ok); }
.badge-amber   { background: var(--warn-bg); color: var(--warn); }
.badge-red     { background: var(--bad-bg);  color: var(--bad); }
.badge-blue    { background: var(--info-bg); color: var(--info); }
.badge-gray    { background: var(--gray-bg); color: var(--gray); }
.badge-lavender{ background: var(--lav-bg);  color: var(--lav); }

.quote-label {
  font-size: 0.72rem;
  text-transform: uppercase;
  letter-spacing: 0.05em;
  color: var(--fg-muted);
  margin-bottom: 0.3rem;
}
.quote-block { margin: 0.6rem 0; }
blockquote.quote {
  margin: 0;
  padding: 0.6rem 0.9rem;
  background: var(--quote-bg);
  border-left: 3px solid var(--quote-border);
  border-radius: 0 4px 4px 0;
  font-family: Georgia, "Times New Roman", serif;
  font-size: 0.95rem;
  white-space: pre-wrap;
  word-wrap: break-word;
}
.agent-claim { margin: 0.6rem 0; }
.claim-text {
  margin: 0;
  padding: 0.6rem 0.9rem;
  background: var(--bg-muted);
  border-radius: 4px;
  font-size: 0.95rem;
}
.assay-context {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(220px, 1fr));
  gap: 0.4rem;
  margin-top: 0.75rem;
  padding-top: 0.75rem;
  border-top: 1px dashed var(--border);
}
.ac-item {
  display: flex;
  gap: 0.5rem;
  font-size: 0.82rem;
  font-family: ui-monospace, monospace;
}
.ac-key { color: var(--fg-muted); }
.ac-val { color: var(--fg); }

a.src {
  text-decoration: none;
  color: var(--accent);
  font-family: ui-monospace, monospace;
  font-size: 0.85rem;
}
a.src:hover { text-decoration: underline; }
span.src {
  font-family: ui-monospace, monospace;
  font-size: 0.85rem;
  color: var(--fg-muted);
}

table {
  width: 100%;
  border-collapse: collapse;
  background: var(--bg-card);
  border: 1px solid var(--border);
  border-radius: 4px;
  overflow: hidden;
  font-size: 0.88rem;
}
table th, table td {
  text-align: left;
  padding: 0.45rem 0.65rem;
  border-bottom: 1px solid var(--border);
  vertical-align: top;
}
table th {
  background: var(--bg-muted);
  font-weight: 600;
  font-size: 0.78rem;
  text-transform: uppercase;
  letter-spacing: 0.04em;
  color: var(--fg-muted);
}
table td.num { text-align: right; font-variant-numeric: tabular-nums; }
table td code { font-size: 0.82rem; }
table tbody tr:last-child td { border-bottom: 0; }
tr.row-error td { background: var(--bad-bg); }
.err-msg {
  margin-top: 0.3rem;
  color: var(--bad);
  font-family: ui-monospace, monospace;
  font-size: 0.78rem;
}
td.intent { color: var(--fg-muted); font-size: 0.82rem; }

details {
  margin: 1rem 0;
  background: var(--bg-card);
  border: 1px solid var(--border);
  border-radius: 6px;
  padding: 0.5rem 1rem;
}
details summary {
  cursor: pointer;
  font-weight: 600;
  color: var(--accent);
  padding: 0.3rem 0;
}
details[open] { padding-bottom: 1rem; }

.plan-rationale { font-size: 0.88rem; margin-top: 0.4rem; }
.muted { color: var(--fg-muted); }

.selector-notes, .additional-searches { margin-top: 1rem; }
.selector-notes p {
  margin: 0.3rem 0 0;
  padding: 0.6rem 0.9rem;
  background: var(--bg-muted);
  border-radius: 4px;
}

.warnings {
  background: var(--warn-bg);
  border: 1px solid var(--warn);
  color: var(--warn);
  padding: 0.75rem 1rem;
  border-radius: 4px;
  margin: 1rem 0;
}
.warnings ul { margin: 0.3rem 0 0; padding-left: 1.5rem; }

footer {
  margin-top: 2rem;
  padding-top: 1rem;
  border-top: 1px solid var(--border);
  color: var(--fg-muted);
  font-size: 0.78rem;
  text-align: center;
}
"""
