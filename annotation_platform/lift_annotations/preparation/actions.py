"""Transactional edits with one lock order: rule, slots, then language drafts."""
from flask import abort
from sqlalchemy import select
from sqlalchemy.orm import selectinload

from ..admin_actions import audit
from ..models import INCLUSION_DECISIONS, now
from .config import LANGUAGES
from .data import code_data, rule_data
from .models import PreparationRule, PreparationUnit, RuleEncodingLink, UnitCodeDraft
from .package import Conflict, PreparationError, digest, fields, integer, stable_id, string

GENERATION_FIELDS = ("verbalization_text", "verbalization_code_hash", "verbalization_unit_revision",
                     "generator_version", "vocabulary_version", "generated_at")


def rule_query():
    return select(PreparationRule).options(
        selectinload(PreparationRule.dataset),
        selectinload(PreparationRule.units).selectinload(PreparationUnit.drafts),
        selectinload(PreparationRule.references).selectinload(RuleEncodingLink.reference),
    )


def get_rule(session, rule_id):
    rule = session.scalar(rule_query().where(PreparationRule.id == rule_id))
    if not rule:
        abort(404, description="That preparation rule does not exist.")
    return rule


def get_unit(session, unit_id):
    unit = session.get(PreparationUnit, unit_id)
    if unit is None:
        abort(404, description="That preparation unit does not exist.")
    return unit


def save_code(session, actor, unit_id, language, data):
    if language not in LANGUAGES:
        abort(404)
    fields(data, "unit_revision revision code_text", "code save")
    integer(data["unit_revision"], "unit revision")
    integer(data["revision"], "code revision")
    code = string(data["code_text"], "unit code", blank=True)
    unit = get_unit(session, unit_id)
    rule = lock_rule(session, unit.rule_id)
    require_current(rule)
    unit = next(row for row in rule.units if row.id == unit_id)
    if not unit.active:
        raise Conflict("This unit was disabled. Its saved drafts were cleared; copy your text before leaving.")
    before = code_data(unit, language)
    if unit.revision != data["unit_revision"] or before["revision"] != data["revision"]:
        raise Conflict("This unit or code changed in another tab. Your text is still here. Copy it before reloading.")
    draft = next((row for row in unit.drafts if row.language == language), None)
    if draft is None:
        draft = UnitCodeDraft(unit_id=unit.id, language=language, code_text="", code_hash=digest(""),
                              source_unit_revision=unit.revision, revision=0)
        unit.drafts.append(draft)
    if draft.code_text != code or draft.source_unit_revision != unit.revision or draft.revision == 0:
        draft.code_text, draft.code_hash = code, digest(code)
        draft.source_unit_revision = unit.revision
        draft.revision += 1
        draft.updated_at = now()
        session.flush()
        audit(session, actor, "preparation_code_saved", "preparation_unit", unit.id,
              before=before, after=code_data(unit, language))
    return unit


def lock_rule(session, rule_id):
    rule = session.scalar(select(PreparationRule).where(PreparationRule.id == rule_id)
                          .with_for_update().execution_options(populate_existing=True))
    if not rule:
        abort(404)
    units = list(session.scalars(select(PreparationUnit).where(PreparationUnit.rule_id == rule_id)
                                 .order_by(PreparationUnit.slot).with_for_update()
                                 .execution_options(populate_existing=True)))
    if units:
        list(session.scalars(select(UnitCodeDraft).where(UnitCodeDraft.unit_id.in_([u.id for u in units]))
                             .order_by(UnitCodeDraft.unit_id, UnitCodeDraft.language).with_for_update()
                             .execution_options(populate_existing=True)))
        for unit in units:
            session.expire(unit, ["drafts"])
    session.expire(rule, ["units"])
    return rule


def require_current(rule):
    if rule.superseded_by_id is not None:
        raise Conflict("This original passage was combined into another rule. Open the combined rule to edit it.")


def validate_units(rule, data, slots):
    fields(data, "revision text_hash disposition disposition_reason units", "unit save")
    integer(data["revision"], "rule revision")
    if data["revision"] != rule.revision or data["text_hash"] != rule.text_hash:
        raise Conflict("This rule changed in another tab. Your unsaved values are still here. Copy them before reloading.")
    if data["disposition"] not in INCLUSION_DECISIONS:
        raise PreparationError("Choose included or excluded.")
    reason = string(data["disposition_reason"], "inclusion reason", blank=True, limit=10000)
    if data["disposition"] != "included" and not reason.strip():
        raise PreparationError("Give a reason for excluding this rule.")
    units = data["units"]
    if not isinstance(units, list) or len(units) != slots:
        raise PreparationError(f"Send all {slots} unit slots together.")
    seen = set()
    for row in units:
        fields(row, "slot active start end", "unit slot")
        slot = integer(row["slot"], "unit slot")
        if slot not in range(1, slots + 1) or slot in seen or type(row["active"]) is not bool:
            raise PreparationError("Each unit slot must appear exactly once with an enabled checkbox.")
        seen.add(slot)
        if row["active"]:
            start = integer(row["start"], "start index")
            end = integer(row["end"], "end index")
            if not 0 <= start < end <= len(rule.text) or not rule.text[start:end].strip():
                raise PreparationError(f"Unit {slot}: choose a nonempty source range inside 0–{len(rule.text)}.")
        elif row["start"] is not None or row["end"] is not None:
            raise PreparationError("Disabled units must have empty bounds.")
    return sorted(units, key=lambda row: row["slot"])


def save_units(session, actor, rule_id, data, slots=5):
    rule = lock_rule(session, rule_id)
    require_current(rule)
    rows = validate_units(rule, data, slots)
    before = rule_data(rule, slots, include_code=True)
    existing = {unit.slot: unit for unit in rule.units}
    changed = False
    for row in rows:
        unit = existing.get(row["slot"])
        if unit is None:
            if not row["active"]:
                continue
            unit = PreparationUnit(id=stable_id(rule.id, row["slot"]), rule_id=rule.id,
                                   slot=row["slot"], active=False, revision=0)
            session.add(unit)
        values = (row["active"], row["start"], row["end"])
        if (unit.active, unit.start, unit.end) == values:
            continue
        unit.active, unit.start, unit.end = values
        unit.revision += 1
        unit.updated_at = now()
        changed = True
        if not unit.active:
            for draft in unit.drafts:
                draft.code_text, draft.code_hash = "", digest("")
                draft.source_unit_revision = unit.revision
                draft.revision += 1
                draft.updated_at = now()
                for field in GENERATION_FIELDS:
                    setattr(draft, field, None)
    if (rule.disposition, rule.disposition_reason) != (data["disposition"], data["disposition_reason"]):
        rule.disposition, rule.disposition_reason = data["disposition"], data["disposition_reason"]
        changed = True
    if changed:
        rule.revision += 1
        session.flush()
        session.expire(rule, ["units"])
        audit(session, actor, "preparation_units_saved", "preparation_rule", rule.id,
              before=before, after=rule_data(rule, slots, include_code=True))
    return rule
