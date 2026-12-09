/**
 * Worker API fetches for L1 designs, the L1 index, curated contact sites,
 * external literature/Tedman tag sites, and gene-record topologies/context.
 */
import {
  loadSchwekeHomomer,
  type LibraryTopologyRow,
  type SchwekeHomomerLoaderRow,
} from "../structure-viewer-types";
import type { CoReceptorRequirements } from "../surfaceome-types";
import { parseL1Design, parseL1Index, type L1DesignFile, type L1Index } from "./types";

/** Worker base for the L1 design load. NEXT_PUBLIC_L1_DESIGN_API_BASE points only the
 *  L1 surfaces elsewhere (a local `wrangler dev` holding a candidate load). */
export const L1_DESIGN_API_BASE =
  process.env.NEXT_PUBLIC_L1_DESIGN_API_BASE ??
  process.env.NEXT_PUBLIC_SURFACEOME_API_BASE ??
  "https://api.deliverome.org/surfaceome";

/**
 * Outcome of one design load. A load that ARRIVED and holds no member for the
 * gene ("empty") is a different fact from a load that could not be fetched
 * ("error"), and the card must not render the second as the first: for most of
 * the cohort the honest reading of a bare "no design" was "the API call failed".
 */
export type L1DesignFetch =
  | { kind: "ok"; file: L1DesignFile }
  | { kind: "empty" }
  | { kind: "error" };

async function fetchL1DesignOnce(
  symbol: string,
  apiBase: string,
): Promise<{ result: L1DesignFetch; retryable: boolean }> {
  let res: Response;
  try {
    res = await fetch(`${apiBase}/v1/l1-design/${encodeURIComponent(symbol)}`);
  } catch {
    return { result: { kind: "error" }, retryable: true };
  }
  // The Worker answers 200 with `members: []` for a gene the load does not
  // cover, so a 404 here means the ROUTE is missing (an older Worker), not
  // that the gene has no design — both are fetch failures, not absences.
  if (!res.ok) {
    return {
      result: { kind: "error" },
      retryable: res.status >= 500 || res.status === 429,
    };
  }
  let file: L1DesignFile | null;
  try {
    file = parseL1Design(await res.json());
  } catch {
    return { result: { kind: "error" }, retryable: true };
  }
  if (!file) return { result: { kind: "error" }, retryable: false };
  if (!file.load) return { result: { kind: "error" }, retryable: true };
  return {
    result: file.members.length ? { kind: "ok", file } : { kind: "empty" },
    retryable: false,
  };
}

export async function fetchL1DesignResult(
  symbol: string,
  apiBase: string,
  { retryDelaysMs = [500, 1000] }: { retryDelaysMs?: number[] } = {},
): Promise<L1DesignFetch> {
  let attempt = await fetchL1DesignOnce(symbol, apiBase);
  for (const delay of retryDelaysMs) {
    if (attempt.result.kind !== "error" || !attempt.retryable) return attempt.result;
    if (delay > 0) await new Promise((resolve) => setTimeout(resolve, delay));
    attempt = await fetchL1DesignOnce(symbol, apiBase);
  }
  return attempt.result;
}

/** Back-compat shape for callers that only need "a design or nothing"
 *  (the header's library chip, the review browser). */
export async function fetchL1Design(symbol: string, apiBase: string): Promise<L1DesignFile | null> {
  const r = await fetchL1DesignResult(symbol, apiBase);
  return r.kind === "ok" ? r.file : null;
}

/**
 * Why a gene has no L1 design, as far as the gene record can say.
 *
 * `obligate_partner`: the gene is NOT an L1 member and its record reports that
 * surface expression requires an obligate partner. The L1 cohort filter
 * (`final_library.py`) drops a gene whose obligate partner the host cell line
 * does not express, because the ORF delivered on its own is not surface-displayed
 * — so a reviewer looking at the TCR-CD3 subunits, the BCR subunits or B2M is
 * looking at a deliberate exclusion, not at work nobody has got to. The record
 * does not carry the filter's own verdict (the partner's cell-line TPM), so this
 * names the criterion that applies, never "this is the gate that fired".
 *
 * `unpublished`: nothing in the record explains the absence — for a library
 * member that is a gap in the published load.
 */
export type L1AbsenceReason = "obligate_partner" | "unpublished";

export function l1AbsenceReason(a: {
  inFgLibrary: boolean;
  coReceptor: CoReceptorRequirements | null | undefined;
}): L1AbsenceReason {
  if (a.inFgLibrary) return "unpublished";
  const cr = a.coReceptor;
  if (!cr || cr.surface_expression_dependency !== "required") return "unpublished";
  // Nothing to show a reviewer without either a partner or a rationale, and an
  // unexplained "excluded" reads worse than a plain absence.
  const partners = (cr.partners ?? []).filter((p) => p.trim());
  if (!partners.length && !(cr.rationale ?? "").trim()) return "unpublished";
  return "obligate_partner";
}

/**
 * Outcome of fetching `/v1/l1-design`. Distinguishes a genuine `200` response
 * (including `{ load: null, members: [] }` when no load is published) from a
 * network failure, HTTP error, or unparseable body so the review page never
 * tells a reviewer "No v1 library design is published on this API yet" on a
 * transient 503 or network hiccup.
 */
export type L1IndexFetch =
  | { kind: "ok"; data: L1Index }
  | { kind: "error"; status?: number };

async function fetchL1IndexOnce(apiBase: string): Promise<{ result: L1IndexFetch; retryable: boolean }> {
  let res: Response;
  try {
    res = await fetch(`${apiBase}/v1/l1-design`);
  } catch {
    return { result: { kind: "error" }, retryable: true };
  }
  if (!res.ok) {
    return {
      result: { kind: "error", status: res.status },
      retryable: res.status >= 500 || res.status === 429,
    };
  }
  let raw: unknown;
  try {
    raw = await res.json();
  } catch {
    return { result: { kind: "error", status: res.status }, retryable: true };
  }
  const data = parseL1Index(raw);
  if (!data) return { result: { kind: "error", status: res.status }, retryable: false };
  return { result: { kind: "ok", data }, retryable: false };
}

export async function fetchL1IndexResult(
  apiBase: string,
  { retryDelayMs = 500 }: { retryDelayMs?: number } = {},
): Promise<L1IndexFetch> {
  const first = await fetchL1IndexOnce(apiBase);
  if (first.result.kind === "ok" || !first.retryable) return first.result;
  if (retryDelayMs > 0) {
    await new Promise((resolve) => setTimeout(resolve, retryDelayMs));
  }
  const second = await fetchL1IndexOnce(apiBase);
  return second.result;
}

export async function fetchL1Index(apiBase: string): Promise<L1Index | null> {
  const r = await fetchL1IndexResult(apiBase);
  return r.kind === "ok" ? r.data : null;
}

/**
 * Curated contact sites (structures and databases, the gene page's contact overview)
 * are numbered on a UniProt reference sequence. They can be drawn on a member only when
 * the member's ordered protein IS that sequence; otherwise they are listed, not drawn.
 */
export function curatedContactsAlign(
  memberSha: string | null | undefined,
  referenceSha: string | null | undefined,
): boolean {
  return Boolean(memberSha && referenceSha && memberSha === referenceSha);
}

export interface CuratedContacts {
  uniprot_acc: string;
  release_id: string;
  reference_sequence_sha256: string | null;
  sites: { source: string; partner: string; partner_label?: string; positions?: number[]; context?: string;
           reference?: string; observation_id?: string }[];
}

const CONTACT_API =
  process.env.NEXT_PUBLIC_CONTACT_API_BASE ?? "https://api.deliverome.org/surfaceome";

/** The curated contact sites for one accession, straight from the contact API's current
 *  release (extracellular scope). No offline snapshot fallback: the snapshot carries no
 *  reference-sequence hash, and without one a member can never be shown as aligned. */
export async function fetchCuratedContacts(acc: string, signal?: AbortSignal): Promise<CuratedContacts | null> {
  try {
    const rel = await fetch(`${CONTACT_API}/v1/contact-sites/releases/current`, { signal });
    if (!rel.ok) return null;
    const { release_id } = (await rel.json()) as { release_id: string };
    const res = await fetch(`${CONTACT_API}/v1/contact-sites/releases/${release_id}/proteins/${encodeURIComponent(acc)}`, { signal });
    if (!res.ok) return null;
    const g = (await res.json()) as CuratedContacts;
    if (g.release_id !== release_id || !Array.isArray(g.sites)) return null;
    return { ...g, uniprot_acc: acc, reference_sequence_sha256: g.reference_sequence_sha256 ?? null };
  } catch {
    return null;
  }
}

export interface L1ExternalTagSource {
  pmid?: string | number | null;
  doi?: string | null;
  url?: string | null;
  citation?: string | null;
  claim?: string | null;
}

export interface L1ExternalTagSite {
  site_id: string;
  provenance: string;
  site_kind: string;
  insert_after_residue: number | null;
  residue_before?: string | null;
  residue_after?: string | null;
  residue_label?: string | null;
  compartment?: string | null;
  topology_state?: string | null;
  extracellular: boolean;
  tag_type: string;
  evidence_type?: string | null;
  rationale?: string | null;
  functional_impact_measured?: string | null;
  validation_level?: string | null;
  position_evidence?: string | null;
  position_frame?: string | null;
  cited_tag_residue?: number | null;
  confidence?: string | null;
  sources?: L1ExternalTagSource[];
}

export interface L1RenderableExternalTagSite {
  siteId: string;
  residue: number;
  isTedman: boolean;
  tagType: string;
  siteKind: string;
}

export function isL1LiteratureTagProvenance(provenance: string): boolean {
  return provenance === "literature_retrieved" || provenance === "literature_enriched";
}

/**
 * Fetch published literature tag sites and Tedman screen-validated controls from
 * `/v1/tag-sites/{SYMBOL}`, excluding legacy deterministic_computed candidates and
 * non-rendered validated_literature rows.
 */
export async function fetchL1ExternalTagSites(
  symbol: string,
  apiBase: string,
  signal?: AbortSignal,
): Promise<L1ExternalTagSite[]> {
  try {
    const res = await fetch(`${apiBase}/v1/tag-sites/${encodeURIComponent(symbol)}`, { signal });
    if (!res.ok) return [];
    const body = (await res.json()) as { sites?: unknown };
    if (!Array.isArray(body?.sites)) return [];
    return (body.sites as L1ExternalTagSite[]).filter(
      (s) =>
        s &&
        typeof s.site_id === "string" &&
        (s.provenance === "screen_validated" || isL1LiteratureTagProvenance(s.provenance)),
    );
  } catch {
    return [];
  }
}

/** Resolve extracellular literature & Tedman tag sites to 1-indexed canonical residues. */
export function renderableExternalTagSites(
  sites: readonly L1ExternalTagSite[],
  length: number,
): L1RenderableExternalTagSite[] {
  if (length <= 0) return [];
  const out: L1RenderableExternalTagSite[] = [];
  const seen = new Set<string>();
  for (const s of sites) {
    const isTedman = s.provenance === "screen_validated";
    if (!isTedman && !isL1LiteratureTagProvenance(s.provenance)) continue;
    if (!isTedman && !s.extracellular && s.site_kind !== "terminal_n") continue;
    // Unpinned internal sites stay in the table only; never collapse them onto residue 1.
    const raw =
      s.site_kind === "terminal_c"
        ? length
        : s.site_kind === "terminal_n"
          ? s.insert_after_residue || 1
          : (s.insert_after_residue ?? 0);
    if (raw < 1 || raw > length) continue;
    const key = `${isTedman ? "t" : "l"}:${s.site_kind}:${raw}`;
    if (seen.has(key)) continue;
    seen.add(key);
    out.push({ siteId: s.site_id, residue: raw, isTedman, tagType: s.tag_type || (isTedman ? "HA" : "tag"), siteKind: s.site_kind });
  }
  return out;
}

/**
 * Per-residue topology for the proteins the L1 members encode, from the gene record.
 *
 * The `/v1/l1-design` payload carries `topology_version` but not the string itself; the
 * strings live on the gene record at
 * `deterministic_features.library_designed_topology`, one row per library candidate,
 * keyed by `candidate_id` (which IS the member's `design_id`). Fetched here rather than
 * threaded down from the gene page because the review browser is a client component that
 * never renders inside a gene page.
 *
 * Returns `[]` for any failure: the strip is an aid, so a missing topology must degrade
 * to "no strip", never to a strip drawn from something else.
 */
async function sha256Hex(text: string): Promise<string | null> {
  try {
    const subtle = globalThis.crypto?.subtle;
    if (!subtle) return null;
    const buf = await subtle.digest("SHA-256", new TextEncoder().encode(text));
    return Array.from(new Uint8Array(buf), (b) => b.toString(16).padStart(2, "0")).join("");
  } catch {
    return null;
  }
}

interface RawGeneTopology {
  per_residue_topology?: string | null;
  sequence?: string | null;
  uniprot_acc?: string | null;
  isoform_id?: string | null;
}

export interface L1GeneContext {
  /** First sentence of the gene record's executive summary (e.g. topology / GPI / complex context). */
  summary: string | null;
  coReceptor: {
    dependency: string;
    partners: string[];
    rationale: string | null;
  } | null;
  shedding: {
    present: boolean;
    severity: string | null;
    sheddase: string | null;
    mechanism: string | null;
    rationale: string | null;
  } | null;
  epitopeMasking: {
    mechanisms: string[];
    severity: string | null;
    rationale: string | null;
  } | null;
  homoOligomer: {
    stoichiometry: number | null;
    isEcdOnly: boolean;
    source: string | null;
  } | null;
}

/** Strip internal ledger evidence IDs (e.g. `a1_evi_23`) and raw schema dumps (`is_homo_oligomer=true`) from gene-record prose. */
function cleanGeneProse(raw: string | null | undefined): string | null {
  if (!raw) return null;
  const cleaned = raw
    .replace(/\s*\((?:[a-z]\d+_evi_\d+(?:\s*,\s*)?)+\)/gi, "")
    .replace(/(?:[,;]\s*|\s+)\b[a-z]\d+_evi_\d+\b/gi, "")
    .replace(/\bdeterministic:\s*is_homo_oligomer=true,\s*stoichiometry=(\d+);?\s*/gi, "predicted $1-mer; ")
    .replace(/\bdeterministic:\s*(?:[a-z_]+=[a-z0-9._-]+(?:,\s*)?)+;?\s*/gi, "")
    .replace(/\(\s*[,;:]\s*/g, "(")
    .replace(/\s*[,;:]\s*\)/g, ")")
    .replace(/\(\s*\)/g, "")
    .replace(/\s{2,}/g, " ")
    .trim();
  return cleaned || null;
}

function firstSentence(raw: string | null | undefined): string | null {
  const s = cleanGeneProse(raw);
  if (!s) return null;
  const m = /^(.+?[.!?])(?:\s|$)/.exec(s);
  return m ? m[1] : s;
}

export function extractL1GeneContext(body: unknown): L1GeneContext | null {
  if (!body || typeof body !== "object") return null;
  const d = body as Record<string, unknown>;
  const exec = d.executive_summary as { one_paragraph?: string | null } | null | undefined;
  const ar = d.accessibility_risks as Record<string, unknown> | null | undefined;
  const cr = ar?.co_receptor_requirements as {
    surface_expression_dependency?: string | null;
    partners?: string[] | null;
    rationale?: string | null;
  } | null | undefined;
  const sh = ar?.shed_form as {
    present?: boolean | null;
    severity?: string | null;
    sheddase_if_known?: string | null;
    mechanism?: string | null;
    rationale?: string | null;
  } | null | undefined;
  const em = ar?.epitope_masking as {
    mechanism?: string[] | null;
    severity?: string | null;
    rationale?: string | null;
  } | null | undefined;
  const ho = ar?.homo_oligomerization_prediction as {
    present?: boolean | null;
    stoichiometry?: number | null;
    is_ecd_only?: boolean | null;
    source?: string | null;
  } | null | undefined;

  const summary = firstSentence(exec?.one_paragraph);
  const partners = Array.isArray(cr?.partners) ? cr.partners.filter((p): p is string => typeof p === "string" && !!p.trim()) : [];
  const dep = cr?.surface_expression_dependency ?? "";
  const coReceptor =
    (dep && dep !== "none" && dep !== "unknown") || partners.length > 0
      ? { dependency: dep || "partner", partners, rationale: firstSentence(cr?.rationale) }
      : null;
  const shedding = sh?.present
    ? {
        present: true,
        severity: sh.severity ?? null,
        sheddase: sh.sheddase_if_known ?? null,
        mechanism: cleanGeneProse(sh.mechanism),
        rationale: firstSentence(sh.rationale),
      }
    : null;
  const mechanisms = Array.isArray(em?.mechanism)
    ? em.mechanism.filter((x): x is string => typeof x === "string" && !!x.trim() && x !== "none")
    : [];
  const epitopeMasking =
    mechanisms.length > 0
      ? { mechanisms, severity: em?.severity ?? null, rationale: firstSentence(em?.rationale) }
      : null;
  const homoOligomer = ho?.present
    ? {
        stoichiometry: ho.stoichiometry ?? null,
        isEcdOnly: !!ho.is_ecd_only,
        source: ho.source ?? null,
      }
    : null;

  if (!summary && !coReceptor && !shedding && !epitopeMasking && !homoOligomer) return null;
  return { summary, coReceptor, shedding, epitopeMasking, homoOligomer };
}

export async function fetchL1GeneData(
  symbol: string,
  apiBase: string,
  signal?: AbortSignal,
): Promise<{
  topologies: LibraryTopologyRow[];
  context: L1GeneContext | null;
  homomer: SchwekeHomomerLoaderRow | null;
  canonicalSequence: string | null;
}> {
  const empty = { topologies: [], context: null, homomer: null, canonicalSequence: null };
  try {
    const res = await fetch(`${apiBase}/v1/genes/${encodeURIComponent(symbol)}`, { signal });
    if (!res.ok) return empty;
    const body = (await res.json()) as {
      gene?: { uniprot_acc?: string | null } | null;
      deterministic_features?: {
        library_designed_topology?: LibraryTopologyRow[] | null;
        canonical_topology?: RawGeneTopology | null;
        isoform_topologies?: RawGeneTopology[] | null;
        homo_oligomerization?: {
          is_homo_oligomer: boolean;
          stoichiometry?: number | null;
          af_model_num?: number | null;
          is_ecd_only: boolean;
          dimer_pdb_filename?: string | null;
          complex_pdb_filename?: string | null;
        } | null;
      } | null;
    };
    const df = body?.deterministic_features;
    const rows: LibraryTopologyRow[] = Array.isArray(df?.library_designed_topology)
      ? [...df.library_designed_topology]
      : [];
    // Fallback for genes whose record omits `library_designed_topology` (e.g. C5orf15):
    // include canonical / isoform topologies keyed strictly by SHA-256 of their sequence,
    // so l1MemberTopology only accepts them on an exact byte-for-byte sequence match.
    const extras: { raw: RawGeneTopology; cohort: string }[] = [];
    if (df?.canonical_topology) extras.push({ raw: df.canonical_topology, cohort: "human_canonical" });
    if (Array.isArray(df?.isoform_topologies)) {
      for (const iso of df.isoform_topologies) extras.push({ raw: iso, cohort: "human_isoform" });
    }
    for (const { raw, cohort } of extras) {
      if (!raw.per_residue_topology || !raw.sequence) continue;
      if (raw.per_residue_topology.length !== raw.sequence.length) continue;
      const hash = await sha256Hex(raw.sequence);
      if (!hash) continue;
      rows.push({
        per_residue_topology: raw.per_residue_topology,
        ordered_length_aa: String(raw.per_residue_topology.length),
        sequence_sha256: hash,
        cohort,
        topology_acc: raw.isoform_id ?? raw.uniprot_acc ?? undefined,
      });
    }
    const uniprotAcc = body?.gene?.uniprot_acc ?? df?.canonical_topology?.uniprot_acc ?? null;
    const homomer = loadSchwekeHomomer(uniprotAcc, df?.homo_oligomerization);
    const canonicalSequence =
      typeof df?.canonical_topology?.sequence === "string" && df.canonical_topology.sequence.length > 0
        ? df.canonical_topology.sequence
        : null;
    return { topologies: rows, context: extractL1GeneContext(body), homomer, canonicalSequence };
  } catch {
    return empty;
  }
}

export async function fetchL1MemberTopologies(
  symbol: string,
  apiBase: string,
  signal?: AbortSignal,
): Promise<LibraryTopologyRow[]> {
  return (await fetchL1GeneData(symbol, apiBase, signal)).topologies;
}
