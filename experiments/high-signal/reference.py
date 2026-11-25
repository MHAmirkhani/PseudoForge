"""Compute all-electron energies and analytic forces with PySCF."""

import argparse
from concurrent.futures import ThreadPoolExecutor
import hashlib
import json
import math
import os
from pathlib import Path
import subprocess
import sys
import time

from screen import THREADS
from study import RY_EV, digest, read, write

AUXILIARY = "def2-universal-jkfit"


def calculate(settings, report, log):
    import pyscf
    from pyscf import dft, gto, lib

    lib.num_threads(1)
    geometry = settings["geometry"]
    levels = settings["levels"]
    species = {symbol for symbol, _ in geometry}
    metadata = {"pyscf": pyscf.__version__, "libxc": dft.libxc.__version__,
                "basis_sha256": {}, "levels": [], "point_driver_sha256": digest(Path(__file__))}
    for name in {name for name, _ in levels} | {AUXILIARY}:
        for symbol in species:
            metadata["basis_sha256"][f"{name}:{symbol}"] = hashlib.sha256(
                json.dumps(gto.basis.load(name, symbol), sort_keys=True).encode()).hexdigest()
    for basis, grid in levels:
        started = time.monotonic()
        output = log.with_name(f"ae-{basis}-{grid}.out")
        molecule = gto.M(atom=geometry, unit="Angstrom", charge=0, spin=0, basis=basis,
                         verbose=4, max_memory=900, output=str(output))
        if molecule.nelectron != sum(gto.charge(symbol) for symbol, _ in geometry):
            raise ValueError("reference does not include all electrons")
        calc = dft.RKS(molecule).sfx2c1e().density_fit(auxbasis=AUXILIARY)
        calc.xc = "pbe"
        calc.grids.level = grid
        calc.conv_tol = 1e-11
        calc.max_cycle = 150
        energy = float(calc.kernel())
        if not calc.converged or not math.isfinite(energy):
            raise ValueError(f"{basis}, grid {grid}: all-electron SCF failed")
        gradient = calc.nuc_grad_method().kernel()
        forces = (-2 * gradient).tolist()
        if any(not math.isfinite(f) for xyz in forces for f in xyz):
            raise ValueError("nonfinite gradient")
        metadata["levels"].append({"basis": basis, "grid": grid, "auxiliary": AUXILIARY,
                                   "energy_Ry": 2 * energy, "forces_Ry_bohr": forces,
                                   "seconds": time.monotonic() - started})
        write(report, metadata)
        molecule.stdout.close()
    metadata["complete"] = True
    write(report, metadata)


def run_suite(work, python, cores):
    lock_path = work / "screen-lock.json"
    lock = read(lock_path)
    if digest(python) != lock["pyscf_python"]["sha256"]:
        raise ValueError("Python executable differs from screen lock")
    ae = work / "all-electron"
    ae.mkdir()
    write(ae / "reference-lock.json", {"screen_sha256": digest(lock_path),
          "reference_code_sha256": digest(Path(__file__)), "runtime_path": str(python),
          "method": "All-electron density-fitted PBE with spin-free one-electron X2C and analytic gradients.",
          "affinity": cores})
    names = []
    for element, (_, _, *prototypes) in lock["blocks"].items():
        valence, _, *_ = lock["blocks"][element]
        native_path = work / "stock-native" / f"{element}.json"
        # Reference work can overlap stock QC on unrelated blocks. If the
        # stock receipts already exist, avoid an excluded valence mismatch.
        if native_path.exists():
            native = read(native_path)
            if any("failure" in r or r["valence"] != valence for r in native.values()):
                continue
        names.extend(prototypes)
    jobs = [(name, i) for name in names for i in range(2)]
    def batch(index):
        for name, i in jobs[index::len(cores)]:
            folder = ae / name / str(i)
            folder.mkdir(parents=True)
            recipe = folder / "reference-input.json"
            write(recipe, {"geometry": lock["geometries_angstrom"][name][i],
                           "levels": lock["reference_levels"]})
            status = None
            with (folder / "driver.log").open("w") as output:
                command = ["taskset", "-c", str(cores[index]), str(python), str(Path(__file__)),
                           "point", str(recipe), str(folder)]
                try:
                    status = subprocess.run(command, env=dict(os.environ, **THREADS),
                                            stdout=output, stderr=output, timeout=1800).returncode
                except subprocess.TimeoutExpired:
                    output.write("\nReference point timed out.\n")
            write(folder / "exit.json", {"status": status})
            print(f"{name}/{i}: all-electron status {status}", flush=True)
    with ThreadPoolExecutor(len(cores)) as pool:
        list(pool.map(batch, range(len(cores))))
    write(ae / "reference-completed.json", {"points": len(jobs)})


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    subparsers = parser.add_subparsers(dest="mode", required=True)
    point = subparsers.add_parser("point")
    point.add_argument("input", type=Path)
    point.add_argument("folder", type=Path)
    run = subparsers.add_parser("run")
    run.add_argument("work", type=Path)
    run.add_argument("--python", required=True, type=Path)
    run.add_argument("--cores", nargs="+", required=True, type=int)
    args = parser.parse_args()
    if args.mode == "point":
        calculate(read(args.input), args.folder / "ae-values.json", args.folder / "ae.out")
    else:
        run_suite(args.work.resolve(strict=True), args.python.absolute(), args.cores)


if __name__ == "__main__":
    main()
