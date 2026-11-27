#!/usr/bin/env python3
"""Regenerate the manuscript's parallel-policy tables from completed reports."""
import argparse
import json
from pathlib import Path


POLICIES = ("fixed", "uniform", "adaptive", "transfer")


def report_at(path):
    report = json.loads(path.read_text())
    if report["checkpoint"]["phase"] != "complete":
        raise ValueError(f"finish the experiment before tabulation: {path}")
    return report


def result_columns(report):
    trials = report["results"]
    feasible = sum(t.get("training", {}).get("passes", False) for t in trials)
    if report["selected"] is None:
        outcome = "No training choice"
    elif report.get("meets_reference_constraints"):
        outcome = "Selection qualified"
    elif (report.get("baseline") or {}).get("qualified"):
        outcome = "Baseline qualified"
    else:
        outcome = "Unqualified"
    transfers = sum("transfer" in item for item in report["search"].get("decisions", []))
    return str(len(trials)), str(feasible), str(transfers), outcome


def emit_table(path, caption, label, header, rows):
    lines = [r"\begin{table}[htbp]", r"\centering", r"\small",
             r"\setlength{\tabcolsep}{4pt}",
             rf"\caption{{{caption}}}", rf"\label{{{label}}}",
             r"\begin{tabular}{" + "l" * len(header) + "}", r"\toprule",
             " & ".join(header) + r" \\", r"\midrule"]
    lines.extend(" & ".join(row) + r" \\" for row in rows)
    lines.extend([r"\bottomrule", r"\end{tabular}", r"\end{table}", ""])
    path.write_text("\n".join(lines))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--oxide", type=Path, required=True, help="extracted oxide evidence")
    parser.add_argument("--unary", type=Path, required=True, help="P/S run directory")
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=True)
    oxide = [(policy.title(), *result_columns(report_at(args.oxide / directory / "report.json")))
             for policy, directory in zip(POLICIES, ("single", "uniform", "adaptive", "transfer"))]
    unary = [(element, policy.title(), *result_columns(
        report_at(args.unary / f"{element}-{policy}" / "report.json")))
             for element in ("P", "S") for policy in POLICIES]
    columns = ("Policy", "Attempts", "Training passes", "Transfers", "Held-out outcome")
    emit_table(args.output / "oxide-results.tex",
               "Oxygen-oxide development study. The separate matched stock control qualified.",
               "tab:oxide", columns, oxide)
    emit_table(args.output / "unary-results.tex",
               "Frozen unary-polymorph study under a cap of 0.09 active single-core hours.",
               "tab:unary", ("Element", *columns), unary)


if __name__ == "__main__":
    main()
