"""Discover, produce and screen native potentials using installed atomic codes."""
from collections import deque
import copy
from dataclasses import asdict
import json
import math
import os
from pathlib import Path
import re
import shlex
import shutil
import subprocess
from tempfile import mkdtemp
import time

from pf_native_diagnostics import REJECTED_GHOSTS, atomic_comparison, ghost_diagnostic, native_diagnostics
from pf_control_transfer import map_roles
from pf_joint_search import (
    Axis, NUMBER, best_measured, catalogue, comparison_allowance, incumbent, next_trial, numeric,
    plateau_score, trial_valence,
)
from pf_cutoff_reference import measure, upf_identity
import pf_consumer as consumer_adapter
import pf_discover
import pf_material_search as material
from pf_search_policy import (
    candidate_cost, pareto_cohorts, rank_tuple, resolution_stop_reason, trial_reward, validate_selection,
)

FORMATS = {"fhi98pp": "cpi", "gth": "gth", "adpack": "openmx"}
BIN_ENV = {"ld1": "LD1_BIN", "oncvpsp": "ONCVPSP_BIN", "uspp": "USPP_BIN", "fhi98pp": "FHI98PP_BIN",
           "opium": "OPIUM_BIN", "gth": "GTH_BIN", "atompaw": "ATOMPAW_BIN", "ape": "APE_BIN",
           "adpack": "ADPACK_BIN"}
COMPANION = {"fhi98pp": "pslp.x", "gth": "atom.x", "uspp": "reform.x"}
GRADES = {"poor": 0, "marginal": 1, "good": 2, "excellent": 3}
CHANNELS = "spdfg"
_UNRECOVERABLE_MARKERS = (
    "has no working gga path",
    "has no validated spin-orbit output",
    "does not generate ",
    "is unbound -- ape",
)
_PARKED_OPT_STATES = {"unsupported", "valence mismatch", "converged", "exhausted"}


def _unrecoverable_arm_reason(row):
    if row.get("status") == "generated":
        return None
    text = str(row.get("error") or "")
    low = text.lower()
    if any(marker in low for marker in _UNRECOVERABLE_MARKERS):
        return text.splitlines()[0][:140]
    return None


def _format_duration(seconds):
    sec = max(0, int(round(seconds)))
    if sec < 60:
        return f"{sec}s"
    mins, s = divmod(sec, 60)
    if mins < 60:
        return f"{mins}m{s:02d}s"
    hrs, m = divmod(mins, 60)
    return f"{hrs}h{m:02d}m"


def _arm_best_error(arm):
    errs = [
        t["material_training"]["error"]
        for t in arm.get("trials", [])
        if isinstance((t.get("material_training") or {}).get("error"), (int, float))
    ]
    return min(errs) if errs else None


def _format_progress_line(attempts, limit, arms, elapsed_s, deadline, stop_on_pass):
    head = f"[{attempts}/{limit} | {100.0 * attempts / limit:.1f}%]" if limit else f"[{attempts}]"
    parts = []
    for arm in arms:
        n = len(arm.get("trials", []))
        state_lbl = (arm.get("optimization") or {}).get("state", "")
        best = _arm_best_error(arm)
        if state_lbl in _PARKED_OPT_STATES:
            parts.append(f"{arm['engine']}:parked({n})")
        elif best is not None:
            parts.append(f"{arm['engine']}:{n}(best {best:.2f}x tol)")
        else:
            ok = sum(1 for t in arm.get("trials", []) if t.get("status") == "generated")
            parts.append(f"{arm['engine']}:{n}({ok}ok)")
    tail = [f"elapsed {_format_duration(elapsed_s)}"]
    if deadline is not None:
        tail.append(f"rem_budget {_format_duration(deadline - time.monotonic())}")
    elif limit and attempts > 0:
        rem = max(0, limit - attempts)
        eta = (elapsed_s / attempts) * rem
        tail.append(f"ETA(cap) ~{_format_duration(eta)}")
    if stop_on_pass:
        tail.append("until-pass")
    return f"{head} " + " ".join(parts) + " | " + " | ".join(tail)


def _format_summary_table(arms):
    lines = [
        f"{'ENGINE/FAM':12s} {'PROFILE':16s} {'TRIALS':6s} {'STATE':18s} {'BEST/TOL':12s} {'Z_VAL':6s} DETAIL",
        "-" * 96,
    ]
    for arm in arms:
        name = f"{arm['engine']}/{arm['family']}"
        prof = str(arm.get("profile") or "-")[:16]
        trials = arm.get("trials") or []
        opt = arm.get("optimization") or {}
        st = str(opt.get("state") or "-")[:18]
        best = _arm_best_error(arm)
        best_s = f"{best:.3f}x" if best is not None else "-"
        zvals = [t.get("valence_electrons") for t in trials if t.get("valence_electrons") is not None]
        zv_s = f"{zvals[0]:g}" if zvals else "-"
        sel = arm.get("material_selection") or {}
        if sel.get("audit", {}).get("passes"):
            detail = f"QUALIFIED ({sel.get('id')})"
        elif opt.get("stopped_by"):
            detail = str(opt["stopped_by"])[:48]
        else:
            detail = ""
        lines.append(f"{name:12s} {prof:16s} {len(trials):<6d} {st:18s} {best_s:12s} {zv_s:6s} {detail}")
    return "\n".join(lines)


def source_build_settings(env, engines):
    keys = ["PF_BUILD_OPT_LEVEL"]
    if "opium" in engines:
        keys.extend(("PF_OPIUM_MAXIT", "PF_OPIUM_PSEUDO_MIXING"))
    if "adpack" in engines:
        keys.append("PF_ADPACK_SRC_OVERRIDE")
    return {key: env[key] for key in keys if env.get(key)}


def native_args(root, target, candidate, output, options):
    engine = candidate["engine"]
    command = [str(root / "pseudoforge"), "generate", "-e", target["element"], "-x", target["xc"],
               "-r", target["relativity"], "-t", candidate["family"], "-p", candidate["profile"],
               "--engine", engine, "--format", candidate["format"], "--source", "local",
               "--no-autofix", "-j", "1"]
    if engine == "gth" and not candidate.get("exact_native"):
        command += ["--refit", "--refit-cycles", "40"]
    if "params" in candidate:
        command += ["--params", candidate["params"]]
    return [*command, *options, "-o", str(output)]


def discover(design, target, families, engines, output, check_stop, overrides=None, native_inputs=None,
             profile_preference="auto", strict_engines=False):
    registry = design.local_catalog("/api/engines")
    profiles = design.local_catalog("/api/profiles")
    overrides = overrides or {}
    native_inputs = native_inputs or {}
    requested = overrides.keys() | native_inputs.keys()
    unknown = (set(engines or ()) | requested) - {engine["id"] for engine in registry}
    if unknown:
        raise ValueError("unknown engines: " + ", ".join(sorted(unknown)))
    if engines and requested - set(engines):
        raise ValueError("fixed controls or native inputs refer to engines outside --engines")
    arms, refused = [], []
    for engine in registry:
        name = engine["id"]
        if engines and name not in engines:
            continue
        supported_fams = engine["families"].split()
        for family in families:
            check_stop()
            arm = {"engine": name, "family": family, "format": FORMATS.get(name, "upf")}
            if family not in supported_fams:
                refused.append({
                    **arm,
                    "reason": f"does not generate {family} (supports: {', '.join(supported_fams)})",
                })
                continue
            if name in native_inputs:
                arm["params"] = str(output / native_inputs[name]["directory"])
            fixed = overrides.get(name, {}).get("options", {})
            if fixed:
                arm["fixed_options"] = fixed
            if target["relativity"] == "full" and name == "gth":
                refused.append({**arm, "reason": "GTH fitting/export route has no validated spin-orbit output"})
                continue
            reason = "generator executable unavailable"
            preview = None
            if engine["available"]:
                candidates = pf_discover.candidate_profiles(
                    engine, profiles, family, target["xc"], target["relativity"],
                    preference=profile_preference,
                )
                if not candidates:
                    reason = (
                        f"no published library profile for {target['element']}/{family}/{target['xc']}/{target['relativity']}"
                        if profile_preference == "library"
                        else f"no matching profile for {family}/{target['xc']}/{target['relativity']}"
                    )
                for profile in candidates:
                    arm["profile"] = profile
                    command = native_args(design.ROOT, target, arm, output / "unused", design.option_args(fixed))
                    reason = design.command_refusal(command)
                    if reason is None:
                        preview = output / "preflight" / f"{name}-{family}-{profile}"
                        preview.parent.mkdir(parents=True, exist_ok=True)
                        log = preview.with_name(preview.name + ".log")
                        try:
                            design.execute([*command[:-1], str(preview), "--dry-run"], design.ROOT,
                                           log, dict(os.environ), 90, check_stop=check_stop)
                        except (ValueError, OSError) as error:
                            preview = None
                            reason = str(error)
                            if log.is_file():
                                detail = next((line for line in reversed(log.read_text(errors="replace").splitlines())
                                               if line.startswith(("ERROR ", "WARN "))), None)
                                if detail:
                                    reason = f"{detail.split(maxsplit=1)[1]} ({reason})"
                        else:
                            if name == "adpack":
                                deck = preview / "inputs" / f"{target['element']}.adpack.inp"
                                native = re.search(r"(?im)^\s*eq\.type\s+(\S+)", deck.read_text()) if deck.is_file() else None
                                wanted = {"full": "dirac", "scalar": "sdirac", "nonrel": "sch"}[target["relativity"]]
                                if not native or native[1].lower() != wanted:
                                    preview = None
                                    reason = f"ADPACK input solver ({native[1] if native else 'missing'}) does not match requested relativity ({target['relativity']} -> {wanted})"
                                    continue
                            break
            if reason:
                refused.append({**arm, "reason": reason})
                continue
            arm["variants"] = design.automatic_probes(
                name, family, {}, [0.96, 1.04],
                radius=any(c["key"] == "rcut_scale" and c["mode"] == "native" for c in engine["controls"]))
            if name == "gth":
                arm["variants"].sort(key=lambda probe: ("engine_options" not in probe, len(probe)))
            if reason is None and preview is not None:
                arm["stock_preview"] = str(preview.relative_to(output))
            arms.append(arm)
    if strict_engines and engines:
        eligible_engs = {arm["engine"] for arm in arms}
        bad_req = [e for e in dict.fromkeys(engines) if e not in eligible_engs]
        if bad_req:
            alt_info = pf_discover.discover_engines(
                design, target, families=families, dry_run_checks=False,
                profile_preference=profile_preference, check_stop=check_stop,
            )
            alts = [e for e in alt_info["compatible_engines"] if e not in bad_req]
            alt_text = ", ".join(alts) if alts else "(none)"
            details = []
            for e in bad_req:
                reasons = [r["reason"] for r in refused if r["engine"] == e and r.get("reason")]
                details.append(f"{e}: {'; '.join(dict.fromkeys(reasons)) or 'incompatible'}")
            raise ValueError(
                "requested engine(s) incompatible with "
                f"{target['element']}/{target['xc']}/{target['relativity']}/{'+'.join(families)}: "
                + "; ".join(details)
                + f". Compatible alternatives: {alt_text}. "
                + "Run 'pseudoforge design --discover-engines' with the same target to inspect all 9 engines."
            )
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


def native_valence(arm, target, potential):
    """Read a comparable charge from the generated native representation."""
    fmt = arm["format"]
    if fmt == "upf":
        return upf_identity(potential, target, arm["family"])
    text = potential.read_text(errors="replace")
    if fmt == "cpi":
        return numeric(text.split()[0])
    if fmt == "gth":
        return sum(map(int, text.splitlines()[1].split()))
    value = re.search(r"(?im)^\s*valence\.electron\s+(" + NUMBER + ")", text)
    return numeric(value[1]) if value else None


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
    build_root = output / "source-builds" / engine
    build_root.mkdir(parents=True, exist_ok=True)
    workspace = Path(mkdtemp(prefix="build-", dir=build_root))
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


def archive_native_inputs(design, specifications, output, folder="native-inputs"):
    inputs = {}
    for specification in specifications:
        name, separator, path = specification.partition("=")
        if not separator or not re.fullmatch(r"[a-z][a-z0-9]*", name) or not path or name in inputs:
            raise ValueError("native input options require a distinct ENGINE=DIR for each engine")
        source = Path(path).resolve(strict=True)
        target = output / folder / name
        if target.is_relative_to(source):
            raise ValueError("use a search output outside supplied native input directories")
        files = design.native_files(source)
        if not files:
            raise ValueError(f"{name}: native input directory has no files")
        hashes = {}
        for path in files:
            relative = path.relative_to(source)
            checksum = design.digest(path)
            destination = target / relative
            destination.parent.mkdir(exist_ok=True, parents=True)
            shutil.copyfile(path, destination)
            if design.digest(destination) != checksum:
                raise ValueError(f"{name}: {relative} changed during snapshot")
            hashes[str(relative)] = checksum
        design.sync_evidence(design.native_files(target), output)
        inputs[name] = {"directory": str(target.relative_to(output)), "hashes": hashes}
    return inputs


def _apply_opt(arm, snapshot):
    if snapshot is None:
        arm.pop("optimization", None)
    else:
        arm["optimization"] = snapshot


def _arm_key(arm):
    return f"{arm['engine']}/{arm['family']}"


def _save_report(design, path, report):
    report["outcome"] = design.outcome(report)
    design.write_json(path, report)


def _serialize_scheduler(state, parked, attempts):
    return {
        "order": [[arm["engine"], arm["family"]] for arm, _ in state],
        "queued": {_arm_key(arm): [[opts, label] for opts, label in opts_q] for arm, opts_q in state},
        "parked": [[arm["engine"], arm["family"]] for arm, _ in parked],
        "parked_queued": {_arm_key(arm): [[opts, label] for opts, label in opts_q] for arm, opts_q in parked},
        "attempts": attempts,
    }


def _restore_scheduler(arms, sched):
    by_pair = {(arm["engine"], arm["family"]): arm for arm in arms}
    state = deque()
    for eng, fam in sched.get("order", ()):
        arm = by_pair[(eng, fam)]
        opts = deque((opts, label) for opts, label in sched.get("queued", {}).get(f"{eng}/{fam}", ()))
        state.append((arm, opts))
    parked = []
    for eng, fam in sched.get("parked", ()):
        arm = by_pair[(eng, fam)]
        opts = deque((opts, label) for opts, label in sched.get("parked_queued", {}).get(f"{eng}/{fam}", ()))
        parked.append((arm, opts))
    return state, parked, int(sched.get("attempts", 0))


def _parse_consumer_overrides(spec):
    if not spec:
        return {}
    tokens = []
    items = spec if isinstance(spec, (list, tuple)) else [spec]
    for item in items:
        if item:
            tokens.extend(str(item).split(","))
    mapping = {}
    for token in tokens:
        tok = token.strip()
        if not tok:
            continue
        if "=" in tok:
            key, val = tok.split("=", 1)
            vclean = val.strip()
            mapping[key.strip().lower()] = vclean if "/" in vclean else vclean.lower()
        else:
            mapping["*"] = tok if "/" in tok else tok.lower()
    return mapping


def _infer_consumer_from_path(fmt, chosen):
    low = Path(chosen).name.lower()
    if "openmx" in low or fmt == "openmx":
        return "openmx"
    if "cp2k" in low or fmt == "cp2k":
        return "cp2k"
    if "abinit" in low or fmt in {"cpi", "gth"}:
        return "abinit"
    return consumer_adapter.consumer_for_format(fmt)


def _resolve_consumer_for_fmt(design, fmt, chosen, pw, pao_dir=None, cp2k_basis=None):
    if fmt == "upf":
        return {"consumer": "qe", "available": bool(pw), "path": pw,
                "sha256": design.digest(pw) if pw and Path(pw).is_file() else None}
    explicit_bin = None
    canonical = chosen
    if chosen and ("/" in str(chosen) or Path(str(chosen)).is_file()):
        explicit_bin = str(chosen)
        canonical = _infer_consumer_from_path(fmt, explicit_bin)
    if canonical == "abinit":
        try:
            exe = consumer_adapter.resolve_consumer_binary("abinit", explicit_bin)
            return {"consumer": "abinit", "available": True, "path": str(exe), "sha256": design.digest(exe)}
        except consumer_adapter.ConsumerFailure as err:
            return {"consumer": "abinit", "available": False, "path": None, "sha256": None, "reason": err.reason}
    if canonical == "cp2k":
        try:
            exe = consumer_adapter.resolve_consumer_binary("cp2k", explicit_bin)
            basis = consumer_adapter.detect_cp2k_basis(cp2k_basis)
            return {"consumer": "cp2k", "available": True, "path": str(exe), "sha256": design.digest(exe),
                    "basis": str(basis), "basis_sha256": design.digest(basis)}
        except consumer_adapter.ConsumerFailure as err:
            return {"consumer": "cp2k", "available": False, "path": None, "sha256": None, "reason": err.reason}
    if canonical == "openmx":
        try:
            exe = consumer_adapter.resolve_consumer_binary("openmx", explicit_bin)
            pdir = consumer_adapter.resolve_pao_dir(pao_dir)
            return {"consumer": "openmx", "available": True, "path": str(exe), "sha256": design.digest(exe),
                    "pao_dir": str(pdir)}
        except consumer_adapter.ConsumerFailure as err:
            return {"consumer": "openmx", "available": False, "path": None, "sha256": None, "reason": err.reason}
    return {"consumer": chosen, "available": False, "path": None, "sha256": None,
            "reason": f"unsupported consumer {chosen!r} for format {fmt!r}"}


def _resolve_consumers(design, arms, args, pw):
    overrides = _parse_consumer_overrides(getattr(args, "consumer", None))
    pao_dir = getattr(args, "pao_dir", None)
    cp2k_basis = getattr(args, "cp2k_basis", None)
    formats = {arm["format"] for arm in arms}
    consumers = {}
    for fmt in sorted(formats):
        chosen = overrides.get(fmt) or overrides.get("*") or consumer_adapter.consumer_for_format(fmt)
        consumers[fmt] = _resolve_consumer_for_fmt(design, fmt, chosen, pw, pao_dir=pao_dir, cp2k_basis=cp2k_basis)
    return consumers


def _arm_consumer_ready(arm, consumers):
    return bool((consumers or {}).get(arm.get("format", "upf"), {}).get("available"))


def _native_execution_identity(design, target, arms, pw, env, consumers=None):
    base = design.execution_identity_for_engines([arm["engine"] for arm in arms], pw, env)
    if any(arm["engine"] == "oncvpsp" for arm in arms) and target["relativity"] in ("nonrel", "full"):
        alt_name = {"nonrel": "oncvpspnr.x", "full": "oncvpspr.x"}[target["relativity"]]
        base_entry = base["engine_binaries"].get("oncvpsp")
        if base_entry:
            alt_path = Path(base_entry["path"]).with_name(alt_name)
            base["engine_binaries"][f"oncvpsp:{target['relativity']}"] = (
                {"path": str(alt_path.resolve()), "sha256": design.digest(alt_path)}
                if alt_path.is_file() else None
            )
    variant_hashes = {}
    for arm in arms:
        for label, meta in (arm.get("binary_variants") or {}).items():
            variant_hashes[f"{arm['engine']}:{label}"] = {
                "path": meta["path"], "sha256": meta["sha256"],
            }
    base["binary_variants"] = variant_hashes
    if consumers:
        cbins = {}
        for fmt, meta in sorted(consumers.items()):
            if fmt == "upf":
                continue
            re_meta = _resolve_consumer_for_fmt(
                design, fmt, meta.get("consumer", "auto"), pw,
                pao_dir=meta.get("pao_dir"), cp2k_basis=meta.get("basis"),
            )
            cbins[fmt] = {"consumer": re_meta.get("consumer"), "path": re_meta.get("path"), "sha256": re_meta.get("sha256")}
        base["consumer_binaries"] = cbins
    return base


def _verify_resume_state(design, output, report, pw, env):
    checkpoint = report.get("checkpoint", {})
    if checkpoint.get("version") != 1:
        raise ValueError("this native-screen report has no resumable checkpoint")
    settings = report.get("source_build_settings")
    if settings is not None and settings != source_build_settings(env, report["requested_rebuilds"]):
        raise ValueError("isolated source build settings changed since the checkpoint")
    if mat_ref := report.get("material_reference"):
        design.verify_inputs(output / "material-inputs", mat_ref["input_hashes"])
    for kind in ("native_inputs", "manual_inputs"):
        for meta in (report.get(kind) or {}).values():
            design.verify_inputs(output / meta["directory"], meta["hashes"])
    for arm in report["arms"]:
        for row in arm.get("trials", ()):
            if row.get("status") == "generated" and row.get("output"):
                pot = output / row["output"]
                if not pot.is_file() or design.digest(pot) != row.get("sha256"):
                    raise ValueError(f"{_arm_key(arm)}/{row['id']}: checkpoint pseudopotential checksum mismatch")
        for label, meta in (arm.get("binary_variants") or {}).items():
            if not Path(meta["path"]).is_file() or design.digest(meta["path"]) != meta["sha256"]:
                raise ValueError(f"{arm['engine']}:{label}: binary variant changed since checkpoint")
    identity = _native_execution_identity(design, report["target"], report["arms"], pw, env, report.get("consumers"))
    if identity != checkpoint.get("execution"):
        raise ValueError("solver, generator, configuration or source changed since the checkpoint")
    if checkpoint.get("active"):
        design.recover_attempt(report)


def _exit_code(report):
    arms = report["arms"]
    if report.get("joint_search"):
        if report.get("material_reference"):
            return 0 if (report.get("material_recommendations") or report.get("overall_material_recommendation")) else 2
        selected = report.get("recommendations") or []
        finalists = report.get("native_finalists") or []
        return 0 if selected or finalists else 2
    return 0 if any(row["status"] == "generated" for arm in arms for row in arm["trials"]) else 2


def _pareto_summary(arms, selection):
    records = []
    for arm in arms:
        for row in arm.get("trials", []):
            if row.get("baseline_only") or row.get("status") != "generated" or not row.get("valence_compatible", True):
                continue
            mt = row.get("material_training")
            cc = row.get("cutoff_comparison")
            if isinstance(mt, dict) and mt.get("resolved"):
                records.append({
                    "id": row["id"],
                    "engine": arm["engine"],
                    "family": arm["family"],
                    "valence_electrons": row.get("valence_electrons"),
                    "consumer": mt.get("consumer") or "qe",
                    "format": mt.get("format") or arm["format"],
                    "passes": bool(mt.get("passes")),
                    "error": mt.get("error"),
                    "cost_seconds": candidate_cost(row, mt),
                    "metric": "material reference error",
                    "scope": "all-electron material benchmark",
                    "comparator_mode": "material_reference",
                    "options": row.get("options"),
                })
            elif isinstance(cc, dict) and cc.get("resolved"):
                records.append({
                    "id": row["id"],
                    "engine": arm["engine"],
                    "family": arm["family"],
                    "valence_electrons": cc.get("valence_electrons", row.get("valence_electrons")),
                    "consumer": "qe",
                    "format": arm["format"],
                    "passes": bool(cc.get("passes")),
                    "error": cc.get("error_Ry_atom"),
                    "cost_seconds": candidate_cost(row, cc),
                    "metric": "QE cutoff error",
                    "scope": cc.get("scope"),
                    "comparator_mode": "cutoff",
                    "options": row.get("options"),
                })
            elif arm["engine"] == "gth" and row.get("native", {}).get("transferability") in ("excellent", "good"):
                val = row.get("native", {}).get("max_dE_Ry")
                if val is not None:
                    try:
                        err = numeric(val)
                    except (ValueError, TypeError):
                        err = None
                    if err is not None:
                        records.append({
                            "id": row["id"],
                            "engine": arm["engine"],
                            "family": arm["family"],
                            "valence_electrons": row.get("valence_electrons"),
                            "consumer": "native",
                            "format": arm["format"],
                            "passes": True,
                            "error": err,
                            "cost_seconds": candidate_cost(row),
                            "metric": "GTH occupied-state fit residual",
                            "scope": "GTH atomic fit residual",
                            "comparator_mode": "native",
                            "options": row.get("options"),
                        })
    return pareto_cohorts(records, selection=selection)


def _arm_ucb_priority(arm, total_trials, selection):
    """Rank active arms via unified reward, near-threshold boundary potential, and UCB exploration."""
    trials = arm.get("trials") or []
    n = len(trials)
    if n == 0:
        return (1, float("inf"))
    baseline = trials[0]
    engine = arm["engine"]
    rewards = []
    min_err = None
    costs = []
    fails = 0
    for row in trials:
        if row.get("status") != "generated":
            fails += 1
            rewards.append(0.0)
            continue
        sc = plateau_score(engine, baseline, row)
        if sc and math.isfinite(sc[1]):
            err = float(sc[1])
            rewards.append(trial_reward(bool(sc[2]), err))
            min_err = err if min_err is None else min(min_err, err)
        else:
            rewards.append(0.0)
        cst = candidate_cost(row)
        if cst > 0:
            costs.append(cst)
    best_r = max(rewards, default=0.0)
    mean_r = sum(rewards) / max(1, len(rewards))
    exploit = 0.7 * best_r + 0.3 * mean_r
    boundary = 0.22 * max(0.0, 1.35 - min_err) if (min_err is not None and selection != "cost") else 0.0
    explore = 0.35 * math.sqrt(math.log(max(2, total_trials)) / max(1, n))
    fail_pen = 0.35 * (fails / max(1, n))
    raw = exploit + boundary + explore - fail_pen
    if selection == "cost" and costs:
        med = sorted(costs)[len(costs) // 2]
        raw = raw / max(0.25, math.sqrt(med))
    return (0, raw)


def _pop_next_arm(state, selection, joint):
    """Cover every active arm before concentrating on the most promising trials."""
    if not joint or len(state) <= 1:
        return state.popleft()
    def pop_match(predicate):
        for index, (arm, opts) in enumerate(state):
            if not predicate(arm, opts):
                continue
            state.rotate(-index)
            chosen = state.popleft()
            state.rotate(index)
            return chosen
        return None

    if chosen := pop_match(lambda _, opts: bool(opts)):
        return chosen
    if chosen := pop_match(lambda arm, _: len(arm.get("trials", [])) < 3):
        return chosen
    total_trials = sum(len(arm.get("trials") or []) for arm, _ in state)
    items = list(state)
    eligible = range(len(items))
    if not any(score[2] for arm, _ in state for row in arm["trials"]
               if (score := plateau_score(arm["engine"], arm["trials"][0], row))):
        fewest = min(len(arm["trials"]) for arm, _ in items)
        eligible = [index for index, (arm, _) in enumerate(items) if len(arm["trials"]) == fewest]
    best_idx = max(
        eligible,
        key=lambda i: (_arm_ucb_priority(items[i][0], total_trials, selection), -i),
    )
    chosen = items.pop(best_idx)
    state.clear()
    state.extend(items)
    return chosen


def _extend_training(report, extra_trials, extra_hours):
    checkpoint = report["checkpoint"]
    phase = checkpoint["phase"]
    if not report["joint_search"] or report.get("stocks_only"):
        raise ValueError("budget extension requires a parameter search")
    if any((arm.get("material_selection") or {}).get("id") for arm in report["arms"]) or report.get("qualification"):
        raise ValueError("this run has locked an independent audit; continuing training requires a fresh audit split")
    if phase == "complete" and report.get("stop_reason") not in ("trial limit reached", "time budget reached"):
        raise ValueError("the available search neighborhoods are exhausted; use a different starting recipe or search space")
    if phase not in ("training", "complete"):
        raise ValueError("budget extension applies during training or after a budget-limited search")
    scheduler = checkpoint["scheduler"]
    if not scheduler["order"]:
        raise ValueError("there are no queued training proposals to continue")
    limits = report["limits"]
    cap, hours = limits["max_trials"], limits["training_wall_hours"]
    if extra_trials is not None:
        if cap is None:
            raise ValueError("this search has no trial cap to extend")
        cap += extra_trials
    if extra_hours is not None:
        if hours is None:
            raise ValueError("this search has no time cap to extend")
        hours += extra_hours
        if not math.isfinite(hours * 3600):
            raise ValueError("the extended training budget must be finite")
    if cap is not None and cap <= scheduler["attempts"]:
        raise ValueError("the trial limit is exhausted; include --extend-trials")
    if hours is not None and hours * 3600 <= report["resource_accounting"]["training_active_wall_seconds"]:
        raise ValueError("the time budget is exhausted; include --extend-hours")
    updated = {"max_trials": cap, "training_wall_hours": hours}
    report.setdefault("budget_extensions", []).append({"after_attempts": scheduler["attempts"],
                                                       "previous": limits, "updated": updated})
    report["limits"] = updated
    checkpoint["phase"] = "training"
    report.pop("stop_reason", None)
    for arm in report["arms"]:
        opt = arm.get("optimization") or {}
        if opt.get("state") == "budget limited":
            opt["state"] = "searching"
            opt.setdefault("level", 0)
            opt.pop("stopped_by", None)
            opt.pop("resolution_stop", None)
        if (arm.get("material_selection") or {}).get("state") == "no finalist passed qualification":
            arm.pop("material_selection")
    return cap, hours


def run(design, args, output, settings, check_stop):
    path = output / "native-screen.json"
    cores = design.resolve_design_cores(args) if hasattr(design, "resolve_design_cores") else 1
    omp_threads = design.resolve_omp_threads(cores) if hasattr(design, "resolve_omp_threads") else cores
    env = dict(os.environ, OMP_NUM_THREADS="1", OPENBLAS_NUM_THREADS="1", MKL_NUM_THREADS="1")
    env.setdefault("OMPI_MCA_btl", "^uct")
    solver_env = dict(env, OMP_NUM_THREADS=str(omp_threads), PF_QE_CORES=str(cores))
    if omp_threads > 1 and not getattr(args, "plan", False):
        print(f"Using {cores} CPU core(s) for Elk/DFT solvers (OMP_NUM_THREADS={omp_threads}; QE uses MPI -nk pooling when mpirun is available; atomic generators stay single-threaded).", flush=True)
    if cores > omp_threads and not getattr(args, "plan", False):
        print(f"Note: OMP_THREADS={omp_threads} caps DESIGN_CORES={cores}; set OMP_THREADS=auto in Settings or config to use all {cores} threads.", flush=True)
    setup_start = time.monotonic()
    setup_cpu = design.child_cpu_seconds()

    if getattr(args, "resume", False):
        if not path.is_file():
            raise ValueError(f"cannot resume: {path} does not exist")
        report = json.loads(path.read_text())
        if report.get("plan_only"):
            raise ValueError("cannot resume a --plan run")
        checkpoint = report.get("checkpoint", {})
        extra_trials, extra_hours = args.extend_trials, args.extend_hours
        extending = extra_trials is not None or extra_hours is not None
        if checkpoint.get("phase") == "complete" and not extending:
            print(f"Native-screen already complete: {path}")
            return _exit_code(report)
        target = report["target"]
        arms = report["arms"]
        refused = report["excluded"]
        joint = report["joint_search"]
        stocks_only = report.get("stocks_only", False)
        requested = report.get("requested_rebuilds", [])
        native_inputs = report.get("native_inputs", {})
        manual_inputs = report.get("manual_inputs", {})
        limit = report["limits"]["max_trials"]
        budget = report["limits"].get("training_wall_hours")
        patience = (report.get("plateau_policy") or {}).get("minimum_comparable_trials_per_arm", 1)
        tolerance = (report.get("plateau_policy") or {}).get("tolerance_fraction", .01)
        selection = validate_selection(report.get("selection_objective"), default="accuracy")
        stop_on_pass = bool(report.get("stop_on_pass", False))
        no_transfer = not report.get("transfer_enabled", True)
        solver_info = report.get("solver")
        pw = solver_info["path"] if solver_info else None
        if joint and solver_info and (not pw or not Path(pw).is_file()):
            raise ValueError(f"recorded QE executable is unavailable on resume: {pw}")
        variants = {arm["engine"]: dict(arm.get("binary_variants") or {}) for arm in arms}
        consumers = report.get("consumers") or {}
        _verify_resume_state(design, output, report, pw, env)
        if extending:
            limit, budget = _extend_training(report, extra_trials, extra_hours)
        protocol = None
        if mat_ref := report.get("material_reference"):
            protocol = design.load_protocol(output / mat_ref["protocol"])
        spaces = {
            (arm["engine"], arm["family"]): {
                name: Axis(
                    axis["baseline"], axis.get("lower", 0), axis.get("upper", 0),
                    axis.get("step", 0), axis.get("integer", False), tuple(axis.get("choices", ())),
                    tier=axis.get("tier", "physics"), log_scale=axis.get("log_scale", False),
                )
                for name, axis in (arm.get("search_space") or {}).items()
            }
            for arm in arms
        }
        registered = {row["id"]: row for row in design.local_catalog("/api/engines")} if joint else {}
        state, parked, attempts = _restore_scheduler(arms, checkpoint["scheduler"])
        checkpoint["resume_count"] = checkpoint.get("resume_count", 0) + 1
        accounting = report.setdefault("resource_accounting", {})
        accounting["setup_wall_seconds"] = accounting.get("setup_wall_seconds", 0.0) + (time.monotonic() - setup_start)
        accounting["setup_cpu_seconds"] = accounting.get("setup_cpu_seconds", 0.0) + max(0.0, design.child_cpu_seconds() - setup_cpu)
        checkpoint["paused"] = False
        _save_report(design, path, report)
    else:
        if any(output.iterdir()):
            raise ValueError("output must be a new or empty directory")
        target = {"element": args.target.capitalize(), "xc": (args.xc or "pbe").lower(),
                  "relativity": args.rel or "scalar"}
        if args.joint_search:
            found = next((row for row in design.local_catalog("/api/xc") if row["id"] == target["xc"]), None)
            if not found or found["status"] == "proxy":
                raise ValueError("joint search requires a native XC identifier")
            if args.valence is not None:
                target["valence_electrons"] = design.finite(args.valence, "valence count", positive=True)
        elements = {row["symbol"] for row in design.local_catalog("/api/elements")}
        if target["element"] not in elements:
            raise ValueError(f"unknown element: {target['element']}")
        families = settings.get("families", ["nc", "us", "paw"])
        if not families or len(set(families)) != len(families) or set(families) - {"nc", "us", "paw"}:
            raise ValueError("choose distinct families from nc,us,paw")
        overrides = {}
        design.portfolio_controls(overrides, args.fixed_native, ())
        native_inputs = archive_native_inputs(design, args.native_input, output)
        manual_inputs = archive_native_inputs(design, args.compare_native, output, "manual-inputs")
        libraries_only = bool(getattr(args, "libraries_only", False))
        profile_preference = "library" if libraries_only else "auto"
        arms, refused = discover(
            design, target, families, settings.get("engines"), output, check_stop,
            overrides["overrides"], native_inputs,
            profile_preference=profile_preference,
            strict_engines=bool(settings.get("engines")),
        )
        print(pf_discover.format_selection_summary(
            target, families, arms, refused,
            requested_engines=settings.get("engines"),
            libraries_only=libraries_only,
        ), flush=True)
        if not arms:
            raise ValueError("no compatible native generator: " + "; ".join(
                f"{row['engine']}: {row['reason']}" for row in refused))
        if missing := manual_inputs.keys() - {arm["engine"] for arm in arms}:
            raise ValueError("no compatible stock recipe for manual comparison: " + ", ".join(sorted(missing)))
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
        joint = args.joint_search
        stocks_only = args.stocks_only
        no_transfer = args.no_native_transfer
        spaces = {}
        registered = {row["id"]: row for row in design.local_catalog("/api/engines")} if joint else {}
        if joint:
            for arm in arms:
                key = arm["engine"], arm["family"]
                try:
                    axes, held = arm_catalogue(arm, registered[key[0]], target, output / arm["stock_preview"])
                except (ValueError, OSError, IndexError) as error:
                    axes, held = {}, {}
                    arm["search_space_error"] = str(error)
                spaces[key] = axes
                arm["search_space"] = {name: asdict(axis) for name, axis in axes.items()}
                arm["held_controls"] = held
        limit = settings.get("max_trials", 600 if args.optimize else None)
        stop_on_pass = bool(getattr(args, "stop_on_pass", False))
        mandatory = len(arms) + sum(bool(arm["engine"] in manual_inputs or arm.get("fixed_options") or arm.get("params"))
                                    for arm in arms)
        if limit is not None and limit < mandatory:
            raise ValueError(f"max-trials must allow all {mandatory} stock and custom starting runs")
        selection = validate_selection(getattr(args, "selection", None), default="accuracy")
        report = {"version": 1, "mode": "native-screen", "target": target, "arms": arms,
                  "excluded": refused, "scope": "native atomic diagnostics within each engine/formulation",
                  "selection_objective": selection,
                  "plan_only": args.plan, "requested_rebuilds": requested, "joint_search": joint,
                  "native_inputs": native_inputs, "manual_inputs": manual_inputs, "stocks_only": stocks_only,
                  "stop_on_pass": stop_on_pass}
        if requested:
            report["source_build_settings"] = source_build_settings(env, requested)
        if joint:
            report["scope"] = "shared QE cutoff convergence where supported and engine-local native diagnostics elsewhere"
            report["transfer_paths"] = transfer_paths(spaces)
            report["transfer_enabled"] = not no_transfer
        patience = args.plateau_patience or 1
        tolerance = args.plateau_tolerance if args.plateau_tolerance is not None else .01
        if joint:
            report["plateau_policy"] = {"tolerance_fraction": tolerance, "minimum_comparable_trials_per_arm": patience}
        budget = None if args.no_time_limit else settings.get("training_core_hours", None if args.optimize else 0.12)
        if budget is not None:
            budget = design.finite(budget, "native wall budget", positive=True)
        report["limits"] = {"max_trials": limit, "training_wall_hours": budget}
        pw = shutil.which(args.pw or env.get("PW_BIN", "pw.x")) if joint else None
        if joint and not pw and not args.pw:
            pw = shutil.which(str(Path.home() / ".pseudoforge" / "bin" / "pw.x"))
        if joint and not pw and args.pw:
            raise ValueError(f"QE executable not found: {args.pw}")
        consumers = _resolve_consumers(design, arms, args, pw) if joint else {}
        if joint:
            report["consumers"] = consumers
            report["solver"] = {"path": pw, "sha256": design.digest(pw)} if pw else None
            if not pw and not any(meta.get("available") for meta in consumers.values()):
                report["comparison_unavailable"] = "pw.x is unavailable; native calculations have no shared cutoff score"
        protocol = None
        ref_wall = 0.0
        ref_cpu = 0.0
        if args.optimize:
            any_consumer = bool(pw) or any(meta.get("available") for meta in consumers.values())
            if any_consumer or args.plan:
                ref_t0 = time.monotonic()
                ref_c0 = design.child_cpu_seconds()
                try:
                    protocol, reference = material.prepare_reference(design, args, output, target, arms, settings, check_stop)
                    report["material_reference" if protocol else "material_reference_plan"] = reference
                except (ValueError, OSError) as error:
                    if args.material_reference or args.reference_source:
                        raise
                    report["material_reference_unavailable"] = str(error)
                finally:
                    ref_wall += time.monotonic() - ref_t0
                    ref_cpu += max(0.0, design.child_cpu_seconds() - ref_c0)
            elif args.material_reference or args.reference_source:
                raise ValueError("material comparison requires an available DFT consumer executable (QE, ABINIT, CP2K, or OpenMX)")
            else:
                report["material_reference_unavailable"] = "no DFT consumer executable is available"
            if report.get("material_reference_unavailable"):
                mr_status = pf_discover.material_reference_status(target, reference_cache=getattr(args, "reference_cache", None))
                report["material_reference_guidance"] = mr_status["recommended_action"]
                print(f"Material reference unavailable: {report['material_reference_unavailable']}", flush=True)
                print(f"Next step: {mr_status['recommended_action']}", flush=True)
            if protocol:
                non_upf = [fmt for fmt, meta in consumers.items() if fmt != "upf" and meta.get("available")]
                report["scope"] = (
                    "shared all-electron material benchmarks across QE and native consumers ("
                    + ", ".join(non_upf) + ")"
                    if non_upf
                    else "shared all-electron material benchmarks for matching UPFs, QE cutoff or matched native diagnostics for other candidates"
                )
        if args.plan or getattr(args, "protocol_out", None):
            mr_status = pf_discover.material_reference_status(target, reference_cache=getattr(args, "reference_cache", None))
            compat_engs = list(dict.fromkeys(arm["engine"] for arm in arms))
            incompat_engs = [r["engine"] for r in refused if r["engine"] not in compat_engs]
            incompat_engs = list(dict.fromkeys(incompat_engs))
            eng_rows = [
                {
                    "engine": arm["engine"],
                    "eligible": True,
                    "recommended_family": arm["family"],
                    "recommended_profile": arm["profile"],
                    "profile_kind": "auto" if arm["profile"] == "pseudoforge-auto" else "library",
                    "recommended_format": arm["format"],
                    "recommended_consumer": consumers.get(arm["format"], {}).get("consumer", pf_discover.DEFAULT_CONSUMER_FOR_FMT.get(arm["format"], "qe")),
                }
                for arm in arms
            ]
            disc_stub = {
                "target": target,
                "families": families,
                "engines": eng_rows,
                "compatible_engines": compat_engs,
                "incompatible_engines": incompat_engs,
                "selected_engines": compat_engs,
                "selection_reason": (
                    f"User requested {', '.join(settings['engines'])}."
                    if settings.get("engines")
                    else f"Auto-selected {len(compat_engs)} compatible engine(s)."
                ),
                "material_reference_status": mr_status,
            }
            guided_mode = (
                "stock" if stocks_only
                else "library" if libraries_only
                else "auto-plan" if args.plan and args.optimize
                else "native-run" if not args.optimize
                else "auto-run"
            )
            proto_path = Path(args.protocol_out) if getattr(args, "protocol_out", None) else (output / "protocol.json")
            guided = pf_discover.generate_guided_protocol(
                disc_stub,
                mode=guided_mode,
                selected_engines=compat_engs,
                budget_core_hours=budget,
                max_trials=limit,
                selection=selection,
                reference_source=getattr(args, "reference_source", None),
                transfer_native=not no_transfer,
                ecutwfc=getattr(args, "ecutwfc", None),
                ecutrho=getattr(args, "ecutrho", None),
                phases=[s.strip().lower() for s in args.phases.split(",")] if getattr(args, "phases", None) else None,
                fixed_native=list(getattr(args, "fixed_native", None) or ()),
                libraries_only=libraries_only,
                no_time_limit=bool(getattr(args, "no_time_limit", False)),
                stop_on_pass=stop_on_pass,
                pw_timeout=getattr(args, "pw_timeout", None),
                output_dir=str(output),
            )
            saved_proto = pf_discover.save_guided_protocol(guided, proto_path)
            report["generated_protocol"] = str(saved_proto)
            print(f"Generated protocol: {saved_proto}", flush=True)
        if args.plan:
            _save_report(design, path, report)
            print(f"Planned {len(arms)} native engine/formulation pairs: {path}")
            return 0
        report["rebuilds"] = {}
        state = deque()
        for arm in arms:
            labels = list(arm["binary_variants"])
            if arm["engine"] in requested:
                labels.append("rebuilt")
            options = deque([({}, None)])
            if arm.get("fixed_options") or arm.get("params"):
                options.append(({"starting_recipe": True}, None))
            options.extend(({}, label) for label in labels)
            if not joint and not stocks_only:
                options.extend((probe, None) for probe in arm["variants"])
            if arm["engine"] in manual_inputs:
                options.append(({"manual_input": True}, None))
            state.append((arm, options))
            arm["trials"] = []
        attempts = 0
        parked = []
        total_setup_wall = time.monotonic() - setup_start
        total_setup_cpu = max(0.0, design.child_cpu_seconds() - setup_cpu)
        report["resource_accounting"] = {
            "scope": "local elapsed time and OS CPU time for reaped child processes",
            "training_active_wall_seconds": 0.0,
            "training_trial_wall_seconds": 0.0,
            "training_trial_cpu_seconds": 0.0,
            "generation_wall_seconds": 0.0,
            "generation_cpu_seconds": 0.0,
            "material_assessment_wall_seconds": 0.0,
            "material_assessment_cpu_seconds": 0.0,
            "failure_wall_seconds": 0.0,
            "failure_cpu_seconds": 0.0,
            "qualifying_wall_seconds": 0.0,
            "qualifying_cpu_seconds": 0.0,
            "reference_wall_seconds": ref_wall,
            "reference_cpu_seconds": ref_cpu,
            "setup_wall_seconds": max(0.0, total_setup_wall - ref_wall),
            "setup_cpu_seconds": max(0.0, total_setup_cpu - ref_cpu),
            "cores": cores,
            "omp_threads": omp_threads,
        }
        report["checkpoint"] = {
            "version": 1,
            "phase": "training",
            "paused": False,
            "active": None,
            "resume_count": 0,
            "interruptions": [],
            "execution": _native_execution_identity(design, target, arms, pw, env, consumers),
            "scheduler": _serialize_scheduler(state, parked, attempts),
        }
        _save_report(design, path, report)

    checkpoint = report["checkpoint"]
    accounting = report["resource_accounting"]
    elapsed_before = accounting["training_active_wall_seconds"]
    train_started = time.monotonic()
    budget_seconds = None if budget is None else budget * 3600
    deadline = None if budget_seconds is None else train_started + max(0.0, budget_seconds - elapsed_before)

    def save_checkpoint(*, touch_training_clock=False):
        if touch_training_clock:
            accounting["training_active_wall_seconds"] = elapsed_before + (time.monotonic() - train_started)
        checkpoint["scheduler"] = _serialize_scheduler(state, parked, attempts)
        _save_report(design, path, report)

    try:
        while checkpoint["phase"] == "training" and state and (limit is None or attempts < limit) and (
                deadline is None or time.monotonic() < deadline):
            check_stop()
            arm, options = _pop_next_arm(state, selection, joint)
            pre_opt = copy.deepcopy(arm.get("optimization"))
            choice = None
            if options:
                variant, binary_label = options.popleft()
            else:
                choice = next_trial(arm, arms, spaces, transfer=not no_transfer,
                                    tolerance=tolerance, patience=patience, selection=selection,
                                    seed=settings.get("seed", 42),
                                    expected_valence=(protocol or target).get("valence_electrons"))
                if choice is None:
                    if not no_transfer:
                        parked.append((arm, options))
                    checkpoint["scheduler"] = _serialize_scheduler(state, parked, attempts)
                    save_checkpoint(touch_training_clock=True)
                    continue
                variant, values, decision = choice
                binary_label = decision["binary_variant"]
            post_opt = copy.deepcopy(arm.get("optimization"))
            next_id = len(arm["trials"])
            manual = variant.get("manual_input", False)
            seed = variant.get("starting_recipe", False)
            alt_profile = variant.get("alternative_profile")
            active_profile = alt_profile or arm.get("active_profile") or arm["profile"]
            default_comparator = next_id == 0 and bool(
                joint and (arm.get("fixed_options") or arm.get("params")))
            row_id = ("stock" if next_id == 0 else "auto-start" if alt_profile else "manual" if manual
                      else f"binary-{binary_label}" if binary_label and not choice
                      else "seed" if seed else f"probe-{next_id:02d}")
            if default_comparator or manual:
                variant_to_run = {}
            elif seed or alt_profile:
                variant_to_run = arm.get("fixed_options", {})
            else:
                variant_to_run = {**arm.get("fixed_options", {}), **variant} if not choice else variant

            # Keep report state pre-attempt until the trial commits or is paused cleanly.
            _apply_opt(arm, pre_opt)
            if not choice:
                rollback_opts = deque([(variant, binary_label), *options])
                state_before = deque([(arm, rollback_opts), *state])
            else:
                state_before = deque([(arm, options), *state])

            prior = [
                entry for entry in checkpoint["interruptions"]
                if entry.get("phase") == "training" and entry.get("engine") == arm["engine"]
                and entry.get("family") == arm["family"] and entry.get("id") == row_id
            ]
            rel_dir = (Path(f"{arm['engine']}-{arm['family']}", row_id) if not prior
                       else Path(".attempts", f"{arm['engine']}-{arm['family']}", row_id, str(len(prior) + 1)))
            project = output / rel_dir
            project.parent.mkdir(parents=True, exist_ok=True)
            log_path = project.with_name(project.name + ".log")

            checkpoint["active"] = design.active_attempt(
                row_id, rel_dir, "training", engine=arm["engine"], family=arm["family"], binary_label=binary_label,
            )
            saved_state_cur = state
            state = state_before
            save_checkpoint(touch_training_clock=True)
            state = saved_state_cur

            row = {"id": row_id, "profile": active_profile, "options": variant_to_run,
                   "binary_variant": binary_label, "project": str(rel_dir)}
            if protocol and _arm_consumer_ready(arm, consumers):
                row["material_training"] = {
                    "resolved": False,
                    "passes": False,
                    "consumer": consumers[arm["format"]]["consumer"],
                    "format": arm["format"],
                    "failure_stage": "generator_failed",
                }
            if choice:
                row.update(search_values=values, decision=decision)
            recipe = {**arm, "profile": active_profile}
            if default_comparator or alt_profile:
                recipe = {key: value for key, value in recipe.items() if key != "params"}
                if default_comparator:
                    row["baseline_only"] = True
            if manual:
                recipe = {**recipe, "params": str(output / manual_inputs[arm["engine"]]["directory"]),
                          "exact_native": True}
                row["native_input"] = manual_inputs[arm["engine"]]["directory"]
            command = native_args(design.ROOT, target, recipe, project, design.option_args(variant_to_run))
            started = time.monotonic()
            cpu_before = design.child_cpu_seconds()
            interrupted = None
            gen_wall = 0.0
            gen_cpu = 0.0
            mat_wall = 0.0
            mat_cpu = 0.0
            try:
                refusal = design.command_refusal(command)
                if refusal:
                    raise ValueError(refusal)
                engine = arm["engine"]
                if engine in native_inputs and not default_comparator:
                    design.verify_inputs(Path(arm["params"]), native_inputs[engine]["hashes"])
                if manual:
                    design.verify_inputs(Path(recipe["params"]), manual_inputs[engine]["hashes"])
                if binary_label:
                    if binary_label == "rebuilt" and engine in requested and engine not in report["rebuilds"]:
                        try:
                            binary = rebuild(design, engine, output, env, deadline, check_stop)
                            alternative = {"full": "oncvpspr.x", "nonrel": "oncvpspnr.x"}.get(target["relativity"])
                            if engine == "oncvpsp" and alternative:
                                binary = binary.with_name(alternative).resolve(strict=True)
                            variants[engine]["rebuilt"] = binary_identity(design, engine, binary)
                            for a in arms:
                                if a["engine"] == engine:
                                    a["binary_variants"]["rebuilt"] = variants[engine]["rebuilt"]
                            report["rebuilds"][engine] = {"status": "built", **variants[engine]["rebuilt"]}
                            checkpoint["execution"] = _native_execution_identity(design, target, arms, pw, env, consumers)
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
                gen_t0 = time.monotonic()
                gen_c0 = design.child_cpu_seconds()
                try:
                    design.execute(command, output, log_path, run_env, 600,
                                   deadline=deadline, check_stop=check_stop)
                finally:
                    gen_wall += time.monotonic() - gen_t0
                    gen_cpu += max(0.0, design.child_cpu_seconds() - gen_c0)
                native = json.loads((project / "reports/summary.json").read_text())["elements"][0]
                potential = project / "pseudos" / native["pseudopotential"]
                if native["status"] not in ("ok", "ok-warn") or not potential.is_file():
                    raise ValueError("generation did not produce a usable native file")
                if joint or arm["engine"] == "ape":
                    verdict = ghost_diagnostic(arm["engine"], project, target["element"], native.get("message") or "")
                    row["ghost_check"] = verdict
                    if verdict["status"] in REJECTED_GHOSTS or native.get("transferability") == "ghost":
                        rejected = potential.parent / "rejected" / potential.name
                        rejected.parent.mkdir(exist_ok=True)
                        potential.rename(rejected)
                        design.sync_evidence([rejected], output)
                        row["rejected_output"] = str(rejected.relative_to(output))
                        raise ValueError(f"{verdict['source']} detected a ghost state; candidate excluded from comparison")
                    if arm["engine"] == "ape" and verdict["status"] != "clear":
                        raise ValueError("APE native bound-ghost check did not establish a clear result")
                design.sync_evidence([potential, project / "reports/summary.json"], output)
                row.update(status="generated", native=native, output=str(potential.relative_to(output)),
                           sha256=design.digest(potential))
                try:
                    valence = native_valence(arm, target, potential)
                    if valence is not None and math.isfinite(valence) and valence > 0:
                        row["valence_electrons"] = valence
                except (ValueError, OSError, IndexError) as error:
                    row["valence_error"] = str(error)
                if "valence_electrons" in target:
                    row["valence_compatible"] = ("valence_electrons" in row and
                                                 math.isclose(row["valence_electrons"], target["valence_electrons"], abs_tol=1e-6))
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
                if protocol and _arm_consumer_ready(arm, consumers):
                    if material.eligible(protocol, row):
                        mat_t0 = time.monotonic()
                        mat_c0 = design.child_cpu_seconds()
                        try:
                            row["material_training"] = material.assess(
                                design, protocol, row, output, pw, solver_env, check_stop, "train",
                                deadline=deadline, arm=arm, consumers=consumers, target=target)
                        finally:
                            mat_wall += time.monotonic() - mat_t0
                            mat_cpu += max(0.0, design.child_cpu_seconds() - mat_c0)
                    elif reason_pair := material.ineligible_reason(protocol, row):
                        row["material_training"] = {
                            "resolved": False,
                            "passes": False,
                            "consumer": consumers[arm["format"]]["consumer"],
                            "format": arm["format"],
                            "failure_stage": reason_pair[0],
                            "failure_reason": reason_pair[1],
                        }
                elif (joint and pw and arm["format"] == "upf" and native.get("transferability") != "ghost"
                        and row.get("valence_compatible", True)):
                    row.pop("material_training", None)
                    mat_t0 = time.monotonic()
                    mat_c0 = design.child_cpu_seconds()
                    try:
                        row["cutoff_comparison"] = measure(design, pw, target, arm["family"], potential, project,
                                                           solver_env, deadline, check_stop)
                    except (ValueError, OSError) as error:
                        row["cutoff_error"] = str(error)
                    finally:
                        mat_wall += time.monotonic() - mat_t0
                        mat_cpu += max(0.0, design.child_cpu_seconds() - mat_c0)
                if joint and ((seed or (next_id == 0 and not default_comparator)) and engine == "fhi98pp" or alt_profile):
                    key = engine, arm["family"]
                    if alt_profile:
                        arm["active_profile"] = alt_profile
                        arm.pop("search_space_error", None)
                        arm["optimization"] = {"state": "searching", "sweeps": [], "level": 0, "center": row["id"]}
                    axes, held = arm_catalogue(recipe, registered[engine], target, project)
                    spaces[key] = axes
                    arm["search_space"] = {name: asdict(axis) for name, axis in axes.items()}
                    arm["held_controls"] = held
                    if alt_profile:
                        report["transfer_paths"] = transfer_paths(spaces)
                if not joint and not stocks_only and next_id == 0:
                    try:
                        measured = measured_probes(engine, target["element"], project)
                    except (ValueError, OSError) as error:
                        row["probe_derivation_error"] = str(error)
                        measured = []
                    if measured:
                        alternatives = [(probe, label) for probe, label in options if not label and probe not in measured]
                        options = deque([*((probe, label) for probe, label in options if label),
                                         *((probe, None) for probe in measured), *alternatives])
            except design.DesignInterrupted as error:
                interrupted = error
            except (ValueError, OSError, KeyError, IndexError, subprocess.SubprocessError) as error:
                detail = str(error)
                summary = project / "reports/summary.json"
                if summary.is_file():
                    try:
                        message = json.loads(summary.read_text())["elements"][0].get("message")
                    except (ValueError, OSError, KeyError, IndexError):
                        message = None
                    if message:
                        detail = f"{message} ({detail})"
                row.update(status="failed", error=detail)
                ghost = ghost_diagnostic(arm["engine"], project, target["element"], detail)
                if ghost["status"] in REJECTED_GHOSTS:
                    row["ghost_check"] = ghost
                    if "material_training" in row:
                        row["material_training"].update(failure_stage="atomic_precheck_failed", failure_reason=detail)
            trial_wall = time.monotonic() - started
            trial_cpu = max(0.0, design.child_cpu_seconds() - cpu_before)
            accounting["training_trial_wall_seconds"] += trial_wall
            accounting["training_trial_cpu_seconds"] += trial_cpu
            accounting["generation_wall_seconds"] = accounting.get("generation_wall_seconds", 0.0) + gen_wall
            accounting["generation_cpu_seconds"] = accounting.get("generation_cpu_seconds", 0.0) + gen_cpu
            accounting["material_assessment_wall_seconds"] = accounting.get("material_assessment_wall_seconds", 0.0) + mat_wall
            accounting["material_assessment_cpu_seconds"] = accounting.get("material_assessment_cpu_seconds", 0.0) + mat_cpu
            trial_failed = (row.get("status") != "generated") or (
                isinstance(row.get("material_training"), dict) and not row["material_training"].get("resolved", True)
            )
            if trial_failed:
                accounting["failure_wall_seconds"] = accounting.get("failure_wall_seconds", 0.0) + trial_wall
                accounting["failure_cpu_seconds"] = accounting.get("failure_cpu_seconds", 0.0) + trial_cpu
            active = checkpoint["active"]
            checkpoint["active"] = None
            if interrupted is not None:
                _apply_opt(arm, pre_opt)
                state = state_before
                checkpoint["paused"] = True
                checkpoint["interruptions"].append({
                    **active, "signal": interrupted.signum, "cpu_seconds": trial_cpu, "wall_seconds": trial_wall,
                })
                save_checkpoint(touch_training_clock=True)
                raise interrupted

            if prior:
                row["prior_interrupted_cpu_seconds"] = sum(entry["cpu_seconds"] or 0.0 for entry in prior)
            _apply_opt(arm, post_opt)
            manifest = project / "inputs.sha256"
            if manifest.is_file():
                row["input_manifest_sha256"] = design.digest(manifest)
            row["wall_seconds"] = trial_wall
            row["cpu_seconds"] = trial_cpu
            arm["trials"].append(row)
            stock = arm["trials"][0]
            binary_baseline = next((trial for trial in arm["trials"] if trial["id"] == "seed"), stock)
            if binary_label and not choice and row.get("input_manifest_sha256") and binary_baseline.get("input_manifest_sha256"):
                row["same_native_inputs"] = row["input_manifest_sha256"] == binary_baseline["input_manifest_sha256"]
                if row.get("sha256") and binary_baseline.get("sha256"):
                    row["same_output_bytes"] = row["sha256"] == binary_baseline["sha256"]
            if choice and decision["kind"] == "transfer":
                parent = next(prior_row for prior_row in arm["trials"] if prior_row["id"] == decision["parent"])
                decision["recipient_result"] = recipient_result(arm["engine"], stock, parent, row, tolerance)
            param_trials = [item for item in arm["trials"] if not item["binary_variant"]]
            if comparison := atomic_comparison(arm["engine"], param_trials, "stock"):
                arm["atomic_comparison"] = comparison
            comparable = [(grade, item["id"]) for item in param_trials if (grade := comparable_grade(
                          arm["trials"][0], item)) is not None and grade >= GRADES["good"]]
            if comparable:
                arm["native_choice"] = min(comparable, key=lambda pair: (-pair[0], pair[1] != "stock", pair[1]))[1]
            if not joint and not stocks_only and "radius_refinement" not in arm and (refinement := refine_radius(arm["trials"])):
                arm["radius_refinement"] = refinement
                options.appendleft((refinement["options"], None))
            park_reason = None
            park_state = None
            stock_val_mismatch = (stock.get("material_training") or {}).get("failure_stage") == "valence_mismatch"
            if joint and not stocks_only and next_id == 0:
                if unrec := _unrecoverable_arm_reason(row):
                    park_reason = unrec
                    park_state = "unsupported"
                elif (row.get("status") != "generated" or stock_val_mismatch) \
                        and not arm.get("params") and arm["profile"] != "pseudoforge-auto" \
                        and not arm.get("tried_auto_start"):
                    auto_cmd = native_args(
                        design.ROOT, target, {**arm, "profile": "pseudoforge-auto"},
                        output / "unused", design.option_args(arm.get("fixed_options", {})),
                    )
                    if design.command_refusal(auto_cmd) is None:
                        arm["tried_auto_start"] = True
                        options.appendleft(({"alternative_profile": "pseudoforge-auto"}, None))
                    elif protocol and stock_val_mismatch:
                        expected_z = protocol.get("valence_electrons")
                        park_reason = f"stock Z_val={stock.get('valence_electrons')} != protocol {expected_z} (no auto-start fallback)"
                        park_state = "valence mismatch"
                elif protocol and stock_val_mismatch:
                    expected_z = protocol.get("valence_electrons")
                    park_reason = f"stock Z_val={stock.get('valence_electrons')} != protocol {expected_z} (no auto-start fallback)"
                    park_state = "valence mismatch"
            elif joint and not stocks_only and alt_profile and protocol and stock_val_mismatch:
                alt_stage = (row.get("material_training") or {}).get("failure_stage")
                if row.get("status") != "generated" or alt_stage == "valence_mismatch":
                    expected_z = protocol.get("valence_electrons")
                    park_reason = f"stock Z_val={stock.get('valence_electrons')} != protocol {expected_z}; fallback failed ({alt_stage or row.get('status')})"
                    park_state = "valence mismatch"
            elif joint and not stocks_only and alt_profile and (unrec := _unrecoverable_arm_reason(row)):
                park_reason = unrec
                park_state = "unsupported"

            if park_reason:
                options.clear()
                opt_rec = arm.setdefault("optimization", {"sweeps": []})
                opt_rec["state"] = park_state
                opt_rec["stopped_by"] = park_reason
                print(f"  [PARK] {arm['engine']}/{arm['family']}: {park_reason} (skipping remaining probes)", flush=True)
            elif options or (joint and not stocks_only):
                state.append((arm, options))
            if parked:
                # A later donor improvement can reopen a completed recipient.
                state.extend(parked)
                parked.clear()
            attempts += 1
            save_checkpoint(touch_training_clock=True)
            elapsed_now = accounting["training_active_wall_seconds"]
            print(arm["engine"], arm["family"], row["id"], row["status"], flush=True)
            if not park_reason and len(arm["trials"]) >= 5:
                tail_trials = arm["trials"][-4:]
                if all(t.get("status") != "generated" and "ghost" in str(t.get("error") or "").lower() for t in tail_trials):
                    if not arm.get("_ghost_warned"):
                        arm["_ghost_warned"] = True
                        print(f"  [WARN] {arm['engine']}/{arm['family']}: 4 consecutive ghost/precheck failures; consider locking lloc or narrowing radii.", flush=True)
            print("  " + _format_progress_line(attempts, limit, arms, elapsed_now, deadline, stop_on_pass), flush=True)
            if (stop_on_pass and joint and protocol
                    and (row.get("material_training") or {}).get("passes")):
                save_qual = lambda: save_checkpoint(touch_training_clock=False)
                print(f"Checking qualification & audit early for {arm['engine']}/{arm['family']} {row['id']} (--stop-on-pass)...", flush=True)
                material.qualify(
                    design, protocol, output, [arm], report, pw, solver_env, check_stop, tolerance,
                    save_fn=save_qual, selection=selection,
                )
                sel = arm.get("material_selection") or {}
                if sel.get("audit", {}).get("passes"):
                    report["stop_reason"] = (
                        f"qualified candidate passed ({arm['engine']}/{arm['family']} {sel['id']}, --stop-on-pass)"
                    )
                    recommend(design, output, target, arms, report, pw, solver_env, check_stop, save_fn=save_qual, selection=selection)
                    report["pareto"] = _pareto_summary(arms, selection)
                    checkpoint["phase"] = "complete"
                    checkpoint["paused"] = False
                    checkpoint["active"] = None
                    save_checkpoint(touch_training_clock=True)
                    break
                if sel.get("state") == "no finalist passed qualification":
                    arm.pop("material_selection", None)
                    save_checkpoint(touch_training_clock=True)

        if checkpoint["phase"] == "training":
            if joint:
                report["transfer_paths"] = transfer_paths(spaces)
                report["stop_reason"] = ("stock recipes screened" if stocks_only and not state
                                         else "trial limit reached" if limit is not None and attempts >= limit
                                         else "time budget reached" if deadline is not None and time.monotonic() >= deadline
                                         else "all available neighborhoods screened")
                for arm in arms:
                    arm["attempted_controls"] = sorted({name for row in arm["trials"] for name in row.get("search_values", {})})
                    status = arm.setdefault("optimization", {"state": "stock only" if stocks_only else "waiting for stock",
                                                             "sweeps": []})
                    if status["state"] in ("waiting for stock", "searching"):
                        status["stopped_by"] = report["stop_reason"]
                        status["state"] = "budget limited"
                        sweeps = status.get("sweeps") or []
                        status["resolution_stop"] = resolution_stop_reason(
                            state="budget limited",
                            anchor_id=status.get("center"),
                            final_step=status.get("step"),
                            sweeps=sweeps,
                            axes=spaces.get((arm["engine"], arm["family"]), {}),
                            center_score=None,
                            tolerance=tolerance,
                            patience=patience,
                            evidence_count=0,
                            comparable_neighbors=sweeps[-1]["comparable"] if sweeps else 0,
                            total_neighbors=sweeps[-1]["neighbors"] if sweeps else 0,
                            stopped_by=report["stop_reason"],
                        )
                    if arm["trials"]:
                        stock = arm["trials"][0]
                        best = best_measured(arm, tolerance, selection=selection)
                        if best:
                            status.update(best_measured=best["id"], output=best["output"], options=best["options"],
                                          comparison_to_stock=recipient_result(arm["engine"], stock, stock, best, tolerance))
                checkpoint["phase"] = "qualifying"
            else:
                checkpoint["phase"] = "complete"
            save_checkpoint(touch_training_clock=True)

        if checkpoint["phase"] == "qualifying":
            save_qual = lambda: save_checkpoint(touch_training_clock=False)
            recommend(design, output, target, arms, report, pw, solver_env, check_stop, save_fn=save_qual, selection=selection)
            if protocol:
                material.qualify(
                    design, protocol, output, arms, report, pw, solver_env, check_stop, tolerance,
                    save_fn=save_qual, selection=selection,
                )
            report["pareto"] = _pareto_summary(arms, selection)
            checkpoint["phase"] = "complete"
            checkpoint["paused"] = False
            checkpoint["active"] = None
            save_checkpoint(touch_training_clock=False)
    except design.DesignInterrupted:
        if not checkpoint["paused"]:
            checkpoint["paused"] = True
            save_checkpoint(touch_training_clock=(checkpoint.get("phase") == "training"))
        print(f"Native-screen paused; resume with pseudoforge design --resume -o {shlex.quote(str(output))}",
              file=os.sys.stderr if hasattr(os, "sys") else __import__("sys").stderr)
        raise

    print(f"Native-screen report: {path}")
    print(_format_summary_table(arms), flush=True)
    if joint:
        if report.get("material_reference_unavailable"):
            print(f"Material reference unavailable: {report['material_reference_unavailable']}")
        if protocol:
            for candidate in report.get("verified_material_finalists", report["material_recommendations"]):
                print(f"Recommended after independent material audit: {output / candidate['output']}")
            if overall := report.get("overall_material_recommendation"):
                print(f"Overall material selection ({selection}): {overall['engine']}/{overall['family']} {output / overall['output']}")
            elif report.get("overall_selection_status") == "locked_winner_failed_audit":
                print("Overall material selection withheld: pre-audit top finalist failed audit (verified arm alternatives kept above).")
            if not report["material_recommendations"]:
                print("No locked candidate passed an independent material audit.")
        selected = report["recommendations"]
        for candidate in selected:
            print(f"Recommended for measured cutoff convergence: {output / candidate['output']}")
        for candidate in report["native_finalists"]:
            print(f"Best measured {candidate['engine']} native diagnostic: {output / candidate['output']}")
        if not protocol and not selected and not report["native_finalists"]:
            print("No candidate passed the available comparison checks.")
    return _exit_code(report)


def arm_catalogue(arm, engine, target, project):
    settings = arm.get("fixed_options", {})
    fixed = set(settings) - {"engine_options", "channel_radii"}
    fixed.update("native:" + entry.partition("=")[0] for entry in settings.get("engine_options", ()))
    for entry in settings.get("channel_radii", ()):
        channel, *fields = entry.split(":")
        fixed.add(f"radius:{channel}")
        if len(fields) == 2:
            fixed.add(f"augmentation:{channel}")
    if "grid" in fixed:
        fixed.update(("xmin", "dx", "rmax"))
    if "extra_projectors" in fixed:
        fixed.add("extra_projector")
    return catalogue(engine, arm["family"], target["element"], project, fixed)


def transfer_paths(spaces):
    return [{"from": "/".join(donor), "to": "/".join(recipient), "controls": controls}
            for recipient, axes in spaces.items() for donor, donor_axes in spaces.items()
            if (controls := map_roles(recipient, donor, axes, donor_axes))]


def recipient_result(engine, stock, parent, row, tolerance=.01):
    a, b = (plateau_score(engine, stock, trial) for trial in (parent, row))
    valence = trial_valence(row)
    if row["status"] != "generated":
        return {"status": "generation failed"}
    if not a or not b or a[0] != b[0] or valence is None or trial_valence(parent) != valence:
        return {"status": "unresolved"}
    difference = a[1] - b[1]
    allowance = comparison_allowance(b[0], parent, row, a[1], tolerance)
    status = "improved" if difference > allowance else "regressed" if difference < -allowance else "unresolved"
    return {"status": status, "metric": b[0], "before": a[1], "after": b[1], "allowance": allowance,
            "reduction_percent": 100 * difference / a[1] if a[1] else None}


def recommendation_order(trial, arm, selection="accuracy"):
    stock = arm["trials"][0]
    measured = trial["cutoff_comparison"]
    baseline = stock.get("cutoff_comparison", {})
    error = measured["error_Ry_atom"]
    cost = candidate_cost(trial, measured)
    if (trial is not stock and baseline.get("passes")
            and baseline["valence_electrons"] == measured["valence_electrons"]
            and error < baseline["error_Ry_atom"]
            and recipient_result(arm["engine"], stock, stock, trial)["status"] != "improved"):
        if selection == "accuracy":
            return baseline["error_Ry_atom"], 1
        return rank_tuple(baseline["error_Ry_atom"], cost, selection, trial.get("id", ""))
    if selection == "accuracy":
        return error, 0
    return rank_tuple(error, cost, selection, trial.get("id", ""))


def recommend(design, output, target, arms, report, pw, env, check_stop, *, save_fn=None, selection="accuracy"):
    validate_selection(selection)
    save = save_fn or (lambda: design.write_json(output / "native-screen.json", report))
    cohorts = {}
    qual_rows = report.setdefault("qualification", [])
    done_keys = {(entry["family"], entry["engine"], entry["id"]): entry for entry in qual_rows}
    if "native_finalists" not in report:
        report["native_finalists"] = []
        for arm in arms:
            if arm["format"] != "upf":
                best = incumbent([row for row in arm["trials"] if not row.get("baseline_only")], arm["engine"])
                comparison = arm.get("atomic_comparison")
                if best and (comparison or (arm["engine"] == "gth" and
                             best.get("native", {}).get("transferability") in ("excellent", "good"))):
                    report["native_finalists"].append({
                        "engine": arm["engine"], "family": arm["family"], "output": best["output"],
                        "options": best["options"], "sha256": best["sha256"],
                        "scope": comparison["metric"] if comparison else "GTH atomic fit residual",
                    })
    for arm in arms:
        for trial in arm["trials"]:
            score = trial.get("cutoff_comparison", {})
            if not trial.get("baseline_only") and score.get("passes") and (not trial["binary_variant"] or trial.get("search_values") or
                                      trial.get("same_native_inputs")):
                key = arm["family"], score["valence_electrons"]
                cohorts.setdefault(key, []).append((trial, arm))

    checkpoint = report.get("checkpoint")
    accounting = report.setdefault("resource_accounting", {}) if isinstance(checkpoint, dict) else {}
    recs = report["recommendations"] = []
    for (family, valence), candidates in sorted(cohorts.items()):
        candidates.sort(key=lambda entry: recommendation_order(*entry, selection=selection))
        for trial, arm in candidates[:3]:
            key = (family, arm["engine"], trial["id"])
            if key in done_keys:
                row = done_keys[key]
                if row["audit"]["passes"]:
                    recs.append(row)
                    break
                continue
            potential = output / trial["output"]
            row = {"id": trial["id"], "engine": arm["engine"], "family": family, "valence_electrons": valence,
                   "output": trial["output"], "sha256": trial["sha256"], "options": trial["options"],
                   "binary_variant": trial["binary_variant"], "binary": trial["binary"],
                   "comparison_to_stock": recipient_result(arm["engine"], arm["trials"][0], arm["trials"][0], trial),
                   "training": trial["cutoff_comparison"]}
            prior = [
                entry for entry in (checkpoint.get("interruptions", []) if isinstance(checkpoint, dict) else [])
                if entry.get("phase") == "qualifying" and entry.get("engine") == arm["engine"]
                and entry.get("family") == family and entry.get("id") == trial["id"] and entry.get("split") == "cutoff"
            ]
            audit_project = potential.parent.parent if not prior else (
                output / ".attempts" / f"{arm['engine']}-{family}" / trial["id"] / f"cutoff-{len(prior) + 1}"
            )
            audit_project.mkdir(parents=True, exist_ok=True)
            if isinstance(checkpoint, dict):
                checkpoint["active"] = design.active_attempt(
                    trial["id"], audit_project, "qualifying", engine=arm["engine"], family=family, split="cutoff",
                )
                save()
            t0 = time.monotonic()
            cpu0 = design.child_cpu_seconds()
            interrupted = None
            try:
                if design.digest(potential) != trial["sha256"]:
                    raise ValueError("candidate changed after training")
                row["audit"] = measure(design, pw, target, family, potential, audit_project,
                                       env, None, check_stop, audit=True)
            except design.DesignInterrupted as err:
                interrupted = err
            except (ValueError, OSError) as error:
                row["audit"] = {"passes": False, "error": str(error)}
            dt = time.monotonic() - t0
            dcpu = max(0.0, design.child_cpu_seconds() - cpu0)
            if isinstance(checkpoint, dict):
                accounting["qualifying_wall_seconds"] = accounting.get("qualifying_wall_seconds", 0.0) + dt
                accounting["qualifying_cpu_seconds"] = accounting.get("qualifying_cpu_seconds", 0.0) + dcpu
                active = checkpoint["active"]
                checkpoint["active"] = None
                if interrupted is not None:
                    checkpoint["paused"] = True
                    checkpoint["interruptions"].append({**active, "signal": interrupted.signum,
                                                        "cpu_seconds": dcpu, "wall_seconds": dt})
                    save()
                    raise interrupted
            qual_rows.append(row)
            if row["audit"]["passes"]:
                recs.append(row)
                save()
                break
            save()
