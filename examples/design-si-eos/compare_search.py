#!/usr/bin/env python3
"""Compare prespecified search strategies on one frozen QE protocol."""
import argparse
import json
from pathlib import Path
import random
import shutil
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools"))
import pf_design as design

STRATEGIES = ("random", "uniform", "adaptive", "bayesian")
DONOR_POLICY = "adaptive-donor"


def summarize(run, returncode, report):
    if report.get("checkpoint", {}).get("phase") != "complete" or returncode not in (0, 2):
        raise ValueError(f"{run}: design stopped with exit status {returncode}; inspect its report and log")
    costs = report["resource_accounting"]
    return {"strategy": report["search"]["strategy"], "seed": report["search"]["seed"],
            "search_order": report["search"]["trial_order"], "selected": report["selected"],
            "meets_reference_constraints": report["meets_reference_constraints"],
            "elapsed_training_core_hours": costs["training_elapsed_core_hours"],
            "training_cpu_seconds": costs["training_trial_cpu_seconds"], "setup_cpu_seconds": costs["setup_cpu_seconds"],
            "heldout_cpu_seconds": costs.get("heldout_cpu_seconds", 0),
            "worst_heldout_error_ratio": (report["test"] or {}).get("worst_normalized_error")}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("protocol", type=Path)
    parser.add_argument("-o", "--output", type=Path, required=True)
    parser.add_argument("--pw", required=True)
    parser.add_argument("--seeds", type=int, nargs="+", required=True)
    parser.add_argument("--core-hours", type=float, required=True)
    parser.add_argument("--max-trials", type=int)
    parser.add_argument("--single-arm", nargs=2, metavar=("ENGINE", "FAMILY"),
                        help="also give Bayesian search a fixed engine/formulation chosen on development data")
    parser.add_argument("--donor-proposal", type=Path,
                        help="frozen proposal containing a candidate id, replacement options and mapping evidence")
    parser.add_argument("--policies", nargs="+", choices=(*STRATEGIES, "single-arm-bayesian", DONOR_POLICY),
                        help="run only the named policies")
    args = parser.parse_args()
    budget = design.finite(args.core_hours, "core-hour budget", positive=True)
    if not 0 < budget <= sys.float_info.max / 3600:
        parser.error("core-hour budget cannot be represented in seconds")
    if len(set(args.seeds)) != len(args.seeds) or any(not 0 <= seed < 2**64 for seed in args.seeds):
        parser.error("provide distinct unsigned 64-bit seeds")
    solver = shutil.which(args.pw)
    if not solver:
        parser.error("provide a local pw.x")
    solver = Path(solver).resolve()
    source = args.protocol.resolve(strict=True)
    original = source.read_bytes()
    protocol = design.load_protocol(source)
    if source.read_bytes() != original:
        raise ValueError("protocol changed during validation")
    policies = args.policies or [*STRATEGIES, *(("single-arm-bayesian",) if args.single_arm else ()),
                                *((DONOR_POLICY,) if args.donor_proposal else ())]
    if len(set(policies)) != len(policies) or ("single-arm-bayesian" in policies and not args.single_arm):
        parser.error("supply distinct policies and a fixed arm for single-arm-bayesian")
    if DONOR_POLICY in policies and ("adaptive" not in policies or not args.donor_proposal):
        parser.error("adaptive-donor requires the paired adaptive policy and a donor proposal")
    donor_record = {}
    if args.donor_proposal:
        donor_bytes = args.donor_proposal.read_bytes()
        donor_record = json.loads(donor_bytes, object_pairs_hook=design.unique_keys)
        design.keys(donor_record, {"candidate_id", "options", "evidence"}, "donor proposal")
        matching = [item for item in protocol["candidates"] if item["id"] == donor_record.get("candidate_id")]
        if len(matching) != 1 or donor_record.get("options") == matching[0]["options"]:
            parser.error("donor proposal must change one existing candidate's options")
        if not isinstance(donor_record.get("evidence"), dict) or not donor_record["evidence"]:
            parser.error("donor proposal must contain mapping evidence")
        design.option_args(donor_record["options"])
    arm_ids = set()
    if args.single_arm:
        arm_ids = {item["id"] for item in protocol["candidates"]
                   if [item["engine"], item["family"]] == args.single_arm}
        if not arm_ids:
            parser.error("the fixed arm has no candidates in this protocol")
    limit = len(protocol["candidates"]) if args.max_trials is None else args.max_trials
    if not 1 <= limit <= len(protocol["candidates"]):
        parser.error("--max-trials must be within the expanded candidate count")
    output = args.output.resolve()
    output.mkdir()
    archive = output / "protocol-inputs"
    hashes = design.archive_protocol(protocol, original, archive)
    base = json.loads((archive / "protocol.json").read_text())
    for case in base["benchmarks"]:
        case["input"] = str(archive / case["input"])
    base["fixed_pseudos"] = {symbol: str(archive / file) for symbol, file in base["fixed_pseudos"].items()}
    fixed_candidates = [item for item in base["candidates"] if item["id"] in arm_ids]
    if donor_record:
        donor_path = output / "donor-proposal.json"
        donor_path.write_bytes(donor_bytes)
        donor_candidates = [
            {**item, "options": donor_record["options"]} if item["id"] == donor_record["candidate_id"] else item
            for item in base["candidates"]
        ]
    runs = []
    run_policies = {}
    for seed in args.seeds:
        order = list(policies)
        random.Random(seed).shuffle(order)
        for policy in order:
            run = f"{seed}-{policy}"
            fixed = policy == "single-arm-bayesian"
            candidates = fixed_candidates if fixed else base["candidates"]
            strategy = "bayesian" if fixed else policy
            if policy == DONOR_POLICY:
                candidates = donor_candidates
                strategy = "adaptive"
            case_protocol = {**base, "candidates": candidates,
                             "search": {"strategy": strategy, "seed": seed,
                                        "max_trials": min(limit, len(candidates)), "training_core_hours": budget}}
            path = output / (run + ".json")
            design.write_json(path, case_protocol)
            design.load_protocol(path)
            runs.append(run)
            run_policies[run] = policy
    manifest = {"scope": "paired local one-logical-CPU training budgets; setup and holdout measured separately",
                "input_sha256": hashes, "solver_sha256": design.digest(solver), "training_core_hours": budget,
                "max_trials": limit, "seeds": args.seeds, "run_order": runs,
                "run_policies": run_policies, "fixed_arm": args.single_arm,
                "run_protocol_sha256": {run: design.digest(output / (run + ".json")) for run in runs}}
    if donor_record:
        manifest["donor_proposal_sha256"] = design.digest(donor_path)
    design.write_json(output / "comparison-plan.json", manifest)
    evidence = []
    for run in runs:
        path = output / run
        command = [str(ROOT / "pseudoforge"), "design", str(path.with_suffix(".json")),
                   "--pw", str(solver), "-o", str(path)]
        with path.with_suffix(".log").open("w") as log:
            completed = subprocess.run(command, stdout=log, stderr=log)
        report_path = path / "report.json"
        try:
            report = json.loads(report_path.read_text())
            summary = summarize(run, completed.returncode, report)
        except (ValueError, OSError) as error:
            summary = {"state": "incomplete", "exit_status": completed.returncode, "error": str(error)}
        evidence.append({**summary, "run": run, "policy": run_policies[run]})
        design.write_json(output / "comparison-results.json", {"runs": evidence})
        print(run, summary.get("selected"), summary.get("meets_reference_constraints"), flush=True)
    if any(run.get("state") == "incomplete" for run in evidence):
        return 1
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (ValueError, OSError) as error:
        sys.exit(f"compare search: {error}")
