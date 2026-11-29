import { fetchExperimentalPdb } from "../../../lib/experimental-structure";
import {
  alphafoldPdbUrl,
  alphafoldPredictionApiUrl,
  type AlphafoldPredictionEntry,
  type StructureViewerData,
} from "../../../lib/structure-viewer-types";
import { parsePdbTitle } from "./structureViewerHelpers";
import type {
  StructureVariantExperimental,
  StructureVariantSchwekeHomomer,
} from "./structureViewerTypes";

export type FetchStructureResult =
  | {
      kind: "ok";
      rawPdb: string;
      expChainId: string;
      chainOnlyAtomCount: number | null;
      parsedTitle: string | null;
    }
  | { kind: "nomodel" }
  | { kind: "unavailable"; message: string };

/**
 * Fetch the raw PDB text for the currently active structure variant:
 *   - Schweke homo-oligomer: static/R2 PDB URL with one cache-busting retry on 404
 *   - Experimental: RCSB/mmCIF fetch via `fetchExperimentalPdb` + PDB TITLE parse
 *   - AFDB (canonical or isoform/ortholog): baked URL or prediction-API-first with
 *     404 fallback and canonical-unavailability guard
 */
export async function fetchStructurePdb(args: {
  schwekeVariant: StructureVariantSchwekeHomomer | null;
  expVariant: StructureVariantExperimental | null;
  isCanonicalActive: boolean;
  canonAfdbUnavail: boolean;
  activeUniprot: string;
  data: StructureViewerData;
  hasCachedPdbTitle: boolean;
}): Promise<FetchStructureResult> {
  const {
    schwekeVariant,
    expVariant,
    isCanonicalActive,
    canonAfdbUnavail,
    activeUniprot,
    data,
    hasCachedPdbTitle,
  } = args;

  if (schwekeVariant) {
    let resp = await fetch(schwekeVariant.pdb_url, {
      cache: "force-cache",
    });
    // R2 sends its 404 with no Cache-Control; retry once past the cache.
    if (!resp.ok) {
      resp = await fetch(schwekeVariant.pdb_url, { cache: "reload" });
    }
    if (!resp.ok) {
      return {
        kind: "unavailable",
        message:
          `Schweke 2024 predicts ${schwekeVariant.uniprot_acc} is a ` +
          `homo-${schwekeVariant.stoichiometry}-mer, but the model ` +
          `PDB file (${schwekeVariant.pdb_url.split("/").pop()}) ` +
          "hasn't been ingested yet. The homomer signal still " +
          "informs the accessibility-risks card; only the 3D view " +
          "is unavailable until the file is added.",
      };
    }
    const rawPdb = await resp.text();
    return {
      kind: "ok",
      rawPdb,
      expChainId: "",
      chainOnlyAtomCount: null,
      parsedTitle: null,
    };
  }

  if (expVariant) {
    const exp = await fetchExperimentalPdb(
      expVariant.pdb_id,
      expVariant.chain_id,
    );
    const parsedTitle = hasCachedPdbTitle ? null : parsePdbTitle(exp.rawPdb);
    return {
      kind: "ok",
      rawPdb: exp.rawPdb,
      expChainId: exp.chainId,
      chainOnlyAtomCount: exp.chainOnlyAtomCount ?? null,
      parsedTitle,
    };
  }

  // Canonical AFDB unavailability guard (prevents silently swapping in an
  // alternative isoform model when AFDB has no canonical model).
  if (isCanonicalActive && canonAfdbUnavail) {
    return { kind: "nomodel" };
  }

  let pdbUrl: string | null = isCanonicalActive ? (data.pdb_url ?? null) : null;
  if (!pdbUrl) {
    try {
      const apiResp = await fetch(alphafoldPredictionApiUrl(activeUniprot));
      if (apiResp.ok) {
        const entries =
          (await apiResp.json()) as AlphafoldPredictionEntry[];
        pdbUrl = entries[0]?.pdbUrl ?? null;
      }
    } catch {
      // Fall through to default AFDB URL below.
    }
  }
  if (!pdbUrl) pdbUrl = alphafoldPdbUrl(activeUniprot);

  let pdbResp = await fetch(pdbUrl, { cache: "force-cache" });

  // Defensive retry for a stale baked URL that aged out on AFDB.
  if (pdbResp.status === 404) {
    try {
      const apiResp = await fetch(alphafoldPredictionApiUrl(activeUniprot));
      if (apiResp.ok) {
        const entries =
          (await apiResp.json()) as AlphafoldPredictionEntry[];
        if (entries[0]?.pdbUrl && entries[0].pdbUrl !== pdbUrl) {
          pdbUrl = entries[0].pdbUrl;
          pdbResp = await fetch(pdbUrl, { cache: "force-cache" });
        }
      }
    } catch {
      // Fall through to status check below.
    }
  }

  if (!pdbResp.ok) {
    if (pdbResp.status === 404) {
      return { kind: "nomodel" };
    }
    throw new Error(
      `AlphaFold DB returned ${pdbResp.status} for ${activeUniprot}`,
    );
  }

  const rawPdb = await pdbResp.text();
  return {
    kind: "ok",
    rawPdb,
    expChainId: "",
    chainOnlyAtomCount: null,
    parsedTitle: null,
  };
}
