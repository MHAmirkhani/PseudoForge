"""Compare both frozen HF stock operators after the numerical intake stop."""

import argparse
import json
import os
from pathlib import Path

from campaign import physical_pseudos
from crosscheck import replay as reference_crosscheck
from directional import CELL_LEVELS, final_edges
from qualification import ae_series, qe_series
from screen import changes, observable, run_proto
from study import digest, read, write


def replay(work):
    root = work / "stock-pair-hf"
    lock = read(work / "screen-lock.json")
    plan = read(root / "pair-lock.json")
    if plan["screen_sha256"] != digest(work / "screen-lock.json"):
        raise ValueError("stock comparison no longer matches the screen")
    lock["levels"].update(CELL_LEVELS)
    ref = ae_series(lock, work / "axis-recovery" / "all-electron", "HF")
    cross = reference_crosscheck(work)["comparison"]
    alternate = observable([read(work / "reference-crosscheck" / str(i) / "ae-values.json")["levels"][0]
                            for i in (0, 1)])
    empirical_reference = [x + y for x, y in zip(ref["resolution"], cross, strict=True)]
    outcomes = {}
    for engine, scope in (("oncvpsp", work / "axis-recovery/F"), ("ld1", root / "ld1")):
        observation = qe_series(lock, scope, "HF", CELL_LEVELS)
        edges = final_edges(observation["series"], "cell")
        if not edges:
            outcomes[engine] = {"failure": observation["failures"]}
            continue
        errors = changes(observation["series"]["audit17"], ref["value"])
        resolution = [sum(v[i] for v in edges.values()) + empirical_reference[i] for i in (0, 1)]
        all_contrasts = {name: [changes(sample, reference) for reference in (ref["value"], alternate)]
                         for name, sample in observation["series"].items()}
        smallest_force_error = min(error[1] for contrasts in all_contrasts.values() for error in contrasts)
        outcomes[engine] = {"errors": errors, "empirical_resolution": resolution, "edges": edges,
                            "errors_by_level_and_basis": all_contrasts,
                            "minimum_measured_force_error_Ry_bohr": smallest_force_error,
                            "all_measured_force_errors_exceed_limit": smallest_force_error > lock["limits"]["force_Ry_bohr"]}
    comparison = {}
    if all("errors" in row for row in outcomes.values()):
        stock, receiver = outcomes["oncvpsp"], outcomes["ld1"]
        comparison = {
            "energy_gain_meV_atom": stock["errors"][0] - receiver["errors"][0],
            "energy_empirical_resolution_meV_atom": stock["empirical_resolution"][0] + receiver["empirical_resolution"][0],
            "force_gain_Ry_bohr": stock["errors"][1] - receiver["errors"][1],
            "force_empirical_resolution_Ry_bohr": stock["empirical_resolution"][1] + receiver["empirical_resolution"][1],
        }
    return {"scope": plan["scope"], "reference_empirical_resolution": empirical_reference,
            "outcomes": outcomes, "comparison": comparison}


def run(work, cpu):
    os.sched_setaffinity(0, {cpu})
    root = work / "stock-pair-hf"
    root.mkdir()
    screen_path = work / "screen-lock.json"
    lock = read(screen_path)
    lock["levels"].update(CELL_LEVELS)
    receipts = read(work / "stock-native/F.json")
    upf = work / "stock-native" / receipts["ld1"]["path"]
    if digest(upf) != receipts["ld1"]["sha256"] or any(r["valence"] != 7 for r in receipts.values()):
        raise ValueError("HF stock valence or native fingerprint mismatch")
    write(root / "pair-lock.json", {"screen_sha256": digest(screen_path),
          "scope": "Exploratory paired HF stock confirmation with matched valence and QE settings.",
          "input_hashes": {engine: r["sha256"] for engine, r in receipts.items()},
          "levels": CELL_LEVELS, "cpu": cpu})
    run_proto(root / "ld1", lock, "HF", CELL_LEVELS, physical_pseudos(work, "F", upf),
              lock["launcher"]["path"])
    write(root / "replayed.json", replay(work))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("work", type=Path)
    parser.add_argument("--cpu", type=int)
    args = parser.parse_args()
    work = args.work.resolve(strict=True)
    if args.cpu is None:
        print(json.dumps(replay(work), indent=2, sort_keys=True))
    else:
        run(work, args.cpu)


if __name__ == "__main__":
    main()
