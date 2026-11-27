#!/usr/bin/env python3
"""Check the eight unary runs using raw QE outputs and frozen inputs."""
import argparse
from itertools import islice
import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "final-campaign"))
from native_audit import check_report
from pf_design import adaptive_trials, load_protocol, order_trials, verify_inputs


def verify(root, report_path):
    report = json.loads(report_path.read_text())
    if report["checkpoint"]["phase"] != "complete":
        raise ValueError(f"incomplete run: {report_path.parent.name}")
    archive = report_path.parent / "protocol-inputs"
    verify_inputs(archive, report["checkpoint"]["inputs"])
    protocol = load_protocol(archive / "protocol.json")
    trials = [(candidate, None) for candidate in protocol["candidates"]]
    search = report["search"]
    decisions = []
    if search["strategy"] in ("adaptive", "bayesian"):
        planned = adaptive_trials(trials, search, report["results"], decisions,
                                  protocol["convergence"]["tolerance_fraction"])
    else:
        planned = iter(order_trials(trials, search))
    replayed = [candidate["id"] for candidate, _ in islice(planned, len(report["results"]))]
    if replayed != search["trial_order"] or decisions != search.get("decisions", []):
        raise ValueError(f"allocation history differs: {report_path.parent.name}")
    return {"outcome": report["outcome"], "selected": report["selected"],
            "baseline": (report.get("baseline") or {}).get("id"),
            "measurements_checked": len(check_report(root, report_path))}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("runs", type=Path)
    args = parser.parse_args()
    root = args.runs.resolve()
    runs = (f"{element}-{policy}" for element in ("P", "S")
            for policy in ("fixed", "uniform", "adaptive", "transfer"))
    print(json.dumps({name: verify(root, root / name / "report.json") for name in runs}, indent=2))


if __name__ == "__main__":
    main()
