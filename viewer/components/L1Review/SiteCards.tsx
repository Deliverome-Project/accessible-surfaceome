"use client";

import {
  SOURCE_LABEL,
  STATUS_HELP,
  STATUS_LABEL,
  explainDecision,
  l1SiteLabel,
  siteDisplayArm,
  type L1Site,
  type L1SpMetrics,
  type L1Structure,
} from "../../lib/l1-design";
import { InfoTip } from "../InfoTip/InfoTip";
import {
  fmt,
  formatStatusDetailChips,
  isRedacted,
  siteColor,
  type L1IndexState,
} from "./helpers";
import styles from "./L1Review.module.css";

export function StatusPill({ status }: { status: L1Site["status"] }) {
  return (
    <span className={`${styles.pill} ${styles[`s_${status}`]}`} title={STATUS_HELP[status]}>
      {STATUS_LABEL[status]}
    </span>
  );
}

const INTERNAL_RATIONALE_KEYS = new Set([
  "arm_id",
  "arm_role",
  "construct_key",
  "order_verdict",
  "decided_on",
  "mature_sha256",
  "snorkel_candidate",
  "segment_index",
  "segment_rank",
]);

const RATIONALE_LABELS: Record<string, string> = {
  site_pct_of_published_sites: "site score vs. published sites",
  rank_score: "within-protein rank score",
  absolute_score: "composite site score",
  best_region_pct_of_published_regions: "loop score vs. published loops",
  refold_verdict: "ColabFold refold",
  this_region_length: "loop length",
  cleavage_site: "SignalP cleavage site",
  tagged_cleavage_probability: "tagged SP cleavage prob.",
  inside_predicted_fold: "inside predicted fold",
  loop_evidence: "loop geometry",
  best_residue: "top-scoring residue",
  membrane_side_eligible: "extracellular eligible residues",
  buried_fraction: "buried fraction",
  hard_negative_fraction: "hard-negative fraction",
  segment_score: "loop score",
};

function ordinalPct(frac: number): string {
  const n = Math.max(0, Math.min(100, Math.round(frac * 100)));
  const mod100 = n % 100;
  const suffix =
    mod100 >= 11 && mod100 <= 13
      ? "th"
      : n % 10 === 1
        ? "st"
        : n % 10 === 2
          ? "nd"
          : n % 10 === 3
            ? "rd"
            : "th";
  return `${n}${suffix} percentile`;
}

interface ParsedCitation {
  href: string | null;
  label: string;
  note: string | null;
}

function parseWebSourceItem(raw: string): ParsedCitation {
  const s = raw.trim();
  const sepMatch = /\s+[—–-]\s+/.exec(s);
  const head = sepMatch ? s.slice(0, sepMatch.index).trim() : s;
  const note = sepMatch ? s.slice(sepMatch.index + sepMatch[0].length).trim() : null;

  const urlMatch = /(https?:\/\/(?:\([^\s()]*\)|[^\s()])+)/i.exec(head);
  if (urlMatch) {
    const href = urlMatch[1].replace(/[.,;]+$/, "");
    let label = href;
    try {
      const u = new URL(href);
      label = u.hostname.replace(/^www\./, "");
    } catch {
      /* keep raw href */
    }
    const pmidInHead = /\bPMID[:\s]*(\d{5,9})\b/i.exec(head);
    const pdbInHead = /\bPDB\s+([0-9A-Za-z]{4})\b/.exec(head);
    if (pmidInHead) label = `PMID ${pmidInHead[1]}`;
    else if (pdbInHead) label = `${label} (PDB ${pdbInHead[1]})`;
    return { href, label, note };
  }
  const pmidMatch = /\bPMID[:\s]*(\d{5,9})\b/i.exec(head);
  if (pmidMatch) {
    return {
      href: `https://pubmed.ncbi.nlm.nih.gov/${pmidMatch[1]}/`,
      label: head,
      note,
    };
  }
  const doiMatch = /\bdoi:\s*(10\.\S+)/i.exec(head);
  if (doiMatch) {
    const doi = doiMatch[1].replace(/[.,;)]+$/, "");
    return { href: `https://doi.org/${doi}`, label: `doi:${doi}`, note };
  }
  const uniprotMatch = /\bUniProt[:\s]+([A-Z0-9]{6,10})\b/i.exec(head);
  if (uniprotMatch) {
    return {
      href: `https://www.uniprot.org/uniprotkb/${uniprotMatch[1]}/entry`,
      label: head,
      note,
    };
  }
  return { href: null, label: head, note };
}

function formatRationaleValue(key: string, v: unknown, parent?: Record<string, unknown>): string {
  if (key === "site_pct_of_published_sites" && typeof v === "number" && Number.isFinite(v)) {
    const raw = parent?.absolute_score;
    const suffix = typeof raw === "number" && Number.isFinite(raw) ? ` (score ${raw.toFixed(3)})` : "";
    return `${ordinalPct(v)}${suffix}`;
  }
  if (key === "best_region_pct_of_published_regions" && typeof v === "number" && Number.isFinite(v)) {
    return ordinalPct(v);
  }
  if (key === "this_region_length" && (typeof v === "number" || typeof v === "string")) {
    return `${v} aa`;
  }
  return fmt(v);
}

function LoopEvidenceList({ value }: { value: Record<string, unknown> }) {
  const start = value.start;
  const end = value.end;
  const entries = Object.entries(value).filter(
    ([k]) => !INTERNAL_RATIONALE_KEYS.has(k) && k !== "start" && k !== "end",
  );
  return (
    <dl className={styles.kv}>
      {start != null && end != null ? (
        <div>
          <dt>loop span</dt>
          <dd>residues {String(start)}–{String(end)}</dd>
        </div>
      ) : null}
      {entries.map(([k, v]) => (
        <div key={k}>
          <dt>{RATIONALE_LABELS[k] ?? k.replace(/_/g, " ")}</dt>
          <dd>{fmt(v)}</dd>
        </div>
      ))}
    </dl>
  );
}

function DossierDetails({
  adr,
  summarySurfaced,
}: {
  adr: Record<string, unknown>;
  summarySurfaced: boolean;
}) {
  const summary = typeof adr.summary === "string" ? adr.summary.trim() : "";
  const published = typeof adr.published_tag_sites === "string" ? adr.published_tag_sites.trim() : "";
  const resolution = typeof adr.resolution === "string" ? adr.resolution.trim() : "";
  const webRaw = typeof adr.web_sources === "string" ? adr.web_sources.trim() : "";
  const citations = webRaw
    ? webRaw.split("|").map((x) => x.trim()).filter(Boolean).map(parseWebSourceItem)
    : [];
  const showSummary = !!summary && !summarySurfaced;
  const showResolution = !!resolution && resolution !== "verified";
  if (!showSummary && !published && !citations.length && !showResolution) return null;
  return (
    <div className={styles.kvNested}>
      <dt>dossier details</dt>
      <dd>
        <dl className={styles.kv}>
          {showSummary ? (
            <div>
              <dt>summary</dt>
              <dd>{summary}</dd>
            </div>
          ) : null}
          {showResolution ? (
            <div>
              <dt>resolution</dt>
              <dd>{resolution}</dd>
            </div>
          ) : null}
          {published ? (
            <div>
              <dt>published precedent</dt>
              <dd>{published}</dd>
            </div>
          ) : null}
          {citations.length ? (
            <div>
              <dt>citations</dt>
              <dd>
                <ul className={styles.citationList}>
                  {citations.map((c, idx) => (
                    <li key={idx}>
                      {c.href ? (
                        <a href={c.href} target="_blank" rel="noopener noreferrer">
                          {c.label}
                        </a>
                      ) : (
                        c.label
                      )}
                      {c.note ? ` — ${c.note}` : ""}
                    </li>
                  ))}
                </ul>
              </dd>
            </div>
          ) : null}
        </dl>
      </dd>
    </div>
  );
}

function Rationale({
  value,
  dossierSurfaced = false,
}: {
  value: Record<string, unknown>;
  dossierSurfaced?: boolean;
}) {
  const hasSitePct =
    typeof value.site_pct_of_published_sites === "number" &&
    Number.isFinite(value.site_pct_of_published_sites);
  const rawEntries = Object.entries(value).filter(
    ([k]) => !INTERNAL_RATIONALE_KEYS.has(k) && !(hasSitePct && k === "absolute_score"),
  );
  // Lead with the published-site percentile when available so reviewers see it first.
  const entries = hasSitePct
    ? [
        ...rawEntries.filter(([k]) => k === "site_pct_of_published_sites"),
        ...rawEntries.filter(([k]) => k !== "site_pct_of_published_sites"),
      ]
    : rawEntries;
  return (
    <dl className={styles.kv}>
      {entries.map(([k, v]) => {
        if (k === "agent_dossier_review" && v && typeof v === "object" && !Array.isArray(v)) {
          return (
            <DossierDetails
              key={k}
              adr={v as Record<string, unknown>}
              summarySurfaced={dossierSurfaced}
            />
          );
        }
        if (k === "loop_evidence" && v && typeof v === "object" && !Array.isArray(v)) {
          return (
            <div key={k} className={styles.kvNested}>
              <dt>{RATIONALE_LABELS[k] ?? "loop geometry"}</dt>
              <dd>
                <LoopEvidenceList value={v as Record<string, unknown>} />
              </dd>
            </div>
          );
        }
        if (v && typeof v === "object" && !Array.isArray(v)) {
          return (
            <div key={k} className={styles.kvNested}>
              <dt>{RATIONALE_LABELS[k] ?? k.replace(/_/g, " ")}</dt>
              <dd>
                <Rationale value={v as Record<string, unknown>} />
              </dd>
            </div>
          );
        }
        return (
          <div key={k}>
            <dt>
              {RATIONALE_LABELS[k] ?? k.replace(/_/g, " ")}
              {k === "site_pct_of_published_sites" ? (
                <>
                  {" "}
                  <InfoTip label="About published-site percentile">
                    Out-of-fold percentile of this site&rsquo;s composite score compared against 176 confirmed
                    published internal tag sites (5-fold gene-grouped cross-validation). Higher means this junction
                    scores better than a larger share of published working tag sites.
                  </InfoTip>
                </>
              ) : null}
            </dt>
            <dd>{formatRationaleValue(k, v, value)}</dd>
          </div>
        );
      })}
    </dl>
  );
}

export function WelcomeCard({
  totalMembers,
  onStart,
}: {
  totalMembers: number;
  onStart?: () => void;
}) {
  return (
    <section className={styles.welcome} aria-label="How to review">
      <h2 className={styles.welcomeTitle}>Welcome to the v1 library review</h2>
      <p className={styles.welcomeLede}>
        Each of the {totalMembers.toLocaleString()} members in the Deliverome surfaceome v1 library carries a proposed
        extracellular <strong>SpyTag003 + ALFA</strong> tag site, a folded 3D model, a topology strip, and known
        binding/contact sites.{" "}
        <a
          href="https://deliverome.org/review/v1-library/"
          target="_blank"
          rel="noopener noreferrer"
        >
          Read the full v1 library design brief &amp; open decisions ↗
        </a>
      </p>
      <ol className={styles.welcomeSteps}>
        <li>
          <strong>Pick a protein</strong> on the left — search by gene symbol, alias (e.g. <code>CD20</code>,{" "}
          <code>Nav1.7</code>), class, or rung, or expand <strong>Filters</strong> above.
        </li>
        <li>
          <strong>Check the tag site</strong> on the 3D structure and topology bar: confirm the tag stays exposed and
          clear of ligand/partner contacts or signal-peptide cleavage.
        </li>
        <li>
          <strong>Record a verdict</strong> (<code>Site looks right</code>, <code>Concern</code>, or{" "}
          <code>Suggest another site</code> by clicking any residue on the 3D structure or topology bar).
        </li>
      </ol>
      {onStart ? (
        <div className={styles.welcomeActions}>
          <button type="button" className={styles.primary} onClick={onStart}>
            Start reviewing
          </button>
          <span className={styles.help}>or press → to open the first member</span>
        </div>
      ) : null}
    </section>
  );
}

interface DossierSummary {
  summary: string;
  verdict: string | null;
  driver: string | null;
  citationCount: number;
}

/** Pull a substantive web-verified agent dossier summary so reviewers see it without opening <details>. */
function extractDossierSummary(rationale: Record<string, unknown> | null | undefined): DossierSummary | null {
  if (!rationale || typeof rationale !== "object") return null;
  const adr = rationale.agent_dossier_review;
  if (!adr || typeof adr !== "object" || Array.isArray(adr)) return null;
  const rec = adr as Record<string, unknown>;
  const stage = typeof rec.review_stage === "string" ? rec.review_stage : "";
  const summary = typeof rec.summary === "string" ? rec.summary.trim() : "";
  if (!summary || !/^web-verified/i.test(stage)) return null;
  const verdictRaw = typeof rec.verdict === "string" ? rec.verdict.trim() : "";
  const verdict =
    verdictRaw === "makes_sense" ? "verified"
      : verdictRaw === "concern" ? "concern noted"
        : verdictRaw || null;
  const driver = typeof rec.driver === "string" && rec.driver.trim() && rec.driver.trim().toLowerCase() !== "none"
    ? rec.driver.trim()
    : null;
  const ws = typeof rec.web_sources === "string" ? rec.web_sources.trim() : "";
  const citationCount = ws ? ws.split("|").map((s) => s.trim()).filter(Boolean).length : 0;
  return { summary, verdict, driver, citationCount };
}

export function SiteCard({
  site,
  allSites,
  length,
  focused,
  onShow,
}: {
  site: L1Site;
  /** All sites on this member, used to number multi-pick proteins sequentially (pick 1, pick 2, …). */
  allSites?: readonly L1Site[];
  length: number | null;
  focused?: boolean;
  /** Focus this site on the structure and the topology strip. */
  onShow?: () => void;
}) {
  const primary = site.is_primary !== false;
  const pickTag = allSites ? siteDisplayArm(site.site_id, allSites) : null;
  const color = siteColor(site, allSites);
  const hasDecidedBy = !isRedacted(site.decided_by);
  const hasImplementedBy = !isRedacted(site.implemented_by);
  const hasSource = !isRedacted(site.source.path) && !isRedacted(site.source.commit);
  const redactedProvenance = !hasDecidedBy && !site.rationale;
  const dossier = primary ? extractDossierSummary(site.rationale) : null;
  return (
    <div
      className={`${styles.site} ${primary ? styles.sitePrimary : ""}`}
      style={primary ? { borderLeftColor: color } : undefined}
    >
      <div className={styles.siteHead}>
        <span className={styles.swatch} style={{ background: color }} />
        <strong>{primary ? (pickTag ? `Current ${pickTag}` : "Current pick") : "Alternative"}</strong>
        <span>{l1SiteLabel(site, length)}</span>
        {site.leader === "igk" ? <span className={styles.badge}>Igκ leader</span> : null}
        <StatusPill status={site.status} />
        {onShow && site.insert_after_residue != null ? (
          <button
            type="button"
            className={focused ? `${styles.siteShow} ${styles.siteShowOn}` : styles.siteShow}
            aria-pressed={!!focused}
            onClick={onShow}
          >
            {focused ? "shown on structure" : "show on structure"}
          </button>
        ) : null}
        <span className={styles.muted}>
          {SOURCE_LABEL[site.site_source ?? "rung_builder"]}
          {site.rank != null ? ` · rank ${site.rank}` : ""}
          {site.confidence ? ` · ${site.confidence} confidence` : ""}
        </span>
      </div>
      <dl className={styles.why}>
        {hasDecidedBy ? (<><dt>decided by</dt><dd>{site.decided_by}</dd></>) : null}
        {site.reason ? (<><dt>reason</dt><dd>{site.reason}</dd></>) : null}
        {site.rejected_alternative ? (<><dt>rejected alternative</dt><dd>{site.rejected_alternative}</dd></>) : null}
        {site.decision ? (<><dt>decision</dt><dd>{explainDecision(site.decision)}</dd></>) : null}
        {site.status_detail ? (() => {
          const parts = formatStatusDetailChips(site.status_detail);
          if (!parts.length) return null;
          return (
            <>
              <dt>detail</dt>
              <dd>
                {parts.length > 1 ? (
                  <ul className={styles.detailChips}>
                    {parts.map((part, idx) => <li key={idx}>{part}</li>)}
                  </ul>
                ) : parts[0]}
              </dd>
            </>
          );
        })() : null}
        {dossier ? (
          <>
            <dt>dossier</dt>
            <dd className={styles.dossierSummary}>
              {dossier.verdict ? (
                <span className={dossier.verdict === "concern noted" ? styles.dossierFlag : styles.dossierBadge}>
                  {dossier.verdict}
                </span>
              ) : null}
              {dossier.driver ? <span className={styles.dossierDriver}>{dossier.driver}</span> : null}
              {dossier.summary}
              {dossier.citationCount > 0 ? (
                <span className={styles.muted}>
                  {" "}· {dossier.citationCount} {dossier.citationCount === 1 ? "citation" : "citations"} below
                </span>
              ) : null}
            </dd>
          </>
        ) : null}
      </dl>
      <details className={styles.more}>
        <summary>{site.rationale || hasSource ? "rationale, scores and source" : "construct & site details"}</summary>
        {site.rationale ? (
          <Rationale value={site.rationale} dossierSurfaced={!!dossier} />
        ) : redactedProvenance ? (
          <p className={styles.muted}>Internal design scores and provenance are withheld on this public API load.</p>
        ) : (
          <p className={styles.muted}>No scores recorded for this pick.</p>
        )}
        <dl className={styles.why}>
          {hasImplementedBy ? (<><dt>implemented by</dt><dd>{site.implemented_by}</dd></>) : null}
          <dt>cassette</dt>
          <dd>{site.cassette ?? "—"}{site.cassette_aa != null ? ` (${site.cassette_aa} aa inserted)` : ""}</dd>
          {hasSource ? (
            <>
              <dt>source</dt>
              <dd className={styles.mono}>
                {site.source.pr != null ? `design PR ${site.source.pr} (${site.source.pr_state ?? "?"}) · ` : ""}
                {site.source.commit.slice(0, 8)} · {site.source.path}
              </dd>
            </>
          ) : null}
          <dt>site id</dt>
          <dd className={styles.mono}>{site.site_id}</dd>
        </dl>
      </details>
    </div>
  );
}

/** Structured SignalP 6 vs DeepTMHMM v1 pre-/post-tag SP metrics for N-after-SP constructs. */
export function SpMetricsBox({ metrics }: { metrics: L1SpMetrics }) {
  const pct = (v: number | null | undefined) => (v == null ? "—" : v.toFixed(2));
  const isConcerning = metrics.concern === "concerning";
  const postLabel = metrics.post_leader === "igk" ? "Post-tag (Igκ)" : "Post-tag (native SP)";
  const preCut =
    metrics.signalp_pre_cut != null
      ? `@${metrics.signalp_pre_cut}`
      : metrics.signalp_pre_pred && metrics.signalp_pre_pred !== "SP"
        ? `none (${metrics.signalp_pre_pred})`
        : "—";
  const spread = metrics.cut_spread_aa;
  const delta = metrics.cleavage_prob_delta;
  const reasons = (metrics.concern_reasons ?? []).filter(Boolean);
  return (
    <div className={styles.spMetrics}>
      <div className={styles.spMetricsHead}>
        <span className={isConcerning ? styles.spConcernWarn : styles.spConcernClean}>
          {isConcerning ? "SP concerning" : "SP clean"}
        </span>
        <span className={styles.spMetricsCut}>
          DeepTMHMM v1 {metrics.deeptmhmm_v1_cut != null ? `@${metrics.deeptmhmm_v1_cut}` : "—"} · SignalP 6 pre {preCut}
          {spread != null && spread > 0 ? ` (Δ ${spread} aa)` : spread === 0 ? " (exact match)" : ""}
        </span>
        <InfoTip label="About signal peptide checks">
          Compares DeepTMHMM v1 and SignalP 6 predicted cleavage sites before and after inserting the N-terminal tag.
          SP p = signal peptide probability; cut p = cleavage-site probability; Δ = distance between the two predictors&apos; cut sites.
        </InfoTip>
      </div>
      <div className={styles.spMetricsRows}>
        <span>
          <strong>Pre-tag SignalP 6:</strong> SP p={pct(metrics.signalp_pre_sp_prob)} · cut p={pct(metrics.signalp_pre_cs_prob)}
        </span>
        <span>
          <strong>{postLabel}:</strong> cut {metrics.signalp_post_cut != null ? `@${metrics.signalp_post_cut}` : "—"} · SP p={pct(metrics.signalp_post_sp_prob)} · cut p={pct(metrics.signalp_post_cs_prob)}
          {delta != null ? ` (${delta >= 0 ? "+" : ""}${delta.toFixed(2)})` : ""}
        </span>
      </div>
      {isConcerning && reasons.length ? (
        <div className={styles.spConcernReasons}>
          <strong>Flagged:</strong> {reasons.join(" · ")}
        </div>
      ) : null}
    </div>
  );
}

/** Clarifies when an automated refold screen flagged a built construct that was reviewed and kept. */
export function RefoldFlagBanner({
  model,
  site,
}: {
  model: Pick<L1Structure, "kind" | "refold_verdict" | "note"> | undefined;
  site: Pick<L1Site, "status"> | undefined;
}) {
  if (!model || model.kind !== "tagged" || model.refold_verdict !== "fail" || site?.status !== "built") return null;
  return (
    <p className={styles.refoldFlagBanner} role="note">
      <strong>Automated refold screen flagged (kept as built):</strong>{" "}
      {model.note ? `${model.note}. ` : ""}
      This construct was reviewed and retained in library v1 (flagged for experimental follow-up — e.g., low-confidence AF2 tag compaction while the native fold and/or ALFA control remain exposed).
    </p>
  );
}

export function L1IndexStatus({
  state,
  onRetry,
}: {
  state: L1IndexState;
  onRetry: () => void;
}) {
  if (state.kind === "loading") {
    return <p className={styles.muted}>Loading the library…</p>;
  }
  if (state.kind === "error") {
    return (
      <div className={styles.indexError} role="alert">
        <p className={styles.error}>
          Could not load the v1 library design from the API (temporary error or network issue
          {state.status != null ? `; HTTP ${state.status}` : ""}).
        </p>
        <button type="button" className={styles.primary} onClick={onRetry}>
          Retry
        </button>
      </div>
    );
  }
  if (!state.data.load) {
    return <p className={styles.muted}>No v1 library design is published on this API yet.</p>;
  }
  return null;
}
