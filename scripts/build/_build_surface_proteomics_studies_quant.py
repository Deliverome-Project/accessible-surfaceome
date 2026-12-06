"""Quantification, ProCan surface-preference scoring, histograms, and TSV downloads for ``build_surface_proteomics_studies.py``."""

from __future__ import annotations

import bisect
import csv
import logging
import os
import re
import statistics
import sys
from collections import defaultdict
from pathlib import Path
from typing import Any

_SCRIPT_DIR = str(Path(__file__).resolve().parent)
if _SCRIPT_DIR not in sys.path:
    sys.path.insert(0, _SCRIPT_DIR)

from _build_surface_proteomics_studies_config import (  # noqa: E402  # ty: ignore[import-not-found]
    COUNT_COLUMNS,
    MIN_MEMBRANE_VALUES,
    MIN_SURFACE_VALUES,
    PER_LINE_TABLES,
    PROCAN_KEY,
    RAFT_PREPS,
    base_accession,
)
from _build_surface_proteomics_studies_io import (  # noqa: E402  # ty: ignore[import-not-found]
    _read_s3,
)

logger = logging.getLogger(__name__)


def load_per_line(
    arms: list[dict[str, Any]],
    index: dict[str, int],
    mapping: dict[str, str],
    read_table: Any,
) -> dict[str, dict[str, list[int]]]:
    """Per-cell-line detection for arms in PER_LINE_TABLES.

    Sets ``arm["lines"]`` to the line names and returns
    ``{canonical acc: {str(arm index): [line indices]}}`` (value > 0 = detected).
    Accessions go through the same normalization as the detections.
    """
    out: dict[str, dict[str, list[int]]] = defaultdict(dict)
    for sid, (key, acc_col, skip) in PER_LINE_TABLES.items():
        if sid not in index:
            continue
        rows = read_table(key)
        line_cols = [c for c in rows[0] if c != acc_col and c not in skip]
        arms[index[sid]]["lines"] = line_cols
        hits: dict[str, set[int]] = defaultdict(set)
        for r in rows:
            acc = base_accession(r[acc_col] or "")
            if not re.fullmatch(r"[A-Z][A-Z0-9]{5,9}", acc):
                continue
            acc = mapping.get(acc, acc)
            for j, c in enumerate(line_cols):
                try:
                    if float(r[c] or 0) > 0:
                        hits[acc].add(j)
                except ValueError:
                    pass
        for acc, js in hits.items():
            if js:
                out[acc][str(index[sid])] = sorted(js)
        logger.info("per-line detail for %s: %d lines", sid, len(line_cols))
    return dict(out)


def quant_unit(columns: list[str], kinds: set[str], scale: str) -> str:
    """Plain-language unit for a dataset's per-sample quantity columns."""
    text = " ".join(columns + sorted(kinds)).lower()
    rules = (
        ("ibaq", "iBAQ intensity"),
        ("lfq", "LFQ intensity"),
        ("tmt", "TMT reporter abundance"),
        ("log2auc", "log2 peptide AUC"),
        ("numspectra", "spectral counts"),
        ("spectral", "spectral counts"),
        ("psm", "PSMs"),
        ("prot_matches", "protein matches"),
        ("unique peptides", "unique peptides"),
        ("peptide", "peptides"),
        ("peak area", "peak area"),
        ("area", "peak area"),
        ("pg.quantity", "DIA protein quantity"),
        ("ms2quant", "DIA protein quantity"),
        ("dia", "DIA protein quantity"),
        ("intensity", "MS intensity"),
        ("abundance", "reported abundance"),
    )
    if scale.startswith("log2"):
        # A log2 column is an intensity unless a more specific measure is named.
        specific = ("lfq", "tmt", "ibaq", "log2auc")
        unit = next(
            (label for key, label in rules if key in specific and key in text),
            "intensity",
        )
        return unit if unit.startswith("log2") else f"log2 {unit}"
    return next((label for key, label in rules if key in text), "reported abundance")


def _num(v: Any) -> float | None:
    try:
        x = float(v)
    except TypeError, ValueError:
        return None
    return x if x == x else None  # drop NaN


def quant_is_abundance(
    cols: list[str], groups: list[dict[str, Any]], rows: list[dict[str, str]]
) -> bool:
    """Whether a recipe's sample columns rank proteins by abundance.

    Two kinds of column don't: ratios against a reference (SILAC light/heavy
    against a shared standard, fold changes), whose rank says how a protein
    changed rather than how much of it there is, and 0/1 detection flags,
    which carry no amount at all. Those datasets still count as detections;
    they just get no quantity (or a count column, when the table has one).
    """
    text = " ".join(cols + [g.get("replicate_kind") or "" for g in groups]).lower()
    if re.search(r"\bratios?\b|\bfold[- ]change", text):
        return False
    seen = {x for r in rows for c in cols if (x := _num(r.get(c))) is not None}
    return not seen <= {0.0, 1.0}


def load_quant(
    manifest: dict,
    arms: list[dict[str, Any]],
    index: dict[str, int],
    mapping: dict[str, str],
    read_table: Any,
) -> dict[str, dict[str, list[float]]]:
    """Per-protein quantity and within-dataset percentile, for each arm.

    The quantity is the dataset's own measure, from its banked control table:
    the mean over the extraction recipe's sample-group columns (missing and,
    on linear scales, zero values skipped), or else a count column (PSMs,
    peptides). Sets ``arm["quant_unit"]`` / ``arm["quant_note"]`` and returns
    ``{canonical acc: {str(arm index): [value, percentile]}}``, the percentile
    being the share of the dataset's quantified proteins with a lower value
    (0-100). Values are not comparable across datasets; percentiles are.
    """
    by_id = {d["study_id"]: d for d in manifest["datasets"]}
    out: dict[str, dict[str, list[float]]] = defaultdict(dict)
    demoted: list[str] = []
    for sid, i in index.items():
        d = by_id.get(sid)
        key = (d or {}).get("control_tsv_key")
        per_line = PER_LINE_TABLES.get(sid)
        if per_line and not key:
            key = per_line[0]
        if not d or not key:
            continue
        try:
            rows = read_table(key)
        except Exception as e:  # a missing banked table is a gap, not a failure
            logger.warning("no control table for %s: %s", sid, e)
            continue
        if not rows:
            continue
        header = list(rows[0])
        groups = [
            g
            for e in d.get("extractions") or []
            for g in e.get("sample_groups") or []
            if g.get("use_for_membership", True)
        ]
        cols = [c for g in groups for c in g["columns"] if c in header]
        scale = next((g.get("scale") or "linear" for g in groups), "linear")
        if cols and not quant_is_abundance(cols, groups, rows):
            demoted.append(sid)
            cols = []
        if not cols and per_line:
            # Per-line atlas tables: one abundance column per cell line.
            cols = [c for c in header if c != per_line[1] and c not in per_line[2]]
            groups = [{"replicate_kind": "abundance"}]
        if cols:
            unit = quant_unit(
                cols, {g.get("replicate_kind") or "" for g in groups}, scale
            )
            note = (
                f"mean over the samples where it was detected (of {len(cols)})"
                if len(cols) > 1
                else "one sample"
            )
        else:
            hit = next(((c, u) for c, u in COUNT_COLUMNS if c in header), None)
            if not hit:
                continue
            cols, unit, note, scale = [hit[0]], hit[1], "as reported", "linear"
        log = scale.startswith("log2")
        acc_col = next(
            (
                c
                for c in ("uniprot_accession", per_line[1] if per_line else "")
                if c in header
            ),
            None,
        )
        if not acc_col:
            continue
        values: dict[str, float] = {}
        for r in rows:
            acc = base_accession(r.get(acc_col) or "")
            if not acc:
                continue
            acc = mapping.get(acc, acc)
            xs = [
                x
                for x in (_num(r.get(c)) for c in cols)
                if x is not None and (log or x > 0)
            ]
            if xs:
                v = sum(xs) / len(xs)
                values[acc] = max(values.get(acc, v), v)
        if len(values) < 10:
            continue
        ordered = sorted(values.values())
        n = len(ordered)
        for acc, v in values.items():
            below = bisect.bisect_left(ordered, v)
            out[acc][str(i)] = [float(f"{v:.3g}"), round(100 * below / n)]
        arms[i]["quant_unit"] = unit
        arms[i]["quant_note"] = note
        arms[i]["n_quantified"] = n
    logger.info(
        "sample columns are ratios or 0/1 flags, not abundance (count column or none): %s",
        ", ".join(sorted(demoted)) or "none",
    )
    logger.info(
        "quantities for %d of %d arms",
        sum(1 for a in arms if a.get("quant_unit")),
        len(arms),
    )
    return dict(out)


def load_procan_percentiles(mapping: dict[str, str]) -> dict[str, float]:
    """Canonical acc -> percentile (0-100) of mean ProCan intensity across lines."""
    text = _read_s3(os.environ["S3_BUCKET_EXTERNAL"], PROCAN_KEY).decode()
    lines = text.splitlines()
    header = lines[0].split("\t")[1:]
    sums = [0.0] * len(header)
    ns = [0] * len(header)
    for line in lines[1:]:
        for j, v in enumerate(line.split("\t")[1:]):
            x = _num(v) if v else None
            if x is not None:
                sums[j] += x
                ns[j] += 1
    means: dict[str, float] = {}
    for j, col in enumerate(header):
        if not ns[j]:
            continue
        acc = base_accession(col.split(";")[0])
        acc = mapping.get(acc, acc)
        means[acc] = max(means.get(acc, -1e9), sums[j] / ns[j])
    ordered = sorted(means.values())
    n = len(ordered)
    return {
        acc: 100
        * (bisect.bisect_left(ordered, v) + bisect.bisect_right(ordered, v))
        / (2 * n)
        for acc, v in means.items()
    }


def surface_preference(
    quant: dict[str, dict[str, list[float]]],
    arms: list[dict[str, Any]],
    procan: dict[str, float],
) -> dict[str, list[int | None]]:
    """Per protein: [median percentile in counted surface datasets, median in
    membrane-fraction datasets, ProCan whole-proteome percentile].

    Only proteins quantified in at least MIN_SURFACE_VALUES counted datasets get
    a score; the membrane median needs MIN_MEMBRANE_VALUES fraction datasets.
    Surface minus each reference is the protein's surface preference: positive
    when it ranks higher in surface preps than in that reference.
    """
    counted = {
        str(i) for i, a in enumerate(arms) if a["admitted"] and a.get("quant_unit")
    }
    membrane = {
        str(i)
        for i, a in enumerate(arms)
        if a["method_class"] == "fractionation"
        and a.get("quant_unit")
        and a["id"] not in RAFT_PREPS
    }
    out: dict[str, list[int | None]] = {}
    for acc, q in quant.items():
        surf = [v[1] for k, v in q.items() if k in counted]
        if len(surf) < MIN_SURFACE_VALUES:
            continue
        frac = [v[1] for k, v in q.items() if k in membrane]
        out[acc] = [
            round(statistics.median(surf)),
            round(statistics.median(frac))
            if len(frac) >= MIN_MEMBRANE_VALUES
            else None,
            round(procan[acc]) if acc in procan else None,
        ]
    return out


def membrane_medians(
    quant: dict[str, dict[str, list[float]]], arms: list[dict[str, Any]]
) -> dict[str, int]:
    """Median within-dataset percentile across membrane-fraction datasets."""
    membrane = {
        str(i)
        for i, a in enumerate(arms)
        if a["method_class"] == "fractionation" and a.get("quant_unit")
    }
    out: dict[str, int] = {}
    for acc, q in quant.items():
        frac = [v[1] for k, v in q.items() if k in membrane]
        if len(frac) >= MIN_MEMBRANE_VALUES:
            out[acc] = round(statistics.median(frac))
    return out


def preference_auroc(
    pref: dict[str, list[int | None]], tiers: dict[str, str]
) -> dict[str, float]:
    """How well each score separates Canonical from Low / Not surface (documentation
    only; the score itself never reads the tiers)."""

    def auroc(pos: list[float], neg: list[float]) -> float | None:
        if not pos or not neg:
            return None
        allv = sorted(pos + neg)
        rank: dict[float, list[int]] = {}
        for idx, v in enumerate(allv):
            rank.setdefault(v, []).append(idx + 1)
        r = {v: sum(x) / len(x) for v, x in rank.items()}
        return round(
            (sum(r[v] for v in pos) - len(pos) * (len(pos) + 1) / 2)
            / (len(pos) * len(neg)),
            3,
        )

    scores: dict[str, tuple[list[float], list[float]]] = {
        "vs_procan": ([], []),
        "vs_membrane": ([], []),
    }
    for acc, (surf, frac, wp) in pref.items():
        t = tiers.get(acc)
        if t not in ("canonical", "low", "no") or surf is None:
            continue
        side = 0 if t == "canonical" else 1
        if wp is not None:
            scores["vs_procan"][side].append(surf - wp)
        if frac is not None:
            scores["vs_membrane"][side].append(surf - frac)
    return {
        k: a for k, (pos, neg) in scores.items() if (a := auroc(pos, neg)) is not None
    }


def write_downloads(
    out: Path, arms: list[dict[str, Any]], shards: list[dict[str, Any]]
) -> None:
    """Whole-compendium downloads: a protein x dataset matrix and dataset metadata."""
    counted = [i for i, a in enumerate(arms) if a["admitted"]]
    with (out / "surface_proteomics_matrix.tsv").open("w", newline="") as fh:
        w = csv.writer(fh, delimiter="\t", lineterminator="\n")
        w.writerow(
            [
                "uniprot_acc",
                "symbol",
                "name",
                "surfaceome_tier",
                "db_votes_of_5",
                "n_counted_publications",
                "surface_pct_median",
                "membrane_fraction_pct_median",
                "procan_whole_proteome_pct",
                *[a["id"] for a in arms],
            ]
        )
        entries = sorted(
            ((acc, e) for shard in shards for acc, e in shard.items()),
            key=lambda x: x[0],
        )
        for acc, e in entries:
            hit = set(e["a"])
            w.writerow(
                [
                    acc,
                    e["s"],
                    e.get("n", ""),
                    e.get("t", "not_deep_dived" if not e["d"] else ""),
                    e.get("v", ""),
                    len({arms[i]["publication"] for i in counted if i in hit}),
                    *[
                        ("" if x is None else x)
                        for x in (e.get("p") or [None, None, None])
                    ],
                    *["1" if i in hit else "0" for i in range(len(arms))],
                ]
            )
    # Ends on always-present columns: a trailing empty field would leave a
    # trailing tab, which whitespace-trimming tools (and pre-commit) strip.
    cols = [
        "id", "name", "citation", "first_author", "year", "journal", "pmid", "doi", "repository",
        "repository_ids", "method_class", "family", "family_label", "cell_group",
        "sample", "reference_overlap", "screen_basis", "abundance_share", "abundance_auroc",
        "auroc_rescued", "n_proteins",
        "admitted", "status",
    ]  # fmt: skip
    with (out / "surface_proteomics_datasets.tsv").open("w", newline="") as fh:
        w = csv.writer(fh, delimiter="\t", lineterminator="\n")
        w.writerow(cols)
        for a in arms:
            w.writerow(
                [
                    ";".join(a[c])
                    if isinstance(a.get(c), list)
                    else str(a.get(c) if a.get(c) is not None else "").strip()
                    for c in cols
                ]
            )


def counted_hist(
    presence: dict[str, set[int]], arms: list[dict[str, Any]]
) -> list[int]:
    counted = {i for i, a in enumerate(arms) if a["admitted"]}
    n_pubs = len({arms[i]["publication"] for i in counted})
    hist = [0] * (n_pubs + 1)
    for idx in presence.values():
        k = len({arms[i]["publication"] for i in (idx & counted)})
        if k:
            hist[k] += 1
    return hist


def cohort_hists(
    presence: dict[str, set[int]],
    arms: list[dict[str, Any]],
    deep: set[str],
    tiers: dict[str, str],
) -> dict[str, list[int]]:
    counted = {i for i, a in enumerate(arms) if a["admitted"]}
    n_pubs = len({arms[i]["publication"] for i in counted})
    out: dict[str, list[int]] = defaultdict(lambda: [0] * (n_pubs + 1))
    for acc in deep:
        k = len({arms[i]["publication"] for i in (presence.get(acc, set()) & counted)})
        out["all"][k] += 1
        if acc in tiers:
            out[tiers[acc]][k] += 1
    return dict(out)
