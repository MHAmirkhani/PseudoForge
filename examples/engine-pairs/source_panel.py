#!/usr/bin/env python3
"""Run paired installed executables with identical native generator inputs."""
import argparse
import json
import os
import shutil
import subprocess
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

from run import ARMS, design, run_arm
from pf_native_diagnostics import matched_atomic_score
from pf_native_screen import BIN_ENV, binary_identity
from pf_cutoff_reference import measure


def evaluate(output, engine, paths, timeout, env, pw=None):
    pair = []
    for label, path in zip(("default", "alternative"), paths):
        root = output / "runs" / label
        root.mkdir(parents=True, exist_ok=True)
        binary = binary_identity(design, engine, path)
        arm = run_arm(root, engine, timeout, {**env, BIN_ENV[engine]: str(path)}, False, "He",
                      source_pair=True)
        if arm["binary_sha256"] != binary["sha256"]:
            raise ValueError(f"{engine}: generator did not use the selected executable")
        trial = arm["trials"][0]
        trial["id"] = label
        trial["binary"] = binary
        if "output" in trial:
            generated = root / trial["output"]
            trial["output"] = str(generated.relative_to(output))
            if pw and arm["format"] == "upf":
                try:
                    trial["cutoff_comparison"] = measure(design, pw, arm, arm["family"], generated,
                                                          generated.parent.parent, env, None, lambda: None)
                except (OSError, ValueError) as error:
                    trial["cutoff_error"] = str(error)
        pair.append(trial)
    base, trial = pair
    same_inputs = bool(base.get("input_sha256") and base["input_sha256"] == trial.get("input_sha256"))
    same_bytes = bool(base.get("sha256") and base["sha256"] == trial.get("sha256"))
    result = {"same_native_inputs": same_inputs, "same_output_bytes": same_bytes}
    a, b = (matched_atomic_score(engine, base, row) for row in pair)
    if same_inputs and a and b and a[0] == b[0]:
        result.update(metric=a[0], baseline=a[1], alternative=b[1],
                      reduction_percent=100 * (a[1] - b[1]) / a[1] if a[1] else None)
    if same_inputs and all(row.get("cutoff_comparison", {}).get("resolved") for row in pair):
        a, b = (row["cutoff_comparison"] for row in pair)
        if a["valence_electrons"] == b["valence_electrons"]:
            before, after = (row["error_Ry_atom"] for row in (a, b))
            result["qe_cutoff"] = {"baseline_Ry_atom": before, "alternative_Ry_atom": after,
                                   "paired_drift_Ry_atom": a["drift_Ry_atom"] + b["drift_Ry_atom"],
                                   "reduction_percent": 100 * (before - after) / before if before else None}
    arm.pop("atomic_comparison")
    for key in ("binary", "binary_sha256"):
        arm.pop(key)
    return {**arm, "trials": pair, "pair": result}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("-o", "--output", required=True, type=Path)
    parser.add_argument("--pair", action="append", required=True, nargs=3,
                        metavar=("ENGINE", "BASE_EXECUTABLE", "ALT_EXECUTABLE"))
    parser.add_argument("--timeout", type=int, default=1200)
    parser.add_argument("--jobs", type=int, default=1)
    parser.add_argument("--pw", help="check cutoff convergence of UPF pairs using this pw.x")
    args = parser.parse_args()
    if args.timeout < 1 or args.jobs < 1:
        parser.error("jobs and timeout must be positive")
    pw = shutil.which(args.pw) if args.pw else None
    if args.pw and not pw:
        parser.error("provide an installed pw.x")
    pairs = {}
    for engine, first, second in args.pair:
        if engine not in ARMS or engine in pairs:
            parser.error(f"unknown or duplicate generator: {engine}")
        paths = [Path(name).expanduser().resolve() for name in (first, second)]
        if paths[0] == paths[1] or not all(p.is_file() and os.access(p, os.X_OK) for p in paths):
            parser.error(f"{engine} needs two distinct executable paths")
        pairs[engine] = paths
    output = args.output.resolve()
    output.mkdir()
    env = dict(os.environ, OMP_NUM_THREADS="1", OPENBLAS_NUM_THREADS="1", MKL_NUM_THREADS="1")
    env.setdefault("OMPI_MCA_btl", "^uct")
    report = {"schema_version": 1, "scope": "identical-input source build comparison",
              "runner_sha256": design.digest(__file__), "arms": []}
    if pw:
        report["solver"] = {"path": pw, "sha256": design.digest(pw)}
    arms = {}
    with ThreadPoolExecutor(max_workers=args.jobs) as pool:
        pending = {pool.submit(evaluate, output, engine, paths, args.timeout, env, pw): engine
                   for engine, paths in pairs.items()}
        for job in as_completed(pending):
            engine = pending[job]
            try:
                arms[engine] = job.result()
            except (OSError, ValueError, subprocess.SubprocessError) as error:
                arms[engine] = {"engine": engine, "trials": [], "error": str(error)}
            report["arms"] = [arms[key] for key in pairs if key in arms]
            design.write_json(output / "report.json", report)
    print(json.dumps({key: arm.get("pair", arm.get("error")) for key, arm in arms.items()}, indent=2))
    return 0 if all(arm.get("pair", {}).get("same_native_inputs") for arm in arms.values()) else 2


if __name__ == "__main__":
    raise SystemExit(main())
