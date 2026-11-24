#!/usr/bin/env python3
"""Check ADPACK He and Ne VPS files in OpenMX using closed-shell geometries."""
import argparse
from concurrent.futures import ThreadPoolExecutor
import json
import math
import os
from pathlib import Path
import re
import shutil
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "tools"))
import pf_design as design

SETTINGS = (("He8.0", 220), ("He8.0", 300), ("He10.0", 300))
DIMER_SETTINGS = {
    "He": (("He8.0", 220, "s3p2d1"), ("He8.0", 320, "s3p2d1"),
           ("He10.0", 320, "s4p3d2f1"), ("He10.0", 400, "s4p3d2f1")),
    "Ne": (("Ne9.0", 220, "s3p3d2"), ("Ne9.0", 320, "s3p3d2"),
           ("Ne11.0", 320, "s4p4d3f2"), ("Ne11.0", 400, "s4p4d3f2")),
}
DISTANCES = {
    "He": (("compressed", 1.5), ("intermediate", 2.25), ("anchor", 3.0)),
    "Ne": (("compressed", 2.0), ("intermediate", 2.7), ("anchor", 4.0)),
}
SPIN_OCCUPATION = {"He": 1.0, "Ne": 4.0}
AE_SETTINGS = (("aug-cc-pvtz", 5), ("aug-cc-pvqz", 5), ("aug-cc-pvqz", 7))
HARTREE_TO_MEV = 27211.386245988


def input_text(basis, cutoff, orbitals, distance, element):
    label = element if distance is None else element + "2"
    occupation = SPIN_OCCUPATION[element]
    positions = f" 1 {element} 0.0 0.0 0.0 {occupation} {occupation}"
    if distance is not None:
        positions = (f" 1 {element} 4.0 5.0 5.0 {occupation} {occupation}\n"
                     f" 2 {element} {4 + distance:.8f} 5.0 5.0 {occupation} {occupation}")
    return f"""System.CurrrentDir ./
System.Name {label}
DATA.PATH ./data
level.of.stdout 2
level.of.fileout 0
Species.Number 1
<Definition.of.Atomic.Species
 {element} {basis}-{orbitals} {element}Trial
Definition.of.Atomic.Species>
Atoms.Number {1 if distance is None else 2}
Atoms.SpeciesAndCoordinates.Unit Ang
<Atoms.SpeciesAndCoordinates
{positions}
Atoms.SpeciesAndCoordinates>
scf.XcType LDA
scf.SpinPolarization off
scf.EigenvalueSolver Cluster
scf.energycutoff {cutoff}
scf.maxIter 80
scf.criterion 1e-7
scf.Mixing.Type gr-pulay
scf.Init.Mixing.Weight 0.15
scf.Min.Mixing.Weight 0.02
scf.Max.Mixing.Weight 0.4
scf.Mixing.StartPulay 6
"""


def evaluate(trial, source_dir, output, solver, bases, env, settings, geometries, timeout, element):
    vps = source_dir / trial["output"]
    if design.digest(vps) != trial["sha256"]:
        raise ValueError("VPS checksum differs from the native report")
    result = {"id": trial["id"], "vps_sha256": trial["sha256"], "levels": []}
    for basis, cutoff, orbitals in settings:
        energies, timings = {}, {}
        for name, distance in geometries:
            case = output / trial["id"] / f"{basis}-{cutoff}" / name
            pao = case / "data/PAO"
            pao.mkdir(parents=True)
            target = case / "data/VPS"
            target.mkdir()
            shutil.copyfile(vps, target / f"{element}Trial.vps")
            shutil.copyfile(bases[basis], pao / bases[basis].name)
            deck = f"{element}.dat"
            (case / deck).write_text(input_text(basis, cutoff, orbitals, distance, element))
            logfile = case / "stdout.log"
            timings[name] = design.execute([solver, deck, "-nt", "1"], case, logfile, env, timeout)
            log = logfile.read_text(errors="replace")
            total = re.findall(r"^\s*Utot\s*=\s*(" + design.NUMBER + r")", log, re.M)
            if "The SCF was achieved at MD=" not in log or "calculation was normally finished." not in log or not total:
                raise ValueError(f"OpenMX did not report SCF convergence and a final energy in {case}")
            energy = float(total[-1].lower().replace("d", "e"))
            if not math.isfinite(energy):
                raise ValueError(f"nonfinite final energy in {case}")
            energies[name] = energy
        result["levels"].append({"basis": basis, "integration_cutoff_Ry": cutoff,
                                 "orbitals": orbitals, "energy_Ha": energies if "anchor" in energies else energies["atom"],
                                 "wall_seconds": timings if "anchor" in energies else timings["atom"]})
        design.write_json(output / trial["id"] / "report.json", result)
    return result


def relative_meV(energies):
    return {name: (energy - energies["anchor"]) * HARTREE_TO_MEV
            for name, energy in energies.items() if name != "anchor"}


def molecular_reference(output, element):
    # OpenMX's unpolarized PZ run uses the scalar component of the VPS.
    # Compare to spin-free X2C and record the scalar relativistic correction.
    from pyscf import __version__, dft, gto, lib
    lib.num_threads(1)
    levels = []
    for basis, grid in AE_SETTINGS:
        energies = {}
        for name, distance in DISTANCES[element]:
            geometry = f"{element} 0 0 0; {element} {distance} 0 0"
            molecule = gto.M(atom=geometry, basis=basis, unit="Angstrom", verbose=0)
            solvers = {"spin_free_x2c": dft.RKS(molecule).sfx2c1e()}
            if (basis, grid) == AE_SETTINGS[-1]:
                solvers["nonrelativistic"] = dft.RKS(molecule)
            for model, mf in solvers.items():
                mf.xc = "LDA_X,LDA_C_PZ"
                mf.grids.level = grid
                mf.conv_tol = 1e-11
                energy = mf.kernel()
                if not mf.converged:
                    raise ValueError(f"PySCF {model} did not converge at {distance} Angstrom")
                energies.setdefault(model, {})[name] = design.finite(energy, "PySCF energy")
        levels.append({"basis": basis, "grid_level": grid, "energy_Ha": energies})
    result = {"pyscf_version": __version__, "libxc_version": dft.libxc.__version__,
              "xc": "LDA_X + LDA_C_PZ", "element": element,
              "distance_angstrom": dict(DISTANCES[element]), "levels": levels}
    design.write_json(output / "all-electron.json", result)
    return result


def score(levels, reference):
    # The final two calculations share the basis. Include the difference
    # from the smaller basis and compare signed energies before errors.
    curves = [relative_meV(level["energy_Ha"]) for level in levels]
    fine = curves[-1]
    return {
        "relative_meV_dimer": fine,
        "worst_error_meV_dimer": max(abs(value - reference[name]) for name, value in fine.items()),
        "observed_drift_meV_dimer": max(abs(value - curve[name]) for curve in curves[:-1]
                                        for name, value in fine.items()),
    }


def compare_dimer(report, reference):
    ae_curves = [relative_meV(level["energy_Ha"]["spin_free_x2c"]) for level in reference["levels"]]
    ae = ae_curves[-1]
    nonrel = relative_meV(reference["levels"][-1]["energy_Ha"]["nonrelativistic"])
    ref_drift = max(abs(value - curve[name]) for curve in ae_curves[:-1]
                    for name, value in ae.items())
    relativistic_shift = max(abs(value - nonrel[name]) for name, value in ae.items())
    report["reference"] = {"relative_meV_dimer": ae, "observed_drift_meV_dimer": ref_drift,
                           "nonrelativistic_difference_meV_dimer": relativistic_shift}
    successful = {row["id"]: score(row["levels"], ae) for row in report["trials"] if "levels" in row}
    base = successful.get("default")
    report["dimer_results"] = successful
    for name, tuned in successful.items():
        if base is None or name == "default":
            continue
        reduction = base["worst_error_meV_dimer"] - tuned["worst_error_meV_dimer"]
        uncertainty = (base["observed_drift_meV_dimer"] + tuned["observed_drift_meV_dimer"]
                       + 2 * (ref_drift + relativistic_shift))
        tuned["paired_result"] = {"reduction_meV_dimer": reduction, "combined_drift_meV_dimer": uncertainty,
                                "outcome": ("improved" if reduction > uncertainty else "regressed" if
                                            reduction < -uncertainty else "within_numerical_drift")}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("native_report", type=Path)
    parser.add_argument("--openmx", required=True)
    parser.add_argument("--pao-dir", type=Path, required=True, help="OpenMX DFT_DATA19/PAO")
    parser.add_argument("--dimer", action="store_true", help="match dimer relative energies to PySCF all-electron PZ LDA")
    parser.add_argument("--element", choices=DIMER_SETTINGS, default="He")
    parser.add_argument("--trials", nargs="+", metavar="ID", help="run only the named trials")
    parser.add_argument("--jobs", type=int, default=3)
    parser.add_argument("--timeout", type=int, default=600, help="wall time limit per OpenMX SCF, in seconds")
    parser.add_argument("-o", "--output", required=True, type=Path)
    args = parser.parse_args()
    element = args.element
    executable = shutil.which(args.openmx)
    if not executable or min(args.jobs, args.timeout) < 1:
        parser.error("supply an installed OpenMX executable and positive jobs and timeout")
    solver = str(Path(executable).resolve())
    if element != "He" and not args.dimer:
        parser.error("use --dimer for the neon comparison")
    settings = DIMER_SETTINGS[element] if args.dimer else tuple((basis, cutoff, "s2p1") for basis, cutoff in SETTINGS)
    geometries = DISTANCES[element] if args.dimer else (("atom", None),)
    bases = {basis: args.pao_dir / f"{basis}.pao" for basis, _, _ in settings}
    if any(not path.is_file() for path in bases.values()):
        parser.error("PAO directory must supply " + ", ".join(bases))
    native = json.loads(args.native_report.read_text())
    arms = [arm for arm in native["arms"] if
            (arm["engine"], arm["element"], arm["xc"], arm["relativity"], arm["format"]) ==
            ("adpack", element, "pz", "full", "openmx")]
    if len(arms) != 1:
        parser.error(f"need one matched fully relativistic {element}/PZ ADPACK VPS arm")
    trials = [trial for trial in arms[0]["trials"] if not args.trials or trial["id"] in args.trials]
    selected = {trial["id"] for trial in trials}
    if args.trials and set(args.trials) - selected or args.dimer and ("default" not in selected or len(selected) < 2):
        parser.error("select known trials, including a default and alternative for --dimer")
    args.output.mkdir(parents=True)
    report = {"scope": "isolated-He native-consumer and numerical smoke test without a reference",
              "solver_sha256": design.digest(solver),
              "native_report_sha256": design.digest(args.native_report),
              "basis_sha256": {basis: design.digest(path) for basis, path in bases.items()},
              "trials": []}
    env = dict(os.environ, OMP_NUM_THREADS="1", OPENBLAS_NUM_THREADS="1")
    env.setdefault("OMPI_MCA_btl", "^uct")
    if args.dimer:
        report["scope"] = f"scalar {element}2 deformation energies at matched PZ LDA and a measured basis/grid ladder"
        reference = molecular_reference(args.output, element)
    with ThreadPoolExecutor(max_workers=args.jobs) as pool:
        runs = [(trial, pool.submit(evaluate, trial, args.native_report.parent, args.output, solver, bases,
                                    env, settings, geometries, args.timeout, element))
                for trial in trials if trial.get("output")]
        for trial, future in runs:
            try:
                result = future.result()
            except (ValueError, OSError) as error:
                result = {"id": trial["id"], "error": str(error)}
            report["trials"].append(result)
            design.write_json(args.output / "report.json", report)
        report["trials"].extend({"id": trial["id"], "error": "native generation gave no deliverable"}
                                for trial in trials if not trial.get("output"))
    if args.dimer:
        compare_dimer(report, reference)
    design.write_json(args.output / "report.json", report)
    return 2 if any("error" in trial for trial in report["trials"]) else 0


if __name__ == "__main__":
    sys.exit(main())
