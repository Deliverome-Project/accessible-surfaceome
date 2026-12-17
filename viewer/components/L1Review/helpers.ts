import {
  l1MemberRoleLabel,
  l1OrderedProteinLabel,
  siteDisplayArm,
  sitePickIndex,
  type L1Contact,
  type L1IndexFetch,
  type L1IndexMember,
  type L1Member,
  type L1Site,
  type L1Structure,
} from "../../lib/l1-design";
import type { LibraryTopologyRow } from "../../lib/structure-viewer-types";
import { armColor, pickColor } from "./L1TopologyStrip";
import { ordinalPct } from "./SiteRationale";

// Same Worker base the other client-fetched pages use; NEXT_PUBLIC_L1_DESIGN_API_BASE
// points only the L1 surfaces at another Worker (a local `wrangler dev`) for previews.
export const API_BASE =
  process.env.NEXT_PUBLIC_L1_DESIGN_API_BASE ??
  process.env.NEXT_PUBLIC_SURFACEOME_API_BASE ??
  "https://api.deliverome.org/surfaceome";

export const TEDMAN_2026_URL = "https://doi.org/10.1038/s41467-026-76564-7";
export const DEV_VIEWER_BASE = "https://dev.surfaceome.deliverome.org";

export const COLORS = {
  pick: "#B3243B",
  ranker: "#C026D3",
  agent: "#C2410C",
  tedman: "#E5342E",
  litTag: "#059669",
  litHigh: "#0F766E",
  litLower: "#0369A1",
  uniprot: "#1E1B4B",
  suggestion: "#0284C7",
  curated: "#5B21B6",
};

export const store = {
  get(k: string): string {
    try {
      return window.localStorage.getItem(k) ?? "";
    } catch {
      return "";
    }
  },
  set(k: string, v: string) {
    try {
      window.localStorage.setItem(k, v);
    } catch {
      /* private window: keep it in memory only */
    }
  },
};

export interface UrlFilters {
  m: string;
  rung: string;
  cls: string;
  status: string;
  q: string;
  sp: string;
  spConcern: string;
  diff: string;
  snorkel: string;
  assessment?: string;
  rev: string;
}

/** Number of ordered primary tag picks/constructs on this member, read from its index signature. */
export function memberPickCount(m: Pick<L1IndexMember, "primary_site_signature">): number {
  const sig = (m.primary_site_signature ?? "").trim();
  if (!sig) return 0;
  return sig.split("|").filter((part) => part.trim().length > 0).length;
}

function speciesSlug(species: string | null | undefined): string {
  const s = (species ?? "").trim().toLowerCase();
  if (!s) return "ortho";
  if (s.includes("mouse") || s.includes("mus")) return "mouse";
  if (s.includes("cyno") || s.includes("macaca") || s.includes("macaque")) return "cyno";
  if (s.includes("rat")) return "rat";
  return s.replace(/[^a-z0-9]+/g, "") || "ortho";
}

function siblingFormKind(m: Pick<L1IndexMember, "candidate_set" | "species">): string {
  const cs = (m.candidate_set ?? "").trim().toLowerCase();
  const sp = (m.species ?? "").trim().toLowerCase();
  if (cs.includes("isoform")) return "iso";
  if (cs.includes("giant")) return "trunc";
  if (cs.includes("ortholog") || (sp && sp !== "human" && sp !== "homo sapiens")) {
    return speciesSlug(m.species);
  }
  return "form";
}

/**
 * Clean gene-prefixed URL slug for `/v1-review/<slug>`:
 * - Main reference or sole member: `FAP`
 * - Isoform: `FAP-iso` (or `FAP-iso1`, `FAP-iso2` if a gene has multiple isoforms)
 * - Ortholog: `FAP-mouse`, `FAP-cyno` (or `FAP-mouse1`, `FAP-mouse2` if multiple)
 * Never exposes obscure `l1-pNNNN` IDs in URLs or changes when construct numbers change.
 */
export function memberUrlParam(
  m: Pick<L1IndexMember, "gene_symbol" | "design_id" | "member_id" | "candidate_set" | "species" | "ordered_length_aa">,
  allMembers?: readonly Pick<L1IndexMember, "gene_symbol" | "design_id" | "member_id" | "candidate_set" | "species" | "ordered_length_aa">[],
): string {
  const sym = m.gene_symbol.trim().toUpperCase();
  if (!sym) return m.design_id ?? m.member_id;
  if (m.candidate_set === "library_reference") return sym;
  const sameGene = allMembers
    ? allMembers.filter((x) => x.gene_symbol.trim().toUpperCase() === sym)
    : [];
  if (allMembers && sameGene.length <= 1) return sym;
  const kind = siblingFormKind(m);
  const peers = sameGene
    .filter((x) => x.candidate_set !== "library_reference" && siblingFormKind(x) === kind)
    .sort((a, b) => {
      const la = a.ordered_length_aa ?? 0;
      const lb = b.ordered_length_aa ?? 0;
      if (lb !== la) return lb - la;
      return (a.design_id ?? a.member_id).localeCompare(b.design_id ?? b.member_id);
    });
  if (peers.length <= 1) return `${sym}-${kind}`;
  const idx = peers.findIndex(
    (x) => (x.design_id ?? x.member_id) === (m.design_id ?? m.member_id),
  );
  return `${sym}-${kind}${idx >= 0 ? idx + 1 : 1}`;
}

/**
 * Resolve a URL member segment (`/v1-review/<slug>` or `?m=<slug>`) to a member:
 * accepts clean gene-prefixed slugs (`FAP`, `FAP-iso`, `FAP-mouse`, `FAP-cyno`, `FAP-ortho`)
 * as well as legacy `design_id` / `member_id` (`l1-p3342`).
 */
export function resolveMemberParam(
  param: string,
  members: readonly L1IndexMember[],
): L1IndexMember | undefined {
  const raw = param.trim();
  if (!raw) return undefined;
  const low = raw.toLowerCase();
  const bySlug = members.find((m) => memberUrlParam(m, members).toLowerCase() === low);
  if (bySlug) return bySlug;
  const byId = members.find(
    (m) => m.design_id?.toLowerCase() === low || m.member_id.toLowerCase() === low,
  );
  if (byId) return byId;
  // Support `GENE-ortho` as a friendly alias for the first ortholog of that gene.
  if (low.endsWith("-ortho")) {
    const genePart = raw.slice(0, -"-ortho".length).toUpperCase();
    const ortho = members.find(
      (m) =>
        m.gene_symbol.trim().toUpperCase() === genePart &&
        m.candidate_set !== "library_reference" &&
        !((m.candidate_set ?? "").toLowerCase().includes("isoform")) &&
        !((m.candidate_set ?? "").toLowerCase().includes("giant")),
    );
    if (ortho) return ortho;
  }
  const up = raw.toUpperCase();
  const byGene = members.filter((m) => m.gene_symbol.trim().toUpperCase() === up);
  if (!byGene.length) return undefined;
  return byGene.find((m) => m.candidate_set === "library_reference") ?? byGene[0];
}

export function memberFromPathname(pathname: string): string {
  const segs = pathname.split("/").filter(Boolean);
  if (segs.length === 2 && segs[0] === "v1-review") {
    try {
      return decodeURIComponent(segs[1]);
    } catch {
      return segs[1];
    }
  }
  return "";
}

export function buildReviewUrl(s: UrlFilters): string {
  const p = new URLSearchParams();
  if (s.rung) p.set("rung", s.rung);
  if (s.cls) p.set("class", s.cls);
  if (s.status) p.set("status", s.status);
  if (s.sp) p.set("sp", s.sp);
  if (s.spConcern) p.set("sp_concern", s.spConcern);
  if (s.diff) p.set("diff", s.diff);
  if (s.snorkel) p.set("snorkel", s.snorkel);
  if (s.assessment) p.set("assessment", s.assessment);
  if (s.rev) p.set("reviewed", s.rev);
  if (s.q) p.set("q", s.q);
  const qs = p.toString();
  const basePath = s.m ? `/v1-review/${encodeURIComponent(s.m)}` : "/v1-review/";
  return `${basePath}${qs ? `?${qs}` : ""}`;
}

export function readUrl(): UrlFilters {
  if (typeof window === "undefined") {
    return { m: "", rung: "", cls: "", status: "", q: "", sp: "", spConcern: "", diff: "", snorkel: "", assessment: "", rev: "" };
  }
  const p = new URLSearchParams(window.location.search);
  const pathMember = memberFromPathname(window.location.pathname);
  return {
    m: pathMember || (p.get("m") ?? ""),
    rung: p.get("rung") ?? "",
    cls: p.get("class") ?? "",
    status: p.get("status") ?? "",
    q: p.get("q") ?? "",
    sp: p.get("sp") ?? "",
    spConcern: p.get("sp_concern") ?? "",
    diff: p.get("diff") ?? "",
    snorkel: p.get("snorkel") ?? "",
    assessment: p.get("assessment") ?? "",
    rev: p.get("reviewed") ?? "",
  };
}

export function writeUrl(s: UrlFilters) {
  window.history.replaceState(null, "", buildReviewUrl(s));
}

/** Format an amino acid sequence as standard 60-column wrapped FASTA. */
export function formatFasta(header: string, seq: string, width = 60): string {
  const clean = seq.replace(/\s+/g, "").toUpperCase();
  const lines: string[] = [`>${header.replace(/^>+/, "").trim()}`];
  for (let i = 0; i < clean.length; i += width) {
    lines.push(clean.slice(i, i + width));
  }
  return lines.join("\n");
}

export type SeqSegmentKind = "native" | "cassette" | "nonNative";
export interface SeqSegment {
  text: string;
  kind: SeqSegmentKind;
}

/** Detect the SpyTag003 + ALFA tag cassette span (1-indexed inclusive) if explicit coordinates are absent. */
export function detectTagCassetteSpan(seq: string): [number, number] | null {
  const clean = seq.replace(/\s+/g, "").toUpperCase();
  const spy = clean.indexOf("RGVPHIVMVDAYKRYK");
  const alfa = clean.indexOf("PSRLEEELRRRLTEP");
  if (spy < 0 && alfa < 0) return null;
  let start = Math.min(spy >= 0 ? spy : alfa, alfa >= 0 ? alfa : spy);
  let end = Math.max(spy >= 0 ? spy + 16 : 0, alfa >= 0 ? alfa + 15 : 0);
  // Include standard flanking GGGGS linkers without bleeding into preceding G/S-terminated leaders (e.g. Igκ ...PGSTG).
  if (start >= 5 && clean.slice(start - 5, start) === "GGGGS") start -= 5;
  if (end + 5 <= clean.length && clean.slice(end, end + 5) === "GGGGS") end += 5;
  return [start + 1, end];
}

/** Wrap an amino-acid sequence into lines split into colored native / tag-cassette / non-native runs. */
export function highlightFastaLines(
  seq: string,
  opts: {
    cassette?: [number, number] | null;
    nonNative?: readonly [number, number][] | null;
    width?: number;
  } = {},
): SeqSegment[][] {
  const clean = seq.replace(/\s+/g, "").toUpperCase();
  const width = opts.width ?? 60;
  const cas = opts.cassette ?? null;
  const nonNat = opts.nonNative ?? [];
  const classify = (pos1: number): SeqSegmentKind => {
    if (cas && pos1 >= cas[0] && pos1 <= cas[1]) return "cassette";
    for (const [lo, hi] of nonNat) {
      if (pos1 >= lo && pos1 <= hi) return "nonNative";
    }
    return "native";
  };
  const lines: SeqSegment[][] = [];
  for (let i = 0; i < clean.length; i += width) {
    const end = Math.min(i + width, clean.length);
    const segs: SeqSegment[] = [];
    for (let j = i; j < end; j += 1) {
      const kind = classify(j + 1);
      const prev = segs[segs.length - 1];
      if (prev && prev.kind === kind) prev.text += clean[j];
      else segs.push({ text: clean[j], kind });
    }
    lines.push(segs);
  }
  return lines;
}

export type L1IndexState = { kind: "loading" } | L1IndexFetch;

/** What a reviewer has chosen for one member and not yet saved. */
export type ReviewMode = "" | "good" | "no" | "alt";

export interface Draft {
  mode: ReviewMode;
  /** The tag site a verdict is about: undefined = not chosen yet (defaults to the current
   *  pick), "" = the member as a whole (a null `site_id`). */
  siteId?: string;
  /** One comment for every mode: the reason for a concern, or why the other site. */
  reason: string;
  alt: { residue: string; cassette: string };
  /** Whether the submitted review should be shown publicly on /v1-review/ (default true, mirroring the review doc). */
  isPublic?: boolean;
}

export const EMPTY_DRAFT: Draft = {
  mode: "",
  reason: "",
  alt: { residue: "", cassette: "" },
  isPublic: true,
};

export const MODES: { value: Exclude<ReviewMode, "">; label: string; key: string }[] = [
  { value: "good", label: "Site looks right", key: "=" },
  { value: "no", label: "Concern", key: "-" },
  { value: "alt", label: "Suggest another site", key: "." },
];

export function siteColor(
  s: L1Site,
  sites?: readonly (Pick<L1Site, "site_id"> & { is_primary?: boolean; rank?: number | null })[],
): string {
  if (s.is_primary !== false) {
    if (sites) {
      const idx = sitePickIndex(s.site_id, sites);
      return idx >= 0 ? pickColor(idx) : pickColor(0);
    }
    return armColor(s.site_id);
  }
  return s.site_source === "agent_proposer" ? COLORS.agent : COLORS.ranker;
}

export function contactColor(c: L1Contact): string {
  if (c.source === "uniprot_binding") return COLORS.uniprot;
  return c.confidence_tier === "high" ? COLORS.litHigh : COLORS.litLower;
}

export function fmt(v: unknown): string {
  if (v == null) return "—";
  if (typeof v === "number") return Number.isInteger(v) ? String(v) : v.toFixed(3);
  if (typeof v === "boolean") return v ? "yes" : "no";
  if (typeof v === "object") return JSON.stringify(v);
  return String(v);
}

export function isRedacted(v: string | null | undefined): boolean {
  return !v || /^withheld\b/i.test(v.trim());
}

const INTERNAL_NOISE_CHIPS = /^(?:order rule\s+\S+|GPCR=[01]|decided|loop best|loop\s+\d+|loop homomer shift)$/i;

const STATUS_CHIP_LABELS: Record<string, string> = {
  internal_loop: "internal loop",
  igk_swap: "Igκ swap",
  native_site: "native SP",
};

const BOILERPLATE_REJECTED = /^(?:no n-terminal arm|none needed|no second clean site|rank-2 loop site|none|n\/a|—|-)$/i;

/**
 * Humanize internal pipeline prose in `site.reason` so external reviewers see plain
 * biology rather than sweep names (`round-2 SignalP (no_row_igk)` or `native_site`).
 */
export function formatSiteReason(reason: string | null | undefined): string | null {
  if (!reason) return null;
  let out = reason.trim();
  if (!out) return null;
  if (/^round-2\s+SignalP\s*\([^)]*\)\s*:\s*tagged form keeps the cleavage$/i.test(out)) {
    return "SignalP 6 confirms the tagged construct preserves signal-peptide cleavage.";
  }
  if (/^refold failed at every SignalP-passing form;\s*built and flagged under\b/i.test(out)) {
    return "SignalP 6 confirms native signal-peptide cleavage; retained in v1 despite a static ColabFold flexible-tag note.";
  }
  out = out
    .replace(/^No refold verdict yet\.?\s*/i, "")
    .replace(/^round-\d+\s+SignalP\s*\([^)]*\)\s*:\s*/i, "SignalP 6: ")
    .replace(/^Dossier review:\s*/i, "")
    .replace(/\bsnorkel:\s*S8E1-calibrated union snorkel\s*\([^)]*\)/i, "C-terminal snorkel backup (short or constrained extracellular loops)")
    .replace(/\bchosen by unsoftened cleavage,\s*then junction disorder percentile\s*\((\d+)\)/i, "chosen for clean signal-peptide cleavage and local disorder ($1th percentile)")
    .replace(/\bchosen by unsoftened cleavage\b/i, "chosen for clean signal-peptide cleavage")
    .replace(/\bre-prediction-gated site before the predicted fold\b/i, "SignalP-verified site upstream of the folded domain")
    .replace(/\bfunctional_site\+annotation\+soft:literature_homomer\b/gi, "functional-site and homomer-interface annotation")
    .replace(/\bnative_site\b/g, "native SP site")
    .replace(/\bigk_swap\b/g, "Igκ leader swap")
    .replace(/\bigk_tag\b/g, "Igκ leader + tag")
    .trim();
  return out || null;
}

/** Drop boilerplate filler in `site.rejected_alternative`; humanize genuine alternatives. */
export function formatRejectedAlternative(raw: string | null | undefined): string | null {
  if (!raw) return null;
  const trimmed = raw.trim();
  if (!trimmed || BOILERPLATE_REJECTED.test(trimmed)) return null;
  return trimmed
    .replace(/\bnative_site\b/g, "native SP site")
    .replace(/\bigk_swap\b/g, "Igκ leader swap");
}

/**
 * Split semicolon-delimited status_detail outside parentheses so internal parentheticals
 * like `(built; flag, never hold, Becca 2026-11-22)` are never torn across two chips,
 * strip trailing internal date-stamped policy notes, humanize snake_case tags, and drop
 * purely internal tokens like `order rule order_1` or `GPCR=1`.
 * Optional `dedup` drops chips already communicated by header badges, decision text, or refold pills.
 */
export function formatStatusDetailChips(
  raw: string,
  dedup?: { hasIgkBadge?: boolean; hasRefoldMetrics?: boolean; hasDecision?: boolean },
): string[] {
  const parts: string[] = [];
  let cur = "";
  let depth = 0;
  for (let i = 0; i < raw.length; i += 1) {
    const ch = raw[i];
    if (ch === "(") depth += 1;
    else if (ch === ")" && depth > 0) depth -= 1;
    if (ch === ";" && depth === 0) {
      parts.push(cur);
      cur = "";
    } else {
      cur += ch;
    }
  }
  if (cur) parts.push(cur);
  return parts
    .map((p) => {
      const cleaned = p
        .replace(/\s*\([^)]*\b20\d{2}-\d{2}-\d{2}\b[^)]*\)\s*/g, " ")
        .replace(/\bigk_tag\s*\((?:mid_tail|long_tail|sp_in_member)\)/gi, "Igκ + tag")
        .replace(/\btag_alone\s*\(dual_topology\)/gi, "tag alone (dual topology)")
        .trim();
      return STATUS_CHIP_LABELS[cleaned.toLowerCase()] ?? cleaned;
    })
    .filter((p) => {
      if (!p || INTERNAL_NOISE_CHIPS.test(p)) return false;
      if (dedup?.hasIgkBadge && /^Igκ swap$/i.test(p)) return false;
      if (dedup?.hasRefoldMetrics && /^(?:refold verdict\s+(?:pass|fail)(?::.*)?|refold fail:.*)$/i.test(p)) {
        return false;
      }
      if (dedup?.hasDecision && /^(?:internal loop|native SP|C-terminal|Igκ swap|snorkel(?:\s*\([^)]*\))?)$/i.test(p)) {
        return false;
      }
      return true;
    });
}

/**
 * Rewrite mature-chain `insert after 0` in Igκ-swap refold notes so it matches the
 * member's own residue numbering shown in the header, strip, and Tag sites cards.
 */
export function formatModelNote(
  note: string | null | undefined,
  site: Pick<L1Site, "leader" | "insert_after_residue"> | undefined,
): string | null {
  if (!note) return null;
  let out = note
    .replace(/\brung loop\b/i, "internal loop")
    .replace(/\brung internal\b/i, "internal loop")
    .replace(/\brung nterm\b/i, "N-terminal")
    .replace(/\brung cterm\b/i, "C-terminal")
    .replace(/\brung type3\b/i, "Type III N-terminal");
  if (
    site?.leader?.toLowerCase().startsWith("igk") &&
    site.insert_after_residue != null &&
    site.insert_after_residue > 0
  ) {
    out = out.replace(
      /\binsert after 0\b/i,
      `insert after ${site.insert_after_residue} (mature N-terminus after Igκ)`,
    );
  }
  return out;
}

/** Hide internal `"design export (...)"` provenance clutter on the N-terminus row; keep genuine fallbacks. */
export function formatSpSource(source: string, why: string | null): string {
  if (/^design export\b/i.test(source.trim())) return "";
  if (!why) return source;
  const suffix = ` (${why})`;
  return source.endsWith(suffix) ? source.slice(0, -suffix.length) : source;
}

/** "Reference CDS · UniProt canonical": which library CDS, and the protein it orders. */
export function memberChipText(
  m: Pick<L1Member, "candidate_set" | "species" | "proteoform">,
  topo: LibraryTopologyRow | null,
): string {
  if ((m.candidate_set ?? "").toLowerCase() === "giant_truncation" && m.proteoform?.target) {
    return `Ectodomain truncation · ${m.proteoform.target}`;
  }
  const protein = l1OrderedProteinLabel(topo);
  return protein ? `${l1MemberRoleLabel(m)} · ${protein}` : l1MemberRoleLabel(m);
}

/** Compact label for a structure view tab: insertion position + site percentile for tagged
 *  folds, and plain "Native" for the untagged reference (pLDDT & verdict live in the tooltip
 *  and SiteCard pills). */
export function structureTabLabel(
  m: Pick<L1Structure, "kind" | "site_id" | "mean_plddt" | "refold_verdict" | "note">,
  sites: readonly (Pick<L1Site, "site_id" | "insert_after_residue"> & {
    status?: L1Site["status"];
    is_primary?: boolean;
    rank?: number | null;
    leader?: string | null;
    cassette?: string | null;
    rationale?: Record<string, unknown> | null;
  })[],
  _multiFold = false,
  orderedLength?: number | null,
): string {
  if (m.kind !== "tagged") return "Native";
  const site = m.site_id ? sites.find((s) => s.site_id === m.site_id) : undefined;
  const noteRes = m.note ? /insert after (\d+)/i.exec(m.note)?.[1] : null;
  const res = site?.insert_after_residue ?? (noteRes != null ? Number(noteRes) : null);
  const isSnorkel = !!site?.cassette?.toLowerCase().includes("snorkel");
  const isIgk = !!site?.leader?.toLowerCase().startsWith("igk");
  let pos: string;
  if (isSnorkel) pos = "Snorkel";
  else if (res === 0 || (res === 1 && isIgk)) pos = "N-term";
  else if (orderedLength != null && res != null && res >= orderedLength) pos = "C-term";
  else if (res != null) pos = `After ${res}`;
  else pos = "Tagged";

  const sitePct =
    site?.rationale && typeof site.rationale.site_pct_of_published_sites === "number" &&
    Number.isFinite(site.rationale.site_pct_of_published_sites)
      ? site.rationale.site_pct_of_published_sites
      : null;
  if (sitePct != null) return `${pos} · ${ordinalPct(sitePct, true)}`;
  if (isIgk) return `${pos} · Igκ`;
  return pos;
}

/** Short display label for a reviewer's suggested site: their name if set, otherwise "you". */
export function suggestionOwnerLabel(reviewer?: string | null): string {
  const trimmed = (reviewer ?? "").trim();
  if (!trimmed) return "you";
  if (trimmed.length <= 14) return trimmed;
  return trimmed.split(/\s+/)[0].slice(0, 14);
}

/** Label for a contact-side state code. */
const CONTACT_SIDE_LABEL: Record<string, string> = {
  O: "outside",
  I: "inside",
  M: "TM helix",
  S: "signal peptide",
  B: "β-strand",
};

export function fmtContactTokens(raw: string | null | undefined): string {
  if (!raw) return "—";
  return raw
    .split(/\s*[;,]\s*/)
    .filter(Boolean)
    .map((t) => t.replace(/_/g, " "))
    .join(", ");
}

export function fmtContactSide(c: Pick<L1Contact, "in_extracellular" | "topology_state">): string {
  if (c.in_extracellular) return "outside";
  if (!c.topology_state) return "—";
  return CONTACT_SIDE_LABEL[c.topology_state] ?? c.topology_state;
}

/**
 * Format a UTC review timestamp in the viewer's local timezone (100% client-side;
 * nothing is sent to the server). Falls back gracefully on malformed timestamps.
 */
export function formatReviewTimestamp(iso: string, timeZone?: string): string {
  const raw = (iso ?? "").trim();
  if (!raw) return "";
  const normalized = /^\d{4}-\d{2}-\d{2}[ T]\d{2}:\d{2}(?::\d{2}(?:\.\d+)?)?$/.test(raw)
    ? `${raw.replace(" ", "T")}Z`
    : raw;
  const d = new Date(normalized);
  if (Number.isNaN(d.getTime())) return raw.slice(0, 16).replace("T", " ");
  try {
    return new Intl.DateTimeFormat(undefined, {
      month: "short",
      day: "numeric",
      year: "numeric",
      hour: "numeric",
      minute: "2-digit",
      timeZoneName: "short",
      ...(timeZone ? { timeZone } : {}),
    }).format(d);
  } catch {
    return raw.slice(0, 16).replace("T", " ");
  }
}
