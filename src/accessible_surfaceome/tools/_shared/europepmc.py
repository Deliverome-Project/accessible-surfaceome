"""Shared Europe PMC / PMC OA client helpers.

Lifted out of ``gene_literature.py`` so ``evidence_retrieval`` can reuse
the same search + full-text + JATS-parsing pipeline without circular
imports. ``gene_literature`` re-exports these names for back-compat.

Two surfaces:

* :func:`europepmc_search` — POST/GET against Europe PMC's REST search
  (cached). Generic enough to drive ``gene_literature``'s topic-search
  and ``evidence_retrieval``'s category-specific queries.
* :func:`fetch_fulltext` — single-PMCID full-text fetch with JATS-XML
  section parsing + char-cap truncation. Returns the same ``Paper``
  model both callers consume.

Topic-tag detection helpers stay private to ``gene_literature`` (they
encode the agent-facing anchor vocabulary; new tools that need
category-specific term lists should ship their own).
"""

from __future__ import annotations

import logging
import re
import xml.etree.ElementTree as ET
from collections.abc import Sequence
from typing import Any, Literal

import httpx

from ._europepmc_jats import (
    FULLTEXT_CHAR_CAP as FULLTEXT_CHAR_CAP,
)
from ._europepmc_jats import (
    FULLTEXT_TOKEN_CAP as FULLTEXT_TOKEN_CAP,
)
from ._europepmc_jats import (
    SectionName as SectionName,
)
from ._europepmc_jats import (
    _apply_char_cap as _apply_char_cap,
)
from ._europepmc_jats import (
    _classify_section as _classify_section,
)
from ._europepmc_jats import (
    _extract_node_text as _extract_node_text,
)
from ._europepmc_jats import (
    _extract_section_text as _extract_section_text,
)
from ._europepmc_jats import (
    _is_empty_pmc_articleset as _is_empty_pmc_articleset,
)
from ._europepmc_jats import (
    _SEC_TYPE_MAP as _SEC_TYPE_MAP,
)
from ._europepmc_jats import (
    _TITLE_KEYWORD_MAP as _TITLE_KEYWORD_MAP,
)
from ._europepmc_jats import (
    parse_jats_sections as parse_jats_sections,
)
from ._europepmc_papers import (
    TopicTagger as TopicTagger,
)
from ._europepmc_papers import (
    _abstract_from_jats_meta as _abstract_from_jats_meta,
)
from ._europepmc_papers import (
    _abstract_from_pubmed_article as _abstract_from_pubmed_article,
)
from ._europepmc_papers import (
    _authors_from_jats_meta as _authors_from_jats_meta,
)
from ._europepmc_papers import (
    _authors_from_pubmed_article as _authors_from_pubmed_article,
)
from ._europepmc_papers import (
    _extract_authors as _extract_authors,
)
from ._europepmc_papers import (
    _first_text as _first_text,
)
from ._europepmc_papers import (
    _node_text as _node_text,
)
from ._europepmc_papers import (
    _safe_int as _safe_int,
)
from ._europepmc_papers import (
    _year_from_jats_meta as _year_from_jats_meta,
)
from ._europepmc_papers import (
    _year_from_pubmed_article as _year_from_pubmed_article,
)
from ._europepmc_papers import (
    check_retraction as check_retraction,
)
from ._europepmc_papers import (
    classify_publication_type as classify_publication_type,
)
from ._europepmc_papers import (
    paper_from_europepmc as paper_from_europepmc,
)
from ._europepmc_papers import (
    paper_from_ncbi_pmc_xml as paper_from_ncbi_pmc_xml,
)
from ._europepmc_papers import (
    paper_from_ncbi_pubmed_article as paper_from_ncbi_pubmed_article,
)
from ._europepmc_papers import (
    papers_from_europepmc_records as papers_from_europepmc_records,
)
from .http import CachedHTTP
from .models import Paper, PaperSection
from .ncbi import add_ncbi_api_key_param
from .retraction_watch import RetractionIndex

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------


EUROPEPMC_TTL = 30
FULLTEXT_TTL = 365  # PMC OA articles don't change after deposition

DEFAULT_PAGE_SIZE = 25

EUROPEPMC_SEARCH = "https://www.ebi.ac.uk/europepmc/webservices/rest/search"
EUROPEPMC_FULLTEXT = (
    "https://www.ebi.ac.uk/europepmc/webservices/rest/{pmcid}/fullTextXML"
)
NCBI_PMC_EFETCH = "https://eutils.ncbi.nlm.nih.gov/entrez/eutils/efetch.fcgi"
NCBI_PUBMED_ESEARCH = "https://eutils.ncbi.nlm.nih.gov/entrez/eutils/esearch.fcgi"
NCBI_PUBMED_EFETCH = "https://eutils.ncbi.nlm.nih.gov/entrez/eutils/efetch.fcgi"


# ---------------------------------------------------------------------------
# Search + bulk PMID lookup
# ---------------------------------------------------------------------------


def europepmc_search(
    *, http: CachedHTTP, query: str, page_size: int = DEFAULT_PAGE_SIZE
) -> dict[str, Any]:
    """Issue one search request against Europe PMC's REST API.

    Returns the raw JSON payload (the caller decodes ``resultList.result``
    into Papers via :func:`paper_from_europepmc`).
    """
    params = {
        "query": query,
        "format": "json",
        "pageSize": str(page_size),
        "resultType": "core",
    }
    return http.get_json(
        EUROPEPMC_SEARCH, source="europepmc", ttl_days=EUROPEPMC_TTL, params=params
    )


def europepmc_bulk_by_pmid(
    *,
    http: CachedHTTP,
    pmids: Sequence[int | str],
    retraction_index: RetractionIndex,
    topic_tagger: TopicTagger | None = None,
) -> list[Paper]:
    """Resolve a PMID batch to :class:`Paper` records.

    Europe PMC is the convenience path because it returns compact JSON with
    PMCID/OA metadata in one request. NCBI PubMed ``efetch`` is the fallback:
    it keeps PubTator / gene2pubmed / recent_corpus usable when Europe PMC is
    flaky, and also backfills individual PMIDs missing from an otherwise
    successful Europe PMC batch response.
    """
    if not pmids:
        return []
    ordered_pmids = _dedupe_pmids(pmids)
    pmid_disjunction = " OR ".join(f"EXT_ID:{p}" for p in ordered_pmids)
    papers_by_pmid: dict[int, Paper] = {}
    try:
        payload = europepmc_search(
            http=http,
            query=f"({pmid_disjunction}) AND SRC:MED",
            page_size=len(ordered_pmids),
        )
        hits = (payload.get("resultList") or {}).get("result") or []
        for record in hits:
            paper = paper_from_europepmc(
                record, retraction_index=retraction_index, topic_tagger=topic_tagger
            )
            papers_by_pmid[paper.pmid] = paper
    except Exception as exc:  # noqa: BLE001
        logger.warning(
            "Europe PMC PMID batch lookup failed for %d PMIDs; falling back to NCBI: %s",
            len(ordered_pmids),
            exc,
        )

    missing = [p for p in ordered_pmids if p not in papers_by_pmid]
    if missing:
        for paper in _ncbi_pubmed_fetch_by_pmids(
            http=http,
            pmids=missing,
            retraction_index=retraction_index,
            topic_tagger=topic_tagger,
        ):
            papers_by_pmid.setdefault(paper.pmid, paper)

    return [papers_by_pmid[p] for p in ordered_pmids if p in papers_by_pmid]


def ncbi_pubmed_search(
    *,
    http: CachedHTTP,
    query: str,
    page_size: int = DEFAULT_PAGE_SIZE,
    retraction_index: RetractionIndex,
    topic_tagger: TopicTagger | None = None,
) -> list[Paper]:
    """Search PubMed via NCBI ESearch, then hydrate PMIDs via efetch.

    This is a fallback for Europe PMC keyword discovery outages. It accepts
    the same fieldless boolean query strings our Europe PMC callers build and
    strips the Europe-PMC-only ``SRC:MED`` clause before sending to PubMed.
    """

    params: dict[str, Any] = {
        "db": "pubmed",
        "term": _pubmed_term_from_europepmc_query(query),
        "retmode": "json",
        "retmax": str(page_size),
        "sort": "relevance",
    }
    add_ncbi_api_key_param(params)
    try:
        payload = http.get_json(
            NCBI_PUBMED_ESEARCH,
            source="ncbi_pubmed_esearch",
            ttl_days=EUROPEPMC_TTL,
            params=params,
        )
    except Exception as exc:  # noqa: BLE001
        logger.warning("NCBI PubMed esearch failed for fallback query: %s", exc)
        return []
    ids = ((payload.get("esearchresult") or {}).get("idlist") or [])[:page_size]
    return _ncbi_pubmed_fetch_by_pmids(
        http=http,
        pmids=[int(p) for p in ids if str(p).isdigit()],
        retraction_index=retraction_index,
        topic_tagger=topic_tagger,
    )


# ---------------------------------------------------------------------------
# Full text
# ---------------------------------------------------------------------------


def fetch_fulltext(
    *,
    http: CachedHTTP,
    pmcid: str,
    retraction_index: RetractionIndex,
    topic_tagger: TopicTagger | None = None,
) -> Paper:
    """Fetch metadata + JATS XML full text for one PMC accession.

    Returns the same ``Paper`` shape ``gene_literature`` emits — ``sections``
    populated, ``truncated_sections`` flags any sections trimmed to fit
    the per-paper char budget. Caller decides whether to re-tag topics
    using full text vs abstract.

    Three-layer fallback chain (NCBI-first, post-2026-05-16):

    1. **NCBI E-utilities** ``efetch.fcgi?db=pmc`` (preferred). NCBI is
       the authoritative PMC source; EuropePMC is a downstream mirror.
       Survey on GPR75 (44 unique PMCIDs, 2026-05-16) found EuropePMC's
       ``fullTextXML`` endpoint 404'd on 58/58 fulltext attempts while
       NCBI succeeded on 40/40 — so NCBI was promoted to first-line to
       cut wasted HTTP roundtrips and surface the authoritative content
       directly.
    2. **EuropePMC** ``fullTextXML`` endpoint when NCBI returns a
       non-fatal HTTP error or an empty article-set. Some EuropePMC-
       only OAI ingestions may not yet be in NCBI's PMC; this layer
       catches them.
    3. **Abstract-only** graceful degrade when both fulltext sources
       fail or return an empty/error JATS body. ``sections`` is empty
       and the caller should treat the abstract (already populated on
       the returned ``Paper``) as the body.

    The decision is surfaced on the returned ``Paper`` via
    ``fulltext_fetch_source`` so callers (per-search audit logs,
    figure provenance, etc.) can see which layer fired. The metadata
    lookup at the top of this function still uses EuropePMC's search
    API — that endpoint is independent of the fulltext mirror and
    remains reliable.
    """
    cleaned = pmcid.strip().upper()
    if not cleaned.startswith("PMC"):
        cleaned = f"PMC{cleaned}"
    if not re.fullmatch(r"PMC\d+", cleaned):
        raise ValueError(f"unrecognized pmcid {pmcid!r}; expected 'PMC' + digits")

    base: Paper | None = None
    try:
        metadata_payload = europepmc_search(
            http=http, query=f"PMCID:{cleaned}", page_size=1
        )
        hits = (metadata_payload.get("resultList") or {}).get("result") or []
        if hits:
            base = paper_from_europepmc(
                hits[0], retraction_index=retraction_index, topic_tagger=topic_tagger
            )
    except Exception as exc:  # noqa: BLE001
        logger.warning(
            "Europe PMC metadata lookup failed for %s; trying NCBI PMC efetch: %s",
            cleaned,
            exc,
        )

    sections: list[PaperSection] = []
    truncated_section_names: list[str] = []
    fulltext_source: Literal["europepmc", "ncbi", "abstract_only"] = "abstract_only"

    # Layer 1: NCBI efetch (preferred — authoritative source).
    ncbi_xml = _fetch_fulltext_xml_ncbi(http, cleaned)
    if ncbi_xml is not None:
        if base is None:
            base = paper_from_ncbi_pmc_xml(
                ncbi_xml,
                pmcid=cleaned,
                retraction_index=retraction_index,
                topic_tagger=topic_tagger,
            )
        sections, truncated_section_names = parse_jats_sections(ncbi_xml)
        if sections:
            fulltext_source = "ncbi"

    # Layer 2: EuropePMC fullTextXML — used when NCBI returned nothing usable.
    if fulltext_source == "abstract_only":
        if base is None:
            try:
                metadata_payload = europepmc_search(
                    http=http, query=f"PMCID:{cleaned}", page_size=1
                )
                hits = (metadata_payload.get("resultList") or {}).get("result") or []
            except Exception as exc:  # noqa: BLE001
                raise LookupError(
                    f"{cleaned} not found via Europe PMC metadata or NCBI PMC efetch"
                ) from exc
            if not hits:
                raise LookupError(
                    f"{cleaned} not found in Europe PMC search or NCBI PMC efetch"
                )
            base = paper_from_europepmc(
                hits[0], retraction_index=retraction_index, topic_tagger=topic_tagger
            )
        epmc_xml = _fetch_fulltext_xml_europepmc(http, cleaned)
        if epmc_xml is not None:
            sections, truncated_section_names = parse_jats_sections(epmc_xml)
            if sections:
                fulltext_source = "europepmc"

    # Layer 3: abstract-only — sections stays [], fulltext_source records degrade.
    if base is None:
        raise LookupError(
            f"{cleaned} not found in Europe PMC search or NCBI PMC efetch"
        )
    if topic_tagger is not None:
        full_text_for_tags = (
            (base.abstract or "") + "\n" + "\n".join(s.text for s in sections)
        )
        base.topic_tags = topic_tagger(full_text_for_tags, base.title)
    base.sections = sections
    base.truncated_sections = truncated_section_names
    base.fulltext_fetch_source = fulltext_source
    return base


# ---------------------------------------------------------------------------
# Fulltext-source helpers (NCBI = layer 1, EuropePMC = layer 2)
# ---------------------------------------------------------------------------


def _fetch_fulltext_xml_europepmc(http: CachedHTTP, pmcid: str) -> str | None:
    """Layer 2 of the fulltext chain (fallback when NCBI fails).

    Returns the raw JATS XML on success, ``None`` on any recoverable
    HTTP failure (4xx / 5xx). Non-HTTP errors (network failures,
    timeouts) also degrade to ``None`` — they trip Layer 3
    (abstract-only).
    """
    try:
        return http.get_text(
            EUROPEPMC_FULLTEXT.format(pmcid=pmcid),
            source="europepmc_fulltext",
            ttl_days=FULLTEXT_TTL,
        )
    except httpx.HTTPStatusError as exc:
        logger.info(
            "EuropePMC fullTextXML returned %s for %s; degrading to abstract-only",
            exc.response.status_code,
            pmcid,
        )
        return None
    except httpx.RequestError as exc:
        logger.warning(
            "EuropePMC fullTextXML request error for %s: %s; degrading to abstract-only",
            pmcid,
            exc,
        )
        return None


def _fetch_fulltext_xml_ncbi(http: CachedHTTP, pmcid: str) -> str | None:
    """Layer 1 of the fulltext chain (preferred — authoritative PMC source).

    Hits NCBI E-utilities ``efetch.fcgi?db=pmc&rettype=xml``. Strips the
    ``PMC`` prefix per the efetch contract. Returns the JATS XML on
    success, or ``None`` if NCBI 404s, times out, 5xx's, or returns an
    empty ``<pmc-articleset/>`` (NCBI's stand-in for "article not
    accessible via this endpoint"). Same JATS schema as EuropePMC so
    ``parse_jats_sections`` works unchanged. When NCBI fails, the
    caller falls through to Layer 2 (EuropePMC) and Layer 3
    (abstract-only).
    """
    numeric = pmcid.removeprefix("PMC")
    params: dict[str, Any] = {
        "db": "pmc",
        "id": numeric,
        "rettype": "xml",
    }
    # NCBI lifts the request cap when an api_key is presented. The helper
    # rotates through NCBI_API_KEYS when a collaborator key pool is configured.
    add_ncbi_api_key_param(params)
    try:
        xml_text = http.get_text(
            NCBI_PMC_EFETCH,
            source="ncbi_pmc_efetch",
            ttl_days=FULLTEXT_TTL,
            params=params,
        )
    except httpx.HTTPStatusError as exc:
        logger.info(
            "NCBI efetch returned %s for %s; degrading to abstract-only",
            exc.response.status_code,
            pmcid,
        )
        return None
    except httpx.RequestError as exc:
        logger.warning(
            "NCBI efetch request error for %s: %s; degrading to abstract-only",
            pmcid,
            exc,
        )
        return None

    if _is_empty_pmc_articleset(xml_text):
        logger.info(
            "NCBI efetch returned empty pmc-articleset for %s; degrading to abstract-only",
            pmcid,
        )
        return None
    return xml_text


def _dedupe_pmids(pmids: Sequence[int | str]) -> list[int]:
    out: list[int] = []
    seen: set[int] = set()
    for raw in pmids:
        try:
            pmid = int(raw)
        except TypeError, ValueError:
            continue
        if pmid in seen:
            continue
        seen.add(pmid)
        out.append(pmid)
    return out


def _pubmed_term_from_europepmc_query(query: str) -> str:
    """Remove Europe-PMC-only syntax from a fieldless query string."""

    term = re.sub(r"\s+AND\s+SRC:MED\b", "", query, flags=re.IGNORECASE)
    term = re.sub(r"\bSRC:MED\s+AND\s+", "", term, flags=re.IGNORECASE)
    term = re.sub(r"\bSRC:MED\b", "", term, flags=re.IGNORECASE)
    return " ".join(term.split())


def _ncbi_pubmed_fetch_by_pmids(
    *,
    http: CachedHTTP,
    pmids: Sequence[int],
    retraction_index: RetractionIndex,
    topic_tagger: TopicTagger | None = None,
) -> list[Paper]:
    """Resolve PMIDs via NCBI PubMed efetch XML."""

    clean_pmids = _dedupe_pmids(pmids)
    if not clean_pmids:
        return []
    params: dict[str, Any] = {
        "db": "pubmed",
        "id": ",".join(str(p) for p in clean_pmids),
        "retmode": "xml",
    }
    add_ncbi_api_key_param(params)
    try:
        xml_text = http.get_text(
            NCBI_PUBMED_EFETCH,
            source="ncbi_pubmed_efetch",
            ttl_days=EUROPEPMC_TTL,
            params=params,
        )
    except Exception as exc:  # noqa: BLE001
        logger.warning(
            "NCBI PubMed efetch failed for %d PMIDs: %s", len(clean_pmids), exc
        )
        return []

    try:
        root = ET.fromstring(xml_text)
    except ET.ParseError as exc:
        logger.warning("NCBI PubMed efetch XML parse failed: %s", exc)
        return []

    papers: list[Paper] = []
    for article in root.findall(".//PubmedArticle"):
        try:
            papers.append(
                paper_from_ncbi_pubmed_article(
                    article,
                    retraction_index=retraction_index,
                    topic_tagger=topic_tagger,
                )
            )
        except LookupError as exc:
            logger.info("Skipping malformed NCBI PubMed article record: %s", exc)
    by_pmid = {p.pmid: p for p in papers}
    return [by_pmid[p] for p in clean_pmids if p in by_pmid]


__all__ = [
    "EUROPEPMC_TTL",
    "FULLTEXT_TTL",
    "DEFAULT_PAGE_SIZE",
    "FULLTEXT_TOKEN_CAP",
    "FULLTEXT_CHAR_CAP",
    "EUROPEPMC_SEARCH",
    "EUROPEPMC_FULLTEXT",
    "NCBI_PMC_EFETCH",
    "NCBI_PUBMED_ESEARCH",
    "NCBI_PUBMED_EFETCH",
    "SectionName",
    "TopicTagger",
    "europepmc_search",
    "europepmc_bulk_by_pmid",
    "ncbi_pubmed_search",
    "fetch_fulltext",
    "paper_from_europepmc",
    "papers_from_europepmc_records",
    "paper_from_ncbi_pubmed_article",
    "paper_from_ncbi_pmc_xml",
    "classify_publication_type",
    "check_retraction",
    "parse_jats_sections",
]
