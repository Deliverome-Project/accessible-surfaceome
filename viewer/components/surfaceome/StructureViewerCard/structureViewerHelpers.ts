import type { ProjSegment } from "../../../lib/experimental-structure";
import type {
  AnchorCompartment,
  SurfaceBindAnchor,
} from "./structureViewerTypes";

/** Build the PDB-author-resSeq → topology(UniProt)-index lookup the
 *  orientation math consumes, inverting the forward ``u → u + offset``
 *  projection used for cartoon coloring. Returns ``null`` for resSeq
 *  outside every segment (unmapped fusion partners, ligands, gaps). */
export function makeResiToTopo(
  segments: ProjSegment[],
): (pdbResi: number) => number | null {
  return (pdbResi: number) => {
    for (const s of segments) {
      const lo = s.unpLo + s.offset;
      const hi = s.unpHi + s.offset;
      if (pdbResi >= lo && pdbResi <= hi) return pdbResi - s.offset;
    }
    return null;
  };
}

/** Derive the present-states list for the topology legend so it
 *  only shows colors that actually appear on the rendered cartoon. */
export function presentTopologyStates(topology: string): string[] {
  if (!topology) return [];
  const seen = new Set<string>();
  for (const ch of topology) seen.add(ch);
  return ["M", "O", "I", "S", "B"].filter((s) => seen.has(s));
}

/** Derive the per-compartment count map for the sites-mode legend. */
export function presentSitesCompartments(
  anchors: SurfaceBindAnchor[],
): Array<{ compartment: AnchorCompartment; count: number }> {
  const counts = new Map<AnchorCompartment, number>();
  for (const a of anchors) {
    counts.set(a.compartment, (counts.get(a.compartment) ?? 0) + 1);
  }
  return (
    ["extracellular", "intracellular", "membrane", "signal", "unknown"] as const
  )
    .filter((c) => counts.has(c))
    .map((compartment) => ({
      compartment,
      count: counts.get(compartment) ?? 0,
    }));
}

/** Lowercase the title and capitalize sentence start. */
function sentenceCase(s: string): string {
  const lower = s.toLowerCase();
  return lower.charAt(0).toUpperCase() + lower.slice(1);
}

/** Parse the TITLE block out of a PDB file. Returns ``null`` when no
 *  TITLE record is present. */
export function parsePdbTitle(pdb: string): string | null {
  const lines: string[] = [];
  for (const raw of pdb.split("\n")) {
    if (raw.startsWith("TITLE")) {
      lines.push(raw.slice(10).trim());
    } else if (lines.length > 0) {
      break;
    }
  }
  if (lines.length === 0) return null;
  const joined = lines.join(" ").replace(/\s+/g, " ").trim();
  return sentenceCase(joined);
}

/** pLDDT tone bucket: ≥90 success, ≥70 teal, ≥50 amber, <50 danger. */
export function plddtTone(p: number): "success" | "teal" | "amber" | "danger" {
  if (p >= 90) return "success";
  if (p >= 70) return "teal";
  if (p >= 50) return "amber";
  return "danger";
}

/** Collapse a per-residue topology string into per-state [start, end]
 *  ranges (1-indexed, inclusive). */
export function computeTopologyRanges(
  topology: string,
): Record<"M" | "O" | "I" | "S" | "B", [number, number][]> {
  const out: Record<string, [number, number][]> = {
    M: [],
    O: [],
    I: [],
    S: [],
    B: [],
  };
  if (!topology) return out as ReturnType<typeof computeTopologyRanges>;
  let state = topology.charAt(0);
  let start = 1;
  for (let i = 1; i < topology.length; i += 1) {
    const ch = topology.charAt(i);
    if (ch !== state) {
      if (state in out) out[state].push([start, i]);
      state = ch;
      start = i + 1;
    }
  }
  if (state in out) out[state].push([start, topology.length]);
  return out as ReturnType<typeof computeTopologyRanges>;
}

/** Mix ``hex`` toward black by ``fraction`` ∈ [0,1]. */
export function darkenHex(hex: string, fraction: number): string {
  const f = Math.max(0, Math.min(1, fraction));
  const cleaned = hex.startsWith("#") ? hex.slice(1) : hex;
  if (cleaned.length !== 6) return hex;
  const r = Number.parseInt(cleaned.slice(0, 2), 16);
  const g = Number.parseInt(cleaned.slice(2, 4), 16);
  const b = Number.parseInt(cleaned.slice(4, 6), 16);
  if (!Number.isFinite(r) || !Number.isFinite(g) || !Number.isFinite(b)) {
    return hex;
  }
  const dr = Math.round(r * (1 - f));
  const dg = Math.round(g * (1 - f));
  const db = Math.round(b * (1 - f));
  const hh = (n: number) => n.toString(16).padStart(2, "0");
  return `#${hh(dr)}${hh(dg)}${hh(db)}`;
}

/** Extract the unique sorted chain IDs present in a PDB text
 *  (ATOM/HETATM, column 22, 1-char). */
export function extractChainIds(pdbText: string): string[] {
  const seen = new Set<string>();
  for (const line of pdbText.split(/\r?\n/)) {
    if (!line.startsWith("ATOM") && !line.startsWith("HETATM")) continue;
    if (line.length < 22) continue;
    const ch = line.charAt(21);
    if (ch && ch !== " ") seen.add(ch);
  }
  return Array.from(seen).sort();
}

/** Extract min/max residue numbers from ATOM/HETATM records in a PDB. */
export function extractRenderedResidueRange(
  pdbText: string,
): { min: number; max: number } | null {
  let renderedMin = Number.POSITIVE_INFINITY;
  let renderedMax = Number.NEGATIVE_INFINITY;
  for (const line of pdbText.split(/\r?\n/)) {
    if (!line.startsWith("ATOM") && !line.startsWith("HETATM")) continue;
    if (line.length < 26) continue;
    const resi = Number.parseInt(line.slice(22, 26).trim(), 10);
    if (Number.isFinite(resi)) {
      if (resi < renderedMin) renderedMin = resi;
      if (resi > renderedMax) renderedMax = resi;
    }
  }
  if (!Number.isFinite(renderedMin) || !Number.isFinite(renderedMax)) {
    return null;
  }
  return { min: renderedMin, max: renderedMax };
}
