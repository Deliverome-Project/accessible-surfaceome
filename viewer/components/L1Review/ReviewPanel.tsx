"use client";

import { useCallback, useEffect, useMemo, useRef, useState, type Dispatch, type SetStateAction } from "react";
import {
  PLACEMENT_LABEL,
  l1PrimarySiteSignature,
  l1SiteSignature,
  reviewErrorMessage,
  reviewScopeLabel,
  reviewStaleReason,
  sortSites,
  standingReviewIds,
  submitL1Review,
  type L1AltTagRow,
  type L1Member,
  type L1Placement,
  type L1ReviewRow,
  type L1Reviews,
} from "../../lib/l1-design";
import { API_BASE, COLORS, EMPTY_DRAFT, MODES, formatReviewTimestamp, store, type Draft } from "./helpers";
import styles from "./L1Review.module.css";

export function ReviewPanel({
  member,
  loadVersion,
  reviews,
  reviewer,
  setReviewer,
  onNext,
  nextLabel,
  pickedResidue,
  pickSeq = 0,
  drafts,
  setDrafts,
  onSaved,
}: {
  member: L1Member;
  loadVersion: string;
  reviews: L1Reviews | null;
  reviewer: string;
  setReviewer: (v: string) => void;
  /** Advances to the next unreviewed (or next visible) member after saving a verdict. */
  onNext?: () => void;
  nextLabel?: string;
  pickedResidue: number | null;
  /** Changes on every click on the model, so the same residue clicked twice still lands. */
  pickSeq?: number;
  drafts: Record<string, Draft>;
  setDrafts: Dispatch<SetStateAction<Record<string, Draft>>>;
  onSaved: (saved: Partial<L1Reviews>) => void;
}) {
  // Drafts are held per member for as long as the page is open, rather than cleared when
  // the member changes. Reading a neighbouring member before finishing a sentence is the
  // normal way to answer someone — "is a2 really worse than TFR2's?" — and clearing on
  // member change threw that text away silently.
  //
  // They are owned by `L1Review` and passed in, not held here: stepping to another gene
  // empties `detail` while the next design loads, which unmounts this panel and its
  // parent, so panel-local state cannot survive the very move that loses the text. Only
  // the page component stays mounted across it.
  const key = member.design_id ?? member.member_id;
  const [msg, setMsg] = useState<{ ok: boolean; text: string } | null>(null);
  const [saving, setSaving] = useState(false);
  const [commentOpen, setCommentOpen] = useState(false);
  const [nameNeedsAttention, setNameNeedsAttention] = useState(false);
  const [honeypot, setHoneypot] = useState("");
  const nameInputRef = useRef<HTMLInputElement | null>(null);
  const commentRef = useRef<HTMLTextAreaElement | null>(null);
  const residueRef = useRef<HTMLInputElement | null>(null);
  const draft = drafts[key] ?? EMPTY_DRAFT;
  const patch = useCallback(
    (p: Partial<Draft>) => setDrafts((d) => ({ ...d, [key]: { ...(d[key] ?? EMPTY_DRAFT), ...p } })),
    [key, setDrafts],
  );
  const setAlt = useCallback(
    (p: Partial<Draft["alt"]>) =>
      setDrafts((d) => {
        const cur = d[key] ?? EMPTY_DRAFT;
        return { ...d, [key]: { ...cur, alt: { ...cur.alt, ...p } } };
      }),
    [key, setDrafts],
  );
  // The save message belongs to the member it was about; the draft text does not.
  useEffect(() => {
    setMsg(null);
    setNameNeedsAttention(false);
  }, [key]);
  // Deps stay on `pickedResidue` alone, and the member is read through a ref: with `key`
  // in the deps this would re-run on a member change, while the parent has not yet reset
  // the pick to null, and write the old member's residue into the new member's draft.
  // Clicking a residue on the structure is a suggestion, so it also picks that mode.
  const keyRef = useRef(key);
  keyRef.current = key;
  useEffect(() => {
    if (pickedResidue == null) return;
    const k = keyRef.current;
    setDrafts((d) => {
      const cur = d[k] ?? EMPTY_DRAFT;
      return { ...d, [k]: { ...cur, mode: "alt", alt: { ...cur.alt, residue: String(pickedResidue) } } };
    });
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [pickedResidue, pickSeq]);

  const sites = useMemo(() => sortSites(member.sites), [member.sites]);
  // "This site" by default: the verdict is on the tag site we plan to use.
  const defaultSite = sites.find((s) => s.is_primary)?.site_id ?? "";
  const siteId = draft.siteId ?? defaultSite;
  // Real cassettes this member's sites carry; no free text.
  const cassettes = useMemo(
    () => [...new Set(sites.map((s) => s.cassette).filter((c): c is string => !!c))].sort(),
    [sites],
  );
  const name = reviewer.trim();
  const mine = (reviews?.reviews ?? []).filter((r) => r.design_id === member.design_id);
  const alts = (reviews?.alt_tags ?? []).filter((r) => r.design_id === member.design_id);
  const standing = useMemo(() => standingReviewIds(reviews?.reviews ?? []), [reviews]);
  const staleStandingReasons = useMemo(() => {
    const reasons = new Set<string>();
    for (const r of mine) {
      if (!standing.has(r.review_id)) continue;
      const why = reviewStaleReason(r, member, loadVersion);
      if (why) reasons.add(why);
    }
    return [...reasons];
  }, [mine, standing, member, loadVersion]);
  const fieldId = `l1-review-${key}`;

  function problem(): string | null {
    if (!name) return "Add your name above first.";
    if (draft.mode === "no" && !draft.reason.trim()) return "Say what is wrong in the comment.";
    if (draft.mode === "alt") {
      if (draft.alt.residue === "") return "Give the residue the tag goes after, or click one on the structure.";
    }
    return null;
  }

  async function submit() {
    if (!draft.mode || saving || !member.design_id) return;
    const p = problem();
    if (p) {
      setMsg({ ok: false, text: p });
      if (!name) {
        setNameNeedsAttention(true);
        nameInputRef.current?.focus();
      } else if (draft.mode === "no" && !draft.reason.trim()) commentRef.current?.focus();
      else if (draft.mode === "alt" && draft.alt.residue === "") residueRef.current?.focus();
      return;
    }
    setNameNeedsAttention(false);
    const primarySig = l1PrimarySiteSignature(sites);
    const inviteToken = store.get("l1-review-invite");
    const isPublic = draft.isPublic !== false;
    const base = {
      reviewer: name, member_id: member.member_id, design_id: member.design_id, gene_symbol: member.gene_symbol,
      sequence_sha256: member.sequence_sha256 ?? null, load_version: loadVersion,
      is_public: isPublic,
      ...(honeypot ? { website: honeypot } : {}),
    };
    const reason = draft.reason.trim() || null;
    setSaving(true);
    try {
      if (draft.mode === "alt") {
        const residue = draft.alt.residue === "" ? null : Number(draft.alt.residue);
        const placement: L1Placement =
          residue === 0
            ? "n_term"
            : residue != null && member.ordered_length_aa != null && residue >= member.ordered_length_aa
              ? "c_term"
              : "internal";
        const cassette = draft.alt.cassette || null;
        const r = await submitL1Review(API_BASE, {
          ...base, kind: "alt_tag", placement, insert_after_residue: residue,
          cassette_variant: cassette, reason, site_signature: primarySig,
        }, inviteToken);
        if (!r.ok) return setMsg({ ok: false, text: `Not saved: ${reviewErrorMessage(r.error)}` });
        const row: L1AltTagRow = {
          suggestion_id: r.id, created_at: r.created_at, ...base, design_id: member.design_id,
          insert_after_residue: residue, placement, cassette_variant: cassette, reason,
          site_signature: primarySig, is_public: isPublic ? 1 : 0,
        };
        patch({ mode: "", reason: "", alt: EMPTY_DRAFT.alt });
        setMsg({
          ok: true,
          text: isPublic ? "Saved (shared publicly)." : "Saved privately (Deliverome team only).",
        });
        onSaved({ alt_tags: [row] });
        return;
      }
      const v = draft.mode;
      const site = siteId || null; // "" is the member as a whole, stored as NULL
      const targetSite = site ? sites.find((s) => s.site_id === site) : undefined;
      const siteSig = targetSite ? l1SiteSignature(targetSite) : primarySig;
      const r = await submitL1Review(API_BASE, {
        ...base, kind: "verdict", verdict: v, reason, site_id: site, site_signature: siteSig,
      }, inviteToken);
      if (!r.ok) return setMsg({ ok: false, text: `Not saved: ${reviewErrorMessage(r.error)}` });
      const row: L1ReviewRow = {
        review_id: r.id, created_at: r.created_at, ...base, design_id: member.design_id,
        site_id: site, verdict: v, reason, site_signature: siteSig, is_public: isPublic ? 1 : 0,
      };
      patch({ mode: "", reason: "" });
      const about = reviewScopeLabel(site, sites, member.ordered_length_aa);
      setMsg({
        ok: true,
        text: `Saved ${isPublic ? "(public)" : "(private)"} — ${v === "good" ? "Looks right" : "Concern"} on ${about}.`,
      });
      onSaved({ reviews: [row] });
    } finally {
      setSaving(false);
    }
  }

  const submitRef = useRef(submit);
  submitRef.current = submit;
  const draftModeRef = useRef(draft.mode);
  draftModeRef.current = draft.mode;

  // Fast verdict shortcuts without colliding with A–Z gene jumping:
  // `=` / `+` = Site looks right, `-` = Concern (focuses comment), `.` = Suggest another site,
  // and ⌘/Ctrl + Enter submits from anywhere once a verdict is selected.
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Enter" && (e.metaKey || e.ctrlKey)) {
        if (draftModeRef.current) {
          e.preventDefault();
          submitRef.current();
        }
        return;
      }
      const t = e.target as HTMLElement | null;
      if (t && (t.tagName === "INPUT" || t.tagName === "TEXTAREA" || t.tagName === "SELECT" || t.isContentEditable)) return;
      if (e.metaKey || e.ctrlKey || e.altKey) return;
      if (e.key === "=" || e.key === "+") {
        e.preventDefault();
        patch({ mode: draftModeRef.current === "good" ? "" : "good" });
        setMsg(null);
      } else if (e.key === "-") {
        e.preventDefault();
        const next = draftModeRef.current === "no" ? "" : "no";
        patch({ mode: next });
        setMsg(null);
        if (next === "no") window.setTimeout(() => commentRef.current?.focus(), 0);
      } else if (e.key === ".") {
        e.preventDefault();
        const next = draftModeRef.current === "alt" ? "" : "alt";
        patch({ mode: next });
        setMsg(null);
        if (next === "alt") window.setTimeout(() => residueRef.current?.focus(), 0);
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [patch]);

  const placeholder =
    draft.mode === "good" ? "Anything to add? (optional)"
      : draft.mode === "alt" ? "Why this site instead? (optional)"
        : "What should change, and why?";

  return (
    <section className={styles.review} aria-label="Review">
      {/* Not "your review": the list below carries every reviewer's rows, which is what
          makes answering someone else's point possible at all. */}
      <div className={styles.reviewHead}>
        <h3 className={styles.h3}>Review</h3>
        <label className={styles.inlineName} htmlFor={`${fieldId}-name`}>
          <span>Your name</span>
          <input
            ref={nameInputRef}
            id={`${fieldId}-name`}
            type="text"
            className={nameNeedsAttention && !name ? styles.inlineNameError : undefined}
            aria-invalid={nameNeedsAttention && !name ? true : undefined}
            value={reviewer}
            maxLength={80}
            autoComplete="name"
            placeholder="Add your name"
            title="Shown with each review; saved in this browser"
            onChange={(e) => {
              const v = e.target.value;
              setReviewer(v);
              store.set("l1-review-reviewer", v);
              if (v.trim()) setNameNeedsAttention(false);
            }}
          />
        </label>
      </div>
      {staleStandingReasons.length > 0 ? (
        <p className={styles.staleBanner} role="status">
          <strong>Previous review is out of date</strong> ({staleStandingReasons.join("; ")}) — please re-review the current construct.
        </p>
      ) : null}
      {/* Toggle buttons, not radios: a focused radio takes the arrow keys, which left a
          reviewer pressing → to change member and changing the verdict instead. */}
      <div className={styles.verdictRow}>
        <div className={styles.segmented} role="group" aria-label="Your verdict">
          {MODES.map((m) => {
            const on = draft.mode === m.value;
            const tone = m.value === "good" ? styles.segGood : m.value === "no" ? styles.segNo : "";
            return (
              <button
                key={m.value}
                type="button"
                aria-pressed={on}
                className={on ? `${styles.segOn} ${tone}` : styles.seg}
                title={`${m.label} (shortcut: ${m.key})`}
                onClick={() => {
                  const next = on ? "" : m.value;
                  patch({ mode: next });
                  setMsg(null);
                  if (next === "no") window.setTimeout(() => commentRef.current?.focus(), 0);
                  else if (next === "alt") window.setTimeout(() => residueRef.current?.focus(), 0);
                }}
              >
                {m.label} <kbd className={styles.segKey}>{m.key}</kbd>
              </button>
            );
          })}
        </div>
        {(draft.mode === "good" || draft.mode === "no") && sites.length > 1 ? (
          // A verdict on one arm rather than on the member: the r2 agent round rejects
          // arms, not members, so "a2 is in the pore, a1 and a3 are fine" needs somewhere to go.
          <label className={styles.scope}>
            tag site
            <select value={siteId} onChange={(e) => patch({ siteId: e.target.value })}>
              {sites.map((s) => (
                <option key={s.site_id} value={s.site_id}>
                  {reviewScopeLabel(s.site_id, sites, member.ordered_length_aa)}
                </option>
              ))}
              <option value="">the member as a whole</option>
            </select>
          </label>
        ) : null}
      </div>
      {draft.mode === "alt" ? (
        <div className={styles.altGrid}>
          <label>
            after residue (ordered-protein numbering)
            <span className={styles.altInputRow}>
              <input
                ref={residueRef}
                type="number"
                min={0}
                max={member.ordered_length_aa ?? undefined}
                step={1}
                value={draft.alt.residue}
                onChange={(e) => setAlt({ residue: e.target.value.replace(/[^0-9]/g, "") })}
                aria-describedby={`${fieldId}-residue-help`}
              />
              {draft.alt.residue !== "" ? (
                <button
                  type="button"
                  className={styles.clearBtn}
                  onClick={() => setAlt({ residue: "" })}
                  aria-label="Clear suggested residue"
                >
                  Clear
                </button>
              ) : null}
            </span>
            <span id={`${fieldId}-residue-help`} className={styles.help}>
              or click a residue on the structure or topology bar
              {member.ordered_length_aa ? ` · 0–${member.ordered_length_aa}` : ""}
            </span>
          </label>
          {cassettes.length > 1 ? (
            <label>
              cassette
              <select value={draft.alt.cassette} onChange={(e) => setAlt({ cassette: e.target.value })}>
                <option value="">same as the current pick</option>
                {cassettes.map((c) => <option key={c} value={c}>{c}</option>)}
              </select>
            </label>
          ) : null}
        </div>
      ) : null}
      <textarea
        ref={commentRef}
        id={`${fieldId}-comment`}
        className={styles.reason}
        aria-label="Comment"
        placeholder={placeholder}
        value={draft.reason}
        onChange={(e) => patch({ reason: e.target.value })}
        onFocus={() => setCommentOpen(true)}
        onBlur={() => setCommentOpen(false)}
        // One line until it is used: open while focused or holding text.
        rows={commentOpen || draft.reason ? 3 : 1}
      />
      <input
        type="text"
        name="website"
        value={honeypot}
        onChange={(e) => setHoneypot(e.target.value)}
        tabIndex={-1}
        autoComplete="off"
        aria-hidden="true"
        style={{ position: "absolute", left: "-9999px", width: 1, height: 1, opacity: 0 }}
      />
      <label className={styles.publicCheck}>
        <input
          type="checkbox"
          checked={draft.isPublic !== false}
          onChange={(e) => patch({ isPublic: e.target.checked })}
        />
        <span>
          Share my review publicly on this protein{" "}
          <span className={styles.muted}>(uncheck to keep private to the Deliverome team)</span>
        </span>
      </label>
      <div className={styles.submitRow}>
        <button type="button" className={styles.primary} disabled={!draft.mode || saving} onClick={submit}>
          {saving ? "Saving…" : "Submit"}
        </button>
        {!name ? (
          <span className={styles.help}>Add your name above to submit</span>
        ) : (
          <span className={styles.help}>
            {draft.mode ? "⌘/Ctrl + Enter to submit" : "Choose a verdict (= / - / .) to submit"}
          </span>
        )}
        {msg ? (
          <span className={msg.ok ? styles.saved : styles.error} role={msg.ok ? "status" : "alert"}>
            {msg.text}
          </span>
        ) : null}
        {msg?.ok && onNext ? (
          <button type="button" className={styles.nextBtn} onClick={onNext}>
            {nextLabel ?? "Next unreviewed →"}
          </button>
        ) : null}
      </div>
      {mine.length || alts.length ? (
        <div className={styles.history}>
          <h4 className={styles.h4}>Reviews &amp; notes for this member</h4>
          <ul className={styles.historyList}>
            {mine.map((r) => {
              const isStanding = standing.has(r.review_id);
              const staleWhy = reviewStaleReason(r, member, loadVersion);
              const cls = !isStanding ? styles.superseded : staleWhy ? styles.staleRow : undefined;
              const verdictLabel = r.verdict === "good" ? "Site looks right" : "Concern";
              const isPrivate = r.is_public === 0 || r.is_public === false;
              return (
                <li key={r.review_id} className={cls}>
                  <span className={r.verdict === "good" ? styles.goodText : styles.noText}>{verdictLabel}</span>
                  {isPrivate ? <>{" "}<span className={styles.privateBadge}>private</span></> : null}
                  {staleWhy ? (
                    <>
                      {" "}
                      <span className={styles.staleBadge} title={staleWhy}>out of date: {staleWhy}</span>
                    </>
                  ) : null}
                  {" · "}
                  {reviewScopeLabel(r.site_id, sites, member.ordered_length_aa)}
                  {" · "}
                  <strong>{r.reviewer}</strong>
                  {" · "}
                  <time className={styles.muted} dateTime={r.created_at} title={r.created_at}>
                    {formatReviewTimestamp(r.created_at)}
                  </time>
                  {isStanding ? "" : " · superseded"}
                  {r.reason ? <span className={styles.historyNote}>{r.reason}</span> : null}
                </li>
              );
            })}
            {alts.map((a) => {
              const where =
                a.insert_after_residue != null
                  ? `Suggested after ${a.insert_after_residue}`
                  : `Suggested ${PLACEMENT_LABEL[a.placement]}`;
              const isPrivate = a.is_public === 0 || a.is_public === false;
              return (
                <li key={a.suggestion_id}>
                  <span className={styles.swatch} style={{ background: COLORS.suggestion }} />
                  <strong>{where}</strong>
                  {a.cassette_variant ? ` (${a.cassette_variant})` : ""}
                  {isPrivate ? <>{" "}<span className={styles.privateBadge}>private</span></> : null}
                  {" · "}
                  <strong>{a.reviewer}</strong>
                  {" · "}
                  <time className={styles.muted} dateTime={a.created_at} title={a.created_at}>
                    {formatReviewTimestamp(a.created_at)}
                  </time>
                  {a.reason ? <span className={styles.historyNote}>{a.reason}</span> : null}
                </li>
              );
            })}
          </ul>
        </div>
      ) : null}
    </section>
  );
}
