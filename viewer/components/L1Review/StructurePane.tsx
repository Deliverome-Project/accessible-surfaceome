"use client";

import { useEffect, useState, type KeyboardEvent as ReactKeyboardEvent, type MutableRefObject } from "react";
import {
  classifyRefoldFlag,
  fetchL1PlasmidIndex,
  l1PlasmidMapUrl,
  l1PlasmidSiteId,
  L1_PLASMID_RELEASE_URL,
  l1ModelMap,
  l1ResidueSegments,
  modelToMember,
  visibleContacts,
  type CuratedContacts as CuratedContactsData,
  type L1PlasmidIndex,
  type L1Member,
  type L1Site,
  type L1Structure,
} from "../../lib/l1-design";
import type { SchwekeHomomerLoaderRow } from "../../lib/structure-viewer-types";
import { InfoTip } from "../InfoTip/InfoTip";
import { L1Structure3D, type L1Mark } from "./L1Structure3D";
import type { insertFlags } from "./L1TopologyStrip";
import { RefoldFlagBanner } from "./SiteCards";
import {
  COLORS,
  TEDMAN_2026_URL,
  detectTagCassetteSpan,
  formatFasta,
  formatModelNote,
  highlightFastaLines,
  siteColor,
  structureTabLabel,
} from "./helpers";
import styles from "./L1Review.module.css";

export const HOMOMER_TAB_ID = "__schweke_homomer__";

interface RenderableExternal {
  isTedman: boolean;
  residue: number;
  tagType: string;
}

export function StructurePane({
  member,
  sites,
  models,
  model,
  setModelId,
  tabRefs,
  onTabKey,
  url,
  span,
  marks,
  cassette,
  segments,
  pick,
  toModel,
  focusSite,
  setFocusSite,
  resetSeq,
  topology,
  modelMap,
  pickLeader,
  canOverlay,
  showOverlay,
  setShowOverlay,
  nativeUrl,
  overlayPairs,
  showAlts,
  setShowAlts,
  showExternalTags,
  setShowExternalTags,
  renderableExternal,
  showContacts,
  setShowContacts,
  showHidden,
  setShowHidden,
  flags,
  curatedAligned,
  curatedGene,
  suggested,
  reviewerName,
  clearSuggested,
  homomer = null,
  homomerActive = false,
  homomerMarksAligned = false,
  canonicalSequence = null,
}: {
  member: L1Member;
  sites: L1Site[];
  models: L1Structure[];
  model: L1Structure | undefined;
  setModelId: (id: string) => void;
  tabRefs: MutableRefObject<(HTMLButtonElement | null)[]>;
  onTabKey: (e: ReactKeyboardEvent<HTMLDivElement>) => void;
  url: string | null;
  span: [number, number] | null;
  marks: L1Mark[];
  cassette: [number, number] | null;
  segments: ReturnType<typeof l1ResidueSegments>;
  pick: (resi: number) => void;
  toModel: (r: number) => number | null;
  focusSite: string | null;
  setFocusSite: (id: string | null) => void;
  resetSeq: number;
  topology: string;
  modelMap: ReturnType<typeof l1ModelMap>;
  pickLeader: string | null;
  canOverlay: boolean;
  showOverlay: boolean;
  setShowOverlay: (v: boolean) => void;
  nativeUrl: string | null;
  overlayPairs: [number, number][] | null;
  showAlts: boolean;
  setShowAlts: (v: boolean) => void;
  showExternalTags: boolean;
  setShowExternalTags: (v: boolean) => void;
  renderableExternal: readonly RenderableExternal[];
  showContacts: boolean;
  setShowContacts: (v: boolean) => void;
  showHidden: boolean;
  setShowHidden: (v: boolean) => void;
  flags: ReturnType<typeof insertFlags>;
  curatedAligned: boolean;
  curatedGene: CuratedContactsData | null;
  suggested: number | null;
  reviewerName?: string | null;
  clearSuggested: () => void;
  homomer?: SchwekeHomomerLoaderRow | null;
  homomerActive?: boolean;
  homomerMarksAligned?: boolean;
  canonicalSequence?: string | null;
}) {
  const [loadedSeq, setLoadedSeq] = useState<string | null>(null);
  const [copiedSeq, setCopiedSeq] = useState(false);
  const [plasmidIndex, setPlasmidIndex] = useState<L1PlasmidIndex | null>(null);
  useEffect(() => {
    let live = true;
    fetchL1PlasmidIndex().then((idx) => {
      if (live) setPlasmidIndex(idx);
    });
    return () => {
      live = false;
    };
  }, []);
  const plasmidUrl = l1PlasmidMapUrl(plasmidIndex, l1PlasmidSiteId(model, sites));
  const multiFold = models.filter((x) => x.kind === "tagged").length > 1;
  const hasRankerAlt = sites.some((s) => s.is_primary === false && s.site_source !== "agent_proposer");
  const hasAgentAlt = sites.some((s) => s.is_primary === false && s.site_source === "agent_proposer");
  const hasAnyAlt = hasRankerAlt || hasAgentAlt;
  const curatedPos = new Set<number>();
  if (curatedAligned && curatedGene) {
    for (const c of curatedGene.sites) for (const p of c.positions ?? []) curatedPos.add(p);
  }
  const allMemberContacts = member.contacts ?? [];
  const hasAnyContacts = curatedPos.size + allMemberContacts.length > 0;
  const hasHiddenContacts = allMemberContacts.some(
    (c) => c.ion_site || c.additive_only || c.confidence_tier === "hidden",
  );
  const visContacts = visibleContacts(allMemberContacts, showHidden);
  const litHighN = visContacts.filter((c) => c.source === "literature_agent" && c.confidence_tier === "high").length;
  const litLowerN = visContacts.filter((c) => c.source === "literature_agent" && c.confidence_tier !== "high").length;
  const uniprotN = visContacts.filter((c) => c.source === "uniprot_binding").length;
  const anyContacts = curatedPos.size + litHighN + litLowerN + uniprotN > 0;
  const modelSite = model?.site_id ? sites.find((s) => s.site_id === model.site_id) : undefined;
  const formattedNote = formatModelNote(model?.note, modelSite);

  return (
    <section className={styles.structurePane} aria-label="Structure">
      <div className={styles.structureHeader}>
        <div
          className={styles.modelRow}
          role="tablist"
          aria-label="Structure view (keys 1–9; up / down when focused)"
          onKeyDown={onTabKey}
        >
          <h3 className={styles.h3inline}>Structure</h3>
          {models.map((m, i) => {
            const on = !homomerActive && m.structure_id === model?.structure_id;
            const tabSite = m.kind === "tagged" && m.site_id ? sites.find((s) => s.site_id === m.site_id) : undefined;
            const tabColor = tabSite ? siteColor(tabSite, sites) : null;
            return (
              <button
                key={m.structure_id}
                ref={(el) => {
                  tabRefs.current[i] = el;
                }}
                type="button"
                role="tab"
                aria-selected={on}
                tabIndex={on ? 0 : -1}
                className={on ? styles.tabOn : styles.tab}
                style={
                  tabColor
                    ? {
                        borderColor: on ? tabColor : `color-mix(in srgb, ${tabColor} 45%, var(--line))`,
                        ...(on ? { background: `color-mix(in srgb, ${tabColor} 12%, var(--bg))`, color: "var(--ink)" } : {}),
                      }
                    : undefined
                }
                onClick={() => setModelId(m.structure_id)}
                title={[
                  m.kind === "tagged" ? "Tagged ColabFold refold" : "Native untagged model",
                  m.source === "alphafold_db" ? "AlphaFold DB" : "ColabFold",
                  m.mean_plddt != null ? `mean pLDDT ${m.mean_plddt.toFixed(0)}` : null,
                  classifyRefoldFlag(m, tabSite).kind === "flexible_tag_note" ? "refold: core intact (flexible tag note)" : m.refold_verdict ? `refold ${m.refold_verdict}` : null,
                  i < 9 ? `key ${i + 1}` : null,
                ].filter(Boolean).join(" · ")}
              >
                {i < 9 ? (
                  <kbd
                    className={styles.tabKey}
                    style={tabColor ? { background: tabColor, borderColor: tabColor, color: "#fff" } : undefined}
                  >
                    {i + 1}
                  </kbd>
                ) : tabColor ? (
                  <span className={styles.swatch} style={{ background: tabColor }} aria-hidden="true" />
                ) : null}
                {structureTabLabel(m, sites, multiFold, member.ordered_length_aa)}
              </button>
            );
          })}
          {homomer ? (
            <button
              key={HOMOMER_TAB_ID}
              ref={(el) => {
                tabRefs.current[models.length] = el;
              }}
              type="button"
              role="tab"
              aria-selected={homomerActive}
              tabIndex={homomerActive ? 0 : -1}
              className={homomerActive ? styles.tabOn : styles.tab}
              onClick={() => setModelId(HOMOMER_TAB_ID)}
              title={`Predicted homo-${homomer.stoichiometry}-mer (Schweke et al. 2024, AF2-Multimer)${models.length < 9 ? ` · key ${models.length + 1}` : ""}`}
            >
              {models.length < 9 ? <kbd className={styles.tabKey}>{models.length + 1}</kbd> : null}
              Homomer ({homomer.stoichiometry}-mer)
            </button>
          ) : null}
          {!models.some((m) => m.kind === "tagged") ? <span className={styles.muted}>No tagged refold yet.</span> : null}
        </div>
        {canOverlay || hasAnyAlt || renderableExternal.length > 0 || hasAnyContacts ? (
          <div className={styles.structureControls} aria-label="Structure overlays">
            {canOverlay ? (
              <span className={styles.ctrlGroup}>
                <label className={showOverlay ? styles.ctrlOn : styles.ctrl} style={{ color: "#475569", borderColor: showOverlay ? "#475569" : undefined }}>
                  <input type="checkbox" style={{ accentColor: "#475569" }} checked={showOverlay} onChange={(e) => setShowOverlay(e.target.checked)} />
                  Native overlay
                </label>
                <InfoTip align="end" label="About native overlay">
                  Superpose the native protein backbone (translucent slate ghost) onto the tagged refold by core Kabsch Cα alignment over confident shared native residues (pLDDT ≥ 70 with iterative outlier trimming, so flexible termini never drag the folded core).
                </InfoTip>
              </span>
            ) : null}
            {hasAnyAlt ? (
              <span className={styles.ctrlGroup}>
                <label
                  className={showAlts ? styles.ctrlOn : styles.ctrl}
                  style={{ color: COLORS.ranker, borderColor: showAlts ? COLORS.ranker : undefined }}
                >
                  <input
                    type="checkbox"
                    style={{ accentColor: COLORS.ranker }}
                    checked={showAlts}
                    onChange={(e) => setShowAlts(e.target.checked)}
                  />
                  Alternatives
                </label>
                <InfoTip align="end" label="About alternative sites">
                  Candidate tag sites proposed by the ranker (magenta) and agent proposer (burnt orange) that were not chosen as the primary pick.
                </InfoTip>
              </span>
            ) : null}
            {renderableExternal.length > 0 ? (
              <span className={styles.ctrlGroup}>
                <label
                  className={showExternalTags ? styles.ctrlOn : styles.ctrl}
                  style={{ color: COLORS.litTag, borderColor: showExternalTags ? COLORS.litTag : undefined }}
                >
                  <input
                    type="checkbox"
                    style={{ accentColor: COLORS.litTag }}
                    checked={showExternalTags}
                    onChange={(e) => setShowExternalTags(e.target.checked)}
                  />
                  Validated tag sites
                </label>
                <InfoTip align="end" label="About validated tag sites">
                  Published extracellular tag insertion sites extracted from papers by our literature agents (emerald) and GPCR N-terminal HA surface-expression controls from{" "}
                  <a href={TEDMAN_2026_URL} target="_blank" rel="noopener noreferrer">
                    Tedman et al. 2026
                  </a>{" "}
                  (red), aligned to the human canonical sequence.
                </InfoTip>
              </span>
            ) : null}
            {hasAnyContacts ? (
              segments || homomerMarksAligned ? (
                <>
                  <span className={styles.ctrlGroup}>
                    <label
                      className={showContacts ? styles.ctrlOn : styles.ctrl}
                      style={{ color: COLORS.curated, borderColor: showContacts ? COLORS.curated : undefined }}
                    >
                      <input
                        type="checkbox"
                        style={{ accentColor: COLORS.curated }}
                        checked={showContacts}
                        onChange={(e) => setShowContacts(e.target.checked)}
                      />
                      Contacts
                    </label>
                    <InfoTip align="end" label="About contact sites">
                      Extracellular ligand/partner contact residues from curated PDB/PDBe structures (violet), UniProt binding sites (indigo), and agent-extracted literature (teal/cyan).
                    </InfoTip>
                  </span>
                  {showContacts && hasHiddenContacts ? (
                    <span className={styles.ctrlGroup}>
                      <label
                        className={showHidden ? styles.ctrlOn : styles.ctrl}
                        style={{ color: COLORS.litHigh, borderColor: showHidden ? COLORS.litHigh : undefined }}
                      >
                        <input
                          type="checkbox"
                          style={{ accentColor: COLORS.litHigh }}
                          checked={showHidden}
                          onChange={(e) => setShowHidden(e.target.checked)}
                        />
                        Ions &amp; additives
                      </label>
                      <InfoTip align="end" label="About ions and crystallization additives">
                        Include metal/ion coordination sites (e.g. Ca²⁺, Zn²⁺) and crystallization buffer additives (e.g. PEG, glycerol, lipids). Hidden by default so real ligand/protein interfaces stay clear.
                      </InfoTip>
                    </span>
                  ) : null}
                </>
              ) : (
                (() => {
                  const nativeIdx = models.findIndex((m) => m.kind === "native");
                  const keyHint = nativeIdx >= 0 && nativeIdx < 9 ? ` (key ${nativeIdx + 1})` : "";
                  return <span className={styles.muted}>contacts: native{keyHint}</span>;
                })()
              )
            ) : null}
          </div>
        ) : null}
      </div>
      {url ? (
        <L1Structure3D
          pdbUrl={url}
          span={span}
          marks={marks}
          cassette={cassette}
          onPick={segments ? pick : undefined}
          modelToMemberResi={segments ? (resi) => modelToMember(resi, segments) : undefined}
          focusResi={(() => {
            const f = sites.find((x) => x.site_id === focusSite);
            return f?.insert_after_residue != null ? toModel(f.insert_after_residue) : null;
          })()}
          onReset={() => setFocusSite(null)}
          resetSeq={resetSeq}
          topology={topology || null}
          map={modelMap}
          modelLength={model?.model_length_aa ?? null}
          nonNativeLabel={
            pickLeader?.toLowerCase().startsWith("igk")
              ? "Igκ leader construct residues (not this protein's own)"
              : "added residues (not this protein's own)"
          }
          overlayPdbUrl={showOverlay && canOverlay ? nativeUrl : null}
          overlayPairs={overlayPairs}
          multimer={
            homomerActive && homomer
              ? {
                  stoichiometry: homomer.stoichiometry,
                  ecdOnly: homomer.ecd_only,
                  canonicalSequence,
                  marksAligned: homomerMarksAligned,
                }
              : null
          }
          onSequenceReady={setLoadedSeq}
        />
      ) : (
        <p className={styles.muted}>No model for this member.</p>
      )}
      {/* Two fixed single-line keys (Tag sites vs. Contacts) so toggling Contacts
          never jumps between 1 and 2 lines, and only present sources are listed. */}
      <div className={styles.legend}>
        <div className={styles.legendRow}>
          <span className={styles.legendLabel}>Tag sites:</span>
          {flags.length > 1 ? (
            flags.map((f) => (
              <span key={f.siteId}>
                <i style={{ background: f.color ?? COLORS.pick }} /> {f.label}
              </span>
            ))
          ) : (
            <span>
              <i style={{ background: COLORS.pick }} /> chosen pick
            </span>
          )}
          {showAlts && hasRankerAlt ? (
            <span title="Runner-up candidate tag site scored by the tag-site ranker (not ordered)">
              <i style={{ background: COLORS.ranker }} /> runner-up (ranker)
            </span>
          ) : null}
          {showAlts && hasAgentAlt ? (
            <span title="Alternative candidate tag site proposed by an LLM (not ordered)">
              <i style={{ background: COLORS.agent }} /> runner-up (LLM)
            </span>
          ) : null}
          {showExternalTags && renderableExternal.some((x) => x.isTedman) ? (
            <span title="Screen-validated GPCR N-terminal HA surface-expression control (Tedman et al., Nat Commun 2026)">
              <i style={{ background: COLORS.tedman }} />{" "}
              <a href={TEDMAN_2026_URL} target="_blank" rel="noopener noreferrer" className={styles.legendLink}>
                Tedman et al. 2026
              </a>{" "}
              ({renderableExternal.filter((x) => x.isTedman).length})
            </span>
          ) : null}
          {showExternalTags && renderableExternal.some((x) => !x.isTedman) ? (
            <span title="Published extracellular tag insertion site extracted from literature by agents">
              <i style={{ background: COLORS.litTag }} /> literature-validated (
              {renderableExternal.filter((x) => !x.isTedman).length})
            </span>
          ) : null}
          {suggested != null ? (() => {
            const owner = (reviewerName ?? "").trim() || "you";
            const ownerPhrase = owner === "you" ? "your suggestion" : `${owner}’s suggestion`;
            return (
              <span>
                <i style={{ background: COLORS.suggestion }} /> {ownerPhrase} (after {suggested}){" "}
                <button
                  type="button"
                  className={styles.clearInline}
                  onClick={clearSuggested}
                  aria-label="Clear suggested site"
                >
                  clear ×
                </button>
              </span>
            );
          })() : null}
        </div>
        {(segments || homomerMarksAligned) && showContacts && anyContacts ? (
          <div className={styles.legendRow}>
            <span className={styles.legendLabel}>Contacts (sticks):</span>
            {curatedPos.size > 0 ? (
              <span title="Curated ligand/partner contact residues from PDB/PDBe structures and databases">
                <i style={{ background: COLORS.curated }} /> PDB / DB ({curatedPos.size})
              </span>
            ) : null}
            {litHighN > 0 ? (
              <span title="Paper-extracted ligand/partner contacts backed by direct structural or mutagenesis evidence">
                <i style={{ background: COLORS.litHigh }} /> literature, direct ({litHighN})
              </span>
            ) : null}
            {litLowerN > 0 ? (
              <span title="Paper-extracted contact residues inferred from homology or modeling">
                <i style={{ background: COLORS.litLower }} /> literature, inferred ({litLowerN})
              </span>
            ) : null}
            {uniprotN > 0 ? (
              <span title="UniProt-annotated ligand binding-site residues">
                <i style={{ background: COLORS.uniprot }} /> UniProt binding ({uniprotN})
              </span>
            ) : null}
          </div>
        ) : null}
      </div>
      <RefoldFlagBanner model={model} site={modelSite} />
      {homomerActive && homomer ? (
        <p className={styles.modelNote}>
          Model: Predicted homo-{homomer.stoichiometry}-mer (
          <a href="https://pubmed.ncbi.nlm.nih.gov/38325366/" target="_blank" rel="noopener noreferrer">
            Schweke et al. 2024
          </a>
          , AF2-Multimer)
          {homomer.ecd_only ? " · ectodomain only" : ""}
          {" · "}
          {homomerMarksAligned
            ? "Chain A shaded by topology with proposed tag sites; partner subunits colored distinctly to check interface clearance."
            : "Canonical UniProt homo-oligomer shown for subunit-interface context (this member differs from canonical, so residue marks are omitted)."}
        </p>
      ) : formattedNote || model?.proteoform_match ? (
        <p className={styles.modelNote}>
          Model:{" "}
          {model?.proteoform_match === "tagged_construct"
            ? "Tagged ColabFold refold"
            : model?.proteoform_match === "ours_by_construction"
              ? "Native ColabFold model"
              : model?.proteoform_match}
          {model?.residue_offset ? `, member residue i = model residue i + ${model.residue_offset}` : ""}
          {model?.kind !== "tagged" && formattedNote ? ` · ${formattedNote}` : ""}
          {model?.kind === "tagged" ? (
            <>
              {" "}
              <InfoTip wide align="end" label="About refold metrics">
                <strong>Folded core</strong> (lDDT ≥ 0.85 passes; TM &gt; 0.9 near-identical): native fold match over
                confident residues (pLDDT ≥ 70), excluding disordered tails.{" "}
                <strong>Local site</strong> (site lDDT ≥ 0.70 passes): fold match within ±15 residues of insertion.{" "}
                <strong>Tag exposure</strong> (RSA ≥ 0.25 passes): solvent accessibility of SpyTag003 and ALFA.
              </InfoTip>
            </>
          ) : null}
        </p>
      ) : null}
      {loadedSeq && !homomerActive ? (() => {
        const kindLabel = model?.kind === "tagged" ? "Tagged construct sequence" : "Native protein sequence";
        const fastaHeader = [
          member.gene_symbol,
          model?.kind === "tagged" ? (model.site_id ?? "tagged") : (member.design_id ?? "native"),
          model?.kind ?? "model",
          `${loadedSeq.length}aa`,
        ].join("|");
        const fasta = formatFasta(fastaHeader, loadedSeq);
        const effCassette =
          model?.kind === "tagged" ? (cassette ?? detectTagCassetteSpan(loadedSeq)) : null;
        const effNonNative =
          model?.kind === "tagged" && modelMap?.nonNative?.length
            ? modelMap.nonNative.filter(([lo, hi]) => !effCassette || hi < effCassette[0] || lo > effCassette[1])
            : [];
        const seqLines = highlightFastaLines(loadedSeq, {
          cassette: effCassette,
          nonNative: effNonNative,
        });
        const nonNativeShortLabel = pickLeader?.toLowerCase().startsWith("igk")
          ? "Igκ leader"
          : "Added residues";
        return (
          <div className={styles.seqRow}>
            <details className={styles.seqDetails}>
              <summary>{kindLabel} ({loadedSeq.length} aa)</summary>
              {effCassette || effNonNative.length ? (
                <div className={styles.seqLegend}>
                  {effCassette ? (
                    <span>
                      <i className={styles.seqSwatchCassette} /> Tag cassette (aa {effCassette[0]}–{effCassette[1]})
                    </span>
                  ) : null}
                  {effNonNative.length ? (
                    <span>
                      <i className={styles.seqSwatchNonNative} /> {nonNativeShortLabel} (aa{" "}
                      {effNonNative.map(([lo, hi]) => `${lo}–${hi}`).join(", ")})
                    </span>
                  ) : null}
                </div>
              ) : null}
              <pre className={styles.seqPre}>
                {`>${fastaHeader}\n`}
                {seqLines.map((segs, li) => (
                  <span key={li}>
                    {segs.map((seg, si) =>
                      seg.kind === "cassette" ? (
                        <span key={si} className={styles.seqCassette} title="Inserted SpyTag003 + ALFA tag cassette">
                          {seg.text}
                        </span>
                      ) : seg.kind === "nonNative" ? (
                        <span key={si} className={styles.seqNonNative} title={nonNativeShortLabel}>
                          {seg.text}
                        </span>
                      ) : (
                        seg.text
                      ),
                    )}
                    {li < seqLines.length - 1 ? "\n" : ""}
                  </span>
                ))}
              </pre>
              <p className={styles.seqCatalogNote}>
                Codon-diversified synthesis DNA inserts and barcodes are in{" "}
                <a
                  href="https://github.com/Deliverome-Project/deliverome-surfaceome-library-v1"
                  target="_blank"
                  rel="noopener noreferrer"
                >
                  deliverome-surfaceome-library-v1 (l1_order_catalog.tsv.gz) ↗
                </a>
                .
              </p>
            </details>
            <button
              type="button"
              className={styles.copySeqBtn}
              title={`Copy ${loadedSeq.length} aa sequence in FASTA format`}
              onClick={() => {
                try {
                  navigator.clipboard?.writeText(fasta);
                  setCopiedSeq(true);
                  window.setTimeout(() => setCopiedSeq(false), 1500);
                } catch {
                  /* clipboard unavailable */
                }
              }}
            >
              {copiedSeq ? "Copied FASTA ✓" : "Copy FASTA"}
            </button>
            {plasmidUrl ? (
              <a
                className={styles.copySeqBtn}
                href={plasmidUrl}
                download
                title={`Full plasmid map (p0076 backbone + this insert), annotated GenBank. All maps: ${L1_PLASMID_RELEASE_URL}`}
              >
                Plasmid (.gb)
              </a>
            ) : null}
          </div>
        );
      })() : null}
    </section>
  );
}
