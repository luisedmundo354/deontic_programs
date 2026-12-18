"""Read the published release snapshot without accessing private assignments."""

from collections.abc import Iterable, Iterator
from dataclasses import dataclass
from functools import cache
import json
from pathlib import Path
from zipfile import ZipFile

DATA = Path(__file__).with_name("data")


@dataclass(frozen=True, slots=True)
class CaseSummary:
    identifier: str
    case_number: str
    decision_date: str
    outcome: str
    classification: str
    hard: bool
    reviewed: bool
    pdf_url: str | None
    search_text: str

    @property
    def year(self) -> str:
        return self.decision_date[:4]


@cache
def load_case_catalogue() -> dict[str, CaseSummary]:
    return {row["identifier"]: CaseSummary(**row) for row in json.loads((DATA / "catalogue.json").read_text())}


@cache
def published_reviews() -> dict[str, dict]:
    return {case["case_id"]: case for case in json.loads((DATA / "annotations.json").read_text())["cases"]}


def case_record_bytes(cases: Iterable[CaseSummary]) -> Iterator[bytes]:
    with ZipFile(DATA / "cases.zip") as archive:
        for case in cases:
            yield archive.read(f"{case.identifier}.json")


def get_case_record(case_identifier: str) -> dict[str, str]:
    case = load_case_catalogue()[case_identifier]
    return json.loads(next(case_record_bytes([case])))


@cache
def evidence_example() -> dict:
    return json.loads((DATA / "evidence_example.json").read_text())
