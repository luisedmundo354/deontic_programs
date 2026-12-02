"""Validate and atomically import a reviewed LIFT case and source package."""

import re
from pathlib import Path
import json
from typing import TypedDict

import click
from flask.cli import with_appcontext
from sqlalchemy import select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from .case_references import (
    VerifiedCaseReference, VerifiedCoverageSource, VerifiedRuleModule, verified_case_content_hash,
)
from .case_validation import validate_case_content, validate_case_judgment
from .db import get_session
from .models import FactualCase
from .preparation.models import PreparationDataset, PreparationRule
from .preparation.package import Conflict, digest, fields, import_package, package_hash, stable_id, string, validate_package


class ReviewedImport(TypedDict):
    corpus_sha256: str
    cases: dict[str, dict]
    modules: dict[str, dict]
    coverage_sources: list[dict]
    supplemental_rule_hashes: dict[str, str]


def _hash(value: object, label: str) -> str:
    if not isinstance(value, str) or not re.fullmatch(r"[a-f0-9]{64}", value):
        raise ValueError(f"Invalid {label} SHA-256.")
    return value


def _identifier(value: object, label: str, limit: int) -> str:
    if not isinstance(value, str) or len(value) > limit or not re.fullmatch(r"[a-z][a-z0-9_-]*", value):
        raise ValueError(f"Invalid {label}.")
    return value


def _references(values: object, available: set[str], label: str, *, required: bool = False) -> list[str]:
    if (not isinstance(values, list) or any(not isinstance(value, str) for value in values)
            or len(set(values)) != len(values) or not set(values) <= available or (required and not values)):
        raise ValueError(f"Invalid {label} references.")
    return values


def _validate_verbalization(example: object, code: str, language: str, role: str) -> None:
    fields(example, "language artifact_role code_sha256 template_version clock_origin sentences diagnostics", "verbalization")
    if example["language"] != language or example["artifact_role"] != role or example["code_sha256"] != digest(code):
        raise ValueError("Verbalization is not bound to its reviewed source code.")
    string(example["template_version"], "template version", limit=80)
    origin = example["clock_origin"]
    if role == "facts":
        if not isinstance(origin, str) or not re.fullmatch(r"(?:[01]\d|2[0-3]):[0-5]\d", origin):
            raise ValueError("A fact verbalization needs its verified clock origin.")
    elif origin is not None:
        raise ValueError("Rule verbalizations do not use a case clock.")
    if not isinstance(example["diagnostics"], list) or any(
        not isinstance(diagnostic, str) for diagnostic in example["diagnostics"]
    ):
        raise ValueError("Invalid verbalization diagnostics.")
    if not isinstance(example["sentences"], list) or not example["sentences"]:
        raise ValueError("Provide at least one reviewed sentence.")
    for sentence in example["sentences"]:
        fields(sentence, "text code_spans", "verbalized sentence")
        string(sentence["text"], "verbalized sentence")
        if not isinstance(sentence["code_spans"], list) or not sentence["code_spans"]:
            raise ValueError("A verbalized sentence needs its code span.")
        for span in sentence["code_spans"]:
            fields(span, "start end", "verbalization code span")
            start, end = span["start"], span["end"]
            if type(start) is not int or type(end) is not int or not 0 <= start < end <= len(code):
                raise ValueError("A verbalization span is outside its reviewed code.")


def _read_modules(rows: object) -> dict[str, dict]:
    if not isinstance(rows, list) or not rows:
        raise ValueError("Provide reviewed rule modules.")
    modules = {}
    for row in rows:
        fields(row, "module_id name language program_text code_sha256 verbalizations", "rule module")
        content = string(row["program_text"], "rule module code")
        module_id = _hash(row["module_id"], "rule module identifier")
        if (module_id in modules or row["code_sha256"] != module_id or digest(content) != module_id
                or row["language"] not in {"scasp", "l4"} or not isinstance(row["verbalizations"], list)):
            raise ValueError("Invalid reviewed rule module.")
        for example in row["verbalizations"]:
            _validate_verbalization(example, content, row["language"], "check_in_rule")
        modules[module_id] = {
            "id": module_id, "name": string(row["name"], "module name", limit=150), "language": row["language"],
            "program_text": content, "verbalizations": row["verbalizations"],
        }
    return modules


def _read_coverage(checks: object, module_ids: set[str]) -> list[dict]:
    if not isinstance(checks, dict) or not checks:
        raise ValueError("Provide reviewed case coverage.")
    sources = []
    for check_id, check in sorted(checks.items()):
        _identifier(check_id, "coverage check", 100)
        fields(check, "label citations", "coverage check")
        label = string(check["label"], "coverage label", limit=200)
        if not isinstance(check["citations"], list) or not check["citations"]:
            raise ValueError(f"Coverage check {check_id} needs citations.")
        seen = set()
        for position, row in enumerate(check["citations"]):
            fields(row, "citation source_rule_id source_rule_text_sha256 module_ids source_unavailable", "coverage source")
            citation = string(row["citation"], "source citation", limit=500)
            source_rule_id, rule_hash = row["source_rule_id"], row["source_rule_text_sha256"]
            unavailable = row["source_unavailable"]
            if type(unavailable) is not bool or unavailable != (source_rule_id is None and rule_hash is None):
                raise ValueError(f"Invalid source availability for {citation}.")
            if not unavailable:
                string(source_rule_id, "source rule identifier", limit=36)
                _hash(rule_hash, "source text")
            if (citation, source_rule_id) in seen:
                raise ValueError(f"Duplicate source for {check_id}.")
            seen.add((citation, source_rule_id))
            _references(row["module_ids"], module_ids, "coverage modules")
            sources.append({"check_id": check_id, "position": position, "check_label": label, **row})
    return sources


def _validate_representations(rows: object, modules: dict[str, dict], checks: set[str]) -> None:
    if not isinstance(rows, list) or not rows:
        raise ValueError("Provide verified case representations.")
    languages = set()
    for row in rows:
        fields(row, "language facts query program module_ids decision_check_ids required_check_ids sha256 verbalization",
               "case representation")
        language = row["language"]
        if language not in {"scasp", "l4"} or language in languages:
            raise ValueError("Each case language must be unique and supported.")
        languages.add(language)
        facts = string(row["facts"], "case facts code")
        string(row["query"], "case query code")
        program = string(row["program"], "assembled program")
        if digest(program) != row["sha256"] or facts.strip() not in program:
            raise ValueError("The assembled program does not match its verified content.")
        module_ids = _references(row["module_ids"], set(modules), "assembled modules", required=True)
        cursor = 0
        for module_id in module_ids:
            module = modules[module_id]
            code = module["program_text"].strip()
            start = program.find(code, cursor)
            if module["language"] != language or start < 0:
                raise ValueError("The assembled program does not contain its ordered reviewed modules.")
            cursor = start + len(code)
        required_checks = _references(row["required_check_ids"], checks, "required checks", required=True)
        _references(row["decision_check_ids"], set(required_checks), "decision checks", required=True)
        if row["verbalization"] is not None:
            _validate_verbalization(row["verbalization"], facts, language, "facts")
    if "scasp" not in languages:
        raise ValueError("The verified benchmark requires its s(CASP) representation.")


def _validate_import(package: dict) -> ReviewedImport:
    fields(package, "schema_version corpus_sha256 source_package modules coverage_checks cases content_hash", "verified case package")
    if type(package["schema_version"]) is not int or package["schema_version"] != 1:
        raise ValueError("Unsupported verified case package version.")
    if package["content_hash"] != package_hash(package):
        raise ValueError("The verified case package checksum does not match.")
    corpus_hash = _hash(package["corpus_sha256"], "verified corpus")
    source_package = package["source_package"]
    validate_package(source_package)
    supplemental_rule_hashes = {
        stable_id(source_package["dataset_key"], "rule", row["external_key"]): row["text_hash"]
        for row in source_package["rules"]
    }
    modules = _read_modules(package["modules"])
    coverage_sources = _read_coverage(package["coverage_checks"], set(modules))
    case_checks = {row["check_id"] for row in coverage_sources}
    cases = {}
    if not isinstance(package["cases"], list) or not package["cases"]:
        raise ValueError("Provide verified case records.")
    for row in package["cases"]:
        fields(row, "case_id parent_case_id content source_review expected_existing_content expected_existing_review representations",
               "verified case")
        case_id = _identifier(row["case_id"], "case identifier", 64)
        if case_id in cases:
            raise ValueError(f"Duplicate case identifier {case_id}.")
        content = validate_case_content(row["content"])
        if content != row["content"]:
            raise ValueError(f"Case {case_id} does not preserve its exact reviewed wording.")
        review = validate_case_judgment(row["source_review"])
        if review["abstained"] or review["ambiguous"] or review["label"] != content["label"]:
            raise ValueError(f"Case {case_id} lacks a matching verified source judgment.")
        _validate_representations(row["representations"], modules, case_checks)
        if row["parent_case_id"] is None:
            validate_case_content(row["expected_existing_content"])
            if row["expected_existing_review"] is not None:
                validate_case_judgment(row["expected_existing_review"])
        elif row["expected_existing_content"] is not None or row["expected_existing_review"] is not None:
            raise ValueError("Variant records must be new.")
        else:
            _identifier(row["parent_case_id"], "parent case identifier", 64)
        cases[case_id] = row
    for row in cases.values():
        parent = row["parent_case_id"]
        if parent is not None and (parent not in cases or cases[parent]["parent_case_id"] is not None):
            raise ValueError(f"Missing original case {parent}.")
    return {"corpus_sha256": corpus_hash, "cases": cases, "modules": modules,
            "coverage_sources": coverage_sources, "supplemental_rule_hashes": supplemental_rule_hashes}


def _exists_with_fields(existing: object, expected: dict, label: str) -> bool:
    if existing is None:
        return False
    if any(getattr(existing, key) != value for key, value in expected.items()):
        raise Conflict(f"{label} conflicts with an existing verified record.")
    return True


def _validate_source_targets(session: Session, release: ReviewedImport) -> None:
    source_ids = {row["source_rule_id"] for row in release["coverage_sources"] if row["source_rule_id"] is not None}
    existing = dict(session.execute(select(PreparationRule.id, PreparationRule.text_hash)
                                    .where(PreparationRule.id.in_(source_ids))).all())
    supplemental = release["supplemental_rule_hashes"]
    for row in release["coverage_sources"]:
        source_id = row["source_rule_id"]
        if source_id and existing.get(source_id, supplemental.get(source_id)) != row["source_rule_text_sha256"]:
            raise Conflict(f"Source content changed or is unavailable for {row['citation']}.")


def import_verified_cases(session: Session, package: dict, *, apply: bool = False) -> dict[str, int]:
    release = _validate_import(package)
    _validate_source_targets(session, release)
    case_records = select(FactualCase).where(FactualCase.id.in_(release["cases"])).order_by(FactualCase.id)
    if apply:
        case_records = case_records.with_for_update()
    existing = {row.id: row for row in session.scalars(case_records)}
    report = dict(cases=len(release["cases"]), updated_originals=0, new_variants=0,
                  case_attachments=0, rule_modules=0, coverage_sources=0, new_source_rules=0)
    case_actions = []
    new_references = []
    for case_id, reviewed in sorted(release["cases"].items(), key=lambda row: (row[1]["parent_case_id"] is not None, row[0])):
        reference = {
            "case_id": case_id, "parent_case_id": reviewed["parent_case_id"], "corpus_sha256": release["corpus_sha256"],
            "case_content_sha256": verified_case_content_hash(reviewed["content"]),
            "representations": reviewed["representations"],
        }
        previous = existing.get(case_id)
        complete = _exists_with_fields(session.get(VerifiedCaseReference, case_id), reference, f"Case {case_id}")
        if complete:
            if (previous is None or previous.content() != reviewed["content"]
                    or previous.llm_review != reviewed["source_review"]):
                raise Conflict(f"Verified case {case_id} was edited. Its changes were kept.")
            continue
        if reviewed["parent_case_id"] is None:
            if (previous is None or previous.content() != reviewed["expected_existing_content"]
                    or previous.llm_review != reviewed["expected_existing_review"]):
                raise Conflict(f"Original case {case_id} differs from the archived baseline.")
            report["updated_originals"] += int(
                previous.content() != reviewed["content"] or previous.llm_review != reviewed["source_review"]
            )
        elif previous is not None:
            raise Conflict(f"Variant {case_id} already exists without its verified attachment.")
        else:
            report["new_variants"] += 1
        case_actions.append((previous, reviewed))
        new_references.append(reference)
    report["case_attachments"] = len(new_references)
    new_modules = [
        row for module_id, row in release["modules"].items()
        if not _exists_with_fields(session.get(VerifiedRuleModule, module_id), row, f"Rule module {module_id}")
    ]
    new_sources = [
        row for row in release["coverage_sources"]
        if not _exists_with_fields(session.get(VerifiedCoverageSource, (row["check_id"], row["position"])),
                                   row, f"Coverage check {row['check_id']}")
    ]
    report["rule_modules"], report["coverage_sources"] = len(new_modules), len(new_sources)
    source_package = package["source_package"]
    # Reuse the package importer's deterministic ID and conflict checks during preview.
    dataset_id = stable_id(source_package["dataset_key"])
    installed = session.get(PreparationDataset, dataset_id)
    if installed is not None and installed.content_hash != source_package["content_hash"]:
        raise Conflict("The supplemental source package differs from the installed package.")
    if installed is None:
        report["new_source_rules"] = len(release["supplemental_rule_hashes"])
    if not apply:
        return report

    import_package(session, None, source_package)
    for previous, reviewed in case_actions:
        content, judgment = reviewed["content"], reviewed["source_review"]
        if previous is None:
            session.add(FactualCase(id=reviewed["case_id"], **content, llm_review=judgment, ready=False))
        else:
            previous.facts, previous.query, previous.label = content["facts"], content["query"], content["label"]
            previous.llm_review = judgment
    session.flush()
    session.add_all(VerifiedRuleModule(**row) for row in new_modules)
    session.add_all(VerifiedCoverageSource(**row) for row in new_sources)
    session.add_all(VerifiedCaseReference(**row) for row in new_references)
    session.flush()
    return report


@click.command("import-verified-cases")
@click.argument("package_path", type=click.Path(exists=True, dir_okay=False, path_type=Path))
@click.option("--apply", is_flag=True, help="Apply a reviewed package in one transaction.")
@with_appcontext
def import_verified_cases_command(package_path: Path, apply: bool) -> None:
    session = get_session()
    try:
        package = json.loads(package_path.read_text(encoding="utf-8"))
        if not apply:
            session.execute(text("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY"))
        results = import_verified_cases(session, package, apply=apply)
        if apply:
            session.commit()
        else:
            session.rollback()
    except (OSError, ValueError, TypeError, KeyError, IntegrityError) as error:
        session.rollback()
        message = "Another import changed the records. Retry the preview." if isinstance(error, IntegrityError) else str(error)
        raise click.ClickException(message) from error
    click.echo(json.dumps(results, ensure_ascii=False, sort_keys=True))
