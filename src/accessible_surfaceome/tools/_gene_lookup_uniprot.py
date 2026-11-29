"""UniProt entry fetching, parsing, distillation, and shared utilities for ``gene_lookup``."""

from __future__ import annotations

import re
from typing import Any, Literal

import pandas as pd

from ._shared.http import CachedHTTP
from ._shared.models import (
    CrossReference,
    IsoformRecord,
    PTMRecord,
    PublicationStub,
    SubcellularLocation,
    TopologyFeature,
    UniProtStatus,
    UniProtSummary,
)

# Caps that enforce the compact-by-default disclosure budget. The agent escalates
# by calling a narrower mode (uniprot_summary → gene_literature.fetch_abstract)
# rather than asking us to inflate any one return.
_MAX_TOP_PUBLICATIONS = 5
_MAX_CROSS_REFERENCES = 12
_MAX_PTMS = 20
_MAX_SUBCELLULAR_LOCATIONS = 12
_MAX_TOPOLOGY_FEATURES = 30
_MAX_ISOFORMS = 8
_FUNCTION_TEXT_CHARS = 800
_TISSUE_TEXT_CHARS = 600
_NCBI_SUMMARY_CHARS = 600

_XrefKind = Literal[
    "pdb", "interpro", "pfam", "antibodypedia", "alphafold", "ensembl", "other"
]

# Whitelisted cross-reference databases — surface biology decisions hinge on
# these; the rest of UniProt's xref list is deliberately dropped.
_KEEP_XREF_DBS: dict[str, _XrefKind] = {
    "PDB": "pdb",
    "InterPro": "interpro",
    "Pfam": "pfam",
    "Antibodypedia": "antibodypedia",
    "AlphaFoldDB": "alphafold",
    "Ensembl": "ensembl",
}

_UNIPROT_ACC_RE = re.compile(
    r"^[OPQ][0-9][A-Z0-9]{3}[0-9]$|^[A-NR-Z][0-9](?:[A-Z][A-Z0-9]{2}[0-9]){1,2}$"
)

_TTL = {
    "uniprot": 30,
    "hgnc": 90,
    "ncbi": 30,
    "open_targets": 30,
}

_TopologyKind = Literal[
    "signal_peptide",
    "transmembrane",
    "topological_domain",
    "intramembrane",
    "lipidation",
    "gpi_anchor",
    "glycosylation",
    "disulfide_bond",
]

_TOPOLOGY_FEATURE_TYPES: dict[str, _TopologyKind] = {
    "Signal": "signal_peptide",
    "Transmembrane": "transmembrane",
    "Topological domain": "topological_domain",
    "Intramembrane": "intramembrane",
    "Lipidation": "lipidation",
    "Glycosylation": "glycosylation",
    "Disulfide bond": "disulfide_bond",
}

_SIMILARITY_PREFIX_RE = re.compile(r"^belongs to the\s+", re.IGNORECASE)


def looks_like_uniprot_acc(text: str) -> bool:
    return bool(_UNIPROT_ACC_RE.match(text.strip()))


def _truncate(text: str | None, max_chars: int) -> str | None:
    if text is None:
        return None
    if len(text) <= max_chars:
        return text
    return text[: max_chars - 1].rstrip() + "…"


def _truthy_flag(value: Any) -> bool:
    if value is None:
        return False
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)):
        return value != 0 and not (isinstance(value, float) and pd.isna(value))
    text = str(value).strip().lower()
    return text in {"1", "true", "yes", "t"}


def _uniprot_entry(acc: str, *, http: CachedHTTP) -> dict[str, Any]:
    url = f"https://rest.uniprot.org/uniprotkb/{acc}.json"
    return http.get_json(url, source="uniprot", ttl_days=_TTL["uniprot"])


def _uniprot_search_by_symbol(symbol: str, *, http: CachedHTTP) -> str | None:
    """Resolve a gene symbol → reviewed UniProt accession, preferring
    entries where ``symbol`` is the primary gene name over entries
    where it is only a synonym.

    UniProt's ``gene_exact:`` operator matches both the primary gene
    name and any synonym, with no preference between them. Asking for
    ``size=1`` and trusting the first result silently picks the wrong
    entry for ~tens of HGNC-canonical symbols that also appear as
    legacy synonyms in *other* entries. Documented collisions from the
    2026-05-12 genome-wide sweep:

      - ``gene_exact:CCR4`` → Q9UK39 NOCT (CCR4 is a synonym after the
        yeast carbon-catabolite-repressor homolog); the real CCR4
        chemokine receptor is P51679.
      - ``gene_exact:SMO`` → Q9NWM0 SMOX (SMO is the legacy short
        symbol for spermine oxidase); the real Smoothened is Q99835.

    Fix: pull the top ``size=25`` candidates, return the first one
    whose primary ``geneName.value`` equals the query symbol
    (case-insensitive). Fall back to the first synonym match only when
    no primary-name match exists — that path preserves resolution for
    deprecated symbols that no entry currently uses as primary.
    """

    url = "https://rest.uniprot.org/uniprotkb/search"
    params = {
        "query": f"gene_exact:{symbol} AND organism_id:9606 AND reviewed:true",
        "fields": "accession,gene_names",
        "format": "json",
        "size": "25",
    }
    payload = http.get_json(
        url, source="uniprot", ttl_days=_TTL["uniprot"], params=params
    )
    results = (payload or {}).get("results") or []
    if not results:
        return None

    target = symbol.upper()
    synonym_fallback: str | None = None
    for entry in results:
        primary = _entry_primary_symbol(entry)
        if primary and primary.upper() == target:
            return entry["primaryAccession"]
        if synonym_fallback is None:
            synonym_fallback = entry["primaryAccession"]
    return synonym_fallback


def _entry_status(entry: dict[str, Any]) -> tuple[UniProtStatus, str | None]:
    inactive = entry.get("inactiveReason")
    if inactive:
        reason = (inactive.get("inactiveReasonType") or "").lower()
        merged_into = (inactive.get("mergeDemergeTo") or [None])[0]
        if reason == "merged":
            return "merged", merged_into
        if reason == "demerged":
            return "demerged", merged_into
        if reason == "deleted":
            return "deleted", None
        return "obsolete", merged_into
    return "active", None


def _entry_primary_symbol(entry: dict[str, Any]) -> str | None:
    for gene in entry.get("genes") or []:
        name = (gene.get("geneName") or {}).get("value")
        if name:
            return name
    return None


def _index_xrefs(entry: dict[str, Any]) -> dict[str, list[str]]:
    out: dict[str, list[str]] = {}
    for xref in entry.get("uniProtKBCrossReferences") or []:
        db = xref.get("database")
        ident = xref.get("id")
        if db and ident:
            out.setdefault(db, []).append(ident)
    return out


def _ensembl_canonical_protein(entry: dict[str, Any]) -> str | None:
    """Pull the canonical Ensembl protein ID from UniProt's Ensembl xref properties.

    UniProt stores Ensembl xrefs as ``id=ENST...`` with ``properties=[{key: ProteinId,
    value: ENSP...}, {key: GeneId, value: ENSG...}]``. We want the first ProteinId
    bound to the canonical isoform, or any ENSP if none is marked canonical.
    """

    fallback: str | None = None
    for xref in entry.get("uniProtKBCrossReferences") or []:
        if xref.get("database") != "Ensembl":
            continue
        protein_id: str | None = None
        for prop in xref.get("properties") or []:
            if prop.get("key") == "ProteinId":
                protein_id = prop.get("value")
                break
        if not protein_id:
            continue
        if fallback is None:
            fallback = protein_id
        # An xref without an ``isoformId`` qualifier binds to the default UniProt
        # canonical isoform — prefer it over isoform-specific xrefs.
        if not xref.get("isoformId"):
            return protein_id
    return fallback


def _entry_isoform_count(entry: dict[str, Any]) -> int:
    for comment in entry.get("comments") or []:
        if comment.get("commentType") == "ALTERNATIVE PRODUCTS":
            return len(comment.get("isoforms") or []) or 1
    return 1


def uniprot_summary(uniprot_acc: str, *, http: CachedHTTP) -> UniProtSummary:
    entry = _uniprot_entry(uniprot_acc, http=http)
    return _distill_uniprot_entry(uniprot_acc, entry)


def _distill_uniprot_entry(uniprot_acc: str, entry: dict[str, Any]) -> UniProtSummary:
    entry_name = entry.get("uniProtkbId")
    protein_name = (
        ((entry.get("proteinDescription") or {}).get("recommendedName") or {}).get(
            "fullName"
        )
        or {}
    ).get("value")

    subcellular_locations = _extract_subcellular_locations(entry)
    topology_features = _extract_topology_features(entry)
    ptms = _extract_ptms(entry)
    function_text = _truncate(
        _first_comment_text(entry, "FUNCTION"), _FUNCTION_TEXT_CHARS
    )
    tissue_text = _truncate(
        _first_comment_text(entry, "TISSUE SPECIFICITY"), _TISSUE_TEXT_CHARS
    )
    isoforms = _extract_isoforms(entry)
    n_publications, top_publications = _extract_publications(entry)
    cross_references = _extract_cross_references(entry)

    return UniProtSummary(
        uniprot_acc=uniprot_acc,
        entry_name=entry_name,
        protein_name=protein_name,
        subcellular_locations=subcellular_locations[:_MAX_SUBCELLULAR_LOCATIONS],
        topology_features=topology_features[:_MAX_TOPOLOGY_FEATURES],
        ptms=ptms[:_MAX_PTMS],
        function_text=function_text,
        tissue_specificity_text=tissue_text,
        isoforms=isoforms[:_MAX_ISOFORMS],
        n_publications=n_publications,
        top_publications=top_publications[:_MAX_TOP_PUBLICATIONS],
        cross_references=cross_references[:_MAX_CROSS_REFERENCES],
    )


def _extract_subcellular_locations(entry: dict[str, Any]) -> list[SubcellularLocation]:
    out: list[SubcellularLocation] = []
    for comment in entry.get("comments") or []:
        if comment.get("commentType") != "SUBCELLULAR LOCATION":
            continue
        molecule = comment.get("molecule")
        for sl in comment.get("subcellularLocations") or []:
            location_text = ((sl.get("location") or {}).get("value")) or ""
            if not location_text:
                continue
            out.append(
                SubcellularLocation(
                    location=location_text,
                    is_isoform_specific=bool(molecule),
                    isoform=molecule,
                    reliability="unknown",
                )
            )
    return out


def _extract_topology_features(entry: dict[str, Any]) -> list[TopologyFeature]:
    out: list[TopologyFeature] = []
    for feature in entry.get("features") or []:
        ft_type = feature.get("type")
        mapped = _TOPOLOGY_FEATURE_TYPES.get(ft_type or "")
        if mapped is None:
            continue
        description = feature.get("description")
        # Promote GPI anchors out of "Lipidation" so the agent can spot them
        # without parsing prose.
        if mapped == "lipidation" and description and "GPI" in description.upper():
            mapped = "gpi_anchor"
        location = feature.get("location") or {}
        start = (location.get("start") or {}).get("value")
        end = (location.get("end") or {}).get("value")
        out.append(
            TopologyFeature(
                feature_type=mapped,
                description=description,
                start=start,
                end=end,
            )
        )
    return out


def _extract_ptms(entry: dict[str, Any]) -> list[PTMRecord]:
    """Modification features that aren't already counted as topology."""

    out: list[PTMRecord] = []
    for feature in entry.get("features") or []:
        ft_type = (feature.get("type") or "").lower()
        if ft_type in {"modified residue", "phosphoprotein", "cross-link"}:
            location = feature.get("location") or {}
            position = (location.get("start") or {}).get("value")
            out.append(
                PTMRecord(
                    ptm_type=ft_type,
                    description=feature.get("description"),
                    position=position,
                )
            )
    return out


def _extract_isoforms(entry: dict[str, Any]) -> list[IsoformRecord]:
    out: list[IsoformRecord] = []
    for comment in entry.get("comments") or []:
        if comment.get("commentType") != "ALTERNATIVE PRODUCTS":
            continue
        for isoform in comment.get("isoforms") or []:
            iso_ids = isoform.get("isoformIds") or []
            if not iso_ids:
                continue
            name = ((isoform.get("name") or {}).get("value")) or None
            sequence_status = isoform.get("isoformSequenceStatus") or ""
            out.append(
                IsoformRecord(
                    isoform_id=iso_ids[0],
                    name=name,
                    is_canonical=sequence_status.lower() == "displayed",
                )
            )
    return out


def _first_comment_text(entry: dict[str, Any], comment_type: str) -> str | None:
    for comment in entry.get("comments") or []:
        if comment.get("commentType") != comment_type:
            continue
        texts = comment.get("texts") or []
        if texts:
            return texts[0].get("value")
    return None


def _uniprot_family(entry: dict[str, Any]) -> str | None:
    """Extract the curator-assigned protein family from UniProt's SIMILARITY comment.

    UniProt records family membership as a free-text SIMILARITY comment of the
    form ``"Belongs to the <family> family."`` (e.g. GPR75 O95800 →
    ``"Belongs to the G-protein coupled receptor 1 family"``). This is a
    *deterministic*, curator-assigned tag — distinct from the LLM's high-level
    functional class — so we normalize the boilerplate ``"Belongs to the "``
    prefix and trailing period and keep the rest (subfamily detail included).

    Returns ``None`` when the entry carries no SIMILARITY comment, which is
    common for poorly-characterized proteins.
    """
    raw = _first_comment_text(entry, "SIMILARITY")
    if not raw:
        return None
    cleaned = _SIMILARITY_PREFIX_RE.sub("", raw.strip()).rstrip(".").strip()
    return cleaned or None


def _extract_publications(entry: dict[str, Any]) -> tuple[int, list[PublicationStub]]:
    pubs: list[PublicationStub] = []
    references = entry.get("references") or []
    for ref in references:
        citation = ref.get("citation") or {}
        cross_refs = citation.get("citationCrossReferences") or []
        pmid: int | None = None
        for cr in cross_refs:
            if cr.get("database") == "PubMed":
                try:
                    pmid = int(cr.get("id"))
                except TypeError, ValueError:
                    pmid = None
                break
        if pmid is None:
            continue
        title = citation.get("title") or ""
        year = None
        publication_date = citation.get("publicationDate")
        if publication_date and len(publication_date) >= 4:
            try:
                year = int(publication_date[:4])
            except ValueError:
                year = None
        pubs.append(PublicationStub(pmid=pmid, title=title, year=year))
    return len(pubs), pubs


def _extract_cross_references(entry: dict[str, Any]) -> list[CrossReference]:
    """Return whitelisted xrefs ordered by priority (PDB → InterPro → Pfam → ...).

    The priority order matches ``_KEEP_XREF_DBS`` insertion order: structure-of-record
    DBs first because they're load-bearing for topology calls.
    """

    by_kind: dict[str, list[CrossReference]] = {
        kind: [] for kind in _KEEP_XREF_DBS.values()
    }
    seen: set[tuple[str, str]] = set()
    for xref in entry.get("uniProtKBCrossReferences") or []:
        db = xref.get("database")
        ident = xref.get("id")
        if not db or not ident:
            continue
        mapped = _KEEP_XREF_DBS.get(db)
        if mapped is None:
            continue
        if (mapped, ident) in seen:
            continue
        seen.add((mapped, ident))
        by_kind[mapped].append(CrossReference(db=mapped, identifier=ident))
    out: list[CrossReference] = []
    for kind in _KEEP_XREF_DBS.values():
        out.extend(by_kind[kind])
    return out
