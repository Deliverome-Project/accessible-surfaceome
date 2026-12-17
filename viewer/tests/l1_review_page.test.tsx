/*
 * L1 review page: the browser's filtering, verdict roll-up, residue mapping and the
 * per-site rationale card.
 *
 *   npx --yes tsx --import ./tests/helpers/register.mjs tests/l1_review_page.test.tsx
 */
import { test } from "node:test";
import assert from "node:assert/strict";
import * as React from "react";
import { renderToStaticMarkup } from "react-dom/server";
import {
  DesignContextCard,
  ExternalTagSitesTable,
  L1IndexStatus,
  L1Review,
  RefoldFlagBanner,
  ReviewPanel,
  SiteCard,
  SpMetricsBox,
  WelcomeCard,
  formatModelNote,
  formatSpSource,
  formatStatusDetailChips,
  structureTabLabel,
} from "../components/L1Review/L1Review";
import { formatReviewTimestamp } from "../components/L1Review/helpers";
import { L1TopologyStrip } from "../components/L1Review/L1TopologyStrip";
import {
  currentMemberModels,
  fetchL1Index,
  fetchL1IndexResult,
  filterIndex,
  latestVerdicts,
  modelToMemberResidue,
  reviewScopeLabel,
  sortSites,
  standingReviewIds,
  visibleContacts,
  type L1Contact,
  type L1IndexMember,
  type L1Member,
  type L1ReviewRow,
  type L1Site,
} from "../lib/l1-design";

const m = (id: string, gene: string, rung: string, cls: string, pick: L1IndexMember["pick_status"]): L1IndexMember => ({
  member_id: id, design_id: id.replace("m", "p"), gene_symbol: gene, species: "human",
  candidate_set: "library_reference", rung, membrane_class: cls, n_tm: 7, ordered_length_aa: 400,
  sequence_sha256: null, pick_status: pick,
});
const index = [
  m("l1-m0003", "ADRB2", "N at residue 1, multipass", "GPCR", ["built"]),
  m("l1-m0001", "AXL", "N after SP", "single-pass type I", ["pending"]),
  m("l1-m0002", "SLC2A1", "internal", "transporter", []),
];

test("filters by rung, class, pick status and query; sorted by gene", () => {
  assert.deepEqual(filterIndex(index, {}).map((x) => x.gene_symbol), ["ADRB2", "AXL", "SLC2A1"]);
  assert.deepEqual(filterIndex(index, { membraneClass: "GPCR" }).map((x) => x.gene_symbol), ["ADRB2"]);
  assert.deepEqual(filterIndex(index, { rung: "internal" }).map((x) => x.gene_symbol), ["SLC2A1"]);
  assert.deepEqual(filterIndex(index, { status: "none" }).map((x) => x.gene_symbol), ["SLC2A1"]);
  assert.deepEqual(filterIndex(index, { query: "l1-p0001" }).map((x) => x.gene_symbol), ["AXL"]);
  assert.deepEqual(filterIndex(index, { query: "slc" }).map((x) => x.gene_symbol), ["SLC2A1"]);
});

test("each reviewer's latest verdict per member wins", () => {
  const r = (id: string, who: string, at: string, v: "good" | "no"): L1ReviewRow => ({
    review_id: id, created_at: at, reviewer: who, member_id: "l1-m0001", design_id: "l1-p0001",
    gene_symbol: "AXL", site_id: null, verdict: v, reason: null, load_version: "l1d-0",
  });
  const got = latestVerdicts([r("a", "Becca", "2026-11-12T01", "no"), r("b", "Becca", "2026-11-12T02", "good"), r("c", "Kim", "2026-11-12T00", "no")]);
  assert.deepEqual(got.get("l1-p0001")!.map((x) => `${x.reviewer}:${x.verdict}`).sort(), ["Becca:good", "Kim:no"]);
});

test("a picked model residue maps to member numbering on native models only", () => {
  assert.equal(modelToMemberResidue(135, { kind: "native", residue_offset: 101 }), 34);
  assert.equal(modelToMemberResidue(135, { kind: "tagged", residue_offset: 0 }), null);
});

test("ion sites and additives are hidden unless asked for", () => {
  const c = (tier: L1Contact["confidence_tier"]): L1Contact => ({
    residue: 1, aa: "Y", canonical_residue: 1, source: "literature_agent", evidence_types: null,
    contact_classes: null, confidence_tier: tier, ion_site: tier === "hidden", additive_only: false,
    in_extracellular: true, topology_state: "O", ligands: null, pmids: null,
  });
  assert.equal(visibleContacts([c("high"), c("hidden")], false).length, 1);
  assert.equal(visibleContacts([c("high"), c("hidden")], true).length, 2);
});

const site = (over: Partial<L1Site>): L1Site => ({
  site_id: "l1-p0006-internal-94", rung: "internal", site_source: "ranker", is_primary: true,
  insert_after_residue: 94, residue_before: "V", residue_after: "S", leader: null, cassette: null,
  cassette_aa: null, rank: 1, status: "decided_not_built", decision: "internal_loop",
  status_detail: "internal_loop; refold verdict pending", confidence: "medium",
  rejected_alternative: "v5 rank-2 pick", rationale: { rank_score: 0.86, loop_evidence: { glycan_n: "100" } },
  source: { pr: 7, pr_state: "open", commit: "abcdef012345", path: "decisions.tsv" },
  decided_by: "ranker session (delegated by the reviewer 2026-11-12)", implemented_by: "ranker", reason: "v5 rank-1",
  ...over,
});

test("current picks sort before alternatives, ranker before agent", () => {
  const got = sortSites([
    site({ site_id: "agent", is_primary: false, site_source: "agent_proposer", rank: 1 }),
    site({ site_id: "alt", is_primary: false, rank: 2 }),
    site({ site_id: "pick" }),
  ]);
  assert.deepEqual(got.map((s) => s.site_id), ["pick", "alt", "agent"]);
});

test("the site card shows who decided, why, the rejected alternative and the scores", () => {
  const html = renderToStaticMarkup(React.createElement(SiteCard, { site: site({}), length: 152 }));
  assert.match(html, /Current pick/);
  assert.match(html, /between V94 and S95/);
  assert.match(html, /decided, not built/);
  assert.match(html, /delegated by the reviewer 2026-11-12/);
  assert.match(html, /rejected alternative/);
  assert.match(html, /v5 rank-2 pick/);
  assert.match(html, /rank score/);
  assert.match(html, /glycan n/);
  assert.match(html, /design PR 7 \(open\)/);
});

// ------------------------------------------- what a verdict is a verdict on
//
// A verdict carries the tag site it is about, so "a2 sits in the pore, a1 and a3 are
// fine" has somewhere to go: the r2 agent round rejects arms, not members. A null
// site id is the member as a whole, which is what every row written before this was.
//
// Not covered here: the per-member draft retention. These tests render to static
// markup with no DOM, so typing in one member and clicking to another cannot be
// driven from them; that one is checked in the browser.

const member = (over: Partial<L1Member> = {}): L1Member => ({
  member_id: "l1-m0006", design_id: "l1-p0006", gene_symbol: "LHFPL6", species: "human",
  candidate_set: "library_reference", rung: "internal", ordered_length_aa: 400,
  sequence_sha256: null, sites: [], structures: [], ...over,
});
const twoArms = [
  site({ site_id: "l1-p0006-a1" }),
  site({ site_id: "l1-p0006-a2", is_primary: false, insert_after_residue: 151, residue_before: "H", residue_after: "D" }),
];

test("a verdict's scope reads as the site it is about, or the member as a whole", () => {
  assert.equal(reviewScopeLabel(null, twoArms, 400), "the member as a whole");
  // Single primary pick + alternative: omits redundant arm suffix; legacy removed site keeps raw arm fallback.
  assert.equal(reviewScopeLabel("l1-p0006-a1", twoArms, 400), "between V94 and S95");
  assert.equal(reviewScopeLabel("l1-p0006-a2", twoArms, 400), "between H151 and D152 (alternative)");
  // Multi-pick member (e.g. ABCA8 with raw -a3/-a4 IDs): numbers picks sequentially as pick 1 / pick 2.
  const abca8Sites = [
    site({ site_id: "l1-p0001-a3", is_primary: true, rank: 1, insert_after_residue: 1014, residue_before: "E", residue_after: "S" }),
    site({ site_id: "l1-p0001-a4", is_primary: true, rank: 2, insert_after_residue: 52, residue_before: "K", residue_after: "D" }),
  ];
  assert.equal(reviewScopeLabel("l1-p0001-a3", abca8Sites, 1621), "pick 1 — between E1014 and S1015");
  assert.equal(reviewScopeLabel("l1-p0001-a4", abca8Sites, 1621), "pick 2 — between K52 and D53");
  // A row from an earlier load, whose site this load no longer carries, still names its
  // arm rather than silently reading as a verdict on the whole member.
  assert.equal(reviewScopeLabel("l1-p0006-a7", twoArms, 400), "a7");
  assert.equal(reviewScopeLabel("l1-p2089-res1-igk_tag", twoArms, 400), "l1-p2089-res1-igk_tag");
});

test("a later verdict on the same arm supersedes it; another arm is a separate verdict", () => {
  const r = (id: string, siteId: string | null, at: string, v: "good" | "no"): L1ReviewRow => ({
    review_id: id, created_at: at, reviewer: "Becca", member_id: "l1-m0001", design_id: "l1-p0001",
    gene_symbol: "AXL", site_id: siteId, verdict: v, reason: null, load_version: "l1d-0",
  });
  const rows = [
    r("a", "l1-p0001-a1", "2026-11-16T09", "no"),
    r("b", "l1-p0001-a1", "2026-11-16T11", "good"), // changed her mind about a1
    r("c", "l1-p0001-a2", "2026-11-16T10", "no"),   // a different arm: still standing
    r("d", null, "2026-11-16T08", "good"),          // and the member as a whole
  ];
  assert.deepEqual([...standingReviewIds(rows)].sort(), ["b", "c", "d"]);
  // The member-list dots roll up by the same scope, so a1 and a2 both get one.
  assert.equal(latestVerdicts(rows).get("l1-p0001")!.length, 3);
});

const panel = (over: Partial<Parameters<typeof ReviewPanel>[0]> = {}) =>
  renderToStaticMarkup(
    React.createElement(ReviewPanel, {
      member: member({ sites: twoArms }), loadVersion: "l1d-3", reviews: null,
      reviewer: "Becca", setReviewer: () => {}, pickedResidue: null,
      drafts: {}, setDrafts: () => {}, onSaved: () => {}, ...over,
    }),
  );

const withDraft = (draft: Record<string, unknown>) =>
  panel({ drafts: { "l1-p0006": { mode: "", reason: "", alt: { residue: "", placement: "internal", cassette: "" }, ...draft } as never } });

test("the verdict is three toggle buttons, and Submit waits for a choice", () => {
  const html = panel();
  // Buttons, not radios: a focused radio swallowed the page's arrow keys.
  assert.equal((html.match(/<input type="radio"/g) ?? []).length, 0);
  assert.equal((html.match(/aria-pressed="false"/g) ?? []).length, 3);
  for (const label of ["Site looks right", "Concern", "Suggest another site"]) assert.match(html, new RegExp(label));
  assert.match(html, /<button type="button"[^>]*disabled=""[^>]*>Submit<\/button>/);
  const chosen = withDraft({ mode: "good" });
  assert.doesNotMatch(chosen, /disabled=""[^>]*>Submit/);
  assert.match(chosen, /aria-pressed="true"[^>]*>Site looks right/);
  assert.doesNotMatch(html, /token/i);
  // The comment box is one line until it is used.
  assert.match(html, /<textarea[^>]*rows="1"/);
  assert.match(withDraft({ mode: "no", reason: "pore" }), /<textarea[^>]*rows="3"/);
});

test("a verdict asks which site it is about, defaulting to the current pick", () => {
  const html = withDraft({ mode: "no" });
  assert.match(html, /between V94 and S95/);
  assert.match(html, /between H151 and D152 \(alternative\)/);
  assert.match(html, /the member as a whole/);
  assert.match(html, /<option value="l1-p0006-a1" selected="">/);
  assert.ok(html.indexOf("the member as a whole") < html.indexOf(">Submit<"));
  assert.match(html, /What should change, and why\?/);
});

test("'Suggest another site' alone shows the residue field without a placement dropdown", () => {
  assert.doesNotMatch(panel(), /after residue \(ordered-protein numbering\)/);
  const html = withDraft({ mode: "alt" });
  assert.match(html, /after residue \(ordered-protein numbering\)/);
  assert.match(html, /<input[^>]*type="number"/);
  assert.match(html, /or click a residue on the structure/);
  assert.doesNotMatch(html, /placement/);
  // No free-text cassette; a select appears only when the member's sites carry real options.
  assert.doesNotMatch(html, /cassette variant/);
  assert.doesNotMatch(html, /tag site<select/);
});

test("without a name the card provides an inline name field directly above the verdict buttons and keeps Submit clickable once a verdict is chosen", () => {
  const html = panel({ reviewer: "   " });
  assert.match(html, /placeholder="Add your name"/);
  assert.match(html, /Add your name above to submit/);
  assert.ok(html.indexOf('placeholder="Add your name"') < html.indexOf("Site looks right"));
  assert.doesNotMatch(html, /<textarea[^>]*disabled/);
  // Submit stays enabled once a verdict is chosen so clicking it focuses the inline name input.
  const chosenNoName = panel({
    reviewer: "   ",
    drafts: { "l1-p0006": { mode: "good", reason: "", alt: { residue: "", cassette: "" } } },
  });
  assert.doesNotMatch(chosenNoName, /disabled=""[^>]*>Submit/);
  assert.match(panel(), /value="Becca"/);
});

test("SiteCard surfaces substantive web-verified dossier summaries outside <details> while keeping boilerplate collapsed", () => {
  const withDossier = renderToStaticMarkup(
    React.createElement(SiteCard, {
      site: site({
        rationale: {
          agent_dossier_review: {
            review_stage: "web-verified agent dossier review (2026-12-07)",
            verdict: "makes_sense",
            driver: "disulfide (C167)",
            summary: "Tag sits on a literature-validated ectodomain junction.",
            web_sources: "PMID:32996060 | https://www.cell.com/iscience/fulltext/S2589-0042(25)01670-0 — double sequon",
          },
        },
      }),
      length: 528,
    }),
  );
  const detailsIdx = withDossier.indexOf("<details");
  const summaryIdx = withDossier.indexOf("Tag sits on a literature-validated ectodomain junction.");
  assert.ok(summaryIdx > 0 && summaryIdx < detailsIdx, "web-verified summary should render above <details>");
  assert.match(withDossier.slice(0, detailsIdx), /2 citations below/);
  assert.match(withDossier.slice(0, detailsIdx), /disulfide \(C167\)/);
  // Citations inside <details> preserve URLs with parentheses and omit internal bookkeeping keys.
  const detailsPart = withDossier.slice(detailsIdx);
  assert.match(detailsPart, /href="https:\/\/pubmed\.ncbi\.nlm\.nih\.gov\/32996060\/"/);
  assert.match(detailsPart, /href="https:\/\/www\.cell\.com\/iscience\/fulltext\/S2589-0042\(25\)01670-0"/);
  assert.doesNotMatch(detailsPart, /order verdict|arm id|construct key|segment index/);

  const genericTerminal = renderToStaticMarkup(
    React.createElement(SiteCard, {
      site: site({
        rationale: {
          agent_dossier_review: {
            review_stage: "terminal dossier review (verified clean)",
            verdict: "makes_sense",
            summary: "Passed terminal dossier review (makes_sense) and tagged refold QC with no flags.",
          },
        },
      }),
      length: 300,
    }),
  );
  const termDetailsIdx = genericTerminal.indexOf("<details");
  assert.ok(
    !genericTerminal.slice(0, termDetailsIdx).includes("Passed terminal dossier review"),
    "generic terminal boilerplate should stay collapsed inside <details>",
  );
});

test("a write sends the name in the body, with no Turnstile token or token header", async () => {
  const { submitL1Review } = await import("../lib/l1-design");
  const seen: { headers: Record<string, string>; body: Record<string, unknown> }[] = [];
  const realFetch = globalThis.fetch;
  globalThis.fetch = (async (_url: string, init: RequestInit) => {
    seen.push({ headers: init.headers as Record<string, string>, body: JSON.parse(String(init.body)) });
    return new Response(JSON.stringify({ ok: true, review_id: "r1", created_at: "2026-11-22T10:00:00Z" }), { status: 201 });
  }) as typeof fetch;
  try {
    const r = await submitL1Review("https://api.test", { kind: "verdict", reviewer: "Ada" });
    assert.deepEqual(r, { ok: true, id: "r1", created_at: "2026-11-22T10:00:00Z" });
  } finally {
    globalThis.fetch = realFetch;
  }
  assert.equal("turnstile_token" in seen[0].body, false);
  assert.equal(seen[0].body.reviewer, "Ada");
  assert.ok(!Object.keys(seen[0].headers).some((h) => /review-token/i.test(h)));
});

test("Worker error codes read as instructions, not codes", async () => {
  const { reviewErrorMessage } = await import("../lib/l1-design");
  assert.match(reviewErrorMessage("invalid_reviewer"), /Add your name/);
  assert.match(reviewErrorMessage("turnstile_failed"), /submit again/);
  assert.match(reviewErrorMessage("rate_limited"), /Too many submissions/);
});

test("an earlier verdict on the same arm shows as superseded, not as a second opinion", () => {
  const r = (id: string, at: string, v: "good" | "no", reason: string, is_public = 1): L1ReviewRow => ({
    review_id: id, created_at: at, reviewer: "Becca", member_id: "l1-m0006", design_id: "l1-p0006",
    gene_symbol: "LHFPL6", site_id: "l1-p0006-a1", verdict: v, reason, load_version: "l1d-3", is_public,
  });
  const html = panel({
    reviews: {
      reviews: [
        r("a", "2026-11-16T09", "no", "pore helix", 0),
        r("b", "2026-11-16T11", "good", "mapped wrong; it is fine", 1),
      ],
      alt_tags: [],
    },
  });
  assert.match(html, /class="superseded"/);
  assert.equal(html.match(/· superseded/g)!.length, 1);
  assert.match(html, /between V94 and S95/);
  assert.match(html, /Reviews &amp; notes for this member/);
  assert.match(html, /Share my review publicly on this protein/);
  assert.match(html, /<input type="checkbox" checked=""\/>/);
  assert.match(html, /class="privateBadge"[^>]*>private</);
});

test("curated contacts are drawn only on a member whose protein is the reference sequence", async () => {
  const { curatedContactsAlign } = await import("../lib/l1-design");
  assert.equal(curatedContactsAlign("a".repeat(64), "a".repeat(64)), true);
  assert.equal(curatedContactsAlign("a".repeat(64), "b".repeat(64)), false);
  assert.equal(curatedContactsAlign(null, "a".repeat(64)), false);
  assert.equal(curatedContactsAlign("a".repeat(64), undefined), false);
});

// --------------------------------------------- browsing, gene grouping, topology strip

test("members of one gene group into one entry, in the browsing order they already have", async () => {
  const { groupByGene } = await import("../lib/l1-design");
  const got = groupByGene([
    { gene_symbol: "TFR2" }, { gene_symbol: "TFRC" }, { gene_symbol: "TFRC" }, { gene_symbol: "TG" },
  ]);
  assert.deepEqual(got.map((g) => [g.gene_symbol, g.members.length, g.firstIndex]), [
    ["TFR2", 1, 0], ["TFRC", 2, 1], ["TG", 1, 3],
  ]);
});

test("letter keys walk the genes starting with that letter and wrap", async () => {
  const { nextIndexByLetter } = await import("../lib/l1-design");
  const g = [{ gene_symbol: "ABCA8" }, { gene_symbol: "TFRC" }, { gene_symbol: "TFRC" }, { gene_symbol: "TG" }];
  assert.equal(nextIndexByLetter(g, "t", -1), 1);     // from nothing selected
  assert.equal(nextIndexByLetter(g, "T", 1), 2);      // same letter again walks on
  assert.equal(nextIndexByLetter(g, "T", 3), 1);      // and wraps past the end
  assert.equal(nextIndexByLetter(g, "a", 1), 0);
  assert.equal(nextIndexByLetter(g, "z", 0), -1);     // no such letter in this filter
  assert.equal(nextIndexByLetter(g, "ab", 0), -1);    // not a single letter
  assert.equal(nextIndexByLetter([], "a", 0), -1);
});

test("a topology is used only when it describes THIS member's ordered protein", async () => {
  const { l1MemberTopology } = await import("../lib/l1-design");
  const rows = [
    { candidate_id: "l1-p2131", per_residue_topology: "I".repeat(760), ordered_length_aa: "760" },
    { candidate_id: "l1-p2617", per_residue_topology: "I".repeat(732), ordered_length_aa: "732" },
    // Another tranche's member for the same gene: never this member's topology.
    { candidate_id: "l2-p4210", per_residue_topology: "I".repeat(763), ordered_length_aa: "763" },
  ];
  const human = { design_id: "l1-p2131", ordered_length_aa: 760 };
  const cyno = { design_id: "l1-p2617", ordered_length_aa: 732 };
  assert.equal(l1MemberTopology(rows, human)?.candidate_id, "l1-p2131");
  assert.equal(l1MemberTopology(rows, cyno)?.candidate_id, "l1-p2617");
  // A length disagreement means the two halves describe different proteins — refuse it
  // rather than draw the insert flag against the wrong bands.
  assert.equal(l1MemberTopology(rows, { design_id: "l1-p2131", ordered_length_aa: 999 }), null);
  assert.equal(l1MemberTopology(rows, { design_id: "l1-p9999", ordered_length_aa: 760 }), null);
  assert.equal(l1MemberTopology(rows, { design_id: null, ordered_length_aa: 760 }), null);
  assert.equal(l1MemberTopology([], human), null);
  assert.equal(
    l1MemberTopology([{ candidate_id: "l1-p2131", per_residue_topology: "" }], human),
    null,
  );
  // Fallback when library_designed_topology is absent (e.g. C5orf15): matches only on exact sequence_sha256.
  const canonicalFallback = [{ per_residue_topology: "S".repeat(45) + "O".repeat(153) + "M".repeat(17) + "I".repeat(50), ordered_length_aa: "265", sequence_sha256: "deadbeef" }];
  assert.equal(
    l1MemberTopology(canonicalFallback, { design_id: "l1-p0210", ordered_length_aa: 265, sequence_sha256: "deadbeef" })?.per_residue_topology?.length,
    265,
  );
  assert.equal(
    l1MemberTopology(canonicalFallback, { design_id: "l1-p0210", ordered_length_aa: 265, sequence_sha256: "other" }),
    null,
  );
});

test("the legend names only the topology states the member actually has", async () => {
  const { topologyStatesPresent } = await import("../lib/l1-design");
  assert.deepEqual(topologyStatesPresent("SSSOOOMMMIII"), ["M", "O", "I", "S"]);
  assert.deepEqual(topologyStatesPresent("IIII"), ["I"]);
  assert.deepEqual(topologyStatesPresent(""), []);
});

test("a member's tab is named for the proteoform it encodes, falling back to candidate_set", async () => {
  const { l1MemberTabLabel } = await import("../lib/l1-design");
  const human = { candidate_set: "library_reference", species: "human" };
  const cyno = { candidate_set: "ortholog", species: "cyno" };
  // With a topology row the cohort decides, which is the only field that knows a
  // library_reference member is really a UniProt isoform.
  assert.equal(l1MemberTabLabel(human, { cohort: "human_canonical" }), "Canonical");
  assert.equal(l1MemberTabLabel(human, { cohort: "human_isoform", topology_acc: "P02786-2" }), "Isoform 2");
  assert.equal(l1MemberTabLabel(cyno, { cohort: "cyno_ortholog" }), "Cyno ortholog");
  // Without one, the index's own fields.
  assert.equal(l1MemberTabLabel(human), "Reference");
  assert.equal(l1MemberTabLabel(cyno), "Cyno ortholog");
  assert.equal(l1MemberTabLabel({ candidate_set: "isoform", species: "human" }), "Isoform");
  assert.equal(l1MemberTabLabel({ candidate_set: "giant_truncation", species: "human" }), "Truncation");
});

test("giant_truncation siblings get clean -trunc slugs and never hijack -ortho", async () => {
  const { memberUrlParam, resolveMemberParam } = await import("../components/L1Review/helpers");
  const members = [
    { member_id: "l1-p3398", design_id: "l1-p3398", gene_symbol: "LRP1", candidate_set: "giant_truncation", species: "human", ordered_length_aa: 1275 },
    { member_id: "l1-p3393", design_id: "l1-p3393", gene_symbol: "LRP1", candidate_set: "giant_truncation", species: "human", ordered_length_aa: 1122 },
    { member_id: "l1-p3399", design_id: "l1-p3399", gene_symbol: "IGF2R", candidate_set: "giant_truncation", species: "human", ordered_length_aa: 1312 },
  ];
  assert.equal(memberUrlParam(members[0], members), "LRP1-trunc1");
  assert.equal(memberUrlParam(members[1], members), "LRP1-trunc2");
  assert.equal(memberUrlParam(members[2], members), "IGF2R");
  assert.equal(resolveMemberParam("LRP1-trunc2", members as never)?.design_id, "l1-p3393");
  assert.equal(resolveMemberParam("LRP1-ortho", members as never), undefined);
});

test("every current pick gets a flag, ordered along the sequence and numbered sequentially", async () => {
  const { insertFlags, armLabel, armColor } = await import("../components/L1Review/L1TopologyStrip");
  const arm = (id: string, r: number, primary = true, rank = 1): L1Site =>
    site({ site_id: id, insert_after_residue: r, is_primary: primary, rank, residue_before: "H", residue_after: "D" });
  const flags = insertFlags([arm("l1-p1088-a2", 151), arm("l1-p1088-a1", 55), arm("l1-p1088-a3", 80)], 200);
  assert.deepEqual(flags.map((f) => f.label), ["pick 1", "pick 3", "pick 2"]);
  assert.deepEqual(flags.map((f) => f.insertAfterResidue), [55, 80, 151]);
  // Multi-pick members get distinct sequential colours (pick 1 != pick 2 != pick 3).
  assert.equal(new Set(flags.map((f) => f.color)).size, 3);
  assert.notEqual(armColor("l1-p1088-a1"), armColor("l1-p1088-a2"));
  assert.notEqual(armColor("l1-p1088-a2"), armColor("l1-p1088-a3"));
  // Skipped raw arm IDs (ABCA8: -a3 rank 1, -a4 rank 2) label cleanly as pick 1 / pick 2, not a3 / a4.
  const abca8Flags = insertFlags([arm("l1-p0001-a3", 1014, true, 1), arm("l1-p0001-a4", 52, true, 2)], 1621);
  assert.deepEqual(abca8Flags.map((f) => f.label), ["pick 2", "pick 1"]);
  assert.equal(abca8Flags.find((f) => f.siteId === "l1-p0001-a3")?.color, "#B3243B");
  // Single-pick member with raw -a4 ID (MS4A1) shows its residue number, never raw a4.
  assert.equal(insertFlags([arm("l1-p1249-a4", 165)], 297)[0].label, "165");
  // Alternatives are not flagged: the strip's job is "where does THIS member's tag go".
  assert.equal(insertFlags([arm("l1-p1088-a1", 55), arm("alt", 70, false)], 200).length, 1);
  // A site id without an arm suffix is labelled by its residue, not by the raw id.
  assert.equal(armLabel("l1-p2089-res1-igk_tag"), null);
  assert.equal(armLabel("l1-p1088-a2"), "a2");
  assert.equal(insertFlags([arm("l1-p2089-res1-igk_tag", 1)], 299)[0].label, "1");
  assert.equal(insertFlags([arm("l1-p0001-nterm", 0)], 299)[0].label, "N");
});

test("the strip reuses the gene pages' topology bands and flags the insert over them", async () => {
  const { L1TopologyStrip, insertFlags } = await import("../components/L1Review/L1TopologyStrip");
  const flags = insertFlags(
    [site({ site_id: "l1-p1088-a1", insert_after_residue: 55, residue_before: "H", residue_after: "D" })],
    200,
  );
  const html = renderToStaticMarkup(
    React.createElement(L1TopologyStrip, {
      topology: "I".repeat(50) + "M".repeat(20) + "O".repeat(130),
      flags, gene: "LHFPL6", variantLabel: "Canonical", nAlternatives: 2,
    }),
  );
  // The bands are TOPOLOGY_COLORS straight from lib/structure-viewer-types, the same
  // palette the gene pages' strip and 3D cartoon read — not a second scheme.
  assert.match(html, /#A9CFA8/); // intracellular
  assert.match(html, /#FFD579/); // TM helix
  assert.match(html, /#8878C8/); // extracellular
  assert.match(html, /Intracellular/);
  assert.match(html, /tag insert/);
  assert.match(html, /between H55 and D56/);
  assert.doesNotMatch(html, /alternatives not drawn here/);
  // Positioned on the boundary the cassette goes into, as a fraction of this member's
  // own length — 55 of 200.
  assert.match(html, /left:27\.5%/);
});

test("a member with no topology gets no strip rather than one drawn from something else", async () => {
  const { L1TopologyStrip } = await import("../components/L1Review/L1TopologyStrip");
  assert.equal(
    renderToStaticMarkup(
      React.createElement(L1TopologyStrip, {
        topology: "", flags: [], gene: "X", variantLabel: "Canonical", nAlternatives: 0,
      }),
    ),
    "",
  );
});

// ------------------------------------------------- filters, SP status, UniProt comparison

test("SP status comes from the export when present, else from the primary pick", async () => {
  const { indexSpStatus } = await import("../lib/l1-design");
  const row = (rung: string, over: Record<string, unknown> = {}) => ({ rung, ...over });
  assert.equal(indexSpStatus(row("N after SP")), null, "an index without pick_leader says nothing");
  assert.equal(indexSpStatus(row("N after SP", { pick_leader: "igk" })), "igk_swap");
  assert.equal(indexSpStatus(row("N at residue 1, multipass", { pick_leader: "igk" })), "igk_res1");
  assert.equal(indexSpStatus(row("N after SP", { pick_leader: null })), "native");
  assert.equal(indexSpStatus(row("internal", { pick_leader: null })), null);
  assert.equal(indexSpStatus(row("internal", { pick_leader: null, sp_status: "none" })), "none");
});

test("GLP2R reads as the Igκ swap, with the SP end once the export carries it", async () => {
  const { memberSp } = await import("../lib/l1-design");
  const glp2r = member({
    gene_symbol: "GLP2R", rung: "N after SP", ordered_length_aa: 553,
    sites: [site({ site_id: "l1-p0724-nsp-68", rung: "N after SP", insert_after_residue: 68, leader: "igk", decision: "igk_swap", status: "built" })],
  });
  const now = memberSp(glp2r);
  assert.equal(now.status, "igk_swap");
  assert.match(now.text, /Igκ leader replaces the native N-terminus \(native residues 1–68\)/);
  assert.deepEqual(now.band, { from: 1, to: 68, kind: "replaced" });
  const later = memberSp({ ...glp2r, sp_status: "igk_swap", native_sp_last_residue: 66, sp_evidence: "DeepTMHMM v2 + mouse ortholog" });
  assert.match(later.text, /Igκ leader replaces native SP 1–66; native 1–68 not in the construct/);
  assert.match(later.source, /mouse ortholog/);
  const kept = memberSp(member({ rung: "N after SP", sites: [site({ insert_after_residue: 24, leader: null, rung: "N after SP" })] }), "SSSSSSSSSSSSSSSSSSSSSSOOOO");
  assert.match(kept.text, /native signal peptide \(cleaved 1–22\), kept; tag after residue 24/);
});

test("filters: SP type, UniProt difference and reviewed-by-me; search matches class and rung words", () => {
  const rows = [
    { ...m("l1-m0001", "GLP2R", "N after SP", "multipass (other)", ["built"]), pick_leader: "igk", matches_uniprot_canonical: 0, has_snorkel: false },
    { ...m("l1-m0002", "AXL", "N after SP", "single-pass type I", ["built"]), pick_leader: null, matches_uniprot_canonical: 1, has_snorkel: false },
    { ...m("l1-m0003", "ADRB2", "C-terminal", "GPCR", ["built"]), pick_leader: null, matches_uniprot_canonical: 1, has_snorkel: true },
  ];
  const genes = (f: Parameters<typeof filterIndex>[1]) => filterIndex(rows, f).map((x) => x.gene_symbol);
  assert.deepEqual(genes({ sp: "igk_swap" }), ["GLP2R"]);
  assert.deepEqual(genes({ sp: "native" }), ["AXL"]);
  assert.deepEqual(genes({ diff: "yes" }), ["GLP2R"]);
  assert.deepEqual(genes({ diff: "no" }), ["ADRB2", "AXL"]);
  assert.deepEqual(genes({ snorkel: "yes" }), ["ADRB2"]);
  assert.deepEqual(genes({ snorkel: "no" }), ["AXL", "GLP2R"]);
  assert.deepEqual(genes({ query: "snorkel" }), ["ADRB2"]);
  const mine = new Set(["l1-p0002"]);
  assert.deepEqual(genes({ reviewed: "mine", reviewedByMe: mine }), ["AXL"]);
  assert.deepEqual(genes({ reviewed: "notmine", reviewedByMe: mine }), ["ADRB2", "GLP2R"]);
  assert.deepEqual(genes({ query: "gpcr" }), ["ADRB2"]);
  assert.deepEqual(genes({ query: "c-term" }), ["ADRB2"]);
  assert.deepEqual(genes({ query: "igk" }), ["GLP2R"]);
  // Two letters still search gene symbols only, so "AX" does not drag in classes.
  assert.deepEqual(genes({ query: "ax" }), ["AXL"]);
  // Alt protein names / synonyms match via the shared gene-synonyms overlay (e.g. CD20 -> MS4A1, Nav1.7 -> SCN9A).
  const aliasRows = [
    m("l1-m0010", "MS4A1", "internal", "multipass (other)", ["built"]),
    m("l1-m0011", "SCN9A", "internal", "ion channel", ["built"]),
    m("l1-m0012", "CD200", "N after SP", "single-pass type I", ["built"]),
  ];
  const syn = { MS4A1: ["CD20", "B1"], SCN9A: ["Nav1.7", "PN1"] };
  assert.deepEqual(
    filterIndex(aliasRows, { query: "cd20", synonyms: syn }).map((x) => x.gene_symbol),
    ["MS4A1", "CD200"],
  );
  assert.deepEqual(
    filterIndex(aliasRows, { query: "nav1.7", synonyms: syn }).map((x) => x.gene_symbol),
    ["SCN9A"],
  );
});

test("UniProt differences read as sentences", async () => {
  const { uniprotDiffLines, uniprotDiffers } = await import("../lib/l1-design");
  assert.equal(uniprotDiffers({}), null);
  assert.equal(uniprotDiffers({ matches_uniprot_canonical: 0 }), true);
  assert.deepEqual(
    uniprotDiffLines([
      { kind: "substitution", member_start: 412, member_end: 412, uniprot_start: 412, uniprot_end: 412, member_aa: "V", uniprot_aa: "A" },
      { kind: "n_truncation", member_start: null, member_end: null, uniprot_start: 1, uniprot_end: 24 },
    ]),
    ["member 412 differs from UniProt 412 (A → V)", "member starts later: UniProt 1–24 not ordered"],
  );
});

// ------------------------------------------- arms and residues on either model
//
// Since the page opens on the fold, site marks and residue clicks have to work through
// the fold's own numbering, not only on the native model (regression, 2026-11-22: "i can
// no longer click a1 / 2 3 and see it on the protein"; "same with alt site suggestion").

test("residues map through the fold: around the cassette, and not where an Igκ leader replaced them", async () => {
  const { l1ResidueSegments, memberToModel, modelToMember } = await import("../lib/l1-design");
  // GLP2R-like: Igκ swap after 68, cassette 24–74 in a 559-residue model of a 553-aa member.
  const glp = member({ ordered_length_aa: 553, sites: [site({ site_id: "nsp", insert_after_residue: 68, leader: "igk" })] });
  const fold = { kind: "tagged" as const, site_id: "nsp", residue_offset: 0, cassette_first_model_residue: 24, cassette_last_model_residue: 74, model_length_aa: 559 };
  const segs = l1ResidueSegments(glp, fold);
  assert.deepEqual(segs, [{ unpLo: 69, unpHi: 553, offset: 6 }]);
  assert.equal(memberToModel(68, segs), null, "the swapped N-terminus is not in the fold");
  assert.equal(memberToModel(195, segs), 201);
  assert.equal(modelToMember(201, segs), 195);
  assert.equal(modelToMember(30, segs), null, "a cassette residue is not a member residue");
  // An internal arm with no leader: native 1..389, cassette, native 390.. shifted.
  const abca8 = member({ ordered_length_aa: 1621, sites: [site({ site_id: "a1", insert_after_residue: 389, leader: null })] });
  const fold1 = { kind: "tagged" as const, site_id: "a1", residue_offset: 0, cassette_first_model_residue: 390, cassette_last_model_residue: 440, model_length_aa: 1672 };
  const s1 = l1ResidueSegments(abca8, fold1);
  assert.equal(memberToModel(389, s1), 389);
  assert.equal(memberToModel(1012, s1), 1063);
  assert.equal(modelToMember(1063, s1), 1012);
  // Native: one shifted segment.
  assert.deepEqual(l1ResidueSegments(abca8, { kind: "native", site_id: null, residue_offset: 3, cassette_first_model_residue: null, cassette_last_model_residue: null, model_length_aa: 1624 }), [{ unpLo: 1, unpHi: 1621, offset: 3 }]);
});

test("strip flags and tag-site cards are buttons that focus an arm", async () => {
  const { L1TopologyStrip, insertFlags } = await import("../components/L1Review/L1TopologyStrip");
  const flags = insertFlags(twoArms, 400);
  const html = renderToStaticMarkup(
    React.createElement(L1TopologyStrip, {
      topology: "O".repeat(400), flags, gene: "G", variantLabel: "ref", nAlternatives: 0,
      focusSiteId: "l1-p0006-a1", onFlagClick: () => {}, suggestedResidue: 250,
    }),
  );
  assert.match(html, /<button[^>]*title="tag insert between V94 and S95[^"]*"[^>]*aria-pressed="true"/);
  assert.match(html, /title="your suggested site: after residue 250"/);
  const card = renderToStaticMarkup(React.createElement(SiteCard, { site: twoArms[0], allSites: twoArms, length: 400, focused: false, onShow: () => {} }));
  assert.match(card, /<button[^>]*aria-pressed="false"[^>]*>show on structure<\/button>/);
  const clickableStrip = renderToStaticMarkup(
    React.createElement(L1TopologyStrip, {
      topology: "O".repeat(400), flags, gene: "G", variantLabel: "ref", nAlternatives: 0,
      onPickResidue: () => {},
    }),
  );
  assert.match(clickableStrip, /click bar to suggest a site/);
});

test("structureTabLabel shows concise insertion position and site percentile without pLDDT/verdict clutter", () => {
  const twoPrimaries = [
    site({
      site_id: "l1-p0001-a3",
      is_primary: true,
      rank: 1,
      insert_after_residue: 1014,
      rationale: { site_pct_of_published_sites: 0.94 },
    }),
    site({
      site_id: "l1-p0001-a4",
      is_primary: true,
      rank: 2,
      insert_after_residue: 52,
      rationale: { site_pct_of_published_sites: 0.54 },
    }),
  ];
  const igkSite = site({ site_id: "l1-p0002-nsp-47", leader: "igk", insert_after_residue: 47 });
  const ctermSite = site({ site_id: "l1-p0003-cterm-285", insert_after_residue: 285 });
  const snorkelSite = site({ site_id: "l1-p0004-snorkel", insert_after_residue: 285, cassette: "snorkel_v1" });
  const foldA = { kind: "tagged" as const, site_id: "l1-p0001-a3", mean_plddt: 69.2, refold_verdict: "pass", note: null };
  const foldB = { kind: "tagged" as const, site_id: "l1-p0001-a4", mean_plddt: 69.1, refold_verdict: "pass", note: null };
  const foldIgk = { kind: "tagged" as const, site_id: "l1-p0002-nsp-47", mean_plddt: 81.0, refold_verdict: "pass", note: null };
  const foldCterm = { kind: "tagged" as const, site_id: "l1-p0003-cterm-285", mean_plddt: 80.0, refold_verdict: "pass", note: null };
  const foldSnorkel = { kind: "tagged" as const, site_id: "l1-p0004-snorkel", mean_plddt: 78.0, refold_verdict: "pass", note: null };
  const foldNoArm = { kind: "tagged" as const, site_id: "l1-p0006-internal-94", mean_plddt: 72.0, refold_verdict: "fail", note: null };
  const foldFromNote = { kind: "tagged" as const, site_id: null, mean_plddt: 68.8, refold_verdict: "fail", note: "rung nterm; insert after 29; ALFA buried" };
  const native = { kind: "native" as const, site_id: null, mean_plddt: 84.4, refold_verdict: null, note: null };
  assert.equal(structureTabLabel(foldA, twoPrimaries, true), "After 1014 · 94th pct");
  assert.equal(structureTabLabel(foldB, twoPrimaries, true), "After 52 · 54th pct");
  assert.equal(structureTabLabel(foldIgk, [igkSite], false), "After 47 · Igκ");
  assert.equal(structureTabLabel(foldCterm, [ctermSite], false, 285), "C-term");
  assert.equal(structureTabLabel(foldSnorkel, [snorkelSite], false, 285), "Snorkel");
  assert.equal(structureTabLabel(foldNoArm, [site({})], true), "After 94");
  assert.equal(structureTabLabel(foldFromNote, [], true), "After 29");
  assert.equal(structureTabLabel(native, twoPrimaries, true), "Native");
});

test("currentMemberModels keeps only current-pick folds and native, excluding earlier sweep refolds (GLP1R / ADAM15)", () => {
  const mk = (id: string, kind: "tagged" | "native", site_id: string | null, refold_verdict: string | null) => ({
    structure_id: id, kind, site_id, source: "colabfold", release: null, r2_key: null, model_url: null,
    proteoform_match: null, residue_offset: 0, is_chosen: true, mean_plddt: 69,
    cassette_first_model_residue: 25, cassette_last_model_residue: 75, refold_verdict, note: null,
  });
  const glp1rSites = [site({ site_id: "l1-p0723-nsp-24", is_primary: true, insert_after_residue: 24 })];
  const got = currentMemberModels(
    [
      mk("native", "native", null, null),
      mk("fail-29", "tagged", null, "fail"),
      mk("fail-25", "tagged", null, "fail"),
      mk("pass-24", "tagged", "l1-p0723-nsp-24", "pass"),
    ],
    glp1rSites,
  );
  assert.deepEqual(got.map((x) => x.structure_id), ["pass-24", "native"]);
});

test("currentMemberModels orders pick 1 before pick 2, deduplicates per pick, and drops non-primary alternative folds (MS4A1)", () => {
  const mk = (
    id: string,
    kind: "tagged" | "native",
    site_id: string | null,
    refold_verdict: string | null,
    mean_plddt: number | null,
  ) => ({
    structure_id: id, kind, site_id, source: "colabfold", release: null, r2_key: null, model_url: null,
    proteoform_match: null, residue_offset: 0, is_chosen: true, mean_plddt,
    cassette_first_model_residue: 173, cassette_last_model_residue: 223, refold_verdict, note: null,
  });
  // Matches MS4A1 (l1-p1249): a2 is pick 1 (rank null, sorts before a6), a6 is pick 2, v5-r2 is an alternative.
  const ms4a1Sites = [
    site({ site_id: "l1-p1249-a6", is_primary: true, insert_after_residue: 172, rank: null }),
    site({ site_id: "l1-p1249-a2", is_primary: true, insert_after_residue: 297, rank: null }),
    site({ site_id: "l1-p1249-v5-r2", is_primary: false, status: "alternative", insert_after_residue: 186, rank: 2 }),
  ];
  const got = currentMemberModels(
    [
      mk("native", "native", null, null, null),
      mk("pick2-pass", "tagged", "l1-p1249-a6", "pass", 57.1),
      mk("pick1-pass", "tagged", "l1-p1249-a2", "pass", 54.0),
      mk("pick1-fail-dup", "tagged", "l1-p1249-a2", "fail", 52.7),
      mk("alt-fail", "tagged", "l1-p1249-v5-r2", "fail", 56.5),
    ],
    ms4a1Sites,
  );
  assert.deepEqual(got.map((x) => x.structure_id), ["pick1-pass", "pick2-pass", "native"]);
});

test("verdict buttons advertise = / - / . shortcuts and SiteCard chips semicolon-delimited detail", () => {
  const goodHtml = withDraft({ mode: "good" });
  assert.match(goodHtml, /Site looks right[^<]*<kbd[^>]*>=<\/kbd>/);
  assert.match(goodHtml, /Concern[^<]*<kbd[^>]*>-<\/kbd>/);
  assert.match(goodHtml, /Suggest another site[^<]*<kbd[^>]*>\.<\/kbd>/);
  assert.match(goodHtml, /class="segOn segGood"/);
  assert.match(withDraft({ mode: "no" }), /class="segOn segNo"/);
  const card = renderToStaticMarkup(React.createElement(SiteCard, { site: site({}), length: 152 }));
  assert.match(card, /<ul class="detailChips"><li>internal loop<\/li><li>refold verdict pending<\/li><\/ul>/);
});

test("redacted public provenance is hidden cleanly on SiteCard and memberSp explains Igκ vs native SP", async () => {
  const { memberSp } = await import("../lib/l1-design");
  const redactedCard = renderToStaticMarkup(
    React.createElement(SiteCard, {
      site: site({
        decided_by: "withheld: internal design record",
        implemented_by: "withheld: internal design record",
        rationale: null,
        reason: null,
        source: { pr: null, pr_state: null, commit: "withheld", path: "withheld: internal design record" },
      }),
      length: 820,
    }),
  );
  assert.doesNotMatch(redactedCard, /withheld: internal design record/);
  assert.match(redactedCard, /Construct &amp; site details/);
  assert.match(redactedCard, /Internal design scores and provenance are withheld/);

  const swap = memberSp(member({ rung: "N after SP", sites: [site({ leader: "igk", insert_after_residue: 68, reason: null })] }));
  assert.match(swap.why ?? "", /Igκ leader/);
  const native = memberSp(member({ rung: "N after SP", sites: [site({ leader: null, insert_after_residue: 24, reason: null })] }));
  assert.match(native.why ?? "", /Native SP retained/);
  const explicit = memberSp(member({ rung: "N after SP", sp_evidence: "native cleavage buried ALFA", sites: [site({ leader: "igk", reason: null })] }));
  assert.equal(explicit.why, "native cleavage buried ALFA");
});

test("reviewStaleReason flags protein sequence changes, tag location changes, removed sites, and older loads", async () => {
  const { l1PrimarySiteSignature, l1SiteSignature, reviewStaleReason } = await import("../lib/l1-design");
  const s1 = site({ site_id: "l1-p0100-a1", insert_after_residue: 142, leader: null, cassette: "p003", is_primary: true });
  const s1Moved = site({ site_id: "l1-p0100-a1", insert_after_residue: 210, leader: null, cassette: "p003", is_primary: true });
  const s1Leader = site({ site_id: "l1-p0100-a1", insert_after_residue: 142, leader: "igk", cassette: "p003", is_primary: true });

  const sig1 = l1SiteSignature(s1);
  assert.notEqual(sig1, l1SiteSignature(s1Moved));
  assert.notEqual(sig1, l1SiteSignature(s1Leader));

  const mem = member({ design_id: "l1-p0100", sequence_sha256: "aaaa", sites: [s1] });
  const freshReview: L1ReviewRow = {
    review_id: "r1", created_at: "2026-11-22T10:00:00Z", reviewer: "Becca",
    member_id: "l1-p0100", design_id: "l1-p0100", sequence_sha256: "aaaa",
    gene_symbol: "CD4", site_id: "l1-p0100-a1", verdict: "good", reason: null,
    load_version: "l1d-1111111111111111", site_signature: sig1,
  };

  // Current review stays fresh even across a load bump if sequence + site_signature match.
  assert.equal(reviewStaleReason(freshReview, mem, "l1d-2222222222222222"), null);
  // Protein sequence change marks review out of date.
  assert.equal(reviewStaleReason(freshReview, { ...mem, sequence_sha256: "bbbb" }, "l1d-1111111111111111"), "protein sequence changed");
  // Tag location change marks review out of date (detail view AND index primary_site_signature).
  assert.equal(reviewStaleReason(freshReview, { ...mem, sites: [s1Moved] }, "l1d-1111111111111111"), "tag location changed");
  assert.equal(
    reviewStaleReason(freshReview, { sequence_sha256: "aaaa", primary_site_signature: l1PrimarySiteSignature([s1Moved]) }, "l1d-1111111111111111"),
    "tag location changed",
  );
  assert.equal(
    reviewStaleReason(freshReview, { sequence_sha256: "aaaa", primary_site_signature: l1PrimarySiteSignature([s1]) }, "l1d-1111111111111111"),
    null,
  );
  // Removed site_id marks review out of date.
  assert.equal(reviewStaleReason(freshReview, { ...mem, sites: [] }, "l1d-1111111111111111"), "reviewed tag site was removed");
  // Legacy row without site_signature flags an older load version.
  const legacyReview: L1ReviewRow = { ...freshReview, site_signature: null };
  assert.equal(reviewStaleReason(legacyReview, mem, "l1d-2222222222222222"), "older design load (tag site may have changed)");
  assert.equal(reviewStaleReason(legacyReview, mem, "l1d-1111111111111111"), null);

  // filterIndex supports reviewed: "stale".
  const idx = [
    m("l1-p0100", "CD4", "internal", "single-pass", ["built"]),
    m("l1-p0200", "CD8A", "C-terminal", "single-pass", ["built"]),
  ];
  assert.deepEqual(
    filterIndex(idx, { reviewed: "stale", staleDesignIds: new Set(["l1-p0100"]) }).map((x) => x.design_id),
    ["l1-p0100"],
  );
});

test("ReviewPanel renders an out-of-date warning banner and badge when a standing review is stale", async () => {
  const { l1SiteSignature } = await import("../lib/l1-design");
  const oldSite = site({ site_id: "l1-p0100-a1", insert_after_residue: 142, leader: null, cassette: "p003" });
  const movedSite = site({ site_id: "l1-p0100-a1", insert_after_residue: 210, leader: null, cassette: "p003" });
  const mem = member({ design_id: "l1-p0100", sequence_sha256: "aaaa", sites: [movedSite] });
  const staleRow: L1ReviewRow = {
    review_id: "r1", created_at: "2026-11-22T10:00:00Z", reviewer: "Becca",
    member_id: "l1-p0100", design_id: "l1-p0100", sequence_sha256: "aaaa",
    gene_symbol: "CD4", site_id: "l1-p0100-a1", verdict: "good", reason: "looks clean",
    load_version: "l1d-1111111111111111", site_signature: l1SiteSignature(oldSite),
  };
  const html = renderToStaticMarkup(
    React.createElement(ReviewPanel, {
      member: mem,
      sites: [movedSite],
      loadVersion: "l1d-1111111111111111",
      reviewer: "Becca",
      setReviewer: () => {},
      reviews: { reviews: [staleRow], alt_tags: [] },
      onSaved: () => {},
      drafts: {},
      setDrafts: () => {},
    }),
  );
  assert.match(html, /Previous review is out of date/);
  assert.match(html, /tag location changed/);
  assert.match(html, /out of date: tag location changed/);
});

test("built refold-flagged constructs (CRHR2) show 'refold flag (kept)' and an explanatory banner", () => {
  const builtSite = site({ site_id: "l1-p0475-res1-tag_alone", status: "built", insert_after_residue: 0 });
  const crhr2Fold = {
    kind: "tagged" as const,
    site_id: "l1-p0475-res1-tag_alone",
    mean_plddt: 69.2,
    refold_verdict: "fail",
    note: "rung multipass; insert after 0; TM to native 0.934; SpyTag003 buried (RSA 0.17); ALFA RSA 0.614",
  };
  assert.equal(structureTabLabel(crhr2Fold, [builtSite], false), "N-term");
  const banner = renderToStaticMarkup(React.createElement(RefoldFlagBanner, { model: crhr2Fold, site: builtSite }));
  assert.match(banner, /Refold note \(flexible tag\)/);
  assert.match(banner, /flexible SpyTag003 peptide tucks/);
  // Passing or non-built folds do not render the kept-as-built banner.
  assert.equal(renderToStaticMarkup(React.createElement(RefoldFlagBanner, { model: { ...crhr2Fold, refold_verdict: "pass" }, site: builtSite })), "");
  assert.equal(renderToStaticMarkup(React.createElement(RefoldFlagBanner, { model: crhr2Fold, site: { status: "decided_not_built" } })), "");
});

test("SpMetricsBox renders pre-/post-tag SignalP vs DeepTMHMM metrics and filterIndex filters by spConcern", () => {
  const html = renderToStaticMarkup(
    React.createElement(SpMetricsBox, {
      metrics: {
        deeptmhmm_v1_cut: 24,
        signalp_pre_pred: "SP",
        signalp_pre_cut: 30,
        signalp_pre_sp_prob: 0.9998,
        signalp_pre_cs_prob: 0.496,
        signalp_post_pred: "SP",
        signalp_post_cut: 30,
        signalp_post_sp_prob: 0.6664,
        signalp_post_cs_prob: 0.6288,
        cut_spread_aa: 6,
        cleavage_prob_delta: 0.1328,
        post_leader: "native",
        concern: "concerning",
        concern_reasons: ["DeepTMHMM v1 vs SignalP 6 cut spread 6 aa", "weak pre-tag cleavage (p=0.50)"],
      },
    }),
  );
  assert.match(html, /SP concerning/);
  assert.match(html, /DeepTMHMM v1 @24/);
  assert.match(html, /SignalP 6 pre @30/);
  assert.match(html, /Δ 6 aa/);
  assert.match(html, /Pre-tag SignalP 6:/);
  assert.match(html, /Post-tag \(native SP\):/);
  assert.match(html, /weak pre-tag cleavage/);

  const idx: L1IndexMember[] = [
    { ...m("l1-m0001", "CD52", "N after SP", "GPI-anchored", ["built"]), sp_concern: "clean" },
    { ...m("l1-m0002", "TMEM81", "N after SP", "single-pass type I", ["built"]), sp_concern: "concerning" },
    { ...m("l1-m0003", "CRHR2", "N at residue 1, multipass", "GPCR", ["built"]), sp_concern: null },
  ];
  assert.deepEqual(filterIndex(idx, { spConcern: "concerning" }).map((x) => x.gene_symbol), ["TMEM81"]);
  assert.deepEqual(filterIndex(idx, { spConcern: "clean" }).map((x) => x.gene_symbol), ["CD52"]);
});

test("L1TopologyStrip labels the N- and C-terminal ends", () => {
  const html = renderToStaticMarkup(
    React.createElement(L1TopologyStrip, {
      gene: "CD52",
      variantLabel: "canonical",
      topology: "SSSSSSSSOOMMMMMMIIII",
      flags: [],
    }),
  );
  assert.match(html, /N · 1/);
  assert.match(html, /C · 20/);
});

// ------------------------------------------- /v1/l1-design error handling & retry

const SAMPLE_INDEX_PAYLOAD = {
  load: { load_version: "l1d-0123456789abcdef", created_at: "2026-11-24T00:00:00Z" },
  members: [
    m("l1-m0001", "AXL", "N after SP", "single-pass type I", ["built"]),
  ],
};

test("fetchL1IndexResult automatically retries once after 503 or network error and succeeds on second attempt", async () => {
  const realFetch = globalThis.fetch;
  try {
    // 503 -> 200
    let calls = 0;
    globalThis.fetch = (async () => {
      calls += 1;
      if (calls === 1) {
        return new Response(JSON.stringify({ error: "l1_design_unavailable" }), {
          status: 503,
          headers: { "Content-Type": "application/json", "Cache-Control": "no-store" },
        });
      }
      return new Response(JSON.stringify(SAMPLE_INDEX_PAYLOAD), {
        status: 200,
        headers: { "Content-Type": "application/json" },
      });
    }) as typeof fetch;

    const after503 = await fetchL1IndexResult("https://api.test", { retryDelayMs: 5 });
    assert.equal(calls, 2);
    assert.equal(after503.kind, "ok");
    if (after503.kind === "ok") {
      assert.equal(after503.data.load?.load_version, "l1d-0123456789abcdef");
      assert.equal(after503.data.members.length, 1);
    }

    // Network error -> 200
    calls = 0;
    globalThis.fetch = (async () => {
      calls += 1;
      if (calls === 1) throw new TypeError("Failed to fetch");
      return new Response(JSON.stringify(SAMPLE_INDEX_PAYLOAD), {
        status: 200,
        headers: { "Content-Type": "application/json" },
      });
    }) as typeof fetch;

    const afterNet = await fetchL1IndexResult("https://api.test", { retryDelayMs: 5 });
    assert.equal(calls, 2);
    assert.equal(afterNet.kind, "ok");
    if (afterNet.kind === "ok") {
      assert.equal(afterNet.data.members[0].gene_symbol, "AXL");
    }

    // 429 -> 200
    calls = 0;
    globalThis.fetch = (async () => {
      calls += 1;
      if (calls === 1) return new Response("rate limited", { status: 429 });
      return new Response(JSON.stringify(SAMPLE_INDEX_PAYLOAD), {
        status: 200,
        headers: { "Content-Type": "application/json" },
      });
    }) as typeof fetch;

    const after429 = await fetchL1IndexResult("https://api.test", { retryDelayMs: 5 });
    assert.equal(calls, 2);
    assert.equal(after429.kind, "ok");
  } finally {
    globalThis.fetch = realFetch;
  }
});

test("persistent 503 or network error returns error state and renders Retry button instead of unpublished copy", async () => {
  const realFetch = globalThis.fetch;
  try {
    let calls = 0;
    globalThis.fetch = (async () => {
      calls += 1;
      return new Response(JSON.stringify({ error: "l1_design_unavailable" }), {
        status: 503,
        headers: { "Content-Type": "application/json" },
      });
    }) as typeof fetch;

    const res503 = await fetchL1IndexResult("https://api.test", { retryDelayMs: 5 });
    assert.equal(calls, 2);
    assert.deepEqual(res503, { kind: "error", status: 503 });

    const html503 = renderToStaticMarkup(React.createElement(L1Review, { initialIndexState: res503 }));
    assert.match(html503, /Could not load the v1 library design from the API/);
    assert.match(html503, /HTTP 503/);
    assert.match(html503, /<button[^>]*>Retry<\/button>/);
    assert.doesNotMatch(html503, /No v1 library design is published on this API yet\./);

    // Persistent network error (no HTTP status)
    calls = 0;
    globalThis.fetch = (async () => {
      calls += 1;
      throw new TypeError("network down");
    }) as typeof fetch;

    const resNet = await fetchL1IndexResult("https://api.test", { retryDelayMs: 5 });
    assert.equal(calls, 2);
    assert.deepEqual(resNet, { kind: "error" });

    const htmlNet = renderToStaticMarkup(React.createElement(L1IndexStatus, { state: resNet, onRetry: () => {} }));
    assert.match(htmlNet, /Could not load the v1 library design from the API/);
    assert.match(htmlNet, /<button[^>]*>Retry<\/button>/);
    assert.doesNotMatch(htmlNet, /HTTP /);
    assert.doesNotMatch(htmlNet, /No v1 library design is published on this API yet\./);

    // Non-retryable 404 fails immediately without retry; fetchL1Index stays null-compatible.
    calls = 0;
    globalThis.fetch = (async () => {
      calls += 1;
      return new Response("not found", { status: 404 });
    }) as typeof fetch;

    const res404 = await fetchL1IndexResult("https://api.test", { retryDelayMs: 5 });
    assert.equal(calls, 1);
    assert.deepEqual(res404, { kind: "error", status: 404 });
    assert.equal(await fetchL1Index("https://api.test"), null);
  } finally {
    globalThis.fetch = realFetch;
  }
});

test("genuine 200 { load: null, members: [] } still renders the unpublished message without Retry", async () => {
  const realFetch = globalThis.fetch;
  try {
    let calls = 0;
    globalThis.fetch = (async () => {
      calls += 1;
      return new Response(JSON.stringify({ load: null, members: [] }), {
        status: 200,
        headers: { "Content-Type": "application/json" },
      });
    }) as typeof fetch;

    const res = await fetchL1IndexResult("https://api.test", { retryDelayMs: 5 });
    assert.equal(calls, 1);
    assert.deepEqual(res, { kind: "ok", data: { load: null, members: [] } });

    const html = renderToStaticMarkup(React.createElement(L1Review, { initialIndexState: res }));
    assert.match(html, /No v1 library design is published on this API yet\./);
    assert.doesNotMatch(html, /Could not load the v1 library design/);
    assert.doesNotMatch(html, /<button[^>]*>Retry<\/button>/);
  } finally {
    globalThis.fetch = realFetch;
  }
});

test("formatStatusDetailChips keeps parentheticals intact, strips internal date-stamped notes, and humanizes tags", () => {
  assert.deepEqual(
    formatStatusDetailChips("internal_loop; refold verdict pending"),
    ["internal loop", "refold verdict pending"],
  );
  assert.deepEqual(
    formatStatusDetailChips("igk_swap; igk_tag (mid_tail); tag_alone (dual_topology)"),
    ["Igκ swap", "Igκ + tag", "tag alone (dual topology)"],
  );
  assert.deepEqual(
    formatStatusDetailChips("lDDT within 15 of the site 0.493 < 0.7 (built; flag, never hold, Becca 2026-11-22); ALFA exposed"),
    ["lDDT within 15 of the site 0.493 < 0.7", "ALFA exposed"],
  );
});

test("formatSpSource suppresses internal design-export wrapper and formatModelNote clarifies Igκ insert after 0", () => {
  assert.equal(formatSpSource("design export (DeepTMHMM v1: no SP)", "DeepTMHMM v1: no SP"), "");
  assert.equal(formatSpSource("design export (DeepTMHMM v1: no SP)", "other reason"), "");
  assert.equal(formatSpSource("DeepTMHMM v1 topology", null), "DeepTMHMM v1 topology");
  assert.equal(
    formatModelNote("rung nterm; insert after 0; TM 0.94", { leader: "igk", insert_after_residue: 68 }),
    "N-terminal; insert after 68 (mature N-terminus after Igκ); TM 0.94",
  );
  assert.equal(
    formatModelNote("rung loop; insert after 326; TM 0.94", { leader: null, insert_after_residue: 326 }),
    "internal loop; insert after 326; TM 0.94",
  );
});

test("WelcomeCard gives first-time external reviewers a clear 3-step overview and start button", () => {
  const html = renderToStaticMarkup(React.createElement(WelcomeCard, { totalMembers: 2710, onStart: () => {} }));
  assert.match(html, /Welcome to the v1 library review/);
  assert.match(html, /SpyTag003 \+ ALFA/);
  assert.match(html, /Start reviewing/);
});

test("DesignContextCard explains BST2 dual-anchor strategy, refold QC metrics, nearest contact, and surface biology risks", async () => {
  const { explainDecision, explainRungContext, extractL1GeneContext, nearestContactInfo, parseRefoldMetrics } =
    await import("../lib/l1-design");

  assert.equal(explainDecision("internal_loop"), "Internal extracellular loop");
  assert.equal(explainDecision("igk_swap"), "Igκ leader replaces native signal peptide");
  assert.equal(explainDecision("hold_no_passing_arm"), "Retained after manual review (no arm passed automated refold thresholds)");

  const bst2Ctx = extractL1GeneContext({
    executive_summary: {
      one_paragraph:
        "BST2 (CD317/tetherin) is constitutively surface-accessible as a dual-anchor Type II single-pass protein with a GPI-anchored C-terminus (a1_evi_01). Second sentence.",
    },
    accessibility_risks: {
      co_receptor_requirements: { surface_expression_dependency: "required", partners: ["CD79A"], rationale: "Requires CD79A for surface trafficking (a1_evi_02)." },
      shed_form: { present: true, severity: "moderate", sheddase_if_known: "Furin / ADAM17", mechanism: "Proteolytic cleavage of the ectodomain (a1_evi_03).", rationale: "Shed in vivo." },
      epitope_masking: { mechanism: ["oligomerization"], severity: "moderate", rationale: "Forms parallel coiled-coil homodimers (a1_evi_04)." },
      homo_oligomerization_prediction: { present: true, stoichiometry: 2, is_ecd_only: true, source: "Schweke 2024" },
    },
  });
  assert.ok(bst2Ctx);
  assert.doesNotMatch(bst2Ctx!.summary ?? "", /a1_evi_01/);
  assert.equal(bst2Ctx!.coReceptor?.partners[0], "CD79A");
  assert.equal(bst2Ctx!.shedding?.sheddase, "Furin / ADAM17");

  const bst2Member = member({
    gene_symbol: "BST2",
    rung: "internal",
    sites: [site({ site_id: "l1-p0188-a3", insert_after_residue: 149, status_detail: "loop best; internal_loop; order rule order_1" })],
    contacts: [{
      residue: 154, aa: "K", canonical_residue: 154, source: "uniprot_binding",
      evidence_types: null, contact_classes: null, confidence_tier: "high",
      ion_site: false, additive_only: false, in_extracellular: true, topology_state: "O",
      ligands: "ligand", pmids: null,
    }],
  });
  const strategy = explainRungContext(bst2Member, "I".repeat(20) + "M".repeat(20) + "O".repeat(140), bst2Ctx);
  assert.match(strategy ?? "", /N-terminus is intracellular; C-terminus is GPI-anchored/);

  const metrics = parseRefoldMetrics("rung nterm; folded-core lDDT 0.969; site lDDT 0.963; SpyTag003 buried (RSA 0.17); ALFA RSA 0.614");
  assert.deepEqual(metrics.map((x) => [x.label, x.value, x.tone]), [
    ["Core fold intact", "(0.97)", "pass"],
    ["Local site intact", "(0.96)", "pass"],
    ["SpyTag tucked", "(17%)", "neutral"],
    ["ALFA exposed", "(61%)", "pass"],
  ]);

  const near = nearestContactInfo(149, bst2Member.contacts ?? [], new Set([180]));
  assert.deepEqual(near, { distanceAa: 5, residue: 154, label: "UniProt binding (K154)" });

  const html = renderToStaticMarkup(
    React.createElement(DesignContextCard, {
      member: bst2Member,
      topology: "I".repeat(20) + "M".repeat(20) + "O".repeat(140),
      geneContext: bst2Ctx,
    }),
  );
  assert.match(html, /Why this strategy:/);
  assert.match(html, /N-terminus is intracellular; C-terminus is GPI-anchored/);
  assert.match(html, /Proteolytic cleavage \/ shedding/);
  assert.match(html, /Furin \/ ADAM17/);
  assert.match(html, /Co-receptor \/ partner/);
  assert.match(html, /CD79A/);
  assert.match(html, /Homo-oligomer \(2-mer\)/);

  // Per-pick refold metrics and nearest-contact clearance live on each SiteCard (so Pick 1 & Pick 2 each show their own).
  const siteHtml = renderToStaticMarkup(
    React.createElement(SiteCard, {
      site: bst2Member.sites[0],
      allSites: bst2Member.sites,
      length: 180,
      model: {
        kind: "tagged",
        site_id: "l1-p0188-a3",
        refold_verdict: "pass",
        note: "folded-core lDDT 0.969; site lDDT 0.893; SpyTag003 RSA 0.543; ALFA RSA 0.571",
      },
      contacts: bst2Member.contacts ?? [],
      curatedPositions: new Set([180]),
    }),
  );
  assert.match(siteHtml, /Core fold intact \(0\.97\)/);
  assert.match(siteHtml, /Local site intact \(0\.89\)/);
  assert.match(siteHtml, /SpyTag exposed \(54%\)/);
  assert.match(siteHtml, /ALFA exposed \(57%\)/);
  assert.match(siteHtml, /Nearest contact: 5 aa/);
});

test("ExternalTagSitesTable separates agent-extracted literature sites from Tedman et al. 2026 screen controls with dev-style validation badges and inline links", () => {
  const sampleSites = [
    {
      site_id: "glp2r-tedman", gene_symbol: "GLP2R", uniprot_acc: "O95838",
      provenance: "screen_validated" as const, det_path: null, site_kind: "terminal_n" as const,
      insert_after_residue: null, residue_before: null, residue_after: "M", topology_state: "S",
      extracellular: true, compartment: "extracellular" as const, tag_type: "HA", tag_length_aa: 9,
      linker: null, evidence_type: "screen", functional_impact_measured: "Surface immunostaining PME 121.2 ± 21.4",
      confidence: "high" as const, rationale: null,
      sources: [{ doi: "10.1038/s41467-026-76564-7", url: "https://doi.org/10.1038/s41467-026-76564-7" }],
      plddt: null, conservation_rank: null, median_conservation: null,
    },
    {
      site_id: "glp2r-lit", gene_symbol: "GLP2R", uniprot_acc: "O95838",
      provenance: "literature_retrieved" as const, det_path: null, site_kind: "terminal_n" as const,
      insert_after_residue: 24, residue_before: "A", residue_after: "S", topology_state: "O",
      extracellular: true, compartment: "extracellular" as const, tag_type: "HA (YPYDVPDYA)", tag_length_aa: 9,
      linker: null, evidence_type: "published tag insertion", functional_impact_measured: "cAMP intact",
      validation_level: "surface_and_function", position_evidence: "validated",
      confidence: "high" as const, rationale: "N-terminal HA after SP cleavage retains surface expression.",
      sources: [{ pmid: "28035964", claim: "N-terminal tag preserved GLP-2 potency." }],
      plddt: null, conservation_rank: null, median_conservation: null,
    },
  ];
  const alignedHtml = renderToStaticMarkup(
    React.createElement(ExternalTagSitesTable, { sites: sampleSites, aligned: true, geneSymbol: "GLP2R" }),
  );
  assert.match(alignedHtml, /Validated tag sites \(2\)/);
  assert.match(alignedHtml, /Literature-validated \(1\)/);
  assert.match(alignedHtml, /Screen-validated — .*Tedman et al\. 2026.* \(1\)/);
  assert.match(alignedHtml, /https:\/\/doi\.org\/10\.1038\/s41467-026-76564-7/);
  assert.match(alignedHtml, /https:\/\/dev\.surfaceome\.deliverome\.org\/GLP2R/);
  assert.match(alignedHtml, /https:\/\/dev\.surfaceome\.deliverome\.org\/prompts\//);
  assert.match(alignedHtml, /Surface \+ function/);
  assert.match(alignedHtml, /Stated/);
  assert.match(alignedHtml, /Quote &amp; rationale/);
  assert.match(alignedHtml, /N-terminal tag preserved GLP-2 potency\./);
  assert.match(alignedHtml, /N-term \(after 24\)/);
  assert.match(alignedHtml, /PMID 28035964/);
  assert.doesNotMatch(alignedHtml, /not drawn on this isoform\/ortholog/);

  const unalignedHtml = renderToStaticMarkup(
    React.createElement(ExternalTagSitesTable, { sites: sampleSites, aligned: false, geneSymbol: "GLP2R" }),
  );
  assert.match(unalignedHtml, /not drawn on this isoform\/ortholog/);
});

test("SiteCard strips internal SignalP/dossier jargon, deduplicates built/Igκ/refold rows, and flattens citations", () => {
  const fcgr2cSite = site({
    site_id: "l1-p3211-nsp-47",
    status: "built",
    leader: "igk",
    insert_after_residue: 47,
    residue_before: "P",
    residue_after: "P",
    decided_by: "withheld: internal",
    implemented_by: "withheld: internal",
    reason: "round-2 SignalP (no_row_igk): tagged form keeps the cleavage",
    rejected_alternative: "no N-terminal arm",
    decision: "igk_swap",
    status_detail: "Igκ swap; refold verdict pass",
    source: { pr: null, pr_state: null, commit: "withheld", path: "withheld" },
    rationale: {
      cleavage_site: "20",
      evidence: "interval from the fallback span (no disorder track)",
      igk_replaces_residues: "1-42",
      inside_predicted_fold: "0",
      refold_verdict: "pass",
      tagged_cleavage_probability: 0.9819,
      agent_dossier_review: {
        review_stage: "web-verified agent dossier review (2026-12-08)",
        verdict: "makes_sense",
        summary: "Tag sits in the flexible Pro-rich linker after P47.",
        web_sources: "PMID:22198951 — FCGR2C-ORF NK surface expression",
      },
    },
  });
  const html = renderToStaticMarkup(
    React.createElement(SiteCard, {
      site: fcgr2cSite,
      length: 323,
      model: {
        kind: "tagged",
        site_id: "l1-p3211-nsp-47",
        note: "folded-core lDDT 1.00, SpyTag003 RSA 0.77, ALFA RSA 0.56",
        refold_verdict: "pass",
      },
    }),
  );
  const visibleText = html.replace(/<[^>]+>/g, " ");
  // No internal jargon or redundant badges/labels in visible copy.
  assert.doesNotMatch(visibleText, /no_row_igk|fallback span|no disorder track|dossier/i);
  assert.doesNotMatch(visibleText, /no N-terminal arm/);
  assert.doesNotMatch(html, />built</);
  const headHtml = html.slice(0, html.indexOf("<dl"));
  assert.doesNotMatch(headHtml, /medium confidence|low confidence/);
  assert.doesNotMatch(visibleText, /Igκ swap/);
  assert.doesNotMatch(visibleText, /refold verdict pass/);
  // Clean plain-English presentation.
  assert.match(html, /LLM check/);
  assert.match(html, /Tag sits in the flexible Pro-rich linker after P47\./);
  assert.doesNotMatch(html, /Igκ leader replaces native signal peptide/);
  assert.match(html, /Igκ replaces residues/);
  assert.match(html, /residues 1–42/);
  assert.match(html, /inside folded domain<\/dt><dd>no<\/dd>/);
  assert.match(html, /residue 20/);
  assert.match(html, /mature N-terminal span/);
  assert.match(html, /href="https:\/\/pubmed\.ncbi\.nlm\.nih\.gov\/22198951\/"/);
});

test("renderableExternalTagSites includes literature_enriched, skips unpinned internal rows, and deduplicates overlapping ortholog pins", async () => {
  const { renderableExternalTagSites, isL1LiteratureTagProvenance } = await import("../lib/l1-design");
  assert.equal(isL1LiteratureTagProvenance("literature_retrieved"), true);
  assert.equal(isL1LiteratureTagProvenance("literature_enriched"), true);
  assert.equal(isL1LiteratureTagProvenance("deterministic_computed"), false);

  const got = renderableExternalTagSites(
    [
      // Pinned literature_enriched internal site (human)
      {
        site_id: "slc2a1-55-h",
        provenance: "literature_enriched",
        site_kind: "internal",
        insert_after_residue: 55,
        extracellular: true,
        tag_type: "2xFLAG",
      },
      // Duplicate ortholog row at the same residue (e.g., cyno SLC2A1 @55) -> deduplicated
      {
        site_id: "slc2a1-55-c",
        provenance: "literature_enriched",
        site_kind: "internal",
        insert_after_residue: 55,
        extracellular: true,
        tag_type: "FLAG",
      },
      // Unpinned internal literature note (even if extracellular=true) -> must NOT draw at residue 1
      {
        site_id: "slc2a1-unpinned",
        provenance: "literature_enriched",
        site_kind: "internal",
        insert_after_residue: null,
        extracellular: true,
        tag_type: "HA",
      },
      // Distinct validated internal site
      {
        site_id: "slc2a1-56",
        provenance: "literature_enriched",
        site_kind: "internal",
        insert_after_residue: 56,
        extracellular: true,
        tag_type: "myc",
      },
      // Terminal N with null residue still anchors cleanly at residue 1
      {
        site_id: "gpcr-nterm",
        provenance: "screen_validated",
        site_kind: "terminal_n",
        insert_after_residue: null,
        extracellular: true,
        tag_type: "HA",
      },
    ],
    492,
  );
  assert.deepEqual(
    got.map((x) => [x.siteId, x.residue, x.isTedman]),
    [
      ["slc2a1-55-h", 55, false],
      ["slc2a1-56", 56, false],
      ["gpcr-nterm", 1, true],
    ],
  );
});

test("SiteCard shows site_pct_of_published_sites as an ordinal percentile and hides duplicate raw absolute_score", () => {
  const html = renderToStaticMarkup(
    React.createElement(SiteCard, {
      site: site({
        rationale: {
          absolute_score: 0.7633,
          site_pct_of_published_sites: 0.8693,
          best_region_pct_of_published_regions: 0.6434,
          rank_score: 0.8296,
        },
      }),
      length: 757,
    }),
  );
  assert.match(html, /site score vs\. published sites/);
  assert.match(html, /87th percentile \(score 0\.763\)/);
  assert.match(html, /loop score vs\. published loops/);
  assert.match(html, /64th percentile/);
  assert.match(html, /within-protein rank score/);
  assert.doesNotMatch(html, /composite site score/);
});

test("homomer PDB sequence alignment maps N/C-trimmed and internally trimmed chains onto canonical residues", async () => {
  const { alignChainToReference, extractChainSequence, extractPdbChains } = await import("../lib/l1-design");
  const refSeq = "MAAAAGKIVINVGGVRHETYRSTLRTLPGTKKKKWWWWYYYYFFFFGGGG";
  // Simulate Schweke N/C-trimmed tetramer starting at canonical residue 6 (1-based).
  const trimmed = refSeq.slice(5, 30);
  const aa1to3: Record<string, string> = {
    M: "MET", A: "ALA", G: "GLY", K: "LYS", I: "ILE", V: "VAL", N: "ASN",
    R: "ARG", H: "HIS", E: "GLU", T: "THR", Y: "TYR", S: "SER", L: "LEU",
    P: "PRO", W: "TRP", F: "PHE",
  };
  const mkLines = (chain: string, seq: string) =>
    [...seq]
      .map((aa, idx) => {
        const resn = aa1to3[aa] ?? "ALA";
        const resi = String(idx + 1).padStart(4, " ");
        return `ATOM  ${String(idx + 1).padStart(5, " ")}  CA  ${resn} ${chain}${resi}       0.000   0.000   0.000  1.00 90.00           C`;
      })
      .join("\n");
  const pdb = `${mkLines("A", trimmed)}\n${mkLines("B", trimmed)}\n${mkLines("C", trimmed)}\n${mkLines("D", trimmed)}`;
  assert.deepEqual(extractPdbChains(pdb), ["A", "B", "C", "D"]);
  const chA = extractChainSequence(pdb, "A");
  assert.equal(chA.seq, trimmed);
  const aligned = alignChainToReference(chA, refSeq);
  assert.deepEqual(aligned.refRange, [6, 30]);
  assert.equal(aligned.pdbToRef.get(1), 6);
  assert.equal(aligned.refToPdb.get(20), 15);

  // Internal disordered-loop trim (two disjoint chunks joined into PDB 1..22):
  const internalTrim = refSeq.slice(5, 17) + refSeq.slice(28, 40);
  const chInt = { chainId: "A", resis: [...internalTrim].map((_, i) => i + 1), seq: internalTrim };
  const alignedInt = alignChainToReference(chInt, refSeq);
  assert.equal(alignedInt.pdbToRef.get(1), 6);
  assert.equal(alignedInt.pdbToRef.get(12), 17);
  assert.equal(alignedInt.pdbToRef.get(13), 29);
  assert.equal(alignedInt.refToPdb.get(29), 13);

  // Unrelated sequence fails closed (empty maps).
  const bad = alignChainToReference({ chainId: "A", resis: [1, 2, 3, 4, 5, 6, 7, 8, 9, 10], seq: "CCCCCCCCCC" }, refSeq);
  assert.equal(bad.refRange, null);
  assert.equal(bad.pdbToRef.size, 0);
});

test("StructurePane renders optional Homomer tab and refold metrics explainer InfoTip", async () => {
  const { StructurePane } = await import("../components/L1Review/StructurePane");
  const { insertFlags } = await import("../components/L1Review/L1TopologyStrip");
  const s = site({ site_id: "l1-p0997-a6", insert_after_residue: 326 });
  const taggedModel = {
    structure_id: "l1-p0997-tagged-1",
    kind: "tagged" as const,
    site_id: "l1-p0997-a6",
    source: "colabfold_tagged",
    release: "2026-11-12",
    r2_key: "library-colabfold-tagged/2026-11-12/v8.3d89910843baffd6.pdb",
    model_url: null,
    proteoform_match: "tagged_construct",
    residue_offset: 0,
    is_chosen: true,
    mean_plddt: 59.6,
    cassette_first_model_residue: 327,
    cassette_last_model_residue: 377,
    refold_verdict: "pass",
    note: "rung loop; insert after 326; folded-core lDDT 0.969; folded-core TM 0.944; site lDDT 0.893; SpyTag003 RSA 0.543; ALFA RSA 0.571",
  };
  const homomer = {
    uniprot_acc: "Q14003",
    pdb_url: "https://pub-94415fd52d394bc18219b3957a97b823.r2.dev/schweke/Q14003_V1_3_c4.pdb",
    af_model_num: 3,
    ecd_only: false,
    stoichiometry: 4,
  };
  const baseProps = {
    member: member({ design_id: "l1-p0997", gene_symbol: "KCNC3", sites: [s], structures: [taggedModel] }),
    sites: [s],
    models: [taggedModel],
    model: taggedModel,
    setModelId: () => {},
    tabRefs: { current: [] },
    onTabKey: () => {},
    url: null,
    span: null,
    marks: [],
    cassette: null,
    segments: null,
    pick: () => {},
    toModel: () => null,
    focusSite: null,
    setFocusSite: () => {},
    resetSeq: 0,
    topology: "",
    modelMap: null,
    pickLeader: null,
    canOverlay: false,
    showOverlay: false,
    setShowOverlay: () => {},
    nativeUrl: null,
    overlayPairs: null,
    showAlts: true,
    setShowAlts: () => {},
    showExternalTags: true,
    setShowExternalTags: () => {},
    renderableExternal: [],
    showContacts: true,
    setShowContacts: () => {},
    showHidden: false,
    setShowHidden: () => {},
    flags: insertFlags([s], 757),
    curatedAligned: false,
    curatedGene: null,
    suggested: null,
    clearSuggested: () => {},
    homomer,
    homomerActive: false,
    homomerMarksAligned: true,
    canonicalSequence: null,
  };

  const taggedHtml = renderToStaticMarkup(React.createElement(StructurePane, baseProps));
  assert.match(taggedHtml, /Homomer \(4-mer\)/);
  assert.match(taggedHtml, /Tagged ColabFold refold/);
  assert.match(taggedHtml, /About refold metrics/);
  // Numbered tabs use the colored <kbd> badge alone — no duplicate colored swatch dot right beside it.
  assert.doesNotMatch(taggedHtml, /<\/kbd><span class="[^"]*swatch/);
  // "your suggestion" stays hidden in the legend until the reviewer suggests a residue.
  assert.doesNotMatch(taggedHtml, /your suggestion/);
  const suggestedHtml = renderToStaticMarkup(
    React.createElement(StructurePane, { ...baseProps, suggested: 340 }),
  );
  assert.match(suggestedHtml, /your suggestion \(after 340\)/);

  const homomerHtml = renderToStaticMarkup(
    React.createElement(StructurePane, { ...baseProps, model: undefined, homomerActive: true }),
  );
  assert.match(homomerHtml, /Predicted homo-4-mer/);
  assert.match(homomerHtml, /Schweke et al\. 2024/);
  assert.match(homomerHtml, /Chain A shaded by topology with proposed tag sites/);
});

test("memberUrlParam uses uppercase gene symbols for reference/single members and resolveMemberParam stays backward-compatible", async () => {
  const { memberPickCount, memberUrlParam, resolveMemberParam } = await import("../components/L1Review/L1Review");
  const refMember: L1IndexMember = {
    ...m("l1-p0997", "KCNC3", "internal", "ion channel", ["built"]),
    design_id: "l1-p0997",
    candidate_set: "library_reference",
    primary_site_signature: "l1-p0997-a6:326::tag|l1-p0997-a7:403::tag",
  };
  const isoMember: L1IndexMember = {
    ...m("l1-p9999", "KCNC3", "internal", "ion channel", ["built"]),
    design_id: "l1-p9999",
    candidate_set: "human_isoform",
    primary_site_signature: "l1-p9999-a1:300::tag",
  };
  const mouseMember: L1IndexMember = {
    ...m("l1-p9998", "KCNC3", "internal", "ion channel", ["built"]),
    design_id: "l1-p9998",
    species: "mouse",
    candidate_set: "ortholog",
    primary_site_signature: "l1-p9998-a1:300::tag",
  };
  const soleIso: L1IndexMember = {
    ...m("l1-p3359", "FCGR2C", "N after SP", "single-pass type I", ["built"]),
    design_id: "l1-p3359",
    candidate_set: "human_isoform",
    primary_site_signature: "l1-p3359-nsp-47:47:igk:tag",
  };
  const all = [refMember, isoMember, mouseMember, soleIso];

  assert.equal(memberPickCount(refMember), 2);
  assert.equal(memberPickCount(soleIso), 1);
  assert.equal(memberUrlParam(refMember, all), "KCNC3");
  assert.equal(memberUrlParam(isoMember, all), "KCNC3-iso");
  assert.equal(memberUrlParam(mouseMember, all), "KCNC3-mouse");
  assert.equal(memberUrlParam(soleIso, all), "FCGR2C");

  // Clean gene-prefixed slugs, -ortho alias, and legacy design_id URLs all resolve cleanly.
  assert.equal(resolveMemberParam("KCNC3", all)?.design_id, "l1-p0997");
  assert.equal(resolveMemberParam("kcnc3", all)?.design_id, "l1-p0997");
  assert.equal(resolveMemberParam("KCNC3-iso", all)?.design_id, "l1-p9999");
  assert.equal(resolveMemberParam("KCNC3-mouse", all)?.design_id, "l1-p9998");
  assert.equal(resolveMemberParam("KCNC3-ortho", all)?.design_id, "l1-p9998");
  assert.equal(resolveMemberParam("l1-p0997", all)?.design_id, "l1-p0997");
  assert.equal(resolveMemberParam("l1-p9999", all)?.design_id, "l1-p9999");
  assert.equal(resolveMemberParam("FCGR2C", all)?.design_id, "l1-p3359");
});

test("explainRungContext explains why long-C-tail internal multipass proteins like KCNC3 have no snorkel backup", async () => {
  const { explainRungContext } = await import("../lib/l1-design");
  const kcnc3 = member({
    rung: "internal",
    sites: [site({ site_id: "l1-p0997-a6", is_primary: true, insert_after_residue: 326 })],
  });
  // 200-aa intracellular N-tail, TM + loops, 220-aa intracellular C-tail past last TM
  const topo = "I".repeat(200) + "M".repeat(20) + "O".repeat(40) + "M".repeat(20) + "I".repeat(220);
  const text = explainRungContext(kcnc3, topo, null);
  assert.match(text ?? "", /No C-terminal snorkel backup: the cytoplasmic C-tail extends 220 aa past the last TM helix/);
});

test("SiteCard surfaces score percentiles outside <details> and omits redundant ranker source label", () => {
  const html = renderToStaticMarkup(
    React.createElement(SiteCard, {
      site: site({
        site_source: "ranker",
        rationale: {
          absolute_score: 0.7633,
          site_pct_of_published_sites: 0.8693,
          best_region_pct_of_published_regions: 0.6434,
        },
      }),
      length: 757,
    }),
  );
  const detailsIdx = html.indexOf("<details");
  assert.ok(detailsIdx > 0);
  const aboveDetails = html.slice(0, detailsIdx);
  assert.match(aboveDetails, /Site: 87th pct of published/);
  assert.match(aboveDetails, /aria-label="About Site percentile"/);
  assert.match(aboveDetails, /Hard vetoes are not baked into this score/);
  assert.match(aboveDetails, /Loop: 64th pct/);
  assert.match(aboveDetails, /aria-label="About Loop percentile"/);
  assert.doesNotMatch(aboveDetails, /tag-site ranker|rung builder/);
});

test("MemberSidebar omits redundant built pill while keeping pending and no-pick labels", async () => {
  const { MemberSidebar } = await import("../components/L1Review/MemberSidebar");
  const ref = { current: null };
  const html = renderToStaticMarkup(
    React.createElement(MemberSidebar, {
      searchRef: ref,
      listRef: ref,
      activeRowRef: ref,
      filters: { q: "", rung: "", membraneClass: "", spType: "", spConcern: "", uniprot: "", snorkel: "", reviewed: "", status: "" },
      update: () => {},
      onSelect: () => {},
      go: () => {},
      goTo: () => {},
      pos: 0,
      visible: index,
      groups: index.map((row) => ({ gene_symbol: row.gene_symbol, members: [row] })),
      current: index[0],
      synonyms: null,
      verdicts: new Map(),
      currentLoadVersion: "l1d-1",
      letterMsg: "",
      keyHelpOpen: false,
      setKeyHelpOpen: () => {},
    }),
  );
  assert.doesNotMatch(html, />built</);
  assert.match(html, />pending</);
  assert.match(html, />no pick</);
});

test("DetailHeader hides Previous/Next arrows when only one member is in the filter", async () => {
  const { DetailHeader } = await import("../components/L1Review/DetailHeader");
  const singleHtml = renderToStaticMarkup(
    React.createElement(DetailHeader, {
      current: index[0],
      siblings: [index[0]],
      topoFor: () => null,
      pos: 0,
      visibleLength: 1,
      go: () => {},
      onSelect: () => {},
    }),
  );
  assert.doesNotMatch(singleHtml, /Previous member/);
  assert.doesNotMatch(singleHtml, /Next member/);
  assert.doesNotMatch(singleHtml, /Copy link/);
  assert.doesNotMatch(singleHtml, /1 of 1 in this view/);
  assert.doesNotMatch(singleHtml, /library reference/);
  assert.doesNotMatch(singleHtml, /1 construct/);

  const multiHtml = renderToStaticMarkup(
    React.createElement(DetailHeader, {
      current: index[0],
      siblings: [index[0]],
      topoFor: () => null,
      pos: 0,
      visibleLength: 3,
      go: () => {},
      onSelect: () => {},
    }),
  );
  assert.match(multiHtml, /Previous member/);
  assert.match(multiHtml, /Next member/);
});

test("buildReviewUrl and memberFromPathname use clean /v1-review/GENE paths without ?m=", async () => {
  const { buildReviewUrl, memberFromPathname } = await import("../components/L1Review/helpers");
  assert.equal(
    buildReviewUrl({ m: "FCGR2C", rung: "", cls: "", status: "", q: "", sp: "", spConcern: "", diff: "", snorkel: "", rev: "" }),
    "/v1-review/FCGR2C",
  );
  assert.equal(
    buildReviewUrl({ m: "KCNC3", rung: "internal", cls: "", status: "", q: "", sp: "", spConcern: "", diff: "", snorkel: "", rev: "" }),
    "/v1-review/KCNC3?rung=internal",
  );
  assert.equal(
    buildReviewUrl({ m: "", rung: "", cls: "", status: "", q: "", sp: "", spConcern: "", diff: "", snorkel: "", rev: "" }),
    "/v1-review/",
  );
  assert.equal(memberFromPathname("/v1-review/FCGR2C"), "FCGR2C");
  assert.equal(memberFromPathname("/v1-review/FCGR2C/"), "FCGR2C");
  assert.equal(memberFromPathname("/v1-review/"), "");
});

test("formatFasta wraps amino-acid sequences cleanly at 60 residues per line and highlights tag cassette spans", async () => {
  const { formatFasta, highlightFastaLines, detectTagCassetteSpan } = await import("../components/L1Review/helpers");
  const seq = "M".repeat(65);
  assert.equal(formatFasta("FCGR2C|tagged|65aa", seq), `>FCGR2C|tagged|65aa\n${"M".repeat(60)}\nMMMMM`);

  const tagged = "METDTLLLWVLLLWVPGSTG" + "GGGGSRGVPHIVMVDAYKRYKGGGGSGGGGSPSRLEEELRRRLTEPGGGGS" + "PQGATVSLWETVQKWREY";
  assert.deepEqual(detectTagCassetteSpan(tagged), [21, 71]);
  const lines = highlightFastaLines(tagged, { cassette: [21, 71], nonNative: [[1, 20]], width: 60 });
  assert.equal(lines.length, 2);
  assert.equal(lines[0].map((s) => s.text).join("") + lines[1].map((s) => s.text).join(""), tagged);
  assert.equal(lines[0][0].kind, "nonNative");
  assert.equal(lines[0][0].text.length, 20);
  assert.equal(lines[0][1].kind, "cassette");
  assert.equal(lines[0][1].text.length, 40);
  assert.equal(lines[1][0].kind, "cassette");
  assert.equal(lines[1][0].text.length, 11);
  assert.equal(lines[1][1].kind, "native");
});

test("SiteCard shows LLM check InfoTip and confidence next to clean/flagged verdict, and filterIndex folds updated into clean", () => {
  const html = renderToStaticMarkup(
    React.createElement(SiteCard, {
      site: site({
        rationale: {
          agent_dossier_review: {
            review_stage: "web-verified agent review (2026-12-07)",
            verdict: "updated",
            confidence: "high",
            summary: "Relocated after review to clear a glycan sequon.",
          },
        },
      }),
      length: 400,
    }),
  );
  assert.match(html, /About LLM check/);
  assert.match(html, />clean</);
  assert.match(html, /high confidence/);

  const flaggedHtml = renderToStaticMarkup(
    React.createElement(SiteCard, {
      site: site({
        rationale: {
          agent_dossier_review: {
            review_stage: "web-verified agent review (2026-12-07)",
            verdict: "concern",
            confidence: "high",
            summary: "Tight loop near binding interface.",
          },
        },
      }),
      length: 400,
    }),
  );
  assert.match(flaggedHtml, />flagged</);

  const idxMembers = [
    { ...member({ member_id: "m1", gene_symbol: "AAA" }), pick_status: ["built" as const], assessment: "concern" as const, assessment_confidence: "high" as const },
    { ...member({ member_id: "m2", gene_symbol: "BBB" }), pick_status: ["built" as const], assessment: "concern" as const, assessment_confidence: "medium" as const },
    { ...member({ member_id: "m3", gene_symbol: "CCC" }), pick_status: ["built" as const], assessment: "updated" as const, assessment_confidence: "high" as const },
    { ...member({ member_id: "m4", gene_symbol: "DDD" }), pick_status: ["built" as const], assessment: "verified" as const, assessment_confidence: "high" as const },
  ];
  assert.deepEqual(filterIndex(idxMembers, { assessment: "concern" }).map((m) => m.gene_symbol), ["AAA", "BBB"]);
  assert.deepEqual(filterIndex(idxMembers, { assessment: "concern_high" }).map((m) => m.gene_symbol), ["AAA"]);
  assert.deepEqual(filterIndex(idxMembers, { assessment: "clean" }).map((m) => m.gene_symbol), ["CCC", "DDD"]);
  assert.deepEqual(filterIndex(idxMembers, { assessment: "updated" }).map((m) => m.gene_symbol), ["CCC"]);
  assert.deepEqual(filterIndex(idxMembers, { assessment: "verified" }).map((m) => m.gene_symbol), ["DDD"]);
});

test("flexible-tag ColabFold flags render as calm neutral notes while real core shifts keep amber warnings", async () => {
  const { parseRefoldMetrics, classifyRefoldFlag } = await import("../lib/l1-design");
  const { RefoldFlagBanner } = await import("../components/L1Review/SiteCards");
  const { formatStatusDetailChips, formatSiteReason } = await import("../components/L1Review/helpers");

  // AGTR1: disordered GPCR N-tail site lDDT 0.183 with intact core (0.865) and exposed epitopes.
  const agtr1Note = "rung multipass; insert after 0; folded-core lDDT 0.865; folded-core TM 0.93; site lDDT 0.183; SpyTag003 RSA 0.313; ALFA RSA 0.764; lDDT within 15 of the site 0.183 < 0.7";
  const agtr1Metrics = parseRefoldMetrics(agtr1Note);
  assert.equal(agtr1Metrics.find((m) => m.label === "N-tail flexible")?.tone, "neutral");
  assert.equal(classifyRefoldFlag({ kind: "tagged", refold_verdict: "fail", note: agtr1Note }).kind, "flexible_tag_note");

  // AVPR1A: GPCR SpyTag tucked in peptide cleft while core intact (0.983) and ALFA exposed (65%).
  const avpr1aNote = "rung multipass; insert after 0; folded-core lDDT 0.983; folded-core TM 0.994; SpyTag003 RSA 0.131; ALFA RSA 0.653; SpyTag003 buried (RSA 0.131)";
  const avpr1aMetrics = parseRefoldMetrics(avpr1aNote);
  assert.equal(avpr1aMetrics.find((m) => m.label === "SpyTag tucked")?.tone, "neutral");
  const avpr1aHtml = renderToStaticMarkup(
    React.createElement(RefoldFlagBanner, {
      model: { kind: "tagged", refold_verdict: "fail", note: avpr1aNote },
      site: { status: "built", rung: "N at residue 1, multipass", status_detail: "decided; GPCR=1" },
    }),
  );
  assert.match(avpr1aHtml, /Refold note \(flexible tag\):/);
  assert.doesNotMatch(avpr1aHtml, /rung multipass/);

  // ACHE: intact core (1.0), exposed SpyTag/ALFA, only epitope-packing note; strips redundant detail chip & humanizes reason.
  const acheNote = "rung nterm; insert after 32; folded-core lDDT 1.0; folded-core TM 1.0; site lDDT 1.0; SpyTag003 RSA 0.631; ALFA RSA 0.347; 8 epitope residues confidently packed on the native domain";
  assert.equal(classifyRefoldFlag({ kind: "tagged", refold_verdict: "fail", note: acheNote }).kind, "flexible_tag_note");
  assert.deepEqual(
    formatStatusDetailChips("native_site; refold verdict fail: 8 epitope residues confidently packed on the native domain", { hasRefoldMetrics: true, hasDecision: true }),
    [],
  );
  assert.match(
    formatSiteReason("refold failed at every SignalP-passing form; built and flagged under the multipass rung's design rule") ?? "",
    /static ColabFold flexible-tag note/,
  );

  // EMP1: real native-region core lDDT shift (< 0.85) keeps amber warning with clean plain-English summary.
  const emp1Note = "rung loop; insert after 123; folded-core lDDT 0.76; folded-core TM 0.84; site lDDT 0.716; SpyTag003 RSA 0.586; ALFA RSA 0.596; native-region lDDT 0.717 < 0.85";
  const emp1Html = renderToStaticMarkup(
    React.createElement(RefoldFlagBanner, {
      model: { kind: "tagged", refold_verdict: "fail", note: emp1Note },
      site: { status: "built", rung: "internal", status_detail: "internal_loop" },
    }),
  );
  assert.match(emp1Html, /Automated refold screen flagged \(kept as built\):/);
  assert.match(emp1Html, /Native core fold shifted \(lDDT 0\.76 &lt; 0\.85\)/);
  assert.doesNotMatch(emp1Html, /rung loop/);
});

test("giant_truncation members show distinct truncation names in tabs, header, chips, and search", async () => {
  const { DetailHeader } = await import("../components/L1Review/DetailHeader");
  const { memberChipText } = await import("../components/L1Review/helpers");
  const { l1MemberRoleLabel } = await import("../lib/l1-design");

  const lrp1Dii: L1IndexMember = {
    member_id: "l1-p3393",
    design_id: "l1-p3393",
    gene_symbol: "LRP1",
    species: "human",
    candidate_set: "giant_truncation",
    variant_label: "mLRP2 (Cluster II)",
    rung: "N after SP",
    membrane_class: "single-pass type I",
    n_tm: 1,
    ordered_length_aa: 1122,
    sequence_sha256: null,
    pick_status: ["built"],
  };
  const lrp1Civ: L1IndexMember = {
    ...lrp1Dii,
    member_id: "l1-p3398",
    design_id: "l1-p3398",
    variant_label: "mLRP4 (Cluster IV)",
    ordered_length_aa: 1275,
  };
  const stab1Nterm: L1IndexMember = {
    ...lrp1Dii,
    member_id: "l1-p3392",
    design_id: "l1-p3392",
    gene_symbol: "STAB1",
    variant_label: "N-term (bexmarilimab)",
    ordered_length_aa: 1100,
  };

  assert.equal(l1MemberRoleLabel(lrp1Dii), "mLRP2 (Cluster II)");
  assert.equal(l1MemberRoleLabel(lrp1Civ), "mLRP4 (Cluster IV)");
  assert.equal(
    memberChipText(
      {
        candidate_set: "giant_truncation",
        species: "human",
        proteoform: { decision: "ectodomain truncation", target: "mLRP4 (Cluster IV)" },
      },
      null,
    ),
    "Ectodomain truncation · mLRP4 (Cluster IV)",
  );

  const headerHtml = renderToStaticMarkup(
    React.createElement(DetailHeader, {
      current: lrp1Civ,
      siblings: [lrp1Dii, lrp1Civ],
      topoFor: () => null,
      pos: 0,
      visibleLength: 2,
      go: () => {},
      onSelect: () => {},
    }),
  );
  assert.match(headerHtml, /mLRP4 \(Cluster IV\)/);
  assert.match(headerHtml, /mLRP2 \(Cluster II\)/);
  assert.match(headerHtml, /Ectodomain truncation/);
  assert.doesNotMatch(headerHtml, /designed ORF \(no UniProt entry\)/);

  const pool = [lrp1Dii, lrp1Civ, stab1Nterm];
  assert.deepEqual(filterIndex(pool, { query: "mLRP4" }).map((x) => x.design_id), ["l1-p3398"]);
  assert.deepEqual(filterIndex(pool, { query: "bexmarilimab" }).map((x) => x.design_id), ["l1-p3392"]);
});

test("formatReviewTimestamp converts UTC timestamps to the requested timezone and includes tz label", () => {
  const isoFormatted = formatReviewTimestamp("2026-12-10T23:38:00.215Z", "America/New_York");
  assert.match(isoFormatted, /Dec 10, 2026/);
  assert.match(isoFormatted, /6:38\s*PM/);
  assert.match(isoFormatted, /EST|GMT-5/);

  const sqliteFormatted = formatReviewTimestamp("2026-12-11 00:48:24", "America/New_York");
  assert.match(sqliteFormatted, /Dec 10, 2026/);
  assert.match(sqliteFormatted, /7:48\s*PM/);

  assert.equal(formatReviewTimestamp("not-a-date"), "not-a-date");
  assert.equal(formatReviewTimestamp(""), "");
});
