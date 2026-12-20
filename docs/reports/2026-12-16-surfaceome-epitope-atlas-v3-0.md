# Human Surfaceome Broad Epitope Atlas & Cross-Engine Ligandability Calibration (v3.0)

**Date:** 2026-12-16
**Branch / Worktree:** `agy/surfaceome-ligandability-v1` (`/Users/rcarlson/git/accessible-surfaceome-ligandability`)
**Scope:** Exhaustive non-overlapping epitope tiling (**57,320 EC epitopes** across **4,075** structured canonical human surfaceome proteins) + **5,317-gene** broad epitope breadth & shared-scale difficulty atlas, backed by **4 independent structural/generative paradigms**:
1. **Experimental structural epitopes (`SAbDab`):** 1,020 mapped complexes (`72` VHH, `273` Fab, `115` multi-epitope human antigens carrying `305` spatially distinct antibody epitopes)
2. **AF2-backprop minibinders (`BindCraft / Bindome`):** 799 human surfaceome targets
3. **All-atom diffusion + Boltz-2 refolding (`BoltzGen v0.2.0`):** **54 paired VHH vs. Minibinder targets** (**4,320** refolded complexes: 48 stratified 1-TM/multi-TM + 6 v3 stress-test including **Nav1.7/Nav1.8 4-domain pore rings**, olfactory receptors, and disordered 1-TM stalks)
4. **SE(3) diffusion + ProteinMPNN + RF2-Ab (`RosettaCommons/RFantibody`):** **10 paired targets × 2 epitopes (20 runs, 480 RF2-Ab VHH complexes)** spanning 5 × 1-TM and 5 × multi-TM targets

**Primary Deliverables:**
- [surfaceome_epitope_atlas_v3_0.tsv.gz](file:///Users/rcarlson/git/accessible-surfaceome-ligandability/data/analysis/ligandability_v3/surfaceome_epitope_atlas_v3_0.tsv.gz) — **57,320 non-overlapping EC epitopes** (`r = 12 Å`, `≥ 15 Å` center separation) with per-epitope `E_vhh_abs`, `E_mb_abs`, `vhh_difficulty`, `mb_difficulty`, `epitope_modality`, 3D Schweke homomer burial, membrane & N-glycan clearance, and exact residue lists.
- [surfaceome_ligandability_v3_0.tsv](file:///Users/rcarlson/git/accessible-surfaceome-ligandability/data/analysis/ligandability_v3/surfaceome_ligandability_v3_0.tsv) — **5,317 canonical human genes** with viable epitope counts by difficulty (`Easy`/`Moderate`/`Hard`), shared-scale `L_vhh_abs` vs. `L_mb_abs`, `p_vhh_beats_mb`, `p_vhh_hit40`, `p_mb_hit40`, and steric/topology flags.
- [boltzgen_stress_v3_summary.tsv](file:///Users/rcarlson/git/accessible-surfaceome-ligandability/data/analysis/ligandability_v3/boltzgen_stress_v3_summary.tsv), [rfantibody_cross_engine_32.tsv](file:///Users/rcarlson/git/accessible-surfaceome-ligandability/data/analysis/ligandability_v3/rfantibody_cross_engine_32.tsv), [rfantibody_cross_engine_summary.json](file:///Users/rcarlson/git/accessible-surfaceome-ligandability/data/analysis/ligandability_v3/rfantibody_cross_engine_summary.json), [atlas_v3_0_registry.json](file:///Users/rcarlson/git/accessible-surfaceome-ligandability/data/analysis/ligandability_v3/atlas_v3_0_registry.json).

---

## 1. Key Publication-Grade Findings

### 1.1 Exhaustive Non-Overlapping Epitope Tiling & Multi-Epitope SAbDab Validation
Rather than scoring only a protein's single best site (v2.1–v2.3), v3.0 tiles every structured exposed extracellular surface (`topo == O`, `RSA ≥ 0.05`, `pLDDT ≥ 70`) into all non-overlapping ~12 Å footprints separated by `≥ 15 Å` (no top-3 cap), yielding **57,320 distinct candidate epitopes** across **4,075** proteins:
- **Real 3D Schweke biological homomer interface masking (`994/994` complexes aligned & audited):** **2,602** monomeric "EC" epitopes are masked as **`homomer_buried`** (`≥ 35%` of residues occluded within `7.0 Å` by partner subunits in real biological dimers/trimers/tetramers/pentamers — e.g., **8/20** epitopes on trimeric `ASIC1`, **3/5** on C4 `KCNA3`, **2/5** on C4 `KCNN2`, **2/4** on C4 `TRPV1`, **4/29** on dimeric `TFRC`).
- **Multi-epitope empirical benchmark (`115` SAbDab human antigens carrying `305` spatially distinct solved antibody epitopes):**
  - **Tiling coverage:** **99.7% (304 / 305)** of all distinct solved antibody epitopes are captured by our non-overlapping surfaceome tiling.
  - **Within-protein epitope-level discrimination (same antigen, targeted vs. non-targeted epitopes):** **0.7474 median AUROC** for our VHH epitope scorer vs. **0.5375** for our Minibinder epitope scorer (**+21.0 AUROC points** of within-protein modality specificity).
  - **Multi-epitope recall:** **62.3%** of all 305 distinct solved epitopes fall in the top-3 predicted epitopes per antigen and **74.4%** in the top-5; predicted accessible epitope count significantly tracks empirical distinct PDB epitope multiplicity (Spearman $\rho = 0.192, p = 0.0397$).

### 1.2 Shared-Scale Hit-Difficulty Calibration (54 Paired BoltzGen Targets = 4,320 Complexes)
Replacing saturated `top-10` percentiles with un-saturated per-epitope log-odds (`vhh_top5_logit`, `mb_top5_logit`), `max_ec_seg`, 3D Schweke homomer burial, and 6 new low-end / 24-TM channel anchors (`SCN9A`, `SCN10A`, `OR51E2`, `OR2H2`, `SDC1`, `ARMH4`) substantially improved LOO-CV across all **54 paired targets**:

| Protein-Level Metric (LOO-CV) | v2.3 (`n = 48`, top-10 pct) | **v3.0 (`n = 54`, un-saturated logits + 3D burial)** |
|---|---:|---:|
| **VHH `top5_iptm_ec` Pearson $r$** | 0.189 | **0.404** (+0.215!) |
| **VHH `hit >= 0.40` AUROC** | — | **0.648** |
| **Minibinder `top5_iptm_ec` Pearson $r$** | 0.686 | **0.696** (Spearman $\rho = 0.629, p = 3.54 \times 10^{-7}$) |
| **Minibinder `hit >= 0.40` AUROC** | 0.776 | **0.838** (+0.062!) |
| **`VHH > Minibinder` Winner AUROC** | 0.850 | **0.820** (across full spectrum incl. disordered 1-TM & Nav1.7/1.8) |

Both `L_vhh_abs` and `L_mb_abs` (and per-epitope `E_vhh_abs`, `E_mb_abs`) now sit on **one shared, honest absolute scale** (`Boltz-2 top5_iptm_ec 0.15 → 0`, `0.65 → 100`), eliminating the v2.3 separate-rescaling distortion:
- **Easy (`pred_iptm ≥ 0.45`):** High-yield in silico (~10–30%+ hit rate; small design campaign ~20–100 designs)
- **Moderate (`0.35–0.45`):** Standard campaign (~2–10% hit rate; ~100–500 designs)
- **Hard (`0.25–0.35`):** High-sampling specialist campaign (~0.2–2% hit rate; ~500–5,000+ designs — e.g., compact GPCRs, channels)
- **Blocked_or_LowYield (`< 0.25` or sterically occluded):** Homomer-buried (`≥ 35%`), membrane-blocked (`< 6.5 Å` VHH; `< 13.0 Å` or `max_ec_seg < 150` MB), or disordered (`pLDDT < 70`).

### 1.3 Direct Validation on 24-TM Therapeutic Sodium Channels (`Nav1.7` / `Nav1.8`) & Low-End Anchors

| Target (Stress-Test Category) | Modality | Designs | Membrane-Valid EC | Lipid Clash | `top5_iptm_ec` | `max_iptm_ec` | Hits (`≥ 0.40`) |
|---|---|---:|---:|---:|---:|---:|---:|
| **SCN9A (Nav1.7)** *(4-domain pore + turret ring, 576 aa)* | **VHH** | 40 | **40/40 (100%)** | **0.00** | **0.432** | **0.471** | **7** |
| **SCN9A (Nav1.7)** *(4-domain pore + turret ring, 576 aa)* | **Minibinder** | 40 | **0/40 (0%)** | **0.34** | **0.000** | **0.000** | **0** |
| **SCN10A (Nav1.8)** *(4-domain pore + turret ring, 581 aa)* | **VHH** | 40 | **40/40 (100%)** | **0.00** | **0.512** | **0.562** | **14** |
| **SCN10A (Nav1.8)** *(4-domain pore + turret ring, 581 aa)* | **Minibinder** | 40 | **0/40 (0%)** | **0.35** | **0.000** | **0.000** | **0** |
| **OR2H2** *(Olfactory receptor, 7-TM)* | **VHH / MB** | 40 / 40 | **65% / 10%** | 0.02 / 0.19 | **0.403 / 0.164** | 0.514 / 0.194 | **2 / 0** |
| **OR51E2** *(Olfactory receptor, 7-TM)* | **VHH / MB** | 40 / 40 | **45% / 17.5%** | 0.00 / 0.18 | **0.284 / 0.317** | 0.358 / 0.735 | **0 / 1** |
| **SDC1** *(Disordered 1-TM mucin ECD)* | **VHH / MB** | 40 / 39 | 100% / 100% | 0.00 / 0.00 | **0.160 / 0.115** | 0.186 / 0.123 | **0 / 0** |
| **ARMH4** *(Disordered 1-TM stalk ECD)* | **VHH / MB** | 40 / 40 | 100% / 100% | 0.00 / 0.00 | **0.123 / 0.206** | 0.141 / 0.270 | **0 / 0** |

This directly validates two core v2.3/v3.0 predictions: (1) **24-TM pseudo-tetrameric sodium channels (`Nav1.7`, `Nav1.8`) are completely inaccessible to membrane-valid α-helical minibinders (0/80)** while their protruding extracellular pore turrets are **100% accessible to VHHs (80/80, 21 hits ≥ 0.40 iPTM)**; and (2) **`Disordered_ECD` 1-TM targets (`SDC1`, `ARMH4`) collapse to 0/159 hits across both modalities**.

### 1.4 Cross-Engine `RFantibody` Benchmark (10 Targets × 2 Epitopes = 20 Runs, 480 RF2-Ab VHH Complexes)

| Class (`RFantibody`: RFdiffusion-Ab + MPNN + RF2-Ab) | Runs | Membrane-Valid EC Dock | Lipid-Slab Clash | Mean `top5_iPAE` (HIGH) | Targets w/ `iPAE < 10` Hit |
|---|---:|---:|---:|---:|---:|
| **1-TM Soluble ECDs** (`CD274`, `CA14`, `KITLG`, `CA12`, `IL2RA`) | 10 (280 designs) | **82.7%** (90.3% HIGH) | **0.000** | **13.75** | **5 / 5 (100%)** |
| **Intact Multi-TM** (`OXTR`, `SLC10A1`, `AGTR1`, `OPRK1`, `TRPM2`) | 10 (200 designs) | **9.5%** (11.0% HIGH) | **0.412** | **24.09** | **0 / 5 (0%)** |

Key cross-engine takeaways (reported transparently):
1. **Engine-independent 1-TM vs. multi-TM difficulty gap:** Both BoltzGen and RFantibody confirm that 1-TM soluble ECDs yield far higher de novo VHH hit rates (`5/5` targets with `iPAE < 10`, e.g., `CA12` `min_iPAE = 4.16`, `KITLG` `4.87`, `IL2RA` `4.97`, `CA14` `6.65`, `CD274` `7.00`) than compact intact multi-TM targets (`0/5` at 20 designs).
2. **Membrane-exclusion conditioning is essential for multi-TM VHH design:** Because hotspot-only RFantibody lacks an explicit `not_binding` TM repulsion term, **41.2%** of its multi-TM backbones drifted into the hydrophobic lipid slab (vs. **6.9%** in BoltzGen VHH with `not_binding` TM conditioning). Even so, the top two multi-TM targets in RFantibody (`SLC10A1` 30% valid / 18.85 iPAE; `OXTR` 20% valid / 19.53 iPAE) match the top two in BoltzGen (`OXTR 0.459`, `SLC10A1 0.421`), giving consistent cross-engine rank direction ($\rho = -0.333$, higher BoltzGen iPTM → lower RF2 iPAE across $n = 10$).
3. **Broad multi-epitope tractability on 1-TM ECDs:** On strong HIGH-vs-LOW contrast 1-TM targets (`CA12`: `top5_iPAE = 6.80 vs 12.05`, 5 vs 1 hits; `CD274`: `85% vs 15%` docked, `top5_iPAE = 13.48 vs 20.83`, 1 vs 0 hits), predicted HIGH epitopes cleanly won; on multi-epitope 1-TM ECDs where even the secondary site remained a viable Moderate epitope (`CA14`, `IL2RA`, `KITLG`), *both* sites produced `iPAE < 10` VHH hits (and unconstrained RF2-Ab refolding frequently shifted designs to adjacent high-affinity patches), corroborating our Broad Epitope Atlas finding that well-folded 1-TM ECDs genuinely offer multiple viable epitopes.

---

## 2. Full-Surfaceome Epitope Census & Landmark Audit (v3.0)

### 2.1 Epitope Difficulty Census Across 57,320 Non-Overlapping EC Epitopes (4,075 Proteins)

| Difficulty Tier | VHH Epitopes (`n = 57,320`) | Minibinder Epitopes (`n = 57,320`) | Expected Sampling Budget (In Silico) |
|---|---:|---:|---|
| **Easy** (`pred_iptm ≥ 0.45`) | 29 (0.1%) | **4,581 (8.0%)** | Small (~20–100 designs) |
| **Moderate** (`0.35–0.45`) | **43,268 (75.5%)** | **34,732 (60.6%)** | Standard (~100–500 designs) |
| **Hard** (`0.25–0.35`) | **8,603 (15.0%)** | **5,837 (10.2%)** | High-sampling (~500–5,000+ designs) |
| **Blocked / Low-Yield** (`< 0.25` or occluded) | **5,420 (9.5%)** | **12,170 (21.2%)** | Sterically blocked or unviable |

### 2.2 Protein-Level Broad Epitope Breadth & Difficulty (Selected Landmarks)

| Gene | TM Class | Total Eps (`HomBur`) | VHH Eps (`E/M/H`) | MB Eps (`E/M/H`) | Union Viable | `L_vhh_abs` | `L_mb_abs` | `p(VHH>MB)` | Best Difficulty | Recommended Modality |
|---|---|---:|---|---|---:|---:|---:|---:|---|---|
| **EGFR** | 1-TM | 26 (0) | 0 / 25 / 1 | 0 / 19 / 7 | **26** | 55.7 | 55.8 | 0.203 | Moderate | `Dual-Tractable` |
| **ERBB2** | 1-TM | 31 (0) | 0 / 31 / 0 | 0 / 26 / 5 | **31** | 51.9 | 51.1 | 0.299 | Moderate | `Dual-Tractable` |
| **TFRC** | 1-TM | 29 (4) | 0 / 25 / 0 | 0 / 24 / 1 | **25** | 53.3 | 51.6 | 0.166 | Moderate | `Dual-Tractable` |
| **CD274** | 1-TM | 10 (2) | 0 / 4 / 4 | 2 / 5 / 1 | **8** | 48.1 | 53.0 | 0.329 | Moderate | `Dual-Tractable` |
| **CD38** | 1-TM | 12 (0) | 0 / 11 / 1 | 0 / 10 / 2 | **12** | 48.1 | 47.8 | 0.537 | Moderate | `VHH-Preferred` |
| **P2RX3** | multi-TM | 17 (0) | 0 / 16 / 0 | 5 / 10 / 0 | **16** | 51.0 | 68.0 | 0.059 | Easy | `Dual-Tractable` |
| **ASIC1** | multi-TM | 20 (8) | 0 / 11 / 0 | 0 / 9 / 1 | **11** | 49.1 | 42.9 | 0.556 | Moderate | `VHH-Preferred` |
| **SCN9A (Nav1.7)** | multi-TM | 26 (0) | 0 / 18 / 4 | 0 / 0 / 0 | **22** | 47.5 | 5.9 | 0.869 | Moderate | `VHH-Preferred` |
| **SCN10A (Nav1.8)** | multi-TM | 22 (0) | 0 / 12 / 5 | 0 / 0 / 0 | **17** | 46.7 | 6.8 | 0.861 | Moderate | `VHH-Preferred` |
| **CNNM1** | multi-TM | 7 (0) | 0 / 0 / 6 | 0 / 6 / 0 | **6** | 38.0 | 55.3 | 0.386 | Moderate | `Minibinder-Preferred` |
| **OXTR** | multi-TM | 5 (0) | 0 / 0 / 3 | 0 / 0 / 0 | **3** | 39.0 | 17.4 | 0.851 | Hard | `VHH-Preferred` |
| **CXCR4** | multi-TM | 5 (0) | 0 / 0 / 3 | 0 / 0 / 0 | **3** | 39.3 | 9.5 | 0.854 | Hard | `VHH-Preferred` |
| **KCNN2** | multi-TM | 5 (2) | 0 / 0 / 1 | 0 / 0 / 0 | **1** | 37.2 | 10.6 | 0.760 | Hard | `VHH-Preferred` |
| **KCNA3** | multi-TM | 5 (3) | 0 / 0 / 1 | 0 / 0 / 0 | **1** | 34.7 | 10.0 | 0.740 | Hard | `VHH-Preferred` |
| **TRPV1 / TRPV3** | multi-TM | 4 / 3 (2 / 1) | 0 / 0 / 1 | 0 / 0 / 0 | **1** | 30.5 / 30.1 | 4.8 / 9.5 | 0.85 / 0.75 | Hard | `Challenging` |
| **SDC1 / ARMH4 / SPN** | 1-TM | 1 / 1 / 0 | 0 / 0 / 0 | 0 / 0 / 0 | **0** | — | — | — | Disordered | `Disordered_ECD` |

---

## 3. Session Modal Spend Accounting

| Compute Phase | Approx. Modal Spend |
|---|---:|
| L1 fast universal tracks (`biophysics_v1`, `pesto_v4_1`, `discotope3_v1`, `sabdab_contacts_v1`) | ~\$5.50 |
| Paired 48-target BoltzGen v0.2.0 benchmark (96 runs × 40 designs = 3,840 complexes + canary) | ~\$91.50 |
| Full-surfaceome expansion (2,947 non-L1 tracks + 259 SAbDab PDBs + v2.2 & v3.0 epitope atlas) | ~\$13.00 |
| v3.0 BoltzGen stress test (12 completed L40S runs: Nav1.7/1.8, ORs, SDC1/ARMH4 + canceled A100 tetramer attempts) | ~\$52.00 |
| v3.0 Cross-engine `RFantibody` benchmark (20 completed runs across 10 targets × 2 epitopes, 480 RF2-Ab complexes) | ~\$15.00 |
| **Session Total Spent** | **~\$177 / \$200** |
| **Remaining Budget Buffer** | **~\$23** |
