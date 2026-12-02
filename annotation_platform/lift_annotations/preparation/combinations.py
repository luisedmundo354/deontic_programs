"""Apply one reviewed curation manifest atomically without editing source evidence."""
from sqlalchemy import select

from ..admin_actions import audit
from .actions import get_rule, lock_rule
from .combination_manifest import combination_metadata, json_digest, original_state, validate_manifest
from .models import PreparationDataset, PreparationRule, PreparationUnit, RuleEncodingLink
from .package import Conflict, PreparationError, digest, stable_id, string


def combined_source(originals):
    source = dict(originals[0].source)
    source.pop("provision_research_id")
    source["provision_research_ids"] = [rule.source["provision_research_id"] for rule in originals]
    return source


def combined_references(originals, components):
    references = {}
    for rule, component in zip(originals, components):
        for link in rule.references:
            merged = references.setdefault(link.reference_id, {"role": link.role, "source_spans": []})
            if link.role == "substantive":
                merged["role"] = "substantive"
            for span in link.source_spans:
                translated = {"start": component["start"] + span["start"],
                              "end": component["start"] + span["end"], "quote": span["quote"]}
                if translated not in merged["source_spans"]:
                    merged["source_spans"].append(translated)
    return references


def verify_originals(manifest, group, originals, *, already_applied):
    document = {key: value for key, value in originals[0].source.items() if key != "provision_research_id"}
    positions = [rule.position for rule in originals]
    if positions != list(range(group["position"], group["position"] + len(originals))):
        raise Conflict("Original passage order changed or the selected passages are not consecutive.")
    sections = f"{originals[0].section_key}–{originals[-1].section_key}"
    if sections != group["section_key"]:
        raise Conflict("Original section references changed after review.")
    for rule, component in zip(originals, group["components"]):
        if (rule.dataset_id != manifest["dataset_id"] or rule.combination is not None
                or rule.source_key != manifest["source_key"]
                or rule.source["external_key"] != manifest["source_external_key"]):
            raise Conflict("Combine only original passages from the reviewed dataset and document edition.")
        if {key: value for key, value in rule.source.items() if key != "provision_research_id"} != document:
            raise Conflict("Original passages belong to different source editions or artifacts.")
        state = original_state(rule)
        expected_revision = component["revision"] + int(already_applied)
        expected_successor = group["rule_id"] if already_applied else None
        if rule.revision != expected_revision or rule.superseded_by_id != expected_successor:
            raise Conflict("An original passage changed or was superseded after this manifest was reviewed.")
        state["revision"] = component["revision"]
        if json_digest(state) != component["state_hash"]:
            raise Conflict("Original text, decisions, units, code, or references changed after review.")
        if (rule.text_hash != component["text_hash"] or digest(rule.text) != component["text_hash"]
                or rule.section_key != component["section_key"]
                or rule.source["provision_research_id"] != component["provision_research_id"]
                or rule.disposition != "included"):
            raise Conflict("The reviewed source evidence or inclusion decision no longer matches.")
    text = manifest["separator"].join(rule.text for rule in originals)
    string(text, "combined text")
    if digest(text) != group["text_hash"]:
        raise Conflict("The exact combined text does not match its reviewed hash.")
    for rule, component in zip(originals, group["components"]):
        if text[component["start"]:component["end"]] != rule.text:
            raise Conflict("A component range does not preserve its exact original passage.")
    return text


def verify_existing(manifest, group, originals, combined, text):
    expected = {
        "dataset_id": manifest["dataset_id"], "external_key": f"combined:{manifest['key']}:{group['key']}",
        "source_key": manifest["source_key"], "source": combined_source(originals),
        "section_key": group["section_key"], "heading": group["heading"], "position": group["position"],
        "text": text, "text_hash": group["text_hash"], "combination": combination_metadata(manifest, group),
        "superseded_by_id": None,
    }
    if any(getattr(combined, key) != value for key, value in expected.items()):
        raise Conflict("An existing combined record does not match this manifest. No changes were made.")
    references = {link.reference_id: {"role": link.role, "source_spans": link.source_spans}
                  for link in combined.references}
    if references != combined_references(originals, group["components"]):
        raise Conflict("An existing combined record has different source-reference mappings.")


def combine_rules(session, actor, manifest, *, apply=False):
    validate_manifest(manifest)
    dataset_query = select(PreparationDataset).where(PreparationDataset.id == manifest["dataset_id"])
    dataset = session.scalar(dataset_query.with_for_update() if apply else dataset_query)
    if not dataset or dataset.content_hash != manifest["dataset_content_hash"]:
        raise Conflict("The reviewed original dataset is missing or has a different import hash.")
    original_ids = sorted(component["rule_id"] for group in manifest["groups"] for component in group["components"])
    if apply:
        for identifier in original_ids:
            lock_rule(session, identifier)
    originals_by_id = {identifier: get_rule(session, identifier) for identifier in original_ids}
    existing = {group["rule_id"]: session.get(PreparationRule, group["rule_id"]) for group in manifest["groups"]}
    existing_count = sum(rule is not None for rule in existing.values())
    if existing_count not in (0, len(manifest["groups"])):
        raise Conflict("This manifest is only partially present. Inspect the curation before proceeding.")
    already_applied = bool(existing_count)
    prepared = []
    for group in manifest["groups"]:
        originals = [originals_by_id[component["rule_id"]] for component in group["components"]]
        text = verify_originals(manifest, group, originals, already_applied=already_applied)
        if already_applied:
            combined = get_rule(session, group["rule_id"])
            verify_existing(manifest, group, originals, combined, text)
        prepared.append((group, originals, text))
    if apply and not already_applied:
        for group, originals, text in prepared:
            combined = PreparationRule(
                id=group["rule_id"], dataset_id=dataset.id,
                external_key=f"combined:{manifest['key']}:{group['key']}",
                source_key=manifest["source_key"], source=combined_source(originals),
                section_key=group["section_key"], heading=group["heading"], position=group["position"],
                text=text, text_hash=group["text_hash"], revision=0,
                disposition="included", disposition_reason="", combination=combination_metadata(manifest, group),
            )
            session.add(combined)
            session.flush()
            session.add(PreparationUnit(id=stable_id(combined.id, 1), rule_id=combined.id,
                                        slot=1, active=True, start=0, end=len(text), revision=0))
            for reference_id, values in combined_references(originals, group["components"]).items():
                session.add(RuleEncodingLink(rule_id=combined.id, reference_id=reference_id, **values))
            for rule in originals:
                before = {"revision": rule.revision, "superseded_by_id": rule.superseded_by_id}
                rule.superseded_by_id = combined.id
                rule.revision += 1
                audit(session, actor, "preparation_rule_superseded", "preparation_rule", rule.id,
                      before=before, after={"revision": rule.revision, "superseded_by_id": combined.id,
                                            "manifest_hash": manifest["content_hash"]})
            audit(session, actor, "preparation_rules_combined", "preparation_rule", combined.id,
                  after={"manifest_key": manifest["key"], "manifest_hash": manifest["content_hash"],
                         "group": group["key"], "components": group["components"],
                         "text_hash": group["text_hash"], "unit_id": stable_id(combined.id, 1)})
        session.flush()
    return {"manifest_key": manifest["key"], "manifest_hash": manifest["content_hash"],
            "status": "already_applied" if already_applied else "applied" if apply else "validated",
            "groups": [{"key": group["key"], "rule_id": group["rule_id"],
                        "originals": len(originals), "length": len(text)} for group, originals, text in prepared]}
