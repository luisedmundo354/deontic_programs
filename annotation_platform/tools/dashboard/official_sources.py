"""Refresh the list of AAO decision links verified against the USCIS index."""

from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime
import json
from pathlib import Path
from urllib.parse import unquote, urljoin, urlparse

from bs4 import BeautifulSoup
import requests
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry


INDEX_URL = "https://www.uscis.gov/administrative-appeals/aao-decisions/aao-non-precedent-decisions"
SOURCES = Path(__file__).with_name("official_sources.json")
PLATFORM = Path(__file__).resolve().parents[2]


def is_decision_url(url: str, case_number: str) -> bool:
    parsed = urlparse(url)
    return (parsed.scheme == "https" and parsed.netloc == "www.uscis.gov"
            and parsed.path.startswith("/sites/default/files/err/")
            and Path(unquote(parsed.path)).name.lower() == f"{case_number}.pdf".lower())


def read_index(session: requests.Session, **parameters: int | str) -> BeautifulSoup:
    response = session.get(INDEX_URL, params=parameters, timeout=30)
    response.raise_for_status()
    return BeautifulSoup(response.content, "html.parser")


def verify_pdf(session: requests.Session, case_number: str, url: str) -> bool:
    if not is_decision_url(url, case_number):
        return False
    with session.get(url, timeout=30, stream=True) as response:
        response.raise_for_status()
        return is_decision_url(response.url, case_number) and next(response.iter_content(5), b"") == b"%PDF-"


def verify_month(year_key: str, month: int, numbers: list[str], known: dict[str, str]) -> dict[str, str]:
    remaining = {number.lower(): number for number in numbers}
    verified = {}
    with requests.Session() as session:
        retries = Retry(total=2, backoff_factor=1, status_forcelist=(429, 500, 502, 503, 504))
        session.mount("https://", HTTPAdapter(max_retries=retries))

        def check(number: str, url: str) -> None:
            try:
                if verify_pdf(session, number, url):
                    verified[number] = url
                    remaining.pop(number.lower())
            except requests.RequestException as error:
                print(number, error, flush=True)

        for number in numbers:
            if number in known:
                check(number, known[number])
        page = 0
        while remaining:
            document = read_index(session, m=month, y=year_key, items_per_page=100, page=page)
            for link in document.select("a[href]"):
                url = urljoin(INDEX_URL, link["href"])
                filename = Path(unquote(urlparse(url).path))
                number = remaining.get(filename.stem.lower())
                if number and filename.suffix.lower() == ".pdf":
                    check(number, url)
            if not document.select_one('a[rel="next"]'):
                break
            page += 1
    return verified


def refresh_sources(numbers: list[str]) -> None:
    with requests.Session() as session:
        years = {option.get_text(strip=True): option["value"]
                 for option in read_index(session).select('select[name="y"] option')}
    groups = defaultdict(list)
    for number in numbers:
        date = datetime.strptime(number.split("_")[0], "%b%d%Y")
        groups[years[str(date.year)], date.month].append(number)
    fixture = PLATFORM / "lift_annotations/fixtures/uscis_inference_fact_review.json"
    known = {case["case_number"]: case["review_context"]["decision_url"] for case in json.loads(fixture.read_text())["cases"]}
    if SOURCES.exists():
        known.update(json.loads(SOURCES.read_text()))
    verified = {}
    with ThreadPoolExecutor(max_workers=4) as workers:
        tasks = {workers.submit(verify_month, year, month, group, known): group
                 for (year, month), group in groups.items()}
        for future in as_completed(tasks):
            try:
                verified.update(future.result())
            except requests.RequestException as error:
                print(tasks[future], error, flush=True)
            print(f"Verified {len(verified)} of {len(numbers)}", flush=True)
    print("Unresolved", sorted(set(numbers) - verified.keys()))
    if len(verified) != len(numbers):
        raise ValueError("Incomplete link verification. Existing source map preserved.")
    SOURCES.write_text(json.dumps(verified, indent=2, sort_keys=True) + "\n")
