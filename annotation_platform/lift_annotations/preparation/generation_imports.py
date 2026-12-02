"""Preview/import generated unit drafts using existing locks and save history."""

from collections import Counter

from sqlalchemy import select

from ..admin_actions import audit
from ..models import AuditEvent
from .actions import lock_rule, rule_query, save_code
from .data import code_data
from .config import LANGUAGES
from .models import PreparationDataset, PreparationRule
from .package import PreparationError, digest, integer, package_hash, string


def validate_generation_package(package):
    if (not isinstance(package, dict) or package.get("schema_version") != 1
            or package.get("kind") != "unit_code_generation"
            or package.get("content_hash") != package_hash(package)):
        raise PreparationError("Invalid generated-code package or content hash.")
    entries = package.get("entries")
    if not isinstance(entries, list) or len(entries) > 10000:
        raise PreparationError("Invalid generated-code entries.")
    seen = set()
    for entry in entries:
        key = entry["unit_id"], entry["language"]
        if key in seen or entry["language"] not in LANGUAGES:
            raise PreparationError("Duplicate or invalid generated-code target.")
        seen.add(key)
        string(entry["code_text"], "generated code")
        if digest(entry["code_text"]) != entry["code_hash"]:
            raise PreparationError("Generated code changed after validation.")
        for field in ("rule_revision", "unit_revision", "prior_code_revision", "start", "end"):
            integer(entry[field], field)
        provenance = entry["provenance"]
        if (provenance["manifest_hash"] != package["manifest_hash"]
                or provenance["response_hash"] != entry["code_hash"]
                or provenance["syntax"] != "passed" or provenance["runtime"] == "failed"
                or provenance["dependencies"] == "missing_library"):
            raise PreparationError("Generated code lacks matching native validation.")
    return entries


def existing_import(session, entry):
    return session.scalar(select(AuditEvent.id).where(
        AuditEvent.action == "preparation_code_imported",
        AuditEvent.payload["id"].as_string() == entry["unit_id"],
        AuditEvent.payload["after"]["language"].as_string() == entry["language"],
        AuditEvent.payload["after"]["generation"]["manifest_hash"].as_string() == entry["provenance"]["manifest_hash"],
        AuditEvent.payload["after"]["generation"]["response_hash"].as_string() == entry["code_hash"],
    ).limit(1)) is not None


def import_unit_code_package(session, actor, package, *, apply=False):
    """One caller-owned transaction; dry-run reads never lock or mutate rows."""
    entries = validate_generation_package(package)
    identifiers = sorted({entry["rule_id"] for entry in entries})
    if apply:
        # Same global rule/slot/draft lock order as the interactive editors.
        rules = {}
        for identifier in identifiers:
            if session.get(PreparationRule, identifier) is not None:
                rules[identifier] = lock_rule(session, identifier)
    else:
        rules = {rule.id: rule for rule in session.scalars(rule_query().where(
            PreparationRule.id.in_(identifiers)))}
    datasets = {row.id: row for row in session.scalars(select(PreparationDataset))}
    expected_datasets = {row["id"]: row["content_hash"] for row in package["datasets"]}
    rows = []
    for entry in entries:
        rule = rules.get(entry["rule_id"])
        unit = next((unit for unit in rule.units if unit.id == entry["unit_id"]), None) if rule else None
        before = code_data(unit, entry["language"]) if unit else None
        reason = None
        if unit is None:
            reason = "missing_unit"
        elif rule.superseded_by_id is not None or rule.disposition != "included" or not unit.active:
            reason = "inactive_excluded_or_superseded"
        elif (rule.dataset_id != entry["dataset_id"]
              or datasets[rule.dataset_id].content_hash != expected_datasets.get(rule.dataset_id)
              or rule.source != entry["source"]
              or rule.revision != entry["rule_revision"] or rule.text_hash != entry["rule_text_hash"]
              or unit.revision != entry["unit_revision"] or unit.start != entry["start"] or unit.end != entry["end"]
              or digest(rule.text[unit.start:unit.end]) != entry["unit_text_hash"]):
            reason = "source_or_unit_changed"
        imported = unit is not None and existing_import(session, entry)
        if reason is None and imported:
            status = "already_imported" if before["code_hash"] == entry["code_hash"] else "already_imported_then_edited"
        else:
            if reason is None and (before["code_text"] != "" or before["revision"] != entry["prior_code_revision"]
                                   or before["code_hash"] != entry["prior_code_hash"]):
                reason = "code_changed_or_nonempty"
            status = "conflict" if reason else "eligible"
        if status == "eligible" and apply:
            save_code(session, actor, unit.id, entry["language"], {
                "unit_revision": unit.revision, "revision": before["revision"], "code_text": entry["code_text"]})
            audit(session, actor, "preparation_code_imported", "preparation_unit", unit.id,
                  before={"language": entry["language"], "revision": before["revision"], "code_hash": before["code_hash"]},
                  after={"language": entry["language"], "code_hash": entry["code_hash"],
                         "package_hash": package["content_hash"], "generation": entry["provenance"]})
            session.flush()
            status = "imported"
        rows.append({"unit_id": entry["unit_id"], "language": entry["language"],
                     "status": status, "reason": reason, "code_hash": entry["code_hash"]})
    return {"run_id": package["run_id"], "package_hash": package["content_hash"], "applied": apply,
            "counts": dict(Counter(row["status"] for row in rows)), "targets": rows}
