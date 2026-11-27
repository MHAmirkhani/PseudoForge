"""Verify recorded QE measurements and potential fingerprints from the native evidence."""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import re
import sys

from study import ROOT, canonical_json, sha256_file

sys.path.insert(0, str(ROOT / "tools"))
from pf_design import parse_qe  # noqa: E402


def check_report(evidence, report_path):
    report = json.loads(report_path.read_text())
    checks = []
    for result in report["results"]:
        candidate = result["id"]
        project = report_path.parent / result.get("project", candidate)
        pseudos = result.get("pseudo_sha256", {})
        for filename, expected in pseudos.items():
            if sha256_file(project / "pseudos" / filename) != expected:
                raise ValueError(f"{project}: archived potential changed: {filename}")

        stages = [result.get("training") or {}]
        if pool := report.get("qualification"):
            stages.extend(entry["test"] for entry in pool["results"] if entry["id"] == candidate)
            audit = pool.get("audit") or {}
            if candidate == audit.get("id"):
                stages.append(audit["test"])
        else:
            if candidate == report.get("selected"):
                stages.append(report.get("test") or {})
            baseline = report.get("baseline") or {}
            if candidate == baseline.get("id") and candidate != report.get("selected"):
                stages.append(baseline.get("test") or {})
        for stage in stages:
            work_root = report_path.parent / stage["project"] if "project" in stage else project
            assessments = [("benchmarks", stage)]
            assessments.extend((f"convergence-{i}", entry.get("assessment", {}))
                               for i, entry in enumerate(stage.get("convergence", {}).get("levels", []), 1))
            for folder, assessment in assessments:
                for case in assessment.get("cases", []):
                    for index, expected in enumerate(case["measurements"], 1):
                        work = work_root / folder / case["id"] / str(index)
                        input_path = work / "input.in"
                        output_path = work / "output.out"
                        template = input_path.read_text()
                        atom_count = int(re.search(r"\bnat\s*=\s*(\d+)", template, re.I)[1])
                        species_count = int(re.search(r"\bntyp\s*=\s*(\d+)", template, re.I)[1])
                        species = template.split("ATOMIC_SPECIES\n", 1)[1].splitlines()[:species_count]
                        selected_pseudos = {row.split()[2]: pseudos[row.split()[2]] for row in species}
                        actual = parse_qe(output_path.read_text(), atom_count)
                        if actual != expected:
                            raise ValueError(f"{output_path}: native measurement differs from report")
                        checks.append({
                            "directory": str(work.relative_to(evidence)),
                            "input_sha256": sha256_file(input_path), "output_sha256": sha256_file(output_path),
                            "pseudos_sha256": selected_pseudos,
                        })
    return checks


def inspect(evidence):
    patterns = (
        "runs/*/*/seed_*/design_out/report.json",
        "intake/*/design_*/report.json",
        "kfine_cache/*/*/design_out/report.json",
    )
    reports = sorted({path for pattern in patterns for path in evidence.glob(pattern)})
    if not reports:
        raise ValueError("No native QE project reports were found")
    cases = [item for path in reports for item in check_report(evidence, path)]
    return {"reports_checked": len(reports), "measurements_checked": len(cases), "measurements": cases}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("evidence", type=Path)
    args = parser.parse_args()
    print(canonical_json(inspect(args.evidence.resolve())), end="")
