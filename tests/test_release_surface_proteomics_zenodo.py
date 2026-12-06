"""Tests for scripts/release/release_surface_proteomics_zenodo.py."""

from __future__ import annotations

import hashlib
import importlib.util
import json
import tarfile
from pathlib import Path
from typing import Any

import httpx
import pytest
import yaml

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "release" / "release_surface_proteomics_zenodo.py"


def _load_module():
    spec = importlib.util.spec_from_file_location(
        "release_surface_proteomics_zenodo", SCRIPT
    )
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    import sys

    sys.modules[spec.name] = mod
    spec.loader.exec_module(mod)
    return mod


MOD = _load_module()


def _make_mini_data_dir(tmp_path: Path, workbook_bytes: bytes) -> Path:
    data_dir = tmp_path / "surface-proteomics"
    presence_dir = data_dir / "presence"
    presence_dir.mkdir(parents=True)
    wb_sha = hashlib.sha256(workbook_bytes).hexdigest()

    studies = {
        "snapshot": "2026-12-05-abundance-v11",
        "perturbed_snapshot": "2026-12-05-perturbed-v9",
        "generated_at": "2026-12-06",
        "n_shards": 4,
        "n_arms": 357,
        "n_publications": 230,
        "n_admitted_arms": 109,
        "n_admitted_publications": 88,
        "n_accessions": 18817,
        "n_accessions_admitted": 12265,
        "surface_preference": {
            "n_scored": 4100,
            "auroc_canonical_vs_low_or_not": {"vs_procan": 0.81, "vs_membrane": 0.771},
        },
        "study_list": {
            "name": MOD.WORKBOOK_NAME,
            "url": "https://drive.google.com/file/d/1ZZwZHYQo8P9dipYKZIMztVNOf2yA3utI/view",
            "sha256": wb_sha,
        },
    }
    (data_dir / "studies.json").write_text(json.dumps(studies), encoding="utf-8")
    (data_dir / "methods.json").write_text('{"arms": []}\n', encoding="utf-8")
    (data_dir / "surface_proteomics_datasets.tsv").write_text(
        "id\tname\n", encoding="utf-8"
    )
    (data_dir / "surface_proteomics_matrix.tsv").write_text(
        "uniprot_acc\tn_counted_publications\nP00533\t70\n", encoding="utf-8"
    )
    (data_dir / "surface_proteomics_methods.tsv").write_text(
        "id\tmethod\n", encoding="utf-8"
    )
    for i in range(4):
        (presence_dir / f"{i:02d}.json").write_text(
            json.dumps({f"P0000{i}": {"s": f"G{i}", "d": 1, "a": [0]}}),
            encoding="utf-8",
        )
    return data_dir


def test_creators_match_citation_cff_preferred_citation() -> None:
    cff = yaml.safe_load((ROOT / "CITATION.cff").read_text(encoding="utf-8"))
    by_family = {
        a["family-names"]: (
            a["given-names"],
            a["affiliation"],
            a["orcid"].removeprefix("https://orcid.org/"),
        )
        for a in cff["preferred-citation"]["authors"]
    }
    for creator in MOD.COMPENDIUM_CREATORS:
        po = creator["person_or_org"]
        fam = po["family_name"]
        assert fam in by_family
        given, affil, orcid = by_family[fam]
        assert po["given_name"] == given
        assert creator["affiliations"][0]["name"] == affil
        assert po["identifiers"][0] == {"scheme": "orcid", "identifier": orcid}


def test_presence_shards_tarball_is_deterministic(tmp_path: Path) -> None:
    data_dir = _make_mini_data_dir(tmp_path, b"fake-xlsx-bytes")
    t1 = MOD.build_presence_shards_tarball(
        data_dir / "presence", tmp_path / "a.tar.gz", expected_shards=4
    )
    t2 = MOD.build_presence_shards_tarball(
        data_dir / "presence", tmp_path / "b.tar.gz", expected_shards=4
    )
    assert t1.read_bytes() == t2.read_bytes()
    with tarfile.open(t1, "r:gz") as tf:
        names = tf.getnames()
        assert names == [f"presence/{i:02d}.json" for i in range(4)]
        for member in tf.getmembers():
            assert member.mtime == 0
            assert member.uid == 0
            assert member.gid == 0


def test_stage_release_verifies_workbook_sha_and_checksums(tmp_path: Path) -> None:
    wb_bytes = b"PK\x03\x04fake-workbook-payload"
    data_dir = _make_mini_data_dir(tmp_path, wb_bytes)
    wb_file = tmp_path / MOD.WORKBOOK_NAME
    wb_file.write_bytes(wb_bytes)

    work_dir = tmp_path / "out"
    staged = MOD.stage_release(
        version="1.0.0",
        data_dir=data_dir,
        work_dir=work_dir,
        workbook_path=wb_file,
        publication_date="2026-12-06",
        git_sha="deadbeef1234",
    )

    assert set(staged.files) == set(MOD.MANAGED_FILENAMES)
    verified = MOD.verify_staged_release(work_dir)
    assert verified[MOD.WORKBOOK_NAME] == hashlib.sha256(wb_bytes).hexdigest()

    readme = (work_dir / MOD.README_NAME).read_text(encoding="utf-8")
    assert "2026-12-05-abundance-v11" in readme
    assert "88 unique counted publications" in readme
    for name in MOD.MANAGED_FILENAMES:
        assert f"`{name}`" in readme

    # Tampering with any staged file fails verification.
    (work_dir / "methods.json").write_text('{"tampered": true}\n', encoding="utf-8")
    with pytest.raises(ValueError, match="SHA-256 mismatch"):
        MOD.verify_staged_release(work_dir)


def test_stage_release_refuses_stale_workbook(tmp_path: Path) -> None:
    data_dir = _make_mini_data_dir(tmp_path, b"expected-workbook-bytes")
    stale_wb = tmp_path / "stale.xlsx"
    stale_wb.write_bytes(b"different-stale-bytes")

    with pytest.raises(ValueError, match="workbook SHA-256 mismatch"):
        MOD.stage_release(
            version="1.0.0",
            data_dir=data_dir,
            work_dir=tmp_path / "out",
            workbook_path=stale_wb,
        )


def test_stage_release_uses_drive_fallback_when_s3_disabled(tmp_path: Path) -> None:
    wb_bytes = b"drive-workbook-bytes"
    data_dir = _make_mini_data_dir(tmp_path, wb_bytes)
    seen_urls: list[str] = []

    def fake_fetch(url: str) -> bytes:
        seen_urls.append(url)
        return wb_bytes

    staged = MOD.stage_release(
        version="1.0.0",
        data_dir=data_dir,
        work_dir=tmp_path / "out",
        use_s3=False,
        http_fetcher=fake_fetch,
    )
    assert len(seen_urls) == 1
    assert "1ZZwZHYQo8P9dipYKZIMztVNOf2yA3utI" in seen_urls[0]
    assert staged.sha256s[MOD.WORKBOOK_NAME] == hashlib.sha256(wb_bytes).hexdigest()


def test_build_rdm_metadata_has_cc0_funders_and_related_dois(tmp_path: Path) -> None:
    data_dir = _make_mini_data_dir(tmp_path, b"wb")
    studies = json.loads((data_dir / "studies.json").read_text(encoding="utf-8"))
    meta = MOD.build_rdm_metadata(
        version="1.0.0", publication_date="2026-12-06", studies=studies
    )
    assert meta["resource_type"] == {"id": "dataset"}
    assert meta["publisher"] == "Zenodo"
    assert meta["rights"] == [{"id": "cc0-1.0"}]
    assert len(meta["funding"]) == 3
    assert [c["person_or_org"]["family_name"] for c in meta["creators"]] == [
        "Carlson",
        "Hollingsworth",
    ]
    rel_ids = {r["identifier"] for r in meta["related_identifiers"]}
    assert MOD.ATLAS_DATA_CONCEPT_DOI in rel_ids
    assert MOD.ATLAS_CODE_CONCEPT_DOI in rel_ids
    assert MOD.PREPRINT_DOI in rel_ids
    assert MOD.EXPLORER_URL in rel_ids


def test_sync_to_zenodo_draft_new_record_uploads_and_never_publishes(
    tmp_path: Path,
) -> None:
    wb_bytes = b"workbook-for-new-record"
    data_dir = _make_mini_data_dir(tmp_path, wb_bytes)
    wb_file = tmp_path / MOD.WORKBOOK_NAME
    wb_file.write_bytes(wb_bytes)
    staged = MOD.stage_release(
        version="1.0.0",
        data_dir=data_dir,
        work_dir=tmp_path / "out",
        workbook_path=wb_file,
    )

    calls: list[tuple[str, str]] = []
    uploaded_payloads: dict[str, bytes] = {}
    saved_rdm: dict[str, Any] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append((request.method, str(request.url)))
        # Token must travel via Authorization header, never query string.
        assert "access_token" not in str(request.url)
        if request.method == "POST" and request.url.path == "/api/deposit/depositions":
            assert request.headers["Authorization"] == "Bearer secret-tok"
            return httpx.Response(
                201,
                json={
                    "id": 99001,
                    "conceptrecid": "99000",
                    "links": {
                        "self": "https://sandbox.zenodo.org/api/deposit/depositions/99001",
                        "bucket": "https://sandbox.zenodo.org/api/files/bucket-1",
                        "html": "https://sandbox.zenodo.org/uploads/99001",
                    },
                    "files": [],
                    "metadata": {"prereserve_doi": {"doi": "10.5072/zenodo.99001"}},
                },
            )
        if request.method == "PUT" and request.url.path.startswith(
            "/api/files/bucket-1/"
        ):
            fname = request.url.path.rsplit("/", 1)[-1]
            uploaded_payloads[fname] = request.content
            md5 = hashlib.md5(request.content).hexdigest()
            return httpx.Response(200, json={"checksum": f"md5:{md5}"})
        if request.method == "GET" and request.url.path == "/api/records/99001/draft":
            assert request.headers["Accept"] == "application/vnd.inveniordm.v1+json"
            return httpx.Response(
                200,
                json={
                    "id": "99001",
                    "parent": {"id": "99000"},
                    "pids": {"doi": {"identifier": "10.5072/zenodo.99001"}},
                    "links": {"self_html": "https://sandbox.zenodo.org/uploads/99001"},
                    "metadata": {"title": ""},
                },
            )
        if request.method == "PUT" and request.url.path == "/api/records/99001/draft":
            saved_rdm.update(json.loads(request.content.decode("utf-8")))
            return httpx.Response(200, json=saved_rdm)
        raise AssertionError(f"unexpected request: {request.method} {request.url}")

    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        res = MOD.sync_to_zenodo_draft(
            staged,
            token="secret-tok",
            api=MOD.ZENODO_SANDBOX_API,
            new_record=True,
            http=client,
        )

    assert res.deposition_id == "99001"
    assert res.concept_recid == "99000"
    assert res.prereserved_doi == "10.5072/zenodo.99001"
    assert set(res.uploaded) == set(MOD.MANAGED_FILENAMES)
    assert res.skipped == ()
    assert set(uploaded_payloads) == set(MOD.MANAGED_FILENAMES)
    assert saved_rdm["metadata"]["rights"] == [{"id": "cc0-1.0"}]
    assert len(saved_rdm["metadata"]["funding"]) == 3
    # Never calls /actions/publish.
    assert not any("publish" in url for _, url in calls)


def test_sync_to_zenodo_draft_skips_unchanged_and_replaces_changed(
    tmp_path: Path,
) -> None:
    wb_bytes = b"unchanged-workbook"
    data_dir = _make_mini_data_dir(tmp_path, wb_bytes)
    wb_file = tmp_path / MOD.WORKBOOK_NAME
    wb_file.write_bytes(wb_bytes)
    staged = MOD.stage_release(
        version="1.1.0",
        data_dir=data_dir,
        work_dir=tmp_path / "out",
        workbook_path=wb_file,
    )

    deleted_ids: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        if (
            request.method == "GET"
            and request.url.path == "/api/records/55000/versions/latest"
        ):
            return httpx.Response(200, json={"id": 55001})
        if (
            request.method == "POST"
            and request.url.path == "/api/deposit/depositions/55001/actions/newversion"
        ):
            return httpx.Response(
                201,
                json={
                    "links": {
                        "latest_draft": "https://zenodo.org/api/deposit/depositions/55002"
                    }
                },
            )
        if (
            request.method == "GET"
            and request.url.path == "/api/deposit/depositions/55002"
        ):
            return httpx.Response(
                200,
                json={
                    "id": 55002,
                    "conceptrecid": "55000",
                    "links": {
                        "self": "https://zenodo.org/api/deposit/depositions/55002",
                        "bucket": "https://zenodo.org/api/files/bucket-2",
                        "html": "https://zenodo.org/uploads/55002",
                    },
                    "files": [
                        {
                            "filename": MOD.WORKBOOK_NAME,
                            "checksum": staged.md5s[MOD.WORKBOOK_NAME],
                            "links": {
                                "self": "https://zenodo.org/api/deposit/depositions/55002/files/f-wb"
                            },
                        },
                        {
                            "filename": "studies.json",
                            "checksum": "00000000000000000000000000000000",
                            "links": {
                                "self": "https://zenodo.org/api/deposit/depositions/55002/files/f-old"
                            },
                        },
                    ],
                },
            )
        if request.method == "DELETE":
            deleted_ids.append(request.url.path.rsplit("/", 1)[-1])
            return httpx.Response(204)
        if request.method == "PUT" and request.url.path.startswith(
            "/api/files/bucket-2/"
        ):
            md5 = hashlib.md5(request.content).hexdigest()
            return httpx.Response(200, json={"checksum": f"md5:{md5}"})
        if request.method == "GET" and request.url.path == "/api/records/55002/draft":
            return httpx.Response(
                200,
                json={
                    "id": "55002",
                    "parent": {"id": "55000"},
                    "links": {"self_html": "https://zenodo.org/uploads/55002"},
                    "metadata": {},
                },
            )
        if request.method == "PUT" and request.url.path == "/api/records/55002/draft":
            return httpx.Response(200, json=json.loads(request.content.decode("utf-8")))
        raise AssertionError(f"unexpected request: {request.method} {request.url}")

    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        res = MOD.sync_to_zenodo_draft(
            staged,
            token="tok",
            concept_recid="55000",
            http=client,
        )

    assert res.skipped == (MOD.WORKBOOK_NAME,)
    assert res.deleted == ("studies.json",)
    assert deleted_ids == ["f-old"]
    assert MOD.WORKBOOK_NAME not in res.uploaded
    assert "studies.json" in res.uploaded


def test_sync_refuses_published_deposit(tmp_path: Path) -> None:
    wb_bytes = b"wb"
    data_dir = _make_mini_data_dir(tmp_path, wb_bytes)
    wb_file = tmp_path / MOD.WORKBOOK_NAME
    wb_file.write_bytes(wb_bytes)
    staged = MOD.stage_release(
        version="1.0.0",
        data_dir=data_dir,
        work_dir=tmp_path / "out",
        workbook_path=wb_file,
    )

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200, json={"id": 12345, "submitted": True, "state": "done"}
        )

    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        with pytest.raises(RuntimeError, match="already published"):
            MOD.sync_to_zenodo_draft(
                staged, token="tok", deposit_id="12345", http=client
            )


def test_committed_surface_proteomics_data_passes_dry_run_stage(tmp_path: Path) -> None:
    """Smoke-check against the live committed viewer snapshot using a matching mock workbook."""
    studies = json.loads(
        (MOD.DEFAULT_DATA_DIR / "studies.json").read_text(encoding="utf-8")
    )
    # Verify the committed presence shards tar deterministically.
    tar_path = MOD.build_presence_shards_tarball(
        MOD.DEFAULT_DATA_DIR / "presence",
        tmp_path / MOD.SHARDS_TARBALL_NAME,
        expected_shards=int(studies["n_shards"]),
    )
    assert tar_path.stat().st_size > 0
    meta = MOD.build_rdm_metadata(
        version="1.0.0", publication_date="2026-12-06", studies=studies
    )
    assert studies["snapshot"] in meta["description"]
    assert (
        f"{studies['n_admitted_publications']:,} unique counted publications"
        in meta["description"]
    )
    dummy_sizes = {
        n: 1234
        for n in MOD.MANAGED_FILENAMES
        if n not in (MOD.README_NAME, MOD.SUMS_NAME)
    }
    dummy_shas = {n: "a" * 64 for n in dummy_sizes}
    readme = MOD.render_readme(
        version="1.0.0",
        publication_date="2026-12-06",
        git_sha="deadbeef1234",
        studies=studies,
        file_sizes=dummy_sizes,
        file_sha256s=dummy_shas,
    )
    assert studies["snapshot"] in readme
    assert "vs. ProCan whole proteome" in readme
    assert "vs. membrane fractions" in readme
