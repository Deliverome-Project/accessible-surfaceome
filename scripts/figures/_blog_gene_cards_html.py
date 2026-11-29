"""HTML/CSS composition and 3Dmol viewer wiring for
``blog_gene_cards_klk2_src_cd63.py``.
"""

from __future__ import annotations

import os
import textwrap
from pathlib import Path

# ── Topology coloring (mirrors viewer's TOPOLOGY_COLORS) ─────────────
TOPOLOGY_COLORS = {
    "M": "#FFD579",  # TM helix / membrane-associated — gold
    "O": "#8878C8",  # extracellular — lavender
    "I": "#A9CFA8",  # intracellular — soft green
    "S": "#DD5955",  # signal peptide — red
}

_DEFAULT_SCRATCH = Path(
    os.environ.get(
        "BLOG_CARD_SCRATCH",
        "/tmp/blog_gene_cards_klk2_src_cd63",
    )
)


_CSS = """
:root {
  --maroon-deepest: #3e0a18;
  --maroon-dark: #6e1428;
  --maroon-mid: #922038;
  --maroon-light: #bc3c4c;
  --teal-deepest: #152e28;
  --teal-mid: #3d6b60;
  --amber-dark: #8c4210;
  --amber-mid: #c07830;
  --amber-bright: #f4aa28;
  --lavender-dark: #3a2888;
  --lavender-bright: #8878c8;
  --success: #1b5e3f;
  --ink: #1f1718;
  --ink-soft: #2a2122;
  --muted: #6f5d5a;
  --line: rgba(31, 23, 24, 0.10);
  --line-soft: rgba(31, 23, 24, 0.06);
  --bg: #fefefe;
  --bg-warm: #f3ece5;
  --surface-soft: #fbf7f2;
  --font-display: "Playfair Display", Georgia, serif;
  --font-sans: "Manrope", -apple-system, "Helvetica Neue", sans-serif;
}

* { box-sizing: border-box; }
html, body {
  margin: 0;
  padding: 24px;
  background: var(--bg);
  font-family: var(--font-sans);
  color: var(--ink);
  -webkit-font-smoothing: antialiased;
  -moz-osx-font-smoothing: grayscale;
}

.grid {
  display: grid;
  grid-template-columns: repeat(3, 1fr);
  gap: 18px;
  width: 100%;
}

.card {
  background: var(--bg);
  border: 1px solid var(--line);
  border-radius: 14px;
  padding: 22px 22px 18px;
  display: flex;
  flex-direction: column;
  gap: 14px;
  min-width: 0;
}

.header-row { display: flex; flex-direction: column; gap: 4px; }
.symbol {
  font-family: var(--font-display);
  font-weight: 700;
  font-size: 44px;
  line-height: 1;
  letter-spacing: -0.02em;
  color: var(--maroon-deepest);
  margin: 0 0 4px;
}
.name {
  font-family: var(--font-sans);
  font-weight: 500;
  font-size: 13px;
  color: var(--ink);
  margin: 0;
  line-height: 1.3;
}
/* .idrow removed — UniProt / NCBI / Ensembl identifier row dropped */

.sources {
  display: flex;
  align-items: center;
  gap: 8px;
  font-family: var(--font-sans);
  font-size: 11px;
  color: var(--muted);
  letter-spacing: 0.04em;
  text-transform: uppercase;
}
.dot {
  display: inline-block;
  width: 10px; height: 10px;
  border-radius: 50%;
  vertical-align: -1px;
  margin-right: 4px;
}
.src-label { font-weight: 500; }
.benchmark-row {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 10px;
  font-family: var(--font-sans);
  font-size: 11px;
  text-transform: uppercase;
  letter-spacing: 0.04em;
  color: var(--muted);
}

/* StatusPill — soft-fill tinted bg + deeper-tone text, no border
   (except neutral). Matches viewer's StatusPill.module.css */
.pill {
  display: inline-flex;
  align-items: center;
  gap: 0.35rem;
  padding: 0.18rem 0.5rem;
  border-radius: 999px;
  font-family: var(--font-sans);
  font-weight: 500;
  text-transform: uppercase;
  letter-spacing: 0.05em;
  font-size: 10px;
  line-height: 1;
  background: transparent;
  border: 1px solid transparent;
}
.pill.lg { padding: 0.22rem 0.6rem; font-size: 11px; }
.tone-neutral  { color: var(--ink-soft); border-color: var(--line); }
.tone-maroon   { color: var(--maroon-dark); background: rgba(146, 32, 56, 0.10); }
.tone-teal     { color: var(--teal-deepest); background: rgba(61, 107, 96, 0.10); }
.tone-amber    { color: var(--amber-dark); background: rgba(192, 120, 48, 0.10); }
.tone-lavender { color: var(--lavender-dark); background: rgba(88, 72, 168, 0.10); }
.tone-success  { color: var(--success); background: rgba(46, 122, 85, 0.10); }
.tone-danger   { color: var(--maroon-dark); background: rgba(146, 32, 56, 0.10); }

/* Pill with embedded label: "LABEL · VALUE" */
.pill .lbl { opacity: 0.72; font-weight: 400; margin-right: 0.2rem; }

/* Structure card — NO border, no background. Same height across all
   3 cards so the card bottoms align. KLK2's globular shape gets
   extra zoom (inside the same 240px box) so it fills the area —
   see the per-gene zoom factor in the JS init below. */
.structure {
  border: none;
  background: var(--bg);
  border-radius: 10px;
  height: 240px;
  position: relative;
}
.structure-legend {
  font-family: var(--font-sans);
  font-size: 9.5px;
  color: var(--muted);
  letter-spacing: 0.05em;
  display: flex;
  gap: 12px;
  margin-top: 4px;
  flex-wrap: wrap;
}
.legend-swatch {
  display: inline-block;
  width: 9px; height: 9px;
  border-radius: 2px;
  vertical-align: -1px;
  margin-right: 4px;
}

/* Vitals 2×2 grid — pure typography, NO background fills. Eyebrow
   label in muted Manrope; value in italic Playfair, tone-colored
   via the .h-vital-display.tone-* convention from the viewer. The
   tone classes set TEXT color only, no background. */
.vitals {
  display: grid;
  grid-template-columns: 1fr 1fr;
  gap: 12px 18px;
  margin: 4px 0;
  background: transparent;
}
.vital { display: flex; flex-direction: column; gap: 4px; min-width: 0; background: transparent; }
.vitalK {
  font-family: var(--font-sans);
  font-size: 9px;
  font-weight: 500;
  letter-spacing: 0.10em;
  text-transform: uppercase;
  color: var(--muted);
  background: transparent;
}
.vitalV {
  font-family: var(--font-display);
  font-style: italic;
  font-weight: 500;
  font-size: 18px;
  line-height: 1.1;
  letter-spacing: -0.015em;
  color: var(--ink);
  background: transparent;
}
.vitalV.tone-success { color: var(--success); }
.vitalV.tone-amber   { color: var(--amber-dark); }
.vitalV.tone-danger  { color: var(--maroon-light); }
.vitalV.tone-neutral { color: var(--muted); }

/* Secondary chips — 2 clean columns for readability. Pills keep
   the viewer's soft-fill styling (10% tint + deeper text color)
   because chips IS where the viewer puts colored tints. */
.chips {
  display: grid;
  grid-template-columns: 1fr 1fr;
  /* Pin each chip row to a minimum height so corresponding rows
     line up across the 3-card strip — without this, a card with a
     short chip on row N renders at a different y-coord than a card
     whose row-N chip wraps to 2+ lines. Min covers a 1-line chip
     comfortably; rows grow taller naturally when content wraps. */
  grid-auto-rows: minmax(2.4rem, auto);
  align-items: stretch;
  column-gap: 8px;
  row-gap: 6px;
  margin-top: 2px;
}
.chips .pill {
  /* In a 2-column grid each chip is its own cell — start text from
     the left so the column reads as an aligned list. */
  justify-content: flex-start;
  /* Vertical fill within the cell so all chips in a row share the
     same height — pairs with grid-auto-rows minmax for cross-card
     row alignment. */
  align-self: stretch;
  align-items: center;
}
"""


def _build_topology_segments(topology: str) -> list[tuple[int, int, str]]:
    """Compress a topology string into (start_resi, end_resi, state) runs.
    1-indexed residue numbers."""
    if not topology:
        return []
    out: list[tuple[int, int, str]] = []
    start = 1
    cur = topology[0]
    for i in range(1, len(topology)):
        if topology[i] != cur:
            out.append((start, i, cur))
            start = i + 1
            cur = topology[i]
    out.append((start, len(topology), cur))
    return out


def _verdict_tone(verdict: str) -> str:
    return {
        "yes": "success",
        "contextual": "amber",
        "no": "neutral",
    }.get(verdict, "neutral")


def _build_html(genes: list[dict], scratch: Path | None = None) -> str:
    scratch_dir = scratch or _DEFAULT_SCRATCH
    cards: list[str] = []
    for g in genes:
        # Source dot row
        db_dots = []
        for db_name, called in g["db_flags"].items():
            color = {
                "UniProt": "#bc3c4c",  # maroon-light
                "GO": "#3d6b60",  # teal-mid
                "HPA": "#f4aa28",  # amber-bright
                "SURFY": "#8878c8",  # lavender-bright
                "CSPA": "#6e1428",  # maroon-dark
            }[db_name]
            dot_color = color if called else "rgba(31,23,24,0.15)"
            db_dots.append(
                f'<span class="src-label">'
                f'<span class="dot" style="background:{dot_color}"></span>{db_name}</span>'
            )
        n_called = sum(g["db_flags"].values())
        src_strip = (
            f'<div class="sources">Sources · {n_called}/5 · '
            + " ".join(db_dots)
            + "</div>"
        )

        # Vital cells (4)
        vital_cells = "".join(
            f'<div class="vital"><div class="vitalK">{k}</div>'
            f'<div class="vitalV tone-{tone}">{v}</div></div>'
            for k, v, tone in g["vitals"]
        )

        # Chips
        chips = []
        for entry in g["chips"]:
            label, value, tone = entry
            if label is None:
                chips.append(f'<span class="pill tone-{tone}">{value}</span>')
            else:
                chips.append(
                    f'<span class="pill tone-{tone}">'
                    f'<span class="lbl">{label}</span>{value}</span>'
                )

        # Topology legend (only show states actually present in the protein)
        states_present = set(g["topology_str"])
        legend_items = []
        legend_map = [
            ("O", "Extracellular"),
            ("M", "Membrane"),
            ("I", "Intracellular"),
            ("S", "Signal peptide"),
        ]
        if g.get("globular"):
            # Matches the viewer's TopologyLegend: one "Globular" swatch.
            legend_map = [("M", "Globular")]
        for state, label in legend_map:
            if state in states_present:
                legend_items.append(
                    f'<span><span class="legend-swatch" '
                    f'style="background:{TOPOLOGY_COLORS[state]}"></span>{label}</span>'
                )
        legend_html = (
            f'<div class="structure-legend">{"".join(legend_items)}</div>'
            if legend_items
            else ""
        )

        card_html = textwrap.dedent(f"""
        <div class="card">
          <div class="header-row">
            <h1 class="symbol">{g["symbol"]}</h1>
            <p class="name">{g["name"]}</p>
          </div>
          {src_strip}
          <div class="structure" id="viewer-{g["symbol"]}"></div>
          {legend_html}
          <div class="vitals">{vital_cells}</div>
          <div class="chips">{"".join(chips)}</div>
        </div>
        """).strip()
        cards.append(card_html)

    # 3Dmol initialization JS — one viewer per card, oriented PDB
    # injected from Python, topology coloring applied per-segment.
    js_parts: list[str] = []
    for g in genes:
        symbol = g["symbol"]
        pdb_path = scratch_dir / f"oriented_{symbol}.pdb"
        # JS expects the PDB content inline (not loaded over fetch);
        # gives playwright a deterministic page that doesn't depend on
        # AFDB being reachable at screenshot time.
        pdb_js = pdb_path.read_text().replace("\\", "\\\\").replace("`", "\\`")
        segments = _build_topology_segments(g["topology_str"])
        segment_calls = []
        for start, end, state in segments:
            color = TOPOLOGY_COLORS.get(state, "#cccccc")
            segment_calls.append(
                f'  viewer.setStyle({{resi: "{start}-{end}"}}, '
                f'{{cartoon: {{color: "{color}", opacity: 1.0}}}});'
            )
        slab_call = ""
        if g.get("has_membrane_slab") and g.get("membrane"):
            m = g["membrane"]
            cx = (m["x_min"] + m["x_max"]) / 2
            cz = (m["z_min"] + m["z_max"]) / 2
            cy = (m["y_min"] + m["y_max"]) / 2
            w = m["x_max"] - m["x_min"]
            h = abs(m["y_max"] - m["y_min"])
            d = m["z_max"] - m["z_min"]
            # Thicken slab to ~28 Å so it reads as a true bilayer
            h = max(h, 28.0)
            slab_call = (
                f"  viewer.addBox({{"
                f"center: {{x: {cx:.2f}, y: {cy:.2f}, z: {cz:.2f}}}, "
                f"dimensions: {{w: {w:.2f}, h: {h:.2f}, d: {d:.2f}}}, "
                f'color: "#FBE3A7", opacity: 0.32, wireframe: false}});'
            )
        # Per-gene zoom factor. KLK2's globular shape was small inside
        # the 240px structure box — zoom in more so it fills the area
        # and the card bottom stays aligned with SRC/CD63 instead of
        # extending the card. TM-containing structures (SRC, CD63)
        # stay at the standard 1.15 so the helices + membrane slab
        # have room to breathe.
        zoom_factor = 1.75 if symbol == "KLK2" else 1.15
        js_parts.append(
            textwrap.dedent(f"""
        (function() {{
          var el = document.getElementById("viewer-{symbol}");
          var viewer = $3Dmol.createViewer(el, {{backgroundColor: "white"}});
          var pdbText = `{pdb_js}`;
          viewer.addModel(pdbText, "pdb");
{chr(10).join(segment_calls)}
{slab_call}
          viewer.zoomTo();
          viewer.zoom({zoom_factor});
          viewer.render();
          window["__rendered_{symbol}"] = true;
        }})();
        """).strip()
        )

    html = f"""<!DOCTYPE html>
<html>
<head>
  <meta charset="utf-8">
  <link rel="preconnect" href="https://fonts.googleapis.com">
  <link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>
  <link href="https://fonts.googleapis.com/css2?family=Manrope:wght@400;500;600;700;800&family=Playfair+Display:ital,wght@0,400..900;1,400..900&display=swap" rel="stylesheet">
  <script src="https://3Dmol.org/build/3Dmol-min.js"></script>
  <style>{_CSS}</style>
</head>
<body>
  <div class="grid">
    {chr(10).join(cards)}
  </div>
  <script>
    document.fonts.ready.then(function() {{
      {chr(10).join(js_parts)}
    }});
  </script>
</body>
</html>
"""
    return html
