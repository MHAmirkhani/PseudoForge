"""Run one locked QE study block, or the independent silicon calibration."""

import argparse
import json
from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools"))
import pf_design as design


def verify_tree(root, hashes):
    for name, checksum in hashes.items():
        file = (root / name).resolve(strict=True)
        if not file.is_relative_to(root) or design.digest(file) != checksum:
            raise ValueError(f"{name}: file differs from the frozen campaign")


def verified_plan(frozen, pw):
    lock_path = frozen / "campaign-lock.json"
    plan = json.loads(lock_path.read_text())
    verify_tree(frozen, plan["frozen_sha256"])
    verify_tree(ROOT, plan["code_sha256"])
    if design.digest(pw) != plan["solver_sha256"]:
        raise ValueError("QE launcher differs from the frozen campaign")
    return plan


def calibrate(frozen, output, pw, plan):
    input_path = frozen / "Si" / "protocol.json"
    protocol = design.load_protocol(input_path)
    raw = json.loads(input_path.read_text())
    for case in raw["benchmarks"]:
        case["input"] = str(input_path.parent / case["input"])
    output.mkdir()
    statuses = {}
    for candidate in protocol["candidates"]:
        name = candidate["id"]
        spec = {**raw, "candidates": [candidate], "search": {
            "strategy": "uniform", "seed": plan["seeds"][0], "max_trials": 1,
            "training_core_hours": plan["active_training_core_hours_per_policy"],
        }}
        path = output / (name + ".json")
        design.write_json(path, spec)
        with (output / (name + ".log")).open("w") as log:
            completed = subprocess.run([str(ROOT / "pseudoforge"), "design", str(path), "--pw", str(pw),
                                        "-o", str(output / name)], stdout=log, stderr=log)
        statuses[name] = completed.returncode
        design.write_json(output / "control-status.json", statuses)
    return int(any(status not in (0, 2) for status in statuses.values()))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("frozen", type=Path)
    parser.add_argument("element", choices=("C", "Al", "Si"))
    parser.add_argument("--pw", type=Path, required=True)
    parser.add_argument("-o", "--output", type=Path, required=True)
    args = parser.parse_args()
    frozen = args.frozen.resolve(strict=True)
    pw = args.pw.resolve(strict=True)
    output = args.output.resolve()
    try:
        plan = verified_plan(frozen, pw)
        if args.element == "Si":
            return calibrate(frozen, output, pw, plan)
        source = frozen / args.element
        return subprocess.call([sys.executable, str(ROOT / "examples/design-si-eos/compare_search.py"),
                                str(source / "protocol.json"), "--pw", str(pw), "-o", str(output),
                                "--donor-proposal", str(source / "donor.json"),
                                "--policies", *plan["policies"], "--seeds", *map(str, plan["seeds"]),
                                "--single-arm", *plan["single_arm"], "--max-trials",
                                str(plan["maximum_trials_per_policy"]), "--core-hours",
                                str(plan["active_training_core_hours_per_policy"])])
    except (ValueError, OSError) as error:
        parser.exit(1, str(error) + "\n")


if __name__ == "__main__":
    sys.exit(main())
