"""Generate the two ONCV variants and execute all frozen QE settings."""

import argparse
from concurrent.futures import ThreadPoolExecutor
from functools import partial
import json
import os
from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[2]
HERE = Path(__file__).resolve().parent
CONVERGENCE = ROOT / "examples/engine-pairs/evaluate_qe_convergence.py"
sys.path.insert(0, str(ROOT / "tools"))
import pf_design as design


def logged(command, path, *, env=None):
    with path.open("w") as log:
        return subprocess.run(command, stdout=log, stderr=log, env=env).returncode


def assess(row, work, pw, binary, env):
    element, mode, pseudo, checksum, cpu = row
    archive = work / "runs" / element / mode
    archive.parent.mkdir(parents=True, exist_ok=True)
    command = ["taskset", "-c", str(cpu), sys.executable, str(CONVERGENCE),
               str(work / "frozen" / element / "protocol.json"),
               str(work / "frozen/settings.json"), "--upf", str(pseudo),
               "--upf-sha256", checksum, "--pw", str(pw), "--solver-binary", str(binary),
               "--split", "test", "-o", str(archive)]
    status = logged(command, archive.with_suffix(".log"), env=env)
    return f"{element}/{mode}", status


def assess_batch(rows, *, work, pw, binary, env):
    return [assess(row, work, pw, binary, env) for row in rows]


def run(work, pw, binary, oncv, cpus):
    if len(set(cpus)) != len(cpus) or not set(cpus) <= os.sched_getaffinity(0):
        raise ValueError("each assigned CPU must be distinct and in the process affinity set")
    frozen = work / "frozen"
    protocol_lock = frozen / "protocol-sha256.json"
    for name, expected in json.loads(protocol_lock.read_text()).items():
        if design.digest(frozen / name) != expected:
            raise ValueError(f"{name}: frozen input mismatch")
    manifest = {
        "run_root": str(work), "protocol_lock_sha256": design.digest(protocol_lock),
        "launcher_sha256": design.digest(pw), "pw_binary_sha256": design.digest(binary),
        "oncv_binary_sha256": design.digest(oncv), "cpu_affinity": cpus,
        "sources_sha256": {str(file.relative_to(ROOT)): design.digest(file) for file in
                           (HERE / "prepare.py", HERE / "score.py", Path(__file__).resolve(),
                            CONVERGENCE, ROOT / "tools/pf_design.py")},
    }
    with (work / "run-plan.json").open("x") as plan:
        json.dump(manifest, plan, indent=2)
        plan.write("\n")
    generated = work / "generated"
    generated.mkdir()
    env = dict(os.environ, OMP_NUM_THREADS="1", OPENBLAS_NUM_THREADS="1", MKL_NUM_THREADS="1",
               OMPI_MCA_btl="^uct", ONCVPSP_BIN=str(oncv))
    rows, upfs, failures = [], {}, {}
    for element in json.loads((frozen / "reference.json").read_text()):
        protocol = design.load_protocol(frozen / element / "protocol.json")
        upfs[element] = {}
        for candidate in protocol["candidates"]:
            mode = candidate["id"]
            target = generated / f"{element}-{mode}"
            status = logged(design.generation_args(protocol, candidate, target),
                            target.with_suffix(".log"), env=env)
            if status != 0:
                failures[f"{element}/{mode}"] = status
                continue
            potentials = list((target / "pseudos").glob("*.UPF"))
            if len(potentials) != 1:
                failures[f"{element}/{mode}"] = "expected one generated UPF"
                continue
            pseudo = potentials[0]
            checksum = design.digest(pseudo)
            upfs[element][mode] = checksum
            rows.append((element, mode, pseudo, checksum, cpus[len(rows) % len(cpus)]))
    design.write_json(work / "run-lock.json", {**manifest, "upfs": upfs, "generation_failures": failures})
    batches = [rows[index::len(cpus)] for index in range(len(cpus))]
    with ThreadPoolExecutor(max_workers=len(cpus)) as pool:
        completed = pool.map(partial(assess_batch, work=work, pw=pw, binary=binary, env=env), batches)
        results = dict(item for batch in completed for item in batch)
    design.write_json(work / "exit-statuses.json", results)
    return int(bool(failures) or any(code not in (0, 2) for code in results.values()))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("work", type=Path)
    parser.add_argument("--pw", type=Path, required=True, help="QE launcher")
    parser.add_argument("--binary", type=Path, required=True, help="underlying QE binary")
    parser.add_argument("--oncv", type=Path, required=True, help="ONCVPSP scalar executable")
    parser.add_argument("--cpus", type=int, nargs="+", required=True)
    args = parser.parse_args()
    try:
        return run(args.work.resolve(strict=True), args.pw.resolve(strict=True),
                   args.binary.resolve(strict=True), args.oncv.resolve(strict=True), args.cpus)
    except (OSError, ValueError) as error:
        parser.exit(1, str(error) + "\n")


if __name__ == "__main__":
    raise SystemExit(main())
