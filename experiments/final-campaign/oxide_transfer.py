"""Check the frozen OPIUM oxygen candidate on two additional rocksalt oxides."""
from __future__ import annotations

import argparse
from concurrent.futures import ThreadPoolExecutor
import json
import os
from pathlib import Path
import queue
import shutil
import subprocess
import sys

from reference import acwf_c94, parse_elk_point, run_elk_single
from study import (
    ACWF_OXIDES_AE, BOHR_PER_ANG, CACHE_ROOT, ELK_BIN, PHYSICAL_CORES,
    PW_BIN, ROOT, RY_TO_MEV, canonical_json, prototype_record, render_qe_template, sha256_file,
)

sys.path.insert(0, str(ROOT / "tools"))
from pf_design import parse_qe  # noqa: E402

QE_LEVELS = {"base": (90, 6), "cutoff": (110, 6), "dense": (110, 8)}
ELK_LEVELS = {"base": (8., 6, 1.), "basis": (9., 6, 1.), "dense": (9., 8, 1.), "sphere": (8., 6, .96)}
ENERGY_GATE = .3
FORCE_GATE = .0004


def freeze(work, campaign):
    parent = campaign / "campaign-lock.json"
    ox = "oxide-opium-O"
    locations = {
        "stock": campaign / "intake" / ox / "design_base_fine" / "ox-stock",
        "tuned": campaign / "runs" / ox / "uniform" / "seed_73" / "design_out" / "ox-011",
    }
    inputs = {}
    for name, path in locations.items():
        source, = (path / "pseudos").glob("O.*.UPF")
        target = work / f"O.{name}.UPF"
        shutil.copyfile(source, target)
        inputs[name] = sha256_file(target)
    fits = json.loads(ACWF_OXIDES_AE.read_text())["BM_fit_data"]
    cases = {}
    for symbol in ("Mg", "Ca"):
        key = f"{symbol}-XO"
        alat = fits[key]["min_volume"] ** (1 / 3) * (4 ** (1 / 3)) * BOHR_PER_ANG
        cases[symbol] = prototype_record(
            f"{symbol.lower()}o_rs", "test", symbol, "O", 2, alat,
            [(0., 0., 0.)], [(.5, .5, .5)], [(.52, .52, .48)],
            1.85 if symbol == "Mg" else 2.1, 1.55, False, [6] * 3, [8] * 3, key,
        )
        cases[symbol]["acwf"] = acwf_c94(key)
    frozen = work / "frozen-code"
    frozen.mkdir()
    for name in ("oxide_transfer.py", "reference.py", "study.py"):
        shutil.copyfile(Path(__file__).with_name(name), frozen / name)
    lock = {
        "scope": "Additional alkaline-earth rocksalt oxides. Frozen OPIUM coefficients; no refit or selection.",
        "parent_sha256": sha256_file(parent),
        "oxygen_upfs_sha256": inputs, "qe_launcher_sha256": sha256_file(PW_BIN),
        "elk_sha256": sha256_file(ELK_BIN),
        "source_sha256": {path.name: sha256_file(path) for path in sorted(frozen.iterdir())},
        "cases": cases, "qe_levels": QE_LEVELS, "elk_levels": ELK_LEVELS,
        "energy_resolution_gate_meV_atom": ENERGY_GATE, "force_resolution_gate_Ry_bohr": FORCE_GATE,
        "partner": "PseudoDojo PBE scalar NC ONCVPSP; fixed across both arms",
    }
    (work / "lock.json").write_text(canonical_json(lock))
    return lock


def qe_point(work, proto, arm, kind, cutoff, mesh, cpu, env):
    work.mkdir(parents=True)
    template = render_qe_template(proto, "O", kind, [mesh] * 3)
    fields = {
        "PSEUDO_DIR": str(work.parents[3]), "OUTDIR": "./scratch", "PREFIX": "oxide",
        "UPF": f"O.{arm}.UPF", "ECUTWFC": str(cutoff), "ECUTRHO": str(4 * cutoff),
    }
    for key, value in fields.items():
        template = template.replace("{{" + key + "}}", value)
    (work / "input.in").write_text(template)
    with (work / "output.out").open("w") as out:
        subprocess.run(["taskset", "-c", str(cpu), str(PW_BIN), "-in", "input.in"], cwd=work,
                       stdout=out, stderr=subprocess.STDOUT, check=True, timeout=900, env=env)
    measurement = parse_qe((work / "output.out").read_text(), 2)
    if (work / "scratch").is_dir():
        shutil.rmtree(work / "scratch")
    return measurement


def observables(points):
    eq = points["eq"]["energy_Ry"]
    return {**{key: (point["energy_Ry"] - eq) * RY_TO_MEV / 2
               for key, point in points.items() if key != "eq"},
            "force": points["dp"]["forces_Ry_bohr"]}


def max_component_difference(left, right):
    return max(abs(x - y) for a, b in zip(left, right, strict=True) for x, y in zip(a, b, strict=True))


def assess(qe, elk, acwf):
    ref = elk["dense"]
    ref_delta = max(abs(ref["dp"] - entry["dp"]) for entry in elk.values())
    ref_force = max(max_component_difference(ref["force"], entry["force"]) for entry in elk.values())
    ae = {"c94": acwf["c94_meV_atom"], "dp": ref["dp"]}
    errors, drift = {}, {}
    for arm, stages in qe.items():
        candidate = stages["dense"]
        errors[arm] = {k: abs(candidate[k] - value) for k, value in ae.items()}
        errors[arm]["force"] = max_component_difference(candidate["force"], ref["force"])
        drift[arm] = {k: max(abs(candidate[k] - level[k]) for level in stages.values()) for k in ae}
        drift[arm]["force"] = max(max_component_difference(candidate["force"], level["force"]) for level in stages.values())
    reference = {"c94": acwf["ae_spread_meV_atom"], "dp": ref_delta, "force": ref_force}
    gain = {key: errors["stock"][key] - errors["tuned"][key] for key in reference}
    budget = {key: drift["stock"][key] + drift["tuned"][key] + 2 * ref for key, ref in reference.items()}
    gates = {"c94": ENERGY_GATE, "dp": ENERGY_GATE, "force": FORCE_GATE}
    admission = {key: all(item[key] < limit for item in (reference, *drift.values()))
                 for key, limit in gates.items()}
    return {"errors": errors, "paired_gain": gain, "paired_allowance": budget,
            "qe_drift": drift, "reference_drift": reference, "admitted": admission,
            "resolved_improvement": {key: admission[key] and gain[key] > budget[key] for key in gain}}


def run(work, lock):
    env = dict(os.environ, OMP_NUM_THREADS="1", MKL_NUM_THREADS="1", OPENBLAS_NUM_THREADS="1")
    env.setdefault("OMPI_MCA_btl", "^uct")
    for symbol in lock["cases"]:
        output = work / f"{symbol}-partner"
        with (work / f"{symbol}-generation.log").open("w") as out:
            subprocess.run([str(ROOT / "pseudoforge"), "generate", "-e", symbol,
                            "-p", "pseudodojo", "--engine", "oncvpsp", "-t", "nc", "-x", "pbe", "-r", "scalar",
                            "--no-autofix", "--no-test", "-o", str(output), "-q"], cwd=ROOT, env=env,
                           stdout=out, stderr=subprocess.STDOUT, check=True, timeout=90)
        partner, = (output / "pseudos").glob("*.UPF")
        shutil.copyfile(partner, work / f"{symbol}.fixed.UPF")
    (work / "partners.json").write_text(canonical_json({
        sym: sha256_file(work / f"{sym}.fixed.UPF") for sym in lock["cases"]
    }))
    cpus = queue.Queue()
    for cpu in PHYSICAL_CORES:
        if cpu in os.sched_getaffinity(0):
            cpus.put(cpu)
    if cpus.empty():
        raise RuntimeError("No pilot CPU is available from the campaign affinity list")

    def lane(symbol, side, level, settings):
        cpu = cpus.get()
        proto = lock["cases"][symbol]
        directory = work / symbol / side / level
        try:
            if side == "elk":
                basis, mesh, sphere = settings
                points = {kind: run_elk_single(cpu, proto, kind, basis, [mesh] * 3, sphere, timeout=900,
                                              raw_dir=directory / kind) for kind in ("eq", "dp")}
            else:
                cutoff, mesh = settings
                points = {kind: qe_point(directory / kind, proto, side, kind, cutoff, mesh, cpu, env)
                          for kind in ("eq", "dp", "c94")}
            values = observables(points)
            (directory / "observables.json").write_text(canonical_json(values))
            print(f"{symbol} {side} {level} completed", flush=True)
            return values
        finally:
            cpus.put(cpu)

    with ThreadPoolExecutor(max_workers=cpus.qsize()) as pool:
        tasks = {}
        for symbol in lock["cases"]:
            for side, levels in (("elk", ELK_LEVELS), ("stock", QE_LEVELS), ("tuned", QE_LEVELS)):
                tasks[symbol, side] = {name: pool.submit(lane, symbol, side, name, cfg) for name, cfg in levels.items()}
        results = {}
        for symbol, proto in lock["cases"].items():
            values = {side: {level: job.result() for level, job in tasks[symbol, side].items()}
                      for side in ("elk", "stock", "tuned")}
            results[symbol] = assess({arm: values[arm] for arm in ("stock", "tuned")}, values["elk"], proto["acwf"])
    (work / "results.json").write_text(canonical_json(results))


def replay(work):
    lock = json.loads((work / "lock.json").read_text())
    partners = json.loads((work / "partners.json").read_text())
    for arm, digest in lock["oxygen_upfs_sha256"].items():
        if sha256_file(work / f"O.{arm}.UPF") != digest:
            raise ValueError(f"Oxygen potential changed: {arm}")
    for symbol, digest in partners.items():
        if sha256_file(work / f"{symbol}.fixed.UPF") != digest:
            raise ValueError(f"Fixed partner changed: {symbol}")
    for name, digest in lock["source_sha256"].items():
        if sha256_file(work / "frozen-code" / name) != digest:
            raise ValueError(f"Frozen source changed: {name}")
    results = {}
    for symbol, proto in lock["cases"].items():
        qe = {}
        for arm in lock["oxygen_upfs_sha256"]:
            qe[arm] = {}
            for level in lock["qe_levels"]:
                folder = work / symbol / arm / level
                qe[arm][level] = observables({
                    kind: parse_qe((folder / kind / "output.out").read_text(), 2)
                    for kind in ("eq", "dp", "c94")
                })
        elk = {}
        for level in lock["elk_levels"]:
            folder = work / symbol / "elk" / level
            elk[level] = observables({
                kind: parse_elk_point(folder / kind, 2, kind == "dp") for kind in ("eq", "dp")
            })
        results[symbol] = assess(qe, elk, proto["acwf"])
    return results


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("work", type=Path)
    parser.add_argument("--campaign", type=Path, default=CACHE_ROOT)
    parser.add_argument("--replay", action="store_true")
    args = parser.parse_args()
    work = args.work.resolve()
    if args.replay:
        print(canonical_json(replay(work)), end="")
    else:
        work.mkdir(parents=True)
        run(work, freeze(work, args.campaign.resolve()))


if __name__ == "__main__":
    main()
