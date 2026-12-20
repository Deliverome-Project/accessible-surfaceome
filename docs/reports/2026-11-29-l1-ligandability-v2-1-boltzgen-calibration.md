# L1 Surfaceome Ligandability v2.1: Paired BoltzGen VHH vs. Minibinder Calibration

Date: 2026-11-29
Branch / Worktree: `agy/surfaceome-ligandability-v1` (`/Users/rcarlson/git/accessible-surfaceome-ligandability`)
Modal Volumes: `surfaceome-ligandability`, `boltzgen-cache`
Total Modal Spend: **~\$97 / \$200** (~\$5.50 fast L1 tracks + ~\$2.30 canary + \$89.24 full 96-run BoltzGen sweep; ~\$103 remaining)

---

## Executive Summary

To establish a **defensible, modality-specific, and evolvable surfaceome ligandability score** separating **VHH nanobodies** from **de novo minibinders**, we completed a three-layer architecture over the **L1 surfaceome library (2,699 proteoform-matched structures; 2,420 unique primary human receptors)**:

1. **Level 1 — Universal Versioned Structural Evidence Tracks (100% L1 coverage, zero errors):**
   - `biophysics_v1` (2,699/2,699): `pLDDT`, `SASA`/`RSA`, secondary structure, 10 Å neighborhood chemistry (hydrophobicity, hydrophobic SASA, polar/aromatic/charge), 3D concavity/convexity (`CN10/14`, `HSE-up/down/ratio`, Pintar protrusion `CX`), `fpocket 4.2` clefts/druggability, **physical accessibility masks** (3D membrane clearance, extracellular `N-X-[S/T]` N-glycan distances/counts, disulfides), Schweke homomer flags, and cached MaSIF-site vertex projections.
   - `pesto_v4_1` (2,699/2,699): 5-channel geometric transformer (`protein`, `dna_rna`, `ion`, `ligand`, `lipid`).
   - `discotope3_v1` (2,699/2,699): ESM-IF1 + 100-XGBoost + GAM antibody epitope propensity.
2. **Level 2 — Frozen Empirical + Paired Generative Benchmarks:**
   - **Site-level empirical ground truth** (`sabdab_contacts_v1` + domain-windowed `Bindome`): **72** L1 human VHH proteins (1,755 structured EC epitope residues), **207** Fab proteins (6,130 residues), and **358** domain-matched Bindome minibinder proteins (10,650 residues).
   - **Protein-level paired generative benchmark (`boltzgen_v1`)**: **48 stratified L1 transmembrane receptors** (**24 × 1-TM, 24 × multi-TM**; excluding 0-TM) × **2 modalities** (`nanobody-anything` VHH vs. `protein-anything` minibinder) × **40 designs/run** = **96 runs / 3,840 all-atom Boltz-2 refolded complexes**, audited with a **3D membrane-slab steric validator** (`lipid_clash <= 0.05`, `in_slab <= 0.15`, `n_ec_contacts >= 4`).
3. **Level 3 — Calibrated v2.1 Modality Scorers (`L_vhh_score`, `L_mb_score`, `p_vhh_beats_mb`):**
   - **Site ranking (5-fold gene-grouped CV on structured EC, `pLDDT >= 70`):**
     - `L_vhh` (joint Fab+VHH prior, de-biased with `has_tm` removed): **0.666 AUROC** (2.40× top-10% enrichment).
     - `L_minibinder`: **0.740 AUROC** universal / **0.760 AUROC** with MaSIF (**0.780** per-protein median, **3.00×** top-10% enrichment).
   - **Protein-level generative calibration (Leave-One-Out CV across all 48 targets):**
     - **Predicting which modality wins (`VHH > Minibinder`):** **LOO AUROC = 0.846** (continuous `VHH - MB` `top5_iptm_ec`: $\rho = 0.651, p = 5.4 \times 10^{-7}$).
     - **Predicting minibinder protein-level tractability (`top5_iptm_ec`):** **LOO Spearman $\rho = 0.622$ ($p = 2.4 \times 10^{-6}$), Pearson $r = 0.668$, moderate-hit AUROC = 0.801**.
     - **Predicting VHH protein-level tractability:** **`v2_vhh_pct` Spearman $\rho = 0.374$ ($p = 0.0088$ overall; $\rho = 0.434, p = 0.034$ on multi-TM)** — lower variance than minibinders because VHH tractability is largely topology-invariant.

---

## Core Scientific Findings

### 1. Paired BoltzGen Benchmark Results by Topology Class (n = 48 Targets, 3,840 Complexes)

| Metric (40 designs per target × modality) | 1-TM (`n = 24`) | Multi-TM (`n = 24`) |
|---|---:|---:|
| **Membrane-valid EC fraction** (VHH vs. Minibinder) | 100.0% vs. 100.0% | **65.0%** vs. 17.5% (**3.7×** higher for VHH) |
| **Median lipid-bilayer clash** (VHH vs. Minibinder) | 0.000 vs. 0.000 | **0.020** vs. 0.210 (**10.5×** lower for VHH) |
| **Median `top5_iptm_ec`** (VHH vs. Minibinder) | 0.373 vs. **0.433** | **0.305** vs. 0.187 |
| **Median `top5_pae_ec`** (VHH vs. Minibinder) | 10.49 vs. **6.63** | **13.35** vs. 17.33 |
| **% Targets with ≥1 moderate EC hit** (`iptm>=0.50, pae<=8`) | 33.3% vs. **58.3%** | **29.2%** vs. 12.5% (**2.3×** higher for VHH) |
| **% Targets where VHH beats Minibinder (`top5_iptm_ec`)** | 33.3% (8/24) | **83.3% (20/24)** |

### 2. Three Biophysical Laws Governing VHH vs. Minibinder Tractability

1. **The Membrane-Steric Barrier Dominates Multi-TM Minibinder Design:**
   - Even with explicit BoltzGen `binding:` (EC) and `not_binding:` (TM+IC) conditioning, de novo minibinders collapsed sideways into the hydrophobic transmembrane bundle on compact multi-TM receptors (median **82.5% membrane-invalid**, median `lipid_clash = 0.210`).
   - VHH nanobodies naturally parked **above the extracellular leaflet** (median **65% membrane-valid**, `lipid_clash = 0.020`), using their longer CDR3 loops (median 16 aa vs. 13 aa for Fabs) to probe extracellular vestibules (e.g., `OXTR`, `TAAR1`, `AGTR1`, `SLC10A1`, `GPR75`).
   - **The autonomous-ECD exception:** When a multi-TM receptor carries a large folded ectodomain (`>150 aa`, e.g., `CNNM1` with 211 aa EC), **both** VHH (40/40 EC, `top5_iptm = 0.452`) and minibinder (40/40 EC, 2 strict / 3 moderate hits, `top5_iptm = 0.515`) succeed cleanly. Thus the true governing variable is **extracellular clearance / autonomous ECD size**, not TM count alone.

2. **On 1-TM Ectodomains, Site Chemistry Separates VHH-Preferred vs. Minibinder-Preferred Targets:**
   - Across the 24 1-TM receptors (all 100% EC-accessible), our fast site-level difference `v2_vhh_pct - v2_mb_pct` predicted which modality won in BoltzGen at **Spearman $\rho = +0.563$ ($p = 0.0042$)**:
     - On `1TM_mb_favored` targets (exposed hydrophobic/PeSTo/MaSIF patches: `PODXL`, `LSMEM2`, `SIGIRR`, `FRMD3`), minibinders hit **0.572 median `top5_iptm_ec`** (4/6 targets hit, up to 28/40 hits) vs. **0.328** for VHHs (1/6).
     - On `1TM_vhh_favored` targets (polar/cleft-rich ectoenzymes & receptors: `CA14`, `CA9`, `CLEC4M`, `CD2`), **VHHs outperformed minibinders** (**0.377** vs. **0.335** median `top5_iptm_ec`, 3/6 vs. 2/6 hit).

3. **Independent Engine Cross-Validation (BoltzGen vs. BindCraft / Bindome):**
   - On 7 of 8 overlapping 1-TM Bindome targets (`SIGIRR` 83.7%, `CD274` 58.1%, `IFNAR2` 48.5%, `AMHR2` 44.1%, `NRG1` 40.0%, `ZNRF3` 36.8%, `TIGIT` 36.7%), BoltzGen `protein-anything` and BindCraft (Bindome) converged on the **same extracellular minibinder binding site** — confirming that the site-level minibinder signal is biophysical rather than model-specific.

---

## L1 Human Surfaceome Landscape (v2.1, n = 2,420 Primary Human Receptors)

| Topology Class | Scored | `Dual-Tractable` | `VHH-Preferred` | `Minibinder-Preferred` | `Challenging` |
|---|---:|---:|---:|---:|---:|
| **Multi-TM** | 1,220 | 145 (11.9%) | **1,013 (83.0%)** | 52 (4.3%) | 10 (0.8%) |
| **1-TM** | 987 | **878 (89.0%)** | 35 (3.5%) | 74 (7.5%) | 0 (0.0%) |
| **0-TM** *(scored for completeness; not in generative panel)* | 138 | 132 (95.7%) | 1 (0.7%) | 5 (3.6%) | 0 (0.0%) |

*(Note: 75 additional L1 human members were marked `Unscored_Insufficient_EC` (<10 structured exposed EC residues) or `Needs_Topology_Review` (4 flagged DeepTMHMM v1 Type-II flips such as `TFRC`). Every scored row carries explicit `risk_flags`: `glycan_proximal`, `membrane_proximal`, `low_plddt_patch`, `schweke_homomer`, `possible_type2_flip`.)*

---

## How the Score Evolves as New Tools Arrive

See [track_registry.json](../../data/analysis/ligandability_v2/track_registry.json). Because Level 1 (raw residue tracks), Level 2 (frozen empirical + BoltzGen benchmarks), and Level 3 (calibrated modality scorers) are strictly decoupled:
1. Any new predictor (e.g., **ScanNet**, **BoltzGen v0.3+ ESMFold2**, **BindCraft2**, **RFantibody/OFAntibody**, or **PeSTo-v5**) writes a single versioned residue track under `/vol/tracks/<track_id>/<cid>.npz`.
2. Re-running `calibrate_v2` evaluates incremental ΔAUROC (site level) and ΔLOO-$\rho$/AUROC (protein level) against the frozen Level-2 benchmarks before promoting `v2.1 → v2.2 / v3.0`.
3. As **Deliverome wet-lab VHH and minibinder hit rates** accumulate, they append directly to Level 2 to replace or re-weight in-silico Boltz-2 outcomes with experimental binding probabilities.

---

## Artifacts & Code

- **Final L1 v2.1 score table (2,420 human receptors):** [data/analysis/ligandability_v2/l1_ligandability_v2_1.tsv](../../data/analysis/ligandability_v2/l1_ligandability_v2_1.tsv)
- **Paired 48-target BoltzGen benchmark table (3,840 complexes):** [data/analysis/ligandability_v2/boltzgen_paired_48.tsv](../../data/analysis/ligandability_v2/boltzgen_paired_48.tsv)
- **Benchmark summary metrics:** [data/analysis/ligandability_v2/boltzgen_benchmark_summary.json](../../data/analysis/ligandability_v2/boltzgen_benchmark_summary.json)
- **Evolvable Track Registry:** [data/analysis/ligandability_v2/track_registry.json](../../data/analysis/ligandability_v2/track_registry.json)
- **De-biased v2 site calibration & panel:** [data/analysis/ligandability_v2/report_v2.json](../../data/analysis/ligandability_v2/report_v2.json), [data/analysis/ligandability_v2/panel_48_v2.tsv](../../data/analysis/ligandability_v2/panel_48_v2.tsv)
- **Modal apps & analysis scripts:**
  - [modal/ligandability_tracks_app.py](../../modal/ligandability_tracks_app.py)
  - [modal/ligandability_calibrate_v2_app.py](../../modal/ligandability_calibrate_v2_app.py)
  - [modal/boltzgen_benchmark_app.py](../../modal/boltzgen_benchmark_app.py)
  - [scripts/ligandability/analyze_boltzgen_benchmark.py](../../scripts/ligandability/analyze_boltzgen_benchmark.py)
  - [scripts/ligandability/build_final_ligandability_v2_1.py](../../scripts/ligandability/build_final_ligandability_v2_1.py)
