"""Regression invariants for L1 design table builders and live-integrity checks."""

from __future__ import annotations

import importlib.util
import json
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
CLOUD_DIR = ROOT / "scripts" / "cloud"


def _load_cloud_module(name: str) -> Any:
    if str(CLOUD_DIR) not in sys.path:
        sys.path.insert(0, str(CLOUD_DIR))
    spec = importlib.util.spec_from_file_location(name, CLOUD_DIR / f"{name}.py")
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


class _FakeRegistry:
    def __init__(self, members: dict[str, dict]) -> None:
        self._m = members
        self.dropped: dict[str, list] = {}

    def get(self, _src: str, did: str, **_kw: Any) -> dict | None:
        return self._m.get(did)


def test_secondary_internal_arms_never_inherit_pick1_scores() -> None:
    """Pick 2 / Pick 3 arms must not copy Pick 1's protein-level v5 scores or loop percentile."""
    internal_mod = _load_cloud_module("_build_l1_design_tables_internal")
    mem = {
        "member_id": "l1-p0997",
        "design_id": "l1-p0997",
        "gene_symbol": "KCNC3",
        "rung": "internal",
        "sequence_sha256": "abc123",
    }
    arms = [
        {
            "design_id": "l1-p0997",
            "gene_symbol": "KCNC3",
            "arm_id": "l1-p0997-a6",
            "arm_role": "loop_best",
            "cassette_after_residue": "326",
            "junction": "A|S",
            "protein_aa": "808",
            "native_aa": "757",
            "protein_sha256": "sha6",
            "native_sha256": "abc123",
            "decision": "internal_loop",
            "refold_verdict": "pass",
            "order_verdict": "order_2",
        },
        {
            "design_id": "l1-p0997",
            "gene_symbol": "KCNC3",
            "arm_id": "l1-p0997-a7",
            "arm_role": "loop_2",
            "cassette_after_residue": "403",
            "junction": "S|K",
            "protein_aa": "808",
            "native_aa": "757",
            "protein_sha256": "sha7",
            "native_sha256": "abc123",
            "decision": "internal_loop",
            "refold_verdict": "pass",
            "order_verdict": "order_2",
        },
    ]
    decisions = [
        {
            "design_id": "l1-p0997",
            "gene": "KCNC3",
            "sequence_sha256": "abc123",
            "insert_after_residue": "325",
            "decision": "internal_loop",
            "rank_score": "0.8296",
            "absolute_score": "0.7633",
            "best_region_pct_of_published_regions": "0.6434",
            "this_region_length": "37",
            "snorkel_candidate": "False",
            "refold_verdict": "pass",
        }
    ]
    info = {"commit": "deadbeef", "path": "test.tsv", "decided_by": "test", "implemented_by": "test"}
    rows = internal_mod._internal(
        arms, decisions, [], info, info, info, _FakeRegistry({"l1-p0997": mem}), {}
    )
    by_id = {r["site_id"]: json.loads(r["rationale_json"]) for r in rows}
    assert by_id["l1-p0997-a6"]["absolute_score"] == 0.7633
    assert by_id["l1-p0997-a6"]["best_region_pct_of_published_regions"] == 0.6434
    assert "absolute_score" not in by_id["l1-p0997-a7"]
    assert "best_region_pct_of_published_regions" not in by_id["l1-p0997-a7"]


def test_tagged_structure_builder_prefers_folded_core_metrics() -> None:
    """Tagged refold notes should emit tail-trimmed folded-core lDDT/TM rather than raw TM to native."""
    src = (CLOUD_DIR / "_build_l1_design_tables_structures.py").read_text()
    assert "folded-core lDDT" in src
    assert "folded-core TM" in src
