"""Raw upstream DB loaders, filter-variant definitions, and optimized-cutoff
accession helpers for ``triage_bench_db_barplot.py``.
"""

from __future__ import annotations

import csv
from collections.abc import Callable
from pathlib import Path
from typing import Any

from accessible_surfaceome.audit._plotting_config import CATEGORICAL_PALETTE

ROOT = Path(__file__).resolve().parents[2]
BENCH_TSV = ROOT / "data/eval/triage_benchmark_v1.tsv"
CAND_TSV = ROOT / "data/processed/candidate_universe/candidate_universe.tsv"
CAND_TSV_PATH = CAND_TSV

# Raw upstream snapshots — used for source-level filter-variants that
# can't be reconstructed from the post-filter candidate_universe TSV.
UNIPROT_RAW_TSV = (
    ROOT
    / "data/external/uniprot_human_surface_candidates/uniprot_human_surface_candidates.tsv"
)
GO_RAW_TSV = (
    ROOT
    / "data/external/go_human_surface_annotations/go_human_surface_annotations_by_gene_product.tsv"
)
HPA_RAW_TSV = ROOT / "data/external/hpa_subcellular_location/subcellular_location.tsv"
SURFY_TSV = ROOT / "data/processed/surfy/surfy_human_snapshot.tsv"
CSPA_TSV = ROOT / "data/processed/cspa/cspa_human_snapshot.tsv"

# UniProt's `subcellular_locations` field is pipe-delimited. Cell-membrane
# terms eligible for the permissive variant — broader than the strict
# set used by the existing baseline loader.
_UNIPROT_PERMISSIVE_TERMS = (
    "Cell surface",
    "Apical cell membrane",
    "Basolateral cell membrane",
    "GPI-anchor",
    "Cell membrane",
)


def _b(r: dict[str, Any], k: str) -> bool:
    """Truthiness of a flag column. Accepts integer-formatted ('1') AND
    float-formatted ('1.0') — pandas float coercion serializes some
    candidate_universe boolean columns as '1.0' (e.g. go_has_*)."""
    v = r.get(k)
    if not v:
        return False
    try:
        return float(v) >= 1.0
    except TypeError, ValueError:
        return False


def _f(r: dict[str, Any], k: str) -> float | None:
    v = r.get(k, "")
    try:
        return float(v) if v else None
    except ValueError:
        return None


def _load_raw_uniprot() -> dict[str, dict[str, str]]:
    if not UNIPROT_RAW_TSV.exists():
        return {}
    out: dict[str, dict[str, str]] = {}
    with UNIPROT_RAW_TSV.open() as fh:
        for r in csv.DictReader(fh, delimiter="\t"):
            out[r["accession"]] = r
    return out


def _load_raw_go() -> dict[str, dict[str, str]]:
    if not GO_RAW_TSV.exists():
        return {}
    out: dict[str, dict[str, str]] = {}
    with GO_RAW_TSV.open() as fh:
        for r in csv.DictReader(fh, delimiter="\t"):
            out[r["DB_Object_ID"]] = r
    return out


def _uniprot_has_strict_term(s: str | None) -> bool:
    if not s:
        return False
    parts = s.split("|")
    return any(
        t in parts
        for t in (
            "Cell surface",
            "Apical cell membrane",
            "Basolateral cell membrane",
            "GPI-anchor",
        )
    )


def _uniprot_feat_int(r: dict[str, Any], key: str) -> int:
    try:
        return int(r.get(key) or 0)
    except TypeError, ValueError:
        return 0


def _go_evidence_count(r: dict[str, Any]) -> int:
    """Count any-evidence tiers (including IEA)."""
    return sum(
        int(r.get(k) or 0)
        for k in (
            "has_experimental",
            "has_curated",
            "has_sequence",
            "has_electronic",
        )
    )


def _load_raw_hpa() -> dict[str, dict[str, str]]:
    """Load raw HPA subcellular_location.tsv keyed by Gene name (upper).

    Bypasses the surface-candidate pool filter applied at
    ``src/accessible_surfaceome/sources/hpa.py`` build time so that HPA
    can still be scored on proteins it imaged but didn't see at PM
    (KRAS, ABCB9, ATG9A, etc.). The pool filter is correct for
    universe-feeding but artificially shrinks HPA's negative-call
    surface in benchmark scoring.
    """
    if not HPA_RAW_TSV.exists():
        return {}
    out: dict[str, dict[str, str]] = {}
    with HPA_RAW_TSV.open() as fh:
        for r in csv.DictReader(fh, delimiter="\t"):
            sym = (r.get("Gene name") or "").strip().upper()
            if sym:
                out[sym] = r
    return out


def _hpa_pm_flag(r: dict[str, Any]) -> bool:
    """Canonical HPA surface flag — mirrors the loader at
    ``src/accessible_surfaceome/sources/hpa.py:276-278``:

        hpa_surface_flag = (hpa_pm_accessible == 1) | (hpa_junctional == 1)

    where ``hpa_pm_accessible`` = Plasma membrane appears in Enhanced /
    Supported / Approved tier (NOT Uncertain), and ``hpa_junctional``
    = Cell Junctions in those same tiers.
    """
    for tier_col in ("Enhanced", "Supported", "Approved"):
        v = (r.get(tier_col) or "").lower()
        if "plasma membrane" in v or "cell junctions" in v:
            return True
    return False


def _hpa_pm_in_tier(r: dict[str, Any], tier: str) -> bool:
    v = (r.get(tier) or "").lower()
    return "plasma membrane" in v or "cell junctions" in v


def _optimized_uniprot_accs() -> set[str]:
    """Set of UniProt accessions admitted by the TM+signal cutoff
    (TM > 0 OR signal_peptide > 0 OR strict subcellular term)."""
    accs: set[str] = set()
    with UNIPROT_RAW_TSV.open() as fh:
        for r in csv.DictReader(fh, delimiter="\t"):
            locs = r.get("subcellular_locations") or ""
            strict = _uniprot_has_strict_term(locs)
            tm = _uniprot_feat_int(r, "feature_transmembrane_count") > 0
            sig = _uniprot_feat_int(r, "feature_signal_count") > 0
            if strict or tm or sig:
                accs.add(r["accession"])
    return accs


def _optimized_cspa_accs() -> set[str]:
    """Set of UniProt accessions admitted by the CSPA HC-only cutoff
    (drops `putative` and `unspecific` categories)."""
    accs: set[str] = set()
    with CSPA_TSV.open() as fh:
        for r in csv.DictReader(fh, delimiter="\t"):
            if (r.get("cspa_is_high_confidence") or "").strip() == "1":
                accs.add(r["uniprot_accession"])
    return accs


def _dump_db_optimized_cutoffs() -> None:
    """Dump the optimized-cutoff accession sets to a small TSV.

    Output: ``data/processed/triage_bench/db_optimized_cutoffs.tsv``
    (LFS-exempted in .gitattributes). Columns:
      accession, uniprot_optimized, cspa_optimized
    """
    up = _optimized_uniprot_accs()
    cspa = _optimized_cspa_accs()
    out = ROOT / "data/processed/triage_bench/db_optimized_cutoffs.tsv"
    out.parent.mkdir(parents=True, exist_ok=True)
    with out.open("w", newline="") as fh:
        w = csv.DictWriter(
            fh,
            fieldnames=["accession", "uniprot_optimized", "cspa_optimized"],
            delimiter="\t",
        )
        w.writeheader()
        for acc in sorted(up | cspa):
            w.writerow(
                {
                    "accession": acc,
                    "uniprot_optimized": int(acc in up),
                    "cspa_optimized": int(acc in cspa),
                }
            )


def _dump_optimized_db_accs() -> None:
    """Dump the optimized-cutoff accession sets to two small TSVs so the
    figures-folder gist for db_correctness_by_class can apply the same
    cutoffs without re-loading the raw UniProt + CSPA dumps.

    Paths:
      data/processed/triage_bench/uniprot_tm_signal_accs.tsv
      data/processed/triage_bench/cspa_hc_only_accs.tsv
    """
    out_dir = ROOT / "data/processed/triage_bench"
    out_dir.mkdir(parents=True, exist_ok=True)
    up_accs = sorted(_optimized_uniprot_accs())
    cspa_accs = sorted(_optimized_cspa_accs())
    (out_dir / "uniprot_tm_signal_accs.tsv").write_text(
        "uniprot_acc\n" + "\n".join(up_accs) + "\n"
    )
    (out_dir / "cspa_hc_only_accs.tsv").write_text(
        "uniprot_acc\n" + "\n".join(cspa_accs) + "\n"
    )


def _inject_raw_source_flags(
    rows: list[dict[str, Any]], bench_symbols: dict[str, str]
) -> None:
    """Look up each benchmark row's UniProt accession in the raw
    upstream UniProt, GO, and HPA TSVs and inject extra boolean fields
    that the DB_VARIANTS lambdas consume."""
    raw_uniprot = _load_raw_uniprot()
    raw_go = _load_raw_go()
    raw_hpa = _load_raw_hpa()
    for r in rows:
        acc = r.get("uniprot_accession") or ""
        u = raw_uniprot.get(acc, {})
        locs = u.get("subcellular_locations") or ""
        loc_parts = set(locs.split("|")) if locs else set()
        r["_uniprot_strict_only"] = _uniprot_has_strict_term(locs)
        r["_uniprot_permissive"] = (
            any(t in loc_parts for t in _UNIPROT_PERMISSIVE_TERMS)
            or _uniprot_feat_int(u, "feature_topo_extracellular_count") > 0
        )
        r["_uniprot_tm_or_signal_or_surface"] = (
            _uniprot_feat_int(u, "feature_transmembrane_count") > 0
            or _uniprot_feat_int(u, "feature_signal_count") > 0
            or _uniprot_has_strict_term(locs)
        )
        g = raw_go.get(acc, {})
        r["_go_permissive"] = _go_evidence_count(g) > 0
        # Raw HPA — by symbol. _hpa_in_raw distinguishes "HPA imaged
        # this protein" from "no antibody". _hpa_pm_raw is HPA's PM
        # call when present (canonical = high tier PM/CJ).
        sym = (bench_symbols.get(acc) or "").upper()
        hpa_rec = raw_hpa.get(sym) if sym else None
        r["_hpa_in_raw"] = hpa_rec is not None
        r["_hpa_pm_raw"] = bool(hpa_rec and _hpa_pm_flag(hpa_rec))
        r["_hpa_enhanced_only"] = bool(hpa_rec and _hpa_pm_in_tier(hpa_rec, "Enhanced"))
        r["_hpa_with_uncertain"] = bool(
            hpa_rec and (_hpa_pm_flag(hpa_rec) or _hpa_pm_in_tier(hpa_rec, "Uncertain"))
        )


DB_VARIANTS: list[tuple[str, Callable[[dict[str, Any]], bool], str]] = [
    # UniProt — strict → canonical → TM+signal → permissive ladder.
    (
        "UniProt strict-only\n(4 subcell terms)",
        lambda r: bool(r.get("_uniprot_strict_only")),
        "UniProt",
    ),
    (
        "UniProt baseline",
        lambda r: _b(r, "uniprot_surface_flag"),
        "UniProt",
    ),
    (
        "UniProt TM-or-signal-or-surface\n(topology proxy)",
        lambda r: bool(r.get("_uniprot_tm_or_signal_or_surface")),
        "UniProt",
    ),
    (
        "UniProt permissive\n(incl. plain Cell membrane)",
        lambda r: bool(r.get("_uniprot_permissive")),
        "UniProt",
    ),
    # GO — experimental+curated → canonical (+sequence) → permissive (+IEA).
    (
        "GO experimental+curated",
        lambda r: _b(r, "go_has_experimental") or _b(r, "go_has_curated"),
        "GO",
    ),
    (
        "GO baseline",
        lambda r: _b(r, "go_surface_flag"),
        "GO",
    ),
    (
        "GO permissive\n(incl. IEA-only)",
        lambda r: bool(r.get("_go_permissive")),
        "GO",
    ),
    # HPA — Enhanced-only → canonical → canonical+Uncertain.
    (
        "HPA Enhanced-only\n(strictest tier)",
        lambda r: bool(r.get("_hpa_enhanced_only")),
        "HPA",
    ),
    (
        "HPA baseline",
        lambda r: bool(r.get("_hpa_pm_raw")),
        "HPA",
    ),
    (
        "HPA + Uncertain tier",
        lambda r: bool(r.get("_hpa_with_uncertain")),
        "HPA",
    ),
    # SURFY — score>0.9 → score>0.7 → score>0.5 → canonical (any surface label).
    (
        "SURFY score>0.9",
        lambda r: _b(r, "surfy_surface_flag") and (_f(r, "surfy_ml_score") or 0) > 0.9,
        "SURFY",
    ),
    (
        "SURFY score>0.7",
        lambda r: _b(r, "surfy_surface_flag") and (_f(r, "surfy_ml_score") or 0) > 0.7,
        "SURFY",
    ),
    (
        "SURFY score>0.5",
        lambda r: _b(r, "surfy_surface_flag") and (_f(r, "surfy_ml_score") or 0) > 0.5,
        "SURFY",
    ),
    (
        "SURFY baseline",
        lambda r: _b(r, "surfy_surface_flag"),
        "SURFY",
    ),
    # CSPA — high-conf only → canonical (HC+putative) → + unspecific.
    (
        "CSPA high-conf only",
        lambda r: _b(r, "cspa_is_high_confidence"),
        "CSPA",
    ),
    (
        "CSPA baseline",
        lambda r: _b(r, "cspa_surface_flag"),
        "CSPA",
    ),
    (
        "CSPA + unspecific",
        lambda r: _b(r, "cspa_surface_flag") or _b(r, "cspa_is_unspecific"),
        "CSPA",
    ),
    # Consensus — ≥1 (= the universe itself) → ≥2 → ≥3.
    (
        "Consensus\n≥1 source (= universe)",
        lambda r: int(r.get("n_sources_surface", "0") or 0) >= 1,
        "consensus",
    ),
    (
        "Consensus\n≥2 sources",
        lambda r: int(r.get("n_sources_surface", "0") or 0) >= 2,
        "consensus",
    ),
    (
        "Consensus\n≥3 sources",
        lambda r: int(r.get("n_sources_surface", "0") or 0) >= 3,
        "consensus",
    ),
]

# Colors per group — brand palette for the 5 baselines; consensus gets
# the success-green family. Within each group the palette is sequenced
# strict→loose (strict = darkest). Index in palette = within-group
# strictness rank (0 = strictest).
_VARIANT_GROUP_PALETTE: dict[str, list[str]] = {
    # strict → canonical → TM+signal → permissive
    "UniProt": ["#7a1f2a", "#a82e3d", CATEGORICAL_PALETTE[0], "#e08896"],
    # exp+curated → canonical → permissive
    "GO": ["#1e3a32", "#2c5048", CATEGORICAL_PALETTE[1]],
    # Enhanced → canonical → +Uncertain
    "HPA": ["#9a6803", CATEGORICAL_PALETTE[2], "#f1c168"],
    # score>0.9 → >0.7 → >0.5 → canonical
    "SURFY": ["#5c4585", "#7a5da8", CATEGORICAL_PALETTE[3], "#c5a8e0"],
    # HC-only → canonical → +unspecific
    "CSPA": ["#5a1a25", CATEGORICAL_PALETTE[4], "#c97a8a"],
    # ≥1 → ≥2 → ≥3 (loose to strict; reverse the visual)
    "consensus": ["#a8d4bd", "#5cae84", "#2E7A55"],
}


def _has_hpa_raw(r: dict[str, Any]) -> bool:
    """HPA covered if the raw subcellular TSV has any record for the
    benchmark protein's gene symbol — independent of whether HPA's
    pool filter would have admitted it."""
    return bool(r.get("_hpa_in_raw"))


GROUP_COVERAGE_FN: dict[str, Callable[[dict[str, Any]], bool]] = {
    "UniProt": lambda r: True,  # missing → predict no
    "GO": lambda r: True,  # missing → predict no
    "HPA": _has_hpa_raw,  # missing → abstain
    "SURFY": lambda r: True,  # missing → predict no
    "CSPA": lambda r: True,  # missing → predict no
    "consensus": lambda r: True,
}


def _benchmark_with_universe_join(
    *, include_outside_universe: bool = False
) -> tuple[list[dict[str, Any]], dict[str, str]]:
    """Load benchmark rows joined to candidate_universe by UniProt
    accession. Returns ``(rows, symbols)`` — one dict per benchmark
    protein found in candidate_universe, plus a mapping
    ``uniprot_accession → gene_symbol`` for all 147 benchmark rows
    (including those dropped from the universe join).
    """
    truth_by_acc: dict[str, str] = {}
    symbols: dict[str, str] = {}
    with BENCH_TSV.open() as fh:
        for r in csv.DictReader(fh, delimiter="\t"):
            truth_by_acc[r["uniprot_acc"]] = r["ground_truth_verdict"]
            symbols[r["uniprot_acc"]] = r["gene_symbol"]
    out: list[dict[str, Any]] = []
    seen: set[str] = set()
    with CAND_TSV_PATH.open() as fh:
        for r in csv.DictReader(fh, delimiter="\t"):
            acc = r["uniprot_accession"]
            if acc in truth_by_acc:
                row: dict[str, Any] = dict(r)
                row["ground_truth_verdict"] = truth_by_acc[acc]
                out.append(row)
                seen.add(acc)
    if include_outside_universe:
        # Stub-row template — every column referenced by a variant
        # lambda defaults to a falsy string. The raw-source injection
        # step still runs and can flip these via injected `_*` keys.
        for acc, truth in truth_by_acc.items():
            if acc in seen:
                continue
            out.append(
                {
                    "uniprot_accession": acc,
                    "ground_truth_verdict": truth,
                    "uniprot_surface_flag": "0",
                    "go_surface_flag": "0",
                    "hpa_surface_flag": "0",
                    "surfy_surface_flag": "0",
                    "cspa_surface_flag": "0",
                    "go_has_experimental": "0",
                    "go_has_curated": "0",
                    "go_has_sequence": "0",
                    "go_has_electronic": "0",
                    "cspa_is_high_confidence": "0",
                    "cspa_is_putative": "0",
                    "cspa_is_unspecific": "0",
                    "n_sources_surface": "0",
                    "surfy_ml_score": "",
                }
            )
    return out, symbols
