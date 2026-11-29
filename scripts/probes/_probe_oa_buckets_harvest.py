"""EuropePMC / OpenAlex harvesting and OA-bucket classification for ``probe_oa_buckets.py``."""

from __future__ import annotations

import os
import re
import sys
import urllib.parse

from accessible_surfaceome.agents.plan_trim_select.abstract_triage import (
    _fetch_body_drafts,
)
from accessible_surfaceome.tools._shared.models import Paper, TopicAnchor
from accessible_surfaceome.tools.evidence_retrieval import evidence_retrieval
from accessible_surfaceome.tools.gene_literature import gene_literature
from accessible_surfaceome.tools.gene_lookup import resolve_by_hgnc_id

# Production A1 evidence_retrieval categories (mirrors
# kickoff_templates.py::_A1_CATEGORIES). Each one issues an EuropePMC
# search tuned to a specific assay/method keyword set.
_A1_EVIDENCE_CATEGORIES = (
    "ihc",
    "if",
    "flow_cytometry",
    "surface_biotinylation",
    "mass_spec_surfaceome",
    "shedding",
    "overexpression",
    "western_blot_paired",
    "structure_with_ecd",
    "other",
)

# Empirically-verified bot-block host list (HEAD-tested 2026-06-07 +
# 50-paper thorough probe finds). Each one returns 403 to our polite UA.
BOT_BLOCKED = re.compile(
    r"(biorxiv\.org|medrxiv\.org|researchsquare\.com|"
    r"wiley\.com|onlinelibrary\.wiley|"
    r"ashpublications\.org|bloodjournal\.org|"
    r"sciencedirect\.com|linkinghub\.elsevier|"
    r"jbc\.org|"
    r"academic\.oup\.com|"
    r"mdpi\.com|"
    # 50-paper-probe additions:
    r"cell\.com|"
    r"ahajournals\.org|"
    r"jcs\.biologists\.org|"
    r"iiarjournals\.org|"
    r"nmd-journal\.com)",
    re.IGNORECASE,
)

# Topic anchors mirroring kickoff_templates.py (production parity for europepmc).
# The surface_method tuple is sourced from kickoff_templates._SURFACE_METHOD_ANCHORS:
# (surface_expression, flow_cytometry, surface_biotinylation, mass_spec_surfaceome, ihc).
# Order matches production for byte-identical EuropePMC query generation.
A1_TOPIC_AXES: list[tuple[str, list[TopicAnchor]]] = [
    (
        "surface_method",
        [
            "surface_expression",
            "flow_cytometry",
            "surface_biotinylation",
            "mass_spec_surfaceome",
            "ihc",
        ],
    ),
    ("structure_topology", ["topology", "structure"]),
    ("shedding_ptm", ["shedding", "ptm"]),
]
STANDING_AXES: list[tuple[str, list[TopicAnchor]]] = [
    ("normal_tissue_expression", ["normal_tissue_expression"]),
    ("surface_reachability", ["surface_reachability"]),
    ("partner_dependency", ["partner_dependency"]),
    ("membrane_subdomain", ["membrane_subdomain"]),
    ("epitope_masking", ["epitope_masking"]),
    ("cell_state_modulation", ["cell_state_modulation"]),
]

OPENALEX_BASE = "https://api.openalex.org"
UNPAYWALL_EMAIL = "rebeccacarlson95@gmail.com"
# OpenAlex pricing model (per docs as of 2026-06-07):
#   * Free tier: $1/day of free usage, resets at midnight UTC
#   * Search ops: $0.001 per call ($1 per 1,000)
#   * List+filter ops: $0.0001 per call ($0.10 per 1,000)
# Per-IP unauthenticated requests share a smaller bucket. With an API
# key, you get the full $1/day allowance via the "polite pool". The
# key goes into the URL as ?api_key=<KEY>. See:
#   https://developers.openalex.org/api-reference/authentication


def _openalex_url(
    query_str: str, cursor: str = "*", sort_param: str | None = None
) -> str:
    """Build an OpenAlex /works URL. Appends ?api_key=<env:OPENALEX_API_KEY>
    when set, which puts the request in the authenticated $1/day polite pool
    instead of the smaller unauthenticated per-IP bucket."""
    url = (
        f"{OPENALEX_BASE}/works?"
        f"search={urllib.parse.quote(query_str)}"
        f"&per-page=100&cursor={cursor}"
        f"&select=id,doi,title,publication_year,ids,open_access,best_oa_location"
    )
    if sort_param:
        url += f"&sort={sort_param}"
    api_key = os.environ.get("OPENALEX_API_KEY", "").strip()
    if api_key:
        url += f"&api_key={urllib.parse.quote(api_key)}"
    return url


def harvest_europepmc(hgnc_id, http, retraction_index):
    """Full mirror of production A1 kickoff: evidence_retrieval × 10
    categories + gene2pubmed + recent_corpus + 3 topic_search +
    6 standing axes. Same call paths the deep-dive pipeline runs."""
    bundle = resolve_by_hgnc_id(hgnc_id, http=http)
    if not bundle.hgnc_symbol:
        return []
    seen, pool = set(), []

    def add_papers(papers):
        for p in papers:
            if p.pmid and p.pmid not in seen:
                seen.add(p.pmid)
                pool.append(p)

    def add(pack):
        add_papers(pack.papers)

    # 1. evidence_retrieval × 10 categories (discover_only — skip body-fetch
    #    + snippet extraction; we just want the candidate paper IDs)
    if bundle.uniprot_acc:
        for cat in _A1_EVIDENCE_CATEGORIES:
            try:
                pack = evidence_retrieval(
                    uniprot_acc=bundle.uniprot_acc,
                    category=cat,
                    http=http,
                    retraction_index=retraction_index,
                    discover_only=True,
                )
                add_papers(pack.papers)
            except Exception:
                pass
    # 2. gene2pubmed (NCBI ELink → EuropePMC bulk)
    if bundle.ncbi_gene_id:
        try:
            add(
                gene_literature(
                    mode="gene2pubmed",
                    http=http,
                    ncbi_gene_id=int(bundle.ncbi_gene_id),
                    hgnc_symbol=bundle.hgnc_symbol,
                    retraction_index=retraction_index,
                )
            )
        except Exception:
            pass
    # 3. recent_corpus (PubTator date-desc)
    try:
        add(
            gene_literature(
                mode="recent_corpus",
                http=http,
                uniprot_acc=bundle.uniprot_acc,
                hgnc_symbol=bundle.hgnc_symbol,
                aliases=list(bundle.aliases),
                retraction_index=retraction_index,
            )
        )
    except Exception:
        pass
    # 4. topic_search × (3 A1 + 6 standing) axes
    for _label, anchors in A1_TOPIC_AXES + STANDING_AXES:
        try:
            add(
                gene_literature(
                    mode="topic_search",
                    http=http,
                    uniprot_acc=bundle.uniprot_acc,
                    hgnc_symbol=bundle.hgnc_symbol,
                    aliases=list(bundle.aliases),
                    previous_symbols=list(bundle.previous_symbols),
                    topic_anchors=anchors,
                    retraction_index=retraction_index,
                )
            )
        except Exception:
            pass
    return pool


def harvest_openalex(hgnc_symbol, aliases, previous_symbols, oa_client):
    """OpenAlex-backed harvest with TRUE 21-axis parity to production.

    Each of production's 21 search axes (build_a1_kickoff) maps to one
    OpenAlex axis below:

    Production axis (21)                   → OpenAlex equivalent
    --------------------------------------------------------------------
    1. gene2pubmed (broad gene recall)     → broad gene-name search
    2. recent_corpus (date-desc)           → broad gene-name + sort=date desc
    3-12. 10 evidence_retrieval categories → 10 gene+method-keyword searches
        (ihc, if, flow_cytometry, surface_biotinylation, mass_spec_surfaceome,
         shedding, overexpression, western_blot_paired, structure_with_ecd, other)
    13. topic_search: surface_method       → gene + surface-expression bundle
    14. topic_search: structure_topology   → gene + structure/topology
    15. topic_search: shedding_ptm         → gene + shedding/PTM
    16. standing: normal_tissue_expression → gene + tissue/atlas
    17. standing: surface_reachability     → gene + BBB/tumor-penetration
    18. standing: partner_dependency       → gene + co-receptor/chaperone
    19. standing: membrane_subdomain       → gene + raft/apical/ciliary
    20. standing: epitope_masking          → gene + epitope-masking/oligomer
    21. standing: cell_state_modulation    → gene + activation/induced
    """
    terms = [hgnc_symbol] + list(aliases or []) + list(previous_symbols or [])
    terms = sorted({t for t in terms if t and len(t) >= 3})
    if not terms:
        return []
    gene_q = " OR ".join(f'"{t}"' for t in terms[:5])

    # Per-axis method/topic keyword bundles. Each runs as (gene_q) AND (method_q)
    # except "broad" axes which use just gene_q.
    method_axes = [
        # 10 evidence_retrieval analogs
        ("ihc", '"immunohistochemistry" OR "IHC"'),
        ("if", '"immunofluorescence" OR "confocal"'),
        ("flow", '"flow cytometry" OR "FACS"'),
        ("biotinylation", '"surface biotinylation" OR "sulfo-NHS"'),
        (
            "ms_surfaceome",
            '"surfaceome" OR "cell surface capture" OR "mass spectrometry surfaceome"',
        ),
        ("shedding", '"ectodomain shedding" OR "sheddase" OR "ADAM10" OR "ADAM17"'),
        (
            "overexpression",
            '"overexpression" OR "ectopic expression" OR "transient transfection"',
        ),
        ("western_blot_paired", '"western blot" OR "immunoblot"'),
        (
            "structure_with_ecd",
            '"crystal structure" OR "cryo-EM" OR "extracellular domain" OR "ectodomain"',
        ),
        ("other", '"surface protein" OR "membrane protein" OR "plasma membrane"'),
        # 3 topic_search analogs
        (
            "surface_method",
            '"surface expression" OR "cell-surface" OR "membrane localization"',
        ),
        (
            "structure_topology",
            '"topology" OR "transmembrane domain" OR "membrane topology"',
        ),
        (
            "shedding_ptm",
            '"shedding" OR "post-translational" OR "phosphorylation" OR "glycosylation"',
        ),
        # 6 standing axes
        (
            "normal_tissue",
            '"normal tissue" OR "expression atlas" OR "tissue distribution"',
        ),
        (
            "surface_reachability",
            '"blood-brain barrier" OR "BBB" OR "tumor penetration" OR "luminal" OR "abluminal"',
        ),
        (
            "partner_dependency",
            '"co-receptor" OR "obligate partner" OR "chaperone" OR "escort"',
        ),
        (
            "membrane_subdomain",
            '"lipid raft" OR "apical membrane" OR "basolateral" OR "ciliary membrane" OR "synaptic membrane"',
        ),
        (
            "epitope_masking",
            '"epitope masking" OR "glycan masking" OR "homo-oligomer" OR "homodimer interface"',
        ),
        (
            "cell_state_modulation",
            '"activation-induced" OR "stress-induced" OR "upregulated" OR "downregulated"',
        ),
    ]

    seen_dois, pool = set(), []

    def harvest_one(query_str, max_pages=2, sort_param=None):
        cursor = "*"
        for _page in range(max_pages):
            url = _openalex_url(query_str, cursor=cursor, sort_param=sort_param)
            try:
                r = oa_client.get(url)
                if r.status_code == 429:
                    # Daily budget exhausted. Log + bail cleanly so per-gene
                    # progress so far is preserved; resume tomorrow.
                    print(
                        "  OpenAlex 429 — daily budget exhausted, stopping cleanly",
                        file=sys.stderr,
                        flush=True,
                    )
                    raise SystemExit(2)
                if r.status_code != 200:
                    break
                data = r.json()
            except SystemExit:
                raise
            except Exception:
                break
            for w in data.get("results", []):
                doi = (w.get("doi") or "").replace("https://doi.org/", "").lower()
                if not doi or doi in seen_dois:
                    continue
                seen_dois.add(doi)
                ids = w.get("ids") or {}
                pmid_raw = ids.get("pmid")
                pmid = None
                if pmid_raw:
                    try:
                        pmid = int(pmid_raw.rstrip("/").split("/")[-1])
                    except ValueError, IndexError:
                        pass
                pmc_raw = ids.get("pmcid")
                pmc_id = None
                if pmc_raw:
                    pmc_id = pmc_raw.rstrip("/").split("/")[-1]
                # OpenAlex returns None for ~5% of titles (esp. preprint
                # placeholders + retraction records). Paper(title=None)
                # raises Pydantic ValidationError — coerce to empty string
                # so the construction always succeeds.
                try:
                    pool.append(
                        Paper(
                            pmid=pmid or 0,
                            pmc_id=pmc_id,
                            doi=doi,
                            title=w.get("title") or "",
                            year=w.get("publication_year"),
                        )
                    )
                except Exception:
                    continue
            cursor = (data.get("meta") or {}).get("next_cursor") or ""
            if not cursor:
                break

    # 21-axis parity with build_a1_kickoff:
    # Axis 1: broad gene recall (gene2pubmed analog)
    harvest_one(gene_q, max_pages=2)
    # Axis 2: broad gene + date-desc sort (recent_corpus analog)
    harvest_one(gene_q, max_pages=1, sort_param="publication_date:desc")
    # Axes 3-21: 19 method/topic/standing axis searches
    for _label, method_q in method_axes:
        harvest_one(f"({gene_q}) AND ({method_q})", max_pages=1)
    return pool


def fetch_unpaywall(doi, c):
    """Lookup Unpaywall record for a DOI. Returns dict or None."""
    if not doi:
        return None
    try:
        r = c.get(f"https://api.unpaywall.org/v2/{doi}?email={UNPAYWALL_EMAIL}")
        return r.json() if r.status_code == 200 else None
    except Exception:
        return None


def classify(paper, http, retraction_index, unpaywall_client):
    """Run prod fetch + Unpaywall lookup, classify into 4 buckets."""
    # 1. Try production fetch chain
    fetched_via = None
    try:
        result = _fetch_body_drafts(paper, http=http, retraction_index=retraction_index)
        if result and result.drafts:
            fetched_via = result.source
    except Exception:
        pass
    if fetched_via == "pmc_xml":
        return "pmc"
    if fetched_via == "unpaywall_pdf":
        return "unpaywall"
    if fetched_via == "datacite_pdf":
        # New tier-3 from abstract_triage._fetch_body_via_datacite_landing —
        # covers DataCite-registered DOIs (arXiv, Zenodo, Stacks, some
        # institutional repos) that Unpaywall doesn't index. A successful
        # fetch here is functionally equivalent to PMC/Unpaywall but
        # categorized separately so we can measure the per-tier contribution.
        return "datacite_pdf"
    # 2. Prod didn't fetch — distinguish bot_blocked vs no_oa via Unpaywall
    d = fetch_unpaywall(paper.doi, unpaywall_client)
    if d is None or not d.get("is_oa", False):
        return "no_oa"
    locs = d.get("oa_locations") or []
    if d.get("best_oa_location"):
        locs = [d["best_oa_location"]] + locs
    has_reachable_pdf = False
    has_blocked = False
    for loc in locs:
        u = (loc.get("url_for_pdf") or loc.get("url") or "").lower()
        if BOT_BLOCKED.search(u):
            has_blocked = True
        elif u.endswith(".pdf") or "pdf" in u or "ncbi.nlm.nih.gov/pmc" in u:
            has_reachable_pdf = True
    if has_blocked and not has_reachable_pdf:
        return "bot_blocked"
    # OA but no usable path — merged into no_oa per user request
    return "no_oa"
