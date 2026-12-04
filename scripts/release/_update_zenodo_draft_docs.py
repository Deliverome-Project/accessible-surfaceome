"""README and Zenodo HTML description rendering for update_zenodo_draft.py."""

from __future__ import annotations

import html
import subprocess
import sys
from pathlib import Path

from accessible_surfaceome.cloud.record_history.zenodo import VERSIONED_FILE_PREFIXES
from accessible_surfaceome.release import figure_source_data as fsd

_SCRIPT_DIR = str(Path(__file__).resolve().parent)
if _SCRIPT_DIR not in sys.path:
    sys.path.insert(0, _SCRIPT_DIR)
from _release_notes import (  # noqa: E402  # ty: ignore[import-not-found]
    release_notes_markdown,
    release_notes_summary,
)

# Built by build_consolidated_deposit_tsvs.py, in README order.
GENOME_TSV = "triage-runs-genome-with-reasoning.tsv"
BENCH_TSV = "triage-benchmark-with-reasoning.tsv"
PRESETS_TSV = "deep-dive-preset-membership.tsv"
TSV_FILENAMES: tuple[str, ...] = (GENOME_TSV, BENCH_TSV, PRESETS_TSV)
README_NAME = "README.md"
DESCRIPTION_NAME = "description.html"  # rendered next to the README for review
# Row counts of the built files, written by build_consolidated_deposit_tsvs.py.
MANIFEST_NAME = "deposit_manifest.json"
# Reproducibility replicates (Supplementary Figure 16): the frozen bundle, tarred
# deterministically so an unchanged bundle re-syncs as "unchanged".
REPLICATES_TARBALL_NAME = "deep-dive-reproducibility-replicates-v1.tar.gz"
# figure-source-data_X.Y.Z.tar.gz (accessible_surfaceome.release.figure_source_data)
# holds every figure's source table + the four canonical figure-input TSVs, as
# of the release commit. Release files named for their version (deep_dives_*,
# figure-source-data_*): a draft holds only its own version's.
VERSIONED_PREFIXES: tuple[str, ...] = VERSIONED_FILE_PREFIXES

CONCEPT_DOI = "10.5281/zenodo.20805383"
RECORD_TITLE = "The accessible human surfaceome"
API_BASE = "https://api.deliverome.org/surfaceome/v1"
LICENSING_URL = (
    "https://github.com/Deliverome-Project/accessible-surfaceome/blob/main/LICENSING.md"
)

# Filenames THIS script used to ship but no longer does. They are deleted
# from the draft only if present — surgical and name-scoped. This is the
# ONLY path that ever issues a DELETE. Files managed by cut_data_release.py
# (deep_dives_X.Y.Z.tar.gz) must NOT appear here.
RETIRED_FILENAMES: list[str] = []

_NUMBER_WORDS = {3: "Three", 4: "Four", 5: "Five", 6: "Six", 7: "Seven", 8: "Eight"}


def deep_dive_tarball_name(version: str) -> str:
    """The tarball ``cloud.record_history.releases.export_release`` writes."""
    return f"deep_dives_{version}.tar.gz"


def figure_source_tarball_name(version: str) -> str:
    return fsd.tarball_name(version)


def release_filenames(version: str) -> list[str]:
    """Every file a release draft holds once this script has synced it, in
    README order. The README documents exactly these (check_docs_file_list)."""
    return [
        GENOME_TSV,
        BENCH_TSV,
        deep_dive_tarball_name(version),
        PRESETS_TSV,
        REPLICATES_TARBALL_NAME,
        figure_source_tarball_name(version),
        README_NAME,
    ]


def _n_data_files_word(version: str) -> str:
    n = len(release_filenames(version)) - 1  # minus the README itself
    return _NUMBER_WORDS.get(n, str(n))


def _head_sha() -> str:
    try:
        return subprocess.check_output(["git", "rev-parse", "HEAD"]).decode().strip()
    except subprocess.CalledProcessError, OSError:
        return "unknown"


def _mb(n_bytes: int) -> str:
    return f"{n_bytes / 1e6:.1f} MB"


def _figure_source_section(version: str) -> str:
    """README section 6. Counts, sizes and the off-pattern paths come from the
    tarball a build of this checkout produces, so they can't drift from it."""
    name = figure_source_tarball_name(version)
    root = name.removesuffix(".tar.gz")
    s = fsd.summary(version)
    rows = fsd.manifest_rows()
    elsewhere = [
        r
        for r in rows
        if r["role"] == fsd.ROLE_FIGURE
        and not r["path"].startswith("data/processed/figures/")
    ]
    elsewhere_text = "; ".join(
        f"`{r['path']}` ({r['figure'] or r['slug']})" for r in elsewhere
    )
    n_rows = {r["path"]: int(r["rows"]) for r in rows}
    cu, tb, mb, oc = fsd.CANONICAL_FIGURE_INPUTS
    columns = ", ".join(f"`{c}`" for c in fsd.MANIFEST_COLUMNS)
    n_blog = s.n_figures - s.n_manuscript_figures
    blog = f", plus {n_blog} published with the project's blog posts" if n_blog else ""
    missing = fsd.figures_without_table(rows)
    no_table = (
        f" {fsd.join_labels(missing)} {'has' if len(missing) == 1 else 'have'} "
        "no source table (a diagram or screenshots)."
        if missing
        else ""
    )
    return f"""## 6. `{name}` — source data for every figure

**{s.n_files} TSVs**, {_mb(s.compressed_bytes)} compressed
({_mb(s.uncompressed_bytes)} unpacked).

Each published figure is cited by the Software Heritage ID (SWHID) of its
reproduction gist, which bundles the figure's script and the one table it is
drawn from. This tarball puts those same tables in this record, together with
the four canonical figure-input tables they are cut from, so every figure can
be reanalyzed from this record alone: one table for each of the
{s.n_manuscript_figures} manuscript figures drawn from data{blog}.{no_table}

Everything sits under `{root}/` at its path in the project repository:

| File | Contents |
|---|---|
| `README.md` | the layout, how to regenerate each figure, the licence |
| `manifest.tsv` | one row per (figure, file): {columns} |
| `data/processed/figures/<slug>.tsv` | a figure's source table, the one bundled into its gist ({s.n_figure_files} in all). Some live elsewhere: {elsewhere_text}. Figure 4's two funnel tables have no gist. |
| `{cu}` | the candidate universe: {n_rows[cu]:,} UniProt accessions, each with every source database's surface call and sub-signals, the triage verdict, and deep-dive / benchmark membership |
| `{tb}` | the curated benchmark truth labels ({n_rows[tb]:,} genes) |
| `{mb}` | benchmark predictions: {n_rows[mb]:,} rows, one per (gene × model × prompt variant), the majority verdict across replicates with the truth label joined on |
| `{oc}` | per-accession surface calls under each database's native rule and the SurfaceBench-recalibrated one — a positive list, see below |

In `manifest.tsv`, `figure` is the manuscript label (`Figure 3`,
`Supplementary Figure 16`), blank for a blog figure and for the canonical
inputs (`role` = `canonical_input`); `gist_url` and `swhid` identify the
figure's gist, and `generator` is the figure's canonical script in the code
record. Each figure regenerates with `uv run make_<slug>.py` from its gist, or
with `uv run python scripts/figures/<slug>.py` from the code record at this
release's commit; `tar xzf {name} --strip-components=1` inside a checkout
puts every table where those scripts read it.

**`db_optimized_cutoffs.tsv` is a positive list.** It holds only the
{s.optimized_cutoffs_rows:,} accessions that pass at least one recalibrated cutoff
(UniProt expanded, CSPA tightened; GO, SURFY and HPA unchanged). An
accession absent from it is 0 under the recalibrated rule — never fall back to
its native flag.

Verify the files against the manifest, from inside `{root}/`:

```python
import csv, hashlib
for row in csv.DictReader(open("manifest.tsv"), delimiter="\\t"):
    assert hashlib.sha256(open(row["path"], "rb").read()).hexdigest() == row["sha256"], row["path"]
```

---
"""


def _build_readme(version: str) -> str:
    sha = _head_sha()
    dd = deep_dive_tarball_name(version)
    n_word = _n_data_files_word(version)
    figure_section = _figure_source_section(version)
    notes_md = release_notes_markdown(version)
    notes_block = (
        f"\n## What changed in release {version}\n\n{notes_md}\n"
        if notes_md
        else ""
    )
    return f"""# The accessible human surfaceome — data release {version}

Data outputs from the **accessible-surfaceome** project, which reconciles which
human proteins are reachable on the outside of the cell — the "surfaceome" that
most antibody, ADC, and cell-therapy drugs act on. The main public surface
databases disagree often, so the project scores every protein-coding gene with
an LLM agent pipeline: a fast genome-wide **triage** pass, a **benchmark**
against curated ground truth, and an evidence-cited **deep dive** on the strong
candidates. This deposit holds the data those three stages produced, and the
source data of the manuscript's figures.

**Release:** `{version}`. **Concept DOI:** `{CONCEPT_DOI}` always resolves to the
latest release of this record. Each release also gets its own version DOI
(shown on its Zenodo page), which pins exactly that release's files; cite the
version DOI to point at these bytes.

{n_word} data files + this README:

| # | File | What it is |
|---|---|---|
| 1 | `{GENOME_TSV}` | genome-wide first-pass triage, every run |
| 2 | `{BENCH_TSV}` | the 147-gene accuracy benchmark, every replicate |
| 3 | `{dd}` | the evidence-cited deep-dive records of release {version} |
| 4 | `{PRESETS_TSV}` | catalog preset membership per deep-dive gene |
| 5 | `{REPLICATES_TARBALL_NAME}` | run-to-run reproducibility study (not published records) |
| 6 | `{figure_source_tarball_name(version)}` | the source table of every figure, with a manifest |

Each is a flat TSV or a gzipped tarball of JSON / Markdown / TSV, readable with
any TSV reader (pandas, R) or `tar xzf` — no project code needed. Files 1–5 are
also reproducible from the project's public read-only API (recipes at the end);
file 6 is built from the project repository at this release's commit.
{notes_block}
---

## 1. `{GENOME_TSV}` — genome-wide first-pass triage

**33,728 rows**, one per (gene × run). The triage agent is a single LLM call per
gene that reads a context block and returns a surface-accessibility verdict
(`yes` / `contextual` / `no`), a controlled-vocabulary reason, a confidence and
its free-text reasoning, with per-call token / cost / latency accounting.

Two triage passes, labelled by the `triage_pass` column:

- **`ncbi`** — the primary sweep with NCBI gene-summary context, `run_id`
  **`genome_full_sonnet_ncbi_v2`** — 19,324 genes, one row each.
- **`pubmed`** — the PubMed-context rescue pass: **14,404 rows covering 14,395
  distinct genes**. It re-triages, with PubMed abstracts in the prompt, the genes
  the NCBI pass called `no` that at most one surface database supports. It ran
  in four batches, which `run_id` records for provenance:
  - **`genome_full_sonnet_pubmed_ncbi_v1`** — 2,626 genes in no database whose
    `no` reason was ambiguous (endomembrane, secreted, inner leaflet, …)
  - **`genome_intracellular_pubmed_ncbi_v1`** — 10,287 genes in no database
    called cytoplasmic, nuclear or mitochondrial
  - **`genome_1db_trim_pubmed_ncbi_v1`** — 1,417 genes in exactly one database
  - **`genome_optcut_zerodb_pubmed_ncbi_v1`** — 74 genes that moved from one
    database to none under the optimized CSPA cutoff

  A re-triaged gene carries an `ncbi` row plus its `pubmed` row; every other gene
  carries one row. Nine genes fell in two batches and carry a `pubmed` row from
  each (hence 14,404 rows but 14,395 genes). In 13 `pubmed` rows (9 genes) the
  model refused the context-bearing prompt and the call was retried on the gene
  symbol alone, so `prompt_variant` is `naive` and the call saw neither PubMed
  nor NCBI context.

| Column | Meaning |
|---|---|
| `run_id` | which run the row is from (see above) |
| `triage_pass` | `ncbi` or `pubmed` — which triage pass produced the row (see above) |
| `gene_symbol` | HGNC gene symbol |
| `uniprot_acc`, `hgnc_id`, `ensembl_gene` | stable identifiers |
| `db_uniprot`, `db_go`, `db_surfy`, `db_cspa`, `db_hpa` | 0/1 — does each of the five surface databases (UniProt, GO, SURFY, CSPA, HPA) call this gene surface? |
| `n_db_surface` | how many of the five agree (0–5) |
| `model`, `prompt_variant`, `replicate` | which model / context variant / replicate produced the row |
| `predicted_verdict` | `yes` / `contextual` / `no`; empty when `error` is set |
| `predicted_reason` | short controlled-vocabulary reason tag; empty when `error` is set |
| `predicted_confidence` | `low` / `medium` / `high` |
| token / cost / latency columns | `prompt_tokens`, `completion_tokens`, `cache_creation_tokens`, `cache_read_tokens`, `n_web_searches`, `cost_usd`, `latency_s` |
| `predicted_key_uncertainty` | optional — the agent's one-line statement of what would change its call; often blank |
| `verdict_reasoning` | the agent's free-text rationale for the verdict |
| `error` | empty for a normal call. Otherwise why the row has no verdict: `refusal` (the model's safety classifier declined), `schema mismatch after retry: …` (the verdict / reason pair was invalid twice), `could not parse JSON from response`, or another runner error message. These rows have empty `predicted_verdict` and `predicted_reason`. |

**Reconciling the NCBI and PubMed rows.** When a gene has both an NCBI and a PubMed row,
prefer the PubMed verdict only when it is *more* inclusive (PubMed
`yes`/`contextual` over NCBI `no`); a PubMed `no` never overrides an NCBI
`yes`/`contextual`, since absence of literature is not evidence of absence:

```python
def reconciled_verdict(ncbi, pubmed):
    if pubmed in ("yes", "contextual") and ncbi == "no":
        return pubmed
    return ncbi
```

---

## 2. `{BENCH_TSV}` — the 147-gene accuracy benchmark

**7,938 rows.** The same triage call run over a 147-gene curated panel with
ground-truth labels, so per-model / per-variant accuracy can be measured
directly.

Coverage of the model × prompt-variant grid is **intentionally uneven** — not
every model is run under every variant:

- **Haiku 4.5** and **Sonnet 4.6** — all four variants (`naive`, `ncbi`,
  `web_ncbi`, `pubmed_ncbi`)
- **Opus 4.8**, **Haiku 5.5** and **Sonnet 5.5** — `naive` + `ncbi`
- **Sonnet 5** and **Opus 5** — `ncbi`
- **Opus 5.5** — `ncbi` and `ncbi_effort_low` (the `ncbi` prompt run at low
  reasoning effort)

That is **18 (model × variant) cells × 3 replicates × 147 genes = 7,938 rows**.
Opus 5.5 declined to answer some calls (a safety-classifier refusal): those
rows have an empty `predicted_verdict` and `error` = `refusal`, and the
benchmark figures leave them out of accuracy and report the refusal rate.
Every replicate is kept (not a pre-aggregated majority) so per-replicate
variability is visible. The curated truth label is joined onto every row:

| Column | Meaning |
|---|---|
| `truth_verdict` | curated truth: `yes` / `contextual` / `no` |
| `truth_signal` | curated accessibility signal (`likely_accessible`, `possibly_accessible`, `unlikely`, …) |
| `truth_reason` | curated reason (controlled vocabulary) |
| `truth_class` | the benchmark's disagreement bucket for the gene |

followed by the triage columns of file 1 **except `run_id` and `triage_pass`** —
every row is from the benchmark run `mainbench_canonical_v2`.

---

## 3. `{dd}` — evidence-cited per-gene records

**5,332 genes**, the members of data release {version}: each gene's deep-dive
record exactly as the public API served it when the release was cut, frozen in
the project's record history. Each gene has up to three files under `genes/`,
plus one `manifest.tsv` at the root (`tar tzf` lists them):

| File | Contents |
|---|---|
| `genes/<SYMBOL>.json` | the SurfaceomeRecord: the structured surface call, every structured attribute (the filters block and the deterministic features), and the deep-dive classification below. **Records do not embed their evidence**: the evidence ledger is split out into the next file. |
| `genes/<SYMBOL>.evidence.json` | `{{"gene", "evidence", "papers"}}` — `evidence` is the ledger (each item a claim with its verbatim, substring-anchored source quotes) and `papers` is citation metadata (title, byline, journal, year) keyed by the `source_id` each quote cites (e.g. `PMID:…`, `PMC:…`) |
| `genes/<SYMBOL>.md` | the human-readable Markdown brief |
| `manifest.tsv` | one row per gene — see below |

A gene whose evidence ledger or Markdown brief was never archived has no file
for that part, and empty manifest columns for it.

The classification on each record:

- **`deep_dive_tier`** — `canonical` (high-confidence surface) / `likely` /
  `low` / `uncertain` / `no`
- **`deep_dive_facet`** — `induced` (surface presence gained on a cell state)
  or `cell_type_restricted` (constitutively surface on specific cell types
  only), on `canonical` and `likely` genes where it applies; otherwise null

The tier uses the same rule the project's public catalog applies and is attached
to each record as served, so the classification here matches that catalog.

**Preview fields.** Some records' `deterministic_features` also carry
`library_designed_structure`, `library_designed_topology` or `bindome`. These
are preview features served by the API for work in progress. They are not
described in the manuscript, and their schema may change in later releases.

**`manifest.tsv` — two kinds of hash.** Use the `*_sha256` columns to verify
files; the `*_hash` columns are not file checksums.

| Column | Meaning |
|---|---|
| `gene_symbol`, `hgnc_id` | the gene |
| `revision` | the gene's record-history revision frozen in this release |
| `json_hash`, `evidence_hash`, `md_hash` | record-history **content hashes**: sha256 of a normalized form — the JSON re-serialized key-sorted without whitespace, minus fields that change on every serve without changing content (`record_generated_at`, nested `retrieved_at`); the Markdown with its "generated <timestamp>" stamp normalized. They identify the revision (`/v1/genes/<SYMBOL>/revisions` lists the same values) and will **not** match `sha256sum` of the files. |
| `json_sha256`, `evidence_sha256`, `md_sha256` | plain sha256 of the exact bytes of `genes/<SYMBOL>.json`, `.evidence.json` and `.md` in this tarball; empty where the file is absent |

```python
import csv, hashlib
parts = {{"json_sha256": ".json", "evidence_sha256": ".evidence.json", "md_sha256": ".md"}}
for row in csv.DictReader(open("manifest.tsv"), delimiter="\\t"):
    for col, ext in parts.items():
        if row[col]:
            data = open(f"genes/{{row['gene_symbol']}}{{ext}}", "rb").read()
            assert hashlib.sha256(data).hexdigest() == row[col], (row["gene_symbol"], col)
```

The same bytes are served per gene at
`{API_BASE}/releases/{version}/genes/<SYMBOL>` (record), `…/<SYMBOL>/evidence`
and `…/<SYMBOL>.md`. `/v1/genes/<SYMBOL>` serves the *current* record, which
may have changed since this release.

---

## 4. `{PRESETS_TSV}` — catalog preset membership per deep-dive gene

One row per gene with a deep-dive record. The `in_*` columns (1/0) say whether
the gene falls in each of the public catalog's presets (`canonical`, `likely`,
`induced`, `cell_type_restricted`), computed with the same predicates the
catalog uses (`accessible_surfaceome.release.catalog_presets`). The
`induction_*` columns split `induced` by trigger, and the next columns are
the record fields those predicates read, so any preset can be re-derived
locally. The last five columns are each gene's catalog `deep_dive_tier` and
`deep_dive_facet` (see file 3); `low_lit_uniprot`, the catalog's
low-literature badge (1 when fewer than 100 papers were found for the gene
and UniProt calls it surface under the SurfaceBench-optimized cutoff); and the
two paper counts behind it, `n_papers_found` (the size of the discovery
corpus) and `n_papers_selected` (papers read in full and cited).

---

## 5. `{REPLICATES_TARBALL_NAME}` — run-to-run reproducibility

**Not published records.** 50 deep-dive genes drawn at random (two disjoint
batches of 25) and re-analyzed to measure reproducibility (Supplementary
Figure 16 of the manuscript). Three record sets, one line per gene in each
(`{{"hgnc_symbol", "sample_batch", "record"}}`, `record` a full SurfaceomeRecord
with its evidence ledger):

- **`published.jsonl.gz`** — the published record exactly as served when the
  study ran (2026-09-27; run `cu_v3_sonnet_2026_06`), the comparator
- **`full_rerun.jsonl.gz`** — the whole pipeline re-run from scratch with the
  same prompts (run `deep_dive_concordance_v1`)
- **`fixed_evidence_replay.jsonl.gz`** — section builders + synthesizer re-run
  on each published record's own evidence (discovery and selection held fixed)

plus `sample_genes.tsv` (the 50 genes and their batch) and a README. The same
records are queryable from the API, labelled `reproducibility_replicate: true`.

---

{figure_section}
## Reproducing from the public API

Files 1–5 are rebuildable from the read-only API at
`{API_BASE}/` (no credentials). The triage exports need `&with_reasoning=1`:
without it they omit `predicted_key_uncertainty` and `verdict_reasoning`.

```
# File 1 — the five genome runs (prefix each row with its run_id, then concatenate)
curl '{API_BASE}/triage/export.tsv?run_id=genome_full_sonnet_ncbi_v2&with_reasoning=1'
curl '{API_BASE}/triage/export.tsv?run_id=genome_full_sonnet_pubmed_ncbi_v1&with_reasoning=1'
curl '{API_BASE}/triage/export.tsv?run_id=genome_intracellular_pubmed_ncbi_v1&with_reasoning=1'
curl '{API_BASE}/triage/export.tsv?run_id=genome_1db_trim_pubmed_ncbi_v1&with_reasoning=1'
curl '{API_BASE}/triage/export.tsv?run_id=genome_optcut_zerodb_pubmed_ncbi_v1&with_reasoning=1'

# File 2 — benchmark predictions + curated truth (join on gene_symbol)
curl '{API_BASE}/triage/export.tsv?run_id=mainbench_canonical_v2&with_reasoning=1'
curl '{API_BASE}/benchmark'

# File 3 — release {version}'s deep-dive records, byte-identical to the tarball
curl '{API_BASE}/releases/{version}'                       # members: every gene + its revision
curl '{API_BASE}/releases/{version}/genes/EGFR'            # genes/EGFR.json
curl '{API_BASE}/releases/{version}/genes/EGFR/evidence'   # genes/EGFR.evidence.json
curl '{API_BASE}/releases/{version}/genes/EGFR.md'         # genes/EGFR.md

# File 4 — preset membership: each deep-dive gene's `ddf` block on the catalog,
# run through accessible_surfaceome.release.catalog_presets
curl '{API_BASE}/catalog'

# File 5 — the reproducibility replicates (NOT published records)
curl '{API_BASE}/replicates'                 # study + gene index
curl '{API_BASE}/genes/M6PR/replicates'      # one gene's replicates
curl '{API_BASE}/genes/M6PR/replicates/deep_dive_concordance_v1/full_rerun'
```

## License

The data in this deposit is dedicated to the public domain under CC0 1.0, to
the extent we hold rights in it. It is derived from public sources that keep
their own terms; the per-source table is in the project's
[LICENSING.md]({LICENSING_URL}). In brief: UniProt, GO, the Human Protein
Atlas, JensenLab COMPARTMENTS, AlphaFold DB, the Schweke homo-oligomer atlas and
the SURFACE-Bind prediction dataset are CC BY 4.0 (the SURFACE-Bind code is
BSD-3-Clause); CSPA is CC0; SURFY's prediction table is published for open
download with no stated reuse terms; OpenCell is CC BY-SA 4.0 (share-alike);
DeepTMHMM runs under DTU Health Tech's academic licence, and only its derived
topology predictions are included here, not the tool. The files carry derived
values (flags, scores, identifiers, coded reasons, model-written reasoning) and
the short source quotes in the evidence ledgers, not upstream data files.

## Source

Produced by the accessible-surfaceome project
(<https://github.com/Deliverome-Project/accessible-surfaceome>, commit
`{sha[:12]}`). The manuscript is deposited as a separate Zenodo record under its
bioRxiv DOI, not in this record.
"""


def _description_html(version: str) -> str:
    dd = html.escape(deep_dive_tarball_name(version))
    n_word = _n_data_files_word(version).lower()
    fs = fsd.summary(version)
    notes_summary = release_notes_summary(version)
    notes_html = (
        f"<b>What changed in {html.escape(version)}</b> — "
        f"{html.escape(notes_summary)}<br><br>"
        if notes_summary
        else ""
    )
    return (
        f"Data release {version} of the accessible-surfaceome project: "
        "benchmark, triage, and deep-dive data outputs, and the source data of "
        "the manuscript's figures. The concept DOI "
        f"{CONCEPT_DOI} resolves to the latest release; this version's own DOI "
        f"pins these files. This version ships {n_word} data files plus an "
        "in-deposit README documenting every file and column and how to "
        "rebuild each.<br><br>"
        f"{notes_html}"
        f"<b>{GENOME_TSV}</b> — 33,728-row "
        "long-format TSV, with each call's verdict, reason, confidence and "
        "free-text reasoning, consolidating the genome-wide Sonnet+NCBI sweep "
        "(19,324 genes × 1 rep) AND the PubMed-context rescue pass "
        "(14,404 rows, 14,395 distinct genes), which re-triages the genes it "
        "called no with at most one supporting database. A `triage_pass` "
        "column (ncbi / pubmed) labels every row; each re-run gene has an "
        "NCBI row plus its PubMed row(s). The "
        "read-side reconciliation rule (prefer PubMed when it is more "
        "inclusive than NCBI) is documented in the README and applied "
        "server-side by the live /v1/catalog endpoint.<br><br>"
        f"<b>{BENCH_TSV}</b> — 7,938-row long-format "
        "multi-replicate TSV covering the 147-gene curated benchmark across 8 "
        "models with uneven prompt-variant coverage (Haiku 4.5 + Sonnet 4.6: "
        "all 4 variants; Opus 4.8, Haiku 5.5, Sonnet 5.5: naive + ncbi; Sonnet 5, "
        "Opus 5: ncbi; Opus 5.5: ncbi + ncbi at low reasoning effort) — 18 "
        "(model × variant) cells × 3 replicates × 147 genes — with each "
        "call's free-text reasoning and the curated truth verdict / signal / "
        "reason / class joined onto every row.<br><br>"
        f"<b>{dd}</b> — the 5,332 deep-dive records of release {version}, "
        "frozen from the project's record history. Per gene: "
        "genes/&lt;SYMBOL&gt;.json (the SurfaceomeRecord with every structured "
        "attribute and the deep-dive classification, deep_dive_tier + "
        "deep_dive_facet; records do not embed their evidence), "
        "genes/&lt;SYMBOL&gt;.evidence.json (the evidence ledger with "
        "per-claim verbatim quotes, plus citation metadata for every cited "
        "paper) and genes/&lt;SYMBOL&gt;.md (the Markdown brief); manifest.tsv "
        "lists each gene's revision with record-history content hashes and the "
        "plain sha256 of every file. The same bytes are served at "
        f"/v1/releases/{version}/genes/{{symbol}}.<br><br>"
        f"<b>{PRESETS_TSV}</b> — one row per deep-dive gene "
        "with 1/0 membership in each public-catalog preset (canonical, likely, "
        "induced, cell-type restricted), the record fields the presets "
        "read, the deep-dive tier and facet, and the low-literature "
        "UniProt-positive badge with its paper counts.<br><br>"
        f"<b>{REPLICATES_TARBALL_NAME}</b> — run-to-run "
        "reproducibility replicates, NOT published records: for 50 randomly "
        "sampled deep-dive genes, the published record as served when the "
        "study ran, a full from-scratch re-run with the same prompts, and a "
        "fixed-evidence replay (builders + synthesizer only). Source data for "
        "Supplementary Figure 16; also queryable at /v1/replicates.<br><br>"
        f"<b>{html.escape(figure_source_tarball_name(version))}</b> — "
        f"{fs.n_files} TSVs ({_mb(fs.compressed_bytes)} compressed): the source "
        f"table of each of the {fs.n_manuscript_figures} manuscript figures "
        "drawn from data, the same table bundled into the "
        "figure's reproduction gist (each figure is cited by that gist's "
        "Software Heritage ID), plus the four canonical figure-input tables "
        "they are cut from (candidate universe, benchmark truth labels, "
        "benchmark predictions, and the per-accession database cutoffs, a "
        "positive list in which an absent accession is 0 under the "
        "recalibrated rule). A manifest.tsv maps every file to its figure "
        "label, gist, SWHID and generating script, with its sha256 and row "
        "count, so each figure can be reanalyzed and regenerated from this "
        "record alone.<br><br>"
        f"The first five files are reproducible from the public read-only API at "
        f"{API_BASE}/ (no credentials); the figure source data is built from "
        "the project repository at the release commit. License: CC0 1.0; upstream "
        "sources keep their own terms (see LICENSING.md in the project "
        "repository)."
    )
