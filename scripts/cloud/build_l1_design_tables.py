#!/usr/bin/env python
"""Build the L1 design overlay (tag sites, folded models, contact sites) for public D1.

Requested by Becca Carlson, 2026-11-11 ("update the viewer with suggested tag sites as
well as with folded versions") and 2026-11-12 (the L1 review page: refreshed sites,
the rationale for each pick, and the contact sites the agents found).

Three steps, each re-runnable:

    # 1. normalize the pinned design tables (+ any tagged-refold manifests)
    uv run python scripts/cloud/build_l1_design_tables.py build \\
        --pins PINS.json --data-dir DIR --analysis-repo ~/git/deliverome-analysis [--refresh-pins]

    # 2. write the INSERT-only SQL for that load (content-addressed load_version)
    uv run python scripts/cloud/build_l1_design_tables.py sql --data-dir DIR --out load.sql \\
        [--redact-internal]

    # 3. apply: locally, or (after review) to production
    npx --yes wrangler d1 execute surfaceome_public --local  --file cloudflare/migrations/l1_design_v1.sql
    npx --yes wrangler d1 execute surfaceome_public --local  --file load.sql

The pins file and the built tables are NOT kept in this repository. They come from the
private design repository, and this repository is public. ``--pins`` names the file and
``--data-dir`` where the normalized TSVs and ``manifest.json`` go.

A pin is either ``{"commit", "path"}`` (read with ``git show`` from a local clone of
the design repository) or ``{"object": "processed://..."}`` (read from S3, read-only).
Every input's sha256 is recorded in the manifest. Nothing here talks to Cloudflare.

**Join key.** Member ids are still being renumbered, so no source is joined on member
id. Each row is resolved through its design id; when the source carries the ordered
protein's sha256 it must match the member's, or the row is dropped as stale and
counted in the manifest.

**Status** (the source's own value stays verbatim in ``decision`` / ``status_detail``):

* ``built``: the rung's builder emitted a tagged construct for this pick.
* ``decided_not_built``: the pick is decided (by Becca, or by a session she delegated
  to on 2026-11-12) but no construct is built yet.
* ``no_tag``: the member gets no tag on this rung (the reason says why, e.g. routed
  to another rung).
* ``pending``: the source table predates the 2026-11-12 delegation and still marks the
  pick as held or awaiting approval.
* ``alternative``: a ranked runner-up that is not the current pick (ranker or
  agent-proposer), shown so a reviewer can compare. Only ranks 2-3, and only at least
  10 aa from every pick the member carries -- see ``_keep_alternatives``.

``--redact-internal`` replaces the provenance columns (source PR / commit / path,
decided_by, implemented_by, reason, rejected_alternative, rationale) with a placeholder.
Whether to use it on the public API is a deploy-time decision.
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import io
import json
import sys
from datetime import UTC, datetime
from pathlib import Path

_SCRIPT_DIR = str(Path(__file__).resolve().parent)
if _SCRIPT_DIR not in sys.path:
    sys.path.insert(0, _SCRIPT_DIR)

from _build_l1_design_tables_internal import (  # noqa: E402  # ty: ignore[import-not-found]
    ARM_ROLE_RANK,  # noqa: F401
    INTERNAL_DECISION_STATUS,  # noqa: F401
    LOOP_KEEP,  # noqa: F401
    _agent_picks,
    _built_loop_arms,
    _internal,
    _loop_evidence,  # noqa: F401
    _ranker_scores,  # noqa: F401
)
from _build_l1_design_tables_schema import (  # noqa: E402  # ty: ignore[import-not-found]
    ALT_MAX_RANK,
    ALT_MIN_RANK,
    ALT_MIN_SEPARATION_AA,
    ANNOT_COLS,  # noqa: F401
    CHANNEL_PREFIXES,  # noqa: F401
    CONTACT_COLS,  # noqa: F401
    GPCR_PREFIXES,  # noqa: F401
    IGK_LEADER_AA,  # noqa: F401
    IMPLEMENTED_BY,
    INT_COLS,  # noqa: F401
    MAX_STATEMENT_BYTES,  # noqa: F401
    MEMBER_COLS,  # noqa: F401
    OPTIONAL_TABLES,
    REDACT_DROP,  # noqa: F401
    REDACT_FILL,  # noqa: F401
    REDACT_NESTED,  # noqa: F401
    REDACTED,  # noqa: F401
    REPO,  # noqa: F401
    RULE_DECIDER,  # noqa: F401
    SITE_COLS,  # noqa: F401
    SNORKEL_PLACEMENT,
    SP_CONCERNS,  # noqa: F401
    SP_STATUSES,  # noqa: F401
    STATUSES,  # noqa: F401
    STRUCT_COLS,  # noqa: F401
    TABLES,
    TAGGED_R2_PREFIX,  # noqa: F401
    TRANSPORTER_PREFIXES,  # noqa: F401
    Resolver,
    _bool,  # noqa: F401
    _count,
    _diff,  # noqa: F401
    _float,  # noqa: F401
    _int,
    _membrane_class,
    _pr_state,  # noqa: F401
    _read,
    _refresh_pins,
    _rows,
)
from _build_l1_design_tables_sites import (  # noqa: E402  # ty: ignore[import-not-found]
    _cterm,
    _cterm_decisions,
    _keep_alternatives,
    _multipass,
    _nterm_decisions,
    _nterm_sp,
    _site,  # noqa: F401
    _type3,
)
from _build_l1_design_tables_sql import (  # noqa: E402  # ty: ignore[import-not-found]
    _lit,  # noqa: F401
    _public_inputs,  # noqa: F401
    _redact,  # noqa: F401
    _typed,  # noqa: F401
    sql,
)
from _build_l1_design_tables_structures import (  # noqa: E402  # ty: ignore[import-not-found]
    TAGGED_OPTIONAL,  # noqa: F401
    TAGGED_REQUIRED,  # noqa: F401
    _annotations,
    _contacts,
    _mature_sha,
    _native_structures,
    _pick,  # noqa: F401
    _tagged_refold_v1,
    _tagged_structures,
)


def _order_check(order_rows, sites) -> dict:
    """Reconcile the built primary sites against the per-insert order of record.

    ``l1_insert_numbering.tsv`` is one row per ordered insert (``insert_id`` and the
    ``arm_id`` it belongs to), so a load that shows a member's arms must carry one
    built primary site per row of it. Any gap either way is *reported*, not repaired:
    the overlay is a view of the order, and a silent mismatch is how a reviewer ends
    up reading a library nobody ordered. Counted per design id -- member ids are
    retired as a join key.
    """
    if not order_rows:
        return {}
    want: dict[str, int] = {}
    for r in order_rows:
        want[r["design_id"]] = want.get(r["design_id"], 0) + 1
    got: dict[str, int] = {}
    arm_ids = {r["arm_id"] for r in order_rows if r.get("arm_id")}
    site_ids = set()
    for s in sites:
        if s["is_primary"] and s["status"] == "built":
            got[s["design_id"]] = got.get(s["design_id"], 0) + 1
            site_ids.add(s["site_id"])
    off = sorted(d for d in set(want) | set(got) if want.get(d, 0) != got.get(d, 0))
    return {
        "n_inserts": len(order_rows),
        "n_built_primary_sites": sum(got.values()),
        "members_with_the_ordered_arm_count": sum(
            1 for d in want if want[d] == got.get(d, 0)
        ),
        "members_with_a_different_count": {
            "n": len(off),
            "examples": [
                f"{d}: ordered {want.get(d, 0)}, loaded {got.get(d, 0)}"
                for d in off[:20]
            ],
        },
        "arms_per_member_ordered": _count([{"n": n} for n in want.values()], "n"),
        "arms_per_member_loaded": _count([{"n": n} for n in got.values()], "n"),
        # Informative only: the rungs whose source carries an arm id use it as the
        # site id, so the overlap names the arms a reviewer can trace to a plate well.
        "site_ids_equal_to_an_arm_id": len(arm_ids & site_ids),
    }


def build(args) -> int:
    pins_path = Path(args.pins).expanduser()
    out_dir = Path(args.data_dir).expanduser()
    pins = json.loads(pins_path.read_text())
    repo = Path(args.analysis_repo).expanduser()
    if args.refresh_pins:
        _refresh_pins(pins, repo)
        pins_path.write_text(json.dumps(pins, indent=2) + "\n")
    base = pins["base_dir"]
    raw, inputs = {}, {}
    for name, src in pins["sources"].items():
        raw[name], inputs[name] = _read(src, repo, base)
    T = {name: _rows(b) for name, b in raw.items()}

    renum = {r["candidate_id"]: r["design_id"] for r in T["renumbering"]}
    gpcr = {r["design_id"] for r in T["multipass"] if r.get("gpcr") == "1"}
    members: dict[str, dict] = {}
    for r in T["tag_paths"]:
        if r["library"] != "l1":
            continue
        m = {
            "member_id": r["candidate_id"], "design_id": renum.get(r["candidate_id"]),
            "gene_symbol": r["gene_symbol"], "species": r["species"],
            "candidate_set": r["candidate_set"], "rung": r["placement"], "n_tm": _int(r["n_tm"]),
            "ordered_length_aa": _int(r["length_aa"]), "sequence_sha256": r["sequence_sha256"] or None,
            "topology_version": r["topology_version"] or None,
        }  # fmt: skip
        m["membrane_class"] = _membrane_class(m, gpcr)
        members[m["member_id"]] = m
    R = Resolver(members)
    payload_acc = {
        r["candidate_id"]: r.get("uniprot_acc") or None
        for r in T["structure_payload"]
        if r.get("is_chosen") == "1"
    }
    for m in members.values():
        m["proteoform_json"] = None
        m["uniprot_acc"] = payload_acc.get(m["member_id"])
    for r in T.get("proteoform_decisions", []):
        m = R.get("proteoform_decisions", r["design_id"], gene=r["gene_symbol"])
        if m:
            keep = ("decision", "target", "status", "flags", "flag_class", "reason", "alternative_rejected",
                    "decided_by", "implemented_by")  # fmt: skip
            m["proteoform_json"] = json.dumps(
                {k: r.get(k) for k in keep if r.get(k)}, sort_keys=True
            )

    lane = {r["design_id"]: r for r in T["multipass_lane_check"]}
    loops: dict[str, list[dict]] = {}
    for r in T["loop_evidence"]:
        loops.setdefault(r["candidate_id"], []).append(r)
    canonical_sha: dict[str, str] = {}
    for r in T["lit_contacts"]:
        for m in R.by_sha.get(r["sequence_sha256"], []):
            canonical_sha[m["design_id"]] = r["canonical_sequence_sha256"]

    sites: list[dict] = []
    sites += _cterm(
        T["cterm"], inputs["cterm"], R, _cterm_decisions(T.get("cterm_decisions", []))
    )
    snorkel_built = {
        r["design_id"]: r
        for r in T["cterm"]
        if r["placement"].startswith(SNORKEL_PLACEMENT)
    }
    if (
        "nterm_decisions" in T
    ):  # the delegated decisions supersede the reviewer-package picks
        sites += _nterm_decisions(T["nterm_decisions"], inputs["nterm_decisions"], R)
    else:
        sites += _nterm_sp(T["nterm_sp"], inputs["nterm_sp"], R)
    type3_proteins = {}
    for r in T.get("type3_proteins", []):
        seq = r.get("precursor") or ""
        if seq and hashlib.sha256(seq.encode()).hexdigest() == r.get(
            "precursor_sha256"
        ):
            type3_proteins[r["precursor_sha256"]] = (
                seq  # only a sequence whose hash checks out
            )
    sites += _type3(T["type3"], inputs["type3"], R, type3_proteins)
    sites += _multipass(T["multipass"], inputs["multipass"], R, lane)
    snorkels = {r["design_id"]: r for r in T.get("snorkel_designs", [])}
    sites += _internal(T["internal_constructs"], T["internal_decisions"], T["internal_proposed"],
                       inputs["internal_constructs"], inputs["internal_decisions"],
                       inputs["internal_proposed"], R, loops, snorkels, snorkel_built)  # fmt: skip
    sites += _built_loop_arms(T["internal_gate"], inputs["internal_gate"], R)
    agent, agent_skipped = _agent_picks(
        T["agent_picks"], inputs["agent_picks"], R.by_design, canonical_sha
    )
    sites += agent
    for s in sites:  # member-level columns always come from the resolved member
        m = s.pop("m")
        s.update(member_id=m["member_id"], design_id=m["design_id"], gene_symbol=m["gene_symbol"],
                 species=m["species"], candidate_set=m["candidate_set"])  # fmt: skip

    problems, seen = [], set()
    for s in sites:
        m = members[s["member_id"]]
        if s["site_id"] in seen:
            problems.append(f"duplicate site_id {s['site_id']}")
        seen.add(s["site_id"])
        r = s["insert_after_residue"]
        if (
            r is not None
            and m["ordered_length_aa"] is not None
            and not 0 <= r <= m["ordered_length_aa"]
        ):
            problems.append(
                f"{s['site_id']}: residue {r} outside 0..{m['ordered_length_aa']}"
            )
    if problems:
        print("\n".join(problems[:40]), file=sys.stderr)
        raise SystemExit(f"{len(problems)} integrity problem(s); nothing written")

    structures = _native_structures(
        T["structure_payload"], inputs["structure_payload"], members
    )
    by_design: dict[str, list[dict]] = {}
    for s in sites:
        by_design.setdefault(s["design_id"], []).append(s)
    tagged_inputs = []
    has_native = {
        st["design_id"]
        for st in structures
        if st["kind"] == "native" and st["is_chosen"]
    }
    for spec in pins.get("tagged_structures", []):
        traw, tinfo = _read(spec, repo, base)
        if spec.get("format") == "l1_tag_refold_v1":
            spec = {**spec, "_has_native": has_native}
            msrc = (
                {"object": spec["metrics"]}
                if "metrics" in spec
                else {"commit": spec["commit"], "path": spec["metrics_path"]}
            )
            mraw, minfo = _read(msrc, repo, base)
            tinfo["metrics_sha256"] = minfo["sha256"]
            fraw = None
            if spec.get("manifest_path"):
                fraw, finfo = _read(
                    {"commit": spec["commit"], "path": spec["manifest_path"]},
                    repo,
                    base,
                )
                tinfo["manifest_sha256"] = finfo["sha256"]
            # Built primary picks by tagged and mature sha256: lets a fold of a retired
            # design attach to the current member that builds the same protein.
            twin_sites = {}
            for site in sites:
                if site["is_primary"] and site["status"] == "built":
                    for h in (site["tagged_protein_sha256"], _mature_sha(site)):
                        if h:
                            twin_sites[h] = site
            rows = _tagged_refold_v1(spec, traw, mraw, R, by_design, fraw, twin_sites)
        else:
            rows = _tagged_structures(spec, traw, tinfo, R, by_design)
        structures += rows
        tagged_inputs.append({**tinfo, "release": spec["release"], "n": len(rows)})
    inputs["tagged_structures"] = tagged_inputs
    contacts = _contacts(T["lit_contacts"], R)

    annotations = _annotations(T.get("member_annotations", []), R)
    members_rows = sorted(members.values(), key=lambda r: r["member_id"])
    sites, alts_dropped = _keep_alternatives(sites)
    sites.sort(key=lambda r: (r["member_id"], -r["is_primary"], r["site_id"]))
    structures.sort(key=lambda r: (r["member_id"], r["structure_id"]))
    contacts.sort(key=lambda r: (r["member_id"], r["residue"], r["source"]))

    out_dir.mkdir(parents=True, exist_ok=True)
    digest = hashlib.sha256()
    tables = {
        "members": members_rows,
        "sites": sites,
        "structures": structures,
        "contacts": contacts,
        "annotations": annotations,
    }
    for name, rows in tables.items():
        cols = TABLES[name][1]
        if name in OPTIONAL_TABLES and not rows:
            (out_dir / f"l1_design_{name}.tsv").unlink(missing_ok=True)
            continue
        buf = io.StringIO()
        w = csv.DictWriter(
            buf, cols, delimiter="\t", lineterminator="\n", extrasaction="raise"
        )
        w.writeheader()
        for r in rows:
            w.writerow({c: "" if r[c] is None else r[c] for c in cols})
        text = buf.getvalue()
        (out_dir / f"l1_design_{name}.tsv").write_text(text)
        digest.update(text.encode())
    content = digest.hexdigest()

    with_site = {s["member_id"] for s in sites if s["is_primary"]}
    counts = {
        "members": len(members_rows), "sites": len(sites), "structures": len(structures),
        "contacts": len(contacts), "annotations": len(annotations),
        "sites_by_rung_status": _count(sites, "rung", "status"),
        "sites_by_source": _count(sites, "site_source", "is_primary"),
        "alternatives_rule": {
            "ranks": [ALT_MIN_RANK, ALT_MAX_RANK],
            "min_separation_aa": ALT_MIN_SEPARATION_AA,
            "dropped": alts_dropped,
        },
        "order_of_record": _order_check(T.get("insert_numbering") or [], sites),
        "members_by_class": _count(members_rows, "membrane_class"),
        "members_without_primary_site": sorted(set(members) - with_site),
        "structures_by_kind_source": _count(structures, "kind", "source"),
        "contacts_by_source_tier": _count(contacts, "source", "confidence_tier"),
        "dropped_rows": {k: {"n": len(v), "examples": v[:15]} for k, v in R.dropped.items()},
        "agent_picks_without_identical_member": agent_skipped,
    }  # fmt: skip
    manifest = {
        "load_version": f"l1d-{content[:16]}",
        "content_sha256": content,
        "built_at": datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "inputs": inputs,
        "counts": counts,
        "implemented_by": IMPLEMENTED_BY,
    }
    (out_dir / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n")
    brief = {
        k: v
        for k, v in counts.items()
        if k not in ("members_without_primary_site", "dropped_rows")
    }
    print(json.dumps(brief, indent=2))
    print("dropped:", {k: v["n"] for k, v in counts["dropped_rows"].items()})
    print(
        f"members without a primary site: {len(counts['members_without_primary_site'])}"
    )
    print(f"load_version {manifest['load_version']}")
    return 0


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    sub = ap.add_subparsers(dest="cmd", required=True)
    b = sub.add_parser("build", help="normalize pinned inputs into --data-dir")
    b.add_argument(
        "--pins", required=True, help="pinned-inputs JSON (kept outside this repo)"
    )
    b.add_argument(
        "--data-dir", required=True, help="where the normalized TSVs + manifest.json go"
    )
    b.add_argument("--analysis-repo", default="~/git/deliverome-analysis")
    b.add_argument(
        "--refresh-pins",
        action="store_true",
        help="move PR pins to their current heads (gh)",
    )
    b.set_defaults(func=build)
    s = sub.add_parser("sql", help="write the INSERT-only SQL for the built load")
    s.add_argument("--data-dir", required=True, help="the --data-dir a `build` wrote")
    s.add_argument("--out", required=True)
    s.add_argument("--rows-per-statement", type=int, default=200)
    s.add_argument("--note", default=None)
    s.add_argument("--redact-internal", action="store_true",
                   help="withhold source PR/commit/path, decided_by, implemented_by, reason, rationale")  # fmt: skip
    s.set_defaults(func=sql)
    args = ap.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
