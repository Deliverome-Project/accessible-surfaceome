"""INSERT-only SQL emission and redaction helpers for ``build_l1_design_tables.py``."""

from __future__ import annotations

import csv
import hashlib
import io
import json
import subprocess
import sys
from pathlib import Path

_SCRIPT_DIR = str(Path(__file__).resolve().parent)
if _SCRIPT_DIR not in sys.path:
    sys.path.insert(0, _SCRIPT_DIR)

from _build_l1_design_tables_schema import (  # noqa: E402  # ty: ignore[import-not-found]
    INT_COLS,
    MAX_STATEMENT_BYTES,
    OPTIONAL_TABLES,
    REDACT_DROP,
    REDACT_FILL,
    REDACT_NESTED,
    REDACTED,
    REPO,
    TABLES,
)


def _lit(v) -> str:
    if v is None or v == "":
        return "NULL"
    if isinstance(v, (int, float)):
        return repr(v)
    return "'" + str(v).replace("'", "''") + "'"


def _typed(col: str, v: str):
    if v == "":
        return None
    if col in INT_COLS:
        return int(v)
    if col == "mean_plddt":
        return float(v)
    return v


def _redact(col: str, value: str) -> str:
    if col in REDACT_DROP:
        return ""
    if col in REDACT_FILL:
        return REDACTED
    if col in REDACT_NESTED and value:
        # A column holding the source's own record as nested JSON: the same rule has
        # to reach inside it, or the provenance the flat columns withhold is published
        # one level down. (proteoform_json carried a design-repo PR and session name.)
        try:
            doc = json.loads(value)
        except ValueError:
            return value
        if not isinstance(doc, dict):
            return value
        clean = {
            k: (REDACTED if k in REDACT_FILL else v)
            for k, v in doc.items()
            if k not in REDACT_DROP
        }
        return json.dumps(clean, sort_keys=True)
    return value


def _public_inputs(inputs: dict) -> dict:
    """Input provenance with the internal coordinates replaced by their content hashes."""
    out = {}
    for name, info in inputs.items():
        if isinstance(info, list):
            out[name] = [{"sha256": x.get("sha256"), "n": x.get("n")} for x in info]
        else:
            out[name] = {"sha256": info.get("sha256")}
    return out


def sql(args) -> int:
    out_dir = Path(args.data_dir).expanduser()
    manifest = json.loads((out_dir / "manifest.json").read_text())
    lv = manifest["load_version"]
    if args.redact_internal:
        # A redacted load is different content, so it gets its own version: applying one
        # variant must never block the other through INSERT OR IGNORE on the same keys.
        lv = (
            "l1d-"
            + hashlib.sha256(
                f"{manifest['content_sha256']}:redacted".encode()
            ).hexdigest()[:16]
        )
    content = hashlib.sha256()
    lines = [
        f"-- L1 design overlay load {lv} (content {manifest['content_sha256']}).",
        "-- INSERT OR IGNORE only: re-applying is a no-op; no row is updated or deleted.",
        "-- Apply cloudflare/migrations/l1_design_v1.sql first (and l1_member_annotation_v1.sql",
        "-- when this load carries member annotations).",
    ]
    for name, (table, cols) in TABLES.items():
        path = out_dir / f"l1_design_{name}.tsv"
        if name in OPTIONAL_TABLES and not path.exists():
            continue
        text = path.read_text()
        content.update(text.encode())
        rows = list(csv.DictReader(io.StringIO(text), delimiter="\t"))
        head = f"INSERT OR IGNORE INTO {table} ({', '.join(['load_version', *cols])}) VALUES\n  "
        chunk: list[str] = []
        size = len(head)
        for r in rows:
            if args.redact_internal:
                r = {c: _redact(c, r[c]) for c in cols}
            tup = (
                "("
                + ", ".join([_lit(lv)] + [_lit(_typed(c, r[c])) for c in cols])
                + ")"
            )
            # D1 rejects a statement over 100 KB (SQLITE_TOOBIG); stay well under it.
            if chunk and (
                size + len(tup.encode()) > MAX_STATEMENT_BYTES
                or len(chunk) >= args.rows_per_statement
            ):
                lines.append(head + ",\n  ".join(chunk) + ";")
                chunk, size = [], len(head)
            chunk.append(tup)
            size += len(tup.encode()) + 4
        if chunk:
            lines.append(head + ",\n  ".join(chunk) + ";")
    if content.hexdigest() != manifest["content_sha256"]:
        raise SystemExit("the TSVs no longer match manifest.json; re-run `build`")
    commit = subprocess.run(
        ["git", "-C", str(REPO), "rev-parse", "--short", "HEAD"],
        capture_output=True,
        text=True,
    ).stdout.strip()
    c = manifest["counts"]
    inputs = (
        _public_inputs(manifest["inputs"])
        if args.redact_internal
        else manifest["inputs"]
    )
    # The load row goes LAST: the Worker only serves a load that has one.
    lines.append(
        "INSERT OR IGNORE INTO l1_design_load_public (load_version, content_sha256, created_at, "
        "inputs_json, n_members, n_sites, n_structures, n_contacts, loader, implemented_by, note) VALUES ("
        + ", ".join(
            _lit(v)
            for v in [
                lv,
                manifest["content_sha256"],
                manifest["built_at"],
                json.dumps(inputs, sort_keys=True),
                c["members"],
                c["sites"],
                c["structures"],
                c["contacts"],
                f"scripts/cloud/build_l1_design_tables.py @ {commit}",
                manifest["implemented_by"],
                args.note,
            ]
        )  # fmt: skip
        + ");"
    )
    Path(args.out).write_text("\n".join(lines) + "\n")
    print(f"wrote {args.out}: load {lv}, {c['members']} members, {c['sites']} sites, "
          f"{c['structures']} structures, {c['contacts']} contacts")  # fmt: skip
    return 0
