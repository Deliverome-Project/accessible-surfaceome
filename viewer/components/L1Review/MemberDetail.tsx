"use client";

import {
  useCallback,
  useEffect,
  useMemo,
  useRef,
  useState,
  type Dispatch,
  type KeyboardEvent as ReactKeyboardEvent,
  type SetStateAction,
} from "react";
import {
  SP_LABEL,
  siteDisplayArm,
  curatedContactsAlign,
  currentMemberModels,
  fetchCuratedContacts,
  l1ModelMap,
  l1ResidueSegments,
  l1StructureUrl,
  memberSp,
  memberToModel,
  modelToMember,
  renderableExternalTagSites,
  sortSites,
  uniprotDiffLines,
  uniprotDiffers,
  visibleContacts,
  type CuratedContacts as CuratedContactsData,
  type L1ExternalTagSite,
  type L1GeneContext,
  type L1Member,
  type L1Reviews,
  type L1Structure,
} from "../../lib/l1-design";
import type { LibraryTopologyRow, SchwekeHomomerLoaderRow } from "../../lib/structure-viewer-types";
import { InfoTip } from "../InfoTip/InfoTip";
import { L1TopologyStrip, insertFlags } from "./L1TopologyStrip";
import type { L1Mark } from "./L1Structure3D";
import { SiteCard, SpMetricsBox } from "./SiteCards";
import { ContactsTable, CuratedContacts, DesignContextCard, ExternalTagSitesTable } from "./ContextTables";
import { ReviewPanel } from "./ReviewPanel";
import { StructurePane, HOMOMER_TAB_ID } from "./StructurePane";
import { COLORS, contactColor, formatSiteReason, formatSpSource, memberChipText, siteColor, suggestionOwnerLabel, type Draft } from "./helpers";
import styles from "./L1Review.module.css";

export function MemberDetail({
  member,
  topologyRow,
  geneContext,
  homomer = null,
  canonicalSequence = null,
  externalTagSites,
  loadVersion,
  reviews,
  reviewer,
  setReviewer,
  onNext,
  nextLabel,
  drafts,
  setDrafts,
  onSaved,
}: {
  member: L1Member;
  topologyRow: LibraryTopologyRow | null;
  geneContext: L1GeneContext | null;
  homomer?: SchwekeHomomerLoaderRow | null;
  canonicalSequence?: string | null;
  externalTagSites: readonly L1ExternalTagSite[];
  loadVersion: string;
  reviews: L1Reviews | null;
  reviewer: string;
  setReviewer: (v: string) => void;
  onNext?: () => void;
  nextLabel?: string;
  drafts: Record<string, Draft>;
  setDrafts: Dispatch<SetStateAction<Record<string, Draft>>>;
  onSaved: (saved: Partial<L1Reviews>) => void;
}) {
  const sites = sortSites(member.sites);
  // Current-pick fold(s) first and open by default, then native; earlier/unlisted sweep
  // refolds are excluded altogether.
  const models = useMemo(
    () => currentMemberModels(member.structures, member.sites),
    [member.structures, member.sites],
  );
  const tabRefs = useRef<(HTMLButtonElement | null)[]>([]);
  const [modelId, setModelId] = useState<string>("");
  const [showAlts, setShowAlts] = useState(false);
  const [showExternalTags, setShowExternalTags] = useState(true);
  const [showContacts, setShowContacts] = useState(false);
  const [showHidden, setShowHidden] = useState(false);
  const [showOverlay, setShowOverlay] = useState(false);
  // A residue clicked on either model, as {r, n}: n changes on every click so clicking
  // the same residue again (after typing another) still reaches the review card.
  const [picked, setPicked] = useState<{ r: number; n: number } | null>(null);
  // The arm being looked at (clicked on the strip or a tag-site card).
  const [focusSite, setFocusSite] = useState<string | null>(null);
  const [resetSeq, setResetSeq] = useState(0);
  const [curated, setCurated] = useState<CuratedContactsData | null | "loading">(null);
  const acc = member.uniprot_acc && /^[A-Z0-9]{6,10}$/.test(member.uniprot_acc) ? member.uniprot_acc : null;
  useEffect(() => {
    if (!acc) {
      setCurated(null);
      return;
    }
    const ctl = new AbortController();
    setCurated("loading");
    fetchCuratedContacts(acc, ctl.signal).then((g) => !ctl.signal.aborted && setCurated(g));
    return () => ctl.abort();
  }, [acc]);
  const curatedGene: CuratedContactsData | null = curated && curated !== "loading" ? curated : null;
  const curatedAligned = curatedContactsAlign(member.sequence_sha256, curatedGene?.reference_sequence_sha256);
  useEffect(() => {
    setModelId(models[0]?.structure_id ?? "");
    setPicked(null);
    setFocusSite(null);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [member.member_id]);
  const activeHomomer = member.species === "human" ? homomer : null;
  const homomerActive = !!(activeHomomer && modelId === HOMOMER_TAB_ID);
  const tabIds = useMemo(
    () => [...models.map((m) => m.structure_id), ...(activeHomomer ? [HOMOMER_TAB_ID] : [])],
    [models, activeHomomer],
  );
  const model: L1Structure | undefined = homomerActive
    ? undefined
    : models.find((m) => m.structure_id === modelId) ?? models[0];
  const url = homomerActive ? activeHomomer.pdb_url : model ? l1StructureUrl(model) : null;
  const offset = model?.kind === "native" ? model.residue_offset ?? 0 : 0;
  const nativeModel = models.find((m) => m.kind === "native");
  const nativeUrl = nativeModel ? l1StructureUrl(nativeModel) : null;

  // Marks are placed through the model's own residue map, so picks, the focused arm and
  // the reviewer's suggestion show on the fold as well as on the native model.
  // Contacts stay on the native model, whose numbering is the member's own.
  const segments = homomerActive ? null : model ? l1ResidueSegments(member, model) : null;
  const toModel = (r: number) => (homomerActive ? r : memberToModel(r, segments));
  const canOverlay = !!(!homomerActive && model?.kind === "tagged" && nativeModel && nativeUrl && segments?.length);
  const overlayPairs = useMemo<[number, number][] | null>(() => {
    if (!showOverlay || !canOverlay || !segments || !nativeModel) return null;
    const natOff = nativeModel.residue_offset ?? 0;
    const pairs: [number, number][] = [];
    for (const seg of segments) {
      for (let r = seg.unpLo; r <= seg.unpHi; r += 1) {
        pairs.push([r + natOff, r + seg.offset]);
      }
    }
    return pairs.length >= 3 ? pairs : null;
  }, [showOverlay, canOverlay, segments, nativeModel]);
  const draftKey = member.design_id ?? member.member_id;
  const draft = drafts[draftKey];
  const suggested =
    draft?.mode === "alt" && draft.alt.residue !== "" && Number.isFinite(Number(draft.alt.residue))
      ? Number(draft.alt.residue)
      : null;
  const clearSuggested = useCallback(() => {
    setPicked(null);
    setDrafts((d) => {
      const cur = d[draftKey];
      if (!cur) return d;
      return { ...d, [draftKey]: { ...cur, alt: { ...cur.alt, residue: "" } } };
    });
  }, [draftKey, setDrafts]);
  const differs = uniprotDiffers(member);
  const externalAligned = differs === false;
  const homomerMarksAligned = !!(homomerActive && externalAligned);
  const allowContactsOnModel = !!(segments || homomerMarksAligned);
  const marks: L1Mark[] = [];
  if (allowContactsOnModel) {
    if (showContacts && curatedAligned && curatedGene) {
      for (const c of curatedGene.sites) {
        const partner = c.partner_label ?? c.partner;
        const hover = `curated contact${partner ? `: ${partner}` : ""}${c.source ? ` (${c.source})` : ""}`;
        for (const p of c.positions ?? []) {
          const resi = toModel(p);
          if (resi != null) marks.push({ resi, color: COLORS.curated, radius: 2.8, stick: true, hover });
        }
      }
    }
    if (showContacts) {
      for (const c of visibleContacts(member.contacts ?? [], showHidden)) {
        const resi = toModel(c.residue);
        const kind =
          c.source === "uniprot_binding"
            ? "UniProt binding site"
            : c.confidence_tier === "lower"
              ? "lit contact (model)"
              : "lit contact";
        const hover = `${kind}${c.ligands ? `: ${c.ligands}` : ""}`;
        if (resi != null) marks.push({ resi, color: contactColor(c), radius: 2.8, stick: true, hover });
      }
    }
  }
  const renderableExternal = useMemo(
    () =>
      externalAligned && member.ordered_length_aa
        ? renderableExternalTagSites(externalTagSites, member.ordered_length_aa)
        : [],
    [externalAligned, externalTagSites, member.ordered_length_aa],
  );
  // External literature & Tedman screen-validated tag sites (drawn before current picks so
  // the primary pick sphere stays prominent when they share a residue).
  if (allowContactsOnModel && showExternalTags && renderableExternal.length) {
    for (const ext of renderableExternal) {
      const resi = toModel(ext.residue);
      if (resi == null) continue;
      marks.push({
        resi,
        color: ext.isTedman ? COLORS.tedman : COLORS.litTag,
        radius: ext.isTedman ? 2.8 : 2.6,
        label: ext.isTedman ? `Tedman 2026 ${ext.tagType}` : `lit ${ext.tagType}`,
        hover: ext.isTedman
          ? `Tedman et al. 2026 (${ext.tagType}, res ${ext.residue})`
          : `literature-validated tag (${ext.tagType}, after ${ext.residue})`,
      });
    }
  }
  // Alternatives first, current picks last: when both name the same residue, the current
  // pick must be the sphere you see. The focused arm goes on top, larger and labelled.
  for (const s of [...sites].reverse()) {
    if (s.insert_after_residue == null || s.insert_after_residue < 1) continue;
    if (s.is_primary === false && !showAlts && s.site_id !== focusSite) continue;
    const resi = toModel(s.insert_after_residue);
    if (resi == null) continue;
    const on = s.site_id === focusSite;
    const pick = siteDisplayArm(s.site_id, sites);
    marks.push({
      resi,
      color: siteColor(s, sites),
      radius: on ? 4.2 : s.is_primary === false ? 2.4 : 3.2,
      label:
        on || s.is_primary !== false
          ? `${pick ? `${pick} ` : ""}${s.residue_before ?? ""}${s.insert_after_residue}`
          : undefined,
      hover: `${s.is_primary !== false ? (pick ? `tag ${pick}` : "tag pick") : "alt site"} (after ${s.insert_after_residue})`,
    });
  }
  const ownerLabel = suggestionOwnerLabel(reviewer);
  if (suggested != null) {
    const resi = toModel(suggested);
    if (resi != null) marks.push({ resi, color: COLORS.suggestion, radius: 3.0, label: `${ownerLabel}: after ${suggested}` });
  }
  const span: [number, number] | null =
    model?.kind === "native" && member.ordered_length_aa ? [offset + 1, offset + member.ordered_length_aa] : null;
  const cassette: [number, number] | null =
    model?.kind === "tagged" &&
    model.cassette_first_model_residue != null &&
    model.cassette_last_model_residue != null
      ? [model.cassette_first_model_residue, model.cassette_last_model_residue]
      : null;

  // Number keys switch the structure view (1 = fold, 2 = native, ...) from anywhere on the
  // page, except while typing, so a reviewer never has to reach for the mouse.
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      const t = e.target as HTMLElement | null;
      if (t && (t.tagName === "INPUT" || t.tagName === "TEXTAREA" || t.tagName === "SELECT" || t.isContentEditable)) return;
      if (e.metaKey || e.ctrlKey || e.altKey) return;
      if (e.key === "0") {
        e.preventDefault();
        setResetSeq((n) => n + 1);
        return;
      }
      const i = /^[1-9]$/.test(e.key) ? Number(e.key) - 1 : -1;
      if (i < 0 || i >= tabIds.length) return;
      e.preventDefault();
      setModelId(tabIds[i]);
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [tabIds]);

  // Inside the focused tab strip the arrows move between views (and do not step to the
  // next member, which the page-level arrows otherwise do).
  const onTabKey = (e: ReactKeyboardEvent<HTMLDivElement>) => {
    const activeId = homomerActive ? HOMOMER_TAB_ID : model?.structure_id;
    const cur = tabIds.findIndex((id) => id === activeId);
    let next = -1;
    // Up / down only: left / right always step to the next member, even with a view
    // tab focused (clicking a tab used to capture them, which read as "arrows broken").
    if (e.key === "ArrowDown") next = (cur + 1) % tabIds.length;
    else if (e.key === "ArrowUp") next = (cur - 1 + tabIds.length) % tabIds.length;
    else if (e.key === "Home") next = 0;
    else if (e.key === "End") next = tabIds.length - 1;
    if (next < 0) return;
    e.preventDefault();
    e.stopPropagation();
    setModelId(tabIds[next]);
    tabRefs.current[next]?.focus();
  };

  const pick = useCallback(
    (resi: number) => {
      const r = modelToMember(resi, segments);
      if (r != null && r >= 0) setPicked({ r, n: Date.now() });
    },
    // segments is rebuilt each render from model + member; key on what it depends on.
    // eslint-disable-next-line react-hooks/exhaustive-deps
    [model?.structure_id, member.member_id],
  );

  // Focusing an arm the current view does not carry (an Igk swap's site is not in the
  // fold) switches to the native model, where every member residue is drawn. Only at
  // the moment of focusing: pressing 1 afterwards still shows the fold.
  const showSite = (siteId: string) => {
    if (focusSite === siteId) return setFocusSite(null);
    setFocusSite(siteId);
    const f = sites.find((x) => x.site_id === siteId);
    if (f?.insert_after_residue != null && f.insert_after_residue >= 1 && toModel(f.insert_after_residue) == null) {
      const native = models.find((m) => m.kind === "native");
      if (native) setModelId(native.structure_id);
    }
  };

  const topology = topologyRow?.per_residue_topology ?? "";
  const flags = insertFlags(sites, member.ordered_length_aa);
  const modelMap = topology && model ? l1ModelMap(member, model, topology) : null;
  const sp = memberSp(member, topology || null);
  const spWhy = formatSiteReason(sp.why);
  const spSource = formatSpSource(sp.source, spWhy);
  const pickLeader = sites.find((s) => s.is_primary !== false)?.leader ?? null;
  const diffLines = uniprotDiffLines(member.uniprot_diff ?? []);
  const curatedPositions = useMemo(() => {
    const set = new Set<number>();
    if (curatedAligned && curatedGene) {
      for (const c of curatedGene.sites) for (const p of c.positions ?? []) set.add(p);
    }
    return set;
  }, [curatedAligned, curatedGene]);

  return (
    <div className={styles.detailBody}>
      <div className={styles.topGrid}>
        <div className={styles.topLeft}>
          {/* What the construct does at the N-terminus and how the ordered protein compares
              with UniProt: the two facts a reviewer otherwise has to reconstruct. */}
          <dl className={styles.facts}>
            <dt>N-terminus</dt>
            <dd>
              {sp.status ? <span className={styles.spTag}>{SP_LABEL[sp.status]}</span> : null} {sp.text}
              {spSource ? <span className={styles.muted}> · from {spSource}</span> : null}
              {spWhy ? <span className={styles.spWhy}>{spWhy}</span> : null}
              {member.sp_metrics ? <SpMetricsBox metrics={member.sp_metrics} /> : null}
            </dd>
            <dt>UniProt</dt>
            <dd>
              {member.uniprot_canonical_acc || member.uniprot_acc ? (
                <a
                  href={`https://www.uniprot.org/uniprotkb/${member.uniprot_canonical_acc ?? member.uniprot_acc}/entry`}
                  target="_blank"
                  rel="noreferrer"
                >
                  {member.uniprot_canonical_acc ?? member.uniprot_acc}
                </a>
              ) : (
                "no accession"
              )}
              {member.uniprot_canonical_length ? ` · canonical ${member.uniprot_canonical_length} aa` : ""}
              {member.ordered_length_aa ? ` · ordered ${member.ordered_length_aa} aa` : ""}
              {differs === null ? null : differs ? (
                <>
                  {" · "}
                  <strong>differs from the canonical</strong>
                  {diffLines.length ? (
                    <ul className={styles.diffList}>
                      {diffLines.slice(0, 8).map((l, i) => (
                        <li key={i}>{l}</li>
                      ))}
                      {diffLines.length > 8 ? <li className={styles.muted}>+{diffLines.length - 8} more</li> : null}
                    </ul>
                  ) : null}
                </>
              ) : (
                " · identical to the canonical"
              )}
            </dd>
          </dl>
          {topology ? (
            <L1TopologyStrip
              topology={topology}
              sp={sp.band ? { ...sp.band, label: sp.text } : null}
              flags={flags}
              gene={member.gene_symbol}
              variantLabel={memberChipText(member, topologyRow)}
              nAlternatives={sites.filter((s) => s.is_primary === false).length}
              focusSiteId={focusSite}
              onFlagClick={showSite}
              onPickResidue={(r) => setPicked({ r, n: Date.now() })}
              suggestedResidue={suggested}
              reviewerName={ownerLabel}
              onClearSuggested={suggested != null ? clearSuggested : undefined}
            />
          ) : null}
          {member.proteoform?.decision ? (
            member.candidate_set === "giant_truncation" || member.proteoform.decision === "ectodomain truncation" ? (
              <p className={styles.caveat}>
                <strong>
                  Ectodomain truncation
                  {member.proteoform.target ? ` — ${member.proteoform.target}` : ""}
                </strong>
                {member.proteoform.reason ? `: ${member.proteoform.reason}` : ""}
              </p>
            ) : (
              <p className={styles.caveat}>
                <strong>Proteoform audit: {member.proteoform.decision}</strong>
                {member.proteoform.target ? ` → ${member.proteoform.target}` : ""}
                {member.proteoform.reason ? `. ${member.proteoform.reason}` : ""}
                {member.proteoform.decided_by ? ` (decided by ${member.proteoform.decided_by})` : ""}
              </p>
            )
          ) : null}
          <ReviewPanel
            member={member}
            loadVersion={loadVersion}
            reviews={reviews}
            reviewer={reviewer}
            setReviewer={setReviewer}
            onNext={onNext}
            nextLabel={nextLabel}
            pickedResidue={picked?.r ?? null}
            pickSeq={picked?.n ?? 0}
            drafts={drafts}
            setDrafts={setDrafts}
            onSaved={onSaved}
          />
        </div>
        <StructurePane
          member={member}
          sites={sites}
          models={models}
          model={model}
          setModelId={setModelId}
          tabRefs={tabRefs}
          onTabKey={onTabKey}
          url={url}
          span={span}
          marks={marks}
          cassette={cassette}
          segments={segments}
          pick={pick}
          toModel={toModel}
          focusSite={focusSite}
          setFocusSite={setFocusSite}
          resetSeq={resetSeq}
          topology={topology}
          modelMap={modelMap}
          pickLeader={pickLeader}
          canOverlay={canOverlay}
          showOverlay={showOverlay}
          setShowOverlay={setShowOverlay}
          nativeUrl={nativeUrl}
          overlayPairs={overlayPairs}
          showAlts={showAlts}
          setShowAlts={setShowAlts}
          showExternalTags={showExternalTags}
          setShowExternalTags={setShowExternalTags}
          renderableExternal={renderableExternal}
          showContacts={showContacts}
          setShowContacts={setShowContacts}
          showHidden={showHidden}
          setShowHidden={setShowHidden}
          flags={flags}
          curatedAligned={curatedAligned}
          curatedGene={curatedGene}
          suggested={suggested}
          reviewerName={ownerLabel}
          clearSuggested={clearSuggested}
          homomer={activeHomomer}
          homomerActive={homomerActive}
          homomerMarksAligned={homomerMarksAligned}
          canonicalSequence={canonicalSequence}
        />
      </div>
      <section>
        <h3 className={styles.h3}>
          Tag sites{" "}
          <InfoTip label="About tag sites">
            Each construct inserts an extracellular SpyTag003 + ALFA tag cassette. Multi-site proteins carry numbered
            picks (pick 1, pick 2, …) ordered at distinct extracellular loops; alternatives are runner-up sites not ordered.
          </InfoTip>
        </h3>
        <DesignContextCard
          member={member}
          topology={topology || null}
          model={model}
          geneContext={geneContext}
          curatedPositions={curatedPositions}
        />
        {sites.length ? (
          sites.map((s) => {
            const taggedModels = models.filter((m) => m.kind === "tagged");
            const siteModel =
              taggedModels.find((m) => m.site_id === s.site_id) ??
              (s.is_primary !== false && taggedModels.length === 1 ? taggedModels[0] : null);
            return (
              <SiteCard
                key={s.site_id}
                site={s}
                allSites={sites}
                length={member.ordered_length_aa}
                model={siteModel}
                contacts={member.contacts ?? []}
                curatedPositions={curatedPositions}
                focused={focusSite === s.site_id}
                onShow={() => showSite(s.site_id)}
              />
            );
          })
        ) : (
          <p className={styles.muted}>No tag site is recorded for this member yet.</p>
        )}
        <ExternalTagSitesTable
          sites={externalTagSites}
          aligned={externalAligned}
          geneSymbol={member.gene_symbol}
        />
      </section>
      <section>
        <h3 className={styles.h3}>Contact sites</h3>
        {(() => {
          const visMemberContacts = visibleContacts(member.contacts ?? [], showHidden);
          const hasCurated = curated !== "loading" && (curated?.sites.length ?? 0) > 0;
          const curatedLoading = curated === "loading" && !!acc;
          if (!curatedLoading && !hasCurated && !visMemberContacts.length) {
            return <p className={styles.muted}>No contact sites annotated for this protein.</p>;
          }
          return (
            <>
              {visMemberContacts.some((c) => c.source === "literature_agent") ? (
                <p className={styles.caveat}>
                  <strong>Literature (agent-extracted)</strong> rows are residues that literature agents read out of papers and
                  that passed mechanical checks (the residue letter matches, the PMID resolves, the quote names the residue).
                  Passing means the paper says it, not that the residue contacts the ligand in this construct. Accuracy was
                  measured only on a 20-protein pilot against structural contacts (precision 0.47, recall 0.40); the
                  library-scale set is not scored against any truth set. Never use these as training labels.
                </p>
              ) : null}
              {curatedLoading || hasCurated ? (
                <>
                  <h4 className={styles.h4}>Curated contacts (structures and databases)</h4>
                  <CuratedContacts gene={curated} aligned={curatedAligned} acc={acc} />
                </>
              ) : null}
              {visMemberContacts.length ? (
                <>
                  <h4 className={styles.h4}>Literature contacts (agent-extracted) and UniProt binding sites</h4>
                  <ContactsTable contacts={member.contacts ?? []} showHidden={showHidden} />
                </>
              ) : null}
            </>
          );
        })()}
      </section>
    </div>
  );
}
