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


def emit_semicore_table(study, output):
    lock = json.loads((study / "lock.json").read_text())
    groups = {}
    for job in lock["jobs"]:
        report = report_at(study / "runs" / job["id"] / "report.json")
        groups.setdefault((job["element"], job["policy"]), []).append(report)
    rows = []
    for (element, policy), reports in sorted(groups.items(), key=lambda group: (
            group[0][0], POLICIES.index(group[0][1]))):
        attempts = sum(len(report["results"]) for report in reports)
        feasible = sum(item.get("training", {}).get("passes", False)
                       for report in reports for item in report["results"])
        audits = sum(((report.get("qualification") or {}).get("audit") or {}).get("qualified", False)
                     for report in reports)
        transfers = sum("transfer" in step for report in reports
                        for step in report["search"].get("decisions", []))
        rows.append((element, policy.title(), str(attempts), str(feasible),
                     f"{audits}/{len(reports)}", str(transfers)))
    emit_table(output / "semicore-results.tex",
               "Matched ultrasoft semicore policies. Each run used five training attempts.",
               "tab:semicore", ("Element", "Policy", "Attempts", "Training passes", "Audit passes", "Transfers"),
               rows)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--oxide", type=Path, required=True, help="extracted oxide evidence")
    parser.add_argument("--unary", type=Path, required=True, help="P/S run directory")
    parser.add_argument("--semicore", type=Path, help="completed matched ultrasoft study")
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
    if args.semicore:
        emit_semicore_table(args.semicore, args.output)


if __name__ == "__main__":
    main()
