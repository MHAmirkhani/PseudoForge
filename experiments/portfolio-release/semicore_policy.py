#!/usr/bin/env python3
"""Freeze a matched ultrasoft search using physically verified semicore inputs."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import shutil

from alkali_policy import ROOT, collect_runs, design, reference, run
from pf_cutoff_reference import upf_identity

ARMS = {"ld1": "psl-high", "uspp": "gbrv"}
VALENCE = {"Ca": 10, "Sr": 10, "Ba": 10, "Na": 9, "K": 9}
PHASES = ("bcc", "fcc", "sc")
POLICIES = {"fixed": ("bayesian", ("ld1",), False),
            "uniform": ("uniform", tuple(ARMS), False),
            "adaptive": ("bayesian", tuple(ARMS), False),
            "transfer": ("bayesian", tuple(ARMS), True)}
SCALES = (.90, .96, 1.04, 1.10)
WAVE, RHO = 55, 440


def generated_upf(project, target, expected):
    files = [path for path in (project / "pseudos").iterdir() if path.suffix.lower() == ".upf"]
    if len(files) != 1:
        raise ValueError(f"{project}: expected exactly one UPF")
    potential = files[0]
    valence = upf_identity(potential, target, "us")
    if valence != expected:
        raise ValueError(f"{potential}: observed {valence:g} valence electrons, expected {expected:g}")
    contents = potential.read_bytes()
    header = re.search(rb"<PP_HEADER\b[^>]*>", contents)
    if not header or not re.search(rb"""\bfunctional\s*=\s*(['"])PBE\1""", header[0]):
        raise ValueError(f"{potential}: expected PBE in the UPF header")
    return {"valence_electrons": valence, "artifact_sha256": hashlib.sha256(contents).hexdigest(),
            "operator_sha256": hashlib.sha256(contents[header.start():]).hexdigest()}


def native_decks(project, engine):
    decks = []
    for file in sorted((project / "inputs").iterdir()):
        content = file.read_bytes()
        if engine == "ld1":
            # ld1 adoption chooses a new output filename and terminates dft with a comma.
            content = re.sub(rb"(?im)^([ \t]*file_pseudopw[ \t]*=).*$", rb"\1", content)
            content = re.sub(rb"(?im)^([ \t]*dft[ \t]*=[^,\n]+),[ \t]*$", rb"\1", content)
        decks.append(content)
    return sorted(decks)


def verify_stock(root, folder, target, engine, profile, valence, env):
    species = target["element"]
    candidate = {"id": f"{engine}-stock", "engine": engine, "family": "us", "profile": profile,
                 "ecutwfc": WAVE, "ecutrho": RHO, "stock": True, "options": {}}
    base = root / "preflight" / f"{species}-{engine}"
    base.parent.mkdir(exist_ok=True)
    design.execute(design.generation_args(target, candidate, base), ROOT, base.with_suffix(".log"), env, 180)
    first = generated_upf(base, target, valence)

    deck = folder / "decks" / engine
    shutil.copytree(base / "inputs", deck)
    candidate["params"] = str(deck.relative_to(folder))
    repeat = base.with_name(base.name + "-frozen")
    supplied = {**candidate, "params": str(deck)}
    design.execute(design.generation_args(target, supplied, repeat), ROOT, repeat.with_suffix(".log"), env, 180)
    second = generated_upf(repeat, target, valence)
    if native_decks(base, engine) != native_decks(repeat, engine):
        raise ValueError(f"{species}/{engine}: frozen native input did not reproduce the starting deck")
    if first["operator_sha256"] != second["operator_sha256"]:
        raise ValueError(f"{species}/{engine}: the frozen deck produced different UPF data")
    return candidate, {"library": first, "frozen": second}


def freeze(root, solver, elements, seeds, policies):
    root.mkdir()
    env = dict(os.environ, OMP_NUM_THREADS="1", OPENBLAS_NUM_THREADS="1", MKL_NUM_THREADS="1")
    env.setdefault("OMPI_MCA_btl", "^uct")
    jobs, stock = [], {}
    for element in elements:
        folder = root / "inputs" / element
        folder.mkdir(parents=True)
        valence = VALENCE[element]
        path = reference.prepare(folder, element, PHASES, valence, wave=WAVE, rho=RHO)
        shared = json.loads(path.read_text())
        stocks = {}
        for engine, profile in ARMS.items():
            stocks[engine], observed = verify_stock(root, folder, shared, engine, profile, valence, env)
            stock[f"{element}/{engine}"] = observed
        for policy in policies:
            strategy, engines, transfer = POLICIES[policy]
            candidates = [candidate for engine in engines for candidate in (
                stocks[engine], {**stocks[engine], "id": f"{engine}-radius",
                                 "stock": False, "grid": {"rcut_scale": list(SCALES)}})]
            for seed in seeds:
                name = f"{element}-{policy}-{seed}"
                protocol = folder / f"{name}.json"
                design.write_json(protocol, {**shared, "candidates": candidates, "qualify_top": 1,
                                             "timeout_seconds": 480, "search": {
                                                 "strategy": strategy, "seed": seed, "max_trials": 5,
                                                 "transfer_radii": transfer, "transfer_exact": transfer,
                                                 "transfer_native": transfer}})
                design.load_protocol(protocol)
                jobs.append({"id": name, "element": element, "policy": policy, "seed": seed,
                             "protocol": str(protocol.relative_to(root))})
    files = {str(file.relative_to(root)): design.digest(file)
             for directory in ("inputs", "preflight")
             for file in sorted((root / directory).rglob("*")) if file.is_file()}
    design.write_json(root / "lock.json", {
        "purpose": "paired comparison at five attempts with identical candidate pools",
        "primary_outcome": "locked finalist passes the independent simple-cubic audit",
        "groups": {"training": "bcc", "qualification": "fcc", "audit": "sc"},
        "cutoffs_Ry": [WAVE, RHO], "radius_scales": list(SCALES),
        "reference_sha256": reference.SHA256, "solver_sha256": design.digest(solver),
        "stock_preflight": stock, "files": files, "jobs": jobs,
    })


def verify_study(root):
    from replay import verify

    lock_path = root / "lock.json"
    lock = json.loads(lock_path.read_text())
    summary = json.loads((root / "summary.json").read_text())
    fingerprint = design.digest(lock_path)
    if fingerprint != summary["lock_sha256"]:
        raise ValueError("study summary does not match the frozen protocol")
    for name, expected in lock["files"].items():
        if design.digest(root / name) != expected:
            raise ValueError(f"changed frozen input: {name}")
    rows, environment, engines, pools = {}, set(), {}, {}
    for job in lock["jobs"]:
        name = job["id"]
        path = root / "runs" / name / "report.json"
        report = json.loads(path.read_text())
        protocol = design.load_protocol(root / job["protocol"])
        archive = report["checkpoint"]
        identity = archive["execution"]
        if identity["solver"]["sha256"] != lock["solver_sha256"]:
            raise ValueError(f"{name}: solver differs from the locked solver")
        environment.add((identity["source_sha256"], identity["config_sha256"], identity["mpi_btl"]))
        for engine, binary in identity["engine_binaries"].items():
            if binary is None or engines.setdefault(engine, binary["sha256"]) != binary["sha256"]:
                raise ValueError(f"{name}: {engine} binary is missing or changed")
        if design.digest(path.parent / "protocol-inputs" / "original.json") != lock["files"][job["protocol"]]:
            raise ValueError(f"{name}: the original input differs from the frozen protocol")
        if job["policy"] != "fixed":
            pool = protocol["candidates"]
            if any(item.get("transfer_only") for item in pool) or pools.setdefault(job["element"], pool) != pool:
                raise ValueError(f"{name}: portfolio policies did not use identical candidate pools")
        results = report["results"]
        if len(results) != protocol["search"]["max_trials"]:
            raise ValueError(f"{name}: the policy did not spend its full allotted trial count")
        replay = verify(root, path)
        pool = report.get("qualification") or {}
        audit = pool.get("audit") or {}
        rows[name] = {
            **replay, "audit_passed": audit.get("qualified", False),
            "audit_error_fraction_of_tolerance": audit.get("test", {}).get("worst_normalized_error"),
            "evaluated_by_engine": {engine: sum(item["status"] == "evaluated" and
                                                item["candidate"]["engine"] == engine for item in results)
                                    for engine in ARMS},
            "trial_order": report["search"]["trial_order"],
            "transfers": [step for step in report["search"].get("decisions", []) if "transfer" in step],
        }
    if len(environment) != 1:
        raise ValueError("study used different PseudoForge versions or execution settings")
    source, config, mpi_btl = environment.pop()
    return {"lock_sha256": fingerprint, "source_sha256": source, "config_sha256": config,
            "mpi_btl": mpi_btl, "engine_sha256": engines, "runs": rows}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("--pw")
    parser.add_argument("--jobs", type=int, default=3)
    parser.add_argument("--element", action="append", choices=VALENCE)
    parser.add_argument("--seed", type=int, action="append")
    parser.add_argument("--policy", action="append", choices=POLICIES)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--prepare", action="store_true", help="generate and lock the starting inputs")
    mode.add_argument("--status", action="store_true", help="show current policy checkpoints")
    mode.add_argument("--verify", action="store_true", help="replay the completed run from raw QE outputs")
    args = parser.parse_args()
    root = args.output.resolve()
    if args.status:
        lock = json.loads((root / "lock.json").read_text())
        print(json.dumps(collect_runs(root, lock), indent=2))
        return 0
    if args.verify:
        print(json.dumps(verify_study(root), indent=2))
        return 0
    solver = shutil.which(args.pw) if args.pw else None
    if not solver or args.jobs < 1:
        parser.error("provide pw.x and a positive job count")
    if args.prepare or not root.exists():
        freeze(root, solver, tuple(dict.fromkeys(args.element or ("Ca", "Sr", "Ba"))),
               tuple(dict.fromkeys(args.seed or (37, 73, 109))),
               tuple(dict.fromkeys(args.policy or POLICIES)))
    if args.prepare:
        return 0
    return run(root, solver, args.jobs)


if __name__ == "__main__":
    raise SystemExit(main())
