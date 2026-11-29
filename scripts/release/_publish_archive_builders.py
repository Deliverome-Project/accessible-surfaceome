"""Extra-file resolution and bundle builders for publish-archive.py."""

from __future__ import annotations

import subprocess
import sys
import tarfile
import tempfile
import time
import urllib.parse
from pathlib import Path
from typing import Any

import httpx

_SCRIPT_DIR = str(Path(__file__).resolve().parent)
if _SCRIPT_DIR not in sys.path:
    sys.path.insert(0, _SCRIPT_DIR)

from _publish_archive_io import (  # noqa: E402  # ty: ignore[import-not-found]
    REPO_ROOT,
    _http_get_with_retry,
    ok,
    warn,
)
from _publish_archive_readme import (  # noqa: E402  # ty: ignore[import-not-found]
    _build_deposit_readme,
)


def _resolve_extra_file(
    entry: str | dict[str, Any],
    *,
    dry_run: bool,
) -> list[tuple[Path, bool]] | None:
    """Resolve one EXTRA_FILES entry to a list of (local_path, cleanup) pairs.

    Most entry shapes resolve to exactly one file; the list-returning
    contract is so the manuscript bundle can yield BOTH a PDF and a
    JATS XML from a single config entry without callers needing to
    know that. ``cleanup=True`` tells the upload loop to delete the
    local file after the upload succeeds (used for tempfiles + scratch
    builds); ``False`` is for in-repo files we mustn't touch.

    Five input shapes:

      - bare HTTP(S) URL: fetched to a tempfile, returned with
        cleanup=True so the caller deletes it after upload. Destination
        name is the URL's last path segment.

      - {"url": "...", "filename": "..."} dict: same fetch behaviour
        but destination name is the explicit filename. The triage
        TSVs use this form pointing at the Worker's
        `/v1/triage/export.tsv` and `/v1/benchmark/export.tsv`
        endpoints — all joins happen server-side, atomic snapshot
        per round-trip.

      - {"deep_dives_bundle": True, "filename": "...", "index_url":
        "...", "gene_url_template": "..."}: special-case resolver that
        fetches the gene index from `index_url`, then for each entry
        fetches `gene_url_template.format(symbol=...)`, then tars all
        per-gene JSONs into a single gzipped archive.

      - {"deposit_readme": True, "filename": "..."}: special-case
        resolver that generates an in-deposit README at deposit time
        documenting every file's columns + reproduction recipe.

      - {"manuscript": True, "source": "paper/manuscript.md",
        "pdf_path": "paper/build/manuscript.pdf",
        "jats_filename": "manuscript.xml", ...}: pandoc-converts
        ``source`` (a markdown / latex / docx manuscript) to JATS
        XML and yields it alongside a verbatim copy of the pre-built
        PDF at ``pdf_path``. See ``_build_manuscript_bundle`` for the
        full contract.

      - other string: treated as a path relative to REPO_ROOT. If the
        local file doesn't exist, warns and returns None.

    Raises on fetch errors so the caller can decide whether to skip.
    """
    # Bare URL
    if isinstance(entry, str) and entry.startswith(("http://", "https://")):
        return [(_download_to_tempfile(entry, filename=None, dry_run=dry_run), True)]

    # Dict forms
    if isinstance(entry, dict):
        if entry.get("deep_dives_bundle"):
            return [(_build_deep_dives_bundle(entry, dry_run=dry_run), True)]
        if entry.get("deposit_readme"):
            return [(_build_deposit_readme(entry, dry_run=dry_run), True)]
        if entry.get("manuscript"):
            return _build_manuscript_bundle(entry, dry_run=dry_run)
        url = entry.get("url")
        filename = entry.get("filename")
        if not url:
            raise ValueError("dict entry missing 'url'")
        return [(_download_to_tempfile(url, filename=filename, dry_run=dry_run), True)]

    # Local path
    if isinstance(entry, str):
        path = REPO_ROOT / entry
        if not path.exists():
            warn(f"  - missing local file (will skip): {entry}")
            return None
        return [(path, False)]

    raise ValueError(f"unsupported entry type: {type(entry).__name__}")


def _build_deep_dives_bundle(
    entry: dict[str, Any],
    *,
    dry_run: bool,
) -> Path:
    """Fetch the gene index, fetch each per-gene record, tar.gz them all.

    Each tar member is named ``<SYMBOL>.json`` so ``tar -tf`` doubles as
    the index. The gzipped tarball is written under the same temp dir
    `_download_to_tempfile` uses so cleanup is symmetric.
    """
    filename = entry["filename"]
    index_url = entry["index_url"]
    gene_url_template = entry["gene_url_template"]

    tmp_root = REPO_ROOT / "_extra-download"

    if dry_run:
        ok(
            f"[dry-run] would fetch {index_url}, then per-gene "
            f"records via {gene_url_template}, then tar.gz → {filename}"
        )
        return tmp_root / filename

    tmp_root.mkdir(exist_ok=True)

    # 1. Fetch the index.
    idx_resp = _http_get_with_retry(index_url, timeout=60)
    idx = idx_resp.json()
    genes = idx.get("genes") if isinstance(idx, dict) else idx
    if not isinstance(genes, list):
        raise ValueError(
            f"deep-dives index at {index_url} did not return a list "
            f"of genes (got {type(genes).__name__})"
        )
    symbols = [
        g["gene_symbol"] for g in genes if isinstance(g, dict) and g.get("gene_symbol")
    ]
    if not symbols:
        raise ValueError(f"deep-dives index at {index_url} is empty")

    ok(f"deep-dives bundle: index has {len(symbols)} gene(s)")

    # 2. Fetch each per-gene record into a staging dir, then tar it.
    out_path = tmp_root / filename
    with tempfile.TemporaryDirectory(prefix="deep_dives_", dir=tmp_root) as stage_dir:
        stage = Path(stage_dir)
        for i, sym in enumerate(symbols, 1):
            gene_url = gene_url_template.format(symbol=sym)
            r = _http_get_with_retry(gene_url, timeout=120)
            (stage / f"{sym}.json").write_bytes(r.content)
            if i % 100 == 0 or i == len(symbols):
                ok(f"  fetched {i}/{len(symbols)} deep-dive records")
            # Throttle to stay under the Worker's 600-req/60s per-IP limit. A
            # cache-warm sweep is served at the edge (cache HITs don't invoke
            # the Worker or count), but a post-cache-purge sweep is all misses
            # and otherwise trips a 429 mid-build. ~0.12s → <9 req/s.
            time.sleep(0.12)

        # 3. tar.gz the staging dir contents (flat layout — no parent dir).
        with tarfile.open(out_path, "w:gz") as tar:
            for json_path in sorted(stage.glob("*.json")):
                tar.add(json_path, arcname=json_path.name)

    size_mb = out_path.stat().st_size / 1024 / 1024
    ok(f"built {out_path.name} ({size_mb:.1f} MB, {len(symbols)} records)")
    return out_path


def _build_manuscript_bundle(
    entry: dict[str, Any],
    *,
    dry_run: bool,
) -> list[tuple[Path, bool]]:
    """Produce a (PDF, JATS XML) pair for the deposit from a manuscript
    source.

    Two outputs land in the deposit:

      * **PDF**: verbatim copy of ``entry["pdf_path"]`` (relative to
        ``REPO_ROOT``). The script never re-renders the PDF — whatever
        you've built upstream (LaTeX in Overleaf, Word export, Pandoc
        + a LaTeX engine, Typst, etc.) is what reviewers will cite, so
        the deposit should match it byte-for-byte. Cleanup=False on this
        entry — the file lives in your repo, we don't touch it.

      * **JATS XML**: converted from ``entry["source"]`` (any
        pandoc-readable manuscript: ``.md`` / ``.tex`` / ``.docx``).
        Written under ``_extra-download/`` and uploaded with
        cleanup=True so it doesn't litter the working tree. For a
        ``.docx`` the figure files the XML references are written and
        uploaded beside it.

    Pandoc invocation is:

        pandoc <source> --standalone --to jats -o <jats_filename>
               <...entry["extra_pandoc_args"]>

    ``--standalone`` is required for pandoc's JATS writer (without it
    pandoc emits a fragment, not a full ``<article>``). The caller can
    add ``--citeproc --bibliography=refs.bib --csl=…`` etc. via
    ``extra_pandoc_args`` for citation processing.

    Why we don't auto-render the PDF too: a real paper needs a LaTeX
    engine + class files + bibliography styles + (often) journal-
    specific templates. Pandoc CAN produce PDFs, but the output rarely
    matches what reviewers actually see. We make the JATS conversion
    fully automatic (it's plain XML, no engine needed) and require the
    PDF to be supplied as-is.

    A ``.docx`` source goes through ``paper/jats_build.build_jats`` —
    the same step ``paper/build.py`` runs — which yields structured JATS
    (title, authors and abstract in the front matter, a ``<fig>`` per
    figure, a ``<ref-list>``, typed ``<xref>``s). Its figure files are
    yielded too, for upload beside the XML. That output validated
    against the JATS 1.2 archiving DTD when the step was written; check
    a new manuscript with ``xmllint --dtdvalid …`` before depositing.

    Any other source (``.md`` / ``.tex``) gets pandoc's own
    ``--standalone`` JATS, which is well-formed but carries little
    structure and is not guaranteed to pass the DTD.

    Pre-conditions checked:
      - ``pandoc`` is installed and on ``PATH``. We shell out to it as
        a binary — no Python ``pandoc-python`` dep (that wrapper is
        thinly maintained and not worth the supply-chain).
      - ``source`` exists at the declared path.
      - ``pdf_path`` exists (when set).
    """
    source = REPO_ROOT / entry["source"]
    jats_filename = entry.get("jats_filename") or (source.stem + ".xml")
    pdf_path_str = entry.get("pdf_path")
    extra_args = list(entry.get("extra_pandoc_args") or [])

    outputs: list[tuple[Path, bool]] = []

    # PDF: verbatim copy of the user's pre-built file. Cleanup=False,
    # since the file lives in the repo.
    if pdf_path_str:
        pdf_path = REPO_ROOT / pdf_path_str
        if not pdf_path.is_file():
            raise FileNotFoundError(
                f"manuscript bundle: pdf_path={pdf_path_str} not found "
                f"(resolved to {pdf_path})"
            )
        outputs.append((pdf_path, False))
        ok(f"manuscript PDF: {pdf_path.relative_to(REPO_ROOT)} (verbatim)")

    # JATS XML: pandoc convert. Skipped if the entry opts out by
    # setting jats_filename to None / empty / False explicitly.
    if jats_filename:
        if not source.is_file():
            raise FileNotFoundError(
                f"manuscript bundle: source={entry['source']} not found "
                f"(resolved to {source})"
            )
        tmp_root = REPO_ROOT / "_extra-download"
        out_path = tmp_root / jats_filename

        if dry_run:
            ok(
                f"[dry-run] would pandoc-convert {source.relative_to(REPO_ROOT)} "
                f"→ {jats_filename} (JATS, with args: {extra_args})"
            )
            outputs.append((out_path, True))
        else:
            # Refuse cleanly if pandoc isn't on PATH — better than the
            # bare FileNotFoundError on subprocess invocation, since
            # the failure mode tells the operator exactly what to fix.
            from shutil import which

            pandoc_bin = which("pandoc")
            if pandoc_bin is None:
                # The paper build's own pandoc (bundled in the
                # pypandoc-binary wheel) is as good as a system one, and
                # is what built the PDF: `uv run --extra paper …`.
                try:
                    import pypandoc  # ty: ignore[import-not-found]

                    pandoc_bin = pypandoc.get_pandoc_path()
                except ImportError, OSError:
                    pandoc_bin = None
            if pandoc_bin is None:
                raise RuntimeError(
                    "manuscript bundle needs `pandoc` but none was found. "
                    "Run with the paper extras (`uv run --extra paper …`), "
                    "install it with `brew install pandoc` (macOS) or "
                    "`apt install pandoc` (Linux), or remove the "
                    "manuscript entry from EXTRA_FILES."
                )
            tmp_root.mkdir(exist_ok=True)
            if source.suffix.lower() == ".docx":
                # The same step paper/build.py runs, so the deposited XML
                # is the structured one (front matter, <fig>, <ref-list>,
                # <xref>) and not pandoc's raw conversion. A deposit has a
                # flat file namespace, so the figures sit beside the XML
                # and the XML names them without a directory.
                sys.path.insert(0, str(REPO_ROOT / "paper"))
                from jats_build import build_jats  # ty: ignore[import-not-found]

                report, figure_files = build_jats(
                    source,
                    out_path,
                    pandoc=pandoc_bin,
                    figures_out=tmp_root,
                    href_prefix="",
                    extra_args=extra_args,
                )
                print(report.summary())
                for path in figure_files:
                    outputs.append((path, True))
                ok(f"{len(figure_files)} figure file(s) referenced by {out_path.name}")
            else:
                # Markdown / LaTeX sources are not shaped by the .docx
                # filters; they get pandoc's own JATS.
                cmd = [
                    pandoc_bin,
                    str(source),
                    "--standalone",
                    "--to",
                    "jats",
                    "-o",
                    str(out_path),
                    *extra_args,
                ]
                try:
                    subprocess.run(cmd, check=True, cwd=REPO_ROOT)
                except subprocess.CalledProcessError as exc:
                    raise RuntimeError(
                        f"pandoc JATS conversion failed (exit {exc.returncode}). "
                        f"Command: {' '.join(cmd)}"
                    ) from exc
            size_kb = out_path.stat().st_size / 1024
            ok(f"built {out_path.name} ({size_kb:.1f} KB) via pandoc")
            outputs.append((out_path, True))

    if not outputs:
        raise ValueError(
            "manuscript bundle entry produced no outputs — set "
            "`pdf_path` and/or `jats_filename`"
        )
    return outputs


def _download_to_tempfile(
    url: str,
    *,
    filename: str | None,
    dry_run: bool,
) -> Path:
    """Fetch `url` to a tempfile and return the local path.

    `filename` overrides the destination name (otherwise derived from
    the URL's last path segment). In dry-run mode, returns a fake Path
    of length 0 without making any HTTP request.
    """
    name = (
        filename
        or urllib.parse.unquote(urllib.parse.urlparse(url).path.rsplit("/", 1)[-1])
        or "download.bin"
    )
    if not name:
        raise ValueError(f"could not derive filename from URL: {url}")

    tmp_root = Path(REPO_ROOT) / "_extra-download"
    if dry_run:
        ok(f"[dry-run] would fetch {url}  → upload as {name}")
        # Return a fake path; the upload step also dry-runs.
        return tmp_root / name
    tmp_root.mkdir(exist_ok=True)
    out = tmp_root / name
    with httpx.stream("GET", url, timeout=300, follow_redirects=True) as r:
        r.raise_for_status()
        with out.open("wb") as fh:
            for chunk in r.iter_bytes(chunk_size=1 << 20):  # 1 MiB
                fh.write(chunk)
    size_mb = out.stat().st_size / 1024 / 1024
    ok(f"fetched {url} ({size_mb:.1f} MB) → {out.name}")
    return out
