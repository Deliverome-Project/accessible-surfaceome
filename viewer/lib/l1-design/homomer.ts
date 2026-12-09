/**
 * Pure PDB chain extraction and reference-sequence residue alignment for
 * optional Schweke et al. (2024) AF2 homo-oligomer views in the L1 review UI.
 *
 * Schweke's pipeline (`nodiso3`) frequently trims disordered N-/C-terminal tails
 * (or internal disordered loops) and renumbers each subunit 1..L_trimmed, so PDB
 * residue numbers MUST be aligned to the canonical amino acid sequence before
 * drawing topology shading or proposed tag sites.
 */

const AA3_TO_1: Record<string, string> = {
  ALA: "A",
  ARG: "R",
  ASN: "N",
  ASP: "D",
  CYS: "C",
  GLN: "Q",
  GLU: "E",
  GLY: "G",
  HIS: "H",
  ILE: "I",
  LEU: "L",
  LYS: "K",
  MET: "M",
  PHE: "F",
  PRO: "P",
  SER: "S",
  THR: "T",
  TRP: "W",
  TYR: "Y",
  VAL: "V",
  MSE: "M",
};

export interface PdbChainResidues {
  chainId: string;
  resis: number[];
  seq: string;
}

export interface HomomerSequenceAlignment {
  /** Maps PDB residue number on the primary chain -> 1-based canonical residue number. */
  pdbToRef: Map<number, number>;
  /** Maps 1-based canonical residue number -> PDB residue number on the primary chain. */
  refToPdb: Map<number, number>;
  /** Min and max 1-based canonical residues aligned, or null if alignment failed. */
  refRange: [number, number] | null;
}

/** Distinct PDB chain IDs in order of first ATOM appearance. */
export function extractPdbChains(pdbText: string): string[] {
  const seen = new Set<string>();
  const out: string[] = [];
  for (const line of pdbText.split("\n")) {
    if (!line.startsWith("ATOM  ") || line.length < 26) continue;
    const ch = line[21].trim() || "A";
    if (!seen.has(ch)) {
      seen.add(ch);
      out.push(ch);
    }
  }
  return out;
}

/** Ordered unique Cα (residue number, 1-letter amino acid) sequence for one chain. */
export function extractChainSequence(pdbText: string, chainId?: string): PdbChainResidues {
  let target = chainId;
  const resis: number[] = [];
  const chars: string[] = [];
  const seen = new Set<number>();
  for (const line of pdbText.split("\n")) {
    if (!line.startsWith("ATOM  ") || line.length < 26) continue;
    if (line.slice(12, 16).trim() !== "CA") continue;
    const ch = line[21].trim() || "A";
    if (!target) target = ch;
    if (ch !== target) continue;
    const resi = Number.parseInt(line.slice(22, 26).trim(), 10);
    if (!Number.isFinite(resi) || seen.has(resi)) continue;
    seen.add(resi);
    const aa = AA3_TO_1[line.slice(17, 20).trim().toUpperCase()] ?? "X";
    resis.push(resi);
    chars.push(aa);
  }
  return { chainId: target ?? "A", resis, seq: chars.join("") };
}

/**
 * Align a PDB chain's amino acid sequence onto the canonical reference sequence.
 * Handles exact full-length matches, N-/C-terminal trimming (fast O(N) path), and
 * internal disordered-loop trims via monotonic anchor extension.
 * Returns empty maps when < 50% of the chain matches the reference (fail-closed so
 * misaligned markers are never drawn).
 */
export function alignChainToReference(
  chain: PdbChainResidues,
  refSeq: string | null | undefined,
): HomomerSequenceAlignment {
  const empty: HomomerSequenceAlignment = {
    pdbToRef: new Map(),
    refToPdb: new Map(),
    refRange: null,
  };
  if (!refSeq || !chain.seq || chain.resis.length === 0) return empty;
  const ref = refSeq.toUpperCase();
  const q = chain.seq.toUpperCase();
  const n = q.length;

  // Fast path: full contiguous match (covers both full-length and N/C-trimmed Schweke PDBs).
  const exactIdx = ref.indexOf(q);
  if (exactIdx >= 0) {
    const pdbToRef = new Map<number, number>();
    const refToPdb = new Map<number, number>();
    for (let i = 0; i < n; i += 1) {
      const pdbResi = chain.resis[i];
      const refResi = exactIdx + i + 1;
      pdbToRef.set(pdbResi, refResi);
      refToPdb.set(refResi, pdbResi);
    }
    return { pdbToRef, refToPdb, refRange: [exactIdx + 1, exactIdx + n] };
  }

  // General path: monotonic 10-aa anchor extension (handles internal disordered-loop trims).
  const K = 10;
  if (n < K) return empty;
  const pdbToRef = new Map<number, number>();
  const refToPdb = new Map<number, number>();
  let qi = 0;
  let refCursor = 0;
  let minRef = Number.POSITIVE_INFINITY;
  let maxRef = Number.NEGATIVE_INFINITY;

  while (qi + K <= n) {
    const kmer = q.slice(qi, qi + K);
    const hit = kmer.includes("X") ? -1 : ref.indexOf(kmer, refCursor);
    if (hit < 0) {
      qi += 1;
      continue;
    }
    // Extend backward from anchor start without overwriting prior mappings.
    let loQ = qi;
    let loR = hit;
    while (loQ > 0 && loR > refCursor && q[loQ - 1] === ref[loR - 1] && !pdbToRef.has(chain.resis[loQ - 1])) {
      loQ -= 1;
      loR -= 1;
    }
    // Extend forward while matching.
    let hiQ = qi + K;
    let hiR = hit + K;
    while (hiQ < n && hiR < ref.length && q[hiQ] === ref[hiR]) {
      hiQ += 1;
      hiR += 1;
    }
    for (let i = loQ; i < hiQ; i += 1) {
      const pdbResi = chain.resis[i];
      const refResi = loR + (i - loQ) + 1;
      pdbToRef.set(pdbResi, refResi);
      refToPdb.set(refResi, pdbResi);
      if (refResi < minRef) minRef = refResi;
      if (refResi > maxRef) maxRef = refResi;
    }
    qi = hiQ;
    refCursor = hiR;
  }

  if (pdbToRef.size < Math.ceil(n * 0.5)) return empty;
  return {
    pdbToRef,
    refToPdb,
    refRange: Number.isFinite(minRef) && Number.isFinite(maxRef) ? [minRef, maxRef] : null,
  };
}
