"""Guard the deep-dive filter taxonomy against cross-file drift.

The catalog/compare filter set is mirrored across four places that MUST stay
in sync; a field added to one and forgotten in another silently breaks
filtering. This test pins the relationships so that drift fails CI:

  * viewer/lib/deep-dive-fields.ts  — DD_ENUM_FIELDS / DD_BOOL_FIELDS keys
                                       (+ ECD_BAND_SOURCES)
  * viewer/lib/surfaceome.ts        — DeepDiveFilters interface fields
  * cloudflare/workers/.../index.js — DDF_KEYS (+ ECD_BAND_SOURCES)
  * models.py                       — Filters Pydantic model

No network / no build — pure text + model introspection.
"""
from __future__ import annotations

import re
from pathlib import Path

from _worker_test_util import read_all_worker_source
from accessible_surfaceome.tools._shared.models import Filters

_ROOT = Path(__file__).resolve().parents[1]


def _read_deep_dive_fields_source() -> str:
    parts = [(_ROOT / "viewer" / "lib" / "deep-dive-fields.ts").read_text()]
    sub_dir = _ROOT / "viewer" / "lib" / "deep-dive-fields"
    if sub_dir.is_dir():
        for path in sorted(sub_dir.glob("*.ts")):
            parts.append(path.read_text())
    return "\n".join(parts)


_DDF = _read_deep_dive_fields_source()
_SURF = (_ROOT / "viewer" / "lib" / "surfaceome.ts").read_text()
_WORKER = read_all_worker_source()

# Derived bands live in the TS/Worker facet set but are NOT Filters fields
# (Python carries the *_ecd_pct_identity floats; the band is derived).
_ECD_BANDS = {"cyno_ortholog_ecd", "mouse_ortholog_ecd", "max_paralog_ecd"}

# Facets sourced from BiologicalContext (not the Filters block) — they
# appear in the catalog/compare filter taxonomy but aren't shipped as flat
# DDF_KEYS by the Worker. The viewer's `pickDeepDiveFilters` and the
# Worker's `projectDeepDiveFilters` both pull these from the deep-dive
# record's biological_context tree directly.
_BIOLOGY_DERIVED = {"primary_compartment"}

# Facets sourced from AccessibilityRisks (not the Filters block). Same
# contract as _BIOLOGY_DERIVED — viewer + Worker pull from the record
# directly, not from the flat filters block.
_ACCESSIBILITY_RISK_DERIVED = {
    "restricted_subdomain_kind",
    "secreted_form_source",
}

# Facets sourced from DeterministicFeatures (tool output baked at
# annotation time + Worker LEFT-JOIN backfill at serve time). Same
# contract as _BIOLOGY_DERIVED — viewer + Worker pull from the record
# directly, not from the flat filters block.
_DETERMINISTIC_FEATURE_DERIVED = {
    "surface_bind_targetability",
    "surface_bind_main_class",
    "is_homo_oligomer",
    # Transmembrane-topology facets — derived from
    # deterministic_features.canonical_topology (DeepTMHMM). `has_tm` /
    # `tm_count_band` bin tm_helix_count. Like the other
    # DeterministicFeature-sourced facets, they're NOT flat Filters
    # fields, so they don't appear in DDF_KEYS.
    "has_tm",
    "tm_count_band",
}

# Facets sourced from SurfaceEvidence.methods (not the Filters block): the
# methods builder's per-experiment direct / supporting judgement, mapped to
# method categories by SURFACE_METHOD_RULES. Same contract as
# _BIOLOGY_DERIVED — the viewer's pickDeepDiveFilters and the Worker's
# projectSurfaceMethods both derive them from the record directly.
_SURFACE_EVIDENCE_DERIVED = {
    "surface_method_direct",
    "surface_method_supporting",
    "has_native_direct_surface_evidence",
}

# Facets computed by the catalog Worker post-projection from a raw
# Filters int field and attached to each ddf-bearing row. Distinct
# from _ECD_BANDS (which the Worker computes per row from the
# record's float-typed source): the n_papers_selected_band cutoffs
# are COHORT-relative — recomputed each catalog build from the
# deep-dive subset's distribution, so the same raw count can land in
# different bands as the cohort grows. The raw count
# (n_papers_selected) still ships on ddf for display, but only the
# band is the filter axis (see _NUMERIC_DISPLAY_ONLY).
_CATALOG_DERIVED_BANDS = {"n_papers_selected_band"}

# Raw numeric Filters fields that ship on the ddf projection for
# display-only purposes (rendered as captions / tooltip context) but
# NOT exposed as filter pills — their banded sibling is the actual
# filter axis (see _CATALOG_DERIVED_BANDS).
_NUMERIC_DISPLAY_ONLY = {"n_papers_selected", "n_papers_found"}

# Non-facet fields on the DeepDiveFilters INTERFACE (and the ddf projection)
# that ship for DISPLAY, tier-GATING, or programmatic thresholding rather than
# filter pills:
#   * `evidence_grade_summary` — synthesizer's holistic grade (preferred over
#     `evidence_grade` by effectiveEvidenceGrade in the viewer).
#   * `{mouse,cyno}_ortholog_ecd_pct` — 1-decimal numeric ECD % identity for
#     thresholding smoothly around the 70%/90% band boundaries (row_schema 13).
#   * `{mouse,cyno}_ortholog_status` — 3-way provenance disambiguating `"none"`
#     between 1:1 GLOB orthologs (`one2one_no_ecd`) and absent/non-1:1 Compara
#     pairs (`no_highconf_one2one`, row_schema 13).
# Unlike _NUMERIC_DISPLAY_ONLY these are NOT in the Worker's flat DDF_KEYS —
# they're projected separately — so they're subtracted only from the
# interface-derived assertion below.
_INTERFACE_DISPLAY_ONLY = {
    "evidence_grade_summary",
    "mouse_ortholog_ecd_pct",
    "cyno_ortholog_ecd_pct",
    "mouse_ortholog_full_pct",
    "cyno_ortholog_full_pct",
    "mouse_ortholog_status",
    "cyno_ortholog_status",
}


def _dd_facet_keys() -> set[str]:
    """Every catalog facet key — the `key: "..."` literals in the field
    specs and ECD_BAND_SOURCES (deduped to a set)."""
    return set(re.findall(r'key:\s*"([^"]+)"', _DDF))


def _ddf_interface_fields() -> set[str]:
    m = re.search(r"export interface DeepDiveFilters\s*\{(.*?)\n\}", _SURF, re.S)
    assert m, "DeepDiveFilters interface not found"
    return set(re.findall(r"^\s*(\w+)\??:", m.group(1), re.M))


def _worker_ddf_keys() -> set[str]:
    m = re.search(r"const DDF_KEYS\s*=\s*\[(.*?)\]", _WORKER, re.S)
    assert m, "DDF_KEYS not found"
    return set(re.findall(r'"([^"]+)"', m.group(1)))


def _viewer_band_specs() -> set[tuple[str, str, int, int]]:
    block = re.search(r"ECD_BAND_SOURCES[^=]*=\s*\[(.*?)\];", _DDF, re.S)
    assert block, "viewer ECD_BAND_SOURCES not found"
    return {
        (k, s, int(hi), int(mid))
        for k, s, hi, mid in re.findall(
            r'key:\s*"([^"]+)",\s*source:\s*"([^"]+)",\s*hi:\s*(\d+),\s*mid:\s*(\d+)',
            block.group(1),
        )
    }


def _worker_band_specs() -> set[tuple[str, str, int, int]]:
    block = re.search(r"ECD_BAND_SOURCES\s*=\s*\[(.*?)\];", _WORKER, re.S)
    assert block, "Worker ECD_BAND_SOURCES not found"
    return {
        (k, s, int(hi), int(mid))
        for k, s, hi, mid in re.findall(
            r'\[\s*"([^"]+)",\s*"([^"]+)",\s*(\d+),\s*(\d+)\s*\]', block.group(1)
        )
    }


def test_registry_matches_interface() -> None:
    """The TS field registry (DD_ENUM_FIELDS / DD_BOOL_FIELDS) must
    enumerate exactly the same keys the DeepDiveFilters interface
    types, **modulo** display-only raw counts. ``n_papers_selected``
    + ``n_papers_found`` ship on the interface (the viewer renders
    them as numeric captions on the gene page + filter tooltip) but
    aren't filter pills themselves — the filter axis is the
    cohort-banded ``n_papers_selected_band`` instead. Allowing
    interface ⊃ registry by exactly this set keeps drift detection
    intact while modeling the band pattern honestly."""
    assert (
        _dd_facet_keys()
        == _ddf_interface_fields() - _NUMERIC_DISPLAY_ONLY - _INTERFACE_DISPLAY_ONLY
    )


def test_facets_equal_worker_keys_plus_bands() -> None:
    """Catalog facets = the flat fields the Worker ships + the derived
    bands (ECD per-row + catalog-cohort-relative) + facets sourced
    from BiologicalContext + facets from AccessibilityRisks + facets
    from DeterministicFeatures — **minus** the display-only raw
    counts that ride on DDF_KEYS but aren't filter pills (their
    banded sibling is, see _CATALOG_DERIVED_BANDS)."""
    assert (
        _dd_facet_keys()
        == (
            _worker_ddf_keys()
            | _ECD_BANDS
            | _CATALOG_DERIVED_BANDS
            | _BIOLOGY_DERIVED
            | _ACCESSIBILITY_RISK_DERIVED
            | _DETERMINISTIC_FEATURE_DERIVED
            | _SURFACE_EVIDENCE_DERIVED
        ) - _NUMERIC_DISPLAY_ONLY
    )


def test_biology_derived_facets_pulled_from_biological_context() -> None:
    """Every facet in `_BIOLOGY_DERIVED` must be sourced from
    `biological_context` in BOTH the viewer's `pickDeepDiveFilters` and
    the Worker's `projectDeepDiveFilters` — never from the flat `filters`
    block."""
    # Light-weight string check: each derived facet's key should appear
    # alongside a `biological_context` reference in both files. Tightens
    # the parity contract so a future renaming of one side surfaces here.
    for facet in _BIOLOGY_DERIVED:
        assert facet in _DDF and "biological_context" in _DDF, (
            f"viewer pickDeepDiveFilters missing biological_context"
            f" wiring for {facet}"
        )
        assert facet in _WORKER and "biological_context" in _WORKER, (
            f"Worker projectDeepDiveFilters missing biological_context"
            f" wiring for {facet}"
        )


def test_deterministic_feature_derived_facets_pulled_from_deterministic_features() -> None:
    """Every facet in `_DETERMINISTIC_FEATURE_DERIVED` must be sourced from
    `deterministic_features` in BOTH viewer's `pickDeepDiveFilters` and
    the Worker's `projectDeepDiveFilters`, NOT from the flat `filters`
    block. Parallels the BiologicalContext / AccessibilityRisks parity
    tests for the SURFACE-Bind + Schweke projections."""
    for facet in _DETERMINISTIC_FEATURE_DERIVED:
        assert facet in _DDF and "deterministic_features" in _DDF, (
            f"viewer pickDeepDiveFilters missing deterministic_features"
            f" wiring for {facet}"
        )
        assert facet in _WORKER and "deterministic_features" in _WORKER, (
            f"Worker projectDeepDiveFilters missing deterministic_features"
            f" wiring for {facet}"
        )


def test_risk_derived_facets_pulled_from_accessibility_risks() -> None:
    """Every facet in `_ACCESSIBILITY_RISK_DERIVED` must be sourced from
    `accessibility_risks` in BOTH viewer's `pickDeepDiveFilters` and the
    Worker's `projectDeepDiveFilters`, NOT from the flat `filters`
    block. Parallels test_biology_derived_facets_pulled_from_biological_context
    for the AccessibilityRisks → restricted_subdomain projection."""
    for facet in _ACCESSIBILITY_RISK_DERIVED:
        assert facet in _DDF and "accessibility_risks" in _DDF, (
            f"viewer pickDeepDiveFilters missing accessibility_risks"
            f" wiring for {facet}"
        )
        assert facet in _WORKER and "accessibility_risks" in _WORKER, (
            f"Worker projectDeepDiveFilters missing accessibility_risks"
            f" wiring for {facet}"
        )


def test_worker_keys_are_real_filters_fields() -> None:
    """Every DDF_KEY must be a real field on the Python Filters model."""
    missing = _worker_ddf_keys() - set(Filters.model_fields)
    assert not missing, f"DDF_KEYS not present on Filters: {sorted(missing)}"


def test_ecd_bands_consistent_and_real() -> None:
    """The ECD band (key, source, hi, mid) tuples must match viewer↔Worker,
    and every source must be a real numeric Filters field."""
    viewer, worker = _viewer_band_specs(), _worker_band_specs()
    assert viewer == worker, f"ECD band drift: viewer={viewer} worker={worker}"
    assert {k for k, *_ in viewer} == _ECD_BANDS
    fields = set(Filters.model_fields)
    for _key, source, _hi, _mid in viewer:
        assert source in fields, f"band source not a Filters field: {source}"


def test_ortholog_provenance_projected_in_both_viewer_and_worker() -> None:
    """Numeric ECD % identity + 3-way ortholog status must stay mirrored in
    both viewer/lib/deep-dive-fields/project.ts and Worker catalog_projection.js."""
    for key in (
        "mouse_ortholog_ecd_pct",
        "cyno_ortholog_ecd_pct",
        "mouse_ortholog_full_pct",
        "cyno_ortholog_full_pct",
        "mouse_ortholog_status",
        "cyno_ortholog_status",
    ):
        assert key in _DDF, f"viewer pickDeepDiveFilters missing {key}"
        assert key in _WORKER, f"Worker projectDeepDiveFiltersFromParts missing {key}"
    for status in ("one2one_ecd", "one2one_no_ecd", "no_highconf_one2one"):
        assert status in _DDF, f"viewer missing ortholog status {status}"
        assert status in _WORKER, f"Worker missing ortholog status {status}"
