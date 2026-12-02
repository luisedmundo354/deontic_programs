"""Read-only previews, concurrent edits, atomic saves and exact repeated imports."""
from copy import deepcopy
from concurrent.futures import ThreadPoolExecutor
import json

import pytest
from sqlalchemy import func, select, text
from sqlalchemy.orm import Session

from lift_annotations.models import AuditEvent
from lift_annotations.preparation import generation_imports as imports
from lift_annotations.preparation.actions import get_rule, save_code, save_units
from lift_annotations.preparation.data import code_data, rule_data
from lift_annotations.preparation.models import PreparationDataset, UnitCodeDraft
from lift_annotations.preparation.package import PreparationError, digest, package_hash


def package_for(session, rule_id):
    rule = get_rule(session, rule_id)
    dataset = session.get(PreparationDataset, rule.dataset_id)
    package = {"schema_version": 1, "kind": "unit_code_generation", "run_id": "fixture",
               "manifest_hash": "a" * 64, "datasets": [{"id": dataset.id, "content_hash": dataset.content_hash}],
               "entries": []}
    for unit in rule.units:
        if not unit.active:
            continue
        for language in ("l4", "scasp"):
            before = code_data(unit, language)
            code = f"\n% 🛩️ {language}\r\nallowed(flight).\r\n"
            package["entries"].append({"unit_id": unit.id, "rule_id": rule.id, "dataset_id": dataset.id,
                "rule_revision": rule.revision, "rule_text_hash": rule.text_hash,
                "unit_revision": unit.revision, "start": unit.start, "end": unit.end,
                "unit_text_hash": digest(rule.text[unit.start:unit.end]), "source": rule.source,
                "language": language, "prior_code_revision": before["revision"],
                "prior_code_hash": before["code_hash"], "code_text": code, "code_hash": digest(code),
                "provenance": {"manifest_hash": "a" * 64, "response_hash": digest(code),
                               "syntax": "passed", "runtime": "not_performed", "dependencies": "unspecified"}})
    package["content_hash"] = package_hash(package)
    return package


@pytest.fixture
def generated_package(app, prepared):
    with Session(app.extensions["annotation_engine"]) as session:
        return package_for(session, prepared["rule"])


def test_preview_is_read_only_and_both_languages_import_exactly(app, prepared, generated_package):
    engine = app.extensions["annotation_engine"]
    with Session(engine) as session:
        before_events = session.scalar(select(func.count()).select_from(AuditEvent))
    with Session(engine) as session:
        session.execute(text("SET TRANSACTION READ ONLY"))
        assert imports.import_unit_code_package(session, None, generated_package)["counts"] == {"eligible": 2}
        session.commit()
    with Session(engine) as session:
        assert session.scalar(select(func.count()).select_from(AuditEvent)) == before_events
        assert session.scalar(select(func.count()).select_from(UnitCodeDraft)) == 0
        report = imports.import_unit_code_package(session, None, generated_package, apply=True)
        assert report["counts"] == {"imported": 2}
        session.commit()
        for entry in generated_package["entries"]:
            draft = session.scalar(select(UnitCodeDraft).where(UnitCodeDraft.unit_id == entry["unit_id"],
                                                              UnitCodeDraft.language == entry["language"]))
            assert draft.code_text == entry["code_text"]
            assert draft.code_hash == entry["code_hash"]
            assert draft.revision == 1
            assert draft.verbalization_text is None and draft.generator_version is None
        event_count = session.scalar(select(func.count()).select_from(AuditEvent))
        assert imports.import_unit_code_package(session, None, generated_package, apply=True)["counts"] == {"already_imported": 2}
        session.commit()
        assert session.scalar(select(func.count()).select_from(AuditEvent)) == event_count


def test_manual_edit_preserved_and_other_language_imports(app, prepared, generated_package):
    with Session(app.extensions["annotation_engine"]) as session:
        save_code(session, None, prepared["unit"], "l4", {"unit_revision": 0, "revision": 0, "code_text": "human edit"})
        session.commit()
        report = imports.import_unit_code_package(session, None, generated_package, apply=True)
        session.commit()
        assert report["counts"] == {"conflict": 1, "imported": 1}
        assert code_data(get_rule(session, prepared["rule"]).units[0], "l4")["code_text"] == "human edit"


@pytest.mark.parametrize("change", ["unit", "source", "exclusion", "supersession"])
def test_stale_state_is_skipped_without_mutation(app, prepared, generated_package, change):
    with Session(app.extensions["annotation_engine"]) as session:
        rule = get_rule(session, prepared["rule"])
        if change == "unit":
            rule.units[0].revision += 1
        elif change == "source":
            rule.revision += 1
        elif change == "exclusion":
            rule.disposition, rule.disposition_reason = "excluded", "Human decision"
        else:
            from lift_annotations.preparation.models import PreparationRule
            other = session.scalar(select(PreparationRule).where(PreparationRule.id != rule.id))
            rule.superseded_by_id = other.id
        session.commit()
        assert imports.import_unit_code_package(session, None, generated_package, apply=True)["counts"] == {"conflict": 2}
        session.commit()
        assert session.scalar(select(func.count()).select_from(UnitCodeDraft)) == 0


def test_reimport_preserves_later_human_edit(app, prepared, generated_package):
    with Session(app.extensions["annotation_engine"]) as session:
        imports.import_unit_code_package(session, None, generated_package, apply=True)
        session.commit()
        save_code(session, None, prepared["unit"], "l4", {"unit_revision": 0, "revision": 1, "code_text": "later edit"})
        session.commit()
        report = imports.import_unit_code_package(session, None, generated_package, apply=True)
        session.commit()
        assert report["counts"] == {"already_imported_then_edited": 1, "already_imported": 1}
        assert code_data(get_rule(session, prepared["rule"]).units[0], "l4")["code_text"] == "later edit"


def test_later_save_failure_rolls_back_earlier_save(app, generated_package, monkeypatch):
    original_save = imports.save_code
    def fail_second(session, actor, unit_id, language, data):
        if language == "scasp":
            raise PreparationError("Synthetic failure")
        return original_save(session, actor, unit_id, language, data)
    monkeypatch.setattr(imports, "save_code", fail_second)
    with Session(app.extensions["annotation_engine"]) as session:
        with pytest.raises(PreparationError):
            imports.import_unit_code_package(session, None, generated_package, apply=True)
        session.rollback()
        assert session.scalar(select(func.count()).select_from(UnitCodeDraft)) == 0


def test_sibling_units_do_not_invalidate_each_others_imports(app, prepared):
    with Session(app.extensions["annotation_engine"]) as session:
        rule = get_rule(session, prepared["rule"])
        data = {key: value for key, value in rule_data(rule).items() if key != "id"}
        data["units"] = [{key: unit[key] for key in ("slot", "active", "start", "end")} for unit in data["units"]]
        data["units"][0]["end"] = 7
        data["units"][1].update(active=True, start=7, end=len(rule.text))
        save_units(session, None, rule.id, data)
        session.commit()
        package = package_for(session, rule.id)
        assert imports.import_unit_code_package(session, None, package, apply=True)["counts"] == {"imported": 4}
        session.commit()


def test_concurrent_imports_are_idempotent(app, generated_package):
    def perform():
        with Session(app.extensions["annotation_engine"]) as session:
            result = imports.import_unit_code_package(session, None, generated_package, apply=True)
            session.commit()
            return result["counts"]
    with ThreadPoolExecutor(max_workers=2) as executor:
        results = list(executor.map(lambda _: perform(), range(2)))
    assert {tuple(result.items()) for result in results} == {
        (("imported", 2),), (("already_imported", 2),)}


def test_command_preview_apply_and_replay(app, generated_package, tmp_path):
    path = tmp_path / "generated.json"
    path.write_text(json.dumps(generated_package))
    runner = app.test_cli_runner()
    for extra, expected in (([], "eligible"), (["--apply"], "imported"), (["--apply"], "already_imported")):
        result = runner.invoke(args=["import-unit-code", str(path), *extra])
        assert result.exit_code == 0, result.output
        assert json.loads(result.output)["counts"] == {expected: 2}


def test_hash_and_failed_native_checks_are_rejected_before_writes(app, generated_package):
    changed = deepcopy(generated_package)
    changed["entries"][0]["code_text"] = "changed"
    changed["content_hash"] = package_hash(changed)
    with Session(app.extensions["annotation_engine"]) as session:
        with pytest.raises(PreparationError):
            imports.import_unit_code_package(session, None, changed, apply=True)
        changed = deepcopy(generated_package)
        changed["entries"][0]["provenance"]["syntax"] = "failed"
        changed["content_hash"] = package_hash(changed)
        with pytest.raises(PreparationError):
            imports.import_unit_code_package(session, None, changed, apply=True)
        assert session.scalar(select(func.count()).select_from(UnitCodeDraft)) == 0
