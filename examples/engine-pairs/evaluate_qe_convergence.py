#!/usr/bin/env python3
"""Measure signed numerical drift for one frozen UPF on a QE benchmark split."""
import argparse
from concurrent.futures import ThreadPoolExecutor, as_completed
import json
import os
from pathlib import Path
import re
import shutil
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "tools"))
import pf_design as design


REQUIRED = {"ecutwfc", "ecutrho", "k_mesh"}
OPTIONAL = {"degauss", "conv_thr"}


def load_study(path):
    raw = path.read_bytes()
    study = json.loads(raw, object_pairs_hook=design.unique_keys)
    design.keys(study, {"settings", "comparisons"}, "study")
    settings = study.get("settings")
    if not isinstance(settings, dict) or len(settings) < 2:
        raise ValueError("provide at least two named settings")
    expected = None
    for name, level in settings.items():
        design.identifier(name, "setting name")
        design.keys(level, REQUIRED | OPTIONAL, f"settings for {name}")
        if not REQUIRED <= level.keys() or (expected is not None and expected != level.keys()):
            raise ValueError("each setting must declare the same fields, including ecutwfc, ecutrho and k_mesh")
        expected = level.keys()
        for key in level.keys() - {"k_mesh"}:
            design.finite(level[key], key, positive=True)
        if level["ecutrho"] < level["ecutwfc"]:
            raise ValueError("ecutrho must be >= ecutwfc")
        mesh = level["k_mesh"]
        if not isinstance(mesh, list) or len(mesh) != 3 or any(type(n) is not int or n < 1 for n in mesh):
            raise ValueError("k_mesh needs three positive integers")
    comparisons = study.get("comparisons")
    if not isinstance(comparisons, dict) or not comparisons:
        raise ValueError("provide at least one named comparison")
    used = set()
    for name, pair in comparisons.items():
        design.identifier(name, "comparison name")
        design.keys(pair, {"from", "to", "changed"}, f"comparison {name}")
        start, end, changed = (pair.get(key) for key in ("from", "to", "changed"))
        if any(not isinstance(key, str) or key not in settings for key in (start, end)):
            raise ValueError(f"{name}: both settings must exist")
        actual = {key for key in settings[start] if settings[start][key] != settings[end][key]}
        if (not actual or not isinstance(changed, list) or any(not isinstance(key, str) for key in changed)
                or sorted(actual) != sorted(changed)):
            raise ValueError(f"{name}: changed must list exactly the differing fields: {', '.join(sorted(actual))}")
        used.update((start, end))
    if used != settings.keys():
        raise ValueError("each setting must be used in a comparison")
    return study, raw


def set_qe_scalar(template, name, value):
    pattern = re.compile(r"(^[ \t]*|,[ \t]*)(" + name + r"\s*=\s*)(?:" + design.NUMBER + r")(?=[ \t]*(?:[,/]|$))", re.I)
    rewritten, count = [], 0
    for line in template.splitlines(keepends=True):
        code, comment, tail = line.partition("!")
        code, matches = pattern.subn(lambda match: match[1] + match[2] + str(value), code)
        rewritten.append(code + comment + tail)
        count += matches
    if count != 1:
        raise ValueError(f"expected exactly one numeric {name} assignment in the SCF template")
    return "".join(rewritten)


def snapshot_cases(protocol, settings, hashes, out):
    by_setting = {}
    for name, level in settings.items():
        folder = out / name / "templates"
        folder.mkdir(parents=True)
        by_setting[name] = []
        for case in protocol["benchmarks"]:
            path = Path(case["input"])
            template = path.read_text()
            if "{{K_MESH}}" not in template and level["k_mesh"] != [1, 1, 1]:
                raise ValueError(f"{case['id']}: gamma-only template requires a 1 1 1 mesh")
            if "degauss" in level:
                code = "\n".join(line.split("!", 1)[0] for line in template.splitlines())
                if not re.search(r"\boccupations\s*=\s*['\"]smearing['\"]", code, re.I):
                    raise ValueError(f"{case['id']}: degauss requires smearing occupations")
            for key in sorted(level.keys() & OPTIONAL):
                template = set_qe_scalar(template, key, level[key])
            snapshot = folder / path.name
            snapshot.write_text(template)
            hashes[str(snapshot.relative_to(out))] = design.digest(snapshot)
            by_setting[name].append({**case, "input": str(snapshot)})
    return by_setting


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("protocol", type=Path)
    parser.add_argument("study", type=Path)
    parser.add_argument("--upf", type=Path, required=True)
    parser.add_argument("--upf-sha256", required=True)
    parser.add_argument("--pw", required=True)
    parser.add_argument("--solver-binary", type=Path, help="underlying executable if --pw is a launcher script")
    parser.add_argument("--split", choices=("train", "test"), required=True)
    parser.add_argument("--jobs", type=int, default=1)
    parser.add_argument("-o", "--output", type=Path, required=True)
    args = parser.parse_args()
    try:
        pw = shutil.which(args.pw)
        if not pw or args.jobs < 1:
            raise ValueError("supply an executable QE command and a positive job count")
        pw = str(Path(pw).resolve())
        solver = {"launcher_sha256": design.digest(pw)}
        if args.solver_binary:
            solver["binary_sha256"] = design.digest(args.solver_binary)
        original = args.protocol.read_bytes()
        protocol = design.load_protocol(args.protocol)
        if args.protocol.read_bytes() != original or "convergence" not in protocol:
            raise ValueError("provide an unchanged protocol with a convergence specification")
        study, study_raw = load_study(args.study)
        if design.digest(args.upf) != args.upf_sha256:
            raise ValueError("UPF does not match its declared SHA-256")
        out = args.output.resolve()
        out.mkdir()
        archive = out / "inputs"
        hashes = design.archive_protocol(protocol, original, archive)
        (archive / "study.json").write_bytes(study_raw)
        hashes["study.json"] = design.digest(archive / "study.json")
        protocol = design.load_protocol(archive / "protocol.json")
        protocol["benchmarks"] = [case for case in protocol["benchmarks"] if case["split"] == args.split]
        pseudos = out / "pseudos"
        pseudos.mkdir()
        pseudo = pseudos / f"{protocol['element']}.UPF"
        shutil.copyfile(args.upf, pseudo)
        if design.digest(pseudo) != args.upf_sha256:
            raise ValueError("UPF changed during snapshot")
        for symbol, source in protocol["fixed_pseudos"].items():
            target = pseudos / f"{symbol}.fixed.UPF"
            shutil.copyfile(source, target)
            if design.digest(target) != hashes[target.name]:
                raise ValueError(f"{symbol}: fixed UPF changed during snapshot")
        templates = {}
        cases = snapshot_cases(protocol, study["settings"], templates, out)
    except (ValueError, OSError) as error:
        parser.error(str(error))

    env = dict(os.environ, OMP_NUM_THREADS="1", OPENBLAS_NUM_THREADS="1", MKL_NUM_THREADS="1")
    env.setdefault("OMPI_MCA_btl", "^uct")
    fraction = protocol["convergence"]["tolerance_fraction"]
    report = {
        "schema_version": 1, "stage": "running", "split": args.split,
        "solver": {**solver, "OMPI_MCA_btl": env["OMPI_MCA_btl"], "threads": 1},
        "input_sha256": {**{f"inputs/{name}": hash_ for name, hash_ in hashes.items()}, **templates,
                         **{f"pseudos/{name}": hash_ for name, hash_ in design.project_hashes(out).items()}},
        "tolerance_fraction": fraction, "study": study, "assessments": {}, "comparisons": {},
    }
    report_path = out / "report.json"
    design.write_json(report_path, report)
    with ThreadPoolExecutor(max_workers=args.jobs) as pool:
        jobs = {pool.submit(design.run_cases, protocol, {}, out, cases[name], pw, env,
                            level=level, work_dir=out / name): name
                for name, level in study["settings"].items()}
        for job in as_completed(jobs):
            try:
                measurement = job.result()
            except (OSError, ValueError) as error:
                measurement = {"error": str(error)}
            report["assessments"][jobs[job]] = measurement
            design.write_json(report_path, report)
    for name, comparison in study["comparisons"].items():
        start = report["assessments"][comparison["from"]]
        end = report["assessments"][comparison["to"]]
        report["comparisons"][name] = (
            {"error": "at least one SCF assessment failed", "passes": False}
            if "error" in start or "error" in end else design.numerical_drift(protocol["benchmarks"], start, end, fraction)
        )
    report["stage"] = "complete"
    report["numerical_passes"] = all(item["passes"] for item in report["comparisons"].values())
    design.write_json(report_path, report)
    return 0 if report["numerical_passes"] else 2


if __name__ == "__main__":
    raise SystemExit(main())
