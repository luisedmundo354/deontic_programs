"""Check the pinned USCIS programs against native SWI-Prolog and browser results."""

from argparse import ArgumentParser
from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
import json
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory

from lift_annotations.dashboard.dataset import DATA, case_record_bytes, load_case_catalogue


def run_native_program(directory: Path, record: dict[str, str], expected_hash: str) -> str:
    source = record["reference_prolog"].encode()
    if sha256(source).hexdigest() != expected_hash:
        raise ValueError(f"Checksum mismatch for {record['id']}")
    path = directory / f"{record['id']}.pl"
    path.write_bytes(source)
    result = subprocess.run(["swipl", "-q", "-f", str(path)], capture_output=True, timeout=5, text=True)
    if result.returncode or "ERROR:" in result.stderr:
        raise ValueError(f"{path.name} failed: {result.stderr}")
    return result.stdout.strip()


def verify_programs(browser_results: Path | None) -> None:
    browser = json.loads(browser_results.read_text()) if browser_results else None
    hashes = json.loads((DATA / "program_hashes.json").read_text())
    catalogue = load_case_catalogue()
    if browser is not None and browser.keys() != catalogue.keys():
        raise ValueError("Browser results must cover every case exactly once")
    with TemporaryDirectory() as temporary, ThreadPoolExecutor(max_workers=4) as workers:
        jobs = {}
        for raw in case_record_bytes(catalogue.values()):
            record = json.loads(raw)
            identifier = record["id"]
            jobs[identifier] = workers.submit(run_native_program, Path(temporary), record, hashes[identifier])
        mismatches = []
        for identifier, job in jobs.items():
            expected = catalogue[identifier].outcome
            actual = job.result()
            if actual != expected or (browser is not None and browser[identifier] != actual):
                mismatches.append((identifier, expected, actual, browser and browser[identifier]))
    if mismatches:
        raise ValueError(f"Expected, native, browser discrepancies: {mismatches}")
    print(f"{len(jobs)} programs matched the release in native SWI-Prolog" +
          (" and the browser" if browser is not None else ""))


if __name__ == "__main__":
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("--browser-results", type=Path)
    verify_programs(parser.parse_args().browser_results)
