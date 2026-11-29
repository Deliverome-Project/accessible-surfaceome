"""JATS XML section parser and PMC article-set helpers for Europe PMC / NCBI PMC."""

from __future__ import annotations

import logging
import re
import xml.etree.ElementTree as ET
from typing import Literal

from .models import PaperSection

logger = logging.getLogger(__name__)

FULLTEXT_TOKEN_CAP = 10_000  # ~40k chars at 4 chars/token
FULLTEXT_CHAR_CAP = FULLTEXT_TOKEN_CAP * 4

SectionName = Literal["intro", "methods", "results", "discussion", "figure_legends"]

_SEC_TYPE_MAP: dict[str, SectionName] = {
    "intro": "intro",
    "introduction": "intro",
    "background": "intro",
    "materials|methods": "methods",
    "methods": "methods",
    "experimental-procedures": "methods",
    "results": "results",
    "discussion": "discussion",
    "conclusions": "discussion",
}

_TITLE_KEYWORD_MAP: list[tuple[re.Pattern[str], SectionName]] = [
    (re.compile(r"\bintroduct", re.IGNORECASE), "intro"),
    (re.compile(r"\bbackground", re.IGNORECASE), "intro"),
    (re.compile(r"\bmaterials? and methods\b", re.IGNORECASE), "methods"),
    (re.compile(r"\bmethods\b", re.IGNORECASE), "methods"),
    (re.compile(r"\bexperimental procedures\b", re.IGNORECASE), "methods"),
    (re.compile(r"\bresults\b", re.IGNORECASE), "results"),
    (re.compile(r"\bdiscussion\b", re.IGNORECASE), "discussion"),
    (re.compile(r"\bconclusions?\b", re.IGNORECASE), "discussion"),
]


def _is_empty_pmc_articleset(xml_text: str) -> bool:
    """True when NCBI returned a placeholder ``<pmc-articleset/>`` body.

    NCBI occasionally returns HTTP 200 with an empty
    ``<pmc-articleset/>`` (or a wrapper containing only error nodes
    and no ``<article>``) when the article isn't accessible via efetch.
    Treated as 404-equivalent by the fallback chain so we move on to
    abstract-only.
    """
    if not isinstance(xml_text, str) or not xml_text.strip():
        return True
    try:
        root = ET.fromstring(xml_text)
    except ET.ParseError, TypeError:
        return True
    if root.tag != "pmc-articleset":
        # Some response — let parse_jats_sections handle it.
        return False
    return root.find("article") is None


def parse_jats_sections(xml_text: str) -> tuple[list[PaperSection], list[str]]:
    """Parse JATS XML into ``PaperSection`` list + names of truncated sections.

    Bibliography (``<ref-list>``), tables, and quotation-style figures are
    excluded; figure captions are concatenated into the ``figure_legends``
    section so reviewers can find caption-anchored quotes by section name.
    """

    try:
        root = ET.fromstring(xml_text)
    except ET.ParseError as exc:
        logger.warning("JATS parse failed: %s", exc)
        return [], []

    body = root.find(".//body")
    sections_by_name: dict[SectionName, list[str]] = {}
    figure_legends: list[str] = []

    if body is not None:
        for sec in body.findall(".//sec"):
            name = _classify_section(sec)
            if name is None:
                continue
            text = _extract_section_text(sec)
            if text:
                sections_by_name.setdefault(name, []).append(text)
        for fig in root.findall(".//fig"):
            caption = fig.find(".//caption")
            if caption is None:
                continue
            text = _extract_node_text(caption)
            if text:
                figure_legends.append(text)
    if figure_legends:
        sections_by_name["figure_legends"] = figure_legends

    ordered_names: list[SectionName] = [
        "intro",
        "methods",
        "results",
        "discussion",
        "figure_legends",
    ]
    raw: list[tuple[SectionName, str]] = []
    for n in ordered_names:
        chunks = sections_by_name.get(n) or []
        if chunks:
            raw.append((n, "\n\n".join(chunks)))

    sections, truncated = _apply_char_cap(raw, FULLTEXT_CHAR_CAP)
    return sections, truncated


def _classify_section(sec: ET.Element) -> SectionName | None:
    sec_type = (sec.attrib.get("sec-type") or "").lower()
    if sec_type in _SEC_TYPE_MAP:
        return _SEC_TYPE_MAP[sec_type]
    title_el = sec.find("title")
    title = (title_el.text or "") if title_el is not None else ""
    for pattern, name in _TITLE_KEYWORD_MAP:
        if pattern.search(title):
            return name
    return None


def _extract_section_text(sec: ET.Element) -> str:
    parts: list[str] = []
    for p in sec.findall(".//p"):
        text = _extract_node_text(p)
        if text:
            parts.append(text)
    return "\n".join(parts)


def _extract_node_text(node: ET.Element) -> str:
    return " ".join(" ".join(node.itertext()).split())


def _apply_char_cap(
    raw: list[tuple[SectionName, str]], cap: int
) -> tuple[list[PaperSection], list[str]]:
    total = sum(len(t) for _, t in raw)
    if total <= cap:
        return [PaperSection(name=n, text=t, truncated=False) for n, t in raw], []

    sections: list[PaperSection] = []
    truncated: list[str] = []
    for n, t in raw:
        share = max(int(cap * (len(t) / total)), 200)
        if len(t) > share:
            t = t[: share - 1].rstrip() + "…"
            truncated.append(n)
            sections.append(PaperSection(name=n, text=t, truncated=True))
        else:
            sections.append(PaperSection(name=n, text=t, truncated=False))
    return sections, truncated
