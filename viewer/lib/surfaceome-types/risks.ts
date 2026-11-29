/*
 * Accessibility risk types — shed/secreted forms, restricted subdomains,
 * co-receptor requirements, ECD size, epitope masking, and homo-oligomerization.
 */

import type { EcdAccessibilityClass, EvidenceStrength, Severity } from "./core";

// ============================================================
// Accessibility risks
// ------------------------------------------------------------
// PR23 round 10 dropped the LLM `paralog_assessment: list[ParalogRisk]`
// block entirely. Per-antibody cross-reactivity behavior is captured
// in `AntibodyRef.cross_reactivity_notes` (§1 surface evidence);
// the gene-family prior is captured by the deterministic
// `filters.max_paralog_ecd_pct_identity` rollup. The §4 Paralogs
// card now renders the Compara table only.
// ============================================================

export interface ShedForm {
  present: boolean;
  severity: Severity;
  evidence_strength: EvidenceStrength;
  mechanism: string | null;
  sheddase_if_known: string | null;
  rationale: string;
  cited_evidence_ids: string[];
}

export type SecretedSource =
  | "alternative_splicing"
  | "proteolytic"
  | "both"
  | "unknown";

export interface SecretedForm {
  present: boolean;
  severity: Severity;
  evidence_strength: EvidenceStrength;
  ratio_to_membrane: number | null;
  source: SecretedSource | null;
  rationale: string;
  cited_evidence_ids: string[];
}

export type RestrictedSubdomainKind =
  | "apical"
  | "junctional"
  | "ciliary"
  | "synaptic"
  | "raft"
  | "basolateral"
  | "other"
  | "unknown";

export interface RestrictedSubdomain {
  present: boolean;
  domain: RestrictedSubdomainKind;
  severity: Severity;
  evidence_strength: EvidenceStrength;
  rationale: string;
  cited_evidence_ids: string[];
}

export type CoReceptorDependency = "required" | "modulatory" | "none" | "unknown";
export type CoReceptorEvidenceBasis =
  | "co_expression_only"
  | "trafficking"
  | "knockout"
  | "mixed";

export interface CoReceptorRequirements {
  surface_expression_dependency: CoReceptorDependency;
  partners: string[];
  evidence_basis: CoReceptorEvidenceBasis;
  rationale: string;
  cited_evidence_ids: string[];
}

export interface EcdSizeAssessment {
  ecd_accessibility_class: EcdAccessibilityClass;
  rationale: string;
  cited_evidence_ids: string[];
}

export type EpitopeMaskingMechanism =
  | "glycan"
  | "partner"
  | "oligomerization"
  | "conformational"
  | "cleaved"
  | "none";

export type EpitopeMaskingSeverity = "high" | "moderate" | "low" | "none";

export interface EpitopeMasking {
  /** PR23 round 6: upgraded from a single value to a list so
   *  multi-mechanism cases (GRP78: glycan + partner; GPR75:
   *  glycan + conformational; CD81: partner + oligomerization)
   *  don't collapse to one value. `oligomerization` is the HOMO
   *  self-association axis (homodimer / homo-oligomer interface),
   *  distinct from `partner` (a second protein) and `conformational`
   *  (a monomer state). Empty list means no mechanism documented;
   *  `["none"]` is the explicit "no masking" call. */
  mechanism: EpitopeMaskingMechanism[];
  severity: EpitopeMaskingSeverity;
  evidence_strength: EvidenceStrength;
  rationale: string;
  cited_evidence_ids: string[];
}

/**
 * Risk-side view of the Schweke 2024 AF2 homo-oligomer prediction
 * (PMID 38325366), populated by the v2 orchestrator from
 * `deterministic_features.homo_oligomerization`. Rendered as a sibling
 * chip to `epitope_masking` so the reader can scan the deterministic
 * AF2 signal independently from the LLM-emitted masking mechanism.
 *
 * Severity is derived from cyclic-symmetry order N: `<=2` → `low`,
 * `3..7` → `moderate`, `8..24` → `high`, `null` → `unknown`. Optional
 * field — older records emitted before this chip existed validate
 * with `homo_oligomerization_prediction` absent.
 */
export interface HomoOligomerizationPredictionRisk {
  /** `true` iff Schweke flagged the protein in the positive refset.
   *  Mirrors `HomoOligomerizationFeatures.is_homo_oligomer`. */
  present: boolean;
  /** Cyclic-symmetry order N. Null when `present=false` or Schweke
   *  flagged a dimer but didn't reconstruct higher-order. */
  stoichiometry?: number | null;
  /** Derived from `stoichiometry` deterministically — the viewer
   *  reads this directly for the chip color. */
  severity: Severity;
  /** Schweke `nodiso3` flag: the predicted homomer is ECD-only.
   *  Important context — the soluble ECD IS the dimerizing surface. */
  is_ecd_only: boolean;
  /** Default `"Schweke 2024 (PMID 38325366)"`. */
  source: string;
  /** Empty by default — this is a deterministic AF2 prediction, not
   *  a literature-anchored claim. Kept for shape consistency with
   *  the other accessibility-risk blocks. */
  cited_evidence_ids: string[];
}

export interface AccessibilityRisks {
  shed_form: ShedForm;
  secreted_form: SecretedForm;
  restricted_subdomain: RestrictedSubdomain;
  co_receptor_requirements: CoReceptorRequirements;
  ecd_size_assessment: EcdSizeAssessment;
  epitope_masking: EpitopeMasking;
  /** Deterministic AF2 homo-oligomer prediction (Schweke 2024)
   *  rendered as a sibling chip to `epitope_masking`. Optional —
   *  null/absent on records emitted before this chip existed. */
  homo_oligomerization_prediction?: HomoOligomerizationPredictionRisk | null;
}
