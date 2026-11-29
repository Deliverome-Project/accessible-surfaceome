"""Constants, types, and pure helpers for ``cloud.tag_site_audit``."""

from __future__ import annotations

import csv
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

AUDIT_REF = "deliverome-analysis PR 236"

#: Columns of the live ``tag_site_public`` table, in the order the writer sends
#: them. Mirrors the deployed loader (``cloud/tag_sites.py::_COLS`` on ``dev``).
COLUMNS: tuple[str, ...] = (
    "gene_symbol",
    "uniprot_acc",
    "site_id",
    "provenance",
    "det_path",
    "site_kind",
    "insert_after_residue",
    "residue_before",
    "residue_after",
    "residue_label",
    "residue_range",
    "topology_state",
    "extracellular",
    "compartment",
    "tag_type",
    "tag_length_aa",
    "linker",
    "evidence_type",
    "functional_impact_measured",
    "confidence",
    "rationale",
    "sources_json",
    "plddt",
    "conservation_rank",
    "median_conservation",
    "tag_sites_version",
    "synced_at",
    "validation_level",
    "position_evidence",
    "source_tier",
    "cited_tag_residue",
    "entailment_verified",
    "position_frame",
    "candidate_id",
    "library",
    "numbered_against",
    "loop_run_position",
)

KEEP_VERDICTS = frozenset({"confirmed_exact", "confirmed_shifted", "region_only"})
DROP_VERDICTS = frozenset(
    {"not_supported", "wrong_species_numbering", "terminal_misfiled"}
)

#: ``region_only`` rows that were served WITH a residue: site_id ->
#: (residue_label, candidate insert_after span or None). A row already served
#: as a region (``*-internal-None-lit``) keeps its own label and is not listed.
REGION_LABELS: dict[str, tuple[str, tuple[int, int] | None]] = {
    "AQP1-internal-120-lit": (
        "loop C at Thr-120 (junction 119|120 or 120|121 not stated)",
        (119, 120),
    ),
    "ATP1A3-internal-109-lit": (
        "ECL1 (paralog site: rat ATP1A1 A119 maps to ATP1A3 ~A109; no ATP1A3 construct)",
        None,
    ),
    "BACE1-internal-45-lit": (
        "after the propeptide cleavage site (R45|E46 by UniProt annotation; paper "
        "names only the landmark)",
        None,
    ),
    "BST2-internal-146-lit": (
        "at residue 146 (junction 145|146 or 146|147 not stated)",
        (145, 146),
    ),
    "CD1D-internal-301-lit": (
        "between the extracellular and transmembrane domains (mouse Cd1d1; "
        "~S301|M302 in human)",
        None,
    ),
    "CFTR-internal-897-lit": (
        "ECL4 at S898 in an isolated TMD2 fragment (junction 897|898 or 898|899 "
        "not stated)",
        (897, 898),
    ),
    "CLCA4-internal-594-lit": (
        "nucleotide 1782 after the start codon (codon 594 or 595)",
        (594, 595),
    ),
    "GRIA1-internal-396-lit": (
        "ATD-LBD linker at position 396 (junction 395|396 or 396|397 not stated)",
        (395, 396),
    ),
    "KCNJ1-internal-113-lit": (
        "extracellular domain at Y113 of rat ROMK (human H113; junction 112|113 or "
        "113|114 not stated)",
        (112, 113),
    ),
    "SLC46A2-internal-57-lit": ("first predicted extracellular loop", None),
    "SLC6A3-internal-199-lit": (
        "G199/S201 junction as written (insert after 199 or 200)",
        (199, 200),
    ),
}


@dataclass
class Correction:
    """What the audit does to one row."""

    site_id: str
    uniprot_acc: str
    gene_symbol: str
    verdict: str
    action: str  # "keep" | "update" | "delete" | "add" | "skip_existing"
    residue_before_audit: int | None
    residue_after_audit: int | None
    validation_before: str | None
    validation_after: str | None
    row: dict[str, Any] | None = field(default=None, repr=False)

    @property
    def shift(self) -> int | None:
        if self.residue_before_audit is None or self.residue_after_audit is None:
            return None
        return self.residue_after_audit - self.residue_before_audit


def read_tsv(path: Path) -> list[dict[str, str]]:
    with path.open(newline="", encoding="utf-8") as fh:
        return list(csv.DictReader(fh, delimiter="\t"))


def read_audit(path: Path) -> list[dict[str, str]]:
    rows = read_tsv(path)
    ids = [r["site_id"] for r in rows]
    if len(ids) != len(set(ids)):
        raise ValueError("audit.tsv has duplicate site_id values")
    return rows


def _shown(value: str) -> bool:
    return value.strip().lower() == "yes"


def lowered_validation_level(
    level: str | None, *, surface: str, function: str
) -> str | None:
    """The validation level the paper actually supports.

    ``surface`` / ``function`` are the audit's ``surface_shown`` /
    ``function_shown`` values. A level is lowered, never raised: the audit
    found several rows understate function (e.g. a surface_only row whose
    paper also measured activity) and those are left alone, because raising
    would be a new claim the agent never made.
    """
    if level in (None, "", "not_measured", "detected_only"):
        return level
    s, f = _shown(surface), _shown(function)
    if level == "surface_and_function":
        if s and f:
            return level
        if s:
            return "surface_only"
        if f:
            return "function_only"
        return "detected_only"
    if level == "surface_only":
        if s:
            return level
        return "function_only" if f else "detected_only"
    if level in ("function_only", "function_perturbed"):
        if f:
            return level
        return "surface_only" if s else "detected_only"
    return level


def flanks(seq: str, insert_after: int) -> tuple[str, str | None, str]:
    """``(residue_before, residue_after, residue_label)`` for a 1-based junction.

    Matches the convention of the served rows: ``residue_before`` is residue
    ``insert_after`` itself, ``residue_after`` the next one (``None`` past the
    C-terminus), and the label is ``{residue_before}{insert_after}``.
    """
    if not 1 <= insert_after <= len(seq):
        raise ValueError(f"insert_after {insert_after} outside 1..{len(seq)}")
    before = seq[insert_after - 1]
    after = seq[insert_after] if insert_after < len(seq) else None
    return before, after, f"{before}{insert_after}"


def _range_label(seq: str, span: tuple[int, int]) -> str:
    a, b = span
    return f"{seq[a - 1]}{a}-{seq[b - 1]}{b}"


def _frame(basis: str) -> str | None:
    """``position_frame`` for a corrected row: the frame the paper numbered in.

    Mirrors the Worker's vocabulary (``mature``, ``isoform:...``) and extends
    it with ``ortholog:<species>``. The audit's ``paper_numbering_basis`` is
    free text, so only a leading ``ortholog:``/``isoform:`` token or a mature
    numbering statement maps; a junction re-read from the paper's own
    flanking residues, or already in human canonical numbering, has no
    foreign frame.
    """
    b = basis.strip()
    m = re.match(r"^(ortholog:[A-Za-z][A-Za-z ]*?|isoform:[^;(]+?)\s*(?:[;(].*)?$", b)
    if m:
        return m.group(1).strip()
    if b.startswith("mature"):
        return "mature"
    return None


def _audit_note(a: dict[str, str], *, extra: str) -> str:
    quote = a["paper_quote"].strip().replace("\n", " ")
    return (
        f"[Literature audit 2026-11-05 ({AUDIT_REF}), verdict {a['verdict']}: {extra} "
        f'Paper (PMID {a["pmid"]}): "{quote}". Audit note: {a["notes"].strip()}]'
    )
