"""Surgical D1 backfill for legacy ``shed_form`` vs. proteolytic ``secreted_form`` contradictions.

Scans public D1 ``surface_annotation`` for records where
``accessibility_risks.secreted_form.present == True`` AND
``secreted_form.source in {"proteolytic", "both"}`` WHILE
``accessibility_risks.shed_form.present == False`` (the v1.4.0 contradiction
now forbidden on new records by ``AccessibilityRisks``).

For each affected gene, this script:

1. Loads the live D1 record (never a stale tarball snapshot).
2. Re-runs ONLY ``build_risks`` with the tightened ``risks_builder_system.md``
   prompt and ``AccessibilityRisks`` cross-block validator over the record's
   own frozen merged A1+A2 ``evidence`` ledger and ``deterministic_features``.
3. Patches ONLY ``accessibility_risks.shed_form``,
   ``accessibility_risks.secreted_form``, ``filters.has_shed_form``,
   ``filters.has_secreted_form``, ``executive_summary.headline_risks``
   (via ``scrub_headline_risks``), and version/timestamp stamps — leaving
   every other risk block, biological context, surface evidence, tier input,
   and deterministic feature untouched (zero collateral drift).
4. Validates the full ``SurfaceomeRecord`` end-to-end against Pydantic.
5. With ``--execute``, publishes via ``publish_record`` (enforcing publish
   guards, dropping stale schema versions, purging edge/KV caches, and
   archiving the revision to record history).

Dry-run by default; pass ``--execute`` to write to public D1.

Usage::

    uv run python scripts/cloud/backfill_shed_secreted_risks.py --genes ADAMTS1,CD70,TLR2
    uv run python scripts/cloud/backfill_shed_secreted_risks.py --execute --log /tmp/backfill.jsonl
"""

from __future__ import annotations

import argparse
import copy
import json
import logging
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from accessible_surfaceome._version_guard import PROMPT_CORPUS_VERSION
from accessible_surfaceome.agents._support.client import get_client
from accessible_surfaceome.agents._support.pricing import UsageRecord
from accessible_surfaceome.agents.surfaceome_v1._v1_filters import scrub_headline_risks
from accessible_surfaceome.agents.surfaceome_v2.builders.risks import build_risks
from accessible_surfaceome.agents.surfaceome_v2.secreted_form_postpass import (
    apply_secreted_form_post_pass,
)
from accessible_surfaceome.cloud.d1_client import D1Client, D1Config
from accessible_surfaceome.cloud.surface_annotation import publish_record
from accessible_surfaceome.env import load_env
from accessible_surfaceome.tools._shared.models import (
    AccessibilityRisks,
    AssayContext,
    DeterministicFeatures,
    EvidenceClaim,
    SurfaceomeRecord,
)
from accessible_surfaceome.tools._shared.models._validators import (
    _validate_secreted_form_corroboration,
)

logger = logging.getLogger("backfill_shed_secreted_risks")

PROTEOLYTIC_SOURCES = frozenset({"proteolytic", "both"})
CURRENT_SCHEMA_VERSION = str(SurfaceomeRecord.model_fields["schema_version"].default)
CHUNK = 40


def has_shed_secreted_contradiction(raw_record: dict[str, Any]) -> bool:
    """True iff the record violates the proteolytic secreted_form ↔ shed_form invariant."""
    ar = raw_record.get("accessibility_risks") or {}
    sf = ar.get("secreted_form") or {}
    sh = ar.get("shed_form") or {}
    return (
        sf.get("present") is True
        and sf.get("source") in PROTEOLYTIC_SOURCES
        and sh.get("present") is False
    )


def evidence_to_claims(evidence_rows: list[dict[str, Any]]) -> list[EvidenceClaim]:
    """Convert published ``Evidence`` dicts back into ``EvidenceClaim`` objects for ``build_risks``."""
    claims: list[EvidenceClaim] = []
    for ev in evidence_rows:
        spans = ev.get("spans") or []
        first = spans[0] if spans and isinstance(spans[0], dict) else {}
        src_raw = first.get("source")
        src: dict[str, Any] = src_raw if isinstance(src_raw, dict) else {}
        source_id = str(src.get("source_id") or "unanchored")
        quote = str(first.get("quote") or ev.get("claim") or "")[:600]
        section = first.get("section") or "other"
        fig_id = first.get("figure_or_table_id")
        assay_raw = ev.get("assay_context") or {"species": "unspecified"}
        assay = AssayContext.model_validate(assay_raw)
        claims.append(
            EvidenceClaim.model_validate(
                {
                    "evidence_id": ev["evidence_id"],
                    "claim": ev["claim"],
                    "claim_type": ev["claim_type"],
                    "direction": ev["direction"],
                    "evidence_type": ev["evidence_type"],
                    "evidence_tier": ev["evidence_tier"],
                    "confidence": ev["confidence"],
                    "assay_context": assay.model_dump(mode="json"),
                    "source_id": source_id,
                    "quote": quote,
                    "section": section,
                    "figure_or_table_id": fig_id,
                }
            )
        )
    return claims


def apply_risks_patch(
    raw_record: dict[str, Any],
    new_risks: AccessibilityRisks,
    *,
    now_iso: str | None = None,
) -> SurfaceomeRecord:
    """Patch only ``shed_form``, ``secreted_form``, synced filter bools, and ``headline_risks``.

    Preserves every other section (other 4 risk blocks, biology, surface
    evidence, deterministic features, evidence ledger, and all non-shed/secreted
    filters including ``n_papers_found``) verbatim, then validates the full
    ``SurfaceomeRecord``.
    """
    patched = copy.deepcopy(raw_record)
    ar = patched["accessibility_risks"]
    ar["shed_form"] = new_risks.shed_form.model_dump(mode="json")
    ar["secreted_form"] = new_risks.secreted_form.model_dump(mode="json")

    # Scrub unbacked shed/secreted headline risks BEFORE full record validation
    # so _validate_headline_risks_match_present_risks never rejects a legitimate
    # recombinant-reagent downgrade (secreted_form True -> False).
    es = patched["executive_summary"]
    headlines = list(es.get("headline_risks") or [])
    if not new_risks.shed_form.present:
        headlines = [h for h in headlines if h != "shed_form"]
    if not new_risks.secreted_form.present:
        headlines = [h for h in headlines if h != "secreted_form"]
    es["headline_risks"] = headlines

    filters = patched["filters"]
    filters["has_shed_form"] = bool(new_risks.shed_form.present)
    filters["has_secreted_form"] = bool(new_risks.secreted_form.present)

    patched["schema_version"] = CURRENT_SCHEMA_VERSION
    patched["prompt_corpus_version"] = PROMPT_CORPUS_VERSION
    patched["record_generated_at"] = now_iso or datetime.now(UTC).isoformat()

    record = SurfaceomeRecord.model_validate(patched)

    # Mirror orchestrator Step 5.68: if secreted_form dropped to False (e.g. a
    # recombinant construct was cleared) and D1 isoform topology shows a TM-less
    # splice isoform, apply the deterministic alternative_splicing floor ONLY
    # when the record passes _validate_secreted_form_corroboration.
    if not record.accessibility_risks.secreted_form.present:
        candidate_risks = copy.deepcopy(record.accessibility_risks)
        upgraded = apply_secreted_form_post_pass(
            accessibility_risks=candidate_risks,
            deterministic_features=record.deterministic_features,
        )
        if upgraded:
            try:
                _validate_secreted_form_corroboration(
                    candidate_risks.secreted_form,
                    record.biological_context.subcellular_localization,
                    record.surface_evidence.methods,
                )
                record = record.model_copy(
                    update={"accessibility_risks": candidate_risks}
                )
            except ValueError:
                pass

    cleaned_exec = scrub_headline_risks(
        record.executive_summary, record.accessibility_risks
    )
    updated_filters = record.filters.model_copy(
        update={
            "has_shed_form": record.accessibility_risks.shed_form.present,
            "has_secreted_form": record.accessibility_risks.secreted_form.present,
        }
    )
    final = record.model_copy(
        update={
            "executive_summary": cleaned_exec,
            "filters": updated_filters,
        }
    )
    # Final round-trip validation to prove every cross-block invariant holds.
    return SurfaceomeRecord.model_validate(final.model_dump(mode="json"))


def fetch_contradictory_rows(
    d1: D1Client,
    *,
    genes: list[str] | None = None,
    include_non_contradictory: bool = False,
    pause_s: float = 0.25,
) -> list[dict[str, Any]]:
    """Fetch full latest ``surface_annotation`` rows matching the contradiction.

    When ``include_non_contradictory=True`` (only permitted with explicit
    ``genes``), fetches all requested genes regardless of whether they carry
    the legacy proteolytic-vs-shed contradiction (e.g. targeted cleanup of
    ``shed_form`` false positives).
    """
    if include_non_contradictory and not genes:
        raise ValueError("include_non_contradictory requires an explicit genes list")
    if genes is not None:
        target_symbols = list(genes)
    else:
        rows = d1.query(
            "SELECT sa1.gene_symbol "
            "FROM surface_annotation sa1 "
            "WHERE sa1.schema_version = ("
            "  SELECT MAX(schema_version) FROM surface_annotation sa2 "
            "   WHERE sa2.gene_symbol = sa1.gene_symbol"
            ") "
            "AND COALESCE(sa1.prompt_corpus_version, '0.0.0') = ("
            "  SELECT MAX(COALESCE(prompt_corpus_version, '0.0.0')) "
            "    FROM surface_annotation sa3 "
            "   WHERE sa3.gene_symbol = sa1.gene_symbol "
            "     AND sa3.schema_version = sa1.schema_version"
            ") "
            "AND json_extract(sa1.annotation_json, '$.accessibility_risks.secreted_form.present') = 1 "
            "AND json_extract(sa1.annotation_json, '$.accessibility_risks.secreted_form.source') IN ('proteolytic', 'both') "
            "AND json_extract(sa1.annotation_json, '$.accessibility_risks.shed_form.present') = 0 "
            "ORDER BY sa1.gene_symbol;",
            [],
        )
        target_symbols = [str(r["gene_symbol"]) for r in rows]

    out: list[dict[str, Any]] = []
    for start in range(0, len(target_symbols), CHUNK):
        batch = target_symbols[start : start + CHUNK]
        marks = ",".join("?" * len(batch))
        rows = d1.query(
            "SELECT sa1.gene_symbol, sa1.schema_version, sa1.cohort_run_id, sa1.annotation_json "
            "FROM surface_annotation sa1 "
            f"WHERE sa1.gene_symbol IN ({marks}) "
            "AND sa1.schema_version = ("
            "  SELECT MAX(schema_version) FROM surface_annotation sa2 "
            "   WHERE sa2.gene_symbol = sa1.gene_symbol"
            ") "
            "AND COALESCE(sa1.prompt_corpus_version, '0.0.0') = ("
            "  SELECT MAX(COALESCE(prompt_corpus_version, '0.0.0')) "
            "    FROM surface_annotation sa3 "
            "   WHERE sa3.gene_symbol = sa1.gene_symbol "
            "     AND sa3.schema_version = sa1.schema_version"
            ") ORDER BY sa1.gene_symbol;",
            batch,
        )
        for r in rows:
            raw = json.loads(r["annotation_json"])
            if include_non_contradictory or has_shed_secreted_contradiction(raw):
                out.append(
                    {
                        "gene_symbol": r["gene_symbol"],
                        "schema_version": r["schema_version"],
                        "cohort_run_id": r.get("cohort_run_id"),
                        "raw": raw,
                    }
                )
        if pause_s > 0 and start + CHUNK < len(target_symbols):
            time.sleep(pause_s)
    return out


def _process_one(
    item: dict[str, Any],
    *,
    execute: bool,
) -> dict[str, Any]:
    sym = item["gene_symbol"]
    raw = item["raw"]
    cohort_run_id = item.get("cohort_run_id")

    old_sf = raw["accessibility_risks"]["secreted_form"]
    old_sh = raw["accessibility_risks"]["shed_form"]
    claims = evidence_to_claims(raw.get("evidence") or [])
    det_features = DeterministicFeatures.model_validate(raw["deterministic_features"])
    primary_compartment = (
        (raw.get("biological_context") or {})
        .get("subcellular_localization", {})
        .get("primary_compartment")
    )

    client = get_client()
    usage: list[UsageRecord] = []
    meta: dict[str, Any] = {}
    risks_context: dict[str, Any] = {
        "gene": sym,
        "deterministic_features": det_features,
    }
    if primary_compartment:
        risks_context["primary_compartment"] = primary_compartment
    new_risks = build_risks(
        claims,
        client=client,
        usage_sink=usage,
        context=risks_context,
        meta_sink=meta,
    )
    cost_usd = sum(u.cost_usd for u in usage)
    if new_risks is None:
        return {
            "gene_symbol": sym,
            "status": "failed_risks_builder",
            "cost_usd": round(cost_usd, 5),
            "error": meta.get("validation_error") or "build_risks returned None",
        }

    # Ensure literature-backed secreted_form.present=True satisfies corroboration;
    # if the model forgot to cite an id on a non-secretory protein, carry forward
    # valid cites from shed_form (when present) before final validation.
    if (
        new_risks.secreted_form.present
        and not new_risks.secreted_form.cited_evidence_ids
        and new_risks.shed_form.present
        and new_risks.shed_form.cited_evidence_ids
    ):
        new_risks = new_risks.model_copy(
            update={
                "secreted_form": new_risks.secreted_form.model_copy(
                    update={
                        "cited_evidence_ids": list(
                            new_risks.shed_form.cited_evidence_ids
                        )
                    }
                )
            }
        )

    try:
        updated = apply_risks_patch(raw, new_risks)
    except Exception as exc:  # noqa: BLE001
        return {
            "gene_symbol": sym,
            "status": "failed_validation",
            "cost_usd": round(cost_usd, 5),
            "error": str(exc),
        }

    new_sf = updated.accessibility_risks.secreted_form
    new_sh = updated.accessibility_risks.shed_form
    entry: dict[str, Any] = {
        "gene_symbol": sym,
        "status": "dry_run",
        "cost_usd": round(cost_usd, 5),
        "n_repairs": int(meta.get("n_repair_attempts", 0) or 0),
        "before": {
            "shed_present": old_sh.get("present"),
            "secreted_present": old_sf.get("present"),
            "secreted_source": old_sf.get("source"),
            "secreted_severity": old_sf.get("severity"),
        },
        "after": {
            "shed_present": new_sh.present,
            "shed_severity": new_sh.severity,
            "shed_sheddase": new_sh.sheddase_if_known,
            "secreted_present": new_sf.present,
            "secreted_source": new_sf.source,
            "secreted_severity": new_sf.severity,
            "shed_rationale": new_sh.rationale,
            "secreted_rationale": new_sf.rationale,
        },
    }
    if not execute:
        return entry

    pub = publish_record(
        updated,
        write_snapshot=False,
        push_to_d1=True,
        cohort_run_id=cohort_run_id,
    )
    entry["d1_written"] = pub.d1_written
    entry["skipped_reason"] = pub.skipped_reason
    entry["cache_purged"] = pub.cache_purged
    entry["archive_status"] = pub.archive_status
    entry["status"] = "published" if pub.d1_written else "skipped_publish"
    return entry


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--genes",
        help="Comma-separated gene symbols to scope to (default: all contradictory D1 rows)",
    )
    parser.add_argument(
        "--include-non-contradictory",
        action="store_true",
        help="With --genes, replay all requested genes even if they do not match the legacy contradiction filter",
    )
    parser.add_argument(
        "--execute",
        action="store_true",
        help="Publish validated records to public D1 (default: dry-run only)",
    )
    parser.add_argument(
        "--max-workers",
        type=int,
        default=4,
        help="Concurrent risks_builder workers (default: 4; keep <= 6 to respect D1/API limits)",
    )
    parser.add_argument(
        "--log",
        type=Path,
        help="Optional JSONL path to write per-gene before/after outcomes",
    )
    args = parser.parse_args(argv)

    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s — %(message)s",
    )
    load_env()

    requested = (
        [g.strip() for g in args.genes.split(",") if g.strip()]
        if args.genes
        else None
    )
    with D1Client(D1Config.from_env_public()) as d1:
        items = fetch_contradictory_rows(
            d1,
            genes=requested,
            include_non_contradictory=args.include_non_contradictory,
        )

    print(
        f"Found {len(items)} contradictory record(s) in public D1 "
        f"(mode={'EXECUTE' if args.execute else 'DRY-RUN'}, workers={args.max_workers})"
    )
    if not items:
        return 0

    results: list[dict[str, Any]] = []
    total_cost = 0.0
    if args.log is not None:
        args.log.parent.mkdir(parents=True, exist_ok=True)
        args.log.write_text("", encoding="utf-8")

    with ThreadPoolExecutor(max_workers=max(1, args.max_workers)) as pool:
        futures = {
            pool.submit(_process_one, item, execute=args.execute): item["gene_symbol"]
            for item in items
        }
        for idx, fut in enumerate(as_completed(futures), start=1):
            sym = futures[fut]
            try:
                res = fut.result()
            except Exception as exc:  # noqa: BLE001
                res = {
                    "gene_symbol": sym,
                    "status": "exception",
                    "cost_usd": 0.0,
                    "error": str(exc),
                }
            results.append(res)
            total_cost += float(res.get("cost_usd") or 0.0)
            after_raw = res.get("after")
            after: dict[str, Any] = after_raw if isinstance(after_raw, dict) else {}
            print(
                f"[{idx:3d}/{len(items)}] {sym:12s} {res['status']:16s} "
                f"shed={after.get('shed_present')} sec={after.get('secreted_present')} "
                f"src={after.get('secreted_source')} (${res.get('cost_usd', 0.0):.3f})"
            )
            if res["status"] not in ("dry_run", "published"):
                print(f"    ERROR/SKIP: {res.get('error') or res.get('skipped_reason')}")
            if args.log is not None:
                with args.log.open("a", encoding="utf-8") as fh:
                    fh.write(json.dumps(res) + "\n")

    n_ok = sum(1 for r in results if r["status"] in ("dry_run", "published"))
    n_fail = len(results) - n_ok
    print(
        f"\nDone: {n_ok}/{len(results)} ok, {n_fail} failed/skipped, "
        f"total_cost=${total_cost:.2f}"
    )
    return 1 if n_fail else 0


if __name__ == "__main__":
    raise SystemExit(main())
