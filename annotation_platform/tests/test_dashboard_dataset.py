from collections import Counter
from hashlib import sha256
import json

from lift_annotations.dashboard.dataset import DATA, case_record_bytes, load_case_catalogue, published_reviews


def test_published_release_membership_and_source_integrity():
    cases = load_case_catalogue()
    assert len(cases) == len({c.case_number for c in cases.values()}) == 507
    assert Counter(c.outcome for c in cases.values()) == {"Accepted": 88, "Dismissed": 318, "Remanded": 101}
    assert Counter(c.classification for c in cases.values()) == {"determinate": 428, "open_texture": 79}
    assert sum(c.hard for c in cases.values()) == 61
    assert len(published_reviews()) == 30
    assert {c.identifier for c in cases.values() if c.reviewed} == set(published_reviews())
    hashes = json.loads((DATA / "program_hashes.json").read_text())
    assert hashes.keys() == cases.keys()
    for case, raw_record in zip(cases.values(), case_record_bytes(cases.values()), strict=True):
        record = json.loads(raw_record)
        assert case.identifier == record["id"]
        assert case.outcome == record["label"]
        assert case.case_number == record["case_number"]
        assert sha256(record["reference_prolog"].encode()).hexdigest() == hashes[case.identifier]
        if case.reviewed:
            assert published_reviews()[case.identifier]["extracted_facts"]["text"] == record["text"]


def test_official_links_identify_each_decision():
    from urllib.parse import unquote, urlparse

    for case in load_case_catalogue().values():
        parsed = urlparse(case.pdf_url)
        assert parsed.scheme == "https"
        assert parsed.netloc == "www.uscis.gov"
        assert unquote(parsed.path).split("/")[-1].lower() == f"{case.case_number}.pdf".lower()
