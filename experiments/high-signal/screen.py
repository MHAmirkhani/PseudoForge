"""Execute the native stock preflight and molecular convergence screen."""

import argparse
from concurrent.futures import ThreadPoolExecutor
import os
from pathlib import Path
import re
import subprocess
import time

from study import BLOCKS, LIMITS, MASS, ROOT, RY_EV, design, digest, freeze, read, write

ARMS = {"oncvpsp": "pseudodojo", "ld1": "psl-high"}
PARTNERS = {**dict.fromkeys(("H", "C", "O", "F", "Cl", "P"), ("oncvpsp", "pseudodojo")),
            "Si": ("oncvpsp", "sg15"), "Al": ("ld1", "psl-high")}
THREADS = {"OMP_NUM_THREADS": "1", "OPENBLAS_NUM_THREADS": "1", "MKL_NUM_THREADS": "1",
           "OMPI_MCA_btl": "^uct"}


def generate(lock, folder, element, engine, profile, options):
    folder.parent.mkdir(parents=True, exist_ok=True)
    command = design.generation_args({"element": element, "xc": "pbe", "relativity": "scalar"},
                                     {"engine": engine, "profile": profile, "family": "nc", "options": options},
                                     folder)
    env = dict(os.environ, **THREADS, LD1_BIN=lock["ld1"]["path"], ONCVPSP_BIN=lock["oncv"]["path"])
    started = time.monotonic()
    with folder.with_suffix(".log").open("w") as log:
        status = subprocess.run(command, env=env, stdout=log, stderr=log, cwd=folder.parent).returncode
    outputs = list((folder / "pseudos").glob("*.UPF"))
    elapsed = time.monotonic() - started
    if status or len(outputs) != 1:
        return {"failure": "native generation failed or did not produce one UPF", "exit": status, "seconds": elapsed}
    output = outputs[0]
    header = re.search(r"<PP_HEADER\b[^>]*>", output.read_text(errors="replace"))
    if not header:
        return {"failure": "UPF header missing", "seconds": elapsed}
    charge = re.search(r'\bz_valence\s*=\s*["\']\s*(' + design.NUMBER + r')\s*["\']', header[0])
    element_name = re.search(r'\belement\s*=\s*["\']\s*([A-Za-z]+)\s*["\']', header[0])
    if not charge or not element_name or element_name[1] != element:
        return {"failure": "UPF header has incompatible element or valence", "seconds": elapsed}
    return {"path": str(output.relative_to(folder.parent)), "sha256": digest(output),
            "valence": float(charge[1].lower().replace("d", "e")), "seconds": elapsed}


def make_input(geometry, level):
    wfc, rho, box = level
    species = sorted({row[0] for row in geometry})
    shift = .529177210903 * box / 2
    atoms = "\n".join(symbol + " " + " ".join(f"{coord+shift:.10f}" for coord in xyz)
                      for symbol, xyz in geometry)
    types = "\n".join(f"{s} {MASS[s]} {s}.UPF" for s in species)
    return f"""&CONTROL
 calculation='scf', prefix='pf', pseudo_dir='./pseudos', outdir='./scratch',
 tprnfor=.true., disk_io='none'
/
&SYSTEM
 ibrav=1, celldm(1)={box}, nat={len(geometry)}, ntyp={len(species)},
 ecutwfc={wfc}, ecutrho={rho}, occupations='fixed', input_dft='PBE',
 assume_isolated='mt', nosym=.true.
/
&ELECTRONS
 conv_thr=1.0d-11, mixing_beta=0.35
/
ATOMIC_SPECIES
{types}
ATOMIC_POSITIONS angstrom
{atoms}
K_POINTS gamma
"""


def run_case(folder, geometry, potentials, level, qe, timeout=180):
    folder.mkdir(parents=True)
    (folder / "pseudos").mkdir()
    hashes = {}
    for symbol, source in potentials.items():
        if symbol in {atom for atom, _ in geometry}:
            target = folder / "pseudos" / (symbol + ".UPF")
            os.link(source, target)
            hashes[symbol] = digest(target)
    contents = make_input(geometry, level).encode()
    (folder / "input.in").write_bytes(contents)
    started = time.monotonic()
    try:
        design.execute([qe], folder, folder / "qe.out", dict(os.environ, **THREADS), timeout, contents)
        values = design.parse_qe((folder / "qe.out").read_text(errors="replace"), len(geometry))
        if values["forces_Ry_bohr"] is None:
            raise ValueError("missing forces")
        row = values
    except (ValueError, OSError) as error:
        row = {"failure": str(error)}
    write(folder / "result.json", {**row, "seconds": time.monotonic() - started, "upf_sha256": hashes})


def observable(rows):
    if any("failure" in row for row in rows):
        return None
    forces = [f for row in rows for xyz in row["forces_Ry_bohr"] for f in xyz]
    return {"delta": (rows[0]["energy_Ry"] - rows[1]["energy_Ry"]) * 1000 * RY_EV
            / len(rows[0]["forces_Ry_bohr"]), "forces": forces}


def changes(a, b):
    return (abs(a["delta"] - b["delta"]), max(abs(x - y) for x, y in zip(a["forces"], b["forces"], strict=True)))


def run_proto(root, lock, name, levels, potentials, qe):
    for label in levels:
        for index, geometry in enumerate(lock["geometries_angstrom"][name]):
            run_case(root / name / label / str(index), geometry, potentials, lock["levels"][label], qe)


def preflight_and_measure(work, lock, cpus):
    native = work / "stock-native"
    fixed = {}
    for symbol, (engine, profile) in PARTNERS.items():
        result = generate(lock, native / (symbol + "-fixed"), symbol, engine, profile, {})
        write(native / f"{symbol}-fixed.json", result)
        if "failure" in result:
            raise ValueError(f"indispensable fixed {symbol} generation failed")
        fixed[symbol] = native / result["path"]
    jobs = []
    for element, (valence, _, *names) in lock["blocks"].items():
        rows = {}
        for engine, profile in ARMS.items():
            rows[engine] = generate(lock, native / f"{element}-{engine}", element, engine, profile, {})
        write(native / f"{element}.json", rows)
        if all("failure" not in row and row["valence"] == valence for row in rows.values()):
            for engine, row in rows.items():
                potentials = {**fixed, element: native / row["path"]}
                jobs.extend((element, engine, name, potentials) for name in names)
        else:
            print(f"{element}: stock native or matched-valence exclusion", flush=True)

    def batch(index):
        os.sched_setaffinity(0, {cpus[index]})
        for element, engine, name, potentials in jobs[index::len(cpus)]:
            run_proto(work / "stock" / element / engine, lock, name, lock["levels"], potentials, lock["launcher"]["path"])
            print(f"{element}/{engine}/{name}: stock QE complete", flush=True)
    with ThreadPoolExecutor(len(cpus)) as pool:
        list(pool.map(batch, range(len(cpus))))
    write(work / "screen-completed.json", {"stock_jobs": len(jobs), "affinity": cpus})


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
    checksum = freeze(work, args.qe, args.launcher, args.ld1, args.oncv, args.ae_python)
    print(f"Screen lock {checksum}", flush=True)
    lock = read(work / "screen-lock.json")
    for key in ("qe", "launcher", "ld1", "oncv", "pyscf_python"):
        path = Path(lock[key]["path"])
        if digest(path) != lock[key]["sha256"]:
            raise ValueError(f"{key}: digest changed")
    preflight_and_measure(work, lock, args.cores)


if __name__ == "__main__":
    main()
