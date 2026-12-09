"use client";

import {
  explainRungContext,
  nearestContactInfo,
  parseRefoldMetrics,
  visibleContacts,
  type CuratedContacts as CuratedContactsData,
  type L1Contact,
  type L1ExternalTagSite,
  type L1GeneContext,
  type L1Member,
  type L1Structure,
} from "../../lib/l1-design";
import { COLORS, contactColor, fmtContactSide, fmtContactTokens } from "./helpers";
import styles from "./L1Review.module.css";

/**
 * Consolidates why this tagging strategy was picked, quantitative refold QC metrics,
 * nearest-contact clearance, and surface-biology considerations (proteolytic cleavage/shedding,
 * co-receptors, epitope masking, oligomerization, GPI/dual-anchor topology) from the gene record.
 */
export function DesignContextCard({
  member,
  topology,
  model,
  geneContext,
  curatedPositions,
}: {
  member: Pick<L1Member, "gene_symbol" | "rung" | "sites" | "contacts">;
  topology: string | null | undefined;
  model: Pick<L1Structure, "kind" | "site_id" | "mean_plddt" | "note"> | undefined;
  geneContext: L1GeneContext | null | undefined;
  curatedPositions: ReadonlySet<number>;
}) {
  const primary = member.sites.find((s) => s.is_primary !== false);
  const strategy = explainRungContext(member, topology, geneContext);
  const metrics = parseRefoldMetrics(model?.note, primary?.status_detail);
  const nearest = nearestContactInfo(primary?.insert_after_residue, member.contacts ?? [], curatedPositions);
  const hasBioFlags = !!(
    geneContext?.shedding?.present ||
    geneContext?.coReceptor ||
    geneContext?.epitopeMasking ||
    geneContext?.homoOligomer
  );
  if (!strategy && !metrics.length && !nearest && !geneContext?.summary && !hasBioFlags) return null;

  return (
    <div className={styles.contextCard}>
      {strategy ? (
        <p className={styles.contextStrategy}>
          <strong>Why this strategy:</strong> {strategy}
        </p>
      ) : null}
      {metrics.length || nearest ? (
        <div className={styles.metricStrip} aria-label="Refold QC and contact clearance">
          {model?.kind === "tagged" && model.mean_plddt != null ? (
            <span
              className={model.mean_plddt >= 70 ? styles.metricPass : styles.metricWarn}
              title="Mean predicted local distance difference test (pLDDT) across the tagged refold."
            >
              pLDDT {model.mean_plddt.toFixed(1)}
            </span>
          ) : null}
          {metrics.map((m) => (
            <span
              key={m.label}
              className={m.tone === "pass" ? styles.metricPass : m.tone === "warn" ? styles.metricWarn : styles.metricNeutral}
              title={m.help}
            >
              {m.label} {m.value}
            </span>
          ))}
          {nearest ? (
            <span
              className={nearest.distanceAa <= 10 ? styles.metricWarn : styles.metricPass}
              title={`Sequence distance from the chosen tag insertion to the nearest annotated contact: ${nearest.label}.`}
            >
              {nearest.distanceAa <= 10 ? "⚠ " : ""}Nearest contact: {nearest.distanceAa} aa ({nearest.label})
            </span>
          ) : null}
        </div>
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

/** Compact reference table of published literature tag sites and Tedman screen-validated controls. */
export function ExternalTagSitesTable({
  sites,
  aligned,
}: {
  sites: readonly L1ExternalTagSite[];
  aligned: boolean;
}) {
  if (!sites.length) return null;
  const posLabel = (s: L1ExternalTagSite) => {
    if (s.site_kind === "terminal_n") {
      return s.insert_after_residue != null && s.insert_after_residue > 0
        ? `N-term (after ${s.insert_after_residue})`
        : "N-terminus";
    }
    if (s.site_kind === "terminal_c") return "C-terminus";
    if (s.insert_after_residue != null) {
      const before = s.residue_before ? `${s.residue_before}${s.insert_after_residue}` : `${s.insert_after_residue}`;
      const after = s.residue_after ? `${s.residue_after}${s.insert_after_residue + 1}` : `${s.insert_after_residue + 1}`;
      return `between ${before} and ${after}`;
    }
    return s.residue_label ?? "—";
  };
  return (
    <div className={styles.extTagSection}>
      <h4 className={styles.h4}>
        Literature &amp; Tedman tag sites ({sites.length})
        {!aligned ? (
          <span className={styles.muted}> — numbered on human canonical (listed, not drawn on this isoform/ortholog)</span>
        ) : null}
      </h4>
      <div className={styles.tablewrap}>
        <table className={styles.table}>
          <thead>
            <tr><th>Source</th><th>Position</th><th>Tag</th><th>Rationale / validation</th><th>Refs</th></tr>
          </thead>
          <tbody>
            {sites.map((s) => {
              const isTedman = s.provenance === "screen_validated";
              const refs = (s.sources ?? []).filter((src) => src.pmid || src.doi);
              return (
                <tr key={s.site_id}>
                  <td className={styles.cellNowrap}>
                    <span className={styles.swatch} style={{ background: isTedman ? COLORS.tedman : COLORS.litTag }} />
                    {isTedman ? "Tedman control" : "Literature"}
                  </td>
                  <td className={`${styles.mono} ${styles.cellNowrap}`}>{posLabel(s)}</td>
                  <td className={styles.cellSoft}>{s.tag_type || "—"}</td>
                  <td className={styles.cellWrap}>
                    {s.rationale || s.functional_impact_measured || (isTedman ? "Tedman GPCR N-terminal HA surface-expression control" : "—")}
                    {s.validation_level ? <span className={styles.muted}> · {s.validation_level.replace(/_/g, " ")}</span> : null}
                  </td>
                  <td className={styles.cellPmids}>
                    {refs.length
                      ? refs.slice(0, 3).map((src, i) =>
                          src.pmid ? (
                            <a key={i} href={`https://pubmed.ncbi.nlm.nih.gov/${src.pmid}/`} target="_blank" rel="noreferrer" className={styles.pmid}>
                              {src.pmid}
                            </a>
                          ) : src.doi ? (
                            <a key={i} href={`https://doi.org/${src.doi}`} target="_blank" rel="noreferrer" className={styles.pmid}>
                              DOI
                            </a>
                          ) : null,
                        )
                      : "—"}
                  </td>
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>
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
