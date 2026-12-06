"""Zenodo deposit + InvenioRDM HTTP sync for the surface-proteomics compendium."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

import httpx

from _surface_proteomics_zenodo_docs import (  # ty: ignore[import-not-found]
    MANAGED_FILENAMES,
    verify_staged_release,
)

ZENODO_API = "https://zenodo.org/api"
ZENODO_SANDBOX_API = "https://sandbox.zenodo.org/api"
USER_AGENT = "accessible-surfaceome surface-proteomics release (becca@deliverome.org)"


@dataclass(frozen=True)
class DraftSyncResult:
    """Summary returned after creating or updating a Zenodo draft."""

    deposition_id: str
    html_url: str
    prereserved_doi: str | None
    concept_recid: str | None
    uploaded: tuple[str, ...]
    skipped: tuple[str, ...]
    deleted: tuple[str, ...]


def _open_or_locate_draft(
    http: httpx.Client,
    *,
    api: str,
    headers: dict[str, str],
    new_record: bool,
    concept_recid: str | None,
    deposit_id: str | None,
) -> dict[str, Any]:
    if new_record:
        r = http.post(f"{api}/deposit/depositions", headers=headers, json={})
        r.raise_for_status()
        return r.json()

    if concept_recid:
        latest = http.get(
            f"{api}/records/{concept_recid}/versions/latest", follow_redirects=True
        )
        latest.raise_for_status()
        latest_id = latest.json()["id"]
        nv = http.post(
            f"{api}/deposit/depositions/{latest_id}/actions/newversion", headers=headers
        )
        if nv.status_code == 400:
            raise RuntimeError(
                "Zenodo refused to start a new version (HTTP 400) — an unpublished "
                "draft probably already exists for this concept record. Inspect or "
                "discard it in the Zenodo UI, or re-run with --deposit-id <draft_id>."
            )
        nv.raise_for_status()
        draft_url = (nv.json().get("links") or {}).get("latest_draft")
        if not draft_url:
            raise RuntimeError(
                "Zenodo newversion response did not include links.latest_draft."
            )
        return http.get(draft_url, headers=headers).raise_for_status().json()

    assert deposit_id is not None
    dep = (
        http.get(f"{api}/deposit/depositions/{deposit_id}", headers=headers)
        .raise_for_status()
        .json()
    )
    if dep.get("submitted") or dep.get("state") == "done":
        raise RuntimeError(
            f"Deposition {deposit_id} is already published (immutable). "
            "Use --concept-id <concept_recid> to open a new version draft."
        )
    return dep


def sync_to_zenodo_draft(
    staged: Any,
    *,
    token: str,
    api: str = ZENODO_API,
    new_record: bool = False,
    concept_recid: str | None = None,
    deposit_id: str | None = None,
    http: httpx.Client | None = None,
) -> DraftSyncResult:
    """Upload staged files and apply InvenioRDM metadata onto a Zenodo DRAFT.

    Never calls ``/actions/publish`` — a human reviews and clicks Publish in the UI.
    """
    if sum(bool(x) for x in (new_record, concept_recid, deposit_id)) != 1:
        raise ValueError(
            "specify exactly one target mode: --new, --concept-id <id>, or --deposit-id <id>"
        )

    verify_staged_release(staged.work_dir)
    auth_headers = {"Authorization": f"Bearer {token}", "User-Agent": USER_AGENT}
    rdm_headers = {
        **auth_headers,
        "Accept": "application/vnd.inveniordm.v1+json",
        "Content-Type": "application/json",
    }

    owns_client = http is None
    client = http or httpx.Client(timeout=120)
    try:
        dep = _open_or_locate_draft(
            client,
            api=api,
            headers=auth_headers,
            new_record=new_record,
            concept_recid=concept_recid,
            deposit_id=deposit_id,
        )
        dep_id = str(
            dep.get("id") or dep["links"]["self"].rstrip("/").rsplit("/", 1)[-1]
        )
        bucket_url = dep["links"]["bucket"]
        existing_files = {
            f["filename"]: f for f in (dep.get("files") or []) if f.get("filename")
        }

        uploaded: list[str] = []
        skipped: list[str] = []
        deleted: list[str] = []
        for name in MANAGED_FILENAMES:
            local_path = staged.files[name]
            local_md5 = staged.md5s[name]
            remote = existing_files.get(name)
            remote_md5 = (remote or {}).get("checksum", "").removeprefix("md5:")
            if remote and remote_md5 == local_md5:
                skipped.append(name)
                continue
            if remote and (remote.get("links") or {}).get("self"):
                client.delete(
                    remote["links"]["self"], headers=auth_headers
                ).raise_for_status()
                deleted.append(name)
            with local_path.open("rb") as fh:
                put_resp = client.put(
                    f"{bucket_url}/{name}",
                    headers=auth_headers,
                    content=fh.read(),
                    timeout=900,
                )
            put_resp.raise_for_status()
            got_md5 = (put_resp.json().get("checksum") or "").removeprefix("md5:")
            if got_md5 and got_md5 != local_md5:
                raise RuntimeError(
                    f"Zenodo MD5 mismatch after uploading {name}: remote {got_md5} != local {local_md5}"
                )
            uploaded.append(name)

        rdm_url = f"{api}/records/{dep_id}/draft"
        draft_doc = client.get(rdm_url, headers=rdm_headers).raise_for_status().json()
        merged_meta = dict(draft_doc.get("metadata") or {})
        merged_meta.update(staged.rdm_metadata)
        draft_doc["metadata"] = merged_meta
        saved = (
            client.put(rdm_url, headers=rdm_headers, json=draft_doc)
            .raise_for_status()
            .json()
        )
        if saved.get("errors"):
            raise RuntimeError(f"Zenodo rejected draft metadata: {saved['errors']}")

        pids = saved.get("pids") or {}
        prereserved_doi = (pids.get("doi") or {}).get("identifier") or (
            (dep.get("metadata") or {}).get("prereserve_doi") or {}
        ).get("doi")
        concept_id = (saved.get("parent") or {}).get("id") or dep.get("conceptrecid")
        html_url = (
            (saved.get("links") or {}).get("self_html")
            or (dep.get("links") or {}).get("html")
            or f"{api.removesuffix('/api')}/uploads/{dep_id}"
        )
        return DraftSyncResult(
            deposition_id=dep_id,
            html_url=str(html_url),
            prereserved_doi=str(prereserved_doi) if prereserved_doi else None,
            concept_recid=str(concept_id) if concept_id else None,
            uploaded=tuple(uploaded),
            skipped=tuple(skipped),
            deleted=tuple(deleted),
        )
    finally:
        if owns_client:
            client.close()
