"""Tier-3 body recovery: arXiv/ar5iv HTML and DataCite landing-page PDF helpers.

Extracted from :mod:`accessible_surfaceome.agents.plan_trim_select.abstract_triage`.
"""

from __future__ import annotations

import logging
import re
from collections.abc import Callable
from dataclasses import dataclass, field
from urllib.parse import urljoin

from accessible_surfaceome.agents.plan_trim_select._triage_types import (
    _paper_source_id,
)
from accessible_surfaceome.agents.plan_trim_select._triage_unpaywall import (
    _MAX_PDF_LOCATIONS,
    _PDF_COURTESY_INTERVAL_MS,
)
from accessible_surfaceome.tools._shared.http import CachedHTTP
from accessible_surfaceome.tools._shared.models import (
    EvidenceClaimDraft,
    Paper,
    PaperSection,
)
from accessible_surfaceome.tools.evidence_retrieval import extract_paper_drafts

logger = logging.getLogger(__name__)

_DATACITE_API = "https://api.datacite.org/dois"
_DATACITE_PDF_MAX_BYTES = 80 * 1024 * 1024

_CITATION_PDF_URL_NAME_FIRST = re.compile(
    r"""<meta\s+[^>]*?\bname\s*=\s*["']citation_pdf_url["']"""
    r"""[^>]*?\bcontent\s*=\s*["']([^"']+)["']""",
    re.IGNORECASE,
)
_CITATION_PDF_URL_CONTENT_FIRST = re.compile(
    r"""<meta\s+[^>]*?\bcontent\s*=\s*["']([^"']+)["']"""
    r"""[^>]*?\bname\s*=\s*["']citation_pdf_url["']""",
    re.IGNORECASE,
)

_ARXIV_DOI_PREFIX = "10.48550/arxiv."
_AR5IV_HTML_BASE = "https://ar5iv.org/html"
_AR5IV_SECTION_RE = re.compile(
    r'<section\b[^>]*\bclass="[^"]*\bltx_section\b[^"]*"[^>]*>(.*?)</section>',
    re.DOTALL | re.IGNORECASE,
)
_AR5IV_TITLE_RE = re.compile(
    r'<h[1-6]\b[^>]*\bclass="[^"]*\bltx_title\b[^"]*"[^>]*>(.*?)</h[1-6]>',
    re.DOTALL | re.IGNORECASE,
)
_AR5IV_TAG_STRIP_RE = re.compile(r"<[^>]+>")
_AR5IV_WHITESPACE_RE = re.compile(r"\s+")
_AR5IV_LEADING_NUMBER_RE = re.compile(r"^\s*\d+(\.\d+)*\.?\s+")


def _arxiv_pdf_url_from_doi(doi: str | None) -> str | None:
    """Return the deterministic arXiv PDF URL for a DataCite arXiv DOI, or ``None``."""
    if not doi:
        return None
    lower = doi.lower().strip().lstrip("/")
    if not lower.startswith(_ARXIV_DOI_PREFIX):
        return None
    arxiv_id = lower.removeprefix(_ARXIV_DOI_PREFIX)
    if not arxiv_id:
        return None
    return f"https://arxiv.org/pdf/{arxiv_id}"


def _arxiv_id_from_doi(doi: str | None) -> str | None:
    """Return just the arXiv identifier from a DataCite arXiv DOI, or ``None``."""
    if not doi:
        return None
    lower = doi.lower().strip().lstrip("/")
    if not lower.startswith(_ARXIV_DOI_PREFIX):
        return None
    arxiv_id = lower.removeprefix(_ARXIV_DOI_PREFIX)
    return arxiv_id or None


def _normalize_ar5iv_heading(title: str) -> str:
    """Lowercase + drop leading section number for heading-map lookup."""
    return _AR5IV_LEADING_NUMBER_RE.sub("", (title or "").strip()).strip().lower()


def _ar5iv_strip(html: str) -> str:
    """Strip tags + collapse whitespace from an ar5iv HTML fragment."""
    return _AR5IV_WHITESPACE_RE.sub(" ", _AR5IV_TAG_STRIP_RE.sub(" ", html)).strip()


def _fetch_arxiv_html_sections(
    arxiv_id: str, *, http: CachedHTTP
) -> list[PaperSection] | None:
    """Fetch the ar5iv HTML rendition of an arXiv paper and parse into sections."""
    url = f"{_AR5IV_HTML_BASE}/{arxiv_id}"
    try:
        html = http.get_text(url, source="arxiv_html", ttl_days=30)
    except Exception as exc:  # noqa: BLE001
        logger.info("ar5iv fetch failed for arXiv:%s: %s", arxiv_id, exc)
        return None
    if not html:
        return None
    section_blocks = _AR5IV_SECTION_RE.findall(html)
    if not section_blocks:
        logger.info(
            "ar5iv has no ltx_section blocks for arXiv:%s (stub page)", arxiv_id
        )
        return None
    from accessible_surfaceome.agents.plan_trim_select.pdf_parse import (
        _HEADING_TO_SECTION,
    )

    sections: list[PaperSection] = []
    for block in section_blocks:
        title_match = _AR5IV_TITLE_RE.search(block)
        raw_title = _ar5iv_strip(title_match.group(1)) if title_match else ""
        body_html = _AR5IV_TITLE_RE.sub("", block, count=1) if title_match else block
        body = _ar5iv_strip(body_html)
        if not body:
            continue
        section_name = _HEADING_TO_SECTION.get(
            _normalize_ar5iv_heading(raw_title), "results"
        )
        sections.append(PaperSection(name=section_name, text=body))
    return sections or None


def _extract_citation_pdf_url(html: str) -> str | None:
    """Return the ``citation_pdf_url`` from a Highwire-style HTML <head>, or None."""
    for pattern in (_CITATION_PDF_URL_NAME_FIRST, _CITATION_PDF_URL_CONTENT_FIRST):
        m = pattern.search(html)
        if m:
            return m.group(1)
    return None


@dataclass
class DataCiteMetadata:
    """Subset of DataCite ``data.attributes`` used to route a PDF fetch."""

    landing_url: str
    content_urls: list[str] = field(default_factory=list)
    license: str | None = None


def _lookup_datacite_metadata(doi: str, *, http: CachedHTTP) -> DataCiteMetadata | None:
    """Resolve DOI → DataCite metadata or ``None`` if absent."""
    if not doi:
        return None
    try:
        payload = http.get_json(
            f"{_DATACITE_API}/{doi.lstrip('/')}",
            source="datacite",
            ttl_days=90,
        )
    except Exception:  # noqa: BLE001
        return None
    if not isinstance(payload, dict):
        return None
    data = payload.get("data")
    if not isinstance(data, dict):
        return None
    attrs = data.get("attributes") or {}
    landing = attrs.get("url")
    if not isinstance(landing, str) or not landing:
        return None

    raw_content = attrs.get("contentUrl")
    content_urls: list[str] = []
    if isinstance(raw_content, str):
        content_urls = [raw_content]
    elif isinstance(raw_content, list):
        content_urls = [c for c in raw_content if isinstance(c, str) and c]

    rights_list = attrs.get("rightsList") or []
    license_str: str | None = None
    if isinstance(rights_list, list) and rights_list:
        first = rights_list[0]
        if isinstance(first, dict):
            ident = first.get("rightsIdentifier")
            if isinstance(ident, str) and ident:
                license_str = ident

    return DataCiteMetadata(
        landing_url=landing, content_urls=content_urls, license=license_str
    )


def fetch_body_via_datacite_landing(
    paper: Paper,
    *,
    http: CachedHTTP,
    parse_pdf_fn: Callable[[bytes], list[PaperSection]],
) -> tuple[list[EvidenceClaimDraft], str | None]:
    """Tier-3 body recovery: arXiv/ar5iv or DataCite landing → citation_pdf_url → PDF."""
    if not paper.doi:
        return [], None
    source_id = _paper_source_id(paper)
    if source_id == "UNKNOWN":
        return [], None

    def _try_pdf(pdf_url: str) -> list[EvidenceClaimDraft] | None:
        try:
            pdf_bytes = http.get_bytes(
                pdf_url,
                source="datacite_pdf",
                ttl_days=180,
                headers={"Accept": "application/pdf"},
                max_bytes=_DATACITE_PDF_MAX_BYTES,
                min_interval_ms=_PDF_COURTESY_INTERVAL_MS,
            )
        except Exception as exc:  # noqa: BLE001
            logger.info(
                "DataCite PDF fetch failed for %s at %s: %s",
                source_id,
                pdf_url,
                exc,
            )
            return None
        if b"%PDF" not in pdf_bytes[:1024]:
            logger.info("DataCite URL for %s was not a PDF: %s", source_id, pdf_url)
            return None
        sections = parse_pdf_fn(pdf_bytes)
        if not sections:
            return None
        return extract_paper_drafts(
            source_id=source_id, abstract=paper.abstract, sections=sections
        )

    arxiv_id = _arxiv_id_from_doi(paper.doi)
    arxiv_url: str | None = None
    if arxiv_id is not None:
        html_sections = _fetch_arxiv_html_sections(arxiv_id, http=http)
        if html_sections:
            drafts = extract_paper_drafts(
                source_id=source_id, abstract=paper.abstract, sections=html_sections
            )
            if drafts:
                return drafts, None
        arxiv_url = f"https://arxiv.org/pdf/{arxiv_id}"
        drafts = _try_pdf(arxiv_url)
        if drafts:
            return drafts, None

    meta = _lookup_datacite_metadata(paper.doi, http=http)
    if meta is None:
        return [], None

    candidates: list[str] = [u for u in meta.content_urls if ".pdf" in u.lower()]
    try:
        landing_html = http.get_text(
            meta.landing_url, source="datacite_landing", ttl_days=7
        )
    except Exception as exc:  # noqa: BLE001
        logger.info(
            "DataCite landing fetch failed for %s at %s: %s",
            source_id,
            meta.landing_url,
            exc,
        )
        landing_html = None

    if landing_html:
        meta_pdf = _extract_citation_pdf_url(landing_html)
        if meta_pdf:
            candidates.append(urljoin(meta.landing_url, meta_pdf))

    seen: set[str] = {arxiv_url} if arxiv_url else set()
    unique: list[str] = []
    for u in candidates:
        if u and u not in seen:
            seen.add(u)
            unique.append(u)

    for pdf_url in unique[:_MAX_PDF_LOCATIONS]:
        drafts = _try_pdf(pdf_url)
        if drafts:
            return drafts, meta.license
    return [], None
