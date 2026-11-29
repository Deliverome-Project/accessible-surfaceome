/**
 * Experimental-structure selection and loading for the structure viewer.
 *
 * Lives outside `StructureViewer.tsx` so the cohort audit
 * (`scripts/audit-structures.ts`) runs exactly the code the viewer runs:
 * the PDBe `best_structures` pick, the RCSB download with its mmCIF
 * fallback, the chain resolution and the UniProt→author projection. An
 * audit that re-implemented any of these would drift from the viewer and
 * stop catching the failures it exists to catch (9V8W shipped a 404
 * because nothing exercised the RCSB path across the cohort).
 */
export * from "./experimental-structure/selection-and-fetch";
export * from "./experimental-structure/projection";
