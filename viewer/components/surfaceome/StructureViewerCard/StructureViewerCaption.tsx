"use client";

import type { ReactNode } from "react";
import { CITATIONS, pubmedUrl } from "../../../lib/citations";
import { tooltips } from "../../../lib/tooltips";
import { InfoTip } from "../../InfoTip/InfoTip";
import { StatusPill } from "../StatusPill/StatusPill";
import styles from "./StructureViewerCard.module.css";
import { plddtTone } from "./structureViewerHelpers";
import type {
  AfdbVariantMeta,
  CanonicalStructStats,
  StructureVariant,
  StructureVariantAfdb,
} from "./structureViewerTypes";

export interface StructureViewerCaptionProps {
  activeVariant: StructureVariant | null;
  canonicalStruct: CanonicalStructStats;
  proteinName?: string | null;
  canonicalUniprot: string;
  afdbMetaByAcc: Record<string, AfdbVariantMeta | "loading" | "error">;
  pdbTitles: Record<string, string>;
  chainOnlyAtomCounts: Record<string, number>;
}

/** Per-variant caption rendered directly below the 3D canvas:
 *  - Schweke homo-oligomer: stoichiometry + Schweke 2024 citation + figshare
 *  - Experimental: PDB title + method/resolution/chain + RCSB link + caveats
 *  - AFDB (canonical or variant): pLDDT + disordered % + live AFDB link */
export function StructureViewerCaption({
  activeVariant,
  canonicalStruct,
  proteinName,
  canonicalUniprot,
  afdbMetaByAcc,
  pdbTitles,
  chainOnlyAtomCounts,
}: StructureViewerCaptionProps) {
  // ---- Schweke homo-oligomer branch ----
  if (activeVariant?.source === "schweke-homomer") {
    const v = activeVariant;
    const figshareUrl = "https://figshare.com/s/af3c1d5969f7468f2caa";
    const n = v.stoichiometry ?? 2;
    const stoichLabel =
      n === 2
        ? "Homo-Dimer"
        : n === 3
          ? "Homo-Trimer"
          : n === 4
            ? "Homo-Tetramer"
            : n === 5
              ? "Homo-Pentamer"
              : n === 6
                ? "Homo-Hexamer"
                : n === 7
                  ? "Homo-Heptamer"
                  : n === 8
                    ? "Homo-Octamer"
                    : `Homo-${n}-Mer`;
    const copiesLabel = n === 2 ? "two copies" : `${n} copies`;
    const datasetLabel =
      n === 2 ? "AF2 Dimer" : `AF2 ${stoichLabel.replace("Homo-", "")} (c${n})`;
    return (
      <div className={styles.caption} aria-label="Structure caption">
        <p className={styles.captionTitle}>
          Predicted {stoichLabel} · {copiesLabel} of{" "}
          {proteinName ?? canonicalUniprot}
        </p>
        <p className={styles.captionStats}>
          <span className={styles.captionStat}>
            {CITATIONS.schwekeHomomer.authorYear} (PMID{" "}
            <a
              href={pubmedUrl(CITATIONS.schwekeHomomer.pmid)}
              target="_blank"
              rel="noopener noreferrer"
              className={styles.captionLink}
            >
              {CITATIONS.schwekeHomomer.pmid}
            </a>
            )
          </span>
          <span className={styles.captionSep} aria-hidden="true">·</span>
          <span className={styles.captionStat}>
            {datasetLabel} · model{" "}
            <strong>{v.uniprot_acc}_V1_{v.af_model_num}</strong>
          </span>
          <span className={styles.captionSep} aria-hidden="true">·</span>
          <span className={styles.captionStat}>candidate complex</span>
          <span className={styles.captionSep} aria-hidden="true">·</span>
          <a
            href={figshareUrl}
            target="_blank"
            rel="noopener noreferrer"
            className={styles.captionLink}
          >
            figshare deposit ↗
          </a>
        </p>
        {v.ecd_only ? (
          <p className={styles.captionCaveat}>
            ECD only — Schweke's <code>nodiso3</code> contact-clustering
            filter dropped the single-pass TM helix as a disconnected
            cluster, so the model shows the soluble extracellular
            interface only (no membrane orientation). For multi-pass
            membrane proteins, all TMs are retained and the homomer
            renders embedded in the bilayer.
          </p>
        ) : null}
      </div>
    );
  }

  // ---- Experimental branch ----
  if (activeVariant?.source === "experimental") {
    const v = activeVariant;
    const title = pdbTitles[v.pdb_id];
    const rcsbUrl = `https://www.rcsb.org/structure/${v.pdb_id.toUpperCase()}`;
    const resLabel =
      typeof v.resolution === "number" && Number.isFinite(v.resolution)
        ? `${v.resolution.toFixed(1)} Å`
        : "—";
    return (
      <div className={styles.caption} aria-label="Structure caption">
        {title ? (
          <p className={styles.captionTitle}>{title}</p>
        ) : null}
        <p className={styles.captionStats}>
          <span className={styles.captionStat}>{v.experimental_method}</span>
          <span className={styles.captionSep} aria-hidden="true">·</span>
          <span className={styles.captionStat}>
            Resolution <strong>{resLabel}</strong>
          </span>
          <span className={styles.captionSep} aria-hidden="true">·</span>
          <span className={styles.captionStat}>
            Chain <strong>{v.chain_id}</strong>
          </span>
          <span className={styles.captionSep} aria-hidden="true">·</span>
          <a
            href={rcsbUrl}
            target="_blank"
            rel="noopener noreferrer"
            className={styles.captionLink}
          >
            RCSB {v.pdb_id.toUpperCase()} ↗
          </a>
          <span className={styles.captionSep} aria-hidden="true">·</span>
          <InfoTip
            wide
            align="end"
            label="How the experimental structure is chosen"
          >
            {tooltips.experimental_best_structure}
          </InfoTip>
        </p>
        {v.pdb_id in chainOnlyAtomCounts ? (
          <p className={styles.captionCaveat}>
            This entry is too large to load whole (
            {chainOnlyAtomCounts[v.pdb_id].toLocaleString()} atoms), so only
            chain {v.chain_id} is shown; the rest of the assembly is on RCSB.
          </p>
        ) : null}
        {v.mappingMode === "approx" ? (
          <p className={styles.captionCaveat}>
            This chain maps to {proteinName ?? canonicalUniprot} in multiple
            discontinuous segments (a fusion or engineered construct), so the
            topology coloring is projected piecewise and is approximate near
            segment boundaries.
          </p>
        ) : null}
      </div>
    );
  }

  // ---- AFDB branch (canonical OR variant) ----
  const isCanonical = activeVariant === null;
  const acc = isCanonical
    ? canonicalUniprot
    : (activeVariant as StructureVariantAfdb).uniprot_acc;
  const accFull = isCanonical
    ? canonicalUniprot
    : ((activeVariant as StructureVariantAfdb).uniprot_acc_full ?? acc);
  const liveMetaForUrl = afdbMetaByAcc[accFull];
  const liveEntryId =
    liveMetaForUrl &&
    liveMetaForUrl !== "loading" &&
    liveMetaForUrl !== "error"
      ? liveMetaForUrl.entryId
      : null;
  const afdbUrl =
    `https://alphafold.ebi.ac.uk/entry/${liveEntryId ?? `AF-${accFull}-F1`}`;

  let plddtNode: ReactNode = null;
  let disorderedNode: ReactNode = null;
  let versionLabel = "";
  if (isCanonical) {
    const placeholder = canonicalStruct.source
      .toLowerCase()
      .includes("placeholder");
    const wholeProtein =
      !placeholder &&
      canonicalStruct.source.toLowerCase().includes("whole-protein");
    const canonMeta = afdbMetaByAcc[accFull];
    versionLabel =
      canonMeta &&
      canonMeta !== "loading" &&
      canonMeta !== "error" &&
      canonMeta.latestVersion
        ? `v${canonMeta.latestVersion}`
        : "";
    if (placeholder) {
      plddtNode = <StatusPill tone="neutral" size="sm">pending</StatusPill>;
    } else {
      plddtNode = (
        <StatusPill tone={plddtTone(canonicalStruct.ecd_mean_plddt)} size="sm">
          {wholeProtein ? "Whole" : "ECD"} pLDDT{" "}
          <strong>{canonicalStruct.ecd_mean_plddt.toFixed(1)}</strong>
          <InfoTip wide label="About AlphaFold pLDDT">
            {tooltips.afdb_plddt}
          </InfoTip>
        </StatusPill>
      );
    }
    if (!placeholder) {
      disorderedNode = (
        <span className={styles.captionStat}>
          Disordered{" "}
          <strong>{(canonicalStruct.ecd_disordered_fraction * 100).toFixed(0)}%</strong>
        </span>
      );
    }
  } else {
    const meta = afdbMetaByAcc[accFull];
    if (meta === "loading" || meta === undefined) {
      plddtNode = <StatusPill tone="neutral" size="sm">loading…</StatusPill>;
    } else if (meta === "error") {
      plddtNode = <StatusPill tone="neutral" size="sm">unavailable</StatusPill>;
    } else {
      versionLabel = meta.latestVersion ? `v${meta.latestVersion}` : "";
      if (typeof meta.globalMetricValue === "number") {
        plddtNode = (
          <StatusPill tone={plddtTone(meta.globalMetricValue)} size="sm">
            Whole pLDDT{" "}
            <strong>{meta.globalMetricValue.toFixed(1)}</strong>
            <InfoTip wide label="About AlphaFold pLDDT">
              {tooltips.afdb_plddt}
            </InfoTip>
          </StatusPill>
        );
        const lowFrac = meta.fractionPlddtLow + meta.fractionPlddtVeryLow;
        disorderedNode = (
          <span className={styles.captionStat}>
            Disordered{" "}
            <strong>{(lowFrac * 100).toFixed(0)}%</strong>
          </span>
        );
      }
    }
  }

  const label = isCanonical
    ? "AlphaFold model"
    : `AlphaFold model · ${(activeVariant as StructureVariantAfdb).label}`;

  return (
    <div className={styles.caption} aria-label="Structure caption">
      <p className={styles.captionStats}>
        <span className={styles.captionStat}>{label}</span>
        {plddtNode ? (
          <>
            <span className={styles.captionSep} aria-hidden="true">·</span>
            <span className={styles.captionStat}>{plddtNode}</span>
          </>
        ) : null}
        {disorderedNode ? (
          <>
            <span className={styles.captionSep} aria-hidden="true">·</span>
            <span className={styles.captionStat}>
              {disorderedNode}
              <InfoTip wide label="About disordered fraction">
                {tooltips.afdb_disordered}
              </InfoTip>
            </span>
          </>
        ) : null}
        <span className={styles.captionSep} aria-hidden="true">·</span>
        <a
          href={afdbUrl}
          target="_blank"
          rel="noopener noreferrer"
          className={styles.captionLink}
        >
          AFDB {accFull}
          {versionLabel ? ` · ${versionLabel}` : ""} ↗
        </a>
      </p>
    </div>
  );
}
