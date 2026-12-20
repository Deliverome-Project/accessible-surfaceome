"""Evidence chain models (SourceRef, EvidenceSpan, Evidence, SearchEntry)."""

from __future__ import annotations

from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, HttpUrl, model_validator

from ._identifiers import PublicationType

# ---------------------------------------------------------------------------
# Per-gene Evidence chain (SourceRef → EvidenceSpan → Evidence → GeneAnnotation)
# Source: docs/plans/2026-04-16-surface-proteome-annotation.md, "Pydantic schemas (revised)".
# ---------------------------------------------------------------------------


SourceType = Literal[
    "pubmed",
    "pmc",
    "europe_pmc",
    "openalex",
    "uniprot",
    "biorxiv",
    "medrxiv",
    "hpa",
    "hpa_ihc",
    "pdb",
    "patent",
    "web",
]

License = Literal["cc_by", "cc_by_nc", "cc_by_sa", "cc0", "closed", "unknown"]


class SourceRef(BaseModel):
    model_config = ConfigDict(extra="forbid")

    source_type: SourceType
    source_id: str  # "PMID:12345678" / "DOI:10.xx/yy" / "UniProt:P12345" / "PDB:2ABC"
    pmid: str | None = None  # populated at serve time from paper_metadata / source_id
    doi: str | None = None  # populated at serve time from paper_metadata / source_id
    pmc_id: str | None = None  # separate tracking for PubMed↔PMC linkage
    url: HttpUrl
    title: str
    retrieved_at: datetime
    content_sha256: str  # hash of fetched text at retrieval
    publication_type: PublicationType
    is_retracted: bool
    retraction_checked_at: datetime  # TTL-bounded; rechecked at publish-time
    license: License = "unknown"


PaperSection_ = Literal[
    "title",
    "abstract",
    "introduction",
    "results",
    "discussion",
    "methods",
    "figure_legend",
    "table",
    "structure_header",
    "other",
]


class EvidenceSpan(BaseModel):
    """A verbatim quote anchored to a specific source location.

    ``char_offset`` is REQUIRED — any record missing it is rejected by the
    deterministic validator (``docs/plans/2026-04-16-surface-proteome-annotation.md``,
    rule 3). This prevents paraphrased "evidence" from sneaking through.
    """

    model_config = ConfigDict(extra="forbid")

    source: SourceRef
    section: PaperSection_
    figure_or_table_id: str | None = None  # "Figure 3A", "Table S1", "Chain A"
    quote: str = Field(
        ..., max_length=600
    )  # ≤600 chars, ALWAYS verbatim (up to ~3 sentences)
    quote_sha256: str  # tamper-detection
    char_offset: int  # position in source; REQUIRED, no None
    normalized_source_sha256: str  # hash of normalized form used for substring check


Species = Literal["human", "mouse", "rat", "macaque", "dog", "other", "unspecified"]


# v0.5.0: structured cell-type / tissue annotation. Backwards-compatible
# companion to the free-text ``cell_type_or_line`` carried on
# :class:`AssayContext` and :class:`SurfaceLocalizationAssay`. Old records
# emit only the free-text field; new records SHOULD populate this when the
# cell-type identity is load-bearing (apical vs basolateral surface,
# primary cell vs cell line, activation state, etc.).
CellMaterialKind = Literal[
    "primary_cell",
    "cell_line",
    "ipsc_derived",
    "primary_tissue",
    "organoid",
    "xenograft",
    "unspecified",
    "other",
]


class CellTypeContext(BaseModel):
    """Structured cell-type / tissue identity for an assay observation.

    Hybrid enum: ``material_kind="other"`` requires a
    ``material_kind_other_label``. All other fields are nullable; the model
    captures whatever the source paper specified without forcing the agent
    to invent details. Loadable on :class:`AssayContext`,
    :class:`SurfaceLocalizationAssay`, and :class:`InducedPresentation`.
    """

    model_config = ConfigDict(extra="forbid")

    material_kind: CellMaterialKind
    material_kind_other_label: str | None = Field(default=None, max_length=80)
    cell_type: str | None = Field(default=None, max_length=200)
    cell_line_name: str | None = Field(default=None, max_length=120)
    cellosaurus_id: str | None = Field(default=None, max_length=40)
    tissue: str | None = Field(default=None, max_length=120)
    disease_state: str | None = Field(default=None, max_length=200)
    activation_state: str | None = Field(default=None, max_length=200)

    @model_validator(mode="after")
    def _check_other_label(self) -> CellTypeContext:
        if self.material_kind == "other" and not self.material_kind_other_label:
            raise ValueError(
                "CellTypeContext.material_kind='other' requires material_kind_other_label"
            )
        if self.material_kind != "other" and self.material_kind_other_label is not None:
            raise ValueError(
                "CellTypeContext.material_kind_other_label must be None when "
                f"material_kind={self.material_kind!r}"
            )
        return self


class AssayContext(BaseModel):
    """Why this exists: surface-vs-intracellular reads hinge on permeabilization
    and species. Carrying the context lets the synthesis layer down-weight or
    discard a quote that's positive but obtained under permeabilizing conditions
    (where surface-vs-intracellular cannot be distinguished).
    """

    model_config = ConfigDict(extra="forbid")

    species: Species
    cell_type_or_line: str | None = None
    permeabilized: bool | None = None
    fixation: Literal["live", "fixed", "unspecified"] | None = None
    isoform: str | None = None  # UniProt isoform ID if specified
    # v0.5.0: structured supplement to ``cell_type_or_line``. Optional; old
    # records populate only the free-text field and remain valid.
    cell_context: CellTypeContext | None = None


ClaimType = Literal[
    "surface_expression",
    "topology",
    "tissue_expression",
    "methodological",
    "contradictory",
]
Direction = Literal["supports", "refutes", "ambiguous"]
EvidenceType = Literal[
    # ---- Surface-protein assays ----
    "flow_cytometry",
    "surface_biotinylation",
    "mass_spec_surfaceome",
    "immunohistochemistry",
    "immunofluorescence",
    # ``western_blot`` is only valid surface evidence when paired with a
    # fractionation / biotinylation step from the same source — a WB on
    # whole-cell lysate doesn't distinguish surface from intracellular pool.
    # The pairing is enforced by ``SurfaceomeRecordDraft._check_wb_pairing``.
    "western_blot",
    # ---- Structural ----
    "crystal_structure",
    "cryo_em",
    "computational_prediction",
    "orthology",
    # ---- RNA / transcript-level techniques (added 2026-05-16 for A2 accuracy).
    # These do NOT establish surface accessibility on their own; downstream
    # block builders should route them to ``non_surface_expression`` rows
    # with ``measurement_type=RNA`` or ``single_cell_RNA`` as appropriate.
    "rt_qpcr",
    "rna_seq",
    "single_cell_rna_seq",
    "in_situ_hybridization",
    "northern_blot",
    "microarray",
    # ---- Functional / signaling readouts ----
    # Calcium imaging, insulin / hormone secretion ELISA, electrophysiology,
    # receptor-activation reporter assays. Do not establish surface
    # localization on their own but corroborate functional engagement when
    # paired with a direct surface assay from the same source.
    "functional_assay",
    # ---- Human / mouse genetics ----
    # Akbari-class large-cohort exome / GWAS associations and KO / CRISPR
    # phenotype readouts. ``genetic_association`` is for population-genetics
    # associations; ``loss_of_function_phenotype`` is for mouse / cellular
    # KO phenotype data. Both go to ``tissue_expression`` or
    # ``contradictory`` claim_type rollups at the EvidenceClaim layer.
    "genetic_association",
    "loss_of_function_phenotype",
    # ---- Aggregation ----
    "review_assertion",
    "db_annotation",
]
EvidenceTier = Literal["primary", "secondary"]
EvidenceConfidence = Literal["strong", "moderate", "weak"]


class EvidenceClaim(BaseModel):
    """What the AGENT emits for a load-bearing claim.

    Small, human-shaped: an `evidence_id` (agent-assigned, used for
    cross-references via per-bucket `cited_evidence_ids`), a `claim`, the
    classification fields, the assay context, the source identifier, and a
    verbatim quote (≤200 chars) with the section it came from. **No hashes,
    char offsets, URLs, or retrieval timestamps** — those are deterministic
    bookkeeping the orchestrator computes from cached source data after the
    agent emits.

    The orchestrator promotes `EvidenceClaim` → :class:`Evidence` by
    normalizing the source + quote, running a substring check, and (on
    success) computing the hashes + char offset + filling in
    :class:`SourceRef` metadata from the cached HTTP response.
    """

    model_config = ConfigDict(extra="forbid")

    evidence_id: str  # agent-assigned, e.g. "evi_001"; stable cross-reference handle
    claim: str
    claim_type: ClaimType
    direction: Direction
    evidence_type: EvidenceType
    evidence_tier: EvidenceTier
    confidence: EvidenceConfidence
    assay_context: AssayContext
    source_id: str  # "PMID:10601354" | "WO2024036333A2" | "UniProt:Q9UBP8" | "PDB:2ABC"
    quote: str = Field(..., max_length=600)  # verbatim, ≤600 chars (up to ~3 sentences)
    section: PaperSection_
    figure_or_table_id: str | None = None  # "Figure 3A", "Table S1"


class Evidence(BaseModel):
    """Orchestrator-constructed full Evidence record persisted in the corpus.

    Carries the same classification fields as :class:`EvidenceClaim` plus the
    full provenance chain (:class:`EvidenceSpan` with :class:`SourceRef`
    inside) and validation outcome. ``entailment_verified`` is set ``True``
    only when the substring check passes cleanly; ``validation_warnings``
    surfaces normalization quirks ("matched after Greek-letter
    transliteration") or substring failures so the run summary documents
    what happened without dropping the agent's attempt.
    """

    model_config = ConfigDict(extra="forbid")

    evidence_id: (
        str  # carried from EvidenceClaim; per-bucket cited_evidence_ids resolve here
    )
    claim: str
    claim_type: ClaimType
    direction: Direction
    evidence_type: EvidenceType
    evidence_tier: EvidenceTier  # primary = experimental; secondary = review/db
    confidence: EvidenceConfidence
    assay_context: AssayContext
    # ``spans`` may be empty when ``entailment_verified=False`` — the agent
    # cited a source we couldn't anchor the quote in (or a source we never
    # fetched). Persisting unanchored evidence with the warning preserves the
    # claim for review without lying about the provenance chain. Verified
    # evidence (``entailment_verified=True``) is required to carry ≥1 span,
    # enforced by the model validator below.
    spans: list[EvidenceSpan] = Field(default_factory=list)
    entailment_verified: bool = False  # True iff substring check passed cleanly
    # Result of the opt-in Sonnet claim-entailment audit (set when annotate
    # runs with --audit). ``None`` = not audited; ``True`` = audit passed
    # ((quote, claim, direction) entailed); ``False`` = audit said the quote
    # doesn't support the claim direction. We persist failed audits with the
    # flag and a warning rather than dropping — same persist-with-flags policy
    # as the substring check.
    entailment_audit_passed: bool | None = None
    validation_warnings: list[str] = Field(default_factory=list)
    # Cross-planner duplicate marker. Populated by the orchestrator's
    # post-promotion dedup pass when two ``Evidence`` records share the
    # same ``(spans[0].source_id, spans[0].quote_sha256)`` — i.e. A1
    # and A2 both extracted the same span from the same paper.
    #
    # When non-null, references the ``evidence_id`` of the canonical
    # record this entry was folded onto (canonical = preferred A1 over
    # A2; tie-break on earliest evidence_id). The duplicate record IS
    # kept in the ledger so per-builder citations still resolve to the
    # exact id they were emitted with — but the viewer collapses
    # duplicates onto the canonical card so the reader sees ONE entry
    # per unique source span (with both planner interpretations
    # stacked underneath).
    duplicate_of: str | None = None

    @model_validator(mode="after")
    def _check_verified_has_spans(self) -> Evidence:
        if self.entailment_verified and not self.spans:
            raise ValueError(
                "Evidence with entailment_verified=True must carry at least one EvidenceSpan"
            )
        return self


class SearchEntry(BaseModel):
    """One source consultation. The orchestrator builds the search log from
    ``events.jsonl`` after the run; the agent never sees this during the
    session.

    Two purposes:

    1. **Comprehensiveness audit.** Was the shedding literature checked for
       this gene? Grep `search_log` for `topic_search` with the `shedding`
       anchor. If absent, this record is audit-incomplete.
    2. **Re-run efficiency.** When re-annotating under a newer schema, the
       orchestrator can summarize prior searches in the kickoff message so
       the agent doesn't redundantly re-fetch.
    """

    model_config = ConfigDict(extra="forbid")

    tool: str  # "gene_lookup" | "gene_literature" | "patent_lookup"
    mode: str | None = None  # tool-specific mode, e.g. "gene2pubmed"
    query: dict[str, Any] = Field(default_factory=dict)
    n_results: int = 0
    sources_seen: list[str] = Field(
        default_factory=list
    )  # source_ids that were touched
    retrieved_at: datetime
    contributed_evidence_ids: list[str] = Field(default_factory=list)


# ---------------------------------------------------------------------------
# SurfaceomeRecord — the per-protein reconciled annotation persisted to
# data/annotations/{gene}.json. The agent's job is the *accessibility call*:
# physical surface localization, extracellular-face exposure, and any
# conditional/induced surface presentation. Therapeutic context (approved
# drugs, trials, patents, preclinical characterizations) accompanies the
# call. Modality-agnostic by design — a target reachable by any extracellular
# binder is in scope, regardless of whether the eventual therapeutic is an
# ADC, naked mAb, bispecific, CAR-T, TCR-T, TCR-mimic, radioligand,
# peptide-drug conjugate, oligo-conjugate, etc.
#
# Several enums are intentionally **hybrid** — closed list + ``"other"``
# escape hatch with a required ``*_other_label`` for the agent to describe a
# novel category. This is by design: ``other`` accumulating in the corpus is
# the input to a future ontology-review agent that proposes new categories
# or merges duplicates. ``schema_version`` lets us track which ontology a
# record was made under as we evolve.
# ---------------------------------------------------------------------------

SCHEMA_VERSION = "1.0.0"
