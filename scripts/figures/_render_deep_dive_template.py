"""HTML/CSS template for ``render_deep_dive_html.py``."""

from __future__ import annotations

HTML_TEMPLATE = """<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="UTF-8">
<title>{symbol} — surface_annotator deep dive</title>
<link rel="preconnect" href="https://fonts.googleapis.com">
<link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>
<link href="https://fonts.googleapis.com/css2?family=Manrope:wght@300;400;500;600;700;800&family=Playfair+Display:ital,wght@0,400..700;1,400..600&display=swap" rel="stylesheet">
<style>
:root {{
  --primary: #BC3C4C; --secondary: #3D6B60; --accent: #F4AA28;
  --bg: #FBF7F2; --bg-warm: #F3ECE5; --ink: #1F1718; --line: #E6DAD4;
  --neutral: #6F5D5A; --code-bg: #F5EFE8; --code-line: #E6DAD4;
}}
* {{ box-sizing: border-box; }}
html, body {{ margin: 0; padding: 0; background: var(--bg); }}
body {{ font-family: "Manrope", -apple-system, BlinkMacSystemFont, system-ui, sans-serif;
  font-size: 15.5px; line-height: 1.6; color: var(--ink); font-weight: 400; }}
header {{ background: linear-gradient(135deg, #F3ECE5 0%, #FBF7F2 100%);
  border-bottom: 1px solid var(--line); padding: 36px 48px 28px; }}
header .eyebrow {{ font-size: 11px; font-weight: 700; letter-spacing: 0.12em;
  text-transform: uppercase; color: var(--primary); margin: 0 0 8px 0; }}
header h1 {{ font-family: "Playfair Display", Georgia, serif; font-weight: 600;
  font-size: 38px; letter-spacing: -0.02em; margin: 0 0 12px 0; color: var(--ink); }}
header .tagline {{ color: var(--neutral); font-size: 14.5px; margin: 0 0 16px 0; max-width: 720px; }}
header .meta-row {{ display: flex; flex-wrap: wrap; gap: 8px; font-size: 12.5px; }}
header .meta-row .chip {{ display: inline-flex; align-items: center; gap: 6px;
  background: white; border: 1px solid var(--line); padding: 4px 12px;
  border-radius: 999px; color: var(--neutral); font-weight: 500; }}
header .meta-row .chip strong {{ color: var(--ink); font-weight: 600; }}
nav {{ position: sticky; top: 0; background: rgba(251, 247, 242, 0.95);
  backdrop-filter: blur(8px); border-bottom: 1px solid var(--line); padding: 12px 48px;
  display: flex; gap: 6px; z-index: 10; flex-wrap: wrap; }}
nav a {{ color: var(--neutral); text-decoration: none; font-size: 13px;
  font-weight: 500; padding: 6px 12px; border-radius: 999px; }}
nav a:hover {{ background: var(--bg-warm); color: var(--primary); }}
main {{ max-width: 1040px; margin: 0 auto; padding: 36px 48px 96px; }}
section {{ margin-bottom: 56px; scroll-margin-top: 80px; }}
section h2 {{ font-family: "Playfair Display", Georgia, serif; font-weight: 600;
  font-size: 26px; letter-spacing: -0.01em; margin: 0 0 6px 0; color: var(--ink); }}
section h2::after {{ content: ""; display: block; width: 48px; height: 3px;
  margin-top: 10px; background: var(--primary); border-radius: 2px; }}
section .lede {{ color: var(--neutral); font-size: 13.5px; margin: 0 0 20px 0; }}
.kv {{ display: grid; grid-template-columns: 220px 1fr; gap: 6px 18px;
  background: white; border: 1px solid var(--line); border-radius: 10px; padding: 18px 24px; }}
.kv dt {{ color: var(--neutral); font-weight: 500; font-size: 13.5px; }}
.kv dd {{ margin: 0; color: var(--ink); font-size: 14.5px; }}
.rationale, .reasoning {{ background: white; border: 1px solid var(--line);
  border-left: 4px solid var(--primary); border-radius: 8px; padding: 22px 28px;
  white-space: pre-wrap; font-size: 15px; }}
.reasoning {{ border-left-color: var(--secondary); }}
.evi {{ background: white; border: 1px solid var(--line); border-radius: 8px;
  padding: 16px 22px; margin-bottom: 14px; }}
.evi-head {{ display: flex; gap: 8px; flex-wrap: wrap; align-items: center; margin-bottom: 8px; }}
.evi-id {{ font-family: "JetBrains Mono", Menlo, monospace; font-size: 12.5px;
  color: var(--neutral); font-weight: 600; }}
.evi-claim {{ font-size: 14.5px; line-height: 1.55; color: var(--ink); }}
.evi-spans {{ margin-top: 8px; font-size: 12.5px; color: var(--neutral); }}
.evi-spans a {{ color: var(--secondary); text-decoration: none; font-weight: 500; }}
.evi-spans a:hover {{ text-decoration: underline; }}
.evi-warnings {{ margin-top: 10px; padding: 10px 14px; background: #fff4ec;
  border: 1px solid #f0d0b0; border-radius: 6px; font-size: 12.5px;
  color: #8a4f1a; }}
.evi-warnings ul {{ margin: 4px 0 0 0; padding-left: 20px; }}
.chip {{ display: inline-flex; align-items: center; padding: 2px 10px;
  border-radius: 999px; font-size: 11px; font-weight: 600;
  background: var(--bg-warm); color: var(--neutral); border: 1px solid var(--line); }}
.chip-primary {{ background: #fde8eb; color: var(--primary); border-color: #f4c8cf; }}
.chip-secondary {{ background: #e3eee9; color: var(--secondary); border-color: #c7ddd1; }}
.chip-supports {{ background: #e8f0e3; color: #4a7c3a; border-color: #cfdfc4; }}
.chip-refutes {{ background: #fce8e8; color: #b34646; border-color: #f0c8c8; }}
.chip-concordant {{ background: #e8f0e3; color: #4a7c3a; border-color: #cfdfc4; }}
.chip-discordant {{ background: #fce8e8; color: #b34646; border-color: #f0c8c8; }}
.chip-warning {{ background: #fff4ec; color: #8a4f1a; border-color: #f0d0b0; }}
.chip-verified {{ background: #e8f0e3; color: #4a7c3a; border-color: #cfdfc4; }}
.chip-neutral {{ background: #f0ece6; color: var(--neutral); border-color: var(--line); }}
.induced, .assay {{ background: white; border: 1px solid var(--line); border-radius: 8px;
  padding: 14px 20px; margin-bottom: 12px; }}
.induced p {{ margin: 6px 0 8px 0; font-size: 14px; }}
.cited {{ font-size: 12px; color: var(--neutral); font-family: "JetBrains Mono", Menlo, monospace; }}
.nil {{ color: var(--neutral); font-style: italic; }}
table.searchlog {{ width: 100%; border-collapse: collapse; background: white;
  border: 1px solid var(--line); border-radius: 8px; overflow: hidden; font-size: 13.5px; }}
table.searchlog th {{ background: var(--bg-warm); text-align: left; padding: 10px 14px;
  font-weight: 600; color: var(--neutral); font-size: 12px; text-transform: uppercase; letter-spacing: 0.05em; }}
table.searchlog td {{ padding: 8px 14px; border-top: 1px solid var(--line); vertical-align: top; }}
table.searchlog code {{ font-family: "JetBrains Mono", Menlo, monospace; font-size: 12px;
  background: var(--code-bg); padding: 1px 6px; border-radius: 4px; color: var(--ink); }}
details.raw {{ background: var(--code-bg); border: 1px solid var(--code-line);
  border-radius: 8px; padding: 0; margin-top: 12px; }}
details.raw summary {{ cursor: pointer; padding: 12px 18px; font-weight: 600;
  color: var(--neutral); font-size: 13px; }}
details.raw pre {{ margin: 0; padding: 16px 22px; max-height: 480px; overflow: auto;
  font-family: "JetBrains Mono", Menlo, monospace; font-size: 11.5px; line-height: 1.5; }}
footer {{ max-width: 1040px; margin: 0 auto; padding: 24px 48px 64px;
  color: var(--neutral); font-size: 12.5px; border-top: 1px solid var(--line); }}
</style>
</head>
<body>
<header>
  <p class="eyebrow">surface_annotator deep dive · {schema_version}</p>
  <h1>{symbol} <span style="color: var(--neutral); font-weight: 400; font-size: 24px;">({uniprot_acc})</span></h1>
  <p class="tagline">{tldr}</p>
  <div class="meta-row">
    <span class="chip"><strong>Tier:</strong> {tier}</span>
    <span class="chip"><strong>Confidence:</strong> {confidence}</span>
    <span class="chip"><strong>Triage signal:</strong> {triage_signal}</span>
    <span class="chip"><strong>Model:</strong> {model_path}</span>
    <span class="chip"><strong>Evidence:</strong> {n_evi} ({n_primary} primary / {n_secondary} secondary)</span>
  </div>
</header>
<nav>
  <a href="#summary">Summary</a>
  <a href="#rationale">Rationale</a>
  <a href="#surface">Surface biology</a>
  <a href="#induced">Induced presentation</a>
  <a href="#assays">Assays</a>
  <a href="#features">Protein features</a>
  <a href="#isoforms">Isoforms</a>
  <a href="#orthology">Orthology</a>
  <a href="#risk">Risk flags</a>
  <a href="#dbcompare">DB comparison</a>
  <a href="#evidence">Evidence ({n_evi})</a>
  <a href="#search">Search log</a>
  <a href="#raw">Raw JSON</a>
</nav>
<main>

<section id="summary">
  <h2>Summary</h2>
  <p class="lede">gene → uniprot → triage signal in one glance.</p>
  <dl class="kv">
    <dt>HGNC symbol</dt><dd>{symbol} ({hgnc_id})</dd>
    <dt>UniProt accession</dt><dd><a href="https://www.uniprot.org/uniprotkb/{uniprot_acc}" target="_blank" rel="noopener">{uniprot_acc}</a></dd>
    <dt>NCBI gene ID</dt><dd><a href="https://www.ncbi.nlm.nih.gov/gene/{ncbi_gene_id}" target="_blank" rel="noopener">{ncbi_gene_id}</a></dd>
    <dt>Ensembl gene</dt><dd>{ensembl_gene}</dd>
    <dt>Canonical isoform</dt><dd>{canonical_isoform}</dd>
    <dt>Surface status</dt><dd>{surface_status}</dd>
    <dt>Topology</dt><dd>{topology}</dd>
    <dt>Anchor type</dt><dd>{anchor_type}</dd>
    <dt>Exposure class</dt><dd>{exposure_class}</dd>
  </dl>
</section>

<section id="rationale">
  <h2>Rationale</h2>
  <p class="lede">Sonnet's synthesis across the evidence pool.</p>
  <div class="rationale">{rationale}</div>
  <h3 style="margin: 24px 0 8px 0; font-family: 'Playfair Display'; font-size: 18px;">Confidence reasoning</h3>
  <div class="reasoning">{confidence_reasoning}</div>
</section>

<section id="surface">
  <h2>Surface biology</h2>
  <dl class="kv">
    <dt>Surface status</dt><dd>{surface_status}</dd>
    <dt>Topology</dt><dd>{topology}</dd>
    <dt>Anchor type</dt><dd>{anchor_type}</dd>
    <dt>Exposure class</dt><dd>{exposure_class}</dd>
    <dt>Extracellular domain size (aa)</dt><dd>{ecd_size}</dd>
    <dt>Accessibility</dt><dd>{ecd_access}</dd>
    <dt>Shedding documented</dt><dd>{shedding}</dd>
  </dl>
  <p class="lede" style="margin-top: 16px;">{ecd_notes}</p>
</section>

<section id="induced">
  <h2>Induced presentation</h2>
  <p class="lede">Context-specific contexts where the protein reaches the cell surface.</p>
  {induced_html}
</section>

<section id="assays">
  <h2>Surface-localization assays</h2>
  <p class="lede">Experimental observations of PM localization.</p>
  {assays_html}
</section>

<section id="features">
  <h2>Protein features</h2>
  <dl class="kv">
    <dt>Length (aa)</dt><dd>{protein_length}</dd>
    <dt>TM domain count</dt><dd>{tm_count}</dd>
    <dt>Signal peptide</dt><dd>{signal_peptide}</dd>
    <dt>Topology string</dt><dd><code>{topology_string}</code></dd>
    <dt>UniProt keywords</dt><dd>{uniprot_keywords}</dd>
    <dt>SURFY ML score</dt><dd>{surfy_score}</dd>
    <dt>Almén class</dt><dd>{almen}</dd>
    <dt>CD designation</dt><dd>{cd_designation}</dd>
  </dl>
</section>

<section id="isoforms">
  <h2>Isoform accessibility</h2>
  <p class="lede">Per-isoform surface call and divergence from canonical.</p>
  {isoforms_html}
</section>

<section id="orthology">
  <h2>Orthology</h2>
  <p class="lede">Cross-species concordance — sanity check on the human call, preclinical-model selector.</p>
  {orthology_html}
</section>

<section id="risk">
  <h2>Risk flags</h2>
  <p class="lede">Structured risks (shedding / secreted form) flagged for downstream consumers.</p>
  {risk_html}
</section>

<section id="dbcompare">
  <h2>DB comparison</h2>
  <p class="lede">Per-source surface vote from the deep-dive's own re-vote, alongside whether the gene was admitted to the canonical M1 candidate_universe.</p>
  {db_compare_html}
</section>

<section id="evidence">
  <h2>Evidence ({n_evi})</h2>
  <p class="lede">Each evidence packet is a claim with at least one supporting source span (UniProt / PubMed / PMC). "Unverified" chip means the agent cited a source but the substring anchor failed — claim is persisted with the warning rather than dropped.</p>
  {evidence_html}
</section>

<section id="search">
  <h2>Search log</h2>
  <p class="lede">Queries the deep-dive agent issued during evidence gathering.</p>
  {search_html}
</section>

<section id="raw">
  <h2>Raw JSON</h2>
  <p class="lede">Full annotation record as emitted by the surface_annotator agent.</p>
  <details class="raw">
    <summary>Show / hide ({n_chars:,} chars)</summary>
    <pre>{raw_json}</pre>
  </details>
</section>

</main>
<footer>
  Generated from <code>data/annotations/{symbol}.json</code> · schema {schema_version} · model {model_path}
</footer>
</body>
</html>
"""
