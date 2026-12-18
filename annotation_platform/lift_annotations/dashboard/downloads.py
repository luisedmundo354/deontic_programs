"""Export only records from the public snapshot, never the reviewer database."""

from collections.abc import Iterator
from flask import Blueprint, Response, abort, request, send_file

from .dataset import DATA, CaseSummary, case_record_bytes, get_case_record, load_case_catalogue
from .filters import case_filters, matching_cases

downloads = Blueprint("downloads", __name__)


def find_case(case_id: str) -> CaseSummary:
    case = load_case_catalogue().get(case_id)
    if case is None:
        abort(404)
    return case


def stream_records(cases: list[CaseSummary]) -> Iterator[bytes]:
    yield b"["
    for index, record in enumerate(case_record_bytes(cases)):
        if index:
            yield b",\n"
        yield record
    yield b"]\n"


def attachment(content: bytes | Iterator[bytes], filename: str, mimetype: str) -> Response:
    response = Response(content, mimetype=mimetype)
    response.headers.set("Content-Disposition", "attachment", filename=filename)
    return response


@downloads.get("/downloads/cases.json")
def cases():
    filters = case_filters(request.args)
    filename = "uscis-aao-filtered.json" if filters else "uscis-aao-v2.json"
    return attachment(stream_records(matching_cases(filters)), filename, "application/json")


@downloads.get("/cases/<case_id>/download.json")
def single_case(case_id: str):
    case = find_case(case_id)
    return attachment(next(case_record_bytes([case])), f"{case_id}.json", "application/json")


@downloads.get("/cases/<case_id>/program.pl")
def program(case_id: str):
    case = find_case(case_id)
    source = get_case_record(case.identifier)["reference_prolog"]
    return attachment(source.encode(), f"{case_id}.pl", "text/plain")


@downloads.get("/downloads/annotations.<extension>")
def annotations(extension: str):
    if extension not in ("json", "zip"):
        abort(404)
    return send_file(DATA / f"annotations.{extension}", as_attachment=True,
                     download_name=f"uscis_aao_annotations.{extension}")


@downloads.get("/downloads/program-hashes.json")
def program_hashes():
    return send_file(DATA / "program_hashes.json")
