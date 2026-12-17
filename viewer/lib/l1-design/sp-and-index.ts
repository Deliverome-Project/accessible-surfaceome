/**
 * Signal-peptide and UniProt-diff summaries, plus index filtering, sorting,
 * gene grouping, and member labeling for the L1 review browser.
 */
import { geneSynonymRank, type SynonymOverlay } from "../gene-jump-entries";
import { libraryVariantLabel, type LibraryTopologyRow } from "../structure-viewer-types";
import {
  sitePickIndex,
  type L1Contact,
  type L1IndexMember,
  type L1Member,
  type L1Site,
  type L1SiteStatus,
  type L1SpDescription,
  type L1SpStatus,
  type L1Structure,
  type L1UniprotDiff,
} from "./types";

/** Chosen 3D models for one member: one best tagged refold per primary pick,
 *  ordered strictly by pick number (`pick 1` = tab 1, `pick 2` = tab 2, …),
 *  followed by native models. Duplicate refolds of the same pick, alternative-site
 *  folds, and earlier/unlisted sweep refolds are excluded. */
export function currentMemberModels(
  structures: readonly L1Structure[],
  sites: readonly (Pick<L1Site, "site_id" | "is_primary"> & { rank?: number | null })[],
): L1Structure[] {
  const chosen = structures.filter((s) => s.is_chosen);
  const primaryIds = new Set(sites.filter((s) => s.is_primary !== false).map((s) => s.site_id));
  const verdictRank = (s: L1Structure) => (s.refold_verdict === "pass" ? 0 : s.refold_verdict === "fail" ? 2 : 1);
  const betterFold = (a: L1Structure, b: L1Structure) =>
    verdictRank(a) - verdictRank(b) ||
    (b.mean_plddt ?? -1) - (a.mean_plddt ?? -1) ||
    a.structure_id.localeCompare(b.structure_id);

  // Deduplicate to one best refold per primary pick so a kept + superseded fold for the
  // same pick never show as separate tabs.
  const bestByPick = new Map<string, L1Structure>();
  for (const s of chosen) {
    if (s.kind !== "tagged" || s.site_id == null || !primaryIds.has(s.site_id)) continue;
    const prev = bestByPick.get(s.site_id);
    if (!prev || betterFold(s, prev) < 0) bestByPick.set(s.site_id, s);
  }
  const linked = [...bestByPick.values()].sort(
    (a, b) =>
      sitePickIndex(a.site_id, sites) - sitePickIndex(b.site_id, sites) ||
      betterFold(a, b),
  );
  const native = chosen.filter((s) => s.kind !== "tagged");
  return [...linked, ...native];
}

/** The member's current picks first, then alternatives by source and rank. */
export function sortSites(sites: readonly L1Site[]): L1Site[] {
  const srcOrder: Record<string, number> = { rung_builder: 0, ranker: 1, agent_proposer: 2 };
  return [...sites].sort(
    (a, b) =>
      Number(b.is_primary ?? true) - Number(a.is_primary ?? true) ||
      (srcOrder[a.site_source ?? "rung_builder"] ?? 9) - (srcOrder[b.site_source ?? "rung_builder"] ?? 9) ||
      (a.rank ?? 99) - (b.rank ?? 99) ||
      a.site_id.localeCompare(b.site_id),
  );
}

/** Contacts to draw: hidden-tier rows (ion sites, crystallization additives) only on
 *  request, since the contact agents treat those as hard negatives for ligand contact. */
export function visibleContacts(contacts: readonly L1Contact[], showHidden: boolean): L1Contact[] {
  return contacts.filter((c) => showHidden || c.confidence_tier !== "hidden");
}

/** true / false from the index; null when the API predates `has_snorkel`. */
export function memberHasSnorkel(m: { has_snorkel?: boolean | number | null }): boolean | null {
  const v = m.has_snorkel;
  if (v === null || v === undefined) return null;
  return v === true || v === 1;
}

const SP_SEARCH: Record<string, string[]> = {
  native: ["NATIVE SP", "SIGNAL PEPTIDE"],
  igk_swap: ["IGK", "IGΚ", "IGK SWAP", "LEADER"],
  igk_res1: ["IGK", "IGΚ", "IGK RES1", "LEADER"],
  none: [],
};

/** Members in the browser's order, filtered by rung / class / free text. */
export function filterIndex(
  members: readonly L1IndexMember[],
  f: {
    rung?: string; membraneClass?: string; query?: string; status?: string;
    /** "native" | "igk_swap" | "igk_res1" | "none" */
    sp?: string;
    /** "concerning" | "clean" (N-after-SP SignalP vs DeepTMHMM pre/post checks) */
    spConcern?: string;
    /** "yes" = differs from the UniProt canonical, "no" = identical */
    diff?: string;
    /** "yes" = uses a snorkel tag, "no" = does not */
    snorkel?: string;
    /** "concern" | "concern_high" | "clean" | "updated" | "verified" */
    assessment?: string;
    /** "mine" | "notmine" | "stale", against `reviewedByMe` / `staleDesignIds` (design ids) */
    reviewed?: string;
    reviewedByMe?: ReadonlySet<string>;
    staleDesignIds?: ReadonlySet<string>;
    /** Build-baked symbol -> aliases map (`/data/gene-synonyms.json`) so alt names
     *  like "CD20" -> MS4A1 or "Nav1.7" -> SCN9A match just like the main viewer. */
    synonyms?: SynonymOverlay | null;
  },
): L1IndexMember[] {
  const q = (f.query ?? "").trim().toUpperCase();
  const mine = f.reviewedByMe ?? new Set<string>();
  const stale = f.staleDesignIds ?? new Set<string>();
  const syn = f.synonyms ?? null;
  const rankOf = (m: L1IndexMember) =>
    q ? geneSynonymRank(m.gene_symbol, syn?.[m.gene_symbol], q) : 0;
  return members
    .filter((m) => !f.rung || m.rung === f.rung)
    .filter((m) => !f.membraneClass || m.membrane_class === f.membraneClass)
    .filter((m) => !f.status || (f.status === "none" ? m.pick_status.length === 0 : m.pick_status.includes(f.status as L1SiteStatus)))
    .filter((m) => !f.sp || indexSpStatus(m) === f.sp)
    .filter((m) => !f.spConcern || m.sp_concern === f.spConcern)
    .filter((m) => !f.diff || (f.diff === "yes" ? uniprotDiffers(m) === true : uniprotDiffers(m) === false))
    .filter((m) => !f.snorkel || (f.snorkel === "yes" ? memberHasSnorkel(m) === true : memberHasSnorkel(m) === false))
    .filter((m) => {
      if (!f.assessment) return true;
      if (f.assessment === "concern_high") return m.assessment === "concern" && m.assessment_confidence === "high";
      if (f.assessment === "clean") return m.assessment === "verified" || m.assessment === "updated";
      return m.assessment === f.assessment;
    })
    .filter((m) => {
      if (!f.reviewed) return true;
      const id = m.design_id ?? m.member_id;
      if (f.reviewed === "stale") return stale.has(id);
      return (f.reviewed === "mine") === mine.has(id);
    })
    .filter(
      (m) =>
        !q ||
        rankOf(m) < 6 ||
        m.member_id.toUpperCase() === q ||
        (m.design_id ?? "").toUpperCase() === q ||
        // Words that name a class, a rung or an SP type match those too, so "gpcr",
        // "c-terminal", "snorkel" or "igk" find members without opening the filters.
        (q.length >= 3 &&
          (m.membrane_class.toUpperCase().includes(q) ||
            m.rung.toUpperCase().includes(q) ||
            (m.variant_label ?? "").toUpperCase().includes(q) ||
            (memberHasSnorkel(m) === true && "SNORKEL".includes(q)) ||
            SP_SEARCH[indexSpStatus(m) ?? ""]?.some((w) => w.includes(q)) === true)),
    )
    .sort((a, b) => {
      if (q) {
        const d = rankOf(a) - rankOf(b);
        if (d !== 0) return d;
      }
      return a.gene_symbol.localeCompare(b.gene_symbol) || a.member_id.localeCompare(b.member_id);
    });
}

/**
 * SP status of an index row. The export's own `sp_status` wins; without it the status
 * is read off the primary pick: an Igk leader on an "N after SP" pick replaces the
 * native SP, on an "N at residue 1" pick it is added in front; no leader on "N after SP"
 * keeps the native SP. Other rungs say nothing about the SP, so they are "none" only
 * when the export says so and otherwise null (unknown). Null too when the index
 * predates `pick_leader`, so a filter cannot silently drop every member.
 */
export function indexSpStatus(m: Pick<L1IndexMember, "rung"> & { sp_status?: L1SpStatus | null; pick_leader?: string | null }): L1SpStatus | null {
  if (m.sp_status) return m.sp_status;
  if (m.pick_leader === undefined) return null;
  const lead = (m.pick_leader ?? "").toLowerCase();
  if (lead.startsWith("igk")) return m.rung.startsWith("N at residue 1") ? "igk_res1" : "igk_swap";
  if (m.rung.startsWith("N after SP")) return "native";
  return null;
}

/** true / false from the export; null when this load does not say. */
export function uniprotDiffers(m: { matches_uniprot_canonical?: boolean | number | null }): boolean | null {
  const v = m.matches_uniprot_canonical;
  if (v === null || v === undefined) return null;
  return !(v === true || v === 1);
}

/** "a substitution at 412 (A→V)", "residues 1–24 not in UniProt", ... one line each. */
export function uniprotDiffLines(diffs: readonly L1UniprotDiff[]): string[] {
  const span = (a: number | null, b: number | null) => (a == null ? "?" : a === b || b == null ? `${a}` : `${a}–${b}`);
  return diffs.map((d) => {
    const here = span(d.member_start, d.member_end);
    const there = span(d.uniprot_start, d.uniprot_end);
    const aa = d.member_aa || d.uniprot_aa ? ` (${d.uniprot_aa || "–"} → ${d.member_aa || "–"})` : "";
    switch (d.kind) {
      case "substitution": return `member ${here} differs from UniProt ${there}${aa}`;
      case "insertion": return `member ${here} not in UniProt${aa}`;
      case "deletion": return `UniProt ${there} missing from the member${aa}`;
      case "n_extension": return `member starts earlier: ${here} before UniProt residue 1`;
      case "c_extension": return `member runs past the UniProt C-terminus: ${here}`;
      case "n_truncation": return `member starts later: UniProt ${there} not ordered`;
      case "c_truncation": return `member ends early: UniProt ${there} not ordered`;
      default: return `${d.kind}: member ${here}, UniProt ${there}${aa}`;
    }
  });
}

/**
 * What the member does at its N-terminus, in words, from (best first) the export's
 * `sp_status` + `native_sp_last_residue`, the primary pick, or the member's own v1
 * topology (leading "S" residues).
 */
export function memberSp(member: Pick<L1Member, "rung" | "sites" | "sp_status" | "native_sp_last_residue" | "sp_evidence">, topology?: string | null): L1SpDescription {
  const pick = member.sites.find((s) => s.is_primary !== false);
  const leader = (pick?.leader ?? "").toLowerCase();
  const ins = pick?.insert_after_residue ?? null;
  const spEnd = member.native_sp_last_residue ?? null;
  const topoSp = topology ? (/^S+/.exec(topology)?.[0].length ?? 0) : 0;
  const status: L1SpStatus | null =
    member.sp_status ?? indexSpStatus({ rung: member.rung, pick_leader: pick ? pick.leader ?? null : undefined }) ??
    (topology ? (topoSp ? "native" : "none") : null);
  const evidence = member.sp_evidence ? ` (${member.sp_evidence})` : "";
  const isNtermRung = member.rung.startsWith("N ");
  // Only pull pick.reason into the N-terminus summary when the primary pick is actually
  // an N-terminal construct; internal-loop and C-terminal rationales belong on the SiteCard.
  const explicitWhy = (isNtermRung ? pick?.reason?.trim() : null) || member.sp_evidence?.trim() || null;
  const source = member.sp_status ? `design export${evidence}` : pick && (leader || member.rung.startsWith("N after SP")) ? "the primary pick" : topology ? "DeepTMHMM v1 topology" : "not known";
  if (status === "igk_swap") {
    const removed = ins != null && ins > 0 ? ins : spEnd;
    const sp = spEnd ? `native SP 1–${spEnd}` : "the native SP";
    const extra = removed && spEnd && removed > spEnd ? `; native 1–${removed} not in the construct` : "";
    return {
      status,
      text: spEnd
        ? `Igκ leader replaces ${sp}${extra}`
        : `Igκ leader replaces the native N-terminus${removed ? ` (native residues 1–${removed})` : ""}`,
      why: explicitWhy ?? "Native SP swapped for Igκ leader so the N-terminal tag cleaves cleanly and stays exposed.",
      band: removed ? { from: 1, to: removed, kind: "replaced" } : null,
      source,
    };
  }
  if (status === "igk_res1") {
    return {
      status,
      text: "Igκ leader added before residue 1 (no native signal peptide)",
      why: explicitWhy ?? "Extracellular N-terminus without a native SP; Igκ leader directs surface translocation of the tag.",
      band: null,
      source,
    };
  }
  if (status === "native") {
    const end = spEnd ?? (topoSp || null);
    return {
      status,
      text: `native signal peptide${end ? ` (cleaved 1–${end})` : ""}, kept${ins != null && member.rung.startsWith("N after SP") ? `; tag after residue ${ins}` : ""}`,
      why: explicitWhy ?? "Native SP retained; tag inserted after the cleavage site without needing an Igκ swap.",
      band: end ? { from: 1, to: end, kind: "native_sp" } : null,
      source: spEnd ? source : end ? "DeepTMHMM v1 topology" : source,
    };
  }
  if (status === "none") {
    return {
      status,
      text: "no signal peptide and no leader",
      why: null,
      band: null,
      source,
    };
  }
  return { status: null, text: "signal peptide: not stated for this member", why: null, band: null, source };
}

export function countBy<T>(rows: readonly T[], key: (r: T) => string): [string, number][] {
  const m = new Map<string, number>();
  for (const r of rows) m.set(key(r), (m.get(key(r)) ?? 0) + 1);
  return [...m.entries()].sort((a, b) => b[1] - a[1] || a[0].localeCompare(b[0]));
}

/**
 * One entry per gene, holding that gene's members in the browsing order they already
 * have.
 *
 * `filterIndex` sorts by gene symbol then member id, so a gene's members are already
 * adjacent; grouping preserves that order, which is what lets the ← → keys keep walking
 * member by member (nothing is skipped) while the list shows one entry per gene with its
 * library reference, isoform and ortholog members as tabs.
 */
export interface L1GeneGroup<T extends { gene_symbol: string }> {
  gene_symbol: string;
  members: T[];
  /** Index of this group's first member in the flat, filtered member list. */
  firstIndex: number;
}

export function groupByGene<T extends { gene_symbol: string }>(
  members: readonly T[],
): L1GeneGroup<T>[] {
  const out: L1GeneGroup<T>[] = [];
  members.forEach((m, i) => {
    const last = out[out.length - 1];
    if (last && last.gene_symbol === m.gene_symbol) last.members.push(m);
    else out.push({ gene_symbol: m.gene_symbol, members: [m], firstIndex: i });
  });
  return out;
}

/**
 * What to call a member on its gene's tab strip: the proteoform it encodes when the
 * topology row says (`libraryVariantLabel` reads the topology *cohort*, which is the only
 * field that knows whether a `library_reference` member is really the canonical or an
 * isoform), otherwise the coarse candidate_set + species the index carries.
 */
export function l1MemberTabLabel(
  member: Pick<L1IndexMember, "candidate_set" | "species">,
  topology?: LibraryTopologyRow | null,
): string {
  if (topology) return libraryVariantLabel(topology);
  const set = (member.candidate_set ?? "").toLowerCase();
  const species = (member.species ?? "").toLowerCase();
  if (set === "ortholog") return species ? `${species[0].toUpperCase()}${species.slice(1)} ortholog` : "Ortholog";
  if (set === "isoform") return "Isoform";
  if (set === "giant_truncation") return "Truncation";
  if (set === "library_reference") return species && species !== "human" ? `Reference (${species})` : "Reference";
  if (set === "expression_rescue") return "Rescue arm";
  return set ? set.replace(/_/g, " ") : "Member";
}

/**
 * Member chip wording on the review page. Every chip is a DESIGNED member, so the first
 * word says which library CDS it is (reference / isoform / ortholog), never a word that
 * could read as "the design vs something else". With the member's topology row in hand
 * it adds the protein that CDS orders: "UniProt canonical" when the reference orders
 * exactly UniProt's canonical sequence, "designed ORF" for an Ensembl-transcript
 * product with no UniProt entry of its own. SMIM7 is the case that read wrongly:
 * "Canonical 75 aa" and "Designed ORF 103 aa" looked like a canonical-vs-design toggle,
 * when they are the reference member and the isoform member, both ordered.
 */
export function l1MemberRoleLabel(
  member: Pick<L1IndexMember, "candidate_set" | "species"> & {
    variant_label?: string | null;
    proteoform?: { decision?: string; target?: string } | null;
  },
): string {
  const set = (member.candidate_set ?? "").toLowerCase();
  const species = (member.species ?? "").toLowerCase();
  const sp = species ? `${species[0].toUpperCase()}${species.slice(1)}` : "";
  if (set === "library_reference") return species && species !== "human" ? `${sp} reference CDS` : "Reference CDS";
  if (set === "isoform") return "Isoform CDS";
  if (set === "giant_truncation") {
    const label = (member.variant_label ?? member.proteoform?.target ?? "").trim();
    return label || "Ectodomain truncation CDS";
  }
  if (set === "ortholog") return sp ? `${sp} ortholog CDS` : "Ortholog CDS";
  if (set === "expression_rescue") return "Rescue-arm CDS";
  return set ? `${set.replace(/_/g, " ")} CDS` : "Member CDS";
}

/** What protein a member's CDS orders, from its topology row's cohort; null if unknown. */
export function l1OrderedProteinLabel(topology: LibraryTopologyRow | null | undefined): string | null {
  if (!topology) return null;
  const cohort = (topology.cohort ?? "").toLowerCase();
  if (cohort === "human_canonical") return "UniProt canonical";
  if (cohort.startsWith("human_isoform")) {
    const m = /-(\d+)$/.exec(topology.topology_acc ?? "");
    return m ? `UniProt isoform ${m[1]}` : "UniProt isoform";
  }
  if (cohort === "library_designed_orf") return "designed ORF (no UniProt entry)";
  if (cohort.startsWith("cyno") || cohort.startsWith("mouse")) return topology.topology_acc ? `UniProt ${topology.topology_acc}` : null;
  return null;
}

/**
 * Index of the next member whose gene starts with `letter`, searching forward from
 * `from` and wrapping, so pressing the same letter again walks that letter's genes
 * instead of sticking on the first one. -1 when no gene in view starts with it.
 */
export function nextIndexByLetter(
  members: readonly { gene_symbol: string }[],
  letter: string,
  from: number,
): number {
  const L = letter.toUpperCase();
  if (!members.length || L.length !== 1) return -1;
  const start = from < 0 ? 0 : from;
  // step runs to members.length so the last candidate examined is `start` itself: when
  // one gene is the letter's only match, pressing the key again stays on it rather than
  // reporting "no such letter", which would read as a broken key.
  for (let step = 1; step <= members.length; step += 1) {
    const i = (start + step) % members.length;
    if (members[i].gene_symbol.toUpperCase().startsWith(L)) return i;
  }
  return -1;
}
