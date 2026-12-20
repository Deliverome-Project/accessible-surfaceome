# L1 Surfaceome Ligandability Calibration v1: VHH vs. Minibinders

Date: 2026-11-28
Branch: `agy/surfaceome-ligandability-v1` (off `origin/dev`)
Modal volume: `surfaceome-ligandability` (total compute spent in v1: ~\$5–\$6)

## Executive Summary

We built a modular, versioned per-residue evidence store across all **2,699 L1 proteoform-matched structures** (`biophysics_v1` including `fpocket`, 3D concavity/protrusion, N-glycan & membrane-clearance masks, and cached MaSIF-site vertex projections; `pesto_v4_1` 5-channel geometric transformer; `discotope3_v1` ESM-IF1 antibody epitope predictor) and benchmarked them using **5-fold gene-grouped cross-validation** on strictly exposed extracellular residues (`DeepTMHMM v1 == O` and `RSA >= 0.05`) against three modality ground truths:

- **VHH / single-domain antibodies** (full SAbDab + SIFTS, deduplicated): **72** L1 human proteins / 18,018 exposed EC residues / 1,820 epitope residues (10.1%)
- **De novo minibinders** (Bindome / BindCraft, strictly inside designed domain windows): **359** L1 human proteins / 63,733 exposed EC residues / 12,538 interface residues (19.7%)
- **Conventional Fab / Fv antibodies** (full SAbDab + SIFTS reference track): **218** L1 human proteins / 60,032 exposed EC residues / 6,544 epitope residues (10.9%)

### Four Core Findings

1. **VHH and minibinders are genuinely distinct, non-interchangeable modalities.**
   - **MaSIF-site alone** (the engine behind SURFACE-Bind) scores **0.682 AUROC** (0.696 per-protein median) on **minibinders**, but is near-random on **VHHs (0.500–0.542)** and **Fabs (0.513–0.526)**.
   - **Cross-modality transfer loses 13–14 AUROC points:** a model trained on minibinders drops from **0.733 → 0.609** on VHHs (and **0.591** on Fabs); a model trained on VHHs drops from **0.674 → 0.602** on minibinders. Conversely, **Fab → VHH** transfers strongly (**0.700 AUROC**, beating VHH-only 0.674 due to 3× larger sample size).
   - On the **11 L1 proteins** that have both an experimental VHH complex and Bindome minibinder designs inside the same domain window, median residue Jaccard overlap is **0.095** (median centroid separation **15.4 Å**; 3/11 — ICOSLG, TNF, KIR2DL1 — have **0** overlapping residues).

2. **Orthogonal predictor stacks drive each modality:**
   - **Minibinders** are dominated by **PeSTo-protein** (alone 0.681 AUROC, 2.27× top-10% enrichment; LR weight `+0.59`), **MaSIF-site** (alone 0.680 AUROC), and **local hydrophobic SASA fraction** (`hydro_sasa_frac_nb10` alone 0.637 AUROC; actively anti-polar: `polar_frac_nb10` = 0.407).
   - **VHHs** are dominated by **DiscoTope-3.0 / ESM-IF1** (alone 0.641 AUROC, 2.36× enrichment; LR weight `+0.60`), **structural order (`pLDDT`)** (median 93.5 vs. 89.8 on minibinders, Cliff's $\delta = +0.26$), **higher local concavity / lower protrusion** (`hse_up` 13.5 vs. 12.0, `protrusion_cx` 0.628 vs. 0.681, $p = 1.9 \times 10^{-8}$), **more polar tolerance** (`polar_frac_nb10` 0.613 vs. 0.585, $p = 1.3 \times 10^{-10}$), and **glycan avoidance** (`nglycans_12` LR weight `-0.16`).

3. **Incremental value of MaSIF-site (informs full-surfaceome scaling):**
   - On top of `Biophysics+fpocket + PeSTo + DiscoTope-3.0`, adding **MaSIF-site** adds **+0.000 AUROC** to VHH (`0.667 → 0.668` LR; `0.674 → 0.671` GBDT) and **-0.001** to Fab, while adding **+0.014 pooled / +0.025 per-protein median AUROC** to **minibinders** (`0.751 → 0.776` per-protein median).

4. **Critical calibration gaps & confounds caught in v1 (must fix in v2):**
   - **Missing protein-level negatives (survivorship bias):** Both SAbDab and Bindome only contain *succeeding* targets (Bindome min `ipSAE = 0.70`, median `0.89`). Consequently, our residue-level predictors rank *where* on a protein a binder lands (AUROC 0.67–0.78), but show near-zero correlation ($\rho = 0.02\text{–}0.06$) with Bindome's protein-level `n_designs_used` or `max_ipSAE`. Measuring true **protein-level tractability** (especially across the 1,267 multi-TM proteins where Bindome covers only 2.4%) requires a fixed-budget generative benchmark that records both **successes and failures**.
   - **GPCR crystallization bias (`has_tm`):** SAbDab VHHs are heavily enriched in GPCRs, giving `has_tm` a positive weight (`+0.135`) for VHH and negative (`-0.073`) for minibinders. Remove `has_tm` from the intrinsic site scorer in v2 and keep membrane clearance strictly as a physical steric penalty.
   - **Base-rate scaling & low-pLDDT loop artifacts:** Unweighted GBDT probabilities inherit modality base rates (10.1% VHH vs. 19.7% minibinder), skewing raw `vhh_minus_mb` comparisons; and 15.0% of Bindome sites sit at `pLDDT < 70` (vs. 3.6% of experimental VHH epitopes and 6.0% of Fabs). v2 should calibrate scores to standardized log-odds / percentile scales with explicit `pLDDT >= 70` structured gating.
   - **Upstream DeepTMHMM v1 Type-II flip:** Sanity-checking `TFRC` (Transferrin Receptor) revealed `EC = 2` aa due to a known DeepTMHMM v1 Type-II topology flip; v2 should cross-check UniProt/consensus topology flags on single-pass flips.

---

## 5-Fold Gene-Grouped CV Ablations (Exposed EC Residues)

| Track Set | VHH (LR / GBDT) | VHH Prot-Med | Minibinder (LR / GBDT) | MB Prot-Med | Fab (LR / GBDT) | Fab Prot-Med |
|---|---:|---:|---:|---:|---:|---:|
| `1_masif_only` | 0.542 / 0.500 | 0.514 / 0.500 | 0.681 / 0.682 | 0.696 / 0.695 | 0.526 / 0.513 | 0.543 / 0.528 |
| `2_biophysics_fpocket` | 0.602 / 0.612 | 0.582 / 0.623 | 0.671 / 0.676 | 0.677 / 0.682 | 0.664 / 0.670 | 0.653 / 0.687 |
| `3_bio_plus_pesto` | 0.607 / 0.625 | 0.593 / 0.634 | 0.721 / 0.731 | 0.740 / 0.749 | 0.662 / 0.673 | 0.658 / 0.688 |
| `4_bio_pesto_discotope` | 0.667 / **0.674** | **0.674** / 0.637 | 0.723 / 0.733 | 0.742 / 0.751 | 0.716 / **0.717** | 0.709 / 0.711 |
| `5_all_with_masif` | **0.668** / 0.671 | **0.681** / 0.656 | **0.742** / **0.748** | **0.772** / **0.776** | 0.716 / 0.716 | 0.704 / 0.714 |

### Cross-Modality Transfer AUROC (GBDT, target genes excluded from train)

| Trained On \ Tested On | VHH | Minibinder | Fab |
|---|---:|---:|---:|
| **VHH** | **0.674** | 0.602 | 0.670 |
| **Minibinder** | 0.609 | **0.733** | 0.591 |
| **Fab** | **0.700** | 0.593 | **0.717** |

---

## Artifacts & Reproduction

- Modal track builder: [modal/ligandability_tracks_app.py](../../modal/ligandability_tracks_app.py)
- Calibration engine: [modal/ligandability_calibrate_app.py](../../modal/ligandability_calibrate_app.py)
- Full metrics JSON: [data/analysis/ligandability_v1/report.json](../../data/analysis/ligandability_v1/report.json)
- Scored L1 proteins (2,699 members): [data/analysis/ligandability_v1/l1_protein_scores.tsv](../../data/analysis/ligandability_v1/l1_protein_scores.tsv)
- Scored EC candidate patches (6,075 patches): [data/analysis/ligandability_v1/l1_patch_scores.tsv](../../data/analysis/ligandability_v1/l1_patch_scores.tsv)
- Stratified 60-target generative panel: [data/analysis/ligandability_v1/calibration_panel_60.tsv](../../data/analysis/ligandability_v1/calibration_panel_60.tsv)
