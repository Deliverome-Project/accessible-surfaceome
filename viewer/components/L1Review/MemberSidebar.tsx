"use client";

import type { RefObject } from "react";
import {
  armLabel,
  l1MemberRoleLabel,
  reviewStaleReason,
  type L1IndexMember,
  type L1ReviewRow,
} from "../../lib/l1-design";
import { matchingSynonym, type SynonymOverlay } from "../../lib/gene-jump-entries";
import { StatusPill } from "./SiteCards";
import { memberPickCount, type UrlFilters } from "./helpers";
import styles from "./L1Review.module.css";

interface GeneGroup {
  gene_symbol: string;
  members: L1IndexMember[];
}

export function MemberSidebar({
  searchRef,
  listRef,
  activeRowRef,
  filters,
  update,
  onSelect,
  go,
  goTo,
  pos,
  visible,
  groups,
  current,
  synonyms,
  verdicts,
  currentLoadVersion,
  letterMsg,
  keyHelpOpen,
  setKeyHelpOpen,
}: {
  searchRef: RefObject<HTMLInputElement | null>;
  listRef: RefObject<HTMLOListElement | null>;
  activeRowRef: RefObject<HTMLButtonElement | null>;
  filters: UrlFilters;
  update: (patch: Partial<UrlFilters>) => void;
  onSelect: (m: L1IndexMember) => void;
  go: (delta: number) => void;
  goTo: (i: number) => void;
  pos: number;
  visible: L1IndexMember[];
  groups: GeneGroup[];
  current: L1IndexMember | undefined;
  synonyms: SynonymOverlay | null;
  verdicts: Map<string, L1ReviewRow[]>;
  currentLoadVersion: string | null;
  letterMsg: string;
  keyHelpOpen: boolean;
  setKeyHelpOpen: (v: boolean) => void;
}) {
  return (
    <div className={styles.listCol}>
      {/* On the list it filters. ↓ / ↑ step through the matches without leaving the
          box; Enter or Esc hands the keys back to the page. */}
      <input
        ref={searchRef}
        className={styles.search}
        value={filters.q}
        onChange={(e) => update({ q: e.target.value })}
        onKeyDown={(e) => {
          if (e.key === "ArrowDown" || e.key === "ArrowUp") {
            e.preventDefault();
            go(e.key === "ArrowDown" ? 1 : -1);
          } else if (e.key === "Enter") {
            e.preventDefault();
            if (pos < 0 && visible.length) goTo(0);
            e.currentTarget.blur();
          }
        }}
        placeholder="gene, CD20, class…  (/)"
        aria-label="Search members by gene, protein alias, class, rung or SP type"
      />
      <div className={styles.listHead}>
        <span className={styles.listCount}>
          {groups.length} gene{groups.length === 1 ? "" : "s"} · {visible.length} member
          {visible.length === 1 ? "" : "s"}
        </span>
        {letterMsg ? <span className={styles.letterToast}>{letterMsg}</span> : null}
        <details
          className={styles.keyHelp}
          open={keyHelpOpen}
          onToggle={(e) => setKeyHelpOpen((e.currentTarget as HTMLDetailsElement).open)}
        >
          <summary>
            <span className={styles.keys}>
              <span>
                <kbd>?</kbd> keys
              </span>
            </span>
          </summary>
          <dl className={styles.keyTable}>
            <dt>
              <kbd>←</kbd> <kbd>→</kbd> <kbd>↑</kbd> <kbd>↓</kbd>
            </dt>
            <dd>previous / next member in this filter (orthologs and isoforms included)</dd>
            <dt>
              <kbd>=</kbd> <kbd>-</kbd> <kbd>.</kbd>
            </dt>
            <dd>verdict: = site looks right, - concern (focuses comment), . suggest another site</dd>
            <dt>
              <kbd>⌘</kbd>/<kbd>Ctrl</kbd>+<kbd>↵</kbd>
            </dt>
            <dd>submit the chosen verdict from anywhere on the page</dd>
            <dt>
              <kbd>A</kbd>–<kbd>Z</kbd>
            </dt>
            <dd>jump to the next gene starting with that letter; press it again to walk them</dd>
            <dt>
              <kbd>1</kbd>–<kbd>9</kbd> / <kbd>0</kbd>
            </dt>
            <dd>switch structure view (tagged fold(s) first, then native) / 0 resets camera</dd>
            <dt>
              <kbd>Home</kbd> <kbd>End</kbd>
            </dt>
            <dd>first / last member in this filter</dd>
            <dt>
              <kbd>/</kbd>
            </dt>
            <dd>focus the search box</dd>
            <dt>
              <kbd>Esc</kbd>
            </dt>
            <dd>leave a text field or close this list</dd>
            <dt>
              <kbd>?</kbd>
            </dt>
            <dd>show or hide this list</dd>
          </dl>
        </details>
      </div>
      <ol ref={listRef} className={styles.list} aria-label="Members">
        {/* One entry per gene: its library reference and any isoform or ortholog member
            are tabs on that entry, not unrelated rows, so the human reference and its
            cyno or mouse ortholog are read side by side. The ← → keys still walk member
            by member through the same order, so nothing is skipped. */}
        {groups.map((g) => {
          const primary = g.members.find((m) => m.candidate_set === "library_reference") ?? g.members[0];
          const onGene = current?.gene_symbol === g.gene_symbol;
          const qUpper = filters.q.trim().toUpperCase();
          const aliasHit =
            qUpper && !g.gene_symbol.toUpperCase().includes(qUpper)
              ? matchingSynonym(synonyms?.[g.gene_symbol], qUpper)
              : null;
          const primaryPicks = memberPickCount(primary);
          return (
            <li key={g.gene_symbol} className={styles.geneGroup}>
              <button
                type="button"
                ref={onGene && current?.member_id === primary.member_id ? activeRowRef : undefined}
                className={current?.member_id === primary.member_id ? styles.rowOn : styles.row}
                onClick={() => onSelect(primary)}
                title={primary.design_id ? `${g.gene_symbol} · CDS ${primary.design_id}` : g.gene_symbol}
              >
                <strong>{g.gene_symbol}</strong>
                {aliasHit ? <span className={styles.muted}>({aliasHit})</span> : null}
                {primaryPicks > 1 ? (
                  <span className={styles.badge} title={`${primaryPicks} ordered tag constructs on this protein`}>
                    {primaryPicks} picks
                  </span>
                ) : null}
                {g.members.length > 1 ? (
                  <span className={styles.badge} title={`${g.members.length} members of this gene in view`}>
                    {g.members.length} forms
                  </span>
                ) : null}
                <span className={styles.rowStatus}>
                  {primary.pick_status.length ? (
                    primary.pick_status
                      .filter((s) => s !== "built")
                      .map((s, i) => <StatusPill key={i} status={s} />)
                  ) : (
                    <span className={styles.muted}>no pick</span>
                  )}
                  {/* One dot per reviewer per scope, so a member whose a2 was
                      rejected and whose a1 passed shows both. The index carries no
                      sites, so the arm is read off the site id. */}
                  {(verdicts.get(primary.design_id ?? "") ?? []).map((r) => {
                    const staleWhy = reviewStaleReason(r, primary, currentLoadVersion);
                    const dotCls = staleWhy ? styles.staleDot : r.verdict === "good" ? styles.goodDot : styles.noDot;
                    const prefix = staleWhy ? `OUT OF DATE (${staleWhy}) · ` : "";
                    return (
                      <span
                        key={r.review_id}
                        className={dotCls}
                        title={`${prefix}${r.reviewer}: ${r.verdict} · ${r.site_id ? armLabel(r.site_id) ?? r.site_id : "the member"}${r.reason ? ` — ${r.reason}` : ""}`}
                      />
                    );
                  })}
                </span>
              </button>
              {g.members.length > 1 ? (
                <div className={styles.memberTabs}>
                  {g.members.map((m) => {
                    const on = current?.member_id === m.member_id;
                    const baseLabel = l1MemberRoleLabel(m);
                    const sameRole = g.members.filter((x) => l1MemberRoleLabel(x) === baseLabel);
                    const roleIdx = sameRole.length > 1 ? sameRole.findIndex((x) => x.member_id === m.member_id) + 1 : 0;
                    const label = roleIdx > 0 ? `${baseLabel} ${roleIdx}` : baseLabel;
                    return (
                      <button
                        key={m.member_id}
                        type="button"
                        ref={on ? activeRowRef : undefined}
                        className={on ? styles.memberTabOn : styles.memberTab}
                        title={`${m.gene_symbol} · ${label}${m.ordered_length_aa ? ` · ${m.ordered_length_aa} aa` : ""}`}
                        onClick={() => onSelect(m)}
                      >
                        {label}
                        {(verdicts.get(m.design_id ?? "") ?? []).map((r) => {
                          const staleWhy = reviewStaleReason(r, m, currentLoadVersion);
                          const dotCls = staleWhy
                            ? styles.staleDot
                            : r.verdict === "good"
                              ? styles.goodDot
                              : styles.noDot;
                          return (
                            <span
                              key={r.review_id}
                              className={dotCls}
                              title={staleWhy ? `OUT OF DATE (${staleWhy})` : undefined}
                            />
                          );
                        })}
                      </button>
                    );
                  })}
                </div>
              ) : null}
            </li>
          );
        })}
        {!visible.length ? <li className={styles.listEmpty}>No member matches these filters.</li> : null}
      </ol>
    </div>
  );
}
