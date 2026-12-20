/** Plain-language pseudocode for each preset's predicate, rendered in
 *  the API page's "Catalog presets" section. Keyed by PresetKey so a
 *  new preset added to lib/catalog-presets.ts has to come here too
 *  (the JSX iteration over PRESETS would render `undefined` for a
 *  missing key — visible in the rendered page). */
export const PRESET_PSEUDOCODE: Record<string, string> = {
  // grade = evidence_grade_summary ?? evidence_grade  (synthesizer's holistic
  // grade preferred over the deterministic A1-only grade; see effectiveEvidenceGrade)
  canonical: `surface_call_reason ∉ {tissue_restricted_surface, lysosomal_exocytosis}
AND (grade ∈ {direct_multi_method, direct_single_method}
     OR (grade == supportive_but_indirect AND primary_compartment == plasma_membrane))
AND confidence ∈ {high, moderate}
AND surface_specificity ∈ {surface_dominant, mixed}
AND (state_dependence ∈ {low, moderate, unclear}
     OR expression_level ∈ {moderate, high})
AND surface_accessibility ∈ {high, moderate}
AND evidence_density ∈ {high, moderate}`,
  likely: `passesLikely(f) AND NOT passesCanonical(f)   // chip = the likely-ONLY band

passesLikely(f) :=
  ( grade ∈ {direct_multi_method, direct_single_method, supportive_but_indirect}
    OR ( grade == weak                              // structural-surface carve-out
         AND surface_call_reason ∈ {classical_surface_receptor,
             multipass_with_exposed_loops, gpi_anchored, tissue_restricted_surface} ) )
  AND surface_specificity ∈ {surface_dominant, mixed, mostly_intracellular}
  AND surface_accessibility ∈ {high, moderate}      // low → below-Likely 'low' tier
  AND state_dependence ∈ {low, moderate, high, unclear, null}`,
  induced: `passesLikely(f)
AND state_dependence ∈ {moderate, high, unclear, null}
AND surface_call_reason ∈ {cell_state_induced, lysosomal_exocytosis}`,
  cell_type_restricted: `passesLikely(f)
AND state_dependence ∈ {moderate, high}
AND surface_call_reason == tissue_restricted_surface`,
};

export interface Endpoint {
  method: "GET";
  path: string;
  summary: string;
  curl?: string;
  /** Optional URL-fragment anchor so other pages can deep-link
   *  (e.g. /api/#triage from the CatalogTable's "Full reasoning"
   *  hint). Defaults to a slug derived from the path. */
  anchor?: string;
  /** Key into the Worker's /v1/meta/sizes response, used to render an
   *  approximate-size badge. Distinct from `path` because some
   *  endpoints share a path but differ by query string (the triage
   *  exports). Omit to show no size badge. */
  sizeKey?: string;
}

export interface SizeEntry {
  bytes: number;
  approx?: boolean;
  note?: string;
}

export interface EndpointGroup {
  label: string;
  blurb: string;
  endpoints: Endpoint[];
}

export function formatBytes(n: number): string {
  if (!Number.isFinite(n) || n <= 0) return "";
  if (n < 1024) return `${n} B`;
  if (n < 1024 * 1024) {
    const kb = n / 1024;
    return `${kb < 10 ? kb.toFixed(1) : Math.round(kb)} KB`;
  }
  const mb = n / (1024 * 1024);
  return `${mb < 10 ? mb.toFixed(1) : Math.round(mb)} MB`;
}

export const ENDPOINT_GROUPS: EndpointGroup[] = [
  {
    label: "SurfaceBench",
    blurb:
      "147 curated proteins with ground-truth surface verdicts — the eval set behind the cost / accuracy figures.",
    endpoints: [
      {
        method: "GET",
        path: "/v1/benchmark",
        sizeKey: "/v1/benchmark",
        summary:
          "147 ground-truth labels (gene, UniProt, class, verdict, signal, reason, rationale) for the current bench_version.",
        curl:
          "curl -s https://api.deliverome.org/surfaceome/v1/benchmark | jq '.count, .bench_version'",
      },
      {
        method: "GET",
        path: "/v1/benchmark/export.tsv",
        sizeKey: "/v1/benchmark/export.tsv",
        summary:
          "Long-format TSV of the bench-restricted multi-model sweep: one row per (bench gene × model × variant) cell for the canonical bench_version. The verdict is the cell's majority over its 3 replicates, as in the paper, with n_reps, majority_agreement, is_match and replicate-summed *_total telemetry. Adds the 5-DB vote vector and truth_verdict / truth_signal / truth_reason to the triage export shape.",
        curl:
          "curl -s https://api.deliverome.org/surfaceome/v1/benchmark/export.tsv | head -3",
      },
      {
        method: "GET",
        path: "/v1/benchmark/{SYMBOL}",
        sizeKey: "/v1/benchmark/{SYMBOL}",
        summary:
          "Single gene's ground-truth label and rationale for the latest bench_version.",
        curl:
          "curl -s https://api.deliverome.org/surfaceome/v1/benchmark/CD19 | jq '.truth_verdict, .truth_reason'",
      },
      {
        method: "GET",
        path: "/v1/benchmark/matrix",
        anchor: "benchmark-matrix",
        sizeKey: "/v1/benchmark/matrix",
        summary:
          "Full SurfaceBench matrix in one round-trip: per-gene truth label, 5-DB vote vector, and per-(model, variant) verdicts with the agent's free-text reasoning on each cell. `models` lists the eight benchmarked Claude models (Haiku 4.5 / 5.5, Sonnet 4.6 / 5 / 5.5, Opus 4.8 / 5 / 5.5) and `variants` the prompt variants (naive, ncbi, ncbi_effort_low — the ncbi prompt at low reasoning effort — web_ncbi, pubmed_ncbi); not every model ran every variant, and a missing (model, variant) is null. Each cell is the majority over its 3 replicates (refused replicates excluded) — the same per-cell numbers as the paper — with `n_reps`, `majority_agreement` and replicate-summed `totals`; `reasoning` and per-call telemetry come from the representative `replicate`. A cell whose replicates were all declined by the model's safety classifier has `verdict: null` and `error: \"refusal\"`. Drives the SurfaceBench page's side-drawer.",
        curl:
          "curl -s https://api.deliverome.org/surfaceome/v1/benchmark/matrix | jq '.n_genes, .models, .variants, .headline_variant'",
      },
    ],
  },
  {
    label: "Genome-wide",
    blurb:
      "All 19,324 protein-coding human genes with their 5-DB surface-vote vector plus the per-model triage matrix (Sonnet across the full genome; Haiku + Opus on the 147 SurfaceBench genes).",
    endpoints: [
      {
        method: "GET",
        path: "/v1/catalog",
        sizeKey: "/v1/catalog",
        summary:
          "Per-gene-per-source surface-vote matrix (5 gating DBs: UniProt / GO / SURFY / CSPA / HPA) plus stable IDs (`uniprot`, `hgnc_id`, `ensembl_gene`), a per-model triage matrix (Haiku / Sonnet / Opus × verdict + short reason code; Sonnet applies a pubmed_ncbi rescue when its ncbi call is a false-negative), a deep_dive flag, internalization tracks (`intern_summary` + `intern_summary_source` = literature-first rollup with sequence-prior fallback; `intern_lit_grade` = primary literature grade, `intern_lit`, `intl` = literature facets; `intern` = sequence-only prior), and — for deep-dived rows — an optional `ddf` projection with the catalog-filterable subset of Filters (surface_accessibility, confidence, evidence_grade, n_papers_selected_band, surface_call_reason, plus 1-decimal `mouse_ortholog_ecd_pct` / `cyno_ortholog_ecd_pct`, 1-decimal full-length `mouse_ortholog_full_pct` / `cyno_ortholog_full_pct`, and 3-way `mouse_ortholog_status` / `cyno_ortholog_status` ∈ {one2one_ecd, one2one_no_ecd, no_highconf_one2one}...). One row per protein-coding gene (19,324), returned in a single response — there is no pagination (≈15–17 MB uncompressed, ≈0.7 MB gzipped on the wire); use GET /v1/catalog/{SYMBOL} for one gene. Top-level metadata includes `universe_version`, `bench_version`, `data_release`, `data_release_doi`, `row_schema`, and `n_papers_selected_cutoffs`. Free-text reasoning per run is on GET /v1/triage/{SYMBOL}; the full deep-dive SurfaceomeRecord is on GET /v1/genes/{SYMBOL}. row_schema 11 adds optional `libtopo`; row_schema 12 adds optional `intl`; row_schema 13 adds `hgnc_id`, `ensembl_gene`, `intern_summary` / `intern_summary_source`, and `ddf.{mouse,cyno}_ortholog_{ecd_pct,status}`; row_schema 14 adds `ddf.{mouse,cyno}_ortholog_full_pct` (1-decimal full-length 1:1 ortholog % identity, covering GLOB/GPI `one2one_no_ecd` rows).",
        curl:
          "curl -s https://api.deliverome.org/surfaceome/v1/catalog | jq '.data_release, .universe_version, .row_schema, .n_rows, .n_with_triage'",
      },
      {
        method: "GET",
        path: "/v1/catalog/{SYMBOL}",
        summary:
          "One gene's slim catalog row: symbol, UniProt accession, stable IDs (`hgnc_id`, `ensembl_gene`), the 5-DB vote vector and its count (n_sources), the deep_dive flag and the number of SURFACE-Bind sites. Backs the DB-presence strip on each gene page. 404 `gene_not_in_universe` for a symbol outside the protein-coding cohort.",
        curl:
          "curl -s https://api.deliverome.org/surfaceome/v1/catalog/ERBB2 | jq '.n_sources, .db, .deep_dive'",
      },
      {
        method: "GET",
        path: "/v1/triage/{SYMBOL}",
        anchor: "triage",
        sizeKey: "/v1/triage/{SYMBOL}",
        summary:
          "Every triage run on file for one gene — model × prompt-variant × replicate — with verdict, reason code, confidence, latency, per-call token counts, and the agent's free-text verdict_reasoning paragraph.",
        curl:
          "curl -s https://api.deliverome.org/surfaceome/v1/triage/ERBB2 | jq '.count, .runs[0]'",
      },
      {
        method: "GET",
        path: "/v1/triage/{SYMBOL}/{model}/{variant}",
        summary:
          "Per-cell replicate detail for one (gene, model, prompt_variant) cell — any benchmarked model id (e.g. claude-opus-5-5) and variant (naive, ncbi, ncbi_effort_low, web_ncbi, pubmed_ncbi). Returns every replicate's verdict + verdict_reasoning + per-call token usage + latency, plus a `majority` object (verdict, reason, reasoning, confidence, n_reps, agreement) computed across replicates. A replicate the model's safety classifier declined has a null verdict and `error: \"refusal\"`, and is excluded from the majority. Serves the 147 SurfaceBench genes only (it reads the canonical benchmark sweep): any other gene returns `replicates: []` and `majority: null` — use GET /v1/triage/{SYMBOL} for genome-wide runs.",
        curl:
          "curl -s https://api.deliverome.org/surfaceome/v1/triage/CD19/claude-sonnet-4-6/ncbi | jq '.majority.verdict, (.replicates | length)'",
      },
      {
        method: "GET",
        path: "/v1/triage/export.tsv",
        sizeKey: "/v1/triage/export.tsv",
        summary:
          "Long-format TSV of every triage run for one run_id. Each row is (gene × model × variant × replicate) with the 5-DB votes and uniprot_acc joined in server-side. Default run_id is mainbench_canonical_v2 (the bench sweep); pass run_id=genome_full_sonnet_ncbi_v2 for the full 19,324-gene Sonnet sweep (the NCBI-context pass). The PubMed-context rescue pass — one pass, 14,404 rows re-triaging the genes the NCBI pass called no — is recorded under four run_ids, one per batch: genome_full_sonnet_pubmed_ncbi_v1, genome_intracellular_pubmed_ncbi_v1, genome_1db_trim_pubmed_ncbi_v1 and genome_optcut_zerodb_pubmed_ncbi_v1. The Zenodo deposit's triage-runs-genome-with-reasoning.tsv combines both passes with a triage_pass column. Reasoning columns are omitted by default to keep figure-input exports prose-free — add with_reasoning=1 for the full export below.",
        curl:
          "curl -s 'https://api.deliverome.org/surfaceome/v1/triage/export.tsv?run_id=genome_full_sonnet_ncbi_v2&replicate=1' | head -3",
      },
      {
        method: "GET",
        path: "/v1/triage/export.tsv?run_id=genome_full_sonnet_ncbi_v2&with_reasoning=1",
        anchor: "triage-full-export",
        sizeKey:
          "/v1/triage/export.tsv?run_id=genome_full_sonnet_ncbi_v2&with_reasoning=1",
        summary:
          "Full genome-wide triage export WITH agent reasoning: the 19,324-gene Sonnet/NCBI sweep with predicted_key_uncertainty and the agent's free-text verdict_reasoning paragraph appended as the trailing columns. with_reasoning=1 works on any run_id; this is the bulk counterpart to the per-gene /v1/triage/{SYMBOL} reasoning.",
        curl:
          "curl -s 'https://api.deliverome.org/surfaceome/v1/triage/export.tsv?run_id=genome_full_sonnet_ncbi_v2&replicate=1&with_reasoning=1' | head -3",
      },
    ],
  },
  {
    label: "Deep dive",
    blurb:
      "Per-gene deep-dive SurfaceomeRecords (JSON, evidence ledger and Markdown brief), plus the broad genome-wide ortholog lookup, the internalization and tag-site annotations, and a liveness check.",
    endpoints: [
      {
        method: "GET",
        path: "/v1/health",
        sizeKey: "/v1/health",
        summary:
          "Liveness check: { ok, n_annotations, cache_epoch } — n_annotations is the count of deep-dive SurfaceomeRecords on file. Never rate-limited, so uptime probes always succeed.",
        curl: "curl -s https://api.deliverome.org/surfaceome/v1/health",
      },
      {
        method: "GET",
        path: "/v1/genes",
        sizeKey: "/v1/genes",
        summary:
          "Index of genes with a deep-dive SurfaceomeRecord on file. Summary fields only: gene_symbol, uniprot_acc, schema_version, prompt_corpus_version, cohort_run_id, confidence, triage_signal, surface_status, annotated_at.",
        curl: "curl -s https://api.deliverome.org/surfaceome/v1/genes | jq '.count'",
      },
      {
        method: "GET",
        path: "/v1/genes/{SYMBOL}",
        anchor: "genes",
        sizeKey: "/v1/genes/{SYMBOL}",
        summary:
          "SurfaceomeRecord JSON for one gene: the executive summary, evidence-grade rationale, per-method observations, deterministic features, and accessibility risks. The citation ledger (verbatim quotes + provenance) is NO LONGER inlined here — it moved to GET /v1/genes/{SYMBOL}/evidence, trimming this record ~45%. The narrative reasoning stays inline; only the ledger split out. The served record is the stored deep-dive record plus fields the Worker fills from other public tables on each request: deep_dive_tier and deep_dive_facet, the first-pass triage_signal / triage_reasoning (the NCBI-context call; a rescued gene's PubMed-pass call is in /v1/triage/{SYMBOL}), gene.ensembl_canonical_protein, DeepTMHMM's own call on canonical_topology, refreshed isoform / paralog / ortholog / SURFACE-Bind / homo-oligomer blocks — the downloadable skill lists each field with its source table. Preview blocks, attached at serve time and subject to change (not described in the manuscript): deterministic_features.library_designed_topology (the DeepTMHMM 1.0.24 topology of the protein each library member's designed CDS actually encodes, matched by exact sequence; often an isoform, not the canonical), deterministic_features.library_designed_structure (which structure model to render for each library member, with the residue offset that maps construct residues onto it), and deterministic_features.bindome (binder-design sites recovered from Bindome's BindCraft designs, kept separate from surface_bind). Each is present only for genes with data.",
        curl:
          "curl -s https://api.deliverome.org/surfaceome/v1/genes/ERBB2 | jq '.executive_summary.surface_accessibility, .confidence'",
      },
      {
        method: "GET",
        path: "/v1/genes/{SYMBOL}/evidence",
        anchor: "genes-evidence",
        sizeKey: "/v1/genes/{SYMBOL}/evidence",
        summary:
          "The evidence ledger for one gene: { gene, evidence: [...], papers: {...} }. Each evidence entry carries the verbatim quote, its source provenance (PMC / PMID / DOI / URL), evidence tier, and the cross-planner duplicate links; `papers` is NCBI citation metadata (title, authors, journal, year, PMID / PMCID / DOI) keyed by the source_id the spans cite, so a consumer can render a reference without a second lookup. Split out of GET /v1/genes/{SYMBOL} (it was 42–47% of that payload) so consumers that only need the record's reasoning don't pay for the citations; fetch this to resolve the evidence_id chips back to their sources.",
        curl:
          "curl -s https://api.deliverome.org/surfaceome/v1/genes/ERBB2/evidence | jq '(.evidence | length), (.papers | length)'",
      },
      {
        method: "GET",
        path: "/v1/genes/{SYMBOL}.md",
        anchor: "genes-markdown",
        summary:
          "Rich Markdown brief for one gene (text/markdown), served from R2: the record as readable prose plus reanalysis extras that are not in the JSON — canonical, isoform and ortholog sequences, per-residue DeepTMHMM topology and AlphaFold links. The most agent-friendly single-gene artifact. The symbol is matched exactly, so use the canonical HGNC case (e.g. C11orf24); a wrong-case symbol 404s `markdown_not_found`. Cached 60 s.",
        curl:
          "curl -s https://api.deliverome.org/surfaceome/v1/genes/ERBB2.md | head -5",
      },
      {
        method: "GET",
        path: "/v1/orthologs/{SYMBOL}",
        sizeKey: "/v1/orthologs/{SYMBOL}",
        summary:
          "Mouse and cynomolgus high-confidence 1:1 orthologs for a human gene from Ensembl Compara release 115 (`release_version: \"ensembl_compara_115\"`; filtered to `ortholog_one2one` with `is_high_confidence = 1` — full-length % identity + orthology type). Any well-formed symbol returns 200; genes without a strict high-confidence 1:1 Compara pair (including 1:many / many:many immune receptor families) return `orthologs: []`, not a 404. The per-gene record's deterministic_features.orthologs adds ECD % identity + projected topology + sequence for deep-dived genes.",
        curl:
          "curl -s https://api.deliverome.org/surfaceome/v1/orthologs/ERBB2 | jq '.release_version, (.orthologs | length)'",
      },
      {
        method: "GET",
        path: "/v1/internalization/{SYMBOL}",
        anchor: "internalization",
        summary:
          "Full InternalizationRecord (schema 0.3.0) for one gene: the primary PMID/DOI-anchored literature track under `literature` (per-mode grades, structured kinetics in `observations[]` referencing `sources[]` via `cited_source_ids`, verbatim quotes with `pmid`/`doi` hydrated onto `spans[].source`), the secondary sequence-only prior under `model_priors[]` (`very_high` … `very_low`), and full NCBI citation metadata under `papers` keyed by `source_id`. Returns 200 with a `null` body outside the cohort. On `/v1/catalog` rows (row_schema 13+), `intern_summary` + `intern_summary_source` (`literature` | `sequence_prior` | `none`) give the literature-first rollup with sequence-prior fallback, while the underlying tracks stay separate: `intern_lit_grade` (literature), `intern_lit` (`1` flag), `intl` (literature facets), and `intern` (sequence-only prior — NOT a rollup of `intern_lit_grade`).",
        curl:
          "curl -s https://api.deliverome.org/surfaceome/v1/internalization/ERBB2 | jq '(.model_priors[] | {model, overall_grade}), .literature.overall_grade'",
      },
      {
        method: "GET",
        path: "/v1/tag-sites/{SYMBOL}",
        anchor: "tag-sites",
        summary:
          "TaggedSitesFile for one gene: engineered epitope / tag insertion points — deterministic loop, disorder and terminal candidates plus literature-validated sites. Returns 200 with `has_data: false` and `sites: []` when the gene has none. A literature site's optional `position_frame` names the proteoform frame the citation numbered in (\"mature\", \"isoform:…\") when it was not the protein's own.",
        curl:
          "curl -s https://api.deliverome.org/surfaceome/v1/tag-sites/ERBB2 | jq '.has_data, (.sites | length), (.sites[0] | {site_kind, residue_label})'",
      },
    ],
  },
  {
    label: "History",
    blurb:
      "Record history + numbered data releases. Every distinct state the API served for a gene (record, evidence ledger, Markdown export) is archived write-once, with one revision per actual change — numbering starts at 1 for a gene's first archived version; there's no revision 0. Revision and release bodies never change; cite them by URL, or by the release's Zenodo version DOI. Release 1.0.0, the 2026-08-15 Zenodo deposit, predates this system and is Zenodo-only: it has no per-gene member records here (see the DOI in its /v1/releases/1.0.0 response instead).",
    endpoints: [
      {
        method: "GET",
        path: "/v1/genes/{SYMBOL}/revisions",
        anchor: "history",
        summary:
          "Every archived revision of this gene's served record (newest first), each with a `changed` label (\"first_archived\", or the parts — record/evidence/markdown — that differ from the previous revision) and the releases it belongs to.",
        curl:
          "curl -s https://api.deliverome.org/surfaceome/v1/genes/ERBB2/revisions | jq '.current_revision, .revisions[0].changed, .revisions[0]'",
      },
      {
        method: "GET",
        path: "/v1/genes/{SYMBOL}/revisions/{n}",
        summary:
          "Revision n of the record, byte-for-byte as served; also /evidence and .md.",
        curl:
          "curl -s https://api.deliverome.org/surfaceome/v1/genes/ERBB2/revisions/1 | jq '.gene.hgnc_symbol'",
      },
      {
        method: "GET",
        path: "/v1/releases",
        summary:
          "Numbered data releases with their GitHub tag and Zenodo version DOI, and `api_members` (false only for 1.0.0, the pre-history Zenodo deposit).",
        curl: "curl -s https://api.deliverome.org/surfaceome/v1/releases | jq '.releases'",
      },
      {
        method: "GET",
        path: "/v1/releases/{version}",
        summary:
          "One release: metadata + the revision of every gene in it. Release 1.0.0 returns members: [] and an `api_note` pointing at its Zenodo DOI instead — its records were never served through the API.",
        curl:
          "curl -s https://api.deliverome.org/surfaceome/v1/releases/1.0.0 | jq '.n_genes, .zenodo_version_doi, .api_members, .api_note'",
      },
      {
        method: "GET",
        path: "/v1/releases/{version}/genes/{SYMBOL}",
        summary:
          "A gene as it was in that release; also /evidence and .md. 404s `release_not_in_api_history` (with the Zenodo DOI) for release 1.0.0, whose records live only in the Zenodo deposit.",
        curl:
          "curl -s https://api.deliverome.org/surfaceome/v1/releases/1.0.0/genes/ERBB2 | jq '.error, .zenodo_version_doi'",
      },
    ],
  },
  {
    label: "Reproducibility",
    blurb:
      "Reproducibility replicates — NOT published records. For the run-to-run reproducibility analysis (Supplementary Figure 16), 50 deep-dive genes drawn at random were re-analysed; each is held three ways: the published record as served when the study ran (published_snapshot), a full from-scratch re-run with the same prompts (full_rerun), and a fixed-evidence replay that re-ran only the section builders and synthesizer on the published evidence (fixed_evidence_replay). Every response carries reproducibility_replicate: true and a link back to the published record, which stays at /v1/genes/{SYMBOL}. The same records are deposited on Zenodo.",
    endpoints: [
      {
        method: "GET",
        path: "/v1/replicates",
        anchor: "replicates",
        summary:
          "Every replicate study with its kinds and genes (metadata only).",
        curl:
          "curl -s https://api.deliverome.org/surfaceome/v1/replicates | jq '.studies[] | {study_id, n_genes, kinds: (.kinds | keys)}'",
      },
      {
        method: "GET",
        path: "/v1/genes/{SYMBOL}/replicates",
        summary:
          "The replicates held for one gene, with a link to each; 404 if the gene was not sampled.",
        curl:
          "curl -s https://api.deliverome.org/surfaceome/v1/genes/M6PR/replicates | jq '.replicates[] | {replicate_kind, url}'",
      },
      {
        method: "GET",
        path: "/v1/genes/{SYMBOL}/replicates/{study}/{kind}",
        summary:
          "One replicate SurfaceomeRecord in full (evidence included) under .record, wrapped with its study, kind, run ids and the deep-dive tier computed by the same rule as the published record. kind is published_snapshot, full_rerun or fixed_evidence_replay.",
        curl:
          "curl -s https://api.deliverome.org/surfaceome/v1/genes/M6PR/replicates/deep_dive_concordance_v1/full_rerun | jq '.reproducibility_replicate, .deep_dive_tier, .record.filters.surface_accessibility'",
      },
    ],
  },
  {
    label: "Discovery & utility",
    blurb:
      "Self-describing entry points for agents and tooling. Start at /v1 to walk the whole surface without scraping this page; the site root also serves an llms.txt that points here.",
    endpoints: [
      {
        method: "GET",
        path: "/v1",
        summary:
          "Self-describing index: the full endpoint catalogue with path templates, links to these docs / the downloadable skill / llms.txt / the SurfaceomeRecord schema, and the live dataset versions (bench_version, universe_version, n_annotations). Also served at the bare service root. Hit this first to discover the API.",
        curl:
          "curl -s https://api.deliverome.org/surfaceome/v1 | jq '.endpoints[].path, .versions'",
      },
      {
        method: "GET",
        path: "/v1/meta/sizes",
        summary:
          "Approximate response size for every endpoint, computed live from D1 row counts + LENGTH(...) sums — budget a fetch before making it. Drives the ~size badges on this page.",
        curl:
          "curl -s https://api.deliverome.org/surfaceome/v1/meta/sizes | jq '.endpoints'",
      },
    ],
  },
];
