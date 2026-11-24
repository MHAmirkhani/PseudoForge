#!/usr/bin/env python3
"""Evaluate fhi98PP Si CPI inputs using ABINIT's format-6 reader."""
import argparse
import json
import math
import os
from pathlib import Path
import re
import shutil
import sys

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools"))
import pf_design as design
from evaluate_cp2k import diamond_length, reference_assessment, BOHR_ANGSTROM
from evaluate_qe import paired_result

LENGTHS_BOHR = (10.1, 10.4)
SETTINGS = ((30, 4), (45, 4), (45, 6), (45, 8), (45, 10))
REFERENCE_SETTINGS = ((35, 8), (45, 8), (45, 10), (45, 12))
IXC = {"pw": 7, "pbe": 11}
HARTREE_TO_MEV = 27211.386245988


def format6(source, xc):
    # ABINIT format 6 reads the original semilocal CPI radial records after
    # seven extra lines. Only the matched four-valence-electron Si layout
    # without a nonlinear core-charge tail is covered here.
    data = source.read_bytes()
    lines = data.splitlines()
    valence, channels = lines[0].split()
    count = int(channels)
    mesh = int(lines[11].split()[0])
    if float(valence) != 4 or not 1 <= count <= 5 or mesh < 2 or len(lines) != 11 + count * (1 + mesh):
        raise ValueError("expected four-electron Si CPI with a common grid and no core-charge tail")
    if any(int(lines[11 + i * (1 + mesh)].split()[0]) != mesh for i in range(count)):
        raise ValueError("CPI radial grids differ in size")
    lmax = count - 1
    header = (
        f"PseudoForge fhi98PP Si, {xc}, highest channel local\n"
        "14 4 0\n"
        f"6 {IXC[xc]} {lmax} {lmax} {mesh} 0\n"
        "0.0 0.0 0.0\n"
        "\n"
        "\n"
        "CPI radial records follow\n"
    )
    return header.encode("ascii") + data


def input_text(length, cutoff, mesh, xc, *, pseudo="Si.fhi", shift="0 0 0"):
    return f"""pseudos "{pseudo}"
ixc {IXC[xc]}
acell 3*{length} bohr
rprim 0 .5 .5
      .5 0 .5
      .5 .5 0
natom 2
ntypat 1
znucl 14
typat 2*1
xred 0 0 0
     .25 .25 .25
ecut {cutoff}
ngkpt 3*{mesh}
nshiftk 1
shiftk {shift}
tolvrs 1.0d-12
nstep 80
prtden 0
prtwf 0
"""


def parse_energy(log, case):
    final = re.findall(r"^\s*etotal\s+(" + design.NUMBER + r")", log, re.M)
    if not re.search(r"At SCF step[^\n]*=>converged\.", log) or "Calculation completed." not in log or not final:
        raise ValueError(f"ABINIT did not report SCF convergence and a final energy in {case}")
    energy = float(final[-1].lower().replace("d", "e"))
    if not math.isfinite(energy):
        raise ValueError(f"nonfinite final energy in {case}")
    return energy


def evaluate(native, trial, output, solver, env, xc, settings, lengths, timeout):
    source = native / trial["output"]
    if design.digest(source) != trial["sha256"]:
        raise ValueError(f"{source}: CPI checksum differs from the native report")
    converted = format6(source, xc)
    result = {"id": trial["id"], "cpi_sha256": trial["sha256"], "levels": []}
    for cutoff, mesh in settings:
        energies, times = {}, {}
        for name, length in lengths.items():
            case = output / trial["id"] / f"ecut{cutoff}-k{mesh}" / name
            case.mkdir(parents=True)
            pseudo = case / "Si.fhi"
            pseudo.write_bytes(converted)
            result["psp6_sha256"] = design.digest(pseudo)
            (case / "si.abi").write_text(input_text(length, cutoff, mesh, xc))
            times[name] = design.execute([solver, "si.abi"], case, case / "stdout.log", env, timeout)
            log = (case / "si.abo").read_text(errors="replace")
            energies[name] = parse_energy(log, case)
        level = {"ecut_Ha": cutoff, "k_mesh": mesh, "energy_Ha": energies, "wall_seconds": times,
                 "energy_Ry": {name: {"energy_Ry": 2 * energy} for name, energy in energies.items()}}
        if len(energies) == 2:
            first, second = energies.values()
            level["delta_meV_atom"] = (second - first) * HARTREE_TO_MEV / 2
        result["levels"].append(level)
        design.write_json(output / trial["id"] / "report.json", result)
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("native_report", type=Path)
    parser.add_argument("--abinit", required=True)
    parser.add_argument("--reference", type=Path, help="scalar PBE diamond EOS protocol to use with a matched PBE CPI panel")
    parser.add_argument("--trials", nargs="+", metavar="ID", help="run only these trials")
    parser.add_argument("--timeout", type=int, default=600, help="wall time limit per SCF, in seconds")
    parser.add_argument("-o", "--output", required=True, type=Path)
    args = parser.parse_args()
    solver = shutil.which(args.abinit)
    if not solver or args.timeout < 1:
        parser.error("supply an installed ABINIT executable and a positive timeout")
    solver = str(Path(solver).resolve())
    native = json.loads(args.native_report.read_text())
    xc = "pbe" if args.reference else "pw"
    arms = [arm for arm in native["arms"] if
            (arm["engine"], arm["element"], arm["xc"], arm["relativity"], arm["format"]) ==
            ("fhi98pp", "Si", xc, "scalar", "cpi")]
    if len(arms) != 1:
        parser.error(f"need one matched scalar Si/{xc} fhi98PP CPI arm")
    trials = {trial["id"]: trial for trial in arms[0]["trials"]
              if not args.trials or trial["id"] in args.trials}
    if args.trials and set(args.trials) - trials.keys():
        parser.error("unknown trial")
    if args.reference and ("default" not in trials or len(trials) < 2):
        parser.error("the comparison requires a default and at least one alternative")
    protocol = None
    if args.reference:
        original = args.reference.read_bytes()
        protocol = design.load_protocol(args.reference)
        if (protocol["element"], protocol["xc"], protocol["relativity"]) != ("Si", "pbe", "scalar") or "convergence" not in protocol:
            parser.error("provide a scalar PBE Si diamond protocol with a convergence tolerance fraction")
        if any(case["reference"]["kind"] != "all-electron" for case in protocol["benchmarks"]):
            parser.error("provide all-electron reference energies")
        for case in protocol["benchmarks"]:
            diamond_length(case)
    args.output.mkdir(parents=True)
    report = {"scope": "two-volume native-consumer comparison without an all-electron reference",
              "solver_sha256": design.digest(solver), "xc": xc,
              "native_report_sha256": design.digest(args.native_report), "trials": []}
    env = dict(os.environ, OMP_NUM_THREADS="1", OPENBLAS_NUM_THREADS="1")
    env.setdefault("OMPI_MCA_btl", "^uct")
    cases = []
    if protocol:
        archive = args.output / "inputs"
        report["input_sha256"] = design.archive_protocol(protocol, original, archive)
        protocol = design.load_protocol(archive / "protocol.json")
        cases = [case for case in protocol["benchmarks"] if case["split"] == "train"]
        fraction = protocol["convergence"]["tolerance_fraction"]
        report["scope"] = "scalar-PBE Si diamond EOS against the archived all-electron reference"
    lengths = ({case["id"]: diamond_length(case) / BOHR_ANGSTROM for case in cases} if protocol else
               {f"volume{i}": length for i, length in enumerate(LENGTHS_BOHR, start=1)})
    settings = REFERENCE_SETTINGS if protocol else SETTINGS
    report["training_lengths_bohr"] = lengths

    def assess(trial, directory, trial_lengths):
        if not trial.get("output"):
            raise ValueError("native generation gave no deliverable")
        return evaluate(args.native_report.parent, trial, directory, solver, env, xc, settings,
                        trial_lengths, args.timeout)

    for trial in trials.values():
        try:
            result = assess(trial, args.output, lengths)
            if protocol:
                result["training"] = reference_assessment(result["levels"], cases, fraction)
        except (ValueError, OSError, IndexError) as error:
            result = {"id": trial["id"], "error": str(error)}
        report["trials"].append(result)
        design.write_json(args.output / "report.json", report)
    if protocol:
        baseline = next(item for item in report["trials"] if item["id"] == "default")
        feasible = [item for item in report["trials"] if item is not baseline and item.get("training", {}).get("passes")]
        winner = min(feasible, key=lambda item: (item["training"]["worst_normalized_error"], item["id"]), default=None)
        report["selected_tuned_on_training_only"] = winner["id"] if winner else None
        design.write_json(args.output / "report.json", report)
        if winner:
            cases = [case for case in protocol["benchmarks"] if case["split"] == "test"]
            lengths = {case["id"]: diamond_length(case) / BOHR_ANGSTROM for case in cases}
            for trial in (baseline, winner):
                try:
                    heldout = assess(trials[trial["id"]], args.output / "heldout", lengths)
                    trial["heldout_levels"] = heldout["levels"]
                    trial["test"] = reference_assessment(heldout["levels"], cases, fraction)
                except (ValueError, OSError, IndexError) as error:
                    trial["test"] = {"passes": False, "error": str(error)}
        report["paired_result"] = paired_result(baseline, winner)
        design.write_json(args.output / "report.json", report)
        return 0 if report["paired_result"]["outcome"] == "improved" else 2
    return 2 if any("error" in trial for trial in report["trials"]) else 0


if __name__ == "__main__":
    sys.exit(main())
