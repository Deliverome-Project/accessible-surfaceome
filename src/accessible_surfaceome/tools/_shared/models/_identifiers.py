"""Core gene identifiers, DB vote panels, and UniProt summary models."""

from __future__ import annotations

import logging
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

logger = logging.getLogger(__name__)


def _warn_prose_overshoot(instance: BaseModel, targets: dict[str, int]) -> None:
    """Log a warning per prose field that exceeds its soft target.

    Used by per-class ``model_validator(mode="after")`` hooks to keep the
    "aim for ≤N chars" signal alive *without* dropping the agent's
    submission. LLMs don't count characters reliably and a 20-30%
    overshoot on a content-rich gene is not worth discarding a $1.40
    annotation; we log it so the audit step can find it. Empty / ``None``
    values are skipped.
    """

    for field, target in targets.items():
        value = getattr(instance, field, None)
        if not value:
            continue
        n = len(value)
        if n > target:
            over_pct = 100.0 * (n - target) / target
            # Soft target: a 20-30% overshoot on a content-rich gene is expected
            # and tolerated (we never discard the submission). Log at DEBUG so
            # the operator's WARNING stream stays usable at cohort scale — these
            # fire for nearly every prose field on every gene (~100k+ lines
            # across a full sweep, which buries real signals). Reserve WARNING
            # for an egregious ≥2× overshoot, where the model ignored the length
            # constraint entirely and the prose is worth a look.
            log = logger.warning if over_pct >= 100.0 else logger.debug
            log(
                "soft-target overshoot on %s.%s: len=%d, target=%d (over by %d chars, %.0f%%)",
                type(instance).__name__,
                field,
                n,
                target,
                n - target,
                over_pct,
            )


def _has_inline_evi_cite(s: str) -> bool:
    """True when the string carries at least one inline ``(a1_evi_NN)`` /
    ``(a2_evi_NN)`` evidence-id token (A1.6 / A8.2). Substring check —
    deliberately loose, since this only backstops a warn-only validator."""
    return "a1_evi_" in s or "a2_evi_" in s


# ---------------------------------------------------------------------------
# Shared identifiers
# ---------------------------------------------------------------------------


class GeneIdentifier(BaseModel):
    """Persistent identifiers carried into a per-gene annotation header.

    Subset of ``IdentifierBundle`` — the bundle is what the resolve tool returns;
    this is what the annotation file itself stores so downstream consumers can
    join without re-resolving.
    """

    model_config = ConfigDict(extra="forbid")

    hgnc_symbol: str
    hgnc_id: str
    uniprot_acc: str  # primary identifier for this study; required everywhere
    ncbi_gene_id: int | None = None
    ensembl_gene: str | None = None
    # Canonical protein (ENSP) from ``gene_identifier_public``. The
    # figure-TSV convention lists this as required "when the row
    # references a specific protein isoform", so the API was weaker than
    # the TSVs it ships: it exposed ensembl_gene but not the protein that
    # gene resolves to.
    ensembl_canonical_protein: str | None = None


# ---------------------------------------------------------------------------
# gene_lookup return shapes
# ---------------------------------------------------------------------------


UniProtStatus = Literal[
    "active", "obsolete", "merged", "demerged", "deleted", "unknown"
]
AliasCollisionRisk = Literal["low", "medium", "high"]


class IdentifierBundle(BaseModel):
    """Return shape of ``gene_lookup(mode="resolve")``.

    The first call the agent makes for any new gene. Canonicalizes identifiers across
    HGNC / UniProt / NCBI / Ensembl / Open Targets so every later tool call uses the
    same anchors.

    UniProt is the study's primary identifier — ``resolve`` must produce one, and a
    symbol that cannot be mapped to a UniProt accession is out-of-scope. Surface this
    upstream by raising rather than returning a record with a null acc.
    """

    model_config = ConfigDict(extra="forbid")

    hgnc_symbol: str
    hgnc_id: str
    approved_name: str | None = (
        None  # HGNC's current full name (e.g. "kidney associated DCDC2 antisense RNA 1")
    )
    aliases: list[str] = Field(
        default_factory=list
    )  # current alternate symbols, union(HGNC, NCBI), deduped
    alias_names: list[str] = Field(
        default_factory=list
    )  # current alternate full names (HGNC.alias_name)
    previous_symbols: list[str] = Field(
        default_factory=list
    )  # deprecated symbols (HGNC.prev_symbol)
    previous_names: list[str] = Field(
        default_factory=list
    )  # deprecated full names (HGNC.prev_name)
    # HGNC gene-group memberships (e.g. ["CD molecules", "Erb-b2 receptor tyrosine kinases"]).
    # Registry-curated family lineage; useful for the triage agent to recognize
    # surface-protein family conventions without prompt-embedded enumerations.
    hgnc_gene_groups: list[str] = Field(default_factory=list)
    # UniProt curator-assigned protein family from the SIMILARITY comment, with the
    # "Belongs to the " boilerplate stripped (e.g. "G-protein coupled receptor 1 family").
    # Deterministic, single-string family tag complementing hgnc_gene_groups; None when
    # UniProt has no SIMILARITY annotation (common for poorly-characterized proteins).
    uniprot_family: str | None = None
    # CD nomenclature designation when assigned (e.g. "CD340" for ERBB2). CD numbers
    # are awarded to differentiation-cluster antigens — almost always surface or
    # pseudo-surface markers. Strong surface signal when present.
    cd_designation: str | None = None
    uniprot_acc: str
    uniprot_status: UniProtStatus = "unknown"
    uniprot_merged_into: str | None = None  # set when uniprot_status == "merged"
    ncbi_gene_id: int | None = None
    ensembl_gene: str | None = None
    ensembl_canonical_protein: str | None = None
    length_aa: int | None = None
    isoform_count: int | None = None
    alias_collision_risk: AliasCollisionRisk = "low"
    open_targets_status: str | None = None  # e.g. "approved", "uniprot_obsolete"
    ncbi_summary: str | None = None


SourceName = Literal[
    "surfy",
    "cspa",
    "uniprot_query",
    "go",
    "hpa",
    "deeptmhmm",
    "compartments",
    "patent_handle",
]


class SourceVote(BaseModel):
    """One source's vote on whether a gene is surface, with source-specific evidence.

    ``evidence`` is intentionally a free-form dict — each source's loader emits a
    different shape (GO returns ``[{go_id, evidence_code, term}]``; COMPARTMENTS
    returns ``top3_terms`` with stars; SURFY returns the ML class; etc.). Locking
    these down before the loaders settle would be premature.
    """

    model_config = ConfigDict(extra="forbid")

    source: SourceName
    vote: bool
    evidence: dict[str, Any] = Field(default_factory=dict)


class DBVotePanel(BaseModel):
    """Return shape of ``gene_lookup(mode="db_panel")``.

    Side-by-side per-source surface votes from the M1 candidate-universe processed
    data. Read directly from local Parquet/TSV; no upstream calls.
    """

    model_config = ConfigDict(extra="forbid")

    hgnc_symbol: str
    uniprot_acc: str
    sources: list[SourceVote]
    n_sources_voting_surface: int
    in_db_union: bool
    in_patent_handles: bool


SubcellularReliability = Literal[
    "enhanced", "supported", "approved", "uncertain", "unknown"
]


class TopologyFeature(BaseModel):
    """One UniProt topology feature: signal peptide, TM helix, topo_dom, lipidation, GPI."""

    model_config = ConfigDict(extra="forbid")

    feature_type: Literal[
        "signal_peptide",
        "transmembrane",
        "topological_domain",
        "intramembrane",
        "lipidation",
        "gpi_anchor",
        "glycosylation",
        "disulfide_bond",
    ]
    description: str | None = None
    start: int | None = None
    end: int | None = None


class SubcellularLocation(BaseModel):
    model_config = ConfigDict(extra="forbid")

    location: str
    is_isoform_specific: bool = False
    isoform: str | None = None
    reliability: SubcellularReliability = "unknown"


class PTMRecord(BaseModel):
    model_config = ConfigDict(extra="forbid")

    ptm_type: str  # e.g. "phosphorylation", "glycosylation", "lipidation"
    description: str | None = None
    position: int | None = None


class CrossReference(BaseModel):
    model_config = ConfigDict(extra="forbid")

    db: Literal[
        "pdb", "interpro", "pfam", "antibodypedia", "alphafold", "ensembl", "other"
    ]
    identifier: str
    description: str | None = None


class IsoformRecord(BaseModel):
    model_config = ConfigDict(extra="forbid")

    isoform_id: str
    name: str | None = None
    is_canonical: bool = False
    length_aa: int | None = None


class PublicationStub(BaseModel):
    model_config = ConfigDict(extra="forbid")

    pmid: int
    title: str
    year: int | None = None


class UniProtSummary(BaseModel):
    """Return shape of ``gene_lookup(mode="uniprot_summary")``.

    Distilled UniProt entry — subcellular locations, topology features, PTMs,
    function/tissue prose, top-N publications, and key cross-refs. The agent should
    call this rather than ``web_fetch`` against UniProt directly: the tool is faster,
    cached, and Pydantic-validated.
    """

    model_config = ConfigDict(extra="forbid")

    uniprot_acc: str
    entry_name: str | None = None
    protein_name: str | None = None
    subcellular_locations: list[SubcellularLocation] = Field(default_factory=list)
    topology_features: list[TopologyFeature] = Field(default_factory=list)
    ptms: list[PTMRecord] = Field(default_factory=list)
    function_text: str | None = None
    tissue_specificity_text: str | None = None
    isoforms: list[IsoformRecord] = Field(default_factory=list)
    n_publications: int = 0
    top_publications: list[PublicationStub] = Field(default_factory=list)
    cross_references: list[CrossReference] = Field(default_factory=list)


class SourceRuleResult(BaseModel):
    """Per-source diagnosis of why the M1 rule fired or didn't for a given gene."""

    model_config = ConfigDict(extra="forbid")

    source: SourceName
    rule_fired: bool
    missing_features: list[str] = Field(default_factory=list)
    rule_explanation: str


class MissDiagnosis(BaseModel):
    """Return shape of ``gene_lookup(mode="miss_diagnosis")``.

    Returned only when a gene is in the controls panel but absent from the candidate
    universe. Per-source explanation of why each rule failed to fire, plus which
    "lane" (e.g. patent-handle, MHC-presentation edge case) might catch it instead.
    """

    model_config = ConfigDict(extra="forbid")

    hgnc_symbol: str
    uniprot_acc: str
    in_candidate_universe: bool
    per_source: list[SourceRuleResult]
    candidate_lanes: list[str] = Field(default_factory=list)
    summary: str


PublicationType = Literal[
    "primary_research",
    "review",
    "preprint",
    "meta_analysis",
    "db_entry",
    "structure",
    "other",
]
