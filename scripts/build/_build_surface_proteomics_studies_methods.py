"""Methods export, source-file sanitization, and raw-data attachment for ``build_surface_proteomics_studies.py``."""

from __future__ import annotations

import csv
import io
import json
import re
import sys
import xml.etree.ElementTree as ET
import zipfile
from pathlib import Path
from typing import Any

_SCRIPT_DIR = str(Path(__file__).resolve().parent)
if _SCRIPT_DIR not in sys.path:
    sys.path.insert(0, _SCRIPT_DIR)

from _build_surface_proteomics_studies_config import (  # noqa: E402  # ty: ignore[import-not-found]
    METHODS_TSV_COLS,
    RAW_FLAGS,
)
from _build_surface_proteomics_studies_text import (  # noqa: E402  # ty: ignore[import-not-found]
    americanize,
)

_URL = re.compile(r"https?://[^\s)\"']+")
# "hold: threshold 20.0000%; borderline allowance 0.0%. " — the screen numbers
# are exported as fields of their own, so the rationale starts after them.
_REASON_PREFIX = re.compile(
    r"^[a-z_ ]+:\s*(?:threshold [\d.]+%;\s*borderline allowance [\d.]+%\.?\s*"
    r"|abundance screen [\d.]+%;.*?of proteins\)(?:; counted by the AUROC rescue.*?\(AUROC [\d.]+ >= [\d.]+\))?\.\s*)?"
)

# Internal registry wording in the audit's provenance notes, restated for readers.
_PUBLIC_WORDING = (
    (
        re.compile(
            r"S3E8 sweep registry \(sweep_sources\.json\), method summarized from "
        ),
        "Summarized from ",
    ),
    (re.compile(r"during the ([\d/-]+) sweep"), r"during our \1 literature sweep"),
    (re.compile(r"\(sweep registry entry; "), "("),
)


def public_wording(text: str | None) -> str | None:
    if not text:
        return text
    for pat, repl in _PUBLIC_WORDING:
        text = pat.sub(repl, text)
    return americanize(text)


# The audit records where it read the method and the instrument as short
# citation notes ("Mol Cell Proteomics 2026, PMC13202573, Experimental
# Procedures"; "ProteomeXchange record PXD068779"). The panel shows them as
# sentences; the viewer links the identifiers (PMC, DOI, PXD, ...) in them.
_SECTION = r"(?:STAR )?(?:Materials and )?(?:Methods|Method|Experimental Procedures|Results|Supplementary|Supplemental)\b"
_METHOD_SOURCE_RULES = (
    (
        re.compile(r"^(?P<cite>[A-Z][^,]*? \d{4}), (?P<pmc>PMC\d+), (?P<sec>.+)$"),
        "Method as described in the paper's {sec} ({cite}; full text {pmc}).",
    ),
    (
        re.compile(r"^bioRxiv (?P<doi>10\.\S+?) full text, (?P<sec>.+)$"),
        "Method as described in the preprint's {sec} (bioRxiv {doi}).",
    ),
    (
        re.compile(rf"^(?P<pmc>PMC\d+) (?P<sec>{_SECTION}.*)$"),
        "Method as described in the paper's {sec} (full text {pmc}).",
    ),
    (
        re.compile(
            r"^(?P<sec>(?:STAR Methods|Materials and Methods|Methods|Experimental [Pp]rocedures) .+)$"
        ),
        "Method as described in the paper's {sec}.",
    ),
)
_SUMMARIZED = re.compile(
    r"^Summarized from (?P<id>\S+) during our (?P<date>[\d/-]+) literature sweep"
    r"(?P<unchecked>; not yet re-checked against the full paper)?$"
)
_ACCESS_NOTE = (
    (re.compile(r"\s*\(Cloudflare 403\)"), " (refused automated access)"),
    (
        re.compile(r"(\w[\w-]*(?: DOI)?(?: page)?) 403\b"),
        r"\1 refused automated access",
    ),
    (re.compile(r"\bor JS stub\b"), "or served no readable text"),
    (re.compile(r"\(no PMCID/full text\)"), "(no free full text)"),
    (re.compile(r"\(no PMCID\)"), "(no free full text)"),
    (re.compile(r"\bno PMC record\b"), "no free full text in PubMed Central"),
    (re.compile(r"\bNo PMCID\b"), "No free full text"),
)


def _sentence(text: str) -> str:
    text = text.strip()
    return text if text.endswith(".") else text + "."


def _access_wording(text: str) -> str:
    for pat, repl in _ACCESS_NOTE:
        text = pat.sub(repl, text)
    return text


def method_source_sentence(text: str | None) -> str | None:
    """Where the method was read, as a sentence for the panel."""
    text = public_wording(text)
    if not text:
        return None
    if m := _SUMMARIZED.match(text):
        checked = "; not yet checked against the full text" if m["unchecked"] else ""
        return f"Method summarized from the paper ({m['id']}) during our {m['date']} literature search{checked}."
    for pat, template in _METHOD_SOURCE_RULES:
        if m := pat.match(text):
            return template.format(**m.groupdict())
    return _sentence(f"Method read from: {_access_wording(text)}")


_PX_RECORD = re.compile(
    r"^ProteomeXchange records? (?P<ids>[A-Z]+\d+(?:, [A-Z]+\d+)*)$"
)
_PAPER_SECTION = re.compile(
    r"^(?P<pmc>PMC\d+) (?:via NCBI efetch )?"
    r"(?P<sec>(?:Methods|Method validation|Data acquisition table)[^;]*?)"
    r"(?: \((?:Europe PMC XML|PMC page|PMC article page)\))?$"
)
_FULL_TEXT = re.compile(r"^(?P<src>bioRxiv|J-STAGE) full text Methods$")
# The audit's verified method record: the instrument was read together with
# the method, from the source the method sentence names.
_AUDIT_METHOD = "methods as recorded in this audit (verified_method)"


def instrument_source_sentence(text: str | None) -> str | None:
    """Where the instrument was read, as a sentence for the panel.

    None when the instrument came from the same source as the method: the
    method-source line already says where it was read.
    """
    text = public_wording(text)
    if not text or text == _AUDIT_METHOD:
        return None
    if m := _PX_RECORD.match(text):
        ids = m.group("ids").split(", ")
        listed = ids[0] if len(ids) == 1 else ", ".join(ids[:-1]) + f" and {ids[-1]}"
        record = "record" if len(ids) == 1 else "records"
        return f"Instrument as listed in the ProteomeXchange {record} {listed}."
    if m := _PAPER_SECTION.match(text):
        return f"Instrument as named in the paper's {m['sec']} (full text {m['pmc']})."
    if m := _FULL_TEXT.match(text):
        return f"Instrument as named in the paper's Methods ({m['src']} full text)."
    if text.startswith("Supplementary "):
        return _sentence(f"Instrument as listed in the paper's {text}")
    return _sentence(f"Where we looked for the instrument: {_access_wording(text)}")


def _public_url(value: Any) -> str | None:
    if not isinstance(value, str):
        return None
    m = _URL.search(value)
    return m.group(0).rstrip(".,;") if m else None


def _file_name(path: str | None) -> str | None:
    return (
        path.rstrip("/").rsplit("/", 1)[-1] if isinstance(path, str) and path else None
    )


def _derived_from(v: Any) -> list[dict[str, Any]] | None:
    """The table(s) a derived table was rebuilt from, as public-safe file entries."""
    items = v if isinstance(v, list) else [v] if v else []
    out = [
        source_file(x) if isinstance(x, dict) else {"file": _file_name(x)}
        for x in items
    ]
    return [x for x in out if x.get("file")] or None


def source_file(s: dict[str, Any]) -> dict[str, Any]:
    """One source table, public-safe: file name, sheet and a public link only.

    The S3 ``key``, ``derived_from`` key and ``local_path`` directory are
    internal storage paths and never leave the build.
    """
    # A list is a nested path: a member inside an archive inside the download.
    chain = s.get("archive_member")
    chain = chain if isinstance(chain, list) else [chain] if chain else []
    member = chain[-1] if chain else None
    name = (
        _file_name(member)
        or _file_name(s.get("relative_path"))
        or _file_name(s.get("local_path"))
        or _file_name(s.get("key"))
    )
    url = (
        _public_url(s.get("url"))
        or _public_url(s.get("public_url"))
        or _public_url(s.get("archive_url"))
    )
    md = s.get("manual_download")
    page = _public_url(md.get("page") if isinstance(md, dict) else md)
    out: dict[str, Any] = {
        "file": name,
        "sheet": s.get("sheet"),
        # The download is an archive; ``file`` is the member read from it.
        "archive": " › ".join(
            n
            for n in [_file_name(_public_url(s.get("archive_url")) or s.get("url"))]
            + [_file_name(x) for x in chain[:-1]]
            if n
        )
        if member
        else None,
        "url": url,
        # Publisher page the file was downloaded from by hand (no direct link).
        "page": page if not url else None,
        "repository_path": s.get("repository_path"),
        "derived_from": _derived_from(s.get("derived_from")),
        "derivation": americanize(s.get("derivation")),
        "note": americanize(s.get("role")),
        "sha256": s.get("sha256"),
    }
    return {k: v for k, v in out.items() if v not in (None, "")}


def _filters(e: dict[str, Any]) -> list[str]:
    """An extraction's row filters as short readable rules."""
    rules: list[str] = []
    for col, val in (e.get("equals") or {}).items():
        rules.append(f"{col} = {json.dumps(val) if isinstance(val, bool) else val}")
    for col, val in (e.get("minimum") or {}).items():
        rules.append(f"{col} ≥ {val}")
    for col, val in (e.get("maximum") or {}).items():
        rules.append(f"{col} ≤ {val}")
    if e.get("exclude_flags"):
        rules.append("drop rows flagged " + ", ".join(e["exclude_flags"]))
    for col, pat in (e.get("exclude_contains") or {}).items():
        rules.append(f"drop rows where {col} matches {pat}")
    if e.get("any_equals_one"):
        rules.append(
            "keep rows where any of " + ", ".join(e["any_equals_one"]) + " = 1"
        )
    if e.get("symbol_regex"):
        rules.append(f"symbols matching {e['symbol_regex']}")
    rule = e.get("enriched_over_control")
    if rule:
        # sweep-v17: membership also needs enrichment over a matched no-label control.
        fold = 2 ** float(rule["min_log2"])
        control = rule.get("control_label") or "matched no-label control"
        rules.append(
            f"keep proteins at least {fold:g}-fold above the {control} "
            f"(mean of the {len(rule['labeled'])} labeled versus "
            f"{len(rule['control'])} control channels); a protein the control "
            "did not detect stays"
        )
    return rules


def extraction(e: dict[str, Any], files: list[dict[str, Any]]) -> dict[str, Any]:
    src = e.get("source", 0)
    groups = []
    for g in e.get("sample_groups") or []:
        groups.append(
            {
                k: (americanize(v) if isinstance(v, str) else v)
                for k, v in {
                    "cell_type": g.get("cell_type"),
                    "condition": g.get("condition"),
                    "columns": g.get("columns") or [],
                    "scale": g.get("scale"),
                    "min_observed": g.get("min_observed"),
                    "detection_floor": g.get("detection_floor"),
                    "replicate_kind": g.get("replicate_kind"),
                    "use_for_membership": g.get("use_for_membership"),
                }.items()
                if v is not None
            }
        )
    out = {
        "file": files[src]["file"]
        if isinstance(src, int) and src < len(files)
        else None,
        "accession_column": e.get("accession"),
        "gene_column": e.get("gene"),
        "filters": _filters(e),
        "sample_groups": groups,
    }
    return {k: v for k, v in out.items() if v not in (None, "", [])}


def build_methods(
    manifest: dict, audit: dict, arms: list[dict[str, Any]]
) -> dict[str, dict[str, Any]]:
    """Per-arm methods and source detail for the viewer's "Methods and source" panel.

    Everything here is already public in the papers and deposits, restated from
    the manifest and the method audit. The review rationale is our own published
    reasoning for the arm's role.
    """
    audit_ds = audit.get("datasets", {})
    audit_alias = audit.get("arm_aliases", {})
    by_id = {d["study_id"]: d for d in manifest["datasets"]}
    out: dict[str, dict[str, Any]] = {}
    for arm in arms:
        d = by_id[arm["id"]]
        parent = d.get("recovery_parent_study")
        a = (
            audit_ds.get(arm["id"])
            or audit_ds.get(audit_alias.get(arm["id"], ""))
            or audit_ds.get(parent or "")
            or {}
        )
        files = [source_file(s) for s in d.get("sources") or []]
        rationale = d.get("review_rationale") or _REASON_PREFIX.sub(
            "", d.get("reason") or ""
        )
        rec = {
            "method": americanize(a.get("verified_method") or d.get("method_detail")),
            "method_source": method_source_sentence(a.get("source")),
            "beads": public_wording(a.get("beads")),
            "lot": a.get("lot"),
            "instrument": a.get("instrument"),
            "instrument_detail": a.get("instrument_detail"),
            "instrument_source": instrument_source_sentence(a.get("instrument_source")),
            "cell_or_tissue": americanize(d.get("cell_or_tissue_type")),
            "sample_scope": americanize(d.get("sample_scope")),
            "source_files": files,
            "extractions": [extraction(e, files) for e in d.get("extractions") or []],
            "parent_study": parent,
            "annotation_filter": d.get("annotation_filter"),
            "filter_universe": d.get("filter_universe"),
            "n_total_ids": d.get("n_total_ids"),
            "n_in_reference": d.get("n_in_surf"),
            "overlap_cutoff": d.get("adjusted_overlap_cutoff"),
            "borderline_margin": d.get("borderline_margin"),
            "rationale": americanize(rationale.strip()) or None,
            "target_species": d.get("target_species"),
            "species_note": americanize(d.get("species_scope_note")),
            "n_species_excluded": d.get("n_species_excluded"),
            "n_species_unresolved": d.get("n_species_unresolved"),
        }
        out[arm["id"]] = {k: v for k, v in rec.items() if v not in (None, "", [])}
    return out


def _tsv_cell(v: Any) -> str:
    """One TSV field: no tabs or newlines inside it."""
    if v is None:
        return ""
    return re.sub(r"[\t\r\n]+", " ", str(v)).strip()


def write_methods_tsv(
    out: Path, arms: list[dict[str, Any]], methods: dict[str, dict[str, Any]]
) -> None:
    """One row per arm; list-valued fields joined with " | "."""

    def file_text(f: dict[str, Any]) -> str:
        bits = [f.get("file") or "?"]
        if f.get("sheet"):
            bits.append(f"sheet {f['sheet']}")
        if f.get("archive"):
            bits.append(f"in {f['archive']}")
        link = f.get("url") or f.get("page")
        return " ".join(bits) + (f" <{link}>" if link else "")

    def group_text(g: dict[str, Any]) -> str:
        label = " / ".join(x for x in (g.get("cell_type"), g.get("condition")) if x)
        cols = ", ".join(g.get("columns") or [])
        rule = f"min_observed {g['min_observed']}" if "min_observed" in g else ""
        if "detection_floor" in g:
            rule += f"; floor {g['detection_floor']}"
        return f"{label}: {cols}" + (f" ({rule})" if rule else "")

    with (out / "surface_proteomics_methods.tsv").open("w", newline="") as fh:
        w = csv.writer(fh, delimiter="\t", lineterminator="\n")
        w.writerow(METHODS_TSV_COLS)
        for arm in arms:
            m = methods.get(arm["id"], {})
            ex = m.get("extractions") or []
            row = {
                **arm,
                **m,
                "repository_ids": ";".join(arm.get("repository_ids") or []),
                "source_files": " | ".join(
                    file_text(f) for f in m.get("source_files") or []
                ),
                "accession_columns": " | ".join(
                    f"{e.get('file') or '?'}: {e.get('accession_column') or '?'}"
                    for e in ex
                ),
                "filters": " | ".join(r for e in ex for r in e.get("filters") or []),
                "sample_groups": " | ".join(
                    group_text(g) for e in ex for g in e.get("sample_groups") or []
                ),
            }
            w.writerow([_tsv_cell(row.get(c)) for c in METHODS_TSV_COLS])


def load_raw_locations(text: str) -> dict[str, dict[str, Any]]:
    """Where each study arm's raw instrument files are, from the S3E8 raw-data audit.

    Keeps only the public location fields (flag, repository, accessions, URL);
    the audit's free-text notes are not carried over.
    """
    out: dict[str, dict[str, Any]] = {}
    for row in csv.DictReader(io.StringIO(text), delimiter="\t"):
        sid = row.get("study_id")
        if not sid or row.get("record") != "registry":
            continue
        flag = row.get("flag") or ""
        if flag not in RAW_FLAGS:
            raise SystemExit(f"unknown raw-data flag {flag!r} for {sid}")
        accessions = [
            x.strip() for x in (row.get("accessions") or "").split(";") if x.strip()
        ]
        out[sid] = {
            k: v
            for k, v in {
                "flag": flag,
                "repository": row.get("repository") or None,
                "accessions": accessions or None,
                "url": _public_url(row.get("url")),
            }.items()
            if v
        }
    return out


def workbook_sheet_names(data: bytes) -> list[str]:
    """Sheet names of an .xlsx, read from its workbook.xml (no full parse)."""
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        root = ET.fromstring(z.read("xl/workbook.xml"))
    ns = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"
    return [s.get("name") or "" for s in root.iter(f"{ns}sheet")]


def attach_sources(
    arms: list[dict[str, Any]],
    parent_of: dict[str, str],
    raw: dict[str, dict[str, Any]],
    tabs: set[str] | None,
) -> None:
    """Give each arm its raw-data location and its study-workbook tab.

    An arm split out of a parent study has no row or tab of its own; it uses
    its parent's.
    """
    for a in arms:
        keys = [a["id"], *([parent_of[a["id"]]] if a["id"] in parent_of else [])]
        a["raw_data"] = next((raw[k] for k in keys if k in raw), None)
        if tabs is not None:
            a["sheet_tab"] = next((k[:31] for k in keys if k[:31] in tabs), None)
