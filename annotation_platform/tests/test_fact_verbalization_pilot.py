"""Exercise scoped factual verbalization updates on the isolated test database."""

from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
import json

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from lift_annotations.case_references import (
    VerifiedCaseReference, VerifiedCoverageSource, VerifiedRuleModule,
    verified_case_content_hash, verified_representations_sha256, verified_verbalizations_sha256,
)
from lift_annotations.fact_verbalization_pilot import apply_fact_verbalization_pilot
from lift_annotations.models import FactualCase, ReviewItem
from lift_annotations.preparation.models import PreparationRule
from lift_annotations.preparation.package import Conflict, digest, package_hash


CASE_CONTENT = {"facts": "The team checked in at 09:10.", "query": "Was check-in timely?", "label": "yes"}
CASE_JUDGMENT = {"label": "yes", "ambiguous": False, "abstained": False, "confidence": "high"}
CORPUS_SHA256 = "e" * 64
SELECTED_CASE = "test-pilot"
SELECTED_VARIANT = "test-pilot-variant"
UNSELECTED_VARIANT = "test-pilot-unselected"
COVERAGE_KEY = ("check_in", 0)


def rule_module(language: str, program_text: str, *, name: str = "Competition check-in") -> dict:
    code_sha256 = digest(program_text)
    return {"module_id": code_sha256, "name": name, "language": language, "program_text": program_text,
            "code_sha256": code_sha256, "verbalizations": []}


def installed_module(module: dict) -> VerifiedRuleModule:
    return VerifiedRuleModule(id=module["module_id"], name=module["name"], language=module["language"],
                              program_text=module["program_text"], verbalizations=module["verbalizations"])


def fact_verbalization(facts: str, language: str, template_version: str) -> dict:
    return {"language": language, "artifact_role": "facts", "code_sha256": digest(facts),
            "clock_origin": "09:00", "template_version": template_version, "diagnostics": [],
            "sentences": [{"text": "Check-in was completed at 09:10 local time.",
                           "code_spans": [{"start": 0, "end": len(facts)}]}]}


def representation(module: dict, facts: str, query: str, version: str) -> dict:
    program = module["program_text"] + "\n\n" + facts
    return {"language": module["language"], "facts": facts, "query": query, "program": program,
            "sha256": digest(program), "module_ids": [module["module_id"]],
            "required_check_ids": ["check_in"], "decision_check_ids": ["check_in"],
            "verbalization": fact_verbalization(facts, module["language"], version)}


@pytest.fixture
def fact_pilot_package(app, prepared) -> dict:
    scasp_module = rule_module("scasp", "timely :- check_in(600).")
    old_l4_module = rule_module("l4", "timely checkInTime MEANS checkInTime <= 900")
    new_l4_module = rule_module("l4", "assessTiming checkInTime MEANS checkInTime <= 900")
    scasp = representation(scasp_module, "check_in(600).", "timely.", "old")
    old_l4 = representation(old_l4_module, "checkInTime MEANS 600", "timely checkInTime", "old")
    new_l4 = representation(new_l4_module, "checkInTime MEANS 600", "assessTiming checkInTime", "new")
    case_content_sha256 = verified_case_content_hash(CASE_CONTENT)
    installed_representations = {
        SELECTED_CASE: [scasp, old_l4], SELECTED_VARIANT: [scasp], UNSELECTED_VARIANT: [scasp],
    }
    with Session(app.extensions["annotation_engine"]) as session:
        rule = session.get(PreparationRule, prepared["rule"])
        session.add_all(FactualCase(id=case_id, **CASE_CONTENT, ready=case_id == SELECTED_CASE,
                                    llm_review=CASE_JUDGMENT) for case_id in installed_representations)
        session.flush()
        session.add_all(VerifiedCaseReference(
            case_id=case_id, parent_case_id=None if case_id == SELECTED_CASE else SELECTED_CASE,
            corpus_sha256=CORPUS_SHA256, case_content_sha256=case_content_sha256, representations=representations,
        ) for case_id, representations in installed_representations.items())
        session.add_all([installed_module(scasp_module), installed_module(old_l4_module)])
        session.add_all([
            VerifiedCoverageSource(check_id="check_in", position=0, check_label="Check-in", citation="Guide §5",
                                   source_rule_id=rule.id, source_rule_text_sha256=rule.text_hash,
                                   source_unavailable=False, module_ids=[scasp_module["module_id"]]),
            VerifiedCoverageSource(check_id="check_in", position=1, check_label="Check-in", citation="Site term",
                                   source_unavailable=True, module_ids=[]),
        ])
        session.commit()
    new_scasp_example = {**scasp, "verbalization": fact_verbalization(scasp["facts"], "scasp", "new")}
    updated_old_l4_example = {**old_l4, "verbalization": fact_verbalization(old_l4["facts"], "l4", "new")}
    package = {
        "schema_version": 1, "corpus_sha256": CORPUS_SHA256, "modules": [new_l4_module],
        "cases": [
            {"case_id": case_id, "case_content_sha256": case_content_sha256,
             "expected_representations_sha256": verified_representations_sha256(installed_representations[case_id]),
             "representations": [new_scasp_example, l4]}
            for case_id, l4 in ((SELECTED_CASE, updated_old_l4_example), (SELECTED_VARIANT, new_l4))
        ],
        "coverage_updates": [{"check_id": "check_in", "position": 0, "expected_module_ids": [scasp_module["module_id"]],
                              "module_ids": [scasp_module["module_id"], new_l4_module["module_id"]]}],
    }
    return {**package, "content_hash": package_hash(package)}


def database_snapshot(session: Session) -> dict:
    return {
        "factual_cases": {case.id: (case.content(), case.ready, case.llm_review)
                          for case in session.scalars(select(FactualCase))},
        "references": {reference.case_id: (reference.parent_case_id, reference.corpus_sha256,
                                           reference.case_content_sha256, reference.representations)
                       for reference in session.scalars(select(VerifiedCaseReference))},
        "coverage": {(source.check_id, source.position): (source.citation, source.source_rule_id,
                      source.source_rule_text_sha256, source.source_unavailable, source.module_ids)
                     for source in session.scalars(select(VerifiedCoverageSource))},
        "modules": {module.id: (module.name, module.language, module.program_text, module.verbalizations)
                    for module in session.scalars(select(VerifiedRuleModule))},
        "annotation_items": {item.id: (item.code, item.content_hash) for item in session.scalars(select(ReviewItem))},
    }


def test_cli_previews_applies_and_repeats(app, client, login, fact_pilot_package, tmp_path):
    package_path = tmp_path / "fact-pilot.json"
    package_path.write_text(json.dumps(fact_pilot_package), encoding="utf-8")
    engine = app.extensions["annotation_engine"]
    runner = app.test_cli_runner()
    command = ["apply-fact-verbalization-pilot", str(package_path)]
    expected = {"cases": 2, "case_updates": 2, "l4_bindings_added": 1, "rule_modules_added": 1, "coverage_links_added": 1}
    with Session(engine) as session:
        before = database_snapshot(session)
    preview = runner.invoke(args=command)
    assert preview.exit_code == 0, preview.output
    assert json.loads(preview.output) == expected
    with Session(engine) as session:
        assert database_snapshot(session) == before
    applied = runner.invoke(args=[*command, "--apply"])
    assert applied.exit_code == 0, applied.output
    assert json.loads(applied.output) == expected
    repeated = runner.invoke(args=[*command, "--apply"])
    assert repeated.exit_code == 0, repeated.output
    assert json.loads(repeated.output) == {key: 2 if key == "cases" else 0 for key in expected}
    with Session(engine) as session:
        after = database_snapshot(session)
    assert after["factual_cases"] == before["factual_cases"]
    assert after["annotation_items"] == before["annotation_items"]
    assert after["references"][UNSELECTED_VARIANT] == before["references"][UNSELECTED_VARIANT]
    assert after["coverage"][("check_in", 1)] == before["coverage"][("check_in", 1)]
    assert after["coverage"][COVERAGE_KEY][:-1] == before["coverage"][COVERAGE_KEY][:-1]
    assert after["coverage"][COVERAGE_KEY][-1] == fact_pilot_package["coverage_updates"][0]["module_ids"]
    for row in fact_pilot_package["cases"]:
        before_reference = before["references"][row["case_id"]]
        after_reference = after["references"][row["case_id"]]
        assert after_reference[:-1] == before_reference[:-1] and after_reference[-1] == row["representations"]
    assert all(after["modules"][key] == value for key, value in before["modules"].items())
    assert len(after["modules"]) == len(before["modules"]) + 1

    login("admin")
    page = client.get(f"/admin/cases/{SELECTED_VARIANT}")
    assert page.status_code == 200
    assert "<h3>L4</h3>" in page.text
    assert page.text.count("Check-in was completed at 09:10 local time.") == 2


@pytest.mark.parametrize("change", ["case_content", "archive_hash", "corpus", "snapshot", "coverage", "source"])
def test_drift_rejects_before_mutating_any_records(app, fact_pilot_package, change):
    with Session(app.extensions["annotation_engine"]) as session:
        reference = session.get(VerifiedCaseReference, SELECTED_VARIANT)
        coverage = session.get(VerifiedCoverageSource, COVERAGE_KEY)
        if change == "case_content":
            session.get(FactualCase, SELECTED_VARIANT).facts = "An admin changed the narrative."
        elif change == "archive_hash":
            reference.case_content_sha256 = "0" * 64
        elif change == "corpus":
            reference.corpus_sha256 = "0" * 64
        elif change == "snapshot":
            reference.representations = [{**reference.representations[0], "verbalization": None}]
        elif change == "coverage":
            coverage.module_ids = []
        else:
            session.get(PreparationRule, coverage.source_rule_id).text_hash = "0" * 64
        session.commit()
        before = database_snapshot(session)
        with pytest.raises(Conflict):
            apply_fact_verbalization_pilot(session, fact_pilot_package, apply=True)
        assert database_snapshot(session) == before


@pytest.mark.parametrize("change", ["case_checksum", "existing_scasp_query", "existing_l4_query",
                                    "span", "coverage_removed", "unavailable_source", "wrong_module_name"])
def test_tampered_update_rejects_before_mutating_any_records(app, fact_pilot_package, change):
    package = deepcopy(fact_pilot_package)
    scasp, existing_l4 = package["cases"][0]["representations"]
    coverage = package["coverage_updates"][0]
    if change == "case_checksum":
        package["cases"][0]["case_content_sha256"] = "0" * 64
    elif change == "existing_scasp_query":
        scasp["query"] = "different_query."
    elif change == "existing_l4_query":
        existing_l4["query"] = "differentQuery"
    elif change == "span":
        scasp["verbalization"]["sentences"][0]["code_spans"][0]["end"] += 1
    elif change == "coverage_removed":
        coverage["module_ids"].pop(0)
    elif change == "unavailable_source":
        coverage["position"] = 1
    else:
        package["modules"][0]["name"] = "Unrelated rule"
    package["content_hash"] = package_hash(package)
    with Session(app.extensions["annotation_engine"]) as session:
        before = database_snapshot(session)
        with pytest.raises(ValueError):
            apply_fact_verbalization_pilot(session, package, apply=True)
        assert database_snapshot(session) == before


def test_concurrent_identical_applies_converge(app, fact_pilot_package):
    engine = app.extensions["annotation_engine"]

    def apply_package() -> dict:
        with Session(engine) as session:
            report = apply_fact_verbalization_pilot(session, fact_pilot_package, apply=True)
            session.commit()
            return report

    with ThreadPoolExecutor(max_workers=2) as executor:
        runs = [executor.submit(apply_package), executor.submit(apply_package)]
        results = [run.result(timeout=10) for run in runs]
    assert sorted((result["case_updates"], result["rule_modules_added"], result["coverage_links_added"])
                  for result in results) == [(0, 0, 0), (2, 1, 1)]


def module_rule_verbalization(module: VerifiedRuleModule, role: str) -> dict:
    return {
        "language": module.language, "artifact_role": role, "code_sha256": module.id,
        "clock_origin": None, "template_version": "reviewed-rule", "diagnostics": [],
        "sentences": [{"text": "The rule applies under its recorded conditions.",
                       "code_spans": [{"start": 0, "end": len(module.program_text)}]}],
    }


@pytest.fixture
def expanded_pilot_package(app, fact_pilot_package):
    darpa_module_name = "DARPA LIFT competition rules"
    faa_module_name = "FAA flight operation conditions"
    source_l4_id = fact_pilot_package["modules"][0]["module_id"]
    source_scasp_id = fact_pilot_package["coverage_updates"][0]["expected_module_ids"][0]
    with Session(app.extensions["annotation_engine"]) as session:
        apply_fact_verbalization_pilot(session, fact_pilot_package, apply=True)
        darpa_scasp = session.get(VerifiedRuleModule, source_scasp_id)
        darpa_l4 = session.get(VerifiedRuleModule, source_l4_id)
        archived_l4_id = fact_pilot_package["cases"][0]["representations"][1]["module_ids"][0]
        session.get(VerifiedRuleModule, archived_l4_id).name = "DARPA check-in"
        darpa_scasp.name = darpa_l4.name = darpa_module_name
        darpa_scasp.verbalizations = [module_rule_verbalization(darpa_scasp, "check_in_rule")]
        faa_scasp = installed_module(rule_module("scasp", "landed :- check_in(600).", name=faa_module_name))
        faa_l4 = installed_module(rule_module("l4", "assessLanding evidence MEANS evidence", name=faa_module_name))
        session.add_all([faa_scasp, faa_l4])
        coverage = session.get(VerifiedCoverageSource, COVERAGE_KEY)
        session.add(VerifiedCoverageSource(
            check_id=coverage.check_id, position=2, check_label=coverage.check_label, citation="Numbered rules §5.6",
            source_rule_id=coverage.source_rule_id, source_rule_text_sha256=coverage.source_rule_text_sha256,
            source_unavailable=False, module_ids=[darpa_scasp.id],
        ))
        reference = session.get(VerifiedCaseReference, UNSELECTED_VARIANT)
        scasp = {**reference.representations[0]}
        l4 = {**fact_pilot_package["cases"][1]["representations"][1]}
        for installed, additional, representation_row in ((darpa_scasp, faa_scasp, scasp), (darpa_l4, faa_l4, l4)):
            program = "\n".join([installed.program_text, additional.program_text, representation_row["facts"]])
            representation_row.update(module_ids=[installed.id, additional.id], program=program, sha256=digest(program))
        reference.representations = [scasp]
        package = {
            "schema_version": 2, "corpus_sha256": CORPUS_SHA256,
            "cases": [{"case_id": reference.case_id, "case_content_sha256": reference.case_content_sha256,
                       "expected_representations_sha256": verified_representations_sha256([scasp]),
                       "representations": [scasp, l4]}],
            "coverage_updates": [{"check_id": "check_in", "position": 2, "expected_module_ids": [darpa_scasp.id],
                                  "module_ids": [darpa_scasp.id, darpa_l4.id]}],
            "rule_verbalization_updates": [
                {"module_id": module.id, "expected_verbalizations_sha256": verified_verbalizations_sha256(module.verbalizations),
                 "verbalizations": [*module.verbalizations, module_rule_verbalization(module, artifact_role)]}
                for module, artifact_role in (
                    (darpa_scasp, "check_in_deadline_rule"), (darpa_l4, "check_in_deadline_rule"),
                    (faa_scasp, "remote_id_landing_rule"), (faa_l4, "remote_id_landing_rule"),
                )
            ],
        }
        session.commit()
    return {**package, "content_hash": package_hash(package)}


def test_expanded_cli_preserves_archives_and_labels_rule_verbalizations(app, client, login, expanded_pilot_package, tmp_path):
    package_path = tmp_path / "expanded-pilot.json"
    package_path.write_text(json.dumps(expanded_pilot_package), encoding="utf-8")
    engine = app.extensions["annotation_engine"]
    runner = app.test_cli_runner()
    command = ["apply-fact-verbalization-pilot", str(package_path)]
    expected = {"cases": 1, "case_updates": 1, "l4_bindings_added": 1, "rule_modules_added": 0,
                "coverage_links_added": 1, "rule_verbalizations_added": 4}
    with Session(engine) as session:
        before = database_snapshot(session)
    preview = runner.invoke(args=command)
    assert preview.exit_code == 0, preview.output
    assert json.loads(preview.output) == expected
    with Session(engine) as session:
        assert database_snapshot(session) == before
    applied = runner.invoke(args=[*command, "--apply"])
    assert applied.exit_code == 0, applied.output
    assert json.loads(applied.output) == expected
    repeated = runner.invoke(args=[*command, "--apply"])
    assert repeated.exit_code == 0, repeated.output
    assert json.loads(repeated.output) == {key: 1 if key == "cases" else 0 for key in expected}
    with Session(engine) as session:
        after = database_snapshot(session)
    assert after["factual_cases"] == before["factual_cases"]
    assert after["annotation_items"] == before["annotation_items"]
    assert after["references"][SELECTED_CASE] == before["references"][SELECTED_CASE]
    assert after["coverage"][("check_in", 1)] == before["coverage"][("check_in", 1)]
    assert after["modules"].keys() == before["modules"].keys()
    for update in expanded_pilot_package["rule_verbalization_updates"]:
        module_id = update["module_id"]
        assert after["modules"][module_id][:-1] == before["modules"][module_id][:-1]
        assert after["modules"][module_id][-1] == update["verbalizations"]
    assert after["coverage"][("check_in", 2)][-1] == expanded_pilot_package["coverage_updates"][0]["module_ids"]
    login("admin")
    page = client.get(f"/admin/cases/{UNSELECTED_VARIANT}/code")
    assert page.status_code == 200
    assert page.text.count("<h3>Check-in deadline rule</h3>") == 2
    assert page.text.count("<h3>Remote ID landing rule</h3>") == 2
    assert "<h3>Check-in rule</h3>" in page.text
    for update in expanded_pilot_package["rule_verbalization_updates"]:
        assert f'href="#module-{update["module_id"]}-line-1"' in page.text


@pytest.mark.parametrize("tampering", ["rule_prefix", "span", "wrong_role", "module_order"])
def test_expanded_update_rejects_invalid_artifacts_atomically(app, expanded_pilot_package, tampering):
    package = deepcopy(expanded_pilot_package)
    with Session(app.extensions["annotation_engine"]) as session:
        if tampering == "rule_prefix":
            package["rule_verbalization_updates"][0]["verbalizations"][0]["template_version"] = "different"
        elif tampering == "span":
            package["rule_verbalization_updates"][-1]["verbalizations"][-1]["sentences"][0]["code_spans"][0]["end"] += 1
        elif tampering == "wrong_role":
            package["rule_verbalization_updates"][-1]["verbalizations"][-1]["artifact_role"] = "check_in_deadline_rule"
        else:
            l4 = package["cases"][0]["representations"][1]
            l4["module_ids"].reverse()
            program = "\n".join([*(session.get(VerifiedRuleModule, module_id).program_text
                                    for module_id in l4["module_ids"]), l4["facts"]])
            l4.update(program=program, sha256=digest(program))
        package["content_hash"] = package_hash(package)
        before = database_snapshot(session)
        with pytest.raises(ValueError):
            apply_fact_verbalization_pilot(session, package, apply=True)
        assert database_snapshot(session) == before
