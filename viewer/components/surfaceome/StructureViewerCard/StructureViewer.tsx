"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import { CITATIONS, pubmedUrl } from "../../../lib/citations";
import {
  pickPdbChain,
  projectExperimentalChain,
  type ProjSegment,
} from "../../../lib/experimental-structure";
import { orientPdbForTopology } from "../../../lib/structure-orientation";
import { structureVariantTrack } from "../../../lib/usage-events";
import { TopologyLegend } from "../IsoformsCard/TopologyBar";
import styles from "./StructureViewerCard.module.css";
import { StructureViewerCaption } from "./StructureViewerCaption";
import { fetchStructurePdb } from "./structureViewerFetch";
import {
  makeResiToTopo,
  presentSitesCompartments,
  presentTopologyStates,
} from "./structureViewerHelpers";
import {
  attachViewerResizeObserver,
  styleAndRenderScene,
} from "./structureViewerScene";
import {
  COMPARTMENT_COLOR,
  COMPARTMENT_LEGEND_LABEL,
  type LoadStatus,
  type RenderedResidueRange,
  type StructureVariantAfdb,
  type StructureVariantExperimental,
  type StructureVariantSchwekeHomomer,
  type StructureViewerProps,
  type ViewerInstance,
  type ViewMode,
} from "./structureViewerTypes";
import { useStructureVariants } from "./useStructureVariants";

export type {
  AnchorCompartment,
  CanonicalStructStats,
  StructureVariant,
  StructureVariantAfdb,
  StructureVariantExperimental,
  StructureVariantSchwekeHomomer,
  SurfaceBindAnchor,
} from "./structureViewerTypes";

/**
 * StructureViewer — the 3Dmol.js-backed canvas. Client-only because
 * 3Dmol expects a DOM + WebGL. The 3Dmol module is dynamically
 * imported on mount so the 524 KB library only lands on per-gene
 * pages (not the catalog index). Auto-loads — no click-to-show
 * gate — so the viewer reads as part of the gene-identity surface
 * rather than a hidden affordance.
 */
export function StructureViewer({
  data,
  geneSymbol,
  canonicalStruct,
  proteinName,
  surfaceBindAnchors = [],
  variants = [],
  schwekeHomomer = null,
}: StructureViewerProps) {
  const containerRef = useRef<HTMLDivElement | null>(null);
  const viewerRef = useRef<ViewerInstance | null>(null);
  const resizeObserverRef = useRef<ResizeObserver | null>(null);
  const initialViewRef = useRef<number[] | null>(null);
  const renderSeqRef = useRef(0);

  const [status, setStatus] = useState<LoadStatus>("loading");
  const [errorMsg, setErrorMsg] = useState<string>("");
  const [viewMode, setViewMode] = useState<ViewMode>("topology");
  const [pdbTitles, setPdbTitles] = useState<Record<string, string>>({});
  const [chainOnlyAtomCounts, setChainOnlyAtomCounts] = useState<
    Record<string, number>
  >({});
  const [activeRenderedResidueRange, setActiveRenderedResidueRange] =
    useState<RenderedResidueRange | null>(null);

  const {
    variantIdx,
    selectVariant,
    afdbAvail,
    afdbMetaByAcc,
    effectiveVariants,
    isCanonicalActive,
    activeVariant,
    isExperimentalActive,
    isSchwekeActive,
    activeUniprot,
    activeTopology,
    activeDeepTMHMMType,
    canonAfdbUnavail,
  } = useStructureVariants({ data, variants, schwekeHomomer });

  // Revert sites mode back to topology when switching off Canonical.
  useEffect(() => {
    if (variantIdx !== 0 && viewMode === "sites") {
      setViewMode("topology");
    }
  }, [variantIdx, viewMode]);

  // Pin Schweke topology legend to the residue window actually drawn.
  const legendPresentStates = (() => {
    if (
      isSchwekeActive &&
      activeRenderedResidueRange &&
      activeRenderedResidueRange.variantId === activeVariant?.id &&
      activeTopology
    ) {
      const { min, max } = activeRenderedResidueRange;
      const lo = Math.max(0, min - 1);
      const hi = Math.min(activeTopology.length, max);
      return presentTopologyStates(activeTopology.slice(lo, hi));
    }
    return presentTopologyStates(activeTopology);
  })();

  const hasAnchors = surfaceBindAnchors.length > 0 && isCanonicalActive;

  const renderViewer = useCallback(async () => {
    if (!containerRef.current) return;
    const renderSeq = ++renderSeqRef.current;
    setStatus("loading");
    setErrorMsg("");
    try {
      type Mod3D = typeof import("3dmol");
      const Mod = (await import("3dmol")) as Mod3D & { default?: Mod3D };
      const $3Dmol: Mod3D = Mod.default ?? Mod;

      const schwekeVariant = isSchwekeActive
        ? (activeVariant as StructureVariantSchwekeHomomer)
        : null;
      const expVariant = isExperimentalActive
        ? (activeVariant as StructureVariantExperimental)
        : null;

      const fetched = await fetchStructurePdb({
        schwekeVariant,
        expVariant,
        isCanonicalActive,
        canonAfdbUnavail,
        activeUniprot,
        data,
        hasCachedPdbTitle: expVariant ? expVariant.pdb_id in pdbTitles : true,
      });
      if (fetched.kind === "unavailable") {
        if (renderSeq !== renderSeqRef.current) return;
        setStatus("unavailable");
        setErrorMsg(fetched.message);
        return;
      }
      if (fetched.kind === "nomodel") {
        if (renderSeq !== renderSeqRef.current) return;
        setErrorMsg("");
        setStatus("nomodel");
        return;
      }

      const { rawPdb, expChainId, chainOnlyAtomCount, parsedTitle } = fetched;
      if (expVariant && chainOnlyAtomCount != null) {
        const id = expVariant.pdb_id;
        setChainOnlyAtomCounts((prev) =>
          id in prev ? prev : { ...prev, [id]: chainOnlyAtomCount },
        );
      }
      if (expVariant && parsedTitle) {
        setPdbTitles((prev) => ({ ...prev, [expVariant.pdb_id]: parsedTitle }));
      }

      const effectiveChainId = expVariant
        ? pickPdbChain(rawPdb, expChainId) ?? expChainId
        : null;

      let projSegments: ProjSegment[] = [];
      if (expVariant) {
        projSegments = await projectExperimentalChain(
          {
            pdbId: expVariant.pdb_id,
            uniprotAcc: data.uniprot_acc,
            chainId: expVariant.chain_id,
            unpStart: expVariant.unp_start,
            unpEnd: expVariant.unp_end,
            pdbStart: expVariant.pdb_start,
            approx: expVariant.mappingMode === "approx",
          },
          rawPdb,
          effectiveChainId ?? expChainId,
        );
      }

      const schwekeSkipOrient = schwekeVariant?.ecd_only === true;
      const { pdbText, membrane } = schwekeSkipOrient
        ? { pdbText: rawPdb, membrane: null }
        : expVariant
          ? orientPdbForTopology(rawPdb, activeTopology, {
              chainId: effectiveChainId ?? expChainId,
              resiToTopo: makeResiToTopo(projSegments),
            })
          : orientPdbForTopology(rawPdb, activeTopology);

      const node = containerRef.current;
      if (!node) return;
      const { viewer, initialView, renderedResidueRange } = styleAndRenderScene({
        $3Dmol,
        container: node,
        pdbText,
        membrane,
        data,
        activeVariant,
        schwekeVariant,
        expVariant,
        isCanonicalActive,
        effectiveChainId,
        projSegments,
        activeTopology,
        activeDeepTMHMMType,
        viewMode,
        hasAnchors,
        surfaceBindAnchors,
      });

      if (renderedResidueRange && renderSeq === renderSeqRef.current) {
        setActiveRenderedResidueRange(renderedResidueRange);
      }
      viewerRef.current = viewer;
      if (initialView) {
        initialViewRef.current = initialView;
      }

      resizeObserverRef.current = attachViewerResizeObserver(
        node,
        viewer,
        (view) => {
          initialViewRef.current = view;
        },
      );

      if (renderSeq !== renderSeqRef.current) return;
      setStatus("ready");
    } catch (err) {
      if (renderSeq !== renderSeqRef.current) return;
      const msg = err instanceof Error ? err.message : String(err);
      setErrorMsg(msg);
      setStatus("error");
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [
    data,
    JSON.stringify(surfaceBindAnchors),
    viewMode,
    variantIdx,
    canonAfdbUnavail,
  ]);

  useEffect(() => {
    void renderViewer();
    return () => {
      try {
        resizeObserverRef.current?.disconnect();
      } catch {
        // ignore
      }
      resizeObserverRef.current = null;
      try {
        viewerRef.current?.clear();
      } catch {
        // 3Dmol throws on double-clear; ignore.
      }
      viewerRef.current = null;
    };
  }, [renderViewer]);

  return (
    <div className={styles.viewerShell}>
      <div
        className={styles.variantTabs}
        role="tablist"
        aria-label="Structure variant"
      >
        <button
          type="button"
          role="tab"
          className={`${styles.variantTab} ${canonAfdbUnavail ? styles.variantTabUnavailable : ""}`.trim()}
          data-active={isCanonicalActive}
          data-track={structureVariantTrack("canonical", "Canonical")}
          onClick={() => selectVariant(0)}
          title={
            canonAfdbUnavail
              ? `AlphaFold DB has no model for the canonical sequence of ${geneSymbol} (${data.uniprot_acc}) — showing an experimental structure where one exists.`
              : `AlphaFold model for the canonical ${geneSymbol} (UniProt ${data.uniprot_acc}).`
          }
          aria-selected={isCanonicalActive}
        >
          <span className={styles.variantTabLabel}>Canonical</span>
          <span className={styles.variantTabSub}>{data.uniprot_acc}</span>
        </button>
        {effectiveVariants.map((v, i) => {
          const isActive = variantIdx === i + 1;
          const vUnavail =
            v.source === "afdb" &&
            afdbAvail[(v as StructureVariantAfdb).uniprot_acc] === false;
          return (
            <button
              key={v.id}
              type="button"
              role="tab"
              className={`${styles.variantTab} ${vUnavail ? styles.variantTabUnavailable : ""}`.trim()}
              data-active={isActive}
              data-track={structureVariantTrack(v.source, v.label)}
              onClick={() => selectVariant(i + 1)}
              title={
                vUnavail
                  ? `AlphaFold DB has no model for ${v.label}${v.sublabel ? ` (${v.sublabel})` : ""}.`
                  : v.source === "schweke-homomer"
                    ? `Schweke 2024 AF2 homo-oligomer prediction for ${geneSymbol} — predicted dimer of UniProt ${data.uniprot_acc}.`
                    : v.source === "experimental"
                      ? `Experimental structure ${(v as StructureVariantExperimental).pdb_id.toUpperCase()} (chain ${(v as StructureVariantExperimental).chain_id}) from the PDB.`
                      : `AlphaFold model for ${v.label}${v.sublabel ? ` (${v.sublabel})` : ""}.`
              }
              aria-selected={isActive}
            >
              <span className={styles.variantTabLabel}>{v.label}</span>
              {v.sublabel ? (
                <span className={styles.variantTabSub}>{v.sublabel}</span>
              ) : null}
            </button>
          );
        })}
      </div>

      <div
        ref={containerRef}
        className={styles.viewerCanvas}
        data-status={status}
        role="img"
        aria-label={`3D structure of ${geneSymbol}, AlphaFold DB ${activeUniprot}`}
      >
        {status === "loading" ? (
          <p className={styles.loadingNote}>Loading AlphaFold…</p>
        ) : null}
        {status === "error" ? (
          <div className={styles.errorBox}>
            <p className={styles.errorMsg}>Could not load structure</p>
            <p className={styles.errorDetail}>{errorMsg}</p>
            <button
              type="button"
              className={styles.errorRetry}
              onClick={renderViewer}
            >
              Retry
            </button>
          </div>
        ) : null}
        {status === "nomodel" ? (
          <div className={styles.nomodelBox}>
            <p className={styles.nomodelMsg}>No AlphaFold model available</p>
            <a
              className={styles.nomodelLink}
              href="https://alphafold.ebi.ac.uk/faq"
              target="_blank"
              rel="noopener noreferrer"
            >
              Why some proteins have no model — AlphaFold DB FAQ&nbsp;↗
            </a>
          </div>
        ) : null}
        {status === "unavailable" ? (
          <div className={styles.nomodelBox}>
            <p className={styles.nomodelMsg}>
              Homo-oligomer 3D view unavailable
            </p>
            <p className={styles.nomodelLink} style={{ textAlign: "left" }}>
              {errorMsg}
            </p>
          </div>
        ) : null}
        <button
          type="button"
          className={styles.resetSymbol}
          onClick={() => {
            try {
              const v = viewerRef.current;
              if (!v) return;
              if (initialViewRef.current) {
                v.setView(initialViewRef.current);
              } else {
                v.zoomTo({});
              }
              v.render();
            } catch {
              // 3Dmol can throw on race against teardown / not-yet-ready.
            }
          }}
          title="Reset 3D view (re-center, re-zoom, undo rotation)"
          aria-label="Reset 3D view"
        >
          ↺
        </button>
      </div>

      {hasAnchors ? (
        <div className={styles.controls}>
          <div
            className={styles.modeToggle}
            role="group"
            aria-label="3D viewer mode"
          >
            <button
              type="button"
              className={styles.modeButton}
              data-active={viewMode === "topology"}
              onClick={() => setViewMode("topology")}
              data-track="Structure mode: Topology"
              title="Color the cartoon by DeepTMHMM topology (extracellular / TM / intracellular). All sites render in one purple color; the number label distinguishes them."
            >
              Topology
            </button>
            <button
              type="button"
              className={styles.modeButton}
              data-active={viewMode === "sites"}
              onClick={() => setViewMode("sites")}
              data-track="Structure mode: SURFACE-Bind sites"
              title="Overlay SURFACE-Bind anchor spheres on the topology-colored cartoon: purple = extracellular (antibody-accessible), green = intracellular (NOT accessible from outside the cell), red = signal peptide, gray = TM / unknown. Cartoon + membrane render identically to Topology mode; this view just adds the sphere overlay."
            >
              SURFACE-Bind sites
            </button>
          </div>
        </div>
      ) : null}

      <StructureViewerCaption
        activeVariant={activeVariant}
        canonicalStruct={canonicalStruct}
        proteinName={proteinName}
        canonicalUniprot={data.uniprot_acc}
        afdbMetaByAcc={afdbMetaByAcc}
        pdbTitles={pdbTitles}
        chainOnlyAtomCounts={chainOnlyAtomCounts}
      />

      {viewMode === "sites" && hasAnchors ? (
        <>
          <ul
            className={styles.sitesLegend}
            aria-label="SURFACE-Bind site compartment legend"
          >
            {presentSitesCompartments(surfaceBindAnchors).map(
              ({ compartment, count }) => (
                <li key={compartment} className={styles.sitesLegendItem}>
                  <span
                    className={styles.sitesLegendSwatch}
                    style={{ background: COMPARTMENT_COLOR[compartment] }}
                    aria-hidden="true"
                  />
                  <span className={styles.sitesLegendLabel}>
                    {COMPARTMENT_LEGEND_LABEL[compartment]} ({count})
                  </span>
                </li>
              ),
            )}
          </ul>
          <p className={styles.sitesCitation}>
            {CITATIONS.surfaceBind.authorYear}{" "}
            <a
              href={pubmedUrl(CITATIONS.surfaceBind.pmid)}
              target="_blank"
              rel="noopener noreferrer"
              className={styles.captionLink}
            >
              ↗
            </a>
          </p>
        </>
      ) : (
        <TopologyLegend
          presentStates={legendPresentStates}
          globular={activeDeepTMHMMType === "GLOB"}
        />
      )}
    </div>
  );
}
