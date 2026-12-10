"use client";

import type { ReactNode } from "react";
import {
  STATUS_HELP,
  STATUS_LABEL,
  classifyRefoldFlag,
  explainDecision,
  l1SiteLabel,
  nearestContactInfo,
  parseRefoldMetrics,
  siteDisplayArm,
  type L1Contact,
  type L1Site,
  type L1SpMetrics,
  type L1Structure,
} from "../../lib/l1-design";
import { InfoTip } from "../InfoTip/InfoTip";
import { Rationale, ordinalPct } from "./SiteRationale";
import {
  formatRejectedAlternative,
  formatSiteReason,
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
          <code>PD-1</code>), class, or rung, or expand <strong>Filters</strong> above.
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
  confidence: string | null;
  driver: string | null;
  citationCount: number;
}

/** Pull a substantive web-verified agent assessment summary so reviewers see it without opening <details>. */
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
      : verdictRaw === "updated" ? "updated"
        : verdictRaw === "concern" ? "concern noted"
          : verdictRaw || null;
  const confRaw = typeof rec.confidence === "string" ? rec.confidence.trim().toLowerCase() : "";
  const confidence = confRaw === "high" || confRaw === "medium" || confRaw === "low" ? confRaw : null;
  const driver = typeof rec.driver === "string" && rec.driver.trim() && rec.driver.trim().toLowerCase() !== "none"
    ? rec.driver.trim()
    : null;
  const ws = typeof rec.web_sources === "string" ? rec.web_sources.trim() : "";
  const citationCount = ws ? ws.split("|").map((s) => s.trim()).filter(Boolean).length : 0;
  return { summary, verdict, confidence, driver, citationCount };
}

interface ScoreChip {
  key: string;
  label: string;
  tone: "pass" | "warn" | "neutral";
  help: string;
  tipLabel: string;
  tipBody: ReactNode;
}

/** Surface published-site & loop score percentiles directly on SiteCard without expanding <details>. */
function extractScoreChips(rationale: Record<string, unknown> | null | undefined): ScoreChip[] {
  if (!rationale || typeof rationale !== "object") return [];
  const chips: ScoreChip[] = [];
  const sitePct = rationale.site_pct_of_published_sites;
  const absScore = rationale.absolute_score;
  const loopPct = rationale.best_region_pct_of_published_regions;
  const rankScore = rationale.rank_score;

  if (typeof sitePct === "number" && Number.isFinite(sitePct)) {
    const raw =
      typeof absScore === "number" && Number.isFinite(absScore) ? ` (raw score ${absScore.toFixed(3)})` : "";
    chips.push({
      key: "site-pct",
      label: `Site: ${ordinalPct(sitePct, true)} of published`,
      tone: sitePct >= 0.5 ? "pass" : sitePct < 0.2 ? "warn" : "neutral",
      help: `Out-of-fold percentile vs. 176 published working internal tag sites${raw}.`,
      tipLabel: "About Site percentile",
      tipBody: (
        <>
          <strong>Site percentile</strong> compares this residue&apos;s out-of-fold insertion-site model score{raw} against{" "}
          <strong>176 published working internal tag sites</strong> (based on local structural and sequence features
          such as exposure, disorder, secondary structure, and membrane clearance).{" "}
          <strong>Hard vetoes are not baked into this score:</strong> disulfides, N-glycan sequons, proteolytic
          cleavage, ligand/oligomer contacts, and ColabFold refold QC are enforced separately, so a high-scoring site
          can still be vetoed or shifted.
        </>
      ),
    });
  } else if (typeof absScore === "number" && Number.isFinite(absScore)) {
    chips.push({
      key: "abs-score",
      label: `Site score: ${absScore.toFixed(2)}`,
      tone: "neutral",
      help: "Composite insertion-site model score for this pick.",
      tipLabel: "About Site score",
      tipBody: (
        <>
          <strong>Site score</strong> is the insertion-site model&apos;s composite structural/sequence score for this
          residue. Hard biological vetoes (disulfides, glycans, proteolysis, binding contacts) and ColabFold refold QC
          are applied separately on top of this score.
        </>
      ),
    });
  }

  if (typeof loopPct === "number" && Number.isFinite(loopPct)) {
    chips.push({
      key: "loop-pct",
      label: `Loop: ${ordinalPct(loopPct, true)}`,
      tone: loopPct >= 0.5 ? "pass" : loopPct < 0.2 ? "warn" : "neutral",
      help: "Out-of-fold percentile of this loop vs. published tagged loops.",
      tipLabel: "About Loop percentile",
      tipBody: (
        <>
          <strong>Loop percentile</strong> ranks this extracellular loop/region against published tagged loops before
          per-residue placement, using loop-level geometry and accessibility features.{" "}
          <strong>Hard vetoes are applied separately:</strong> biological exclusions (disulfides, glycans, proteolysis,
          contacts) and ColabFold refold QC are enforced downstream of this score.
        </>
      ),
    });
  }

  if (!chips.length && typeof rankScore === "number" && Number.isFinite(rankScore)) {
    chips.push({
      key: "rank-score",
      label: `Rank score: ${rankScore.toFixed(2)}`,
      tone: "neutral",
      help: "Within-protein insertion-site model score for this pick.",
      tipLabel: "About Rank score",
      tipBody: (
        <>
          <strong>Rank score</strong> ranks candidate extracellular sites within this protein based on structural and
          sequence features. Hard biological vetoes and ColabFold refold QC are applied separately.
        </>
      ),
    });
  }
  return chips;
}

export function SiteCard({
  site,
  allSites,
  length,
  model,
  contacts,
  curatedPositions,
  focused,
  onShow,
}: {
  site: L1Site;
  /** All sites on this member, used to number multi-pick proteins sequentially (pick 1, pick 2, …). */
  allSites?: readonly L1Site[];
  length: number | null;
  /** Tagged refold model matched to this specific pick, so each pick shows its own refold metrics. */
  model?: Pick<L1Structure, "kind" | "site_id" | "note" | "refold_verdict"> | null;
  contacts?: readonly L1Contact[];
  curatedPositions?: ReadonlySet<number>;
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
  const scoreChips = extractScoreChips(site.rationale);
  const refoldMetrics = primary ? parseRefoldMetrics(model?.note, site.status_detail) : [];
  const nearest =
    primary && (contacts?.length || curatedPositions?.size)
      ? nearestContactInfo(site.insert_after_residue, contacts ?? [], curatedPositions ?? new Set())
      : null;
  const metaParts: string[] = [];
  if (!primary) {
    if (site.site_source === "agent_proposer") metaParts.push("agent proposal");
    if (site.rank != null) metaParts.push(`rank ${site.rank}`);
    if (site.confidence) metaParts.push(`${site.confidence} confidence`);
  }
  const cleanReason = formatSiteReason(site.reason);
  const cleanRejected = formatRejectedAlternative(site.rejected_alternative);
  const decisionText = site.decision ? explainDecision(site.decision) : null;
  const redundantIgkStrategy =
    site.leader === "igk" &&
    !!dossier &&
    (site.decision ?? "").toLowerCase() === "igk_swap" &&
    (!cleanReason || /SignalP 6 confirms the tagged construct preserves/i.test(cleanReason));
  const hideRedundantDecision =
    redundantIgkStrategy ||
    (!!decisionText && !!cleanReason && /^(?:internal\b|native\b)/i.test(site.decision ?? ""));
  const showSelectionRow =
    !redundantIgkStrategy && !!cleanReason && (hideRedundantDecision || !decisionText);
  const detailChips = site.status_detail
    ? formatStatusDetailChips(site.status_detail, {
        hasIgkBadge: site.leader === "igk",
        hasRefoldMetrics: refoldMetrics.length > 0,
        hasDecision: !!decisionText && (primary && site.status === "built"),
      })
    : [];
  const trailingDetailRows = (
    <>
      {hasImplementedBy ? (
        <div>
          <dt>implemented by</dt>
          <dd>{site.implemented_by}</dd>
        </div>
      ) : null}
      <div>
        <dt>cassette</dt>
        <dd>{site.cassette ?? "—"}{site.cassette_aa != null ? ` (${site.cassette_aa} aa inserted)` : ""}</dd>
      </div>
      {hasSource ? (
        <div>
          <dt>source</dt>
          <dd className={styles.mono}>
            {site.source.pr != null ? `design PR ${site.source.pr} (${site.source.pr_state ?? "?"}) · ` : ""}
            {site.source.commit.slice(0, 8)} · {site.source.path}
          </dd>
        </div>
      ) : null}
      <div>
        <dt>site id</dt>
        <dd className={styles.mono}>{site.site_id}</dd>
      </div>
    </>
  );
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
        {!(primary && site.status === "built") ? <StatusPill status={site.status} /> : null}
        {metaParts.length ? <span className={styles.muted}>{metaParts.join(" · ")}</span> : null}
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
      </div>
      {scoreChips.length || refoldMetrics.length || nearest ? (
        <div className={styles.metricStrip} aria-label="Scores, refold QC and contact clearance for this pick">
          {scoreChips.map((s) => (
            <span
              key={s.key}
              className={
                s.tone === "pass" ? styles.metricPass : s.tone === "warn" ? styles.metricWarn : styles.metricNeutral
              }
              title={s.help}
            >
              {s.label}
              <InfoTip align="start" wide label={s.tipLabel}>
                {s.tipBody}
              </InfoTip>
            </span>
          ))}
          {refoldMetrics.map((m, idx) => {
            const pill = (
              <span
                key={m.label}
                className={
                  m.tone === "pass" ? styles.metricPass : m.tone === "warn" ? styles.metricWarn : styles.metricNeutral
                }
                title={m.help}
              >
                {m.label} {m.value}
              </span>
            );
            if (idx !== refoldMetrics.length - 1) return pill;
            return (
              <span key={m.label} className={styles.pillTipGroup}>
                {pill}
                <InfoTip align="start" wide label="About ColabFold refold QC metrics">
                  <strong>Core fold intact</strong>: confident-region lDDT of the tagged ColabFold model vs. native
                  (pass ≥ 0.85). <strong>Local site intact</strong>: lDDT within 15 Å of the insertion (pass ≥ 0.70;
                  N-terminal disordered tails reflect tail flexibility rather than core disruption).{" "}
                  <strong>SpyTag / ALFA exposed</strong>: relative solvent accessibility of each epitope so binders can
                  reach the tag (static SpyTag tucking with an intact core and exposed ALFA is typical for flexible
                  peptide tags).
                </InfoTip>
              </span>
            );
          })}
          {nearest ? (
            <span
              className={nearest.distanceAa <= 10 ? styles.metricWarn : styles.metricPass}
              title={`Sequence distance from this pick to the nearest annotated contact: ${nearest.label}.`}
            >
              {nearest.distanceAa <= 10 ? "⚠ " : ""}Nearest contact: {nearest.distanceAa} aa ({nearest.label})
            </span>
          ) : null}
        </div>
      ) : null}
      {dossier || hasDecidedBy || decisionText || cleanReason || cleanRejected || detailChips.length ? (
        <dl className={styles.why}>
          {dossier ? (
            <>
              <dt className={styles.assessLabel}>
                assessment{" "}
                <InfoTip wide label="About site assessment">
                  <strong>verified</strong>: web-verified agent review checked the pick against literature, topology,
                  glycans, disulfides, and contacts and confirmed the placement.{" "}
                  <strong>updated</strong>: a prior review flagged a concern at an earlier site; the construct was
                  relocated here and passed ColabFold refold.{" "}
                  <strong>concern noted</strong>: review flagged a biological or geometric caveat (e.g. shedding,
                  co-receptor, trafficking, or tight loop geometry) kept in v1 for reviewer inspection.{" "}
                  <strong>high / medium confidence</strong> indicates the review&apos;s confidence in that assessment.
                </InfoTip>
              </dt>
              <dd className={styles.dossierSummary}>
                {dossier.verdict ? (
                  <span className={dossier.verdict === "concern noted" ? styles.dossierFlag : styles.dossierBadge}>
                    {dossier.verdict}
                  </span>
                ) : null}
                {dossier.confidence ? (
                  <span className={styles.assessConf} title={`Review confidence: ${dossier.confidence}`}>
                    {dossier.confidence} confidence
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
          {decisionText && !hideRedundantDecision ? (
            <>
              <dt>strategy</dt>
              <dd>
                {decisionText}
                {cleanReason ? ` — ${cleanReason}` : ""}
              </dd>
            </>
          ) : null}
          {showSelectionRow ? (
            <>
              <dt>selection</dt>
              <dd>{cleanReason}</dd>
            </>
          ) : null}
          {cleanRejected ? (<><dt>rejected alternative</dt><dd>{cleanRejected}</dd></>) : null}
          {hasDecidedBy ? (<><dt>decided by</dt><dd>{site.decided_by}</dd></>) : null}
          {detailChips.length ? (
            <>
              <dt>detail</dt>
              <dd>
                {detailChips.length > 1 ? (
                  <ul className={styles.detailChips}>
                    {detailChips.map((part, idx) => <li key={idx}>{part}</li>)}
                  </ul>
                ) : detailChips[0]}
              </dd>
            </>
          ) : null}
        </dl>
      ) : null}
      <details className={styles.more}>
        <summary>{site.rationale || hasSource ? "Details, scores & citations" : "Construct & site details"}</summary>
        {site.rationale ? (
          <Rationale
            value={site.rationale}
            dossierSurfaced={!!dossier}
            hideRefoldVerdict={refoldMetrics.length > 0}
            trailingRows={trailingDetailRows}
          />
        ) : (
          <>
            {redactedProvenance ? (
              <p className={styles.muted}>Internal design scores and provenance are withheld on this public API load.</p>
            ) : (
              <p className={styles.muted}>No scores recorded for this pick.</p>
            )}
            <dl className={styles.kv}>{trailingDetailRows}</dl>
          </>
        )}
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
          <span className={styles.pillTipGroup}>
            {"\u00A0"}
            <InfoTip label="About signal peptide checks">
              Compares DeepTMHMM v1 and SignalP 6 predicted cleavage sites before and after inserting the N-terminal tag.
              SP p = signal peptide probability; cut p = cleavage-site probability; Δ = distance between the two predictors&apos; cut sites.
            </InfoTip>
          </span>
        </span>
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
  site: Pick<L1Site, "status" | "rung" | "status_detail"> | undefined;
}) {
  if (!model || model.kind !== "tagged" || model.refold_verdict !== "fail" || site?.status !== "built") return null;
  const flag = classifyRefoldFlag(model, site);
  if (flag.kind === "flexible_tag_note") {
    return (
      <p className={styles.refoldNoteBanner} role="note">
        <strong>Refold note (flexible tag):</strong> {flag.summary} Kept as built.
      </p>
    );
  }
  return (
    <p className={styles.refoldFlagBanner} role="note">
      <strong>Automated refold screen flagged (kept as built):</strong> {flag.summary}. Retained in v1 for experimental
      follow-up.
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
