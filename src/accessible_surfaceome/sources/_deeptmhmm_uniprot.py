"""UniProt HTTP client, FASTA parsing, and ortholog sequence-identity resolution."""

from __future__ import annotations

import csv
import json
import re
import time
from dataclasses import dataclass
from urllib.error import HTTPError, URLError
from urllib.parse import quote
from urllib.request import Request, urlopen

from accessible_surfaceome.sources._support.traceability import USER_AGENT

UNIPROT_FASTA_TEMPLATE = "https://rest.uniprot.org/uniprotkb/{accession}.fasta"
UNIPROT_SEARCH_URL = "https://rest.uniprot.org/uniprotkb/search"
RETRYABLE_HTTP_CODES = {408, 409, 425, 429, 500, 502, 503, 504}
_FASTA_SEQ_LINE_RE = re.compile(r"^[A-Z*.-]+$")
_BLOSUM_NONSTANDARD = set("UBJZXO*")


@dataclass(frozen=True)
class FastaRecord:
    """One parsed FASTA sequence."""

    header: str
    sequence: str
    source_url: str
    response_headers: dict[str, str]


def normalize_symbol(symbol: str) -> str:
    """Normalize symbol key."""
    return (symbol or "").strip().upper()


def is_hla_gene(symbol: str) -> bool:
    """Return True for HLA-prefixed genes."""
    return normalize_symbol(symbol).startswith("HLA-")


def parse_bool_token(value: str) -> bool:
    """Parse common boolean-like tokens."""
    token = (value or "").strip().lower()
    return token in {"1", "true", "t", "yes", "y", "reviewed"}


def split_pipe(raw_value: str) -> list[str]:
    """Split a pipe-delimited field into non-empty tokens."""
    values: list[str] = []
    seen: set[str] = set()
    for token in (raw_value or "").split("|"):
        cleaned = token.strip()
        if not cleaned:
            continue
        if cleaned in seen:
            continue
        seen.add(cleaned)
        values.append(cleaned)
    return values


def canonicalize_uniprot_id(uniprot_id: str) -> str:
    """Canonicalize UniProt ID by stripping optional isoform suffix."""
    normalized = (uniprot_id or "").strip().upper()
    if not normalized:
        return ""
    return normalized.split("-", 1)[0].strip()


def fetch_text_with_retries(
    url: str,
    *,
    timeout: int,
    retry_max_attempts: int,
    min_request_interval_ms: int,
) -> tuple[str, dict[str, str]]:
    """Fetch URL text with retries for transient failures."""
    last_error: Exception | None = None
    for attempt in range(1, max(1, retry_max_attempts) + 1):
        try:
            req = Request(url, headers={"User-Agent": USER_AGENT})
            with urlopen(req, timeout=timeout) as response:  # noqa: S310
                text = response.read().decode("utf-8", errors="replace")
                headers = {
                    "content_type": response.headers.get("Content-Type", ""),
                    "content_length_header": response.headers.get("Content-Length", ""),
                    "etag": response.headers.get("ETag", ""),
                    "last_modified": response.headers.get("Last-Modified", ""),
                }
                return text, headers
        except HTTPError as exc:
            body = ""
            try:
                body = exc.read().decode("utf-8", errors="replace")
            except Exception:
                body = ""
            if exc.code not in RETRYABLE_HTTP_CODES or attempt == retry_max_attempts:
                raise RuntimeError(
                    f"HTTP {exc.code} for {url}; body={body[:300]}"
                ) from exc
            last_error = exc
        except (TimeoutError, URLError) as exc:
            if attempt == retry_max_attempts:
                raise RuntimeError(f"Network error for {url}: {exc}") from exc
            last_error = exc
        if min_request_interval_ms > 0:
            time.sleep(min_request_interval_ms / 1000.0)
    if last_error:
        raise RuntimeError(f"Failed to fetch {url}: {last_error}") from last_error
    raise RuntimeError(f"Failed to fetch {url}")


def parse_fasta(
    text: str, source_url: str, response_headers: dict[str, str]
) -> FastaRecord:
    """Parse one-entry FASTA text payload."""
    lines = [line.strip() for line in text.splitlines() if line.strip()]
    if not lines or not lines[0].startswith(">"):
        raise ValueError(f"Invalid FASTA header from {source_url}")
    sequence = "".join(lines[1:]).upper()
    if not sequence or not _FASTA_SEQ_LINE_RE.fullmatch(sequence):
        raise ValueError(f"Invalid FASTA sequence from {source_url}")
    return FastaRecord(
        header=lines[0],
        sequence=sequence,
        source_url=source_url,
        response_headers=response_headers,
    )


def _sanitize_for_blosum(sequence: str) -> str:
    """Replace non-BLOSUM62 residues with 'X' so the aligner doesn't choke."""
    if not any(ch in _BLOSUM_NONSTANDARD for ch in sequence):
        return sequence
    return "".join("X" if ch in _BLOSUM_NONSTANDARD else ch for ch in sequence)


def coverage_normalized_identity(reference: str, candidate: str) -> float:
    """Coverage-aware % identity of ``candidate`` against ``reference``.

    BLOSUM62 global alignment (gap_open=-10, gap_extend=-0.5); identity =
    (identical aligned positions) / ``len(reference)``. Normalizing by the
    REFERENCE length — the human canonical — rather than ``min(len)`` is what
    makes truncated ortholog models lose: a fragment that is locally near-
    identical but covers only part of the human protein scores low (its
    uncovered human residues count against it), so the full-length ortholog
    isoform wins. Empirically, the cyno EGFR 704-aa ECD fragment A0A2K5WKD8
    scores 54.4% here vs 99.3% for the full-length A0A2K5WK39, whereas a
    ``min(len)`` normalization gives the fragment a misleading 93.5%.

    Returns a value in [0, 1]; 0.0 on empty input or alignment failure.
    """
    if not reference or not candidate:
        return 0.0
    from Bio.Align import PairwiseAligner, substitution_matrices

    aligner = PairwiseAligner()
    aligner.substitution_matrix = substitution_matrices.load("BLOSUM62")
    aligner.open_gap_score = -10.0
    aligner.extend_gap_score = -0.5
    aligner.mode = "global"
    ref = _sanitize_for_blosum(reference)
    cand = _sanitize_for_blosum(candidate)
    try:
        alignment = aligner.align(ref, cand)[0]
    except ValueError, KeyError:
        return 0.0
    matches = 0
    for (a0, a1), (b0, b1) in zip(alignment.aligned[0], alignment.aligned[1]):
        matches += sum(1 for x, y in zip(ref[a0:a1], cand[b0:b1]) if x == y)
    return matches / len(reference)


def _search_uniprot_json(
    query: str,
    *,
    size: int = 1,
    want_sequence: bool = False,
    timeout: int,
    retry_max_attempts: int,
    min_request_interval_ms: int,
) -> list[dict]:
    fields = "accession,reviewed,length"
    if want_sequence:
        fields += ",sequence"
    url = f"{UNIPROT_SEARCH_URL}?query={query}&format=json&size={size}&fields={fields}"
    try:
        text, _ = fetch_text_with_retries(
            url,
            timeout=timeout,
            retry_max_attempts=retry_max_attempts,
            min_request_interval_ms=min_request_interval_ms,
        )
        return json.loads(text).get("results") or []
    except RuntimeError, ValueError:
        return []


def _select_ortholog_by_identity(
    ensembl_gene_id: str,
    *,
    organism_taxon_id: int,
    sym: str,
    human_canonical_sequence: str,
    timeout: int,
    retry_max_attempts: int,
    min_request_interval_ms: int,
) -> str | None:
    cand: dict[str, dict] = {}
    queries = [f"xref:ensembl-{ensembl_gene_id}+AND+organism_id:{organism_taxon_id}"]
    if sym:
        queries.append(f"gene_exact:{sym}+AND+organism_id:{organism_taxon_id}")
    for q in queries:
        results = _search_uniprot_json(
            q,
            size=25,
            want_sequence=True,
            timeout=timeout,
            retry_max_attempts=retry_max_attempts,
            min_request_interval_ms=min_request_interval_ms,
        )
        for r in results:
            acc = (r.get("primaryAccession") or "").strip()
            seq = ((r.get("sequence") or {}).get("value") or "").strip().upper()
            if not acc or not seq or acc in cand:
                continue
            et = (r.get("entryType") or "").lower()
            cand[acc] = {
                "acc": acc,
                "seq": seq,
                "reviewed": ("reviewed" in et and "unreviewed" not in et),
                "length": int((r.get("sequence") or {}).get("length") or 0),
            }
    if not cand:
        return None
    scored = [
        (
            coverage_normalized_identity(human_canonical_sequence, c["seq"]),
            1 if c["reviewed"] else 0,
            c["length"],
            c["acc"],
        )
        for c in cand.values()
    ]
    scored.sort(reverse=True)
    return scored[0][3]


def _select_ortholog_tiered(
    ensembl_gene_id: str,
    *,
    organism_taxon_id: int,
    sym: str,
    timeout: int,
    retry_max_attempts: int,
    min_request_interval_ms: int,
) -> str | None:
    def _first(query: str) -> str | None:
        results = _search_uniprot_json(
            query,
            size=1,
            timeout=timeout,
            retry_max_attempts=retry_max_attempts,
            min_request_interval_ms=min_request_interval_ms,
        )
        if results:
            acc = (results[0].get("primaryAccession") or "").strip()
            if acc:
                return acc
        return None

    def _longest(query: str) -> str | None:
        """Pick the entry with the longest sequence — prefers canonical
        isoforms over fragmentary TrEMBL entries when multiple match."""
        results = _search_uniprot_json(
            query,
            size=10,
            timeout=timeout,
            retry_max_attempts=retry_max_attempts,
            min_request_interval_ms=min_request_interval_ms,
        )
        if not results:
            return None
        best = max(results, key=lambda e: int(e.get("sequence", {}).get("length") or 0))
        acc = (best.get("primaryAccession") or "").strip()
        return acc or None

    # Tier 1: reviewed xref
    if acc := _first(
        f"xref:ensembl-{ensembl_gene_id}+AND+organism_id:{organism_taxon_id}+AND+reviewed:true"
    ):
        return acc
    # Tier 2: reviewed gene_exact — catches Swiss-Prot missing the Ensembl xref
    if sym:
        if acc := _first(
            f"gene_exact:{sym}+AND+organism_id:{organism_taxon_id}+AND+reviewed:true"
        ):
            return acc
    # Tier 3: unreviewed xref, longest entry — TrEMBL fallback for cyno
    if acc := _longest(
        f"xref:ensembl-{ensembl_gene_id}+AND+organism_id:{organism_taxon_id}"
    ):
        return acc
    # Tier 4: unreviewed gene_exact, longest entry — last resort
    if sym:
        if acc := _longest(f"gene_exact:{sym}+AND+organism_id:{organism_taxon_id}"):
            return acc
    return None


def resolve_uniprot_by_ensembl_gene(
    ensembl_gene_id: str,
    *,
    organism_taxon_id: int,
    ortholog_gene_symbol: str | None = None,
    human_canonical_sequence: str | None = None,
    timeout: int = 30,
    retry_max_attempts: int = 3,
    min_request_interval_ms: int = 200,
) -> str | None:
    """Find the best ortholog UniProt accession for an Ensembl gene ID in a
    given organism.

    Used for mouse/cyno ortholog UniProt lookup when the Compara ``ortholog``
    table only carries Ensembl gene IDs.

    **Primary path — highest identity to the human canonical.** When
    ``human_canonical_sequence`` is supplied, every UniProt isoform mapped to
    this ortholog gene (by Ensembl xref OR by the ortholog's own gene symbol,
    any review state) is gathered with its sequence in a single search, and
    the one with the highest :func:`coverage_normalized_identity` to the human
    canonical is returned. This is the criterion that matters for ortholog-
    model selection: it rejects truncated TrEMBL fragments (e.g. the cyno EGFR
    704-aa ECD fragment ``A0A2K5WKD8``) in favour of the full-length true
    ortholog (``A0A2K5WK39``), which a length- or review-status tiebreaker
    does not reliably do. Ties are broken by (reviewed, length, accession).

    **Fallback path — tiered search** (when no human sequence is available,
    so identity can't be computed):

      1. reviewed xref — exact, Swiss-Prot only.
      2. reviewed gene_exact — catches Swiss-Prot missing the Ensembl xref
         (critical for mouse: F3 P20352, STX2 Q00262, IL4I1 O09046).
      3. unreviewed xref, longest entry — TrEMBL fallback for cyno.
      4. unreviewed gene_exact, longest entry — last resort.

    Returns the matched accession or ``None``.

    Cache invalidation: this resolver's output is cached on disk by the
    sweep. After changing the selection criterion the cache is *stale* —
    use a fresh cache path (the sweep keys identity-based picks under
    ``ortholog_uniprot_resolution_byidentity.tsv``) so previously-cached
    length-based picks get superseded.
    """
    if not ensembl_gene_id:
        return None

    sym = (ortholog_gene_symbol or "").strip()

    if human_canonical_sequence:
        picked = _select_ortholog_by_identity(
            ensembl_gene_id,
            organism_taxon_id=organism_taxon_id,
            sym=sym,
            human_canonical_sequence=human_canonical_sequence,
            timeout=timeout,
            retry_max_attempts=retry_max_attempts,
            min_request_interval_ms=min_request_interval_ms,
        )
        if picked is not None:
            return picked

    return _select_ortholog_tiered(
        ensembl_gene_id,
        organism_taxon_id=organism_taxon_id,
        sym=sym,
        timeout=timeout,
        retry_max_attempts=retry_max_attempts,
        min_request_interval_ms=min_request_interval_ms,
    )


def fetch_uniprot_fasta(
    accession: str,
    *,
    timeout: int,
    retry_max_attempts: int,
    min_request_interval_ms: int,
) -> FastaRecord:
    """Fetch and parse UniProt FASTA for one accession."""
    source_url = UNIPROT_FASTA_TEMPLATE.format(accession=accession)
    text, response_headers = fetch_text_with_retries(
        source_url,
        timeout=timeout,
        retry_max_attempts=retry_max_attempts,
        min_request_interval_ms=min_request_interval_ms,
    )
    return parse_fasta(text, source_url=source_url, response_headers=response_headers)


def parse_tsv_rows(tsv_text: str) -> list[dict[str, str]]:
    """Parse TSV payload into dictionaries."""
    lines = [line for line in tsv_text.splitlines() if line.strip()]
    if not lines:
        return []
    reader = csv.DictReader(lines, delimiter="\t")
    return [row for row in reader]


def normalize_gene_name_tokens(gene_names_raw: str) -> set[str]:
    """Normalize UniProt gene name tokens from space-delimited list."""
    tokens = {
        normalize_symbol(token)
        for token in (gene_names_raw or "").split()
        if normalize_symbol(token)
    }
    return tokens


def choose_best_candidate(
    *,
    candidates: list[dict[str, str]],
    target_symbol: str,
) -> dict[str, str] | None:
    """Select best UniProt candidate for one target symbol."""
    target_norm = normalize_symbol(target_symbol)

    def rank(row: dict[str, str]) -> tuple[int, int, int, int, str]:
        primary = normalize_symbol(row.get("Gene Names (primary)") or "")
        name_tokens = normalize_gene_name_tokens(row.get("Gene Names") or "")
        reviewed = parse_bool_token(row.get("Reviewed") or "")
        length_raw = (row.get("Length") or "").strip()
        try:
            length = int(length_raw)
        except ValueError:
            length = 0
        return (
            1 if primary == target_norm else 0,
            1 if target_norm in name_tokens else 0,
            1 if reviewed else 0,
            length,
            (row.get("Entry") or "").strip(),
        )

    if not candidates:
        return None
    return sorted(candidates, key=rank, reverse=True)[0]


def search_uniprot_gene_candidates(
    *,
    gene_symbol: str,
    taxid: str,
    timeout: int,
    retry_max_attempts: int,
    min_request_interval_ms: int,
) -> tuple[list[dict[str, str]], str]:
    """Search UniProt candidates for a gene symbol within one species."""
    escaped_symbol = gene_symbol.replace('"', '\\"')
    query = f'gene_exact:"{escaped_symbol}" AND organism_id:{taxid}'
    fields = "accession,id,gene_primary,gene_names,reviewed,length,organism_name"
    url = (
        f"{UNIPROT_SEARCH_URL}?format=tsv&size=500&fields={quote(fields, safe='')}"
        f"&query={quote(query, safe='')}"
    )
    tsv_text, _headers = fetch_text_with_retries(
        url,
        timeout=timeout,
        retry_max_attempts=retry_max_attempts,
        min_request_interval_ms=min_request_interval_ms,
    )
    return parse_tsv_rows(tsv_text), url
