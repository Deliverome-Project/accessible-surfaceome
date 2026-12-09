/**
 * Pure 3Dmol styling and legend-helper logic for L1Structure3D (monomer + Schweke homomer).
 */
import {
  L1_CASSETTE_COLOR,
  L1_NONNATIVE_COLOR,
  TOPOLOGY_COLORS,
} from "../../lib/structure-viewer-types";
import {
  l1ModelStateRuns,
  type HomomerSequenceAlignment,
  type L1ModelMap,
} from "../../lib/l1-design";

export interface L1Mark {
  resi: number;
  color: string;
  radius: number;
  stick?: boolean;
  label?: string;
  hover?: string;
}

export interface L1MultimerSpec {
  stoichiometry: number;
  ecdOnly: boolean;
  canonicalSequence: string | null;
  marksAligned: boolean;
}

export interface Viewer3D {
  addModel: (data: string, fmt: string) => unknown;
  removeModel?: (model: unknown) => void;
  setStyle: (sel: object, style: object) => void;
  addStyle: (sel: object, style: object) => void;
  addSphere: (spec: object) => void;
  addBox: (spec: object) => void;
  addLabel: (text: string, opts: object) => void;
  removeAllLabels: () => void;
  setClickable: (sel: object, on: boolean, cb: (atom: { resi: number }) => void) => void;
  setHoverable?: (
    sel: object,
    on: boolean,
    hoverCb: (atom: { resi: number; resn?: string; chain?: string }) => void,
    unhoverCb: () => void,
  ) => void;
  zoomTo: (sel?: object) => void;
  center: (sel?: object, animationDuration?: number) => void;
  getView?: () => number[];
  setView?: (view: number[]) => void;
  render: () => void;
  clear: () => void;
  resize: () => void;
}

export const OUTSIDE_COLOR = "#ECEEF1";
export const L1_SIDE_COLORS: Record<string, string> = { ...TOPOLOGY_COLORS, O: "#A5ACB8" };
export const L1_SIDE_LABELS: Record<string, string> = {
  M: "TM helix",
  O: "Extracellular",
  I: "Cytoplasmic",
  S: "Signal peptide",
  B: "β strand",
};
export const PARTNER_CHAIN_COLORS = ["#93C5FD", "#C4B5FD", "#6EE7B7", "#FCD34D", "#F9A8D4", "#A5F3FC", "#FCA5A5"];

function alignedStateRuns(
  topology: string,
  pdbToRef: Map<number, number>,
): { state: string; lo: number; hi: number }[] {
  const entries = [...pdbToRef.entries()].sort((a, b) => a[0] - b[0]);
  const runs: { state: string; lo: number; hi: number }[] = [];
  for (const [pdbResi, refResi] of entries) {
    if (refResi < 1 || refResi > topology.length) continue;
    const state = topology[refResi - 1];
    const last = runs[runs.length - 1];
    if (last && last.state === state && pdbResi === last.hi + 1) {
      last.hi = pdbResi;
    } else {
      runs.push({ state, lo: pdbResi, hi: pdbResi });
    }
  }
  return runs;
}

export function styleMultimerScene(
  v: Viewer3D,
  hm: HomomerSequenceAlignment & { primaryChain: string; chains: string[] },
  multimer: L1MultimerSpec,
  topology: string | null | undefined,
  marks: readonly L1Mark[],
): void {
  v.setStyle({ model: 0, chain: hm.primaryChain }, { cartoon: { color: "#9AA5B1", opacity: 1 } });
  if (topology && hm.pdbToRef.size > 0) {
    for (const r of alignedStateRuns(topology, hm.pdbToRef)) {
      const color = L1_SIDE_COLORS[r.state];
      if (color) {
        v.setStyle({ model: 0, chain: hm.primaryChain, resi: `${r.lo}-${r.hi}` }, { cartoon: { color, opacity: 1 } });
      }
    }
  }
  hm.chains.forEach((ch, idx) => {
    if (ch === hm.primaryChain) return;
    const partnerColor = PARTNER_CHAIN_COLORS[(idx - 1) % PARTNER_CHAIN_COLORS.length];
    v.setStyle({ model: 0, chain: ch }, { cartoon: { color: partnerColor, opacity: 0.78 } });
  });
  if (multimer.marksAligned && hm.refToPdb.size > 0) {
    for (const m of marks) {
      const pdbResi = hm.refToPdb.get(m.resi);
      if (pdbResi == null) continue;
      if (m.stick) {
        v.addStyle({ model: 0, chain: hm.primaryChain, resi: pdbResi }, { stick: { color: m.color, radius: 0.35 } });
      }
      v.addStyle(
        { model: 0, chain: hm.primaryChain, resi: pdbResi, atom: "CA" },
        { sphere: { color: m.color, radius: m.radius } },
      );
      if (m.label) {
        v.addLabel(m.label, {
          position: { model: 0, chain: hm.primaryChain, resi: pdbResi, atom: "CA" },
          fontSize: 11,
          fontColor: "#1F2933",
          backgroundColor: "#FFFFFF",
          backgroundOpacity: 0.82,
          inFront: true,
        } as object);
      }
    }
  }
}

export function styleMonomerScene(
  v: Viewer3D,
  opts: {
    shaded: boolean;
    topology?: string | null;
    map?: L1ModelMap | null;
    span: [number, number] | null;
    cassette: [number, number] | null;
    marks: readonly L1Mark[];
    termini: { n: number; c: number; chain: string } | null;
  },
): void {
  const { shaded, topology, map, span, cassette, marks, termini } = opts;
  if (shaded && topology && map) {
    v.setStyle({ model: 0 }, { cartoon: { color: OUTSIDE_COLOR, opacity: 1 } });
    for (const r of l1ModelStateRuns(topology, map)) {
      const color = L1_SIDE_COLORS[r.state];
      if (color) v.setStyle({ model: 0, resi: `${r.lo}-${r.hi}` }, { cartoon: { color } });
    }
    for (const [lo, hi] of map.nonNative) {
      v.setStyle({ model: 0, resi: `${lo}-${hi}` }, { cartoon: { color: L1_NONNATIVE_COLOR, thickness: 0.8 } });
    }
  } else {
    v.setStyle({ model: 0 }, { cartoon: { color: "#D6D9DE", opacity: 1 } });
    if (span) v.setStyle({ model: 0, resi: `${span[0]}-${span[1]}` }, { cartoon: { color: "#9AA5B1" } });
  }
  if (cassette) {
    v.setStyle(
      { model: 0, resi: `${cassette[0]}-${cassette[1]}` },
      { cartoon: { color: L1_CASSETTE_COLOR, thickness: 1.0 }, stick: { color: L1_CASSETTE_COLOR, radius: 0.14 } },
    );
  }
  // Generous invisible click/hover hit-spheres along the CA backbone (2.8 Å radius ->
  // continuous 5.6 Å tube) so clicking/hovering near a thin cartoon ribbon always lands.
  v.addStyle({ model: 0, atom: "CA" }, { clicksphere: { radius: 2.8 } });
  const labeledResis = new Set<number>();
  for (const m of marks) {
    if (m.stick) v.addStyle({ model: 0, resi: m.resi }, { stick: { color: m.color, radius: 0.35 } });
    v.addStyle({ model: 0, resi: m.resi, atom: "CA" }, { sphere: { color: m.color, radius: m.radius } });
    if (m.label) {
      labeledResis.add(m.resi);
      v.addLabel(m.label, {
        position: { model: 0, resi: m.resi, atom: "CA" },
        fontSize: 11,
        fontColor: "#1F2933",
        backgroundColor: "#FFFFFF",
        backgroundOpacity: 0.75,
        inFront: true,
      } as object);
    }
  }
  if (termini) {
    const addTerminusLabel = (text: "N" | "C", resi: number, dx: number, dy: number) => {
      const position = termini.chain
        ? { model: 0, chain: termini.chain, resi, atom: "CA" }
        : { model: 0, resi, atom: "CA" };
      v.addLabel(text, {
        position,
        fontSize: 11,
        fontColor: "#FFFFFF",
        backgroundColor: "#334155",
        backgroundOpacity: 0.85,
        borderThickness: 0,
        inFront: true,
        ...(labeledResis.has(resi) ? { screenOffset: { x: dx, y: dy } } : {}),
      } as object);
    };
    addTerminusLabel("N", termini.n, -14, -16);
    if (termini.c !== termini.n) {
      addTerminusLabel("C", termini.c, 14, -16);
    }
  }
}
