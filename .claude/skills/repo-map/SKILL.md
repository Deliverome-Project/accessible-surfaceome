---
name: repo-map
description: >-
  Deliverome cross-repository ownership map (`deliverome-internal` vs `deliverome-analysis`
  and sibling repos), placement rules for new code/infra/assets, and canonical conventions
  for shared hooks/scripts/assets. Use before creating new scripts, AWS/Cloudflare/Docker
  infrastructure, shared tooling, or cross-repo workflows.
---

# Deliverome Repository Map & Placement Guide

Use this map whenever you are deciding **which repository** owns a file, script, workflow,
infrastructure resource, or asset — and before copying anything across repositories.

## Canonical Ownership Matrix

| Category | Canonical Repo & Path | Do NOT Put Here |
|---|---|---|
| **IAM policies, user/instrument onboarding, infra decisions** | `deliverome-internal/aws/iam/` (`policies/`, `onboard-*.sh`, `offboard-*.sh`, `DECISIONS.md`) | `deliverome-analysis` |
| **AWS Terraform modules** (Secrets Manager, ECR, DIA-NN OIDC, Spectronaut AMI, launch templates, cost alerts, download cap, R2 backup, S3 access logs) | `deliverome-internal/aws/terraform/<module>/` | `deliverome-analysis` |
| **AWS Lambdas & scheduled ops** (idle-stop, raw archive, filetype watch, ELN staleness, SCP tamper alert, security digest, archive rules) | `deliverome-internal/aws/<service>/` (`idle_stop/`, `security_digest/`, `raw_archive/`, etc.) | `deliverome-analysis` |
| **Cloudflare Workers** (`notion_experiment_allocator`, `slack-paper-unfurler`) | `deliverome-internal/cloudflare/` | `deliverome-analysis` |
| **DIA-NN container runtime** (`Dockerfile`, `main.nf`, `nextflow.config`, `cli/benchmark_runner.py`, `image_pin.yaml`) | `deliverome-internal/workflows/diann_nf/` | `deliverome-analysis/scripts/proteomics/diann_run/` |
| **DIA-NN scientist submission CLI, presets, sizing/cost model, run YAMLs** | `deliverome-analysis/scripts/proteomics/diann_run/` & `runs/diann/` | `deliverome-internal/workflows/diann_nf/` |
| **Workstation alphaDIA QC & frozen Py3.12 env** | `deliverome-internal/workflows/alphadia_qc/` & `envs/alphadia/` | `deliverome-analysis` |
| **Workstation raw-data uploaders & Notion ELN backup** | `deliverome-internal/tools/` (`deliverome_raw/`, `astral_raw_upload/`, `notion_eln/`, `stagehand-qa/`) | `deliverome-analysis` |
| **Company website, canonical brand SVGs/fonts, lab inventory Apps Script** | `deliverome-internal/site/`, `docs/design/`, `scripts/design/`, `inventory/` | `deliverome-analysis` |
| **Experiment analyses & figures (Notion-backed)** | `deliverome-analysis/analysis/sprintN/sNeM-slug/` | `deliverome-internal` |
| **Exploratory scientist work (no Notion ID)** | `deliverome-analysis/scratch/<scientist>/` | `deliverome-internal` |
| **Shared scientific Python library** (`s3`, `qcdb`, `flow`, `proteomics`, `cloning`) | `deliverome-analysis/src/deliverome_analysis/` | `deliverome-internal` |
| **Research Modal GPU/compute apps** (folding, chromatography, XIC) | `deliverome-analysis/scripts/modal/` | `deliverome-internal` |
| **Scientist-facing docs** (onboarding, S3 access, EC2 compute, flow, glossary) | `deliverome-analysis/docs/` | `deliverome-internal` |
| **Org-wide reusable GitHub Actions, pre-push trust-store hook, `standards.toml`, & managed `ensure-uv.sh`** | `Deliverome-Project/.github` (`security.yml@v1`, `dependency-guard.yml@v1`, `python-release-check.yml@v1`, `pr-title`, `managed/claude/ensure-uv.sh`) | Copy-pasted / hand-edited per repo |
| **Public surfaceome atlas, Worker API & Next.js viewer** | `Deliverome-Project/accessible-surfaceome` | `deliverome-internal` or `deliverome-analysis` |
| **Exported public L1 ORF library package** (Apache/MIT-compatible deps only — no GPL) | `Deliverome-Project/deliverome-surfaceome-library-v1` | `deliverome-internal` |
| **Cytometry & LIMPA standalone packages** | `Deliverome-Project/agentflow`, `Deliverome-Project/limpa-rs` | Inline forks in `deliverome-analysis` |

## Hard Placement & Modularity Rules

1. **Single source of truth across repos.** Never copy a module, workflow, IAM policy, or
   preset between `deliverome-internal` and `deliverome-analysis`. If both repos depend on a
   shared contract (like DIA-NN EC2 allowlists/mounts), enforce it with a cross-repo parity
   test (`deliverome-internal/scripts/check_diann_contract_parity.py`) rather than twin copies.
2. **Promote org-wide CI checks & managed hooks to `Deliverome-Project/.github`.** Do not
   duplicate security, release-age, or PR-lint workflows in individual repos.
3. **Strict file-size and function-length limits** (`tests/test_file_size_ratchet.py`):
   all three repos (`deliverome-internal`, `deliverome-analysis`, `accessible-surfaceome`)
   now have **0 legacy baseline exceptions** — every source file must stay `<= 600` lines
   and every core Python function `<= 150` lines. Split new features into focused submodules
   from the start.

## Shared Tooling & Intentional Boundaries

1. **`check-local-paths.py`:** Kept byte-for-byte identical between
   `deliverome-internal/scripts/check-local-paths.py` and
   `deliverome-analysis/scripts/checks/check-local-paths.py` (both scan code + prose/Markdown
   and auto-exempt their own path). Edit both together if rules change.
2. **`.claude/hooks/ensure-uv.sh`:** Canonically managed by
   `Deliverome-Project/.github/managed/claude/ensure-uv.sh` via `standards.toml` +
   `scripts/standards.py fanout`. Do not hand-edit copies in downstream repos.
3. **Git hooks (`.githooks/` vs `pre-commit install`):**
   - `deliverome-internal` and `accessible-surfaceome` use `core.hooksPath .githooks`
     (via `scripts/setup-git-hooks.sh`) because both also use Git LFS hooks (and
     `deliverome-internal` runs worktree `.env`/dep bootstrap in `post-checkout`). Both
     `.githooks/pre-commit` and `.githooks/pre-push` delegate to `pre-commit` so
     `trust-store-check` runs on every `git push`.
   - `deliverome-analysis` does not use Git LFS and installs hooks directly via
     `scripts/setup/setup-git-hooks.sh` (`pre-commit install` for both `pre-commit` and
     `pre-push`).
4. **Brand SVGs & fonts:** `deliverome-internal/site/public/assets/` and `docs/design/` are
   canonical (both `_deprecated_pre_scaled/` and `_deprecated_pre_outlines/` have been
   retired). Existing self-contained figure decks under `deliverome-analysis/scratch/`
   (e.g., `sab-2026-11/brand/`, `grant-figures/*/assets/`) intentionally retain their
   manifested SVGs for figure reproducibility — do not copy new SVGs into
   `deliverome-analysis` without a provenance `MANIFEST.md`.
5. **Distinct S3 modules (do NOT merge):** `deliverome-analysis/src/deliverome_analysis/core/s3.py`
   (scientist analysis reader/writer with `.env` & guardrails) and
   `deliverome-internal/tools/deliverome_raw/s3.py` (workstation raw-file uploader) serve
   different runtimes and dependency sets — keep their boundaries clear.
