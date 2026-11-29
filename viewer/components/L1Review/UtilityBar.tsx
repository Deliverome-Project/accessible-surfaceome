"use client";

import type { RefObject } from "react";
import {
  SP_CONCERN_LABEL,
  SP_LABEL,
  STATUS_LABEL,
  countBy,
  filterIndex,
  indexSpStatus,
  memberHasSnorkel,
  uniprotDiffers,
  type L1IndexMember,
  type L1Reviews,
  type L1Site,
} from "../../lib/l1-design";
import type { SynonymOverlay } from "../../lib/gene-jump-entries";
import { store, type UrlFilters } from "./helpers";
import styles from "./L1Review.module.css";

interface FacetBase {
  rung: string;
  membraneClass: string;
  status: string;
  query: string;
  sp: string;
  spConcern: string;
  diff: string;
  snorkel: string;
  reviewed: string;
  reviewedByMe: Set<string>;
  staleDesignIds: Set<string>;
  synonyms: SynonymOverlay | null;
}

export function UtilityBar({
  members,
  filters,
  facetBase,
  update,
  reviewedByMe,
  staleDesignIds,
  reviews,
  serverReviews,
  reviewer,
  setReviewer,
  identityOpen,
  setIdentityOpen,
  nameRef,
  loadVersion,
}: {
  members: L1IndexMember[];
  filters: UrlFilters;
  facetBase: FacetBase;
  update: (patch: Partial<UrlFilters>) => void;
  reviewedByMe: Set<string>;
  staleDesignIds: Set<string>;
  reviews: L1Reviews | null;
  serverReviews: L1Reviews | null;
  reviewer: string;
  setReviewer: (v: string) => void;
  identityOpen: boolean;
  setIdentityOpen: (v: boolean) => void;
  nameRef: RefObject<HTMLInputElement | null>;
  loadVersion: string;
}) {
  // Every chip counts the members it would show with the OTHER filters as they are, so a
  // number always means "click this and get that many".
  const without = (k: keyof FacetBase) => filterIndex(members, { ...facetBase, [k]: "" });
  const rungCounts = countBy(without("rung"), (m) => m.rung);
  const classCounts = countBy(without("membraneClass"), (m) => m.membrane_class);
  const forStatus = without("status");
  const statusCount = (s: string) =>
    s === ""
      ? forStatus.length
      : forStatus.filter((m) =>
          s === "none" ? !m.pick_status.length : m.pick_status.includes(s as L1Site["status"]),
        ).length;
  const forSp = without("sp");
  const spKnown = members.some((m) => indexSpStatus(m) !== null);
  const spHasNone = members.some((m) => m.sp_status != null);
  const spCount = (k: string) => (k === "" ? forSp.length : forSp.filter((m) => indexSpStatus(m) === k).length);
  const forSpConcern = without("spConcern");
  const spConcernKnown = members.some((m) => m.sp_concern != null);
  const spConcernCount = (k: string) =>
    k === "" ? forSpConcern.length : forSpConcern.filter((m) => m.sp_concern === k).length;
  const forDiff = without("diff");
  const diffKnown = members.some((m) => uniprotDiffers(m) !== null);
  const diffCount = (k: string) =>
    k === "" ? forDiff.length : forDiff.filter((m) => uniprotDiffers(m) === (k === "yes")).length;
  const forSnorkel = without("snorkel");
  const snorkelKnown = members.some((m) => memberHasSnorkel(m) !== null);
  const snorkelCount = (k: string) =>
    k === "" ? forSnorkel.length : forSnorkel.filter((m) => memberHasSnorkel(m) === (k === "yes")).length;
  const forRev = without("reviewed");
  const revCount = (k: string) =>
    k === ""
      ? forRev.length
      : k === "stale"
        ? forRev.filter((m) => staleDesignIds.has(m.design_id ?? m.member_id)).length
        : forRev.filter((m) => reviewedByMe.has(m.design_id ?? m.member_id) === (k === "mine")).length;
  const filterSummary =
    [
      filters.rung && `rung: ${filters.rung}`,
      filters.cls && `class: ${filters.cls}`,
      filters.status &&
        `pick: ${filters.status === "none" ? "no pick yet" : STATUS_LABEL[filters.status as L1Site["status"]] ?? filters.status}`,
      filters.sp && `SP: ${SP_LABEL[filters.sp as keyof typeof SP_LABEL] ?? filters.sp}`,
      filters.spConcern &&
        `SP check: ${SP_CONCERN_LABEL[filters.spConcern as keyof typeof SP_CONCERN_LABEL] ?? filters.spConcern}`,
      filters.diff && (filters.diff === "yes" ? "differs from UniProt" : "same as UniProt"),
      filters.snorkel && (filters.snorkel === "yes" ? "snorkel tag" : "no snorkel"),
      filters.rev &&
        (filters.rev === "mine"
          ? "reviewed by me"
          : filters.rev === "stale"
            ? "out of date"
            : "not reviewed by me"),
    ]
      .filter(Boolean)
      .join(" · ") || "none";
  const reviewedN = new Set((reviews?.reviews ?? []).map((r) => r.design_id)).size;

  const presentStatuses = ["built", "decided_not_built", "pending", "no_tag", "none"].filter(
    (st) =>
      filters.status === st ||
      members.some((m) =>
        st === "none" ? !m.pick_status.length : m.pick_status.includes(st as L1Site["status"]),
      ),
  );

  return (
    <div className={styles.utilityBar}>
      <details className={styles.filters}>
        <summary>
          Filters
          <span className={styles.filterNow}>{filterSummary}</span>
        </summary>
        <div className={styles.facets}>
          <div>
            <span
              className={styles.facetLabel}
              title="Tagging strategy rung assigned from topology and signal-peptide structure (e.g. N after SP, N at residue 1, C-terminal, internal loop)"
            >
              Rung
            </span>
            <button type="button" className={!filters.rung ? styles.chipOn : styles.chip} onClick={() => update({ rung: "" })}>
              all <span className={styles.n}>{without("rung").length}</span>
            </button>
            {rungCounts.map(([r, n]) => (
              <button
                key={r}
                type="button"
                className={filters.rung === r ? styles.chipOn : styles.chip}
                onClick={() => update({ rung: filters.rung === r ? "" : r })}
              >
                {r} <span className={styles.n}>{n}</span>
              </button>
            ))}
          </div>
          <div>
            <span
              className={styles.facetLabel}
              title="Rule-based: GPCR flag, HGNC transporter/channel families, rung and DeepTMHMM helix count"
            >
              Class
            </span>
            <button type="button" className={!filters.cls ? styles.chipOn : styles.chip} onClick={() => update({ cls: "" })}>
              all <span className={styles.n}>{without("membraneClass").length}</span>
            </button>
            {classCounts.map(([c, n]) => (
              <button
                key={c}
                type="button"
                className={filters.cls === c ? styles.chipOn : styles.chip}
                onClick={() => update({ cls: filters.cls === c ? "" : c })}
              >
                {c} <span className={styles.n}>{n}</span>
              </button>
            ))}
          </div>
          {presentStatuses.length > 1 || filters.status ? (
            <div>
              <span className={styles.facetLabel}>Pick</span>
              {["", ...presentStatuses].map((st) => (
                <button
                  key={st || "all"}
                  type="button"
                  className={filters.status === st ? styles.chipOn : styles.chip}
                  onClick={() => update({ status: st })}
                >
                  {st === "" ? "all" : st === "none" ? "no pick yet" : STATUS_LABEL[st as L1Site["status"]]}{" "}
                  <span className={styles.n}>{statusCount(st)}</span>
                </button>
              ))}
            </div>
          ) : null}
          {spKnown ? (
            <div>
              <span
                className={styles.facetLabel}
                title="Signal peptide / leader at the N-terminus, from the primary pick (or the design export when it says)"
              >
                SP
              </span>
              {(spHasNone || filters.sp === "none"
                ? ["", "native", "igk_swap", "igk_res1", "none"]
                : ["", "native", "igk_swap", "igk_res1"]
              ).map((k) => (
                <button
                  key={k || "all"}
                  type="button"
                  className={filters.sp === k ? styles.chipOn : styles.chip}
                  onClick={() => update({ sp: k })}
                >
                  {k === "" ? "all" : SP_LABEL[k as keyof typeof SP_LABEL]} <span className={styles.n}>{spCount(k)}</span>
                </button>
              ))}
            </div>
          ) : null}
          {spConcernKnown ? (
            <div>
              <span
                className={styles.facetLabel}
                title="N-after-SP pre- vs post-tag SignalP 6 and DeepTMHMM v1 cleavage checks (predictor spread >3 aa, cleavage shift/softening, weak cleavage, or second-source swap)"
              >
                SP check
              </span>
              {[
                ["", "all"],
                ["concerning", "concerning"],
                ["clean", "clean"],
              ].map(([k, label]) => (
                <button
                  key={k || "all"}
                  type="button"
                  className={filters.spConcern === k ? styles.chipOn : styles.chip}
                  onClick={() => update({ spConcern: k })}
                >
                  {label} <span className={styles.n}>{spConcernCount(k)}</span>
                </button>
              ))}
            </div>
          ) : null}
          {diffKnown ? (
            <div>
              <span className={styles.facetLabel} title="The ordered protein compared with the UniProt canonical sequence">
                UniProt
              </span>
              {[
                ["", "all"],
                ["yes", "differs from canonical"],
                ["no", "same as canonical"],
              ].map(([k, label]) => (
                <button
                  key={k || "all"}
                  type="button"
                  className={filters.diff === k ? styles.chipOn : styles.chip}
                  onClick={() => update({ diff: k })}
                >
                  {label} <span className={styles.n}>{diffCount(k)}</span>
                </button>
              ))}
            </div>
          ) : null}
          {snorkelKnown ? (
            <div>
              <span className={styles.facetLabel} title="Whether the primary pick uses a C-terminal snorkel TM-module tag">
                Snorkel
              </span>
              {[
                ["", "all"],
                ["yes", "snorkel tag"],
                ["no", "no snorkel"],
              ].map(([k, label]) => (
                <button
                  key={k || "all"}
                  type="button"
                  className={filters.snorkel === k ? styles.chipOn : styles.chip}
                  onClick={() => update({ snorkel: k })}
                >
                  {label} <span className={styles.n}>{snorkelCount(k)}</span>
                </button>
              ))}
            </div>
          ) : null}
          <div>
            <span
              className={styles.facetLabel}
              title="Review status; out of date means the protein sequence or tag site changed after review"
            >
              Reviewed
            </span>
            {[
              ["", "all"],
              ["notmine", "not reviewed by me"],
              ["mine", "reviewed by me"],
              ["stale", "out of date"],
            ].map(([k, label]) => (
              <button
                key={k || "all"}
                type="button"
                className={filters.rev === k ? styles.chipOn : styles.chip}
                onClick={() => update({ rev: k })}
              >
                {label} <span className={styles.n}>{revCount(k)}</span>
              </button>
            ))}
          </div>
        </div>
      </details>
      <div className={styles.identityRow}>
        <details
          className={styles.identity}
          open={identityOpen}
          onToggle={(e) => setIdentityOpen((e.currentTarget as HTMLDetailsElement).open)}
        >
          <summary title={`Design load ${loadVersion}`}>
            {reviewer.trim() ? `Reviewing as ${reviewer.trim()}` : "Add your name to review"}
            {reviews ? ` · ${reviewedN} of ${members.length} reviewed` : ""}
            {staleDesignIds.size > 0 ? ` · ${staleDesignIds.size} out of date` : ""}
          </summary>
          <div className={styles.settings}>
            <label>
              your name
              <span className={styles.nameInputRow}>
                <input
                  ref={nameRef}
                  value={reviewer}
                  maxLength={80}
                  autoComplete="name"
                  onChange={(e) => {
                    setReviewer(e.target.value);
                    store.set("l1-review-reviewer", e.target.value);
                  }}
                  onKeyDown={(e) => {
                    if (e.key === "Enter") {
                      e.preventDefault();
                      setIdentityOpen(false);
                      e.currentTarget.blur();
                    }
                  }}
                  placeholder="your name"
                  title="Shown with each review; kept in this browser"
                />
                <button type="button" className={styles.nameDoneBtn} onClick={() => setIdentityOpen(false)}>
                  Done
                </button>
              </span>
            </label>
            <span className={styles.muted}>
              {serverReviews ? (
                <>
                  Design load <span className={styles.mono}>{loadVersion}</span>.
                </>
              ) : (
                <>
                  Reviews you save here are listed under each member; other reviewers&apos; are collected for the design
                  team. · <span className={styles.mono}>{loadVersion}</span>
                </>
              )}
            </span>
          </div>
        </details>
      </div>
    </div>
  );
}
