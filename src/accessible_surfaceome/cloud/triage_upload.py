"""Upload triage agent runs to the Cloudflare D1 ``surfaceome_agents`` database.

Provides :class:`D1RunSink` — a streaming sink wired into the triage
runner's hot path. The sink is created before the worker pool starts,
interns the prompt + benchmark snapshots once, then each worker calls
:meth:`D1RunSink.insert` after a successful per-cell completion. Dedup
is by (run_id, model, variant, gene_symbol, replicate, prompt_sha):
existing rows are skipped, so re-runs of the same sweep are safe.

The batch ``upload_subbench_runs`` helper that used to live here was
removed when the 17-row sub-bench cohort was retired (2026-05-16);
genome-scale and mainbench sweeps now go straight through ``D1RunSink``
without ever materializing a per-cell JSON tree on disk.
"""

from __future__ import annotations

import logging
import threading
from pathlib import Path
from typing import Any

from accessible_surfaceome.cloud._triage_upload_sql import (
    _BENCH_TRUTH_COLUMNS as _BENCH_TRUTH_COLUMNS,
    _PUBLIC_TRIAGE_COLUMNS as _PUBLIC_TRIAGE_COLUMNS,
    PromptInfo as PromptInfo,
    _bench_version as _bench_version,
    _existing_keys as _existing_keys,
    _insert_run as _insert_run,
    _insert_run_public as _insert_run_public,
    _insert_search_log_rows as _insert_search_log_rows,
    _intern_benchmark as _intern_benchmark,
    _intern_prompt as _intern_prompt,
    _intern_resolver_context as _intern_resolver_context,
    _load_benchmark_rows as _load_benchmark_rows,
    _load_gene_identifier_map as _load_gene_identifier_map,
    _maybe_float as _maybe_float,
    _maybe_int as _maybe_int,
    _sha256 as _sha256,
)
from accessible_surfaceome.paths import REPO_ROOT
from accessible_surfaceome.tools._shared.models import (
    TRIAGE_SCHEMA_VERSION,
    _REASONS_BY_VERDICT,
)

from .d1_client import D1Client

logger = logging.getLogger(__name__)


def _is_record_schema_valid(record: dict[str, Any]) -> bool:
    """Return True iff the ``(predicted_verdict, predicted_reason)``
    pair in ``record`` is consistent with the Pydantic
    ``TriageRecord._check_reason_matches_verdict`` validator.

    NULL verdicts (errored cells) are allowed through — those are
    legitimate failure rows the runner writes deliberately to record
    "we tried this gene and got nothing." A non-NULL verdict that's
    not in {yes, contextual, no} OR a verdict-reason mismatch is the
    failure mode we're guarding against.
    """
    v = record.get("predicted_verdict")
    if v is None:
        return True  # null verdict = errored cell; legitimate
    if v not in _REASONS_BY_VERDICT:
        return False  # verdict not in the closed enum
    r = record.get("predicted_reason")
    if r is None:
        return False  # verdict set but reason isn't — shouldn't happen
    return r in _REASONS_BY_VERDICT[v]


PROMPTS_DIR = (
    REPO_ROOT
    / "src"
    / "accessible_surfaceome"
    / "agents"
    / "surface_triage"
    / "prompts"
)

# Maps the runner's variant slug → prompt filename. Keep in sync with
# scripts/triage_runner.py:VARIANTS. Missing-variant entries
# cause D1RunSink to silently skip cells under that variant — the
# 2026-05-11 slim sweep was lost to D1 because this map was stale; the
# log shows "D1RunSink: unknown variant 'slim'; skipping" repeated 147x.
VARIANT_TO_PROMPT = {
    "naive": "system_naive.md",
    "ncbi": "system.md",
    "web_naive": "system_web_naive.md",
    "web_ncbi": "system_web.md",
    # Variants that share a prompt with another variant but vary the
    # tool-call envelope (max_tokens, max_uses). Same prompt content,
    # so they share the prompt_sha row in prompt_version.
    "web_ncbi_reduced": "system_web.md",
    "pubmed_ncbi": "system_pubmed.md",
    # Same prompt as ncbi at output_config.effort="low" (see
    # scripts/triage_runner.py VARIANTS).
    "ncbi_effort_low": "system.md",
}


class D1RunSink:
    """Streaming sink that writes triage runs to D1 as they complete.

    Designed for the runner's hot path: one ``D1RunSink`` is created
    before the worker pool starts, prompt + benchmark snapshots are
    interned once, and each worker calls :meth:`insert` after a
    successful per-cell completion. Thread-safe — ``D1Client.query``
    uses httpx, and the only shared mutable state is the existing-keys
    set protected by an internal lock.

    The on-disk JSON record under
    ``data/eval/triage_<sub?>bench_v1/<model>/<variant>/<gene>_run<N>.json``
    remains the canonical source of truth — the sink is a *real-time
    mirror*, not a replacement. If a D1 insert fails (network blip, rate
    limit), the error is logged and the JSON write still landed; the
    batch uploader can fill in the gap later.
    """

    def __init__(
        self,
        *,
        run_id: str,
        bench_tsv: Path,
        prompt_filenames_by_variant: dict[str, str] | None = None,
        prompts_dir: Path | None = None,
        publish_public: bool = False,
    ):
        self.run_id = run_id
        # When True, each successful private insert is ALSO written to the
        # public mirror (triage_run_public) live, whitelisted — for sweeps
        # that want results in public as they land (e.g. the genome rerun)
        # without a separate sync step. Private D1 stays the full-fidelity
        # source of truth; only _PUBLIC_TRIAGE_COLUMNS cross over.
        self.publish_public = publish_public
        self._pub_client: D1Client | None = None
        self._lock = threading.Lock()
        bench_rows = _load_benchmark_rows(bench_tsv)
        self.bench_version = _bench_version(bench_tsv)
        self._bench_by_gene = {r["gene_symbol"]: r for r in bench_rows}
        variant_to_filename = prompt_filenames_by_variant or VARIANT_TO_PROMPT
        # Pre-load every prompt we might see — cheap (4 files, ~20KB each).
        prompts_dir = prompts_dir or PROMPTS_DIR
        self._prompts_by_variant: dict[str, PromptInfo] = {}
        for variant, fname in variant_to_filename.items():
            path = prompts_dir / fname
            if not path.exists():
                continue
            text = path.read_text()
            self._prompts_by_variant[variant] = PromptInfo(
                sha=_sha256(text),
                filename=fname,
                text=text,
                n_lines=len(text.splitlines()),
                schema_version=TRIAGE_SCHEMA_VERSION,
            )

        self._client = D1Client()
        if self.publish_public:
            # Read-only-by-convention helper points at the public mirror UUID;
            # we use it to write the whitelisted public row live.
            self._pub_client = D1Client.public()
        # Resolver stable-ID cache (uniprot/hgnc_id/ensembl_gene) loaded once,
        # so insert() persists the SAME identifiers the HGNC-ID resolver
        # produces — not the bench-pinned uniprot, and with hgnc_id +
        # ensembl_gene that the runner previously discarded.
        self._ids_by_symbol = _load_gene_identifier_map(self._client)
        # Intern prompts + benchmark snapshot once.
        for prompt in self._prompts_by_variant.values():
            _intern_prompt(self._client, prompt)
        # Only intern into benchmark_version for a LABELED curated benchmark
        # (rows carry ground_truth_verdict). An unlabeled genome-wide
        # gene-list (~19k rows, no truth columns) should NOT be written to
        # benchmark_version.
        is_labeled = any(
            (r.get("ground_truth_verdict") or "").strip() for r in bench_rows
        )
        if is_labeled:
            _intern_benchmark(self._client, self.bench_version, bench_rows)
        else:
            logger.info(
                "D1RunSink: input is an unlabeled gene-list (%d rows, no "
                "ground_truth_verdict) — skipping benchmark_version intern.",
                len(bench_rows),
            )
        # Reload the (run_id, …) key set so re-runs of the same sweep
        # don't double-insert.
        self._existing = _existing_keys(self._client, self.run_id)

        logger.info(
            "D1RunSink ready: run_id=%s bench_version=%s prompts=%d bench_rows=%d existing=%d",
            self.run_id,
            self.bench_version,
            len(self._prompts_by_variant),
            len(bench_rows),
            len(self._existing),
        )

    def insert(self, record: dict[str, Any]) -> bool:
        """Insert one per-cell record. Returns True on success / dedup-skip,
        False if the record was unprocessable. Never raises on D1
        failures — logs and returns False so the runner can keep going.
        """
        variant = record.get("variant")
        if variant not in self._prompts_by_variant:
            logger.warning("D1RunSink: unknown variant %r; skipping", variant)
            return False
        # Belt-and-suspenders: refuse to persist a record whose
        # (verdict, reason) pair violates the Pydantic
        # TriageRecord._check_reason_matches_verdict validator.
        if not _is_record_schema_valid(record):
            logger.warning(
                "D1RunSink: refusing schema-invalid record for %s/%s/%s "
                "(verdict=%r, reason=%r); writing NULL fields would lose "
                "the row entirely, so skipping the INSERT — fix the runner.",
                record.get("gene_symbol"),
                record.get("model"),
                variant,
                record.get("predicted_verdict"),
                record.get("predicted_reason"),
            )
            return False
        prompt = self._prompts_by_variant[variant]
        gene = record["gene_symbol"]
        bench_row = self._bench_by_gene.get(gene)
        # Stable IDs from the resolver cache (preferred). Fall back to the
        # bench-pinned uniprot only for genes absent from gene_identifier.
        res_uniprot, res_hgnc, res_ensembl = self._ids_by_symbol.get(
            gene, (None, None, None)
        )
        uniprot_acc: str | None = res_uniprot or (
            bench_row.get("uniprot_acc") if bench_row else None
        )
        hgnc_id: str | None = res_hgnc
        ensembl_gene: str | None = res_ensembl
        truth_class: str = (
            bench_row.get("class", "")
            if bench_row
            else record.get("truth_class", "") or ""
        )
        key = (
            gene,
            record["model"],
            variant,
            int(record.get("replicate", 0)),
            prompt.sha,
        )
        with self._lock:
            if key in self._existing:
                return True
            self._existing.add(key)
        try:
            _insert_run(
                self._client,
                run_id=self.run_id,
                record=record,
                prompt_sha=prompt.sha,
                bench_version=self.bench_version,
                uniprot_acc=uniprot_acc,
                hgnc_id=hgnc_id,
                ensembl_gene=ensembl_gene,
                truth_class=truth_class,
            )
        except Exception as exc:  # noqa: BLE001
            # Roll the dedup-key back so a retry can re-attempt.
            with self._lock:
                self._existing.discard(key)
            logger.warning(
                "D1RunSink: insert failed for %s/%s/%s: %s",
                gene,
                record["model"],
                variant,
                exc,
            )
            return False
        # Live public-mirror write (whitelisted). Best-effort: a public
        # failure does NOT fail the cell — private already has the
        # full-fidelity row, and sync_public_d1.py can backfill later.
        if self.publish_public and self._pub_client is not None:
            try:
                _insert_run_public(
                    self._pub_client,
                    run_id=self.run_id,
                    record=record,
                    prompt_sha=prompt.sha,
                    prompt_filename=prompt.filename,
                    bench_version=self.bench_version,
                    uniprot_acc=uniprot_acc,
                    hgnc_id=hgnc_id,
                    ensembl_gene=ensembl_gene,
                )
            except Exception as exc:  # noqa: BLE001
                logger.warning(
                    "D1RunSink: PUBLIC insert failed for %s/%s/%s: %s "
                    "(private row OK; sync_public_d1 can backfill)",
                    gene,
                    record["model"],
                    variant,
                    exc,
                )
        return True

    def already_done(
        self,
        *,
        gene_symbol: str,
        model: str,
        variant: str,
        replicate: int,
    ) -> bool:
        """Has this exact cell already been inserted under our run_id?

        Lets the runner skip the API call entirely for cells that landed
        in a prior pass — important for genome-scale sweeps where a
        crash mid-run would otherwise re-pay for thousands of cells on
        restart. Mirrors the dedup logic in ``insert`` but uses no
        network — just the cached ``_existing`` set loaded at
        construction.
        """
        prompt = self._prompts_by_variant.get(variant)
        if prompt is None:
            return False
        key = (gene_symbol, model, variant, int(replicate), prompt.sha)
        with self._lock:
            return key in self._existing

    def close(self) -> None:
        self._client.close()
        if self._pub_client is not None:
            self._pub_client.close()

    def __enter__(self) -> D1RunSink:
        return self

    def __exit__(self, *_exc: Any) -> None:
        self.close()


__all__ = ["PromptInfo", "D1RunSink"]
