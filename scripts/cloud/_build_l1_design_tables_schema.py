"""Schema constants, input readers, and member resolver for ``build_l1_design_tables.py``."""

from __future__ import annotations

import csv
import hashlib
import io
import json
import posixpath
import subprocess
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]

IMPLEMENTED_BY = (
    "Claude Code session l1-viewer-tag-sites (scripts/cloud/build_l1_design_tables.py)"
)
#: What --redact-internal writes into the provenance columns.
REDACTED = "withheld: internal design record"
#: Nullable columns --redact-internal drops outright; NOT NULL ones get REDACTED.
REDACT_DROP = {
    "source_pr",
    "s3_uri",
    "rationale_json",
    "rejected_alternative",
    "reason",
}
REDACT_FILL = {"source_commit", "source_path", "decided_by", "implemented_by"}
#: Columns holding a source record as nested JSON: REDACT_DROP / REDACT_FILL apply to
#: its keys too, so the provenance the flat columns withhold is not published inside it.
REDACT_NESTED = {"proteoform_json"}
#: Rows a source table leaves unattributed follow its rung's rule; say so rather than
#: inventing a decider.
RULE_DECIDER = "no individual decision: rung rule applied by the source builder"
#: D1 caps one SQL statement at 100 KB.
MAX_STATEMENT_BYTES = 60_000
#: R2 prefix for tagged refolds (ingest_library_structures_to_r2.py --prefix).
TAGGED_R2_PREFIX = "library-colabfold-tagged"

MEMBER_COLS = [
    "member_id", "design_id", "gene_symbol", "species", "candidate_set", "rung",
    "membrane_class", "n_tm", "ordered_length_aa", "sequence_sha256", "topology_version",
    "uniprot_acc", "proteoform_json",
]  # fmt: skip
SITE_COLS = [
    "site_id", "member_id", "design_id", "gene_symbol", "species", "candidate_set",
    "rung", "site_source", "is_primary", "insert_after_residue", "residue_before",
    "residue_after", "leader", "cassette", "cassette_aa", "rank", "status", "decision",
    "status_detail", "confidence", "rejected_alternative", "rationale_json",
    "tagged_protein_sha256", "source_pr", "source_pr_state", "source_commit",
    "source_path", "decided_by", "implemented_by", "reason",
]  # fmt: skip
STRUCT_COLS = [
    "structure_id", "member_id", "design_id", "gene_symbol", "kind", "site_id",
    "source", "release", "s3_uri", "r2_key", "model_url", "proteoform_match",
    "residue_offset", "ordered_length_aa", "model_length_aa", "is_chosen",
    "mean_plddt", "cassette_first_model_residue", "cassette_last_model_residue",
    "refold_verdict", "note", "decided_by", "implemented_by", "reason",
]  # fmt: skip
CONTACT_COLS = [
    "member_id", "design_id", "gene_symbol", "residue", "aa", "canonical_residue",
    "source", "evidence_types", "contact_classes", "confidence_tier", "ion_site",
    "additive_only", "in_extracellular", "topology_state", "ligands", "pmids",
]  # fmt: skip
#: Per-member SP status and UniProt comparison (cloudflare/migrations/
#: l1_member_annotation_v1.sql), from the optional `member_annotations` source.
ANNOT_COLS = [
    "member_id", "design_id", "gene_symbol", "sp_status", "native_sp_last_residue",
    "sp_evidence", "sp_concern", "sp_metrics_json", "uniprot_canonical_acc",
    "uniprot_canonical_length", "matches_uniprot_canonical", "uniprot_diff_json",
]  # fmt: skip
SP_STATUSES = {"native", "igk_swap", "igk_res1", "none"}
SP_CONCERNS = {"clean", "concerning"}
#: Tables written only when they have rows, so a load without that source keeps the
#: content hash (and load_version) it had before the table existed.
OPTIONAL_TABLES = {"annotations"}
TABLES = {
    "members": ("l1_member_public", MEMBER_COLS),
    "sites": ("l1_tag_site_design_public", SITE_COLS),
    "structures": ("l1_structure_design_public", STRUCT_COLS),
    "contacts": ("l1_contact_site_public", CONTACT_COLS),
    "annotations": ("l1_member_annotation_public", ANNOT_COLS),
}
INT_COLS = {
    "n_tm", "ordered_length_aa", "insert_after_residue", "cassette_aa", "rank",
    "source_pr", "residue_offset", "model_length_aa", "is_chosen", "is_primary",
    "cassette_first_model_residue", "cassette_last_model_residue", "residue",
    "canonical_residue", "ion_site", "additive_only", "in_extracellular",
    "native_sp_last_residue", "uniprot_canonical_length", "matches_uniprot_canonical",
}  # fmt: skip
STATUSES = {"built", "decided_not_built", "no_tag", "pending", "alternative"}
#: Which ranked runners-up a reviewer sees, and how far an alternative must sit from the
#: member's pick to be worth comparing. Becca Carlson, 2026-11-15: show only ranks 2-3,
#: numbered as such, and only at least ALT_MIN_SEPARATION_AA away from the first pick --
#: a runner-up a few residues from the pick is the same site, not an alternative to it.
#: An alternative with no rank is not a ranked runner-up, so it does not qualify.
ALT_MIN_RANK, ALT_MAX_RANK = 2, 3
ALT_MIN_SEPARATION_AA = 10

SNORKEL_PLACEMENT = "snorkel"
#: The Igk leader the type III and multipass Igk constructs carry; it is cleaved, so the
#: refold folds the protein without it (mature = built protein minus these residues).
IGK_LEADER_AA = 20

GPCR_PREFIXES = ("ADGR", "GPR", "OR", "TAS2R", "FZD", "CELSR")
TRANSPORTER_PREFIXES = ("SLC", "ABC", "ATP", "AQP", "MFSD", "SV2", "SPNS")
CHANNEL_PREFIXES = (
    "KCN", "SCN", "CACN", "TRP", "P2RX", "GABR", "GLR", "GRIA", "GRIN", "GRIK", "GRID",
    "CHRN", "ANO", "PIEZO", "CLCN", "HCN", "ASIC", "PKD", "ORAI", "TMC", "CNG", "HTR3",
    "ZACN", "PANX", "CALHM", "TTYH", "BEST", "LRRC8", "OTOP", "TMEM63", "TPCN", "HVCN",
    "NALCN", "ITPR", "RYR",
)  # fmt: skip


def _rows(raw: bytes) -> list[dict[str, str]]:
    return list(csv.DictReader(io.StringIO(raw.decode()), delimiter="\t"))


def _int(v) -> int | None:
    if v is None or str(v).strip() in ("", "nan", "None"):
        return None
    return int(float(v))


def _float(v) -> float | None:
    if v is None or str(v).strip() in ("", "nan", "None"):
        return None
    return float(v)


def _bool(v) -> bool:
    return str(v).strip().lower() in ("true", "1", "yes")


def _diff(a, b) -> int | None:
    a_i, b_i = _int(a), _int(b)
    return None if a_i is None or b_i is None else a_i - b_i


def _count(rows, *keys):
    out: dict[str, int] = {}
    for r in rows:
        k = " | ".join(str(r[x]) for x in keys)
        out[k] = out.get(k, 0) + 1
    return dict(sorted(out.items()))


def _pr_state(src: dict) -> str:
    if src.get("ref") == "main":
        return "merged"
    return src.get("state", "open")


def _read(src: dict, repo: Path, base: str) -> tuple[bytes, dict]:
    """One pinned input, with the provenance the manifest records for it."""
    if "object" in src:
        uri = src["object"]
        if uri.startswith("file://"):  # a local copy (tests, or an offline rebuild)
            raw = Path(uri.removeprefix("file://")).read_bytes()
        else:
            s3 = uri.replace("processed://", "s3://deliverome-processed/")
            raw = subprocess.run(
                ["aws", "s3", "cp", "--only-show-errors", s3, "-"],
                check=True,
                capture_output=True,
            ).stdout
        where: dict = {"object": uri}
        if src.get("commit"):
            where["commit"] = src["commit"]
    else:
        path = posixpath.normpath(f"{src.get('base', base)}/{src['path']}")
        raw = subprocess.run(
            ["git", "-C", str(repo), "show", f"{src['commit']}:{path}"],
            check=True,
            capture_output=True,
        ).stdout
        where = {"commit": src["commit"], "path": path}
    got = hashlib.sha256(raw).hexdigest()
    if src.get("sha256") and src["sha256"] != got:
        raise SystemExit(f"{src}: content sha256 {got} != pinned {src['sha256']}")
    info = {
        "pending_note": src.get("pending_note"),
        "snorkel_pending_note": src.get("snorkel_pending_note"),
        "pr": src.get("pr"),
        "ref": src.get("ref"),
        "pr_state": _pr_state(src),
        "sha256": hashlib.sha256(raw).hexdigest(),
        **where,
    }
    return raw, info


def _refresh_pins(pins: dict, repo: Path) -> None:
    """Move every PR-backed git pin to that PR's current head (or its merge commit)."""
    subprocess.run(["git", "-C", str(repo), "fetch", "-q", "origin"], check=True)
    main = subprocess.run(
        ["git", "-C", str(repo), "rev-parse", "origin/main"],
        check=True,
        capture_output=True,
        text=True,
    ).stdout.strip()
    for name, src in pins["sources"].items():
        if src.get("ref") == "main":
            if "commit" in src:
                src["commit"] = main
            continue
        if src.get("pr") is None:
            continue
        info = json.loads(
            subprocess.run(
                ["gh", "pr", "view", str(src["pr"]), "--repo", pins["analysis_repo"],
                 "--json", "state,headRefOid,mergeCommit"],
                check=True, capture_output=True, text=True,
            ).stdout
        )  # fmt: skip
        merged = info["state"] == "MERGED" and info.get("mergeCommit")
        new = info["mergeCommit"]["oid"] if merged else info["headRefOid"]
        if "commit" in src and new != src["commit"]:
            print(f"  pin {name}: {src['commit'][:8]} -> {new[:8]} ({info['state']})")
        src["commit"] = new
        src["state"] = info["state"].lower()


def _membrane_class(m: dict, gpcr: set[str]) -> str:
    """Rule-based class for browsing; NOT a curated annotation.

    GPCR comes from the multipass rung table's GPCR flag; transporter and ion channel
    from HGNC symbol families; the single-pass types from the tag-path rung and the
    DeepTMHMM v1 helix count of the ordered protein.
    """
    sym = m["gene_symbol"].upper()
    n_tm = m["n_tm"] if m["n_tm"] is not None else -1
    if m["design_id"] in gpcr:
        return "GPCR"
    if n_tm >= 2 and sym.startswith(CHANNEL_PREFIXES):
        return "ion channel"
    if n_tm >= 2 and sym.startswith(TRANSPORTER_PREFIXES):
        return "transporter"
    if n_tm >= 5 and sym.startswith(GPCR_PREFIXES):
        return "GPCR"
    rung = m["rung"]
    if n_tm == 1:
        if "type III" in rung:
            return "single-pass type III"
        if rung == "N after SP":
            return "single-pass type I"
        if rung == "C-terminal":
            return "single-pass type II"
        return "single-pass (other)"
    if n_tm == 0:
        return "GPI / no TM helix"
    if n_tm >= 2:
        return "multipass (other)"
    return "unclassified"


class Resolver:
    """design id (+ sequence sha256 when the source has one) -> member; never member id."""

    def __init__(self, members: dict[str, dict]):
        self.by_design = {m["design_id"]: m for m in members.values() if m["design_id"]}
        self.by_sha: dict[str, list[dict]] = {}
        for m in members.values():
            self.by_sha.setdefault(m["sequence_sha256"], []).append(m)
        self.dropped: dict[str, list[str]] = {}

    def get(
        self,
        source: str,
        design_id: str | None,
        sha: str | None = None,
        gene: str | None = None,
    ):
        m = self.by_design.get(design_id or "")
        why = None
        if m is None:
            why = f"{design_id}: not a member of the pinned universe"
        elif sha and m["sequence_sha256"] and sha != m["sequence_sha256"]:
            why = f"{design_id}: sequence changed since the source was built (stale)"
        elif gene and gene != m["gene_symbol"]:
            why = f"{design_id}: gene {gene} != member gene {m['gene_symbol']}"
        if why:
            self.dropped.setdefault(source, []).append(why)
            return None
        return m
