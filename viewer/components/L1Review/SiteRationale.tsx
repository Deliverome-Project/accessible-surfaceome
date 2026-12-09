"use client";

import type { ReactNode } from "react";
import { InfoTip } from "../InfoTip/InfoTip";
import { fmt } from "./helpers";
import styles from "./L1Review.module.css";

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
  "worst_partner",
  "worst_partner_tract_nt",
  "cassette_after_construct_residue",
]);

const RATIONALE_LABELS: Record<string, string> = {
  site_pct_of_published_sites: "site score vs. published sites",
  rank_score: "within-protein rank score",
  absolute_score: "composite site score",
  best_region_pct_of_published_regions: "loop score vs. published loops",
  refold_verdict: "ColabFold refold",
  this_region_length: "loop length",
  cleavage_site: "SignalP 6 cleavage site",
  tagged_cleavage_probability: "SignalP 6 cleavage prob.",
  igk_replaces_residues: "Igκ replaces residues",
  inside_predicted_fold: "inside folded domain",
  evidence: "placement basis",
  loop_evidence: "loop geometry",
  best_residue: "top-scoring residue",
  membrane_side_eligible: "extracellular eligible residues",
  buried_fraction: "buried fraction",
  hard_negative_fraction: "hard-negative fraction",
  segment_score: "loop score",
};

export function ordinalPct(frac: number, short = false): string {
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
  return short ? `${n}${suffix} pct` : `${n}${suffix} percentile`;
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
  if (key === "inside_predicted_fold") {
    const s = String(v).trim().toLowerCase();
    if (s === "0" || s === "false" || s === "no") return "no";
    if (s === "1" || s === "true" || s === "yes") return "yes";
  }
  if (key === "cleavage_site" && (typeof v === "number" || (typeof v === "string" && /^\d+$/.test(v.trim())))) {
    return `residue ${String(v).trim()}`;
  }
  if (key === "igk_replaces_residues" && typeof v === "string") {
    return v.replace(/^(\d+)\s*-\s*(\d+)$/, "residues $1–$2");
  }
  if (key === "evidence" && typeof v === "string") {
    const s = v.trim();
    if (/^interval from the fallback span\b/i.test(s)) return "mature N-terminal span";
    if (/^SignalP keeps the native cleavage; site before fold$/i.test(s)) {
      return "SignalP 6 preserves native cleavage; site upstream of folded domain";
    }
    return s;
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

function AssessmentRows({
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
    <>
      {showSummary ? (
        <div>
          <dt>assessment</dt>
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
    </>
  );
}

export function Rationale({
  value,
  dossierSurfaced = false,
  hideRefoldVerdict = false,
  trailingRows,
}: {
  value: Record<string, unknown>;
  dossierSurfaced?: boolean;
  hideRefoldVerdict?: boolean;
  /** Optional aligned key/value rows (e.g. cassette, site id, source) rendered inside the same grid. */
  trailingRows?: ReactNode;
}) {
  const hasSitePct =
    typeof value.site_pct_of_published_sites === "number" &&
    Number.isFinite(value.site_pct_of_published_sites);
  const rawEntries = Object.entries(value).filter(
    ([k]) =>
      !INTERNAL_RATIONALE_KEYS.has(k) &&
      !(hasSitePct && k === "absolute_score") &&
      !(hideRefoldVerdict && k === "refold_verdict"),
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
            <AssessmentRows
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
                <span style={{ whiteSpace: "nowrap" }}>
                  {" "}
                  <InfoTip align="start" wide label="About published-site percentile">
                    Out-of-fold percentile vs. 176 published working internal tag sites (5-fold gene-grouped CV). Hard
                    biological vetoes and ColabFold refold QC are applied separately.
                  </InfoTip>
                </span>
              ) : null}
            </dt>
            <dd>{formatRationaleValue(k, v, value)}</dd>
          </div>
        );
      })}
      {trailingRows}
    </dl>
  );
}
