"""NCBI eLink PMID→PMCID lookup and Unpaywall OA PDF recovery helpers.

Extracted from :mod:`accessible_surfaceome.agents.plan_trim_select.abstract_triage`.
"""

from __future__ import annotations

import logging
import os
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from accessible_surfaceome.agents.plan_trim_select._triage_types import (
    _paper_source_id,
)
from accessible_surfaceome.tools._shared.http import CachedHTTP
from accessible_surfaceome.tools._shared.models import (
    EvidenceClaimDraft,
    Paper,
    PaperSection,
)
from accessible_surfaceome.tools._shared.ncbi import add_ncbi_api_key_param
from accessible_surfaceome.tools.evidence_retrieval import extract_paper_drafts

logger = logging.getLogger(__name__)

_NCBI_ELINK = "https://eutils.ncbi.nlm.nih.gov/entrez/eutils/elink.fcgi"
_UNPAYWALL_API = "https://api.unpaywall.org/v2"
_DEFAULT_UNPAYWALL_EMAIL = "michael.smallegan@gmail.com"
_MAX_PDF_BYTES = 80 * 1024 * 1024
_MAX_PDF_LOCATIONS = 4
_PDF_COURTESY_INTERVAL_MS = 500.0


@dataclass
class UnpaywallLocation:
    """One OA location reported by Unpaywall."""

    url: str
    url_for_pdf: str | None
    url_for_landing_page: str | None
    host_type: str | None  # "publisher" or "repository"
    version: str | None  # "publishedVersion" | "acceptedVersion" | "submittedVersion"
    license: str | None
    has_pdf: bool


def _lookup_oa_via_unpaywall(
    doi: str, *, http: CachedHTTP, email: str
) -> list[UnpaywallLocation]:
    """Resolve DOI → OA locations via Unpaywall (90-day cache)."""
    if not doi:
        return []
    try:
        payload = http.get_json(
            f"{_UNPAYWALL_API}/{doi.lstrip('/')}",
            source="unpaywall",
            ttl_days=90,
            params={"email": email},
        )
    except Exception:  # noqa: BLE001
        return []

    if not payload.get("is_oa"):
        return []

    locations: list[UnpaywallLocation] = []
    for loc in payload.get("oa_locations") or []:
        locations.append(
            UnpaywallLocation(
                url=loc.get("url") or "",
                url_for_pdf=loc.get("url_for_pdf"),
                url_for_landing_page=loc.get("url_for_landing_page"),
                host_type=loc.get("host_type"),
                version=loc.get("version"),
                license=loc.get("license"),
                has_pdf=bool(loc.get("url_for_pdf")),
            )
        )
    return locations


def _rank_pdf_urls(locations: list[UnpaywallLocation]) -> list[str]:
    """All distinct OA PDF URLs, best-quality first."""

    def rank(loc: UnpaywallLocation) -> tuple[int, int]:
        published = 1 if loc.version == "publishedVersion" else 0
        publisher = 1 if loc.host_type == "publisher" else 0
        return (published, publisher)

    out: list[str] = []
    seen: set[str] = set()
    for loc in sorted(
        [loc for loc in locations if loc.url_for_pdf], key=rank, reverse=True
    ):
        url = loc.url_for_pdf
        if url and url not in seen:
            seen.add(url)
            out.append(url)
    return out


def _pick_best_pdf_url(locations: list[UnpaywallLocation]) -> str | None:
    """The single best OA PDF URL (top of :func:`_rank_pdf_urls`), or ``None``."""
    urls = _rank_pdf_urls(locations)
    return urls[0] if urls else None


def _lookup_pmcids_for_pmids(pmids: list[int], *, http: CachedHTTP) -> dict[int, str]:
    """Resolve multiple PMID → PMCID links via one NCBI eLink request."""
    unique_pmids = sorted({int(p) for p in pmids if p})
    if not unique_pmids:
        return {}
    params: dict[str, Any] = {
        "dbfrom": "pubmed",
        "db": "pmc",
        "id": ",".join(str(p) for p in unique_pmids),
        "linkname": "pubmed_pmc",
        "retmode": "json",
    }
    add_ncbi_api_key_param(params)
    try:
        payload = http.get_json(
            _NCBI_ELINK,
            source="ncbi",
            ttl_days=90,
            params=params,
        )
    except Exception:  # noqa: BLE001
        return {}

    out: dict[int, str] = {}
    linksets = payload.get("linksets") or []
    for ls in linksets:
        ids = ls.get("ids") or []
        try:
            src_pmid = int(ids[0]) if ids else None
        except TypeError, ValueError:
            src_pmid = None
        if src_pmid is None:
            continue
        for ldb in ls.get("linksetdbs") or []:
            if ldb.get("dbto") != "pmc":
                continue
            links = ldb.get("links") or []
            if links:
                out[src_pmid] = f"PMC{links[0]}"
                break
    return out


def fetch_body_via_unpaywall_pdf(
    paper: Paper,
    *,
    http: CachedHTTP,
    parse_pdf_fn: Callable[[bytes], list[PaperSection]],
) -> tuple[list[EvidenceClaimDraft], str | None]:
    """Fetch the paper's OA PDF via Unpaywall and parse it into body drafts."""
    if not paper.doi:
        return [], None
    source_id = _paper_source_id(paper)
    if source_id == "UNKNOWN":
        return [], None

    email = os.environ.get("UNPAYWALL_EMAIL") or _DEFAULT_UNPAYWALL_EMAIL
    locations = _lookup_oa_via_unpaywall(paper.doi, http=http, email=email)
    license_by_url = {
        loc.url_for_pdf: loc.license for loc in locations if loc.url_for_pdf
    }
    pdf_urls = _rank_pdf_urls(locations)[:_MAX_PDF_LOCATIONS]

    for pdf_url in pdf_urls:
        try:
            pdf_bytes = http.get_bytes(
                pdf_url,
                source="unpaywall_pdf",
                ttl_days=180,
                headers={"Accept": "application/pdf"},
                max_bytes=_MAX_PDF_BYTES,
                min_interval_ms=_PDF_COURTESY_INTERVAL_MS,
            )
        except Exception as exc:  # noqa: BLE001
            logger.info(
                "Unpaywall PDF fetch failed for %s at %s: %s",
                source_id,
                pdf_url,
                exc,
            )
            continue
        if b"%PDF" not in pdf_bytes[:1024]:
            logger.info("Unpaywall URL for %s was not a PDF: %s", source_id, pdf_url)
            continue
        sections = parse_pdf_fn(pdf_bytes)
        if not sections:
            continue
        oa_license = license_by_url.get(pdf_url)
        if not oa_license or "nc" in oa_license or "nd" in oa_license:
            logger.info(
                "Unpaywall PDF for %s used a restricted/unknown OA license: %r (%s)",
                source_id,
                oa_license,
                pdf_url,
            )
        return (
            extract_paper_drafts(
                source_id=source_id, abstract=paper.abstract, sections=sections
            ),
            oa_license,
        )
    return [], None
