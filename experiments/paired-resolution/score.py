"""Replay paired QE decisions from signed relative energies and ACWF references."""

import argparse
import json
import math
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / "tools"), str(ROOT / "examples/design-si-eos")]
from make_protocols import RY_EV
import pf_design as design


# Two complete paths through a crossed cutoff-by-mesh design.
PATHS = {
    "diagonal": (("low", "crossed"),),
    "crossed": (("low", "cutoff", "crossed"), ("low", "mesh", "crossed")),
    "independent": (("audit", "guard"),),
}


def excursion(values, paths):
    """Largest observed absolute path variation, in the units of the input."""
    return max(sum(abs(values[b] - values[a]) for a, b in zip(path, path[1:]))
               for path in paths)


def decision(series, references, paths, accuracy, drift):
    modes = ("stock", "rc97")
    final = paths[0][-1]
    phases = tuple(references)
    methods = tuple(references[phases[0]])
    required = {name for path in paths for name in path}
    missing = sorted(f"{mode}/{name}/{phase}" for mode in modes for name in required
                     for phase in phases if series[mode][name][phase] is None)
    if missing:
        return {"decision": "unresolved", "reason": "missing-converged-scf", "missing": missing}
    if not all(math.isfinite(series[m][s][p]) for m in modes for s in required for p in phases):
        raise ValueError("nonfinite signed energy difference")

    numerical = {mode: {phase: excursion({s: series[mode][s][phase] for s in required}, paths)
                        for phase in phases} for mode in modes}
    errors = {
        mode: {method: {s: max(abs(series[mode][s][p] - references[p][method]) for p in phases)
                        for s in required} for method in methods}
        for mode in modes
    }
    gains = {method: {s: errors["stock"][method][s] - errors["rc97"][method][s] for s in required}
             for method in methods}
    net_gain = min(gain[final] - excursion(gain, paths) for gain in gains.values())
    absolute = {mode: max(abs(series[mode][final][phase] - ref) + numerical[mode][phase]
                          for phase in phases for ref in references[phase].values()) for mode in modes}
    qualified = {mode: absolute[mode] <= accuracy and max(numerical[mode].values()) <= drift
                 for mode in modes}
    if max(value for phase_values in numerical.values() for value in phase_values.values()) > drift:
        outcome, reason = "unresolved", "numerical-limit"
    elif qualified["rc97"] and net_gain > 0:
        outcome, reason = "promote", "resolved-paired-gain"
    elif qualified["stock"]:
        outcome, reason = "retain-stock", "stock-qualified-without-resolved-gain"
    else:
        outcome, reason = "unresolved", "accuracy-or-gain-limit"
    return {
        "decision": outcome, "reason": reason, "settings": final,
        "observed_path_excursion_meV_atom": numerical,
        "reference_residual_plus_excursion_meV_atom": absolute,
        "worst_absolute_error_meV_atom": {m: {r: errors[m][r][final] for r in methods} for m in modes},
        "paired_gain_meV_atom": {r: gains[r][final] for r in methods},
        "minimum_gain_after_excursion_meV_atom": net_gain,
        "qualified_modes": qualified,
    }


def read_output(path, archive, frozen, mode, name, phase, index, report, run_dir, seen):
    case = f"{phase.lower()}-test-{index}"
    folder = archive / name / "benchmarks" / case / "1"
    entry, logfile = folder / "input.in", folder / "output.out"
    has_log = logfile.is_file()
    if has_log:
        seen[str(logfile.relative_to(path))] = design.digest(logfile)
    failed = "error" in report["assessments"][name]
    if failed and not entry.is_file() and not has_log:
        return None
    setting = report["study"]["settings"][name]
    template = (frozen / f"{case}.in").read_text()
    substitutions = {
        "PSEUDO_DIR": run_dir + "/pseudos",
        "UPF": f"{frozen.name}.UPF",
        "ECUTWFC": str(setting["ecutwfc"]), "ECUTRHO": str(setting["ecutrho"]),
        "OUTDIR": run_dir + f"/{name}/benchmarks/{case}/1/scratch",
        "PREFIX": "pf_design", "ELEMENT": frozen.name, "K_MESH": " ".join(map(str, setting["k_mesh"])),
    }
    for key, value in substitutions.items():
        template = template.replace("{{" + key + "}}", value)
    if entry.read_text() != template:
        raise ValueError(f"{mode}/{name}/{case}: rendered input differs from the frozen SCF")
    seen[str(entry.relative_to(path))] = design.digest(entry)
    if not has_log and failed:
        return None
    try:
        return design.parse_qe(logfile.read_text(errors="replace"), 1)["energy_Ry"]
    except ValueError:
        if failed:
            return None
        raise


def read_pair(path, archive, frozen, mode, name, phase, report, run_dir, seen):
    compressed, minimum = (read_output(path, archive, frozen, mode, name, phase, index,
                                       report, run_dir, seen) for index in (1, 2))
    if compressed is None or minimum is None:
        return None
    return (compressed - minimum) * 1000 * RY_EV


def replay_recovery(path, original, frozen, mode, study, run_lock, series, seen):
    archive = path / "recovery" / frozen.name / mode
    report_path = archive / "report.json"
    if not report_path.exists():
        return {}
    report = json.loads(report_path.read_text())
    checksum = run_lock["upfs"][frozen.name][mode]
    recovered_dir = run_lock["run_root"] + f"/recovery/{frozen.name}/{mode}"
    if (report["stage"] != "complete" or report["study"] != study
            or report["run_directory"] != recovered_dir
            or report["split"] != "test" or report["upf_sha256"] != checksum
            or design.digest(archive / "pseudos" / f"{frozen.name}.UPF") != checksum
            or report["solver"]["binary_sha256"] != run_lock["pw_binary_sha256"]
            or report["solver"]["launcher_sha256"] != design.digest(archive / "qe-launcher")
            or report["original_report_sha256"] != design.digest(original)):
        raise ValueError(f"{frozen.name}/{mode}: invalid recovery archive")
    for name, checksum in report.get("lane_launchers_sha256", {}).items():
        if design.digest(archive / name) != checksum:
            raise ValueError(f"{frozen.name}/{mode}: recovery launcher {name} mismatch")
    first = json.loads(original.read_text())
    expected = {"low"} | {s for s, info in first["assessments"].items()
                          if info.get("error", "").startswith("command timed out;")}
    if report["assessments"].keys() != expected:
        raise ValueError(f"{frozen.name}/{mode}: recovery levels mismatch")
    reused = report.get("reused_original_cases", {})
    original_dir = run_lock["run_root"] + f"/runs/{frozen.name}/{mode}"
    recovered = {}
    for name in expected:
        recovered[name] = {}
        for phase in series["low"]:
            energies = []
            for index in (1, 2):
                case = f"{phase.lower()}-test-{index}"
                location = ((original.parent, first, original_dir) if case in reused.get(name, ())
                            else (archive, report, recovered_dir))
                folder, metadata, run_dir = location
                energies.append(read_output(path, folder, frozen, mode, name, phase, index,
                                            metadata, run_dir, seen))
            a, b = energies
            recovered[name][phase] = None if a is None or b is None else (a - b) * 1000 * RY_EV
    low_changes = {phase: abs(value - series["low"][phase])
                   if value is not None and series["low"][phase] is not None else None
                   for phase, value in recovered.pop("low").items()}
    verified = all(change is not None and change <= 0.01 for change in low_changes.values())
    if verified:
        series.update(recovered)
    return {"accepted": verified, "low_changes_meV_atom": low_changes, "reused_cases": reused,
            "recovered_settings": sorted(recovered), "assigned_cpus": report["cpu_affinity"],
            "lanes": report.get("lanes", []),
            "cost_and_failures": {name: {key: result[key] for key in ("cost_seconds", "error") if key in result}
                                  for name, result in report["assessments"].items()}}


def replay(path, *, use_recovery=False):
    frozen = path / "frozen"
    run_lock = json.loads((path / "run-lock.json").read_text())
    protocol_lock = frozen / "protocol-sha256.json"
    if design.digest(protocol_lock) != run_lock["protocol_lock_sha256"]:
        raise ValueError("protocol checksum manifest differs from the run lock")
    for filename, checksum in json.loads(protocol_lock.read_text()).items():
        if design.digest(frozen / filename) != checksum:
            raise ValueError(f"{filename}: frozen input mismatch")
    references = json.loads((frozen / "reference.json").read_text())
    study = json.loads((frozen / "settings.json").read_text())
    endpoint = json.loads((frozen / "endpoint.json").read_text())
    generation_failures = run_lock["generation_failures"]
    observed, raw_hashes, blocks = {}, {}, {}
    def blank_phases():
        return {phase: None for phase in endpoint["required_phases"]}

    for element, refs in references.items():
        series, ledger, retries = {}, {}, {}
        for mode in endpoint["required_modes"]:
            if f"{element}/{mode}" in generation_failures:
                series[mode] = {name: blank_phases() for name in endpoint["required_settings"]}
                ledger[mode] = {name: {"error": "generation failed"} for name in endpoint["required_settings"]}
                continue
            archive = path / "runs" / element / mode
            metadata = json.loads((archive / "report.json").read_text())
            if metadata["stage"] != "complete" or metadata["split"] != "test" or study != metadata["study"]:
                raise ValueError(f"{element}/{mode}: incomplete run or settings mismatch")
            if (metadata["solver"]["binary_sha256"] != run_lock["pw_binary_sha256"]
                    or metadata["solver"]["launcher_sha256"] != run_lock["launcher_sha256"]):
                raise ValueError(f"{element}/{mode}: solver mismatch")
            upf = archive / "pseudos" / f"{element}.UPF"
            pseudo_hash = design.digest(upf)
            if pseudo_hash != run_lock["upfs"][element][mode]:
                raise ValueError(f"{element}/{mode}: UPF mismatch")
            run_directory = run_lock["run_root"] + f"/runs/{element}/{mode}"
            series[mode], ledger[mode] = {}, {}
            for name in endpoint["required_settings"]:
                assessment = metadata["assessments"][name]
                ledger[mode][name] = {key: assessment[key] for key in ("cost_seconds", "error") if key in assessment}
                series[mode][name] = {
                    phase: read_pair(path, archive, frozen / element, mode, name, phase, metadata,
                                     run_directory, raw_hashes) for phase in endpoint["required_phases"]
                }
        decisions = {name: decision(series, refs, paths, endpoint["absolute_error_limit_meV_atom"],
                                    endpoint["numerical_drift_limit_meV_atom"])
                     for name, paths in PATHS.items()}
        blocks[element] = {
            "decisions": decisions, "cost_and_failures": ledger,
            "diagnostic_scf_seconds": {name: sum(
                levels[s].get("cost_seconds", 0) for levels in ledger.values()
                for s in {level for route in paths for level in route})
                if all("cost_seconds" in levels[s] for levels in ledger.values()
                       for s in {level for route in paths for level in route}) else None
                for name, paths in PATHS.items()},
        }
        if use_recovery:
            for mode in endpoint["required_modes"]:
                original = path / "runs" / element / mode / "report.json"
                used = replay_recovery(path, original, frozen / element, mode, study,
                                       run_lock, series[mode], raw_hashes)
                if used:
                    retries[mode] = used
            blocks[element]["recovery"] = retries
            if retries:
                decisions["independent_after_retry"] = decision(
                    series, refs, PATHS["independent"], endpoint["absolute_error_limit_meV_atom"],
                    endpoint["numerical_drift_limit_meV_atom"])
        observed[element] = series
    return {"blocks": blocks, "references_meV_atom": references, "observed_meV_atom": observed,
            "rendered_inputs_and_raw_logs_sha256": raw_hashes}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("run", type=Path)
    parser.add_argument("--use-recovery", action="store_true")
    args = parser.parse_args()
    print(json.dumps(replay(args.run.resolve(), use_recovery=args.use_recovery),
                     indent=2, allow_nan=False, sort_keys=True))


if __name__ == "__main__":
    main()
