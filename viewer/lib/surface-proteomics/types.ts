/**
 * Domain types for published cell-surface proteomics studies (S3E8 compendium).
 */

export type ArmStatus =
  | "core"
  | "provisional"
  | "held"
  | "below_screen"
  | "annotation_selected"
  | "comparator"
  | "perturbed";

export type MethodClass = "intact_cell" | "fractionation";

export type CellGroup =
  | "blood_cancer"
  | "solid_cancer"
  | "immune"
  | "neural"
  | "stem_stromal"
  | "other_normal"
  | "multi";

export type TierCode = "canonical" | "likely" | "low" | "uncertain" | "no";

export type RawFlag =
  | "raw_public"
  | "raw_private_or_embargoed"
  | "processed_only"
  | "accession_invalid"
  | "raw_not_deposited";

export type PrefVerdict = "enriched" | "carryover" | "unclear";

export interface RawData {
  flag: RawFlag;
  repository?: string;
  accessions?: string[];
  url?: string;
}

export interface StudyArm {
  id: string;
  name: string;
  publication: string;
  first_author: string | null;
  /** "George et al. 2026", "A and B 2020" or "A 2020" (surname only), built
   *  from the PubMed author list; "et al." when the author count is unknown. */
  citation?: string | null;
  n_authors?: number | null;
  year: number | null;
  journal: string | null;
  title: string | null;
  pmid: string | null;
  doi: string | null;
  family: string;
  family_label: string;
  method_class: MethodClass;
  intact_cell_labeling: "yes" | "no";
  intact_cell_verified: boolean;
  sample: string | null;
  status: ArmStatus;
  /** For a `perturbed` arm: the arm whose baseline samples it departs from,
   *  the condition ("replicative senescence, …") and its class
   *  ("senescence", "infection", "genetic perturbation", …). */
  parent?: string | null;
  condition?: string | null;
  perturbation?: string | null;
  /** Why this dataset isn't Core ("author pre-filtered to …", "values are
   *  imputed …"); null for Core. Derived in the build, not free text. */
  status_reason?: string | null;
  admitted: boolean;
  n_proteins: number;
  reference_overlap: number | null;
  /** Which screen judged it: "auroc" (20% protein-list screen plus auto-calibrated
   *  within-dataset AUROC rescue on length-corrected amounts), "abundance" (legacy
   *  amount-share screen), or "count" (reference_overlap only). Absent on arms the
   *  screen doesn't apply to. */
  screen_basis?: "abundance" | "auroc" | "count" | null;
  abundance_share?: number | null;
  abundance_cutoff?: number | null;
  /** Within-table AUROC of the same length-corrected amounts for Canonical or Likely
   *  membership: whether the amounts rank surface proteins first. */
  abundance_auroc?: number | null;
  auroc_rescue_cutoff?: number | null;
  /** Counted through the AUROC rescue: under the amount cutoff, but its amounts rank
   *  Canonical or Likely proteins first (abundance_auroc >= auroc_rescue_cutoff). */
  auroc_rescued?: boolean;
  repository: string | null;
  repository_ids: string[];
  /** Where the raw instrument files are, from the S3E8 raw-data audit
   *  (an arm split from a parent study uses the parent's row). */
  raw_data?: RawData | null;
  /** This arm's tab in the shared study workbook (StudyIndex.study_list). */
  sheet_tab?: string | null;
  /** Curated cell-type group (CELL_GROUPS in the build script). */
  cell_group?: CellGroup;
  /** Cell-line names, for atlases whose table has one column per line. */
  lines?: string[];
  /** The dataset's own quantity measure (e.g. "LFQ intensity"), when it has one. */
  quant_unit?: string;
  /** How the per-protein value is summarized ("mean over the samples …"). */
  quant_note?: string;
  /** Proteins with a value, the denominator of the percentile. */
  n_quantified?: number;
}

export interface StudyIndex {
  generated_at: string;
  snapshot: string;
  source: string;
  n_shards: number;
  n_arms: number;
  n_publications: number;
  n_admitted_arms: number;
  n_admitted_publications: number;
  n_accessions: number;
  n_accessions_admitted: number;
  /** Registry ids the snapshot split into several arms → those arm ids. */
  aliases?: Record<string, string[]>;
  /** The shared study workbook: one tab per study arm. */
  study_list?: { name: string; url: string; sha256?: string };
  /** counted_detection_hist[k] = proteins detected in exactly k unique counted publications (k >= 1). */
  counted_detection_hist?: number[];
  /** Same over the deep-dived cohort including k = 0: "all" plus one per tier. */
  cohort_detection_hist?: Record<string, number[]>;
  /** Surface-preference provenance and validation (see the build script). */
  surface_preference?: {
    reference: string;
    min_surface_values: number;
    min_membrane_values: number;
    n_scored: number;
    auroc_canonical_vs_low_or_not: { vs_procan?: number; vs_membrane?: number };
  };
  /** Whole-lysate arms left out of the published data. */
  excluded_arms?: string[];
  arms: StudyArm[];
}

export interface PresenceEntry {
  /** Display symbol (may be empty when no catalog row exists). */
  s: string;
  /** 1 when the accession has a deep-dive gene page. */
  d: 0 | 1;
  /** Indices into `StudyIndex.arms`. */
  a: number[];
  /** HGNC approved full name, when HGNC cross-references the accession. */
  n?: string;
  /** How many of the five source databases list it (catalog `n_sources`). */
  v?: number;
  /** Deep-dive tier (the catalog's `deep_dive_tier`), deep-dived proteins only. */
  t?: TierCode;
  /** Per-line detection for atlases with `lines`: arm index → line indices. */
  l?: Record<string, number[]>;
  /** Quantity: arm index → [value in the arm's quant_unit, percentile 0-100
   *  within that arm]. Values aren't comparable across arms; percentiles are. */
  q?: Record<string, [number, number]>;
  /** Surface preference: [median percentile in counted surface datasets,
   *  median in membrane-fraction datasets or null, ProCan whole-proteome
   *  percentile or null]. Present only with enough quantified surface data. */
  p?: [number, number | null, number | null];
  /** ProCan whole-proteome percentile (any protein ProCan quantifies). */
  w?: number;
  /** Median percentile across membrane-fraction datasets (needs 3). */
  m?: number;
}

export type PresenceShard = Record<string, PresenceEntry>;

/** One source table. Linked only through a public URL (or the page it was
 *  downloaded from); otherwise the reader goes through the paper or deposit. */
export interface SourceFile {
  file?: string;
  sheet?: string | number;
  /** Archive (and nested archives) the file was read from. */
  archive?: string;
  url?: string;
  page?: string;
  repository_path?: string;
  /** Tables this one was rebuilt from, when it is a derived table. */
  derived_from?: SourceFile[];
  derivation?: string;
  note?: string;
  sha256?: string;
}

export interface SampleGroup {
  cell_type?: string;
  condition?: string;
  columns: string[];
  scale?: string;
  min_observed?: number;
  detection_floor?: number;
  replicate_kind?: string;
  use_for_membership?: boolean;
}

export interface Extraction {
  file?: string;
  accession_column?: string;
  gene_column?: string;
  filters?: string[];
  sample_groups?: SampleGroup[];
}

/** Per-arm methods and source detail (methods.json, keyed by arm id). */
export interface ArmMethods {
  method?: string;
  method_source?: string;
  beads?: string;
  lot?: string;
  instrument?: string;
  instrument_detail?: string;
  instrument_source?: string;
  cell_or_tissue?: string;
  sample_scope?: string;
  source_files?: SourceFile[];
  extractions?: Extraction[];
  parent_study?: string;
  annotation_filter?: string;
  filter_universe?: string;
  n_total_ids?: number;
  n_in_reference?: number;
  overlap_cutoff?: number;
  borderline_margin?: number;
  rationale?: string;
  target_species?: string;
  species_note?: string;
  n_species_excluded?: number;
  n_species_unresolved?: number;
}
