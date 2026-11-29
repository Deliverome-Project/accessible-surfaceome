import type { ReactNode } from "react";
import { CITATIONS, pubmedUrl } from "../citations";
import {
  STATUS_DEFINITION,
  STATUS_ORDER,
  statusShortLabel,
} from "../surface-proteomics";

/**
 * Catalog filter-group header tooltips and shared database / surface-proteomics
 * concept definitions (`db_votes`, `arm_status`, `surface_overlap`, `reference`).
 */
export const catalogGroupTooltips: Record<string, ReactNode> = {
  // --------------------------------------------------------------
  // Catalog filter-group headers — explain the two pipeline stages
  // --------------------------------------------------------------

  catalog_triage_group: (
    <>
      <strong>First-pass triage agent</strong> (Sonnet 4.6) — a pure-LLM
      classifier that scores each gene from its standard identifier
      context (HGNC name / aliases, UniProt accession, gene-group
      memberships, CD designation, NCBI summary). No web search, no
      per-paper evidence. Filters here narrow the catalog by the
      triage verdict and the triage reason code.
    </>
  ),

  catalog_deep_dive_group: (
    <>
      <strong>Multi-agent deep-dive pipeline.</strong> Retrieves and
      ranks 20–30 primary sources, parses claims into structured
      blocks via ~10 builders, then reconciles into one record with{" "}
      <code>surface_accessibility</code> + <code>confidence</code> +{" "}
      <code>evidence_grade</code> et al. Only the ~6,000 candidate-
      universe genes have been deep-dived; filters in this group
      apply only to rows where the deep-dive has run.
    </>
  ),

  // Subhead splits inside the Deep Dive group — partitions the 21
  // deep-dive filters into LLM-derived rollups vs deterministic /
  // tool-derived readouts so the reader can tell at a glance which
  // half of the pipeline a filter came from.
  catalog_deep_dive_llm_subhead: (
    <>
      Filters in this section apply to LLM-derived rollups from the
      deep-dive synthesizer — the agent&apos;s own classifications,
      re-emitted from the merged A1+A2 evidence ledger.
    </>
  ),

  catalog_deep_dive_risks_subhead: (
    <>
      Things that can make this protein hard to target even when it
      IS at the surface: a shed or secreted form that competes for
      your binder in circulation, partner proteins, the protein&apos;s
      own homo-oligomerization, or surface glycans masking the epitope,
      or a co-receptor the protein needs to reach the surface in the
      first place. Filtering here narrows to genes that carry (or are
      free of) each risk.
    </>
  ),

  catalog_deep_dive_deterministic_subhead: (
    <>
      Filters in this section apply to deterministic, tool-derived
      readouts — DeepTMHMM topology, ledger-count buckets,
      SURFACE-Bind MaSIF patch scoring. No LLM involvement; values
      are reproducible by re-running the underlying tool.
    </>
  ),

  // What one "DB vote" is — shown beside every DB votes count (catalog
  // column, gene header strip, surface-proteomics protein table).
  db_votes: (
    <>
      <strong>DB votes</strong> — how many of five public databases list
      this protein at the cell surface, from 0 to 5. The five are UniProt
      (curated subcellular location and keywords), Gene Ontology (plasma
      membrane annotation), SURFY (a machine-learning prediction of the
      surfaceome), the Cell Surface Protein Atlas (CSPA, surface proteins
      captured on intact cells and identified by mass spectrometry) and the
      Human Protein Atlas (HPA, antibody staining at the plasma membrane).
      Each database casts one yes-or-no vote, using the cutoffs from our
      candidate-universe build. A high count means the databases agree; a
      low count doesn&apos;t rule a protein out, since every database misses
      some surface proteins.
    </>
  ),

  // What each surface-proteomics dataset status means — shown beside every
  // Status field (studies table and filter, methods panel, gene-page list).
  arm_status: (
    <>
      <strong>Status</strong> says whether a dataset counts as surface
      evidence in the cross-study comparison.
      <ul style={{ margin: "0.35rem 0 0", paddingLeft: "1.1rem" }}>
        {STATUS_ORDER.map((s) => (
          <li key={s}>
            <strong>
              {statusShortLabel(s)}
              {s === "below_screen" ? " (below screen)" : ""}:
            </strong>{" "}
            {STATUS_DEFINITION[s]}
          </li>
        ))}
      </ul>
    </>
  ),

  // Surface overlap / reference — the review screen each dataset is scored on
  // (StudyArm.reference_overlap = proteins in the reference ÷ proteins listed).
  surface_overlap: (
    <>
      <strong>Surface overlap</strong>: how much of a dataset is in the
      reference (Canonical or Likely in our Surfaceome catalog). When the
      published table reports per-protein amounts, it is the share of the
      dataset&apos;s total amount, each protein&apos;s amount divided by its
      length so the share counts molecules (marked &ldquo;amount&rdquo;), and the
      dataset needs at least 25% to count. Otherwise it is the share of the
      dataset&apos;s proteins, and it needs at least 20%, or a higher bar if
      the authors pre-filtered its list. The tick marks the bar.
    </>
  ),

  reference: (
    <>
      <strong>Reference</strong>: the Canonical and Likely tiers of our
      Surfaceome catalog, the known surface proteins each dataset&apos;s list
      is compared with.
    </>
  ),

  // Surface-DB votes — neither triage nor deep-dive. From the
  // candidate-universe build: each of the 5 gating databases voted
  // independently on whether this protein is at the surface.
  catalog_databases_group: (
    <>
      <strong>Surface-DB votes</strong> — independent of the agent
      pipeline. From the candidate-universe build, each of 5 gating
      databases (UniProt, GO, SURFY, CSPA, HPA) votes yes/no on
      surface localization under that source&apos;s optimized cutoff.
      AND-semantics: a row passes only when EVERY checked DB voted
      yes (intersection).
    </>
  ),

  // SURFACE-Bind targetability — MaSIF patch-based scoring from
  // the Balbi et al 2026 PNAS paper. Same source the gene-page §SURFACE-
  // Bind card cites.
  catalog_surface_bind_group: (
    <>
      <strong>SURFACE-Bind targetability</strong> — MaSIF patch-based
      scoring for de novo binder design seeds. Source:{" "}
      <a
        href={pubmedUrl(CITATIONS.surfaceBind.pmid)}
        target="_blank"
        rel="noopener noreferrer"
      >
        Balbi et al · 2026 · PMID 41604262
      </a>
      . Filters by how many surface patches cleared MaSIF scoring (≥1
      site, ≥3 sites) or whether the protein was filtered out by
      SURFACE-Bind&apos;s structural QC step.
    </>
  ),
};
