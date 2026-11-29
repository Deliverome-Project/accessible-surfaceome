"use client";

import { useEffect, useMemo, useRef, useState } from "react";
import {
  isCleanStructure,
  pickBestStructure,
  type PDBeBestStructure,
} from "../../../lib/experimental-structure";
import {
  alphafoldPredictionApiUrl,
  type StructureViewerData,
} from "../../../lib/structure-viewer-types";
import type {
  AfdbVariantMeta,
  StructureVariant,
  StructureVariantAfdb,
  StructureVariantSchwekeHomomer,
} from "./structureViewerTypes";

/**
 * Manage variant tab selection, PDBe best-structure discovery, AFDB
 * availability probing, auto-defaulting when canonical AFDB is absent,
 * and lazy AFDB metadata fetching for captions.
 */
export function useStructureVariants(args: {
  data: StructureViewerData;
  variants: StructureVariant[];
  schwekeHomomer: StructureVariantSchwekeHomomer | null;
}) {
  const { data, variants, schwekeHomomer } = args;
  const [variantIdx, setVariantIdx] = useState<number>(0);
  const [afdbAvail, setAfdbAvail] = useState<
    Record<string, boolean | "loading">
  >({});
  const userPickedRef = useRef(false);
  const [pdbeCandidate, setPdbeCandidate] = useState<
    PDBeBestStructure | "loading" | null
  >("loading");
  const [afdbMetaByAcc, setAfdbMetaByAcc] = useState<
    Record<string, AfdbVariantMeta | "loading" | "error">
  >({});

  // PDBe best_structures lookup on mount per gene.
  useEffect(() => {
    let cancelled = false;
    async function fetchPDBe() {
      try {
        const r = await fetch(
          `https://www.ebi.ac.uk/pdbe/api/mappings/best_structures/${data.uniprot_acc}`,
          { cache: "force-cache" },
        );
        if (!r.ok) {
          if (!cancelled) setPdbeCandidate(null);
          return;
        }
        const j = (await r.json()) as Record<string, PDBeBestStructure[]>;
        const candidates = j[data.uniprot_acc] ?? [];
        const chosen = pickBestStructure(candidates);
        if (!cancelled) setPdbeCandidate(chosen);
      } catch {
        if (!cancelled) setPdbeCandidate(null);
      }
    }
    fetchPDBe();
    return () => {
      cancelled = true;
    };
  }, [data.uniprot_acc]);

  // Probe AFDB availability for canonical + every AFDB variant on mount.
  useEffect(() => {
    let cancelled = false;
    const accs = Array.from(
      new Set([
        data.uniprot_acc,
        ...variants
          .filter((v): v is StructureVariantAfdb => v.source === "afdb")
          .map((v) => v.uniprot_acc),
      ]),
    );
    setAfdbAvail(Object.fromEntries(accs.map((a) => [a, "loading" as const])));
    (async () => {
      const entries = await Promise.all(
        accs.map(async (acc): Promise<[string, boolean]> => {
          try {
            const r = await fetch(alphafoldPredictionApiUrl(acc), {
              cache: "force-cache",
            });
            if (!r.ok) return [acc, false];
            // Require an entry whose uniprotAccession matches the exact
            // accession requested (avoid isoform substitution on LRP1).
            const j = (await r.json()) as Array<{
              uniprotAccession?: string;
            }>;
            const hasCanonicalModel =
              Array.isArray(j) && j.some((e) => e.uniprotAccession === acc);
            return [acc, hasCanonicalModel];
          } catch {
            return [acc, true];
          }
        }),
      );
      if (!cancelled) setAfdbAvail(Object.fromEntries(entries));
    })();
    return () => {
      cancelled = true;
    };
    // Variant identity is captured by the joined-id key.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [data.uniprot_acc, variants.map((v) => v.id).join(",")]);

  // Effective variants: Schweke → isoforms/orthologs → experimental.
  const effectiveVariants: StructureVariant[] = useMemo(() => {
    const v: StructureVariant[] = [];
    if (schwekeHomomer) v.push(schwekeHomomer);
    v.push(...variants);
    if (pdbeCandidate && pdbeCandidate !== "loading") {
      v.push({
        source: "experimental",
        id: `exp-${pdbeCandidate.pdb_id}-${pdbeCandidate.chain_id}`,
        label: "Experimental",
        sublabel: `${pdbeCandidate.pdb_id.toUpperCase()} · ${pdbeCandidate.chain_id}`,
        topology: data.topology,
        deeptmhmm_type: data.deeptmhmm_type,
        pdb_id: pdbeCandidate.pdb_id,
        chain_id: pdbeCandidate.chain_id,
        unp_start: pdbeCandidate.unp_start,
        unp_end: pdbeCandidate.unp_end,
        pdb_start: pdbeCandidate.start,
        pdb_end: pdbeCandidate.end,
        mappingMode: isCleanStructure(pdbeCandidate) ? "clean" : "approx",
        experimental_method: pdbeCandidate.experimental_method,
        resolution: pdbeCandidate.resolution,
        coverage: pdbeCandidate.coverage,
      });
    }
    return v;
  }, [
    variants,
    schwekeHomomer,
    pdbeCandidate,
    data.topology,
    data.deeptmhmm_type,
  ]);

  const isCanonicalActive = variantIdx === 0;
  const activeVariant: StructureVariant | null = isCanonicalActive
    ? null
    : effectiveVariants[variantIdx - 1] ?? null;
  const isExperimentalActive = activeVariant?.source === "experimental";
  const isSchwekeActive = activeVariant?.source === "schweke-homomer";
  const activeUniprot =
    activeVariant && activeVariant.source === "afdb"
      ? activeVariant.uniprot_acc
      : data.uniprot_acc;
  const activeTopology = activeVariant?.topology ?? data.topology;
  const activeDeepTMHMMType =
    activeVariant?.deeptmhmm_type ?? data.deeptmhmm_type;
  const canonAfdbUnavail = afdbAvail[data.uniprot_acc] === false;

  // Auto-default when AFDB has no canonical model: prefer Experimental
  // PDB, then first available AFDB isoform.
  useEffect(() => {
    if (userPickedRef.current) return;
    if (afdbAvail[data.uniprot_acc] !== false) return;
    const expIdx = effectiveVariants.findIndex(
      (v) => v.source === "experimental",
    );
    if (expIdx >= 0) {
      userPickedRef.current = true;
      setVariantIdx(expIdx + 1);
      return;
    }
    if (pdbeCandidate === "loading") return;
    const isoIdx = effectiveVariants.findIndex(
      (v) =>
        v.source === "afdb" &&
        afdbAvail[(v as StructureVariantAfdb).uniprot_acc] !== false,
    );
    if (isoIdx >= 0) {
      userPickedRef.current = true;
      setVariantIdx(isoIdx + 1);
    }
  }, [afdbAvail, effectiveVariants, data.uniprot_acc, pdbeCandidate]);

  // Lazy-fetch AFDB metadata for canonical (live version) or AFDB variants.
  // CRITICAL: afdbMetaByAcc is intentionally omitted from deps so writing
  // "loading" doesn't cancel the in-flight request.
  useEffect(() => {
    let accCandidate: string | null;
    if (!activeVariant) {
      accCandidate = data.uniprot_acc;
    } else if (activeVariant.source === "afdb") {
      accCandidate =
        activeVariant.uniprot_acc_full ?? activeVariant.uniprot_acc;
    } else {
      return;
    }
    if (!accCandidate || accCandidate in afdbMetaByAcc) return;
    const acc = accCandidate;
    let cancelled = false;
    setAfdbMetaByAcc((prev) => ({ ...prev, [acc]: "loading" }));
    (async () => {
      try {
        const r = await fetch(
          `https://alphafold.ebi.ac.uk/api/prediction/${acc}`,
          { cache: "force-cache" },
        );
        if (!r.ok) throw new Error(`AFDB API ${r.status}`);
        const j = (await r.json()) as Array<{
          uniprotAccession?: string;
          entryId?: string;
          latestVersion?: number;
          globalMetricValue?: number;
          fractionPlddtLow?: number;
          fractionPlddtVeryLow?: number;
        }>;
        const entry = j.find((e) => e.uniprotAccession === acc) ?? j[0];
        if (!entry) throw new Error("empty AFDB response");
        if (cancelled) return;
        setAfdbMetaByAcc((prev) => ({
          ...prev,
          [acc]: {
            latestVersion: entry.latestVersion ?? null,
            entryId: entry.entryId ?? null,
            globalMetricValue: entry.globalMetricValue ?? null,
            fractionPlddtLow: entry.fractionPlddtLow ?? 0,
            fractionPlddtVeryLow: entry.fractionPlddtVeryLow ?? 0,
          },
        }));
      } catch {
        if (cancelled) return;
        setAfdbMetaByAcc((prev) => ({ ...prev, [acc]: "error" }));
      }
    })();
    return () => {
      cancelled = true;
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [activeVariant, data.uniprot_acc]);

  const selectVariant = (idx: number) => {
    userPickedRef.current = true;
    setVariantIdx(idx);
  };

  return {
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
  };
}
