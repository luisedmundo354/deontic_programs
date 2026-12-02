"""Small, credential-free DTOs shared by editors, history, and preparation export."""
from .config import LANGUAGES
from .package import digest, stable_id


def code_data(unit, language):
    draft = next((row for row in unit.drafts if row.language == language), None)
    code = draft.code_text if draft else ""
    generated = draft.verbalization_text if draft else None
    generation_status = "missing"
    if generated is not None:
        generation_status = "current" if (
            draft.verbalization_code_hash == digest(code)
            and draft.verbalization_unit_revision == unit.revision
        ) else "stale"
    return {
        "unit_id": unit.id, "language": language, "unit_revision": unit.revision,
        "revision": draft.revision if draft else 0,
        "source_unit_revision": draft.source_unit_revision if draft else unit.revision,
        "code_text": code, "code_hash": draft.code_hash if draft else digest(""),
        "alignment_status": ("empty" if not code else "current" if
                             draft.source_unit_revision == unit.revision else "needs_review"),
        "verbalization": {
            "text": generated, "status": generation_status,
            "code_hash": draft.verbalization_code_hash if draft else None,
            "unit_revision": draft.verbalization_unit_revision if draft else None,
            "generator_version": draft.generator_version if draft else None,
            "vocabulary_version": draft.vocabulary_version if draft else None,
            "generated_at": draft.generated_at.isoformat() if draft and draft.generated_at else None,
        },
    }


def unit_data(unit, *, include_code=True):
    result = {key: getattr(unit, key) for key in ("id", "slot", "active", "start", "end", "revision")}
    if include_code:
        result["drafts"] = {language: code_data(unit, language) for language in LANGUAGES}
    return result


def rule_data(rule, slots=5, *, include_code=False):
    existing = {unit.slot: unit for unit in rule.units}
    units = []
    for slot in range(1, slots + 1):
        unit = existing.get(slot)
        units.append(unit_data(unit, include_code=include_code) if unit else {
            "id": stable_id(rule.id, slot), "slot": slot, "active": False,
            "start": None, "end": None, "revision": 0, **({"drafts": {}} if include_code else {}),
        })
    return {
        "id": rule.id, "revision": rule.revision, "text_hash": rule.text_hash,
        "disposition": rule.disposition, "disposition_reason": rule.disposition_reason,
        "units": units,
    }


def reference_data(link):
    ref = link.reference
    return {"id": ref.id, "external_key": ref.external_key, "language": ref.language,
            "module": ref.module, "program_text": ref.program_text, "program_hash": ref.program_hash,
            "provenance": ref.provenance, "role": link.role, "source_spans": link.source_spans}
