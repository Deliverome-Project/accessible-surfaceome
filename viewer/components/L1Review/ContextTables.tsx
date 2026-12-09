"use client";

import {
  explainRungContext,
  visibleContacts,
  type CuratedContacts as CuratedContactsData,
  type L1Contact,
  type L1ExternalTagSite,
  type L1GeneContext,
  type L1Member,
  type L1Structure,
} from "../../lib/l1-design";
import {
  COLORS,
  DEV_VIEWER_BASE,
  TEDMAN_2026_URL,
  contactColor,
  fmtContactSide,
  fmtContactTokens,
} from "./helpers";
import styles from "./L1Review.module.css";

/**
 * Consolidates why this tagging strategy was picked, quantitative refold QC metrics,
 * nearest-contact clearance, and surface-biology considerations (proteolytic cleavage/shedding,
 * co-receptors, epitope masking, oligomerization, GPI/dual-anchor topology) from the gene record.
 */
export function DesignContextCard({
  member,
  topology,
  geneContext,
}: {
  member: Pick<L1Member, "gene_symbol" | "rung" | "sites" | "contacts">;
  topology: string | null | undefined;
  model?: Pick<L1Structure, "kind" | "site_id" | "mean_plddt" | "note"> | undefined;
  geneContext: L1GeneContext | null | undefined;
  curatedPositions?: ReadonlySet<number>;
}) {
  const strategy = explainRungContext(member, topology, geneContext);
  const hasBioFlags = !!(
    geneContext?.shedding?.present ||
    geneContext?.coReceptor ||
    geneContext?.epitopeMasking ||
    geneContext?.homoOligomer
  );
  if (!strategy && !geneContext?.summary && !hasBioFlags) return null;

  return (
    <div className={styles.contextCard}>
      {strategy ? (
        <p className={styles.contextStrategy}>
          <strong>Why this strategy:</strong> {strategy}
        </p>
      ) : null}
      {geneContext?.summary || hasBioFlags ? (
        <div className={styles.bioSection}>
          {geneContext?.summary ? (
            <p className={styles.bioSummary}>
              <strong>Protein context:</strong> {geneContext.summary}{" "}
              <a href={`/${encodeURIComponent(member.gene_symbol)}`} target="_blank" rel="noreferrer">
                full gene page
              </a>
            </p>
          ) : null}
          {hasBioFlags ? (
            <ul className={styles.bioFlags}>
              {geneContext?.shedding?.present ? (
                <li>
                  <span className={styles.bioTagWarn}>Proteolytic cleavage / shedding</span>
                  {geneContext.shedding.sheddase ? ` (${geneContext.shedding.sheddase})` : ""}
                  {geneContext.shedding.mechanism
                    ? ` — ${geneContext.shedding.mechanism}`
                    : geneContext.shedding.rationale
                      ? ` — ${geneContext.shedding.rationale}`
                      : ""}
                </li>
              ) : null}
              {geneContext?.coReceptor ? (
                <li>
                  <span className={styles.bioTagWarn}>Co-receptor / partner</span>
                  {geneContext.coReceptor.partners.length ? ` (${geneContext.coReceptor.partners.join(", ")})` : ""}
                  {geneContext.coReceptor.rationale ? ` — ${geneContext.coReceptor.rationale}` : ""}
                </li>
              ) : null}
              {geneContext?.epitopeMasking ? (
                <li>
                  <span className={styles.bioTagNeutral}>
                    Epitope masking: {geneContext.epitopeMasking.mechanisms.join(", ")}
                  </span>
                  {geneContext.epitopeMasking.rationale ? ` — ${geneContext.epitopeMasking.rationale}` : ""}
                </li>
              ) : null}
              {geneContext?.homoOligomer ? (
                <li>
                  <span className={styles.bioTagNeutral}>
                    Homo-oligomer{geneContext.homoOligomer.stoichiometry ? ` (${geneContext.homoOligomer.stoichiometry}-mer)` : ""}
                  </span>
                  {geneContext.homoOligomer.isEcdOnly ? " — predicted ectodomain self-association" : " — predicted self-association"}
                  {geneContext.homoOligomer.source ? ` (${geneContext.homoOligomer.source})` : ""}
                </li>
              ) : null}
            </ul>
          ) : null}
        </div>
      ) : null}
    </div>
  );
}

const VALIDATION_RANK: Record<string, number> = {
  surface_and_function: 5,
  surface_only: 4,
  function_only: 3,
  detected_only: 2,
  expressed_only: 1,
  not_measured: 0,
};

const VALIDATION_BADGE: Record<string, { text: string; cls: string; title: string }> = {
  surface_and_function: {
    text: "Surface + function",
    cls: "valBoth",
    title: "The paper showed the tag on the cell surface AND that the tagged protein still works.",
  },
  surface_only: {
    text: "Surface",
    cls: "valSurface",
    title: "The paper showed the tag on the cell surface; function was not measured.",
  },
  function_only: {
    text: "Function",
    cls: "valWeak",
    title: "The paper showed the tagged protein still works; surface display was not measured.",
  },
  detected_only: {
    text: "Detected",
    cls: "valWeak",
    title: "The tagged protein was detected (e.g. blot or pull-down), without measuring surface display or function.",
  },
  expressed_only: {
    text: "Expressed",
    cls: "valWeak",
    title: "The construct was expressed; neither surface display nor function was measured.",
  },
  not_measured: {
    text: "Not measured",
    cls: "valNone",
    title: "The paper reports the construct without measuring surface display or function.",
  },
};

const POSITION_BADGE: Record<string, { text: string; cls: string; title: string }> = {
  validated: {
    text: "Stated",
    cls: "valBoth",
    title: "The paper names this exact insertion position.",
  },
  topology_derived: {
    text: "Topology",
    cls: "valSurface",
    title: "The paper tags a terminus without naming a residue; junction follows from the topology.",
  },
  inferred: {
    text: "Inferred",
    cls: "valWeak",
    title: "Reasoned from a nearby cited tag rather than stated outright.",
  },
};

function formatPositionFrameNote(frame: string | null | undefined): string | undefined {
  if (!frame) return undefined;
  const mapped = "and mapped onto this protein's numbering.";
  if (frame === "canonical") return `Stated in canonical UniProt numbering, ${mapped}`;
  if (frame === "mature") return `Stated in mature-protein numbering (after SP cleavage), ${mapped}`;
  if (frame.startsWith("isoform:")) return `Stated in isoform ${frame.slice(8)} numbering, ${mapped}`;
  if (frame.startsWith("ortholog:")) return `Stated in ${frame.slice(9).replace(/:/g, " ")} ortholog numbering, ${mapped}`;
  return `Stated in the ${frame.replace(/_/g, " ")} frame, ${mapped}`;
}

function extPosLabel(s: L1ExternalTagSite): string {
  if (s.site_kind === "terminal_n") {
    return s.insert_after_residue != null && s.insert_after_residue > 0
      ? `N-term (after ${s.insert_after_residue})`
      : s.residue_after
        ? `N-term (before ${s.residue_after}1)`
        : "N-terminus";
  }
  if (s.site_kind === "terminal_c") return "C-terminus";
  if (s.insert_after_residue != null) {
    const before = s.residue_before ? `${s.residue_before}${s.insert_after_residue}` : `${s.insert_after_residue}`;
    const after = s.residue_after ? `${s.residue_after}${s.insert_after_residue + 1}` : `${s.insert_after_residue + 1}`;
    return `between ${before} and ${after}`;
  }
  return s.residue_label ?? "—";
}

function ExtBadge({
  map,
  value,
  extra,
}: {
  map: Record<string, { text: string; cls: string; title: string }>;
  value: string | null | undefined;
  extra?: string;
}) {
  if (!value) return <span className={styles.muted}>—</span>;
  const spec = map[value];
  if (!spec) return <span className={styles.muted}>{value.replace(/_/g, " ")}</span>;
  return (
    <span
      className={`${styles.valBadge} ${styles[spec.cls]}`}
      title={extra ? `${spec.title} ${extra}` : spec.title}
    >
      {spec.text}
    </span>
  );
}

/** Dev-viewer-style validated tag sites: agent-extracted literature sites separated from
 *  the deterministic Tedman et al. 2026 GPCRome screen import, with validation/position badges. */
export function ExternalTagSitesTable({
  sites,
  aligned,
  geneSymbol,
}: {
  sites: readonly L1ExternalTagSite[];
  aligned: boolean;
  geneSymbol?: string;
}) {
  if (!sites.length) return null;
  const lit = sites
    .filter((s) => s.provenance !== "screen_validated")
    .sort((a, b) => (VALIDATION_RANK[b.validation_level ?? ""] ?? -1) - (VALIDATION_RANK[a.validation_level ?? ""] ?? -1));
  const screen = sites.filter((s) => s.provenance === "screen_validated");
  const devGeneUrl = geneSymbol ? `${DEV_VIEWER_BASE}/${encodeURIComponent(geneSymbol)}` : DEV_VIEWER_BASE;
  const devPromptsUrl = `${DEV_VIEWER_BASE}/prompts/`;

  return (
    <div className={styles.extTagSection}>
      <h4 className={styles.h4}>
        Validated tag sites ({sites.length})
        {!aligned ? (
          <span className={styles.muted}> — numbered on human canonical (listed, not drawn on this isoform/ortholog)</span>
        ) : null}
      </h4>
      <p className={styles.extTagNote}>
        <strong>Literature-validated</strong> sites were extracted from published papers by our literature agents with
        quote-level entailment checks and validation/position grading;{" "}
        <strong>Screen-validated</strong> GPCR N-terminal HA controls are a separate deterministic import from{" "}
        <a href={TEDMAN_2026_URL} target="_blank" rel="noopener noreferrer">
          Tedman et al. 2026
        </a>{" "}
        (<em>Nat Commun</em>). See the{" "}
        <a href={devGeneUrl} target="_blank" rel="noopener noreferrer">
          dev viewer{geneSymbol ? ` (${geneSymbol})` : ""}
        </a>{" "}
        and{" "}
        <a href={devPromptsUrl} target="_blank" rel="noopener noreferrer">
          pipeline prompts
        </a>{" "}
        for full evidence details — a detailed writeup of the extraction pipeline is in progress.
      </p>

      {lit.length > 0 ? (
        <>
          <h5 className={styles.extSubhead}>
            <span className={styles.swatch} style={{ background: COLORS.litTag }} />
            Literature-validated ({lit.length})
            <span className={styles.muted}> · agent-extracted from published papers</span>
          </h5>
          <div className={styles.tablewrap}>
            <table className={styles.table}>
              <thead>
                <tr>
                  <th>Position</th>
                  <th>Tag</th>
                  <th>Validation</th>
                  <th>Position basis</th>
                  <th>Evidence &amp; quote</th>
                  <th>Refs</th>
                </tr>
              </thead>
              <tbody>
                {lit.map((s) => {
                  const refs = (s.sources ?? []).filter((src) => src.url || src.pmid || src.doi);
                  const quotes = (s.sources ?? [])
                    .map((src) => src.claim?.trim())
                    .filter((c): c is string => Boolean(c));
                  const tags = (s.tag_type ?? "")
                    .split(",")
                    .map((t) => t.trim())
                    .filter(Boolean);
                  const posExtra =
                    s.position_evidence === "inferred" && s.cited_tag_residue != null
                      ? `Reasoned from a cited tag at residue ${s.cited_tag_residue}.`
                      : formatPositionFrameNote(s.position_frame);
                  return (
                    <tr key={s.site_id}>
                      <td className={`${styles.mono} ${styles.cellNowrap}`}>{extPosLabel(s)}</td>
                      <td className={styles.cellSoft}>
                        {tags.length ? (
                          <span className={styles.extTagChips}>
                            {tags.map((t, i) => (
                              <span key={i} className={styles.extTagChip}>
                                {t}
                              </span>
                            ))}
                          </span>
                        ) : (
                          "—"
                        )}
                      </td>
                      <td className={styles.cellNowrap}>
                        <ExtBadge map={VALIDATION_BADGE} value={s.validation_level} />
                      </td>
                      <td className={styles.cellNowrap}>
                        <ExtBadge map={POSITION_BADGE} value={s.position_evidence} extra={posExtra} />
                      </td>
                      <td className={styles.cellWrap}>
                        {s.functional_impact_measured || s.evidence_type || s.rationale || "—"}
                        {s.functional_impact_measured && s.evidence_type ? (
                          <span className={styles.extEvSub}>{s.evidence_type}</span>
                        ) : null}
                        {quotes.length || (s.rationale && (s.functional_impact_measured || s.evidence_type)) ? (
                          <details className={styles.quoteDetails}>
                            <summary>{quotes.length ? "Quote & rationale" : "Rationale"}</summary>
                            {quotes.map((q, qi) => (
                              <blockquote key={qi} className={styles.quoteBlock}>
                                &ldquo;{q}&rdquo;
                              </blockquote>
                            ))}
                            {s.rationale ? <p className={styles.quoteRationale}>{s.rationale}</p> : null}
                          </details>
                        ) : null}
                      </td>
                      <td className={styles.cellPmids}>
                        {refs.length
                          ? refs.slice(0, 3).map((src, i) => {
                              const href = src.url
                                ? src.url
                                : src.pmid
                                  ? `https://pubmed.ncbi.nlm.nih.gov/${src.pmid}/`
                                  : src.doi
                                    ? `https://doi.org/${src.doi}`
                                    : null;
                              const label = src.pmid ? `PMID ${src.pmid}` : src.doi ? "DOI" : src.citation || "source";
                              return href ? (
                                <a key={i} href={href} target="_blank" rel="noopener noreferrer" className={styles.pmid}>
                                  {label}
                                </a>
                              ) : null;
                            })
                          : "—"}
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        </>
      ) : null}

      {screen.length > 0 ? (
        <>
          <h5 className={styles.extSubhead}>
            <span className={styles.swatch} style={{ background: COLORS.tedman }} />
            Screen-validated —{" "}
            <a href={TEDMAN_2026_URL} target="_blank" rel="noopener noreferrer">
              Tedman et al. 2026
            </a>{" "}
            ({screen.length})
            <span className={styles.muted}> · deterministic GPCRome deep receptor scanning import</span>
          </h5>
          <div className={styles.tablewrap}>
            <table className={styles.table}>
              <thead>
                <tr>
                  <th>Position</th>
                  <th>Tag</th>
                  <th>Validation</th>
                  <th>Measured surface expression</th>
                  <th>Reference</th>
                </tr>
              </thead>
              <tbody>
                {screen.map((s) => {
                  const firstSrc = (s.sources ?? []).find((src) => src.url || src.doi || src.pmid);
                  const refHref = firstSrc?.url
                    ? firstSrc.url
                    : firstSrc?.doi
                      ? `https://doi.org/${firstSrc.doi}`
                      : firstSrc?.pmid
                        ? `https://pubmed.ncbi.nlm.nih.gov/${firstSrc.pmid}/`
                        : TEDMAN_2026_URL;
                  return (
                    <tr key={s.site_id}>
                      <td className={`${styles.mono} ${styles.cellNowrap}`}>{extPosLabel(s)}</td>
                      <td className={styles.cellSoft}>
                        <span className={styles.extTagChip}>{s.tag_type || "HA"}</span>
                      </td>
                      <td className={styles.cellNowrap}>
                        <span
                          className={`${styles.valBadge} ${styles.valSurface}`}
                          title="Parallel N-terminal HA surface-immunostaining screen (Tedman et al., Nat Commun 2026)."
                        >
                          Surface (screen)
                        </span>
                      </td>
                      <td className={styles.cellWrap}>
                        {s.functional_impact_measured ||
                          s.rationale ||
                          "GPCR N-terminal HA surface-expression control (deep receptor scanning)"}
                      </td>
                      <td className={styles.cellPmids}>
                        <a href={refHref} target="_blank" rel="noopener noreferrer" className={styles.pmid}>
                          Tedman et al. 2026
                        </a>
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        </>
      ) : null}
    </div>
  );
}

export function ContactsTable({ contacts, showHidden }: { contacts: L1Contact[]; showHidden: boolean }) {
  const rows = visibleContacts(contacts, showHidden);
  if (!rows.length) return <p className={styles.muted}>No contact annotations for this member.</p>;
  return (
    <div className={styles.tablewrap}>
      <table className={styles.table}>
        <thead>
          <tr><th>Residue</th><th>Source</th><th>Tier</th><th>Evidence</th><th>Class</th><th>Partner</th><th>Side</th><th>PMIDs</th></tr>
        </thead>
        <tbody>
          {rows.map((c) => {
            const pmids = (c.pmids ?? "").split(/[;,\s]+/).filter(Boolean);
            return (
              <tr key={`${c.residue}-${c.source}`}>
                <td className={`${styles.mono} ${styles.cellNowrap}`}>
                  {c.aa ?? ""}{c.residue}
                  {c.canonical_residue != null && c.canonical_residue !== c.residue ? ` (canon. ${c.canonical_residue})` : ""}
                </td>
                <td className={styles.cellNowrap}>
                  <span className={styles.swatch} style={{ background: contactColor(c) }} />
                  {c.source === "literature_agent" ? "literature" : "UniProt"}
                </td>
                <td className={styles.cellNowrap}>
                  {c.confidence_tier}{c.ion_site ? " · ion" : ""}{c.additive_only ? " · additive" : ""}
                </td>
                <td className={styles.cellSoft}>{fmtContactTokens(c.evidence_types)}</td>
                <td className={styles.cellNowrap}>{fmtContactTokens(c.contact_classes)}</td>
                <td className={styles.cellWrap}>{c.ligands ?? "—"}</td>
                <td className={styles.cellNowrap}>{fmtContactSide(c)}</td>
                <td className={styles.cellPmids}>
                  {pmids.length
                    ? pmids.map((p) => (
                        <a key={p} href={`https://pubmed.ncbi.nlm.nih.gov/${p}/`} target="_blank" rel="noreferrer" className={styles.pmid}>{p}</a>
                      ))
                    : "—"}
                </td>
              </tr>
            );
          })}
        </tbody>
      </table>
    </div>
  );
}

export function CuratedContacts({
  gene,
  aligned,
  acc,
}: {
  gene: CuratedContactsData | null | "loading";
  aligned: boolean;
  acc: string | null;
}) {
  if (!acc) return <p className={styles.muted}>No UniProt accession for this member&rsquo;s model, so no curated contacts.</p>;
  if (gene === "loading") return <p className={styles.muted}>Loading curated contact sites…</p>;
  if (!gene || !gene.sites.length) return <p className={styles.muted}>No curated contact sites for {acc}.</p>;
  return (
    <>
      <p className={styles.muted}>
        {gene.sites.length} curated extracellular contact site{gene.sites.length === 1 ? "" : "s"} for {acc}{" "}
        (structures and databases, the gene page&rsquo;s contact set, release {gene.release_id}).{" "}
        {aligned
          ? "This member's protein is that reference sequence, so they are drawn on the structure."
          : `This member's protein differs from ${acc}'s reference sequence, so they are listed, not drawn.`}
      </p>
      <div className={styles.tablewrap}>
        <table className={styles.table}>
          <thead><tr><th>Partner</th><th>Source</th><th>Residues</th><th>Context</th><th>Reference</th></tr></thead>
          <tbody>
            {gene.sites.map((c, i) => (
              <tr key={`${c.observation_id ?? i}`}>
                <td className={styles.cellSoft}><span className={styles.swatch} style={{ background: COLORS.curated }} />{c.partner_label ?? c.partner}</td>
                <td className={styles.cellNowrap}>{c.source}</td>
                <td className={`${styles.mono} ${styles.cellSoft}`}>{(c.positions ?? []).length} ({(c.positions ?? []).slice(0, 8).join(", ")}{(c.positions ?? []).length > 8 ? ", …" : ""})</td>
                <td className={styles.cellWrap}>{c.context ?? "—"}</td>
                <td className={styles.cellNowrap}>{c.reference ? <a href={c.reference} target="_blank" rel="noreferrer">link</a> : "—"}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </>
  );
}
