/**
 * Catalog preset predicates.
 *
 * Each preset is a pure predicate over a `CatalogRow.deep_dive_filters`
 * payload — runs entirely client-side, no extra fetch. Rows without a
 * deep_dive_filters payload (the ~19k non-deep-dive genes) never match
 * any preset and are excluded when a non-"all" preset is active.
 *
 * The predicates mirror the Python audit logic at the same names
 * (v6 contract documented in the conversation thread):
 *   - canonical:        strictest tier, high-confidence surface shortlist
 *   - likely:           same shape, broader on evidence + topology
 *   - induced:          sub-bucket of likely — state-induced surface
 *                       (HSPA5-class)
 *   - cell_type_restricted: sub-bucket of likely — tissue-restricted
 *                       constitutive surface (KLK2-class)
 *
 * "Induced" further sub-splits by `induction_trigger`:
 *   - disease (oncogenic / cell_death / infection)
 *   - stress  (stress_hypoxia)
 *   - immune  (immune)
 * These sub-axes are NOT mutually exclusive with each other; a gene
 * with `induction_trigger=oncogenic` lands in `disease` only.
 */
import {
  DEEP_DIVE_ONLY_NOTE,
  INDUCTION_SUB_METADATA,
  PRESET_IMPLIED_FILTERS,
  PRESET_METADATA,
  type InductionSubKey,
  type PresetKey,
} from "./catalog-presets/presets";
import type { DeepDiveFilters } from "./surfaceome";

export {
  DEEP_DIVE_ONLY_NOTE,
  PRESET_IMPLIED_FILTERS,
  type InductionSubKey,
  type PresetKey,
};

const INDUCTION_NON_NONE = new Set([
  "oncogenic",
  "immune",
  "stress_hypoxia",
  "cell_death",
  "infection",
]);

/**
 * Structural-surface reason codes that carry a strong enough surface prior to
 * admit a `weak`-graded gene into Likely (the `weakStructuralGradeOk` carve-out
 * in passesLikely). These are the reasons where surface membership is
 * structurally unambiguous — a classical single-/multi-pass receptor, a GPI
 * anchor, or a constitutively-surface tissue-restricted protein — so a `weak`
 * LITERATURE grade reflects thin coverage, not genuine doubt about whether the
 * protein reaches the surface. Confirmed against the protocadherin / SLAM /
 * butyrophilin / platelet-GPV false-negative cohort (all `weak` + moderate
 * accessibility + one of these reasons). Deliberately EXCLUDES the ambiguous
 * reasons (dual_localization, cell_state_induced, endomembrane_resident,
 * inner_leaflet_anchored, cytoplasmic, secreted_only, …) where a weak grade
 * genuinely could mean the surface pool is unproven.
 */
const STRUCTURAL_SURFACE_REASONS = new Set([
  "classical_surface_receptor",
  "multipass_with_exposed_loops",
  "gpi_anchored",
  "tissue_restricted_surface",
]);

/**
 * Canonical = strictest tier. Direct surface evidence (`direct_multi_method`
 * or `direct_single_method`), OR `supportive_but_indirect` when
 * `primary_compartment === "plasma_membrane"` (non-PM primary compartments —
 * e.g. `secreted`, `ER`, `other` — require direct evidence; `weak` and
 * `conflicting` are always excluded), high or moderate confidence,
 * surface-dominant or mixed (not mostly intracellular), and low /
 * moderate / unclear state-dependence (or high state-dependence with at
 * least moderate expression). The reader's "default shortlist of
 * high-confidence surface targets."
 *
 * Drops the ECD filter that earlier versions imposed — the small-vs-
 * large-ECD distinction is an antibody-design refinement, not a
 * surface-membership signal, and was burying claudins-class proteins
 * (CLDN18.2) whose small ECD loops are legitimately surface and
 * legitimately targetable (zolbetuximab is approved against
 * Claudin-18.2). State-dependence accepts `unclear` because the
 * synthesizer's contract is "unclear ≠ excluded"; the value lands
 * when the deep-dive can't confidently call low vs high.
 *
 * Evidence gate is two-part. (1) A grade FLOOR: `effectiveEvidenceGrade`
 * must be `direct_multi_method` or `direct_single_method`, OR
 * `supportive_but_indirect` when `primary_compartment === "plasma_membrane"`;
 * `weak` and `conflicting` are held out of Canonical. Proteins whose primary
 * compartment is NOT the plasma membrane (`secreted`, `ER`, `other`, etc. —
 * e.g. FN1, PCSK9, COL6A3, C3, HHIP) must clear `direct_*` to reach
 * Canonical; indirect/context-only evidence routes them to Likely instead,
 * while preserving textbook plasma-membrane receptors (TGFBR1, TLR1, EFNA5)
 * whose 20-paper sample lacks a fresh live-cell assay and keeping
 * direct-evidence non-PM proteins (LY96, LPL, GLIPR1, BACE2). (2) Above that
 * floor the real quality bar is the synthesizer's overall `confidence` ruling
 * (`high` / `moderate`), NOT the deterministic A1-only `evidence_grade` —
 * that grade scores an empty A1 (direct-method) ledger low even when the
 * surface call rests on rich A2 (biological-context) evidence, so
 * `confidence` is what certifies the call above the floor. Fixing
 * evidence_grade at source is tracked in issue #131.
 *
 * State-dependence is NOT a hard exclusion: a `state_dependence='high'`
 * gene still qualifies as long as it is at least moderately expressed
 * (`expression_level ∈ {moderate, high}`). This gates on the expression
 * LEVEL directly rather than the derived `low_endogenous_expression`
 * boolean the earlier rule used — that boolean folds in expression
 * BREADTH (it flags a `moderate`-but-tissue-restricted gene as
 * low-endogenous), which then demoted validated targets that surface on
 * a specific lineage. Breadth is a therapeutic-window property (low
 * off-target burden is *good*), not a surface-membership signal: a
 * restricted, moderately-expressed target (CTLA4, 4-1BB — moderate on a
 * specific T-cell lineage, both validated antibody targets) is exactly
 * the kind of confidently-surface protein Canonical should certify.
 * Tissue restriction is surfaced by the `cell_type_restricted` facet and
 * induction by the `induced` facet, so a Canonical gene can still carry
 * an induced/restricted chip (CTLA4 → tier `canonical`, facet `induced`).
 * Only genuinely low/absent-baseline genes (`expression_level ∈ {low,
 * absent}`) that surface only when induced are held out of Canonical.
 * Canonical certifies *is* it surface (the five evidence/verdict gates);
 * *when* and *where* are the state_dependence + breadth facets. The
 * disjunct is additive — it only admits high-state-dependence genes,
 * never drops a low/moderate one.
 */
export function passesCanonical(f: DeepDiveFilters): boolean {
  const g = effectiveEvidenceGrade(f);
  const gradeOk =
    g === "direct_multi_method" ||
    g === "direct_single_method" ||
    (g === "supportive_but_indirect" &&
      (f.primary_compartment == null ||
        f.primary_compartment === "plasma_membrane"));
  return (
    // Canonical = classical BROAD surface proteins. Tissue-restricted AND
    // lysosomal-exocytosis are non-classical surfacing → routed to Likely +
    // their facet, never the broad Canonical shortlist. (State/induced
    // facets still overlay Canonical; only these two reasons are hard
    // exclusions here.)
    f.surface_call_reason !== "tissue_restricted_surface" &&
    f.surface_call_reason !== "lysosomal_exocytosis" &&
    // Evidence FLOOR: direct_* always passes; `supportive_but_indirect` passes
    // only when `primary_compartment === "plasma_membrane"` (non-PM proteins
    // like FN1/PCSK9/C3/HHIP route to Likely without direct evidence). `weak`
    // and `conflicting` are always held out.
    gradeOk &&
    (f.confidence === "high" || f.confidence === "moderate") &&
    (f.surface_specificity === "surface_dominant" ||
      f.surface_specificity === "mixed") &&
    ((f.state_dependence === "low" ||
      f.state_dependence === "moderate" ||
      f.state_dependence === "unclear") ||
      f.expression_level === "moderate" ||
      f.expression_level === "high") &&
    (f.surface_accessibility === "high" ||
      f.surface_accessibility === "moderate") &&
    (f.evidence_density === "high" || f.evidence_density === "moderate")
  );
}

/**
 * The evidence grade the tiers gate on: the synthesizer's holistic
 * `evidence_grade_summary` (what the gene page displays), falling back to the
 * deterministic A1-only `evidence_grade` when the summary is absent (older
 * records / before the Worker ships the ddf field). The deterministic grade
 * under-calls genes whose surface call rests on rich A2 context (MC2R, EFNA5:
 * deterministic `weak` but summary `supportive`), so gating on the summary
 * keeps the tiers consistent with what the gene page shows.
 */
export function effectiveEvidenceGrade(f: DeepDiveFilters) {
  return f.evidence_grade_summary ?? f.evidence_grade;
}

/**
 * Discovery-corpus size below which the deep dive rarely reaches a confident
 * (canonical) call — so a below-canonical verdict may be an evidence gap, not
 * biology. Empirical (PR #130, 5,130 cohort): canonical rate ~1-5% below 75
 * papers, 18% in 75-100, vs 47% at 150-200 and ~60% above 200 — inflection at
 * ~100 (≈ bottom 20% of the discovery distribution; median ≈ 220).
 */
export const LOW_LIT_PAPERS_MAX = 100;

/**
 * Badge — NOT a tier preset (kept out of PRESETS). Flags a gene whose surface
 * evidence is thin: a small discovery corpus (`n_papers_found <
 * LOW_LIT_PAPERS_MAX`) AND an external surface-DB call predicts it surface — an
 * under-studied surface candidate worth a re-dive.
 *
 * INDEPENDENT of the tier presets: it is NOT scoped to non-canonical genes, so
 * it can co-occur with Canonical / Likely / etc. under the multi-select toggle
 * (a well-studied gene simply won't carry it). This orthogonality is why it
 * lives outside PRESETS.
 *
 * `dbSurfacePositive` is wired to UniProt under the **SurfaceBench-optimized
 * cutoff** (TM>0 OR signal peptide OR strict subcellular term) — the rule
 * under which UniProt outperformed the other surface databases on our
 * gold-standard positive controls, and the rule the figures and the paper
 * score membership on. It previously read the NATIVE flag, which made the
 * live badge disagree with the published numbers. Passed as an argument because the DB call is a
 * candidate-universe flag in the 5-DB strip, NOT part of the deep-dive
 * `filters`. Missing `n_papers_found` → not flagged. Mirror of
 * catalog_presets.is_low_literature_surface.
 */
export function isLowLiteratureSurface(
  f: DeepDiveFilters,
  dbSurfacePositive: boolean,
): boolean {
  const n = f.n_papers_found;
  if (n == null) return false;
  return dbSurfacePositive && n < LOW_LIT_PAPERS_MAX;
}

/**
 * Likely = broader shortlist. Adds `supportive_but_indirect` evidence,
 * `mostly_intracellular` specificity (proteins like SRC that surface
 * via lysosomal-exocytosis or HMGB1 via DAMP-release), and
 * `high` / `unclear` / null state-dep.
 *
 * Drops the ECD filter for the same reason Canonical did — ECD-size is
 * a downstream antibody-design refinement, not a surface-membership
 * signal. Inner-leaflet false positives (LYN, BAX) are still excluded
 * here because they fail OTHER filters: LYN has `evidence_grade=weak`
 * AND `surface_accessibility=no`; BAX has `evidence_grade=weak` AND
 * `surface_accessibility=no`. IZUMO4 (secreted-only) fails the same
 * way. So the ECD gate was load-bearing only for biology, never for
 * defending against the inner-leaflet bucket — removing it doesn't
 * leak SRC-class-but-actually-intracellular calls.
 */
export function passesLikely(f: DeepDiveFilters): boolean {
  const g = effectiveEvidenceGrade(f);
  const gradeFloorOk =
    g === "direct_multi_method" ||
    g === "direct_single_method" ||
    g === "supportive_but_indirect";
  // Structural-surface carve-out: a `weak`-graded gene still qualifies when
  // the deep dive assigned it a structurally-unambiguous surface reason
  // (classical receptor / multipass-with-exposed-loops / GPI / tissue-
  // restricted surface). For these the weak grade is a literature-coverage
  // artifact, not doubt about surface membership — this is what rescues the
  // protocadherin / SLAM / butyrophilin / platelet-GPV false-negatives. The
  // remaining gates (specificity, moderate+ accessibility, state) still apply,
  // so a structurally-tagged gene the deep dive judged low-accessibility or
  // intracellular is NOT admitted. Canonical is unaffected — it gates on the
  // grade floor directly, so `weak` genes never reach Canonical.
  const weakStructuralOk =
    g === "weak" && STRUCTURAL_SURFACE_REASONS.has(f.surface_call_reason);
  if (!gradeFloorOk && !weakStructuralOk) {
    return false;
  }
  if (
    f.surface_specificity !== "surface_dominant" &&
    f.surface_specificity !== "mixed" &&
    f.surface_specificity !== "mostly_intracellular"
  ) {
    return false;
  }
  // Accessibility FLOOR: moderate+ (same as Canonical). A `low`
  // surface-accessibility call — the "Surface likelihood: Low" pill on the
  // gene page — means the deep dive judged the accessible epitope hard to
  // reach; those genes drop to the below-Likely `low` tier rather than the
  // Likely shortlist. `uncertain` / `no` are likewise excluded.
  if (
    f.surface_accessibility !== "high" &&
    f.surface_accessibility !== "moderate"
  ) {
    return false;
  }
  // state_dependence allows null (older 1.1.0 records that didn't
  // populate the field) — keep permissive.
  const sd = f.state_dependence;
  if (
    sd !== null &&
    sd !== undefined &&
    sd !== "low" &&
    sd !== "moderate" &&
    sd !== "high" &&
    sd !== "unclear"
  ) {
    return false;
  }
  return true;
}

/**
 * Likely-ONLY = the Likely tier MINUS Canonical. This is what the "Likely"
 * catalog preset chip filters to, so that under multi-select the Canonical and
 * Likely chips are DISJOINT selectable bands whose union is the full Likely
 * tier (Canonical ⊂ Likely by construction — every canonical gene also passes
 * passesLikely). Select both chips to reconstitute the whole tier.
 *
 * Deliberately NOT the same as `passesLikely`: the tier-assignment helper
 * `deepDiveTier` and the Figure-5 buckets still use the full `passesLikely`
 * (they assign canonical genes tier=canonical by precedence, so no double
 * count). Only the preset chip narrows to the exclusive band.
 */
export function passesLikelyOnly(f: DeepDiveFilters): boolean {
  return passesLikely(f) && !passesCanonical(f);
}

/**
 * Cell-state induced = surface presentation depends on cell state
 * (stress, activation, oncogenic transformation, etc.). Matches via
 * EITHER `surface_call_reason ∈ {cell_state_induced,
 * lysosomal_exocytosis}` (the v2 schema's explicit induced-surface
 * signals) OR `induction_trigger != "none"` (the field schema-1.1.0
 * records like HSPA5 actually populate — the surface_call_reason
 * field is null on the older schema).
 *
 * State-dep accepts `moderate` (not high-only): moderate state-
 * dependence still indicates state-modulation; the TROP2-class
 * cancer-overexpression records that the synthesizer rates "moderate"
 * legitimately belong here. Accepts null + unclear too so older
 * records / undecided calls don't drop out.
 *
 * `dual_localization` is intentionally NOT in the reason set — it
 * just means "found in two compartments concurrently," not "the
 * surface fraction is state-induced." A constitutively dual-
 * localized protein (cell-surface AND Golgi at steady state, no
 * state-driven shuttle) would false-positive into Induced. The
 * induced semantic comes from state_dep + induction_trigger; if a
 * dual-localized record IS state-driven, those two gates already
 * catch it (TGOLN2 lands via `induction_trigger=infection`, not
 * via its `dual_localization` reason).
 */
export function passesInduced(f: DeepDiveFilters): boolean {
  if (!passesLikely(f)) return false;
  const sd = f.state_dependence;
  if (
    sd !== null &&
    sd !== undefined &&
    sd !== "moderate" &&
    sd !== "high" &&
    sd !== "unclear"
  ) {
    return false;
  }
  // PRIMARY (and only) gate: the surface_call_reason must itself say the
  // surface pool is state-gained. The old `induction_trigger` disjunct
  // over-counted 5x (2,127) because 'oncogenic' ≈ tumor_associated (99%
  // overlap), sweeping in constitutively-surface receptors that merely
  // correlate with cancer. Restricting to the reason code drops it to ~407
  // genuinely state-induced genes. The trigger axis remains as the sub-chips.
  return (
    f.surface_call_reason === "cell_state_induced" ||
    f.surface_call_reason === "lysosomal_exocytosis"
  );
}

/**
 * Cell-type restricted = constitutively surface on specific cell types,
 * absent on others (KLK2 in prostate; PRSS family in pancreatic).
 * Distinct from cell-state-induced: different cell types vs same cell
 * across states.
 */
export function passesCellTypeRestricted(f: DeepDiveFilters): boolean {
  if (!passesLikely(f)) return false;
  if (f.state_dependence !== "moderate" && f.state_dependence !== "high") {
    return false;
  }
  return f.surface_call_reason === "tissue_restricted_surface";
}

export type DeepDiveTier = "canonical" | "likely" | "low" | "uncertain" | "no";
export type DeepDiveFacet = "induced" | "cell_type_restricted" | null;

/**
 * Resolve a record's single deep-dive tier + optional sub-facet — the same
 * five-tier spectrum the catalog and Figure 5 use, so the gene page reads the
 * same classification. Mirrors the precedence in build_figure_tsvs
 * `_dd_assign_bucket`: canonical (strictest) first; then the below-likely lean
 * split by the tentative surface_accessibility call; then likely with its
 * cell-type / cell-state sub-facet.
 *
 * The facet (Cell-state induced / Cell-type restricted) is surfaced whenever
 * its predicate holds — including on canonical genes (the figures bucket
 * canonical separately, but on the detail page it's useful to show that a
 * canonical target is also state-induced, e.g. TMEM123).
 */
export function deepDiveTier(f: DeepDiveFilters): {
  tier: DeepDiveTier;
  facet: DeepDiveFacet;
} {
  const facet: DeepDiveFacet = passesCellTypeRestricted(f)
    ? "cell_type_restricted"
    : passesInduced(f)
      ? "induced"
      : null;
  if (passesCanonical(f)) return { tier: "canonical", facet };
  if (passesLikely(f)) return { tier: "likely", facet };
  const acc = f.surface_accessibility;
  if (acc === "uncertain") return { tier: "uncertain", facet: null };
  if (acc === "low" || acc === "moderate") return { tier: "low", facet: null };
  return { tier: "no", facet: null };
}

/** Induction sub-axes — only meaningful when Induced is active.
 *  Cancer is its own bucket (induction_trigger=oncogenic) so it
 *  doesn't drown the Disease bucket; Disease is non-oncogenic
 *  disease state (cell death / infection). */
export function passesInductionCancer(f: DeepDiveFilters): boolean {
  return f.induction_trigger === "oncogenic";
}
export function passesInductionDisease(f: DeepDiveFilters): boolean {
  return (
    f.induction_trigger === "cell_death" ||
    f.induction_trigger === "infection"
  );
}
export function passesInductionStress(f: DeepDiveFilters): boolean {
  return f.induction_trigger === "stress_hypoxia";
}
export function passesInductionImmune(f: DeepDiveFilters): boolean {
  return f.induction_trigger === "immune";
}

const PRESET_PREDICATES: Record<PresetKey, (f: DeepDiveFilters) => boolean> = {
  all: () => true,
  canonical: passesCanonical,
  likely: passesLikelyOnly,
  induced: passesInduced,
  cell_type_restricted: passesCellTypeRestricted,
};

const INDUCTION_SUB_PREDICATES: Record<
  InductionSubKey,
  (f: DeepDiveFilters) => boolean
> = {
  cancer: passesInductionCancer,
  disease: passesInductionDisease,
  stress: passesInductionStress,
  immune: passesInductionImmune,
};

/** Single-source-of-truth registry consumed by the toolbar. Ordered the
 *  way the chips render — strictest tier first. */
export const PRESETS: ReadonlyArray<{
  key: PresetKey;
  label: string;
  description: string;
  predicate: (f: DeepDiveFilters) => boolean;
}> = PRESET_METADATA.map((m) => ({
  ...m,
  predicate: PRESET_PREDICATES[m.key],
}));

export const INDUCTION_SUBS: ReadonlyArray<{
  key: InductionSubKey;
  label: string;
  description: string;
  predicate: (f: DeepDiveFilters) => boolean;
}> = INDUCTION_SUB_METADATA.map((m) => ({
  ...m,
  predicate: INDUCTION_SUB_PREDICATES[m.key],
}));

void INDUCTION_NON_NONE;
