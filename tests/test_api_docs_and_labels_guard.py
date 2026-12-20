"""Structural guards keeping API docs, skill markdown, and viewer facet labels in sync.

Failure modes this guards against
=================================

1. Internalization catalog-field doc drift: `catalog_rows.js` emits four
   separate internalization fields (`intern`, `intern_lit`, `intern_lit_grade`,
   `intl`), where `intern` is the sequence-only prior and `intern_lit_grade` is
   the literature track. Both `viewer/app/api/endpoints.ts` and
   `viewer/public/surfaceome-api.skill.md` previously documented only `intern`,
   leading API consumers to mistake `intern` for a rolled-up summary and drop
   hundreds of literature-supported genes with `intern: "unknown"`.
2. Misleading ortholog `none` labels: `enum-fields.ts` labeled
   `mouse_ortholog_ecd: "none"` / `cyno_ortholog_ecd: "none"` as `"No mouse
   ortholog"` / `"No cyno ortholog"` even though `none` covers both 709 `GLOB`
   1:1 high-confidence orthologs (0 predicted ECD aa) and all `1:many` /
   `many:many` immune families filtered out by Ensembl Compara's strict
   `ortholog_one2one` + `is_high_confidence = 1` gate.
3. Misleading `/v1/orthologs` scope wording: docs previously described
   `/v1/orthologs` as unfiltered `"raw Compara"`.
"""

from __future__ import annotations

import re

from _worker_test_util import REPO_ROOT

CATALOG_JS = REPO_ROOT / "cloudflare/workers/surfaceome_api/src/routes/catalog.js"
CATALOG_ROWS_JS = (
    REPO_ROOT / "cloudflare/workers/surfaceome_api/src/routes/catalog_rows.js"
)
META_JS = REPO_ROOT / "cloudflare/workers/surfaceome_api/src/routes/meta.js"
ENDPOINTS_TS = REPO_ROOT / "viewer/app/api/endpoints.ts"
SKILL_MD = REPO_ROOT / "viewer/public/surfaceome-api.skill.md"
LLMS_TXT = REPO_ROOT / "viewer/public/llms.txt"
ENUM_FIELDS_TS = REPO_ROOT / "viewer/lib/deep-dive-fields/enum-fields.ts"
WORKER_README = REPO_ROOT / "cloudflare/workers/surfaceome_api/README.md"


def _catalog_intern_fields() -> set[str]:
    src = CATALOG_ROWS_JS.read_text(encoding="utf-8")
    return set(re.findall(r"\brow\.(intern\w*|intl)\s*=", src))


def test_internalization_catalog_fields_documented_everywhere() -> None:
    emitted = _catalog_intern_fields()
    assert {
        "intern",
        "intern_lit",
        "intern_lit_grade",
        "intern_summary",
        "intern_summary_source",
        "intl",
    } <= emitted, (
        f"Unexpected internalization fields in catalog_rows.js: {sorted(emitted)}"
    )

    doc_files = (
        ("meta.js", META_JS),
        ("viewer/app/api/endpoints.ts", ENDPOINTS_TS),
        ("viewer/public/surfaceome-api.skill.md", SKILL_MD),
        ("viewer/public/llms.txt", LLMS_TXT),
    )
    for label, path in doc_files:
        text = path.read_text(encoding="utf-8")
        missing = sorted(f for f in emitted if f"`{f}`" not in text)
        assert not missing, (
            f"{label} is missing documentation for catalog internalization "
            f"fields emitted by catalog_rows.js: {missing}"
        )
        assert "sequence" in text.lower() and "literature" in text.lower(), (
            f"{label} must distinguish sequence-prior `intern` from literature "
            "`intern_lit_grade`"
        )


def test_ortholog_none_labels_do_not_claim_no_ortholog() -> None:
    """`none` on mouse/cyno_ortholog_ecd includes 1:1 GLOB proteins (0-aa ECD)
    and 1:many/many:many immune families — never label it 'No mouse/cyno ortholog'."""
    src = ENUM_FIELDS_TS.read_text(encoding="utf-8")
    assert '"No mouse ortholog"' not in src, (
        "enum-fields.ts must not label mouse_ortholog_ecd='none' as 'No mouse ortholog'"
    )
    assert '"No cyno ortholog"' not in src, (
        "enum-fields.ts must not label cyno_ortholog_ecd='none' as 'No cyno ortholog'"
    )


def test_ortholog_docs_state_strict_one2one_scope() -> None:
    for label, path in (
        ("viewer/app/api/endpoints.ts", ENDPOINTS_TS),
        ("viewer/public/surfaceome-api.skill.md", SKILL_MD),
        ("viewer/public/llms.txt", LLMS_TXT),
        ("cloudflare/workers/surfaceome_api/README.md", WORKER_README),
    ):
        text = path.read_text(encoding="utf-8")
        assert "raw Compara" not in text, (
            f"{label} still describes /v1/orthologs as 'raw Compara'; it is "
            "filtered to strict ortholog_one2one + is_high_confidence = 1"
        )
        assert "ortholog_one2one" in text, (
            f"{label} must document the ortholog_one2one filter on /v1/orthologs"
        )


def test_row_schema_13_fields_and_docs_in_sync() -> None:
    catalog_src = CATALOG_JS.read_text(encoding="utf-8")
    rows_src = CATALOG_ROWS_JS.read_text(encoding="utf-8")
    m = re.search(r"row_schema:\s*(\d+),", catalog_src)
    assert m and int(m.group(1)) >= 14, "row_schema must be >= 14"
    assert re.search(r"//\s+v13 =", catalog_src), "missing v13 changelog comment in catalog.js"
    assert re.search(r"//\s+v14 =", catalog_src), "missing v14 changelog comment in catalog.js"
    # Both main and orphan row builders must emit stable IDs and intern_summary.
    assert rows_src.count("row.hgnc_id =") == 2
    assert rows_src.count("row.ensembl_gene =") == 2
    assert rows_src.count("row.intern_summary =") == 2
    assert rows_src.count("row.intern_summary_source =") == 2
    for label, path in (
        ("viewer/app/api/endpoints.ts", ENDPOINTS_TS),
        ("viewer/public/surfaceome-api.skill.md", SKILL_MD),
        ("viewer/public/llms.txt", LLMS_TXT),
    ):
        text = path.read_text(encoding="utf-8")
        for tok in (
            "data_release",
            "hgnc_id",
            "ensembl_gene",
            "intern_summary",
            "intern_summary_source",
            "mouse_ortholog_ecd_pct",
            "mouse_ortholog_full_pct",
            "mouse_ortholog_status",
        ):
            assert tok in text, f"{label} missing row_schema 13/14 documentation for {tok}"

    llms_text = LLMS_TXT.read_text(encoding="utf-8")
    assert "/v1/orthologs/" in llms_text, "viewer/public/llms.txt must list /v1/orthologs/{SYMBOL}"
    assert "pmid" in llms_text and "doi" in llms_text, (
        "viewer/public/llms.txt must document hydrated pmid/doi on evidence & internalization spans"
    )
