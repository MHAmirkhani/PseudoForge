#!/usr/bin/env python3
"""Run matched native-generation trials and retain outputs, diagnostics and cost."""
import argparse
from concurrent.futures import ThreadPoolExecutor, as_completed
import json
import os
from pathlib import Path
import subprocess
import sys
import time

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools"))
import pf_design as design
from pf_native_diagnostics import atomic_comparison, native_diagnostics

# Each arm keeps the physical starting profile and output representation fixed.
# GTH's baseline is a real fit with the same iteration limit and atomic input.
ARMS = {
    "ld1": ("Si", "pbe", "scalar", "paw", "psl-high", "upf", (), (
        ("s-radius", "--channel-rc", "s:1.60:1.90"),
        ("smaller", "--rcut-scale", "0.98"),
    )),
    "oncvpsp": ("Si", "pbe", "scalar", "nc", "sg15", "upf", (), (
        ("s-qcut", "--engine-option", "qcut.s=5.12"),
        ("larger", "--rcut-scale", "1.03"),
    )),
    "uspp": ("Si", "pbe", "scalar", "us", "gbrv", "upf", (), (
        ("smaller", "--rcut-scale", "0.99"),
        ("larger", "--rcut-scale", "1.01"),
    )),
    "fhi98pp": ("Si", "pw", "scalar", "nc", "fhi", "cpi", (), (
        ("r18", "--channel-rc", "s:1.8", "--channel-rc", "p:1.8", "--channel-rc", "d:1.8"),
        ("r19", "--channel-rc", "s:1.9", "--channel-rc", "p:1.9", "--channel-rc", "d:1.9"),
    )),
    "opium": ("Si", "pbe", "scalar", "nc", "opium", "upf", (), (
        ("sp19", "--channel-rc", "s:1.9", "--channel-rc", "p:1.9"),
        ("sp20", "--channel-rc", "s:2.0", "--channel-rc", "p:2.0"),
    )),
    "gth": ("Si", "pbe", "scalar", "nc", "cp2k-gth", "gth", ("--refit", "--refit-cycles", "80"), (
        ("eigenweight", "--engine-option", "fit.eigenvalue_weight=1.1"),
        ("chargeweight", "--engine-option", "fit.charge_weight=1.1"),
    )),
    "atompaw": ("Si", "pbe", "scalar", "paw", "atompaw", "upf", (), (
        ("smaller", "--rcut-scale", "0.98"),
        ("larger", "--rcut-scale", "1.02"),
    )),
    "ape": ("Si", "pbe", "scalar", "nc", "pseudoforge-auto", "upf", (), (
        ("local-s", "--lloc", "0"),
        ("larger", "--rcut-scale", "1.02"),
    )),
    "adpack": ("He", "pz", "full", "nc", "adpack", "openmx", (), (
        ("grid6000", "--engine-option", "grid.num=6000"),
        ("grid14000", "--engine-option", "grid.num=14000"),
    )),
}


# Optional, bounded screening around the same starting inputs.
RADIUS_SCALES = ("0.94", "0.97", "1.03", "1.06")
EXTENDED_VARIANTS = {
    "oncvpsp": (("s-projector", "--engine-option", "debl.s=2.0"),
               ("p-projector", "--engine-option", "debl.p=2.0"),
               ("p-qcut", "--engine-option", "qcut.p=5.12")),
    "uspp": (("s-tight", "--channel-rc", "s:1.65"), ("p-loose", "--channel-rc", "p:2.1")),
    "fhi98pp": (
        ("hamann", "--engine-option", "scheme=ham"),
        ("tm-nlcc", "--nlcc", "on", "--rcore", "1.3"),
        *((f"r{radius.replace('.', '')}", "--channel-rc", f"s:{radius}",
           "--channel-rc", f"p:{radius}", "--channel-rc", f"d:{radius}")
          for radius in ("1.65", "1.75", "2.05", "2.15", "2.3", "2.45")),
    ),
    "gth": (("eigenweight-low", "--engine-option", "fit.eigenvalue_weight=0.85"),
            ("chargeweight-low", "--engine-option", "fit.charge_weight=0.85"),
            ("radius-free", "--engine-option", "fit.radius_free=1")),
    "ld1": (("smaller-nlcc", "--rcore", "1.2"),
            ("larger-nlcc", "--rcore", "1.4"),
            ("wide-augmentation", "--channel-rc", "s:1.6:1.95",
                                  "--channel-rc", "p:1.6:1.95", "--channel-rc", "d:1.6:1.95")),
    "opium": (("tm", "--engine-option", "method=tm"),
              ("kerker", "--engine-option", "method=kerker"),
              ("local-p", "--lloc", "1"),
              ("tm-local-p", "--engine-option", "method=tm", "--lloc", "1"),
              ("wide", "--channel-rc", "s:2.2", "--channel-rc", "p:2.2")),
    "atompaw": (("local-p", "--engine-option", "paw.local_channel=1"),),
    "ape": tuple((f"local-s-{scale.replace('.', '')}", "--lloc", "0", "--rcut-scale", scale)
                 for scale in RADIUS_SCALES),
    "adpack": (
        *((f"grid{points}", "--engine-option", f"grid.num={points}")
          for points in (8000, 12000, 16000, 18000, 20000)),
        ("radial-smaller", "--rcut-scale", "0.9"),
        ("radial-larger", "--rcut-scale", "1.1"),
    ),
}
SCALE_ENGINES = {"ld1", "oncvpsp", "uspp", "opium", "atompaw"}


def run_arm(output, engine, timeout, env, extended, adpack_element, *, source_pair=False):
    element, xc, rel, family, profile, fmt, common, variants = ARMS[engine]
    if engine == "adpack":
        element = adpack_element
    if source_pair:
        # Si APE with its vendor local channel reports a ghost. Use the same
        # predefined ghost-free local channel in both compiler arms.
        if engine == "ape":
            common += ("--lloc", "0")
        if engine == "gth":
            common = ("--refit", "--refit-cycles", "8")
        variants = ()
    if extended:
        variants += EXTENDED_VARIANTS.get(engine, ())
        if engine in SCALE_ENGINES:
            variants += tuple((f"scale-{scale}", "--rcut-scale", scale) for scale in RADIUS_SCALES)
    folder = output / engine
    folder.mkdir()
    trials = []
    engine_path = subprocess.run([str(ROOT / "pseudoforge"), "engines", "path", engine],
                                 check=True, timeout=30, capture_output=True, text=True, env=env)
    binary = Path(engine_path.stdout.strip()).resolve(strict=True)
    for name, *options in (("default",), *variants):
        project = folder / name
        command = [str(ROOT / "pseudoforge"), "generate", "--engine", engine, "-e", element,
                   "-x", xc, "-r", rel, "-t", family, "-p", profile, "--format", fmt,
                   "--source", "local", "--no-autofix", "-j", "1", *common, *options, "-o", str(project)]
        item = {"id": name, "command": command, "options": options, "status": "failed"}
        started = time.monotonic()
        try:
            design.execute(command, folder, folder / f"{name}.log", env, timeout)
            delivered = json.loads((project / "reports/summary.json").read_text())["elements"][0]
            file = project / "pseudos" / delivered["pseudopotential"]
            if delivered["status"] not in ("ok", "ok-warn") or not file.is_file():
                raise ValueError("generation did not deliver a valid artifact")
            item.update(status=delivered["status"], output=str(file.relative_to(output)),
                        sha256=design.digest(file), native_summary=delivered)
            manifest = project / "inputs.sha256"
            if manifest.is_file():
                item["input_sha256"] = design.digest(manifest)
            diagnostics = project / "tests/transferability.tsv"
            if diagnostics.is_file():
                item["native_transferability_tsv"] = diagnostics.read_text().splitlines()
        except (ValueError, OSError, KeyError, IndexError) as error:
            item["error"] = str(error)
            summary = project / "reports/summary.json"
            try:
                item["native_summary"] = json.loads(summary.read_text())["elements"][0]
            except (ValueError, OSError, KeyError, IndexError):
                pass
        item["elapsed_seconds"] = time.monotonic() - started
        trials.append(item)
        if "output" in item:
            try:
                item.update(native_diagnostics(engine, project, element))
            except (ValueError, OSError) as error:
                item["diagnostics_error"] = str(error)
        print(engine, name, item["status"], flush=True)
    return {"engine": engine, "element": element, "xc": xc, "relativity": rel,
            "profile": profile, "family": family, "format": fmt,
            "binary": str(binary), "binary_sha256": design.digest(binary), "trials": trials,
            "atomic_comparison": atomic_comparison(engine, trials)}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("-o", "--output", type=Path, required=True)
    parser.add_argument("--jobs", type=int, default=3)
    parser.add_argument("--timeout", type=int, default=1200, help="per-candidate timeout in seconds")
    parser.add_argument("--engine", action="append", choices=ARMS)
    parser.add_argument("--adpack-element", choices=("He", "Ne"), default="He")
    parser.add_argument("--extended", action="store_true", help="also screen typed engine-specific variants")
    args = parser.parse_args()
    if args.jobs < 1 or args.timeout < 1:
        parser.error("jobs and timeout must be positive")
    output = args.output.resolve()
    output.mkdir()
    env = dict(os.environ, OMP_NUM_THREADS="1", OPENBLAS_NUM_THREADS="1", MKL_NUM_THREADS="1")
    env.setdefault("OMPI_MCA_btl", "^uct")
    try:
        revision = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=ROOT, text=True,
                                           stderr=subprocess.DEVNULL).strip()
    except (OSError, subprocess.SubprocessError):
        revision = None
    report = {"schema_version": 1, "scope": "native generation and engine-specific diagnostics",
              "git_commit": revision, "runner_sha256": design.digest(__file__),
              "concurrent_arms": args.jobs, "extended": args.extended, "arms": []}
    engines = list(dict.fromkeys(args.engine or ARMS))
    with ThreadPoolExecutor(max_workers=args.jobs) as pool:
        pending = {pool.submit(run_arm, output, engine, args.timeout, env, args.extended, args.adpack_element): engine
                   for engine in engines}
        arms = {}
        for job in as_completed(pending):
            engine = pending[job]
            try:
                arm = job.result()
            except (OSError, subprocess.SubprocessError) as error:
                arm = {"engine": engine, "error": str(error), "trials": []}
            arms[engine] = arm
            report["arms"] = [arms[key] for key in engines if key in arms]
            design.write_json(output / "report.json", report)
    return 0 if all(arm["trials"] and any(trial["status"] in ("ok", "ok-warn") for trial in arm["trials"])
                    for arm in report["arms"]) else 2


if __name__ == "__main__":
    raise SystemExit(main())
