import type { ReactNode } from "react";
import { CITATIONS, doiUrl, pubmedUrl } from "../citations";

/**
 * Catalog deep-dive filter chip tooltips — evidence density, papers, ECD,
 * accessibility risks, ortholog/paralog identity, methods, and TM topology.
 */
export const catalogEvidenceChipTooltips: Record<string, ReactNode> = {
  catalog_evidence_density: (
    <>
      How <em>much</em> supporting evidence the deep dive found —
      bucketed count of evidence rows the agent pulled and scored:{" "}
      <em>high</em> ≥ 30 supporting rows, <em>moderate</em> ≥ 10,{" "}
      <em>low</em> &lt; 10. Complements the evidence grade up top
      (which tells you how <em>strong</em> the evidence is, not how
      much there is). <em>Note:</em> for the "is this gene
      understudied?" question, prefer the{" "}
      <em>Papers selected</em> filter — it counts unique papers
      rather than citation rows (one paper can produce many rows).
    </>
  ),

  catalog_n_papers_selected: (
    <>
      Unique-paper count behind the gene's evidence list — the agent's
      literature pipeline discovered a candidate corpus, then{" "}
      <em>selected</em> a subset for full-text reading and claim
      extraction. This count is{" "}
      <code>len(unique pmids in evidence rows)</code>, banded against
      the live deep-dive cohort:{" "}
      <em>low</em> ≤ p10, <em>moderate</em> p10–p90, <em>high</em> ≥
      p90. Best signal for "is this gene's surface biology
      well-studied?" — a low value points to an understudied target
      that may be worth deeper investigation. Cohort cutoffs are
      recomputed at catalog-build time, so the bands shift as more
      genes get deep-dived. <em>Note:</em> "low" can also mean the
      agent's selection step was aggressive — check the{" "}
      <em>Papers found</em> count alongside it for the pre-selection
      corpus size.
    </>
  ),

  catalog_ecd_class: (
    <>
      One antibody footprint ≈ 12 ± 3 residues / 1103 ± 244 Å² buried
      (Ramaraj et al.&nbsp;2012, PMID&nbsp;
      <a
        href={pubmedUrl(CITATIONS.antibodyInterface.pmid)}
        target="_blank"
        rel="noopener noreferrer"
      >
        {CITATIONS.antibodyInterface.pmid}
      </a>
      ). Bands below are our heuristic for how many non-overlapping
      footprints an ECD could host (≈ residues ÷ 12, a loose upper
      bound): <em>large</em> ≥ 200 residues (≥10 non-overlapping epitopes
      possible); <em>moderate</em> 60–199 (multiple epitopes, e.g.
      tetraspanin EC2 loops); <em>small</em> 30–59 (2–5 candidate
      epitopes, harder discovery); <em>minimal</em> &lt; 30 (1–2 epitopes
      max, specialized formats needed); <em>none</em> = no surface-exposed
      ECD (GPI / inner-leaflet).
    </>
  ),

  catalog_shed_form: (
    <>
      A soluble fragment is proteolytically released into the
      extracellular milieu (sheddase cleavage of the ectodomain),
      creating a circulating decoy that competes with the surface
      form for binder occupancy.
    </>
  ),

  catalog_secreted_form: (
    <>
      An alternative isoform is secreted as free soluble protein
      (not EV-enclosed) — present in the same compartment as the
      surface form and consumes binder.
    </>
  ),

  catalog_epitope_masking: (
    <>
      The targetable surface is shielded — partner heterodimerization,
      the protein&apos;s own homo-oligomerization, glycan shield, or
      conformational hiding obscures the epitopes a binder would
      otherwise engage.
    </>
  ),

  catalog_restricted_subdomain: (
    <>
      The surface pool is confined to a restricted membrane subdomain
      (e.g. apical vs basolateral, or a tight-junction&ndash;bounded face),
      so part of it sits in a compartment a systemically delivered binder
      can&apos;t reach.
    </>
  ),

  catalog_cyno_ecd: (
    <>
      Cynomolgus ortholog extracellular-domain %identity to the human
      canonical, banded from high-confidence 1:1 Ensembl Compara 115 ECD
      alignments. High (&ge;90%) means a human-targeting binder likely
      cross-reacts with the cyno ortholog &mdash; enabling the same molecule
      for preclinical toxicology without a surrogate. &ldquo;No 1:1 ECD
      alignment&rdquo; includes both genes lacking a strict 1:1 high-confidence
      Compara pair (e.g. 1:many / many:many immune families) and 1:1 orthologs
      with 0 predicted extracellular residues (DeepTMHMM GLOB).
    </>
  ),

  catalog_mouse_ecd: (
    <>
      Mouse ortholog extracellular-domain %identity to the human canonical,
      banded from high-confidence 1:1 Ensembl Compara 115 ECD alignments. High
      (&ge;90%) supports a single surrogate-free binder for mouse efficacy
      models. &ldquo;No 1:1 ECD alignment&rdquo; includes both genes lacking a
      strict 1:1 high-confidence Compara pair (common in myeloid/immune
      receptor families) and 1:1 orthologs with 0 predicted extracellular
      residues (DeepTMHMM GLOB).
    </>
  ),

  catalog_paralog_ecd: (
    <>
      Highest extracellular-domain %identity to any human paralog, banded
      from the Ensembl Compara ECD alignment. High (&ge;70%) flags off-target
      cross-reactivity risk &mdash; a binder raised against this protein may
      also engage the paralog.
    </>
  ),

  catalog_tumor_associated: (
    <>
      Detected in a tumor / tumor-adjacent tissue context at a non-absent
      protein level (from the biology block&apos;s tissue rows). A quick
      oncology-target triage filter &mdash; orthogonal to expression
      breadth, which doesn&apos;t distinguish tumor from normal context.
    </>
  ),

  catalog_induction_trigger: (
    <>
      The dominant stimulus that surfaces the protein, bucketed across the
      documented accessibility-modulation rows (oncogenic transformation,
      immune activation, stress/hypoxia, cell death, infection).
      Complements the surface-call reason, which names the trafficking
      mechanism rather than the trigger.
    </>
  ),

  catalog_live_cell_evidence: (
    <>
      At least one direct experiment reached the protein on <strong>living</strong>{" "}
      cells at its own expression level (not overexpressed): live-cell flow
      cytometry, live-cell immunofluorescence, surface biotinylation,
      cell-surface capture mass spec, or proximity labeling. Fixed-cell
      staining and functional assays don&apos;t count here &mdash; find
      those under Direct surface method. The closest experimental analogue
      to what an antibody meets on a target cell.
    </>
  ),

  catalog_surface_method_direct: (
    <>
      Which kinds of experiment showed the protein is reachable from
      outside an intact cell: live or non-permeabilized staining of an
      extracellular epitope or tag, membrane-impermeable labeling, or a
      functional readout that needs surface access. A gene matches if
      any of its direct methods is selected. <strong>Functional surface
      assay</strong> = a toxin, blocking or therapeutic antibody, ADC or
      CAR-T acting on live target-positive cells, radioligand binding,
      ectodomain shedding, or transport of an extracellular substrate.
      <strong> Other</strong> = e.g. cell-surface ELISA, CITE-seq antibody
      tags, immuno-EM on intact cells. Same categories as Supplementary
      Figure 13; the evidence grade counts how many of these a gene has.
    </>
  ),

  catalog_surface_method_supporting: (
    <>
      Methods that place the protein at the plasma membrane without
      showing its outside is reachable: membrane-rim staining,
      fluorescent-protein fusions, membranous immunohistochemistry
      (tissue sectioning exposes intracellular epitopes, so IHC is never
      direct). Lists only methods with no direct experiment for that
      gene.
    </>
  ),

  catalog_native_direct_surface_evidence: (
    <>
      At least one direct surface method was run with the protein at its
      own expression level (endogenous, or a knock-in tag), not only in
      overexpressing cells. Overexpression can push a protein to the
      surface that the native protein never reaches.
    </>
  ),

  catalog_n_term_extracellular: (
    <>
      Does the canonical isoform&apos;s N-terminus face the extracellular
      space? True for type I single-pass receptors and most multi-pass
      topologies with extracellular N-loops; false for type II single-
      pass (cytoplasmic N-term).
    </>
  ),

  catalog_c_term_extracellular: (
    <>
      Does the canonical isoform&apos;s C-terminus face the extracellular
      space? Useful when designing C-terminal tag constructs or when
      the antibody campaign targets the C-terminal region.
    </>
  ),

  catalog_has_tm: (
    <>
      Does the canonical isoform cross the membrane at least once?
      Derived deterministically from{" "}
      <code>tm_helix_count &gt; 0</code> in the DeepTMHMM{" "}
      <code>v1.0.24</code> topology (Hallgren et al. 2022,{" "}
      <a
        href={doiUrl(CITATIONS.deepTMHMM.doi)}
        target="_blank"
        rel="noopener noreferrer"
      >
        doi:{CITATIONS.deepTMHMM.doi}
      </a>
      , preprint — no PubMed record). A structured tool readout, not an
      LLM call: the same DeepTMHMM run on the same sequence always gives
      the same answer. TM presence is a cleaner surface-architecture
      signal than ECD size &mdash; a large ECD alone doesn&apos;t imply
      the surface (secreted / lysosomal proteins have large ECDs). Note
      DeepTMHMM does not detect GPI anchors, so some genuine surface
      proteins register <em>no</em> TM helix.
    </>
  ),

  catalog_tm_count_band: (
    <>
      Transmembrane-pass architecture, binned from the DeepTMHMM{" "}
      <code>v1.0.24</code> per-residue topology (Hallgren et al. 2022,{" "}
      <a
        href={doiUrl(CITATIONS.deepTMHMM.doi)}
        target="_blank"
        rel="noopener noreferrer"
      >
        doi:{CITATIONS.deepTMHMM.doi}
      </a>
      , preprint — no PubMed record):
      <ul style={{ margin: "0.4rem 0 0", paddingLeft: "1.1rem" }}>
        <li>
          <em>none</em> — 0 TM helices (soluble, GPI-anchored, or
          peripheral; DeepTMHMM doesn&apos;t detect GPI anchors, so a
          <em> none</em> band can still be a genuine surface protein)
        </li>
        <li>
          <em>single</em> — exactly 1 TM helix (single-pass; type I / II
          receptors)
        </li>
        <li>
          <em>multi</em> — ≥2 TM helices (multi-pass; GPCRs,
          transporters, tetraspanins)
        </li>
      </ul>
      Pure structural readout — identical DeepTMHMM run on the same
      sequence gives the same band. Finer than the bare{" "}
      <em>Transmembrane</em> boolean, and useful for spotting
      LLM-vs-topology disagreements (a gene the deep dive called
      multi-pass that DeepTMHMM bins as single-pass is worth a look).
    </>
  ),
};
