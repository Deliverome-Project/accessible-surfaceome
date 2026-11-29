import type { ReactNode } from "react";
import { CITATIONS, pubmedUrl } from "../citations";

/**
 * Catalog deep-dive filter chip tooltips — biology, classification,
 * localization, SURFACE-Bind, homo-oligomer, and secreted-form facets.
 */
export const catalogBiologyChipTooltips: Record<string, ReactNode> = {
  // --------------------------------------------------------------
  // Catalog deep-dive filter chips — reused FiltersCard tooltips
  // where one exists, plus a few new ones for fields the gene-page
  // FiltersCard renders implicitly. Keep wording in sync with
  // viewer/components/surfaceome/FiltersCard/FiltersCard.tsx
  // TT_* constants so the catalog tooltips and the gene-page
  // tooltips speak the same language.
  // --------------------------------------------------------------

  catalog_has_known_ligand: (
    <>
      Whether a validated endogenous ligand is documented for this
      protein. <strong>Yes</strong> — ligand known in the literature
      (e.g. EGFR&nbsp;←&nbsp;EGF). For kinases like SRC this also
      captures documented substrates / interaction partners, since
      the &ldquo;ligand&rdquo; framing is canonical for receptors but
      loose for cytoplasmic kinases. <strong>No</strong> — orphan:
      ligand identity is genuinely unknown (orphan GPCRs, nuclear
      hormone receptors, true orphan kinases). The specific ligand
      identity isn&apos;t on the catalog row — see the gene
      page&apos;s Biology section for partner / co-receptor evidence.
    </>
  ),

  catalog_low_endogenous_expression: (
    <>
      Whether baseline expression in normal tissues is low or absent.{" "}
      <strong>Yes</strong> — expression level is &ldquo;low&rdquo;
      or &ldquo;absent&rdquo;. These targets typically need
      overexpression-based studies (HEK293 / HeLa / U2OS transfection)
      to characterize surface biology, and antibody validation in
      endogenous tissues is harder because there&apos;s little
      protein to stain in untransfected controls.{" "}
      <strong>No</strong> — present at meaningful levels in at least
      some normal tissues.
    </>
  ),

  catalog_overexpression_precedent: (
    <>
      Whether prior overexpression studies (HEK293 / HeLa / K562 /
      U2OS transfection, stable or transient) have demonstrated this
      protein actually reaches the cell surface.{" "}
      <strong>Yes</strong> — at least one cited method observation
      reports surface localization or direct surface-accessibility
      evidence from an overexpression (or mixed endogenous + OE)
      experiment. Useful precedent when planning an OE-based
      validation campaign — you know the construct can surface in a
      heterologous cell line. <strong>No</strong> — no such
      precedent in the deep-dive ledger. Distinct from the
      orphan-receptor and low-endogenous flags above (those describe
      baseline biology; this one describes prior experimental
      precedent).
    </>
  ),

  catalog_surface_call_reason: (
    <>
      Why this protein is (or isn&apos;t) at the cell surface — the
      mechanism behind the accessibility call. Same 19-value
      taxonomy the first-pass triage uses, so the deep-dive&apos;s
      reason can be compared directly to the triage&apos;s — when
      they disagree, the deep-dive wins. Three families:{" "}
      <strong>YES</strong> — at the surface (classical receptor,
      GPI-anchored, multipass with exposed extracellular loops,
      extracellular face, stable surface-complex partner);{" "}
      <strong>CONTEXTUAL</strong> — at the surface only in certain
      states (induced by cell state, tissue-restricted, lysosomal
      exocytosis, dual localization, stable surface attachment); and{" "}
      <strong>NO</strong> — not at the surface (cytoplasmic; nuclear;
      mitochondrial (matrix or inner-membrane face); endomembrane (ER
      / Golgi / lysosomal / peroxisomal / autophagosomal membrane
      only); nuclear envelope (inner / outer); inner-leaflet
      anchored (lipidated / peripheral on the cytoplasmic face of
      the plasma membrane); secreted-only (no wash-resistant surface
      anchor); pMHC-only (the only &ldquo;surface&rdquo; story is
      MHC-presented peptides)). SRC, for example, is &ldquo;
      <code>lysosomal_exocytosis</code>&rdquo; in its cancer state —
      overriding the baseline &ldquo;
      <code>inner_leaflet_anchored</code>&rdquo;.
    </>
  ),

  catalog_subcategory: (
    <>
      Architecture — how the protein sits in the membrane. Orthogonal
      to the functional family axis; informed by DeepTMHMM topology
      but the deep-dive agent can override.
    </>
  ),

  catalog_llm_family: (
    <>
      Functional family — the model&apos;s high-level call, aligned with
      SURFACE-Bind&apos;s four classes (Balbi et al. 2026,{" "}
      <a
        href={pubmedUrl(CITATIONS.surfaceBind.pmid)}
        target="_blank"
        rel="noopener noreferrer"
      >
        PMID 41604262
      </a>
      ). Function vs. topology — orthogonal to the architecture axis.
    </>
  ),

  catalog_primary_compartment: (
    <>
      Primary subcellular compartment — where the deep-dive agent places
      the protein&apos;s dominant steady-state pool. A coarse 10-class
      readout (<em>plasma_membrane</em>, <em>endosome</em>, <em>lysosome</em>,
      etc.) from <code>biological_context.subcellular_localization.primary_compartment</code>;
      reconciled across the merged evidence ledger and reflects the
      majority steady-state localization, not every pool the protein
      visits. Use alongside the &ldquo;Surface call&rdquo; group to find
      e.g. lysosome-resident proteins with cell-state-induced surface
      access.
    </>
  ),

  catalog_restricted_subdomain_kind: (
    <>
      <strong>Kind</strong> of polarized localization when the protein
      is restricted to a specific membrane subdomain — apical,
      junctional, ciliary, synaptic, lipid-raft, basolateral, or other.
      Sourced from <code>accessibility_risks.restricted_subdomain.domain</code>{" "}
      and only populated when <em>has_restricted_subdomain</em> is true,
      so the filter scopes to the genes where domain restriction is
      actually relevant (e.g. find all ciliary-restricted GPCRs).
    </>
  ),

  catalog_surface_bind_targetability: (
    <>
      4-way targetability bucket from{" "}
      <strong>SURFACE-Bind</strong> (Balbi et al. 2026,{" "}
      <a
        href={pubmedUrl(CITATIONS.surfaceBind.pmid)}
        target="_blank"
        rel="noopener noreferrer"
      >
        PMID {CITATIONS.surfaceBind.pmid}
      </a>
      ), based on the per-protein count of MaSIF-scored targetable
      patches on the AF2 structure:
      <ul style={{ margin: "0.4rem 0 0", paddingLeft: "1.1rem" }}>
        <li>
          <em>high</em> — ≥3 scored patches (rich epitope landscape)
        </li>
        <li>
          <em>moderate</em> — 1-2 scored patches
        </li>
        <li>
          <em>none</em> — in the SURFACE-Bind dataset but 0 patches
          cleared the targetability threshold (rare; e.g. GPR75)
        </li>
        <li>
          <em>not_scored</em> — protein omitted from SURFACE-Bind&apos;s{" "}
          <code>results_no_TM.csv</code> (~12% of surfaceome
          proteins). Different from &ldquo;none&rdquo;: no claim
          either way.
        </li>
      </ul>
      Pure structural prior; identical MaSIF run on the same AF2 model
      gives the same value — true <em>deterministic</em> filter.
    </>
  ),

  catalog_surface_bind_main_class: (
    <>
      SURFACE-Bind&apos;s native family axis — Receptors, Enzymes,
      Transporters, or Miscellaneous (Balbi et al. 2026,{" "}
      <a
        href={pubmedUrl(CITATIONS.surfaceBind.pmid)}
        target="_blank"
        rel="noopener noreferrer"
      >
        PMID {CITATIONS.surfaceBind.pmid}
      </a>
      ). Same four categories the LLM&apos;s <em>llm_family</em> rollup
      is curated against — when the two diverge, the deep-dive saw
      cell-biology evidence that overrode the structural prior. Useful
      for auditing model disagreement. Only populated when the protein
      is in the SURFACE-Bind dataset (<em>has_data=true</em>).
    </>
  ),

  catalog_is_homo_oligomer: (
    <>
      Schweke 2024 AF2 homo-oligomer prediction (PMID{" "}
      <a
        href="https://pubmed.ncbi.nlm.nih.gov/38325366/"
        target="_blank"
        rel="noopener noreferrer"
      >
        38325366
      </a>
      ). When <em>true</em>, the protein is in the predicted homomer
      refset (~1,049 surfaceome proteins). When <em>false</em>, the
      protein is <strong>not in the positive set</strong> — this is
      NOT &ldquo;AF2 explicitly disagrees&rdquo;; the atlas is
      positives-only. Known dimers like EGFR and INSR are missing per
      the Pydantic docstring, so treat <em>false</em> as a lower bound.
      Useful as a structural prior for filtering homo-oligomerization
      epitope-masking risk.
    </>
  ),

  catalog_secreted_form_source: (
    <>
      How the soluble (non-membrane-anchored) form of the protein is
      generated:
      <ul style={{ margin: "0.4rem 0 0", paddingLeft: "1.1rem" }}>
        <li>
          <em>alternative_splicing</em> — a TM-less isoform is encoded
          by alternative splicing (covers e.g. soluble FAS, sIL6R, the
          decoy IL1R2 isoform).
        </li>
        <li>
          <em>proteolytic</em> — sheddase / convertase cleavage of the
          membrane form releases the extracellular domain.
        </li>
        <li>
          <em>both</em> — both routes contribute meaningfully.
        </li>
        <li>
          <em>unknown</em> — the form is documented as soluble but the
          biogenesis isn&apos;t resolved in the evidence.
        </li>
      </ul>
      Sourced from <code>accessibility_risks.secreted_form.source</code>{" "}
      and only populated when <em>has_secreted_form</em> is true, so the
      filter scopes to genes where a soluble form actually exists. Useful
      to stratify decoy / shedding risk — proteolytic-shed targets force
      a different campaign than splice-isoform decoys.
    </>
  ),
};
