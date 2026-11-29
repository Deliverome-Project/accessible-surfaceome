"use client";

import type { ProjSegment } from "../../../lib/experimental-structure";
import type { orientPdbForTopology } from "../../../lib/structure-orientation";
import {
  MEMBRANE_COLOR,
  TOPOLOGY_COLORS,
  type StructureViewerData,
} from "../../../lib/structure-viewer-types";
import {
  computeTopologyRanges,
  darkenHex,
  extractChainIds,
  extractRenderedResidueRange,
} from "./structureViewerHelpers";
import {
  COMPARTMENT_COLOR,
  COMPARTMENT_GLYPH,
  MEMBRANE_OPACITY,
  SCHWEKE_ODD_CHAIN_DARKEN_FRACTION,
  SPHERE_RADIUS,
  type RenderedResidueRange,
  type StructureVariant,
  type StructureVariantExperimental,
  type StructureVariantSchwekeHomomer,
  type SurfaceBindAnchor,
  type ViewerInstance,
  type ViewMode,
} from "./structureViewerTypes";

type Mod3D = typeof import("3dmol");
type MembraneBox = ReturnType<typeof orientPdbForTopology>["membrane"];

export interface RenderSceneResult {
  viewer: ViewerInstance;
  initialView: number[] | null;
  renderedResidueRange: RenderedResidueRange | null;
}

/**
 * Create the 3Dmol viewer inside `container`, load `pdbText`, apply
 * variant/mode-specific cartoon styles, SURFACE-Bind anchor spheres +
 * labels, atom-framed camera fit, membrane slab, and size-gated initial
 * render.
 */
export function styleAndRenderScene(args: {
  $3Dmol: Mod3D;
  container: HTMLDivElement;
  pdbText: string;
  membrane: MembraneBox;
  data: StructureViewerData;
  activeVariant: StructureVariant | null;
  schwekeVariant: StructureVariantSchwekeHomomer | null;
  expVariant: StructureVariantExperimental | null;
  isCanonicalActive: boolean;
  effectiveChainId: string | null;
  projSegments: ProjSegment[];
  activeTopology: string;
  activeDeepTMHMMType: StructureViewerData["deeptmhmm_type"];
  viewMode: ViewMode;
  hasAnchors: boolean;
  surfaceBindAnchors: SurfaceBindAnchor[];
}): RenderSceneResult {
  const {
    $3Dmol,
    container,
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
  } = args;

  const viewer = $3Dmol.createViewer(container, {
    backgroundColor: "white",
    antialias: true,
  });
  viewer.addModel(pdbText, "pdb");

  let renderedResidueRange: RenderedResidueRange | null = null;

  // Keep cartoon opacity at 1.0 in all modes so WebGL transparent
  // ordering against the membrane slab renders identically across modes.
  if (schwekeVariant) {
    const chainIds = extractChainIds(pdbText);
    const nChains = chainIds.length;
    const range = extractRenderedResidueRange(pdbText);
    if (range && activeVariant) {
      renderedResidueRange = {
        variantId: activeVariant.id,
        min: range.min,
        max: range.max,
      };
    }
    const schwekeRanges = data.topology_ranges;
    chainIds.forEach((chainId, ci) => {
      const darkenFraction =
        nChains > 1 && ci % 2 === 1 ? SCHWEKE_ODD_CHAIN_DARKEN_FRACTION : 0;
      const baseColor = darkenHex(
        activeDeepTMHMMType === "GLOB"
          ? TOPOLOGY_COLORS.M
          : TOPOLOGY_COLORS.B,
        darkenFraction,
      );
      viewer.setStyle(
        { chain: chainId },
        { cartoon: { color: baseColor, opacity: 1.0 } },
      );
      (["M", "O", "I", "S", "B"] as const).forEach((state) => {
        const color = darkenHex(
          activeDeepTMHMMType === "GLOB"
            ? TOPOLOGY_COLORS.M
            : TOPOLOGY_COLORS[state],
          darkenFraction,
        );
        (schwekeRanges[state] ?? []).forEach(([start, end]) => {
          viewer.setStyle(
            { chain: chainId, resi: `${start}-${end}` },
            {
              cartoon: { color, opacity: 1.0 },
              line: { color, linewidth: 1.2 },
            },
          );
        });
      });
    });
  } else if (viewMode === "sites") {
    const baseSel =
      expVariant && effectiveChainId ? { chain: effectiveChainId } : {};
    viewer.setStyle(baseSel, {
      cartoon: { color: "#D6D9DE" },
    });
  } else {
    const baseSel =
      expVariant && effectiveChainId ? { chain: effectiveChainId } : {};
    const baseColor =
      activeDeepTMHMMType === "GLOB"
        ? TOPOLOGY_COLORS.M
        : TOPOLOGY_COLORS.B;
    viewer.setStyle(baseSel, { cartoon: { color: baseColor } });
    const ranges = isCanonicalActive
      ? data.topology_ranges
      : computeTopologyRanges(activeTopology);
    (["M", "O", "I", "S", "B"] as const).forEach((state) => {
      const color =
        activeDeepTMHMMType === "GLOB"
          ? TOPOLOGY_COLORS.M
          : TOPOLOGY_COLORS[state];
      (ranges[state] ?? []).forEach(([start, end]) => {
        if (expVariant) {
          projSegments.forEach((seg) => {
            const a = Math.max(start, seg.unpLo);
            const b = Math.min(end, seg.unpHi);
            if (b < a) return;
            const sel: Record<string, unknown> = {
              resi: `${a + seg.offset}-${b + seg.offset}`,
            };
            if (effectiveChainId) sel.chain = effectiveChainId;
            viewer.setStyle(sel, {
              cartoon: { color },
              line: { color, linewidth: 1.2 },
            });
          });
        } else {
          viewer.setStyle(
            { resi: `${start}-${end}` },
            { cartoon: { color }, line: { color, linewidth: 1.2 } },
          );
        }
      });
    });
  }

  // SURFACE-Bind anchor overlay — rendered only in sites mode on canonical.
  const viewerExt = viewer as ViewerInstance;
  const shouldRenderAnchors =
    viewMode === "sites" && hasAnchors && !schwekeVariant;
  for (let i = 0; shouldRenderAnchors && i < surfaceBindAnchors.length; i += 1) {
    const { siteId, residue, compartment } = surfaceBindAnchors[i];
    const color = COMPARTMENT_COLOR[compartment];
    const sel = { resi: residue, atom: "CA" };
    if (typeof viewerExt.addStyle === "function") {
      viewerExt.addStyle(sel, {
        sphere: { color, radius: SPHERE_RADIUS, opacity: 0.94 },
      });
    } else {
      viewer.setStyle(sel, {
        sphere: { color, radius: SPHERE_RADIUS, opacity: 0.94 },
      });
    }
    if (typeof viewerExt.addLabel === "function") {
      viewerExt.addLabel(`${siteId + 1}·${COMPARTMENT_GLYPH[compartment]}`, {
        position: { resi: residue, atom: "CA" },
        backgroundColor: color,
        backgroundOpacity: 0.94,
        fontColor: "white",
        fontSize: 12,
        borderThickness: 0,
        inFront: true,
        screenOffset: { x: 16, y: -16 },
      });
    }
  }

  // Frame on atoms BEFORE adding the wider membrane slab.
  viewer.zoomTo({});

  if (membrane) {
    viewer.addBox({
      corner: {
        x: membrane.xCenter - membrane.xExtent,
        y: membrane.yMin,
        z: membrane.zCenter - membrane.zExtent,
      },
      dimensions: {
        w: membrane.xExtent * 2,
        h: membrane.yMax - membrane.yMin,
        d: membrane.zExtent * 2,
      },
      color: MEMBRANE_COLOR,
      opacity: MEMBRANE_OPACITY,
      wireframe: false,
    });
  }

  // Skip initial render() if container is zero-sized to avoid WebGL
  // GL_INVALID_FRAMEBUFFER_OPERATION warnings.
  const hasSize = container.clientWidth > 0 && container.clientHeight > 0;
  if (hasSize) {
    viewer.render();
  }

  let initialView: number[] | null = null;
  if (hasSize) {
    try {
      initialView = viewerExt.getView();
    } catch {
      // Older 3Dmol builds may not expose getView.
    }
  }

  return {
    viewer: viewerExt,
    initialView,
    renderedResidueRange,
  };
}

/** Attach a ResizeObserver that re-fits the 3Dmol canvas on non-zero
 *  layout changes and updates the stored reset pose. */
export function attachViewerResizeObserver(
  node: HTMLDivElement,
  viewer: ViewerInstance,
  onViewUpdate: (view: number[]) => void,
): ResizeObserver | null {
  if (typeof ResizeObserver === "undefined") return null;
  const ro = new ResizeObserver((entries) => {
    const entry = entries[0];
    if (
      !entry ||
      entry.contentRect.width === 0 ||
      entry.contentRect.height === 0
    ) {
      return;
    }
    try {
      viewer.resize();
      viewer.zoomTo({});
      viewer.render();
      try {
        onViewUpdate(viewer.getView());
      } catch {
        // ignore if getView is unavailable
      }
    } catch {
      // 3Dmol throws on race against teardown; ignore.
    }
  });
  ro.observe(node);
  return ro;
}
