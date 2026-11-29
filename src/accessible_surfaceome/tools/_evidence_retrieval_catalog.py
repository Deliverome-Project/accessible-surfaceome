"""Category retrieval catalogue for ``evidence_retrieval``.

Holds the per-category query clauses, PubTator free-text terms, full-text
hallmark regexes, section weights, and source-ordering configuration.
Re-exported by :mod:`accessible_surfaceome.tools.evidence_retrieval`.
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from dataclasses import dataclass

from ._shared.europepmc import SectionName
from ._shared.models import EvidenceCategory, PaperSection_

# Section weights map PaperSection.name → relative score. Antibody-based
# categories prioritize figure legends + methods (where the surface
# readout's identity lives); mass spec prioritizes methods + results;
# structure prioritizes results + figure legends (where the binding mode
# is described).
_DEFAULT_ANTIBODY_WEIGHTS: dict[SectionName, float] = {
    "figure_legends": 3.0,
    "methods": 2.0,
    "results": 1.5,
    "discussion": 0.5,
    "intro": 0.25,
}
_DEFAULT_MS_WEIGHTS: dict[SectionName, float] = {
    "methods": 3.0,
    "results": 2.0,
    "figure_legends": 1.0,
    "discussion": 0.5,
    "intro": 0.25,
}
_DEFAULT_BIOTIN_WEIGHTS: dict[SectionName, float] = {
    "methods": 3.0,
    "results": 2.0,
    "figure_legends": 1.5,
    "discussion": 0.5,
    "intro": 0.25,
}
_DEFAULT_STRUCT_WEIGHTS: dict[SectionName, float] = {
    "results": 3.0,
    "figure_legends": 2.0,
    "methods": 1.0,
    "discussion": 0.5,
    "intro": 0.25,
}


# Map JATS section names (PaperSection.name) → the model's PaperSection_
# enum used on EvidenceClaim / EvidenceSpan. The two enums diverge in two
# places: ``intro`` → ``introduction``, ``figure_legends`` → ``figure_legend``.
_SECTION_TO_CLAIM: dict[SectionName, PaperSection_] = {
    "intro": "introduction",
    "methods": "methods",
    "results": "results",
    "discussion": "discussion",
    "figure_legends": "figure_legend",
}


# These categories have highly specific method/structure vocabulary and a
# strong downstream full-text hallmark filter. For them, Europe PMC's
# alias-aware keyword search is usually good enough to seed the candidate
# pool, so live PubTator is a fallback rather than a default fan-out call.
_EPMC_FIRST_CATEGORIES: frozenset[EvidenceCategory] = frozenset(
    {
        "ihc",
        "surface_biotinylation",
        "mass_spec_surfaceome",
        "western_blot_paired",
        "structure_with_ecd",
    }
)


@dataclass(frozen=True)
class _CategorySpec:
    """Internal config for one EvidenceCategory.

    ``query_clauses`` are AND'd together with the gene-name disjunction
    for the Europe PMC keyword query; ``pubtator_terms`` is the
    free-text tail of the PubTator entity-anchored query (the gene is
    supplied separately as ``@GENE_<symbol>``); ``hallmark_patterns``
    are run sentence-by-sentence over fetched full text;
    ``section_weights`` decide which section's hits float to the top.

    ``accepts_paper_level_evidence`` widens the gene-proximity filter
    for high-throughput methods (``mass_spec_surfaceome``,
    ``surface_biotinylation``, ``western_blot_paired``). In those
    methodologies the methods sentence describes the *experiment*
    generically (e.g. "Cells were biotinylated with sulfo-NHS-SS-biotin")
    and the target gene appears only in a supplementary table or a
    different sentence — never as the subject of the methods sentence.
    With this flag set, the filter treats a competing-gene-only
    sentence as acceptable as long as the *target gene also appears
    somewhere in the same section*; the strict filter still drops
    sentences from sections that don't mention the target at all
    (which is the case for surfaceome papers where the target is
    truly absent from the protein list).
    """

    query_clauses: tuple[str, ...]
    pubtator_terms: str
    hallmark_patterns: tuple[re.Pattern[str], ...]
    section_weights: Mapping[SectionName, float]
    accepts_paper_level_evidence: bool = False


# Per-category retrieval config. Query clauses are joined with AND to
# narrow Europe PMC's recall to papers that are likely to have a
# load-bearing sentence on this category; hallmark patterns are run
# over the *full text* of those papers to pull the actual sentence.
_CATEGORY_SPECS: dict[EvidenceCategory, _CategorySpec] = {
    "ihc": _CategorySpec(
        query_clauses=(
            '("immunohistochemistry" OR "IHC")',
            '("surface" OR "plasma membrane" OR "membranous staining" OR "cell membrane")',
        ),
        pubtator_terms="immunohistochemistry",
        hallmark_patterns=(
            re.compile(
                r"(membranous|plasma\s*membran(?:e|ous)|cell\s*surface|surface)\s+"
                r"(staining|expression|localizat|immunoreactiv|signal|positive|labeling)",
                re.IGNORECASE,
            ),
            re.compile(r"\bIHC\b.*\b(surface|membrane|membranous)\b", re.IGNORECASE),
        ),
        section_weights=_DEFAULT_ANTIBODY_WEIGHTS,
    ),
    "if": _CategorySpec(
        query_clauses=(
            '("immunofluorescence" OR "confocal" OR "live-cell imaging" '
            'OR "IF microscopy")',
            '("non-permeabilized" OR "non permeabilized" OR "unpermeabilized" '
            'OR "live cells" OR "intact cells" OR "surface staining" '
            'OR "Na/K-ATPase" OR "Na+/K+-ATPase" OR "Na,K-ATPase" '
            'OR "E-cadherin" OR "β1-integrin" OR "beta-1 integrin" '
            'OR "pan-cadherin" OR "ZO-1" OR "GM1" '
            'OR "membrane colocalization" OR "plasma membrane marker" '
            # Host-agnostic heterologous-expression terms so OE-precedent IF
            # (membrane localization of an over-expressed construct, permeabilized
            # or not) is retrieved — mirrors the flow_cytometry OE additions.
            'OR "transfected" OR "ectopic expression" OR "heterologous expression" '
            'OR "overexpressing" OR "stably expressing")',
        ),
        pubtator_terms="immunofluorescence",
        hallmark_patterns=(
            # Non-permeabilized IF — surface epitopes only.
            re.compile(
                r"(non[-\s]?permeabili[sz]ed|unpermeabili[sz]ed|intact|live)\s+(cells|t\s*cells|"
                r"lymphocytes|leukocytes|tumou?r\s*cells)",
                re.IGNORECASE,
            ),
            re.compile(
                r"surface\s+(staining|expression|labeling|fluorescen|signal)",
                re.IGNORECASE,
            ),
            # Permeabilized confocal IF with PM-marker colocalization.
            re.compile(
                r"(colocali[sz]|co[-\s]?localizat|merge[ds]?\s+with|co[-\s]?staining\s+with)"
                r"[^.]{0,150}?(Na\+?[/,]?K\+?[-\s]?ATPase|"
                r"E[-\s]?cadherin|β1[-\s]?integrin|beta[-\s]?1[-\s]?integrin|"
                r"pan[-\s]?cadherin|ZO[-\s]?1|GM1\s+ganglioside|"
                r"plasma\s+membrane\s+marker|cell[-\s]?surface\s+marker)",
                re.IGNORECASE,
            ),
            re.compile(
                r"(Na\+?[/,]?K\+?[-\s]?ATPase|E[-\s]?cadherin|β1[-\s]?integrin|"
                r"beta[-\s]?1[-\s]?integrin|pan[-\s]?cadherin|ZO[-\s]?1)"
                r"[^.]{0,150}?(colocali[sz]|co[-\s]?localizat|merge[ds]?|co[-\s]?staining)",
                re.IGNORECASE,
            ),
        ),
        section_weights=_DEFAULT_ANTIBODY_WEIGHTS,
    ),
    "flow_cytometry": _CategorySpec(
        query_clauses=(
            '("flow cytometry" OR "FACS")',
            # Includes host-agnostic heterologous-expression terms so the
            # overexpression-precedent readout (surface trafficking when
            # over-expressed) is retrieved in ANY host, not just HEK293. No
            # "wild-type" gate — real WT-transfectant papers rarely use it.
            '("surface" OR "non-permeabilized" OR "live cells" OR "intact cells" '
            'OR "transfected" OR "ectopic expression" OR "heterologous expression" '
            'OR "overexpressing" OR "stably expressing")',
        ),
        pubtator_terms="flow cytometry",
        hallmark_patterns=(
            re.compile(
                r"(flow\s*cytometr|FACS)[^.]{0,200}?\b(surface|non[-\s]?permeabili[sz]ed|"
                r"intact|live|extracellular)\b",
                re.IGNORECASE,
            ),
            re.compile(
                r"\b(surface|extracellular)\b[^.]{0,80}?(flow\s*cytometr|FACS)",
                re.IGNORECASE,
            ),
        ),
        section_weights=_DEFAULT_ANTIBODY_WEIGHTS,
    ),
    "surface_biotinylation": _CategorySpec(
        query_clauses=(
            '("surface biotinylation" OR "cell surface biotinylation" '
            'OR "biotin labeling" OR "biotinyl" OR "sulfo-NHS-biotin")',
            # Host-agnostic heterologous-expression terms — surface biotinylation
            # is routinely run on transfected / overexpressing cells, so include
            # the OE-precedent readout. Mirrors the if + flow_cytometry OE terms.
            '("plasma membrane" OR "cell surface" OR "streptavidin" '
            'OR "transfected" OR "ectopic expression" OR "heterologous expression" '
            'OR "overexpressing" OR "stably expressing")',
        ),
        pubtator_terms="surface biotinylation",
        hallmark_patterns=(
            re.compile(
                r"(sulfo[-\s]?NHS[-\s]?biotin|sulfo[-\s]?NHS[-\s]?SS[-\s]?biotin|"
                r"surface\s*biotinylat|cell\s*surface\s*biotinylat|biotin\s*label)",
                re.IGNORECASE,
            ),
            re.compile(
                r"streptavidin\s+(pull[-\s]?down|enrichment|capture|bead)",
                re.IGNORECASE,
            ),
        ),
        section_weights=_DEFAULT_BIOTIN_WEIGHTS,
        accepts_paper_level_evidence=True,
    ),
    "mass_spec_surfaceome": _CategorySpec(
        query_clauses=(
            '("surfaceome" OR "surface proteome" OR "cell surface proteomics" '
            'OR "cell-surface capture")',
            '("LC-MS/MS" OR "LC-MS" OR "mass spectrometry" OR "proteomic" OR "proteomics")',
        ),
        pubtator_terms="surfaceome mass spectrometry",
        hallmark_patterns=(
            re.compile(
                r"(LC[-\s]?MS/?MS?|mass\s*spectrometr|cell[-\s]?surface\s*capture|CSC|"
                r"surfaceome|surface\s*proteom)",
                re.IGNORECASE,
            ),
            re.compile(
                r"(periodate|sialic[-\s]?acid|hydrazide|biocytin\s*hydrazide).*?"
                r"(biotin|enrichment|capture|labeling)",
                re.IGNORECASE,
            ),
        ),
        section_weights=_DEFAULT_MS_WEIGHTS,
        accepts_paper_level_evidence=True,
    ),
    # Ectodomain shedding + soluble-form-in-circulation. Feeds the
    # shed_form / secreted_form accessibility risks, which need a verbatim
    # sentence (substring check passes by construction). The second query
    # clause carries the serum/plasma/circulating "decoy" signal that the
    # old catch-all ``other`` shedding terms lacked.
    "shedding": _CategorySpec(
        query_clauses=(
            '("ectodomain shedding" OR "ectodomain release" OR "shedding" '
            'OR "proteolytic cleavage" OR "regulated intramembrane proteolysis")',
            '("ADAM17" OR "ADAM10" OR "BACE1" OR "γ-secretase" OR "gamma-secretase" '
            'OR "MMP" OR "sheddase" OR "soluble form" OR "soluble ectodomain" '
            'OR "shed form" OR "serum level" OR "plasma level" OR "circulating")',
        ),
        pubtator_terms="ectodomain shedding soluble",
        hallmark_patterns=(
            # Sheddase / proteolytic ectodomain release of the target.
            re.compile(
                r"(ectodomain\s+shedding|ectodomain\s+release|shedding\s+of|sheddase|"
                r"ADAM[-\s]?17|ADAM[-\s]?10|BACE[-\s]?1|MMP[-\s]?\d+|"
                r"γ[-\s]?secretase|gamma[-\s]?secretase|regulated\s+intramembrane)",
                re.IGNORECASE,
            ),
            # Soluble / shed form measured in circulation — the secreted-decoy signal.
            re.compile(
                r"(soluble|shed|cleaved)\s+(form|ectodomain|fragment|protein)"
                r"[^.]{0,200}?(serum|plasma|circulat|supernatant|detect|measur|elevat)",
                re.IGNORECASE,
            ),
        ),
        section_weights=_DEFAULT_ANTIBODY_WEIGHTS,
    ),
    # Assay-less, context-tagged surface-expression. The method categories
    # require a method term in their query, so a bare location-tagged
    # statement ("X is expressed on the surface of activated T cells",
    # "surface levels of X are elevated in hepatocytes") never matches them.
    # surface_expression fills that gap, but "surface" alone is far too
    # noisy — so the query AND's a surface/membrane clause WITH an
    # expression/level/positive clause, and every hallmark pattern requires a
    # surface/membrane token PAIRED with a context cue (a tissue / cell-type
    # word, an expression-level word, or an explicit "expressed on the cell
    # surface of …" phrase). It never fires on bare "surface".
    "surface_expression": _CategorySpec(
        query_clauses=(
            '("cell surface" OR "cell-surface" OR "plasma membrane" '
            'OR "surface expression" OR "surface-expressed" '
            'OR "membranous" OR "membrane localization")',
            '("expressed" OR "expression" OR "express" OR "levels" '
            'OR "positive" OR "detected" OR "present on")',
        ),
        pubtator_terms="cell surface expression",
        hallmark_patterns=(
            # "expressed / present / localized on/at the (cell) surface of <X>"
            # — explicit surface-localization-of phrase with a trailing context.
            re.compile(
                r"(express|present|localiz|detect|display|found|abundant)\w*"
                r"\s+(?:on|at|to)\s+(?:the\s+)?"
                r"(cell[-\s]?surface|plasma\s*membrane|surface)"
                r"(?:\s+of\b|\s+in\b)",
                re.IGNORECASE,
            ),
            # "surface-expressed in <X>" / "surface-expressed on <X>".
            re.compile(
                r"surface[-\s]?expressed\s+(?:on|in|by|of)\b",
                re.IGNORECASE,
            ),
            # "surface / membrane levels / expression … <expression-level word>"
            # — surface token glued to an expression-level readout.
            re.compile(
                r"(cell[-\s]?surface|plasma\s*membrane|membranous)\s+"
                r"(express|level|abundance|density|positiv|stain|present)\w*",
                re.IGNORECASE,
            ),
            # "surface / membrane …" within ~80 chars of an expression-level
            # cue (elevated / upregulated / high / increased / reduced …) —
            # captures "surface levels of X are elevated in hepatocytes".
            re.compile(
                r"(cell[-\s]?surface|plasma\s*membrane|surface\s+level)"
                r"[^.]{0,80}?(elevat|upregulat|up[-\s]?regulat|increas|"
                r"reduc|downregulat|down[-\s]?regulat|high(?:ly|er)?|enrich|abundan)",
                re.IGNORECASE,
            ),
        ),
        section_weights=_DEFAULT_ANTIBODY_WEIGHTS,
    ),
    # Dedicated over-expression-precedent search: does the protein reach the
    # cell surface AT ALL when over-expressed / ectopically / heterologously
    # expressed? A surface-CAPABILITY signal, host-agnostic, independent of
    # the detection method. Query AND's an OE/ectopic/heterologous clause WITH
    # a surface/membrane-localization clause; every hallmark fires only when
    # an OE term sits within ~200 chars of a surface/membrane-localization
    # phrase ("ectopically expressed X localizes to the plasma membrane of
    # HEK293", "surface expression of transfected X"). No "wild-type" gate.
    "overexpression": _CategorySpec(
        query_clauses=(
            '("transfected" OR "ectopic expression" OR "ectopically expressed" '
            'OR "heterologous expression" OR "heterologously expressed" '
            'OR "overexpressing" OR "overexpressed" OR "stably expressing")',
            '("cell surface" OR "plasma membrane" OR "surface expression" '
            'OR "membrane localization" OR "surface localization" '
            'OR "cell-surface")',
        ),
        pubtator_terms="ectopic expression cell surface",
        hallmark_patterns=(
            # OE term → (within ~200 chars) surface/membrane-localization phrase.
            re.compile(
                r"(transfect|ectopic\w*|heterolog\w*|over[-\s]?express\w*|"
                r"stably\s+express\w*)"
                r"[^.]{0,200}?(cell[-\s]?surface|plasma\s*membrane|"
                r"surface\s+(?:express|localiz)|membrane\s+localiz)",
                re.IGNORECASE,
            ),
            # surface/membrane-localization phrase → (within ~200 chars) OE term.
            re.compile(
                r"(cell[-\s]?surface|plasma\s*membrane|"
                r"surface\s+(?:express|localiz)|membrane\s+localiz)"
                r"[^.]{0,200}?(transfect|ectopic\w*|heterolog\w*|"
                r"over[-\s]?express\w*|stably\s+express\w*)",
                re.IGNORECASE,
            ),
        ),
        section_weights=_DEFAULT_ANTIBODY_WEIGHTS,
    ),
    "western_blot_paired": _CategorySpec(
        query_clauses=(
            '("western blot" OR "immunoblot")',
            '("surface biotinylation" OR "cell surface biotinylation" '
            'OR "streptavidin pull" OR "streptavidin enrichment" '
            'OR "plasma membrane fraction" OR "cell surface fraction" '
            'OR "membrane preparation")',
        ),
        pubtator_terms="surface biotinylation western blot",
        hallmark_patterns=(
            re.compile(
                r"(western\s*blot|immunoblot)[^.]{0,200}?(surface|"
                r"plasma\s*membrane\s*fraction|biotinylat|streptavidin)",
                re.IGNORECASE,
            ),
            re.compile(
                r"(streptavidin|biotinylat|membrane\s*fraction|"
                r"surface\s*biotinylat)[^.]{0,200}?(immunoblot|western)",
                re.IGNORECASE,
            ),
        ),
        section_weights=_DEFAULT_BIOTIN_WEIGHTS,
        accepts_paper_level_evidence=True,
    ),
    "structure_with_ecd": _CategorySpec(
        query_clauses=(
            '("crystal structure" OR "cryo-EM" OR "cryo electron microscopy" '
            'OR "X-ray structure")',
            '("ectodomain" OR "extracellular domain" OR "ECD" OR "extracellular region")',
        ),
        pubtator_terms="crystal structure ectodomain",
        hallmark_patterns=(
            re.compile(
                r"(crystal\s*structure|cryo[-\s]?EM|cryo[-\s]?electron)[^.]{0,200}?"
                r"(ectodomain|extracellular\s*(domain|region)|ECD)",
                re.IGNORECASE,
            ),
            re.compile(
                r"(ectodomain|extracellular\s*(domain|region)|ECD)[^.]{0,200}?"
                r"(crystal\s*structure|cryo[-\s]?EM|resolution|\bÅ\b|angstrom)",
                re.IGNORECASE,
            ),
        ),
        section_weights=_DEFAULT_STRUCT_WEIGHTS,
    ),
    # Catch-all bucket for surface evidence that doesn't fit the
    # methodology-specific categories above:
    #   • Pharmacology — radioligand binding, BRET, β-arrestin recruitment,
    #     agonist potency curves (the dominant evidence type for tm=7 GPCRs).
    #   • Proximity labeling — APEX2 / TurboID / BioID anchored at a
    #     known surface marker, identifying neighbors.
    #   • Functional surface assays — internalization / endocytosis
    #     kinetics, live-cell tomography of the surface pool.
    "other": _CategorySpec(
        query_clauses=(
            '("cell surface" OR "plasma membrane" OR "surface expression" '
            'OR "cell-surface" OR "membrane localization")',
            '("radioligand" OR "BRET" OR "β-arrestin" OR "beta-arrestin" '
            'OR "agonist potency" OR "EC50" OR "IC50" '
            'OR "proximity labeling" OR "proximity biotinylation" '
            'OR "APEX2" OR "TurboID" OR "BioID" '
            'OR "internalization" OR "endocytosis rate")',
        ),
        pubtator_terms="cell surface ligand binding",
        hallmark_patterns=(
            # Pharmacology / ligand binding — implies surface accessibility.
            re.compile(
                r"(radioligand|BRET|β[-\s]?arrestin|beta[-\s]?arrestin|"
                r"agonist|antagonist|cAMP|EC50|IC50|\bKi\b|\bKd\b)"
                r"[^.]{0,200}?(binding|recruitment|potency|engagement|"
                r"surface|extracellular)",
                re.IGNORECASE,
            ),
            # Proximity labeling near the PM / extracellular face.
            re.compile(
                r"(APEX2?|TurboID|BioID|proximity\s+labeling|"
                r"proximity\s+biotinylation)[^.]{0,200}?"
                r"(surface|membrane|extracellular|plasma\s+membrane)",
                re.IGNORECASE,
            ),
            # Internalization implies the protein was at the surface first.
            re.compile(
                r"(internalization|endocytosis|recycling)\s+"
                r"(rate|kinetics|assay|half[-\s]?life)",
                re.IGNORECASE,
            ),
        ),
        section_weights=_DEFAULT_ANTIBODY_WEIGHTS,
        accepts_paper_level_evidence=True,
    ),
}
