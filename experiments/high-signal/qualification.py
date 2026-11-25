"""Replay the stock admission gate from native outputs and all-electron observations."""

import argparse
import math
from pathlib import Path

from screen import ARMS, changes, make_input, observable
from study import design, digest, read, write


def qe_point(lock, folder, geometry, level):
    receipt = read(folder / "result.json")
    if (folder / "input.in").read_text() != make_input(geometry, lock["levels"][level]):
        raise ValueError(f"{folder}: rendered QE deck differs from the lock")
    for symbol, sha in receipt["upf_sha256"].items():
        if digest(folder / "pseudos" / f"{symbol}.UPF") != sha:
            raise ValueError(f"{folder}: potential hash mismatch for {symbol}")
    if "failure" in receipt:
        return receipt
    result = design.parse_qe((folder / "qe.out").read_text(errors="replace"), len(geometry))
    if any(result[key] != receipt[key] for key in result):
        raise ValueError(f"{folder}: raw QE data do not match the receipt")
    return {**result, "seconds": receipt["seconds"]}


def qe_series(lock, root, prototype, levels):
    series, times, failures = {}, {}, {}
    for level in levels:
        if not all((root / prototype / level / str(i) / "result.json").is_file() for i in (0, 1)):
            continue
        rows = [qe_point(lock, root / prototype / level / str(i), geometry, level)
                for i, geometry in enumerate(lock["geometries_angstrom"][prototype])]
        times[level] = sum(row["seconds"] for row in rows)
        series[level] = observable(rows)
        if series[level] is None:
            failures[level] = [row["failure"] for row in rows if "failure" in row]
    return {"series": series, "seconds": times, "failures": failures}


def ae_series(lock, root, prototype):
    records = []
    for i, geometry in enumerate(lock["geometries_angstrom"][prototype]):
        folder = root / prototype / str(i)
        path = folder / "ae-values.json"
        if not path.is_file() or not read(path).get("complete"):
            return {"failure": f"{prototype}/{i}: missing converged all-electron point"}
        recipe = read(folder / "reference-input.json")
        if recipe["geometry"] != geometry or recipe["levels"] != lock["reference_levels"]:
            raise ValueError(f"{folder}: all-electron deck differs from the lock")
        rows = read(path)["levels"]
        if [[row["basis"], row["grid"]] for row in rows] != lock["reference_levels"]:
            raise ValueError(f"{folder}: all-electron observations differ from locked levels")
        records.append(rows)
    series = [observable(rows) for rows in zip(*records, strict=True)]
    drifts = [changes(series[i - 1], series[i]) for i in range(1, len(series))]
    # Sum the observed absolute basis and quadrature excursions on the
    # path. These are empirical allowances over the measured settings.
    resolution = [sum(delta[i] for delta in drifts) for i in (0, 1)]
    if not all(math.isfinite(value) for value in resolution):
        raise ValueError(f"{prototype}: nonfinite all-electron excursion")
    return {"value": series[-1], "resolution": resolution, "edge_drifts": drifts,
            "seconds": sum(row["seconds"] for rows in records for row in rows)}


def numerical(measurement):
    levels = measurement["series"]
    if any(levels.get(name) is None for name in ("cutoff", "box", "audit")):
        return None
    forward = changes(levels["box"], levels["audit"])
    volume = changes(levels["cutoff"], levels["box"])
    return {"box": volume, "cutoff": forward,
            "sum": [volume[i] + forward[i] for i in (0, 1)]}


def stock_numerical_rejection(result, limits):
    if result["failures"]:
        return True
    levels = result["series"]
    for earlier, later in (("cutoff", "box"), ("box", "audit")):
        if levels.get(earlier) and levels.get(later):
            energy, force = changes(levels[earlier], levels[later])
            if energy >= limits["drift_meV_atom"] or force >= limits["force_drift_Ry_bohr"]:
                return True
    return False


def reference_rejection(reference, limits):
    return ("failure" in reference or reference["resolution"][0] > limits["ae_energy_meV_atom"]
            or reference["resolution"][1] > limits["ae_force_Ry_bohr"])


def stock_gate(work):
    lock = read(work / "screen-lock.json")
    limits = lock["limits"]
    items = {}
    for element, (valence, _, *names) in lock["blocks"].items():
        receipts = read(work / "stock-native" / f"{element}.json")
        failures = [f"{engine}: {row.get('failure') or ('valence ' + str(row['valence']))}"
                    for engine, row in receipts.items()
                    if "failure" in row or row["valence"] != valence]
        outcome = {"eligible": False, "reasons": failures, "stock": {}, "reference": {}}
        items[element] = outcome
        if failures:
            continue
        missing = []
        for index, name in enumerate(names):
            levels = ("work", "cutoff", "box", "audit") if index == 0 else ("cutoff", "box", "audit")
            reference_path = work / "all-electron" / name
            if all((reference_path / str(i) / "exit.json").is_file() for i in (0, 1)):
                reference = ae_series(lock, work / "all-electron", name)
                outcome["reference"][name] = reference
                if reference_rejection(reference, limits):
                    failures.append(f"{name}: all-electron resolution gate")
            else:
                missing.append(f"{name}/all-electron")
            for engine in ARMS:
                result = qe_series(lock, work / "stock" / element / engine, name, levels)
                drift = numerical(result)
                outcome["stock"].setdefault(engine, {})[name] = {**result, "drift": drift}
                if stock_numerical_rejection(result, limits):
                    failures.append(f"{name}/{engine}: stock numerical gate")
                if set(result["series"]) != set(levels):
                    missing.append(f"{name}/{engine}")
        if missing and not failures:
            raise ValueError(f"{element}: incomplete stock evidence without a witnessed exclusion")
        outcome["unmeasured_after_stop"] = missing
        outcome["eligible"] = not failures
    return {"screen_sha256": digest(work / "screen-lock.json"), "blocks": items,
            "eligible": [element for element, row in items.items() if row["eligible"]]}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("work", type=Path)
    args = parser.parse_args()
    result = stock_gate(args.work)
    write(args.work / "stock-qualification.json", result)
    for target, row in result["blocks"].items():
        print(target, row["eligible"], ", ".join(row["reasons"]))


if __name__ == "__main__":
    main()
