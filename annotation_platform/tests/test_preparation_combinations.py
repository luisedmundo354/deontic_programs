"""Exact source combinations, preservation, replay, and conflicting saved work."""
import copy
import json
from concurrent.futures import ThreadPoolExecutor

import pytest
from sqlalchemy import func, select, text
from sqlalchemy.orm import Session

from lift_annotations.models import AuditEvent
from lift_annotations.preparation.actions import get_rule, rule_query, save_code, save_units
from lift_annotations.preparation.combination_manifest import json_digest, original_state, validate_manifest
from lift_annotations.preparation.combinations import combine_rules
from lift_annotations.preparation.data import rule_data
from lift_annotations.preparation.models import PreparationRule, PreparationUnit, RuleEncodingLink
from lift_annotations.preparation.package import Conflict, PreparationError, import_package, stable_id


def refresh_manifest(session, manifest):
    for group in manifest["groups"]:
        for component in group["components"]:
            rule = get_rule(session, component["rule_id"])
            component["state_hash"] = json_digest(original_state(rule))
    manifest["content_hash"] = json_digest({key: value for key, value in manifest.items() if key != "content_hash"})


def test_dry_run_is_read_only_and_apply_preserves_originals(app, combination_manifest):
    engine = app.extensions["annotation_engine"]
    group = combination_manifest["groups"][0]
    with Session(engine) as session:
        before = {row.id: original_state(row) for row in session.scalars(rule_query())}
        events_before = session.scalar(select(func.count()).select_from(AuditEvent))
    with Session(engine) as session:
        session.execute(text("SET TRANSACTION READ ONLY"))
        assert combine_rules(session, None, combination_manifest)["status"] == "validated"
        session.commit()
    with Session(engine) as session:
        assert session.scalar(select(func.count()).select_from(AuditEvent)) == events_before
        assert combine_rules(session, None, combination_manifest, apply=True)["status"] == "applied"
        session.commit()
        combined = get_rule(session, group["rule_id"])
        assert combined.text == "\n\n".join(before[row["rule_id"]]["text"] for row in group["components"])
        assert len(combined.units) == 1
        assert (combined.units[0].active, combined.units[0].start, combined.units[0].end) == (True, 0, len(combined.text))
        assert combined.source["provision_research_ids"] == [1, 2]
        assert "provision_research_id" not in combined.source
        for component in group["components"]:
            original = get_rule(session, component["rule_id"])
            preserved = original_state(original)
            assert original.superseded_by_id == combined.id
            assert preserved["revision"] == before[original.id]["revision"] + 1
            preserved["revision"] -= 1
            assert preserved == before[original.id]
            assert combined.text[component["start"]:component["end"]] == original.text
        assert session.scalar(select(func.count()).select_from(AuditEvent)) == events_before + 3


def test_replay_preserves_later_manual_splits_and_code(app, combination_manifest):
    with Session(app.extensions["annotation_engine"]) as session:
        combine_rules(session, None, combination_manifest, apply=True)
        session.commit()
        combined = get_rule(session, combination_manifest["groups"][0]["rule_id"])
        data = rule_data(combined)
        first_end = combination_manifest["groups"][0]["components"][0]["end"]
        data = {key: data[key] for key in ("revision", "text_hash", "disposition", "disposition_reason", "units")}
        data["units"] = [{key: row[key] for key in ("slot", "active", "start", "end")} for row in data["units"]]
        data["units"][0]["end"] = first_end
        data["units"][1].update(active=True, start=first_end + 2, end=len(combined.text))
        save_units(session, None, combined.id, data)
        save_code(session, None, stable_id(combined.id, 1), "l4", {
            "unit_revision": 1, "revision": 0, "code_text": "\nSaved 🛩️ code\r\n",
        })
        session.commit()
        before = original_state(get_rule(session, combined.id))
        count = session.scalar(select(func.count()).select_from(AuditEvent))
        assert combine_rules(session, None, combination_manifest, apply=True)["status"] == "already_applied"
        session.commit()
        assert original_state(get_rule(session, combined.id)) == before
        assert session.scalar(select(func.count()).select_from(AuditEvent)) == count
        assert session.scalar(select(func.count()).select_from(PreparationRule)) == 3


@pytest.mark.parametrize("change", ["decision", "units", "code", "text"])
def test_new_saved_work_rejects_stale_manifest(app, combination_manifest, change):
    with Session(app.extensions["annotation_engine"]) as session:
        original = get_rule(session, combination_manifest["groups"][0]["components"][0]["rule_id"])
        if change == "decision":
            original.disposition_reason = "New research note"
        elif change == "units":
            original.units[0].end -= 1
        elif change == "code":
            save_code(session, None, original.units[0].id, "scasp", {
                "unit_revision": 0, "revision": 0, "code_text": "new_saved_code.",
            })
        else:
            original.text += " Changed."
        session.commit()
        with pytest.raises(Conflict):
            combine_rules(session, None, combination_manifest, apply=True)
        session.rollback()
        assert session.scalar(select(func.count()).select_from(PreparationRule)) == 2
        assert not session.scalar(select(PreparationRule.id).where(PreparationRule.superseded_by_id.is_not(None)))


@pytest.mark.parametrize("change", ["manifest_hash", "overlap", "offset", "identity", "separator"])
def test_invalid_manifest_is_rejected(combination_manifest, change):
    manifest = copy.deepcopy(combination_manifest)
    group = manifest["groups"][0]
    if change == "manifest_hash":
        group["heading"] += " changed"
    elif change == "overlap":
        group["components"][1]["rule_id"] = group["components"][0]["rule_id"]
    elif change == "offset":
        group["components"][1]["start"] += 1
    elif change == "identity":
        group["rule_id"] = "unexpected-id"
    else:
        manifest["separator"] = " "
    if change != "manifest_hash":
        manifest["content_hash"] = json_digest({key: value for key, value in manifest.items() if key != "content_hash"})
    with pytest.raises(PreparationError):
        validate_manifest(manifest)


def test_references_are_rebased_without_changing_original_modules(app, combination_manifest):
    with Session(app.extensions["annotation_engine"]) as session:
        first, second = [get_rule(session, row["rule_id"]) for row in combination_manifest["groups"][0]["components"]]
        reference = first.references[0].reference
        code_before = reference.program_text
        session.add(RuleEncodingLink(rule_id=second.id, reference_id=reference.id, role="support",
                                     source_spans=[{"start": 0, "end": 2, "quote": "An"}]))
        session.commit()
        session.expire_all()
        refresh_manifest(session, combination_manifest)
        combine_rules(session, None, combination_manifest, apply=True)
        session.commit()
        combined = get_rule(session, combination_manifest["groups"][0]["rule_id"])
        assert len(combined.references) == 1 and combined.references[0].role == "substantive"
        assert len(combined.references[0].source_spans) == 2
        for span in combined.references[0].source_spans:
            assert combined.text[span["start"]:span["end"]] == span["quote"]
        assert combined.references[0].reference.program_text == code_before


def test_original_import_replay_preserves_combination(app, combination_manifest, source_package):
    with Session(app.extensions["annotation_engine"]) as session:
        combine_rules(session, None, combination_manifest, apply=True)
        session.commit()
        assert not import_package(session, None, source_package)[1]
        session.commit()
        assert session.scalar(select(func.count()).select_from(PreparationRule)) == 3


def test_concurrent_application_serializes_and_creates_one_combination(app, combination_manifest):
    def apply_manifest():
        with Session(app.extensions["annotation_engine"]) as session:
            status = combine_rules(session, None, combination_manifest, apply=True)["status"]
            session.commit()
            return status

    with ThreadPoolExecutor(max_workers=2) as executor:
        results = list(executor.map(lambda _: apply_manifest(), range(2)))
    assert sorted(results) == ["already_applied", "applied"]


def test_command_dry_run_apply_and_replay(app, combination_manifest, tmp_path):
    path = tmp_path / "reviewed-manifest.json"
    path.write_text(json.dumps(combination_manifest))
    runner = app.test_cli_runner()
    for arguments, status in (([], "validated"), (["--apply"], "applied"), (["--apply"], "already_applied")):
        result = runner.invoke(args=["combine-rules", str(path), *arguments])
        assert result.exit_code == 0, result.output
        assert json.loads(result.output)["status"] == status


def test_failed_later_group_does_not_apply_earlier_group(app, combination_manifest):
    manifest = copy.deepcopy(combination_manifest)
    with Session(app.extensions["annotation_engine"]) as session:
        first = manifest["groups"][0]
        second = copy.deepcopy(first)
        second["key"] = "B"
        second["position"] = 2
        second["rule_id"] = stable_id(manifest["dataset_id"], "combination", manifest["key"], "B")
        for index, component in enumerate(second["components"]):
            original = get_rule(session, component["rule_id"])
            new = PreparationRule(
                id=stable_id(original.id, "second-group"), dataset_id=original.dataset_id,
                external_key=original.external_key + "-second", source_key=original.source_key,
                source=original.source, section_key=original.section_key, heading=original.heading,
                position=2 + index, text=original.text, text_hash=original.text_hash,
            )
            session.add(new)
            session.flush()
            component["rule_id"] = new.id
        session.commit()
        manifest["groups"].append(second)
        refresh_manifest(session, manifest)
        last = get_rule(session, second["components"][-1]["rule_id"])
        last.disposition_reason = "Saved after review"
        session.commit()
        with pytest.raises(Conflict):
            combine_rules(session, None, manifest, apply=True)
        session.commit()
        assert session.scalar(select(func.count()).select_from(PreparationRule)) == 4
        assert not session.get(PreparationRule, first["rule_id"])
        assert not session.scalar(select(PreparationRule.id).where(PreparationRule.superseded_by_id.is_not(None)))
