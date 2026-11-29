"""In-deposit README generator for publish-archive.py."""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path
from typing import Any

_SCRIPT_DIR = str(Path(__file__).resolve().parent)
if _SCRIPT_DIR not in sys.path:
    sys.path.insert(0, _SCRIPT_DIR)

from _publish_archive_io import REPO_ROOT, ok  # noqa: E402  # ty: ignore[import-not-found]


def _build_deposit_readme(
    entry: dict[str, Any],
    *,
    dry_run: bool,
) -> Path:
    """Generate the in-deposit README.md that documents every file's
    columns and the live-API endpoint that reproduces it.

    This is what a Zenodo downloader sees alongside the data. It's
    the canonical user-facing description of what the bytes are —
    the inline docstrings in this script are for maintainers; this
    README is for readers.
    """
    filename = entry["filename"]
    tmp_root = REPO_ROOT / "_extra-download"

    if dry_run:
        ok(f"[dry-run] would generate in-deposit {filename}")
        return tmp_root / filename

    tmp_root.mkdir(exist_ok=True)
    out_path = tmp_root / filename

    # Capture the repo commit so this README pins itself to a specific
    # version of publish-archive.py + the EXTRA_FILES list.
    try:
        head_sha = (
            subprocess.check_output(
                ["git", "rev-parse", "HEAD"],
                cwd=REPO_ROOT,
            )
            .decode()
            .strip()
        )
    except subprocess.CalledProcessError:
        head_sha = "(unknown)"

    body = f"""# accessible-surfaceome — Zenodo deposit

This deposit contains the benchmark + triage data outputs for the
[accessible-surfaceome](https://github.com/Deliverome-Project/accessible-surfaceome)
project. The repository code itself is archived separately (GitHub-
Zenodo auto-archive + Software Heritage continuous crawl). Per-gene
deep-dive `SurfaceomeRecord` JSONs are NOT in this deposit — they
remain in active iteration and will appear in a subsequent record.

All data files were assembled at deposit time by the
[`scripts/release/publish-archive.py`](https://github.com/Deliverome-Project/accessible-surfaceome/blob/{head_sha}/scripts/release/publish-archive.py)
script in the repo at commit `{head_sha[:12]}`. Anyone can regenerate
them from the public read-only API documented below.

## Files

### 1. `triage-runs-genome-ncbi-with-reasoning.tsv`

Long-format TSV, one row per (gene × prompt variant × replicate),
covering Sonnet 4.6 inference under the canonical NCBI-context prompt
across the **~19k-gene M1 candidate universe**. The single source of
truth for the cost-vs-accuracy and db-correctness figures in the project.

| Column | Meaning |
|---|---|
| `gene_symbol` | HGNC gene symbol |
| `uniprot_acc` | UniProt accession (canonical isoform) |
| `db_uniprot`, `db_go`, `db_surfy`, `db_cspa`, `db_hpa` | 0/1 — does each surface-DB source vote "surface" for this gene? |
| `n_db_surface` | sum of the 5 DB votes (0–5) |
| `model` | Anthropic model identifier (Sonnet only in this file) |
| `prompt_variant` | which prompt variant was used (`ncbi` only in this file) |
| `replicate` | replicate index within the sweep |
| `predicted_verdict` | model verdict: `yes` / `contextual` / `no` |
| `predicted_reason` | short controlled-vocab reason tag |
| `predicted_confidence` | `low` / `medium` / `high` |
| `prompt_tokens`, `completion_tokens`, `cache_creation_tokens`, `cache_read_tokens` | per-call token counts |
| `n_web_searches` | number of web tool calls in this run |
| `cost_usd` | computed dollar cost of this call |
| `latency_s` | wall-clock seconds for this call |

**Reproducible from one endpoint** — the JOIN happens server-side in a
single SQL round-trip, so the bytes are an atomic snapshot:

```bash
curl 'https://api.deliverome.org/surfaceome/v1/triage/export.tsv?run_id=genome_full_sonnet_ncbi_v2' \\
    > triage-runs-genome-ncbi-with-reasoning.tsv
```

Source tables behind that endpoint: `triage_run_public` (the model
output) `LEFT JOIN candidate_universe_public` (DB votes +
`uniprot_acc`) on `gene_symbol`, filtered to the latest
`universe_version`.

### 2. `triage-runs-genome-pubmed-rescue-with-reasoning.tsv`

Long-format TSV, same column layout as file 1, covering the **2,626-
gene pubmed-augmented rescue lane**: every gene where file 1's
Sonnet+NCBI verdict was `no` AND no surface DB flagged the gene AND
the `no`-reason fell into an ambiguous bucket (`secreted_only`,
`endomembrane_resident`, `inner_leaflet_anchored`,
`pmhc_only_intracellular`, `nuclear_envelope`, `other`). PubMed
evidence rescued 177 of these calls (158 → contextual, 19 → yes),
including KLK2 (prostate kallikrein with documented tumor-cell
surface display).

The **read-side reconciliation rule** used in downstream analyses:
when this file's verdict is yes/contextual and file 1's is no,
prefer this file's verdict. PubMed never overrides a `yes`/
`contextual` from file 1 — `no` from this file doesn't constitute
evidence of absence.

```bash
curl 'https://api.deliverome.org/surfaceome/v1/triage/export.tsv?run_id=genome_full_sonnet_pubmed_ncbi_v1' \\
    > triage-runs-genome-pubmed-rescue-with-reasoning.tsv
```

### 3. `triage-benchmark-with-reasoning.tsv`

Long-format TSV, one row per (bench gene × model × prompt variant ×
replicate), covering the **147-gene curated benchmark** across all 3
production models (Haiku 4.5, Sonnet 4.6, Opus 4.7) and all 4 prompt
variants (`naive`, `ncbi`, `web_ncbi`, `pubmed_ncbi`). Haiku and Opus
only appear in this file — the broad triage in #1 is Sonnet-only.

Same columns as #1, **plus** three curated truth-label columns:

| Column | Meaning |
|---|---|
| `truth_verdict` | curated truth: `yes` / `contextual` / `no` |
| `truth_signal` | curated signal: `likely_accessible` / `unlikely` / etc. |
| `truth_reason` | curated reason tag (controlled vocab) |

**Reproducible from one endpoint** — same atomic-snapshot guarantee
as #1:

```bash
curl 'https://api.deliverome.org/surfaceome/v1/benchmark/export.tsv' \\
    > triage-benchmark-with-reasoning.tsv
```

Source tables behind that endpoint: `triage_run_public` (latest
replicate per `gene × model × variant` cell via SQL window function)
`INNER JOIN benchmark_version` (truth labels + `uniprot_acc`, scoped
to the canonical curated `bench_version`) `LEFT JOIN
candidate_universe_public` (DB votes), with the bench restriction
filtering to ~1.7k rows before the join — well inside the Worker's
CPU budget.

## Repository, code archive, related identifiers

- **Source code:** <https://github.com/Deliverome-Project/accessible-surfaceome>
- **Pinned to commit:** `{head_sha}`
- **Code release archive:** the GitHub-Zenodo auto-archive mints one
  DOI per tagged release; the latest is linked from this record's
  *Related identifiers*.
- **Continuous source archive:** Software Heritage. The repo's SWHID
  is in this record's *Related identifiers* (relation `isSupplementTo`).

## License

CC-BY-4.0 for the data in this deposit. Same as the upstream
constituent sources (UniProt, GO, HPA — all CC-BY; HPA is CC-BY-SA).
SURFY and CSPA are published academic resources used under their
respective terms; see the upstream papers.
"""

    out_path.write_text(body)
    size_kb = out_path.stat().st_size / 1024
    ok(f"generated {out_path.name} ({size_kb:.1f} KB, pinned to {head_sha[:12]})")
    return out_path
