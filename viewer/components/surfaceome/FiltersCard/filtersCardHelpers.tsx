"use client";

import type { ReactNode } from "react";
import {
  CITATIONS,
  pubmedUrl,
  TYPICAL_ANTIBODY_INTERFACE_A2,
} from "../../../lib/citations";
import type { OrthologEntry, SurfaceomeRecord } from "../../../lib/surfaceome-types";
import { tooltips } from "../../../lib/tooltips";
import { ChipLabelValue } from "../ChipLabelValue/ChipLabelValue";
import { StatusPill } from "../StatusPill/StatusPill";

export type Tone = "success" | "warn" | "danger" | "neutral" | "teal" | "lavender" | "amber";

export interface FilterGroup {
  label: string;
  provenance: "llm" | "deterministic";
  pills: ReactNode[];
  linkTo?: string;
}

export interface GroupMeta {
  title: ReactNode;
  links?: { href: string; label: string }[];
}

/** Positive boolean — ``true`` = good = green. Rendered as a
 *  `label · YES/NO` chip (shared label·value style) instead of a ✓/✗
 *  glyph. */
export function positiveBoolPill(label: string, value: boolean) {
  return (
    <StatusPill tone={value ? "success" : "neutral"} size="sm">
      <ChipLabelValue label={label} value={value ? "yes" : "no"} />
    </StatusPill>
  );
}

// --- UniProt SIMILARITY family parser --------------------------------

export type UniprotFamilyLevel = "superfamily" | "family" | "subfamily";

export function parseUniprotFamily(
  raw: string,
): { level: UniprotFamilyLevel; name: string }[] {
  return raw
    .split(/\.\s+/)
    .map((seg) => seg.trim())
    .filter(Boolean)
    .map((seg) => {
      if (/\s*superfamily$/i.test(seg)) {
        const name = seg.replace(/\s*superfamily$/i, "").trim();
        return { level: "superfamily" as const, name: name || seg };
      }
      if (/\s*subfamily$/i.test(seg)) {
        const name = seg.replace(/\s*subfamily$/i, "").trim();
        return { level: "subfamily" as const, name: name || seg };
      }
      if (/\s*family$/i.test(seg)) {
        const name = seg.replace(/\s*family$/i, "").trim();
        return { level: "family" as const, name: name || seg };
      }
      return { level: "family" as const, name: seg };
    });
}

// --- graded-value tone mappers ---------------------------------------

export function ecdAccessibilityTone(v: string): Tone {
  if (v === "large" || v === "moderate") return "success";
  if (v === "small") return "warn";
  if (v === "minimal" || v === "none") return "danger";
  return "neutral";
}

/** Contradicting-evidence severity tone — higher severity is WORSE.
 *  `none` (no contradictions) reads as clean/green alongside `low`. */
export function contradictionTone(v: string): Tone {
  if (v === "high") return "danger";
  if (v === "moderate") return "warn";
  if (v === "low" || v === "none") return "success";
  return "neutral"; // unclear
}

/**
 * Ortholog ECD identity tone — higher conservation is BETTER.
 */
export function orthologIdentityTone(pct: number | null): Tone {
  if (pct == null) return "neutral";
  if (pct >= 85) return "success";
  if (pct >= 60) return "warn";
  return "danger";
}

/**
 * Paralog max-ECD-identity tone — higher identity is WORSE.
 */
export function paralogIdentityTone(pct: number | null): Tone {
  if (pct == null) return "success";
  if (pct > 80) return "danger";
  if (pct >= 60) return "warn";
  return "success";
}

/**
 * Build the ortholog pill label + tone. Handles the ECD-less case by
 * falling back to BioMart full-length identity.
 */
export function orthologPillLabel(
  ecdPct: number | null,
  entries: OrthologEntry[],
): { text: string; tone: Tone; title?: string } {
  if (ecdPct != null) {
    return { text: `${ecdPct.toFixed(1)}% ECD`, tone: orthologIdentityTone(ecdPct) };
  }
  if (entries.length === 0) {
    return { text: "no Compara ortholog", tone: "neutral" };
  }
  const canonical = entries.find((e) => e.is_canonical) ?? entries[0];
  const fullPct = canonical.full_length_pct_identity_to_human_canonical;
  return {
    text: fullPct != null ? `${fullPct.toFixed(1)}% full-length (no ECD)` : "ortholog · no ECD",
    tone: orthologIdentityTone(fullPct),
    title:
      "Human protein has no ECD to compare (e.g. inner-leaflet, soluble, GPI-anchored). Showing full-length BioMart % identity instead.",
  };
}

// --- Tooltip rationale constants -------------------------------------

export const TT_TM_COUNT =
  "Transmembrane helix count from DeepTMHMM (deterministic).";

export const TT_UNIPROT_FAMILY =
  "UniProt's curated family classification, parsed from the Swiss-Prot " +
  "SIMILARITY annotation into its superfamily / family / subfamily " +
  "levels. Deterministic registry ground truth resolved from the " +
  "identifier bundle — NOT model output. Cross-check it against the " +
  "model's high-level Family call in the executive summary.";

export const TT_HGNC_GROUP =
  "HGNC's curator-assigned gene group(s) for this gene — a gene can " +
  "belong to several. Deterministic registry ground truth resolved " +
  "from the identifier bundle — NOT model output. Cross-check it " +
  "against the model's high-level Family call in the executive summary.";

// --- Per-group label metadata ----------------------------------------

export function buildGroupMeta(
  rec: SurfaceomeRecord,
  hasUniprotFamily: boolean,
  hasHgncFamily: boolean,
): Record<string, GroupMeta> {
  const es = rec.executive_summary;
  return {
    ...(es.accessibility_context_summary
      ? {
          "Accessibility context": {
            title: es.accessibility_context_summary,
          },
        }
      : {}),
    "Family & gene group": {
      title:
        "Registry classification from two deterministic sources: " +
        "UniProt's Swiss-Prot SIMILARITY line (split into superfamily / " +
        "family / subfamily levels) and HGNC's curator-assigned gene " +
        "group membership (a gene can belong to several). Both resolved " +
        "from the identifier bundle, not model output — compare against " +
        "the LLM's Family call above.",
      links: [
        ...(hasUniprotFamily
          ? [
              {
                href: `https://www.uniprot.org/uniprotkb/${rec.gene.uniprot_acc}/entry#family_and_domains`,
                label: "UniProt",
              },
            ]
          : []),
        ...(hasHgncFamily
          ? [
              {
                href: "https://www.genenames.org/data/genegroup/",
                label: "HGNC gene groups",
              },
            ]
          : []),
      ],
    },
    Accessibility: {
      title:
        "Synthesizer rollups of the accessibility verdict + supporting " +
        "structured signals (surface_accessibility, confidence, " +
        "state_dependence, surface_call_reason, evidence_grade, " +
        "ECD-size class, evidence density). Same fields the catalog " +
        "filters on.",
    },
    Expression: {
      title: (
        <>
          Expression rows are bucketed by their strongest cited
          evidence_type:
          <ul style={{ margin: "0.4rem 0 0", paddingLeft: "1.1rem" }}>
            <li>
              <em>surface</em> — direct surface assay (flow / surface
              biotinylation / surface MS)
            </li>
            <li>
              <em>bulk</em> — protein-level non-surface (IHC / IF /
              Western blot)
            </li>
            <li>
              <em>other</em> — review assertions, functional assays,
              database annotations
            </li>
          </ul>
          <strong>RNA-only rows are dropped</strong> (RNA-seq / scRNA /
          RT-qPCR / in-situ hybridization / Northern / microarray) —
          RNA doesn&apos;t demonstrate the protein is made, let alone
          surface-accessible.
          <br />
          <br />
          See <a href="#section-expression">§Expression</a> for the
          per-row Source column + the &quot;N RNA-only rows hidden&quot;
          rollup.
        </>
      ),
    },
    "Cross-species": {
      title: tooltips.ortholog_species_relevance,
      links: [
        { href: "https://www.ensembl.org/info/genome/compara/index.html", label: "Ensembl Compara" },
      ],
    },
    Paralogs: {
      title: tooltips.paralog_specificity,
      links: [
        { href: "https://www.ensembl.org/info/genome/compara/index.html", label: "Ensembl Compara" },
      ],
    },
    Topology: {
      title:
        "DeepTMHMM-predicted membrane topology for the canonical " +
        "isoform: TM helix count + which termini face the " +
        "extracellular vs intracellular side + ECD-size accessibility " +
        "class (large / moderate / small / minimal / none — derived " +
        "from ECD residue length per the Ramaraj 2012 antibody-epitope " +
        "thresholds). Drives the subcategory axis (single_pass_T1 / " +
        "multi_pass / GPCR / etc.).",
      links: [
        { href: "https://dtu.biolib.com/DeepTMHMM", label: "DeepTMHMM" },
      ],
    },
    "Candidate sites": {
      title:
        `SURFACE-Bind (Correia lab, ${CITATIONS.surfaceBind.authorYear}, ` +
        `PMID ${CITATIONS.surfaceBind.pmid}, PNAS) scores extracellular ` +
        "surface patches for designability by de novo protein binders. " +
        "Each EC site is a patch where its MaSIF model found geometry / " +
        "chemistry compatible with a designable binder; '≥ typical " +
        "interface' counts the patches whose buried area reaches the " +
        `~${TYPICAL_ANTIBODY_INTERFACE_A2.toLocaleString()} Å² typical ` +
        `antibody-antigen footprint (${CITATIONS.antibodyInterface.authorYear}, ` +
        `PMID ${CITATIONS.antibodyInterface.pmid}).`,
      links: [
        { href: "https://surface-bind.inria.fr/", label: "SURFACE-Bind" },
        {
          href: pubmedUrl(CITATIONS.surfaceBind.pmid),
          label: `${CITATIONS.surfaceBind.authorYear}`,
        },
      ],
    },
  };
}
