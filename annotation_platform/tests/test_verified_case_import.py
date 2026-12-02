"""Exercise the verified import against the isolated annotation PostgreSQL database."""

from copy import deepcopy
import json

import pytest
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from lift_annotations.case_import import import_verified_cases
from lift_annotations.case_references import VerifiedCaseReference, VerifiedCoverageSource, VerifiedRuleModule
from lift_annotations.models import FactualCase
from lift_annotations.preparation.models import PreparationDataset
from lift_annotations.preparation.package import Conflict, digest, package_hash, stable_id


OLD_CONTENT = {"facts": "The coordinator logged a time.", "query": "Was it timely?", "label": "yes"}
VERIFIED_CONTENT = {"facts": "The coordinator completed check-in at 09:10.", "query": "Was it timely?", "label": "yes"}
OLD_REVIEW = {"label": "yes", "ambiguous": True, "abstained": False, "confidence": "medium"}
VERIFIED_REVIEW = {**OLD_REVIEW, "ambiguous": False, "confidence": "high"}


@pytest.fixture
def reviewed_release(app, source_package):
    original_id = "lift-case"
    variant_id = "lift-case-variant-1"
    module = "timely :- recorded_time(600)."
    module_hash = digest(module)
    facts = "recorded_time(600)."
    program = f"{module}\n\n{facts}\n"
    representation = {
        "language": "scasp", "facts": facts, "query": "timely.", "program": program, "sha256": digest(program),
        "module_ids": [module_hash], "required_check_ids": ["check_in"], "decision_check_ids": ["check_in"],
        "verbalization": {
            "language": "scasp", "artifact_role": "facts", "code_sha256": digest(facts),
            "clock_origin": "09:00", "template_version": "test-v1", "diagnostics": [],
            "sentences": [{"text": "Check-in was completed at 09:10 local time.",
                           "code_spans": [{"start": 0, "end": len(facts)}]}],
        },
    }
    package = {
        "schema_version": 1, "corpus_sha256": "a" * 64, "source_package": source_package,
        "modules": [{"module_id": module_hash, "name": "Timing", "language": "scasp",
                     "program_text": module, "code_sha256": module_hash, "verbalizations": []}],
        "coverage_checks": {"check_in": {"label": "Check-in", "citations": [
            {"citation": "Numbered rules §1.1", "source_unavailable": False,
             "source_rule_id": stable_id(source_package["dataset_key"], "rule", "rule-1"),
             "source_rule_text_sha256": source_package["rules"][0]["text_hash"], "module_ids": [module_hash]},
            {"citation": "Site-specific authorization", "source_unavailable": True,
             "source_rule_id": None, "source_rule_text_sha256": None, "module_ids": []},
        ]}},
        "cases": [
            {"case_id": original_id, "parent_case_id": None, "content": VERIFIED_CONTENT,
             "source_review": VERIFIED_REVIEW, "expected_existing_content": OLD_CONTENT,
             "expected_existing_review": OLD_REVIEW, "representations": [representation]},
            {"case_id": variant_id, "parent_case_id": original_id, "content": VERIFIED_CONTENT,
             "source_review": VERIFIED_REVIEW, "expected_existing_content": None,
             "expected_existing_review": None, "representations": [representation]},
        ],
    }
    package["content_hash"] = package_hash(package)
    with Session(app.extensions["annotation_engine"]) as session:
        session.add(FactualCase(id=original_id, **OLD_CONTENT, llm_review=OLD_REVIEW, ready=True))
        session.commit()
    return package


def _counts(session):
    return tuple(session.scalar(select(func.count()).select_from(model)) for model in (
        FactualCase, VerifiedCaseReference, VerifiedRuleModule, VerifiedCoverageSource, PreparationDataset,
    ))


def test_preview_apply_and_repeat(app, reviewed_release, tmp_path):
    engine = app.extensions["annotation_engine"]
    package_path = tmp_path / "reviewed.json"
    package_path.write_text(json.dumps(reviewed_release))
    runner = app.test_cli_runner()
    preview = runner.invoke(args=["import-verified-cases", str(package_path)])
    assert preview.exit_code == 0, preview.output
    assert json.loads(preview.output)["new_variants"] == 1
    with Session(engine) as session:
        assert _counts(session) == (1, 0, 0, 0, 0)
    first = runner.invoke(args=["import-verified-cases", str(package_path), "--apply"])
    assert first.exit_code == 0, first.output
    assert json.loads(first.output)["case_attachments"] == 2
    with Session(engine) as session:
        assert _counts(session) == (2, 2, 1, 2, 1)
        original = session.get(FactualCase, "lift-case")
        assert original.content() == VERIFIED_CONTENT and original.ready and original.llm_review == VERIFIED_REVIEW
        assert session.get(FactualCase, "lift-case-variant-1").ready is False
        source = session.get(VerifiedCoverageSource, ("check_in", 1))
        assert source.source_rule_id is None and source.source_unavailable
    repeated = runner.invoke(args=["import-verified-cases", str(package_path), "--apply"])
    assert repeated.exit_code == 0, repeated.output
    assert json.loads(repeated.output) == {"cases": 2, "updated_originals": 0, "new_variants": 0,
                                           "case_attachments": 0, "rule_modules": 0,
                                           "coverage_sources": 0, "new_source_rules": 0}


def test_conflicting_original_prevents_all_writes(app, reviewed_release):
    with Session(app.extensions["annotation_engine"]) as session:
        session.get(FactualCase, "lift-case").facts = "An admin made an intervening edit."
        session.commit()
        with pytest.raises(Conflict, match="differs from the archived baseline"):
            import_verified_cases(session, reviewed_release, apply=True)
        assert _counts(session) == (1, 0, 0, 0, 0)
        assert session.get(FactualCase, "lift-case").facts == "An admin made an intervening edit."


@pytest.mark.parametrize("mismatch", ["span", "source", "program", "module"])
def test_tampered_items_rejected_even_with_valid_bundle_hash(app, reviewed_release, mismatch):
    damaged = deepcopy(reviewed_release)
    representation = damaged["cases"][0]["representations"][0]
    if mismatch == "span":
        representation["verbalization"]["sentences"][0]["code_spans"][0]["end"] += 1
    elif mismatch == "source":
        damaged["coverage_checks"]["check_in"]["citations"][0]["source_rule_text_sha256"] = "b" * 64
    elif mismatch == "program":
        representation["program"] += "% unverified edit\n"
    else:
        damaged["modules"][0]["program_text"] += "% unverified edit\n"
    damaged["content_hash"] = package_hash(damaged)
    with Session(app.extensions["annotation_engine"]) as session:
        with pytest.raises(ValueError):
            import_verified_cases(session, damaged, apply=True)
        assert _counts(session) == (1, 0, 0, 0, 0)
