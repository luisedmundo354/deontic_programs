"""Read-only navigation and code-span links for verified cases."""

from bisect import bisect_right
from collections import defaultdict

from sqlalchemy import select
from sqlalchemy.orm import Session

from .case_references import (
    VerifiedCaseReference, VerifiedCoverageSource, VerifiedRuleModule, verified_case_content_hash,
)
from .models import FactualCase
from .preparation.config import LANGUAGES
from .preparation.models import PreparationRule


VERBALIZATION_LABELS = {
    "facts": "Deterministic verbalization",
    "check_in_rule": "Check-in rule",
    "check_in_deadline_rule": "Check-in deadline rule",
    "remote_id_landing_rule": "Remote ID landing rule",
}


def _current_rule_id(session: Session, rule_id: str | None) -> str | None:
    visited = set()
    while rule_id is not None and rule_id not in visited:
        visited.add(rule_id)
        rule = session.get(PreparationRule, rule_id)
        if rule is None:
            return None
        if rule.superseded_by_id is None:
            return rule.id
        rule_id = rule.superseded_by_id
    return None


def _coverage_rows(session: Session, representation: dict) -> list[dict]:
    check_ids = representation["required_check_ids"]
    decision_ids = set(representation["decision_check_ids"])
    by_check = defaultdict(list)
    for source in session.scalars(select(VerifiedCoverageSource)
                                  .where(VerifiedCoverageSource.check_id.in_(check_ids))
                                  .order_by(VerifiedCoverageSource.position)):
        by_check[source.check_id].append(source)
    return [
        {"label": sources[0].check_label, "role": "Decision" if check_id in decision_ids else "Context",
         "citations": [{"text": source.citation, "rule_id": _current_rule_id(session, source.source_rule_id),
                        "source_unavailable": source.source_unavailable} for source in sources]}
        for check_id in check_ids if (sources := by_check[check_id])
    ]


def _verbalized_code(program_text: str, examples: list[dict], anchor_prefix: str) -> dict:
    """Place each recorded source span on the corresponding displayed code line."""
    lines = program_text.splitlines(keepends=True)
    line_starts = []
    offset = 0
    for line in lines:
        line_starts.append(offset)
        offset += len(line)
    return {
        "lines": [(f"{anchor_prefix}-line-{index}", line) for index, line in enumerate(lines, 1)],
        "examples": [
            {"label": VERBALIZATION_LABELS[example["artifact_role"]], "diagnostics": example["diagnostics"],
             "sentences": [
                 {"text": sentence["text"], "links": [
                     {"line": line_number, "anchor": f"{anchor_prefix}-line-{line_number}",
                      "start": span["start"], "end": span["end"]}
                     for span in sentence["code_spans"]
                     if (line_number := bisect_right(line_starts, span["start"]))
                 ]}
                 for sentence in example["sentences"]
             ]}
            for example in examples
        ],
    }


def verified_module_view(module: VerifiedRuleModule) -> dict:
    return {"id": module.id, "name": module.name, "language": LANGUAGES[module.language],
            **_verbalized_code(module.program_text, module.verbalizations, f"module-{module.id}")}


def _verified_modules(session: Session, module_ids: list[str]) -> list[dict]:
    if not module_ids:
        return []
    modules = {module.id: module for module in session.scalars(select(VerifiedRuleModule)
                                                               .where(VerifiedRuleModule.id.in_(module_ids)))}
    return [verified_module_view(modules[module_id]) for module_id in dict.fromkeys(module_ids)]


def verified_modules_for_rule(session: Session, rule_id: str) -> list[dict]:
    # Coverage keeps original rule IDs so later combinations retain their citations.
    source_rules = select(PreparationRule.id).where(PreparationRule.id == rule_id).cte(recursive=True)
    source_rules = source_rules.union(select(PreparationRule.id)
                                      .where(PreparationRule.superseded_by_id == source_rules.c.id))
    module_ids = [module_id for source in session.scalars(select(VerifiedCoverageSource)
                  .where(VerifiedCoverageSource.source_rule_id.in_(select(source_rules.c.id)))
                  .order_by(VerifiedCoverageSource.check_id, VerifiedCoverageSource.position))
                  for module_id in source.module_ids]
    return _verified_modules(session, module_ids)


def get_case_reference(session: Session, case_record: FactualCase, content: dict, *, include_program: bool = False) -> dict | None:
    reference = session.get(VerifiedCaseReference, case_record.id)
    if reference is None:
        return None
    primary_representation = next(item for item in reference.representations if item["language"] == "scasp")
    representations = []
    for item in reference.representations:
        language = item["language"]
        examples = [item["verbalization"]] if item["verbalization"] else []
        representation = {"language": LANGUAGES[language], "query": item["query"],
                          **_verbalized_code(item["facts"], examples, f"facts-{language}")}
        if include_program:
            representation["program"] = item["program"]
            representation["module_ids"] = item["module_ids"]
        representations.append(representation)
    modules = []
    if include_program:
        modules = _verified_modules(session, [module_id for item in representations for module_id in item["module_ids"]])
    return {"representations": representations, "modules": modules,
            "coverage": _coverage_rows(session, primary_representation),
            "content_changed": reference.case_content_sha256 != verified_case_content_hash(content)}
