"""Follow a witnessed stock rejection along its dominant numerical axis."""

import argparse
from concurrent.futures import ThreadPoolExecutor
import json
import os
from pathlib import Path

from campaign import physical_pseudos
from intake import all_electron
from qualification import ae_series, qe_series, reference_rejection
from screen import changes, run_proto
from study import digest, read, write

CELL_LEVELS = {"cell15": (70, 280, 15), "cell17": (70, 280, 17), "audit17": (90, 360, 17)}
CUTOFF_LEVELS = {"cut115": (115, 460, 13), "cut140": (140, 560, 13), "box15": (140, 560, 15)}
EDGES = {"cell": (("final_cell", "cell15", "cell17"), ("final_cutoff", "cell17", "audit17")),
         "cutoff": (("final_cutoff", "cut115", "cut140"), ("final_cell", "cut140", "box15"))}


def initial_edges(series):
    edges = {}
    if series.get("cutoff") and series.get("box"):
        edges["initial_cell"] = changes(series["cutoff"], series["box"])
    if series.get("box") and series.get("audit"):
        edges["initial_cutoff"] = changes(series["box"], series["audit"])
    return edges


def final_edges(series, axis):
    if not all(a in series and b in series and series[a] and series[b] for _, a, b in EDGES[axis]):
        return {}
    return {name: changes(series[a], series[b]) for name, a, b in EDGES[axis]}


def drift_ratio(edge, limits):
    return max(edge[0] / limits["drift_meV_atom"], edge[1] / limits["force_drift_Ry_bohr"])



def replay(work, archive_name="axis-recovery"):
    archived = work / archive_name
    plan = read(archived / "recovery-lock.json")
    if digest(work / "screen-lock.json") != plan["original_screen_sha256"]:
        raise ValueError("directional protocol differs from original screen")
    lock = read(work / "screen-lock.json")
    limits = lock["limits"]
    lock["levels"].update(plan["levels"])
    outcomes = {}
    axis = plan.get("axis", "cell")
    for element, name, _ in plan["blocks"]:
        first = qe_series(lock, work / "stock" / element / "oncvpsp", name, ("cutoff", "box", "audit"))
        diagnostics = initial_edges(first["series"])
        extended = qe_series(lock, archived / element, name, plan["levels"])
        final = extended["series"]
        row = {"prototype": name, "observed": diagnostics, "extended": extended, "passes_numeric": False}
        edges = final_edges(final, axis)
        if edges:
            diagnostics.update(edges)
            passes = all(drift_ratio(edge, limits) < 1 for edge in edges.values())
            row["passes_numeric"] = passes
            root = archived / "all-electron" / name
            if passes and (root / "1" / "exit.json").is_file():
                reference = ae_series(lock, archived / "all-electron", name)
                row["all_electron"] = reference
                if not reference_rejection(reference, limits):
                    row["final_ae_errors"] = changes(final["audit17" if axis == "cell" else "box15"], reference["value"])
        outcomes[element] = row
    return outcomes


def run(work, blocks, cores, axis, archive_name):
    lock = read(work / "screen-lock.json")
    rows = []
    for element in blocks:
        name = lock["blocks"][element][2]
        stock = qe_series(lock, work / "stock" / element / "oncvpsp", name, ("cutoff", "box", "audit"))
        edges = initial_edges(stock["series"])
        limits = lock["limits"]
        if not edges:
            raise ValueError(f"{element}: no measured stock comparison")
        dominant = max(edges, key=lambda name: drift_ratio(edges[name], limits))
        if dominant != "initial_" + axis or drift_ratio(edges[dominant], limits) < 1:
            continue
        path = work / "stock-native" / f"{element}.json"
        rows.append((element, name, read(path)["oncvpsp"]["path"]))
    archive = work / archive_name
    archive.mkdir()
    levels = CELL_LEVELS if axis == "cell" else CUTOFF_LEVELS
    write(archive / "recovery-lock.json", {"original_screen_sha256": digest(work / "screen-lock.json"),
          "scope": "Exploratory numerical-only stock recovery after witnessing compact-screen failures.",
          "trigger": "Follow the largest normalized drift among measured edges when it breaches the gate.",
          "axis": axis, "levels": levels, "blocks": rows})
    lock["levels"].update(levels)
    def lane(index):
        os.sched_setaffinity(0, {cores[index]})
        for element, name, upf in rows[index::len(cores)]:
            potential = work / "stock-native" / upf
            run_proto(archive / element, lock, name, levels, physical_pseudos(work, element, potential),
                      lock["launcher"]["path"])
            observed = qe_series(lock, archive / element, name, levels)["series"]
            edges = final_edges(observed, axis)
            if edges and all(drift_ratio(edge, lock["limits"]) < 1 for edge in edges.values()):
                all_electron(archive, lock, name)
            print(f"{element}/{name}: directional check complete", flush=True)
    with ThreadPoolExecutor(len(cores)) as pool:
        list(pool.map(lane, range(len(cores))))
    write(archive / "replayed.json", replay(work, archive_name))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("work", type=Path)
    parser.add_argument("--blocks", nargs="+")
    parser.add_argument("--cores", type=int, nargs="+")
    parser.add_argument("--archive", default="axis-recovery")
    parser.add_argument("--axis", choices=tuple(EDGES), default="cell")
    args = parser.parse_args()
    if args.blocks and args.cores:
        run(args.work.resolve(strict=True), args.blocks, args.cores, args.axis, args.archive)
    else:
        print(json.dumps(replay(args.work.resolve(strict=True), args.archive), sort_keys=True, indent=2))


if __name__ == "__main__":
    main()
