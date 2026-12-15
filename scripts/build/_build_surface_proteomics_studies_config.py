"""Configuration constants, curated cell groups, and core helpers for ``build_surface_proteomics_studies.py``."""

from __future__ import annotations

from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[2]
OUT_DIR = REPO_ROOT / "viewer" / "public" / "data" / "surface-proteomics"
HGNC_TSV = REPO_ROOT / "data" / "external" / "hgnc" / "hgnc_complete_set.tsv"

SNAPSHOT = "2026-12-15-abundance-v17"
# Non-baseline states of the sweep's inputs (senescent, infected, knockout, treated cells),
# one shown-not-counted arm each; built by the analysis repo's perturbed_arms.py from SNAPSHOT.
PERTURBED_SNAPSHOT = "2026-12-15-perturbed-v15"
PROCESSED_PREFIX = "sprint3/s3e8-cross-method-surfaceome"
ANALYSIS_DIR = "analysis/sprint3/s3e8-cross-method-surfaceome"
METHOD_AUDIT_PATH = f"{ANALYSIS_DIR}/method_audit.json"
SOURCES_PATH = f"{ANALYSIS_DIR}/sources.json"
RAW_DATA_PATH = f"{ANALYSIS_DIR}/raw_data_locations.tsv"
# The shared study workbook (one tab per study arm, named by its id cut to
# Excel's 31-character limit). Its durable copy is on S3; the viewer links
# the Drive copy of the same file, which outside readers can open.
STUDY_LIST_KEY = (
    f"{PROCESSED_PREFIX}/study-list/Deliverome_surface_proteomics_studies.xlsx"
)
STUDY_LIST = {
    "name": "Deliverome_surface_proteomics_studies.xlsx",
    "url": "https://drive.google.com/file/d/1ZZwZHYQo8P9dipYKZIMztVNOf2yA3utI/view",
}
# Raw-data audit flags, as the viewer words them.
RAW_FLAGS = (
    "raw_public",
    "raw_private_or_embargoed",
    "processed_only",
    "accession_invalid",
    "raw_not_deposited",
)
API_BASE = "https://api.deliverome.org/surfaceome"

# Must match ``shardOf`` in viewer/lib/surface-proteomics.ts.
N_SHARDS = 32

# Review roles as the analysis names them → the viewer's status buckets.
STATUS_BY_ROLE = {
    "core": "core",
    "provisional": "provisional",
    "hold": "held",
    "below_adjusted_screen": "below_screen",
    "complementary": "comparator",
    # sweep-v15: a table already restricted to annotated or predicted surface
    # proteins is shown but never counted (it cannot add a candidate).
    "annotation_selected": "annotation_selected",
    # A non-baseline state of another arm's samples (perturbed_arms.py): shown, never counted.
    "perturbed_state": "perturbed",
    # sources.json's role for an arm the registry admits as a primary input.
    "primary": "core",
}

# Curated cell-type group for every published arm (the viewer's cell-type filter).
# The build fails if an arm is missing, so a new arm must be classified here.
CELL_GROUPS: dict[str, tuple[str, ...]] = {
    "blood_cancer": (
        "zhou-molm13-2026",
        "zhou-mv411-2026",
        "zhou-rs411-2026",
        "george-aml-2026",
        "sanchez-jurkat-2026",
        "floyd-jurkat-wgahrp-2026",
        "sugden-jurkat-silica-2017",
        "sugden-jurkat-silica-2017--vpu-induced",
        "ho-k562-csc-2026",
        "ho-k562-conaey-2026",
        "ho-k562-wgaey-2026",
        "ho-k562-choley-2026",
        "ho-k562-nbaey-2026",
        "ho-k562-cscey-2026",
        "ho-k562-snhs-2026",
        "ho-k562-wgahrp-2026",
        "sucam-2026",
        "xu-thp1-surface-2026",
        "cyssurf-yan",
        "cd38-myeloma-2024",
        "lasa-2024",
        "ferguson-2022",
        "optimized-csc-aml-2022",
        "anderson-2022",
        "nix-ball-2021",
        "myeloma-csc-2020",
        "leung-2019",
        "schmidt-aml-2018",
        "perna-2017",
        "haverland-2017",
        "kasap-myeloma-csc-2025",
        "thorup-kms12-nge-2025",
        "thorup-kms12-wgahrp-2025",
        "werner-jmml-cd34-2025",
        "marhelava-ball-pdx-2025",
        "xu-thp1-trafficking-2024",
        "yin-u937-pm-itraq-2024",
        "mandal-nomo1-csc-2023",
        "sheikh-hap1-seel-2022",
        "lango-hl60-2022",
        "heider-mm1s-2021",
        "lu-molm14-2021",
        "zurli-bcell-pmp-2020",
        "lango-hl60-proteolysis-2020",
        "lango-hl60-trypsin-2020",
        "lango-hl60-chymotrypsin-2020",
        "vit-lymphoma-hptc-2019",
        "lango-leukemia-2017",
        "glisovic-molm14-pm-2017",
        "glisovic-molm14-biotin-2017",
        "ersing-p3hr1-pmp-2017",
        "matheson-cemt4-pmp-2015",
        "bonardi-aml-pm-2013",
        "choksawangkarn-rpmi8226-pellicle-2013",
        "wang-aml-surface-2015",
        "weekes-thp1-ul138-2013",
        "ramya-bjab-gal-2013",
        "ramya-bjab-pal-2013",
        "nayak-k562-memper-glyco-2021",
        "yanagida-hl60-raft-2007",
    ),
    "solid_cancer": (
        # sweep-v22: 21 breast cancer cell lines (luminal, basal, claudin-low; Timpe lab).
        "yen-breast-cancer-2017",
        # sweep-v19: ES2, Kuramochi, OVCAR8 and PEO4 high-grade serous ovarian cancer lines.
        "govindarajan-hgsc-csc-2026",
        # sweep-v19: malignant rhabdoid tumor and matched normal kidney organoids (one pooled list).
        "buhl-mrt-organoid-2026",
        # sweep-v16: BxPC-3, PANC-1 and CFPAC-1 xenograft tumors.
        "zimmerman-pdac-xenograft-2025",
        "salmela-cscc-2026",
        "porter-gbm-2026",
        "glyco-pdx-csc-2026",
        "slezak-hct116apex-2026",
        "stehn-mpnst-2026",
        "cattaneo-crc-2026",
        "mooney-os-2026",
        "chen-pc3-2026",
        "laurent-gsc-2026",
        "kuffa-crcpolar-peptide-2026",
        "kuffa-crcpolar-protein-2026",
        "sucam-jhh4-carboxyl-2026",
        "sucam-jhh4-glyco-2026",
        "sucam-jhh4-multiplex-2026",
        "friedlova-cervix-2025",
        "martins-crc3d-2025",
        "furan-biotin",
        "khan-chordoma-2024",
        "mooney-ewing-2024",
        "gasf-wang-2024",
        "hypoxic-gbm-2024",
        "hamilton-nb-2024",
        "reeves-2024",
        "calligaris-chs-2023",
        "pandey-dipg-2023",
        "rms-2023",
        "vilen-apex-2022",
        "vilen-sia-2022",
        "sbiosite-2023",
        "fielding-a549-pmp-2022",
        "thorup-a549-nge-2025",
        "thorup-a549-wgahrp-2025",
        "capdeville-daoy-2022",
        "gangras-shsy5y-2022",
        "lazar-skbr3shaving-2022",
        "lazar-skbr3amine-2022",
        "lazar-skbr3glyco-2022",
        "orfanou-breast-2021",
        "li-npc-2021",
        "kong-lung-2020",
        "xiao-mcf7-2017",
        "posthumadeboer-os-2013",
        "zhang-os-2010",
        "srivastava-tnbc-cm-2026",
        "srivastava-tnbc-csp-2026",
        "cohenyaron-hela-2026",
        "flores-um-2026",
        "deoca-tnbc-membrane-2026",
        "choi-u2os-memper-2026",
        "liu-ovcar8-hydrazide-2025",
        "shep21n-membrane-nmti-2025",
        "herhaus-8988t-2024",
        "tuomivaara-u2os-slapshot-2024",
        "tuomivaara-u2os-csc-2024",
        "tremblay-dcsc-2023",
        "jiang-hela-mol-fusion-2023",
        "zhao-peptidisc-2023",
        "yumoto-pc3-2023",
        "wang-prostate-primary-2023",
        "vit-ppgl-hptc-2023",
        "shi-rd-ev71-2023",
        "jayabal-retinoblastoma-2023",
        "nishino-hela-egf-2022",
        "rose-gbm-2021",
        "li-hela-pecsl-2021",
        "sun-mcf7-xlink-gao-2021",
        "kaczmarczyk-h23-2021",
        "mahameed-hepg2-2020",
        "gu-tumorlines-2018",
        "furniss-hela-pmp-2018",
        "murphy-mdamb468-pmp-2018",
        "tharkeshwar-hela-pm-2017",
        "chhuon-hela-raft-2016",
        "kopecka-ht29-csc-2015",
        "chen-breast-sialo-2015",
        "kitata-nsclc-membrane-2015",
        "autelitano-gbm-sialo-2014",
        "muraoka-breast-membrane-2013",
        "adam-lncap-drm-2008",
        "faca-ovarian-2008",
        "gao-gastric-pm-2015",
        "karhemo-mda435-2012",
        "lethlarsen-mda-pm-2009",
        "li-hela-biotin-2019",
        "anitei-hela-ier3ip1-2024",
        "li-hepg2-pecsl-insulin-2023",
        "liu-hela-pda-2018",
        "ozlu-hela-mitosis-2015",
        "yang-pc3-sialo-2011",
        "zhang-luad-pm-2012",
        "ghosh-gbm-2017",
        "kani-a431-gefitinib-2012",
        "qattan-mcf7-sucrose-2010",
        "sun-hela-seel-2016",
        "sun-hela-seel-chase-2016",
        "yan-hnscc-spheres-2013",
        "barua-hct116-2020",
        "pshezhetsky-caco2-pm-2007",
        "xiao-hepg2-galnaz-2016",
        "xiao-hepg2-glcnaz-2016",
        "xiao-hepg2-mannaz-2016",
        "tobys-hela-ap2-2021",
        "zhao-lung-bdap-2004",
        "garcia-shsy5y-2009",
        "kang-mda453-csc-2013",
        "mi-hcc-csc-2012",
        "yokoyama-endometrial-2013",
        "park-glioma-gsi-2018",
        "rahbar-mcf7mxr-pellicle-2005",
    ),
    "immune": (
        "zhou-pbmc-2026",
        "laccid-2025",
        "everberg-pbmc-atps-2006",
        "udeshi-2024",
        "veneer-2024",
        "byrnes-2022",
        "soday-2021",
        "ravenhill-2020",
        "kalxdorf-2017",
        "p4936-membrane-nmti-2025",
        "oates-macrophage-2023",
        "potts-pbmc-pmp-2023",
        "hammoud-mdm-raft-2022",
        "beguin-mdm-2019",
        "wang-bcell-pmp-2019",
        "graessel-cd4t-pal-2015",
        "rorvig-neutrophil-2013",
    ),
    "neural": (
        "nash-i3neuron-2026",
        "holmes-2025",
        "breyer-2025",
        "nicholson-gm2-2025",
        "lorenz-muller-2021",
        "tyleckova-npc-2016",
        "english-brain-2012",
        "higginbotham-adbrain-2019",
    ),
    "stem_stromal": (
        "wojdyla-2020",
        # sweep-v19: ovarian cancer-associated fibroblasts.
        "govindarajan-caf-csc-2026",
        "matta-2019",
        "hepatic-endoderm-2017",
        "niehage-dpsc-2016",
        "holley-msc-2015",
        "boheler-2014",
        "msc-hoflack-2011",
        "temme-asc-2017",
        "gomesalves-hcsc-2015",
        "petrareanu-heparg-2013",
        "akpinar-msc-pm-2021",
        "weldemariam-hesc-membrane-2018",
        "dormeyer-hesc-hecc-pm-2008",
        "mcquade-hesc-membrane-2009",
    ),
    "other_normal": (
        # sweep-v27: human iCE-BEC and hCMEC/D3 brain endothelial cell sulfo-NHS-SS-biotin (Wu et al. 2026 preprint, GO-filtered).
        "wu-icebec-2026",
        "wu-hcmecd3-2026",
        # sweep-v22: 5 non-malignant breast samples (primary HMEC_1-3, MCF10A, MCF12A; Timpe lab).
        "yen-breast-normal-2017",
        # sweep-v19: immortalized fallopian tube epithelium (FT194, FT237).
        "govindarajan-fte-csc-2026",
        "mesidor-cf-s1-2026",
        "mesidor-cf-s2-2026",
        "mesidor-cf-s3-2026",
        "mesidor-cf-s4-2026",
        "mesidor-cf-s5-2026",
        "dusailly-ec-2026",
        "rethore-huvec-2026",
        "mazzone-rpe1-2026",
        "taggi-bbb-2025",
        "thorup-nge",
        "thorup-wgahrp",
        "thorup-endo-nge-2025",
        "hunter-hfff-pmp-2024",
        "deng-2024",
        "cellsurfer-2023",
        "depierreux-hfff-pmp-2022",
        "kirkemo-2022",
        "myc-wells-2021",
        "ito-bbb-2020",
        "soh-hacat-pmp-2020",
        "soh-hacat-silac-pmp-2020",
        "leung-2020",
        "giovani-pdl-2019",
        "mallanna-2016",
        "jung-colonorg-2015",
        "bruno-mcf10a-yipf5-2026",
        "alvarez-bmec-2025",
        "mori-liver-pm-2022",
        "ehlers-ampd2-2021",
        "beguin-boec-2020",
        "beguin-boec-inflam-2019",
        "ravenhill-rbc-pmp-2019",
        "jpst000531-bbb-pm-2019",
        "egan-rbc-pmp-2018",
        "fielding-hfff-us12-2017",
        "kim-wi38-mempn-2017",
        "kim-wi38-surface-2017",
        "szklanna-platelet-drm-2016",
        "hoare-imr90-pmp-2016",
        "ye-mcf10a-membrane-2016",
        "ye-mcf10a-csc-2016",
        "ross-arpe19-2015",
        "chen-hek293t-sialo-2015",
        "sharma-fetal-cm-2015",
        "vildhede-liver-2015",
        "weekes-hfff-qtv-2014",
        "vanderpost-colon-2014",
        "wang-placenta-2013",
        "blonder-epidermis-pm-2004",
        "smeekens-hek293t-galnaz-2015",
        "ponnusamy-fnrbc-membrane-2012",
        "ito-huvec-hdlec-2025",
        "vaish-hek293tshaving-2024",
        "olivieri-rbc-drm-2021",
        "he-liver-pm-2007",
        "zhang-placenta-stb-2010",
        "zhao-pm-affinity-2003",
    ),
    "multi": (
        "cspa-2015",
        "autocsc-2019",
        "harant-sma-srm-2023",
        "ducret-liver-csc-2015",
        "suttapitugsakul-8lines-2019",
    ),
}

# Arms whose banked source table has one column per cell line; the gene page
# shows which lines detected a protein. (accession column, non-line columns)
PER_LINE_TABLES: dict[str, tuple[str, str, tuple[str, ...]]] = {
    "george-aml-2026": (
        "cell-surface-proteomics/2026-09-19-george-v1/biotin-amine/george-aml-2026/surface_mean_abundance.tsv",
        "Accession",
        ("Gene_Symbol", "SPC"),
    ),
    "yen-breast-cancer-2017": (
        "cell-surface-proteomics/2026-12-01-sweep-v22/sources/yen-breast-cancer-2017/yen_breast_glycoproteins_by_cell_line.tsv",
        "uniprot_accession",
        ("HMEC_1", "HMEC_2", "HMEC_3", "MCF10A", "MCF12A"),
    ),
    "yen-breast-normal-2017": (
        "cell-surface-proteomics/2026-12-01-sweep-v22/sources/yen-breast-cancer-2017/yen_breast_glycoproteins_by_cell_line.tsv",
        "uniprot_accession",
        (
            "BT474",
            "BT549",
            "HCC1143",
            "HCC1395",
            "HCC1428",
            "HCC1937",
            "HCC1954",
            "HCC38",
            "HCC70",
            "HS578T",
            "MB157",
            "MB231",
            "MB436",
            "MB468",
            "MCF7",
            "SKBR3",
            "SUM149",
            "SUM185",
            "SUM229",
            "T47D",
            "ZR751",
        ),
    ),
}

# Columns a banked source table may carry its UniProt accessions in.
ACCESSION_COLUMNS = ("uniprot_accession", "Accession", "accession")
GENE_COLUMNS = ("gene_symbol", "Gene_Symbol", "gene")

# Method families: intact-cell labeling chemistries vs. fractionation / lysate.
FAMILY_LABEL = {
    "biotin-amine": "Amine biotinylation",
    "glycoprotein-capture": "Glycoprotein capture",
    "glycopeptide-capture": "Glycopeptide capture",
    "peroxidase-proximity": "Peroxidase or laccase proximity labeling",
    "other-chemoproteomic": "Other chemoproteomic labeling",
    "membrane-fractionation": "Membrane fractionation",
}

# Count columns a list-style table may carry when no per-sample quantity is
# recorded, most specific first: (column, unit label).
COUNT_COLUMNS: tuple[tuple[str, str], ...] = (
    ("# PSMs", "PSMs"),
    ("Number of PSMs", "PSMs"),
    ("total_spectral_count", "spectral counts"),
    ("MS/MS Count", "MS/MS spectra"),
    ("# Unique Peptides", "unique peptides"),
    ("Number of Unique Peptides", "unique peptides"),
    ("n_peptides", "peptides"),
    ("n_probe_peptides", "probe-labeled peptides"),
    ("# Peptides", "peptides"),
    ("Number of Peptides", "peptides"),
    ("Number of peptides", "peptides"),
    ("Peptides", "peptides"),
    ("peptides", "peptides"),
)

# Whole-proteome reference for the surface-preference score: ProCan
# (Goncalves et al. 2022, PMID 35839778), DIA across 949 cancer cell lines,
# log2 intensities (comparable across proteins, unlike CCLE's relative TMT).
PROCAN_KEY = "procan-depmapsanger/goncalves-2022/ProCan-DepMapSanger_protein_matrix_8498_averaged.txt"
MIN_SURFACE_VALUES = 5
MIN_MEMBRANE_VALUES = 3
# Lipid-raft / detergent-resistant-membrane preps (S3E8 FRACTIONATION.md).
# They stay listed as comparators, but they isolate particular microdomains,
# not the membrane as a whole, so they are left out of the membrane background
# the surface-preference score compares against.
RAFT_PREPS = frozenset(
    {
        "adam-lncap-drm-2008",
        "chhuon-hela-raft-2016",
        "hammoud-mdm-raft-2022",
        "harant-sma-srm-2023",
        "szklanna-platelet-drm-2016",
        "olivieri-rbc-drm-2021",
        "yanagida-hl60-raft-2007",
    }
)

METHODS_TSV_COLS = (
    "id", "name", "citation", "first_author", "year", "pmid", "doi", "status", "status_reason",
    "rationale", "repository", "repository_ids", "source_files", "method",
    "method_source", "beads", "lot", "instrument", "instrument_detail",
    "instrument_source", "cell_or_tissue", "sample_scope", "accession_columns",
    "filters", "sample_groups", "n_total_ids", "n_in_reference", "reference_overlap",
    "overlap_cutoff", "target_species", "species_note", "n_species_excluded",
    "n_species_unresolved", "n_proteins",
)  # fmt: skip


def shard_of(acc: str) -> int:
    """Stable shard for a base accession: 31-polynomial hash of its bytes."""
    h = 0
    for ch in acc:
        h = (h * 31 + ord(ch)) % 1_000_003
    return h % N_SHARDS


def base_accession(acc: str) -> str:
    return acc.strip().split("-")[0].upper()


def method_class(entry: dict[str, Any], intact: bool) -> str:
    """intact_cell | fractionation | lysate — the axis the viewer colors on."""
    if entry["method_group"] == "membrane-fractionation":
        return "fractionation"
    return "intact_cell" if intact else "lysate"
