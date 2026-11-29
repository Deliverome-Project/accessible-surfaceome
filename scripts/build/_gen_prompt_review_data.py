"""Static reference data tables for ``gen_prompt_review.py``."""

from __future__ import annotations

NEW_ANCHORS = {
    "normal_tissue_expression",
    "surface_reachability",
    "partner_dependency",
    "membrane_subdomain",
    "epitope_masking",
}
GATED = {
    "surface_reachability",
    "partner_dependency",
    "membrane_subdomain",
    "epitope_masking",
}

# ---- Block-builder pipeline diagram ----------------------------------------
# A visual map of the v2 deep-dive decomposition: the shared retrieval ledger
# (A1 + A2) fans out into per-focus block builders, two of which are ROLLUP
# steps (evidence_grade + the synthesizer) that aggregate rather than extract a
# single observation type. Hand-curated reference — the goal is "does this
# decomposition make sense", which is documentation, not introspected output.
# Update alongside DETERMINISTIC_GROUPS / EXAMPLE_FLOW_STAGES when builders move.
PIPELINE_BUILDERS = {
    "a1": [
        (
            "methods_builder",
            "list[MethodObservation]",
            "antibody / assay / permeabilization",
            False,
        ),
        (
            "contradiction_builder",
            "list[Contradiction]",
            "conflicting surface-evidence claims",
            False,
        ),
        (
            "evidence_grade_builder",
            "evidence_grade",
            "rollup of methods + contradictions",
            True,
        ),
    ],
    "a2": [
        (
            "expression_builder",
            "expression rows",
            "tissue × cell_type × disease",
            False,
        ),
        (
            "cell_states_builder",
            "cell-state modulation",
            "activation / differentiation states",
            False,
        ),
        (
            "subcellular_localization_builder",
            "primary compartment",
            "+ membrane_subdomains",
            False,
        ),
        (
            "anatomical_accessibility_builder",
            "anatomical reach",
            "vascular / BBB / tissue-restricted surface",
            False,
        ),
        (
            "accessibility_modulation_builder",
            "accessibility modulation",
            "stress / activation / PTM-gated surface changes",
            False,
        ),
        (
            "biological_context_grade_builder",
            "biological_context_grade",
            "A2 rollup of the five context axes",
            True,
        ),
    ],
    # Cross-focus: consumes the MERGED A1+A2 ledger + the deterministic ECD /
    # homo-oligomer signals, so it runs AFTER the fan-out (not on one focus's
    # slice). Produces the canonical accessibility_risks block the synthesizer
    # used to author.
    "shared": [
        (
            "risks_builder",
            "AccessibilityRisks",
            "six risk sub-blocks · merged ledger + deterministic",
            False,
        ),
    ],
}

# ---- Closed-enum reference -------------------------------------------------
# The structured-output options the model must choose from, introspected live
# from models.py so the review never drifts from the shipped schema. Each
# (EnumName, json-path) is rendered as a chip row; the masking mechanism gets
# the homo / hetero / other axis annotated.
ENUM_GROUPS = [
    (
        "Accessibility risks",
        [
            ("EpitopeMaskingMechanism", "epitope_masking.mechanism[]"),
            ("EpitopeMaskingSeverity", "epitope_masking.severity"),
            (
                "CoreceptorDependency",
                "co_receptor_requirements.surface_expression_dependency",
            ),
            ("CoreceptorEvidenceBasis", "co_receptor_requirements.evidence_basis"),
            ("SecretedFormSource", "secreted_form.source"),
            ("ECDAccessibilityClass", "ecd_size_assessment.ecd_accessibility_class"),
            ("RestrictedSubdomainName", "restricted_subdomain.domain"),
            ("RiskSeverity", "shed/secreted/restricted severity"),
            ("EvidenceStrength", "every risk · evidence_strength"),
        ],
    ),
    (
        "Executive summary",
        [
            ("HeadlineRisk", "executive_summary.headline_risks[]"),
        ],
    ),
    (
        "Subcellular localization",
        [
            (
                "MembraneSubdomainName",
                "subcellular_localization.membrane_subdomains[].subdomain",
            ),
        ],
    ),
]

# homo / hetero / other axis for the masking mechanism options.
MASK_AXIS = {
    "oligomerization": (
        "homo",
        "the protein's OWN homodimer / homo-oligomer interface buries the epitope",
    ),
    "partner": ("hetero", "a DIFFERENT protein in a complex covers the epitope"),
    "glycan": ("other", "glycocalyx / glycan shielding"),
    "conformational": ("other", "monomer closed/open occlusion"),
    "cleaved": ("other", "proteolytic removal of the epitope"),
    "none": ("", "no masking documented"),
}

# ---- Deterministic-data flow into each prompt -----------------------------
# Maps each agent group to the DeterministicFeatures fields its prompts
# receive at runtime. Hand-curated from the runtime wiring (NOT introspected,
# because the LLM prompts don't statically reference fields the same way the
# Python schema does — the relevant truth is what gets rendered into the
# system / user message, traced through the runners + kickoff templates).
#
# Source of truth references (paths relative to repo root):
#   * plan_trim_select  — agents/plan_trim_select/runner.py
#                         (_summarize_deterministic_for_planner @ ~L312;
#                          deterministic_summary_json on context @ L302; rendered
#                          into the user message @ L1083-1087).
#   * v2 builders       — agents/surfaceome_v2/orchestrator.py
#                         (a1_ctx / a2_ctx built @ L373-374: only {"gene": ...}).
#   * synthesizer       — surfaceome_synthesizer/prompts/task_template.md
#                         ({{deterministic_features}} placeholder); system.md
#                         references nested paths (e.g. L165-166).
#   * surface_triage    — agents/surface_triage/prompts/task_template.md
#                         (HGNC + NCBI identifier resolution; no topology).
DETERMINISTIC_GROUPS = [
    {
        "group": "plan_trim_select — A1 / A2 search planners",
        "shape": "summarized",
        "prompts": [
            "a1_select_system.md",
            "a1_trim_system.md",
            "a2_select_system.md",
            "a2_trim_system.md",
            "abstract_triage_system.md",
            "select_system.md",
            "trim_system.md",
        ],
        "note": (
            "Receives a JSON-stringified subset via "
            "<code>_summarize_deterministic_for_planner</code> "
            "(runner.py L312). The kickoff is gated on "
            "<code>tm_helix_count</code> + <code>ecd_length_residues</code> "
            "(membrane+ECD-only axes fire when both look real)."
        ),
        "fields": [
            "canonical_topology.tm_helix_count",
            "canonical_topology.n_terminal_orientation",
            "canonical_topology.c_terminal_orientation",
            "canonical_topology.ecd_length_residues",
            "canonical_topology.icd_length_residues",
            "canonical_topology.signal_peptide_length",
            "paralogs[].paralog_symbol  (top 5 by ECD identity)",
            "paralogs[].ecd_pct_identity  (top 5)",
            "paralog_count  (= len(paralogs))",
            "orthologs.mouse[].ortholog_symbol  (canonical)",
            "orthologs.mouse[].ecd_pct_identity_to_human_canonical",
            "orthologs.cynomolgus[].ortholog_symbol  (canonical)",
            "orthologs.cynomolgus[].ecd_pct_identity_to_human_canonical",
            "mouse_ortholog_count  (= len(orthologs.mouse))",
            "cyno_ortholog_count  (= len(orthologs.cynomolgus))",
        ],
    },
    {
        "group": "surfaceome_v2 — the narrow builders",
        "shape": "none",
        "prompts": [
            "methods_builder_system.md",
            "contradiction_builder_system.md",
            "expression_builder_system.md",
            "cell_states_builder_system.md",
            "subcellular_localization_builder_system.md",
            "anatomical_accessibility_builder_system.md",
            "accessibility_modulation_builder_system.md",
            "biological_context_grade_builder_system.md",
        ],
        "note": (
            "Receive only <code>{gene: hgnc_symbol}</code> plus the A1 or A2 "
            "claim ledger (orchestrator.py <code>a1_ctx</code> / "
            "<code>a2_ctx</code>). Zero <code>DeterministicFeatures</code> "
            "fields land in these builder prompts &mdash; block extraction "
            "is an LLM operation over claims, not over topology / orthologs "
            "/ structure. <code>biological_context_grade</code> is the A2 "
            "rollup (the A2 analog of <code>evidence_grade</code>) but stays "
            "gene-symbol-only &mdash; it reads the full A2 ledger, no "
            "calibration context. <code>evidence_grade</code> is the "
            "exception that gets calibration context (see next card)."
        ),
        "fields": [],
    },
    {
        "group": "surfaceome_v2 — evidence_grade builder",
        "shape": "calibration-only",
        "prompts": [
            "evidence_grade_builder_system.md",
        ],
        "note": (
            "Exception to &ldquo;builders see only the gene symbol&rdquo;. "
            "Receives an extended <code>evidence_grade_ctx</code> with the "
            "upstream <code>triage_summary_json</code> + "
            "<code>hgnc_gene_groups</code> + <code>uniprot_family</code>. "
            "The grade verdict is the deep-dive&rsquo;s load-bearing "
            "confidence anchor, so these calibration signals land here even "
            "though other builders stay narrow. Triage is used for "
            "calibration ONLY (don&rsquo;t cite); the family tags anchor "
            "the antibody-cross-reactivity-with-paralog discussion in "
            "<code>grade_rationale</code> + the <code>paralog_decoy</code> "
            "claim stance."
        ),
        "fields": [
            "(no DeterministicFeatures fields)",
            "triage_summary_json  (TriageRecord: verdict, reason, key_uncertainty, confidence)",
            "hgnc_gene_groups  (curator family tags from IdentifierBundle)",
            "uniprot_family  (curator family tag from IdentifierBundle)",
        ],
    },
    {
        "group": "surfaceome_v2 — risks builder (cross-focus)",
        "shape": "calibration-only",
        "prompts": [
            "risks_builder_system.md",
        ],
        "note": (
            "Cross-focus builder: reads the MERGED A1+A2 claim ledger AND a "
            "narrow deterministic summary (ONLY "
            "<code>canonical_topology.ecd_length_residues</code> + "
            "<code>homo_oligomerization.{is_homo_oligomer,stoichiometry}</code>) "
            "rendered via <code>_summarize_deterministic_for_risks</code>. "
            "It emits the six <code>accessibility_risks</code> sub-blocks "
            "(formerly the synthesizer's job). The deterministic ECD class + "
            "homo-oligomer chip are still overwritten / attached by the "
            "orchestrator post-build, so the model emits "
            "<code>ecd_size_assessment</code> per the bands and treats "
            "homo-oligomerization as CORROBORATION-only."
        ),
        "fields": [
            "canonical_topology.tm_helix_count",
            "canonical_topology.ecd_length_residues",
            "homo_oligomerization.is_homo_oligomer  (Schweke 2024 prior — corroboration only)",
            "homo_oligomerization.stoichiometry  (severity scale when ledger-supported)",
        ],
    },
    {
        "group": "surfaceome_synthesizer (B)",
        "shape": "full",
        "prompts": [
            "system.md",
        ],
        "note": (
            "The <strong>entire</strong> <code>DeterministicFeatures</code> "
            "block (canonical + isoform topology, paralogs, orthologs, "
            "structure, SURFACE-Bind) is summarized to compact JSON via "
            "<code>_summarize_deterministic_for_synthesizer</code> and "
            "rendered into the user message by "
            "<code>synthesizer/runner.py:_build_task()</code> as a "
            "&ldquo;Deterministic features (read-only)&rdquo; section. "
            "<code>task_template.md</code> is a stub left over from the "
            "v1.0.0-stub design &mdash; NOT read at runtime; the real wiring "
            "is procedural in <code>_build_task</code>. "
            "<code>system.md</code>&rsquo;s direct references "
            "(e.g. <code>deterministic_features.canonical_topology"
            ".ecd_length_residues</code> @ L165-166) are now grounded in "
            "something the model can actually read. The synthesizer also "
            "receives curator family tags (<code>hgnc_gene_groups</code> + "
            "<code>uniprot_family</code>) so it can cross-check its own "
            "<code>llm_family</code> call against ground truth at decision "
            "time, rather than discovering the mismatch only when "
            "<code>_attach_deterministic_families</code> overwrites them "
            "post-hoc."
        ),
        "fields": [
            "canonical_topology  (TM count, ECD/ICD len, N/C orientation, signal peptide)",
            "isoform_topologies  (count + checked sentinel)",
            "paralogs  (count + top-5 by ECD identity, each with TM + ECD len)",
            "paralogs_checked  (sentinel)",
            "orthologs.mouse  (count + canonical symbol + ECD identity)",
            "orthologs.cynomolgus  (count + canonical symbol + ECD identity)",
            "structure  (AFDB id, ecd_mean_plddt, ecd_disordered_fraction, model URL flag)",
            "surface_bind  (has_data, n_sites, n_seeds_total/alpha/beta, representative_pdb_id)",
            "homo_oligomerization  (is_homo_oligomer + stoichiometry &mdash; Schweke 2024 AF2 prior on epitope_masking.mechanism)",
            "curator_family_tags.hgnc_gene_groups  (from IdentifierBundle)",
            "curator_family_tags.uniprot_family  (from IdentifierBundle)",
        ],
    },
    {
        "group": "surface_triage",
        "shape": "identifiers-only",
        "prompts": [
            "system.md",
            "system_naive.md",
            "system_pubmed.md",
            "system_web.md",
            "system_web_naive.md",
            "task_template.md",
        ],
        "note": (
            "Triage runs <em>upstream</em> of the topology / paralog / ortholog "
            "fetch, so it sees zero fields from <code>DeterministicFeatures</code>. "
            "It receives identifier-resolution context only (HGNC + NCBI). "
            "Includes <code>hgnc_gene_groups</code> &mdash; deterministic and "
            "curator-assigned, but resolved separately via "
            "<code>resolve_by_hgnc_id</code>, not via the topology pipeline."
        ),
        "fields": [],
    },
]

# ---- Example flow for a single gene (EGFR) --------------------------------
# Walks the deep-dive pipeline stage-by-stage with the EGFR-shaped data each
# agent sees + emits at that stage. Hand-curated reference, NOT introspected
# at runtime — the goal is "what a reader needs to trace a record from
# cohort row to SurfaceomeRecord", which is fundamentally documentation, not
# generated output. Update when the runtime wiring changes (the source-of-
# truth pointers in DETERMINISTIC_GROUPS double as the update checklist).
EXAMPLE_FLOW_STAGES = [
    {
        "stage": "0 — cohort entry",
        "actor": "build_universe_v2 / cohort row",
        "inputs": ["hgnc_id: HGNC:3236  (canonical stable key)"],
        "process": (
            "Cohort row is the canonical entry. The DB-vote table in "
            "<code>candidate_universe</code> says EGFR landed via 5 of the 5 "
            "surface-source DBs (UniProt-KW, GO-CC, HPA, CSPA, SURFY) &mdash; "
            "no LLM needed."
        ),
        "outputs": [
            "hgnc_symbol: EGFR",
            "uniprot_acc: P00533",
            "ncbi_gene_id: 1956",
            "aliases: ERBB, HER1, mENA",
            "previous_symbols: (none for EGFR)",
            "hgnc_gene_groups: [&ldquo;Erb-b2 receptor tyrosine kinases&rdquo;]",
            "uniprot_family: &ldquo;Protein kinase superfamily&rdquo;",
        ],
    },
    {
        "stage": "Prereq — surface_triage  (upstream batch, run separately)",
        "actor": (
            "Sonnet · system.md + task_template.md  "
            "(direct <code>messages.create</code> via "
            "<code>scripts/triage_runner.py</code> &mdash; <em>not</em> a "
            "Managed Agent; canonical sweep "
            "<code>genome_full_sonnet_ncbi_v2</code>; Haiku / Opus also "
            "supported by the runner for bench comparisons)"
        ),
        "inputs": [
            "hgnc_symbol, uniprot_acc, ncbi_gene_id",
            "aliases, previous_symbols",
            "hgnc_gene_groups, cd_designation",
            "ncbi_summary  (NCBI&rsquo;s curated functional summary)",
        ],
        "process": (
            "First-pass alarm-clock judgment: is this a surface protein worth "
            "deep-diving? Pure identifier + summary input &mdash; runs upstream "
            "of any deterministic topology fetch. "
            "<strong>Not part of the deep-dive orchestrator:</strong> "
            "<code>surface_triage</code> is a separate whole-genome sweep run "
            "via <code>scripts/triage_runner.py</code> that persists "
            "<code>TriageRecord</code> rows to D1. The deep-dive consumes "
            "those rows as input (<code>_load_triage_record</code> in "
            "<code>surfaceome_v2/orchestrator.py</code>); it never invokes "
            "the triage agent itself."
        ),
        "outputs": [
            "verdict: &ldquo;likely&rdquo;",
            "reason: &ldquo;classical_surface_receptor&rdquo;",
            "verdict_reasoning: &ldquo;EGFR is the canonical single-pass type I "
            "receptor tyrosine kinase &hellip;&rdquo;",
            "key_uncertainty: (often empty for canonical receptors)",
            "confidence: &ldquo;high&rdquo;",
        ],
    },
    {
        "stage": "2 — plan_trim_select (A1 + A2)",
        "actor": "Sonnet · a1_select / a1_trim / a2_select / a2_trim / abstract_triage",
        "inputs": [
            "Triage prior  (the prereq record above, loaded from D1 via _load_triage_record and summarized via _summarize_triage_for_planner)",
            "deterministic_summary_json  (canonical topology + paralogs + orthologs)",
            "Kickoff search terms  (deterministic; tox_panel + reachability + co_receptor + subdomain anchors)",
        ],
        "process": (
            "Runs the deterministic kickoff (tox-panel + membrane+ECD-gated "
            "axes), iterates the planner / trim / select loop over PubMed + "
            "Europe PMC + PubTator, and lands a deduplicated ledger of "
            "<code>EvidenceClaim</code>s plus the search-log audit trail. "
            "Topic searches now OR over <code>aliases</code> + "
            "<code>previous_symbols</code> so renamed genes don&rsquo;t drop "
            "pre-rename literature."
        ),
        "outputs": [
            "a1_claims  (~50&ndash;80 surface-evidence claims for EGFR)",
            "a2_claims  (~30&ndash;60 surface-expression claims for EGFR)",
            "search_log  (every PubMed / EuropePMC / PubTator query + count)",
        ],
    },
    {
        "stage": "3 — fetch_deterministic_features  (was post-pass; now pre-synthesizer)",
        "actor": "D1 + AFDB + PDBe SIFTS + SURFACE-Bind (no LLM)",
        "inputs": [
            "uniprot_acc: P00533",
        ],
        "process": (
            "Tool pull (no LLM): DeepTMHMM topology from public D1, "
            "Compara paralog + cross-species ortholog rows from D1, AFDB "
            "structure metrics from the AlphaFold DB API, SURFACE-Bind "
            "sites from the checked-in JSON, representative experimental "
            "PDB from PDBe SIFTS <code>best_structures</code>. Falls back "
            "to a labeled stub if D1 is unreachable. <strong>Moved before "
            "step 4&rsquo;s synthesizer call so B can read the real topology "
            "thresholds the system prompt references.</strong>"
        ),
        "outputs": [
            "canonical_topology  (TM=1, ECD&asymp;620, ICD&asymp;542, sigP=24, N=extracellular)",
            "isoform_topologies  (4 isoforms; 3 with full topology rows)",
            "paralogs  (HER2 / HER3 / HER4 + 28 more, ECD identity 36&ndash;82%)",
            "orthologs  (mouse Egfr 88% ECD identity; cyno EGFR 99%)",
            "structure  (AFDB AF-P00533-F1 pLDDT 92.4; experimental PDB 5SX4)",
            "surface_bind  (n_sites=4, n_seeds_total=1287, alpha=812, beta=475)",
            "homo_oligomerization  (Schweke 2024 AF2 prior; is_homo_oligomer + cyclic stoichiometry N when present)",
        ],
    },
    {
        "stage": "4 — 8 block builders (parallel)",
        "actor": "Sonnet · methods_builder / contradictions_builder / etc.",
        "inputs": [
            "a1_claims OR a2_claims  (per-builder slice)",
            "a1_ctx = {gene: EGFR}  (or a2_ctx — narrow by design)",
            "<strong>evidence_grade only:</strong> evidence_grade_ctx adds triage_summary + hgnc_gene_groups + uniprot_family",
        ],
        "process": (
            "Eight independent block builders fan out in parallel: 4 on the "
            "A1 (surface-evidence) side &mdash; methods, contradictions, "
            "evidence_grade, evidence_grade also gets calibration context as "
            "of this PR &mdash; and 4 on the A2 (surface-expression) side: "
            "expression, cell_states, subcellular_localization, "
            "anatomical_accessibility, accessibility_modulation. Each one "
            "extracts a structured block out of its claim slice; the "
            "extracted block embeds <code>(a1_evi_NN)</code> / "
            "<code>(a2_evi_NN)</code> cites back into the ledger."
        ),
        "outputs": [
            "SurfaceEvidence  (methods + non_surface_expression + evidence_grade + claim_stances + contradictions)",
            "BiologicalContext  (expression + cell_states + subcellular_localization + anatomical + modulation)",
        ],
    },
    {
        "stage": "5 — surfaceome_synthesizer (B)",
        "actor": "Sonnet · system.md  (tool-less Messages call)",
        "inputs": [
            "Triage prior  (_summarize_triage_for_planner)",
            "<strong>NEW — Deterministic features (read-only)</strong>  (_summarize_deterministic_for_synthesizer)",
            "<strong>NEW — curator_family_tags</strong>  (hgnc_gene_groups + uniprot_family from IdentifierBundle)",
            "SurfaceEvidenceDraft  (A1 block + ledger slice)",
            "BiologicalContextDraft  (A2 block + ledger slice, when present)",
            "SynthesizerDraft JSON schema",
        ],
        "process": (
            "Single-shot, tool-less Messages-API call (with a small repair "
            "loop). B integrates A1 + A2 into a <code>SynthesizerDraft</code> "
            "&mdash; emits the executive_summary, filters rollups, "
            "accessibility_risks, confidence + confidence_reasoning. With "
            "the new deterministic block in the user message, threshold "
            "calls against <code>ecd_length_residues</code> + the paralog "
            "cross-reactivity discussion are now grounded in real numeric "
            "input."
        ),
        "outputs": [
            "executive_summary  (surface_accessibility=&ldquo;high&rdquo;, llm_family=&ldquo;receptor&rdquo;, &hellip;)",
            "filters_llm  (4 LLM rollup chips: expression_level/breadth, surface_specificity, has_known_ligand)",
            "accessibility_risks  (per-risk present/severity/cited_evidence_ids)",
            "confidence + confidence_reasoning  (anchors on the triage prior + deterministic data)",
        ],
    },
    {
        "stage": "6 — post-passes  (deterministic)",
        "actor": "orchestrator post-pass helpers (no LLM)",
        "inputs": [
            "SynthesizerDraft  (B&rsquo;s output above)",
            "DeterministicFeatures  (from stage 3)",
            "IdentifierBundle  (curator family tags)",
        ],
        "process": (
            "Three post-passes: <code>scrub_headline_risks</code> deletes "
            "structurally-incoherent risks, "
            "<code>_attach_deterministic_families</code> overwrites "
            "<code>hgnc_gene_groups</code> + <code>uniprot_family</code> on "
            "the executive_summary, <code>secreted_form_post_pass</code> "
            "upgrades the secreted_form risk from isoform topology if the "
            "synthesizer hadn&rsquo;t (this is now defense-in-depth since B "
            "sees the topology at stage 5; was load-bearing before this PR). "
            "Then <code>_derive_filters</code> composes the full 17-field "
            "<code>Filters</code> block from the LLM rollups + the "
            "deterministic blocks."
        ),
        "outputs": [
            "SurfaceomeRecord  (gene, executive_summary, filters, surface_evidence, biological_context, accessibility_risks, deterministic_features, evidence, knowledge_gaps, &hellip;)",
        ],
    },
]
