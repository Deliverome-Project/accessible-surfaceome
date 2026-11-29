/**
 * Topology-driven membrane plane orientation and bilayer slab bounds.
 */
import {
  centroid,
  formatPdbCoord,
  matrixVecMul,
  parsePdbForOrientation,
  rotationMatrixFromTo,
  vectorNorm,
  vectorSub,
  type Mat3,
  type ParsedPdb,
  type Vec3,
} from "./geometry";

/**
 * Bucket CA atoms by topology state (M / O / I).
 *
 * The PDB's residue numbering need not match the topology's. For
 * AlphaFold models numbering IS UniProt-residue and `residueOffset`
 * is 0; for experimental PDBs (where the chain often starts at a
 * non-1 residue number, sometimes negative for engineered tags),
 * the caller passes `residueOffset = pdb_start - unp_start` and we
 * subtract it before indexing the topology string.
 */
function collectStateCoords(
  topology: string,
  caByResidue: Map<number, Vec3>,
  residueOffset = 0,
  resiToTopo?: (pdbResi: number) => number | null,
): { M: Vec3[]; O: Vec3[]; I: Vec3[] } {
  const states: { M: Vec3[]; O: Vec3[]; I: Vec3[] } = { M: [], O: [], I: [] };
  if (!topology) return states;
  for (const [resi, coord] of caByResidue) {
    // `resiToTopo` (when supplied) maps a PDB author resSeq → topology
    // (UniProt) index, handling non-linear / multi-segment numbering.
    // Without it we fall back to the single linear shift. NB: keep the
    // explicit `== null` guard — a `null` return would coerce to 0 and
    // sneak past the `< 1` bound otherwise.
    const topoResi = resiToTopo ? resiToTopo(resi) : resi - residueOffset;
    if (topoResi == null || topoResi < 1 || topoResi > topology.length) continue;
    const state = topology.charAt(topoResi - 1);
    if (state === "M" || state === "O" || state === "I") {
      states[state].push(coord);
    }
  }
  return states;
}

interface OrientationTransform {
  membraneCenter: Vec3;
  rotateToY: Mat3;
  flipY: boolean;
  meanMY: number;
}

/**
 * Membrane-slab bounds in the *oriented* coordinate frame (Y is the
 * membrane normal, Y=0 sits at the TM-helix mean). `yMin` / `yMax`
 * come from the M-state CA-atom Y range; `xExtent` / `zExtent` are
 * half-widths that comfortably enclose the protein's XZ footprint
 * so the rendered slab reads as a continuous bilayer rather than a
 * small patch.
 */
export interface MembraneSlab {
  yMin: number;
  yMax: number;
  xExtent: number;
  zExtent: number;
  /** XZ centroid offset from the protein's own XZ-centered frame.
   *  The TM bundle isn't always at the same X/Z as the protein's
   *  overall bounding-box center (e.g. an ECD that hangs off to
   *  one side shifts the bbox center but not the TM helix). The
   *  3Dmol viewer must add this offset when placing the slab. */
  xCenter: number;
  zCenter: number;
}

export interface OrientationResult {
  pdbText: string;
  membrane: MembraneSlab | null;
}

function computeOrientationTransform(
  topology: string,
  parsed: ParsedPdb,
  residueOffset = 0,
  resiToTopo?: (pdbResi: number) => number | null,
  minSideResidues = 6,
): OrientationTransform | null {
  if (!topology || parsed.atoms.length === 0 || parsed.caByResidue.size === 0) {
    return null;
  }
  const states = collectStateCoords(
    topology, parsed.caByResidue, residueOffset, resiToTopo,
  );
  // Need a minimum count per class so centroids are statistically
  // meaningful; matches the deliverome-internal threshold.
  if (states.M.length < 6 || states.O.length < minSideResidues || states.I.length < minSideResidues) {
    return null;
  }
  const membraneCenter = centroid(states.M);
  const oCenter = centroid(states.O);
  const iCenter = centroid(states.I);
  if (!membraneCenter || !oCenter || !iCenter) return null;
  const oiAxis = vectorSub(oCenter, iCenter);
  if (vectorNorm(oiAxis) <= 1e-8) return null;
  const rotateToY = rotationMatrixFromTo(oiAxis, [0, 1, 0]);
  const transformPoint = (point: Vec3) =>
    matrixVecMul(rotateToY, vectorSub(point, membraneCenter));

  const transformedO = states.O.map(transformPoint);
  const transformedI = states.I.map(transformPoint);
  const meanOY = transformedO.reduce((acc, p) => acc + p[1], 0) / transformedO.length;
  const meanIY = transformedI.reduce((acc, p) => acc + p[1], 0) / transformedI.length;
  const flipY = meanOY < meanIY;

  const transformedM = states.M.map(transformPoint);
  const meanMY = transformedM.reduce((acc, p) => acc + p[1], 0) / transformedM.length;
  return { membraneCenter, rotateToY, flipY, meanMY };
}

function applyOrientationTransform(
  pdbText: string,
  topology: string,
  transform: OrientationTransform | null,
  chainFilter?: string,
  residueOffset = 0,
  resiToTopo?: (pdbResi: number) => number | null,
): { pdbText: string; membrane: MembraneSlab | null } {
  if (!transform) return { pdbText, membrane: null };
  // Don't pass chainFilter here — we want the transform to apply to
  // ALL atoms (other chains stay positioned relative to the canonical
  // one in the rotated frame). Chain-aware filtering only happens
  // below when picking M-state CAs for slab Y bounds.
  const parsed = parsePdbForOrientation(pdbText);
  if (parsed.atoms.length === 0) return { pdbText, membrane: null };

  let minX = Number.POSITIVE_INFINITY;
  let maxX = Number.NEGATIVE_INFINITY;
  let minZ = Number.POSITIVE_INFINITY;
  let maxZ = Number.NEGATIVE_INFINITY;
  // Track M-state CA Y bounds in the oriented frame for the
  // membrane-slab thickness. We collect during the same pass that
  // already touches every atom, so this is O(atoms) total.
  let mMinY = Number.POSITIVE_INFINITY;
  let mMaxY = Number.NEGATIVE_INFINITY;
  // Also track the X/Z bounds of M-state CA atoms — this gives the
  // TM bundle's actual cross-section, which the slab should match.
  // The previous full-protein bounding box made the slab dwarf the
  // membrane on proteins with large ECDs (EGFR is the worst case:
  // 620-residue ECD + 270-residue ICD vs a single 23-residue TM
  // helix produced a 200×200 Å slab around a single helix).
  let mMinX = Number.POSITIVE_INFINITY;
  let mMaxX = Number.NEGATIVE_INFINITY;
  let mMinZ = Number.POSITIVE_INFINITY;
  let mMaxZ = Number.NEGATIVE_INFINITY;
  for (const atom of parsed.atoms) {
    const shifted = vectorSub([atom.x, atom.y, atom.z], transform.membraneCenter);
    const rotated = matrixVecMul(transform.rotateToY, shifted);
    atom.tx = rotated[0];
    atom.ty = rotated[1];
    atom.tz = rotated[2];
    if (transform.flipY) {
      atom.ty = -atom.ty;
      atom.tz = -atom.tz;
    }
    atom.ty -= transform.meanMY;
    if (atom.tx < minX) minX = atom.tx;
    if (atom.tx > maxX) maxX = atom.tx;
    if (atom.tz < minZ) minZ = atom.tz;
    if (atom.tz > maxZ) maxZ = atom.tz;
    // Slab Y/X/Z bounds: pick only CAs that (a) are on the canonical
    // chain (when chainFilter is given), AND (b) map to an `M` in the
    // topology. `resiToTopo` handles non-linear numbering; otherwise
    // the single linear shift (PDB-coord → UniProt-coord) applies.
    const topoResi = resiToTopo ? resiToTopo(atom.resi) : atom.resi - residueOffset;
    if (
      atom.atomName === "CA" &&
      atom.resi > 0 &&
      topoResi != null &&
      topoResi >= 1 &&
      topoResi <= topology.length &&
      topology.charAt(topoResi - 1) === "M" &&
      (chainFilter == null || atom.chain === chainFilter)
    ) {
      if (atom.ty < mMinY) mMinY = atom.ty;
      if (atom.ty > mMaxY) mMaxY = atom.ty;
      if (atom.tx < mMinX) mMinX = atom.tx;
      if (atom.tx > mMaxX) mMaxX = atom.tx;
      if (atom.tz < mMinZ) mMinZ = atom.tz;
      if (atom.tz > mMaxZ) mMaxZ = atom.tz;
    }
  }

  const centerX =
    Number.isFinite(minX) && Number.isFinite(maxX) ? (minX + maxX) / 2 : 0;
  const centerZ =
    Number.isFinite(minZ) && Number.isFinite(maxZ) ? (minZ + maxZ) / 2 : 0;

  for (const atom of parsed.atoms) {
    if (atom.tx == null || atom.ty == null || atom.tz == null) continue;
    atom.tx -= centerX;
    atom.tz -= centerZ;
    const line = parsed.lines[atom.lineIndex];
    const x = formatPdbCoord(atom.tx);
    const y = formatPdbCoord(atom.ty);
    const z = formatPdbCoord(atom.tz);
    parsed.lines[atom.lineIndex] =
      `${line.slice(0, 30)}${x}${y}${z}${line.length > 54 ? line.slice(54) : ""}`;
  }

  let membrane: MembraneSlab | null = null;
  if (Number.isFinite(mMinY) && Number.isFinite(mMaxY) && mMaxY > mMinY) {
    // Slab XZ extent: take the TM-helix-bundle's own XZ bounding-box
    // half-widths (NOT the full protein's — that made the slab dwarf
    // the membrane for big-ECD single-pass receptors like EGFR), then
    // pad ~12 Å (≈ one phospholipid head-group ring) so the slab
    // visibly surrounds the TM region without spilling into the ECD.
    // The 25 Å floor keeps a single-helix TM from collapsing to a
    // visually-indistinguishable patch. Re-center against the new
    // post-shift coordinates (the XZ recentering above moves the
    // protein's bbox center to origin, and the TM bundle inherits
    // the same shift).
    const mHalfX = Number.isFinite(mMaxX) && Number.isFinite(mMinX)
      ? Math.max((mMaxX - mMinX) / 2, 0) : 0;
    const mHalfZ = Number.isFinite(mMaxZ) && Number.isFinite(mMinZ)
      ? Math.max((mMaxZ - mMinZ) / 2, 0) : 0;
    const mCenterX = Number.isFinite(mMaxX) && Number.isFinite(mMinX)
      ? (mMinX + mMaxX) / 2 - centerX : 0;
    const mCenterZ = Number.isFinite(mMaxZ) && Number.isFinite(mMinZ)
      ? (mMinZ + mMaxZ) / 2 - centerZ : 0;
    membrane = {
      yMin: mMinY,
      yMax: mMaxY,
      xExtent: Math.max(mHalfX + 12, 25),
      zExtent: Math.max(mHalfZ + 12, 25),
      xCenter: mCenterX,
      zCenter: mCenterZ,
    };
  }

  return { pdbText: parsed.lines.join("\n"), membrane };
}

/**
 * Options for {@link orientPdbForTopology} — needed for experimental
 * PDBs (where the relevant chain isn't always "A" and the residue
 * numbering rarely matches the canonical UniProt sequence). AFDB
 * models can omit both: their PDBs are single-chain (A) and number
 * residues by UniProt position.
 */
export interface OrientPdbOptions {
  /** PDB chain ID to use for centroid math + slab Y bounds. When set,
   *  CAs on other chains don't pollute the M/O/I centroids or the
   *  membrane slab thickness — important for multi-chain experimental
   *  structures (homotrimers, MHC-peptide complexes, partner
   *  co-crystals). Other chains still get the same orientation
   *  transform applied so they stay positioned correctly relative to
   *  the canonical chain in the rendered model. Default: include all
   *  chains. */
  chainId?: string;
  /** Residue-number offset to translate PDB residue → topology
   *  (UniProt) residue: `topologyResi = pdbResi - residueOffset`.
   *  Default 0 (AFDB convention). Ignored when `resiToTopo` is set. */
  residueOffset?: number;
  /** Non-linear PDB-author-resSeq → topology(UniProt)-index map. When
   *  provided it overrides `residueOffset` for every per-residue lookup
   *  (centroid bucketing + membrane-slab bounds). Needed for
   *  experimental PDBs whose author numbering isn't a single linear
   *  shift of the UniProt sequence — multi-segment fusion constructs,
   *  or files renumbered away from both UniProt and SIFTS author space.
   *  Return `null` for resSeq values that don't map onto the topology
   *  (unmapped fusion partners, ligands, gaps). */
  resiToTopo?: (pdbResi: number) => number | null;
  /** Fewest extracellular (O) and intracellular (I) CAs each side needs before the
   *  O→I axis is trusted. Default 6, the deliverome-internal threshold the gene page
   *  keeps. The L1 views lower it to 1 on a retry so a single-pass member with a
   *  2–5-residue cytoplasmic tail still gets a membrane instead of none; the TM-helix
   *  count stays at 6 either way. */
  minSideResidues?: number;
}

/**
 * Public API: rotate a PDB string so the membrane plane is horizontal.
 *
 *   - On success, returns `{ pdbText, membrane }` — `pdbText` is the
 *     oriented PDB, `membrane` is the slab geometry (Y bounds + XZ
 *     half-widths) for the 3Dmol viewer to draw a translucent
 *     bilayer at the TM-helix plane.
 *   - When topology / atom counts are too sparse to compute a
 *     meaningful transform (no TM coverage in the chain, &lt;6
 *     residues of any M/O/I class), returns `{ pdbText: <unchanged>,
 *     membrane: null }` so the caller skips the slab AND the
 *     orientation transform (the structure renders in its native
 *     pose).
 *
 * Deterministic and side-effect-free; safe to call before
 * ``viewer.addModel(pdbText, "pdb")``.
 */
export function orientPdbForTopology(
  pdbText: string,
  topology: string,
  options?: OrientPdbOptions,
): OrientationResult {
  const chainFilter = options?.chainId;
  const residueOffset = options?.residueOffset ?? 0;
  const resiToTopo = options?.resiToTopo;
  const parsed = parsePdbForOrientation(pdbText, chainFilter);
  const transform = computeOrientationTransform(
    topology, parsed, residueOffset, resiToTopo, options?.minSideResidues ?? 6,
  );
  return applyOrientationTransform(
    pdbText, topology, transform, chainFilter, residueOffset, resiToTopo,
  );
}
