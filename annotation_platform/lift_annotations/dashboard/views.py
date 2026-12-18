"""Public views for the published USCIS-AAO dataset."""

from flask import Blueprint, abort, render_template, request

from .annotations import annotation_view, review_findings
from .dataset import evidence_example, get_case_record
from .downloads import downloads, find_case
from .filters import CLASSIFICATIONS, OUTCOMES, PAGE_SIZE, available_years, case_filters, matching_cases
from .statistics import case_statistics

dashboard = Blueprint("dashboard", __name__)
dashboard.register_blueprint(downloads)


@dashboard.get("/")
def home():
    filters = case_filters(request.args)
    cases = matching_cases(filters)
    last_page = max(1, (len(cases) + PAGE_SIZE - 1) // PAGE_SIZE)
    page = min(last_page, max(1, request.args.get("page", default=1, type=int)))
    start = (page - 1) * PAGE_SIZE
    demonstration = evidence_example()
    example_case = get_case_record(demonstration["case_id"])
    remand_clause = next(line for line in example_case["reference_prolog"].splitlines()
                         if line.startswith("remand_required :-"))
    return render_template(
        "dashboard/index.html", filters=filters, cases=cases[start:start + PAGE_SIZE],
        page=page, last_page=last_page, start=start, statistics=case_statistics(cases),
        findings=review_findings(), example_case=example_case, remand_clause=remand_clause,
        demonstration=demonstration,
        classifications=CLASSIFICATIONS, outcomes=OUTCOMES, years=available_years(),
    )


@dashboard.get("/cases/<case_id>", defaults={"tab": "case"})
@dashboard.get("/cases/<case_id>/<any(authorities,prolog,annotations):tab>")
def case_detail(case_id: str, tab: str):
    case = find_case(case_id)
    if tab == "annotations" and not case.reviewed:
        abort(404)
    filters = case_filters(request.args)
    cases = matching_cases(filters)
    position = cases.index(case) if case in cases else None
    if position is None:
        abort(404)
    return render_template(
        "dashboard/case.html", case=case, record=get_case_record(case_id), tab=tab,
        review=annotation_view(case_id) if tab == "annotations" else None,
        classifications=CLASSIFICATIONS, filters=filters, page=position // PAGE_SIZE + 1,
        previous_case=cases[position - 1] if position else None,
        next_case=cases[position + 1] if position + 1 < len(cases) else None,
    )


@dashboard.get("/entaillab")
def entaillab():
    return render_template("dashboard/entaillab.html", demonstration=evidence_example())
