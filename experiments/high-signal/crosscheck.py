"""Cross-check the HF analytic reference with a second basis family."""

import argparse
from concurrent.futures import ThreadPoolExecutor
import json
import os
from pathlib import Path
import subprocess

from qualification import ae_series
from screen import THREADS, changes, observable
from study import digest, read, write

LEVEL = [["aug-cc-pv5z", 5]]


def replay(work):
    root = work / "reference-crosscheck"
    parent = work / "screen-lock.json"
    lock = read(parent)
    plan = read(root / "crosscheck-lock.json")
    if plan["screen_sha256"] != digest(parent):
        raise ValueError("cross-check does not match the source geometry lock")
    values = []
    for i, geom in enumerate(lock["geometries_angstrom"]["HF"]):
        folder = root / str(i)
        config = read(folder / "reference-input.json")
        if config != {"geometry": geom, "levels": LEVEL}:
            raise ValueError("the all-electron cross-check input changed")
        record = read(folder / "ae-values.json")
        if not record["complete"] or len(record["levels"]) != 1:
            raise ValueError("the all-electron cross-check is incomplete")
        values.append(record["levels"][0])
    source = ae_series(lock, work / "axis-recovery" / "all-electron", "HF")
    return {"comparison": changes(source["value"], observable(values)),
            "original_reference_path_resolution": source["resolution"],
            "original_fine_grid_movement": source["edge_drifts"][-1],
            "scope": "Supplementary all-electron basis sensitivity after the compact stop."}


def run(work, cpus):
    lock_path = work / "screen-lock.json"
    lock = read(lock_path)
    root = work / "reference-crosscheck"
    root.mkdir()
    python = lock["pyscf_python"]["path"]
    write(root / "crosscheck-lock.json", {"screen_sha256": digest(lock_path), "levels": LEVEL,
          "pyscf_python": lock["pyscf_python"], "cpu_ids": cpus})
    def point(i):
        os.sched_setaffinity(0, {cpus[i]})
        folder = root / str(i)
        config = folder / "reference-input.json"
        write(config, {"geometry": lock["geometries_angstrom"]["HF"][i], "levels": LEVEL})
        with (folder / "driver.log").open("w") as log:
            outcome = subprocess.run([python, str(Path(__file__).with_name("reference.py")),
                                      "point", str(config), str(folder)], env=dict(os.environ, **THREADS),
                                     timeout=1500, stdout=log, stderr=log)
        write(folder / "exit.json", {"status": outcome.returncode})
    with ThreadPoolExecutor(2) as pool:
        list(pool.map(point, range(2)))
    write(root / "replayed.json", replay(work))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("work", type=Path)
    parser.add_argument("--cores", type=int, nargs=2)
    args = parser.parse_args()
    work = args.work.resolve(strict=True)
    if args.cores:
        run(work, args.cores)
    else:
        print(json.dumps(replay(work), indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
