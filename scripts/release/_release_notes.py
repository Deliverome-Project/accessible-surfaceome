"""Per-release change summaries shared across D1 ``data_release.notes`` and Zenodo docs.

Each entry is keyed by exact release version (e.g. ``"1.4.0"``) and provides:

* ``summary`` — plain-text summary stored in ``data_release.notes`` (served by
  ``/v1/releases`` and ``/v1/releases/{version}``) and embedded in the Zenodo
  record's HTML description.
* ``markdown`` — concise bulleted Markdown section rendered into the Zenodo
  deposit ``README.md`` under ``## What changed in release X.Y.Z``.
"""

from __future__ import annotations

RELEASE_NOTES: dict[str, dict[str, str]] = {
    "1.4.0": {
        "summary": (
            "Tightened the Canonical tier gate to require direct experimental "
            "surface evidence (direct_multi_method or direct_single_method) "
            "whenever primary_compartment is not plasma_membrane; plasma-membrane "
            "proteins continue to allow supportive_but_indirect evidence when "
            "confidence, specificity, and state-dependence gates pass. This "
            "reclassifies 38 genes from canonical to likely (35 secreted including "
            "FN1, C3, PCSK9, COL6A3, ADAMTS5, ENPP5, and MEP1A, plus HHIP, PAQR9, "
            "and TAS2R8): Canonical 1,783 -> 1,745, Likely-only 1,252 -> 1,290, "
            "Canonical + Likely unchanged at 3,035. Those 38 genes receive new "
            "write-once record-history revisions while the remaining 5,294 genes "
            "keep their prior revisions. Also adds evidence_grade_summary, "
            "expression_level, and primary_compartment audit columns to "
            "deep-dive-preset-membership.tsv, aligns the viewer's evidence-grade "
            "filter with effectiveEvidenceGrade, and adds /robots.txt, /llms.txt, "
            "HEAD support, and case-insensitive .md lookups on api.deliverome.org."
        ),
        "markdown": (
            "- **Canonical tier requires direct evidence outside the plasma membrane:** "
            "`passesCanonical` / `passes_canonical` now requires `direct_multi_method` "
            "or `direct_single_method` whenever `primary_compartment != \"plasma_membrane\"` "
            "(plasma-membrane proteins continue to allow `supportive_but_indirect` when "
            "confidence, specificity, and state-dependence gates pass). This reclassifies "
            "**38 genes** from `canonical` to `likely` (35 `secreted`, including `FN1`, "
            "`C3`, `PCSK9`, `COL6A3`, `ADAMTS5`, `ENPP5`, and `MEP1A`; plus `HHIP`, "
            "`PAQR9`, and `TAS2R8`): Canonical moves 1,783 → 1,745 and Likely-only moves "
            "1,252 → 1,290 (`Canonical + Likely` is unchanged at 3,035). Those 38 genes "
            "carry a new write-once revision in record history; the other 5,294 genes "
            "keep their existing revision numbers.\n"
            "- **Self-contained preset audit columns:** `deep-dive-preset-membership.tsv` "
            "adds `evidence_grade_summary`, `expression_level`, and `primary_compartment` "
            "so every catalog preset predicate can be re-derived from the TSV alone.\n"
            "- **Viewer and API alignment:** aligned the catalog `evidence_grade` filter "
            "with `effectiveEvidenceGrade`, fixed `GeneHeader` to pass "
            "`evidence_grade_summary` and `primary_compartment` into tier computation, "
            "exposed `no` chips on deep-dive boolean filters, fixed "
            "`PRESET_IMPLIED_FILTERS.canonical`, and added `/robots.txt`, `/llms.txt`, "
            "`HEAD` support, and case-insensitive `.md` lookups on `api.deliverome.org`."
        ),
    },
}


def release_notes_summary(version: str) -> str | None:
    entry = RELEASE_NOTES.get(version)
    return entry["summary"] if entry else None


def release_notes_markdown(version: str) -> str | None:
    entry = RELEASE_NOTES.get(version)
    return entry["markdown"] if entry else None
