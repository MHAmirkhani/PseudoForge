#!/usr/bin/env python3
"""Freeze, run and summarize a matched Na/K portfolio pilot."""
import argparse
from concurrent.futures import ThreadPoolExecutor
import json
import os
from pathlib import Path
from queue import SimpleQueue
import shutil
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools"))
import pf_auto_reference as reference
import pf_design as design

SEEDS = (37, 73, 109)
PORTFOLIO = ("oncvpsp", "ld1", "opium")
POLICIES = {
    "fixed": ("bayesian", ["oncvpsp"], False),
    "uniform": ("uniform", list(PORTFOLIO), False),
    "adaptive": ("bayesian", list(PORTFOLIO), False),
    "transfer": ("bayesian", list(PORTFOLIO), True),
}


def freeze(root, solver, budget):
    root.mkdir()
    definitions = root / "inputs"
    definitions.mkdir()
    jobs = []
    for element in ("Na", "K"):
        folder = definitions / element
        folder.mkdir()
        protocol = reference.prepare(folder, element, ("bcc", "fcc", "sc"), 9, wave=55, rho=220)
        shared = json.loads(protocol.read_text())
        for policy, (strategy, engines, transfer) in POLICIES.items():
            for seed in SEEDS:
                name = f"{element}-{policy}-{seed}"
                path = folder / (name + ".json")
                portfolio = {
                    "families": ["nc"], "engines": engines, "radius_scales": [.92, .96, 1.04, 1.08],
                    "ecutwfc": 55, "ecutrho": 220, "training_core_hours": budget, "max_trials": 10,
                    "transfer_radii": transfer, "transfer_exact": transfer, "transfer_native": transfer,
                }
                design.write_json(path, {**shared, "portfolio": portfolio, "qualify_top": 3,
                                         "search": {"strategy": strategy, "seed": seed}})
                jobs.append({"id": name, "element": element, "policy": policy, "seed": seed,
                             "protocol": str(path.relative_to(root))})
    files = {str(file.relative_to(root)): design.digest(file)
             for file in sorted(definitions.rglob("*")) if file.is_file()}
    design.write_json(root / "lock.json", {
        "purpose": "matched unary alkali pilot; compare transfer and adaptive at the same budget",
        "primary_outcome": "recommendation passed the untouched simple-cubic energy audit",
        "groups": {"training": "bcc", "qualification": "fcc", "audit": "sc"},
        "reference_sha256": reference.SHA256, "solver_sha256": design.digest(solver),
        "training_core_hours": budget, "files": files, "jobs": jobs,
    })


def run_one(root, solver, available, job):
    output = root / "runs" / job["id"]
    log = root / "runs" / (job["id"] + ".log")
    existing = None
    if (output / "report.json").is_file():
        existing = json.loads((output / "report.json").read_text())
    if existing and existing.get("checkpoint", {}).get("phase") == "complete":
        return
    cpu = available.get()
    try:
        command = ["taskset", "-c", str(cpu), str(ROOT / "pseudoforge"), "design", "-o", str(output)]
        if existing:
            command += ["--resume"]
        else:
            command += [str(root / job["protocol"]), "--pw", solver]
        with log.open("ab") as journal:
            proc = subprocess.run(command, cwd=ROOT, stdout=journal, stderr=subprocess.STDOUT)
        print(job["id"], f"exit {proc.returncode}", flush=True)
    finally:
        available.put(cpu)


def primary_cpus():
    available = {}
    for cpu in sorted(os.sched_getaffinity(0)):
        topology = Path(f"/sys/devices/system/cpu/cpu{cpu}/topology/thread_siblings_list")
        siblings = topology.read_text().strip() if topology.is_file() else str(cpu)
        available.setdefault(siblings, cpu)
    return list(available.values())


def collect_runs(root, lock):
    rows = []
    for job in lock["jobs"]:
        path = root / "runs" / job["id"] / "report.json"
        report = json.loads(path.read_text()) if path.is_file() else {}
        recommended = report.get("recommended") or {}
        rows.append({**job, "phase": report.get("checkpoint", {}).get("phase"),
                     "active": (report.get("checkpoint", {}).get("active") or {}).get("id"),
                     "selected": report.get("selected"), "recommended": recommended.get("id"),
                     "verification": recommended.get("scope"),
                     "trial_count": len(report.get("results", ())),
                     "transfer_trials": report.get("search", {}).get("transfer_trials", 0),
                     "active_training_seconds": report.get("resource_accounting", {}).get("training_active_wall_seconds")})
    return rows


def run(root, solver, jobs):
    lock = json.loads((root / "lock.json").read_text())
    if lock["solver_sha256"] != design.digest(solver) or any(
            design.digest(root / name) != fingerprint for name, fingerprint in lock["files"].items()):
        raise ValueError("the locked solver or an input changed")
    (root / "runs").mkdir(exist_ok=True)
    cpus = primary_cpus()[:jobs]
    available = SimpleQueue()
    for cpu in cpus:
        available.put(cpu)
    # Mix the policies and elements within a seed. A sequence of policy-wide
    # batches confounds the time cap with shared-machine load.
    order = sorted(lock["jobs"], key=lambda job: (job["seed"], job["element"], job["policy"]))
    with ThreadPoolExecutor(max_workers=len(cpus)) as pool:
        tasks = [pool.submit(run_one, root, solver, available, job) for job in order]
        for task in tasks:
            task.result()
    rows = collect_runs(root, lock)
    design.write_json(root / "summary.json", {"lock_sha256": design.digest(root / "lock.json"), "runs": rows})
    return 0 if all(row["phase"] == "complete" for row in rows) else 2


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("--pw", required=True)
    parser.add_argument("--jobs", type=int, default=2)
    parser.add_argument("--budget", type=float, default=.075)
    parser.add_argument("--prepare", action="store_true", help="write the lock and exit")
    args = parser.parse_args()
    solver = shutil.which(args.pw)
    if not solver or args.jobs < 1:
        parser.error("provide a Quantum ESPRESSO executable and a positive job count")
    design.finite(args.budget, "training cap", positive=True)
    root = args.output.resolve()
    if args.prepare or not root.exists():
        freeze(root, solver, args.budget)
    if not args.prepare:
        return run(root, solver, args.jobs)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
