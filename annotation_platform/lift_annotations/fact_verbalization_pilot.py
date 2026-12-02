"""Apply a reviewed factual verbalization update to the existing verified cases."""

import json
from collections import defaultdict
from pathlib import Path
from typing import NotRequired, TypedDict

import click
from flask.cli import with_appcontext
from sqlalchemy import select, text, tuple_
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from .case_import import (
    _exists_with_fields, _hash, _identifier, _read_modules, _references,
    _validate_representations, _validate_verbalization,
)
from .case_references import (
    VerifiedCaseReference, VerifiedCoverageSource, VerifiedRuleModule,
    verified_case_content_hash, verified_representations_sha256, verified_verbalizations_sha256,
)
from .db import get_session
from .models import FactualCase
from .preparation.models import PreparationRule
from .preparation.package import Conflict, fields, integer, package_hash


RULE_VERBALIZATION_MODULES = {
    "check_in_deadline_rule": "DARPA LIFT competition rules",
    "remote_id_landing_rule": "FAA flight operation conditions",
}


class CaseUpdate(TypedDict):
    case_id: str
    case_content_sha256: str
    expected_representations_sha256: str
    representations: list[dict]


class CoverageUpdate(TypedDict):
    check_id: str
    position: int
    expected_module_ids: list[str]
    module_ids: list[str]


class PilotUpdateReport(TypedDict):
    cases: int
    case_updates: int
    l4_bindings_added: int
    rule_modules_added: int
    coverage_links_added: int
    rule_verbalizations_added: NotRequired[int]


def _read_case_updates(rows: object, modules: dict[str, dict], checks: set[str]) -> dict[str, CaseUpdate]:
    if not isinstance(rows, list) or not rows:
        raise ValueError("Provide reviewed case updates.")
    updates = {}
    for row in rows:
        fields(row, "case_id case_content_sha256 expected_representations_sha256 representations", "case update")
        case_id = _identifier(row["case_id"], "case identifier", 64)
        if case_id in updates:
            raise ValueError(f"Duplicate case update for {case_id}.")
        _hash(row["case_content_sha256"], "case content")
        _hash(row["expected_representations_sha256"], "expected representation snapshot")
        representations = row["representations"]
        _validate_representations(representations, modules, checks)
        if [representation["language"] for representation in representations] != ["scasp", "l4"]:
            raise ValueError(f"Case {case_id} needs s(CASP) and L4 representations in that order.")
        scasp, l4 = representations
        for check_key in ("decision_check_ids", "required_check_ids"):
            if scasp[check_key] != l4[check_key]:
                raise ValueError(f"Case {case_id} has different rule coverage across languages.")
        if any(not representation["verbalization"] or representation["verbalization"]["diagnostics"]
               for representation in representations):
            raise ValueError(f"Case {case_id} needs complete fact verbalizations in both languages.")
        updates[case_id] = row
    return updates


def _read_coverage_updates(
    rows: object, cases: dict[str, CaseUpdate], modules: dict[str, dict], pilot_module_ids: set[str],
    *, require_all_modules: bool,
) -> dict[tuple[str, int], CoverageUpdate]:
    if not isinstance(rows, list) or not rows:
        raise ValueError("Provide reviewed coverage link additions.")
    l4_modules_by_check = defaultdict(set)
    for case in cases.values():
        l4 = case["representations"][1]
        for check_id in l4["required_check_ids"]:
            l4_modules_by_check[check_id].update(l4["module_ids"])
    updates = {}
    linked_module_ids = set()
    module_ids = set(modules)
    for row in rows:
        fields(row, "check_id position expected_module_ids module_ids", "coverage link addition")
        check_id = _identifier(row["check_id"], "coverage check identifier", 100)
        position = integer(row["position"], "coverage source position")
        if (check_id, position) in updates:
            raise ValueError(f"Duplicate coverage link addition for {check_id} at position {position}.")
        expected = _references(row["expected_module_ids"], module_ids, "expected coverage modules")
        desired = _references(row["module_ids"], module_ids, "updated coverage modules")
        additions = set(desired[len(expected):])
        source_module_names = {modules[module_id]["name"] for module_id in expected
                               if modules[module_id]["language"] == "scasp"}
        if (desired[:len(expected)] != expected or not additions
                or not additions <= pilot_module_ids & l4_modules_by_check[check_id]
                or any(modules[module_id]["name"] not in source_module_names for module_id in additions)):
            raise ValueError(f"Coverage {check_id} may only append L4 modules used by its pilot cases.")
        updates[check_id, position] = row
        linked_module_ids.update(additions)
    if require_all_modules and linked_module_ids != pilot_module_ids:
        raise ValueError("Each pilot rule module needs a reviewed coverage link.")
    return updates


def _validate_case_binding(
    case: FactualCase | None, reference: VerifiedCaseReference | None, update: CaseUpdate, corpus_sha256: str,
    pilot_module_ids: set[str], pool_counterparts: dict[str, str] | None,
) -> bool:
    case_id = update["case_id"]
    content_sha256 = update["case_content_sha256"]
    if (case is None or reference is None or reference.corpus_sha256 != corpus_sha256
            or reference.case_content_sha256 != content_sha256
            or verified_case_content_hash(case.content()) != content_sha256):
        raise Conflict(f"Case {case_id} is missing or its verified inputs changed.")
    previous = reference.representations
    desired = update["representations"]
    if previous == desired:
        return False
    if verified_representations_sha256(previous) != update["expected_representations_sha256"]:
        raise Conflict(f"The verified representation snapshot for {case_id} changed.")
    desired_by_language = {representation["language"]: representation for representation in desired}
    for representation in previous:
        language = representation["language"]
        existing_code_fields = {key: value for key, value in representation.items() if key != "verbalization"}
        if {key: value for key, value in desired_by_language[language].items() if key != "verbalization"} != existing_code_fields:
            raise Conflict(f"The pilot cannot change existing {language} code or rule coverage for {case_id}.")
    adds_l4_binding = len(previous) == 1
    if adds_l4_binding:
        desired_module_ids = desired_by_language["l4"]["module_ids"]
        if pool_counterparts is None:
            if not set(desired_module_ids) <= pilot_module_ids:
                raise ValueError(f"The new L4 binding for {case_id} must use the pilot rule modules.")
        elif desired_module_ids != [pool_counterparts.get(module_id)
                                    for module_id in desired_by_language["scasp"]["module_ids"]]:
            raise ValueError(f"The new L4 binding for {case_id} must use the ordered installed pool counterparts.")
    return adds_l4_binding


def _installed_pool_counterparts(modules: dict[str, dict]) -> dict[str, str]:
    l4_modules_by_name = defaultdict(list)
    for module_id, module in modules.items():
        if module["language"] == "l4":
            l4_modules_by_name[module["name"]].append(module_id)
    return {module_id: counterparts[0] for module_id, module in modules.items()
            if module["language"] == "scasp" and len(counterparts := l4_modules_by_name[module["name"]]) == 1}


def _rule_verbalization_changes(session: Session, rows: object, *, apply: bool) -> list[tuple[VerifiedRuleModule, list[dict]]]:
    if not isinstance(rows, list) or len(rows) != 4:
        raise ValueError("Provide both language bindings for the two reviewed rule verbalizations.")
    updates = {}
    for row in rows:
        fields(row, "module_id expected_verbalizations_sha256 verbalizations", "rule verbalization update")
        module_id = _hash(row["module_id"], "rule module identifier")
        if module_id in updates:
            raise ValueError(f"Duplicate rule verbalization update for module {module_id}.")
        updates[module_id] = row
    query = select(VerifiedRuleModule).where(VerifiedRuleModule.id.in_(updates)).order_by(VerifiedRuleModule.id)
    modules = {module.id: module for module in session.scalars(query.with_for_update() if apply else query)}
    changes = []
    reviewed_roles = set()
    for module_id, update in updates.items():
        module = modules.get(module_id)
        if module is None:
            raise Conflict(f"Rule module {module_id} is unavailable.")
        desired = update["verbalizations"]
        expected = _hash(update["expected_verbalizations_sha256"], "expected rule verbalization snapshot")
        if not isinstance(desired, list) or not desired or verified_verbalizations_sha256(desired[:-1]) != expected:
            raise ValueError(f"Rule verbalization update for {module.name} must append one artifact.")
        example = desired[-1]
        role = example.get("artifact_role") if isinstance(example, dict) else None
        if (not isinstance(role, str) or RULE_VERBALIZATION_MODULES.get(role) != module.name
                or (module.language, role) in reviewed_roles):
            raise ValueError(f"Invalid rule verbalization role for {module.name}.")
        _validate_verbalization(example, module.program_text, module.language, role)
        if example["diagnostics"] or any(item["artifact_role"] == role for item in desired[:-1]):
            raise ValueError(f"Provide one complete new {role} verbalization for {module.name}.")
        reviewed_roles.add((module.language, role))
        if module.verbalizations == desired:
            continue
        if module.verbalizations != desired[:-1]:
            raise Conflict(f"The verified rule verbalizations for {module.name} changed.")
        changes.append((module, desired))
    return changes


def apply_fact_verbalization_pilot(
    session: Session, package: dict, *, apply: bool = False,
) -> PilotUpdateReport:
    version = package.get("schema_version") if isinstance(package, dict) else None
    if type(version) is not int or version not in {1, 2}:
        raise ValueError("Unsupported fact verbalization pilot package version.")
    payload_field = "modules" if version == 1 else "rule_verbalization_updates"
    fields(package, f"schema_version corpus_sha256 cases coverage_updates {payload_field} content_hash",
           "fact verbalization pilot")
    if package["content_hash"] != package_hash(package):
        raise ValueError("The fact verbalization pilot package checksum does not match.")
    corpus_sha256 = _hash(package["corpus_sha256"], "verified corpus")
    pilot_modules = _read_modules(package["modules"]) if version == 1 else {}
    if any(module["language"] != "l4" or module["verbalizations"] for module in pilot_modules.values()):
        raise ValueError("Pilot modules must be L4 code without new rule verbalizations.")

    modules = {module.id: {"language": module.language, "name": module.name, "program_text": module.program_text}
               for module in session.scalars(select(VerifiedRuleModule))} | pilot_modules
    checks = set(session.scalars(select(VerifiedCoverageSource.check_id).distinct()))
    case_updates = _read_case_updates(package["cases"], modules, checks)
    pool_counterparts = _installed_pool_counterparts(modules) if version == 2 else None
    pilot_module_ids = set(pool_counterparts.values()) if pool_counterparts is not None else set(pilot_modules)
    coverage_updates = _read_coverage_updates(
        package["coverage_updates"], case_updates, modules, pilot_module_ids, require_all_modules=version == 1,
    )

    case_query = select(FactualCase).where(FactualCase.id.in_(case_updates)).order_by(FactualCase.id)
    reference_query = (select(VerifiedCaseReference).where(VerifiedCaseReference.case_id.in_(case_updates))
                       .order_by(VerifiedCaseReference.case_id))
    coverage_key = tuple_(VerifiedCoverageSource.check_id, VerifiedCoverageSource.position)
    coverage_query = select(VerifiedCoverageSource).where(coverage_key.in_(coverage_updates)).order_by(
        VerifiedCoverageSource.check_id, VerifiedCoverageSource.position)
    cases = {case.id: case for case in session.scalars(case_query.with_for_update() if apply else case_query)}
    references = {ref.case_id: ref for ref in session.scalars(reference_query.with_for_update() if apply else reference_query)}
    coverage_sources = {(source.check_id, source.position): source for source in session.scalars(
        coverage_query.with_for_update() if apply else coverage_query)}
    # An identical apply may have completed while this transaction waited for the row locks.
    installed_modules = {module.id: module for module in session.scalars(
        select(VerifiedRuleModule).where(VerifiedRuleModule.id.in_(pilot_modules)))} if pilot_modules else {}
    new_modules = [module for identifier, module in pilot_modules.items()
                   if not _exists_with_fields(installed_modules.get(identifier), module, f"Rule module {identifier}")]
    report = PilotUpdateReport(cases=len(case_updates), case_updates=0, l4_bindings_added=0,
                               rule_modules_added=len(new_modules), coverage_links_added=0)
    changed_references = []
    for case_id, update in case_updates.items():
        reference = references.get(case_id)
        report["l4_bindings_added"] += int(_validate_case_binding(
            cases.get(case_id), reference, update, corpus_sha256, pilot_module_ids, pool_counterparts))
        if reference is not None and reference.representations != update["representations"]:
            changed_references.append((reference, update["representations"]))
    report["case_updates"] = len(changed_references)

    rule_ids = {source.source_rule_id for source in coverage_sources.values() if not source.source_unavailable}
    rule_hashes = dict(session.execute(
        select(PreparationRule.id, PreparationRule.text_hash).where(PreparationRule.id.in_(rule_ids))).all())
    changed_sources = []
    for key, update in coverage_updates.items():
        source = coverage_sources.get(key)
        if (source is None or source.source_unavailable
                or rule_hashes.get(source.source_rule_id) != source.source_rule_text_sha256):
            raise Conflict(f"Coverage source {key[0]} at position {key[1]} is unavailable or changed.")
        if source.module_ids == update["module_ids"]:
            continue
        if source.module_ids != update["expected_module_ids"]:
            raise Conflict(f"Coverage links for {source.citation} changed.")
        changed_sources.append((source, update["module_ids"]))
        report["coverage_links_added"] += len(update["module_ids"]) - len(source.module_ids)

    rule_verbalization_changes = []
    if version == 2:
        rule_verbalization_changes = _rule_verbalization_changes(session, package["rule_verbalization_updates"], apply=apply)
        report["rule_verbalizations_added"] = len(rule_verbalization_changes)
    if apply:
        session.add_all(VerifiedRuleModule(**module) for module in new_modules)
        for reference, representations in changed_references:
            reference.representations = representations
        for source, module_ids in changed_sources:
            source.module_ids = module_ids
        for module, verbalizations in rule_verbalization_changes:
            module.verbalizations = verbalizations
        session.flush()
    return report


@click.command("apply-fact-verbalization-pilot")
@click.argument("package_path", type=click.Path(exists=True, dir_okay=False, path_type=Path))
@click.option("--apply", is_flag=True, help="Apply the reviewed pilot update in one transaction.")
@with_appcontext
def apply_fact_verbalization_pilot_command(package_path: Path, apply: bool) -> None:
    session = get_session()
    try:
        package = json.loads(package_path.read_text(encoding="utf-8"))
        if not apply:
            session.execute(text("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY"))
        report = apply_fact_verbalization_pilot(session, package, apply=apply)
        if apply:
            session.commit()
        else:
            session.rollback()
    except (OSError, ValueError, TypeError, KeyError, IntegrityError) as error:
        session.rollback()
        message = "Another update changed the records. Retry the preview." if isinstance(error, IntegrityError) else str(error)
        raise click.ClickException(message) from error
    click.echo(json.dumps(report, ensure_ascii=False, sort_keys=True))
