#!/usr/bin/env python3
"""Freeze the P/S unary-polymorph portfolio check before executing solvers."""
import argparse
import hashlib
import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "examples/design-si-eos"))
from make_protocols import (ANGSTROM_PER_BOHR, RY_EV, SOURCE_SHA256,
                            cubic_qe_input, eos_energy)


PHASES = (
    ("SC", "train", 1, 1, ((0.0, 0.0, 0.0),)),
    ("BCC", "test", 3, 2, ((0.0, 0.0, 0.0),)),
    ("Diamond", "test", 2, 4, ((0.0, 0.0, 0.0), (0.25, 0.25, 0.25))),
)
POLICIES = {
    "fixed": ("bayesian", ["oncvpsp"], False),
    "uniform": ("uniform", ["oncvpsp", "ld1", "opium"], False),
    "adaptive": ("bayesian", ["oncvpsp", "ld1", "opium"], False),
    "transfer": ("bayesian", ["oncvpsp", "ld1", "opium"], True),
}


def write_json(path, value):
    path.write_text(json.dumps(value, indent=2) + "\n")


def cases_for(target, mass, reference, output):
    cases = []
    for phase, split, bravais, multiplicity, sites in PHASES:
        key = f"{target}-X/{phase}"
        fit = reference["BM_fit_data"][key]
        if reference["num_atoms_in_sim_cell"][key] != len(sites):
            raise ValueError(f"unexpected atom count for {key}")
        group = phase.lower()
        for label, factor in (("eq", 1), ("c94", 0.94)):
            case = f"{group}-{label}"
            volume = fit["min_volume"] * factor
            alat = (multiplicity * volume) ** (1 / 3) / ANGSTROM_PER_BOHR
            text = cubic_qe_input(bravais, alat, None, [(target, xyz) for xyz in sites],
                                  target, {target: mass})
            (output / f"{case}.in").write_text(text)
            energy = eos_energy(volume, fit["min_volume"], fit["bulk_modulus_ev_ang3"], fit["bulk_deriv"])
            cases.append({
                "id": case, "split": split, "group": group, "input": f"{case}.in",
                "reference": {
                    "kind": "all-electron", "xc": "pbe", "relativity": "scalar",
                    "source": f"ACWF PBE-v1 AE-average {key}, V/V0={factor}; SHA-256 {SOURCE_SHA256}",
                    "energy_Ry": energy / RY_EV,
                },
                "tolerances": {"relative_energy_Ry_atom": 0.005 / RY_EV},
                "relative_to": f"{group}-{'eq' if label == 'c94' else 'c94'}",
            })
    return cases


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("reference", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    raw = args.reference.read_bytes()
    if hashlib.sha256(raw).hexdigest() != SOURCE_SHA256:
        parser.error("expected the pinned ACWF unary AE-average data")
    reference = json.loads(raw)
    args.output.mkdir()
    (args.output / "reference.json").write_bytes(raw)
    for target, mass, valence in (("P", 30.973761998, 5), ("S", 32.06, 6)):
        directory = args.output / target
        directory.mkdir()
        cases = cases_for(target, mass, reference, directory)
        for name, (strategy, engines, transfer) in POLICIES.items():
            protocol = {
                "schema_version": 1, "element": target, "valence_electrons": valence,
                "xc": "pbe", "relativity": "scalar", "selection": "accuracy", "repeats": 1,
                "timeout_seconds": 360, "benchmarks": cases,
                "reference_description": "Locked P/S unary-polymorph deformation energies",
                "convergence": {"base_k_mesh": [6, 6, 6], "tolerance_fraction": 0.2,
                                "levels": [{"ecutwfc": 90, "ecutrho": 360, "k_mesh": [6, 6, 6]},
                                           {"ecutwfc": 90, "ecutrho": 360, "k_mesh": [8, 8, 8]}]},
                "portfolio": {"families": ["nc"], "engines": engines,
                              "radius_scales": [0.96, 1.04], "ecutwfc": 70, "ecutrho": 280,
                              "training_core_hours": 0.09, "transfer_radii": transfer},
                "search": {"strategy": strategy, "seed": 73},
            }
            write_json(directory / f"{name}.json", protocol)


if __name__ == "__main__":
    main()
