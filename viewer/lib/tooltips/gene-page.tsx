import type { ReactNode } from "react";
import { CITATIONS, pubmedUrl } from "../citations";

/**
 * Gene-page tooltip entries: GeneHeader vitals, architecture/topology,
 * structure/SURFACE-Bind, and FiltersCard enum/risk pills.
 */
export const genePageTooltips: Record<string, ReactNode> = {
  // --------------------------------------------------------------
  // GeneHeader vitals
  // --------------------------------------------------------------

  surface_accessibility: (
    <>
      The deep-dive&apos;s <strong>surface likelihood</strong> — does this
      protein reach the cell surface in at least one cell state? The
      levels are <strong>evidence strength for the surfaces-at-all
      call</strong>, not a steady-state magnitude. (Wire/storage name
      is still <code>surface_accessibility</code> for API consumers; the
      UI label evolved from &ldquo;Accessibility&rdquo; → &ldquo;Surface
      verdict&rdquo; → &ldquo;Surface likelihood&rdquo; because
      &ldquo;Accessibility&rdquo; read as a magnitude axis and
      &ldquo;Verdict&rdquo; overstated a call that&apos;s really a
      likelihood distribution over yes / contextual / no.)
      <ul style={{ margin: "0.4rem 0 0", paddingLeft: "1.1rem" }}>
        <li>
          <em>high</em> — direct evidence (live-cell flow, surface
          biotinylation, KO-controlled IHC); multi-method, or
          single-method + high confidence.
        </li>
        <li>
          <em>moderate</em> — direct single-method with limited
          confidence, or only supportive / indirect.
        </li>
        <li>
          <em>low</em> — weak or conflicting; can&apos;t rule in or
          out.
        </li>
        <li>
          <em>no</em> — confident negative: literature contradicts, or
          canonical cytoplasmic / mitochondrial / nuclear
          localization is multi-method corroborated.
        </li>
        <li>
          <em>uncertain</em> — neither direction has enough evidence.
        </li>
      </ul>
      <strong>Not the same as steady-state surface fraction.</strong>{" "}
      CD63 reads <em>high</em> + <em>state_dependence=high</em> + a
      primarily lysosomal localization — it surfaces (well-evidenced),
      but only on degranulation, and most of the pool sits in
      lysosomes. For &ldquo;how much sits at the surface at baseline?&rdquo;
      use <em>surface_specificity</em> (<em>surface_dominant</em> /{" "}
      <em>mixed</em> / <em>mostly_intracellular</em>) and{" "}
      <em>primary_compartment</em>.
      <br />
      <br />
      Deep-dive synthesizer (Sonnet 4.6).
    </>
  ),

  experimental_surface_evidence: (
    <>
      <strong>From the deep-dive synthesizer.</strong> A grade on how
      strong the cumulative experimental surface evidence is across all
      methods the agent collected. Five tiers: direct multi-method,
      direct single-method, supportive but indirect, conflicting, weak.
      The narrative rationale for the grade lives in the §Surface
      Evidence banner below.
    </>
  ),

  confidence: (
    <>
      <strong>From the deep-dive synthesizer.</strong> How sure the
      surface-accessibility call is, weighing how much evidence exists,
      how strong each method is, and how well the methods agree.{" "}
      <em>High</em> is rare; <em>moderate</em> is typical for a
      well-supported call. Open the Confidence rationale below the gene
      name to see why this gene landed where it did.
    </>
  ),

  state_dependence: (
    <>
      <strong>From the deep-dive synthesizer.</strong> How much the
      surface call depends on cell state. <em>Low</em> = constitutive,
      always present; <em>moderate</em> = varies with context but
      generally holds; <em>high</em> = present only in specific cellular
      states (stress, oncogenic transformation, ER perturbation);{" "}
      <em>unclear</em> = evidence too thin to tell.
    </>
  ),

  triage_signal: (
    <>
      <strong>Triage call.</strong> A fast first-pass surface verdict
      (yes / contextual / no) from a Sonnet agent, made before any
      deep-dive literature search. Click a row for per-model detail.
    </>
  ),

  benchmark_truth: (
    <>
      <strong>Benchmark truth.</strong> This gene is in{" "}
      <a href="/benchmark">SurfaceBench</a>, the 147-protein hand-curated
      triage benchmark — so it carries a curated ground-truth surface verdict
      (yes / contextual / no). It&apos;s the reference the model calls are
      scored against, which is why it sits above the triage row.
    </>
  ),

  headline_risks: (
    <>
      <strong>LLM-driven.</strong> Risks to surface accessibility that
      an antibody campaign would need to plan around. The agent picks
      from five categories:
      <ul style={{ margin: "0.4rem 0 0", paddingLeft: "1.1rem" }}>
        <li>
          <em>shed form</em> — a soluble fragment is proteolytically
          released into the extracellular milieu, competing with the
          surface form for binder occupancy.
        </li>
        <li>
          <em>secreted form</em> — an alternative isoform is secreted
          (not membrane-bound), present in the same compartment as the
          membrane form.
        </li>
        <li>
          <em>co-receptor</em> — the protein requires a partner for
          surface presentation; binder design has to account for the
          partner.
        </li>
        <li>
          <em>epitope masked</em> — the agent found evidence that the
          targetable surface is shielded (partner heterodimerization,
          the protein&apos;s own homo-oligomerization, glycan shield, or
          conformational hiding). Severity + evidence
          strength stored in the §Risks card&apos;s{" "}
          <code>epitope_masking</code> sub-block.
        </li>
        <li>
          <em>isoform decoy</em> — DeepTMHMM topology shows an
          alternative isoform with a different topology (often a
          soluble or differently-anchored isoform). If that decoy
          expresses in target tissues, it competes for binder
          occupancy.
        </li>
      </ul>
    </>
  ),

  // --------------------------------------------------------------
  // Architecture / family / topology
  // --------------------------------------------------------------

  architecture_chip: (
    <>
      <strong>LLM-driven.</strong> How the protein sits in the
      membrane. The deep-dive agent picks one of: single-pass type I,
      single-pass type II, multi-pass, GPCR, GPI-anchored, tetraspanin,
      or other. Informed by DeepTMHMM topology, but the agent can
      override (e.g. known GPCRs with partial predictions).
    </>
  ),

  family_chip: (
    <>
      <strong>LLM-driven.</strong> The protein&apos;s functional class.
      Aligned with SURFACE-Bind&apos;s four categories (Balbi et al.
      2026, PMID:{" "}
      <a
        href={pubmedUrl(CITATIONS.surfaceBind.pmid)}
        target="_blank"
        rel="noopener noreferrer"
      >
        41604262
      </a>
      ): receptor, enzyme, transporter, or miscellaneous. Orthogonal to
      the Architecture axis above (function vs. topology).
    </>
  ),

  topology_pills: (
    <>
      DeepTMHMM <code>v1.0.24</code> per-residue topology prediction on
      the canonical protein sequence. TM-helix count + N-terminus /
      C-terminus orientation read straight off the topology string.
    </>
  ),

  // --------------------------------------------------------------
  // Structure / SURFACE-Bind
  // --------------------------------------------------------------

  afdb_plddt: (
    <>
      AlphaFold per-residue confidence score (0–100). Bands: &gt;90 very
      high, 70–90 confident, 50–70 low, &lt;50 very low. The pill shows
      the <strong>mean pLDDT</strong> for the structure shown.
      <br />
      <br />
      An <strong>ECD</strong> pill averages only the{" "}
      <strong>extracellular</strong> residues (DeepTMHMM &quot;O&quot;
      positions) — the surface antibodies bind; a <strong>Whole</strong>{" "}
      pill averages the entire model, used when no extracellular subset
      is meaningful.
    </>
  ),

  afdb_disordered: (
    <>
      Fraction of residues AlphaFold predicts with low confidence
      (pLDDT &lt; 70) — regions that are typically{" "}
      <strong>intrinsically disordered</strong>, meaning they
      don&apos;t fold into a stable shape. A high fraction over the
      extracellular region flags floppy, transient epitopes: harder
      targets for conformational antibodies and more prone to
      proteolytic cleavage.
      <br />
      <br />
      The canonical figure covers only the extracellular residues;
      isoform and ortholog figures are whole-protein, so the two
      aren&apos;t directly comparable.
    </>
  ),

  experimental_best_structure: (
    <>
      The experimental structure shown is drawn from PDBe&apos;s{" "}
      <a
        href="https://www.ebi.ac.uk/pdbe/api/doc/sifts.html"
        target="_blank"
        rel="noopener noreferrer"
      >
        <code>best_structures</code>
      </a>{" "}
      ranking for this protein — deposited PDB entries ordered by how
      much of the sequence they resolve (coverage), then by resolution.
      We prefer the human (same-species) entry when one exists. If the
      top hit maps to the protein in fragments (a fusion or engineered
      construct), we skip to the next structure of comparable coverage
      and resolution that maps as one clean segment; only when no such
      alternative exists do we keep the fragmented one and flag the
      coloring as approximate. The chain and residue range come from the
      UniProt-to-PDB mapping in SIFTS (Dana et al. 2019,{" "}
      <a
        href="https://pubmed.ncbi.nlm.nih.gov/30445541/"
        target="_blank"
        rel="noopener noreferrer"
      >
        PMID 30445541
      </a>
      ). Topology coloring is projected onto the deposited file&apos;s
      author residue numbering and validated against the residues
      actually present in that file, so it lands correctly even when the
      author numbering differs from the UniProt sequence position.
    </>
  ),

  antibody_validation_strength: (
    <>
      <strong>LLM-driven.</strong> The deep-dive agent&apos;s call on
      how rigorously the antibody used in this method was validated for
      this target. <em>Strong</em> = genetic KO / CRISPR-KO controls
      OR isoform-specific KO. <em>Moderate</em> = siRNA knockdown,
      overexpression reference, or an orthogonal-method cross-check.
      <em> Weak</em> = vendor-claim-only / no KO control. <em>None</em>{" "}
      = the source paper didn&apos;t mention any validation.
    </>
  ),

  expression_observation_level: (
    <>
      <strong>LLM-driven.</strong> The deep-dive agent&apos;s call on
      the surface expression level reported in this specific experiment
      / cell line / tissue. Five bands:{" "}
      <em>high · moderate · low · absent · unknown</em>. The agent
      anchors to the paper&apos;s own quantitative scale when one is
      given (e.g. % positive cells in flow, IHC intensity score, MFI
      ratio); otherwise it interprets the qualitative description.
    </>
  ),

  expression_system: (
    <>
      <strong>LLM-driven.</strong> Whether this assay measured the protein
      at its native level (<em>endogenous</em>) or after forcing extra
      copies (<em>overexpression</em>). Endogenous detection is the
      stronger surface-accessibility signal; overexpression can push a
      protein to the surface where it wouldn&apos;t normally go.{" "}
      <strong>Mixed</strong> = this block pools both endogenous and
      overexpression findings, so read it as partly caveated.{" "}
      <strong>Knock-in tag</strong> = an endogenous-level tagged copy
      (strong, like endogenous).
    </>
  ),

  surface_bind: (
    <>
      MaSIF patch-based targetability scoring from the Correia lab
      (Balbi et al. 2026, PMID:{" "}
      <a
        href={pubmedUrl(CITATIONS.surfaceBind.pmid)}
        target="_blank"
        rel="noopener noreferrer"
      >
        41604262
      </a>
      ). The chip shows whether SURFACE-Bind scored this protein; the
      §SURFACE-Bind card below shows per-patch scores when available.
    </>
  ),

  cross_species_conservation: (
    <>
      Sequence identity (full-length canonical) to mouse, rat, and cyno
      orthologs. The §Orthologs card shows the per-species rows plus an
      ECD-restricted variant when topology is known.
    </>
  ),

  // Canonical ortholog / paralog tooltip bodies. Single source of truth:
  // rendered both in the §07 Isoforms·orthologs·paralogs card (subhead
  // InfoTips) AND the deterministic-summary FiltersCard (StatusPill
  // tooltips + group tips), so the cutoff bands + citations can't drift
  // between the two surfaces. Edit here only.
  ortholog_species_relevance: (
    <>
      Mouse / cyno identity to the human canonical, over the ECD. Triage
      signal, not a verdict — relevance also needs binding, expression, and
      function (ICH S6(R1)).
      <br />
      ≥85% high · 60–85% intermediate · &lt;60% higher-risk.
      <br />
      High identity ≠ conserved epitope.
    </>
  ),

  paralog_specificity: (
    <>
      Identity to the nearest human paralog, over the ECD — local epitope
      similarity matters more than global identity. Per HPA antigen-design
      practice (PMID{" "}
      <a
        href={pubmedUrl(CITATIONS.hpaAntigenDesign.pmid)}
        target="_blank"
        rel="noopener noreferrer"
      >
        {CITATIONS.hpaAntigenDesign.pmid}
      </a>
      ): ≤60% (usually &lt;40%) single-target achievable; &gt;80% defines a
      multitargeting antibody expected to bind the family.
      <br />
      &lt;60% lower risk · 60–80% caution · &gt;80% multitarget likely.
    </>
  ),

  // --------------------------------------------------------------
  // Other agent-derived enums (Filters card)
  // --------------------------------------------------------------

  expression_level: (
    <>
      <strong>LLM-driven.</strong> The deep-dive agent&apos;s
      synthesis of where the protein is expressed. The agent searches
      the web for tissue-expression evidence and picks one of: high,
      moderate, low, absent. See §Biology for the per-tissue rows +
      cited evidence.
    </>
  ),

  expression_breadth: (
    <>
      <strong>LLM-driven.</strong> How broadly the protein is expressed
      across tissues. The agent picks one of: pan-tissue, broad,
      restricted, rare.
    </>
  ),

  surface_specificity: (
    <>
      <strong>LLM-driven.</strong> Whether the protein is dominantly on
      the cell surface or mostly intracellular with some surface
      exposure. The deep-dive agent picks one of: surface-dominant,
      mixed, mostly intracellular.
    </>
  ),

  // --------------------------------------------------------------
  // Other risks / mechanisms (used by FiltersCard pills)
  // --------------------------------------------------------------

  co_receptor_dependency: (
    <>
      <strong>LLM-driven.</strong> Whether the protein needs a partner
      to reach the surface. <em>None</em> = surfaces on its own;{" "}
      <em>modulatory</em> = a partner influences but doesn&apos;t gate
      surface presence; <em>required</em> = surface presence depends on
      a partner (a bispecific or partner-aware design may be needed);{" "}
      <em>unknown</em> = the agent found no information either way.
    </>
  ),
};
