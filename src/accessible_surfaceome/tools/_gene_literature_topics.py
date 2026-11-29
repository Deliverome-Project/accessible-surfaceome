"""Topic-anchor term catalogue and tagger for ``gene_literature``.

Re-exported by :mod:`accessible_surfaceome.tools.gene_literature`.
"""

from __future__ import annotations

from ._shared.models import TopicAnchor

# Topic-anchor expansions. Used both for Europe PMC search-query construction
# and for post-fetch topic-tag detection. Keep these short and high-precision
# — the agent uses tag matches to prioritize papers, so false positives are
# worse than misses.
_TOPIC_TERMS: dict[TopicAnchor, list[str]] = {
    "surface_expression": [
        "cell surface",
        "cell-surface",
        "plasma membrane",
        "surface expression",
        "surface marker",
    ],
    "topology": [
        "transmembrane",
        "membrane topology",
        "GPI anchor",
        "GPI-anchor",
        "signal peptide",
    ],
    "ihc": [
        "immunohistochemistry",
        "IHC",
    ],
    "flow_cytometry": [
        "flow cytometry",
        "FACS",
    ],
    "surface_biotinylation": [
        "surface biotinylation",
        "cell surface biotinylation",
        "cell-surface biotinylation",
    ],
    "mass_spec_surfaceome": [
        "surfaceome",
        "surface proteome",
        "surface proteomics",
        "cell-surface proteomics",
    ],
    "structure": [
        "crystal structure",
        "cryo-EM",
        "cryo-electron",
        "cryoEM",
    ],
    "ptm": [
        "glycosylation",
        "phosphorylation",
        "lipidation",
        "palmitoylation",
    ],
    "shedding": [
        "shedding",
        "ectodomain",
        "soluble form",
        # Soluble/shed TARGET measured in circulation — the signal that
        # distinguishes a real decoy from a merely-annotated soluble isoform.
        "soluble ectodomain",
        "circulating",
        "serum level",
        "plasma level",
    ],
    "normal_tissue_expression": [
        # Six high-consequence tox organs, anchored on SURFACE expression —
        # NOT a tissue-distribution / microarray (RNA-atlas) survey. Surface
        # proof comes from the always-on protein method categories; this anchor
        # supplies the organ-coverage literature for on-target/off-tumor tox.
        "surface expression",
        "liver",
        "lung",
        "kidney",
        "intestine",
        "heart",
        "brain",
        # Expanded vocab for thicker surface-expression recall.
        # Includes per-cell-type / lineage descriptors and primary-
        # tissue / organoid surface readouts. Deliberately EXCLUDES
        # RNA-flavored sources (scRNA-seq, snRNA-seq, spatial
        # transcriptomics, transcriptomic profile, microarray, tissue
        # distribution) so the
        # test_tox_anchor_terms_are_organ_literature_not_rna guard
        # rail stays enforceable. Also DOES NOT name specific atlas
        # brands — surface-expression evidence is judged on the
        # measurement type (IHC / flow / surface-MS / etc.) carried
        # by the protein-method categories, not on which atlas /
        # consortium published it.
        "expressed in",
        "expression in",
        "expression pattern",
        "cell type",
        "cell-type specific",
        "cell-type-specific",
        "lineage-restricted",
        "lineage specific",
        "primary tissue",
        "organoid",
    ],
    "surface_reachability": [
        # Physical access barriers — a protein can be surface-present yet
        # unreachable by a systemically dosed binder.
        "blood-brain barrier",
        "tumor penetration",
        "luminal",
        "abluminal",
        # Binder-access vocabulary (qualified — bare "accessibility" would
        # pull chromatin-accessibility / ATAC-seq noise).
        "surface accessibility",
        "antibody accessibility",
        "epitope accessibility",
    ],
    "partner_dependency": [
        # Does a partner have to be present for the target to reach the
        # surface? Feeds co_receptor_requirements.
        "obligate heterodimer",
        "co-receptor",
        "coreceptor",
        "escort protein",
        "chaperone-assisted",
        "trafficking partner",
        "accessory subunit",
        "auxiliary subunit",
        "required for surface expression",
    ],
    "membrane_subdomain": [
        # Where in the plasma membrane — a binder may not reach a restricted
        # subdomain. Feeds restricted_subdomain + anatomical accessibility.
        "lipid raft",
        "membrane microdomain",
        "tight junction",
        "apical membrane",
        "basolateral",
        "lateral membrane",
        "primary cilium",
        "ciliary membrane",
        "polarized epithelial",
        "immunological synapse",
        # Expanded anatomical-surface vocabulary so the anatomical_
        # accessibility builder has broader recall on polarity /
        # subdomain papers (the previous list missed brush border,
        # luminal endothelium, podocyte / synaptic / junctional
        # microdomains).
        "brush border",
        "microvilli",
        "luminal membrane",
        "luminal surface",
        "abluminal surface",
        "vessel lumen",
        "blood-facing",
        "endothelial lumen",
        "podocyte",
        "foot process",
        "intercalated disc",
        "axon initial segment",
        "presynaptic membrane",
        "postsynaptic membrane",
        "synaptic cleft",
        "synaptic membrane",
        "focal adhesion",
        "adherens junction",
        "desmosome",
        "caveolae",
        "epithelial polarity",
        "epithelial cell polarization",
    ],
    "epitope_masking": [
        # Evidence the extracellular epitope is occluded, spanning the three
        # mechanism axes the epitope_masking risk records. Feeds
        # epitope_masking.mechanism (homo / hetero / other).
        "epitope masking",
        "steric occlusion",
        # HOMO — the target's own homodimer / homo-oligomer interface
        "homodimer",
        "homodimerization",
        "oligomerization",
        "self-association",
        # HETERO — a partner protein in a complex covers the epitope
        "heterodimer",
        # OTHER — glycan shield / conformational occlusion
        "glycan shield",
        "conformational masking",
    ],
    "cell_state_modulation": [
        # State-conditional surface biology — the load-bearing A2 axis
        # for genes whose surface accessibility is state-modulated.
        # Feeds both shapes of accessibility_modulation row (contrast
        # pairs AND single-context state observations). Catches papers
        # describing the protein in activation / stress / disease /
        # senescence / EMT / differentiation states.
        # Activation states (immune, signaling)
        "activated",
        "stimulated",
        "TCR stimulation",
        "interferon-stimulated",
        "IFN-gamma",
        "cytokine-induced",
        "TLR-induced",
        # Stress states
        "ER stress",
        "oxidative stress",
        "heat shock",
        "hypoxia",
        "hypoxic",
        "nutrient starvation",
        "unfolded protein response",
        "UPR",
        "stress response",
        # Disease / tumor microenvironment
        "tumor microenvironment",
        "tumor cell",
        "cancer cell",
        "metastatic",
        "EMT",
        "epithelial-mesenchymal transition",
        "epithelial mesenchymal transition",
        # Senescence / differentiation / lineage
        "senescent",
        "senescence",
        "differentiation",
        "differentiated",
        "stem cell",
        "exhausted",
        "memory T cell",
        "M1 macrophage",
        "M2 macrophage",
        "polarization",
        # Death pathways that expose / release the protein
        "ferroptosis",
        "ferroptotic",
        "apoptosis",
        "apoptotic",
        "pyroptosis",
        "autophagy",
        "autophagolysosomal exocytosis",
        # Drug-tolerant / persister states
        "drug-tolerant persister",
        "persister cell",
        "TKI-tolerant",
        "treatment-resistant",
    ],
}


def _detect_topic_tags(*texts: str) -> list[TopicAnchor]:
    """Return the topic anchors whose terms appear in title+abstract.

    Case-insensitive substring match. Order follows ``_TOPIC_TERMS``
    insertion order so the agent gets a stable ordering it can rely on.
    """
    haystack = " ".join(t for t in texts if t).lower()
    if not haystack:
        return []
    matched: list[TopicAnchor] = []
    for anchor, terms in _TOPIC_TERMS.items():
        for term in terms:
            if term.lower() in haystack:
                matched.append(anchor)
                break
    return matched
