"""Measure the AAO scorer on an isolated dyno before turning it on for reviewers."""

import argparse
import json
import math
from pathlib import Path
import resource
from time import monotonic

from . import create_app
from .evidence_blocks import evidence_blocks, opposite_side
from .evidence_model import load_evidence_model
from .evidence_scoring import score_selection
from .review_validation import SpanSide
from .uscis_fact_review_import import INFERENCE_PACKAGE_PATH


SIDES: tuple[SpanSide, ...] = ("source", "representation")
ORDINARY_TARGET_SECONDS = 5
REQUEST_TARGET_SECONDS = 15


def measure_selection(
    model_directory: Path, case: dict, side: SpanSide, *, full_pane: bool,
) -> dict:
    selected_text = case[side + "_text"]
    if not full_pane:
        first_block = evidence_blocks(selected_text)[0]
        selected_text = selected_text[first_block.start:first_block.end]
    candidates = case[opposite_side(side) + "_text"]
    start = monotonic()
    request_times = []
    scored_count = 0
    cursor: int | None = 0
    while cursor is not None:
        request_start = monotonic()
        page = score_selection(model_directory, side, selected_text, candidates, cursor)
        request_times.append(monotonic() - request_start)
        scored_count += len(page["blocks"])
        cursor = page["next_cursor"]
    if scored_count != len(evidence_blocks(candidates)):
        raise RuntimeError("A benchmark result is missing candidate blocks.")
    return {"case": case["case_number"], "side": side, "seconds": monotonic() - start,
            "max_request_seconds": max(request_times), "blocks": scored_count}


def benchmark(model_directory: Path, memory_limit_mib: int) -> dict:
    cold_start = monotonic()
    model = load_evidence_model(model_directory)
    cold_load_seconds = monotonic() - cold_start
    cases = json.loads(INFERENCE_PACKAGE_PATH.read_text(encoding="utf-8"))["cases"]
    ordinary = [measure_selection(model_directory, case, side, full_pane=False)
                for case in cases for side in SIDES]
    ordinary_peak_rss = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024
    print(f"Scored {len(ordinary)} ordinary selections. Peak RSS {ordinary_peak_rss:.1f} MiB.", flush=True)
    full_panes = []
    for side in SIDES:
        longest_case = max(cases, key=lambda case: len(model.tokenizer.encode(case[side + "_text"]).ids))
        print(f"Scoring full {side} pane for {longest_case['case_number']}.", flush=True)
        full_panes.append(measure_selection(model_directory, longest_case, side, full_pane=True))
    ordinary_times = sorted(row["seconds"] for row in ordinary)
    p95_seconds = ordinary_times[math.ceil(.95 * len(ordinary_times)) - 1]
    max_request_seconds = max(row["max_request_seconds"] for row in ordinary + full_panes)
    peak_rss_mib = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024
    passed = (p95_seconds <= ORDINARY_TARGET_SECONDS and max_request_seconds < REQUEST_TARGET_SECONDS
              and peak_rss_mib < .8 * memory_limit_mib and cold_load_seconds < REQUEST_TARGET_SECONDS)
    return {
        "ordinary_selections": len(ordinary), "ordinary_p95_seconds": p95_seconds,
        "full_pane_selections": full_panes, "max_request_seconds": max_request_seconds,
        "cold_model_load_seconds": cold_load_seconds, "peak_rss_mib": peak_rss_mib,
        "memory_limit_mib": memory_limit_mib, "passed": passed,
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--model-directory", type=Path, required=True)
    parser.add_argument("--memory-mib", type=int, required=True)
    arguments = parser.parse_args()
    app = create_app()
    with app.app_context():
        report = benchmark(arguments.model_directory, arguments.memory_mib)
    print(json.dumps(report))
    raise SystemExit(0 if report["passed"] else 1)
