#!/usr/bin/env python3
"""Evaluate native pairs that export scalar-PBE silicon UPFs against Si EOS."""
import argparse
from concurrent.futures import ThreadPoolExecutor, as_completed
import json
import os
from pathlib import Path
import shutil
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "tools"))
import pf_design as design


RY_TO_MEV = 13605.693122994


def eos_score(assessment):
    """Return the finest observed error and the largest observed ladder drift."""
    if not assessment:
        return None
    convergence = assessment.get("convergence")
    if not convergence or not convergence["levels"] or "assessment" not in convergence["levels"][-1]:
        return None
    levels = convergence["levels"]
    finest = levels[-1]["assessment"]
    metric = "relative_energy_Ry_atom"
    error = max(case["errors"][metric] for case in finest["cases"]) * RY_TO_MEV
    drift = max(value[metric] for entry in levels for key in ("from_previous", "from_base")
                for value in entry.get(key, {}).get("changes", {}).values()) * RY_TO_MEV
    return {"error_meV_atom": error, "drift_meV_atom": drift, "stable": convergence["passes"],
            "within_tolerances": assessment["passes"]}


def paired_result(baseline, winner):
    base = eos_score(baseline.get("test"))
    tuned = eos_score(winner.get("test")) if winner else None
    result = {"baseline": base, "tuned": tuned, "improvement_percent": None, "outcome": "not_comparable"}
    if not winner:
        result["outcome"] = "no_feasible_alternative"
        return result
    if not base or not tuned:
        return result
    if not base["stable"] or not tuned["stable"] or not tuned["within_tolerances"]:
        result["outcome"] = "failed_verification"
        return result
    reduction = base["error_meV_atom"] - tuned["error_meV_atom"]
    resolution = base["drift_meV_atom"] + tuned["drift_meV_atom"]
    result.update(reduction_meV_atom=reduction, combined_drift_meV_atom=resolution)
    if reduction > resolution and base["error_meV_atom"] > 0:
        result.update(outcome="improved", improvement_percent=100 * reduction / base["error_meV_atom"])
    elif reduction < -resolution:
        result["outcome"] = "regressed"
    else:
        result["outcome"] = "within_numerical_drift"
    return result


def candidate_project(folder, entry, native):
    candidate = folder / entry["id"]
    pseudos = candidate / "pseudos"
    pseudos.mkdir(parents=True, exist_ok=True)
    source = native / entry["output"]
    target = pseudos / source.name
    if not target.exists():
        shutil.copyfile(source, target)
    if design.digest(target) != entry["sha256"]:
        raise ValueError(f"{source}: native artifact digest changed")
    return candidate


def assess(arm, native, output, protocol, pw, env, screen):
    folder = output / arm["engine"]
    folder.mkdir()
    train = [case for case in protocol["benchmarks"] if case["split"] == "train"]
    test = [case for case in protocol["benchmarks"] if case["split"] == "test"]
    reference_settings = protocol["candidates"][0]
    results = []
    if screen:
        screening = {}
        screening_mesh, screening_ecut, count = screen
        settings = {"ecutwfc": screening_ecut, "ecutrho": 8 * screening_ecut,
                    "k_mesh": [screening_mesh] * 3}
        for entry in arm["trials"]:
            if "output" not in entry:
                continue
            try:
                screening[entry["id"]] = design.run_cases(
                    protocol, reference_settings, candidate_project(folder, entry, native),
                    train, pw, env, level=settings,
                    work_dir=folder / entry["id"] / "screening")
            except (ValueError, OSError) as error:
                screening[entry["id"]] = {"error": str(error)}
        scores = sorted((result["worst_normalized_error"], name) for name, result in screening.items()
                        if name != "default" and "worst_normalized_error" in result)
        pool = {"default", *(name for _, name in scores[:count])}
        design.write_json(folder / "screening.json", {"settings": settings, "retained": sorted(pool),
                                                      "measurements": screening})
    for entry in arm["trials"]:
        trial = {"id": entry["id"], "training": None}
        if "output" not in entry:
            trial["error"] = entry.get("native_summary", {}).get("message") or "native generation gave no deliverable"
        elif screen and entry["id"] not in pool:
            trial["status"] = "screened_out"
        else:
            trial["pseudo_sha256"] = entry["sha256"]
            try:
                candidate = candidate_project(folder, entry, native)
                trial["training"] = design.evaluate(protocol, reference_settings, candidate, train, pw, env)
            except (ValueError, OSError) as error:
                trial["error"] = str(error)
        results.append(trial)
        design.write_json(folder / "report.json", {"engine": arm["engine"], "family": arm["family"],
                                                   "trials": results, "stage": "training"})
    baseline = next(trial for trial in results if trial["id"] == "default")
    alternatives = [trial for trial in results if trial["id"] != "default" and (trial["training"] or {}).get("passes")]
    winner = min(alternatives, key=lambda trial: (eos_score(trial["training"])["error_meV_atom"], trial["id"]),
                 default=None)
    report = {"engine": arm["engine"], "family": arm["family"], "trials": results,
              "selected_tuned_on_training_only": winner["id"] if winner else None}
    design.write_json(folder / "report.json", report)
    for trial in (baseline, winner):
        if trial and trial["training"] and winner:
            try:
                trial["test"] = design.evaluate(protocol, reference_settings, folder / trial["id"], test, pw, env)
            except (ValueError, OSError) as error:
                trial["test"] = {"passes": False, "error": str(error)}
    report["paired_result"] = paired_result(baseline, winner)
    if any(case["reference"]["kind"] == "synthetic-test" for case in protocol["benchmarks"]):
        report["paired_result"].update(outcome="synthetic_test", improvement_percent=None)
    design.write_json(folder / "report.json", report)
    print(arm["engine"], report["selected_tuned_on_training_only"], report["paired_result"]["outcome"], flush=True)
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("native_report", type=Path)
    parser.add_argument("si_protocol", type=Path, help="matched Si PBE EOS example protocol")
    parser.add_argument("--pw", required=True)
    parser.add_argument("--screen", type=int, nargs=3, metavar=("MESH", "ECUT_RY", "KEEP"),
                        help="screen on training only, then run the full ladder for baseline and KEEP alternatives")
    parser.add_argument("--jobs", type=int, default=3)
    parser.add_argument("-o", "--output", type=Path, required=True)
    args = parser.parse_args()
    solver = shutil.which(args.pw)
    if not solver or args.jobs < 1:
        parser.error("provide an installed pw.x and a positive job count")
    if args.screen and min(args.screen) < 1:
        parser.error("screening settings and shortlist size must be positive")
    solver = str(Path(solver).resolve())
    args.output = args.output.resolve()
    protocol = design.load_protocol(args.si_protocol)
    if (protocol["element"], protocol["xc"], protocol["relativity"]) != ("Si", "pbe", "scalar"):
        parser.error("use the scalar-PBE silicon EOS pilot protocol")
    if "convergence" not in protocol:
        parser.error("provide an EOS protocol with a cutoff and k-mesh convergence ladder")
    if protocol["fixed_pseudos"] or any(case["composition"] != ("Si", "Si")
                                       or set(case["tolerances"]) != {"relative_energy_Ry_atom"}
                                       for case in protocol["benchmarks"]):
        parser.error("this evaluator expects two-atom Si EOS cases with relative-energy targets")
    if args.screen and any("{{K_MESH}}" not in Path(case["input"]).read_text()
                           for case in protocol["benchmarks"] if case["split"] == "train"):
        parser.error("screening requires the K_MESH placeholder in training inputs")
    args.output.mkdir()
    native = args.native_report.resolve().parent
    arms = json.loads(args.native_report.read_text())["arms"]
    selected = [row for row in arms if (row.get("element"), row.get("xc"), row.get("relativity"), row.get("format"))
                == ("Si", "pbe", "scalar", "upf")]
    if not selected:
        parser.error("the native report has no compatible silicon UPF arm")
    if any(not any(trial["id"] == "default" for trial in arm["trials"]) for arm in selected):
        parser.error("each compatible native arm must declare the default trial")
    # Freeze reference files and record the solver before running cases.
    inputs = args.output / "inputs"
    inputs.mkdir()
    for case in protocol["benchmarks"]:
        snapshot = inputs / (case["id"] + ".in")
        shutil.copyfile(case["input"], snapshot)
        if design.digest(snapshot) != case["input_sha256"]:
            raise ValueError("benchmark input changed during snapshot")
        case["input"] = str(snapshot)
    shutil.copyfile(args.si_protocol, inputs / "source-protocol.json")
    design.write_json(inputs / "evaluation.json", protocol)
    env = dict(os.environ, OMP_NUM_THREADS="1", OPENBLAS_NUM_THREADS="1", MKL_NUM_THREADS="1")
    env.setdefault("OMPI_MCA_btl", "^uct")
    report = {"scope": "same-family EOS validation for scalar-PBE silicon UPFs",
              "screen": args.screen, "native_report_sha256": design.digest(args.native_report),
              "solver_sha256": design.digest(solver), "arms": []}
    with ThreadPoolExecutor(max_workers=args.jobs) as pool:
        jobs = [pool.submit(assess, arm, native, args.output, protocol, solver, env, args.screen) for arm in selected]
        for job in as_completed(jobs):
            report["arms"].append(job.result())
            design.write_json(args.output / "report.json", report)


if __name__ == "__main__":
    main()
