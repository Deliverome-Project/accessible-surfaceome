"use client";

import type { CatalogRow, DeepDiveFilters } from "../../../lib/surfaceome";
import {
  deepDiveTier,
  isLowLiteratureSurface,
  LOW_LIT_PAPERS_MAX,
  type DeepDiveFacet,
  type DeepDiveTier,
} from "../../../lib/catalog-presets";
import type { SurfaceomeRecord } from "../../../lib/surfaceome-types";
import type { SchwekeHomomerLoaderRow } from "../../../lib/structure-viewer";
import type { StructureViewerData } from "../../../lib/structure-viewer-types";
import { prettyEnum } from "../../../lib/enums";
import { tooltips } from "../../../lib/tooltips";
import { FeedbackButton } from "../../FeedbackButton/FeedbackButton";
import { InfoTip } from "../../InfoTip/InfoTip";
import { DatabasePresenceStrip } from "../DatabasePresenceCard/DatabasePresenceStrip";
import { linkifyEvidenceRefs } from "../EvidenceChip/EvidenceChip";
import { StructureViewer } from "../StructureViewerCard/StructureViewer";
import styles from "./GeneHeader.module.css";
import {
  buildSchwekeHomomerVariant,
  buildStructureVariants,
  buildSurfaceBindAnchors,
} from "./geneHeaderStructureProps";
import {
  accessibilityTone,
  GeneHeaderVitals,
  vitalToneClass,
} from "./GeneHeaderVitals";

interface GeneHeaderProps {
  rec: SurfaceomeRecord;
  /** Descriptive gene name + synonyms from NCBI gene_info. */
  geneName?: { name: string; synonyms: string[] } | null;
  /** DeepTMHMM topology data for the canonical UniProt; null collapses
   *  the header back to single-column. */
  structureData?: StructureViewerData | null;
  /** Schweke et al. 2024 (PMID 38325366) AF2 homo-oligomer entry, when
   *  this gene is in the manifest. */
  schwekeHomomer?: SchwekeHomomerLoaderRow | null;
  /** 5-DB surface-vote vector from the candidate-universe build. */
  catalogRow?: CatalogRow | null;
  /** Most-positive triage call across all model × variant runs for
   *  this gene (kept on the prop interface for caller compatibility). */
  triageHeadline?: TriageHeadline | null;
}

/** Re-export of the loader's TriageHeadlinePayload — see
 *  ``viewer/lib/surfaceome.ts:loadTriageHeadline``. */
export type TriageHeadline = import("../../../lib/surfaceome").TriageHeadlinePayload;

// Deep-dive tier callout — label + CSS-modifier tone per tier, matching the
// catalog / Figure 5 five-tier palette (canonical green → not-surface neutral).
const TIER_META: Record<DeepDiveTier, { label: string; tone: string }> = {
  canonical: { label: "Canonical", tone: styles.tierCanonical },
  likely: { label: "Likely", tone: styles.tierLikely },
  low: { label: "Low confidence", tone: styles.tierLow },
  uncertain: { label: "Uncertain", tone: styles.tierUncertain },
  no: { label: "Not surface", tone: styles.tierNo },
};
const FACET_LABEL: Record<Exclude<DeepDiveFacet, null>, string> = {
  induced: "Cell-state induced",
  cell_type_restricted: "Cell-type restricted",
};

/**
 * GeneHeader — display-scale gene symbol, executive lede, identifier
 * links, and four vitals. Driven entirely by `executive_summary` +
 * derived counts from the evidence ledger.
 */
export function GeneHeader({
  rec,
  geneName,
  structureData,
  schwekeHomomer,
  catalogRow,
}: GeneHeaderProps) {
  const g = rec.gene;
  const exec = rec.executive_summary;

  // Low-literature + UniProt badge: prefer the Worker's SurfaceBench-
  // optimized flag, falling back to the local predicate for older rows.
  const lowLitSurface =
    !!catalogRow &&
    (catalogRow.low_lit_uniprot ??
      isLowLiteratureSurface(
        rec.filters as unknown as DeepDiveFilters,
        catalogRow.db.uniprot === 1,
      ));

  const { tier, facet } = deepDiveTier({
    ...(rec.filters as unknown as DeepDiveFilters),
    evidence_grade_summary: exec.evidence_grade_summary,
    primary_compartment:
      rec.biological_context?.subcellular_localization?.primary_compartment,
  });
  const struct = rec.deterministic_features.structure;
  const accessTone = accessibilityTone(exec.surface_accessibility);

  const ids = [
    {
      label: "HGNC",
      value: g.hgnc_id,
      href: `https://www.genenames.org/data/gene-symbol-report/#!/hgnc_id/${g.hgnc_id}`,
    },
    {
      label: "UniProt",
      value: g.uniprot_acc,
      href: `https://www.uniprot.org/uniprotkb/${g.uniprot_acc}`,
    },
    {
      label: "NCBI Gene",
      value: String(g.ncbi_gene_id),
      href: `https://www.ncbi.nlm.nih.gov/gene/${g.ncbi_gene_id}`,
    },
    {
      label: "Ensembl",
      value: g.ensembl_gene,
      href: `https://www.ensembl.org/Homo_sapiens/Gene/Summary?g=${g.ensembl_gene}`,
    },
  ];

  return (
    <header className={styles.header}>
      <div className={styles.headerGrid}>
        <div className={styles.headerText}>
          <h1 className={`h-gene ${styles.symbol}`}>
            {g.hgnc_symbol}
            {geneName?.name ? (
              <span className={styles.geneFullName}>{geneName.name}</span>
            ) : null}
            {geneName?.synonyms && geneName.synonyms.length > 0 ? (
              <span className={styles.synonyms}>
                Synonyms: {geneName.synonyms.slice(0, 3).join(", ")}
              </span>
            ) : null}
          </h1>

          <div className={styles.idsRow}>
            <ul className={styles.ids} aria-label="External identifiers">
              {ids.map((id) => (
                <li key={id.label} className={styles.idItem}>
                  <a
                    className={styles.idLink}
                    href={id.href}
                    target="_blank"
                    rel="noopener noreferrer"
                  >
                    <span className={`label-mono ${styles.idLabel}`}>{id.label}</span>
                    <span className={styles.idValue}>{id.value}</span>
                  </a>
                </li>
              ))}
            </ul>
            <FeedbackButton
              gene={g.hgnc_symbol}
              uniprotAcc={g.uniprot_acc}
              variant="standalone"
            />
          </div>

          <div className={styles.tierCallout}>
            <span className={`${styles.tierChip} ${TIER_META[tier].tone}`}>
              {TIER_META[tier].label}
            </span>
            <InfoTip label="About the deep-dive tier">
              <p>
                Which shortlist this gene lands in.{" "}
                <strong>Canonical</strong> — the high-confidence surface tier
                (confident overall call, surface-dominant / mixed, accessible,
                direct evidence or supportive-but-indirect when primary
                compartment is plasma membrane). <strong>Likely</strong> —
                surface on broader evidence. <strong>Low&nbsp;/ Uncertain /
                Not&nbsp;surface</strong> — below-shortlist leans on thin or
                conflicting evidence. A sub-facet marks cell-state-induced or
                cell-type-restricted presentation.
              </p>
              <p>
                Exact gate definitions:{" "}
                <a
                  href="/api/#presets"
                  target="_blank"
                  rel="noopener noreferrer"
                >
                  Catalog presets ↗
                </a>
              </p>
            </InfoTip>
            {facet ? (
              <span className={styles.tierFacetChip}>{FACET_LABEL[facet]}</span>
            ) : null}
            {lowLitSurface ? (
              <span className={styles.lowLitChip}>
                Low lit · UniProt-positive
                <InfoTip label="About the low-literature + UniProt-positive flag">
                  <p>
                    <strong>Thin literature base</strong> — only{" "}
                    {rec.filters.n_papers_found} papers found in discovery, below
                    the ~{LOW_LIT_PAPERS_MAX}-paper point where the deep dive can
                    usually reach a confident call — yet{" "}
                    <strong>UniProt annotates it cell-surface</strong>.
                  </p>
                  <p>
                    A flag that the surface call may be limited by{" "}
                    <em>missing literature</em> rather than settled biology — an
                    under-studied surface candidate worth a closer look.
                    Independent of the tier above (it can co-occur with any
                    tier). UniProt is used because it outperformed the other
                    surface databases on our gold-standard positive controls.
                  </p>
                </InfoTip>
              </span>
            ) : null}
          </div>

          {catalogRow ? <DatabasePresenceStrip row={catalogRow} /> : null}

          <div className={styles.likelihoodHero}>
            <p className={`label-mono ${styles.vitalK}`}>
              Surface likelihood
              <InfoTip>{tooltips.surface_accessibility}</InfoTip>
            </p>
            <div className={styles.likelihoodBody}>
              <p className={`h-vital-display ${vitalToneClass(accessTone)}`}>
                {prettyEnum(exec.surface_accessibility)}
              </p>
              <div className={styles.likelihoodBadges}>
                <span className={styles.archFamilyChip}>
                  <span className={styles.archFamilyChipKey}>
                    Architecture
                  </span>
                  <span className={styles.archFamilyChipValue}>
                    {prettyEnum(exec.subcategory)}
                  </span>
                  <InfoTip>{tooltips.architecture_chip}</InfoTip>
                </span>
                <span className={styles.archFamilyChip}>
                  <span className={styles.archFamilyChipKey}>Family</span>
                  <span className={styles.archFamilyChipValue}>
                    {prettyEnum(exec.llm_family)}
                  </span>
                  <InfoTip>{tooltips.family_chip}</InfoTip>
                </span>
              </div>
            </div>
          </div>

          <p className={styles.execLede}>
            {linkifyEvidenceRefs(exec.one_paragraph)}
          </p>

          <GeneHeaderVitals rec={rec} />
        </div>

        {structureData ? (
          <aside className={styles.structureSlot} aria-label="3D structure">
            <StructureViewer
              data={structureData}
              geneSymbol={g.hgnc_symbol}
              schwekeHomomer={buildSchwekeHomomerVariant(
                schwekeHomomer,
                structureData,
              )}
              canonicalStruct={{
                afdb_id: struct.afdb_id,
                afdb_version: struct.afdb_version,
                ecd_mean_plddt: struct.ecd_mean_plddt,
                ecd_disordered_fraction: struct.ecd_disordered_fraction,
                source: struct.source,
              }}
              proteinName={geneName?.name ?? null}
              surfaceBindAnchors={buildSurfaceBindAnchors(
                rec,
                structureData.topology,
              )}
              variants={buildStructureVariants(rec)}
            />
          </aside>
        ) : null}
      </div>
    </header>
  );
}
