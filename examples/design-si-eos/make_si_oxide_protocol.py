#!/usr/bin/env python3
"""Prepare separate silicon diamond and cubic oxide EOS families for QE."""
import argparse
import json
from pathlib import Path
import shutil

from make_protocols import ANGSTROM_PER_BOHR, RY_EV, SOURCE_SHA256, cubic_qe_input, eos_energy
from make_ti_protocols import ORIGIN, OXIDE_SHA256, read_reference

FAMILIES = (
    ("diamond", "train", "Si-X/Diamond", (("Si", ORIGIN), ("Si", (0.25,) * 3))),
    ("rocksalt", "test", "Si-XO", (("Si", ORIGIN), ("O", (0.5,) * 3))),
    ("fluorite", "test", "Si-XO2", (("Si", ORIGIN), ("O", (0.25,) * 3), ("O", (0.75,) * 3))),
)
MASSES = {"Si": 28.0855, "O": 15.999}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("unaries", type=Path)
    parser.add_argument("oxides", type=Path)
    parser.add_argument("oxygen_upf", type=Path)
    parser.add_argument("--cutoffs", type=int, nargs=2, default=(60, 75), metavar=("BASE_RY", "TIGHT_RY"))
    parser.add_argument("--meshes", type=int, nargs=2, default=(6, 8), metavar=("BASE", "TIGHT"))
    parser.add_argument("-o", "--output", type=Path, required=True)
    args = parser.parse_args()
    base, tight = args.cutoffs
    k_base, k_tight = args.meshes
    if not 0 < base < tight or not 0 < k_base < k_tight:
        parser.error("the tight cutoff and mesh must exceed their positive base values")
    references = {"train": (read_reference(args.unaries, SOURCE_SHA256), SOURCE_SHA256),
                  "test": (read_reference(args.oxides, OXIDE_SHA256), OXIDE_SHA256)}
    args.output.mkdir()
    shutil.copyfile(args.oxygen_upf, args.output / "O.fixed.UPF")
    cases = []
    for family, split, key, sites in FAMILIES:
        reference, checksum = references[split]
        fit = reference["BM_fit_data"][key]
        if reference["num_atoms_in_sim_cell"][key] != len(sites):
            raise ValueError(f"{key}: unexpected cell size")
        for tag, factor, anchor in (("compressed", 0.94, "equilibrium"), ("equilibrium", 1.0, "compressed")):
            case = f"{family}-{tag}"
            volume = factor * fit["min_volume"]
            alat = (4 * volume) ** (1 / 3) / ANGSTROM_PER_BOHR
            (args.output / f"{case}.in").write_text(cubic_qe_input(2, alat, None, sites, "Si", MASSES))
            energy = eos_energy(volume, fit["min_volume"], fit["bulk_modulus_ev_ang3"], fit["bulk_deriv"])
            cases.append({
                "id": case, "split": split, "group": family, "input": f"{case}.in",
                "relative_to": f"{family}-{anchor}",
                "reference": {"source": f"Bosoni et al., doi:10.1038/s42254-023-00655-3, {key}, {factor}; SHA-256 {checksum}",
                              "kind": "all-electron", "xc": "pbe", "relativity": "scalar", "energy_Ry": energy / RY_EV},
                "tolerances": {"relative_energy_Ry_atom": 0.005 / RY_EV},
            })
    protocol = {
        "schema_version": 1, "element": "Si", "xc": "pbe", "relativity": "scalar",
        "timeout_seconds": 1800, "repeats": 1, "selection": "accuracy",
        "reference_description": "ACWF silicon diamond training and independent SiO/SiO2 oxide families",
        "fixed_pseudos": {"O": "O.fixed.UPF"}, "benchmarks": cases,
        "candidates": [{"id": "default", "engine": "oncvpsp", "family": "nc", "profile": "sg15",
                        "ecutwfc": base, "ecutrho": 8 * base}],
        "convergence": {"base_k_mesh": [k_base] * 3, "tolerance_fraction": 0.2, "levels": [
            {"ecutwfc": tight, "ecutrho": 8 * tight, "k_mesh": [k_base] * 3},
            {"ecutwfc": tight, "ecutrho": 8 * tight, "k_mesh": [k_tight] * 3},
        ]},
    }
    (args.output / "protocol.json").write_text(json.dumps(protocol, indent=2) + "\n")


if __name__ == "__main__":
    main()
