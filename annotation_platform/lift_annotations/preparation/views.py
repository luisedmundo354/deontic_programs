"""Admin rule lists and editors; source packages never create annotation tasks."""
import json
from itertools import groupby

from flask import Blueprint, abort, current_app, flash, jsonify, redirect, render_template, request, url_for
from flask_login import current_user
from sqlalchemy import func, or_, select
from sqlalchemy.exc import IntegrityError

from ..admin import require_admin
from ..case_references import VerifiedRuleModule
from ..db import get_session
from ..models import INCLUSION_DECISIONS, AuditEvent, User
from ..rule_labels import preparation_indices
from ..verified_case_views import verified_module_view, verified_modules_for_rule
from .actions import get_rule, get_unit, rule_query, save_code, save_units
from .config import LANGUAGES
from .data import code_data, rule_data
from .exports import preparation_snapshot, rule_order
from .models import PreparationDataset, PreparationRule, PreparationUnit
from .package import PreparationError, import_package

preparation = Blueprint("preparation", __name__, url_prefix="/admin")
preparation_api = Blueprint("preparation_api", __name__, url_prefix="/api/admin/preparation")
preparation.before_request(require_admin)
preparation_api.before_request(require_admin)


def error_response(error, status):
    get_session().rollback()
    if request.path.startswith("/api/"):
        return jsonify(message=str(error)), status
    return render_template("admin/error.html", message=str(error)), status


for blueprint in (preparation, preparation_api):
    blueprint.register_error_handler(PreparationError, lambda error: error_response(error, error.status))
    blueprint.register_error_handler(IntegrityError, lambda error: error_response(
        "Another action changed these records. Refresh and try again.", 409
    ))


def settings():
    return current_app.extensions["admin_editor"]


def history(*identifiers):
    events = list(get_session().scalars(select(AuditEvent).where(
        AuditEvent.payload["id"].as_string().in_(identifiers),
        AuditEvent.action.startswith("preparation_"),
    ).order_by(AuditEvent.created_at.desc(), AuditEvent.id)))
    people = {user.id: user for user in get_session().scalars(select(User))}
    return {"events": events, "people": people}


def listing(show_units=False):
    session = get_session()
    filters = {key: request.args.get(key, "") for key in ("dataset", "source", "q", "disposition")}
    query = rule_query().where(PreparationRule.superseded_by_id.is_(None))
    if filters["dataset"]:
        query = query.where(PreparationRule.dataset_id == filters["dataset"])
    if filters["source"]:
        query = query.where(PreparationRule.source_key == filters["source"])
    if filters["q"]:
        term = filters["q"][:200]
        query = query.where(or_(*[column.icontains(term, autoescape=True) for column in (
            PreparationRule.section_key, PreparationRule.heading, PreparationRule.text,
        )]))
    disposition = filters["disposition"] or ("included" if show_units else "")
    if disposition and disposition != "all":
        if disposition not in INCLUSION_DECISIONS:
            abort(400)
        query = query.where(PreparationRule.disposition == disposition)
    if show_units:
        query = query.where(PreparationRule.units.any(PreparationUnit.active.is_(True)))
    try:
        page = max(1, int(request.args.get("page", "1")))
    except ValueError:
        abort(400)
    count = session.scalar(select(func.count()).select_from(query.subquery()))
    pages = max(1, (count + settings()["page_size"] - 1) // settings()["page_size"])
    page = min(page, pages)
    rules = list(session.scalars(query.order_by(*rule_order()).limit(settings()["page_size"])
                                 .offset((page - 1) * settings()["page_size"])))
    datasets = list(session.scalars(select(PreparationDataset).order_by(PreparationDataset.key)))
    sources = {source["source_key"]: source["title"] for dataset in datasets for source in dataset.sources}
    return render_template(
        "preparation/units.html" if show_units else "preparation/rules.html",
        rules=rules, filters=filters, datasets=datasets, sources=sources,
        page=page, pages=pages, count=count, languages=LANGUAGES, code_data=code_data,
        indices=preparation_indices(session, rules),
        rule_groups=[list(group) for _, group in groupby(rules, key=lambda rule: (
            rule.dataset_id, rule.source["external_key"],
        ))],
    )


@preparation.get("/rules")
def rules():
    return listing()


@preparation.post("/rules/import")
def import_rules():
    upload = request.files.get("package")
    if not upload:
        raise PreparationError("Choose a source-package JSON file.")
    try:
        data = json.load(upload)
    except (ValueError, UnicodeError) as error:
        raise PreparationError("Upload a valid UTF-8 JSON package.") from error
    dataset, created = import_package(get_session(), current_user, data)
    get_session().commit()
    flash("Rule package imported. Unit 1 covers each full provision." if created else
          "This exact package is already imported. Your saved work and history were kept.")
    return redirect(url_for("preparation.rules", dataset=dataset.id))


@preparation.get("/rules/<rule_id>/units")
def rule_editor(rule_id):
    rule = get_rule(get_session(), rule_id)
    references = sorted(rule.references, key=lambda link: (
        link.reference.language, link.role == "support", link.reference.module,
    ))
    if rule.superseded_by_id is not None:
        return render_template("preparation/archived_rule.html", rule=rule,
                               references=references, languages=LANGUAGES,
                               **history(rule.id, *(unit.id for unit in rule.units)))
    boot = {"text": rule.text, "rule": rule_data(rule), "settings": settings(),
            "references": [{"id": link.reference.id, "text": link.reference.program_text} for link in references],
            "save_url": url_for("preparation_api.unit_definitions", rule_id=rule.id)}
    return render_template("preparation/rule_editor.html", rule=rule, boot=boot,
                           languages=LANGUAGES, references=references,
                           rule_number=preparation_indices(get_session(), [rule])[rule.id],
                           **history(rule.id, *(unit.id for unit in rule.units)))


@preparation.get("/units")
def units():
    return listing(show_units=True)


@preparation.get("/units/<unit_id>/code")
def unit_code(unit_id):
    session = get_session()
    unit = get_unit(session, unit_id)
    rule = get_rule(session, unit.rule_id)
    drafts = {language: code_data(unit, language) for language in LANGUAGES}
    references = sorted(rule.references, key=lambda link: (
        link.reference.language, link.role == "support", link.reference.module,
    ))
    quote = rule.text[unit.start:unit.end] if unit.active else ""
    texts = {"unit-source-excerpt": quote}
    texts.update({f"reference-{link.reference.id}": link.reference.program_text for link in references})
    boot = {"texts": texts, "drafts": drafts, "active": unit.active and rule.superseded_by_id is None,
            "save_urls": {language: url_for("preparation_api.code", unit_id=unit.id, language=language)
                          for language in LANGUAGES}}
    return render_template(
        "preparation/unit_code.html", unit=unit, rule=rule, drafts=drafts,
        quote=quote, boot=boot, references=references, languages=LANGUAGES,
        verified_modules=verified_modules_for_rule(session, rule.id),
        rule_number=(preparation_indices(session, [rule])[rule.id]
                     if rule.superseded_by_id is None else None),
        list_args={key: request.args[key] for key in ("dataset", "source", "q", "disposition", "page")
                   if key in request.args},
        **history(rule.id, unit.id),
    )


@preparation.get("/verified-rule-modules/<module_id>")
def verified_rule_module(module_id: str):
    module = get_session().get(VerifiedRuleModule, module_id)
    if module is None:
        abort(404)
    return render_template("preparation/verified_rule_module.html", module=verified_module_view(module))


@preparation.get("/units/export.json")
def export():
    data = preparation_snapshot(current_app.extensions["annotation_engine"])
    response = current_app.response_class(current_app.json.dumps(data, ensure_ascii=False, indent=2),
                                           mimetype="application/json")
    response.headers["Content-Disposition"] = 'attachment; filename="deonticbench-preparation-v2.json"'
    return response


@preparation_api.route("/rules/<rule_id>/units", methods=["GET", "PUT"])
def unit_definitions(rule_id):
    if request.method == "PUT":
        rule = save_units(get_session(), current_user, rule_id, request.get_json(), settings()["max_unit_slots"])
        get_session().commit()
    else:
        rule = get_rule(get_session(), rule_id)
    return jsonify(rule_data(rule))


@preparation_api.route("/units/<unit_id>/code/<language>", methods=["GET", "PUT"])
def code(unit_id, language):
    if language not in LANGUAGES:
        abort(404)
    if request.method == "PUT":
        unit = save_code(get_session(), current_user, unit_id, language, request.get_json())
        get_session().commit()
    else:
        unit = get_unit(get_session(), unit_id)
    return jsonify(code_data(unit, language))
