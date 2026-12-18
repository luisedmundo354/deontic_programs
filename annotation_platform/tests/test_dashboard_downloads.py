from io import BytesIO
import json
from zipfile import ZipFile

from lift_annotations.dashboard.dataset import DATA, get_case_record, load_case_catalogue


def test_individual_case_download_preserves_released_fields_and_program(client):
    case_id = "uscis_aee8e304"
    record = get_case_record(case_id)
    assert client.get(f"/cases/{case_id}/download.json").json == record
    program = client.get(f"/cases/{case_id}/program.pl")
    assert program.data == record["reference_prolog"].encode()
    assert "attachment" in program.headers["Content-Disposition"]
    assert client.get("/cases/unknown/program.pl").status_code == 404
    assert client.get("/downloads/annotations.py").status_code == 404


def test_filters_apply_across_pages_and_to_downloads(client):
    query = "outcome=Dismissed&reviewed=true"
    page = client.get(f"/?{query}")
    assert page.text.count('class="case-link"') == 19
    cases = client.get(f"/downloads/cases.json?{query}").json
    assert len(cases) == 19
    assert all(case["case_number"] in page.text and case["label"] == "Dismissed" for case in cases)
    assert len(client.get("/downloads/cases.json?page=2&hard=true").json) == 61
    assert client.get("/downloads/cases.json?year=2002").status_code == 400
    assert client.get("/downloads/cases.json?q=NO_MATCHING_USCIS_CASE").json == []


def test_full_download_streams_the_original_cases_in_explorer_order(client):
    response = client.get("/downloads/cases.json")
    assert response.is_streamed
    records = (json.loads(chunk) for chunk in response.response if chunk.startswith(b"{"))
    for case_id, record in zip(load_case_catalogue(), records, strict=True):
        assert record["id"] == case_id


def test_downloaded_reviews_match_the_export(client):
    annotations = client.get("/downloads/annotations.json")
    assert annotations.data == (DATA / "annotations.json").read_bytes()
    with ZipFile(BytesIO(client.get("/downloads/annotations.zip").data)) as archive:
        assert archive.read("uscis_aao_annotations.json") == annotations.data
