/*
 * Surfaceome core types — identifiers, cross-cutting enums, executive summary,
 * and filter facets (schema v1.0.0).
 */

// ============================================================
// Identifier + cross-cutting enums
// ============================================================

export interface GeneIdentifier {
  hgnc_symbol: string;
  hgnc_id: string;
  uniprot_acc: string;
  ncbi_gene_id: number;
  ensembl_gene: string;
  /** Canonical protein (ENSP) from the stable-ID cache. */
  ensembl_canonical_protein?: string | null;
}

export type TriageSignal =
  | "likely_accessible"
  | "possibly_accessible"
  | "unlikely"
  | "unknown";

export type SurfaceAccessibility =
  | "high"
  | "moderate"
  | "low"
  | "uncertain"
  /** Confident negative call — the deep-dive evidence says this
   *  protein is NOT meaningfully at the surface. Mirrors the triage
   *  ``verdict="no"`` end of the scale. */
  | "no";
export type Confidence = "high" | "moderate" | "low";
export type StateDependence = "low" | "moderate" | "high" | "unclear";

/**
 * Co-receptor surface-expression dependency. Mirrors the Python
 * ``CoreceptorDependency`` Literal at
 * ``src/accessible_surfaceome/tools/_shared/models.py``.
 */
export type CoreceptorDependency =
  | "required"
  | "modulatory"
  | "none"
  | "unknown";

/**
 * Reason taxonomy emitted by both the triage agent and the deep-dive
 * synthesizer. The synthesizer re-derives this from A1+A2 evidence
 * (not blindly copied from the triage). Mirrors the Python
 * ``TriageReason`` Literal at
 * ``src/accessible_surfaceome/tools/_shared/models.py``.
 */
export type TriageReason =
  | "classical_surface_receptor"
  | "gpi_anchored"
  | "multipass_with_exposed_loops"
  | "extracellular_face_protein"
  | "stable_complex_partner"
  | "cell_state_induced"
  | "tissue_restricted_surface"
  | "lysosomal_exocytosis"
  | "dual_localization"
  | "stable_surface_attachment"
  | "cytoplasmic"
  | "nuclear"
  | "mitochondrial_internal"
  | "endomembrane_resident"
  | "nuclear_envelope"
  | "inner_leaflet_anchored"
  | "secreted_only"
  | "pmhc_only_intracellular"
  | "other";

/**
 * Architecture (how the protein sits in the membrane). Orthogonal
 * to the new ``ProteinFamily`` axis (function). The previous
 * ``ion_channel`` and ``transporter`` values were dropped in the
 * SURFACE-Bind alignment (Balbi et al 2026, PMID 41604262) — those are now
 * ``ProteinFamily="transporter"`` paired with
 * ``Subcategory="multi_pass"``.
 */
export type Subcategory =
  | "single_pass_T1"
  | "single_pass_T2"
  | "multi_pass"
  | "GPCR"
  | "GPI_anchored"
  | "tetraspanin"
  | "other";

/**
 * Functional family. Mirrors SURFACE-Bind's four main classes
 * (Balbi et al 2026, PMID 41604262). Dropped
 * their bookkeeping ``unclassified`` / ``unmatched`` because those
 * reflect their mapping-pipeline state, not biology.
 */
export type ProteinFamily =
  | "receptor"
  | "enzyme"
  | "transporter"
  | "miscellaneous";

export type EvidenceGrade =
  | "direct_multi_method"
  | "direct_single_method"
  | "supportive_but_indirect"
  | "conflicting"
  | "weak";

export type EcdAccessibilityClass =
  | "large"
  | "moderate"
  | "small"
  | "minimal"
  | "none";

export type EvidenceDensity = "low" | "moderate" | "high";
export type ExpressionLevel = "high" | "moderate" | "low" | "absent";
export type ExpressionBreadth = "pan_tissue" | "broad" | "restricted" | "rare";
export type SurfaceSpecificity =
  | "surface_dominant"
  | "mixed"
  | "mostly_intracellular";

export type Severity = "high" | "moderate" | "low" | "unknown";
export type EvidenceStrength = "strong" | "moderate" | "weak" | "inferred";

export type Orientation = "extracellular" | "cytoplasmic";
export type OrthologyType = "one2one" | "one2many" | "many2many";

/** Species discriminator emitted by the v1.0.0 builders for any row
 *  that observed a measurement (expression, modulation, tissue).
 *  Mirrors the Pydantic ``Species`` Literal. */
export type Species =
  | "human"
  | "mouse"
  | "rat"
  | "macaque"
  | "dog"
  | "other"
  | "unspecified";

/**
 * Headline risks — slimmed from 11 → 5 after the post-design
 * redundancy audit. Each remaining value names a load-bearing risk
 * that isn't easily reconstructed from another structured field.
 *
 * Removed values + where their signal lives now:
 *   * ``ecd_too_small`` → ``filters.ecd_accessibility_class``
 *   * ``restricted_subdomain`` → ``accessibility_risks.restricted_subdomain.present``
 *   * ``antibody_validation_weak`` → ``surface_evidence.evidence_grade`` +
 *     per-row ``AntibodyRef.validation_strength``
 *   * ``low_endogenous_expression`` → derived
 *     ``filters.low_endogenous_expression``
 *   * ``ligand_unknown`` → ``filters.has_known_ligand`` (it's an
 *     orphan-receptor status, not a risk)
 *   * ``other`` → forbidden; raise the risk in
 *     ``executive_summary.one_paragraph`` instead
 */
export type HeadlineRisk =
  | "shed_form"
  | "secreted_form"
  | "co_receptor"
  | "epitope_masked"
  | "isoform_decoy";

export type TissueLevel =
  | "high"
  | "moderate"
  | "low"
  | "absent"
  | "mixed"
  | "unknown";

export type DiseaseContext =
  | "normal"
  | "tumor"
  | "tumor_adjacent"
  | "other_disease"
  | "mixed"
  | "unknown";

// ============================================================
// Executive summary + filter facets
// ============================================================

export interface ExecutiveSummary {
  one_paragraph: string;
  /** ONE sentence on WHEN and WHERE the protein is surface-accessible — the
   *  load-bearing §03 headline (A1.7). Optional for pre-A1.7 records. */
  accessibility_context_summary?: string;
  surface_accessibility: SurfaceAccessibility;
  evidence_grade_summary: EvidenceGrade;
  confidence: Confidence;
  state_dependence: StateDependence;
  /** Architecture axis (how the protein sits in the membrane). */
  subcategory: Subcategory;
  /** Function axis (SURFACE-Bind alignment), the model's high-level call.
   *  Orthogonal to ``subcategory``. Named ``llm_family`` to distinguish it
   *  from the deterministic ``hgnc_gene_groups`` / ``uniprot_family`` tags.
   *  Defaults to ``"miscellaneous"`` for back-compat with samples generated
   *  before the redesign. */
  llm_family: ProteinFamily;
  /** Deterministic, curator-assigned family tags attached by the
   *  orchestrator from the resolved ``IdentifierBundle`` — NOT model
   *  output. ``hgnc_gene_groups`` is HGNC's ``gene_group`` list;
   *  ``uniprot_family`` is the parsed UniProt SIMILARITY family. They
   *  sit beside ``llm_family`` so the reader can cross-check the
   *  model's high-level call against registry / curator ground truth.
   *  Both may be empty / null for genes the registries don't classify. */
  hgnc_gene_groups: string[];
  uniprot_family: string | null;
  /** Synthesizer's re-derived reason for the surface call. Reuses
   *  the ``TriageReason`` enum so the catalog can filter by the same
   *  vocabulary regardless of which agent emitted the reason. The
   *  synth re-derives from A1+A2 evidence; sometimes overrides the
   *  triage's own reason. */
  surface_call_reason: TriageReason;
  headline_risks: HeadlineRisk[];
  cited_evidence_ids: string[];
}

/** Coarse induction-context bucket for the catalog ``induction_trigger``
 *  filter — the dominant CellStateTrigger across a record's
 *  accessibility_modulation rows, grouped so the catalog can ask "show me
 *  stimulus-induced surface candidates" at one level instead of 18. Mirrors
 *  the Pydantic ``InductionTrigger`` Literal. */
export type InductionTrigger =
  | "none"
  | "oncogenic"
  | "immune"
  | "stress_hypoxia"
  | "cell_death"
  | "infection"
  | "other";

export interface Filters {
  surface_accessibility: SurfaceAccessibility;
  confidence: Confidence;
  subcategory: Subcategory;
  /** Mirror of ``executive_summary.state_dependence`` — promoted to
   *  Filters so the catalog can D1-filter on state-conditional
   *  candidates without joining through ``executive_summary``. */
  state_dependence: StateDependence;
  /** Mirror of ``executive_summary.surface_call_reason``. */
  surface_call_reason: TriageReason;
  /** Functional family rolled up from ``executive_summary.llm_family``. */
  llm_family: ProteinFamily;
  evidence_grade: EvidenceGrade;
  ecd_accessibility_class: EcdAccessibilityClass;
  evidence_density: EvidenceDensity;
  /** Unique-paper count behind the evidence list
   *  (`len({span.source.source_id for ev in evidence for span in spans})`).
   *  `null` on records annotated before schema 2.14.0 — the viewer's
   *  filter treats null as "unknown" (distinct from a real-zero
   *  measurement). The catalog endpoint surfaces a banded version
   *  (`n_papers_selected_band ∈ {low, moderate, high}`) computed
   *  from cohort percentiles. */
  n_papers_selected: number | null;
  /** TRUE pre-trim discovery corpus size — the EuropePMC + PubTator
   *  + gene2pubmed union BEFORE plan_trim_select picks any clips.
   *  Display-only on the viewer (no filter pill); gives readers
   *  context for whether a low n_papers_selected reflects an
   *  understudied gene or aggressive agent filtering. `null` for
   *  records annotated before this field landed; honest backfill
   *  needs a discover-only rerun. */
  n_papers_found: number | null;
  expression_level: ExpressionLevel;
  expression_breadth: ExpressionBreadth;
  surface_specificity: SurfaceSpecificity;
  has_shed_form: boolean;
  has_secreted_form: boolean;
  requires_coreceptor_for_expression: boolean;
  /** Full 4-value CoreceptorDependency enum mirror of
   *  ``accessibility_risks.co_receptor_requirements.surface_expression_dependency``.
   *  Alongside the existing ``requires_coreceptor_for_expression`` bool,
   *  which flattens ``"modulatory"`` into ``false``. */
  co_receptor_dependency: CoreceptorDependency;
  has_epitope_masking: boolean;
  has_restricted_subdomain: boolean;
  mouse_ortholog_ecd_pct_identity: number;
  cyno_ortholog_ecd_pct_identity: number;
  /** Derived (NOT agent-emitted): orchestrator sets this to ``true``
   *  iff ``expression_level ∈ {"low", "absent"}``. Replaces the
   *  now-dropped ``HeadlineRisk.low_endogenous_expression`` value —
   *  one canonical signal, the catalog filters on it. */
  low_endogenous_expression: boolean;
  /** Orphan-receptor status. ``true`` (the default) when a validated
   *  endogenous ligand is documented. ``false`` for orphan GPCRs /
   *  nuclear receptors / kinases. Replaces the now-dropped
   *  ``HeadlineRisk.ligand_unknown`` value; tractability signal for
   *  the catalog. */
  has_known_ligand: boolean;
  /** PR23 round 10: replaces the dropped LLM
   *  `has_paralog_cross_reactivity_risk` bool. Deterministic
   *  rollup `max(deterministic_features.paralogs[].ecd_pct_identity)`;
   *  `null` when the gene has no paralogs in Compara. Catalog
   *  readers filter on raw %identity instead of an LLM verdict. */
  max_paralog_ecd_pct_identity: number | null;
  n_term_extracellular: boolean;
  c_term_extracellular: boolean;
  /** Stance-map counts (5b.8) derived from
   *  ``surface_evidence.claim_stances`` by the orchestrator. Lets the
   *  catalog distinguish "conflicting grade with 1 contradiction →
   *  artifact-suspect" from "≥3 contradictions → real disagreement"
   *  without re-parsing grade_rationale prose. Defaults to 0 — old
   *  records (no stance map emitted) read as 0. */
  n_supporting_claims_high_weight: number;
  n_contradicting_claims_high_weight: number;
  /** Derived from ``surface_evidence.methods[]`` — true iff any
   *  MethodObservation has expression_system ∈ {overexpression, mixed}
   *  AND accessibility_relevance ∈ {direct_surface_accessibility,
   *  supports_surface_localization}. Signals "the gene has been shown
   *  to surface-localize in an OE context" — useful for filtering
   *  targets amenable to OE-based validation experiments. */
  overexpression_surface_localization_observed: boolean;
  /** Deep-block rollups promoted to top-level catalog facets — all
   *  deterministic, derived by the orchestrator in ``_derive_filters``.
   *  ``tumor_associated``: ≥1 ``biological_context.expression`` row in a
   *  tumor / tumor-adjacent context. ``induction_trigger``: dominant
   *  CellStateTrigger across ``accessibility_modulation`` rows, bucketed
   *  (``"none"`` when no modulation row carries one). ``has_live_cell_
   *  surface_evidence``: ≥1 ``surface_evidence.methods`` row showing direct
   *  surface accessibility on live/intact cells in an endogenous context. */
  tumor_associated: boolean;
  induction_trigger: InductionTrigger;
  has_live_cell_surface_evidence: boolean;
  /** Per-chip rationales — every catalog chip carries its "why".
   *  Four mirror the synthesizer's LLM-emitted rollups; two are
   *  orchestrator-composed for the derived booleans. Optional: records
   *  emitted before this field existed (genes not yet re-annotated)
   *  omit them, and the viewer renders the chip without an expansion.
   *  The other five chips (co-receptor, restricted-subdomain, shed,
   *  secreted, epitope-masking) carry their rationale in the deep
   *  ``accessibility_risks`` blocks, not here. */
  expression_level_rationale?: string;
  expression_breadth_rationale?: string;
  surface_specificity_rationale?: string;
  has_known_ligand_rationale?: string;
  low_endogenous_expression_rationale?: string;
  overexpression_surface_localization_observed_rationale?: string;
}
