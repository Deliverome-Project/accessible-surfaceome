/**
 * Tagged refold layouts, model↔member residue projection, gene-page structure
 * variants, topology matching, and membrane/side shading maps for L1 models.
 */
import {
  deepTMHMMType,
  libraryVariantLabel,
  type LibraryTopologyRow,
  type StructureVariantLibraryInput,
} from "../structure-viewer-types";
import {
  l1StructureUrl,
  type L1DesignFile,
  type L1Member,
  type L1Structure,
} from "./types";

/** Map a residue picked on a model to the member's own numbering (native models only). */
export function modelToMemberResidue(modelResidue: number, structure: Pick<L1Structure, "kind" | "residue_offset">): number | null {
  if (structure.kind !== "native") return null;
  return modelResidue - (structure.residue_offset ?? 0);
}

/**
 * How a model's residues line up with the member's own numbering, for marks and clicks.
 * Native: one shifted segment. Tagged refold: the native stretches around the cassette
 * (and any leader), from taggedModelLayout, which needs no topology. Null when the
 * numbers cannot describe one construct, so nothing is drawn at a wrong residue.
 */
export function l1ResidueSegments(
  member: Pick<L1Member, "ordered_length_aa" | "sites">,
  model: Pick<L1Structure, "kind" | "site_id" | "residue_offset" | "cassette_first_model_residue" | "cassette_last_model_residue" | "model_length_aa">,
): TaggedModelLayout["segments"] | null {
  const L = member.ordered_length_aa;
  if (!L) return null;
  if (model.kind === "native") return [{ unpLo: 1, unpHi: L, offset: model.residue_offset ?? 0 }];
  const site = member.sites.find((s) => s.site_id === model.site_id);
  const cf = model.cassette_first_model_residue;
  const layout = taggedModelLayout({
    memberLength: L,
    insertAfter: site ? site.insert_after_residue : cf != null ? cf - 1 : null,
    leader: site?.leader ?? null,
    cassetteFirst: cf,
    cassetteLast: model.cassette_last_model_residue,
    modelLength: model.model_length_aa,
  });
  return layout ? layout.segments : null;
}

/** Member residue -> model residue, or null where the model does not carry it. */
export function memberToModel(r: number, segments: TaggedModelLayout["segments"] | null): number | null {
  const seg = segments?.find((sg) => r >= sg.unpLo && r <= sg.unpHi);
  return seg ? r + seg.offset : null;
}

/** Model residue -> member residue, or null for cassette / leader / outside residues. */
export function modelToMember(resi: number, segments: TaggedModelLayout["segments"] | null): number | null {
  const seg = segments?.find((sg) => resi - sg.offset >= sg.unpLo && resi - sg.offset <= sg.unpHi);
  return seg ? resi - seg.offset : null;
}

/** The one name for an L1 member's ordered design, everywhere it is shown. */
export const L1_DESIGNED_ORF_LABEL = "Designed ORF (L1)";

/** Where a tagged refold's residues come from, in the model's own numbering. */
export interface TaggedModelLayout {
  /** member residue r is model residue r + offset, for unpLo <= r <= unpHi. */
  segments: { unpLo: number; unpHi: number; offset: number }[];
  cassette: [number, number];
  /** Model residues that are neither the member's native chain nor the cassette:
   *  the residues an Igk leader leaves after cleavage, or a snorkel's TM module. */
  nonNative: [number, number][];
}

/**
 * Lay a tagged refold out against the member's native numbering.
 *
 * The model is [prefix][cassette][tail]. The tail is always the member's C-terminal
 * end, so it is aligned from the end; the prefix is the member's own residues 1..k
 * unless an Igk leader replaced them (then the prefix is the leader's remnant, not
 * native). Whatever prefix residue is not native (a leader remnant, a snorkel module)
 * is reported as non-native rather than painted as protein. Returns null when the
 * numbers cannot describe one construct, so a wrong map never reaches the viewer.
 */
export function taggedModelLayout(a: {
  memberLength: number | null | undefined;
  insertAfter: number | null | undefined;
  leader: string | null | undefined;
  cassetteFirst: number | null | undefined;
  cassetteLast: number | null | undefined;
  modelLength: number | null | undefined;
}): TaggedModelLayout | null {
  const L = a.memberLength, ins = a.insertAfter, cf = a.cassetteFirst, cl = a.cassetteLast, ml = a.modelLength;
  if (![L, ins, cf, cl, ml].every((v) => Number.isInteger(v))) return null;
  const [len, after, first, last, model] = [L, ins, cf, cl, ml] as number[];
  if (len < 1 || after < 0 || after > len || first < 1 || last < first || last > model) return null;
  const tail = model - last;
  if (tail > len) return null;
  const prefix = a.leader ? 0 : Math.max(0, Math.min(after, first - 1, len - tail));
  const segments: TaggedModelLayout["segments"] = [];
  if (prefix > 0) segments.push({ unpLo: 1, unpHi: prefix, offset: 0 });
  if (tail > 0) segments.push({ unpLo: len - tail + 1, unpHi: len, offset: last - (len - tail) });
  const nonNative: [number, number][] = prefix + 1 <= first - 1 ? [[prefix + 1, first - 1]] : [];
  return { segments, cassette: [first, last], nonNative };
}

/**
 * One gene-page structure tab per current L1 member with a built pick: the refold of
 * the WHOLE ordered tagged protein, its cassette laid out for its own colour.
 *
 * Paired with the member's v1 topology by design id AND ordered-length (and sequence
 * sha when both carry one), for the same reason libraryStructureVariants pairs by
 * candidate id: a model coloured with another proteoform's topology looks plausible.
 */
export function l1TaggedStructureVariants(
  file: L1DesignFile | null,
  topologyRows: readonly LibraryTopologyRow[] | null | undefined,
): StructureVariantLibraryInput[] {
  if (!file) return [];
  const out: StructureVariantLibraryInput[] = [];
  for (const m of file.members) {
    if (!m.design_id) continue;
    const site = m.sites.find((s) => s.is_primary && s.status === "built");
    if (!site) continue;
    const fold =
      m.structures.find((st) => st.kind === "tagged" && st.site_id === site.site_id && st.is_chosen) ??
      m.structures.find((st) => st.kind === "tagged" && st.site_id === site.site_id);
    if (!fold) continue;
    const url = l1StructureUrl(fold);
    const topo = (topologyRows ?? []).find(
      (t) =>
        t.candidate_id === m.design_id &&
        (t.per_residue_topology ?? "").length === m.ordered_length_aa &&
        (!m.sequence_sha256 ||
          !(t as { sequence_sha256?: string | null }).sequence_sha256 ||
          (t as { sequence_sha256?: string | null }).sequence_sha256 === m.sequence_sha256),
    );
    const layout = taggedModelLayout({
      memberLength: m.ordered_length_aa,
      insertAfter: site.insert_after_residue,
      leader: site.leader,
      cassetteFirst: fold.cassette_first_model_residue,
      cassetteLast: fold.cassette_last_model_residue,
      modelLength: fold.model_length_aa,
    });
    if (!url || !layout || !m.ordered_length_aa) continue;
    // No v1 topology for this exact sequence (newer designs are not in the topology
    // table yet): draw the native chain uncoloured rather than drop the tab, so every
    // built pick still shows its tag. "?" is no topology state, so nothing paints it.
    const topology = topo?.per_residue_topology ?? "?".repeat(m.ordered_length_aa);
    const type = topo?.per_residue_topology ? deepTMHMMType(topology) : (m.n_tm ?? 0) > 0 ? "TM" : "SP";
    const verdict = fold.refold_verdict ? `, refold ${fold.refold_verdict}` : "";
    out.push({
      source: "library",
      id: `library-tagged-${m.design_id}`,
      label: L1_DESIGNED_ORF_LABEL,
      sublabel: `${m.design_id}${topo ? ` · ${libraryVariantLabel(topo)}` : ""}`,
      topology,
      deeptmhmm_type: type,
      pdb_url: url,
      candidate_id: m.design_id,
      tranche: "l1",
      candidate_set: m.candidate_set,
      model_source: fold.source,
      proteoform_match: "tagged_construct",
      residue_offset: 0,
      display_range: null,
      note:
        `The ordered tagged protein (${m.rung}, ${m.member_id}), folded whole: ` +
        `the ${layout.cassette[1] - layout.cassette[0] + 1}-aa cassette is orange` +
        (layout.nonNative.length ? ", other non-native residues olive" : "") +
        `${verdict}.` +
        (topo ? "" : " No topology for this exact sequence yet, so the native chain is uncoloured."),
      segments: layout.segments,
      cassette_range: layout.cassette,
      nonnative_ranges: layout.nonNative,
      refold_verdict: fold.refold_verdict ?? null,
    });
  }
  return out;
}

/**
 * The library tabs the gene page shows once the L1 design load is in hand: each current
 * L1 member's tagged refold replaces its native tab, and a tab for an L1 design that is
 * no longer a member is dropped (TFRC's retired 81-aa isoform l1-p2520 was the case:
 * the stale native tab read as "a tiny fragment"). Non-L1 tabs pass through. Without
 * the load nothing changes.
 */
export function withL1DesignVariants(
  libraryTabs: StructureVariantLibraryInput[],
  file: L1DesignFile | null,
  topologyRows: readonly LibraryTopologyRow[] | null | undefined,
): StructureVariantLibraryInput[] {
  if (!file || !file.members.length) return libraryTabs;
  const current = new Set(file.members.map((m) => m.design_id).filter(Boolean) as string[]);
  const tagged = l1TaggedStructureVariants(file, topologyRows);
  const replaced = new Set(tagged.map((t) => t.candidate_id));
  const kept = libraryTabs.filter((t) => {
    const isL1 = (t.tranche ?? "").toLowerCase() === "l1" || t.candidate_id.startsWith("l1-");
    if (!isL1) return true;
    return current.has(t.candidate_id) && !replaced.has(t.candidate_id);
  });
  return [...tagged, ...kept];
}

/** Library-membership marks once the load is in hand: a retired L1 design marks no tab,
 *  and a member with its own Designed ORF (L1) entry marks only that entry. */
export function currentL1Memberships<T extends { candidate_id: string; library: string | null }>(
  byAcc: Map<string, T[]>,
  file: L1DesignFile | null,
): Map<string, T[]> {
  if (!file || !file.members.length) return byAcc;
  const current = new Set(file.members.map((m) => m.design_id).filter(Boolean) as string[]);
  // A member shown as its own Designed ORF (L1) entry is not ALSO badged "L1" on the
  // canonical / isoform tab of the same sequence: one entry for the construct.
  const designed = new Set(l1TaggedStructureVariants(file, []).map((v) => v.candidate_id));
  const out = new Map<string, T[]>();
  for (const [acc, ms] of byAcc) {
    const keep = ms.filter((m) => {
      if ((m.library ?? "").toLowerCase() !== "l1") return true;
      return current.has(m.candidate_id) && !designed.has(m.candidate_id);
    });
    if (keep.length) out.set(acc, keep);
  }
  return out;
}

/**
 * The topology row that describes THIS member's ordered protein, or null.
 *
 * Paired by `candidate_id` == `design_id` (or, when the gene record lacks a
 * `library_designed_topology` row for this member, by exact `sequence_sha256` match
 * against a canonical/isoform topology row) and checked for length agreement.
 */
export function l1MemberTopology(
  rows: readonly LibraryTopologyRow[] | null | undefined,
  member: Pick<L1Member, "design_id" | "ordered_length_aa"> & { sequence_sha256?: string | null },
): LibraryTopologyRow | null {
  if (!rows?.length) return null;
  const byId = member.design_id
    ? rows.find((r) => r.candidate_id && r.candidate_id === member.design_id)
    : undefined;
  const row =
    byId ??
    (member.sequence_sha256
      ? rows.find((r) => !r.candidate_id && r.sequence_sha256 === member.sequence_sha256)
      : undefined);
  const topo = row?.per_residue_topology ?? "";
  if (!row || !topo) return null;
  // Sequence is the match of record: when both sides carry a hash they must agree, so a
  // redesigned member that kept its design id never borrows the old protein's topology.
  const rowSha = row.sequence_sha256 ?? null;
  if (member.sequence_sha256 && rowSha && rowSha !== member.sequence_sha256) return null;
  // Only the v1 alphabet is drawn; a row from another tool is not this palette's input.
  if (row.tool && row.tool !== "deeptmhmm_v1") return null;
  // `ordered_length_aa` arrives as a string on the record's rows and as a number on the
  // design payload, so compare numerically rather than by identity.
  const rowLen = Number(row.ordered_length_aa ?? NaN);
  if (Number.isFinite(rowLen) && rowLen !== topo.length) return null;
  const memberLen = member.ordered_length_aa;
  if (memberLen != null && memberLen !== topo.length) return null;
  return row;
}

/** The topology states actually present in a string, in legend order. */
export function topologyStatesPresent(topology: string): string[] {
  const seen = new Set(topology);
  return ["M", "O", "I", "S", "B"].filter((s) => seen.has(s));
}

// ------------------------------------------------- membrane + side shading on L1 models

/** How a model's residues relate to the member's ordered protein, for side shading. */
export interface L1ModelMap {
  /** member residue r is model residue r + offset, for unpLo <= r <= unpHi. */
  segments: { unpLo: number; unpHi: number; offset: number }[];
  /** Tagged refolds: the cassette, in model numbering. */
  cassette: [number, number] | null;
  /** Model residues that are neither native nor cassette (an Igk leader remnant). */
  nonNative: [number, number][];
  /** Topology state of the residue the cassette is inserted after (residue 1 for an
   *  N-terminal or Igk-led tag, or "O" for a C-terminal snorkel whose reversed TM
   *  displays the tag extracellularly): the side of the membrane the tag is designed to sit on. */
  cassetteSide: string | null;
  /** True when the tagged model uses a C-terminal snorkel TM module spanning from a
   *  cytoplasmic C-terminus to display the tag extracellularly. */
  isSnorkel?: boolean;
  /** Set when the refold's site is not in the member's site list (a refold of an earlier
   *  pick): the residue its cassette follows, read off the model itself. */
  unlistedSiteInsertAfter?: number | null;
}

/**
 * Map one of a member's models onto the member's own numbering, so the member's v1
 * topology can be painted on it. Native: one shift by `residue_offset`. Tagged: the
 * piecewise layout around the cassette ({@link taggedModelLayout}). Null when the
 * numbers do not describe one construct; the caller then draws no shading rather than
 * shading drawn from a wrong map.
 */
export function l1ModelMap(
  member: Pick<L1Member, "ordered_length_aa" | "sites">,
  model: Pick<L1Structure, "kind" | "site_id" | "residue_offset" | "cassette_first_model_residue" | "cassette_last_model_residue" | "model_length_aa">,
  topology: string,
): L1ModelMap | null {
  const L = member.ordered_length_aa ?? topology.length;
  if (!topology || L !== topology.length) return null;
  if (model.kind === "native") {
    return { segments: [{ unpLo: 1, unpHi: L, offset: model.residue_offset ?? 0 }], cassette: null, nonNative: [], cassetteSide: null };
  }
  const site = member.sites.find((s) => s.site_id === model.site_id);
  if (!site) {
    // A refold whose site id is no longer among the member's sites (a refold of an
    // earlier pick). Map it from the model alone, and only when the numbers leave no
    // room for a leader or any other non-native residue: native 1..k, cassette, then
    // native k+1..L to the end of the model.
    const cf = model.cassette_first_model_residue, cl = model.cassette_last_model_residue, ml = model.model_length_aa;
    if (cf == null || cl == null || ml == null || cf - 1 + (ml - cl) !== L || cf < 1) return null;
    const after = cf - 1;
    const layout = taggedModelLayout({ memberLength: L, insertAfter: after, leader: null, cassetteFirst: cf, cassetteLast: cl, modelLength: ml });
    if (!layout || layout.nonNative.length) return null;
    return {
      segments: layout.segments, cassette: layout.cassette, nonNative: [],
      cassetteSide: topology.charAt(Math.max(after, 1) - 1) || null, unlistedSiteInsertAfter: after,
    };
  }
  const layout = taggedModelLayout({
    memberLength: L,
    insertAfter: site.insert_after_residue,
    leader: site.leader,
    cassetteFirst: model.cassette_first_model_residue,
    cassetteLast: model.cassette_last_model_residue,
    modelLength: model.model_length_aa,
  });
  if (!layout) return null;
  const isSnorkel = /snorkel/i.test(site.decision ?? "") || /snorkel/i.test(site.cassette ?? "");
  const ins = site.insert_after_residue ?? 0;
  const at = site.leader || ins < 1 ? 1 : Math.min(ins, L);
  return {
    segments: layout.segments,
    cassette: layout.cassette,
    nonNative: layout.nonNative,
    cassetteSide: isSnorkel ? "O" : topology.charAt(at - 1) || null,
    ...(isSnorkel ? { isSnorkel: true } : {}),
  };
}

/** Runs of one topology state, already projected into MODEL numbering. */
export function l1ModelStateRuns(topology: string, map: Pick<L1ModelMap, "segments">): { state: string; lo: number; hi: number }[] {
  const out: { state: string; lo: number; hi: number }[] = [];
  let start = 1;
  for (let i = 1; i <= topology.length; i += 1) {
    const st = topology.charAt(i - 1);
    if (i < topology.length && topology.charAt(i) === st) continue;
    for (const seg of map.segments) {
      const a = Math.max(start, seg.unpLo);
      const b = Math.min(i, seg.unpHi);
      if (b >= a) out.push({ state: st, lo: a + seg.offset, hi: b + seg.offset });
    }
    start = i + 1;
  }
  return out;
}

/** Model residue -> member residue through a map's segments; null off the native chain. */
export function l1ModelToMember(map: Pick<L1ModelMap, "segments">): (modelResi: number) => number | null {
  return (r: number) => {
    for (const s of map.segments) if (r >= s.unpLo + s.offset && r <= s.unpHi + s.offset) return r - s.offset;
    return null;
  };
}

/** Half-thickness of the drawn bilayer, from the TM-helix midplane: the ~30 Å
 *  hydrocarbon core. */
export const L1_MEMBRANE_HALF_THICKNESS = 15;
