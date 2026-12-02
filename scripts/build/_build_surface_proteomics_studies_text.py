"""Text normalization, naming, citation, and status-reason helpers for ``build_surface_proteomics_studies.py``."""

from __future__ import annotations

import re
from typing import Any

# The condition part of an arm's name repeats the method, which the study's name
# already carries. These phrases are method, not condition, and are dropped from it.
_METHOD_PHRASES = re.compile(
    r"\bMem-PER Plus membrane fraction\b|\b(?:crude )?membrane fraction\b|"
    r"\bcrude membrane(?: \(differential ultracentrifugation\))?|\bSPION plasma-membrane isolate\b|"
    r"\bmembrane-impermeable biotin surface capture\b|\bsurface capture\b|"
    r"\bsucrose-gradient raft fraction\b|\bTX-114 detergent phase\b|\bintact-cell trypsin shaving\b|"
    r"\bPierce cell-surface biotinylation\b|\bperiodate/biocytin-hydrazide intact cells\b|"
    r"\bwhole-lysate hydrazide glycoprotein capture\b|\bplasma-membrane lipid rafts\b|"
    r"\bPAL on-bead trypsin digest\b|\bintact-cell(?: [\w-]+)*|"
    r"\bsulfo-NHS[\w-]*\b|\b[\w-]*biotin\b|\b(?:then )?PECSL\b|\bPMP\b|\bCSC\b|"
    r"\blabell?ed\b|\bchannels?\b|\bpulldown\b|\bbaseline\b|\binferred\b|"
    r"\bnot used for membership\b",
    re.I,
)
# "X, proliferating vs senescent" / "X, wild type vs YIPF5 KO/mutant/rescue": the
# paper's comparison, which each arm's own condition now replaces.
_VS_CLAUSE = re.compile(r",\s*[^,()]*\bvs\.?\s[^,()]*")
# "X, mock arm" / "X, control siRNA": a name that describes the baseline arm only.
_BASELINE_TAIL = re.compile(
    r",\s*(?:[^,()]*\barm|[^,()]*\bcontrol(?: channels| siRNA)?|parental arm)\s*$", re.I
)
# Hand labels where the rules read badly.
STUDY_STEMS: dict[str, str] = {
    "bakhshinyan-mb-glyco-2023": "Group 3 medulloblastoma PDX lysate N-glycopeptide capture",
    "cohenyaron-hela-2026": "HeLa sulfo-NHS surfaceome with no-biotin controls",
    "ehlers-ampd2-2021": "Sulfo-NHS-SS-biotin surface pulldown with no-biotin control, unstated human cell type",
    "graessel-cd4t-pal-2015": "Primary human naive CD4+ T cell PAL surface glycoproteome",
    "herhaus-8988t-2024": "PaTu 8988T pancreatic cancer sulfo-NHS-LC surfaceome with no-biotin control",
    "kopecka-ht29-csc-2015": "HT29 colon carcinoma hydrazide cell surface capture",
    "soh-hacat-pmp-2020": "HaCaT keratinocyte plasma membrane profiling, TMT (GOPC knockout experiment)",
    "soh-hacat-silac-pmp-2020": "HaCaT keratinocyte plasma membrane profiling, SILAC (HSV-1 infection experiment)",
    "li-hepg2-pecsl-insulin-2023": "HepG2 10-s peroxidase-mediated (PECSL) surface biotinylation",
    "mahameed-hepg2-2020": "HepG2 sulfo-NHS-SS-biotin surfaceome",
    "ozlu-hela-mitosis-2015": "HeLa SILAC sulfo-NHS-SS-biotin surfaceome",
    "srivastava-tnbc-cm-2026": "TNBC line crude membrane, DIA",
    "srivastava-tnbc-csp-2026": "TNBC line surface biotinylation, DIA",
    "vaish-hek293tshaving-2024": "HEK293T intact-cell trypsin shaving",
    "weekes-hfff-qtv-2014": "Primary HFFF fibroblast plasma membrane profiling",
    "yanagida-hl60-raft-2007": "HL-60 plasma-membrane lipid rafts",
    "ye-mcf10a-csc-2016": "MCF10A hydrazide cell surface capture",
    "ye-mcf10a-membrane-2016": "MCF10A carbonate-washed crude membrane shotgun proteome",
}
CONDITION_LABELS: dict[str, str] = {
    "cohenyaron-hela-2026": "wild-type",
    "ehlers-ampd2-2021": "normoxia (inferred)",
    "ehlers-ampd2-2021--hox-sulfo-nhs-ss-biotin-pulldown": "hypoxia (inferred)",
    "bakhshinyan-mb-glyco-2023": "untreated control xenograft, endpoint",
    "friedlova-cervix-2025": "untreated",
    "liu-ovcar8-hydrazide-2025": "sgGAL4 control",
    "liu-ovcar8-hydrazide-2025--atg9a-knockout-periodate-biocytin-hydrazide-labelled": "ATG9A knockout",
    "graessel-cd4t-pal-2015": "unstimulated (0 h), on-bead trypsin digest",
    "mahameed-hepg2-2020": "thapsigargin alone 16 h",
    "muller-monocyte-glyco-2017": "unstimulated 24 h culture",
    "hammoud-mdm-raft-2022": "ethanol vehicle 1 h",
    "harant-sma-srm-2023": "nine cell types",
    "harant-sma-srm-2023--sma-resistant-membrane-fragments-of-jurkat-mutant-lines": "Jurkat mutant lines",
    "heider-mm1s-2021": "DMSO solvent (inferred)",
    "heider-mm1s-2021--lenalidomide-48-h-surface-capture": "lenalidomide 48 h (inferred)",
    "oates-macrophage-2023": "M0 unpolarised",
    "ozlu-hela-mitosis-2015": "interphase (thymidine-arrested)",
    "ozlu-hela-mitosis-2015--mitotic-arrest-labelled": "mitotic arrest (S-trityl-L-cysteine)",
    "srivastava-tnbc-cm-2026": "cisplatin-sensitive",
    "srivastava-tnbc-cm-2026--cisplatin-resistant-crude-membrane": "cisplatin-resistant",
    "srivastava-tnbc-csp-2026": "cisplatin-sensitive",
    "srivastava-tnbc-csp-2026--cisplatin-resistant-membrane-impermeable-biotin-surface": "cisplatin-resistant",
    "taggi-bbb-2025": "Ad-LacZ control",
    "tharkeshwar-hela-pm-2017": "wild-type",
    "tharkeshwar-hela-pm-2017--hela-npc1-ko-clone-1-npc1-knockout-spion-plasma-membrane-isolate": "NPC1 knockout, clone 1",
    "tharkeshwar-hela-pm-2017--hela-npc1-ko-clone-2-npc1-knockout-spion-plasma-membrane-isolate": "NPC1 knockout, clone 2",
    "vaish-hek293tshaving-2024": "untreated",
    **{
        f"graessel-cd4t-pal-2015--cd3-cd28-stimulated-{h}-pal-{k}": f"CD3/CD28 stimulated {h}, {prep}"
        for h in ("3h", "6h", "12h", "24h", "48h")
        for k, prep in (
            ("pngase-f-released-n", "PNGase F-released glycopeptides"),
            ("on-bead-trypsin-digest", "on-bead trypsin digest"),
        )
    },
}

_INITIALS = re.compile(r"\s+[A-Z]{1,4}$")

# The viewer uses American spelling. Our own curated descriptions (arm names,
# sample text) are normalized; published paper titles are left as published.
_AMERICAN = (
    ("leukaemia", "leukemia"),
    ("Leukaemia", "Leukemia"),
    ("haemat", "hemat"),
    ("Haemat", "Hemat"),
    ("tumour", "tumor"),
    ("Tumour", "Tumor"),
    ("labelling", "labeling"),
    ("Labelling", "Labeling"),
    ("labelled", "labeled"),
    ("polarised", "polarized"),
    ("immortalised", "immortalized"),
    ("Immortalised", "Immortalized"),
    ("characterised", "characterized"),
    ("oesophag", "esophag"),
    ("Oesophag", "Esophag"),
    ("haemoglobin", "hemoglobin"),
)

# Internal storage references ("as banked in external://bucket/prefix/") that
# curated text sometimes carries. Never published: the phrase is dropped.
_STORAGE_REF = re.compile(
    r",?\s*(?:as\s+)?(?:banked|stored|archived|copied|saved)?\s*(?:in|at|under)?\s*"
    r"\b(?:external|processed|raw|s3)://[^\s:;,)]*"
)
# Anything that still looks like one after scrubbing fails the build.
_STORAGE_LEAK = re.compile(
    r"\b(?:external|processed|raw|s3)://|cell-surface-proteomics/"
)

# What the authors limited their list to, when they pre-filtered it.
FILTER_UNIVERSE_LABEL = {
    "topology": "transmembrane or signal-peptide proteins",
    "broad": "membrane- or surface-annotated proteins",
    "broad_surf": "membrane- or surface-annotated proteins",
    "surfy": "SURFY-predicted surface proteins",
    "pm": "plasma-membrane-annotated proteins",
}

# Held reasons, matched in order against the review note (lower-cased). The
# note itself is not exported; only this short structured label is.
# Matched as regular expressions. sweep-v15: imputed values alone no longer
# hold an arm, so imputation is tried last; a note that mentions it alongside
# its real reason ("current table has imputed abundance and unresolved
# input...", "non-imputed LFQ") gets the real reason.
HELD_REASONS = (
    # Before the generic keys: such a note goes on to mention "biological
    # replicates", which the "biological" key below would otherwise claim.
    (
        r"defined by detection in the",
        "the published table keeps only proteins detected in the other condition, so the baseline list is cut short",
    ),
    (
        r"unresolved input",
        "the input sample and baseline can't be identified in the published table",
    ),
    (
        r"no unperturbed baseline",
        "every arm is treated, so there is no unperturbed baseline",
    ),
    # Specific reasons that otherwise fell to the generic default (or, for
    # an unnamed cell line, to "pooled"); each paraphrases its review note.
    (
        r"cell line\(s\) and whether",
        "the cell line, and whether runs were pooled, aren't stated",
    ),
    (
        r"does not name the cell line",
        "the deposit doesn't name the cell line or reagent, and there is no paper",
    ),
    (
        r"does not state the cell type",
        "the deposit can't be matched to the paper's cell type",
    ),
    (
        r"design of the four biotin runs",
        "the run design is only in a supplement we couldn't retrieve",
    ),
    (r"barely enriched", "the pull-downs are barely enriched over total lysate"),
    (
        r"dominated by intracellular",
        "the shaved fraction is mostly intracellular proteins",
    ),
    (
        r"tce table is not public",
        "the total-lysate table needed to remove contaminants isn't public",
    ),
    (
        r"equal-protein mix",
        "each sample mixes several cell lines, so membership can't be stated per line",
    ),
    ("does not match", "the deposited table doesn't match the paper's design"),
    ("channel", "the sample-to-condition map is unpublished"),
    ("reported surface set", "only the authors' pre-selected surface list is public"),
    (
        "restricted to the original",
        "only the authors' pre-selected surface list is public",
    ),
    ("no-biotin control recovers", "the no-label control recovers the same signal"),
    ("ratio threshold", "only proteins above an enrichment cutoff are reported"),
    ("background control", "no background control in the deposit"),
    ("barcoded", "samples can't be separated in the published table"),
    ("pool", "conditions are pooled in one list, with no separable baseline"),
    ("biological", "only biological comparisons are published, not a baseline list"),
    (r"(?<!non-)imput", "values are imputed, so detection can't be read per protein"),
)


def _strip_citation(name: str) -> str:
    """Drop a trailing "(Author Year)" — the viewer shows the citation separately."""
    return re.sub(r"\s*\([^()]*\b(?:19|20)\d{2}\)\s*$", "", name).strip() or name


def study_stem(name: str, study_id: str = "") -> str:
    """A study's name without its citation, its "A vs B" comparison or a baseline-only tail."""
    if study_id in STUDY_STEMS:
        return STUDY_STEMS[study_id]
    stem = _strip_citation(name)
    stem = _VS_CLAUSE.sub("", stem)
    stem = _BASELINE_TAIL.sub("", stem)
    stem = re.sub(r"\s*\(", " (", stem).strip(" ,;·")
    return stem or _strip_citation(name)


def short_condition(text: str | None) -> str:
    """A condition without its method phrases: "replicative senescence, Mem-PER Plus
    membrane fraction" -> "replicative senescence"."""
    text = _METHOD_PHRASES.sub("", text or "")
    # Split on commas outside parentheses, so "(120 nM, 72 h)" stays whole.
    pieces, depth, cur = [], 0, ""
    for ch in text:
        depth += (ch == "(") - (ch == ")")
        if ch in ",;" and depth <= 0:
            pieces.append(cur)
            cur = ""
        else:
            cur += ch
    pieces.append(cur)
    out = []
    for p in pieces:
        p = re.sub(r"\s+", " ", p)
        p = re.sub(r"\(\s*[,;]?\s*", "(", p)
        p = re.sub(r"\s*[,;]?\s*\)", ")", p)
        p = re.sub(r"\(\s*\)", "", p).strip()
        if p.count("(") > p.count(")"):
            p = p.rstrip(" ,;") + ")"
        p = p.strip(" ,;")
        if p and p not in ("()",):
            out.append(p)
    return re.sub(r",\s*\(", " (", ", ".join(out))


def baseline_condition(d: dict) -> str:
    """The baseline group's own condition, from the extraction recipe."""
    for e in d.get("extractions") or []:
        for g in e.get("sample_groups") or []:
            if g.get("use_for_membership", True):
                label = short_condition(g.get("condition"))
                if label and not re.fullmatch(r"(?i)baseline|control", label):
                    return label
    return "untreated"


def study_citation(arm: dict[str, Any]) -> str | None:
    """ "George et al. 2026", "A and B 2020" or "A 2020": surname only.

    With no known author count, "et al." is the default. A two-author
    paper names both only when the second surname is known.
    """
    surname = arm.get("author_surname") or _INITIALS.sub(
        "", (arm.get("first_author") or "").strip()
    )
    if not surname:
        return None
    n = arm.get("n_authors")
    if n == 1:
        names = surname
    elif n == 2 and arm.get("second_author_surname"):
        names = f"{surname} and {arm['second_author_surname']}"
    else:
        names = f"{surname} et al."
    return " ".join(x for x in (names, str(arm.get("year") or "")) if x)


def scrub_storage(text: str | None) -> str | None:
    """Drop internal storage references from curated free text."""
    if not text:
        return text
    return _STORAGE_REF.sub("", text).strip()


def americanize(text: str | None) -> str | None:
    if not text:
        return text
    text = scrub_storage(text) or text
    for a, b in _AMERICAN:
        text = text.replace(a, b)
    return text


def status_reason(d: dict[str, Any], status: str, base: float) -> str | None:
    """Short, plain reason for any status other than Core."""
    pct = d.get("pct_in_surf")
    universe = d.get("filter_universe")
    filtered = universe not in (None, "human")
    share, cutoff = d.get("abundance_share"), d.get("abundance_cutoff")
    auc, auc_cutoff = d.get("abundance_auroc"), d.get("auroc_rescue_cutoff")
    by_amount = d.get("screen_basis") == "abundance" and share is not None and cutoff is not None
    by_auroc = d.get("screen_basis") == "auroc" and auc is not None and auc_cutoff is not None
    if status == "below_screen" and by_amount:
        return f"{share:.1%} of its length-corrected amount in Canonical or Likely proteins, under {cutoff:.0%}"
    if status == "below_screen" and by_auroc:
        return (
            f"{pct:.0%} Canonical or Likely proteins (under {base:.0%}) and within-dataset "
            f"ranking AUROC {auc:.2f} (under {auc_cutoff:.2f})"
            if pct is not None
            else f"within-dataset ranking AUROC {auc:.2f}, under {auc_cutoff:.2f}"
        )
    if status == "provisional":
        # sweep-v15: imputation alone no longer holds an arm.
        if "imput" in (d.get("reason") or "").lower():
            return "values are imputed: presence counted, per-sample detection not available"
        if filtered:
            what = FILTER_UNIVERSE_LABEL.get(universe, "annotated surface proteins")
            return f"author pre-filtered to {what}"
        # Passing by amount/AUROC, but an earlier review had marked it low-overlap: its only
        # comparison is biological (cell states, a scrambled guide), with no no-label control.
        if by_amount and d.get("previous_review_role") == "low_overlap":
            note = (d.get("previous_reason") or "").lower()
            why = (
                "its comparison is biological, with no no-label control"
                if "biological" in note
                else "an earlier review flagged its low overlap"
            )
            return f"counted by its length-corrected amount ({share:.1%}); {why}"
        if by_auroc and d.get("auroc_rescued") and d.get("previous_review_role") == "low_overlap":
            note = (d.get("previous_reason") or "").lower()
            why = (
                "its comparison is biological, with no no-label control"
                if "biological" in note
                else "an earlier review flagged its low overlap"
            )
            return f"counted by within-dataset ranking (AUROC {auc:.2f}); {why}"
        if pct is not None and pct < base and not by_amount and not d.get("auroc_rescued"):
            return f"within 2 points of the {base:.0%} screen ({pct:.1%})"
        # sweep-v17: an arm kept above its matched no-label control by our
        # own fold cutoff rather than the authors' published one (LaccID).
        if any("enriched_over_control" in x for x in d.get("extractions") or []):
            return "filtered against its matched no-label control by our cutoff, not the authors'"
        return "built from a partial author export (peptide-level table)"
    if status == "below_screen":
        if filtered and pct is not None:
            return f"pre-filtered list below its raised bar ({pct:.0%} vs {(d.get('adjusted_overlap_cutoff') or base):.0%})"
        return (
            f"{pct:.0%} Canonical or Likely proteins, under {base:.0%}"
            if pct is not None
            else None
        )
    if status == "held":
        note = (d.get("reason") or "").lower()
        return next(
            (label for key, label in HELD_REASONS if re.search(key, note)),
            "per-protein detection can't be recovered from the table",
        )
    if status == "annotation_selected":
        what = FILTER_UNIVERSE_LABEL.get(universe, "annotated surface proteins")
        return f"author pre-filtered to {what}"
    if status == "perturbed":
        cond = short_condition(d.get("condition")) or (d.get("condition") or "")
        cls = d.get("perturbation") or "other condition"
        return cond if cls.lower() in cond.lower() else f"{cls}: {cond}"
    if status == "comparator":
        if d.get("method_group") == "membrane-fractionation":
            return "cells broken open and membranes purified, so it can't show a protein faces outward"
        if "inner-leaflet" in (d.get("reason") or "").lower():
            return "labeling reaches the inner side of the membrane"
        return "not intact-cell surface labeling"
    return None
