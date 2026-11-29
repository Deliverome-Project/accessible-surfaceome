/**
 * Deep-dive filter taxonomy — shared by the catalog filter panel
 * (`components/CatalogTable/CatalogTable.tsx`) and the upload-compare
 * tool (`components/CompareTool/CompareTool.tsx`).
 *
 * 14 enum-valued fields + 9 boolean fields. Keys mirror `DeepDiveFilters`
 * in `lib/surfaceome.ts` and `DDF_KEYS` in the Worker
 * (`cloudflare/workers/surfaceome_api/src/index.js`); the enum value
 * lists come from the Python Literal definitions in
 * `src/accessible_surfaceome/tools/_shared/models.py`.
 *
 * `tooltipKey` indexes the `tooltips` map in `lib/tooltips.tsx` — the
 * same text bank the gene-page FiltersCard reads — so the language stays
 * consistent across the catalog chips, the gene-page pills, and the
 * compare tool's expandable detail.
 *
 * Extracted from CatalogTable in the compare-tool change so both
 * surfaces share one source of truth; extend here (and the Pydantic /
 * Worker / `DeepDiveFilters` shapes) when adding a field.
 */

export * from "./deep-dive-fields/types";
export * from "./deep-dive-fields/enum-fields";
export * from "./deep-dive-fields/bool-fields";
export * from "./deep-dive-fields/project";
