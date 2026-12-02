"""Validate reviewed combination manifests and fingerprint original saved work."""
import json
import re

from .data import reference_data, rule_data
from .package import PreparationError, digest, fields, integer, stable_id, string

RULE_STATE_FIELDS = "id revision text_hash disposition disposition_reason units".split()
SOURCE_STATE_FIELDS = "dataset_id external_key source section_key heading position text".split()


def json_digest(value):
    return digest(json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(",", ":")))


def original_state(rule):
    saved = rule_data(rule, include_code=True)
    return {
        **{key: saved[key] for key in RULE_STATE_FIELDS},
        **{key: getattr(rule, key) for key in SOURCE_STATE_FIELDS},
        "references": [reference_data(link) for link in sorted(
            rule.references, key=lambda link: link.reference_id
        )],
    }


def require_hash(value):
    if not isinstance(value, str) or not re.fullmatch(r"[0-9a-f]{64}", value):
        raise PreparationError("Manifest hashes must be lowercase SHA-256 values.")


def validate_manifest(manifest):
    fields(manifest, "schema_version key dataset_id dataset_content_hash source_external_key "
           "source_key separator duplicate_review_hash groups content_hash", "combination manifest")
    if type(manifest["schema_version"]) is not int or manifest["schema_version"] != 1:
        raise PreparationError("Unsupported combination manifest version.")
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,99}", string(manifest["key"], "manifest key")):
        raise PreparationError("Use an explicit versioned combination key.")
    for key in ("dataset_id", "source_external_key", "source_key"):
        string(manifest[key], key)
    for key in ("dataset_content_hash", "duplicate_review_hash", "content_hash"):
        require_hash(manifest[key])
    if manifest["separator"] != "\n\n":
        raise PreparationError("Combined passages must be separated by exactly two newlines.")
    if not isinstance(manifest["groups"], list) or not 1 <= len(manifest["groups"]) <= 100:
        raise PreparationError("Include between 1 and 100 reviewed combination groups.")
    group_keys, original_ids = set(), set()
    for group in manifest["groups"]:
        fields(group, "key heading rule_id section_key position text_hash components", "combination group")
        for key in ("key", "heading", "rule_id", "section_key"):
            string(group[key], key)
        integer(group["position"], "group position")
        require_hash(group["text_hash"])
        if group["key"] in group_keys:
            raise PreparationError("Combination group keys must be unique.")
        group_keys.add(group["key"])
        expected_id = stable_id(manifest["dataset_id"], "combination", manifest["key"], group["key"])
        if group["rule_id"] != expected_id:
            raise PreparationError("A combined rule ID does not match its versioned identity.")
        if not isinstance(group["components"], list) or not 2 <= len(group["components"]) <= 5:
            raise PreparationError("Each reviewed block must contain between two and five original passages.")
        previous_end = None
        for component in group["components"]:
            fields(component, "rule_id original_number section_key text_hash revision state_hash "
                   "provision_research_id start end", "original component")
            for key in ("rule_id", "section_key"):
                string(component[key], key)
            for key in ("original_number", "revision", "provision_research_id", "start", "end"):
                integer(component[key], key)
            for key in ("text_hash", "state_hash"):
                require_hash(component[key])
            if component["rule_id"] in original_ids:
                raise PreparationError("An original passage cannot appear twice in a combination manifest.")
            original_ids.add(component["rule_id"])
            expected_start = 0 if previous_end is None else previous_end + 2
            if component["start"] != expected_start or component["end"] <= component["start"]:
                raise PreparationError("Component ranges must follow the exact concatenation order.")
            previous_end = component["end"]
    if original_ids.intersection(group["rule_id"] for group in manifest["groups"]):
        raise PreparationError("A new combined rule cannot also be an original passage.")
    if json_digest({key: value for key, value in manifest.items() if key != "content_hash"}) != manifest["content_hash"]:
        raise PreparationError("The combination manifest hash does not match its content.")


def combination_metadata(manifest, group):
    return {"schema_version": 1, "manifest_key": manifest["key"],
            "manifest_hash": manifest["content_hash"], "group": group["key"],
            "components": group["components"]}
