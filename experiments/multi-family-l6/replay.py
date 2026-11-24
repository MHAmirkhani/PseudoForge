"""Recompute the frozen portfolio outcomes from QE logs and ACWF fits."""

import argparse
import json
import math
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools"))
import pf_design as design
from prepare import FAMILIES, RY_EV, evaluate_fit
from run import verify_tree

METRIC = "relative_energy_Ry_atom"


def read_json(file):
    return json.loads(file.read_text())


def check_reference(protocol, element, frozen):
    """Use pinned fit coefficients to regenerate every frozen reference energy."""
    for label, _, dataset, key, _, _, _ in FAMILIES[element]:
        resolution = read_json(frozen / element / "reference-resolution.json")[label]
        fname = f"results-{dataset}-verification-PBE-v1-AE-average.json"
        fit = read_json(frozen / "references" / fname)["BM_fit_data"][key]
        cases = [case for case in protocol["benchmarks"] if case["group"] == label]
        for volume, case in zip(resolution["volumes_A3"], cases):
            if not math.isclose(case["reference"]["energy_Ry"], evaluate_fit(fit, volume) / RY_EV, abs_tol=1e-13):
                raise ValueError(f"{element}/{case['id']}: frozen EOS energy does not replay")


def assess(project, cases, protocol, recorded):
    if not recorded or "cases" not in recorded:
        return {"passes": False, "failure": (recorded or {}).get("error"),
                "error_meV_atom": None, "drift_meV_atom": None}
    check = protocol["convergence"]
    data, drift = [], []
    by_id = {case["id"]: case for case in cases}
    for step in range(len(check["levels"]) + 1):
        directory = "benchmarks" if not step else f"convergence-{step}"
        level = recorded["convergence"]["levels"][step - 1] if step else {}
        if "error" in level:
            return {"passes": False, "failure": level["error"],
                    "error_meV_atom": max(data) * RY_EV * 1000, "drift_meV_atom": None}
        energies = {}
        for case in cases:
            folder = project / directory / case["id"] / "1"
            text = (folder / "output.out").read_text(errors="replace")
            energies[case["id"]] = design.parse_qe(text, len(case["composition"]))["energy_Ry"]
        signed = {name: (energy - energies[by_id[name]["relative_to"]]) / len(by_id[name]["composition"])
                  for name, energy in energies.items()}
        target = {name: (case["reference"]["energy_Ry"] - by_id[case["relative_to"]]["reference"]["energy_Ry"])
                  / len(case["composition"]) for name, case in by_id.items()}
        data.append(max(abs(signed[name] - target[name]) for name in signed))
        if step:
            drift.extend(abs(signed[name] - original[name]) for original in (base, previous) for name in signed)
        else:
            base = signed
        previous = signed
    tolerance, = {case["tolerances"][METRIC] for case in cases}
    worst, delta = max(data), max(drift)
    passes = worst <= tolerance and delta <= tolerance * check["tolerance_fraction"]
    if passes != recorded["passes"] or not math.isclose(worst / tolerance, recorded["worst_normalized_error"], abs_tol=1e-10):
        raise ValueError(f"{project}: assessment differs from the recorded decision")
    return {"passes": passes, "failure": None, "error_meV_atom": worst * RY_EV * 1000,
            "drift_meV_atom": delta * RY_EV * 1000,
            "finest_signed_meV_atom": {name: value * RY_EV * 1000 for name, value in signed.items()},
            "qualification_scf_seconds": recorded["qualification_scf_seconds"]}


def run_summary(root, policy, protocol):
    report = read_json(root / "report.json")
    if report["checkpoint"]["phase"] != "complete":
        raise ValueError(f"{root}: policy has an incomplete checkpoint")
    if len(report["results"]) != len(report["search"]["trial_order"]):
        raise ValueError(f"{root}: trial order and attempt ledger differ")
    cases = {split: [case for case in protocol["benchmarks"] if case["split"] == split]
             for split in ("train", "test")}
    trials = []
    for trial in report["results"]:
        project = root / trial["project"]
        if "pseudo_sha256" in trial and design.project_hashes(project) != trial["pseudo_sha256"]:
            raise ValueError(f"{project}: generated UPF inventory has changed")
        assessment = assess(project, cases["train"], protocol, trial.get("training"))
        trials.append({"id": trial["id"], "engine": trial["candidate"]["engine"], **assessment,
                       "error_detail": trial.get("error"), "cpu_seconds": trial["trial_cpu_seconds"]})
    qualified = [row for row in trials if row["passes"]]
    winner = min(qualified, key=lambda row: (row["error_meV_atom"], next(
        item["training"]["cost_seconds"] for item in report["results"] if item["id"] == row["id"]), row["id"])) if qualified else None
    selected = report["selected"]
    if (winner or {}).get("id") != selected:
        raise ValueError(f"{root}: training lock differs from replay")
    if selected:
        original = next(trial for trial in report["results"] if trial["id"] == selected)
        heldout = assess(root / original["project"], cases["test"], protocol, report["test"])
    else:
        heldout = None
    if bool(heldout and heldout["passes"]) != report["meets_reference_constraints"]:
        raise ValueError(f"{root}: held-out decision differs from replay")
    return {"policy": policy, "selected": selected, "test": heldout, "attempts": trials,
            "failed_attempts": sum(row["error_detail"] is not None or row["failure"] is not None for row in trials),
            "rejected_attempts": sum(not row["passes"] for row in trials),
            "resource_accounting": report["resource_accounting"]}


def paired_effect(baseline, donor, resolution):
    first, second = baseline["test"], donor["test"]
    if not first or not second or not first["passes"] or not second["passes"]:
        return {"outcome": "both policies require qualified held-out measurements"}
    error_reduction = first["error_meV_atom"] - second["error_meV_atom"]
    uncertainty = first["drift_meV_atom"] + second["drift_meV_atom"] + 2 * resolution
    return {"error_reduction_meV_atom": error_reduction, "resolution_meV_atom": uncertainty,
            "outcome": "improved" if error_reduction > uncertainty else (
                "regressed" if -error_reduction > uncertainty else "unresolved")}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("campaign", type=Path)
    args = parser.parse_args()
    root = args.campaign.resolve()
    frozen = root / "frozen"
    lock = read_json(frozen / "campaign-lock.json")
    verify_tree(frozen, lock["frozen_sha256"])
    expected = {policy: 0 for policy in lock["policies"]}
    output = {"lock_sha256": design.digest(frozen / "campaign-lock.json"), "blocks": {}}
    for element in [*lock["study_elements"], lock["donor_control_element"]]:
        protocol = design.load_protocol(frozen / element / "protocol.json")
        check_reference(protocol, element, frozen)
        resolution = read_json(frozen / element / "reference-resolution.json")
        max_reference = max(row["max_ae_average_disagreement_meV_atom"]
                            for row in resolution.values() if row["split"] == "test")
        directory = root / f"run-{element}"
        if element == "Si":
            names = {candidate["id"]: candidate["id"] for candidate in protocol["candidates"]}
        else:
            plan = read_json(directory / "comparison-plan.json")
            names = plan["run_policies"]
            verify_tree(directory, {f"{name}.json": value for name, value in plan["run_protocol_sha256"].items()})
        trials = {policy: run_summary(directory / name, policy, protocol) for name, policy in names.items()}
        paired = ("ld1-p-proposal", "ld1-p-donor") if element == "Si" else ("adaptive", "adaptive-donor")
        output["blocks"][element] = {"policies": trials, "reference_resolution": resolution,
                                     "donor_comparison": paired_effect(*(trials[name] for name in paired),
                                                                      max_reference)}
        if element != "Si":
            for policy, trial in trials.items():
                expected[policy] += bool(trial["test"] and trial["test"]["passes"])
    output["primary_endpoint"] = {policy: {"verified_blocks": value, "frozen_blocks": len(lock["study_elements"])}
                                  for policy, value in expected.items()}
    print(json.dumps(output, indent=2))


if __name__ == "__main__":
    main()
