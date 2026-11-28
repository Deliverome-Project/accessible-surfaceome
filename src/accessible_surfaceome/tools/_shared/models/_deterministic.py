"""Sections 3-5 DeterministicFeatures, isoform, ortholog, and structure models."""

from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from ._enums import AFDBVersion, OrthologyType, TerminalOrientation

# ---- deterministic features (sections 3, 4, 5, appendix) ------------------


class IsoformTopology(BaseModel):
    """DeepTMHMM-derived topology for one isoform. Orchestrator-emitted."""

    model_config = ConfigDict(extra="forbid")

    isoform_id: str
    uniprot_acc: str
    tm_helix_count: int
    n_terminal_orientation: TerminalOrientation
    c_terminal_orientation: TerminalOrientation
    signal_peptide_length: int
    ecd_length_residues: int
    icd_length_residues: int
    per_residue_topology: str
    # Amino-acid sequence this isoform's per_residue_topology indexes 1:1, so a
    # downstream consumer can do residue-level alignment without re-fetching
    # UniProt (A1.8). Nullable for records emitted before sequences were
    # populated.
    sequence: str | None = None
    tool_version: str
    retrieved_at: datetime
    # DeepTMHMM's own top-level call, carried verbatim from
    # ``topology_public`` rather than re-derived. The record previously
    # surfaced only the DERIVED pieces (ECD/ICD lengths, terminal
    # orientations), so a consumer could reconstruct "has TM helices" but
    # never read the tool's classification — and the only secreted signal
    # on the record was ``filters.has_secreted_form``, an LLM judgement
    # rather than the deterministic call. ``predicted_surface_membrane``
    # is true iff the label is TM or SP+TM; ``predicted_secreted`` iff SP.
    # Nullable because pre-2.14.4 records predate the field: "unknown",
    # not "false".
    predicted_surface_membrane: bool | None = None
    predicted_secreted: bool | None = None
    # Beta-barrel strand count, and the residue length the topology string
    # indexes. protein_length was previously only inferable by summing
    # ECD + ICD + signal peptide, which drops the membrane residues.
    beta_strand_count: int | None = None
    protein_length: int | None = None
    # Sequence identity of an alternative isoform against this protein's own
    # canonical sequence (BLOSUM62 global alignment over the shared length;
    # see ``merge/isoform_identity.py``). Both fields are None on the
    # canonical row itself (it's the reference) and on isoforms predating the
    # identity sweep. ``ecd_pct_identity_to_canonical`` is additionally None
    # when either the canonical or the isoform has no extracellular residues.
    full_length_pct_identity_to_canonical: float | None = Field(
        default=None, ge=0.0, le=100.0
    )
    ecd_pct_identity_to_canonical: float | None = Field(default=None, ge=0.0, le=100.0)
    ecd_pct_similarity_to_canonical: float | None = Field(
        default=None, ge=0.0, le=100.0
    )
    # Full amino-acid sequence the ``per_residue_topology`` string above
    # aligns to (1:1, same length) — so a consumer can read which residue
    # each topology character refers to without a second UniProt fetch. The
    # record already ships the topology; the sequence it indexes was the
    # missing half. Sourced from ``topology_public.sequence`` (the exact
    # DeepTMHMM input). ``None`` on records built before this field existed,
    # or when the sweep didn't retain the input FASTA.
    sequence: str | None = Field(default=None)
    # ``per_residue_topology`` re-indexed onto the CANONICAL coordinate axis
    # (length == len(canonical_sequence)), so the viewer can render every
    # variant's topology bar on one shared axis and have homologous features
    # (e.g. TM helices) line up column-for-column instead of drifting when an
    # isoform has an alternate N-terminus / internal splice. Each character is
    # the isoform's topology label at the aligned canonical residue, or ``'-'``
    # where the isoform has a gap at that canonical position (a deletion);
    # canonical-gap columns (isoform insertions) are dropped. Computed by
    # ``merge.canonical_frame_topology.project_topology_onto_canonical_frame``
    # (deterministic, no LLM/network — reuses the isoform-identity aligner).
    # ``None`` when either ``sequence`` or ``per_residue_topology`` is absent,
    # or on records built before this field / the backfill; the viewer falls
    # back to raw length-scaling for those rows.
    per_residue_topology_canonical_frame: str | None = Field(default=None)


class OrthologEntry(BaseModel):
    """One ortholog isoform record — Ensembl Compara + DeepTMHMM. Deterministic."""

    model_config = ConfigDict(extra="forbid")

    is_canonical: bool
    isoform_id: str
    ensembl_id: str
    ortholog_uniprot_acc: str
    ortholog_symbol: str
    type: OrthologyType
    # ECD identity is NULL when the protein has no ECD (inner-leaflet, soluble,
    # GPI-anchored without surface loops). Full-length identity is always
    # available from Ensembl Compara BioMart.
    ecd_pct_identity_to_human_canonical: float | None = Field(
        default=None, ge=0.0, le=100.0
    )
    ecd_pct_similarity_to_human_canonical: float | None = Field(
        default=None, ge=0.0, le=100.0
    )
    full_length_pct_identity_to_human_canonical: float | None = Field(
        default=None, ge=0.0, le=100.0
    )
    ecd_length_residues: int
    tm_helix_count: int
    compara_version: str
    retrieved_at: datetime
    # Per-residue DeepTMHMM topology + categorical label for the
    # ortholog's canonical isoform. Sourced from ``topology_public``
    # filtered to ``cohort='mouse_ortholog'`` / ``cohort='cyno_ortholog'``.
    # Nullable because the candidate-set builder may include orthologs
    # whose DeepTMHMM run is still pending (or whose UniProt acc didn't
    # resolve in the sweep); the viewer's IsoformsCard renders a
    # placeholder when these are absent.
    per_residue_topology: str | None = Field(default=None)
    deeptmhmm_label: str | None = Field(
        default=None
    )  # 'TM' | 'SP+TM' | 'SP' | 'BETA' | 'GLOB'
    # Topology-projection provenance (merge.ortholog_topology_projection).
    # When set (``"projected_from_human_canonical"``), the per_residue_topology
    # / tm_helix_count / ecd_length_residues above are the HUMAN canonical
    # topology projected onto this ortholog via global alignment — not raw
    # DeepTMHMM-on-ortholog, which is unreliable on the truncated / padded
    # auto-annotated ortholog models (esp. cynomolgus TrEMBL). ``None`` on
    # rows that kept the raw DeepTMHMM values (projection not possible).
    topology_projection_source: str | None = Field(default=None)
    # True when a human TM helix aligned entirely to a gap in the ortholog
    # sequence (a truncated model) — the helix is conserved by homology but
    # physically absent from this model, so consumers should show "TM region
    # absent from model" rather than "topology diverged". ``n_tm_regions_absent``
    # is how many human helices fell in ortholog gaps.
    tm_absent_from_model: bool = False
    n_tm_regions_absent: int = 0
    # Amino-acid sequence the per_residue_topology indexes 1:1 (A1.8). Nullable
    # for records emitted before sequences were populated.
    sequence: str | None = None
    # ``per_residue_topology`` re-indexed onto the HUMAN CANONICAL coordinate
    # axis (length == len(human_canonical_sequence)), so the ortholog's bar
    # shares the canonical axis with the isoform / paralog rows and homologous
    # TM helices line up. Each character is the ortholog's topology label at
    # the aligned canonical residue, or ``'-'`` where the ortholog has a gap at
    # that canonical position (truncation/deletion); ortholog-insertion columns
    # are dropped. Computed by
    # ``merge.canonical_frame_topology.project_topology_onto_canonical_frame``
    # from the ortholog's ``sequence`` + ``per_residue_topology`` (which — when
    # ``topology_projection_source`` is set — are already the human topology
    # projected ONTO the ortholog; re-projecting onto the canonical axis is
    # still well-defined and is what the shared display frame needs). ``None``
    # when either input is absent or on pre-backfill records; the viewer then
    # falls back to raw length-scaling for that row.
    per_residue_topology_canonical_frame: str | None = Field(default=None)


class Orthologs(BaseModel):
    """Per-species ortholog isoform lists — canonical first, then alternatives."""

    model_config = ConfigDict(extra="forbid")

    mouse: list[OrthologEntry] = Field(default_factory=list)
    cynomolgus: list[OrthologEntry] = Field(default_factory=list)
    # Explicit "checked, none found" sentinel (mirrors
    # ``SurfaceBindFeatures.has_data``). ``False`` = this gene's orthologs were
    # never resolved (stub / D1 unreachable); ``True`` with empty mouse +
    # cynomolgus = checked against Ensembl Compara and no one2one ortholog
    # exists. Lets the viewer render "none found" instead of a placeholder.
    checked: bool = False


class ParalogEntry(BaseModel):
    """One within-species paralog — Ensembl Compara. Deterministic.

    ``ecd_pct_identity`` is ``None`` for ECD-less proteins (inner-leaflet
    kinases like SRC, soluble proteins, cytoplasmic enzymes) — there's
    no ECD to compute identity against. ``full_length_pct_identity`` is
    the whole-protein identity (Ensembl Compara / BioMart), which IS
    populated for those proteins, so the viewer can still color the
    antibody cross-reactivity risk tier for an ECD-less protein's paralogs
    by falling back to it (same ≥70 / 50–70 / <50 cutoffs, keyed on
    whole-protein homology rather than the extracellular surface). Family
    membership alone is still meaningful signal for the methods builder's
    antibody-validation discipline.
    """

    model_config = ConfigDict(extra="forbid")

    paralog_symbol: str
    paralog_uniprot_acc: str
    ecd_pct_identity: float | None = Field(default=None, ge=0.0, le=100.0)
    # Whole-protein percent identity vs the human canonical, straight from
    # Ensembl Compara's BioMart homology table (``compara_paralog.
    # biomart_percent_identity``) — same source as the ortholog full-length
    # identity (``compara_ortholog.percent_identity``), so the two are
    # directly comparable. Populated for ~all paralog pairs, INCLUDING
    # ECD-less proteins where ``ecd_pct_identity`` is None. ``None`` only on
    # records built before this field was surfaced by the deep-dive builder.
    full_length_pct_identity: float | None = Field(default=None, ge=0.0, le=100.0)
    family_id: str
    compara_version: str
    # (Per-residue DeepTMHMM topology was briefly added to this entry
    # in 6a220a90 and reverted shortly after: SRC's 32 paralogs are all
    # GLOB intracellular kinases, so the bars rendered as solid blue
    # with no signal. Isoform + ortholog topology are still surfaced
    # in §04 because those CAN show real TM patterns.)
    #
    # A1.9 re-adds topology + sequence, but GATED on close homology: only
    # paralogs at or above ``CLOSE_PARALOG_THRESHOLD`` ECD identity get these
    # populated — those are the ones a reader can actually reason about, and
    # the gate avoids the all-GLOB noise that motivated the earlier revert.
    # Nullable so far/ECD-less paralogs (and pre-population records) carry None.
    per_residue_topology: str | None = None
    tm_helix_count: int | None = None
    ecd_length_residues: int | None = None
    sequence: str | None = None
    # ``per_residue_topology`` re-indexed onto the human canonical coordinate
    # axis (length == len(canonical_sequence)) so this close paralog's bar
    # aligns with the canonical / isoform / ortholog rows on one shared axis.
    # Only populated for close paralogs that carry both ``sequence`` and
    # ``per_residue_topology`` (the ones promoted to a full topology row);
    # ``None`` for far / ECD-less / chip-strip paralogs and pre-backfill
    # records. Same projection helper + gap semantics as the isoform/ortholog
    # fields above; the viewer falls back to raw length-scaling when ``None``.
    per_residue_topology_canonical_frame: str | None = None


class StructureFeatures(BaseModel):
    """AlphaFold DB structure-quality metrics for the canonical ECD.

    Both numeric metrics derive from per-residue pLDDT (no SASA/DSSP
    dependency). Attribution fields flow through to the viewer Structure card
    and the per-record Data Sources footer.
    """

    model_config = ConfigDict(extra="forbid")

    afdb_id: str
    afdb_version: AFDBVersion = "v4"
    ecd_mean_plddt: float = Field(..., ge=0.0, le=100.0)
    ecd_disordered_fraction: float = Field(..., ge=0.0, le=1.0)
    source: str
    license: str
    attribution: str
    citations: list[str] = Field(default_factory=list)
    # AlphaFold model download links from the AFDB prediction API. These are
    # the non-derivable bits: the working URL needs the current model
    # version, which only the API returns (``afdb_version`` above tracks it,
    # but the full cif/pdb/PAE URLs save the consumer reconstructing them).
    # ``None`` on the placeholder path (AFDB unreachable) and on records
    # built before the fields existed.
    model_cif_url: str | None = None
    model_pdb_url: str | None = None
    model_pae_url: str | None = None


class SurfaceBindSite(BaseModel):
    """One MaSIF-scored targetable patch on a SURFACE-Bind protein.

    Sourced from SURFACE-Bind's ``results_no_TM.csv`` per-site arrays
    (Balbi et al. 2026 PNAS). Each site is a surface patch the
    MaSIF scoring identified as designable for a de novo binder.

    Notes on the fields:

    * ``anchor_residue`` — the center residue of the MaSIF patch.
      SURFACE-Bind doesn't publish the full per-patch residue list
      in any programmatic endpoint; only this anchor. For 3D
      visualization, a viewer can highlight the anchor + nearby
      residues at render time.
    * ``area_a2`` — buried surface area in Å². The 1,103 ± 244 Å² band
      from antibody-antigen interfaces (Ramaraj 2012) gives one
      comparison point; SURFACE-Bind sites range much wider.
    * ``hydrophobicity`` — patch hydrophobicity score (Eisenberg-style
      scale). Positive = hydrophobic / lipid-facing-style; negative =
      polar / solvent-exposed-style. Sign + magnitude shape what
      binder chemistries pair well.
    * ``anchor_topology`` — which side of the membrane the anchor
      residue sits on, read off DeepTMHMM's per-residue topology
      string. SURFACE-Bind scores the whole solved structure, so a
      scored patch is NOT necessarily reachable from outside the cell:
      cohort-wide, 1,091 of 4,749 sites (23%) anchor somewhere other
      than the extracellular face, and EGFR alone contributes three
      kinase-domain sites (residues 743, 764, 948). Without this field
      every site reads as equally targetable, which is exactly the
      wrong call for a binder-design consumer.

      Deliberately a 4-value enum rather than an ``is_extracellular``
      bool: 166 sites anchor inside a cleaved signal peptide, which is
      genuinely ambiguous rather than simply "not extracellular", and
      collapsing it into a bool would bury that alongside the 803
      intracellular ones. ``None`` means the topology prediction was
      unavailable for this protein, which is distinct from any
      determinate answer.
    """

    model_config = ConfigDict(extra="forbid")

    site_id: int = Field(..., ge=0)
    anchor_residue: int = Field(..., ge=1)
    area_a2: float = Field(..., ge=0.0)
    n_seeds_alpha: int = Field(..., ge=0)
    n_seeds_beta: int = Field(..., ge=0)
    hydrophobicity: float
    anchor_topology: (
        Literal["extracellular", "intracellular", "membrane", "signal_peptide"] | None
    ) = None


# A1.9 — only paralogs at/above this ECD %identity get full topology +
# sequence populated; below it they carry identity only (a far paralog's
# topology is noise a reader can't act on).
CLOSE_PARALOG_THRESHOLD: float = 80.0


class RepresentativeStructure(BaseModel):
    """The single best experimental structure for a protein.

    Chosen from the PDBe SIFTS UniProt→PDB mapping by (coverage × resolution)
    so the reader gets "the experimental structure" with the metadata to judge
    it, instead of a flat list of PDB IDs with no ranking (A1.10).
    """

    model_config = ConfigDict(extra="forbid")

    pdb_id: str
    chain: str | None = None
    method: str | None = None  # e.g. "X-ray diffraction", "Electron Microscopy"
    resolution_angstrom: float | None = Field(default=None, ge=0.0)
    coverage_fraction: float | None = Field(default=None, ge=0.0, le=1.0)
    residue_start: int | None = None
    residue_end: int | None = None
    source: str = "PDBe SIFTS"


class SurfaceBindFeatures(BaseModel):
    """SURFACE-Bind per-UniProt summary (Balbi et al. 2026 PNAS).

    ``has_data=False`` is the explicit "not in SURFACE-Bind" signal —
    SURFACE-Bind's authoritative ``results_no_TM.csv`` table covers
    1,649 of the ~2,886 predicted surface proteins (loose ``seed_count``
    files contain ~2,529 entries but include unscored proteins). This
    block is always present so the catalog can distinguish "absent
    from SURFACE-Bind" from "present but un-scored" rather than
    collapsing both to null.

    Loaded by :func:`accessible_surfaceome.tools.surface_bind.lookup`
    from the checked-in summary JSON
    (``data/external/surface_bind/surface_bind_summary.json``) which
    is regenerated by ``scripts/build_surface_bind_summary.py``.
    """

    model_config = ConfigDict(extra="forbid")

    has_data: bool = False
    n_sites: int = Field(default=0, ge=0)
    n_seeds_alpha: int = Field(default=0, ge=0)
    n_seeds_beta: int = Field(default=0, ge=0)
    n_seeds_total: int = Field(default=0, ge=0)
    # PDB-chain identifier the SURFACE-Bind scoring was run against
    # (typically "A"; multi-chain UniProts kept the first chain).
    chain: str | None = None
    # Per-site detail. Empty list when ``has_data=False`` OR when the
    # protein is in SURFACE-Bind but with zero scored sites (rare;
    # GPR75 is one example — listed in seed_count files but with no
    # scored sites in the authoritative results_no_TM.csv).
    sites: list[SurfaceBindSite] = Field(default_factory=list)
    # SURFACE-Bind's own family / sub-family classification — useful
    # as a cross-check against our ``llm_family`` / ``subcategory``
    # but NOT what those fields are derived from.
    main_class: str | None = None
    sub_class: str | None = None
    # Human-readable protein-name (from UniProt via SURFACE-Bind's
    # join). May differ from our preferred display name; surface
    # for the deep-link readability.
    protein_name: str | None = None
    # PDB entries cross-referenced by SURFACE-Bind for this protein.
    # Often >100 entries for well-studied targets (EGFR has 250+);
    # truncated in the viewer to the first few. Kept as the raw list; the
    # ranked single pointer is ``representative_structure`` below (A1.10).
    pdbs: list[str] = Field(default_factory=list)
    # The one best experimental structure (highest coverage × resolution),
    # ranked from ``pdbs`` via PDBe SIFTS. Nullable: no PDB entries, or a
    # record emitted before the structure ranker was wired.
    representative_structure: RepresentativeStructure | None = None
    source: str = "SURFACE-Bind v1 (Balbi 2026 PNAS)"
    attribution: str = "© Balbi et al., Correia lab — EPFL / Inria / Novo Nordisk"
    citation: str = "10.1073/pnas.2506269123"


class HomoOligomerizationFeatures(BaseModel):
    """Schweke et al. 2024 AF2 homo-oligomer prediction (PMID 38325366).

    Schweke's atlas covers four proteomes; the human refset is ~3,946
    predicted homo-oligomers — a protein is a "candidate complex" when
    its AF2 homodimer interface clears a logistic-regression
    ``dimer_proba`` threshold. ~1,049 of the v2 candidate-universe
    surfaceome proteins are flagged as Schweke homomers (memory entry
    ``schweke-homomer-atlas``).

    The lookup is positives-only — Schweke's refset doesn't carry
    explicit negatives, so ``is_homo_oligomer=False`` means "not in the
    positive set" rather than "AF2 explicitly disagrees". This is a
    well-documented under-call: big multi-pass channels (KCNQ1, KCNMA1)
    and ligand/covalent dimers (EGFR, INSR) are missing despite being
    known dimers. Treat as a lower bound when piped into the synthesizer
    as a prior on ``epitope_masking.mechanism = "homo-oligomerization"``.

    The synthesizer should consult this block when deciding whether to
    emit a ``homo-oligomerization`` epitope-masking mechanism: a True
    here is a strong AF2-derived structural prior; a False is a soft
    "no positive prediction" — still allow the literature to override.

    Loaded by :func:`accessible_surfaceome.tools.schweke_homomer.lookup`.
    """

    model_config = ConfigDict(extra="forbid")

    # ``False`` is the explicit "not in Schweke's positive refset"
    # signal — analogous to :attr:`SurfaceBindFeatures.has_data`. The
    # block is always present so the catalog can distinguish "absent
    # from Schweke" from "in Schweke but no usable model" rather than
    # collapsing both to null.
    is_homo_oligomer: bool = False
    # Cyclic-symmetry order N of the predicted complex (2 for an
    # AF_dimer_models_core dimer; 3..13 for an AnAnaS-reconstructed
    # full complex from full_complexes_bigbang). ``None`` when
    # ``is_homo_oligomer=False`` OR when Schweke flagged the protein
    # as a dimer but didn't reconstruct higher-order. The synthesizer
    # weights epitope-masking severity by N (a 13-mer hides far more
    # surface than a 2-mer).
    stoichiometry: int | None = Field(default=None, ge=2, le=24)
    # AF2 model rank (1..5) Schweke retained as the canonical homomer
    # model. Carried so the viewer can construct the static-asset PDB
    # URL (``{ACC}_V1_{N}.pdb``) without consulting a separate manifest.
    # ``None`` when ``is_homo_oligomer=False``.
    af_model_num: int | None = Field(default=None, ge=1, le=5)
    # ``True`` iff Schweke's ``nodiso3`` contact-clustering filter
    # stripped the TM helix as a disconnected cluster — the predicted
    # homomer model is ECD-only. Important context for the synthesizer's
    # epitope-masking prior: an ECD-only dimer means the soluble ECD is
    # the dimerizing surface (which IS the epitope-accessible region),
    # while a full-membrane homomer might be a membrane-resident
    # oligomer with a different epitope-burial pattern.
    is_ecd_only: bool = False
    # ``True`` iff Schweke published a higher-order complex (c≥3) for
    # this protein in addition to the dimer model. Mirrors the
    # ``schweke_homomer_public.has_higher_order_complex`` column.
    has_higher_order_complex: bool = False
    # PDB filenames carried from D1 so the viewer can construct asset
    # URLs without a local manifest. ``dimer_pdb_filename`` is always
    # present for a Schweke homomer ({ACC}_V1_{N}.pdb);
    # ``complex_pdb_filename`` is the AnAnaS-reconstructed higher-order
    # complex ({ACC}_V1_{N}_c{stoichiometry}.pdb) — ``None`` for
    # dimer-only entries. The viewer fetches these from
    # ``/data/structures/schweke/`` and gracefully falls back when the
    # asset isn't yet ingested.
    dimer_pdb_filename: str | None = None
    complex_pdb_filename: str | None = None
    source: str = "Schweke 2024 (PMID 38325366)"
    citation: str = "10.1016/j.cell.2024.01.022"


class DeterministicFeatures(BaseModel):
    """Verbatim tool output — populated by the orchestrator, never by the agent.

    A validator on :class:`SurfaceomeRecordDraft` rejects any attempt by the
    agent to populate this region in its draft.
    """

    model_config = ConfigDict(extra="forbid")

    canonical_topology: IsoformTopology
    isoform_topologies: list[IsoformTopology] = Field(default_factory=list)
    orthologs: Orthologs = Field(default_factory=Orthologs)
    paralogs: list[ParalogEntry] = Field(default_factory=list)
    # "Checked, none found" sentinels for the bare lists above (same rationale
    # as ``Orthologs.checked``). ``True`` once the loader has queried D1 for
    # this gene even when the list came back empty (genuine singleton /
    # single-isoform gene); ``False`` on stub / never-checked records.
    paralogs_checked: bool = False
    isoform_topologies_checked: bool = False
    structure: StructureFeatures
    # SURFACE-Bind summary (Balbi et al. 2026 PNAS); always present, with
    # ``has_data=False`` as the explicit "not scored" signal for the
    # ~12% of surfaceome proteins SURFACE-Bind omitted.
    surface_bind: SurfaceBindFeatures = Field(default_factory=SurfaceBindFeatures)
    # Schweke 2024 AF2 homo-oligomer prediction (PMID 38325366); always
    # present, with ``is_homo_oligomer=False`` as the explicit "not in the
    # positive set" signal. Strong AF2-derived structural prior on the
    # synthesizer's ``epitope_masking.mechanism = "homo-oligomerization"``
    # call (memory: schweke-homomer-atlas).
    homo_oligomerization: HomoOligomerizationFeatures = Field(
        default_factory=HomoOligomerizationFeatures
    )
