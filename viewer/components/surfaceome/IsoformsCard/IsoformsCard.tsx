"use client";

import type { SurfaceomeRecord } from "../../../lib/surfaceome-types";
import { tooltips } from "../../../lib/tooltips";
import { InfoTip } from "../../InfoTip/InfoTip";
import { SectionCard } from "../SectionCard/SectionCard";
import { StatusPill } from "../StatusPill/StatusPill";
import {
  orthologRow,
  orthologToneClass,
  paralogRiskValue,
  paralogRow,
  presentStates,
  similarityCell,
  topologyDetailCells,
} from "./IsoformVariantRows";
import { ParalogChipStrip } from "./ParalogChipStrip";
import { TopologyBar, TopologyLegend } from "./TopologyBar";
import styles from "./IsoformsCard.module.css";

interface Props {
  rec: SurfaceomeRecord;
  n: number;
}

/**
 * Evolutionary context — combined isoforms + orthologs + paralogs.
 *
 * Merges the isoform-topology table and per-species ortholog tables
 * into one unified "sequence variants" table (canonical, alternative
 * isoforms, mouse/cyno orthologs, and close >80% paralogs), with the
 * compact paralog chip strip directly below.
 */
export function IsoformsCard({ rec, n }: Props) {
  const df = rec.deterministic_features;
  const ct = df.canonical_topology;
  const orthologs = df.orthologs;
  const paralogs = df.paralogs;

  // Close paralogs (>80% on the colored identity — ECD when present, else
  // full-length) that carry real DeepTMHMM topology get promoted to full
  // rows in the variants table — the "multitarget likely" set (HPA antigen
  // design, PMID 30297845).
  const closeParalogs = paralogs.filter((p) => {
    const v = paralogRiskValue(p);
    return v != null && v > 80 && !!p.per_residue_topology;
  });

  // Topology-bar union over every row that has a topology so the single
  // TopologyLegend below the table only lists colors present on this gene.
  const allTopologies = [
    ct.per_residue_topology,
    ...df.isoform_topologies.map((iso) => iso.per_residue_topology),
    ...orthologs.mouse.map((e) => e.per_residue_topology),
    ...orthologs.cynomolgus.map((e) => e.per_residue_topology),
    ...closeParalogs.map((p) => p.per_residue_topology),
  ].filter((t): t is string => !!t);
  const maxResidues = allTopologies.reduce((m, t) => Math.max(m, t.length), 0);

  // Canonical-frame mode: when ANY rendered row carries a canonical-frame
  // projection, switch the whole table to the shared canonical axis.
  const canonicalFrame =
    df.isoform_topologies.some((iso) => !!iso.per_residue_topology_canonical_frame) ||
    orthologs.mouse.some((e) => !!e.per_residue_topology_canonical_frame) ||
    orthologs.cynomolgus.some((e) => !!e.per_residue_topology_canonical_frame) ||
    closeParalogs.some((p) => !!p.per_residue_topology_canonical_frame);

  const comparaVersion =
    orthologs.mouse[0]?.compara_version
    ?? orthologs.cynomolgus[0]?.compara_version
    ?? paralogs[0]?.compara_version
    ?? "—";

  const noOrthologs =
    orthologs.mouse.length === 0 && orthologs.cynomolgus.length === 0;

  const altIsoforms = df.isoform_topologies.filter(
    (iso) => iso.isoform_id !== rec.gene.uniprot_acc,
  );

  return (
    <SectionCard
      n={n}
      eyebrow="Evolutionary context"
      title="Isoforms, orthologs & paralogs"
      meta={`Deterministic · UniProt + DeepTMHMM ${ct.tool_version} · Ensembl Compara ${comparaVersion}`}
    >
      {/* ---- Unified sequence-variants table ----------------------- */}
      <div className={styles.subsection}>
        <p className={`label-mono ${styles.subhead}`}>
          Sequence variants · canonical, isoforms &amp; cross-species orthologs
          <InfoTip label="Ortholog (species relevance)">
            {tooltips.ortholog_species_relevance}
          </InfoTip>
        </p>
        <div className={styles.tableWrap}>
          <table className={styles.table}>
            <thead>
              <tr>
                <th scope="col">Variant</th>
                <th scope="col">
                  %identity
                  <InfoTip label="About percent identity">
                    Percent identity — the fraction of aligned positions
                    holding the exact same amino acid. Shown full-length,
                    against the human canonical sequence.
                  </InfoTip>
                </th>
                <th scope="col">
                  ECD %id
                  <InfoTip label="About ECD percent identity">
                    Percent identity restricted to extracellular-domain
                    residues — the antibody-accessible surface — rather than
                    the whole protein.
                  </InfoTip>
                </th>
                <th scope="col">Signal pep</th>
                <th scope="col">ECD len</th>
                <th scope="col">ICD len</th>
                <th scope="col">TM count</th>
                <th scope="col">N-term</th>
                <th scope="col">C-term</th>
                <th scope="col" className={styles.topoCol}>
                  Topology
                </th>
              </tr>
            </thead>
            <tbody>
              {/* Canonical — the reference everything else compares to. */}
              <tr className={styles.canonicalRow}>
                <td>
                  <div className={styles.variantCell}>
                    <StatusPill tone="teal" size="sm">
                      Canonical
                    </StatusPill>
                    <a
                      className={styles.link}
                      href={`https://www.uniprot.org/uniprotkb/${rec.gene.uniprot_acc}`}
                      target="_blank"
                      rel="noopener noreferrer"
                    >
                      <span className={styles.mono}>{rec.gene.uniprot_acc}</span>
                    </a>
                  </div>
                </td>
                <td className={styles.refCell}>ref</td>
                <td className={styles.refCell}>ref</td>
                {topologyDetailCells(ct)}
                <td className={styles.topoCell}>
                  <TopologyBar
                    topology={ct.per_residue_topology}
                    ariaLabel={`${rec.gene.hgnc_symbol} canonical isoform topology`}
                    maxResidues={maxResidues}
                    canonicalFrame={canonicalFrame ? ct.per_residue_topology : undefined}
                  />
                </td>
              </tr>

              {/* Alternative isoforms */}
              {altIsoforms.map((iso, i) => {
                const fullId = iso.full_length_pct_identity_to_canonical;
                const ecdId = iso.ecd_pct_identity_to_canonical;
                return (
                  <tr key={`iso-${i}`}>
                    <td>
                      <div className={styles.variantCell}>
                        <StatusPill tone="neutral" size="sm">
                          Isoform
                        </StatusPill>
                        <a
                          className={styles.link}
                          href={`https://www.uniprot.org/uniprotkb/${iso.isoform_id}`}
                          target="_blank"
                          rel="noopener noreferrer"
                        >
                          <span className={styles.mono}>{iso.isoform_id}</span>
                        </a>
                      </div>
                    </td>
                    <td>{similarityCell(fullId, orthologToneClass(fullId))}</td>
                    <td
                      title={
                        ecdId == null
                          ? "No extracellular domain to compare (no surface-exposed residues)"
                          : undefined
                      }
                    >
                      {similarityCell(ecdId, orthologToneClass(ecdId))}
                    </td>
                    {topologyDetailCells(iso)}
                    <td className={styles.topoCell}>
                      <TopologyBar
                        topology={iso.per_residue_topology}
                        ariaLabel={`${rec.gene.hgnc_symbol} ${iso.isoform_id} topology`}
                        maxResidues={maxResidues}
                        canonicalFrame={iso.per_residue_topology_canonical_frame}
                      />
                    </td>
                  </tr>
                );
              })}

              {/* Orthologs — mouse then cynomolgus */}
              {orthologs.mouse.map((e, i) =>
                orthologRow(e, `mouse-${i}`, "Mouse", maxResidues),
              )}
              {orthologs.cynomolgus.map((e, i) =>
                orthologRow(e, `cyno-${i}`, "Cyno", maxResidues),
              )}
              {/* Close paralogs (>=80% identity) */}
              {closeParalogs.map((p, i) => paralogRow(p, `para-${i}`, maxResidues))}
            </tbody>
          </table>
        </div>

        <TopologyLegend
          presentStates={presentStates(allTopologies)}
          showMembrane={false}
        />

        {altIsoforms.length === 0 ? (
          <p className={styles.empty}>
            No alternative isoforms in our DeepTMHMM coverage for{" "}
            {rec.gene.hgnc_symbol}. (UniProt may list additional isoforms whose
            topology hasn&rsquo;t been computed yet — see the canonical entry at{" "}
            <a
              href={`https://www.uniprot.org/uniprotkb/${rec.gene.uniprot_acc}/entry#sequences`}
              target="_blank"
              rel="noopener noreferrer"
            >
              uniprot.org/{rec.gene.uniprot_acc}
            </a>
            .)
          </p>
        ) : null}

        {noOrthologs ? (
          <p className={styles.empty}>
            No mouse or cynomolgus ortholog found in Ensembl Compara.
          </p>
        ) : null}
      </div>

      {/* ---- Paralogs (compact chip strip) ------------------------ */}
      <ParalogChipStrip paralogs={paralogs} closeParalogs={closeParalogs} />
    </SectionCard>
  );
}
