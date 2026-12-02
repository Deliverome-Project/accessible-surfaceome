# Human Surfaceome Ligandability v2.2: Full-Surfaceome Expansion (VHH vs. De Novo Minibinder)

**Date:** 2026-11-30
**Branch / Worktree:** `agy/surfaceome-ligandability-v1` (`/Users/rcarlson/git/accessible-surfaceome-ligandability`)
**Scope:** Full canonical human surfaceome (**5,317 genes**: 2,358 L1 + 2,959 non-L1 canonical accessions)
**Deliverables:**
- [surfaceome_ligandability_v2_2.tsv](file:///Users/rcarlson/git/accessible-surfaceome-ligandability/data/analysis/ligandability_v2_2/surfaceome_ligandability_v2_2.tsv) (5,317 genes, calibrated `L_vhh_score`, `L_mb_score`, `L_mb_raw_nohom`, `p_vhh_beats_mb`, modality tier, risk flags, empirical & BoltzGen anchors)
- [surfaceome_top_patches_v2_2.tsv](file:///Users/rcarlson/git/accessible-surfaceome-ligandability/data/analysis/ligandability_v2_2/surfaceome_top_patches_v2_2.tsv) (14,687 DBSCAN candidate EC patches across VHH & Minibinder modalities)
- [surfaceome_topology_audit.tsv](file:///Users/rcarlson/git/accessible-surfaceome-ligandability/data/analysis/ligandability_v2_2/surfaceome_topology_audit.tsv) (77 topology audit rows, including 6 UniProt Type-II repairs and 23 discordant flags)
- [track_registry_v2_2.json](file:///Users/rcarlson/git/accessible-surfaceome-ligandability/data/analysis/ligandability_v2_2/track_registry_v2_2.json) & [report_v2_2.json](file:///Users/rcarlson/git/accessible-surfaceome-ligandability/data/analysis/ligandability_v2_2/report_v2_2.json)

---

## 1. Executive Summary

Ligandability **v2.2** scales the de-biased, BoltzGen-calibrated VHH vs. de novo minibinder scoring framework from the L1 library (2,420 genes) to the **entire 5,317-gene canonical human surfaceome**, while fixing all three structural limitations identified during the v2.1 audit:

1. **Universal, MaSIF-free Full-Surfaceome Parity:** Every structured surfaceome protein (**5,112 / 5,317**, including 100% of canonical L1 human genes via AFDB v6 + L1 ColabFold fallback) is scored with the exact same 33 universal features (`biophysics_v1` + `pesto_v4_1` + `discotope3_v1`, zero `has_tm` bias, zero MaSIF dependency). Expanding SAbDab (+226 non-L1 antibody complexes → 1,020 mapped complexes) and Bindome across the full surfaceome **improved every single 5-fold gene-grouped site CV metric** over v2.1 — including beating v2.1+MaSIF on minibinders (**0.7694 AUROC** universal vs. 0.7596 with MaSIF).
2. **Empirically Validated Multi-TM Homomer Subunit-Interface Calibration:** Auditing residuals on the 48-target paired BoltzGen benchmark revealed that compact multi-TM homomeric channels (`KCNN2`, `KCNH1`, `KCNT1`, `TRPV3`, `TRPM2/4/8`) systematically underperformed raw minibinder predictions by **−0.079 iPTM** (exposed hydrophobic subunit interfaces in monomeric AF2 models inflate `PeSTo-protein`), while VHH showed ~0 bias (−0.005). Incorporating `compact_mtm_hom` (`n_tm > 1`, `n_ec < 150`, Schweke or UniProt homomer) into the protein-level model improved Minibinder LOO-CV Spearman from **0.591 → 0.645** ($p = 7.55 \times 10^{-7}$) and `VHH > Minibinder` winner LOO AUROC to **0.852**.
3. **Honest Difficulty & Topology Stratification:**
   - **6 confirmed 1-TM Type-II topology flips** repaired via UniProt `TOPOLOGICAL_DOMAIN: Extracellular` consensus (`ABHD2`, `COMT`, `LYSMD3`, `LYSMD4`, `CALY`, `TMEM98`); multi-TM proteins with legacy UniProt disagreements (`n = 16`, e.g., `ANO4`, `SLC26A11`) are flagged rather than blindly flipped.
   - Separated **`Disordered_ECD`** (`n = 201`: `SPN`, `XG`, `SDC1`, `ARMH4`, `PTPRA`, `BEST4`), **`Minimal_ECD`** (`n = 178`: membrane proteins with <30 aa EC and <15 structured EC residues, e.g., `TMEM169`), **`Globular_No_Signal_0TM`** (`n = 793`: 0-TM proteins with zero predicted extracellular sequence), and tightened **`Challenging`** (`n = 383`: `max(L_vhh, L_mb) < 45`, honestly flagging hard channels/pumps/cyclases/GPCRs like `KCNH2/7`, `TRPM2/4`, `TRPV1/2`, `ADCY8`, `ATP7A/B`, `F2RL1`, `MRGPRX4`).

---

## 2. Cohort, Track Coverage & Topology Provenance

| Stage / Resource | Coverage | Notes |
|---|---|---|
| Canonical human surfaceome manifest | **5,317 genes** | Union of D1 `surface_annotation` (5,316) and `deep_dive_binding_sites/cohort.tsv` (5,115); 2,358 in L1, 2,959 non-L1 |
| 3D structures loaded (`AFDB v6` + L1 ColabFold fallback) | **5,112 / 5,317 (96.1%)** | **100.0%** of canonical L1 human genes covered (recovered 20 AFDB-absent L1 targets including `F2RL1`, `CCR2`, `CD200`, `CD96`, `NRP2`, `EPHA5`, `KLRG1`, `LINGO1` via cached L1 ColabFold tracks); 205 non-L1 absent from AFDB |
| `biophysics_v1` (pLDDT, SASA/RSA, SSE, 10 Å chem, geometry, fpocket 4.2, masks) | **5,112 / 5,112 (100%)** | 2,145 reused from L1 + 2,947 newly computed (`err = 0`) + 20 L1 ColabFold fallback |
| `pesto_v4_1` (5 interface channels, A10G) | **5,112 / 5,112 (100%)** | 2,155 reused from L1 + 2,937 newly computed (`err = 0`) + 20 L1 ColabFold fallback |
| `discotope3_v1` (ESM-IF1 + 100 XGBoost + GAM, A10G) | **5,112 / 5,112 (100%)** | 2,155 reused from L1 + 2,937 newly computed (`err = 0`) + 20 L1 ColabFold fallback |
| `sabdab_contacts_v1` (≤5 Å heavy-atom SIFTS-mapped epitopes) | **1,020 / 1,185 complexes** | +226 newly mapped non-L1 complexes across 104 additional human surfaceome targets |
| Topology provenance (`DeepTMHMM v1` primary) | `5,288` v1 / `6` Type-II repaired / `7` dtm2-discordant / `16` multi-TM UniProt-discordant | All 6 automatic repairs strictly restricted to `1-TM` with UniProt `Extracellular >= 40 aa` overlapping DeepTMHMM v1 `'I'` (`>= 65%`) |

---

## 3. Site-Level & Protein-Level Calibration Performance

### 3.1 Five-Fold Gene-Grouped Site CV (Structured Exposed EC: `topo==O`, `RSA>=0.05`, `pLDDT>=70`)

| Modality & Track Set | Labeled Proteins (Pos / Total EC Res) | Pooled AUROC | Per-Protein Median AUROC | PR-AUC (Lift) | Top-10% Enrichment |
|---|---|---:|---:|---:|---:|
| **VHH (`vhh_only`, universal)** | 72 (1,765 / 15,555) | 0.6301 | 0.5945 | 0.2009 (1.77×) | 2.23× |
| **VHH (`fab_vhh_1x`, universal — v2.2 active)** | 72 VHH + 273 Fab | **0.6711** | **0.6420** | **0.2142 (1.89×)** | **2.42×** |
| **VHH (`fab_vhh_2x`, universal)** | 72 VHH + 273 Fab | 0.6709 | 0.6481 | 0.2187 (1.93×) | 2.45× |
| **Fab (`universal`, reference)** | 273 (7,737 / 67,911) | **0.7017** | **0.6571** | **0.2373 (2.08×)** | **2.57×** |
| **Minibinder (`universal`, NO MaSIF — v2.2 active)** | 799 (24,509 / 125,780) | **0.7694** | **0.7795** | **0.4900 (2.51×)** | **3.03×** |

*Progression:* Compared with v2.1 on L1 (`VHH = 0.6655`, `MB universal = 0.7401`, `MB + MaSIF = 0.7596`), expanding training labels to the full surfaceome improved every modality and allowed the fast MaSIF-free universal model to surpass v2.1+MaSIF on minibinders (+0.0098 AUROC) at ~5% of the compute cost. Across all 5,112 structures, **782,549 structured exposed EC residues** (4,262 proteins; 4,002 with ≥10 structured EC residues) were percentile-calibrated, yielding **14,687 DBSCAN candidate EC patches** (`eps = 9 Å`, ≥4 residues ≥75th percentile).

### 3.2 Protein-Level Calibration (LOO-CV on All 48/48 Paired BoltzGen Targets)

| Target Metric | v2.1 (L1 + MaSIF) | v2.2 Base (Universal) | **v2.2 Final (+ `compact_mtm_hom`)** |
|---|---:|---:|---:|
| **`VHH > Minibinder` winner (LOO AUROC)** | 0.846 | 0.846 | **0.852** |
| **Minibinder `top5_iptm_ec` (LOO Spearman $\rho$)** | 0.622 | 0.591 | **0.645 ($p = 7.55 \times 10^{-7}$)** |
| **Minibinder `top5_iptm_ec` (LOO Pearson $r$)** | 0.668 | 0.670 | **0.675** |
| **Minibinder moderate EC hit (LOO AUROC)** | 0.801 | 0.769 | **0.769** |
| **VHH `vhh_site_pct` vs. `top5_iptm_ec` ($\rho$, all 48)** | 0.374 | 0.313 | **0.313 ($p = 0.030$)** |
| **VHH `vhh_site_pct` vs. `top5_iptm_ec` ($\rho$, compact multi-TM)** | 0.434 | 0.446 | **0.446 ($p = 0.038$)** |

**Learned standardized coefficients (transparent linear layer):**
- `pred_mb_iptm`: `compact_mtm = -0.0872`, `mb_pct = +0.0341`, `compact_mtm_hom = -0.0251`, `mem_A = +0.0247`, `log1p_ec = -0.0033`
- `pred_vhh_iptm`: `mem_A = +0.0186`, `vhh_pct = +0.0137`
- `p_vhh_beats_mb`: `compact_mtm = +1.0836`, `mem_A = -0.7452`, `mb_pct = -0.6565`, `vhh_pct = +0.2951`, `compact_mtm_hom = -0.2121`, `log1p_ec = +0.0234`

---

## 4. Full-Surfaceome Modality & Difficulty Map (5,317 Genes)

| Tier / Category | Total (5,317) | L1 (2,358) | Non-L1 (2,959) | 1-TM (1,544) | Multi-TM (2,050) | 0-TM (1,723) |
|---|---:|---:|---:|---:|---:|---:|
| **Dual-Tractable** (`L_vhh >= 45` & `L_mb >= 55`) | **2,180** | 1,141 | 1,039 | 1,156 | 252 | 772 |
| **VHH-Preferred** | **1,209** | 801 | 408 | 45 | 1,152 | 12 |
| **Minibinder-Preferred** | **118** | 67 | 51 | 56 | 43 | 19 |
| **Challenging** (`max(L_vhh, L_mb) < 45`) | **383** | 239 | 144 | 1 | 382 | 0 |
| **Disordered_ECD** (`n_ec >= 30`, `n_ec_struct < 25`) | **201** | 90 | 111 | 101 | 69 | 31 |
| **Minimal_ECD** (`n_tm >= 1`, `n_ec < 30`, `n_ec_struct < 15`) | **178** | 16 | 162 | 89 | 89 | 0 |
| **Globular_No_Signal_0TM** (`0-TM`, `n_ec == 0`) | **793** | 0 | 793 | 0 | 0 | 793 |
| **Needs_Topology_Review** | **50** | 4 | 46 | 50 | 0 | 0 |
| **No_AFDB_Structure** | **205** | 0 | 205 | 46 | 63 | 96 |

Key structural takeaways:
- **1-TM surface proteins (1,544):** Dominated by **Dual-Tractable (1,156, 74.9%)**; 101 fall cleanly into `Disordered_ECD` (mucins/stalks), 89 into `Minimal_ECD`, and 50 into `Needs_Topology_Review`.
- **Multi-TM surface proteins (2,050):** Dominated by **VHH-Preferred (1,152, 56.2%)** and **Challenging (382, 18.6%)**, with **252 Dual-Tractable** and **43 Minibinder-Preferred** multi-TM proteins carrying large autonomous ECDs (`>150 aa`, e.g., `GABBR1`, `NPC1`, `P2RX4`, `GRIN2C`, `GRIK5`, `CHRNA5`, `CNNM1`).
- **0-TM surfaceome candidates (1,723):** Cleanly splits into **793 `Globular_No_Signal_0TM`** (intracellular/peripheral entries lacking a signal peptide) vs. **803 scored secreted/GPI-anchored ectodomains** (772 Dual-Tractable, 19 Minibinder-Preferred, 12 VHH-Preferred).

---

## 5. Landmark Target & Topology-Repair Audit

| Gene | L1 | TM Class | EC (Struct) | `L_vhh` | `L_mb` (`Raw`) | `p(VHH>MB)` | v2.2 Tier | Key Risk / Provenance Flags |
|---|---|---|---:|---:|---:|---:|---|---|
| **CD274** (PD-L1) | 1 | 1-TM | 220 (167) | **63.7** | **70.3** (69.1) | 0.127 | `Dual-Tractable` | `schweke_homomer` |
| **TFRC** | 1 | 1-TM | 674 (404) | **60.1** | **67.0** (64.6) | 0.157 | `Dual-Tractable` | `schweke_homomer` |
| **EGFR** | 1 | 1-TM | 621 (479) | **61.7** | **62.6** (61.6) | 0.227 | `Dual-Tractable` | — |
| **CD200** | 1 | 1-TM | 206 (160) | **63.2** | **69.3** (68.0) | 0.141 | `Dual-Tractable` | Recovered via L1 ColabFold fallback |
| **CD38** | 1 | 1-TM | 256 (187) | **54.0** | **50.2** (50.3) | 0.585 | `VHH-Preferred` | Deep catalytic cleft |
| **ABHD2** | 0 | 1-TM | 395 (239) | **50.0** | **59.3** (56.3) | 0.414 | `Dual-Tractable` | `type2_topology_repaired` (12→395 aa EC) |
| **COMT** | 0 | 1-TM | 245 (170) | **49.6** | **59.8** (57.6) | 0.423 | `Dual-Tractable` | `type2_topology_repaired` (7→245 aa EC) |
| **TMEM98** | 0 | 1-TM | 201 (87) | **53.3** | **58.6** (58.7) | 0.417 | `Dual-Tractable` | `type2_topology_repaired` (4→201 aa EC) |
| **GABBR1** | 0 | multi-TM | 624 (430) | **61.8** | **66.4** (65.0) | 0.21 | `Dual-Tractable` | Large autonomous ECD (non-L1) |
| **CNNM1** | 1 | multi-TM | 211 (66) | **45.0** | **54.8** (51.8) | 0.359 | `Minibinder-Preferred` | BoltzGen confirmed MB hit (top5=0.515) |
| **OXTR** | 1 | multi-TM | 96 (55) | **47.4** | **22.5** (17.1) | 0.906 | `VHH-Preferred` | `membrane_proximal` |
| **CXCR4** | 1 | multi-TM | 94 (60) | **46.8** | **9.2** (17.2) | 0.845 | `VHH-Preferred` | `oligomeric_subunit_interface_risk,membrane_proximal` |
| **CCR2** | 1 | multi-TM | 102 (63) | **46.9** | **23.0** (18.2) | 0.895 | `VHH-Preferred` | Recovered via L1 ColabFold fallback |
| **F2RL1** | 1 | multi-TM | 101 (41) | **35.8** | **4.8** (0.0) | 0.952 | `Challenging` | `glycan_proximal,membrane_proximal` (ColabFold) |
| **KCNH2** | 1 | multi-TM | 93 (55) | **34.1** | **22.4** (17.3) | 0.807 | `Challenging` | `membrane_proximal` |
| **TRPM2** | 1 | multi-TM | 95 (73) | **38.3** | **9.6** (17.5) | 0.743 | `Challenging` | `oligomeric_subunit_interface_risk` (−8 pt homomer adj) |
| **TRPM4** | 1 | multi-TM | 87 (46) | **35.9** | **8.1** (16.3) | 0.744 | `Challenging` | `oligomeric_subunit_interface_risk` (−8 pt homomer adj) |
| **ADCY8** | 1 | multi-TM | 78 (30) | **32.8** | **0.0** (4.1) | 0.915 | `Challenging` | `oligomeric_subunit_interface_risk,membrane_proximal` |
| **SPN** (CD43) | 1 | 1-TM | 236 (0) | — | — | — | `Disordered_ECD` | Mucin/IDR |
| **SDC1** | 1 | 1-TM | 232 (12) | 38.2 | 47.1 | 0.607 | `Disordered_ECD` | `disordered_ecd,membrane_proximal` |
| **TMEM169** | 1 | multi-TM | 2 (0) | — | — | — | `Minimal_ECD` | Minimal loop |

---

## 6. Session Modal Spend & Evolvable Next Steps

| Compute Phase | Approx. Modal Spend |
|---|---:|
| L1 fast universal tracks (`biophysics_v1`, `pesto_v4_1`, `discotope3_v1`, `sabdab_contacts_v1`) | ~\$5.50 |
| Paired 48-target BoltzGen v0.2.0 benchmark (96 runs × 40 designs = 3,840 Boltz-2 complexes + canary) | ~\$91.50 |
| Non-L1 full-surfaceome expansion (~2,947 `biophysics_v1`, 2,937 `pesto_v4_1`, 2,937 `discotope3_v1`, +259 SAbDab PDBs, `calibrate_v2_2`) | ~\$12.00 |
| **Session Total Spent** | **~\$109 / \$200** |
| **Remaining Budget** | **~\$91** |

### Recommended Next Steps (Optional, Within Remaining ~\$91 Budget)
1. **Cross-Engine Validation (~16–20 targets, ~\$30–\$45):** Run a second generative VHH engine (e.g., **RFantibody / RFdiffusion** or **BindCraft-VHH**) on a 16-target stratified subset of the frozen 48-target panel to confirm that our VHH > Minibinder advantage on multi-TM targets and `vhh_site_pct` ranking are engine-independent (not BoltzGen-specific).
2. **Oligomeric Multi-TM Channel Complexes (~6–8 targets, ~\$15–\$20):** Run BoltzGen on Schweke **biological tetramer/homomer PDBs** (e.g., `KCNN2`, `TRPV3`, `KCNH1`) to quantify how much masking the subunit interface shifts VHH vs. Minibinder EC hit rates in true oligomeric geometry.
3. **Commit & Open PR / D1 Integration (\$0):** Commit scripts, Modal apps, v2.2 tables, and reports on `agy/surfaceome-ligandability-v1`, optionally pushing a versioned `surfaceome_ligandability_v2_2` table to D1 / viewer once you've reviewed the scores.
