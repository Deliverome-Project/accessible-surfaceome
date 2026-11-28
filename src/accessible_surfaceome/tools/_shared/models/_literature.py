"""Literature, evidence retrieval, PubTator, and patent models."""

from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from ._evidence import PaperSection_, SourceType
from ._identifiers import PublicationType

# ---------------------------------------------------------------------------
# gene_literature return shapes
# ---------------------------------------------------------------------------


TopicAnchor = Literal[
    "surface_expression",
    "topology",
    "ihc",
    "flow_cytometry",
    "surface_biotinylation",
    "mass_spec_surfaceome",
    "structure",
    "ptm",
    "shedding",
    # Normal-tissue SURFACE expression across the six high-consequence tox
    # organs (on-target/off-tumor); retrieved as MED literature, never an
    # RNA atlas (the protein-level method categories carry surface proof).
    "normal_tissue_expression",
    # Surface-reachability barriers (BBB, tumor penetration,
    # luminal/abluminal vasculature, surface/antibody accessibility) —
    # distinct axis from surface-presence.
    "surface_reachability",
    # Partner / co-receptor dependency for surface trafficking — feeds the
    # co_receptor_requirements risk chip (obligate heterodimer, escort,
    # chaperone-assisted surface delivery, accessory subunit).
    "partner_dependency",
    # Plasma-membrane subdomain / polarity distribution — feeds
    # restricted_subdomain (lipid raft, apical/basolateral, ciliary, synaptic).
    "membrane_subdomain",
    # Epitope-masking evidence across the three mechanism axes the
    # epitope_masking risk records: HOMO self-association (homodimer /
    # oligomerization), HETERO partner/complex coverage, and OTHER
    # (glycan shield / conformational occlusion). Feeds epitope_masking.
    "epitope_masking",
    # Cell-state-conditional surface biology — activation, stress,
    # senescence, differentiation, disease-state shifts, tumor-
    # microenvironment effects. Feeds the merged accessibility_modulation
    # builder (both CONTRAST and SINGLE-CONTEXT shapes — the latter
    # absorbed the retired cell_states block in schema 2.5.0). Load-
    # bearing A2 axis for genes whose surface accessibility is
    # state-modulated; without it, state-context evidence relied on
    # gene2pubmed / recent_corpus baselines that under-recalled.
    "cell_state_modulation",
]


class PaperSection(BaseModel):
    """One section of a full-text paper.

    Used by ``fetch_fulltext``; references are deliberately omitted. If the section
    was truncated to fit the per-tool token ceiling, ``truncated`` is True and the
    caller can re-fetch with a narrower section selection.
    """

    model_config = ConfigDict(extra="forbid")

    name: Literal["intro", "methods", "results", "discussion", "figure_legends"]
    text: str
    truncated: bool = False


class Paper(BaseModel):
    """One paper record returned by gene_literature.

    Same shape across all four modes — ``abstract`` is populated by all modes,
    ``sections`` only by ``fetch_fulltext``. Tags and flags (``topic_tags``,
    ``is_review``, ``is_retracted``, ``is_pmc_oa``) are computed by the tool *before*
    tokens reach the agent, so the agent can prioritize without re-reading.

    ``target_mention_excerpts`` is populated for the high-throughput
    ``evidence_retrieval`` categories (``mass_spec_surfaceome``,
    ``surface_biotinylation``, ``western_blot_paired``). Each entry is a
    ≤200-char verbatim sentence from the paper body where the target gene
    is named. The agent can quote one of these *in addition to* a
    methodology snippet to anchor a paper-level claim like "PMC X
    performed [method] and identified [target] in [context]". For
    antibody assays and other strict-filter categories the field stays
    empty — target-naming sentences are already covered by the
    hallmark+target snippets in those categories.
    """

    model_config = ConfigDict(extra="forbid")

    pmid: int
    pmc_id: str | None = None
    doi: str | None = None
    year: int | None = None
    journal: str | None = None
    title: str
    abstract: str | None = None
    authors: list[str] = Field(
        default_factory=list
    )  # ordered, full-name strings (e.g. "Van Den Eynde BJ")
    publication_type: PublicationType = "other"
    is_review: bool = False
    is_retracted: bool = False
    retraction_checked_at: datetime | None = None
    is_pmc_oa: bool = False
    topic_tags: list[TopicAnchor] = Field(default_factory=list)
    sections: list[PaperSection] = Field(default_factory=list)
    truncated_sections: list[str] = Field(default_factory=list)
    # Which layer of the full-text fallback chain produced ``sections``.
    # ``"europepmc"`` — EuropePMC's fullTextXML endpoint (preferred path).
    # ``"ncbi"`` — NCBI E-utilities efetch (used when EuropePMC 404s or
    #   otherwise refuses the article; same JATS schema).
    # ``"abstract_only"`` — both fulltext sources failed; ``sections`` is
    #   empty and the caller should treat the abstract as the body.
    # ``None`` — the paper was produced by a path that didn't attempt a
    #   fulltext fetch (e.g. ``gene2pubmed`` / ``topic_search`` listings,
    #   ``fetch_abstract`` mode).
    fulltext_fetch_source: Literal["europepmc", "ncbi", "abstract_only"] | None = None
    target_mention_excerpts: list[str] = Field(default_factory=list)
    # Pre-extracted verbatim-anchored EvidenceClaimDraft skeletons from the
    # paper's abstract (and full-text sections when ``fetch_fulltext`` was
    # used). Mirrors what ``evidence_retrieval`` provides for the category-
    # bounded path — the (quote, source_id, section) triple is locked by
    # the tool so the agent can copy-paste anchors verbatim and the
    # substring check at promotion passes by construction. Empty for
    # ``gene2pubmed`` / ``topic_search`` listings, which don't fetch
    # bodies. Populated by ``gene_literature.fetch_abstract`` and
    # ``gene_literature.fetch_fulltext`` (and any caller that builds a
    # Paper with body text).
    evidence_claim_drafts: list["EvidenceClaimDraft"] = Field(default_factory=list)


LiteratureMode = Literal[
    "gene2pubmed",
    "topic_search",
    "fetch_abstract",
    "fetch_fulltext",
    "recent_corpus",
]


class LiteraturePack(BaseModel):
    """Return shape of ``gene_literature(mode="gene2pubmed" | "topic_search")``.

    Ordered list of papers (gene2pubmed-curated first, topic-search fill second).
    Topic-search results are dedup'd against any prior gene2pubmed call in the same
    session.
    """

    model_config = ConfigDict(extra="forbid")

    hgnc_symbol: str
    mode: LiteratureMode
    papers: list[Paper] = Field(default_factory=list)
    n_total: int = 0
    n_returned: int = 0
    topic_anchors_used: list[TopicAnchor] = Field(default_factory=list)


# ---------------------------------------------------------------------------
# evidence_retrieval return shapes
# ---------------------------------------------------------------------------


# One first-class retrieval slot per assay category. The agent calls
# ``evidence_retrieval`` once per category it wants to ground a claim
# on; empty returns are still recorded in the search_log so reviewers
# can distinguish "absent" from "not retrieved".
EvidenceCategory = Literal[
    "ihc",
    "if",
    "flow_cytometry",
    "surface_biotinylation",
    "mass_spec_surfaceome",
    # Ectodomain shedding / soluble-form-in-circulation evidence. Quote-grounded
    # because shed_form + secreted_form risks need a verbatim "soluble ectodomain
    # measured in serum" / "ADAM17-mediated shedding" sentence. Pulled out of the
    # catch-all ``other`` into its own focused category.
    "shedding",
    # Assay-less, context-tagged surface-expression mentions. The method
    # categories (ihc / if / flow / biotin / MS) all require a method term in
    # their query, so they systematically MISS bare location-tagged statements
    # like "X is expressed on the surface of activated T cells". This category
    # casts a precision-tuned net for surface/membrane tokens PAIRED with a
    # context cue (tissue / cell type / expression-level word) so A2's
    # ExpressionObservation rows are quote-grounded. A2-focus.
    "surface_expression",
    # Dedicated over-expression-precedent search: papers showing the protein
    # TRAFFICS TO THE CELL SURFACE when over-expressed / ectopically /
    # heterologously expressed (a surface-CAPABILITY signal — can it reach the
    # surface at all). Distinct from the OE *terms* sprinkled inside if / flow /
    # surface_biotinylation (those find OE-context WITHIN those assays); this
    # casts a wider net for OE-surface-trafficking regardless of detection
    # method. A1-focus.
    "overexpression",
    "western_blot_paired",
    "structure_with_ecd",
    "other",
]


class CandidateSnippet(BaseModel):
    """One candidate verbatim fragment ready to drop into ``EvidenceClaim.quote``.

    The text is ≤200 chars and copied verbatim from the cached source body,
    so the orchestrator's substring check passes when the agent pastes it
    back into a claim. ``hallmark_phrase`` is the regex tag that fired and
    is included for audit, not for the agent to act on.

    ``context_excerpt`` is the broader surrounding context in the same
    section (≤1500 chars), verbatim. The agent reads this to *understand*
    what the snippet says — useful when a methodology description spans
    multiple sentences ("Cells were biotinylated… Eluted material was
    analyzed by LC-MS/MS… CD81 was identified in the enriched fraction").
    The agent must still copy ``text`` (not ``context_excerpt``) into the
    claim's ``quote`` field.
    """

    model_config = ConfigDict(extra="forbid")

    source_id: str  # "PMID:..." | "PMC:..." | "HPA:<symbol>"
    section: PaperSection_
    figure_or_table_id: str | None = None
    text: str = Field(..., max_length=600)
    score: float
    hallmark_phrase: str
    context_excerpt: str | None = Field(default=None, max_length=1500)


class EvidenceClaimDraft(BaseModel):
    """Pre-built ``EvidenceClaim`` skeleton emitted by ``evidence_retrieval``.

    The tool fills the load-bearing anchor fields (``quote``, ``source_id``,
    ``section``, ``figure_or_table_id``) directly from a CandidateSnippet so
    that the (quote, source_id) pair the orchestrator substring-checks at
    promotion time is locked together by construction — the agent cannot
    paraphrase the quote, and cannot mis-attribute it to a different
    source. The agent's remaining job is to fill the narrative fields
    (``claim`` text, ``claim_type``, ``evidence_type``, ``direction``,
    ``evidence_tier``, ``confidence``, ``assay_context``) and decide
    whether to keep this draft at all.

    ``suggested_evidence_id`` is a deterministic, paper-keyed handle the
    agent may adopt as ``EvidenceClaim.evidence_id`` (or replace with a
    sequential ``a1_evi_NN`` — either works downstream).

    ``context_excerpt`` carries the broader surrounding context from the
    same section for the agent's understanding (≤1500 chars). Do NOT copy
    ``context_excerpt`` into the claim's ``quote`` — ``quote`` is the
    substring-anchored field.

    Drafts are emitted for every snippet returned by ``evidence_retrieval``
    (hallmark snippets + target-mention snippets for high-throughput
    categories), so the agent can choose by score / hallmark_phrase
    without bouncing between two parallel lists.
    """

    model_config = ConfigDict(extra="forbid")

    suggested_evidence_id: str
    quote: str = Field(..., max_length=600)
    source_id: str
    section: PaperSection_
    figure_or_table_id: str | None = None
    context_excerpt: str | None = Field(default=None, max_length=1500)
    hallmark_phrase: str
    score: float


class SyntheticSource(BaseModel):
    """A source body the tool synthesized (e.g. from a local TSV) rather
    than fetched as a paper. Registered with the orchestrator's
    ``SourceTextStore`` so quote substring validation works the same way
    as for PMC papers. ``HPA:<symbol>`` is the current canonical example.
    """

    model_config = ConfigDict(extra="forbid")

    source_id: str
    source_type: SourceType
    url: str
    title: str | None = None
    raw_text: str


class EvidenceRetrievalPack(BaseModel):
    """Return shape of ``evidence_retrieval``.

    One call → one ``(uniprot_acc, category)`` pair → up to N candidate
    snippets across up to M papers. ``empty_reason`` is set when no
    snippets came out; the agent should still pass through (the search
    log records the consultation) and try other categories.

    ``synthetic_sources`` carries source bodies the tool fabricated from
    local data (HPA snapshot, etc.) so the orchestrator can register
    them in its ``SourceTextStore`` alongside the papers. Agent-facing
    consumers can ignore this field; it's plumbing.
    """

    model_config = ConfigDict(extra="forbid")

    uniprot_acc: str
    category: EvidenceCategory
    n_papers_searched: int = 0
    n_papers_with_snippets: int = 0
    papers: list[Paper] = Field(default_factory=list)
    snippets: list[CandidateSnippet] = Field(default_factory=list)
    evidence_claim_drafts: list[EvidenceClaimDraft] = Field(default_factory=list)
    synthetic_sources: list[SyntheticSource] = Field(default_factory=list)
    empty_reason: str | None = None


# ---------------------------------------------------------------------------
# PubTator3 search return shapes
# ---------------------------------------------------------------------------


class PubTatorHit(BaseModel):
    """One paper from a PubTator3 entity-anchored search.

    PubTator's value over keyword search is *subject grounding*: a hit
    means PubTator's NER tagged the queried gene as an entity in the
    paper, not merely that the gene's name appears somewhere in the
    indexed metadata. ``score`` is PubTator's own relevance score
    (higher = more on-topic); hits arrive pre-sorted by it.

    PubTator does not return abstracts or open-access status — those are
    filled in downstream by resolving the PMID against Europe PMC.
    """

    model_config = ConfigDict(extra="forbid")

    pmid: int
    pmcid: str | None = None
    doi: str | None = None
    title: str
    journal: str | None = None
    year: int | None = None
    score: float = 0.0
    authors: list[str] = Field(default_factory=list)


class PubTatorSearchResult(BaseModel):
    """Return shape of one PubTator3 entity-anchored search request."""

    model_config = ConfigDict(extra="forbid")

    query: str
    total_count: int = 0
    page: int = 1
    hits: list[PubTatorHit] = Field(default_factory=list)


# ---------------------------------------------------------------------------
# patent_lookup return shapes
# ---------------------------------------------------------------------------


class PatentFigureEvidence(BaseModel):
    model_config = ConfigDict(extra="forbid")

    figure_id: str
    modality: Literal[
        "ihc",
        "flow_cytometry",
        "mab_characterization",
        "binding_assay",
        "in_vivo_efficacy",
        "other",
    ]
    summary: str


class PatentSummary(BaseModel):
    """Return shape of ``patent_lookup``.

    Patent claims are *not* peer-reviewed primary evidence — ``evidence_provenance``
    is hard-coded to ``"patent"`` so downstream evidence-tier logic can down-weight
    these accordingly.
    """

    model_config = ConfigDict(extra="forbid")

    wo_number: str
    title: str
    applicant: str | None = None
    priority_date: datetime | None = None
    publication_date: datetime | None = None
    claims_summary: str
    cited_genes: list[str] = Field(default_factory=list)
    experimental_evidence_figures: list[PatentFigureEvidence] = Field(
        default_factory=list
    )
    evidence_provenance: Literal["patent"] = "patent"
