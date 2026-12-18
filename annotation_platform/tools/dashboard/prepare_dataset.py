"""Prepare the read-only USCIS release. Run from annotation_platform with python -m tools.dashboard.prepare_dataset."""

from collections import Counter
from datetime import datetime
from hashlib import sha256
import json
from pathlib import Path
import re
from shutil import copyfile
from urllib.request import urlopen
from zipfile import ZIP_DEFLATED, ZipFile

import pyarrow.parquet as parquet

from .official_sources import PLATFORM, SOURCES, is_decision_url, refresh_sources

REVISION = "25a4787a8350006a88cc087d91e8e31d1c5fb1ad"
CHECKSUMS = {
    "whole": "b09bfe59876f69ebe9c6e826049361a9127b05715a361f413b8d954e05ad437c",
    "hard": "c84ca300d720abbd2f6b60ca6f91a9c7e01e9e3b0836118a7dbeb4b3a3f63db6",
}
CACHE = PLATFORM / "instance/dashboard-release"
OUTPUT = PLATFORM / "lift_annotations/dashboard/data"
REVIEWS = PLATFORM.parent / "data/uscis_received_fact_review/uscis_aao_annotations.json"
FIELDS = {"id", "case_number", "text", "statutes", "question", "reference_prolog", "label", "class"}


def read_release(split: str) -> list[dict[str, str]]:
    path = CACHE / f"{split}.parquet"
    if not path.exists():
        url = f"https://huggingface.co/datasets/gydou/DeonticBench/resolve/{REVISION}/uscis-aao/{split}-00000-of-00001.parquet"
        with urlopen(url, timeout=90) as response:
            path.write_bytes(response.read())
    if sha256(path.read_bytes()).hexdigest() != CHECKSUMS[split]:
        raise ValueError(f"Checksum mismatch for {path}")
    records = parquet.read_table(path).to_pylist()
    for record in records:
        if set(record) != FIELDS or not all(isinstance(value, str) and value for value in record.values()):
            raise ValueError(f"Unexpected release fields in {record.get('id')}")
        if not re.fullmatch("uscis_[0-9a-f]{8}", record["id"]):
            raise ValueError("Invalid case identifier")
    return records


def validate_review(review: dict, record: dict[str, str]) -> None:
    if review["case_number"] != record["case_number"] or review["extracted_facts"]["text"] != record["text"]:
        raise ValueError(f"Different case text for {record['id']}")
    labels = {}
    for side in ("original_decision", "extracted_facts"):
        passage = review[side]
        labels[side] = {}
        for highlight in passage["highlights"]:
            identifier = highlight["highlight_id"]
            start, end = highlight["start_offset"], highlight["end_offset"]
            if (identifier in labels[side] or not 0 <= start < end <= len(passage["text"])
                    or passage["text"][start:end] != highlight["quoted_text"]):
                raise ValueError(f"Invalid highlight {identifier}")
            labels[side][identifier] = highlight["label"]
    linked = set()
    for relation in review["highlights_relations"]:
        label = {"supports": "supported", "contradicts": "contradictory"}[relation["relation_type"]]
        for side in labels:
            identifier = relation[f"{side}_highlight_id"]
            if labels[side].get(identifier) != label:
                raise ValueError(f"Invalid relation {relation['relation_id']}")
            linked.add(identifier)
    expected = {key for side in labels.values() for key, value in side.items() if value in {"supported", "contradictory"}}
    if linked != expected:
        raise ValueError(f"Unlinked annotation in {record['id']}")


def prepare_dataset(refresh_links: bool = False) -> None:
    CACHE.mkdir(parents=True, exist_ok=True)
    OUTPUT.mkdir(parents=True, exist_ok=True)
    records = read_release("whole")
    by_identifier = {record["id"]: record for record in records}
    numbers = {record["case_number"] for record in records}
    if len(records) != 507 or len(by_identifier) != 507 or len(numbers) != 507:
        raise ValueError("Expected 507 unique records and decision numbers")
    hard = read_release("hard")
    hard_ids = {record["id"] for record in hard}
    if len(hard) != 61 or len(hard_ids) != 61 or any(by_identifier[row["id"]] != row for row in hard):
        raise ValueError("Hard split does not match the release")
    reviews = json.loads(REVIEWS.read_text())["cases"]
    reviewed = {review["case_id"] for review in reviews}
    if len(reviews) != 30 or len(reviewed) != 30:
        raise ValueError("Expected 30 unique reviewed decisions")
    for review in reviews:
        validate_review(review, by_identifier[review["case_id"]])
    if refresh_links:
        refresh_sources(sorted(numbers))
    sources = json.loads(SOURCES.read_text())
    if sources.keys() != numbers or not all(is_decision_url(url, number) for number, url in sources.items()):
        raise ValueError("Invalid official PDF mapping")
    catalogue = []
    hashes = {}
    with ZipFile(OUTPUT / "cases.zip", "w", compression=ZIP_DEFLATED) as archive:
        for record in records:
            identifier = record["id"]
            number = record["case_number"]
            program = record["reference_prolog"].encode()
            if len(program) > 8192 or len(program.splitlines()) > 128:
                raise ValueError(f"Program exceeds the browser limit for {identifier}")
            hashes[identifier] = sha256(program).hexdigest()
            archive.writestr(f"{identifier}.json", json.dumps(record, ensure_ascii=False))
            catalogue.append(dict(
                identifier=identifier, case_number=number, outcome=record["label"],
                decision_date=datetime.strptime(number.split("_")[0], "%b%d%Y").date().isoformat(),
                classification=record["class"], hard=identifier in hard_ids, reviewed=identifier in reviewed,
                pdf_url=sources.get(number), search_text=record["text"].casefold(),
            ))
    catalogue.sort(key=lambda case: (case["decision_date"], case["case_number"]), reverse=True)
    (OUTPUT / "catalogue.json").write_text(json.dumps(catalogue, ensure_ascii=False))
    (OUTPUT / "program_hashes.json").write_text(json.dumps(hashes))
    copyfile(REVIEWS, OUTPUT / "annotations.json")
    copyfile(Path(__file__).with_name("evidence_example.json"), OUTPUT / "evidence_example.json")
    with ZipFile(OUTPUT / "annotations.zip", "w", compression=ZIP_DEFLATED) as archive:
        archive.write(REVIEWS, REVIEWS.name)
    print(f"{len(records)} cases, {len(sources)} PDF links, {len(reviews)} reviews, {len(hard)} hard")
    for field in ("class", "label"):
        print(field, Counter(row[field] for row in records))


if __name__ == "__main__":
    from argparse import ArgumentParser

    parser = ArgumentParser(description=__doc__)
    parser.add_argument("--refresh-links", action="store_true", help="Recheck official links online")
    prepare_dataset(parser.parse_args().refresh_links)
