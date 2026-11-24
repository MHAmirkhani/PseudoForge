"""Freeze the carbon and aluminium QE benchmark and the silicon donor control."""

import argparse
import hashlib
import json
from pathlib import Path
import re
import shutil
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / "tools"), str(ROOT / "examples/design-si-eos")]
from make_protocols import ANGSTROM_PER_BOHR, RY_EV, cubic_qe_input, eos_energy
import pf_design as design

REFERENCES = {
    "unaries": {
        "AE-average": "d7844caa127eae860fe5087ead42f80d1b6b5eb952a686ff4b912ddaed7db48b",
        "fleur": "dedd8b114839ac5cfe8f436747a0add43b3ea5f2d88823e45284ed0e05766498",
        "wien2k-dk_0.06": "8a036327f119564c466047ca92a0f1e95aede0dda268092816b22019623a37a9",
    },
    "oxides": {
        "AE-average": "6dd6873cde0d80da9126ef9b5bc8f0489ee3e1ad27d2860fab719591579c11f9",
        "fleur": "2b62b357a9d2f25017f8c13804d7605aff9200cc3736c347dea903bbea613424",
        "wien2k-dk_0.06": "b5ab624eb2c9e83ecb1d3f315abd59c2b14fd1e5da19e4239d092afab8633309",
    },
}
REFERENCE_REVISION = "83837daf4532b3bfdc03bceaa28a649d698f62d2"
VALENCE = {"Al": 3, "C": 4, "Si": 4}
CORE = {"Al": "[Ne]", "C": "[He]", "Si": "[Ne]"}
MASSES = {"Al": 26.9815385, "C": 12.011, "O": 15.999, "Si": 28.085}
ORIGIN = (0, 0, 0)
FAMILIES = {
    "C": (("diamond", "train", "unaries", "C-X/Diamond", 2, 4,
           (("C", ORIGIN), ("C", (0.25, 0.25, 0.25)))),
          ("fcc", "test", "unaries", "C-X/FCC", 2, 4, (("C", ORIGIN),)),
          ("sc", "test", "unaries", "C-X/SC", 1, 1, (("C", ORIGIN),))),
    "Al": (("fcc", "train", "unaries", "Al-X/FCC", 2, 4, (("Al", ORIGIN),)),
           ("rocksalt", "test", "oxides", "Al-XO", 2, 4,
            (("Al", ORIGIN), ("O", (0.5, 0.5, 0.5)))),
           ("fluorite", "test", "oxides", "Al-XO2", 2, 4,
            (("Al", ORIGIN), ("O", (0.25, 0.25, 0.25)), ("O", (0.75, 0.75, 0.75))))),
    "Si": (("diamond-train", "train", "unaries", "Si-X/Diamond", 2, 4,
            (("Si", ORIGIN), ("Si", (0.25, 0.25, 0.25)))),
           ("diamond-evaluation", "test", "unaries", "Si-X/Diamond", 2, 4,
            (("Si", ORIGIN), ("Si", (0.25, 0.25, 0.25))))),
}


def reference_data(directory, archive):
    archive.mkdir()
    result = {}
    for kind, methods in REFERENCES.items():
        result[kind] = {}
        for method, expected in methods.items():
            filename = f"results-{kind}-verification-PBE-v1-{method}.json"
            data = (directory / filename).read_bytes()
            if hashlib.sha256(data).hexdigest() != expected:
                raise ValueError(f"{filename} differs from the pinned ACWF file")
            result[kind][method] = json.loads(data)
            (archive / filename).write_bytes(data)
    return result


def channel_radius(deck, element, engine):
    if engine == "oncvpsp":
        cards = [row.split() for row in deck.splitlines()
                 if row.strip() and not row.lstrip().startswith("#")]
        symbol, atomic_number, core, valence_rows, xc, _ = cards[0]
        start = 1 + int(core)
        valence = cards[start:start + int(valence_rows)]
        occupied_p = any(int(row[1]) == 1 and float(row[2]) > 0 for row in valence)
        radius = float(next(row[1] for row in cards[start + int(valence_rows) + 1:]
                            if len(row) == 6 and row[0] == "1"))
        charge = sum(float(row[2]) for row in valence)
        valid = symbol == element and int(atomic_number) > charge and xc == "4"
    else:
        cards = re.findall(r"^\s*\d+[A-Za-z]\s+\d+\s+(\d+)\s+(\S+)\s+\S+\s+(\S+)\s+(\S+)\s+\S+\s*$",
                           deck, re.M)
        radii = {float(radius) for l, _, radius, _ in cards if l == "1"}
        radius, = radii
        occupied_p = any(l == "1" and float(occupation) > 0 for l, occupation, _, _ in cards)
        charge = sum(float(occupation) for _, occupation, _, _ in cards)
        valid = (re.search(r"\btitle\s*=\s*'" + element + r"'", deck)
                 and re.search(r"\bconfig\s*=\s*'" + re.escape(CORE[element]), deck)
                 and re.search(r"\bdft\s*=\s*'PBE'", deck)
                 and re.search(r"\brel\s*=\s*1\b", deck)
                 and re.search(r"\bpseudotype\s*=\s*2\b", deck)
                 and re.search(r"\btm\s*=\s*\.true\.", deck, re.I))
    if not valid or charge != VALENCE[element] or not occupied_p or not 0 < radius < 5:
        raise ValueError(f"{engine}/{element} has no compatible occupied PBE NC p matching radius")
    return radius


def recipe(root, element, engine, profile, name, radius=None):
    command = [str(ROOT / "pseudoforge"), "recipe", element, "-t", "nc", "-x", "pbe",
               "-r", "scalar", "--engine", engine, "-p", profile]
    if radius is not None:
        command.extend(("--channel-rc", f"p:{radius:.8f}"))
    process = subprocess.run(command, capture_output=True, text=True)
    (root / f"{name}.stderr").write_text(process.stderr)
    process.check_returncode()
    deck = root / f"{name}.in"
    deck.write_text(process.stdout)
    actual = channel_radius(process.stdout, element, engine)
    if radius is not None and abs(actual - radius) >= 1e-6:
        raise ValueError(f"{engine}/{element} did not render the requested p radius")
    return actual, design.digest(deck)


def candidate(identifier, engine, profile, radius=None):
    return {"id": identifier, "engine": engine, "profile": profile, "family": "nc",
            "ecutwfc": 70, "ecutrho": 560,
            "options": {} if radius is None else {"channel_radii": [f"p:{radius:.8f}"]}}


def make_candidates(root, element):
    donor, donor_hash = recipe(root, element, "oncvpsp", "pseudodojo", "donor-oncv-default")
    receiver, receiver_hash = recipe(root, element, "ld1", "psl-high", "receiver-ld1-default")
    transferred = round(receiver + 0.25 * (donor - receiver), 8)
    if not 0 < abs(transferred - receiver) <= 0.10 * receiver:
        raise ValueError(f"{element}: transfer must change the p radius by at most 10 percent")
    _, applied_hash = recipe(root, element, "ld1", "psl-high", "receiver-ld1-donor", transferred)
    proposal = candidate("ld1-p-proposal", "ld1", "psl-high", transferred)
    design.write_json(root / "donor.json", {
        "candidate_id": proposal["id"], "options": proposal["options"], "evidence": {
            "element": element, "valence_electrons": VALENCE[element], "xc": "pbe", "relativity": "scalar",
            "units": "bohr", "quantity": "occupied nonlocal-projector p-channel radial matching radius",
            "rule": "receiver + 0.25 * (donor - receiver), with a 10 percent maximum change",
            "donor_oncv_p_radius": donor, "receiver_ld1_p_radius": receiver, "proposed_ld1_p_radius": transferred,
            "donor_input_sha256": donor_hash, "receiver_input_sha256": receiver_hash,
            "edited_receiver_input_sha256": applied_hash,
        }})
    baseline = [candidate("ld1-default", "ld1", "psl-high"),
                candidate("ld1-p-proposal", "ld1", "psl-high", receiver * 0.97)]
    if element == "Si":
        return [*baseline, {**proposal, "id": "ld1-p-donor"}]
    return [*baseline, candidate("oncv-default", "oncvpsp", "pseudodojo"),
            candidate("oncv-p-0.97", "oncvpsp", "pseudodojo", donor * 0.97),
            candidate("oncv-p-1.03", "oncvpsp", "pseudodojo", donor * 1.03)]


def evaluate_fit(fit, volume):
    return eos_energy(volume, fit["min_volume"], fit["bulk_modulus_ev_ang3"], fit["bulk_deriv"])


def make_benchmarks(root, element, refs):
    cases, uncertainty = [], {}
    for label, split, dataset, key, ibrav, factor, sites in FAMILIES[element]:
        datasets = refs[dataset]
        average = datasets["AE-average"]
        nat = len(sites)
        if any(series["num_atoms_in_sim_cell"][key] != nat for series in datasets.values()):
            raise ValueError(f"{key}: ACWF cell population differs from the supplied geometry")
        fit = average["BM_fit_data"][key]
        fractions = ((0.96, 1.02) if split == "train" else (0.98, 1.04)) if element == "Si" else (0.94, 1.0)
        volumes = [fit["min_volume"] * fraction for fraction in fractions]
        midpoint_delta = evaluate_fit(fit, volumes[0]) - evaluate_fit(fit, volumes[1])
        code_deltas = {method: (evaluate_fit(series["BM_fit_data"][key], volumes[0])
                                - evaluate_fit(series["BM_fit_data"][key], volumes[1]))
                       for method, series in datasets.items() if method != "AE-average"}
        uncertainty[label] = {
            "split": split, "reference_key": key, "volumes_A3": volumes, "nat": nat,
            "signed_average_meV_atom": 1000 * midpoint_delta / nat,
            "signed_source_meV_atom": {method: 1000 * value / nat for method, value in code_deltas.items()},
            "max_ae_average_disagreement_meV_atom":
                1000 * max(abs(value - midpoint_delta) for value in code_deltas.values()) / nat,
        }
        for index, volume in enumerate(volumes, 1):
            case_id = f"{label}-{index}"
            alat = (factor * volume) ** (1 / 3) / ANGSTROM_PER_BOHR
            (root / (case_id + ".in")).write_text(cubic_qe_input(
                ibrav, alat, None, sites, element, MASSES, stress=True))
            cases.append({"id": case_id, "input": case_id + ".in", "group": label, "split": split,
                          "relative_to": f"{label}-{3-index}",
                          "reference": {"kind": "all-electron", "xc": "pbe", "relativity": "scalar",
                                        "energy_Ry": evaluate_fit(fit, volume) / RY_EV,
                                        "source": f"ACWF PBE all-electron average {key} at revision {REFERENCE_REVISION}"},
                          "tolerances": {"relative_energy_Ry_atom": 0.005 / RY_EV}})
    design.write_json(root / "reference-resolution.json", uncertainty)
    return cases


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("reference_directory", type=Path)
    parser.add_argument("oxygen_upf", type=Path)
    parser.add_argument("--pw", required=True, type=Path)
    parser.add_argument("-o", "--output", required=True, type=Path)
    args = parser.parse_args()
    output = args.output.resolve()
    output.mkdir()
    refs = reference_data(args.reference_directory, output / "references")
    for element in FAMILIES:
        root = output / element
        root.mkdir()
        fixed = {}
        if element == "Al":
            shutil.copyfile(args.oxygen_upf, root / "O.fixed.UPF")
            fixed = {"O": "O.fixed.UPF"}
        cases = make_benchmarks(root, element, refs)
        candidates = make_candidates(root, element)
        protocol = {"schema_version": 1, "element": element, "xc": "pbe", "relativity": "scalar",
                    "valence_electrons": VALENCE[element], "fixed_pseudos": fixed,
                    "reference_description": "ACWF Birch–Murnaghan finite-smearing PBE EOS by family.",
                    "benchmarks": cases, "candidates": candidates, "selection": "accuracy",
                    "timeout_seconds": 240, "repeats": 1,
                    "convergence": {"base_k_mesh": [12] * 3, "tolerance_fraction": 0.2,
                                    "levels": [{"ecutwfc": 90, "ecutrho": 720, "k_mesh": [16] * 3}]}}
        path = root / "protocol.json"
        design.write_json(path, protocol)
        design.load_protocol(path)
    files = sorted(path for path in output.rglob("*") if path.is_file())
    design.write_json(output / "campaign-lock.json", {
        "baseline": "e4a5e61",
        "code_sha256": {
            name: design.digest(ROOT / name) for name in (
                "experiments/multi-family-l6/prepare.py", "examples/design-si-eos/compare_search.py",
                "examples/design-si-eos/make_protocols.py", "tools/pf_design.py", "lib/recipe.sh",
            )
        },
        "reference_revision": REFERENCE_REVISION,
        "solver_sha256": design.digest(args.pw.resolve(strict=True)),
        "solver_dependency_note": "For a launcher script, also record the executable and runtime in the campaign environment.",
        "frozen_sha256": {str(path.relative_to(output)): design.digest(path) for path in files},
        "study_elements": ["C", "Al"], "donor_control_element": "Si",
        "policies": ["single-arm-bayesian", "uniform", "adaptive", "adaptive-donor"],
        "single_arm": ["oncvpsp", "nc"], "seeds": [73],
        "active_training_core_hours_per_policy": 0.16, "maximum_trials_per_policy": 3,
        "primary_endpoint": "Proportion of all frozen element blocks with a selected candidate passing every distinct evaluation group",
        "secondary_endpoints": ["training failure and rejection rate", "QE time", "worst evaluation error", "paired donor resolution"],
    })


if __name__ == "__main__":
    main()
