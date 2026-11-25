"""Trace every completed stock and diagnostic QE input to its native UPF."""

import argparse
import json
from pathlib import Path

from screen import PARTNERS
from study import digest, read


def inspect(work):
    directory = work / "stock-native"
    fixed = {symbol: read(directory / f"{symbol}-fixed.json") for symbol in PARTNERS}
    sources = {e: read(f) for f in directory.glob("*.json")
               if (e := f.stem) not in {symbol + "-fixed" for symbol in PARTNERS}}
    checked_sources = {}
    for row in [*fixed.values(), *(r for result in sources.values() for r in result.values())]:
        if "failure" not in row:
            path = directory / row["path"]
            if digest(path) != row["sha256"]:
                raise ValueError(f"{path}: archived native potential differs from original receipt")
            checked_sources[str(path.relative_to(work))] = row["sha256"]

    checks = []
    for archive in ("stock", "axis-recovery", "axis-cell-extension", "axis-cutoff-extension",
                    "translation-control", "donor-mechanism", "stock-pair-hf"):
        for path in sorted((work / archive).rglob("result.json")):
            relative = path.relative_to(work).parts
            if archive == "stock":
                target, engine = relative[1:3]
                source = sources[target][engine]["sha256"]
            elif archive.startswith("axis-"):
                target, engine = relative[1], "oncvpsp"
                source = sources[target][engine]["sha256"]
            elif archive == "translation-control":
                target, engine = "P", "oncvpsp"
                source = sources[target][engine]["sha256"]
            elif archive == "stock-pair-hf":
                target, engine = "F", "ld1"
                source = sources[target][engine]["sha256"]
            else:
                target, engine = "Cl", "ld1"
                ident = relative[1]
                source = (sources[target][engine]["sha256"] if ident == "ld1-stock"
                          else read(work / archive / ident / "native-receipt.json")["sha256"])
            expected = {**{symbol: r["sha256"] for symbol, r in fixed.items()}, target: source}
            receipt = read(path)
            if target not in receipt["upf_sha256"]:
                raise ValueError(f"{path}: target lacks a receipt")
            for element, value in receipt["upf_sha256"].items():
                native = path.parent / "pseudos" / f"{element}.UPF"
                if expected[element] != value or digest(native) != value:
                    raise ValueError(f"{native}: consumer potential differs from locked native source")
            checks.append({"case": str(path.parent.relative_to(work)), "target": target, "engine": engine,
                           "case_potentials": receipt["upf_sha256"], "solver_failed": "failure" in receipt})
    return {"native_potential_sha256": checked_sources, "consumer_cases": checks}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("work", type=Path)
    args = parser.parse_args()
    print(json.dumps(inspect(args.work.resolve(strict=True)), indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
