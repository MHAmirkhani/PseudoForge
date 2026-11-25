"""Check grid registration at fixed cutoff and cell for the P2 outlier."""

import argparse
import json
import os
from pathlib import Path

from campaign import physical_pseudos
from qualification import qe_series
from screen import changes, run_proto
from study import digest, read, write

SHIFT_ANGSTROM = (.137, -.169, .113)


def shifted(lock):
    values = lock["geometries_angstrom"]["P2"]
    geometries = [[[element, [a+b for a, b in zip(position, SHIFT_ANGSTROM, strict=True)]]
                   for element, position in geom] for geom in values]
    return {**lock, "geometries_angstrom": {"P2": geometries}}


def replay(work):
    root = work / "translation-control"
    plan = read(root / "translation-lock.json")
    if plan["screen_sha256"] != digest(work / "screen-lock.json") or plan["shift_angstrom"] != list(SHIFT_ANGSTROM):
        raise ValueError("translation control differs from the archived screen")
    lock = read(work / "screen-lock.json")
    source = qe_series(lock, work / "stock" / "P" / "oncvpsp", "P2", plan["levels"])
    control = qe_series(shifted(lock), root, "P2", plan["levels"])
    shifts = {name: changes(source["series"][name], control["series"][name])
              for name in plan["levels"] if source["series"].get(name) and control["series"].get(name)}
    return {"translation_effects": shifts, "original": source, "shifted": control}


def run(work, cpu):
    os.sched_setaffinity(0, {cpu})
    root = work / "translation-control"
    root.mkdir()
    lock = read(work / "screen-lock.json")
    receipt = read(work / "stock-native" / "P.json")["oncvpsp"]
    upf = work / "stock-native" / receipt["path"]
    if digest(upf) != receipt["sha256"]:
        raise ValueError("translation control UPF differs from the stock receipt")
    plan = {"screen_sha256": digest(work / "screen-lock.json"),
            "shift_angstrom": list(SHIFT_ANGSTROM), "levels": ["cutoff", "box"],
            "digest_sha256": receipt["sha256"], "cpu": cpu,
            "scope": "Post-screen diagnostic selected for the largest observed cell excursion."}
    write(root / "translation-lock.json", plan)
    run_proto(root, shifted(lock), "P2", plan["levels"], physical_pseudos(work, "P", upf),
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
