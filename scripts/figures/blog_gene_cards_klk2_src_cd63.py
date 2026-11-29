"""Render the KLK2 / SRC / CD63 blog-card figure by writing a 3-column
HTML page (viewer-styled, 3Dmol structures, no executive summary, no
HGNC/aliases) and screenshotting it headlessly via Playwright at
device_scale_factor=3 — net effective resolution ≥ 600 DPI.

Why not matplotlib: the viewer's GeneHeader / StructureViewer styling
(italic Playfair display vitals, 3Dmol cartoon ribbons, membrane slabs,
soft-fill StatusPills with the exact design tokens) is far cleaner to
replicate by writing actual HTML/CSS than by re-implementing it patch
by patch in matplotlib. The temp HTML lives under scratchpad/; only
the final PNG/PDF ships under data/analysis/blog/ — separate from
the paper-figures folder since this card is blog-only, not a paper
figure.

CD63's membrane orientation is computed in Python (numpy) ported from
viewer/lib/structure-orientation.ts — I→O axis aligned to +Y, TM mean
shifted to Y=0 — so the structure renders upright with a horizontal
membrane slab. SRC (DeepTMHMM GLOB type) renders gold with no slab to
match the live viewer. KLK2 has no TM helices; rendered as ECF /
signal-peptide colored without a slab.

Every value on the cards is read from the live public API at render
time (``_live_gene``); re-run whenever the records change.

Run:
    uv run python scripts/figures/blog_gene_cards_klk2_src_cd63.py
"""

from __future__ import annotations

import asyncio
import os
import shutil
import sys
from pathlib import Path
from typing import Any

import httpx
import numpy as np

_SCRIPT_DIR = str(Path(__file__).resolve().parent)
if _SCRIPT_DIR not in sys.path:
    sys.path.insert(0, _SCRIPT_DIR)

from _blog_gene_cards_html import (  # noqa: E402  # ty: ignore[import-not-found]
    TOPOLOGY_COLORS,  # noqa: F401
    _CSS,  # noqa: F401
    _build_html,
    _build_topology_segments,  # noqa: F401
    _verdict_tone,  # noqa: F401
)

ROOT = Path(__file__).resolve().parents[2]
SCRATCH = Path(
    os.environ.get(
        "BLOG_CARD_SCRATCH",
        "/tmp/blog_gene_cards_klk2_src_cd63",
    )
)
SCRATCH.mkdir(parents=True, exist_ok=True)
OUT_DIR = ROOT / "data/analysis/blog"
SLUG = "blog_gene_cards_klk2_src_cd63"

API = "https://api.deliverome.org/surfaceome/v1"
SYMBOLS = ("KLK2", "SRC", "CD63")
DB_ORDER = [
    ("uniprot", "UniProt"),
    ("go", "GO"),
    ("hpa", "HPA"),
    ("surfy", "SURFY"),
    ("cspa", "CSPA"),
]

# Card values come from the LIVE public API at render time. The first
# version of this script hard-coded every chip from the July snapshots,
# so the published figure silently drifted from the records it claims to
# show (KLK2 kept "Moderate / tissue-restricted / plasma membrane" long
# after the record moved to "High / cell-state induced / secreted").
# Only display shortening happens here; every value is the record's.
_SHORT = {
    "plasma_membrane": "Plasma membrane",
    "cell_state_induced": "Cell-state induced",
    "tissue_restricted_surface": "Tissue-restricted",
    "lysosomal_exocytosis": "Lysosomal exocytosis",
    "mostly_intracellular": "Mostly intra",
    "surface_dominant": "Surface-dominant",
    "pan_tissue": "Pan-tissue",
    "late endosome/lysosome": "Late endosome",
    "perinuclear/nuclear region": "Perinuclear",
    "extracellular outer plasma membrane face": "Outer PM face",
    "exosome/extracellular vesicle": "EVs",
    "extracellular vesicles": "EVs",
    "ER": "ER",
}
_LEVEL_TONE = {"high": "success", "moderate": "amber", "low": "danger", "no": "neutral"}
_BREADTH_TONE = {
    "rare": "danger",
    "restricted": "amber",
    "broad": "success",
    "pan_tissue": "success",
}
_GRADE = {
    "direct_multi_method": ("Direct, multi-method", "success"),
    "direct_single_method": ("Direct, single method", "amber"),
    "supportive_but_indirect": ("Supportive, indirect", "amber"),
    "conflicting": ("Conflicting", "danger"),
    "weak": ("Weak", "danger"),
}


def _pretty(v: Any) -> str:
    if v is None:
        return "—"
    v = str(v)
    return _SHORT.get(v, v.replace("_", " ").capitalize())


def _also_in(sl: dict) -> str:
    """Other compartments from dual_localization: the first one, then +N,
    so the chip stays on one line."""
    names = [
        _pretty(d["compartment"])
        for d in sl.get("dual_localization") or []
        if d.get("compartment") != sl.get("primary_compartment")
    ]
    if not names:
        return "—"
    return names[0] + (f" +{len(names) - 1}" if len(names) > 1 else "")


def _live_gene(client: httpx.Client, symbol: str) -> dict[str, Any]:
    rec = client.get(f"{API}/genes/{symbol}").raise_for_status().json()
    cat = client.get(f"{API}/catalog/{symbol}").raise_for_status().json()
    acc = rec["gene"]["uniprot_acc"]
    uni = (
        client.get(
            f"https://rest.uniprot.org/uniprotkb/{acc}",
            params={"fields": "protein_name", "format": "json"},
        )
        .raise_for_status()
        .json()
    )
    f, es = rec["filters"], rec["executive_summary"]
    sl = rec["biological_context"]["subcellular_localization"]
    topo = rec["deterministic_features"]["canonical_topology"]["per_residue_topology"]
    # DeepTMHMM GLOB (no TM helix, no signal peptide): the viewer paints the
    # whole cartoon gold with no slab, so the card does too.
    globular = "M" not in topo and "S" not in topo
    grade_label, grade_tone = _GRADE.get(
        es.get("evidence_grade_summary") or f["evidence_grade"], ("—", "neutral")
    )
    n_direct = sum(
        1
        for m in rec["surface_evidence"]["methods"]
        if m.get("accessibility_relevance") == "direct_surface_accessibility"
    )
    trigger = f.get("induction_trigger")
    return {
        "symbol": symbol,
        "name": uni["proteinDescription"]["recommendedName"]["fullName"]["value"],
        "uniprot": acc,
        "db_flags": {label: int(cat["db"][key]) for key, label in DB_ORDER},
        "vitals": [
            (
                "SURFACE VERDICT",
                _pretty(f["surface_accessibility"]),
                _LEVEL_TONE.get(f["surface_accessibility"], "neutral"),
            ),
            ("EXPERIMENTAL EVIDENCE", grade_label, grade_tone),
            (
                "CONFIDENCE",
                _pretty(f["confidence"]),
                _LEVEL_TONE.get(f["confidence"], "neutral"),
            ),
            # The viewer's uniform ramp: HIGH is the green end of every vital.
            (
                "STATE DEPENDENCE",
                _pretty(f["state_dependence"]),
                _LEVEL_TONE.get(f["state_dependence"], "neutral"),
            ),
        ],
        # Uniform 9-slot chip schema so every card's 2-column grid is the
        # same height.
        "chips": [
            ("primary", _pretty(sl["primary_compartment"]), "teal"),
            ("reason", _pretty(f["surface_call_reason"]), "amber"),
            ("surface vs intra", _pretty(f.get("surface_specificity")), "amber"),
            (
                "n surface evidence",
                str(n_direct),
                "success" if n_direct >= 2 else "amber",
            ),
            ("also in", _also_in(sl), "lavender"),
            (
                None,
                "✓ secreted form" if f.get("has_secreted_form") else "✗ secreted form",
                "success" if f.get("has_secreted_form") else "danger",
            ),
            (
                "expression level",
                _pretty(f.get("expression_level")),
                _LEVEL_TONE.get(f.get("expression_level"), "neutral"),
            ),
            (
                "expression breadth",
                _pretty(f.get("expression_breadth")),
                _BREADTH_TONE.get(f.get("expression_breadth"), "neutral"),
            ),
            (
                "induced by",
                _pretty(trigger) if trigger not in (None, "none") else "—",
                "maroon" if trigger not in (None, "none") else "neutral",
            ),
        ],
        "topology_str": "M" * len(topo) if globular else topo,
        "globular": globular,
        "has_membrane_slab": "M" in topo and not globular,
    }


# ── Pure-Python port of viewer/lib/structure-orientation.ts ─────────


def _parse_ca(pdb_text: str) -> tuple[list[str], dict[int, np.ndarray]]:
    """Return (lines, resi→CA-coord) for an AlphaFold PDB."""
    lines = pdb_text.splitlines()
    ca: dict[int, np.ndarray] = {}
    for line in lines:
        if not (line.startswith("ATOM") or line.startswith("HETATM")):
            continue
        if len(line) < 54:
            continue
        if line[12:16].strip() != "CA":
            continue
        try:
            resi = int(line[22:26].strip())
            x = float(line[30:38])
            y = float(line[38:46])
            z = float(line[46:54])
        except ValueError:
            continue
        if resi <= 0 or resi in ca:
            continue
        ca[resi] = np.array([x, y, z])
    return lines, ca


def _orient_pdb_by_topology(pdb_text: str, topology: str) -> tuple[str, dict | None]:
    """Port of viewer/lib/structure-orientation.ts. Rotates PDB so
    the I→O axis maps to +Y and the TM-helix mean Y sits at 0. Returns
    the transformed PDB plus a membrane-slab spec (or ``None`` when
    the protein has no TM residues)."""
    lines, ca = _parse_ca(pdb_text)
    states: dict[str, list[np.ndarray]] = {"M": [], "O": [], "I": []}
    for resi, coord in ca.items():
        if 1 <= resi <= len(topology):
            s = topology[resi - 1]
            if s in states:
                states[s].append(coord)
    if not states["M"]:
        return pdb_text, None

    m_centroid = np.mean(states["M"], axis=0)
    o_centroid = (
        np.mean(states["O"], axis=0)
        if states["O"]
        else m_centroid + np.array([0.0, 1.0, 0.0])
    )
    i_centroid = (
        np.mean(states["I"], axis=0)
        if states["I"]
        else m_centroid - np.array([0.0, 1.0, 0.0])
    )
    axis = o_centroid - i_centroid
    n = np.linalg.norm(axis)
    if n < 1e-8:
        return pdb_text, None
    axis = axis / n

    target = np.array([0.0, 1.0, 0.0])
    v = np.cross(axis, target)
    s = np.linalg.norm(v)
    c = float(np.dot(axis, target))
    if s < 1e-8:
        R = np.eye(3) if c > 0 else np.diag([1.0, -1.0, -1.0])
    else:
        vx = np.array(
            [
                [0.0, -v[2], v[1]],
                [v[2], 0.0, -v[0]],
                [-v[1], v[0], 0.0],
            ]
        )
        R = np.eye(3) + vx + (vx @ vx) * ((1.0 - c) / (s * s))

    # Translation so TM mean Y == 0
    rotated_m = R @ m_centroid
    y_shift = -rotated_m[1]

    out_lines: list[str] = []
    rotated_tm_y: list[float] = []
    rotated_xz: list[tuple[float, float]] = []
    for line in lines:
        if (line.startswith("ATOM") or line.startswith("HETATM")) and len(line) >= 54:
            try:
                x = float(line[30:38])
                y = float(line[38:46])
                z = float(line[46:54])
            except ValueError:
                out_lines.append(line)
                continue
            new = R @ np.array([x, y, z])
            new[1] += y_shift
            new_line = (
                line[:30] + f"{new[0]:8.3f}{new[1]:8.3f}{new[2]:8.3f}" + line[54:]
            )
            out_lines.append(new_line)
            atom_name = line[12:16].strip()
            try:
                resi = int(line[22:26].strip())
            except ValueError:
                resi = 0
            if atom_name == "CA" and 1 <= resi <= len(topology):
                if topology[resi - 1] == "M":
                    rotated_tm_y.append(float(new[1]))
                rotated_xz.append((float(new[0]), float(new[2])))
        else:
            out_lines.append(line)

    if not rotated_tm_y:
        return "\n".join(out_lines), None

    y_min = min(rotated_tm_y)
    y_max = max(rotated_tm_y)
    xs = [p[0] for p in rotated_xz]
    zs = [p[1] for p in rotated_xz]
    membrane = {
        "y_min": y_min,
        "y_max": y_max,
        "x_min": min(xs) - 4,
        "x_max": max(xs) + 4,
        "z_min": min(zs) - 4,
        "z_max": max(zs) + 4,
    }
    return "\n".join(out_lines), membrane


# ── PDB fetch (with disk cache so re-renders are instant) ────────────


def _fetch_pdb(uniprot: str) -> str:
    cache = SCRATCH / f"AF-{uniprot}-F1-model_v6.pdb"
    if cache.exists():
        return cache.read_text()
    url = f"https://alphafold.ebi.ac.uk/files/AF-{uniprot}-F1-model_v6.pdb"
    print(f"  fetching {url}")
    r = httpx.get(
        url,
        timeout=60,
        follow_redirects=True,
        headers={"User-Agent": "accessible-surfaceome/blog-cards"},
    )
    r.raise_for_status()
    cache.write_text(r.text)
    return r.text


# ── Playwright driver ───────────────────────────────────────────────


async def _screenshot_html(html_path: Path, png_path: Path) -> None:
    from playwright.async_api import async_playwright

    async with async_playwright() as p:
        browser = await p.chromium.launch()
        # Viewport sized to comfortably fit 3 cards side-by-side; DPR=3
        # so the final PNG is effectively 600+ DPI when displayed at
        # ~16 inches wide in print.
        context = await browser.new_context(
            viewport={"width": 1640, "height": 1100},
            device_scale_factor=3,
        )
        page = await context.new_page()
        await page.goto(html_path.as_uri())
        # Wait for all three 3Dmol viewers to flag themselves rendered.
        for sym in ("KLK2", "SRC", "CD63"):
            await page.wait_for_function(
                f"window['__rendered_{sym}'] === true",
                timeout=30000,
            )
        # Extra settle so cartoon ribbons finish drawing
        await page.wait_for_timeout(800)
        # Full-page screenshot (cards content sets page height naturally)
        await page.screenshot(path=str(png_path), full_page=True, omit_background=False)
        await context.close()
        await browser.close()


def _open_folder(target: Path) -> None:
    """Auto-open the figures folder per the auto_open_figures_folder
    memory — user has asked us to do this by default."""
    if shutil.which("open"):
        os.system(f"open {target}")


def main() -> int:
    # 0) Card values from the live public API (never hard-coded — see _live_gene)
    with httpx.Client(
        timeout=60,
        follow_redirects=True,
        headers={"User-Agent": "accessible-surfaceome/blog-cards"},
    ) as client:
        GENES = [_live_gene(client, s) for s in SYMBOLS]
    # 1) Fetch + orient each PDB
    for g in GENES:
        pdb = _fetch_pdb(g["uniprot"])
        if g.get("has_membrane_slab"):
            oriented, slab = _orient_pdb_by_topology(pdb, g["topology_str"])
            g["membrane"] = slab
        else:
            oriented, _ = pdb, None
            g["membrane"] = None
        out = SCRATCH / f"oriented_{g['symbol']}.pdb"
        out.write_text(oriented)

    # 2) Build HTML
    html = _build_html(GENES, SCRATCH)
    html_path = SCRATCH / "blog_cards.html"
    html_path.write_text(html)
    print(f"  wrote {html_path}")

    # 3) Screenshot via playwright
    png_path = OUT_DIR / f"{SLUG}.png"
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    asyncio.run(_screenshot_html(html_path, png_path))
    # Trim the page's empty margin so the cards fill the image.
    from PIL import Image

    shot = Image.open(png_path).convert("RGB")
    # The page background is an off-white, not #fff: find content as anything
    # darker than it, with a little tolerance for antialiasing.
    bg = shot.getpixel((2, shot.height - 2))
    assert isinstance(bg, tuple)
    bbox = (
        shot.convert("L").point(lambda v: 255 if v < sum(bg) / 3 - 6 else 0).getbbox()
    )
    if bbox:
        pad = 60
        shot.crop(
            (
                max(0, bbox[0] - pad),
                max(0, bbox[1] - pad),
                min(shot.width, bbox[2] + pad),
                min(shot.height, bbox[3] + pad),
            )
        ).save(png_path)
    print(f"  Saved: {png_path}")

    # PDF wrapping the PNG via matplotlib (Pillow's PDF writer needs
    # JPEG support which this build doesn't have). Vector PDF would
    # require a different render pipeline; PNG-in-PDF is fine for a
    # blog figure where the PNG is the canonical artifact.
    import matplotlib.pyplot as plt

    pdf_path = OUT_DIR / f"{SLUG}.pdf"
    img = Image.open(png_path)
    w, h = img.size
    fig, ax = plt.subplots(figsize=(w / 300, h / 300), dpi=300)
    ax.imshow(img)
    ax.axis("off")
    fig.subplots_adjust(left=0, right=1, top=1, bottom=0)
    fig.savefig(pdf_path, dpi=300, bbox_inches="tight", pad_inches=0)
    plt.close(fig)
    print(f"  Saved: {pdf_path}")

    _open_folder(OUT_DIR)
    return 0


if __name__ == "__main__":
    sys.exit(main())
