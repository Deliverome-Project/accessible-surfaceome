/*
 * Surface evidence and citation ledger types.
 */

import type { EvidenceGrade, ExpressionLevel, Species } from "./core";

// ============================================================
// Surface evidence
// ============================================================

export type MethodFamily =
  | "flow_cytometry"
  | "immunofluorescence"
  | "immunohistochemistry"
  | "mass_spec"
  | "biotinylation"
  | "glycoproteomics"
  | "proximity_labeling"
  | "fractionation"
  | "functional_surface_assay"
  | "other";

export type MethodSubclass =
  | "live_cell_flow"
  | "fixed_cell_flow"
  | "nonpermeabilized_IF"
  | "permeabilized_IF"
  | "IHC_membranous"
  | "surface_biotinylation"
  | "cell_surface_capture"
  | "N_glycoproteomics"
  | "plasma_membrane_fractionation"
  | "whole_cell_proteomics"
  | "unknown";

export type Permeabilization =
  | "live_cell"
  | "nonpermeabilized"
  | "permeabilized"
  | "fixed_unknown"
  | "unknown";

export type ExpressionSystem =
  | "endogenous"
  | "overexpression"
  | "knock_in_tag"
  | "mixed"
  | "unknown";

export type AntibodyKind =
  | "monoclonal"
  | "polyclonal"
  | "recombinant"
  | "unknown";

export type AntibodyEpitopeRegion =
  | "extracellular"
  | "intracellular"
  | "conformational"
  | "isoform_specific"
  | "unknown";

export type ValidationStrategy =
  | "genetic_KO"
  | "siRNA_knockdown"
  | "CRISPR_KO"
  | "orthogonal_method"
  | "ip_ms_pulldown"
  | "isoform_specific_KO"
  | "overexpression_reference"
  | "vendor_claim_only"
  | "none"
  | "unknown";

export type ValidationStrength =
  | "strong"
  | "moderate"
  | "weak"
  | "none"
  | "unknown";

export type AccessibilityRelevance =
  | "direct_surface_accessibility"
  | "supports_surface_localization"
  | "supports_membrane_association"
  | "expression_only"
  | "weak_or_ambiguous";

export type SurfaceClaimType =
  | "surface_accessible"
  | "plasma_membrane_localized"
  | "membrane_fraction_enriched"
  | "cell_junction_localized"
  | "apical_or_luminal"
  | "secreted_or_shed"
  | "intracellular_pool"
  | "unclear";

export type SampleType =
  | "primary_human_tissue"
  | "primary_human_cell"
  | "patient_sample"
  | "patient_derived_organoid"
  | "iPSC_derived"
  | "established_cell_line"
  | "xenograft"
  | "ex_vivo"
  | "unknown";

export type MeasurementType =
  | "RNA"
  | "bulk_protein"
  | "IHC_protein"
  | "single_cell_RNA"
  | "unknown";

export type ContradictionType =
  | "intracellular_pool"
  | "alternative_localization"
  | "secreted_only"
  | "cell_line_specific_absence"
  | "antibody_conflict"
  | "proteomics_conflict"
  | "isoform_conflict"
  | "other";

export type ContradictionSeverity = "high" | "moderate" | "low" | "unclear";

export interface AntibodyRef {
  name: string;
  clone: string | null;
  vendor: string | null;
  catalog: string | null;
  rrid: string | null;
  monoclonal_or_polyclonal: AntibodyKind;
  antibody_epitope_region: AntibodyEpitopeRegion;
  validation_strategy: ValidationStrategy;
  validation_strength: ValidationStrength;
  cross_reactivity_notes: string | null;
}

export interface ExpressionObservation {
  context: string;
  sample_type: SampleType;
  level: ExpressionLevel;
  /** Species the assay was run on. ``unspecified`` when the source
   *  doesn't say (most common); ``human`` is NOT the default —
   *  silently assuming human is how the old viewer mis-attributed
   *  mouse / rat expression measurements. */
  species?: Species;
  /** ``true`` when the agent inferred species from cell line /
   *  context (e.g. \"HEK293\" → human) rather than reading it
   *  verbatim. Lets the catalog filter out inferred-only rows. */
  species_inferred?: boolean;
  cited_evidence_ids: string[];
}

/**
 * Captures the construct details when a method panel measures an
 * exogenously expressed protein rather than the endogenous one. The
 * ``signal_peptide_source`` is load-bearing for the synthesizer's
 * evidence-grade rollup — a foreign (``exogenous``) SP forces
 * secretory-pathway entry regardless of the protein's native
 * trafficking, so the evidence is supportive-only rather than direct.
 */
export interface OverexpressionContext {
  /** ``native`` = construct uses the protein's own SP (or none was
   *  replaced); ``exogenous`` = a foreign leader was added (IgG
   *  kappa, preprotrypsin, BiP, melittin, …); ``unspecified`` =
   *  methods didn't mention the SP source. The synthesizer tiers
   *  ``exogenous`` below ``native``. */
  signal_peptide_source: "native" | "exogenous" | "unspecified";
  signal_peptide_detail: string | null;
  construct_tag: string | null;
  cell_line: string | null;
  cited_evidence_ids: string[];
}

export interface MethodObservation {
  method_family: MethodFamily;
  method_subclass: MethodSubclass;
  permeabilization: Permeabilization;
  expression_system: ExpressionSystem;
  /** Populated when ``expression_system`` is ``overexpression`` or
   *  ``mixed``. ``null`` for endogenous / knock-in / unknown
   *  systems. */
  overexpression: OverexpressionContext | null;
  antibodies: AntibodyRef[];
  accessibility_relevance: AccessibilityRelevance;
  surface_claim_type: SurfaceClaimType;
  expression_observations: ExpressionObservation[];
  cited_evidence_ids: string[];
}

export interface NonSurfaceExpression {
  context: string;
  sample_type: SampleType;
  measurement_type: MeasurementType;
  level: ExpressionLevel;
  cited_evidence_ids: string[];
}

// Audit trail of A1 ledger claims the methods builder rejected at the
// inclusion stage as receptor-engagement-as-soluble-ligand evidence —
// e.g. HMGB1 binding TREM-1 on monocytes. The protein is the soluble
// partner; the TM partner is the membrane component. These describe
// biology, not surface accessibility of this protein. Parallel to
// `non_surface_expression`; empty for records emitted before the
// inclusion filter landed.
export interface ExcludedClaim {
  evidence_id: string;
  /** Short ≤240-char rationale naming the receptor / partner the protein
   *  was binding (e.g. "HMGB1 binding TREM-1 on monocytes — soluble
   *  ligand engagement, not surface anchoring of HMGB1"). */
  reason: string;
}

export interface Contradiction {
  claim: string;
  contradiction_type: ContradictionType;
  severity_for_surface_accessibility: ContradictionSeverity;
  likely_explanation: string | null;
  cited_evidence_ids: string[];
}

// Per-claim stance map (5b.8) — structured per-claim accounting that
// backs the evidence_grade verdict alongside the prose rationale.
// Each row names one EvidenceClaim id + its stance + weight. Drives the
// derived Filters.n_supporting_claims_high_weight /
// n_contradicting_claims_high_weight catalog filter fields.
export type ClaimStance =
  | "supports_surface"
  | "contradicts_surface"
  | "tangential"
  | "expression_only";

export type ClaimWeight = "high" | "moderate" | "low";

export interface ClaimStanceRow {
  claim_id: string;
  stance: ClaimStance;
  weight: ClaimWeight;
  /** Optional ≤120-char qualifier (e.g. "antibody from non-KO-validated paper"). */
  note: string | null;
}

export interface SurfaceEvidence {
  evidence_grade: EvidenceGrade;
  grade_rationale: string;
  /** Per-claim stance map; empty for records emitted before 5b.8. */
  claim_stances: ClaimStanceRow[];
  methods: MethodObservation[];
  non_surface_expression: NonSurfaceExpression[];
  contradicting_evidence: Contradiction[];
  /** Audit trail of A1 ledger claims rejected at the methods-builder
   *  inclusion stage as receptor-engagement-as-soluble-ligand evidence.
   *  Empty for records emitted before the inclusion filter landed. */
  excluded_as_ligand_engagement: ExcludedClaim[];
}

// ============================================================
// Evidence ledger
// ------------------------------------------------------------
// PR23 round 5: the standalone `knowledge_gaps` block was
// dropped. Uncertainty signal now flows through
// `contradicting_evidence` (literature conflicts),
// `confidence` + `confidence_reasoning` (overall uncertainty,
// max 600 chars), `evidence_grade` + `grade_rationale`
// (evidence quality), and per-section `rationale` fields.
// ============================================================

export type EvidenceTier = "primary" | "secondary" | "tertiary";

/**
 * The Pydantic ``SourceRef`` is the audit-grade ledger shape; the
 * legacy convenience fields below (``pmid``, ``doi``, ``pmcid``,
 * ``journal``, ``authors``, ``year``) are kept for back-compat with
 * the older record format that didn't carry the structured
 * ``source_type`` / ``source_id`` pair. Viewer consumers should
 * prefer ``source_id`` (parse the prefix to recover the ID type)
 * and fall back to the legacy fields only for older records — see
 * the parsing helper in
 * ``viewer/components/surfaceome/EvidenceDrawer/EvidenceDrawer.tsx``.
 */
export interface SourceRef {
  // ---- v1.0.0 audit-grade fields (mirror Pydantic) ----
  source_type?: string;
  /** Format: ``"PMID:12345678"`` / ``"DOI:10.xx/yy"`` /
   *  ``"UniProt:P12345"`` / ``"PDB:2ABC"``. */
  source_id?: string;
  pmc_id?: string | null;
  url?: string | null;
  title?: string | null;
  retrieved_at?: string;
  /** Hash of fetched text at retrieval — tamper detection;
   *  audit-only, viewer doesn't render. */
  content_sha256?: string;
  publication_type?: string;
  /** Retraction-watch hit at retrieval time. Reserved for a future
   *  red "Retracted" badge in the EvidenceDrawer. */
  is_retracted?: boolean;
  retraction_checked_at?: string;
  license?: string;

  // ---- legacy convenience fields (back-compat for v0.x records) ----
  pmid?: string | null;
  doi?: string | null;
  pmcid?: string | null;
  journal?: string | null;
  authors?: string | null;
  year?: number | null;
}

export interface EvidenceSpan {
  /** Verbatim quote anchored to the source location (Pydantic field
   * name is ``quote``, NOT ``text`` — the older TS type drifted). */
  quote: string;
  source: SourceRef;
  section: string;
  figure_or_table_id?: string | null;
  quote_sha256?: string;
  char_offset?: number;
  normalized_source_sha256?: string;
}

/** NCBI citation metadata for one cited paper, served by
 *  `GET /v1/genes/{SYMBOL}/evidence` as the `papers` map (keyed by the same
 *  `source_id` the record's spans carry).
 *
 *  Why this isn't just `SourceRef.title`: the annotator writes
 *  `SourceRef.title` as a PLACEHOLDER equal to the id ("PMC:PMC6199259"),
 *  and the record schema has no author / journal / year fields at all. The
 *  real citation metadata lives in public D1's `paper_metadata` table and is
 *  joined in by the Worker at serve time, so every field here is nullable —
 *  a paper missing from the table (or the whole map missing, on the offline
 *  snapshot path) degrades to the bare accession. */
export interface PaperMetadata {
  source_id: string;
  pmid: string | null;
  pmc_id: string | null;
  doi: string | null;
  /** Article title, trailing period stripped. */
  title: string | null;
  /** Reader-facing byline: "Bock et al." / "Bock & Löhr" / "Bock". */
  authors_short: string | null;
  /** Every author in NCBI order ("Bock C", "Löhr F", …). */
  authors: string[] | null;
  n_authors: number | null;
  /** NLM journal abbreviation ("Sci Rep"). */
  journal: string | null;
  year: number | null;
}

/** `source_id` → citation metadata, as returned by the evidence endpoint.
 *  Absent entirely when the record was loaded from the committed snapshot
 *  fallback rather than the Worker. */
export type PaperMetadataMap = Readonly<Record<string, PaperMetadata>>;

export interface Evidence {
  evidence_id: string;
  claim: string;
  claim_type: string;
  evidence_tier: EvidenceTier;
  confidence: number;
  /** Pydantic schema carries ``SourceRef`` per-span (each EvidenceSpan
   * has its own ``source``); the top-level ``source`` here is kept
   * optional for back-compat with earlier records. New consumers
   * should read ``spans[i].source`` directly. */
  source?: SourceRef;
  spans: EvidenceSpan[];
  entailment_verified: boolean;
  /** Cross-planner duplicate marker. Populated by the orchestrator's
   *  post-promotion dedup pass when two ``Evidence`` records share
   *  the same ``(spans[0].source.source_id, spans[0].quote_sha256)``
   *  — i.e. A1 and A2 both extracted the same span from the same
   *  paper. Non-null = "this entry was folded onto the referenced
   *  canonical record". The duplicate IS kept in the ledger so
   *  per-builder citations still resolve to the exact id they used;
   *  the viewer's EvidenceLedgerCard collapses duplicates onto the
   *  canonical card so the reader sees ONE entry per unique source
   *  span (with both planner interpretations stacked). */
  duplicate_of?: string | null;
}

export interface SearchEntry {
  query: string;
  count?: number;
  notes?: string | null;
}
