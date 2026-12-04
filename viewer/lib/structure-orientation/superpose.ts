/**
 * Horn's quaternion Kabsch superposition and PDB termini inspection.
 */
import {
  centroid,
  formatPdbCoord,
  matrixVecMul,
  parsePdbForOrientation,
  vectorAdd,
  vectorDot,
  vectorSub,
  type Mat3,
  type Vec3,
} from "./geometry";

export interface SuperposeResult {
  pdbText: string;
  rmsd: number;
  nAligned: number;
}

/**
 * Largest-eigenvalue unit eigenvector of a 4×4 real symmetric matrix via
 * cyclic Jacobi rotations (converges to < 1e-13 in < 10 sweeps).
 */
function largestEigenvector4(sym: number[][]): [number, number, number, number] {
  const a = sym.map((r) => [...r]);
  const v = [
    [1, 0, 0, 0],
    [0, 1, 0, 0],
    [0, 0, 1, 0],
    [0, 0, 0, 1],
  ];
  for (let sweep = 0; sweep < 25; sweep += 1) {
    let maxOff = 0;
    for (let p = 0; p < 4; p += 1) {
      for (let q = p + 1; q < 4; q += 1) {
        const apq = a[p][q];
        if (Math.abs(apq) > maxOff) maxOff = Math.abs(apq);
        if (Math.abs(apq) < 1e-13) continue;
        const tau = (a[q][q] - a[p][p]) / (2 * apq);
        const t = tau >= 0 ? 1 / (tau + Math.hypot(1, tau)) : -1 / (-tau + Math.hypot(1, tau));
        const c = 1 / Math.hypot(1, t);
        const s = t * c;
        const app = a[p][p];
        const aqq = a[q][q];
        a[p][p] = app - t * apq;
        a[q][q] = aqq + t * apq;
        a[p][q] = 0;
        a[q][p] = 0;
        for (let r = 0; r < 4; r += 1) {
          if (r !== p && r !== q) {
            const arp = a[r][p];
            const arq = a[r][q];
            a[r][p] = c * arp - s * arq;
            a[p][r] = a[r][p];
            a[r][q] = s * arp + c * arq;
            a[q][r] = a[r][q];
          }
          const vrp = v[r][p];
          const vrq = v[r][q];
          v[r][p] = c * vrp - s * vrq;
          v[r][q] = s * vrp + c * vrq;
        }
      }
    }
    if (maxOff < 1e-13) break;
  }
  let best = 0;
  for (let i = 1; i < 4; i += 1) {
    if (a[i][i] > a[best][best]) best = i;
  }
  const q: [number, number, number, number] = [v[0][best], v[1][best], v[2][best], v[3][best]];
  const n = Math.hypot(q[0], q[1], q[2], q[3]) || 1;
  return [q[0] / n, q[1] / n, q[2] / n, q[3] / n];
}

/** Parse Cα B-factor / pLDDT per residue on the first chain, normalized to 0–100. */
function caPlddtByResidue(pdbText: string): Map<number, number> {
  const raw = new Map<number, number>();
  let chain: string | null = null;
  let maxVal = 0;
  for (const line of String(pdbText || "").split(/\r?\n/)) {
    if (!line.startsWith("ATOM") || line.length < 66) continue;
    if (line.slice(12, 16).trim() !== "CA") continue;
    const ch = line.slice(21, 22);
    if (chain === null) chain = ch;
    else if (ch !== chain) continue;
    const resi = Number.parseInt(line.slice(22, 26).trim(), 10);
    const b = Number.parseFloat(line.slice(60, 66).trim());
    if (Number.isInteger(resi) && Number.isFinite(b) && b >= 0) {
      raw.set(resi, b);
      if (b > maxVal) maxVal = b;
    }
  }
  if (maxVal > 0 && maxVal <= 1.01) {
    for (const [k, v] of raw) raw.set(k, v * 100);
  }
  return raw;
}

/** Run one Horn quaternion Kabsch fit on matched coordinate arrays. */
function kabschFit(P: readonly Vec3[], Q: readonly Vec3[]): { R: Mat3; pMean: Vec3; qMean: Vec3; dists: number[]; rmsd: number } {
  const pMean = centroid(P as Vec3[])!;
  const qMean = centroid(Q as Vec3[])!;
  let sxx = 0, sxy = 0, sxz = 0;
  let syx = 0, syy = 0, syz = 0;
  let szx = 0, szy = 0, szz = 0;
  for (let i = 0; i < P.length; i += 1) {
    const px = P[i][0] - pMean[0];
    const py = P[i][1] - pMean[1];
    const pz = P[i][2] - pMean[2];
    const qx = Q[i][0] - qMean[0];
    const qy = Q[i][1] - qMean[1];
    const qz = Q[i][2] - qMean[2];
    sxx += px * qx; sxy += px * qy; sxz += px * qz;
    syx += py * qx; syy += py * qy; syz += py * qz;
    szx += pz * qx; szy += pz * qy; szz += pz * qz;
  }
  const N = [
    [sxx + syy + szz, syz - szy, szx - sxz, sxy - syx],
    [syz - szy, sxx - syy - szz, sxy + syx, szx + sxz],
    [szx - sxz, sxy + syx, -sxx + syy - szz, syz + szy],
    [sxy - syx, szx + sxz, syz + szy, -sxx - syy + szz],
  ];
  const [w, x, y, z] = largestEigenvector4(N);
  const R: Mat3 = [
    [1 - 2 * (y * y + z * z), 2 * (x * y - w * z), 2 * (x * z + w * y)],
    [2 * (x * y + w * z), 1 - 2 * (x * x + z * z), 2 * (y * z - w * x)],
    [2 * (x * z - w * y), 2 * (y * z + w * x), 1 - 2 * (x * x + y * y)],
  ];
  const dists: number[] = [];
  let sqErr = 0;
  for (let i = 0; i < P.length; i += 1) {
    const rot = matrixVecMul(R, vectorSub(P[i], pMean));
    const aligned = vectorAdd(rot, qMean);
    const d = vectorSub(aligned, Q[i]);
    const sq = vectorDot(d, d);
    dists.push(Math.sqrt(sq));
    sqErr += sq;
  }
  return { R, pMean, qMean, dists, rmsd: Math.sqrt(sqErr / P.length) };
}

/**
 * Superpose `mobilePdb` onto `targetPdb` using Horn's quaternion Kabsch
 * alignment over the well-ordered core of the matched `[mobileResi, targetResi]`
 * Cα pairs. Guarantees a proper rotation (det R = +1, no reflections).
 *
 * Aligning over all residues equally lets long disordered N/C termini (pLDDT < 50)
 * pull the folded transmembrane / ectodomain core 10–25 Å out of register. We
 * therefore seed on residues confident in both models (pLDDT ≥ 70, falling back
 * to ≥ 50 then all pairs when fewer than 12 residues qualify) and run up to five
 * PyMOL-style outlier-trimming cycles so flexible loops/hinges never drag the core.
 */
export function superposePdbOntoTarget(
  mobilePdb: string,
  targetPdb: string,
  pairs: readonly [number, number][],
): SuperposeResult | null {
  const mobile = parsePdbForOrientation(mobilePdb);
  const target = parsePdbForOrientation(targetPdb);
  const mobPlddt = caPlddtByResidue(mobilePdb);
  const tgtPlddt = caPlddtByResidue(targetPdb);

  const matched: { p: Vec3; q: Vec3; mP: number; tP: number }[] = [];
  for (const [mRes, tRes] of pairs) {
    const p = mobile.caByResidue.get(mRes);
    const q = target.caByResidue.get(tRes);
    if (p && q) {
      matched.push({ p, q, mP: mobPlddt.get(mRes) ?? 0, tP: tgtPlddt.get(tRes) ?? 0 });
    }
  }
  if (matched.length < 3) return null;

  const hi70 = matched.filter((x) => x.mP >= 70 && x.tP >= 70);
  const hi50 = matched.filter((x) => x.mP >= 50 && x.tP >= 50);
  const seed = hi70.length >= 12 ? hi70 : hi50.length >= 12 ? hi50 : matched;

  let active = seed;
  let fit = kabschFit(active.map((x) => x.p), active.map((x) => x.q));
  const minKeep = Math.max(12, Math.ceil(seed.length * 0.4));
  for (let cycle = 0; cycle < 5 && active.length >= 20 && fit.rmsd > 1.5; cycle += 1) {
    const cutoff = Math.max(3.5, 2.0 * fit.rmsd);
    const kept = active.filter((_, i) => fit.dists[i] <= cutoff);
    if (kept.length === active.length || kept.length < minKeep) break;
    active = kept;
    fit = kabschFit(active.map((x) => x.p), active.map((x) => x.q));
  }

  for (const atom of mobile.atoms) {
    const rot = matrixVecMul(fit.R, vectorSub([atom.x, atom.y, atom.z], fit.pMean));
    const aligned = vectorAdd(rot, fit.qMean);
    const line = mobile.lines[atom.lineIndex];
    mobile.lines[atom.lineIndex] =
      `${line.slice(0, 30)}${formatPdbCoord(aligned[0])}${formatPdbCoord(aligned[1])}${formatPdbCoord(aligned[2])}${line.length > 54 ? line.slice(54) : ""}`;
  }
  return { pdbText: mobile.lines.join("\n"), rmsd: fit.rmsd, nAligned: active.length };
}

/**
 * Return the N- and C-terminal Cα residue numbers (first and last `ATOM` Cα
 * records on the first chain) for labelling a PDB model's termini.
 */
export function pdbTerminiResidues(pdbText: string): { n: number; c: number; chain: string } | null {
  let chain: string | null = null;
  let first: number | null = null;
  let last: number | null = null;
  for (const line of String(pdbText || "").split(/\r?\n/)) {
    if (!line.startsWith("ATOM")) continue;
    if (line.length < 26) continue;
    if (line.slice(12, 16).trim() !== "CA") continue;
    const ch = line.slice(21, 22);
    if (chain === null) chain = ch;
    else if (ch !== chain) continue;
    const resi = Number.parseInt(line.slice(22, 26).trim(), 10);
    if (!Number.isInteger(resi)) continue;
    if (first === null) first = resi;
    last = resi;
  }
  return first !== null && last !== null ? { n: first, c: last, chain: (chain ?? "").trim() } : null;
}
