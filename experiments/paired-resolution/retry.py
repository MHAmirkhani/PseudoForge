"""Repeat timed-out QE settings in a separate archive, preserving original attempts."""

import argparse
import json
import os
from pathlib import Path
import shutil
import sys

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(ROOT / "tools"))
import pf_design as design


def converged_cases(source, setting, cases):
    complete = set()
    for case in cases:
        logfile = source / setting / "benchmarks" / case["id"] / "1/output.out"
        if logfile.is_file():
            try:
                design.parse_qe(logfile.read_text(errors="replace"), len(case["composition"]))
            except ValueError:
                continue
            complete.add(case["id"])
    return complete


def retry(work, element, mode, launcher, timeout, binary):
    lock = json.loads((work / "run-lock.json").read_text())
    if design.digest(binary) != lock["pw_binary_sha256"]:
        raise ValueError("use the original QE binary")
    source = work / "runs" / element / mode
    first = json.loads((source / "report.json").read_text())
    if first["stage"] != "complete":
        raise ValueError("wait for the original attempt to finish")
    failed = [name for name, result in first["assessments"].items()
              if result.get("error", "").startswith("command timed out;")]
    if not failed:
        return 0

    out = work / "recovery" / element / mode
    out.mkdir(parents=True)
    original_upf = source / "pseudos" / f"{element}.UPF"
    pseudo_dir = out / "pseudos"
    pseudo_dir.mkdir()
    recovered_upf = pseudo_dir / original_upf.name
    shutil.copyfile(original_upf, recovered_upf)
    checksum = design.digest(recovered_upf)
    if checksum != lock["upfs"][element][mode]:
        raise ValueError("UPF does not match the original run")
    protocol_manifest = work / "frozen/protocol-sha256.json"
    if design.digest(protocol_manifest) != lock["protocol_lock_sha256"]:
        raise ValueError("protocol checksum manifest differs from the original run")
    for name, checksum_ in json.loads(protocol_manifest.read_text()).items():
        if design.digest(work / "frozen" / name) != checksum_:
            raise ValueError(f"{name}: frozen input mismatch")
    study = json.loads((work / "frozen/settings.json").read_text())
    if study != first["study"]:
        raise ValueError("study settings differ from the original run")
    protocol = design.load_protocol(work / "frozen" / element / "protocol.json")
    protocol["timeout_seconds"] = timeout
    cases = [c for c in protocol["benchmarks"] if c["split"] == "test"]
    env = dict(os.environ, OMP_NUM_THREADS="1", OPENBLAS_NUM_THREADS="1",
               MKL_NUM_THREADS="1", OMPI_MCA_btl="^uct")
    report = {
        "stage": "running", "run_directory": str(out), "split": "test", "study": study,
        "timeout_seconds": timeout, "upf_sha256": checksum, "cpu_affinity": sorted(os.sched_getaffinity(0)),
        "solver": {"launcher_sha256": design.digest(launcher), "binary_sha256": design.digest(binary)},
        "original_report_sha256": design.digest(source / "report.json"),
        "retry_code_sha256": design.digest(Path(__file__)),
        "assessments": {}, "reused_original_cases": {},
    }
    path = out / "report.json"
    shutil.copyfile(launcher, out / "qe-launcher")
    design.write_json(path, report)
    # Repeat one affordable level to measure any numerical change from the launcher.
    for name in ("low", *failed):
        complete = converged_cases(source, name, cases) if name != "low" else set()
        report["reused_original_cases"][name] = sorted(complete)
        # Each retry measures raw energy. Replay restores the original pairing
        # when one volume already has a valid output from the first pass.
        pending = [{**case, "relative_to": case["id"]} for case in cases if case["id"] not in complete]
        try:
            result = design.run_cases(protocol, {}, out, pending, str(launcher), env, level=study["settings"][name],
                                      work_dir=out / name) if pending else {"cost_seconds": 0}
        except (OSError, ValueError) as error:
            result = {"error": str(error)}
        report["assessments"][name] = result
        design.write_json(path, report)
    report["stage"] = "complete"
    design.write_json(path, report)
    return int(any("error" in assessment for assessment in report["assessments"].values())) * 2


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("work", type=Path)
    parser.add_argument("element", choices=("Li", "Mg"))
    parser.add_argument("mode", choices=("stock", "rc97"))
    parser.add_argument("--pw", type=Path, required=True)
    parser.add_argument("--binary", type=Path, required=True)
    parser.add_argument("--timeout", type=int, default=900)
    args = parser.parse_args()
    try:
        if args.timeout < 1:
            raise ValueError("a positive timeout is required")
        return retry(args.work.resolve(strict=True), args.element, args.mode,
                     args.pw.resolve(strict=True), args.timeout, args.binary.resolve(strict=True))
    except (OSError, ValueError) as error:
        parser.exit(1, str(error) + "\n")


if __name__ == "__main__":
    raise SystemExit(main())
