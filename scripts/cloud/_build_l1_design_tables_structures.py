"""Contact, structure, and member-annotation builders for ``build_l1_design_tables.py``."""

from __future__ import annotations

import json
import sys
from pathlib import Path

_SCRIPT_DIR = str(Path(__file__).resolve().parent)
if _SCRIPT_DIR not in sys.path:
    sys.path.insert(0, _SCRIPT_DIR)

from _build_l1_design_tables_schema import (  # noqa: E402  # ty: ignore[import-not-found]
    IMPLEMENTED_BY,
    SP_CONCERNS,
    SP_STATUSES,
    STRUCT_COLS,
    TAGGED_R2_PREFIX,
    Resolver,
    _bool,
    _float,
    _int,
    _rows,
)


def _contacts(rows, R) -> list[dict]:
    out: dict[tuple, dict] = {}
    for r in rows:
        ms = [
            m
            for m in R.by_sha.get(r["sequence_sha256"], [])
            if m["gene_symbol"] == r["gene"]
        ]
        if not ms:
            R.dropped.setdefault("lit_contacts", []).append(
                f"{r['candidate_id']}: no member with that sequence"
            )
            continue
        ion, additive = _bool(r["ion_site"]), _bool(r["additive_only"])
        ev = r["evidence_types"] or ""
        if ion or additive:
            tier = "hidden"
        elif "structure" in ev or "mutagenesis" in ev:
            tier = "high"
        else:
            tier = "lower"
        source = (
            "literature_agent"
            if r["evidence_class"] == "predicted_literature"
            else "uniprot_binding"
        )
        for m in ms:
            key = (m["member_id"], _int(r["residue"]), source)
            out[key] = {
                "member_id": m["member_id"], "design_id": m["design_id"], "gene_symbol": m["gene_symbol"],
                "residue": _int(r["residue"]), "aa": r["aa"] or None,
                "canonical_residue": _int(r["canonical_residue"]), "source": source,
                "evidence_types": ev or None, "contact_classes": r["contact_classes"] or None,
                "confidence_tier": tier, "ion_site": int(ion), "additive_only": int(additive),
                "in_extracellular": int(_bool(r["in_extracellular"])),
                "topology_state": r["deeptmhmm_v1_state"] or None,
                "ligands": r["ligands"] or None, "pmids": r["pmids"] or None,
            }  # fmt: skip
    return list(out.values())


def _native_structures(rows, info, members_by_member_id):
    out = []
    for r in rows:
        m = members_by_member_id.get(r["candidate_id"])
        if m is None:
            continue  # pre-renumbering ids the duplicate guard removed
        if m["gene_symbol"] != r["gene_symbol"]:
            raise SystemExit(
                f"payload {r['candidate_id']}: gene {r['gene_symbol']} != {m['gene_symbol']}"
            )
        row = {c: None for c in STRUCT_COLS}
        key = r["r2_key"]
        row.update(
            structure_id=f"{m['design_id']}-native-{r['source']}-{r['release']}",
            member_id=m["member_id"], design_id=m["design_id"], gene_symbol=m["gene_symbol"],
            kind="native", source=r["source"], release=r["release"],
            r2_key=key or None, model_url=r["model_url"] or None,
            s3_uri=(
                "processed://sprint4/s4e9-orf-design-fg-panel/predicted-structures/colabfold/"
                + key.split("library-colabfold/", 1)[1]
                if key.startswith("library-colabfold/") else None
            ),
            proteoform_match=r["proteoform_match"], residue_offset=_int(r["residue_offset"]) or 0,
            ordered_length_aa=_int(r["ordered_length_aa"]), model_length_aa=_int(r["model_length_aa"]),
            is_chosen=_int(r["is_chosen"]) or 0, mean_plddt=_float(r["mean_plddt"]),
            note=r["note"] or None,
            decided_by="structure choice by the payload builder (rule)",
            implemented_by=f"{info.get('path')} @ {(info.get('commit') or '')[:8]}; loaded by {IMPLEMENTED_BY}",
            reason="native model the payload says this member should show",
        )  # fmt: skip
        out.append(row)
    return out


#: Columns a tagged-refold manifest must carry, with the aliases accepted for each.
TAGGED_REQUIRED = {
    "design_id": ("design_id",),
    "pdb": ("pdb", "pdb_file", "pdb_name", "filename", "file", "pdb_key"),
}
TAGGED_OPTIONAL = {
    "site_id": ("site_id",),
    "sequence_sha256": ("native_sha256", "sequence_sha256"),
    "insert_after_residue": ("insert_after_residue", "cassette_after_residue"),
    "mean_plddt": ("mean_plddt", "plddt"),
    "cassette_first": ("cassette_first_model_residue", "cassette_start", "tag_start"),
    "cassette_last": ("cassette_last_model_residue", "cassette_end", "tag_end"),
    "model_length_aa": ("model_length_aa", "length_aa", "protein_aa"),
    "verdict": ("verdict", "refold_verdict"),
    "note": ("note", "notes"),
}


def _pick(row: dict, names: tuple[str, ...]) -> str | None:
    for n in names:
        if n in row and row[n] != "":
            return row[n]
    return None


def _tagged_structures(
    spec: dict, raw: bytes, info: dict, R, sites_by_design
) -> list[dict]:
    rows = _rows(raw)
    if rows:
        missing = [
            k for k, al in TAGGED_REQUIRED.items() if not any(a in rows[0] for a in al)
        ]
        if missing:
            raise SystemExit(
                f"{spec}: tagged manifest lacks {missing}; has {list(rows[0])}"
            )
    date = spec["release"]
    prefix = spec.get("pdb_prefix") or spec.get("object", "").rsplit("/", 1)[0] + "/"
    out = []
    for r in rows:
        m = R.get(
            "tagged",
            _pick(r, TAGGED_REQUIRED["design_id"]),
            sha=_pick(r, TAGGED_OPTIONAL["sequence_sha256"]),
        )
        if not m:
            continue
        pdb = Path(_pick(r, TAGGED_REQUIRED["pdb"]) or "").name
        site_id = _pick(r, TAGGED_OPTIONAL["site_id"])
        res = _int(_pick(r, TAGGED_OPTIONAL["insert_after_residue"]))
        if site_id is None:
            cands = [s for s in sites_by_design.get(m["design_id"], [])
                     if s["is_primary"] and (res is None or s["insert_after_residue"] == res)]  # fmt: skip
            site_id = cands[0]["site_id"] if len(cands) == 1 else None
        row = {c: None for c in STRUCT_COLS}
        row.update(
            structure_id=f"{m['design_id']}-tagged-{site_id or res or 'site'}-{date}",
            member_id=m["member_id"], design_id=m["design_id"], gene_symbol=m["gene_symbol"],
            kind="tagged", site_id=site_id, source="colabfold_tagged", release=date,
            s3_uri=prefix.rstrip("/") + "/" + pdb, r2_key=f"{TAGGED_R2_PREFIX}/{date}/{pdb}",
            proteoform_match="tagged_construct", residue_offset=0,
            ordered_length_aa=m.get("ordered_length_aa"),
            model_length_aa=_int(_pick(r, TAGGED_OPTIONAL["model_length_aa"])), is_chosen=1,
            mean_plddt=_float(_pick(r, TAGGED_OPTIONAL["mean_plddt"])),
            cassette_first_model_residue=_int(_pick(r, TAGGED_OPTIONAL["cassette_first"])),
            cassette_last_model_residue=_int(_pick(r, TAGGED_OPTIONAL["cassette_last"])),
            refold_verdict=_pick(r, TAGGED_OPTIONAL["verdict"]), note=_pick(r, TAGGED_OPTIONAL["note"]),
            decided_by=spec["decided_by"], implemented_by=spec["implemented_by"], reason=spec.get("reason"),
        )  # fmt: skip
        out.append(row)
    return out


def _mature_sha(site: dict) -> str | None:
    """The mature tagged protein's sha256 a source recorded for a site (Igk constructs)."""
    try:
        return (json.loads(site.get("rationale_json") or "{}") or {}).get(
            "mature_sha256"
        )
    except TypeError, ValueError:
        return None


def _tagged_refold_v1(
    spec: dict,
    index_raw: bytes,
    metrics_raw: bytes,
    R,
    sites_by_design,
    manifest_raw: bytes | None = None,
    twin_sites: dict | None = None,
) -> list[dict]:
    """The tagged-refold run's own layout: ``structures.tsv`` (+ ``tagged_fold_metrics.tsv``).

    Two revisions of the index are accepted. The current one has ``kind`` (only
    ``tagged`` rows load; ``superseded``, ``control`` and ``native`` do not),
    ``design_id``, ``insert_after_native_residue`` and ``verdict``. The first one had
    ``tagged`` yes/no and an old member id. Either way a model resolves by design id
    + native sequence sha256, falling back to native sequence + gene when the row has
    no design id (loop rows), and never by member id. The folded site is the member's
    site at the insertion residue, when exactly one site sits there.
    """
    metrics = {r["fold_id"]: r for r in _rows(metrics_raw)} if metrics_raw else {}
    # The run's final per-construct verdicts (viewer manifest), keyed by the folded
    # protein's sha256; they override the index's verdict when present.
    final = {r["tagged_sha256"]: r for r in _rows(manifest_raw)} if manifest_raw else {}
    native_rows: list[dict] = []
    date = spec["release"]
    out = []
    for r in _rows(index_raw):
        if "kind" in r:
            if r["kind"] == "native":
                native_rows.append(r)
                continue
            if r["kind"] != "tagged":
                continue
        elif r.get("tagged") != "yes" or r.get("rung") in ("control", "sp_control"):
            continue
        gene = r.get("gene_symbol") or r.get("gene")
        twin = None
        if (
            r.get("design_id")
            and r["design_id"] not in R.by_design
            and r.get("tagged_sha256") in (twin_sites or {})
        ):
            # A design no longer in the library (e.g. a retired rescue arm) whose folded
            # protein IS a current member's built construct: link the fold to that member.
            twin = (twin_sites or {})[r["tagged_sha256"]]
            ms = [R.by_design[twin["design_id"]]]
        elif r.get("design_id"):
            m = R.get("tagged", r["design_id"], sha=r["native_sha256"], gene=gene)
            ms = [m] if m else []
        else:
            ms = [
                m
                for m in R.by_sha.get(r["native_sha256"], [])
                if m["gene_symbol"] == gene
            ]
            if not ms:
                R.dropped.setdefault("tagged", []).append(
                    f"{r['fold_id']}: no member with that native sequence"
                )
        met = metrics.get(r["fold_id"], {})
        res = _int(
            r.get("insert_after_native_residue") or met.get("insert_after_residue")
        )
        fin = final.get(r.get("tagged_sha256") or "", {})
        verdict = fin.get("verdict") or r.get("verdict") or met.get("verdict") or None
        plddt = r.get("mean_plddt") or met.get("mean_plddt")
        pdb = r["pdb_key"].rsplit("/", 1)[-1]
        for m in ms:
            mine = sites_by_design.get(m["design_id"], [])
            # The folded protein's sha256 names the construct exactly; the residue is the fallback.
            cands = [
                s
                for s in mine
                if r.get("tagged_sha256")
                and r["tagged_sha256"] in (s["tagged_protein_sha256"], _mature_sha(s))
            ]
            if twin:
                cands = [twin]
            if not cands:
                cands = [
                    s
                    for s in mine
                    if res is not None and s["insert_after_residue"] == res
                ]
            site = cands[0] if len(cands) == 1 else None
            site_id = site["site_id"] if site else None
            cf = _int(r.get("cassette_start_1based"))
            cl = _int(r.get("cassette_end_1based"))
            model_len = _int(
                met.get("tagged_aa") or r.get("tagged_aa") or fin.get("tagged_aa")
            )
            if (
                model_len is None
                and m.get("ordered_length_aa") is not None
                and cf is not None
                and cl is not None
                and cl >= cf
                and res is not None
                and cf == res + 1
                and (site is None or not site.get("leader"))
            ):
                # Pure cassette insertion into the intact native sequence (e.g. audit
                # refolds appended to tag_refold_structures.tsv without a metrics row).
                model_len = int(m["ordered_length_aa"]) + (cl - cf + 1)
            row = {c: None for c in STRUCT_COLS}
            row.update(
                structure_id=f"{m['design_id']}-tagged-{r['fold_id']}-{date}",
                member_id=m["member_id"], design_id=m["design_id"], gene_symbol=m["gene_symbol"],
                kind="tagged", site_id=site_id, source="colabfold_tagged", release=date,
                s3_uri=r["pdb_key"], r2_key=f"{TAGGED_R2_PREFIX}/{date}/{pdb}",
                proteoform_match="tagged_construct", residue_offset=0,
                ordered_length_aa=m.get("ordered_length_aa"), model_length_aa=model_len,
                is_chosen=1, mean_plddt=_float(plddt),
                cassette_first_model_residue=cf,
                cassette_last_model_residue=cl,
                refold_verdict=verdict,
                note="; ".join(x for x in (
                    f"fold of retired rescue twin {r['design_id']}, same mature protein" if twin else "",
                    f"rung {r['rung']}",
                    f"insert after {res}" if res is not None else "",
                    f"folded-core lDDT {met['lddt_confident']}" if met.get("lddt_confident") else "",
                    f"folded-core TM {met['tm_confident']}" if met.get("tm_confident") else "",
                    (
                        f"TM to native {met['tm_native']}"
                        if met.get("tm_native") and not (met.get("lddt_confident") or met.get("tm_confident"))
                        else ""
                    ),
                    f"site lDDT {met['lddt_site']}" if met.get("lddt_site") else "",
                    f"SP {met['sp_state']}" if met.get("sp_state") else "",
                    f"SpyTag003 RSA {fin['spytag003_rsa']}" if fin.get("spytag003_rsa") else "",
                    f"ALFA RSA {fin['alfa_rsa']}" if fin.get("alfa_rsa") else "",
                    fin.get("verdict_reasons") or met.get("verdict_reasons") or "",
                ) if x),
                decided_by=spec["decided_by"], implemented_by=r.get("implemented_by") or spec["implemented_by"],
                reason=spec.get("reason") or r.get("settings"),
            )  # fmt: skip
            out.append(row)
    # Native-only folds: the run folded members that had no native model of their own
    # protein. Loaded as the member's native model only when the payload gave it none.
    for r in native_rows:
        gene = r.get("gene_symbol") or r.get("gene")
        m = (
            R.get(
                "tagged_native", r.get("design_id"), sha=r["native_sha256"], gene=gene
            )
            if r.get("design_id")
            else None
        )
        if not m or m["design_id"] in (spec.get("_has_native") or set()):
            continue
        pdb = r["pdb_key"].rsplit("/", 1)[-1]
        row = {c: None for c in STRUCT_COLS}
        row.update(
            structure_id=f"{m['design_id']}-native-refold-{r['fold_id']}-{date}",
            member_id=m["member_id"], design_id=m["design_id"], gene_symbol=m["gene_symbol"],
            kind="native", source="colabfold", release=date, s3_uri=r["pdb_key"],
            r2_key=f"{TAGGED_R2_PREFIX}/{date}/{pdb}", proteoform_match="ours_by_construction",
            residue_offset=0, ordered_length_aa=m.get("ordered_length_aa"),
            model_length_aa=m.get("ordered_length_aa"), is_chosen=1, mean_plddt=_float(r.get("mean_plddt")),
            note="native fold from the tagged-refold run (no payload model of this protein)",
            decided_by=spec["decided_by"], implemented_by=r.get("implemented_by") or spec["implemented_by"],
            reason=spec.get("reason") or r.get("settings"),
        )  # fmt: skip
        out.append(row)
    return out


def _annotations(rows: list[dict], R: Resolver) -> list[dict]:
    """Member annotations (SP status, UniProt comparison), joined on design id + sha.

    A row whose sha no longer matches the member is dropped as stale, like every other
    source. Values are checked, not trusted: an unknown sp_status or a diff that is not
    a JSON list raises, so a malformed export cannot reach the public API.
    """
    out = []
    for r in rows:
        m = R.get(
            "member_annotations",
            r.get("design_id"),
            sha=r.get("sequence_sha256") or None,
        )
        if not m:
            continue
        sp = (r.get("sp_status") or "").strip() or None
        if sp is not None and sp not in SP_STATUSES:
            raise SystemExit(
                f"member_annotations {r.get('design_id')}: unknown sp_status {sp!r}"
            )
        concern = (r.get("sp_concern") or "").strip() or None
        if concern is not None and concern not in SP_CONCERNS:
            raise SystemExit(
                f"member_annotations {r.get('design_id')}: unknown sp_concern {concern!r}"
            )
        metrics = (r.get("sp_metrics_json") or "").strip() or None
        if metrics is not None:
            parsed_m = json.loads(metrics)
            if not isinstance(parsed_m, dict):
                raise SystemExit(
                    f"member_annotations {r.get('design_id')}: sp_metrics_json is not a JSON object"
                )
            metrics = json.dumps(parsed_m, sort_keys=True, separators=(",", ":"))
        diff = (r.get("uniprot_diff_json") or "").strip() or None
        if diff is not None:
            parsed = json.loads(diff)
            if not isinstance(parsed, list):
                raise SystemExit(
                    f"member_annotations {r.get('design_id')}: uniprot_diff_json is not a list"
                )
            diff = json.dumps(parsed, sort_keys=True, separators=(",", ":"))
        match = (r.get("matches_uniprot_canonical") or "").strip()
        if match not in ("", "0", "1"):
            raise SystemExit(
                f"member_annotations {r.get('design_id')}: matches_uniprot_canonical must be 0/1"
            )
        out.append({
            "member_id": m["member_id"], "design_id": m["design_id"], "gene_symbol": m["gene_symbol"],
            "sp_status": sp, "native_sp_last_residue": _int(r.get("native_sp_last_residue") or ""),
            "sp_evidence": (r.get("sp_evidence") or "").strip() or None,
            "sp_concern": concern, "sp_metrics_json": metrics,
            "uniprot_canonical_acc": (r.get("uniprot_canonical_acc") or "").strip() or None,
            "uniprot_canonical_length": _int(r.get("uniprot_canonical_length") or ""),
            "matches_uniprot_canonical": int(match) if match else None,
            "uniprot_diff_json": diff,
        })  # fmt: skip
    return sorted(out, key=lambda a: a["member_id"])
