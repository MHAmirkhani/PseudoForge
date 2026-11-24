"""Freeze a QE paired-resolution pilot using ACWF unary references."""

import argparse
import json
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path[:0] = [str(ROOT / "tools"), str(ROOT / "examples/design-si-eos")]
from make_protocols import ANGSTROM_PER_BOHR, RY_EV, cubic_qe_input, eos_energy
import pf_design as design


REFERENCE_REVISION = "83837daf4532b3bfdc03bceaa28a649d698f62d2"
REFERENCES = {
    "AE-average": "d7844caa127eae860fe5087ead42f80d1b6b5eb952a686ff4b912ddaed7db48b",
    "fleur": "dedd8b114839ac5cfe8f436747a0add43b3ea5f2d88823e45284ed0e05766498",
    "wien2k-dk_0.06": "8a036327f119564c466047ca92a0f1e95aede0dda268092816b22019623a37a9",
}
ELEMENTS = {"Li": (6.94, 3), "Mg": (24.305, 10)}
PHASES = {"BCC": (3, 2), "FCC": (2, 4)}
MODES = {"stock": {}, "rc97": {"rcut_scale": 0.97}}
SETTINGS = {
    name: {"ecutwfc": wfc, "ecutrho": 8 * wfc, "k_mesh": [mesh] * 3}
    for name, wfc, mesh in (("low", 60, 12), ("cutoff", 90, 12), ("mesh", 60, 20),
                            ("crossed", 90, 20), ("audit", 110, 28), ("guard", 120, 36))
}
COMPARISONS = {
    name: {"from": start, "to": stop,
           "changed": [key for key in SETTINGS[start] if SETTINGS[start][key] != SETTINGS[stop][key]]}
    for name, start, stop in (("diagonal", "low", "crossed"), ("cutoff-low", "low", "cutoff"),
                              ("cutoff-high", "mesh", "crossed"), ("mesh-low", "low", "mesh"),
                              ("mesh-high", "cutoff", "crossed"), ("audit", "crossed", "audit"),
                              ("guard", "audit", "guard"))
}


def load_references(directory, output):
    refs = {}
    for method, checksum in REFERENCES.items():
        path = directory / f"results-unaries-verification-PBE-v1-{method}.json"
        raw = path.read_bytes()
        target = output / path.name
        target.write_bytes(raw)
        if design.digest(target) != checksum:
            raise ValueError(f"{path} differs from the pinned unary reference")
        refs[method] = json.loads(raw)
    return refs


def evaluate_fit(fit, volume):
    return eos_energy(volume, fit["min_volume"], fit["bulk_modulus_ev_ang3"], fit["bulk_deriv"])


def make_block(output, refs, element, mass, valence):
    output.mkdir()
    cases, signed = [], {}
    for phase, (ibrav, factor) in {**PHASES, "SC": (1, 1)}.items():
        split = "train" if phase == "SC" else "test"
        key = f"{element}-X/{phase}"
        for ref in refs.values():
            if ref["num_atoms_in_sim_cell"][key] != 1:
                raise ValueError(f"{key} is not a one-atom primitive cell")
        volume0 = refs["AE-average"]["BM_fit_data"][key]["min_volume"]
        volumes = [0.94 * volume0, volume0]
        curves = {method: [evaluate_fit(ref["BM_fit_data"][key], v) for v in volumes]
                  for method, ref in refs.items()}
        # Score compression relative to equilibrium within each phase.
        if split == "test":
            signed[phase] = {method: 1000 * (values[0] - values[1])
                             for method, values in curves.items()}
        for number, volume in enumerate(volumes, 1):
            case_id = f"{phase.lower()}-{split}-{number}"
            alat = (factor * volume)**(1 / 3) / ANGSTROM_PER_BOHR
            # The existing convergence runner executes only the test split.
            filename = f"{case_id}.in"
            (output / filename).write_text(cubic_qe_input(
                ibrav, alat, None, ((element, (0, 0, 0)),), element, {element: mass}))
            cases.append({
                "id": case_id, "input": filename,
                "group": f"{phase.lower()}-{split}", "split": split,
                "relative_to": f"{phase.lower()}-{split}-{3 - number}",
                "reference": {
                    "kind": "all-electron", "xc": "pbe", "relativity": "scalar",
                    "energy_Ry": curves["AE-average"][number - 1] / RY_EV,
                    "source": f"ACWF {key}, Birch-Murnaghan fit, {REFERENCE_REVISION}",
                },
                "tolerances": {"relative_energy_Ry_atom": 0.005 / RY_EV},
            })
    candidates = [{"id": name, "engine": "oncvpsp", "family": "nc", "profile": "sg15",
                   "ecutwfc": 60, "ecutrho": 480, "options": options} for name, options in MODES.items()]
    protocol = {
        "schema_version": 1, "element": element, "xc": "pbe", "relativity": "scalar",
        "valence_electrons": valence, "benchmarks": cases, "candidates": candidates,
        "repeats": 1, "timeout_seconds": 240, "convergence": {
            "base_k_mesh": [12] * 3, "tolerance_fraction": 0.2,
            "levels": [SETTINGS["crossed"]],
        },
    }
    path = output / "protocol.json"
    design.write_json(path, protocol)
    design.load_protocol(path)
    return signed


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("references", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    output = args.output.resolve()
    output.mkdir()
    refs = load_references(args.references, output)
    signed = {e: make_block(output / e, refs, e, *block) for e, block in ELEMENTS.items()}
    design.write_json(output / "settings.json", {"settings": SETTINGS, "comparisons": COMPARISONS})
    design.write_json(output / "reference.json", signed)
    design.write_json(output / "endpoint.json", {
        "absolute_error_limit_meV_atom": 5, "numerical_drift_limit_meV_atom": 1,
        "policy": "compare diagonal and crossed decisions against separate audit/guard levels",
        "promotion": "paired worst-phase improvement exceeds contemporaneous observed resolution",
        "reference_revision": REFERENCE_REVISION,
        "required_modes": list(MODES), "required_phases": list(PHASES),
        "required_settings": list(SETTINGS),
    })
    design.write_json(output / "protocol-sha256.json", {
        str(path.relative_to(output)): design.digest(path)
        for path in sorted(output.rglob("*")) if path.is_file()
    })


if __name__ == "__main__":
    main()
