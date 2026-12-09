"use client";

import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import {
  fetchL1Design,
  fetchL1ExternalTagSites,
  fetchL1GeneData,
  fetchL1IndexResult,
  fetchL1InviteIdentity,
  fetchL1Reviews,
  filterIndex,
  groupByGene,
  l1MemberTopology,
  latestVerdicts,
  nextIndexByLetter,
  reviewStaleReason,
  type L1DesignFile,
  type L1ExternalTagSite,
  type L1GeneContext,
  type L1Index,
  type L1IndexMember,
  type L1Reviews,
} from "../../lib/l1-design";
import type { LibraryTopologyRow, SchwekeHomomerLoaderRow } from "../../lib/structure-viewer-types";
import { fetchGeneSynonyms, type SynonymOverlay } from "../../lib/gene-jump-entries";
import {
  API_BASE,
  memberUrlParam,
  readUrl,
  resolveMemberParam,
  store,
  writeUrl,
  type Draft,
  type L1IndexState,
} from "./helpers";
import { L1IndexStatus, WelcomeCard } from "./SiteCards";
import { MemberDetail } from "./MemberDetail";
import { UtilityBar } from "./UtilityBar";
import { MemberSidebar } from "./MemberSidebar";
import { DetailHeader } from "./DetailHeader";
import styles from "./L1Review.module.css";

export { COLORS, formatModelNote, formatSpSource, formatStatusDetailChips, memberPickCount, memberUrlParam, resolveMemberParam, structureTabLabel, type L1IndexState } from "./helpers";
export { L1IndexStatus, RefoldFlagBanner, SiteCard, SpMetricsBox, WelcomeCard } from "./SiteCards";
export { DesignContextCard, ExternalTagSitesTable } from "./ContextTables";
export { ReviewPanel } from "./ReviewPanel";

export function L1Review({ initialIndexState }: { initialIndexState?: L1IndexState } = {}) {
  const [indexState, setIndexState] = useState<L1IndexState>(initialIndexState ?? { kind: "loading" });
  const index: L1Index | null = indexState.kind === "ok" ? indexState.data : null;
  const loadSeqRef = useRef(0);
  const loadIndex = useCallback(() => {
    const seq = ++loadSeqRef.current;
    setIndexState({ kind: "loading" });
    fetchL1IndexResult(API_BASE).then((res) => {
      if (loadSeqRef.current === seq) setIndexState(res);
    });
  }, []);
  const [filters, setFilters] = useState(readUrl);
  const [detail, setDetail] = useState<L1DesignFile | null>(null);
  const [detailError, setDetailError] = useState(false);
  const [detailRetry, setDetailRetry] = useState(0);
  const [reviewer, setReviewer] = useState("");
  const [serverReviews, setServerReviews] = useState<L1Reviews | null>(null);
  const [savedHere, setSavedHere] = useState<L1Reviews>({ reviews: [], alt_tags: [] });
  const detailRef = useRef<HTMLDivElement | null>(null);
  const mobileScrolledMemberRef = useRef<string | null>(null);
  const [drafts, setDrafts] = useState<Record<string, Draft>>({});
  const [topologies, setTopologies] = useState<LibraryTopologyRow[]>([]);
  const [geneContext, setGeneContext] = useState<L1GeneContext | null>(null);
  const [homomer, setHomomer] = useState<SchwekeHomomerLoaderRow | null>(null);
  const [canonicalSequence, setCanonicalSequence] = useState<string | null>(null);
  const [externalTagSites, setExternalTagSites] = useState<L1ExternalTagSite[]>([]);
  const [synonyms, setSynonyms] = useState<SynonymOverlay | null>(null);
  // What the last letter key did, shown for a moment so a key that found nothing is not
  // silent (pressing Z with no Z gene in the filter otherwise looks like a dead page).
  const [letterMsg, setLetterMsg] = useState("");
  const searchRef = useRef<HTMLInputElement | null>(null);
  const activeRowRef = useRef<HTMLButtonElement | null>(null);
  const listRef = useRef<HTMLOListElement | null>(null);
  const [keyHelpOpen, setKeyHelpOpen] = useState(false);

  useEffect(() => {
    let savedReviewer = store.get("l1-review-reviewer");
    let inviteToken = store.get("l1-review-invite");
    let fromInviteUrl = false;
    // Capture an optional magic-link invite code (?k=... or ?invite=...) and/or
    // pre-filled name (?name=... or ?n=...) into localStorage, then strip them from
    // the URL so copied links do not leak the invite token.
    if (typeof window !== "undefined") {
      const sp = new URLSearchParams(window.location.search);
      const urlInvite = (sp.get("k") ?? sp.get("invite") ?? "").trim();
      const urlName = (sp.get("name") ?? sp.get("n") ?? "").trim().slice(0, 80);
      let dirty = false;
      if (urlInvite) {
        inviteToken = urlInvite;
        fromInviteUrl = true;
        store.set("l1-review-invite", urlInvite);
        sp.delete("k");
        sp.delete("invite");
        dirty = true;
      }
      if (urlName) {
        savedReviewer = urlName;
        store.set("l1-review-reviewer", urlName);
        sp.delete("name");
        sp.delete("n");
        dirty = true;
      }
      if (dirty) {
        const nextSearch = sp.toString();
        const nextUrl = `${window.location.pathname}${nextSearch ? `?${nextSearch}` : ""}${window.location.hash}`;
        window.history.replaceState(null, "", nextUrl);
      }
    }
    setReviewer(savedReviewer);
    if (inviteToken) {
      fetchL1InviteIdentity(API_BASE, inviteToken).then((ident) => {
        if (ident?.reviewer && (fromInviteUrl || !savedReviewer.trim())) {
          setReviewer(ident.reviewer);
          store.set("l1-review-reviewer", ident.reviewer);
        }
      });
    }
    loadIndex();
    fetchGeneSynonyms().then((s) => setSynonyms(s));
  }, [loadIndex]);

  const loadReviews = useCallback(async () => {
    const r = await fetchL1Reviews(API_BASE);
    setServerReviews(r && r !== "unauthorized" ? r : null);
  }, []);
  useEffect(() => {
    loadReviews();
  }, [loadReviews]);
  // Design ids this reviewer has saved something on, kept per name in this browser:
  // the Worker's read endpoint is token-gated, so the page cannot ask it.
  const mineKey = `l1-review-mine:${reviewer.trim().toLowerCase()}`;
  const [mineIds, setMineIds] = useState<string[]>([]);
  useEffect(() => {
    if (!reviewer.trim()) return setMineIds([]);
    try {
      setMineIds(JSON.parse(store.get(mineKey) || "[]"));
    } catch {
      setMineIds([]);
    }
  }, [mineKey, reviewer]);
  const onSaved = useCallback(
    (saved: Partial<L1Reviews>) => {
      const ids = [...(saved.reviews ?? []), ...(saved.alt_tags ?? [])].map((r) => r.design_id);
      setMineIds((cur) => {
        const next = [...new Set([...cur, ...ids])];
        store.set(mineKey, JSON.stringify(next));
        return next;
      });
      setSavedHere((cur) => ({
        reviews: [...cur.reviews, ...(saved.reviews ?? [])],
        alt_tags: [...cur.alt_tags, ...(saved.alt_tags ?? [])],
      }));
      loadReviews();
    },
    [loadReviews, mineKey],
  );
  const reviews = useMemo<L1Reviews | null>(() => {
    if (!serverReviews && !savedHere.reviews.length && !savedHere.alt_tags.length) return null;
    const seenR = new Set((serverReviews?.reviews ?? []).map((r) => r.review_id));
    const seenA = new Set((serverReviews?.alt_tags ?? []).map((r) => r.suggestion_id));
    return {
      reviews: [...(serverReviews?.reviews ?? []), ...savedHere.reviews.filter((r) => !seenR.has(r.review_id))],
      alt_tags: [...(serverReviews?.alt_tags ?? []), ...savedHere.alt_tags.filter((r) => !seenA.has(r.suggestion_id))],
    };
  }, [serverReviews, savedHere]);

  const members = index ? index.members : [];
  const currentLoadVersion = index?.load?.load_version ?? null;
  const memberByDesign = useMemo(() => {
    const map = new Map<string, L1IndexMember>();
    for (const m of members) map.set(m.design_id ?? m.member_id, m);
    return map;
  }, [members]);
  const verdicts = useMemo(() => latestVerdicts(reviews?.reviews ?? []), [reviews]);
  const staleDesignIds = useMemo(() => {
    const out = new Set<string>();
    for (const [did, rows] of verdicts.entries()) {
      const m = memberByDesign.get(did);
      if (!m) continue;
      if (rows.some((r) => reviewStaleReason(r, m, currentLoadVersion) != null)) out.add(did);
    }
    return out;
  }, [verdicts, memberByDesign, currentLoadVersion]);
  const reviewedByMe = useMemo(() => {
    const name = reviewer.trim().toLowerCase();
    const freshMine = new Set<string>();
    if (name) {
      for (const [did, rows] of verdicts.entries()) {
        const m = memberByDesign.get(did);
        for (const r of rows) {
          if (r.reviewer.trim().toLowerCase() !== name) continue;
          if (!m || reviewStaleReason(r, m, currentLoadVersion) == null) freshMine.add(did);
        }
      }
      for (const a of reviews?.alt_tags ?? []) {
        if (a.reviewer.trim().toLowerCase() === name) freshMine.add(a.design_id);
      }
    }
    for (const id of mineIds) {
      if (!staleDesignIds.has(id)) freshMine.add(id);
    }
    return freshMine;
  }, [mineIds, reviews, reviewer, verdicts, memberByDesign, currentLoadVersion, staleDesignIds]);
  const facetBase = {
    rung: filters.rung,
    membraneClass: filters.cls,
    status: filters.status,
    query: filters.q,
    sp: filters.sp,
    spConcern: filters.spConcern,
    diff: filters.diff,
    snorkel: filters.snorkel,
    assessment: filters.assessment ?? "", reviewed: filters.rev,
    reviewedByMe,
    staleDesignIds,
    synonyms,
  };
  const visible = useMemo(
    () => filterIndex(members, facetBase),
    // eslint-disable-next-line react-hooks/exhaustive-deps
    [members, filters, reviewedByMe, staleDesignIds, synonyms],
  );
  const current: L1IndexMember | undefined = resolveMemberParam(filters.m, members);
  const pos = current ? visible.findIndex((m) => m.member_id === current.member_id) : -1;

  const update = useCallback((patch: Partial<typeof filters>) => {
    setFilters((f) => ({ ...f, ...patch }));
  }, []);
  const selectMember = useCallback(
    (m: L1IndexMember) => {
      update({ m: memberUrlParam(m, members) });
    },
    [members, update],
  );
  // The URL is written from an effect, not from inside the setFilters updater. React
  // runs an updater during render, and Next patches `history.replaceState`, so writing
  // there made the router set state mid-render — React's "Cannot update a component
  // while rendering a different component" warning, once per keypress now that the
  // arrows drive this.
  useEffect(() => {
    writeUrl(filters);
  }, [filters]);
  const go = useCallback(
    (delta: number) => {
      if (!visible.length) return;
      // One member in view (a search for one gene): say why nothing moved.
      if (visible.length === 1 && pos === 0) {
        setLetterMsg("only one member in this filter — clear the search or filters to step through the rest");
        return;
      }
      const i = pos < 0 ? 0 : (pos + delta + visible.length) % visible.length;
      selectMember(visible[i]);
    },
    [pos, visible, selectMember],
  );
  const goTo = useCallback(
    (i: number) => {
      const m = visible[i];
      if (m) selectMember(m);
    },
    [visible, selectMember],
  );
  const nextUnreviewedIdx = useMemo(() => {
    if (visible.length <= 1) return -1;
    const start = pos >= 0 ? pos : -1;
    for (let step = 1; step <= visible.length; step += 1) {
      const idx = (start + step) % visible.length;
      const m = visible[idx];
      if (current && m.member_id === current.member_id) continue;
      if (!m.design_id || !reviewedByMe.has(m.design_id)) return idx;
    }
    return -1;
  }, [visible, pos, current, reviewedByMe]);
  const goNextAfterSave = useMemo(() => {
    if (visible.length <= 1) return undefined;
    if (nextUnreviewedIdx >= 0) return () => goTo(nextUnreviewedIdx);
    return () => go(1);
  }, [visible.length, nextUnreviewedIdx, goTo, go]);
  const nextAfterSaveLabel = nextUnreviewedIdx >= 0 ? "Next unreviewed →" : "Next member →";
  /** Jump to the next gene starting with `letter`, wrapping; says so when there is none. */
  const jumpToLetter = useCallback(
    (letter: string) => {
      const i = nextIndexByLetter(visible, letter, pos);
      const L = letter.toUpperCase();
      if (i < 0) {
        setLetterMsg(`${L} — no gene in this filter`);
        return;
      }
      setLetterMsg(`${L} → ${visible[i].gene_symbol}`);
      goTo(i);
    },
    [visible, pos, goTo],
  );
  useEffect(() => {
    if (!letterMsg) return;
    const t = setTimeout(() => setLetterMsg(""), 1600);
    return () => clearTimeout(t);
  }, [letterMsg]);

  useEffect(() => {
    if (!current) {
      setDetail(null);
      setDetailError(false);
      setTopologies([]);
      setGeneContext(null);
      setHomomer(null);
      setCanonicalSequence(null);
      setExternalTagSites([]);
      return;
    }
    let live = true;
    const ctl = new AbortController();
    setDetailError(false);
    fetchL1Design(current.gene_symbol, API_BASE).then((d) => {
      if (!live) return;
      setDetail(d);
      setDetailError(!d);
    });
    // Per-residue topologies and surface-biology context live on the gene record, not on
    // the design payload. Fetched once per gene in parallel with the design.
    setTopologies([]);
    setGeneContext(null);
    setHomomer(null);
    setCanonicalSequence(null);
    setExternalTagSites([]);
    fetchL1GeneData(current.gene_symbol, API_BASE, ctl.signal).then(
      ({ topologies: rows, context, homomer: hm, canonicalSequence: seq }) => {
        if (!live) return;
        setTopologies(rows);
        setGeneContext(context);
        setHomomer(hm);
        setCanonicalSequence(seq);
      },
    );
    fetchL1ExternalTagSites(current.gene_symbol, API_BASE, ctl.signal).then((keep) => {
      if (!live) return;
      setExternalTagSites(keep);
    });
    return () => {
      live = false;
      ctl.abort();
    };
  }, [current?.gene_symbol, detailRetry]); // eslint-disable-line react-hooks/exhaustive-deps

  // Fit the list to the window rather than to a guessed `calc(100vh - Nrem)`.
  useEffect(() => {
    const el = listRef.current;
    if (!el) return;
    const fit = () => {
      if (window.innerWidth <= 900) {
        el.style.removeProperty("max-height");
        return;
      }
      const want = Math.max(220, Math.round(window.innerHeight - el.getBoundingClientRect().top - 12));
      if (Math.abs(want - parseFloat(el.style.maxHeight || "0")) > 1) el.style.maxHeight = `${want}px`;
    };
    let raf = 0;
    const scheduleFit = () => {
      if (raf) return;
      raf = window.requestAnimationFrame(() => {
        raf = 0;
        fit();
      });
    };
    fit();
    window.addEventListener("resize", scheduleFit);
    window.addEventListener("scroll", scheduleFit, { passive: true });
    const ro = new ResizeObserver(scheduleFit);
    ro.observe(document.body);
    return () => {
      if (raf) window.cancelAnimationFrame(raf);
      window.removeEventListener("resize", scheduleFit);
      window.removeEventListener("scroll", scheduleFit);
      ro.disconnect();
    };
  }, [index]);

  // Keep the selected row in view when the keys move the selection.
  useEffect(() => {
    const row = activeRowRef.current;
    const box = listRef.current;
    if (!row || !box) return;
    const r = row.getBoundingClientRect();
    const b = box.getBoundingClientRect();
    const pad = 8;
    if (r.top < b.top) box.scrollTop -= b.top - r.top + pad;
    else if (r.bottom > b.bottom) box.scrollTop += r.bottom - b.bottom + pad;
  }, [current?.member_id]);

  // On stacked mobile layouts (<=900px), wait until the selected member's detail mounts
  // (so document height is no longer clamped to the loading placeholder), then scroll the
  // member header cleanly below the sticky Shell nav.
  const loadedMemberId =
    current && detail?.members.some((m) =>
      current.design_id ? m.design_id === current.design_id : m.member_id === current.member_id,
    )
      ? current.member_id
      : null;
  useEffect(() => {
    if (!loadedMemberId || mobileScrolledMemberRef.current === loadedMemberId) return;
    mobileScrolledMemberRef.current = loadedMemberId;
    if (typeof window === "undefined" || !window.matchMedia("(max-width: 900px)").matches) return;
    const raf = window.requestAnimationFrame(() => {
      const el = detailRef.current;
      if (!el) return;
      const stickyH = document.querySelector("header")?.getBoundingClientRect().height ?? 100;
      const targetTop = stickyH + 12;
      const top = el.getBoundingClientRect().top;
      if (top < targetTop - 8 || top > window.innerHeight * 0.45) {
        window.scrollTo({
          top: Math.max(0, window.scrollY + top - targetTop),
          behavior: "smooth",
        });
      }
    });
    return () => window.cancelAnimationFrame(raf);
  }, [loadedMemberId]);

  // A detail from a newer load than the index means a load landed while the page was
  // open: refresh the index so both describe the same library.
  const detailLoad = detail?.load?.load_version;
  const indexLoad = index?.load?.load_version;
  useEffect(() => {
    if (detailLoad && indexLoad && detailLoad !== indexLoad) {
      fetchL1IndexResult(API_BASE).then((res) => {
        if (res.kind === "ok") setIndexState(res);
      });
    }
  }, [detailLoad, indexLoad]);

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      const t = e.target as HTMLElement | null;
      const typing =
        !!t && (t.tagName === "INPUT" || t.tagName === "TEXTAREA" || t.tagName === "SELECT" || t.isContentEditable);
      if (typing) {
        if (e.key === "Escape") t.blur();
        return;
      }
      if (e.metaKey || e.ctrlKey || e.altKey) return;
      if (e.key === "Escape") {
        setKeyHelpOpen(false);
        return;
      }
      if (e.key === "ArrowRight" || e.key === "ArrowDown") {
        e.preventDefault();
        go(1);
        return;
      }
      if (e.key === "ArrowLeft" || e.key === "ArrowUp") {
        e.preventDefault();
        go(-1);
        return;
      }
      if (e.key === "Home") {
        e.preventDefault();
        goTo(0);
        return;
      }
      if (e.key === "End") {
        e.preventDefault();
        goTo(visible.length - 1);
        return;
      }
      if (e.key === "?" || (e.key === "/" && e.shiftKey)) {
        e.preventDefault();
        setKeyHelpOpen((v) => !v);
        return;
      }
      if (e.key === "/") {
        e.preventDefault();
        searchRef.current?.focus();
        searchRef.current?.select();
        return;
      }
      if (/^[a-zA-Z]$/.test(e.key)) {
        e.preventDefault();
        jumpToLetter(e.key);
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [go, goTo, jumpToLetter, visible.length]);

  if (indexState.kind !== "ok" || !index || !index.load) {
    return <L1IndexStatus state={indexState} onRetry={loadIndex} />;
  }

  // Match on design id: member ids are renumbered between loads, design ids are not.
  const member = detail?.members.find((m) =>
    current?.design_id ? m.design_id === current.design_id : m.member_id === current?.member_id,
  );
  const groups = groupByGene(visible);
  // Topology rows are fetched per gene, so every member of the current gene has one and
  // the tab strip can name each proteoform.
  const topoFor = (m: { design_id: string | null; ordered_length_aa: number | null }) =>
    l1MemberTopology(topologies, m);
  // The current gene's members, in browsing order, for the detail panel's tab strip.
  const siblings = current ? (groups.find((g) => g.gene_symbol === current.gene_symbol)?.members ?? []) : [];

  return (
    <div className={styles.app}>
      <UtilityBar
        members={members}
        filters={filters}
        facetBase={facetBase}
        update={update}
        reviewedByMe={reviewedByMe}
        staleDesignIds={staleDesignIds}
        reviews={reviews}
      />

      <div className={styles.split}>
        <MemberSidebar
          searchRef={searchRef}
          listRef={listRef}
          activeRowRef={activeRowRef}
          filters={filters}
          update={update}
          onSelect={selectMember}
          go={go}
          goTo={goTo}
          pos={pos}
          visible={visible}
          groups={groups}
          current={current}
          synonyms={synonyms}
          verdicts={verdicts}
          currentLoadVersion={currentLoadVersion}
          letterMsg={letterMsg}
          keyHelpOpen={keyHelpOpen}
          setKeyHelpOpen={setKeyHelpOpen}
        />

        <div ref={detailRef} className={styles.detail}>
          {current ? (
            <>
              <DetailHeader
                current={current}
                siblings={siblings}
                topoFor={topoFor}
                pos={pos}
                visibleLength={visible.length}
                go={go}
                onSelect={selectMember}
              />
              {member ? (
                <MemberDetail
                  member={member}
                  topologyRow={l1MemberTopology(topologies, member)}
                  geneContext={geneContext}
                  homomer={homomer}
                  canonicalSequence={canonicalSequence}
                  externalTagSites={externalTagSites}
                  loadVersion={index.load.load_version}
                  reviews={reviews}
                  reviewer={reviewer}
                  setReviewer={setReviewer}
                  onNext={goNextAfterSave}
                  nextLabel={nextAfterSaveLabel}
                  drafts={drafts}
                  setDrafts={setDrafts}
                  onSaved={onSaved}
                />
              ) : detailError ? (
                <div className={styles.empty} role="alert">
                  <p>Could not load {current.gene_symbol} from the API.</p>
                  <button type="button" className={styles.primary} onClick={() => setDetailRetry((n) => n + 1)}>
                    Retry
                  </button>
                </div>
              ) : (
                <p className={styles.muted}>Loading {current.gene_symbol}…</p>
              )}
            </>
          ) : (
            <WelcomeCard
              totalMembers={members.length}
              onStart={visible.length ? () => goTo(0) : undefined}
            />
          )}
        </div>
      </div>
    </div>
  );
}
