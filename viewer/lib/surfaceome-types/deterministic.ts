/*
 * Deterministic feature types — topology, orthologs, paralogs, AFDB structure,
 * SURFACE-Bind MaSIF patches, and Schweke AF2 homo-oligomerization.
 */

import type { Orientation, OrthologyType } from "./core";

// ============================================================
// Deterministic features
// ============================================================

export interface CanonicalTopology {
  tm_helix_count: number;
  n_terminal_orientation: Orientation;
  c_terminal_orientation: Orientation;
  signal_peptide_length: number;
  ecd_length_residues: number;
  icd_length_residues: number;
  per_residue_topology: string;
  /** AA sequence the per_residue_topology indexes 1:1 (A1.8). */
  sequence?: string | null;
  tool_version: string;
  retrieved_at: string;
}

/**
 * Mirrors the Pydantic ``IsoformTopology`` class verbatim — the same
 * Python class is used in two slots: ``canonical_topology`` and each
 * entry of ``isoform_topologies[]``. The TS schema previously had a
 * separate ``CanonicalTopology`` interface that omitted
 * ``c_terminal_orientation``; that field has now been added here so
 * both slots type-check identically.
 */
export interface IsoformTopology {
  isoform_id: string;
  uniprot_acc: string;
  tm_helix_count: number;
  n_terminal_orientation: Orientation;
  c_terminal_orientation: Orientation;
  signal_peptide_length: number;
  ecd_length_residues: number;
  icd_length_residues: number;
  per_residue_topology: string;
  /** AA sequence the per_residue_topology indexes 1:1 (A1.8). */
  sequence?: string | null;
  tool_version: string;
  retrieved_at: string;
  // Sequence identity of an alternative isoform against this protein's own
  // canonical sequence (BLOSUM62 global alignment over the shorter length).
  // Null on the canonical row itself and on records predating the identity
  // sweep; ecd_pct_identity_to_canonical is also null when the protein has no
  // extracellular residues (e.g. SRC — a GLOB intracellular kinase).
  full_length_pct_identity_to_canonical?: number | null;
  ecd_pct_identity_to_canonical?: number | null;
  ecd_pct_similarity_to_canonical?: number | null;
  /** ``per_residue_topology`` re-indexed onto the canonical coordinate axis
   *  (length == canonical sequence length), so the topology bar can render on
   *  a shared axis and line homologous features up. A ``'-'`` marks a canonical
   *  position this isoform doesn't cover (a deletion → blank segment); isoform
   *  insertions are dropped. Optional — absent on pre-backfill records, where
   *  TopologyBar falls back to raw length-scaling. */
  per_residue_topology_canonical_frame?: string | null;
  /** DeepTMHMM's own top-level call, carried verbatim rather than
   *  re-derived from the ECD/ICD numbers. ``null`` on pre-2.14.4 records
   *  means unknown, not false. */
  predicted_surface_membrane?: boolean | null;
  predicted_secreted?: boolean | null;
  beta_strand_count?: number | null;
  /** Residue length the topology string indexes 1:1. */
  protein_length?: number | null;
}

export interface OrthologEntry {
  is_canonical: boolean;
  isoform_id: string;
  ensembl_id: string;
  ortholog_uniprot_acc: string;
  ortholog_symbol: string;
  type: OrthologyType;
  // ECD identity is null when the human protein has no ECD to compare against
  // (inner-leaflet, soluble, GPI-anchored without surface loops). Full-length
  // identity is always available from Ensembl Compara BioMart.
  ecd_pct_identity_to_human_canonical: number | null;
  ecd_pct_similarity_to_human_canonical: number | null;
  full_length_pct_identity_to_human_canonical: number | null;
  ecd_length_residues: number;
  tm_helix_count: number;
  compara_version: string;
  retrieved_at: string;
  /** Per-residue DeepTMHMM topology string for the ortholog's canonical
   *  isoform. Sourced from D1's ``topology_public`` filtered to
   *  cohort=``mouse_ortholog`` / ``cyno_ortholog``. Null when the
   *  topology cohort hasn't covered this ortholog yet; the
   *  IsoformsCard renders a "no topology" placeholder in that case. */
  per_residue_topology: string | null;
  /** DeepTMHMM categorical label: 'TM' | 'SP+TM' | 'SP' | 'BETA' |
   *  'GLOB'. Null when ``per_residue_topology`` is null. */
  deeptmhmm_label: string | null;
  /** Topology-projection provenance. When set
   *  (``"projected_from_human_canonical"``), per_residue_topology /
   *  tm_helix_count / ecd_length_residues above are the HUMAN canonical
   *  topology projected onto this ortholog via global alignment — not raw
   *  DeepTMHMM-on-ortholog (unreliable on truncated / padded cyno models).
   *  Optional for back-compat with records predating the projection. */
  topology_projection_source?: string | null;
  /** True when a human TM helix aligned entirely to a gap in the ortholog
   *  sequence (a truncated model): the helix is conserved by homology but
   *  physically absent from this model. Drives the gray "partial model"
   *  topology dot. ``n_tm_regions_absent`` is how many fell in gaps. */
  tm_absent_from_model?: boolean;
  n_tm_regions_absent?: number;
  /** AA sequence the per_residue_topology indexes 1:1 (A1.8). */
  sequence?: string | null;
  /** ``per_residue_topology`` re-indexed onto the HUMAN canonical coordinate
   *  axis (length == canonical sequence length), so this ortholog's bar shares
   *  the canonical axis with the isoform / paralog rows. ``'-'`` = a canonical
   *  position the ortholog doesn't cover (truncation/deletion → blank segment).
   *  Optional — absent on pre-backfill records, where TopologyBar falls back to
   *  raw length-scaling. */
  per_residue_topology_canonical_frame?: string | null;
}

export interface OrthologSet {
  mouse: OrthologEntry[];
  cynomolgus: OrthologEntry[];
  /** "Checked, none found" sentinel (mirrors SurfaceBindFeatures.has_data).
   *  `true` with empty mouse+cynomolgus = checked against Compara, no one2one
   *  ortholog exists. Absent/false on stub or pre-sentinel snapshots. */
  checked?: boolean;
}

/**
 * One within-species paralog (Ensembl Compara). `ecd_pct_identity` is
 * `null` for ECD-less proteins (inner-leaflet kinases like SRC, soluble
 * proteins, cytoplasmic enzymes) — there's no extracellular domain to
 * align. `full_length_pct_identity` is the whole-protein identity from
 * Compara/BioMart (same source as the ortholog full-length identity),
 * which IS populated for those proteins, so the IsoformsCard chip falls
 * back to it to still color the cross-reactivity risk tier (same ≥70 /
 * 50–70 / <50 cutoffs, keyed on whole-protein homology). Mirrors Python's
 * ``ParalogEntry`` (``ecd_pct_identity`` / ``full_length_pct_identity``:
 * ``float | None``).
 */
export interface ParalogEntry {
  paralog_symbol: string;
  paralog_uniprot_acc: string;
  ecd_pct_identity: number | null;
  full_length_pct_identity: number | null;
  family_id: string;
  compara_version: string;
  // A1.9: topology + sequence populated only for CLOSE paralogs (>=80% ECD
  // identity) — null for far/ECD-less paralogs and pre-population records,
  // which avoids the all-GLOB noise that motivated the earlier revert.
  per_residue_topology?: string | null;
  tm_helix_count?: number | null;
  ecd_length_residues?: number | null;
  sequence?: string | null;
  /** ``per_residue_topology`` re-indexed onto the canonical coordinate axis
   *  (length == canonical sequence length) so this close paralog's bar shares
   *  the canonical axis. ``'-'`` = an uncovered canonical position. Populated
   *  only for close paralogs that carry topology + sequence; absent otherwise
   *  and on pre-backfill records, where TopologyBar length-scales. */
  per_residue_topology_canonical_frame?: string | null;
}

/**
 * AFDB-derived structure metrics. Renamed from ``StructureBlock`` to
 * mirror the Pydantic ``StructureFeatures`` class name so the
 * TS↔Pydantic drift checker (``scripts/check_viewer_types_sync.py``)
 * doesn't trip on the rename.
 */
export interface StructureFeatures {
  afdb_id: string;
  /** AFDB model version (vN, where N is currently 4-6 across our
   *  cohort; widens as AFDB ships new releases). The placeholder
   *  path emits ``"unknown"`` when the API fetch failed. */
  afdb_version: string;
  ecd_mean_plddt: number;
  ecd_disordered_fraction: number;
  source: string;
  license: string;
  attribution: string;
  citations: string[];
  // AlphaFold model download links from the AFDB prediction API — the
  // non-derivable bits (the working URL needs the current model version).
  // Null on the placeholder path (AFDB unreachable) and on older records.
  model_cif_url?: string | null;
  model_pdb_url?: string | null;
  model_pae_url?: string | null;
}

/**
 * One MaSIF-scored targetable patch on a SURFACE-Bind protein.
 * Sourced from SURFACE-Bind's ``results_no_TM.csv`` per-site arrays.
 */
export interface SurfaceBindSite {
  site_id: number;
  /** Center residue of the MaSIF patch. The full per-patch residue
   *  list isn't published; viewer code can highlight ``anchor_residue``
   *  + nearby residues by computing contacts at render time. */
  anchor_residue: number;
  /** Buried surface area in Å². Compare to the 1,103 ± 244 Å² typical
   *  antibody-antigen interface (Ramaraj 2012). */
  area_a2: number;
  n_seeds_alpha: number;
  n_seeds_beta: number;
  /** Eisenberg-style hydrophobicity score. Positive = hydrophobic /
   *  lipid-facing-style; negative = polar / solvent-exposed-style. */
  hydrophobicity: number;
  /** Which side of the membrane the anchor residue sits on, from
   *  DeepTMHMM's per-residue topology. SURFACE-Bind scores the whole
   *  solved structure, so a scored patch is NOT necessarily reachable
   *  from outside the cell — 23% of sites cohort-wide anchor elsewhere
   *  (EGFR alone has three kinase-domain sites). Only ``extracellular``
   *  is antibody-accessible; ``signal_peptide`` is ambiguous because the
   *  peptide is cleaved; ``null`` means the topology was unavailable,
   *  which is distinct from any determinate answer. */
  anchor_topology?:
    | "extracellular"
    | "intracellular"
    | "membrane"
    | "signal_peptide"
    | null;
}

/**
 * SURFACE-Bind summary (Balbi et al 2026, PMID 41604262).
 * The MaSIF / patch-based targetability
 * mapping. ``has_data=true`` means the protein appears in SURFACE-Bind's
 * authoritative ``results_no_TM.csv`` (~1,649 of the ~2,886 predicted
 * surface proteins); ``has_data=false`` means it dropped out via the
 * structural-quality filter.
 *
 * Seed counts split by binder backbone class: ``alpha`` = α-helical
 * binder candidates (3-helix bundles, minihelix designs), ``beta`` =
 * β-strand binder candidates (β-sheet scaffolds). The split lets
 * a reader pick the format that matches their downstream design
 * pipeline.
 */
/** The single best experimental structure (highest coverage × resolution),
 *  ranked from `pdbs` via PDBe SIFTS (A1.10). */
export interface RepresentativeStructure {
  pdb_id: string;
  chain: string | null;
  method: string | null;
  resolution_angstrom: number | null;
  coverage_fraction: number | null;
  residue_start: number | null;
  residue_end: number | null;
  source: string;
}

export interface SurfaceBindFeatures {
  has_data: boolean;
  n_sites: number;
  n_seeds_alpha: number;
  n_seeds_beta: number;
  n_seeds_total: number;
  /** PDB-chain identifier the scoring was run against (typically "A"). */
  chain: string | null;
  /** Per-site detail. Empty when ``has_data=false`` OR when the protein
   *  is in SURFACE-Bind but no patches cleared the targetability
   *  threshold. */
  sites: SurfaceBindSite[];
  /** SURFACE-Bind's own family / sub-family — cross-check against our
   *  ``llm_family`` / ``subcategory``, NOT what they're derived from. */
  main_class: string | null;
  sub_class: string | null;
  /** Human-readable protein name from UniProt via SURFACE-Bind's join. */
  protein_name: string | null;
  /** PDB entries cross-referenced. Truncated in viewer (often 100+). */
  pdbs: string[];
  /** The one best experimental structure ranked from `pdbs` (A1.10). */
  representative_structure?: RepresentativeStructure | null;
  source: string;
  attribution: string;
  citation: string;
}

/**
 * Schweke et al. 2024 AF2 homo-oligomer prediction (PMID 38325366).
 * Positives-only refset (~1,049 of the v2 candidate-universe), so
 * `is_homo_oligomer=false` means "not in Schweke's positives" rather than
 * "AF2 explicitly says monomer" — known under-call on big multi-pass
 * channels (KCNQ1, KCNMA1) and ligand/covalent dimers (EGFR, INSR).
 */
export interface HomoOligomerizationFeatures {
  /** `false` is the explicit "not in Schweke's positive refset" signal —
   *  block is always present so the catalog distinguishes "absent from
   *  Schweke" from "in Schweke but no usable model". */
  is_homo_oligomer: boolean;
  /** Cyclic-symmetry order N (2 for dimer, 3–13 for AnAnaS-reconstructed
   *  full complex). Null when `is_homo_oligomer=false` or Schweke
   *  flagged a dimer but didn't reconstruct higher-order. */
  stoichiometry?: number | null;
  /** AF2 model rank (1..5) Schweke retained as canonical. The viewer
   *  uses this to construct the PDB asset URL ({ACC}_V1_{N}.pdb).
   *  Null when `is_homo_oligomer=false`. */
  af_model_num?: number | null;
  /** True iff Schweke's nodiso3 filter stripped the TM helix as a
   *  disconnected cluster — the predicted homomer is ECD-only.
   *  Important context for the epitope-masking prior. */
  is_ecd_only: boolean;
  /** True iff Schweke published a higher-order complex (c≥3) for this
   *  protein in addition to the dimer model. */
  has_higher_order_complex: boolean;
  /** PDB filename for the dimer model ({ACC}_V1_{N}.pdb). Null when
   *  is_homo_oligomer=false. */
  dimer_pdb_filename?: string | null;
  /** PDB filename for the higher-order complex
   *  ({ACC}_V1_{N}_c{stoichiometry}.pdb). Null for dimer-only entries. */
  complex_pdb_filename?: string | null;
  source: string;
  citation: string;
}

export interface DeterministicFeatures {
  canonical_topology: CanonicalTopology;
  isoform_topologies: IsoformTopology[];
  orthologs: OrthologSet;
  paralogs: ParalogEntry[];
  /** "Checked, none found" sentinels for the bare lists above (same rationale
   *  as OrthologSet.checked). `true` once the loader queried D1 even when the
   *  list is empty (genuine singleton / single-isoform gene). Optional for
   *  back-compat with pre-sentinel snapshots. */
  paralogs_checked?: boolean;
  isoform_topologies_checked?: boolean;
  structure: StructureFeatures;
  surface_bind: SurfaceBindFeatures;
  /** Schweke 2024 AF2 homo-oligomer prediction. Always present, with
   *  `is_homo_oligomer=false` as the explicit "not in the positive set"
   *  signal. Strong AF2-derived structural prior on the synthesizer's
   *  `epitope_masking.mechanism = "homo-oligomerization"` call. */
  homo_oligomerization: HomoOligomerizationFeatures;
}
