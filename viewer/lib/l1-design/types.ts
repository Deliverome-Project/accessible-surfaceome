/**
 * Core types, status/placement labels, payload parsers, and foundational
 * site/structure helpers for the L1 library design overlay.
 */
import { STRUCTURES_BASE } from "../structure-viewer-types";

export type L1SiteStatus = "built" | "decided_not_built" | "no_tag" | "pending" | "alternative";
export type L1SiteSource = "rung_builder" | "ranker" | "agent_proposer";

export const STATUS_LABEL: Record<L1SiteStatus, string> = {
  built: "built",
  decided_not_built: "decided, not built",
  no_tag: "no tag",
  pending: "pending",
  alternative: "alternative",
};

export const STATUS_HELP: Record<L1SiteStatus, string> = {
  built: "A tagged construct has been designed and checked for this pick.",
  decided_not_built: "The pick is decided (by Becca, or a session she delegated to) but no construct is built yet.",
  no_tag: "This member gets no tag on this rung; the reason says why (e.g. routed to another rung).",
  pending: "The source table predates the 2026-11-12 delegation and still marks this as held or awaiting approval.",
  alternative: "A ranked or proposed site that is not the current pick, shown for comparison.",
};

export const SOURCE_LABEL: Record<L1SiteSource, string> = {
  rung_builder: "rung builder",
  ranker: "tag-site ranker",
  agent_proposer: "agent proposal (experimental)",
};

export type L1SpStatus = "native" | "igk_swap" | "igk_res1" | "none";
export type L1SpConcern = "clean" | "concerning";

export interface L1SpMetrics {
  deeptmhmm_v1_cut?: number | null;
  signalp_pre_pred?: string | null;
  signalp_pre_cut?: number | null;
  signalp_pre_sp_prob?: number | null;
  signalp_pre_cs_prob?: number | null;
  signalp_post_pred?: string | null;
  signalp_post_cut?: number | null;
  signalp_post_sp_prob?: number | null;
  signalp_post_cs_prob?: number | null;
  cut_spread_aa?: number | null;
  cleavage_prob_delta?: number | null;
  post_leader?: "native" | "igk" | string | null;
  insert_after_residue?: number | null;
  igk_replaces_residues?: string | null;
  concern?: L1SpConcern | null;
  concern_reasons?: string[] | null;
}

export const SP_CONCERN_LABEL: Record<L1SpConcern, string> = {
  concerning: "concerning",
  clean: "clean",
};

export const SP_LABEL: Record<L1SpStatus, string> = {
  native: "native SP",
  igk_swap: "Igκ replaces native SP",
  igk_res1: "Igκ added at residue 1",
  none: "no SP or leader",
};

export interface L1UniprotDiff {
  kind: string;
  member_start: number | null;
  member_end: number | null;
  uniprot_start: number | null;
  uniprot_end: number | null;
  member_aa?: string | null;
  uniprot_aa?: string | null;
}

export interface L1SpDescription {
  status: L1SpStatus | null;
  /** One line for the member header. */
  text: string;
  /** Why this member uses Igκ vs native SP vs no leader (per-member reason/evidence when
   *  present, else the rung rule). */
  why: string | null;
  /** Native residues this describes, member numbering, for the topology strip. */
  band: { from: number; to: number; kind: "native_sp" | "replaced" } | null;
  /** Where the statement comes from. */
  source: string;
}

export interface L1Site {
  site_id: string;
  rung: string;
  site_source?: L1SiteSource;
  is_primary?: boolean;
  /** 0 = before residue 1; null = no site. */
  insert_after_residue: number | null;
  residue_before: string | null;
  residue_after: string | null;
  leader: string | null;
  cassette: string | null;
  cassette_aa: number | null;
  rank: number | null;
  status: L1SiteStatus;
  decision?: string | null;
  status_detail: string | null;
  confidence?: string | null;
  rejected_alternative?: string | null;
  rationale?: Record<string, unknown> | null;
  source: { pr: number | null; pr_state: string | null; commit: string; path: string };
  decided_by: string;
  implemented_by: string;
  reason: string | null;
}

export interface L1Structure {
  structure_id: string;
  kind: "native" | "tagged";
  site_id: string | null;
  source: string;
  release: string | null;
  r2_key: string | null;
  model_url: string | null;
  proteoform_match: string | null;
  residue_offset: number;
  is_chosen: boolean;
  mean_plddt: number | null;
  cassette_first_model_residue: number | null;
  cassette_last_model_residue: number | null;
  /** Residues in the model file (tagged: native + cassette, mature chain for Igk). */
  model_length_aa?: number | null;
  refold_verdict?: string | null;
  note: string | null;
}

export interface L1Contact {
  residue: number;
  aa: string | null;
  canonical_residue: number | null;
  source: "literature_agent" | "uniprot_binding";
  evidence_types: string | null;
  contact_classes: string | null;
  confidence_tier: "high" | "lower" | "hidden";
  ion_site: boolean;
  additive_only: boolean;
  in_extracellular: boolean;
  topology_state: string | null;
  ligands: string | null;
  pmids: string | null;
}

export interface L1Member {
  member_id: string;
  design_id: string | null;
  gene_symbol: string;
  species: string | null;
  candidate_set: string | null;
  /** Short truncation/variant name (e.g. "mLRP4 (Cluster IV)") for giant_truncation members. */
  variant_label?: string | null;
  rung: string;
  membrane_class?: string;
  n_tm?: number | null;
  ordered_length_aa: number | null;
  sequence_sha256?: string | null;
  /** UniProt accession of the member's chosen native model. */
  uniprot_acc?: string | null;
  /** Signal-peptide status and UniProt comparison, from the member annotations export
   *  (absent from loads that predate it; see memberSp / uniprotDiffSummary). */
  sp_status?: L1SpStatus | null;
  native_sp_last_residue?: number | null;
  sp_evidence?: string | null;
  sp_concern?: L1SpConcern | null;
  sp_metrics?: L1SpMetrics | null;
  uniprot_canonical_acc?: string | null;
  uniprot_canonical_length?: number | null;
  matches_uniprot_canonical?: boolean | number | null;
  uniprot_diff?: L1UniprotDiff[] | null;
  /** The proteoform audit's decision for this member, when it has one. */
  proteoform?: {
    decision?: string; target?: string; status?: string; flags?: string; reason?: string;
    alternative_rejected?: string; decided_by?: string; implemented_by?: string;
  } | null;
  sites: L1Site[];
  structures: L1Structure[];
  contacts?: L1Contact[];
}

export interface L1Load {
  load_version: string;
  created_at: string;
}

export interface L1DesignFile {
  gene_symbol: string;
  load: L1Load | null;
  members: L1Member[];
}

export interface L1IndexMember {
  member_id: string;
  design_id: string | null;
  gene_symbol: string;
  species: string | null;
  candidate_set: string | null;
  /** Short truncation/variant name (e.g. "mLRP4 (Cluster IV)") for giant_truncation members. */
  variant_label?: string | null;
  rung: string;
  membrane_class: string;
  n_tm: number | null;
  ordered_length_aa: number | null;
  sequence_sha256: string | null;
  pick_status: L1SiteStatus[];
  /** Leader of the member's primary pick ("igk" or null); undefined when the index
   *  predates the field, which keeps the SP filter hidden rather than wrong. */
  pick_leader?: string | null;
  sp_status?: L1SpStatus | null;
  sp_concern?: L1SpConcern | null;
  matches_uniprot_canonical?: boolean | number | null;
  /** True when any primary pick uses a snorkel tag construct; undefined when the API predates it. */
  has_snorkel?: boolean | number | null;
  /** Canonical sorted signature of primary tag sites (site_id:insert_after:leader:cassette joined by '|'). */
  primary_site_signature?: string | null;
  /** Highest-priority agent assessment across primary picks ("concern" > "updated" > "verified"). */
  assessment?: "concern" | "updated" | "verified" | null;
  /** Review confidence on the member's highest-priority assessment ("high" | "medium"). */
  assessment_confidence?: "high" | "medium" | null;
}

export interface L1Index {
  load: L1Load | null;
  members: L1IndexMember[];
}

export type L1Placement = "rung_default" | "n_term" | "c_term" | "internal" | "after_sp" | "igk_tag";

export const PLACEMENT_LABEL: Record<L1Placement, string> = {
  rung_default: "the member's rung (default)",
  n_term: "N-terminus",
  c_term: "C-terminus",
  internal: "internal (after residue)",
  after_sp: "after the signal peptide (after residue)",
  igk_tag: "Igκ leader + tag",
};

export interface L1ReviewRow {
  review_id: string;
  created_at: string;
  reviewer: string;
  member_id: string;
  design_id: string;
  sequence_sha256?: string | null;
  gene_symbol: string;
  site_id: string | null;
  verdict: "good" | "no";
  reason: string | null;
  load_version: string;
  site_signature?: string | null;
  is_public?: number | boolean | null;
}

export interface L1AltTagRow {
  suggestion_id: string;
  created_at: string;
  reviewer: string;
  member_id: string;
  design_id: string;
  sequence_sha256?: string | null;
  gene_symbol: string;
  insert_after_residue: number | null;
  placement: L1Placement;
  cassette_variant: string | null;
  reason: string | null;
  load_version: string;
  site_signature?: string | null;
  is_public?: number | boolean | null;
}

export interface L1Reviews {
  reviews: L1ReviewRow[];
  alt_tags: L1AltTagRow[];
}

export const REVIEW_HEADER = "X-L1-Review-Token";
export const INVITE_HEADER = "X-L1-Invite-Token";

const STATUSES: ReadonlySet<string> = new Set([
  "built", "decided_not_built", "no_tag", "pending", "alternative",
]);

/** Narrow an unknown payload, or null. Drops a site with an unknown status rather than
 *  rendering it under a misleading pill. */
export function parseL1Design(raw: unknown): L1DesignFile | null {
  if (!raw || typeof raw !== "object") return null;
  const o = raw as Record<string, unknown>;
  if (typeof o.gene_symbol !== "string" || !Array.isArray(o.members)) return null;
  const members = (o.members as unknown[]).flatMap((m): L1Member[] => {
    if (!m || typeof m !== "object") return [];
    const r = m as L1Member;
    if (typeof r.member_id !== "string" || typeof r.rung !== "string") return [];
    return [{
      ...r,
      sites: (Array.isArray(r.sites) ? r.sites : []).filter((s) => STATUSES.has(s?.status)),
      structures: Array.isArray(r.structures) ? r.structures : [],
      contacts: Array.isArray(r.contacts) ? r.contacts : [],
    }];
  });
  return { ...(o as unknown as L1DesignFile), members };
}

export function parseL1Index(raw: unknown): L1Index | null {
  if (!raw || typeof raw !== "object") return null;
  const o = raw as Record<string, unknown>;
  if (!Array.isArray(o.members)) return null;
  const members = (o.members as L1IndexMember[]).filter(
    (m) => m && typeof m.member_id === "string" && typeof m.gene_symbol === "string",
  );
  return { load: (o.load as L1Load | null) ?? null, members };
}

/** URL of a model's coordinates: our own models are in the public structures bucket,
 *  AlphaFold DB models at their AFDB URL. */
export function l1StructureUrl(s: Pick<L1Structure, "r2_key" | "model_url">): string | null {
  if (s.r2_key) return `${STRUCTURES_BASE}/${s.r2_key.replace(/^\/+/, "")}`;
  return s.model_url ?? null;
}

/** "between E34 and S35", "after the last residue (760)", "at N-terminus (Igκ leader)", "before residue 1". */
export function l1SiteLabel(site: L1Site, orderedLength: number | null): string {
  const r = site.insert_after_residue;
  if (r == null) return "no site";
  const isIgk =
    site.leader?.toLowerCase().startsWith("igk") ||
    site.decision === "igk_tag" ||
    site.decision === "igk_res1";
  if (r === 0) return isIgk ? "at N-terminus (Igκ leader)" : "before residue 1";
  if (r === 1 && isIgk) return "at N-terminus (Igκ leader)";
  if (orderedLength != null && r === orderedLength) return `after the last residue (${r})`;
  const before = site.residue_before ? `${site.residue_before}${r}` : `${r}`;
  const after = site.residue_after ? `${site.residue_after}${r + 1}` : `${r + 1}`;
  return `between ${before} and ${after}`;
}

/** The raw arm suffix a site id carries (`l1-p1088-a2` → `a2`), or null when it names none. */
export function armLabel(siteId: string): string | null {
  const m = /-(a\d+)$/.exec(siteId);
  return m ? m[1] : null;
}

/**
 * 0-based sequential index of `siteId` among a member's primary picks (ordered by rank,
 * then site_id), or -1 if it is not a primary pick.
 *
 * Raw site IDs can skip numbers when earlier design iterations were superseded (e.g. ABCA8
 * carries `l1-p0001-a3` and `l1-p0001-a4` with no a1/a2, and MS4A1 carries `l1-p1249-a4`
 * alone). Indexing the member's actual primary picks lets the viewer label them cleanly as
 * `pick 1`, `pick 2`, … (or omit the prefix on single-pick members) while keeping `site_id`
 * intact for API writes.
 */
export function sitePickIndex(
  siteId: string | null | undefined,
  sites: readonly (Pick<L1Site, "site_id"> & { is_primary?: boolean; rank?: number | null })[],
): number {
  if (!siteId) return -1;
  const primaries = sites
    .filter((s) => s.is_primary !== false)
    .slice()
    .sort((a, b) => (a.rank ?? 99) - (b.rank ?? 99) || a.site_id.localeCompare(b.site_id));
  return primaries.findIndex((s) => s.site_id === siteId);
}

/**
 * Human-facing pick label for a member's site: `"pick 1"`, `"pick 2"`, … when the member
 * has multiple primary picks, or `null` for single-pick members and alternatives.
 */
export function siteDisplayArm(
  siteId: string | null | undefined,
  sites: readonly (Pick<L1Site, "site_id"> & { is_primary?: boolean; rank?: number | null })[],
): string | null {
  const primaryCount = sites.filter((s) => s.is_primary !== false).length;
  if (primaryCount <= 1) return null;
  const idx = sitePickIndex(siteId, sites);
  return idx >= 0 ? `pick ${idx + 1}` : null;
}
