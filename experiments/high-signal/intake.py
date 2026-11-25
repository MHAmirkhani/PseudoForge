"""Screen each block with one CPU, preserving failures and stopping on a witnessed rejection."""

import argparse
from concurrent.futures import ThreadPoolExecutor
import os
from pathlib import Path
import subprocess

from qualification import ae_series, qe_series, reference_rejection, stock_gate, stock_numerical_rejection
from screen import ARMS, PARTNERS, THREADS, generate, run_proto
from study import freeze, read, write


def all_electron(work, lock, name):
    python = lock["pyscf_python"]["path"]
    root = work / "all-electron"
    for index, geometry in enumerate(lock["geometries_angstrom"][name]):
        folder = root / name / str(index)
        folder.mkdir(parents=True)
        config = folder / "reference-input.json"
        write(config, {"geometry": geometry, "levels": lock["reference_levels"]})
        command = [python, str(Path(__file__).with_name("reference.py")), "point", str(config), str(folder)]
        status = None
        with (folder / "driver.log").open("w") as log:
            try:
                status = subprocess.run(command, stdout=log, stderr=log, env=dict(os.environ, **THREADS),
                                        timeout=1500).returncode
            except subprocess.TimeoutExpired:
                log.write("\nNative all-electron point timed out.\n")
        write(folder / "exit.json", {"status": status})
    return ae_series(lock, root, name)


def screen_block(work, lock, fixed, element):
    valence, _, *names = lock["blocks"][element]
    native = work / "stock-native"
    options = {engine: generate(lock, native / f"{element}-{engine}", element, engine, profile, {})
               for engine, profile in ARMS.items()}
    write(native / f"{element}.json", options)
    if any("failure" in row or row["valence"] != valence for row in options.values()):
        return "native/matched-valence exclusion"
    for index, name in enumerate(names):
        # The next independent reference is expensive. Spend it only after
        # both native stock arms survive their numerical gate.
        for engine, receipt in options.items():
            root = work / "stock" / element / engine
            potentials = {**fixed, element: native / receipt["path"]}
            for level in ("box", "audit", "cutoff", *(("work",) if index == 0 else ())):
                run_proto(root, lock, name, [level], potentials, lock["launcher"]["path"])
                result = qe_series(lock, root, name, lock["levels"])
                if stock_numerical_rejection(result, lock["limits"]):
                    return f"{name}/{engine}: stock numerical exclusion at {level}"
        if reference_rejection(all_electron(work, lock, name), lock["limits"]):
            return f"{name}: all-electron exclusion"
        print(f"{element}/{name}: both stock arms and all-electron resolution pass", flush=True)
    return "stock screen passed"


def run(work, lock, cores):
    native = work / "stock-native"
    fixed = {}
    for symbol, (engine, profile) in PARTNERS.items():
        result = generate(lock, native / (symbol + "-fixed"), symbol, engine, profile, {})
        write(native / f"{symbol}-fixed.json", result)
        if "failure" in result:
            raise ValueError(f"indispensable fixed {symbol} generation failed")
        fixed[symbol] = native / result["path"]
    blocks = list(lock["blocks"])
    def batch(index):
        os.sched_setaffinity(0, {cores[index]})
        for element in blocks[index::len(cores)]:
            reason = screen_block(work, lock, fixed, element)
            write(work / "intake-status" / f"{element}.json", {"terminal": reason})
            print(element, reason, flush=True)
    with ThreadPoolExecutor(len(cores)) as executor:
        list(executor.map(batch, range(len(cores))))
    admitted = stock_gate(work)
    write(work / "stock-qualification.json", admitted)
    write(work / "screen-completed.json", {"eligible": admitted["eligible"], "affinity": cores})


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("work", type=Path)
    parser.add_argument("--launcher", required=True, type=Path)
    parser.add_argument("--qe", required=True, type=Path)
    parser.add_argument("--ld1", required=True, type=Path)
    parser.add_argument("--oncv", required=True, type=Path)
    parser.add_argument("--ae-python", required=True, type=Path)
    parser.add_argument("--cores", nargs="+", required=True, type=int)
    args = parser.parse_args()
    work = args.work.resolve(strict=True)
    if len(set(args.cores)) != len(args.cores) or not set(args.cores) <= os.sched_getaffinity(0):
        parser.error("supply distinct cores from the process affinity mask")
    checksum = freeze(work, args.qe, args.launcher, args.ld1, args.oncv, args.ae_python)
    print(f"Compact screen lock {checksum}", flush=True)
    run(work, read(work / "screen-lock.json"), args.cores)


if __name__ == "__main__":
    main()
