"""Frozen geometries, numerical controls and I/O for the molecular campaign."""

import json
import math
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / "tools"), str(ROOT / "examples/design-si-eos")]
from make_protocols import RY_EV, eos_energy
import pf_design as design

REVISION = "83837daf4532b3bfdc03bceaa28a649d698f62d2"
LEVELS = {
    "work": (50, 200, 11),
    "cutoff": (70, 280, 11),
    "box": (70, 280, 13),
    "audit": (90, 360, 13),
}
BLOCKS = {
    # element: (matched valence, occupied channel, training, two evaluations)
    "B": (3, "p", "BH", "BF", "BCl"),
    "N": (5, "p", "N2", "PN", "N2O"),
    "F": (7, "p", "HF", "F2", "ClF"),
    "P": (5, "p", "P2", "PH3", "PF3"),
    "S": (6, "p", "CS", "SiS", "H2S"),
    "Cl": (7, "p", "HCl", "Cl2", "AlCl"),
    "O": (6, "p", "CO", "SiO", "H2O"),
}
MASS = {"H": 1.008, "Be": 9.0122, "B": 10.81, "C": 12.011,
        "N": 14.007, "O": 15.999, "F": 18.9984, "Na": 22.9898,
        "P": 30.9738, "S": 32.06, "Cl": 35.45, "Si": 28.085, "Al": 26.9815}
LIMITS = {"drift_meV_atom": .3, "force_drift_Ry_bohr": .0004,
          "energy_meV_atom": 5, "force_Ry_bohr": .004,
          "ae_energy_meV_atom": .12, "ae_force_Ry_bohr": .00035,
          "useful_gain_meV_atom": 1, "signal_multiple": 3}
SEARCH = {"seeds": [37, 73, 109], "policies": ["single-oncv-bayesian", "uniform-pool", "donor-pool"],
          "logical_cpus": 1, "training_core_hours": .25, "maximum_trials": 3,
          "minimum_eligible_blocks": 4}


def diatom(left, right, distance):
    return [(left, (-distance / 2, 0, 0)), (right, (distance / 2, 0, 0))]


def ring(center, ligand, bond, z=0):
    return [(center, (0, 0, 0))] + [
        (ligand, (bond * math.cos(i * 2 * math.pi / 3), bond * math.sin(i * 2 * math.pi / 3), z))
        for i in range(3)]


def bend(center, ligand, x, y):
    return [(center, (0, 0, 0)), (ligand, (x, y, 0)), (ligand, (-x, y, 0))]


# Nominal fixed geometries in angstrom. The two scaled geometries are
# single points, with the same coordinates in the AE and native solvers.
GEOMETRIES = {
    "BH": diatom("B", "H", 1.23),
    "BF": diatom("B", "F", 1.26),
    "BCl": diatom("B", "Cl", 1.72),
    "N2": diatom("N", "N", 1.10),
    "PN": diatom("P", "N", 1.49),
    "N2O": [("N", (-1.13, 0, 0)), ("N", (0, 0, 0)), ("O", (1.19, 0, 0))],
    "HF": diatom("H", "F", .92), "F2": diatom("F", "F", 1.41),
    "ClF": diatom("Cl", "F", 1.63),
    "PH3": ring("P", "H", 1.16, -.82), "P2": diatom("P", "P", 1.89),
    "PF3": ring("P", "F", 1.27, -.91),
    "H2S": bend("S", "H", .96, .93), "CS": diatom("C", "S", 1.54),
    "SiS": diatom("Si", "S", 1.93),
    "HCl": diatom("H", "Cl", 1.275), "Cl2": diatom("Cl", "Cl", 1.988),
    "AlCl": diatom("Al", "Cl", 2.13),
    "H2O": bend("O", "H", .76, .59), "CO": diatom("C", "O", 1.13),
    "SiO": diatom("Si", "O", 1.51),
}
SCALES = (.97, 1.03)


def digest(path):
    return design.digest(path)


def read(path):
    return json.loads(path.read_text())


def write(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    design.write_json(path, value)


def geometries():
    return {name: [[[sym, [round(scale * x, 10) for x in xyz]] for sym, xyz in geometry]
                   for scale in SCALES] for name, geometry in GEOMETRIES.items()}


def discovery(directory):
    result = {}
    for kind in ("unaries", "oxides"):
        prefix = f"results-{kind}-verification-PBE-v1-"
        data = {path.stem.removeprefix(prefix): read(path) for path in directory.glob(f"{prefix}*.json")}
        anchor = data["AE-average"]
        rows = []
        for key, avg in anchor["BM_fit_data"].items():
            if key.split("-")[0] not in BLOCKS:
                continue
            volume = avg["min_volume"]
            nat = anchor["num_atoms_in_sim_cell"][key]
            def relative(fit):
                args = [fit[k] for k in ("min_volume", "bulk_modulus_ev_ang3", "bulk_deriv")]
                return (eos_energy(volume * .94, *args) - eos_energy(volume, *args)) * 1000 / nat
            mean = relative(avg)
            deltas = {method: relative(values["BM_fit_data"][key]) - mean
                      for method, values in data.items()
                      if method != "AE-average" and key in values["BM_fit_data"]}
            rows.append({"prototype": key, "atoms": nat, "ae_mean_meV_atom": mean,
                         "deviations_meV_atom": deltas})
        result[kind] = rows
    return result


def freeze(work, qe, launcher, ld1, oncv, python):
    work = work.resolve()
    policy = {
        "revision": REVISION, "levels": LEVELS, "blocks": BLOCKS, "geometries_angstrom": geometries(),
        "limits": LIMITS, "search": SEARCH, "xc": "PBE", "relativity": "scalar",
        "reference_levels": [["aug-pcseg3", 4], ["aug-pcseg4", 4], ["aug-pcseg4", 5]],
        "source_sha256": {str(p.relative_to(ROOT)): digest(p) for p in
                          (ROOT / "tools/pf_design.py", *sorted(Path(__file__).parent.glob("*.py")))},
        "screen": "For eligibility both stock arms must pass cutoff, box and audit on every prototype. "
                  "Read work on training only. Start with the training prototype. Stop a block after its "
                  "first witnessed mandatory rejection. Whole-campaign stop is allowed when fewer than four "
                  "qualifiers would remain even if all still-unresolved blocks passed. "
                  "The fixed arms must match valence and finish native generation. Audit accuracy of stock "
                  "does not enter block admission. Qualification uses molecular deformation and forces.",
        "exclude": "Retain all failures. Exclude a block before candidate generation if either stock arm "
                   "fails any required reference, numerical or native generation gate. Stop confirmatory "
                   "policy execution if fewer than four qualify.",
        "donor": "Move the occupied receiver radius halfway toward the donor, capped at 15% of the "
                 "receiver. Estimate training response from a frozen symmetric receiver probe at +/-8%. "
                 "Admit a proposal only if predicted gain exceeds the practical floor, three times the "
                 "stock numerical/reference resolution and twice the observed interpolation defect.",
        "holdout": "Policy selection sees only training measurements. Reuse deterministic measurements "
                   "across seeds with full measured one-core logical charges. Audit the union of selected "
                   "potentials after the policy lock and retain failed attempts.",
        "scope": "Neutral closed-shell molecular deformation, with solid EOS as independent discovery data.",
    }
    for key, path in {"qe": qe, "launcher": launcher, "ld1": ld1, "oncv": oncv, "pyscf_python": python}.items():
        policy[key] = {"path": str(path.absolute()), "sha256": digest(path.resolve(strict=True))}
    policy["reference_files_sha256"] = {p.name: digest(p) for p in sorted((work / "references").glob("*.json"))}
    lock = work / "screen-lock.json"
    with lock.open("x") as out:
        json.dump(policy, out, indent=2, allow_nan=False)
        out.write("\n")
    write(work / "discovery.json", discovery(work / "references"))
    return digest(lock)
