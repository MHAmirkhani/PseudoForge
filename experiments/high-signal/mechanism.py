"""Calibrate the donor rule on one resolved stock geometry after the main stop."""

import argparse
import json
import os
from pathlib import Path
import time

from campaign import candidate, donor_prediction, physical_pseudos, radius, stock_deck
from directional import CELL_LEVELS, drift_ratio, final_edges, replay as recovered
from qualification import ae_series, qe_series, reference_rejection
from screen import changes, generate, run_proto
from study import digest, read, write


def native_trial(work, lock, root, trial, levels):
    result = generate(lock, root / "native", "Cl", "ld1", trial["profile"], trial["options"])
    if "failure" not in result:
        psp = root / result["path"]
        deck, = (root / "native" / "inputs").glob("*.in")
        if result["valence"] != 7 or abs(radius(deck.read_text(), "ld1", "p", 7) - trial["radius_bohr"]) > 2e-6:
            result["failure"] = "UPF valence or rendered native radius differs from the lock"
        else:
            run_proto(root, lock, "HCl", levels, physical_pseudos(work, "Cl", psp), lock["launcher"]["path"])
    write(root / "native-receipt.json", result)


def measure(lock, root, name, levels):
    receipt = read(root / name / "native-receipt.json")
    if "failure" not in receipt and digest(root / name / receipt["path"]) != receipt["sha256"]:
        raise ValueError("mechanism UPF differs from its receipt")
    return {"seconds": receipt["seconds"], "levels": None if "failure" in receipt else
            qe_series(lock, root / name, "HCl", levels)}


def evaluate(work, *, execute=False):
    root = work / "donor-mechanism"
    plan = read(root / "mechanism-lock.json")
    if digest(work / "screen-lock.json") != plan["screen_sha256"]:
        raise ValueError("mechanism lock differs from original screen")
    lock = read(work / "screen-lock.json")
    lock["levels"].update(CELL_LEVELS)
    ref = ae_series(lock, work / "axis-recovery" / "all-electron", "HCl")
    if not recovered(work)["Cl"]["passes_numeric"] or reference_rejection(ref, lock["limits"]):
        return {"outcome": "donor calibration stopped at its independent reference gate"}
    limits = lock["limits"]
    data = qe_series(lock, root / "ld1-stock", "HCl", CELL_LEVELS)
    edges = final_edges(data["series"], "cell")
    if not edges or any(drift_ratio(edge, limits) >= 1 for edge in edges.values()):
        return {"outcome": "donor calibration stopped at the ld1 numerical gate", "edges": edges, "stock": data}
    resolution = [sum(edge[i] for edge in edges.values()) + ref["resolution"][i] for i in (0, 1)]
    point = data["series"]["audit17"]
    errors = changes(point, ref["value"])
    bound = errors[0] + resolution[0]
    info = {"stock_errors": errors, "stock_resolution": resolution, "maximum_observed_energy_gain": bound}
    if bound < limits["useful_gain_meV_atom"]:
        return {**info, "outcome": "receiver stock error leaves less than the practical gain floor"}
    for name, trial in plan["trials"].items():
        if name != "ld1-donor" and execute:
            native_trial(work, lock, root / name, trial, ["audit17"])
    trials = {name: measure(lock, root, name, ["audit17"]) for name in ("ld1-m8", "ld1-p8")}
    for row in trials.values():
        if row["levels"]:
            row["levels"]["series"]["audit"] = row["levels"]["series"]["audit17"]
    trials["ld1-stock"] = {"levels": {"series": {"audit": point}}}
    predicted = donor_prediction(trials, {"receiver": {"drift": {"sum": [resolution[0]-ref["resolution"][0]]}},
                                           "reference": ref},
                                 {"radii": plan["radii"], "donor": plan["trials"]["ld1-donor"]}, limits)
    if not predicted["admitted"]:
        return {**info, "outcome": "training sensitivity did not justify a donor trial", "prediction": predicted}
    if execute:
        native_trial(work, lock, root / "ld1-donor", plan["trials"]["ld1-donor"], CELL_LEVELS)
    donor = measure(lock, root, "ld1-donor", CELL_LEVELS)["levels"]
    info["prediction"] = predicted
    if not donor:
        return {**info, "outcome": "native donor generation not feasible"}
    drift = final_edges(donor["series"], "cell")
    if not drift or any(drift_ratio(edge, limits) >= 1 for edge in drift.values()):
        return {**info, "outcome": "donor failed the local numerical gate", "drift": drift}
    other = changes(donor["series"]["audit17"], ref["value"])
    other_resolution = [sum(edge[i] for edge in drift.values()) + ref["resolution"][i] for i in (0, 1)]
    gain = errors[0] - other[0]
    qualified = (gain >= limits["useful_gain_meV_atom"] and gain > 3 * (resolution[0] + other_resolution[0])
                 and other[1] <= limits["force_Ry_bohr"] and other[1] - errors[1] <= resolution[1] + other_resolution[1])
    return {**info, "outcome": "resolved training-only donor gain" if qualified else "local gain gate not met",
            "observed_energy_gain_meV_atom": gain, "donor_errors": other, "donor_resolution": other_resolution}


def run(work, cpu):
    os.sched_setaffinity(0, {cpu})
    root = work / "donor-mechanism"
    root.mkdir()
    lock = read(work / "screen-lock.json")
    lock["levels"].update(CELL_LEVELS)
    base = {engine: radius(stock_deck(work, "Cl", engine).read_text(), engine, "p", 7)
            for engine in ("ld1", "oncvpsp")}
    receiver = base["ld1"]
    shift = max(-.15 * receiver, min(.15 * receiver, .5 * (base["oncvpsp"] - receiver)))
    values = {"ld1-m8": .92 * receiver, "ld1-p8": 1.08 * receiver, "ld1-donor": receiver + shift}
    write(root / "mechanism-lock.json", {"screen_sha256": digest(work / "screen-lock.json"),
          "scope": "Exploratory HCl training calibration. No holdout or policy comparison.",
          "selection": "Largest mapped displacement among the first two cell-recovery blocks.",
          "radii": base, "levels": CELL_LEVELS, "cpu": cpu, "trials": {
              key: candidate(key, "ld1", "p", round(value, 7)) for key, value in values.items()}})
    initial = read(work / "stock-native" / "Cl.json")["ld1"]
    upf = work / "stock-native" / initial["path"]
    if digest(upf) != initial["sha256"]:
        raise ValueError("ld1 stock UPF differs from the original receipt")
    run_proto(root / "ld1-stock", lock, "HCl", CELL_LEVELS, physical_pseudos(work, "Cl", upf),
              lock["launcher"]["path"])
    ready = work / "axis-recovery" / "replayed.json"
    for _ in range(450):
        if ready.is_file():
            break
        time.sleep(2)
    else:
        raise TimeoutError("the independent reference did not finish within 900 seconds")
    write(root / "replayed.json", evaluate(work, execute=True))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("work", type=Path)
    parser.add_argument("--cpu", type=int)
    args = parser.parse_args()
    work = args.work.resolve(strict=True)
    if args.cpu is None:
        print(json.dumps(evaluate(work), sort_keys=True, indent=2))
    else:
        run(work, args.cpu)


if __name__ == "__main__":
    main()
