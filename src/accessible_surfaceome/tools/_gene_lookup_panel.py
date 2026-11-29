"""Candidate-universe DB-vote panel and miss-diagnosis helpers for ``gene_lookup``."""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

import pandas as pd

from accessible_surfaceome.paths import DATA_PROCESSED_DIR

from ._gene_lookup_uniprot import (
    _entry_primary_symbol,
    _truthy_flag,
    _uniprot_entry,
)
from ._shared.http import CachedHTTP
from ._shared.models import (
    DBVotePanel,
    MissDiagnosis,
    SourceName,
    SourceRuleResult,
    SourceVote,
)

_DB_SOURCES: dict[SourceName, tuple[str, list[str]]] = {
    # source → (flag column, evidence columns to include from candidate_universe.tsv)
    "surfy": (
        "surfy_surface_flag",
        ["surfy_almen_class", "surfy_signal_peptide", "surfy_tm_count"],
    ),
    "cspa": ("cspa_surface_flag", ["cspa_n_high", "cspa_n_putative"]),
    "uniprot_query": (
        "uniprot_surface_flag",
        ["uniprot_subcellular_location_text", "uniprot_topology_features"],
    ),
    "go": ("go_surface_flag", ["go_evidence_codes", "go_terms"]),
    "hpa": ("hpa_surface_flag", ["hpa_main_location", "hpa_reliability_subcell"]),
    "deeptmhmm": ("deeptmhmm_surface_flag", ["deeptmhmm_topology"]),
    "compartments": (
        "compartments_surface_flag",
        ["compartments_predictions_stars_max", "compartments_knowledge_stars_max"],
    ),
}

_PATENT_NUMBER_RE = re.compile(r"\b(?:WO|EP|US)\d{4,}[A-Z]?\d*\b")

# Module-level cache so we don't re-read the controls TSV on every db_panel call.
_PATENT_HANDLES_CACHE: dict[str, dict[str, list[dict[str, Any]]]] | None = None

_MISS_RULE_EXPLANATIONS: dict[SourceName, str] = {
    "uniprot_query": (
        "UniProt-query rule fires when the entry has at least one subcellular-location "
        "term in the surface set OR a Topological domain feature labelled Extracellular."
    ),
    "go": (
        "GO rule fires on any non-IEA annotation to GO:0009986 (cell surface), "
        "GO:0009897 (external side of plasma membrane), or GO:0005887 (integral component "
        "of plasma membrane), including descendants via is_a + part_of closure."
    ),
    "surfy": "SURFY rule fires when the SURFY ML class predicts surface (surfy_is_surface == 1).",
    "cspa": "CSPA rule fires when the protein appears in the Wollscheid mass-spec surfaceome.",
    "hpa": (
        "HPA rule fires when the entry has Plasma membrane or Cell Junctions main-location "
        "with at least Approved reliability."
    ),
    "deeptmhmm": (
        "DeepTMHMM rule fires when the predicted topology has ≥1 transmembrane helix and "
        "an extracellular segment. Note: DeepTMHMM was run on a 22.8% subset; absence ≠ negative."
    ),
    "compartments": (
        "JensenLab COMPARTMENTS rule fires when max(experiments_stars, textmining_stars) ≥ 3 "
        "for any term in the surface-term set."
    ),
    "patent_handle": (
        "Patent-handle lane fires when the gene is cited as a delivery target in our patent corpus."
    ),
}


def _candidate_universe_path() -> Path:
    return DATA_PROCESSED_DIR / "candidate_universe" / "candidate_universe.tsv"


def _zero_support_path() -> Path:
    return (
        DATA_PROCESSED_DIR
        / "candidate_universe"
        / "candidate_universe_zero_support.tsv"
    )


def _str_or_empty(value: Any) -> str:
    """Coerce a pandas cell value to a string. NaN floats and None → ""."""

    if value is None:
        return ""
    if isinstance(value, float) and pd.isna(value):
        return ""
    return str(value)


def _controls_panel_path() -> Path:
    return DATA_PROCESSED_DIR / "controls" / "surfaceome_control_panel.tsv"


def _load_patent_handles() -> dict[str, dict[str, list[dict[str, Any]]]]:
    """Lazy-load the patent-handle lookup tables.

    Returns ``{"by_acc": {acc: [records]}, "by_symbol": {SYMBOL: [records]}}``
    where each record carries ``{"gene_symbol", "uniprot_id", "wo_numbers",
    "source_note"}``. ``by_symbol`` is keyed in uppercase for case-insensitive
    matching.
    """

    global _PATENT_HANDLES_CACHE
    if _PATENT_HANDLES_CACHE is not None:
        return _PATENT_HANDLES_CACHE

    path = _controls_panel_path()
    by_acc: dict[str, list[dict[str, Any]]] = {}
    by_symbol: dict[str, list[dict[str, Any]]] = {}
    if path.exists():
        # ``keep_default_na=False`` keeps NaN out of string cells (otherwise
        # pandas serves a float, breaking ``.strip()`` etc.). Empty strings
        # are what we actually want to mean "no value".
        df = pd.read_csv(
            path, sep="\t", dtype=str, keep_default_na=False, na_values=[""]
        )
        if "control_group" in df.columns:
            handles = df.loc[df["control_group"] == "patent_delivery_handles"]
            for _, row in handles.iterrows():
                note = _str_or_empty(row.get("source_note"))
                wo_numbers = sorted(set(_PATENT_NUMBER_RE.findall(note)))
                acc = _str_or_empty(row.get("uniprot_id")).strip()
                symbol_raw = _str_or_empty(row.get("gene_symbol")).strip()
                record = {
                    "gene_symbol": symbol_raw,
                    "uniprot_id": acc,
                    "wo_numbers": wo_numbers,
                    "source_note": note,
                }
                if acc:
                    by_acc.setdefault(acc, []).append(record)
                if symbol_raw:
                    by_symbol.setdefault(symbol_raw.upper(), []).append(record)
    _PATENT_HANDLES_CACHE = {"by_acc": by_acc, "by_symbol": by_symbol}
    return _PATENT_HANDLES_CACHE


def _patent_handle_records(
    *, uniprot_acc: str, hgnc_symbol: str
) -> list[dict[str, Any]]:
    handles = _load_patent_handles()
    out = list(handles["by_acc"].get(uniprot_acc, []))
    if not out and hgnc_symbol:
        out = list(handles["by_symbol"].get(hgnc_symbol.upper(), []))
    return out


def _load_universe_row(uniprot_acc: str) -> tuple[pd.Series | None, str]:
    """Return (row, where) for the given accession.

    ``where`` is one of "universe", "zero_support", "absent".
    """

    for path, where in [
        (_candidate_universe_path(), "universe"),
        (_zero_support_path(), "zero_support"),
    ]:
        if not path.exists():
            continue
        # ``keep_default_na=False`` matters, and ``dtype=str`` does NOT cover
        # it: pandas still turns an empty cell into ``float('nan')``. NaN is
        # *truthy*, so a downstream ``row.get(a) or row.get(b) or ""`` chain
        # short-circuits on the missing value instead of falling through, and
        # the caller gets a float where it expects a string. That crashed SOD2
        # (empty ``gene_symbol_resolved``) on ``hgnc_symbol.upper()`` in
        # ``db_panel`` before any model call. Unlike ``_load_patent_handles``
        # this omits ``na_values=[""]`` — that loader coerces every field
        # through ``_str_or_empty`` afterwards, whereas callers here read the
        # row directly, so an empty cell has to arrive as ``""``.
        #
        # Callers must read ``gene_symbol_resolved`` and NOT fall back to the
        # raw ``gene_symbol``. ``gene_symbol`` is the *input* symbol, and it is
        # only ever consulted when ``gene_symbol_resolved`` is empty — which is
        # exactly when mygene returned ``not_found`` / ``ambiguous`` for it. So
        # the fallback fires only in the cases where its value is known to be
        # unreliable: P04179 carries ``gene_symbol='SOD2-2'`` at mygene score
        # 0.0, and keying anything on that is a lookup on a known-bad key.
        # Leaving the symbol empty lets callers fall through to the UniProt
        # primary symbol, which answers ``SOD2``.
        df = pd.read_csv(path, sep="\t", dtype=str, keep_default_na=False)
        if "uniprot_accession" not in df.columns:
            continue
        match = df.loc[df["uniprot_accession"] == uniprot_acc]
        if not match.empty:
            return match.iloc[0], where
    return None, "absent"


def db_panel(uniprot_acc: str, *, http: CachedHTTP) -> DBVotePanel:
    row, _where = _load_universe_row(uniprot_acc)

    # Resolve the gene symbol so the patent-handle lookup can fall back to it
    # when the controls TSV row has an empty uniprot_id (KAAG1 is the canonical
    # example). UniProt entry is already cached → effectively free.
    hgnc_symbol = ""
    if row is not None:
        # Resolved symbol only — never the raw ``gene_symbol``. See
        # ``_load_universe_row`` for why that fallback is worse than none.
        hgnc_symbol = row.get("gene_symbol_resolved") or ""
    if not hgnc_symbol:
        try:
            entry = _uniprot_entry(uniprot_acc, http=http)
            hgnc_symbol = _entry_primary_symbol(entry) or ""
        except Exception:
            hgnc_symbol = ""

    patent_records = _patent_handle_records(
        uniprot_acc=uniprot_acc, hgnc_symbol=hgnc_symbol
    )

    sources: list[SourceVote] = []
    n_voting = 0
    in_db_union = False

    if row is not None:
        for source_name, (flag_col, evidence_cols) in _DB_SOURCES.items():
            vote = _truthy_flag(row.get(flag_col))
            if vote:
                n_voting += 1
            evidence = {
                col: row.get(col)
                for col in evidence_cols
                if row.get(col) not in (None, "", "nan")
            }
            sources.append(SourceVote(source=source_name, vote=vote, evidence=evidence))
        in_db_union = _truthy_flag(row.get("in_db_union"))
    else:
        # Not in candidate_universe.tsv or zero_support — every M1 source misses.
        for source_name in _DB_SOURCES:
            sources.append(SourceVote(source=source_name, vote=False))

    patent_vote = bool(patent_records)
    patent_evidence: dict[str, Any] = {}
    if patent_records:
        wo_numbers: list[str] = []
        notes: list[str] = []
        for rec in patent_records:
            wo_numbers.extend(rec.get("wo_numbers", []))
            if rec.get("source_note"):
                notes.append(rec["source_note"])
        # Dedupe WO numbers preserving order
        wo_numbers = list(dict.fromkeys(wo_numbers))
        patent_evidence = {
            "wo_numbers": wo_numbers,
            "source_notes": notes,
            "n_records": len(patent_records),
        }
    sources.append(
        SourceVote(source="patent_handle", vote=patent_vote, evidence=patent_evidence)
    )

    return DBVotePanel(
        hgnc_symbol=hgnc_symbol,
        uniprot_acc=uniprot_acc,
        sources=sources,
        n_sources_voting_surface=n_voting,
        in_db_union=in_db_union,
        in_patent_handles=patent_vote,
    )


def miss_diagnosis(uniprot_acc: str, *, http: CachedHTTP) -> MissDiagnosis:
    row, where = _load_universe_row(uniprot_acc)
    in_universe = where == "universe"

    # Resolve the symbol so we can fall back to the patent-handle by-symbol
    # lookup when the controls TSV row has an empty uniprot_id.
    hgnc_symbol = ""
    if row is not None:
        # Resolved symbol only — never the raw ``gene_symbol``. See
        # ``_load_universe_row`` for why that fallback is worse than none.
        hgnc_symbol = row.get("gene_symbol_resolved") or ""
    if not hgnc_symbol:
        try:
            entry = _uniprot_entry(uniprot_acc, http=http)
            hgnc_symbol = _entry_primary_symbol(entry) or ""
        except Exception:
            hgnc_symbol = ""

    patent_records = _patent_handle_records(
        uniprot_acc=uniprot_acc, hgnc_symbol=hgnc_symbol
    )
    patent_fired = bool(patent_records)
    patent_missing = (
        [] if patent_fired else ["no patent-handle record for this accession or symbol"]
    )
    patent_wo_numbers: list[str] = []
    for rec in patent_records:
        patent_wo_numbers.extend(rec.get("wo_numbers", []))

    per_source: list[SourceRuleResult] = []
    candidate_lanes: list[str] = []

    if row is None:
        if patent_fired:
            summary = (
                f"{uniprot_acc} ({hgnc_symbol or '?'}) is not in candidate_universe.tsv or "
                f"zero_support, but IS listed in the patent-delivery-handle lane "
                f"({', '.join(patent_wo_numbers) or 'unspecified WO'}). This is the "
                f"canonical out-of-conventional-sources case (e.g. KAAG1 / RU2AS); follow "
                f"up with patent_lookup for the disclosure details."
            )
            candidate_lanes.append("patent_handle")
        else:
            summary = (
                f"{uniprot_acc} is not present in candidate_universe.tsv, zero_support, or "
                f"the patent-handle lane. Check that the accession is reviewed and human, "
                f"and that the M1 build has been re-run since the accession was added."
            )
        for source_name, explanation in _MISS_RULE_EXPLANATIONS.items():
            per_source.append(
                SourceRuleResult(
                    source=source_name,
                    rule_fired=False,
                    missing_features=[
                        "accession not in any source's processed snapshot"
                    ],
                    rule_explanation=explanation,
                )
            )
        per_source.append(
            SourceRuleResult(
                source="patent_handle",
                rule_fired=patent_fired,
                missing_features=patent_missing,
                rule_explanation=_MISS_RULE_EXPLANATIONS["patent_handle"]
                + (
                    f" Found WO numbers: {', '.join(patent_wo_numbers)}."
                    if patent_fired
                    else ""
                ),
            )
        )
        return MissDiagnosis(
            hgnc_symbol=hgnc_symbol,
            uniprot_acc=uniprot_acc,
            in_candidate_universe=False,
            per_source=per_source,
            candidate_lanes=candidate_lanes,
            summary=summary,
        )

    for source_name, (flag_col, evidence_cols) in _DB_SOURCES.items():
        vote = _truthy_flag(row.get(flag_col))
        missing = []
        if not vote:
            for col in evidence_cols:
                value = row.get(col)
                if value in (None, "", "nan"):
                    missing.append(f"{col}: empty")
        per_source.append(
            SourceRuleResult(
                source=source_name,
                rule_fired=vote,
                missing_features=missing,
                rule_explanation=_MISS_RULE_EXPLANATIONS[source_name],
            )
        )
    per_source.append(
        SourceRuleResult(
            source="patent_handle",
            rule_fired=patent_fired,
            missing_features=patent_missing,
            rule_explanation=_MISS_RULE_EXPLANATIONS["patent_handle"]
            + (
                f" Found WO numbers: {', '.join(patent_wo_numbers)}."
                if patent_fired
                else ""
            ),
        )
    )

    if in_universe:
        summary = (
            f"{uniprot_acc} IS in the candidate universe (in_db_union=1, "
            f"n_sources_surface={row.get('n_sources_surface', '?')}). "
            f"miss_diagnosis is not the right tool here — call db_panel for the per-source vote summary."
        )
    else:
        summary = (
            f"{uniprot_acc} is in zero-support (no surface rule fired). "
            f"Common reasons: only-IEA GO annotations; intracellular UniProt subcellular-location calls; "
            f"absent from SURFY/CSPA mass-spec snapshots; HPA below approved reliability."
        )
        if patent_fired:
            summary += (
                f" PATENT HANDLE: {', '.join(patent_wo_numbers)} — call patent_lookup."
            )
            candidate_lanes.append("patent_handle")
        else:
            summary += " If this is a known surface gene, check the MHC-presentation edge case."
            candidate_lanes.append("mhc_presentation_edge_case")

    return MissDiagnosis(
        hgnc_symbol=hgnc_symbol,
        uniprot_acc=uniprot_acc,
        in_candidate_universe=in_universe,
        per_source=per_source,
        candidate_lanes=candidate_lanes,
        summary=summary,
    )
