"""Paper construction, metadata extraction, and retraction classification helpers."""

from __future__ import annotations

import logging
import re
import xml.etree.ElementTree as ET
from collections.abc import Callable, Sequence
from datetime import UTC, datetime
from typing import Any

from .models import Paper, PublicationType, TopicAnchor
from .retraction_watch import RetractionIndex

logger = logging.getLogger(__name__)

# Callable signature: ``(*texts) -> list[TopicAnchor]``. ``gene_literature``
# passes its own ``_detect_topic_tags`` to keep the anchor vocabulary in
# that module; other callers can pass ``None`` to skip tagging.
TopicTagger = Callable[..., list[TopicAnchor]]


def paper_from_europepmc(
    record: dict[str, Any],
    *,
    retraction_index: RetractionIndex,
    topic_tagger: TopicTagger | None = None,
) -> Paper:
    pmid_raw = record.get("pmid") or record.get("id")
    if pmid_raw is None:
        raise LookupError("Europe PMC record missing pmid/id")
    try:
        pmid = int(pmid_raw)
    except (TypeError, ValueError) as exc:
        raise LookupError(
            f"non-integer PMID in Europe PMC record: {pmid_raw!r}"
        ) from exc

    pmcid = record.get("pmcid") or None
    doi = record.get("doi") or None
    year = _safe_int(record.get("pubYear"))
    title = (record.get("title") or "").rstrip(".")
    abstract = record.get("abstractText") or None
    journal = record.get("journalTitle") or None
    pub_type_list = (record.get("pubTypeList") or {}).get("pubType") or []
    if isinstance(pub_type_list, str):
        pub_type_list = [pub_type_list]

    publication_type = classify_publication_type(pub_type_list)
    is_review = (
        any("review" in p.lower() for p in pub_type_list)
        or publication_type == "review"
    )
    is_retracted, retraction_checked_at = check_retraction(
        pub_type_list, pmid=pmid, doi=doi, index=retraction_index
    )
    is_pmc_oa = (record.get("isOpenAccess") or "N") == "Y" and bool(pmcid)
    authors = _extract_authors(record)

    topic_tags: list[TopicAnchor] = []
    if topic_tagger is not None:
        topic_tags = topic_tagger(abstract or "", title)

    return Paper(
        pmid=pmid,
        pmc_id=pmcid,
        doi=doi,
        year=year,
        journal=journal,
        title=title,
        abstract=abstract,
        authors=authors,
        publication_type=publication_type,
        is_review=is_review,
        is_retracted=is_retracted,
        retraction_checked_at=retraction_checked_at,
        is_pmc_oa=is_pmc_oa,
        topic_tags=topic_tags,
    )


def papers_from_europepmc_records(
    records: Sequence[dict[str, Any]],
    *,
    retraction_index: RetractionIndex,
    topic_tagger: TopicTagger | None = None,
    context: str,
) -> list[Paper]:
    """Convert a Europe PMC result page, skipping records without PMIDs.

    Discovery searches intentionally include ``SRC:PPR`` for recall, but PPR
    records use Europe PMC preprint IDs such as ``PPR123`` rather than numeric
    PMIDs. The current downstream ``Paper`` contract is PMID-keyed, so one PPR
    hit must not poison the whole result page and force NCBI fallback.
    """
    papers: list[Paper] = []
    skipped = 0
    for record in records:
        try:
            papers.append(
                paper_from_europepmc(
                    record,
                    retraction_index=retraction_index,
                    topic_tagger=topic_tagger,
                )
            )
        except LookupError as exc:
            skipped += 1
            logger.debug("Skipping Europe PMC record in %s: %s", context, exc)
    if skipped:
        logger.info(
            "Skipped %d Europe PMC records without numeric PMIDs in %s",
            skipped,
            context,
        )
    return papers


def paper_from_ncbi_pubmed_article(
    article: ET.Element,
    *,
    retraction_index: RetractionIndex,
    topic_tagger: TopicTagger | None = None,
) -> Paper:
    """Build :class:`Paper` from one NCBI PubMed efetch ``PubmedArticle``."""

    pmid_text = _first_text(article, ".//MedlineCitation/PMID") or _first_text(
        article, ".//PMID"
    )
    pmid = _safe_int(pmid_text)
    if pmid is None:
        raise LookupError("NCBI PubMed record missing integer PMID")

    article_ids = {
        (el.attrib.get("IdType") or "").lower(): _node_text(el)
        for el in article.findall(".//PubmedData/ArticleIdList/ArticleId")
    }
    pmcid = article_ids.get("pmc") or None
    doi = article_ids.get("doi") or None
    title = _node_text(article.find(".//ArticleTitle")).rstrip(".")
    abstract = _abstract_from_pubmed_article(article)
    journal = _first_text(article, ".//Journal/Title")
    year = _year_from_pubmed_article(article)
    pub_types = [
        _node_text(el)
        for el in article.findall(".//PublicationTypeList/PublicationType")
        if _node_text(el)
    ]
    publication_type = classify_publication_type(pub_types)
    is_review = (
        any("review" in p.lower() for p in pub_types) or publication_type == "review"
    )
    is_retracted, retraction_checked_at = check_retraction(
        pub_types, pmid=pmid, doi=doi, index=retraction_index
    )
    authors = _authors_from_pubmed_article(article)
    topic_tags: list[TopicAnchor] = []
    if topic_tagger is not None:
        topic_tags = topic_tagger(abstract or "", title)

    return Paper(
        pmid=pmid,
        pmc_id=pmcid,
        doi=doi,
        year=year,
        journal=journal,
        title=title,
        abstract=abstract,
        authors=authors,
        publication_type=publication_type,
        is_review=is_review,
        is_retracted=is_retracted,
        retraction_checked_at=retraction_checked_at,
        is_pmc_oa=bool(pmcid),
        topic_tags=topic_tags,
    )


def paper_from_ncbi_pmc_xml(
    xml_text: str,
    *,
    pmcid: str,
    retraction_index: RetractionIndex,
    topic_tagger: TopicTagger | None = None,
) -> Paper:
    """Build :class:`Paper` from NCBI PMC JATS XML."""

    try:
        root = ET.fromstring(xml_text)
    except ET.ParseError as exc:
        raise LookupError(f"NCBI PMC XML parse failed for {pmcid}: {exc}") from exc
    article = root.find(".//article") if root.tag == "pmc-articleset" else root
    if article is None:
        raise LookupError(f"NCBI PMC XML for {pmcid} did not contain an article")

    meta = article.find(".//article-meta")
    if meta is None:
        raise LookupError(f"NCBI PMC XML for {pmcid} missing article-meta")

    article_ids = {
        (el.attrib.get("pub-id-type") or "").lower(): _node_text(el)
        for el in meta.findall(".//article-id")
    }
    pmid = _safe_int(article_ids.get("pmid"))
    if pmid is None:
        raise LookupError(f"NCBI PMC XML for {pmcid} missing integer PMID")
    resolved_pmcid = article_ids.get("pmc") or pmcid
    if resolved_pmcid and not resolved_pmcid.upper().startswith("PMC"):
        resolved_pmcid = f"PMC{resolved_pmcid}"
    doi = article_ids.get("doi") or None
    title = _node_text(meta.find(".//title-group/article-title")).rstrip(".")
    abstract = _abstract_from_jats_meta(meta)
    journal = _node_text(article.find(".//journal-title-group/journal-title")) or None
    year = _year_from_jats_meta(meta)
    article_type = article.attrib.get("article-type") or ""
    pub_types = [article_type] if article_type else []
    publication_type = classify_publication_type(pub_types)
    is_review = publication_type == "review"
    is_retracted, retraction_checked_at = check_retraction(
        pub_types, pmid=pmid, doi=doi, index=retraction_index
    )
    authors = _authors_from_jats_meta(meta)
    topic_tags: list[TopicAnchor] = []
    if topic_tagger is not None:
        topic_tags = topic_tagger(abstract or "", title)

    return Paper(
        pmid=pmid,
        pmc_id=resolved_pmcid,
        doi=doi,
        year=year,
        journal=journal,
        title=title,
        abstract=abstract,
        authors=authors,
        publication_type=publication_type,
        is_review=is_review,
        is_retracted=is_retracted,
        retraction_checked_at=retraction_checked_at,
        is_pmc_oa=True,
        topic_tags=topic_tags,
    )


def _extract_authors(record: dict[str, Any]) -> list[str]:
    structured = (record.get("authorList") or {}).get("author") or []
    if structured:
        out: list[str] = []
        for a in structured:
            name = (a.get("fullName") or "").strip()
            if name:
                out.append(name)
        if out:
            return out
    raw = record.get("authorString") or ""
    return [a.strip().rstrip(".") for a in raw.split(",") if a.strip()]


def _first_text(root: ET.Element, path: str) -> str | None:
    return _node_text(root.find(path)) or None


def _node_text(node: ET.Element | None) -> str:
    if node is None:
        return ""
    return " ".join(" ".join(node.itertext()).split())


def _abstract_from_pubmed_article(article: ET.Element) -> str | None:
    chunks = [
        _node_text(el)
        for el in article.findall(".//Abstract/AbstractText")
        if _node_text(el)
    ]
    return " ".join(chunks).strip() or None


def _abstract_from_jats_meta(meta: ET.Element) -> str | None:
    chunks = [_node_text(p) for p in meta.findall(".//abstract//p") if _node_text(p)]
    if not chunks:
        abstract = meta.find(".//abstract")
        text = _node_text(abstract)
        return text or None
    return " ".join(chunks).strip() or None


def _year_from_pubmed_article(article: ET.Element) -> int | None:
    for path in (
        ".//Article/Journal/JournalIssue/PubDate/Year",
        ".//PubMedPubDate[@PubStatus='pubmed']/Year",
        ".//PubMedPubDate/Year",
    ):
        year = _safe_int(_first_text(article, path))
        if year is not None:
            return year
    medline_date = _first_text(
        article, ".//Article/Journal/JournalIssue/PubDate/MedlineDate"
    )
    if medline_date:
        match = re.search(r"\b(19|20)\d{2}\b", medline_date)
        if match:
            return int(match.group(0))
    return None


def _year_from_jats_meta(meta: ET.Element) -> int | None:
    for pub_date in meta.findall(".//pub-date"):
        year = _safe_int(_first_text(pub_date, "year"))
        if year is not None:
            return year
    return None


def _authors_from_pubmed_article(article: ET.Element) -> list[str]:
    out: list[str] = []
    for author in article.findall(".//AuthorList/Author"):
        collective = _first_text(author, "CollectiveName")
        if collective:
            out.append(collective)
            continue
        last = _first_text(author, "LastName")
        fore = _first_text(author, "ForeName") or _first_text(author, "Initials")
        if last and fore:
            out.append(f"{fore} {last}")
        elif last:
            out.append(last)
    return out


def _authors_from_jats_meta(meta: ET.Element) -> list[str]:
    out: list[str] = []
    for contrib in meta.findall(".//contrib-group/contrib"):
        if contrib.attrib.get("contrib-type") not in (None, "", "author"):
            continue
        collab = _first_text(contrib, "collab")
        if collab:
            out.append(collab)
            continue
        surname = _first_text(contrib, ".//surname")
        given = _first_text(contrib, ".//given-names")
        if surname and given:
            out.append(f"{given} {surname}")
        elif surname:
            out.append(surname)
    return out


def classify_publication_type(pub_types: list[str]) -> PublicationType:
    lower = [p.lower() for p in pub_types]
    if any("preprint" in p for p in lower):
        return "preprint"
    if any("meta-analysis" in p for p in lower):
        return "meta_analysis"
    if any(
        "review-article" == p or "systematic review" in p or "review" == p
        for p in lower
    ):
        return "review"
    if any("research-article" == p for p in lower):
        return "primary_research"
    if any("case-report" in p or "letter" in p or "editorial" in p for p in lower):
        return "other"
    return "other"


def check_retraction(
    pub_types: list[str],
    *,
    pmid: int | None = None,
    doi: str | None = None,
    index: RetractionIndex | None = None,
) -> tuple[bool, datetime]:
    now = datetime.now(UTC)
    for p in pub_types:
        lower = p.lower()
        if "retracted publication" in lower or "retraction of publication" in lower:
            return True, now
    if index is not None and index.is_retracted(pmid=pmid, doi=doi):
        return True, now
    return False, now


def _safe_int(value: Any) -> int | None:
    try:
        return int(value) if value is not None else None
    except TypeError, ValueError:
        return None
