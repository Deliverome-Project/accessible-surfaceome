/*
 * Surfaceome record types — schema v1.0.0.
 * ------------------------------------------------------------
 * Mirrors the planned v1.0.0 `SurfaceomeRecord` Pydantic schema
 * (docs/plans/2026-05-13-deep-dive-redesign-surface-accessibility.md).
 * The v1.0.0 record is split into:
 *
 *   * `deterministic_features` — orchestrator-prefetched blocks
 *     (AlphaFold DB, Ensembl Compara orthologs+paralogs, DeepTMHMM
 *     canonical+isoform topologies). Each block stamps source /
 *     license / attribution / tool_version so the viewer can build
 *     the Data Sources footer mechanically.
 *   * LLM-emitted synthesis sections (executive_summary, filters,
 *     surface_evidence, biological_context, accessibility_risks,
 *     knowledge_gaps, evidence ledger).
 *
 * Breaking change from v0.5.0: top-level fields, names, and enums
 * are entirely new. Per-gene JSONs that don't carry
 * `schema_version: "1.0.0"` won't typecheck and shouldn't be served.
 */

export * from "./surfaceome-types/core";
export * from "./surfaceome-types/deterministic";
export * from "./surfaceome-types/evidence";
export * from "./surfaceome-types/biology";
export * from "./surfaceome-types/risks";
export * from "./surfaceome-types/record";
