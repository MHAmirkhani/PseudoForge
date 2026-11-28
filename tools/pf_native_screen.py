"""Discover, produce and screen native potentials using installed atomic codes."""
from collections import deque
import json
import os
from pathlib import Path
import re
import shlex
import subprocess
import time

from pf_native_diagnostics import atomic_comparison, native_diagnostics

FORMATS = {"fhi98pp": "cpi", "gth": "gth", "adpack": "openmx"}
BIN_ENV = {"ld1": "LD1_BIN", "oncvpsp": "ONCVPSP_BIN", "uspp": "USPP_BIN", "fhi98pp": "FHI98PP_BIN",
           "opium": "OPIUM_BIN", "gth": "GTH_BIN", "atompaw": "ATOMPAW_BIN", "ape": "APE_BIN",
           "adpack": "ADPACK_BIN"}
COMPANION = {"fhi98pp": "pslp.x", "gth": "atom.x", "uspp": "reform.x"}
GRADES = {"poor": 0, "marginal": 1, "good": 2, "excellent": 3}
CHANNELS = "spdfg"


def native_args(root, target, candidate, output, options):
    engine = candidate["engine"]
    command = [str(root / "pseudoforge"), "generate", "-e", target["element"], "-x", target["xc"],
               "-r", target["relativity"], "-t", candidate["family"], "-p", candidate["profile"],
               "--engine", engine, "--format", candidate["format"], "--source", "local",
               "--no-autofix", "-j", "1"]
    if engine == "gth":
        command += ["--refit", "--refit-cycles", "40"]
    return [*command, *options, "-o", str(output)]


def discover(design, target, families, engines, output, check_stop):
    registry = design.local_catalog("/api/engines")
    unknown = set(engines or ()) - {engine["id"] for engine in registry}
    if unknown:
        raise ValueError("unknown engines: " + ", ".join(sorted(unknown)))
    arms, refused = [], []
    for engine in registry:
        name = engine["id"]
        if engines and name not in engines:
            continue
        for family in families:
            check_stop()
            if family not in engine["families"].split():
                continue
            arm = {"engine": name, "family": family, "format": FORMATS.get(name, "upf")}
            reason = "generator executable unavailable"
            if engine["available"]:
                for profile in dict.fromkeys((engine["default_profile"], "pseudoforge-auto")):
                    arm["profile"] = profile
                    command = native_args(design.ROOT, target, arm, output / "unused", [])
                    reason = design.command_refusal(command)
                    if reason is None:
                        preview = output / "preflight" / f"{name}-{family}-{profile}"
                        preview.parent.mkdir(exist_ok=True)
                        log = preview.with_name(preview.name + ".log")
                        try:
                            design.execute([*command[:-1], str(preview), "--dry-run"], design.ROOT,
                                           log, dict(os.environ), 90, check_stop=check_stop)
                        except (ValueError, OSError) as error:
                            reason = str(error)
                            if log.is_file():
                                detail = next((line for line in reversed(log.read_text(errors="replace").splitlines())
                                               if line.startswith("ERROR")), None)
                                if detail:
                                    reason = f"{detail.removeprefix('ERROR').strip()} ({reason})"
                        else:
                            break
            if reason:
                refused.append({**arm, "reason": reason})
                continue
            arm["variants"] = design.automatic_probes(
                name, family, {}, [0.96, 1.04],
                radius=any(c["key"] == "rcut_scale" and c["mode"] == "native" for c in engine["controls"]))
            if name == "gth":
                arm["variants"].sort(key=lambda probe: ("engine_options" not in probe, len(probe)))
            arms.append(arm)
    return arms, refused


def measured_probes(engine, element, stock):
    """Read an actual stock deck before perturbing native numeric values."""
    if engine == "oncvpsp":
        inp = stock / "inputs" / f"{element}.dat"
        if not inp.is_file():
            return []
        text = inp.read_text(errors="replace")
        match = re.search(r"(?m)^#\s*l, rc, ep, ncon, nbas, qcut[^\n]*\n((?:[0-3][ \t]+[^\n]+\n?)+)", text)
        if match:
            probes = []
            for line in match[1].splitlines():
                angular, _, _, _, _, cutoff, *_ = line.split()
                value = float(cutoff.replace("D", "E").replace("d", "e"))
                probes.extend({"engine_options": [f"qcut.{CHANNELS[int(angular)]}={value * scale:.7g}"]}
                              for scale in (0.9, 1.1) if 0 < value * scale <= 1000)
            return probes
    if engine == "fhi98pp":
        report = stock / "tests" / f"{element}.fhi" / "fhipp.out"
        if report.is_file():
            rows = re.findall(r"(?m)^x\s*([0-4])\s+\d+\s+([\d.]+)\s+[\d.]+\s+([\d.]+)",
                              report.read_text(errors="replace"))
            probes = [{"channel_radii": [f"{CHANNELS[int(angular)]}:{float(radius) * scale:.5f}"
                                        for angular, node, radius in rows
                                        if float(radius) * scale > float(node)]}
                      for scale in (0.96, 1.04)]
            return [probe for probe in probes if probe["channel_radii"]]
    if engine == "uspp":
        inp = stock / "inputs" / f"{element}.ps.adat"
        if inp.is_file() and (match := re.search(r"(?m)^\s*\d+\s+\d+\s+([\d.]+)[^\n]*keyps,ifpcor,rinner",
                                                inp.read_text())):
            value = float(match[1])
            return [{"engine_options": [f"rinner={value * factor:.6f}"]} for factor in (0.9, 1.1) if value > 0]
    if engine == "adpack":
        inp = stock / "inputs" / f"{element}.adpack.inp"
        if inp.is_file() and (match := re.search(r"(?im)^grid\.num\s+(\d+)", inp.read_text())):
            value = int(match[1])
            return [{"engine_options": [f"grid.num={points}"]} for scale in (0.8, 1.2)
                    if 100 <= (points := round(value * scale)) <= 20000 and points != value]
    return []


def comparable_grade(stock, trial):
    """Rank only measured grades from the same engine and fixed recipe family."""
    a, b = stock.get("native", {}), trial.get("native", {})
    if a.get("transferability") not in GRADES or b.get("transferability") not in GRADES:
        return None
    # --no-autofix is used in every run. Changes in test scope still prevent a
    # numerical comparison. A grade can be reported without a matched error.
    if stock.get("test_configurations") != trial.get("test_configurations") or not stock.get("test_configurations"):
        return None
    return GRADES[b["transferability"]]


def refine_radius(trials):
    """Try one midpoint at an observed boundary of native generation."""
    radii = {row["options"].get("rcut_scale", 1.0): row["status"] for row in trials
             if not row["binary_variant"] and (row["id"] == "stock" or list(row["options"]) == ["rcut_scale"])}
    if not {0.96, 1.0, 1.04}.issubset(radii):
        return None
    boundary = [(abs(a - b), a, b) for a, state in radii.items() if state == "generated"
                for b, other in radii.items() if other == "failed"]
    if not boundary:
        return None
    _, good, bad = min(boundary, key=lambda row: (row[0], abs(row[1] - 1), row[2]))
    return {"options": {"rcut_scale": round((good + bad) / 2, 6)},
            "generated_scale": good, "refused_scale": bad}


def binary_identity(design, engine, binary):
    identity = {"path": str(binary), "sha256": design.digest(binary)}
    name = COMPANION.get(engine)
    if name and (companion := binary.with_name(name)).is_file():
        identity["companion"] = {"path": str(companion), "sha256": design.digest(companion)}
    return identity


def binary_variants(design, expressions, arms, relativity):
    eligible = {arm["engine"] for arm in arms}
    variants = {engine: {} for engine in eligible}
    for item in expressions:
        engine, colon, binding = item.partition(":")
        label, equal, filename = binding.partition("=")
        if not colon or not equal or not filename or engine not in eligible:
            raise ValueError("--binary-variant requires an included ENGINE:LABEL=EXECUTABLE")
        design.identifier(label, "binary variant label")
        if label in variants[engine]:
            raise ValueError(f"duplicate binary variant: {engine}:{label}")
        binary = Path(filename).expanduser().resolve(strict=True)
        if not binary.is_file() or not os.access(binary, os.X_OK):
            raise ValueError(f"variant executable is not executable: {binary}")
        if engine == "oncvpsp" and relativity != "scalar":
            expected = {"full": "oncvpspr.x", "nonrel": "oncvpspnr.x"}[relativity]
            if binary.name != expected:
                raise ValueError(f"ONCVPSP {relativity} variant must be named {expected}")
        variants[engine][label] = binary_identity(design, engine, binary)
    return variants


def rebuild(design, engine, output, env, deadline, check_stop):
    workspace = output / "source-builds" / engine
    workspace.mkdir(parents=True)
    config = workspace / "config"
    config.write_text("ENGINE_DIR=" + shlex.quote(str(workspace / "engine")) + "\n")
    build_env = {**env, "PF_RC": str(config), "PF_BUILD_ISOLATED": "1"}
    build_env.pop(BIN_ENV[engine], None)
    launcher = str(design.ROOT / "pseudoforge")
    design.execute([launcher, "engines", "build", engine], workspace, workspace / "build.log",
                   build_env, 3600, deadline=deadline, check_stop=check_stop)
    response = subprocess.run([launcher, "engines", "path", engine], env=build_env, check=True,
                              capture_output=True, text=True, timeout=30)
    binary = Path(response.stdout.strip()).resolve(strict=True)
    if not binary.is_relative_to(workspace):
        raise ValueError(f"rebuilt {engine} resolved outside the isolated workspace")
    return binary


def run(design, args, output, settings, check_stop):
    if any(output.iterdir()):
        raise ValueError("output must be a new or empty directory")
    target = {"element": args.target.capitalize(), "xc": args.xc or "pbe",
              "relativity": args.rel or "scalar"}
    catalogue = {row["symbol"] for row in design.local_catalog("/api/elements")}
    if target["element"] not in catalogue:
        raise ValueError(f"unknown element: {target['element']}")
    families = settings.get("families", ["nc", "us", "paw"])
    if not families or len(set(families)) != len(families) or set(families) - {"nc", "us", "paw"}:
        raise ValueError("choose distinct families from nc,us,paw")
    arms, refused = discover(design, target, families, settings.get("engines"), output, check_stop)
    if not arms:
        raise ValueError("no compatible native generator: " + "; ".join(
            f"{row['engine']}: {row['reason']}" for row in refused))
    variants = binary_variants(design, args.binary_variant, arms, target["relativity"])
    included = set(variants)
    requested = sorted(included) if "all" in args.rebuild_variant else list(dict.fromkeys(args.rebuild_variant))
    if set(args.rebuild_variant) - included - {"all"}:
        raise ValueError("rebuild-variant engine must be included in the native screen")
    for engine in requested:
        if "rebuilt" in variants[engine]:
            raise ValueError("binary variant label rebuilt is reserved for isolated source builds")
    for arm in arms:
        arm["binary_variants"] = variants[arm["engine"]]
        patch_root = design.ROOT / "lib" / "patches" / arm["engine"]
        arm["bundled_source_patches"] = {
            f.name: design.digest(f) for f in sorted(patch_root.glob("*"))
            if f.is_file() and f.suffix in {".patch", ".sh", ".py"}
        }
    limit = settings.get("max_trials")
    if limit is not None and limit < len(arms):
        raise ValueError("max-trials must allow one stock run per included engine/formulation")
    report = {"version": 1, "mode": "native-screen", "target": target, "arms": arms,
              "excluded": refused, "scope": "native atomic diagnostics within each engine/formulation",
              "plan_only": args.plan, "requested_rebuilds": requested}
    path = output / "native-screen.json"
    if args.plan:
        design.write_json(path, report)
        print(f"Planned {len(arms)} native engine/formulation pairs: {path}")
        return 0
    budget = design.finite(settings.get("training_core_hours", 0.12), "native wall budget", positive=True)
    deadline = time.monotonic() + budget * 3600
    env = dict(os.environ, OMP_NUM_THREADS="1", OPENBLAS_NUM_THREADS="1", MKL_NUM_THREADS="1")
    env.setdefault("OMPI_MCA_btl", "^uct")
    report["rebuilds"] = {}
    design.write_json(path, report)
    state = deque()
    for arm in arms:
        labels = list(arm["binary_variants"])
        if arm["engine"] in requested:
            labels.append("rebuilt")
        options = deque([({}, None), *(({}, label) for label in labels),
                         *((probe, None) for probe in arm["variants"])])
        state.append((arm, options))
        arm["trials"] = []
    design.write_json(path, report)
    attempts = 0
    while state and (limit is None or attempts < limit) and time.monotonic() < deadline:
        check_stop()
        arm, options = state.popleft()
        variant, binary_label = options.popleft()
        next_id = len(arm["trials"])
        row_id = "stock" if next_id == 0 else f"binary-{binary_label}" if binary_label else f"probe-{next_id:02d}"
        row = {"id": row_id, "options": variant, "binary_variant": binary_label}
        project = output / f"{arm['engine']}-{arm['family']}" / row["id"]
        project.parent.mkdir(exist_ok=True)
        command = native_args(design.ROOT, target, arm, project, design.option_args(variant))
        started = time.monotonic()
        try:
            refusal = design.command_refusal(command)
            if refusal:
                raise ValueError(refusal)
            engine = arm["engine"]
            if binary_label:
                if binary_label == "rebuilt" and engine in requested and engine not in report["rebuilds"]:
                    try:
                        binary = rebuild(design, engine, output, env, deadline, check_stop)
                        alternative = {"full": "oncvpspr.x", "nonrel": "oncvpspnr.x"}.get(target["relativity"])
                        if engine == "oncvpsp" and alternative:
                            binary = binary.with_name(alternative).resolve(strict=True)
                        variants[engine]["rebuilt"] = binary_identity(design, engine, binary)
                        report["rebuilds"][engine] = {"status": "built", **variants[engine]["rebuilt"]}
                    except (ValueError, OSError, subprocess.SubprocessError) as error:
                        report["rebuilds"][engine] = {"status": "failed", "error": str(error)}
                if binary_label not in variants[engine]:
                    raise ValueError(report["rebuilds"][engine]["error"])
                selected = arm["binary_variants"][binary_label]
                if binary_identity(design, engine, Path(selected["path"])) != selected:
                    raise ValueError("variant binary changed since discovery")
                run_env = {**env, BIN_ENV[engine]: selected["path"]}
                row["binary"] = selected
            else:
                run_env = env
                exe = subprocess.run([str(design.ROOT / "pseudoforge"), "engines", "path", engine],
                                     env=env, capture_output=True, text=True, check=True, timeout=30).stdout.strip()
                binary = Path(exe).resolve(strict=True)
                if engine == "oncvpsp":
                    alternatives = {"nonrel": "oncvpspnr.x", "full": "oncvpspr.x"}
                    if target["relativity"] in alternatives:
                        binary = binary.with_name(alternatives[target["relativity"]]).resolve(strict=True)
                row["binary"] = binary_identity(design, engine, binary)
            design.execute(command, output, project.with_name(project.name + ".log"), run_env, 600,
                           deadline=deadline, check_stop=check_stop)
            native = json.loads((project / "reports/summary.json").read_text())["elements"][0]
            potential = project / "pseudos" / native["pseudopotential"]
            if native["status"] not in ("ok", "ok-warn") or not potential.is_file():
                raise ValueError("generation did not produce a usable native file")
            row.update(status="generated", native=native, output=str(potential.relative_to(output)),
                       sha256=design.digest(potential))
            if (project / "inputs.sha256").is_file():
                row["input_manifest_sha256"] = design.digest(project / "inputs.sha256")
            tests = project / "tests/transferability.tsv"
            if tests.is_file():
                row["native_tests"] = tests.read_text().splitlines()
                fields = next((line.split("\t") for line in row["native_tests"]
                               if line.startswith(target["element"] + "\t")), [])
                if len(fields) >= 7:
                    count = re.search(r"(\d+) (?:extra )?configuration", fields[6])
                    if count and int(count[1]) > 0:
                        row["test_configurations"] = [fields[5], int(count[1])]
            try:
                row.update(native_diagnostics(engine, project, target["element"]))
            except (ValueError, OSError, KeyError) as error:
                row["diagnostic_error"] = str(error)
            if next_id == 0:
                try:
                    measured = measured_probes(engine, target["element"], project)
                except (ValueError, OSError) as error:
                    row["probe_derivation_error"] = str(error)
                    measured = []
                if measured:
                    alternatives = [(probe, label) for probe, label in options if not label and probe not in measured]
                    options = deque([*((probe, label) for probe, label in options if label),
                                     *((probe, None) for probe in measured), *alternatives])
        except (ValueError, OSError, KeyError, IndexError, subprocess.SubprocessError) as error:
            row.update(status="failed", error=str(error))
        row["wall_seconds"] = time.monotonic() - started
        arm["trials"].append(row)
        stock = arm["trials"][0]
        if binary_label and row.get("input_manifest_sha256") and stock.get("input_manifest_sha256"):
            row["same_native_inputs"] = row["input_manifest_sha256"] == stock["input_manifest_sha256"]
            row["same_output_bytes"] = row["sha256"] == stock["sha256"]
        param_trials = [item for item in arm["trials"] if not item["binary_variant"]]
        if comparison := atomic_comparison(arm["engine"], param_trials, "stock"):
            arm["atomic_comparison"] = comparison
        comparable = [(grade, item["id"]) for item in param_trials if (grade := comparable_grade(
                      arm["trials"][0], item)) is not None and grade >= GRADES["good"]]
        if comparable:
            arm["native_choice"] = min(comparable, key=lambda pair: (-pair[0], pair[1] != "stock", pair[1]))[1]
        if "radius_refinement" not in arm and (refinement := refine_radius(arm["trials"])):
            arm["radius_refinement"] = refinement
            options.appendleft((refinement["options"], None))
        if options:
            state.append((arm, options))
        attempts += 1
        design.write_json(path, report)
        print(arm["engine"], arm["family"], row["id"], row["status"], flush=True)
    print(f"Native-screen report: {path}")
    return 0 if any(row["status"] == "generated" for arm in arms for row in arm["trials"]) else 2
