import type { StructureViewerData } from "../../../lib/structure-viewer-types";

/** Per-residue compartment, derived from the DeepTMHMM topology
 *  string. Annotates each SURFACE-Bind anchor so the viewer can
 *  show whether the site is antibody-accessible (extracellular) or
 *  not (intracellular / TM / signal). */
export type AnchorCompartment =
  | "extracellular"
  | "intracellular"
  | "membrane"
  | "signal"
  | "unknown";

export interface SurfaceBindAnchor {
  siteId: number;
  residue: number;
  compartment: AnchorCompartment;
}

/** A variant the user can switch to via the tab strip above the
 *  canvas. AFDB (isoforms, orthologs), an experimental PDB resolved
 *  at runtime via PDBe + RCSB, or a Schweke et al. 2024 homo-oligomer
 *  AF2 prediction served from a checked-in / Worker-served PDB. */
export type StructureVariant =
  | StructureVariantAfdb
  | StructureVariantExperimental
  | StructureVariantSchwekeHomomer;

interface StructureVariantBase {
  /** Stable key for the React tab list. */
  id: string;
  /** Reader-facing tab label, e.g. "Canonical", "Isoform 2", "Mouse
   *  ortholog", "Experimental". */
  label: string;
  /** Optional secondary text under the label (UniProt acc / PDB id). */
  sublabel?: string;
  /** Per-residue DeepTMHMM topology string (canonical-UniProt-coord). */
  topology: string;
  deeptmhmm_type: StructureViewerData["deeptmhmm_type"];
}

export interface StructureVariantAfdb extends StructureVariantBase {
  source: "afdb";
  /** UniProt accession to fetch from AFDB. Stripped of any isoform
   *  suffix because AFDB models the canonical-acc structure for the
   *  isoform fold too. */
  uniprot_acc: string;
  /** Full UniProt acc including isoform suffix (e.g. "P00533-2"). */
  uniprot_acc_full?: string;
}

/** Schweke et al. 2024 AF2 homo-oligomer prediction (Cell 187:999, PMID
 *  38325366). */
export interface StructureVariantSchwekeHomomer extends StructureVariantBase {
  source: "schweke-homomer";
  /** UniProt accession of the homomer subunit. */
  uniprot_acc: string;
  /** Schweke model file URL. */
  pdb_url: string;
  /** AF model number 1-5 — the ``_V1_N`` suffix on the figshare filename. */
  af_model_num: number;
  /** True when Schweke's pipeline trimmed the TM helix as a
   *  disconnected contact cluster (the single-pass ECD-only case). */
  ecd_only: boolean;
  /** Cyclic-symmetry order N of the rendered model (homo-N-mer).
   *  Defaults to 2 when omitted. */
  stoichiometry?: number;
}

export interface StructureVariantExperimental extends StructureVariantBase {
  source: "experimental";
  pdb_id: string;
  chain_id: string;
  /** PDBe's mapped UniProt residue range covered by this PDB chain. */
  unp_start: number;
  unp_end: number;
  /** PDBe `best_structures` `start`/`end` (1-based SEQRES indices). */
  pdb_start: number;
  pdb_end: number;
  /** ``clean`` = single contiguous segment; ``approx`` = piecewise fusion. */
  mappingMode: "clean" | "approx";
  experimental_method: string;
  resolution: number | null;
  coverage: number;
}

/** Per-variant AFDB metadata fetched at runtime from
 *  ``alphafold.ebi.ac.uk/api/prediction/{UNIPROT}``. */
export interface AfdbVariantMeta {
  latestVersion: number | null;
  entryId: string | null;
  globalMetricValue: number | null;
  fractionPlddtLow: number;
  fractionPlddtVeryLow: number;
}

/** Subset of the SurfaceomeRecord canonical AFDB struct block. */
export interface CanonicalStructStats {
  afdb_id: string;
  afdb_version: string;
  ecd_mean_plddt: number;
  ecd_disordered_fraction: number;
  source: string;
}

export interface StructureViewerProps {
  data: StructureViewerData;
  geneSymbol: string;
  canonicalStruct: CanonicalStructStats;
  proteinName?: string | null;
  surfaceBindAnchors?: SurfaceBindAnchor[];
  variants?: StructureVariant[];
  schwekeHomomer?: StructureVariantSchwekeHomomer | null;
}

export type ViewMode = "topology" | "sites";
export type LoadStatus = "loading" | "ready" | "error" | "nomodel" | "unavailable";

export interface RenderedResidueRange {
  variantId: string;
  min: number;
  max: number;
}

export interface ViewerInstance {
  clear: () => void;
  resize: () => void;
  render: () => void;
  zoomTo: (sel?: object) => void;
  getView: () => number[];
  setView: (view: number[]) => void;
  addStyle?: (sel: object, style: object) => void;
  addLabel?: (text: string, options: object) => unknown;
  removeAllLabels?: () => void;
}

/** Single sphere radius across both modes (3.2 Å). */
export const SPHERE_RADIUS = 3.2;

/** Slab transparency (0.34). */
export const MEMBRANE_OPACITY = 0.34;

/** Darken fraction for odd-indexed chains in a Schweke homo-oligomer. */
export const SCHWEKE_ODD_CHAIN_DARKEN_FRACTION = 0.7;

/** Human-readable label for each AnchorCompartment value. */
export const COMPARTMENT_LEGEND_LABEL: Record<AnchorCompartment, string> = {
  extracellular: "Extracellular",
  intracellular: "Intracellular",
  membrane: "TM region",
  signal: "Signal peptide",
  unknown: "Unknown",
};

/** Compartment glyph rendered as a suffix on the 3D label. */
export const COMPARTMENT_GLYPH: Record<AnchorCompartment, string> = {
  extracellular: "EC",
  intracellular: "IC",
  membrane: "M",
  signal: "S",
  unknown: "?",
};

/** Per-compartment sphere color for "sites" mode. */
export const COMPARTMENT_COLOR: Record<AnchorCompartment, string> = {
  extracellular: "#8878C8", // lavender-bright (brand purple)
  intracellular: "#16A34A", // green-600
  membrane: "#94A3B8", // slate-400
  signal: "#DD5955", // red (matches topology cartoon)
  unknown: "#6B7280", // gray-500
};
