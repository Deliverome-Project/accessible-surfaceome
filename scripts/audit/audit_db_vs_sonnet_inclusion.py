"""Per-source inclusion-bias audit for the v2 candidate universe.

Answers: for the 6,650 proteins in the v3 cohort-cleaned candidate
universe (v3-kept + v3-dropped, bench-optimized cutoffs), what features
distinguish inclusion in each of the 5 M1 source DBs (UniProt, GO, HPA,
SURFY, CSPA) vs. inclusion via Sonnet (the LLM triage layer)?

Only **non-self-referential biological features** are scored — UniProt
topology (TM count / signal / glyc / lipidation), DeepTMHMM, topology
class (GPI vs single-pass-TM vs multi-pass-TM vs signal-only-secreted
vs no-TM-no-signal vs lipid-anchor-only), Schweke homomer flag, and
macro-collapsed HGNC gene-group families (GPCR, SLC, CD molecule,
Ig-domain, RTK, Tetraspanin, Cadherin, Integrin, ABC transporter,
Voltage/Ligand-gated channel, Connexin, Claudin, MHC/HLA, TNF-receptor,
Chemokine ligand, Olfactory receptor). DB-specific evidence flags
(HPA reliability, CSPA category, SURFY ML score, COMPARTMENTS stars,
GO evidence) are intentionally excluded so each source's enrichment
reflects biology, not self-membership.

For each inclusion source, computes the enrichment of every feature in
"included rows" vs. "excluded rows of the v2 universe":
  - Continuous features: Mann-Whitney U + Cliff's delta + medians.
  - Binary features: Fisher's exact + log OR (Haldane corrected) +
    Cliff's-delta equivalent (p_in - p_out).

Outputs to data/analysis/db_vs_sonnet_inclusion/:
  - per_protein_features.tsv  -- the joined feature table (6,650 rows)
  - inclusion_enrichment.tsv  -- one row per (source, feature)
  - inclusion_heatmap.{pdf,png}  -- signed effect heatmap
  - inclusion_summary.json    -- universe sizes + per-source inclusion counts

Run from the repo root::

    uv run python scripts/audit/audit_db_vs_sonnet_inclusion.py
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

_SCRIPT_DIR = str(Path(__file__).resolve().parent)
if _SCRIPT_DIR not in sys.path:
    sys.path.insert(0, _SCRIPT_DIR)

from _audit_db_vs_sonnet_inclusion_bars import (  # noqa: E402  # ty: ignore[import-not-found]
    SURFY_FOCUS_FEATURES,  # noqa: F401
    make_per_source_bars,
    make_surfy_topology_coverage,
)
from _audit_db_vs_sonnet_inclusion_features import (  # noqa: E402  # ty: ignore[import-not-found]
    BINARY_FEATURES,
    CONTINUOUS_FEATURES,
    FEATURE_PROVENANCE,  # noqa: F401
    FIGURES_DIR,  # noqa: F401
    HGNC,  # noqa: F401
    HGNC_FAMILY_PATTERNS,  # noqa: F401
    INCLUSION_SOURCES,
    OUT_DIR,
    PROVENANCE_COLORS,  # noqa: F401
    REPO,  # noqa: F401
    SCHWEKE,  # noqa: F401
    TOPOLOGY_CLASS_ORDER,  # noqa: F401
    UNIPROT,  # noqa: F401
    V1,  # noqa: F401
    V3,
    V3_DROPPED,  # noqa: F401
    _derive_topology_class,  # noqa: F401
    _join_deeptmhmm,  # noqa: F401
    _join_hgnc_families,  # noqa: F401
    _join_schweke,  # noqa: F401
    _join_uniprot_features,  # noqa: F401
    _load_v3,  # noqa: F401
    build_features,
)
from _audit_db_vs_sonnet_inclusion_heatmaps import (  # noqa: E402  # ty: ignore[import-not-found]
    _star,  # noqa: F401
    make_clustered_heatmap,  # noqa: F401
    make_heatmap,  # noqa: F401
)
from _audit_db_vs_sonnet_inclusion_stats import (  # noqa: E402  # ty: ignore[import-not-found]
    _bh_qvalue,  # noqa: F401
    _binary_enrichment,  # noqa: F401
    _cliffs_delta_continuous,  # noqa: F401
    _continuous_enrichment,  # noqa: F401
    _db_vs_sonnet_enrichment,
    _log_or_haldane,  # noqa: F401
    compute_enrichment,
)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--out-dir",
        type=Path,
        default=OUT_DIR,
        help="Output directory (default: data/analysis/db_vs_sonnet_inclusion).",
    )
    args = parser.parse_args()
    out_dir: Path = args.out_dir
    out_dir.mkdir(parents=True, exist_ok=True)

    print(f"[1/4] Building per-protein feature table from {V3.name}")
    df = build_features()
    feat_path = out_dir / "per_protein_features.tsv"
    df.to_csv(feat_path, sep="\t", index=False)
    print(f"      Wrote {len(df):,} rows × {df.shape[1]} cols -> {feat_path}")

    print("[2/4] Computing per-source inclusion enrichment")
    enrichment = compute_enrichment(df)
    enr_path = out_dir / "inclusion_enrichment.tsv"
    enrichment.to_csv(enr_path, sep="\t", index=False)
    print(f"      Wrote {len(enrichment):,} (source × feature) rows -> {enr_path}")

    print("[3/4] Writing summary JSON")
    summary = {
        "universe_size": int(len(df)),
        "inclusion_counts": {
            name: int(df[col].sum()) for name, col in INCLUSION_SOURCES
        },
        "feature_coverage": {
            feat: int(df[feat].notna().sum())
            for feat in BINARY_FEATURES + CONTINUOUS_FEATURES
        },
    }
    (out_dir / "inclusion_summary.json").write_text(json.dumps(summary, indent=2))
    print(f"      Wrote -> {out_dir / 'inclusion_summary.json'}")

    print("[4/4] Rendering figures")
    # Both heatmap variants (un-clustered and clustered) retired per
    # user — the per-source bars + topology coverage figures
    # carry the analytical story more directly. The function bodies
    # stay in source for reference but are no longer called.
    # Per-DB bars use a SEPARATE enrichment table where the comparator
    # is Sonnet's included set instead of the universe complement.
    # Saved alongside the canonical vs-universe table so a reanalyst
    # can pull either comparison.
    db_vs_sonnet = _db_vs_sonnet_enrichment(df)
    dbs_path = out_dir / "inclusion_per_db_vs_sonnet.tsv"
    db_vs_sonnet.to_csv(dbs_path, sep="\t", index=False)
    print(
        f"      Wrote {len(db_vs_sonnet):,} (DB × feature) vs-Sonnet rows -> {dbs_path}"
    )
    make_per_source_bars(db_vs_sonnet, out_dir)
    make_surfy_topology_coverage(df, out_dir)
    print("Done.")


if __name__ == "__main__":
    main()
