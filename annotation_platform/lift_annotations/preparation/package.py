"""Validate portable source packages completely before changing the database."""
import hashlib
import json
import re
import uuid

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert

from ..admin_actions import audit
from .config import INDEX_CONVENTION, LANGUAGES
from .models import EncodingReference, PreparationDataset, PreparationRule, PreparationUnit, RuleEncodingLink


class PreparationError(ValueError):
    status = 400


class Conflict(PreparationError):
    status = 409


def digest(text):
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def package_hash(data):
    payload = {key: value for key, value in data.items() if key != "content_hash"}
    return digest(json.dumps(payload, sort_keys=True, ensure_ascii=False, separators=(",", ":")))


def stable_id(*parts):
    return str(uuid.uuid5(uuid.NAMESPACE_URL, "deonticbench-preparation:" + json.dumps(parts)))


def fields(value, required, label):
    if not isinstance(value, dict) or set(value) != set(required.split()):
        raise PreparationError(f"Invalid fields in {label}.")


def string(value, label, *, blank=False, limit=200000):
    if not isinstance(value, str) or len(value) > limit or "\x00" in value or (not blank and not value.strip()):
        raise PreparationError(f"Invalid {label}.")
    try:
        value.encode("utf-8")
    except UnicodeError as error:
        raise PreparationError(f"Invalid Unicode in {label}.") from error
    return value


def integer(value, label):
    if type(value) is not int or not 0 <= value <= 2147483647:
        raise PreparationError(f"Invalid {label}.")
    return value


def unique_records(rows, label):
    if not isinstance(rows, list) or len(rows) > 10000:
        raise PreparationError(f"Invalid {label} list.")
    result = {}
    for row in rows:
        if not isinstance(row, dict):
            raise PreparationError(f"Invalid {label} record.")
        key = string(row.get("external_key"), f"{label} identity", limit=300)
        if key in result:
            raise PreparationError(f"Duplicate {label} identity.")
        result[key] = row
    return result


def validate_package(data):
    fields(data, "schema_version dataset_key index_convention sources rules encodings links content_hash", "package")
    if type(data["schema_version"]) is not int or data["schema_version"] != 1:
        raise PreparationError("Unsupported source package version.")
    if data["index_convention"] != INDEX_CONVENTION:
        raise PreparationError("Source package must use Unicode code-point offsets, end excluded.")
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,99}", string(data["dataset_key"], "dataset key")):
        raise PreparationError("Use a short, versioned dataset key with letters, digits, dots, underscores or hyphens.")
    sources = unique_records(data["sources"], "source")
    rules = unique_records(data["rules"], "rule")
    references = unique_records(data["encodings"], "encoding")
    if not sources or not rules:
        raise PreparationError("Include at least one source and rule.")
    for source in sources.values():
        fields(source, "external_key research_id source_key title edition parser_version source_url artifact_hash position", "source")
        integer(source["research_id"], "source research ID")
        integer(source["position"], "source order")
        for key in ("source_key", "title", "edition", "parser_version", "artifact_hash"):
            string(source[key], key)
        string(source["source_url"], "source URL", blank=True)
        if not re.fullmatch(r"[0-9a-f]{64}", source["artifact_hash"]):
            raise PreparationError("Invalid source artifact hash.")
    for row in rules.values():
        fields(row, "external_key research_id source_id section_key heading position text text_hash", "rule")
        if string(row["source_id"], "rule source identity") not in sources:
            raise PreparationError("A rule refers to an unknown source.")
        integer(row["research_id"], "provision research ID")
        integer(row["position"], "rule order")
        string(row["section_key"], "section identifier")
        string(row["heading"], "heading", blank=True)
        if digest(string(row["text"], "source text")) != row["text_hash"]:
            raise PreparationError("Source text hash does not match its exact text.")
    for row in references.values():
        fields(row, "external_key language module program_text program_hash provenance", "encoding")
        if string(row["language"], "encoding language") not in LANGUAGES:
            raise PreparationError("Unsupported encoding language.")
        string(row["module"], "module")
        if digest(string(row["program_text"], "code", blank=True)) != row["program_hash"]:
            raise PreparationError("Encoding hash does not match its exact code.")
        provenance = row["provenance"]
        fields(provenance, "research_id snapshot_id snapshot_name snapshot_version snapshot_status language_version engine_version review_status interpretation_notes", "encoding provenance")
        for key in ("research_id", "snapshot_id"):
            integer(provenance[key], key)
        for key in set(provenance) - {"research_id", "snapshot_id"}:
            string(provenance[key], key, blank=True)
        if provenance["snapshot_status"] not in ("draft", "frozen"):
            raise PreparationError("Invalid original snapshot status.")
    if not isinstance(data["links"], list) or len(data["links"]) > 20000:
        raise PreparationError("Invalid encoding links.")
    pairs = set()
    for link in data["links"]:
        fields(link, "rule_id encoding_id role source_spans", "encoding link")
        if (string(link["rule_id"], "linked rule identity") not in rules
                or string(link["encoding_id"], "linked encoding identity") not in references):
            raise PreparationError("An encoding link has an unknown target.")
        pair = (link["rule_id"], link["encoding_id"])
        if pair in pairs or link["role"] not in ("substantive", "support"):
            raise PreparationError("Invalid or duplicate encoding link.")
        pairs.add(pair)
        if not isinstance(link["source_spans"], list):
            raise PreparationError("Invalid source spans.")
        text = rules[link["rule_id"]]["text"]
        for span in link["source_spans"]:
            fields(span, "start end quote", "source span")
            start = integer(span["start"], "span start")
            end = integer(span["end"], "span end")
            if not 0 <= start < end <= len(text) or text[start:end] != span["quote"]:
                raise PreparationError("Encoding source span does not match the exact provision text.")
    if package_hash(data) != data["content_hash"]:
        raise PreparationError("Package hash does not match its content.")
    return sources


def import_package(session, actor, data):
    sources = validate_package(data)
    dataset_id = stable_id(data["dataset_key"])
    # A unique insert serializes simultaneous imports of the same dataset key.
    inserted = session.execute(insert(PreparationDataset).values(
        id=dataset_id, key=data["dataset_key"], content_hash=data["content_hash"], sources=data["sources"],
    ).on_conflict_do_nothing(index_elements=["key"]).returning(PreparationDataset.id)).scalar_one_or_none()
    dataset = session.scalar(select(PreparationDataset).where(PreparationDataset.id == dataset_id).with_for_update())
    if not inserted:
        if dataset.content_hash != data["content_hash"]:
            raise Conflict("That dataset key already has different content. Export with a new explicit version key.")
        return dataset, False
    for row in data["rules"]:
        rule_id = stable_id(data["dataset_key"], "rule", row["external_key"])
        source = sources[row["source_id"]]
        session.add(PreparationRule(
            id=rule_id, dataset_id=dataset_id, external_key=row["external_key"],
            source_key=source["source_key"], source={**source, "provision_research_id": row["research_id"]},
            section_key=row["section_key"], heading=row["heading"], position=row["position"],
            text=row["text"], text_hash=row["text_hash"],
        ))
    for row in data["encodings"]:
        session.add(EncodingReference(
            id=stable_id(data["dataset_key"], "encoding", row["external_key"]), dataset_id=dataset_id, **row,
        ))
    session.flush()
    for row in data["rules"]:
        rule_id = stable_id(data["dataset_key"], "rule", row["external_key"])
        session.add(PreparationUnit(id=stable_id(rule_id, 1), rule_id=rule_id, slot=1,
                                    active=True, start=0, end=len(row["text"])))
    for row in data["links"]:
        session.add(RuleEncodingLink(
            rule_id=stable_id(data["dataset_key"], "rule", row["rule_id"]),
            reference_id=stable_id(data["dataset_key"], "encoding", row["encoding_id"]),
            role=row["role"], source_spans=row["source_spans"],
        ))
    audit(session, actor, "preparation_imported", "preparation_dataset", dataset_id, after={
        "key": dataset.key, "content_hash": dataset.content_hash,
        "rules": len(data["rules"]), "references": len(data["encodings"]),
    })
    session.flush()
    return dataset, True
