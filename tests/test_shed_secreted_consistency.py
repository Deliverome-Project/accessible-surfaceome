"""Regression tests for shed_form ↔ secreted_form consistency on AccessibilityRisks.

Prevents the v1.4.0 contradiction where 125 records (48 canonical/likely PM)
carried ``secreted_form.present=True`` with ``source='proteolytic'`` or
``'both'`` while ``shed_form.present=False`` (producing a silent false negative
on ``filters.has_shed_form``).
"""

from __future__ import annotations

import pytest
from pydantic import ValidationError

from accessible_surfaceome.tools._shared.models import (
    AccessibilityRisks,
    CoReceptorRequirements,
    ECDSizeAssessment,
    EpitopeMasking,
    RestrictedSubdomain,
    SecretedForm,
    ShedForm,
)


def _build_risks(
    *,
    shed_present: bool,
    secreted_present: bool,
    secreted_source: str | None,
) -> AccessibilityRisks:
    return AccessibilityRisks.model_validate(
        {
            "co_receptor_requirements": CoReceptorRequirements.model_validate(
                {
                    "surface_expression_dependency": "none",
                    "partners": [],
                    "evidence_basis": "co_expression_only",
                    "rationale": "no relevant data in the ledger",
                    "cited_evidence_ids": [],
                }
            ).model_dump(),
            "shed_form": ShedForm.model_validate(
                {
                    "present": shed_present,
                    "severity": "moderate" if shed_present else "low",
                    "evidence_strength": "moderate" if shed_present else "weak",
                    "mechanism": "ectodomain shedding" if shed_present else None,
                    "sheddase_if_known": None,
                    "rationale": (
                        "Circulating shed ectodomain detected (a1_evi_01)."
                        if shed_present
                        else "no relevant data in the ledger"
                    ),
                    "cited_evidence_ids": ["a1_evi_01"] if shed_present else [],
                }
            ).model_dump(),
            "secreted_form": SecretedForm.model_validate(
                {
                    "present": secreted_present,
                    "severity": "moderate" if secreted_present else "low",
                    "evidence_strength": "moderate" if secreted_present else "weak",
                    "source": secreted_source,
                    "rationale": (
                        "Soluble receptor detected in patient sera (a1_evi_01)."
                        if secreted_present
                        else "no relevant data in the ledger"
                    ),
                    "cited_evidence_ids": ["a1_evi_01"] if secreted_present else [],
                }
            ).model_dump(),
            "restricted_subdomain": RestrictedSubdomain.model_validate(
                {
                    "present": False,
                    "domain": "unknown",
                    "severity": "low",
                    "evidence_strength": "weak",
                    "rationale": "no relevant data in the ledger",
                    "cited_evidence_ids": [],
                }
            ).model_dump(),
            "ecd_size_assessment": ECDSizeAssessment.model_validate(
                {
                    "ecd_accessibility_class": "large",
                    "rationale": "ECD ~300 aa -> large",
                    "cited_evidence_ids": [],
                }
            ).model_dump(),
            "epitope_masking": EpitopeMasking.model_validate(
                {
                    "mechanism": ["none"],
                    "severity": "none",
                    "evidence_strength": "weak",
                    "rationale": "no relevant data in the ledger",
                    "cited_evidence_ids": [],
                }
            ).model_dump(),
        }
    )


@pytest.mark.parametrize("source", ["proteolytic", "both"])
def test_proteolytic_secreted_form_forbids_shed_form_false(source: str) -> None:
    with pytest.raises(ValidationError, match="shed_form.present=True"):
        _build_risks(
            shed_present=False,
            secreted_present=True,
            secreted_source=source,
        )


@pytest.mark.parametrize("source", ["proteolytic", "both"])
def test_proteolytic_secreted_form_with_shed_form_true_passes(source: str) -> None:
    risks = _build_risks(
        shed_present=True,
        secreted_present=True,
        secreted_source=source,
    )
    assert risks.shed_form.present is True
    assert risks.secreted_form.source == source


@pytest.mark.parametrize("source", ["alternative_splicing", "unknown", None])
def test_non_proteolytic_secreted_form_allows_shed_form_false(
    source: str | None,
) -> None:
    risks = _build_risks(
        shed_present=False,
        secreted_present=True,
        secreted_source=source,
    )
    assert risks.shed_form.present is False


def test_absent_secreted_form_allows_shed_form_false() -> None:
    risks = _build_risks(
        shed_present=False,
        secreted_present=False,
        secreted_source=None,
    )
    assert risks.shed_form.present is False
    assert risks.secreted_form.present is False


def test_shed_form_present_requires_cited_evidence_ids() -> None:
    payload = _build_risks(
        shed_present=True,
        secreted_present=False,
        secreted_source=None,
    ).model_dump()
    payload["shed_form"]["cited_evidence_ids"] = []
    with pytest.raises(ValidationError, match="cited_evidence_ids"):
        AccessibilityRisks.model_validate(payload)


def test_secreted_only_tm0_forbids_shed_form_present_on_record() -> None:
    import json
    from pathlib import Path

    from accessible_surfaceome.tools._shared.models import SurfaceomeRecord

    fixture = (
        Path(__file__).resolve().parents[1] / "tests/fixtures/klk2_record_snapshot.json"
    )
    raw = json.loads(fixture.read_text(encoding="utf-8"))
    ev_id = raw["evidence"][0]["evidence_id"]
    raw["executive_summary"]["surface_accessibility"] = "no"
    raw["executive_summary"]["state_dependence"] = "unclear"
    raw["executive_summary"]["surface_call_reason"] = "secreted_only"
    raw["filters"]["surface_call_reason"] = "secreted_only"
    raw["filters"]["surface_accessibility"] = "no"
    raw["filters"]["state_dependence"] = "unclear"
    raw["filters"]["induction_trigger"] = "none"
    raw["triage_signal"] = "unlikely"
    raw["biological_context"]["subcellular_localization"]["primary_compartment"] = "secreted"
    raw["deterministic_features"]["canonical_topology"]["tm_helix_count"] = 0
    raw["accessibility_risks"]["shed_form"]["present"] = True
    raw["accessibility_risks"]["shed_form"]["cited_evidence_ids"] = [ev_id]
    raw["filters"]["has_shed_form"] = True
    with pytest.raises(ValidationError, match="tm_helix_count=0"):
        SurfaceomeRecord.model_validate(raw)

    # A TM>=1 precursor (e.g. transmembrane cytokine) remains valid.
    raw["deterministic_features"]["canonical_topology"]["tm_helix_count"] = 1
    rec = SurfaceomeRecord.model_validate(raw)
    assert rec.accessibility_risks.shed_form.present is True


def test_reconcile_secreted_only_shed_form_postpass() -> None:
    import json
    from pathlib import Path
    from types import SimpleNamespace

    from accessible_surfaceome.agents.surfaceome_v2.secreted_form_postpass import (
        reconcile_secreted_only_shed_form,
    )
    from accessible_surfaceome.tools._shared.models import (
        DeterministicFeatures,
        ExecutiveSummary,
    )

    fixture = (
        Path(__file__).resolve().parents[1] / "tests/fixtures/klk2_record_snapshot.json"
    )
    raw = json.loads(fixture.read_text(encoding="utf-8"))
    det = DeterministicFeatures.model_validate(raw["deterministic_features"])
    det = det.model_copy(
        update={
            "canonical_topology": det.canonical_topology.model_copy(
                update={"tm_helix_count": 0}
            )
        }
    )
    risks = _build_risks(
        shed_present=True,
        secreted_present=True,
        secreted_source="proteolytic",
    )
    exec_sum = ExecutiveSummary.model_validate(raw["executive_summary"]).model_copy(
        update={"surface_call_reason": "secreted_only", "headline_risks": ["shed_form", "secreted_form"]}
    )

    class _Draft(SimpleNamespace):
        def model_copy(self, *, update: dict):
            data = dict(self.__dict__)
            data.update(update)
            return _Draft(**data)

    draft = _Draft(executive_summary=exec_sum, accessibility_risks=risks)
    out = reconcile_secreted_only_shed_form(draft, det)
    assert out.accessibility_risks.shed_form.present is False
    assert out.accessibility_risks.secreted_form.present is True
    assert out.accessibility_risks.secreted_form.source == "unknown"
    assert "shed_form" not in out.executive_summary.headline_risks
    assert "secreted_form" in out.executive_summary.headline_risks


def _load_audit_module():
    import importlib.util
    from pathlib import Path

    script = (
        Path(__file__).resolve().parents[1]
        / "scripts/audit/audit_shed_secreted_consistency.py"
    )
    spec = importlib.util.spec_from_file_location("audit_shed_secreted_consistency", script)
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    import sys

    sys.modules[spec.name] = mod
    spec.loader.exec_module(mod)
    return mod


def _mock_record(
    *,
    gene: str = "TESTG",
    primary_compartment: str = "plasma_membrane",
    tm_count: int | None = 1,
    surface_reason: str = "classical_surface_receptor",
    shed_present: bool = False,
    secreted_present: bool = True,
    secreted_source: str = "proteolytic",
    secreted_rationale: str = "",
    shed_rationale: str = "no relevant data in the ledger",
    filter_has_shed: bool | None = None,
    filter_has_secreted: bool | None = None,
) -> dict:
    return {
        "gene": {"hgnc_symbol": gene, "uniprot_acc": "P00001"},
        "deep_dive_tier": "canonical",
        "biological_context": {
            "subcellular_localization": {"primary_compartment": primary_compartment}
        },
        "deterministic_features": {
            "canonical_topology": {"tm_helix_count": tm_count}
        },
        "filters": {
            "surface_call_reason": surface_reason,
            "has_shed_form": shed_present if filter_has_shed is None else filter_has_shed,
            "has_secreted_form": (
                secreted_present if filter_has_secreted is None else filter_has_secreted
            ),
        },
        "accessibility_risks": {
            "shed_form": {
                "present": shed_present,
                "rationale": shed_rationale,
                "cited_evidence_ids": ["a1_evi_01"] if shed_present else [],
            },
            "secreted_form": {
                "present": secreted_present,
                "source": secreted_source,
                "severity": "moderate",
                "rationale": secreted_rationale,
            },
        },
    }


@pytest.mark.parametrize(
    ("kwargs", "expected_bucket"),
    [
        (
            {
                "gene": "ADAMTS1",
                "primary_compartment": "secreted",
                "tm_count": 0,
                "secreted_rationale": "Constitutively secreted protease cleaved by furin.",
            },
            "constitutively_secreted",
        ),
        (
            {
                "gene": "CD70",
                "secreted_rationale": (
                    "Recombinant soluble CD70 is active. However, no serum/plasma "
                    "quantification for endogenous soluble CD70 is present."
                ),
            },
            "recombinant_reagent",
        ),
        (
            {
                "gene": "FOLR2",
                "tm_count": 0,
                "surface_reason": "gpi_anchored",
                "secreted_rationale": "GPI-anchored FRbeta released by GPI-PLD.",
            },
            "gpi_anchor_release",
        ),
        (
            {
                "gene": "S1PR3",
                "tm_count": 7,
                "secreted_rationale": "Detected on plasma microparticles and exosomes.",
            },
            "ev_microparticle",
        ),
        (
            {
                "gene": "ARSB",
                "primary_compartment": "lysosome",
                "tm_count": 0,
                "secreted_rationale": "Soluble lysosomal enzyme with no TM anchor.",
            },
            "non_membrane_soluble",
        ),
        (
            {
                "gene": "TLR2",
                "tm_count": 1,
                "secreted_rationale": "Serum soluble TLR2 is elevated in cancer patients.",
            },
            "endogenous_deferred_to_secreted",
        ),
    ],
)
def test_audit_script_classifies_legacy_contradictions(
    kwargs: dict, expected_bucket: str
) -> None:
    mod = _load_audit_module()
    findings = mod.audit_record(_mock_record(**kwargs))
    assert len(findings) == 1
    assert findings[0].issue_type == "proteolytic_secreted_without_shed_form"
    assert findings[0].bucket == expected_bucket


def test_audit_script_detects_filter_sync_drift() -> None:
    mod = _load_audit_module()
    findings = mod.audit_record(
        _mock_record(
            shed_present=True,
            secreted_present=True,
            secreted_source="proteolytic",
            filter_has_shed=False,
        )
    )
    assert [f.issue_type for f in findings] == ["filter_has_shed_form_mismatch"]


def test_audit_script_detects_secreted_only_and_uncited_shed_form() -> None:
    mod = _load_audit_module()
    rec = _mock_record(
        gene="CCL21",
        primary_compartment="secreted",
        tm_count=0,
        surface_reason="secreted_only",
        shed_present=True,
        secreted_present=True,
        secreted_source="unknown",
    )
    rec["accessibility_risks"]["shed_form"]["cited_evidence_ids"] = []
    findings = mod.audit_record(rec)
    assert {f.issue_type for f in findings} == {
        "shed_form_on_secreted_only",
        "shed_form_present_without_citations",
    }


def _load_backfill_module():
    import importlib.util
    import sys
    from pathlib import Path

    script = (
        Path(__file__).resolve().parents[1]
        / "scripts/cloud/backfill_shed_secreted_risks.py"
    )
    spec = importlib.util.spec_from_file_location("backfill_shed_secreted_risks", script)
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = mod
    spec.loader.exec_module(mod)
    return mod


def test_backfill_patch_updates_only_shed_secreted_and_scrubs_headlines() -> None:
    import json
    from pathlib import Path

    mod = _load_backfill_module()
    fixture = (
        Path(__file__).resolve().parents[1] / "tests/fixtures/klk2_record_snapshot.json"
    )
    raw = json.loads(fixture.read_text(encoding="utf-8"))
    # Inject the exact legacy contradiction + a stale headline risk.
    raw["accessibility_risks"]["shed_form"]["present"] = False
    raw["accessibility_risks"]["secreted_form"]["present"] = True
    raw["accessibility_risks"]["secreted_form"]["source"] = "proteolytic"
    raw["filters"]["has_shed_form"] = False
    raw["filters"]["has_secreted_form"] = True
    raw["executive_summary"]["headline_risks"] = ["secreted_form"]
    orig_co_rec = dict(raw["accessibility_risks"]["co_receptor_requirements"])
    orig_epitope = dict(raw["accessibility_risks"]["epitope_masking"])

    assert mod.has_shed_secreted_contradiction(raw) is True
    claims = mod.evidence_to_claims(raw["evidence"])
    assert len(claims) == len(raw["evidence"])

    # Case 1: recombinant reagent cleared -> secreted_form=False, headline scrubbed.
    cleared_risks = _build_risks(
        shed_present=False,
        secreted_present=False,
        secreted_source=None,
    )
    patched = mod.apply_risks_patch(
        raw, cleared_risks, now_iso="2026-12-20T20:00:00+00:00"
    )
    assert patched.accessibility_risks.shed_form.present is False
    assert patched.accessibility_risks.secreted_form.present is False
    assert patched.filters.has_shed_form is False
    assert patched.filters.has_secreted_form is False
    assert "secreted_form" not in patched.executive_summary.headline_risks
    # Other risk blocks remain untouched.
    assert (
        patched.accessibility_risks.co_receptor_requirements.model_dump(mode="json")
        == orig_co_rec
    )
    assert (
        patched.accessibility_risks.epitope_masking.model_dump(mode="json")
        == orig_epitope
    )
    assert patched.schema_version == mod.CURRENT_SCHEMA_VERSION

    # Case 2: real endogenous shed form -> shed_form=True synced onto filters.
    ev_id = raw["evidence"][0]["evidence_id"]
    shed_risks = _build_risks(
        shed_present=True,
        secreted_present=True,
        secreted_source="proteolytic",
    )
    shed_risks = shed_risks.model_copy(
        update={
            "shed_form": shed_risks.shed_form.model_copy(
                update={"cited_evidence_ids": [ev_id]}
            ),
            "secreted_form": shed_risks.secreted_form.model_copy(
                update={"cited_evidence_ids": [ev_id]}
            ),
        }
    )
    patched_shed = mod.apply_risks_patch(
        raw, shed_risks, now_iso="2026-12-20T20:00:00+00:00"
    )
    assert patched_shed.accessibility_risks.shed_form.present is True
    assert patched_shed.filters.has_shed_form is True
    assert patched_shed.filters.has_secreted_form is True
    assert mod.has_shed_secreted_contradiction(patched_shed.model_dump(mode="json")) is False


def test_risks_prompt_retains_shed_secreted_and_recombinant_rules() -> None:
    """Guard against future prompt edits silently dropping the proteolytic
    shedding invariant, constitutively-secreted/GPI `unknown` rule, or the
    recombinant-reagent exclusion."""
    from pathlib import Path

    prompt = (
        Path(__file__).resolve().parents[1]
        / "src/accessible_surfaceome/agents/surfaceome_v2/prompts/risks_builder_system.md"
    ).read_text(encoding="utf-8")
    low = prompt.lower()
    assert "cross-block invariant" in low
    assert "constitutively secreted" in low and "no membrane anchor" in low
    assert "non-proteolytic" in low and "gpi" in low
    assert "microparticle" in low and "exosome" in low
    assert "intramembrane" in low and "disulfide-linked" in low
    assert "recombinant" in low and "engineered" in low
    assert "shed_form.present=false" in prompt and "secreted_form.present=false" in prompt
