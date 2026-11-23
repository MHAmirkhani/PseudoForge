#!/usr/bin/env python3
"""Compare preregistered equal-size QE candidate panels on distinct material families."""
import argparse
from concurrent.futures import ThreadPoolExecutor
import json
import os
from pathlib import Path
import shutil
import sys
import time

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "tools"))
import pf_design as design
from evaluate_qe import eos_score, paired_result


def load_panels(path):
    data = json.loads(path.read_text())
    design.keys(data, {"baseline", "panels", "candidates"}, "panel manifest")
    baseline = design.identifier(data["baseline"], "baseline ID")
    panels = data["panels"]
    if not isinstance(panels, dict) or len(panels) < 2:
        raise ValueError("provide at least two named panels")
    for name, trials in panels.items():
        design.identifier(name, "panel name")
        if not isinstance(trials, list) or not trials or len(trials) != len(set(trials)) or baseline in trials:
            raise ValueError(f"{name}: expected distinct alternative IDs without the shared baseline")
    if len({len(trials) for trials in panels.values()}) != 1:
        raise ValueError("panel alternatives must have the same count")
    required = {baseline, *(name for trials in panels.values() for name in trials)}
    if set(data["candidates"]) != required:
        raise ValueError("declare every candidate used by the panels")
    for name, item in data["candidates"].items():
        design.identifier(name, "candidate ID")
        design.keys(item, {"file", "sha256", "engine", "family", "provenance"}, f"candidate {name}")
        design.identifier(item["engine"], "engine")
        if item["family"] not in ("paw", "us", "nc"):
            raise ValueError(f"{name}: expected NC, US or PAW")
        source = (path.parent / item["file"]).resolve(strict=True)
        if source.suffix.lower() != ".upf" or not source.is_file() or design.digest(source) != item["sha256"]:
            raise ValueError(f"{name}: UPF is missing or has a different digest")
        item["file"] = str(source)
    return data


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("protocol", type=Path)
    parser.add_argument("manifest", type=Path)
    parser.add_argument("--pw", required=True)
    parser.add_argument("--jobs", type=int, default=2)
    parser.add_argument("--replay-fixed", action="store_true",
                        help="report held-out diagnostics for each preregistered single challenger, even if ineligible")
    parser.add_argument("-o", "--output", type=Path, required=True)
    args = parser.parse_args()
    solver = shutil.which(args.pw)
    if not solver or args.jobs < 1:
        parser.error("supply pw.x and a positive job count")
    solver = str(Path(solver).resolve())
    original = args.protocol.read_bytes()
    protocol = design.load_protocol(args.protocol)
    if (args.protocol.read_bytes() != original or "convergence" not in protocol or any(
            "group" not in case or set(case["tolerances"]) != {"relative_energy_Ry_atom"}
            or case["reference"]["kind"] != "all-electron" for case in protocol["benchmarks"])):
        parser.error("provide separate EOS groups, all-electron targets, and a convergence ladder")
    original_panels = args.manifest.read_bytes()
    manifest = load_panels(args.manifest)
    if args.manifest.read_bytes() != original_panels:
        parser.error("the panel manifest changed during validation")
    budget = len(next(iter(manifest["panels"].values())))
    if args.replay_fixed and budget != 1:
        parser.error("--replay-fixed requires exactly one alternative per panel")
    out = args.output.resolve()
    out.mkdir()
    archive = out / "inputs"
    hashes = design.archive_protocol(protocol, original, archive)
    protocol = design.load_protocol(archive / "protocol.json")
    (archive / "original-panel-manifest.json").write_bytes(original_panels)
    env = dict(os.environ, OMP_NUM_THREADS="1", OPENBLAS_NUM_THREADS="1", MKL_NUM_THREADS="1")
    env.setdefault("OMPI_MCA_btl", "^uct")
    settings = protocol["candidates"][0]
    candidates = manifest["candidates"]
    shared = {}
    for name, row in candidates.items():
        project = shared.setdefault(row["sha256"], name)
        if project != name:
            continue
        pseudos = out / name / "pseudos"
        pseudos.mkdir(parents=True)
        pseudo = pseudos / f"{protocol['element']}.UPF"
        shutil.copyfile(row["file"], pseudo)
        if design.digest(pseudo) != row["sha256"]:
            raise ValueError(f"{name}: UPF changed during snapshot")
        for symbol, file in protocol["fixed_pseudos"].items():
            target = pseudos / f"{symbol}.fixed.UPF"
            shutil.copyfile(file, target)
            if design.digest(target) != hashes[target.name]:
                raise ValueError(f"{symbol}: fixed UPF changed during snapshot")
    snapshots = {
        name: {**row, "file": str(Path("..", shared[row["sha256"]], "pseudos", protocol["element"] + ".UPF"))}
        for name, row in candidates.items()
    }
    design.write_json(archive / "panel-manifest.json", {**manifest, "candidates": snapshots})
    for name in ("original-panel-manifest.json", "panel-manifest.json"):
        hashes[name] = design.digest(archive / name)

    def assess(name, split):
        cases = [case for case in protocol["benchmarks"] if case["split"] == split]
        project = out / name
        start = time.monotonic()
        try:
            result = design.evaluate(protocol, settings, project, cases, solver, env, work_dir=project / split)
        except (ValueError, OSError) as error:
            result = {"passes": False, "error": str(error)}
        return {**result, "wall_seconds": time.monotonic() - start}

    report = {
        "scope": "equal numbers of pre-generated alternatives, measured using identical QE input budgets",
        "input_sha256": hashes, "solver_sha256": design.digest(solver), "candidate_snapshots": snapshots,
        "baseline": manifest["baseline"], "alternative_budget_per_panel": budget,
        "replay_fixed_challengers": args.replay_fixed,
        "stage": "training", "training": {}, "panels": {}, "heldout": {},
    }
    report_file = out / "report.json"
    design.write_json(report_file, report)
    with ThreadPoolExecutor(max_workers=args.jobs) as pool:
        train = {name: pool.submit(assess, name, "train") for name in shared.values()}
        for name, row in candidates.items():
            report["training"][name] = train[shared[row["sha256"]]].result()
            design.write_json(report_file, report)
        baseline = manifest["baseline"]
        for panel, names in manifest["panels"].items():
            eligible = [(eos_score(report["training"][name])["error_meV_atom"], name)
                        for name in names if report["training"][name]["passes"]]
            chosen = min(eligible)[1] if eligible else None
            report["panels"][panel] = {"alternatives": names, "eligible": [name for _, name in sorted(eligible)],
                                       "selected_on_training_only": chosen,
                                       "training_wall_seconds_sum": sum(report["training"][name]["wall_seconds"]
                                                                        for name in [baseline, *names])}
        report["stage"] = "selection-locked"
        design.write_json(out / "selection-lock.json", {key: report[key] for key in
                          ("input_sha256", "solver_sha256", "baseline", "panels", "candidate_snapshots",
                           "replay_fixed_challengers")})
        design.write_json(report_file, report)
        chosen = {row["selected_on_training_only"] for row in report["panels"].values()} - {None}
        if args.replay_fixed:
            chosen.update(names[0] for names in manifest["panels"].values())
        names = [baseline, *sorted(chosen - {baseline})]
        jobs = {project: pool.submit(assess, project, "test") for project in
                dict.fromkeys(shared[candidates[name]["sha256"]] for name in names)}
        for name in names:
            report["heldout"][name] = jobs[shared[candidates[name]["sha256"]]].result()
            design.write_json(report_file, report)
    for row in report["panels"].values():
        chosen = row["selected_on_training_only"]
        row["paired_result"] = paired_result({"test": report["heldout"][baseline]},
                                             {"test": report["heldout"][chosen]} if chosen else None)
        if args.replay_fixed:
            fixed = row["alternatives"][0]
            row["fixed_challenger"] = {"id": fixed, "heldout_score": eos_score(report["heldout"][fixed]),
                                       "passed_training": fixed in row["eligible"]}
    report["stage"] = "complete"
    design.write_json(report_file, report)
    return 0 if any(row["paired_result"]["outcome"] == "improved" for row in report["panels"].values()) else 2


if __name__ == "__main__":
    raise SystemExit(main())
