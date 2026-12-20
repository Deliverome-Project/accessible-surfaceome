"""Audit ``shed_form`` vs. proteolytic ``secreted_form`` contradictions.

Scans either a Zenodo deep-dive release tarball (``--tarball``) or the live
public D1 ``surface_annotation`` table (``--d1``, read-only, paced in chunks)
and flags every record where:

1. ``accessibility_risks.secreted_form.present`` is ``True`` AND
   ``secreted_form.source`` is ``"proteolytic"`` or ``"both"`` WHILE
   ``accessibility_risks.shed_form.present`` is ``False`` (the cross-block
   contradiction now forbidden on new records by ``AccessibilityRisks``'s
   model validator in ``_risks.py``).
2. ``filters.has_shed_form`` or ``filters.has_secreted_form`` disagrees with
   the corresponding ``accessibility_risks.*.present`` boolean.

Each contradiction is classified into a triage bucket with a recommended
remediation path (re-annotate/set ``shed_form.present=true`` vs. reclassify
``secreted_form.source="unknown"`` for constitutively secreted / non-proteolytic
GPI-anchored proteins vs. remove misfiled recombinant reagents or EV cargo)
and written as a review TSV + JSON summary. This script is strictly read-only
and never mutates D1 or archived records.

Usage::

    uv run python scripts/audit/audit_shed_secreted_consistency.py \\
        --tarball data/external/zenodo/deep_dives_1.4.0.tar.gz \\
        --out /tmp/shed_secreted_audit.tsv
"""

from __future__ import annotations

import argparse
import collections
import csv
import json
import tarfile
import time
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any, Iterator

PROTEOLYTIC_SOURCES = frozenset({"proteolytic", "both"})

_RECOMBINANT_CUES = (
    "recombinant",
    "engineered soluble",
    "engineered for",
    "engineered ",
    "solubilized construct",
    "ectodomain reagent",
    "soluble fusion",
    "fc-fusion",
    "fc fusion",
    "produced as a glycosylated secreted protein",
    "produced and purified in secreted form",
    "used experimentally",
    "for crystallography",
    "for spr analysis",
)
_ENDOGENOUS_BIOFLUID_CUES = (
    "patient",
    "serum",
    "plasma",
    "endogenous",
    "circulating",
    "clinical",
    "human blood",
    "synovial",
    "urine",
    "csf",
    "cerebrospinal",
    "bronchoalveolar",
    "conditioned medium",
)
_GPI_CUES = (
    "gpi-anchor",
    "gpi anchor",
    "gpi-anchored",
    "gpi-pld",
    "phospholipase",
    "pi-plc",
)
_EV_CUES = (
    "exosome",
    "extracellular vesicle",
    "microparticle",
    "microvesicle",
    "shed vesicle",
    "apoptotic bod",
)
_NO_MEMBRANE_ANCHOR_CUES = (
    "no transmembrane anchor",
    "no tm domain",
    "no tm anchor",
    "not a transmembrane protein",
    "not a membrane-anchored protein",
    "no stable membrane-anchored form",
    "lacks a tm domain",
    "no ectodomain to shed",
    "soluble lysosomal",
    "soluble alarmin",
    "secretory isoform",
)

RECOMMENDED_ACTIONS: dict[str, str] = {
    "constitutively_secreted": (
        "Set secreted_form.source='unknown' (constitutively secreted / no membrane anchor)"
    ),
    "gpi_anchor_release": (
        "Set secreted_form.source='unknown' if GPI-PLD/PLC release, or shed_form.present=true if proteolytic"
    ),
    "recombinant_reagent": (
        "Verify endogenous evidence; set secreted_form.present=false if recombinant reagent only"
    ),
    "ev_microparticle": (
        "Verify free-soluble vs. vesicle-bound evidence; set secreted_form.present=false if EV-only"
    ),
    "non_membrane_soluble": (
        "Set secreted_form.source='unknown' (no membrane-anchored ectodomain shedding)"
    ),
    "endogenous_deferred_to_secreted": (
        "Re-annotate risks / set shed_form.present=true and sync filters.has_shed_form=true"
    ),
    "secreted_only_shed_false_positive": (
        "Set shed_form.present=false (constitutively secreted / TM=0; not ectodomain shedding)"
    ),
    "uncited_shed_form": (
        "Cite supporting ledger evidence_ids or set shed_form.present=false"
    ),
}


@dataclass(frozen=True)
class AuditFinding:
    gene_symbol: str
    uniprot_acc: str
    deep_dive_tier: str
    primary_compartment: str
    tm_helix_count: int | None
    surface_call_reason: str
    issue_type: str
    bucket: str
    recommended_action: str
    secreted_source: str
    secreted_severity: str
    shed_present: bool | None
    filter_has_shed_form: bool | None
    filter_has_secreted_form: bool | None
    secreted_rationale: str
    shed_rationale: str


def _contains_any(text: str, needles: tuple[str, ...]) -> bool:
    return any(needle in text for needle in needles)


_NEGATION_MARKERS = (
    "no ",
    "not ",
    "never ",
    "without ",
    "absence of",
    "lacks ",
    "lack of",
    "unmeasured",
)


def _has_positive_endogenous_biofluid(text: str) -> bool:
    """Return True if any non-negated clause cites endogenous biofluid detection."""
    for clause in text.replace(";", ".").split("."):
        c = clause.strip()
        if not c or _contains_any(c, _NEGATION_MARKERS):
            continue
        if _contains_any(c, _ENDOGENOUS_BIOFLUID_CUES):
            return True
    return False


def classify_contradiction(record: dict[str, Any]) -> str:
    """Classify a proteolytic-secreted vs. shed_form=False contradiction."""
    bc = (record.get("biological_context") or {}).get("subcellular_localization") or {}
    ct = (record.get("deterministic_features") or {}).get("canonical_topology") or {}
    fl = record.get("filters") or {}
    ar = record.get("accessibility_risks") or {}
    sf = ar.get("secreted_form") or {}
    sh = ar.get("shed_form") or {}

    primary_compartment = str(bc.get("primary_compartment") or "")
    tm_count = ct.get("tm_helix_count")
    surface_reason = str(fl.get("surface_call_reason") or "")
    sf_rat = str(sf.get("rationale") or "").lower()
    sh_rat = str(sh.get("rationale") or "").lower()
    combined = f"{sf_rat} {sh_rat}"

    if primary_compartment == "secreted" and (tm_count is None or tm_count == 0):
        return "constitutively_secreted"

    if _contains_any(sf_rat, _RECOMBINANT_CUES) and not _has_positive_endogenous_biofluid(
        sf_rat
    ):
        return "recombinant_reagent"

    if surface_reason == "gpi_anchored" or _contains_any(combined, _GPI_CUES):
        return "gpi_anchor_release"

    if _contains_any(sf_rat, _EV_CUES) and not any(
        w in sf_rat for w in ("cleav", "sheddase", "metalloprote", "adam10", "adam17")
    ):
        return "ev_microparticle"

    if (tm_count == 0 or primary_compartment == "secreted") and _contains_any(
        combined, _NO_MEMBRANE_ANCHOR_CUES
    ):
        return "non_membrane_soluble"

    return "endogenous_deferred_to_secreted"


def audit_record(record: dict[str, Any]) -> list[AuditFinding]:
    """Return all shed/secreted consistency findings for one SurfaceomeRecord."""
    gene = record.get("gene") or {}
    symbol = str(gene.get("hgnc_symbol") or record.get("gene_symbol") or "")
    uniprot = str(gene.get("uniprot_acc") or "")
    tier = str(record.get("deep_dive_tier") or "")
    bc = (record.get("biological_context") or {}).get("subcellular_localization") or {}
    ct = (record.get("deterministic_features") or {}).get("canonical_topology") or {}
    fl = record.get("filters") or {}
    ar = record.get("accessibility_risks") or {}
    sf = ar.get("secreted_form") or {}
    sh = ar.get("shed_form") or {}

    primary_compartment = str(bc.get("primary_compartment") or "")
    tm_count = ct.get("tm_helix_count")
    tm_int = int(tm_count) if isinstance(tm_count, (int, float)) else None
    surface_reason = str(fl.get("surface_call_reason") or "")
    sf_present = sf.get("present")
    sf_source = str(sf.get("source") or "")
    sf_severity = str(sf.get("severity") or "")
    sh_present = sh.get("present")
    f_shed = fl.get("has_shed_form")
    f_sec = fl.get("has_secreted_form")
    sf_rat = str(sf.get("rationale") or "")
    sh_rat = str(sh.get("rationale") or "")

    findings: list[AuditFinding] = []
    if (
        sf_present is True
        and sf_source in PROTEOLYTIC_SOURCES
        and sh_present is False
    ):
        bucket = classify_contradiction(record)
        findings.append(
            AuditFinding(
                gene_symbol=symbol,
                uniprot_acc=uniprot,
                deep_dive_tier=tier,
                primary_compartment=primary_compartment,
                tm_helix_count=tm_int,
                surface_call_reason=surface_reason,
                issue_type="proteolytic_secreted_without_shed_form",
                bucket=bucket,
                recommended_action=RECOMMENDED_ACTIONS[bucket],
                secreted_source=sf_source,
                secreted_severity=sf_severity,
                shed_present=sh_present,
                filter_has_shed_form=f_shed,
                filter_has_secreted_form=f_sec,
                secreted_rationale=sf_rat,
                shed_rationale=sh_rat,
            )
        )

    if (
        sh_present is True
        and surface_reason == "secreted_only"
        and (tm_int is None or tm_int == 0)
    ):
        findings.append(
            AuditFinding(
                gene_symbol=symbol,
                uniprot_acc=uniprot,
                deep_dive_tier=tier,
                primary_compartment=primary_compartment,
                tm_helix_count=tm_int,
                surface_call_reason=surface_reason,
                issue_type="shed_form_on_secreted_only",
                bucket="secreted_only_shed_false_positive",
                recommended_action=RECOMMENDED_ACTIONS["secreted_only_shed_false_positive"],
                secreted_source=sf_source,
                secreted_severity=sf_severity,
                shed_present=sh_present,
                filter_has_shed_form=f_shed,
                filter_has_secreted_form=f_sec,
                secreted_rationale=sf_rat,
                shed_rationale=sh_rat,
            )
        )

    if sh_present is True and not (sh.get("cited_evidence_ids") or []):
        findings.append(
            AuditFinding(
                gene_symbol=symbol,
                uniprot_acc=uniprot,
                deep_dive_tier=tier,
                primary_compartment=primary_compartment,
                tm_helix_count=tm_int,
                surface_call_reason=surface_reason,
                issue_type="shed_form_present_without_citations",
                bucket="uncited_shed_form",
                recommended_action=RECOMMENDED_ACTIONS["uncited_shed_form"],
                secreted_source=sf_source,
                secreted_severity=sf_severity,
                shed_present=sh_present,
                filter_has_shed_form=f_shed,
                filter_has_secreted_form=f_sec,
                secreted_rationale=sf_rat,
                shed_rationale=sh_rat,
            )
        )

    if isinstance(sh_present, bool) and isinstance(f_shed, bool) and sh_present != f_shed:
        findings.append(
            AuditFinding(
                gene_symbol=symbol,
                uniprot_acc=uniprot,
                deep_dive_tier=tier,
                primary_compartment=primary_compartment,
                tm_helix_count=tm_int,
                surface_call_reason=surface_reason,
                issue_type="filter_has_shed_form_mismatch",
                bucket="filter_sync_drift",
                recommended_action="Sync filters.has_shed_form to accessibility_risks.shed_form.present",
                secreted_source=sf_source,
                secreted_severity=sf_severity,
                shed_present=sh_present,
                filter_has_shed_form=f_shed,
                filter_has_secreted_form=f_sec,
                secreted_rationale=sf_rat,
                shed_rationale=sh_rat,
            )
        )

    if isinstance(sf_present, bool) and isinstance(f_sec, bool) and sf_present != f_sec:
        findings.append(
            AuditFinding(
                gene_symbol=symbol,
                uniprot_acc=uniprot,
                deep_dive_tier=tier,
                primary_compartment=primary_compartment,
                tm_helix_count=tm_int,
                surface_call_reason=surface_reason,
                issue_type="filter_has_secreted_form_mismatch",
                bucket="filter_sync_drift",
                recommended_action="Sync filters.has_secreted_form to accessibility_risks.secreted_form.present",
                secreted_source=sf_source,
                secreted_severity=sf_severity,
                shed_present=sh_present,
                filter_has_shed_form=f_shed,
                filter_has_secreted_form=f_sec,
                secreted_rationale=sf_rat,
                shed_rationale=sh_rat,
            )
        )

    return findings


def iter_tarball_records(tarball: Path) -> Iterator[dict[str, Any]]:
    """Yield SurfaceomeRecord dicts from a Zenodo deep-dive release tarball."""
    with tarfile.open(tarball, "r:gz") as tf:
        for member in tf:
            if not member.isfile():
                continue
            if not member.name.endswith(".json") or member.name.endswith(
                ".evidence.json"
            ):
                continue
            handle = tf.extractfile(member)
            if handle is None:
                continue
            payload = json.load(handle)
            if isinstance(payload, dict) and "accessibility_risks" in payload:
                yield payload


def iter_d1_records(chunk_size: int = 40, pause_s: float = 0.3) -> Iterator[dict[str, Any]]:
    """Read-only paged scan of public D1 surface_annotation records."""
    from accessible_surfaceome.cloud.d1_client import D1Client, D1Config
    from accessible_surfaceome.env import load_env

    load_env()
    with D1Client(D1Config.from_env_public()) as d1:
        rows = d1.query(
            "SELECT DISTINCT gene_symbol FROM surface_annotation ORDER BY gene_symbol;",
            [],
        )
        symbols = [str(r["gene_symbol"]) for r in rows]
        for start in range(0, len(symbols), chunk_size):
            batch = symbols[start : start + chunk_size]
            marks = ",".join("?" * len(batch))
            sql = (
                "SELECT sa1.gene_symbol, "
                "json_extract(sa1.annotation_json, '$.gene') AS gene_json, "
                "json_extract(sa1.annotation_json, '$.filters') AS filters_json, "
                "json_extract(sa1.annotation_json, '$.accessibility_risks') AS risks_json, "
                "json_extract(sa1.annotation_json, '$.biological_context.subcellular_localization') AS subcell_json, "
                "json_extract(sa1.annotation_json, '$.deterministic_features.canonical_topology.tm_helix_count') AS tm_count "
                "FROM surface_annotation sa1 "
                "WHERE sa1.gene_symbol IN (" + marks + ") "
                "AND sa1.schema_version = ("
                "  SELECT MAX(schema_version) FROM surface_annotation sa2 "
                "   WHERE sa2.gene_symbol = sa1.gene_symbol"
                ") "
                "AND COALESCE(sa1.prompt_corpus_version, '0.0.0') = ("
                "  SELECT MAX(COALESCE(prompt_corpus_version, '0.0.0')) "
                "    FROM surface_annotation sa3 "
                "   WHERE sa3.gene_symbol = sa1.gene_symbol "
                "     AND sa3.schema_version = sa1.schema_version"
                ");"
            )
            for row in d1.query(sql, batch):
                yield {
                    "gene_symbol": row["gene_symbol"],
                    "gene": json.loads(row["gene_json"]) if row.get("gene_json") else {},
                    "filters": json.loads(row["filters_json"]) if row.get("filters_json") else {},
                    "accessibility_risks": json.loads(row["risks_json"]) if row.get("risks_json") else {},
                    "biological_context": {
                        "subcellular_localization": (
                            json.loads(row["subcell_json"]) if row.get("subcell_json") else {}
                        )
                    },
                    "deterministic_features": {
                        "canonical_topology": {"tm_helix_count": row.get("tm_count")}
                    },
                }
            if pause_s > 0:
                time.sleep(pause_s)


def write_tsv(findings: list[AuditFinding], out_path: Path) -> None:
    out_path.parent.mkdir(parents=True, exist_ok=True)
    fieldnames = list(AuditFinding.__dataclass_fields__.keys())
    with out_path.open("w", encoding="utf-8", newline="") as fh:
        writer = csv.DictWriter(fh, fieldnames=fieldnames, delimiter="\t")
        writer.writeheader()
        for item in sorted(findings, key=lambda f: (f.bucket, f.deep_dive_tier, f.gene_symbol)):
            writer.writerow(asdict(item))


def summarize(n_records: int, findings: list[AuditFinding]) -> dict[str, Any]:
    by_issue = collections.Counter(f.issue_type for f in findings)
    by_bucket = collections.Counter(f.bucket for f in findings)
    by_bucket_tier: dict[str, dict[str, int]] = collections.defaultdict(
        lambda: collections.Counter()
    )
    for f in findings:
        by_bucket_tier[f.bucket][f.deep_dive_tier or "unknown"] += 1
    return {
        "n_records_scanned": n_records,
        "n_findings": len(findings),
        "by_issue_type": dict(sorted(by_issue.items())),
        "by_bucket": dict(sorted(by_bucket.items(), key=lambda kv: (-kv[1], kv[0]))),
        "by_bucket_and_tier": {
            bucket: dict(sorted(tiers.items()))
            for bucket, tiers in sorted(by_bucket_tier.items())
        },
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    src_group = parser.add_mutually_exclusive_group(required=True)
    src_group.add_argument(
        "--tarball",
        type=Path,
        help="Path to a Zenodo deep-dive release tarball (e.g. data/external/zenodo/deep_dives_1.4.0.tar.gz)",
    )
    src_group.add_argument(
        "--d1",
        action="store_true",
        help="Scan public D1 surface_annotation directly (read-only, chunked)",
    )
    parser.add_argument(
        "--out",
        type=Path,
        help="Optional path to write the full findings TSV",
    )
    parser.add_argument(
        "--summary-json",
        type=Path,
        help="Optional path to write summary counts JSON",
    )
    parser.add_argument(
        "--chunk-size",
        type=int,
        default=40,
        help="Genes per D1 query when using --d1 (default: 40)",
    )
    parser.add_argument(
        "--pause",
        type=float,
        default=0.3,
        help="Seconds between D1 chunk queries when using --d1 (default: 0.3)",
    )
    args = parser.parse_args(argv)

    records = (
        iter_tarball_records(args.tarball)
        if args.tarball is not None
        else iter_d1_records(chunk_size=args.chunk_size, pause_s=args.pause)
    )

    n_records = 0
    findings: list[AuditFinding] = []
    for rec in records:
        n_records += 1
        findings.extend(audit_record(rec))

    report = summarize(n_records, findings)
    print(f"Scanned {n_records} records -> {len(findings)} findings")
    for bucket, count in report["by_bucket"].items():
        tiers = report["by_bucket_and_tier"][bucket]
        tier_str = ", ".join(f"{k}={v}" for k, v in tiers.items())
        print(f"  {bucket:34s} {count:4d}  ({tier_str})")

    if args.out is not None:
        write_tsv(findings, args.out)
        print(f"Wrote findings TSV -> {args.out}")
    if args.summary_json is not None:
        args.summary_json.parent.mkdir(parents=True, exist_ok=True)
        args.summary_json.write_text(
            json.dumps(report, indent=2) + "\n", encoding="utf-8"
        )
        print(f"Wrote summary JSON -> {args.summary_json}")

    return 1 if findings else 0


if __name__ == "__main__":
    raise SystemExit(main())
