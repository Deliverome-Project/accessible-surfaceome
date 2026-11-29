import type { SchwekeHomomerLoaderRow } from "../../../lib/structure-viewer";
import type {
  DeepTMHMMType,
  StructureViewerData,
} from "../../../lib/structure-viewer-types";
import type { SurfaceomeRecord } from "../../../lib/surfaceome-types";
import type {
  StructureVariantAfdb,
  StructureVariantSchwekeHomomer,
  SurfaceBindAnchor,
} from "../StructureViewerCard/StructureViewer";

/** Convert an isoform UniProt id like "P00533-2" into a reader-friendly
 *  tab label ("Isoform 2"). Falls back to the raw id when the suffix
 *  doesn't match the expected pattern. */
export function isoformLabel(isoformId: string): string {
  const m = /-(\d+)$/.exec(isoformId);
  return m ? `Isoform ${m[1]}` : isoformId;
}

/** Best-effort DeepTMHMM type inference from a per-residue topology
 *  string for isoforms that don't carry a rolled-up label. */
export function inferDeepTMHMMType(topology: string): DeepTMHMMType {
  const hasS = topology.includes("S");
  const hasM = topology.includes("M");
  const hasB = topology.includes("B");
  if (hasB) return "BETA";
  if (hasS && hasM) return "SP+TM";
  if (hasM) return "TM";
  if (hasS) return "SP";
  return "GLOB";
}

/** Coerce an OrthologEntry's stored ``deeptmhmm_label`` into the viewer's
 *  DeepTMHMMType, falling back to per-residue topology inference. */
export function coerceDeepTMHMMType(
  label: string | null | undefined,
  topology: string,
): DeepTMHMMType {
  const known = ["TM", "SP+TM", "SP", "BETA", "GLOB"] as const;
  if (label && (known as readonly string[]).includes(label)) {
    return label as (typeof known)[number];
  }
  return inferDeepTMHMMType(topology);
}

/** Assemble the full Schweke homo-oligomer StructureViewer variant from
 *  the loader row + canonical structureData. */
export function buildSchwekeHomomerVariant(
  schwekeHomomer: SchwekeHomomerLoaderRow | null | undefined,
  structureData: StructureViewerData,
): StructureVariantSchwekeHomomer | null {
  if (!schwekeHomomer) return null;
  const n = schwekeHomomer.stoichiometry;
  const sub =
    n === 2
      ? schwekeHomomer.ecd_only
        ? "ECD Dimer · Schweke 2024"
        : "Dimer · Schweke 2024"
      : `${n}-Mer (c${n}) · Schweke 2024`;
  return {
    source: "schweke-homomer",
    id: `schweke-${schwekeHomomer.uniprot_acc}-V1-${schwekeHomomer.af_model_num}-c${n}`,
    label: "Homo-oligomer",
    sublabel: sub,
    uniprot_acc: schwekeHomomer.uniprot_acc,
    pdb_url: schwekeHomomer.pdb_url,
    af_model_num: schwekeHomomer.af_model_num,
    ecd_only: schwekeHomomer.ecd_only,
    stoichiometry: n,
    topology: structureData.topology,
    deeptmhmm_type: structureData.deeptmhmm_type,
  };
}

/** Map SURFACE-Bind site anchors onto DeepTMHMM compartments for the 3D
 *  viewer's Sites focus overlay. */
export function buildSurfaceBindAnchors(
  rec: SurfaceomeRecord,
  topology: string,
): SurfaceBindAnchor[] {
  return rec.deterministic_features.surface_bind.sites.map((s) => {
    const idx = s.anchor_residue - 1;
    const ch = idx >= 0 && idx < topology.length ? topology.charAt(idx) : "?";
    const compartment =
      ch === "O"
        ? ("extracellular" as const)
        : ch === "I"
          ? ("intracellular" as const)
          : ch === "M"
            ? ("membrane" as const)
            : ch === "S"
              ? ("signal" as const)
              : ("unknown" as const);
    return {
      siteId: s.site_id,
      residue: s.anchor_residue,
      compartment,
    };
  });
}

/** Build the isoform (first 3 non-canonical) + canonical mouse/cyno
 *  ortholog variant tab descriptors for <StructureViewer>. */
export function buildStructureVariants(
  rec: SurfaceomeRecord,
): StructureVariantAfdb[] {
  const isoVariants: StructureVariantAfdb[] =
    rec.deterministic_features.isoform_topologies
      .filter((iso) => iso.isoform_id !== rec.gene.uniprot_acc)
      .slice(0, 3)
      .map((iso) => ({
        source: "afdb",
        id: `iso-${iso.isoform_id}`,
        label: isoformLabel(iso.isoform_id),
        sublabel: iso.isoform_id,
        uniprot_acc: iso.uniprot_acc,
        uniprot_acc_full: iso.isoform_id,
        topology: iso.per_residue_topology,
        deeptmhmm_type: inferDeepTMHMMType(iso.per_residue_topology),
      }));

  const orthologVariants: StructureVariantAfdb[] = (
    [
      ["mouse", "Mouse ortholog"],
      ["cynomolgus", "Cyno ortholog"],
    ] as const
  ).flatMap(([species, label]) =>
    rec.deterministic_features.orthologs[species]
      .filter((o) => o.is_canonical && !!o.per_residue_topology)
      .map((o) => {
        const topo = o.per_residue_topology as string;
        return {
          source: "afdb" as const,
          id: `ortholog-${species}-${o.ortholog_uniprot_acc}`,
          label,
          sublabel: o.ortholog_uniprot_acc,
          uniprot_acc: o.ortholog_uniprot_acc,
          uniprot_acc_full: o.ortholog_uniprot_acc,
          topology: topo,
          deeptmhmm_type: coerceDeepTMHMMType(o.deeptmhmm_label, topo),
        };
      }),
  );

  return [...isoVariants, ...orthologVariants];
}
