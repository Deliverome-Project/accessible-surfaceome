/**
 * 3D vector/matrix math and PDB coordinate parsing shared by membrane
 * orientation and Kabsch superposition. Browser-safe (no node imports).
 */

export type Vec3 = [number, number, number];
export type Mat3 = [Vec3, Vec3, Vec3];

export function vectorAdd(a: Vec3, b: Vec3): Vec3 {
  return [a[0] + b[0], a[1] + b[1], a[2] + b[2]];
}

export function vectorSub(a: Vec3, b: Vec3): Vec3 {
  return [a[0] - b[0], a[1] - b[1], a[2] - b[2]];
}

export function vectorScale(a: Vec3, s: number): Vec3 {
  return [a[0] * s, a[1] * s, a[2] * s];
}

export function vectorDot(a: Vec3, b: Vec3): number {
  return a[0] * b[0] + a[1] * b[1] + a[2] * b[2];
}

export function vectorCross(a: Vec3, b: Vec3): Vec3 {
  return [
    a[1] * b[2] - a[2] * b[1],
    a[2] * b[0] - a[0] * b[2],
    a[0] * b[1] - a[1] * b[0],
  ];
}

export function vectorNorm(a: Vec3): number {
  return Math.hypot(a[0], a[1], a[2]);
}

export function vectorNormalize(a: Vec3): Vec3 | null {
  const n = vectorNorm(a);
  if (n <= 1e-12) return null;
  return [a[0] / n, a[1] / n, a[2] / n];
}

export function centroid(points: Vec3[]): Vec3 | null {
  if (!points.length) return null;
  let acc: Vec3 = [0, 0, 0];
  for (const p of points) acc = vectorAdd(acc, p);
  return vectorScale(acc, 1 / points.length);
}

export function matrixVecMul(m: Mat3, v: Vec3): Vec3 {
  return [
    m[0][0] * v[0] + m[0][1] * v[1] + m[0][2] * v[2],
    m[1][0] * v[0] + m[1][1] * v[1] + m[1][2] * v[2],
    m[2][0] * v[0] + m[2][1] * v[1] + m[2][2] * v[2],
  ];
}

export function identityMatrix3(): Mat3 {
  return [
    [1, 0, 0],
    [0, 1, 0],
    [0, 0, 1],
  ];
}

export function matMul3(a: Mat3, b: Mat3): Mat3 {
  const out: Mat3 = [
    [0, 0, 0],
    [0, 0, 0],
    [0, 0, 0],
  ];
  for (let i = 0; i < 3; i += 1) {
    for (let j = 0; j < 3; j += 1) {
      out[i][j] = a[i][0] * b[0][j] + a[i][1] * b[1][j] + a[i][2] * b[2][j];
    }
  }
  return out;
}

/** Rotation matrix sending unit-length `from` onto unit-length `to`. */
export function rotationMatrixFromTo(fromVec: Vec3, toVec: Vec3): Mat3 {
  const a = vectorNormalize(fromVec);
  const b = vectorNormalize(toVec);
  if (!a || !b) return identityMatrix3();
  const v = vectorCross(a, b);
  const s = vectorNorm(v);
  const c = vectorDot(a, b);
  if (s <= 1e-8) {
    if (c > 0) return identityMatrix3();
    // 180° rotation around an axis orthogonal to `a`.
    let axis: Vec3 = vectorCross(a, [1, 0, 0]);
    if (vectorNorm(axis) <= 1e-8) {
      axis = vectorCross(a, [0, 0, 1]);
    }
    const u = vectorNormalize(axis);
    if (!u) return identityMatrix3();
    return [
      [2 * u[0] * u[0] - 1, 2 * u[0] * u[1], 2 * u[0] * u[2]],
      [2 * u[1] * u[0], 2 * u[1] * u[1] - 1, 2 * u[1] * u[2]],
      [2 * u[2] * u[0], 2 * u[2] * u[1], 2 * u[2] * u[2] - 1],
    ];
  }
  const vx: Mat3 = [
    [0, -v[2], v[1]],
    [v[2], 0, -v[0]],
    [-v[1], v[0], 0],
  ];
  const vx2 = matMul3(vx, vx);
  const scale = (1 - c) / (s * s);
  const id = identityMatrix3();
  const out: Mat3 = [
    [0, 0, 0],
    [0, 0, 0],
    [0, 0, 0],
  ];
  for (let i = 0; i < 3; i += 1) {
    for (let j = 0; j < 3; j += 1) {
      out[i][j] = id[i][j] + vx[i][j] + vx2[i][j] * scale;
    }
  }
  return out;
}

export interface ParsedPdbAtom {
  lineIndex: number;
  x: number;
  y: number;
  z: number;
  resi: number;
  atomName: string;
  chain: string;
  tx?: number;
  ty?: number;
  tz?: number;
}

export interface ParsedPdb {
  lines: string[];
  atoms: ParsedPdbAtom[];
  caByResidue: Map<number, Vec3>;
}

/**
 * Parse a PDB file into a list of atoms + a residue-keyed CA map.
 *
 * When `chainFilter` is given, only atoms on that chain contribute
 * to `caByResidue` (the data the orientation math uses). All atoms
 * are still collected into `atoms` so the transform applies to the
 * full model — we only want to AVOID multi-chain centroid pollution
 * in experimental PDBs (homotrimers, MHC-peptide complexes, etc.),
 * not hide other chains from the viewer.
 */
export function parsePdbForOrientation(
  pdbText: string,
  chainFilter?: string,
): ParsedPdb {
  const lines = String(pdbText || "").split(/\r?\n/);
  const atoms: ParsedPdbAtom[] = [];
  const caByResidue = new Map<number, Vec3>();
  for (let i = 0; i < lines.length; i += 1) {
    const line = lines[i];
    if (!(line.startsWith("ATOM") || line.startsWith("HETATM"))) continue;
    if (line.length < 54) continue;
    const x = Number.parseFloat(line.slice(30, 38));
    const y = Number.parseFloat(line.slice(38, 46));
    const z = Number.parseFloat(line.slice(46, 54));
    if (!Number.isFinite(x) || !Number.isFinite(y) || !Number.isFinite(z)) continue;
    const atomName = line.slice(12, 16).trim();
    const resi = Number.parseInt(line.slice(22, 26).trim(), 10);
    // PDB column 22 (1-indexed) = chain identifier. JS slice(21, 22).
    const chain = line.slice(21, 22);
    const atom: ParsedPdbAtom = {
      lineIndex: i,
      x,
      y,
      z,
      resi: Number.isInteger(resi) ? resi : 0,
      atomName,
      chain,
    };
    atoms.push(atom);
    const inFilter = chainFilter == null || chain === chainFilter;
    if (atomName === "CA" && atom.resi > 0 && inFilter && !caByResidue.has(atom.resi)) {
      caByResidue.set(atom.resi, [x, y, z]);
    }
  }
  return { lines, atoms, caByResidue };
}

export function formatPdbCoord(value: number): string {
  const n = Number.isFinite(value) ? value : 0;
  return n.toFixed(3).padStart(8, " ");
}
