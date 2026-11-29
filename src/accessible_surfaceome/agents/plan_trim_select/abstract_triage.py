"""Abstract triage — Haiku per-paper 3-way routing.

Sits between discovery (gene2pubmed / topic_search / recent_corpus +
evidence_retrieval in discover-only mode all return paper metadata)
and trim/select. For each discovered paper, makes a single Haiku call
against the abstract to decide:

  discard         → drop from pool
  keep_abstract   → add the abstract as preview clip(s) to the pool
  worth_fetching  → fetch the body (PMC native → PMID→PMCID eLink →
                    Unpaywall → DataCite), let it flow through normal
                    body-clip extraction; fall back to abstract clip(s)
                    if the body can't be retrieved
"""

from __future__ import annotations

import json
import logging
import re
import time
from collections import Counter
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from typing import Any, cast

from anthropic import Anthropic
from anthropic.types import TextBlock
from pydantic import ValidationError

from accessible_surfaceome.agents._support.api_retry import (
    messages_create_with_backoff,
)
from accessible_surfaceome.agents._support.payload import cached_system
from accessible_surfaceome.agents._support.pricing import (
    record_from_response,
)
from accessible_surfaceome.agents.plan_trim_select._triage_datacite import (
    _AR5IV_HTML_BASE as _AR5IV_HTML_BASE,
    _AR5IV_LEADING_NUMBER_RE as _AR5IV_LEADING_NUMBER_RE,
    _AR5IV_SECTION_RE as _AR5IV_SECTION_RE,
    _AR5IV_TAG_STRIP_RE as _AR5IV_TAG_STRIP_RE,
    _AR5IV_TITLE_RE as _AR5IV_TITLE_RE,
    _AR5IV_WHITESPACE_RE as _AR5IV_WHITESPACE_RE,
    _ARXIV_DOI_PREFIX as _ARXIV_DOI_PREFIX,
    _CITATION_PDF_URL_CONTENT_FIRST as _CITATION_PDF_URL_CONTENT_FIRST,
    _CITATION_PDF_URL_NAME_FIRST as _CITATION_PDF_URL_NAME_FIRST,
    _DATACITE_API as _DATACITE_API,
    _DATACITE_PDF_MAX_BYTES as _DATACITE_PDF_MAX_BYTES,
    DataCiteMetadata as DataCiteMetadata,
    _ar5iv_strip as _ar5iv_strip,
    _arxiv_id_from_doi as _arxiv_id_from_doi,
    _arxiv_pdf_url_from_doi as _arxiv_pdf_url_from_doi,
    _extract_citation_pdf_url as _extract_citation_pdf_url,
    _fetch_arxiv_html_sections as _fetch_arxiv_html_sections,
    _lookup_datacite_metadata as _lookup_datacite_metadata,
    _normalize_ar5iv_heading as _normalize_ar5iv_heading,
    fetch_body_via_datacite_landing,
)
from accessible_surfaceome.agents.plan_trim_select._triage_types import (
    _ABSTRACT_PERSIST_CAP as _ABSTRACT_PERSIST_CAP,
    _ABSTRACT_QUOTE_CAP as _ABSTRACT_QUOTE_CAP,
    TriageAction as TriageAction,
    TriageOutcome as TriageOutcome,
    _abstract_clips as _abstract_clips,
    _BodyFetch as _BodyFetch,
    _chunk_abstract as _chunk_abstract,
    _format_synonyms as _format_synonyms,
    _meta_kwargs as _meta_kwargs,
    _paper_source_id as _paper_source_id,
    paper_source_id as paper_source_id,
)
from accessible_surfaceome.agents.plan_trim_select._triage_unpaywall import (
    _DEFAULT_UNPAYWALL_EMAIL as _DEFAULT_UNPAYWALL_EMAIL,
    _MAX_PDF_BYTES as _MAX_PDF_BYTES,
    _MAX_PDF_LOCATIONS as _MAX_PDF_LOCATIONS,
    _NCBI_ELINK as _NCBI_ELINK,
    _PDF_COURTESY_INTERVAL_MS as _PDF_COURTESY_INTERVAL_MS,
    _UNPAYWALL_API as _UNPAYWALL_API,
    UnpaywallLocation as UnpaywallLocation,
    _lookup_oa_via_unpaywall as _lookup_oa_via_unpaywall,
    _lookup_pmcids_for_pmids as _lookup_pmcids_for_pmids,
    _pick_best_pdf_url as _pick_best_pdf_url,
    _rank_pdf_urls as _rank_pdf_urls,
    fetch_body_via_unpaywall_pdf,
)
from accessible_surfaceome.agents.plan_trim_select.pdf_parse import (
    parse_pdf_to_sections,
)
from accessible_surfaceome.agents.plan_trim_select.schemas import (
    AbstractTriageResponse,
)
from accessible_surfaceome.tools._shared.europepmc import fetch_fulltext
from accessible_surfaceome.tools._shared.http import CachedHTTP
from accessible_surfaceome.tools._shared.models import (
    EvidenceClaimDraft,
    IdentifierBundle,
    Paper,
)
from accessible_surfaceome.tools._shared.retraction_watch import RetractionIndex
from accessible_surfaceome.tools.evidence_retrieval import extract_paper_drafts

logger = logging.getLogger(__name__)

PROMPTS_DIR = Path(__file__).parent / "prompts"
ABSTRACT_TRIAGE_PROMPT_PATH = PROMPTS_DIR / "abstract_triage_system.md"

HAIKU_MODEL = "claude-haiku-4-5-20251001"
HAIKU_PRICING_KEY = "claude-haiku-4-5"
MAX_TOKENS_TRIAGE = 512
TRIAGE_CONCURRENCY = 10

_FENCED_JSON_RE = re.compile(r"```(?:json)?\s*(\{.*?\})\s*```", re.DOTALL)

_SCHEMA_JSON: str = json.dumps(AbstractTriageResponse.model_json_schema(), indent=2)
_SYSTEM_PROMPT_CACHED: str = ABSTRACT_TRIAGE_PROMPT_PATH.read_text().format(
    schema=_SCHEMA_JSON
)


def _build_user_message(
    *,
    gene: str,
    synonyms: str,
    paper_id: str,
    title: str,
    year: str,
    abstract: str,
) -> str:
    """Per-paper user message — the only thing that varies between calls."""
    return (
        f"Gene: {gene}\n"
        f"Synonyms: {synonyms}\n"
        f"Paper id: {paper_id}\n"
        f"Title: {title}\n"
        f"Year: {year}\n"
        f"\n"
        f"Abstract:\n"
        f"{abstract}"
    )


def _extract_json(text: str) -> dict[str, Any] | None:
    match = _FENCED_JSON_RE.search(text)
    if not match:
        return None
    try:
        return json.loads(match.group(1))
    except json.JSONDecodeError:
        return None


def triage_one_abstract(
    client: Anthropic,
    *,
    paper: Paper,
    gene: str,
    bundle: IdentifierBundle | None = None,
    prompt_template: str | None = None,
) -> TriageOutcome:
    """Single Haiku call to triage one paper's abstract."""
    if not paper.abstract or not paper.abstract.strip():
        return TriageOutcome(
            paper_id=_paper_source_id(paper),
            response=None,
            usage=None,
            elapsed_s=0.0,
            error="no abstract",
        )

    paper_id = _paper_source_id(paper)
    user_msg = _build_user_message(
        gene=gene,
        synonyms=_format_synonyms(bundle),
        paper_id=paper_id,
        title=paper.title or "(no title)",
        year=str(paper.year) if paper.year else "(unknown)",
        abstract=paper.abstract.strip(),
    )
    if prompt_template is not None:
        legacy_prompt = prompt_template.format(
            gene=gene,
            synonyms=_format_synonyms(bundle),
            paper_id=paper_id,
            title=paper.title or "(no title)",
            year=str(paper.year) if paper.year else "(unknown)",
            abstract=paper.abstract.strip(),
            schema=_SCHEMA_JSON,
        )
        create_kwargs: dict[str, Any] = {
            "model": HAIKU_MODEL,
            "max_tokens": MAX_TOKENS_TRIAGE,
            "messages": cast("Any", [{"role": "user", "content": legacy_prompt}]),
        }
    else:
        create_kwargs = {
            "model": HAIKU_MODEL,
            "max_tokens": MAX_TOKENS_TRIAGE,
            "system": cast("Any", cached_system(_SYSTEM_PROMPT_CACHED)),
            "messages": cast("Any", [{"role": "user", "content": user_msg}]),
        }

    t0 = time.perf_counter()
    try:
        resp = messages_create_with_backoff(client, **cast("Any", create_kwargs))
    except Exception as exc:  # noqa: BLE001
        return TriageOutcome(
            paper_id=paper_id,
            response=None,
            usage=None,
            elapsed_s=round(time.perf_counter() - t0, 3),
            error=f"{type(exc).__name__}: {exc}",
        )

    elapsed = round(time.perf_counter() - t0, 3)
    usage = record_from_response(resp.usage, HAIKU_PRICING_KEY, response=resp)
    text = "\n".join(b.text for b in resp.content if isinstance(b, TextBlock)).strip()
    raw = _extract_json(text)
    if raw is None:
        return TriageOutcome(
            paper_id=paper_id,
            response=None,
            usage=usage,
            elapsed_s=elapsed,
            error="no fenced JSON block in model output",
        )

    try:
        parsed = AbstractTriageResponse.model_validate(raw)
        parsed = parsed.model_copy(update={"paper_id": paper_id})
        return TriageOutcome(
            paper_id=paper_id, response=parsed, usage=usage, elapsed_s=elapsed
        )
    except ValidationError as exc:
        return TriageOutcome(
            paper_id=paper_id,
            response=None,
            usage=usage,
            elapsed_s=elapsed,
            error=f"schema validation: {exc}",
        )


def triage_abstracts(
    client: Anthropic,
    *,
    papers: list[Paper],
    gene: str,
    bundle: IdentifierBundle | None = None,
    concurrency: int = TRIAGE_CONCURRENCY,
) -> list[TriageOutcome]:
    """Fan out per-paper triage across ``concurrency`` threads."""
    if not papers:
        return []
    out: list[TriageOutcome] = []
    with ThreadPoolExecutor(max_workers=concurrency) as pool:
        futures = [
            pool.submit(
                triage_one_abstract,
                client,
                paper=p,
                gene=gene,
                bundle=bundle,
            )
            for p in papers
        ]
        for f in as_completed(futures):
            out.append(f.result())
    return out


# ---------------------------------------------------------------------------
# Body-fetch wrappers (bind module globals for monkeypatch compatibility)
# ---------------------------------------------------------------------------


def _lookup_pmcid_for_pmid(pmid: int, *, http: CachedHTTP) -> str | None:
    """Resolve PMID → PMCID via NCBI eLink ``pubmed_pmc`` linkname."""
    return _lookup_pmcids_for_pmids([pmid], http=http).get(pmid)


def _fetch_body_via_unpaywall_pdf(
    paper: Paper, *, http: CachedHTTP
) -> tuple[list[EvidenceClaimDraft], str | None]:
    return fetch_body_via_unpaywall_pdf(
        paper, http=http, parse_pdf_fn=parse_pdf_to_sections
    )


def _fetch_body_via_datacite_landing(
    paper: Paper, *, http: CachedHTTP
) -> tuple[list[EvidenceClaimDraft], str | None]:
    return fetch_body_via_datacite_landing(
        paper, http=http, parse_pdf_fn=parse_pdf_to_sections
    )


def _fetch_body_drafts(
    paper: Paper,
    *,
    http: CachedHTTP,
    retraction_index: RetractionIndex,
    pmcid_override: str | None = None,
    pmcid_lookup_done: bool = False,
) -> _BodyFetch:
    """Pull the full body for ``paper`` (PMC JATS → Unpaywall PDF → DataCite)."""
    pmcid = paper.pmc_id or pmcid_override
    if not pmcid and paper.pmid and not pmcid_lookup_done:
        pmcid = _lookup_pmcid_for_pmid(paper.pmid, http=http)
    if pmcid:
        try:
            body_paper = fetch_fulltext(
                http=http, pmcid=pmcid, retraction_index=retraction_index
            )
            if body_paper.sections:
                drafts = extract_paper_drafts(
                    source_id=f"PMC:{pmcid}",
                    abstract=body_paper.abstract,
                    sections=body_paper.sections,
                )
                if drafts:
                    return _BodyFetch(drafts=drafts, source="pmc_xml")
        except Exception as exc:  # noqa: BLE001
            logger.info(
                "PMC JATS fetch failed for PMC:%s (%s); trying Unpaywall", pmcid, exc
            )

    pdf_drafts, oa_license = _fetch_body_via_unpaywall_pdf(paper, http=http)
    if pdf_drafts:
        return _BodyFetch(
            drafts=pdf_drafts, source="unpaywall_pdf", oa_license=oa_license
        )

    dc_drafts, dc_license = _fetch_body_via_datacite_landing(paper, http=http)
    if dc_drafts:
        return _BodyFetch(
            drafts=dc_drafts, source="datacite_pdf", oa_license=dc_license
        )

    raise ValueError(
        f"no body for {_paper_source_id(paper)}: no PMC JATS, no Unpaywall "
        f"OA PDF, and no DataCite landing (DOI:{paper.doi or '—'})"
    )


def _prefetch_worth_fetching_bodies(
    outcomes: list[TriageOutcome],
    papers_by_id: dict[str, Paper],
    *,
    http: CachedHTTP,
    retraction_index: RetractionIndex,
    fetch_concurrency: int,
) -> dict[str, _BodyFetch | Exception]:
    """Batch-resolve PMCIDs and fetch full-text bodies in parallel."""
    to_fetch: list[tuple[TriageOutcome, Paper]] = []
    for o in outcomes:
        if o.response is None or o.response.decision != "worth_fetching":
            continue
        paper = papers_by_id.get(o.paper_id)
        if paper is not None:
            to_fetch.append((o, paper))

    fetched: dict[str, _BodyFetch | Exception] = {}
    if not to_fetch:
        return fetched
    pmids_needing_pmcid = [p.pmid for _, p in to_fetch if p.pmid and not p.pmc_id]
    pmcid_by_pmid = _lookup_pmcids_for_pmids(pmids_needing_pmcid, http=http)
    with ThreadPoolExecutor(max_workers=fetch_concurrency) as ex:
        futures = {
            ex.submit(
                _fetch_body_drafts,
                p,
                http=http,
                retraction_index=retraction_index,
                pmcid_override=pmcid_by_pmid.get(p.pmid),
                pmcid_lookup_done=bool(p.pmid and not p.pmc_id),
            ): o.paper_id
            for o, p in to_fetch
        }
        for f in as_completed(futures):
            pid = futures[f]
            try:
                fetched[pid] = f.result()
            except Exception as exc:  # noqa: BLE001
                fetched[pid] = exc
    return fetched


def _apply_single_outcome(
    o: TriageOutcome,
    paper: Paper | None,
    fetched: dict[str, _BodyFetch | Exception],
    *,
    pool: dict[str, EvidenceClaimDraft],
    by_source: dict[str, list[EvidenceClaimDraft]],
    add_to_pool_fn: Any,
) -> TriageAction | None:
    """Apply one triage outcome on the main thread and return its ``TriageAction``."""
    if paper is None:
        return TriageAction(
            paper_id=o.paper_id, decision="error", fetch_error="paper not in inventory"
        )
    if o.response is None:
        return TriageAction(
            paper_id=o.paper_id,
            decision="error",
            fetch_error=o.error,
            **_meta_kwargs(paper),
        )

    decision = o.response.decision
    if decision == "discard":
        return TriageAction(
            paper_id=o.paper_id, decision="discard", **_meta_kwargs(paper)
        )
    if decision == "keep_abstract":
        clips = _abstract_clips(paper)
        for clip in clips:
            add_to_pool_fn(clip, pool, by_source)
        return TriageAction(
            paper_id=o.paper_id,
            decision="keep_abstract",
            drafts_added=len(clips),
            fetch_error=None if clips else "no abstract text to clip",
            **_meta_kwargs(paper),
        )
    if decision == "worth_fetching":
        result = fetched.get(o.paper_id)
        if isinstance(result, _BodyFetch) and result.drafts:
            for d in result.drafts:
                add_to_pool_fn(d, pool, by_source)
            return TriageAction(
                paper_id=o.paper_id,
                decision="worth_fetching",
                drafts_added=len(result.drafts),
                fetched_body=True,
                fetch_source=result.source,
                fetch_license=result.oa_license,
                **_meta_kwargs(paper),
            )
        if isinstance(result, Exception):
            fetch_error = f"{type(result).__name__}: {result}"
        elif isinstance(result, _BodyFetch):
            fetch_error = "fetched body yielded zero clips"
        else:
            fetch_error = "unknown fetch result"
        clips = _abstract_clips(paper)
        for clip in clips:
            add_to_pool_fn(clip, pool, by_source)
        return TriageAction(
            paper_id=o.paper_id,
            decision="worth_fetching",
            drafts_added=len(clips),
            fetched_body=False,
            fetch_error=fetch_error,
            fell_back_to_abstract=len(clips) > 0,
            **_meta_kwargs(paper),
        )
    return None


def apply_triage_outcomes(
    outcomes: list[TriageOutcome],
    papers_by_id: dict[str, Paper],
    *,
    pool: dict[str, EvidenceClaimDraft],
    by_source: dict[str, list[EvidenceClaimDraft]],
    http: CachedHTTP,
    retraction_index: RetractionIndex,
    add_to_pool_fn: Any,
    fetch_concurrency: int = 5,
) -> list[TriageAction]:
    """Apply all triage outcomes (parallel body fetch + main-thread pool updates)."""
    fetched = _prefetch_worth_fetching_bodies(
        outcomes,
        papers_by_id,
        http=http,
        retraction_index=retraction_index,
        fetch_concurrency=fetch_concurrency,
    )
    actions: list[TriageAction] = []
    for o in outcomes:
        action = _apply_single_outcome(
            o,
            papers_by_id.get(o.paper_id),
            fetched,
            pool=pool,
            by_source=by_source,
            add_to_pool_fn=add_to_pool_fn,
        )
        if action is not None:
            actions.append(action)

    wf = [a for a in actions if a.decision == "worth_fetching"]
    if wf:
        by_src = Counter(a.fetch_source for a in wf if a.fetched_body)
        fell_back = sum(1 for a in wf if not a.fetched_body)
        logger.info(
            "triage body fetch: %d worth_fetching → pmc_xml=%d unpaywall_pdf=%d "
            "datacite_pdf=%d fell_back=%d",
            len(wf),
            by_src.get("pmc_xml", 0),
            by_src.get("unpaywall_pdf", 0),
            by_src.get("datacite_pdf", 0),
            fell_back,
        )
    return actions


__all__ = [
    "TriageOutcome",
    "TriageAction",
    "triage_one_abstract",
    "triage_abstracts",
    "apply_triage_outcomes",
    "paper_source_id",
    "ABSTRACT_TRIAGE_PROMPT_PATH",
]
