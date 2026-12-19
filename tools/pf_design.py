#!/usr/bin/env python3
"""Run a local pseudopotential search from an element or a reference protocol.

Generation stays in the Bash core. QE measures the same physical observables
for compatible candidates. Training freezes a choice or a shortlist.
Qualification may rank the shortlist, and a separate audit tests the locked
recommendation. Native screening runs atomic checks and source comparisons.
"""
from __future__ import annotations

import argparse
from contextlib import contextmanager
import fcntl
import hashlib
import itertools
import json
import math
import os
import platform
from collections import Counter, defaultdict, deque
from pathlib import Path
import random
import re
import resource
import shlex
import shutil
import signal
import statistics
import subprocess
import sys
from tempfile import TemporaryDirectory
import time

from pf_control_transfer import portable_control
from pf_search_policy import (
    pareto_frontier, rank_candidates, rank_tuple, trial_reward, validate_selection,
)

ROOT = Path(__file__).resolve().parents[1]
FLAGS = {
    "config": "--config", "core_hole": "--core-hole", "zed": "--zed",
    "zval": "--zval", "nlcc": "--nlcc", "rcore": "--rcore", "rho0": "--rho0",
    "which_augfun": "--augfun", "rmatch_augfun": "--rmatch", "lloc": "--lloc",
    "rcloc": "--rcloc", "rcut_scale": "--rcut-scale", "nc_form": "--nc-form",
    "beta": "--beta", "tr2": "--tr2", "lsd": "--lsd", "gipaw": "--gipaw",
    "extra_projectors": "--projector", "channel_radii": "--channel-rc", "engine_options": "--engine-option",
    "grid": "--grid",
}
METRICS = {"force_max_Ry_bohr", "stress_max_kbar", "relative_energy_Ry_atom"}
NUMBER = r"[-+]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eEdD][-+]?\d+)?"
IDENTIFIER = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,79}$")


def finite(value, label, *, positive=False):
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
        raise ValueError(f"{label} must be a finite number")
    if positive and value <= 0:
        raise ValueError(f"{label} must be positive")
    return float(value)


def keys(obj, allowed, label):
    if not isinstance(obj, dict):
        raise ValueError(f"{label} must be an object")
    unknown = obj.keys() - allowed
    if unknown:
        raise ValueError(f"unknown {label} keys: {', '.join(sorted(unknown))}")


def unique_keys(pairs):
    obj = {}
    for key, value in pairs:
        if key in obj:
            raise ValueError(f"duplicate JSON key: {key}")
        obj[key] = value
    return obj


def identifier(value, label):
    if not isinstance(value, str) or not IDENTIFIER.fullmatch(value):
        raise ValueError(f"invalid {label}: {value!r}")
    return value


def vector(value, label, rows=None):
    if not isinstance(value, list) or (rows is not None and len(value) != rows):
        raise ValueError(f"{label} has the wrong number of rows")
    result = []
    for row in value:
        if not isinstance(row, list) or len(row) != 3:
            raise ValueError(f"{label} needs three components per row")
        result.extend(finite(x, label) for x in row)
    return result


def digest(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def native_files(source):
    if not source.is_dir():
        return []
    entries = sorted(source.rglob("*"))
    if any(entry.is_symlink() for entry in entries):
        raise ValueError("candidate native input directories must not contain symbolic links")
    return [entry for entry in entries if entry.is_file()]


def option_args(options):
    keys(options, set(FLAGS), "candidate options")
    result = []
    for key, value in sorted(options.items()):
        if key in ("lsd", "gipaw"):
            if not isinstance(value, bool):
                raise ValueError(f"{key} must be a boolean")
            if value:
                result.append(FLAGS[key])
        elif key in ("channel_radii", "extra_projectors", "engine_options"):
            if not isinstance(value, list) or not value or not all(isinstance(x, str) and x for x in value):
                raise ValueError(f"{key} must be a nonempty list of strings")
            for entry in value:
                result.extend((FLAGS[key], entry))
        elif isinstance(value, bool) or not isinstance(value, (str, int, float)):
            raise ValueError(f"{key} must be a scalar")
        else:
            if isinstance(value, (int, float)):
                finite(value, key)
            if not str(value) or "\n" in str(value) or "\r" in str(value):
                raise ValueError(f"invalid {key}")
            result.extend((FLAGS[key], str(value)))
    return result


def composition(text):
    match = re.search(r"^\s*ATOMIC_POSITIONS[^\n]*\n(.*?)(?=^\s*(?:K_POINTS|CELL_PARAMETERS|ATOMIC_SPECIES|[A-Z_]{3,})\b|\Z)", text, re.M | re.S)
    if not match:
        raise ValueError("benchmark needs an explicit ATOMIC_POSITIONS block")
    symbols = []
    for line in match[1].splitlines():
        line = line.split("!", 1)[0].strip()
        if not line:
            continue
        fields = line.split()
        if len(fields) < 4 or not re.fullmatch(r"[A-Z][a-z]?", fields[0]):
            raise ValueError("invalid ATOMIC_POSITIONS row")
        symbols.append(fields[0])
    return tuple(sorted(symbols))


def convergence_settings(protocol):
    if "convergence" not in protocol:
        return
    check = protocol["convergence"]
    keys(check, {"base_k_mesh", "levels", "tolerance_fraction", "max_refinements"}, "convergence")
    def mesh(value):
        if (not isinstance(value, list) or len(value) != 3 or
                any(type(n) is not int or n < 1 for n in value)):
            raise ValueError("a convergence k mesh needs three positive integers")
        return value
    previous_mesh = mesh(check.get("base_k_mesh"))
    fraction = finite(check.get("tolerance_fraction"), "convergence tolerance fraction", positive=True)
    if fraction > 1:
        raise ValueError("convergence tolerance fraction must be at most 1")
    levels = check.get("levels")
    if not isinstance(levels, list) or not 1 <= len(levels) <= 6:
        raise ValueError("provide 1..6 tighter convergence levels")
    refinements = check.get("max_refinements", 0)
    if type(refinements) is not int or not 0 <= refinements <= 3:
        raise ValueError("convergence max_refinements must be an integer from 0 to 3")
    if refinements and (len(levels) < 2 or protocol.get("repeats") != 1):
        raise ValueError("QE refinement requires at least two tighter levels and one SCF repeat per level")
    for level in levels:
        keys(level, {"ecutwfc", "ecutrho", "k_mesh"}, "convergence level")
        wave = finite(level.get("ecutwfc"), "convergence ecutwfc", positive=True)
        density = finite(level.get("ecutrho"), "convergence ecutrho", positive=True)
        if density < wave:
            raise ValueError("convergence ecutrho must be >= ecutwfc")
        current_mesh = mesh(level.get("k_mesh"))
        if any(a < b for a, b in zip(current_mesh, previous_mesh)):
            raise ValueError("convergence levels cannot coarsen the k mesh")
        previous_mesh = current_mesh
    for candidate in protocol["candidates"]:
        previous = (candidate["ecutwfc"], candidate["ecutrho"], *check["base_k_mesh"])
        for level in levels:
            current = (level["ecutwfc"], level["ecutrho"], *level["k_mesh"])
            if current == previous or any(a < b for a, b in zip(current, previous)):
                raise ValueError("each convergence level must tighten at least one setting without loosening any")
            previous = current


# Bounded changes supported by the native writers. Differences in the
# meaning of an engine's controls stay in its own search space.
NATIVE_PROBES = {
    "oncvpsp": ("nlcc", ("off", "on")),
    "uspp": ("nlcc", ("off", "on")),
    "fhi98pp": ("engine_options", (["scheme=tm"], ["scheme=ham"])),
    "opium": ("engine_options", (["method=tm"], ["method=kerker"])),
    "gth": ("engine_options", (["fit.eigenvalue_weight=0.85"], ["fit.eigenvalue_weight=1.15"],
                               ["fit.charge_weight=0.85"], ["fit.charge_weight=1.15"])),
    "atompaw": ("engine_options", (["paw.shape=Besselshape"], ["paw.shape=SINC2"])),
    "ape": ("engine_options", (["scheme=tm"], ["scheme=ham"])),
    "adpack": ("engine_options", (["vps.type=TM"], ["vps.type=MBK"])),
}


def automatic_probes(engine, family, options, scales, *, radius=True):
    axis = NATIVE_PROBES.get(engine)
    if engine == "ld1":
        axis = ("lloc", (0, 1)) if family == "nc" else ("which_augfun", ("BESSEL", "AE"))
    radii = [{**options, "rcut_scale": s} for s in scales] if radius and "rcut_scale" not in options else []
    variants = []
    if axis:
        key, values = axis
        if key not in options:
            variants = [{**options, key: value} for value in values]
    distinct = [probe for probe in variants if probe != options]
    # Include a coupled run of each axis with one radius probe.
    combinations = [{**probe, "rcut_scale": radii[0]["rcut_scale"]}
                    for probe in distinct] if radii and len(radii) > 1 else []
    return radii + distinct + combinations


def material_numeric_probes(protocol, stock, engine, *, radii):
    """Freeze physically coherent Tier-1 probes from the generator's native parameter catalogue."""
    if stock["options"] or "params" in stock:
        return []
    from pf_engine_constraints import ordered_axis_keys
    from pf_joint_search import catalogue, proposals, valid_proposals

    with TemporaryDirectory(prefix="pseudoforge-native-stock-") as directory:
        project = Path(directory) / "stock"
        command = generation_args(protocol, stock, project)
        try:
            process = subprocess.run([*command, "--dry-run"], capture_output=True, timeout=60)
            if process.returncode:
                return []
            axes, _ = catalogue(engine, stock["family"], protocol["element"], project)
            active_keys = ordered_axis_keys(axes, tier="physics", engine=engine["id"])
            axes = {key: axes[key] for key in active_keys}
            if not radii:
                axes = {key: axis for key, axis in axes.items()
                        if key != "rcut_scale" and not key.startswith(("radius:", "augmentation:"))}
            choices = itertools.islice(proposals(axes, {}, single_first=True, coupling="adjacent"), 0, max(6, len(axes) * 2))
            return [options for options, _ in valid_proposals(axes, choices, engine=engine["id"], family=stock["family"])]
        except (ValueError, OSError, IndexError, subprocess.TimeoutExpired):
            return []


def automatic_portfolio(protocol, settings):
    """Build QE candidates from the local generation registry and CLI validator."""
    keys(settings, {"families", "engines", "ecutwfc", "ecutrho", "radius_scales", "overrides",
                    "training_core_hours", "max_trials", "transfer_radii", "transfer_exact", "strategy",
                    "auto_probes", "transfer_native", "libraries_only"}, "portfolio")
    if type(settings.get("auto_probes", False)) is not bool:
        raise ValueError("portfolio auto_probes must be a boolean")
    libraries_only = settings.get("libraries_only", False)
    if type(libraries_only) is not bool:
        raise ValueError("portfolio libraries_only must be a boolean")
    families = settings.get("families")
    if not isinstance(families, list) or not families or any(f not in ("nc", "us", "paw") for f in families):
        raise ValueError("portfolio families must be a list containing nc, us or paw")
    if len(set(families)) != len(families):
        raise ValueError("portfolio families must be unique")
    if "valence_electrons" not in protocol:
        raise ValueError("automatic comparison requires valence_electrons in the reference protocol")
    wave = finite(settings.get("ecutwfc"), "portfolio ecutwfc", positive=True)
    rho = finite(settings.get("ecutrho"), "portfolio ecutrho", positive=True)
    if rho < wave:
        raise ValueError("portfolio ecutrho must be >= ecutwfc")
    scales = settings.get("radius_scales", [0.96, 1.04])
    if not isinstance(scales, list) or len(scales) > 12:
        raise ValueError("portfolio radius_scales must be a list with at most 12 entries")
    scales = sorted({finite(s, "portfolio radius scale", positive=True) for s in scales} - {1})
    overrides = settings.get("overrides", {})
    if not isinstance(overrides, dict):
        raise ValueError("portfolio overrides must be keyed by engine")
    requested = settings.get("engines")
    if requested is not None and (not isinstance(requested, list) or not requested
                                  or any(not isinstance(e, str) for e in requested)):
        raise ValueError("portfolio engines must be a nonempty list of engine IDs")
    registered = local_catalog("/api/engines")
    maybe_profiles = local_catalog("/api/profiles")
    profiles_catalog = maybe_profiles if (isinstance(maybe_profiles, list) and all(isinstance(p, dict) and "generatable" in p for p in maybe_profiles)) else []
    known = {e["id"] for e in registered}
    unknown = (set(requested or []) | set(overrides)) - known
    if unknown:
        raise ValueError("unknown portfolio engines: " + ", ".join(sorted(unknown)))

    import pf_discover
    candidates, excluded = [], []
    compat_all = []
    for engine in registered:
        name = engine["id"]
        override = overrides.get(name, {})
        keys(override, {"profile", "options", "grid", "params"}, "portfolio engine override")
        option_args(override.get("options", {}))
        if "params" in override and not isinstance(override["params"], str):
            raise ValueError("portfolio params must be a local native-input directory path")
        grid = override.get("grid", {})
        keys(grid, set(FLAGS), "portfolio override grid")
        if any(not isinstance(values, list) or not values for values in grid.values()):
            raise ValueError("portfolio grid parameters need nonempty lists")
        for family in families:
            arm = f"{name}-{family}"
            reason = None
            if not engine["available"]:
                reason = "generator executable unavailable"
            elif family not in engine["families"].split():
                reason = "unsupported formulation"
            elif "upf" not in engine["formats"]:
                reason = "no UPF route for the QE consumer"
            elif requested is not None and name not in requested:
                compat_all.append(name)
                excluded.append({"engine": name, "family": family, "reason": "outside the requested engine list"})
                continue
            if reason:
                excluded.append({"engine": name, "family": family, "reason": reason})
                continue
            stock = {"id": arm + "-stock", "engine": name, "family": family,
                     "ecutwfc": wave, "ecutrho": rho, "options": override.get("options", {}), "stock": True}
            if "params" in override:
                stock["params"] = override["params"]
            if "profile" in override:
                profiles = [identifier(override["profile"], "portfolio profile")]
            elif profiles_catalog:
                profiles = pf_discover.candidate_profiles(
                    engine, profiles_catalog, family, protocol["xc"], protocol["relativity"],
                    preference="library" if libraries_only else "auto",
                )
            else:
                profiles = [] if libraries_only and engine["default_profile"] == "pseudoforge-auto" else [engine["default_profile"], "pseudoforge-auto"]
            if not profiles:
                excluded.append({"engine": name, "family": family,
                                 "reason": f"no published library profile for {protocol['element']}/{family}/{protocol['xc']}/{protocol['relativity']}"})
                continue
            reason = "no matching profile"
            for profile in dict.fromkeys(profiles):
                stock["profile"] = identifier(profile, "portfolio profile")
                reason = command_refusal(generation_args(protocol, stock, ROOT / "unused-design-preview"))
                if reason is None:
                    break
            if reason is not None:
                excluded.append({"engine": name, "family": family, "reason": reason})
                continue
            compat_all.append(name)
            candidates.append(stock)
            variant = {**stock, "id": arm + "-variant", "stock": False}
            radius_mode = next((c["mode"] for c in engine["controls"] if c["key"] == "rcut_scale"), "unsupported")
            if grid:
                varied = grid
                fixed_native = stock["options"].get("engine_options", [])
                if fixed_native and "engine_options" in grid:
                    fixed_keys = {item.partition("=")[0] for item in fixed_native}
                    combined = []
                    for group in grid["engine_options"]:
                        option_args({"engine_options": group})
                        if fixed_keys & {item.partition("=")[0] for item in group}:
                            raise ValueError(f"{name}: a native control cannot be both fixed and varied")
                        combined.append([*fixed_native, *group])
                    varied = {**grid, "engine_options": combined}
                    variant["options"] = {k: v for k, v in stock["options"].items() if k != "engine_options"}
                candidates.append({**variant, "grid": varied})
            elif settings.get("auto_probes"):
                probes = automatic_probes(name, family, stock["options"], scales, radius=radius_mode == "native")
                probes.extend(probe for probe in material_numeric_probes(protocol, stock, engine, radii=bool(scales))
                              if probe not in probes)
                for i, options in enumerate(probes, 1):
                    probe = {**variant, "id": f"{arm}-probe-{i:02d}", "options": options}
                    reason = command_refusal(generation_args(protocol, probe, ROOT / "unused-design-preview"))
                    if reason is None:
                        candidates.append(probe)
                    else:
                        excluded.append({"engine": name, "family": family, "reason": f"{probe['id']}: {reason}"})
            elif scales and radius_mode == "native" and "rcut_scale" not in stock["options"]:
                candidates.append({**variant, "grid": {"rcut_scale": scales}})
    if requested is not None:
        eligible_req = {c["engine"] for c in candidates}
        bad_req = [e for e in dict.fromkeys(requested) if e not in eligible_req]
        if bad_req:
            alts = sorted(set(compat_all) - set(bad_req))
            details = []
            for e in bad_req:
                reasons = [x["reason"] for x in excluded if x["engine"] == e and x["reason"] != "outside the requested engine list"]
                details.append(f"{e}: {'; '.join(dict.fromkeys(reasons)) or 'incompatible'}")
            raise ValueError(
                f"requested engine(s) incompatible with {protocol['element']}/{protocol['xc']}/{protocol['relativity']}/{'+'.join(families)}: "
                + "; ".join(details)
                + f". Compatible alternatives: {', '.join(alts) if alts else '(none)'}."
            )
    if not candidates:
        details = "; ".join(f"{e['engine']}/{e['family']}: {e['reason']}" for e in excluded)
        raise ValueError(f"no compatible local QE generation candidates ({details})")
    return candidates, excluded


def portfolio_controls(settings, fixed, varied):
    overrides = settings.setdefault("overrides", {})
    if not isinstance(overrides, dict):
        raise ValueError("portfolio overrides must be keyed by engine")
    for groups, varying in ((fixed, False), (varied, True)):
        by_engine = defaultdict(dict)
        for expression in groups:
            engine, colon, native = expression.partition(":")
            key, equals, values = native.partition("=")
            values = [v.strip() for v in values.split(",")] if varying else [values.strip()]
            if not colon or not equals or not key or not all(values):
                raise ValueError("expected ENGINE:NATIVE_KEY=VALUE or ENGINE:NATIVE_KEY=VALUE,VALUE")
            identifier(engine, "override engine")
            if key in by_engine[engine]:
                raise ValueError(f"duplicate native control: {engine}:{key}")
            by_engine[engine][key] = values
        for engine, controls in by_engine.items():
            override = overrides.setdefault(engine, {})
            keys(override, {"profile", "options", "grid", "params"}, "portfolio engine override")
            field = "grid" if varying else "options"
            target = override.setdefault(field, {})
            keys(target, set(FLAGS), "portfolio " + field)
            if "engine_options" in target:
                raise ValueError(f"{engine}: native controls already supplied in the {field} object")
            native_controls = {}
            for key, values in controls.items():
                if key.startswith("native:"):
                    native_controls[key.removeprefix("native:")] = values
                elif not varying and key in FLAGS and key != "engine_options":
                    if key in target:
                        raise ValueError(f"{engine}: control {key} is already fixed")
                    value = values[0]
                    if key in ("channel_radii", "extra_projectors"):
                        value = [entry.strip() for entry in value.split(",")]
                    elif key in ("lsd", "gipaw"):
                        if value.lower() not in ("true", "on", "1"):
                            raise ValueError(f"{key} accepts on; use a native deck to set explicit false values")
                        value = True
                    elif key in {"zed", "zval", "rcore", "rho0", "rmatch_augfun", "lloc", "rcloc", "rcut_scale", "beta", "tr2"}:
                        value = int(value) if re.fullmatch(r"[+-]?\d+", value) else finite(float(value), key)
                    target[key] = value
                else:
                    native_controls[key] = values
            if not native_controls:
                continue
            if math.prod(len(values) for values in native_controls.values()) > 256:
                raise ValueError("native option grid exceeds 256 combinations")
            native_options = [
                [f"{key}={value}" for key, value in zip(native_controls, values)]
                for values in itertools.product(*native_controls.values())
            ]
            target["engine_options"] = native_options if varying else native_options[0]


def load_protocol(path, auto=None, fixed=(), varied=(), qualify_top=None, *, reference_candidate=None, selection=None):
    protocol = json.loads(path.read_text(), object_pairs_hook=unique_keys)
    keys(protocol, {"schema_version", "element", "xc", "relativity", "candidates", "benchmarks", "fixed_pseudos", "repeats", "timeout_seconds", "reference_description", "convergence", "selection", "search", "valence_electrons", "portfolio", "portfolio_discovery", "qualify_top"}, "protocol")
    if reference_candidate is not None:
        for key in ("portfolio", "portfolio_discovery", "search"):
            protocol.pop(key, None)
        protocol["candidates"] = [reference_candidate]
        qualify_top = 1
    if qualify_top is not None:
        protocol["qualify_top"] = qualify_top
    if selection is not None:
        protocol["selection"] = validate_selection(selection)
    limit = protocol.get("qualify_top", 0)
    if type(limit) is not int or not 0 <= limit <= 12:
        raise ValueError("qualify_top must be an integer from 0 to 12")
    if type(protocol.get("schema_version")) is not int or protocol["schema_version"] != 1:
        raise ValueError("schema_version must be 1")
    if not re.fullmatch(r"[A-Z][a-z]?", str(protocol.get("element", ""))):
        raise ValueError("element must be one chemical symbol")
    identifier(protocol.get("xc"), "XC")
    if protocol.get("relativity") not in ("nonrel", "scalar", "full"):
        raise ValueError("relativity must be nonrel, scalar or full")
    if "valence_electrons" in protocol:
        finite(protocol["valence_electrons"], "valence_electrons", positive=True)
    validate_selection(protocol.get("selection", "cost"))
    for key, default, maximum in (("repeats", 3, 20), ("timeout_seconds", 600, 86400)):
        value = protocol.get(key, default)
        if isinstance(value, bool) or not isinstance(value, int) or not 1 <= value <= maximum:
            raise ValueError(f"{key} must be an integer in 1..{maximum}")
        protocol[key] = value
    discover = auto is not None or "portfolio" in protocol
    if discover:
        if auto is None and protocol.get("candidates"):
            raise ValueError("choose either a portfolio or an explicit candidate list")
        settings = protocol.pop("portfolio", {})
        if not isinstance(settings, dict):
            raise ValueError("portfolio must be an object")
        settings = {**settings, **(auto or {})}
        if fixed or varied:
            portfolio_controls(settings, fixed, varied)
        candidates, excluded = automatic_portfolio(protocol, settings)
        protocol["candidates"] = candidates
        protocol["portfolio_discovery"] = {
            "requested": settings, "excluded": excluded,
            "included": [{k: c[k] for k in ("engine", "family", "profile")} for c in candidates if c["stock"]],
        }
        search = protocol.get("search", {})
        if not isinstance(search, dict):
            raise ValueError("search must be an object")
        count = sum(math.prod(len(items) for items in c.get("grid", {}).values()) for c in candidates)
        cap = settings.get("max_trials", search.get("max_trials"))
        if cap is not None and (type(cap) is not int or cap < sum(c["stock"] for c in candidates)):
            raise ValueError("automatic comparison needs at least one trial per included engine/formulation")
        protocol["search"] = {**search, "strategy": settings.get("strategy", search.get("strategy", "bayesian")),
                              "seed": search.get("seed", 37), "max_trials": min(cap if cap is not None else count, count)}
        if "training_core_hours" in settings:
            protocol["search"].pop("training_wall_seconds", None)
            protocol["search"]["training_core_hours"] = settings["training_core_hours"]
        if not any(key in protocol["search"] for key in ("training_core_hours", "training_wall_seconds")):
            raise ValueError("automatic comparison requires an explicit training budget")
        if "transfer_radii" in settings:
            protocol["search"]["transfer_radii"] = settings["transfer_radii"]
        if "transfer_exact" in settings:
            protocol["search"]["transfer_exact"] = settings["transfer_exact"]
        if "transfer_native" in settings:
            protocol["search"]["transfer_native"] = settings["transfer_native"]
    candidates = protocol.get("candidates")
    if not isinstance(candidates, list) or not candidates or len(candidates) > 256:
        raise ValueError("provide 1..256 candidate definitions")
    expanded, names, stock_arms = [], set(), set()
    for candidate in candidates:
        keys(candidate, {"id", "engine", "family", "profile", "options", "grid", "ecutwfc", "ecutrho", "stock", "params", "transfer_only"}, "candidate")
        name = identifier(candidate.get("id"), "candidate id")
        for key in ("engine", "profile"):
            identifier(candidate.get(key), key)
        if candidate.get("family") not in ("nc", "us", "paw"):
            raise ValueError("candidate family must be nc, us or paw")
        if type(candidate.get("stock", False)) is not bool:
            raise ValueError("candidate stock must be a boolean")
        if type(candidate.get("transfer_only", False)) is not bool:
            raise ValueError("candidate transfer_only must be a boolean")
        if candidate.get("transfer_only") and (candidate.get("stock") or "grid" in candidate):
            raise ValueError("mapped candidates must be single non-stock definitions")
        if candidate.get("stock"):
            arm = candidate["engine"], candidate["family"]
            if "grid" in candidate or arm in stock_arms:
                raise ValueError("each engine/formulation may declare one stock candidate without a grid")
            stock_arms.add(arm)
        if "params" in candidate:
            if not isinstance(candidate["params"], str):
                raise ValueError("candidate params must be a local native-input directory")
            source = (path.parent / candidate["params"]).resolve(strict=True)
            if not native_files(source):
                raise ValueError("candidate params must contain native inputs")
            candidate["params"] = str(source)
        for key in ("ecutwfc", "ecutrho"):
            finite(candidate.get(key), key, positive=True)
        if candidate["ecutrho"] < candidate["ecutwfc"]:
            raise ValueError("ecutrho must be >= ecutwfc")
        options = candidate.get("options", {})
        option_args(options)
        grid = candidate.get("grid", {})
        keys(grid, set(FLAGS), "grid")
        if set(options) & set(grid):
            raise ValueError("an option cannot appear in both options and grid")
        size = 1
        for values in grid.values():
            if not isinstance(values, list) or not values:
                raise ValueError("each grid parameter needs a nonempty list")
            size *= len(values)
        if size + len(expanded) > 256:
            raise ValueError("expanded candidate grid exceeds 256; narrow the search")
        for index, values in enumerate(itertools.product(*grid.values())):
            item = dict(candidate)
            item["id"] = name if not grid else f"{name}-{index + 1:03d}"
            if item["id"] in names:
                raise ValueError("candidate ids must be unique")
            names.add(item["id"])
            item["options"] = {**options, **dict(zip(grid, values))}
            option_args(item["options"])
            expanded.append(item)
    if "search" in protocol:
        search = protocol["search"]
        keys(search, {"strategy", "seed", "max_trials", "training_wall_seconds", "training_core_hours", "transfer_radii", "transfer_exact", "transfer_native"}, "search")
        if search.get("strategy") not in ("random", "uniform", "adaptive", "bayesian"):
            raise ValueError("search strategy must be random, uniform, adaptive or bayesian")
        if type(search.get("transfer_radii", False)) is not bool:
            raise ValueError("transfer_radii must be a boolean")
        if type(search.get("transfer_exact", False)) is not bool:
            raise ValueError("transfer_exact must be a boolean")
        if search.get("transfer_exact") and not search.get("transfer_radii"):
            raise ValueError("exact radius transfer requires transfer_radii")
        if type(search.get("transfer_native", False)) is not bool:
            raise ValueError("transfer_native must be a boolean")
        if search.get("transfer_native") and not search.get("transfer_exact"):
            raise ValueError("native control transfer requires transfer_exact")
        if search.get("transfer_radii") and (
            search["strategy"] not in ("adaptive", "bayesian") or "convergence" not in protocol
            or "valence_electrons" not in protocol
        ):
            raise ValueError("radius transfer requires adaptive or Bayesian search, fixed valence and convergence checks")
        if type(search.get("seed")) is not int or not 0 <= search["seed"] < 2**64:
            raise ValueError("seeded search requires an unsigned 64-bit seed")
        if search.get("transfer_exact"):
            expanded = attach_control_maps(expanded) if search.get("transfer_native") else attach_radius_maps(expanded)
            if discover:
                search["max_trials"] = min(cap if cap is not None else len(expanded), len(expanded))
        if type(search.get("max_trials")) is not int or not 1 <= search["max_trials"] <= len(expanded):
            raise ValueError("max_trials must be between 1 and the expanded candidate count")
        if "training_wall_seconds" in search:
            finite(search["training_wall_seconds"], "training wall budget", positive=True)
        if "training_core_hours" in search:
            if "training_wall_seconds" in search:
                raise ValueError("choose one training budget")
            hours = finite(search["training_core_hours"], "training core-hour budget", positive=True)
            if not math.isfinite(hours * 3600):
                raise ValueError("training core-hour budget is too large")
    if not protocol.get("search", {}).get("transfer_exact") and any(c.get("transfer_only") for c in expanded):
        raise ValueError("mapped candidates require exact radius transfer")
    protocol["candidates"] = expanded
    convergence_settings(protocol)
    fixed = protocol.get("fixed_pseudos", {})
    if not isinstance(fixed, dict):
        raise ValueError("fixed_pseudos must map symbols to local UPF paths")
    protocol["fixed_pseudos"] = {}
    for symbol, file in fixed.items():
        if not re.fullmatch(r"[A-Z][a-z]?", symbol) or symbol == protocol["element"] or not isinstance(file, str):
            raise ValueError("invalid fixed_pseudos entry")
        file = (path.parent / file).resolve(strict=True)
        if not file.is_file():
            raise ValueError("fixed pseudopotential must be a file")
        protocol["fixed_pseudos"][symbol] = str(file)
    cases = protocol.get("benchmarks")
    if not isinstance(cases, list) or not 2 <= len(cases) <= 200:
        raise ValueError("provide 2..200 benchmark cases with train and test splits")
    case_ids, environments, groups = set(), {}, {}
    splits = ("train", "test", "audit") if limit else ("train", "test")
    independent = any(isinstance(case, dict) and case.get("split") == "audit" for case in cases)
    for case in cases:
        keys(case, {"id", "split", "group", "input", "reference", "tolerances", "relative_to"}, "benchmark")
        name = identifier(case.get("id"), "benchmark id")
        if name in case_ids:
            raise ValueError("benchmark ids must be unique")
        case_ids.add(name)
        if case.get("split") not in splits:
            raise ValueError("benchmark split must be train or test; audit requires qualify_top")
        if independent and "group" not in case:
            raise ValueError("an independent audit requires a group on every benchmark")
        if "group" in case:
            group = identifier(case["group"], "benchmark group")
            if groups.setdefault(group, case["split"]) != case["split"]:
                raise ValueError(f"benchmark group {group} appears in both train and test splits")
        if not isinstance(case.get("input"), str):
            raise ValueError("benchmark input must be a local template path")
        file = (path.parent / case["input"]).resolve(strict=True)
        text = file.read_text()
        for token in ("{{PSEUDO_DIR}}", "{{UPF}}", "{{ECUTWFC}}", "{{ECUTRHO}}", "{{OUTDIR}}", "{{PREFIX}}"):
            if token not in text:
                raise ValueError(f"{name}: missing template token {token}")
        mesh_token = re.search(r"^\s*K_POINTS\s+automatic[ \t]*\r?\n[ \t]*{{K_MESH}}[ \t]+[01][ \t]+[01][ \t]+[01][ \t]*$", text, re.M | re.I)
        if "convergence" in protocol:
            if re.search(r"^\s*K_POINTS\s+gamma[ \t]*(?:!.*)?$", text, re.M | re.I):
                check = protocol["convergence"]
                meshes = [check["base_k_mesh"], *(level["k_mesh"] for level in check["levels"])]
                if "{{K_MESH}}" in text or any(mesh != [1, 1, 1] for mesh in meshes):
                    raise ValueError(f"{name}: gamma-only convergence needs 1 1 1 at every level")
            elif not mesh_token or text.count("{{K_MESH}}") != 1:
                raise ValueError(f"{name}: convergence needs K_POINTS automatic with {{{{K_MESH}}}} followed by three shifts")
        elif "{{K_MESH}}" in text:
            raise ValueError(f"{name}: {{{{K_MESH}}}} requires a convergence specification")
        if not re.search(r"\bcalculation\s*=\s*['\"]scf['\"]", text, re.I):
            raise ValueError(f"{name}: benchmarks must be single-point SCF calculations")
        if "input_dft" in text.lower():
            raise ValueError(f"{name}: do not override the generated functional with input_dft")
        comp = composition(text)
        if protocol["element"] not in comp or set(comp) - {protocol["element"]} - fixed.keys():
            raise ValueError(f"{name}: missing fixed pseudopotentials for its composition")
        nat_match = re.search(r"\bnat\s*=\s*(\d+)", text, re.I)
        if not nat_match or int(nat_match[1]) != len(comp):
            raise ValueError(f"{name}: nat disagrees with ATOMIC_POSITIONS")
        species_match = re.search(r"^\s*ATOMIC_SPECIES\s*\n(.*?)(?=^\s*(?:ATOMIC_POSITIONS|K_POINTS|CELL_PARAMETERS)\b|\Z)", text, re.M | re.S)
        species = {}
        if species_match:
            for row in species_match[1].splitlines():
                fields = row.split("!", 1)[0].split()
                if not fields:
                    continue
                if len(fields) != 3 or fields[0] in species:
                    raise ValueError(f"{name}: invalid or duplicate ATOMIC_SPECIES row")
                try:
                    mass = float(fields[1])
                except ValueError as exc:
                    raise ValueError(f"{name}: invalid species mass") from exc
                finite(mass, "atomic mass", positive=True)
                expected = "{{UPF}}" if fields[0] == protocol["element"] else fields[0] + ".fixed.UPF"
                if fields[2] != expected:
                    raise ValueError(f"{name}: species must use generated {{{{UPF}}}} or SYMBOL.fixed.UPF")
                species[fields[0]] = fields[2]
        ntyp_match = re.search(r"\bntyp\s*=\s*(\d+)", text, re.I)
        if set(species) != set(comp) or not ntyp_match or int(ntyp_match[1]) != len(species):
            raise ValueError(f"{name}: ATOMIC_SPECIES/ntyp disagrees with its composition")
        case["input"] = str(file)
        case["composition"] = comp
        case["input_sha256"] = digest(file)
        fingerprint = re.sub(r"!.*", "", text).strip()
        if fingerprint in environments and environments[fingerprint] != case["split"]:
            raise ValueError("the same input appears in more than one benchmark split")
        environments[fingerprint] = case["split"]
        ref = case.get("reference")
        keys(ref, {"source", "kind", "xc", "relativity", "energy_Ry", "forces_Ry_bohr", "stress_kbar"}, "reference")
        if not isinstance(ref.get("source"), str) or not ref["source"].strip():
            raise ValueError("every reference needs a source citation or identifier")
        if ref.get("kind") not in ("all-electron", "converged-pseudopotential", "synthetic-test"):
            raise ValueError("reference kind must identify all-electron, converged-pseudopotential or synthetic-test")
        if ref.get("xc") != protocol["xc"] or ref.get("relativity") != protocol["relativity"]:
            raise ValueError("reference XC and relativity must match the generation specification")
        tolerances = case.get("tolerances")
        keys(tolerances, METRICS, "tolerances")
        if not tolerances:
            raise ValueError("every case needs at least one measured constraint")
        for metric, tolerance in tolerances.items():
            finite(tolerance, metric, positive=True)
            if metric == "force_max_Ry_bohr":
                vector(ref.get("forces_Ry_bohr"), "reference forces", len(comp))
                if not re.search(r"tprnfor\s*=\s*\.true\.", text, re.I):
                    raise ValueError("force benchmarks need tprnfor=.true.")
            elif metric == "stress_max_kbar":
                vector(ref.get("stress_kbar"), "reference stress", 3)
                if not re.search(r"tstress\s*=\s*\.true\.", text, re.I):
                    raise ValueError("stress benchmarks need tstress=.true.")
            else:
                finite(ref.get("energy_Ry"), "reference energy")
                identifier(case.get("relative_to"), "relative energy anchor")
    by_id = {c["id"]: c for c in cases}
    for case in cases:
        if "relative_energy_Ry_atom" in case["tolerances"]:
            anchor = by_id.get(case["relative_to"])
            if not anchor or anchor is case or anchor["split"] != case["split"] or anchor["composition"] != case["composition"]:
                raise ValueError("energy anchor must be a different case with the same composition and split")
            if case.get("group") != anchor.get("group"):
                raise ValueError("energy anchor must belong to the same declared benchmark group")
            finite(anchor["reference"].get("energy_Ry"), "anchor reference energy")
    if not {"train", "test"} <= {c["split"] for c in cases}:
        raise ValueError("both train and held-out test cases are required")
    return protocol


def generation_args(protocol, candidate, output):
    return [str(ROOT / "pseudoforge"), "generate", "-e", protocol["element"], "-x", protocol["xc"],
            "-r", protocol["relativity"], "-t", candidate["family"], "-p", candidate["profile"],
            "--engine", candidate["engine"], "--format", "upf", "--source", "local",
            "--no-autofix", "-j", "1", *option_args(candidate["options"]),
            *(["--params", candidate["params"]] if "params" in candidate else []), "-o", str(output)]


def parse_qe(text, nat):
    if "JOB DONE." not in text or "convergence not achieved" in text.lower():
        raise ValueError("QE did not finish a converged SCF calculation")
    match = re.findall(r"!\s+total energy\s*=\s*(" + NUMBER + r")\s+Ry", text)
    if not match:
        raise ValueError("no converged total energy in QE output")
    number = lambda x: float(x.replace("D", "e").replace("d", "e"))
    energy = number(match[-1])
    forces = re.findall(r"atom\s+\d+\s+type\s+\d+\s+force\s*=\s*(" + NUMBER + r")\s+(" + NUMBER + r")\s+(" + NUMBER + r")", text)
    forces = [[number(x) for x in row] for row in forces[-nat:]] if len(forces) >= nat else None
    stress = None
    blocks = re.findall(r"total\s+stress[^\n]*\n([^\n]+)\n([^\n]+)\n([^\n]+)", text, re.I)
    if blocks:
        rows = [re.findall(NUMBER, row) for row in blocks[-1]]
        if all(len(row) == 6 for row in rows):
            stress = [[number(x) for x in row[3:]] for row in rows]
    result = {"energy_Ry": energy, "forces_Ry_bohr": forces, "stress_kbar": stress}
    numbers = [energy] + [x for data in (forces, stress) if data is not None for row in data for x in row]
    if not all(math.isfinite(x) for x in numbers):
        raise ValueError("nonfinite value in QE output")
    return result


def measure_errors(case, result, all_results, by_id):
    errors = {}
    for metric in case["tolerances"]:
        if metric == "relative_energy_Ry_atom":
            anchor = case["relative_to"]
            delta = result["energy_Ry"] - all_results[anchor]["energy_Ry"]
            reference_delta = case["reference"]["energy_Ry"] - by_id[anchor]["reference"]["energy_Ry"]
            errors[metric] = abs(delta - reference_delta) / len(case["composition"])
        else:
            key = "forces_Ry_bohr" if metric == "force_max_Ry_bohr" else "stress_kbar"
            rows = len(case["composition"]) if key == "forces_Ry_bohr" else 3
            actual = vector(result.get(key), key, rows)
            expected = vector(case["reference"][key], key, rows)
            errors[metric] = max(abs(a - b) for a, b in zip(actual, expected))
    return errors


def sync_directory(path):
    fd = os.open(path, os.O_RDONLY | os.O_DIRECTORY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def sync_evidence(paths, root):
    """Persist report dependencies before publishing their checkpoint."""
    directories = {root}
    for path in paths:
        if root not in path.parents:
            raise ValueError(f"evidence path is outside its checkpoint: {path}")
        with path.open("rb") as stream:
            os.fsync(stream.fileno())
        for parent in path.parents:
            directories.add(parent)
            if parent == root:
                break
    for directory in sorted(directories, key=lambda path: len(path.parts), reverse=True):
        sync_directory(directory)


def write_json(path, value):
    # A checkpoint must survive a crash both before and after the rename.
    temporary = path.with_suffix(path.suffix + ".tmp")
    with temporary.open("w") as stream:
        json.dump(value, stream, indent=2, allow_nan=False)
        stream.write("\n")
        stream.flush()
        os.fsync(stream.fileno())
    temporary.replace(path)
    sync_directory(path.parent)


def child_cpu_seconds():
    usage = resource.getrusage(resource.RUSAGE_CHILDREN)
    return usage.ru_utime + usage.ru_stime


class DesignInterrupted(Exception):
    def __init__(self, signum):
        self.signum = signum


@contextmanager
def capture_stop():
    requested = None

    def receive(signum, _frame):
        nonlocal requested
        requested = signum

    def check():
        if requested is not None:
            raise DesignInterrupted(requested)

    signals = (signal.SIGINT, signal.SIGTERM)
    previous = {signum: signal.signal(signum, receive) for signum in signals}
    try:
        yield check
    finally:
        for signum, handler in previous.items():
            signal.signal(signum, handler)


def descendant_handles(pid):
    """Track local solver ranks that use a process group of their own."""
    if not hasattr(os, "pidfd_open") or not hasattr(signal, "pidfd_send_signal"):
        return []
    seen, pending, handles = {pid}, [pid], []
    while pending:
        tasks = Path(f"/proc/{pending.pop()}/task")
        for children in tasks.glob("*/children"):
            try:
                children_ids = [int(value) for value in children.read_text().split()]
            except OSError:
                continue
            for child in children_ids:
                if child in seen:
                    continue
                seen.add(child)
                try:
                    handles.append(os.pidfd_open(child))
                    pending.append(child)
                except OSError:
                    continue
    return handles


def terminate_process(process, *, immediate=False):
    handles = descendant_handles(process.pid)
    try:
        try:
            os.killpg(process.pid, signal.SIGKILL if immediate else signal.SIGTERM)
        except ProcessLookupError:
            pass
        try:
            process.wait(timeout=5)
        except subprocess.TimeoutExpired:
            try:
                os.killpg(process.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
            process.wait()
    finally:
        for handle in reversed(handles):
            try:
                signal.pidfd_send_signal(handle, signal.SIGKILL)
            except ProcessLookupError:
                pass
            finally:
                os.close(handle)


def execute(command, directory, logfile, env, timeout, stdin=None, *, deadline=None, check_stop=None):
    remaining = timeout if deadline is None else min(timeout, deadline - time.monotonic())
    if remaining <= 0:
        raise ValueError("training wall budget exhausted before starting the command")
    if check_stop:
        check_stop()
    started = time.perf_counter()
    command_end = time.monotonic() + remaining
    with logfile.open("wb") as log:
        process = subprocess.Popen(command, cwd=directory, env=env, stdin=subprocess.PIPE if stdin is not None else subprocess.DEVNULL,
                                   stdout=log, stderr=subprocess.STDOUT, start_new_session=True)
        try:
            if check_stop is None:
                process.communicate(input=stdin, timeout=remaining)
            else:
                while True:
                    check_stop()
                    slice_seconds = min(0.25, command_end - time.monotonic())
                    if slice_seconds <= 0:
                        raise subprocess.TimeoutExpired(command, remaining)
                    try:
                        process.communicate(input=stdin, timeout=slice_seconds)
                        break
                    except subprocess.TimeoutExpired:
                        stdin = None
        except (DesignInterrupted, KeyboardInterrupt):
            terminate_process(process, immediate=True)
            raise
        except subprocess.TimeoutExpired as exc:
            # Kill the deadline-limited group immediately. Ordinary per-command
            # timeouts still give the executable a chance to shut down cleanly.
            deadline_limited = remaining < timeout
            terminate_process(process, immediate=deadline_limited)
            reason = "training wall budget exhausted" if deadline_limited else "command timed out"
            raise ValueError(f"{reason}; see {logfile}") from exc
    if process.returncode:
        raise ValueError(f"command exited {process.returncode}; see {logfile}")
    return time.perf_counter() - started


def qe_scf_retry_input(rendered):
    """Reduce SCF mixing and allow more iterations without changing the Hamiltonian."""
    block = re.search(r"(?ims)^(\s*&electrons\b)(.*?)(^[ \t]*/[ \t]*$)", rendered)
    if not block or "!" in block[2]:
        return None
    settings = block[2]
    for key, default, update in (
        ("mixing_beta", 0.7, lambda value: f"{value * .5:.8g}"),
        ("electron_maxstep", 100, lambda value: str(max(int(value), min(1000, 2 * int(value))))),
    ):
        existing = re.search(r"(?i)\b" + key + r"\s*=\s*(" + NUMBER + r")", settings)
        if existing:
            value = float(existing[1].lower().replace("d", "e"))
            settings = settings[:existing.start(1)] + update(value) + settings[existing.end(1):]
        else:
            settings = f"\n {key}={update(default)},\n" + settings
    return rendered[:block.start(2)] + settings + rendered[block.end(2):]


def _pw_k_total(rendered):
    if not rendered:
        return 1
    match = re.search(r"(?is)K_POINTS\s+automatic\s*\n\s*(\d+)\s+(\d+)\s+(\d+)", rendered)
    if not match:
        return 1
    return int(match.group(1)) * int(match.group(2)) * int(match.group(3))


def qe_launch_command(pw, env, rendered=None):
    """Build MPI + k-point pooling launch command for pw.x when multi-core is requested."""
    para = (env.get("PARA_PREFIX") or "").strip()
    pw_path = Path(pw)
    if para:
        cmd = [*shlex.split(para), str(pw)]
        k_total = _pw_k_total(rendered)
        if "-nk" not in cmd and "-npool" not in cmd and k_total >= 4:
            np_m = re.search(r"(?:-n|-np)\s+(\d+)", para)
            if np_m and int(np_m.group(1)) > 1:
                nk = min(int(np_m.group(1)), max(1, k_total // 2))
                if nk > 1:
                    cmd += ["-nk", str(nk)]
        return cmd, dict(env, OMP_NUM_THREADS="1", OPENBLAS_NUM_THREADS="1", MKL_NUM_THREADS="1")
    raw_cores = env.get("PF_QE_CORES", "")
    try:
        cores = int(raw_cores) if raw_cores else 1
    except ValueError:
        cores = 1
    if cores <= 1:
        return [pw], env
    k_total = _pw_k_total(rendered)
    if k_total < 4:
        return [pw], env
    mpirun = shutil.which("mpirun")
    if not mpirun:
        return [pw], env
    real_pw = None
    try:
        head = pw_path.read_bytes()[:512]
    except OSError:
        return [pw], env
    if head.startswith(b"#!"):
        # Unwrap Pseudoforge's single-rank mpirun wrapper so we never nest mpirun.
        text = head.decode("utf-8", errors="replace")
        m = re.search(r"exec\s+\S*mpirun\S*\s+.*?\s(\S*pw\.x)\s+['\"]?\$@['\"]?", text)
        if m and Path(m.group(1)).is_file() and os.access(m.group(1), os.X_OK):
            real_pw = m.group(1)
        else:
            return [pw], env
    else:
        real_pw = str(pw)
    nk = min(cores, max(1, k_total // 2))
    cmd = [mpirun, "--bind-to", "none", "-n", str(cores), real_pw]
    if nk > 1:
        cmd += ["-nk", str(nk)]
    qe_env = dict(env, OMP_NUM_THREADS="1", OPENBLAS_NUM_THREADS="1", MKL_NUM_THREADS="1")
    qe_env.pop("PF_QE_CORES", None)
    qe_env.setdefault("OMPI_MCA_btl", "^uct")
    return cmd, qe_env


def resolve_pw_timeout(args=None, protocol_timeout=None, relativity="scalar"):
    raw = getattr(args, "pw_timeout", None) if args is not None else None
    if raw is not None:
        if isinstance(raw, bool) or not isinstance(raw, int) or not 1 <= raw <= 86400:
            raise ValueError("--pw-timeout must be an integer in 1..86400")
        return raw
    env_raw = (os.environ.get("PW_TIMEOUT") or "").strip()
    if env_raw:
        try:
            val = int(env_raw)
        except ValueError:
            val = None
        if val is not None and 1 <= val <= 86400:
            return val
    if protocol_timeout is not None:
        return protocol_timeout
    return 1800 if relativity == "full" else 600


def qe_scf_point(protocol, folder, rendered, pw, env, *, nat, deadline, check_stop, evidence_root):
    retry = protocol.get("convergence", {}).get("max_refinements", 0)
    start = time.perf_counter()
    scratch = folder / "scratch"
    cmd, qe_env = qe_launch_command(pw, env, rendered)
    timeout = protocol["timeout_seconds"]
    if protocol.get("relativity") == "full" and timeout < 1800 and os.environ.get("PF_RESPECT_SHORT_TIMEOUT") != "1":
        timeout = 1800
    for attempt in range(2 if retry else 1):
        scratch.mkdir()
        input_path, logfile = folder / "input.in", folder / "output.out"
        input_path.write_text(rendered)
        try:
            duration = execute(cmd, folder, logfile, qe_env, timeout,
                               rendered.encode(), deadline=deadline, check_stop=check_stop)
            measurement = parse_qe(logfile.read_text(errors="replace"), nat)
        except ValueError as error:
            log = logfile.read_text(errors="replace") if logfile.is_file() else ""
            if log:
                sync_evidence((input_path, logfile), evidence_root)
            if "S matrix not positive definite" in log:
                raise ValueError(f"QE overlap matrix is not positive definite; see {logfile}") from error
            if attempt or not retry or "convergence not achieved" not in log.lower():
                raise
            retried = qe_scf_retry_input(rendered)
            if retried is None:
                raise
            folder = folder / "scf-retry"
            folder.mkdir()
            rendered = retried.replace(str(scratch), str(folder / "scratch"))
            scratch = folder / "scratch"
        else:
            sync_evidence((input_path, logfile), evidence_root)
            if attempt:
                measurement["scf_retry"] = True
            return measurement, time.perf_counter() - start if attempt else duration


def run_cases(protocol, candidate, project, cases, pw, env, *, level=None, index=0, deadline=None,
              check_stop=None, work_dir=None, evidence_root=None):
    # Every repeat has a distinct scratch directory. No candidate benefits
    # from another candidate's wavefunctions or a previous test's restart.
    by_id = {case["id"]: case for case in cases}
    all_measurements, elapsed = {}, []
    upfs = [p for p in (project / "pseudos").iterdir() if p.suffix.lower() == ".upf" and not p.name.endswith(".fixed.UPF")]
    if len(upfs) != 1:
        raise ValueError("design requires exactly one generated UPF")
    if "valence_electrons" in protocol:
        upf_text = upfs[0].read_text(errors="replace")
        header = re.search(r"<PP_HEADER\b[^>]*>", upf_text)
        charge = re.search(r"\bz_valence\s*=\s*(['\"])\s*(" + NUMBER + r")\s*\1", header[0]) if header else None
        if charge is not None:
            actual = float(charge[2].lower().replace("d", "e"))
        else:
            v1_header = re.search(r"<PP_HEADER\b[^>]*>(.*?)</PP_HEADER>", upf_text, re.S)
            v1_charge = re.search(r"^\s*(" + NUMBER + r")\s+Z\s+valence\b", v1_header[1], re.M | re.I) if v1_header else None
            if v1_charge is None:
                raise ValueError(f"{upfs[0]}: generated UPF has no valence charge in PP_HEADER")
            actual = float(v1_charge[1].lower().replace("d", "e"))
        if not math.isclose(actual, protocol["valence_electrons"], rel_tol=0, abs_tol=1e-6):
            raise ValueError(f"{upfs[0]}: generated UPF has {actual:g} valence electrons, expected {protocol['valence_electrons']:g}")
    numerical = candidate if level is None else level
    k_mesh = level["k_mesh"] if level is not None else protocol.get("convergence", {}).get("base_k_mesh")
    directory = "benchmarks" if not index else f"convergence-{index}"
    for case in cases:
        measurements, durations = [], []
        text = Path(case["input"]).read_text()
        for repeat in range(protocol["repeats"] if not index else 1):
            folder = (work_dir or project) / directory / case["id"] / str(repeat + 1)
            folder.mkdir(parents=True)
            scratch = folder / "scratch"
            substitutions = {"PSEUDO_DIR": str(project / "pseudos"), "UPF": upfs[0].name,
                             "ECUTWFC": str(numerical["ecutwfc"]), "ECUTRHO": str(numerical["ecutrho"]),
                             "OUTDIR": str(scratch), "PREFIX": "pf_design", "ELEMENT": protocol["element"]}
            if k_mesh is not None:
                substitutions["K_MESH"] = " ".join(map(str, k_mesh))
            rendered = text
            for key, value in substitutions.items():
                rendered = rendered.replace("{{" + key + "}}", value)
            if re.search(r"{{[^}]+}}", rendered):
                raise ValueError("unresolved input template token")
            measurement, duration = qe_scf_point(
                protocol, folder, rendered, pw, env, nat=len(case["composition"]), deadline=deadline,
                check_stop=check_stop, evidence_root=evidence_root or (work_dir or project).parent,
            )
            durations.append(duration)
            measurements.append(measurement)
        # Single-point calculations must be reproducible within their own
        # stated tolerances; use the worst error over repeats, never the best.
        all_measurements[case["id"]] = measurements
        elapsed.append(statistics.median(durations))
    evaluated, worst = [], 0.0
    for case in cases:
        errors = {key: 0.0 for key in case["tolerances"]}
        for repeat in range(len(all_measurements[case["id"]])):
            samples = {key: values[repeat] for key, values in all_measurements.items()}
            observed = measure_errors(case, samples[case["id"]], samples, by_id)
            for metric, value in observed.items():
                errors[metric] = max(errors[metric], value)
        ratio = max(errors[key] / case["tolerances"][key] for key in errors)
        worst = max(worst, ratio)
        entry = {"id": case["id"], "errors": errors, "tolerances": case["tolerances"],
                 "passes": ratio <= 1.0, "measurements": all_measurements[case["id"]]}
        if "group" in case:
            entry["group"] = case["group"]
        evaluated.append(entry)
    return {"cases": evaluated, "cost_seconds": sum(elapsed), "worst_normalized_error": worst,
            "passes": worst <= 1.0}


def numerical_drift(cases, earlier, later, fraction):
    """Compare the actual observables, including the signed relative energies."""
    by_id = {case["id"]: case for case in cases}
    first_samples = {case["id"]: case["measurements"] for case in earlier["cases"]}
    last_samples = {case["id"]: case["measurements"] for case in later["cases"]}
    errors = {}
    for first_repeat in range(len(next(iter(first_samples.values())))):
        reference = {name: {**case, "reference": first_samples[name][first_repeat]} for name, case in by_id.items()}
        for last_repeat in range(len(next(iter(last_samples.values())))):
            last = {name: values[last_repeat] for name, values in last_samples.items()}
            for name, case in reference.items():
                observed = measure_errors(case, last[name], last, reference)
                error = errors.setdefault(name, {})
                for metric, value in observed.items():
                    error[metric] = max(value, error.get(metric, 0.0))
    worst = max((value / by_id[name]["tolerances"][metric]) / fraction
                for name, metrics in errors.items() for metric, value in metrics.items())
    return {"changes": errors, "worst_normalized_drift": worst, "passes": worst <= 1}


def evaluate(protocol, candidate, project, cases, pw, env, *, deadline=None, check_stop=None, work_dir=None,
             evidence_root=None):
    run_options = {"deadline": deadline, "check_stop": check_stop, "work_dir": work_dir,
                   "evidence_root": evidence_root}
    base = run_cases(protocol, candidate, project, cases, pw, env, **run_options)
    if "convergence" not in protocol:
        return base
    check = protocol["convergence"]
    levels = check["levels"]
    cap = check.get("max_refinements", 0)
    mesh_step = [fine - initial for fine, initial in zip(levels[-1]["k_mesh"], check["base_k_mesh"])]
    base_settings = {"ecutwfc": candidate["ecutwfc"], "ecutrho": candidate["ecutrho"], "k_mesh": check["base_k_mesh"]}
    spent, index, history = base["cost_seconds"], 0, []
    for window in range(cap + 1):
        record = {"passes": False, "levels": [], "base_settings": base_settings}
        result = {**base, "reference_passes": base["passes"],
                  "base_worst_normalized_error": base["worst_normalized_error"], "convergence": record}
        previous = base
        for settings in levels:
            index += 1
            try:
                assessed = run_cases(protocol, candidate, project, cases, pw, env, level=settings,
                                     index=index, **run_options)
            except (ValueError, OSError) as exc:
                record["levels"].append({"settings": settings, "error": str(exc)})
                record["solver_error"] = str(exc)
                break
            fraction = check["tolerance_fraction"]
            record["levels"].append({"settings": settings, "assessment": assessed,
                                     "from_previous": numerical_drift(cases, previous, assessed, fraction),
                                     "from_base": numerical_drift(cases, base, assessed, fraction)})
            result["worst_normalized_error"] = max(result["worst_normalized_error"], assessed["worst_normalized_error"])
            spent += assessed["cost_seconds"]
            previous = assessed
        else:
            record["passes"] = all(level["from_previous"]["passes"] and level["from_base"]["passes"]
                                   for level in record["levels"])
        result["qualification_scf_seconds"] = spent
        result["passes"] = result["reference_passes"] and record["passes"] and all(
            level["assessment"]["passes"] for level in record["levels"])
        if cap:
            record["refinement_history"] = list(history)
        if record["passes"] or window == cap or "solver_error" in record:
            return result
        history.append({"base": base, "base_settings": base_settings, "levels": record["levels"]})
        base, base_settings = previous, levels[-1]
        tighter_basis = {**base_settings, "ecutwfc": base_settings["ecutwfc"] * 1.2,
                         "ecutrho": base_settings["ecutrho"] * 1.2}
        finer_mesh = [point + step for point, step in zip(base_settings["k_mesh"], mesh_step)]
        tighter_check = {**tighter_basis, "k_mesh": finer_mesh}
        if finer_mesh == base_settings["k_mesh"]:
            tighter_check.update(ecutwfc=tighter_basis["ecutwfc"] * 1.2,
                                 ecutrho=tighter_basis["ecutrho"] * 1.2)
        levels = [tighter_basis, tighter_check]


def pareto(results):
    frontier = pareto_frontier(
        results,
        get_id=lambda r: r["id"],
        get_error=lambda r: r["training"]["worst_normalized_error"],
        get_cost=lambda r: r["training"]["cost_seconds"],
        get_passes=lambda r: bool(r.get("training", {}).get("passes")),
    )
    return [r["id"] for r in frontier]


def order_trials(trials, search):
    strategy = search["strategy"]
    if strategy == "grid":
        return trials
    rng = random.Random(search["seed"])
    trials = sorted(trials, key=lambda trial: trial[0]["id"])
    rng.shuffle(trials)
    limit = search["max_trials"]
    if strategy == "random":
        return trials[:limit]

    # Reserve one slot per available engine/formulation per round. The seed
    # controls the first round's arm order and the candidate order in each arm.
    arms = defaultdict(deque)
    for trial in trials:
        candidate = trial[0]
        arms[candidate["engine"], candidate["family"]].append(trial)
    active = deque(deque(sorted(items, key=lambda t: not t[0].get("stock"))) for items in arms.values())
    selected = []
    while active and len(selected) < limit:
        arm = active.popleft()
        selected.append(arm.popleft())
        if arm:
            active.append(arm)
    return selected


def native_features(options):
    """Keep each named native control and channel as a distinct coordinate."""
    features = dict(options)

    def number_or_label(value):
        if re.fullmatch(NUMBER, value):
            converted = float(value.lower().replace("d", "e"))
            if math.isfinite(converted):
                return converted
        return value

    for entry in features.pop("engine_options", []):
        key, _, value = entry.partition("=")
        features[f"engine_options.{key}"] = number_or_label(value)
    for kind in ("channel_radii", "extra_projectors"):
        counts = defaultdict(int)
        for entry in features.pop(kind, []):
            channel, *values = entry.lower().split(":")
            for position, value in enumerate(values):
                features[f"{kind}.{channel}.{counts[channel]}.{position}"] = number_or_label(value)
            counts[channel] += 1
    return features


def posterior_scores(candidates, observed, domain):
    """GP posterior UCB over the native parameter grid in one arm."""
    if not observed:
        return [0.0] * len(candidates)
    features = {id(item): native_features(item["options"]) for item in domain}
    keys = sorted({key for item in features.values() for key in item})
    numeric = {}
    for key in keys:
        values = [item[key] for item in features.values() if key in item]
        if all(type(value) in (int, float) for value in values):
            numeric[key] = (min(values), max(values) - min(values))

    def kernel(a, b):
        features_a, features_b = features[id(a)], features[id(b)]
        distance = float(a["profile"] != b["profile"])
        distance += (math.log(a["ecutwfc"]) - math.log(b["ecutwfc"])) ** 2
        distance += (math.log(a["ecutrho"]) - math.log(b["ecutrho"])) ** 2
        for key in keys:
            x, y = features_a.get(key), features_b.get(key)
            if x == y:
                continue
            center, width = numeric.get(key, (0, 0))
            if width:
                # An inactive value has a separate activity coordinate,
                # which keeps the mixed kernel positive semidefinite.
                scaled_x = (x - center) / width if x is not None else 0.0
                scaled_y = (y - center) / width if y is not None else 0.0
                distance += (scaled_x - scaled_y) ** 2 + ((x is None) != (y is None))
            else:
                distance += 1
        return math.exp(-2 * distance)

    # Cholesky factor of K + noise I. Work in whitened coordinates so
    # candidates share the same factor and training residuals.
    factor = []
    whitened = []
    for i, (candidate, reward) in enumerate(observed):
        row = []
        for j, (other, _) in enumerate(observed[:i]):
            row.append((kernel(candidate, other) - sum(x * y for x, y in zip(row, factor[j]))) / factor[j][j])
        diagonal = math.sqrt(1.02 - sum(value**2 for value in row))
        whitened.append((reward - 0.5 - sum(x * y for x, y in zip(row, whitened))) / diagonal)
        factor.append([*row, diagonal])
    scores = []
    for candidate in candidates:
        projected = []
        for j, (other, _) in enumerate(observed):
            row = factor[j]
            projected.append((kernel(candidate, other) - sum(x * y for x, y in zip(projected, row))) / row[j])
        mean = 0.5 + sum(x * y for x, y in zip(projected, whitened))
        deviation = math.sqrt(max(0, 1 - sum(x**2 for x in projected)))
        scores.append(mean + deviation)
    return scores


RADIUS_ENGINES = {"ld1", "oncvpsp", "opium"}


def radius_probe(candidate, baseline, *, exact=False):
    options = dict(candidate["options"])
    scale = options.pop("rcut_scale", None)
    lower, upper = (0.8, 1.2) if exact else (0.9, 1.1)
    if (type(scale) in (int, float) and lower <= scale <= upper and scale != 1
            and options == baseline["options"] and all(
                candidate.get(k) == baseline.get(k) for k in ("profile", "params", "ecutwfc", "ecutrho"))):
        return scale
    return None


def attach_radius_maps(candidates):
    """Freeze exact recipient decks before observing any solver results."""
    stocks = {c["engine"]: c for c in candidates
              if c["family"] == "nc" and c["engine"] in RADIUS_ENGINES and c.get("stock")}
    by_engine = defaultdict(set)
    for candidate in candidates:
        engine = candidate["engine"]
        if candidate["family"] == "nc" and engine in stocks:
            scale = radius_probe(candidate, stocks[engine], exact=True)
            if scale is not None and not candidate.get("transfer_only"):
                by_engine[engine].add(scale)
    names = {c["id"] for c in candidates}
    existing = {(c["engine"], c["options"].get("rcut_scale")): c for c in candidates
                if c["family"] == "nc" and c["engine"] in stocks and
                radius_probe(c, stocks[c["engine"]], exact=True) is not None}
    extra = []
    for engine, stock in sorted(stocks.items()):
        others = set().union(*(scales for name, scales in by_engine.items() if name != engine))
        for i, scale in enumerate(sorted(others), 1):
            if (engine, scale) not in existing:
                name = f"{engine}-nc-map-{i:03d}"
                if name in names:
                    raise ValueError(f"candidate id reserved for radius transfer: {name}")
                extra.append({**stock, "id": name, "stock": False, "transfer_only": True,
                              "options": {**stock["options"], "rcut_scale": scale}})
    if len(candidates) + len(extra) > 256:
        raise ValueError("candidate grid plus radius maps exceeds 256; narrow the search")
    return candidates + extra


def control_probe(candidate, baseline):
    if any(candidate.get(k) != baseline.get(k) for k in ("profile", "params", "ecutwfc", "ecutrho")):
        return ()
    base, current = baseline["options"], candidate["options"]
    if base.keys() - current.keys():
        return ()
    changes = tuple(sorted((k, v) for k, v in current.items() if base.get(k) != v))
    arm = candidate["engine"], candidate["family"]
    return changes if changes and all(portable_control(arm, k, v) for k, v in changes) else ()


def attach_control_maps(candidates):
    """Predeclare exact one- or multi-control variants in compatible native decks."""
    stocks = {(c["engine"], c["family"]): c for c in candidates if c.get("stock")}
    probes = defaultdict(set)
    existing = defaultdict(set)
    for candidate in candidates:
        arm = candidate["engine"], candidate["family"]
        if arm in stocks and (signature := control_probe(candidate, stocks[arm])):
            existing[arm].add(signature)
            if not candidate.get("transfer_only"):
                probes[arm].add(signature)
    names = {c["id"] for c in candidates}
    extra = []
    for arm, stock in sorted(stocks.items()):
        eligible = {
            signature for donor, signatures in probes.items() if arm[0] != donor[0] and arm[1] == donor[1]
            for signature in signatures if all(portable_control(arm, key, value) and
            stock["options"].get(key) != value for key, value in signature)
        }
        for i, signature in enumerate(sorted(eligible), 1):
            if signature in existing[arm]:
                continue
            name = f"{arm[0]}-{arm[1]}-control-map-{i:03d}"
            if name in names:
                raise ValueError(f"candidate id reserved for native transfer: {name}")
            extra.append({**stock, "id": name, "stock": False, "transfer_only": True,
                          "options": {**stock["options"], **dict(signature)}})
    if len(candidates) + len(extra) > 256:
        raise ValueError("candidate grid plus native maps exceeds 256; narrow the search")
    return candidates + extra


def transfer_proposal(arms, results, fraction, *, exact=False, native=False, blocked=()):
    """Prioritize a preregistered recipient trial using resolved training evidence."""
    stock = {}
    for result in results:
        candidate = result["candidate"]
        if candidate.get("stock"):
            stock[candidate["engine"], candidate["family"]] = result

    def score(result):
        assessment = result["training"]
        drift = max(level[edge]["worst_normalized_drift"]
                    for level in assessment["convergence"]["levels"]
                    for edge in ("from_base", "from_previous"))
        return assessment["worst_normalized_error"], drift * fraction

    def resolved(result):
        return result and result.get("training", {}).get("convergence", {}).get("passes")

    choices = []
    for donor in results:
        candidate = donor["candidate"]
        engine, family = candidate["engine"], candidate["family"]
        baseline = stock.get((engine, family))
        if not resolved(baseline) or not resolved(donor) or (candidate.get("transfer_only") and not native):
            continue
        if not native and (family != "nc" or engine not in RADIUS_ENGINES):
            continue
        probe = (control_probe(candidate, baseline["candidate"]) if native
                 else radius_probe(candidate, baseline["candidate"], exact=exact))
        if not probe:
            continue
        base_error, base_drift = score(baseline)
        donor_error, donor_drift = score(donor)
        excess = base_error - donor_error - base_drift - donor_drift
        if excess <= 0.05:
            continue
        for arm, pending in arms.items():
            if arm[0] == engine or arm[1] != family or arm in blocked or not resolved(stock.get(arm)):
                continue
            if not native and arm[0] not in RADIUS_ENGINES:
                continue
            for position, (recipient, _) in enumerate(pending):
                target = (control_probe(recipient, stock[arm]["candidate"]) if native
                          else radius_probe(recipient, stock[arm]["candidate"], exact=exact))
                if not target:
                    continue
                matches = target == probe if exact else (probe - 1) * (target - 1) > 0
                if matches:
                    choices.append((excess, 0 if exact else -abs(target - probe), donor["id"], arm, position))
    return max(choices) if choices else None


def adaptive_trials(trials, search, results, decisions, convergence_fraction=1.0, selection="cost"):
    """Sample every arm once when budget permits, then use objective-aware UCB."""
    arms = defaultdict(deque)
    costs = defaultdict(list)
    rewards = defaultdict(list)
    observed = defaultdict(list)
    domains = defaultdict(list)
    reserves = defaultdict(list)
    regular = []
    for candidate, command in trials:
        if candidate.get("transfer_only"):
            reserves[(candidate["engine"], candidate["family"])].append((candidate, command))
        else:
            regular.append((candidate, command))
    exact = search.get("transfer_exact", False)
    native = search.get("transfer_native", False)
    seeded = order_trials(regular, {**search, "strategy": "random", "max_trials": len(regular)})
    for candidate, command in seeded:
        arm = candidate["engine"], candidate["family"]
        arms[arm].append((candidate, command))
        domains[arm].append(candidate)
    for arm, pending in arms.items():
        arms[arm] = deque(sorted(pending, key=lambda trial: not trial[0].get("stock")))
    for index in range(search["max_trials"]):
        untried = [arm for arm in arms if not rewards[arm]]
        proposal = None
        transferred = Counter((entry["engine"], entry["family"]) for entry in decisions if "transfer" in entry)
        blocked = {arm for arm, count in transferred.items() if count >= (2 if native else 1)}
        available = arms if not exact else {arm: [*arms.get(arm, []), *reserves.get(arm, [])]
                                            for arm in dict.fromkeys((*arms, *reserves))}
        if not untried and search.get("transfer_radii") and (exact or not transferred):
            proposal = transfer_proposal(available, results[:index], convergence_fraction,
                                         exact=exact, native=native, blocked=blocked)
        if untried:
            arm = untried[0]
            reason = {"stage": "initial exploration"}
        elif proposal:
            excess, _, donor_id, arm, position = proposal
            reason = {"stage": "native control transfer trial" if native else "radius transfer trial",
                      "transfer": {"donor_id": donor_id, "resolved_margin": excess}}
        elif not arms:
            break
        else:
            typical_cost = statistics.median(cost for values in costs.values() for cost in values)
            scores = {}
            for a in arms:
                explore = math.sqrt(2 * math.log(index) / len(rewards[a]))
                if selection == "accuracy":
                    exploit = 0.65 * max(rewards[a]) + 0.35 * statistics.mean(rewards[a])
                    scores[a] = exploit + explore
                elif selection == "pareto":
                    exploit = 0.55 * max(rewards[a]) + 0.45 * statistics.mean(rewards[a])
                    cost_scale = math.pow(max(0.1, statistics.median(costs[a]) / typical_cost), 0.25)
                    scores[a] = (exploit + explore) / cost_scale
                else:
                    scores[a] = (statistics.mean(rewards[a]) + explore) / math.sqrt(statistics.median(costs[a]) / typical_cost)
            arm = max(scores, key=scores.get)
            reason = {"stage": f"{selection}-aware UCB" if selection != "cost" else "cost-aware UCB",
                      "scores": [{"engine": key[0], "family": key[1], "score": value}
                                 for key, value in scores.items()]}
        if proposal:
            candidate, command = available[arm][position]
            if candidate.get("transfer_only"):
                reserves[arm].remove((candidate, command))
            else:
                del arms[arm][position]
            if native:
                stock = next(row[0] for row in regular if row[0].get("stock") and
                             (row[0]["engine"], row[0]["family"]) == arm)
                reason["transfer"].update(mode="exact native controls", applied_controls=dict(control_probe(candidate, stock)))
            elif exact:
                reason["transfer"].update(mode="exact relative radius scale",
                                          applied_scale=candidate["options"]["rcut_scale"])
        elif search.get("strategy") == "bayesian" and observed[arm]:
            scores = posterior_scores([item for item, _ in arms[arm]], observed[arm], domains[arm])
            position = max(range(len(scores)), key=scores.__getitem__)
            candidate, command = arms[arm][position]
            del arms[arm][position]
            reason["parameter_acquisition"] = {"kind": "GP-UCB", "score": scores[position]}
        else:
            candidate, command = arms[arm].popleft()
        if arm in arms and not arms[arm]:
            del arms[arm]
        decisions.append({"id": candidate["id"], "engine": arm[0], "family": arm[1], **reason})
        yield candidate, command
        trial = results[index]
        assessment = trial.get("training", {})
        # Stable feasible trials earn [0.5, 1]; other measured trials earn
        # less than 0.5. Failed generation or evaluation earns zero.
        error = assessment.get("worst_normalized_error")
        reward = trial_reward(assessment.get("passes"), error)
        rewards[arm].append(reward)
        observed[arm].append((candidate, reward))
        costs[arm].append(max(0.001, trial["trial_cpu_seconds"] + trial.get("prior_interrupted_cpu_seconds", 0)))


@contextmanager
def lock_run(output):
    fd = os.open(output, os.O_RDONLY | os.O_DIRECTORY)
    try:
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as error:
            raise ValueError("another design process owns this output directory") from error
        yield
    finally:
        os.close(fd)


def resolve_design_cores(args=None):
    raw = getattr(args, "cores", None) if args is not None else None
    if raw is None or str(raw).strip() == "":
        raw = os.environ.get("DESIGN_CORES", "1")
    text = str(raw).strip().lower()
    avail = len(os.sched_getaffinity(0)) if hasattr(os, "sched_getaffinity") else (os.cpu_count() or 1)
    avail = max(1, avail)
    if text == "auto":
        return avail
    try:
        n = int(text)
    except ValueError as exc:
        raise ValueError(f"invalid --cores / DESIGN_CORES value {raw!r}; use a positive integer or 'auto'") from exc
    if n < 1:
        raise ValueError(f"--cores / DESIGN_CORES must be >= 1 or 'auto', got {n}")
    return min(n, avail)


def resolve_omp_threads(cores):
    raw = os.environ.get("OMP_THREADS", "").strip()
    if raw and raw.lower() != "auto":
        try:
            n = int(raw)
        except ValueError as exc:
            raise ValueError(f"invalid OMP_THREADS value {raw!r}; use a positive integer or 'auto'") from exc
        if n > 1:
            return min(n, max(1, cores))
    return max(1, int(cores))


@contextmanager
def core_allocation(search, *, plan, cores=1):
    if plan or "training_core_hours" not in search:
        yield None
        return
    if not hasattr(os, "sched_getaffinity"):
        if cores > 1:
            yield None
            return
        raise ValueError("training_core_hours requires Linux CPU affinity")
    cpus = os.sched_getaffinity(0)
    chosen = sorted(cpus)[:max(1, min(int(cores), len(cpus)))]
    os.sched_setaffinity(0, set(chosen))
    try:
        yield chosen[0] if len(chosen) == 1 else tuple(chosen)
    finally:
        os.sched_setaffinity(0, cpus)


def local_catalog(route):
    response = subprocess.run([str(ROOT / "pseudoforge"), "api", "GET", route],
                              capture_output=True, text=True, check=True, timeout=30)
    return json.loads(response.stdout)


def command_refusal(command):
    checked = subprocess.run([str(ROOT / "pseudoforge"), "build-command", *command[2:]],
                             capture_output=True, text=True, timeout=60)
    return (checked.stderr.strip() or "incompatible generation settings") if checked.returncode else None


def validate_commands(protocol, commands):
    # Use exactly the same capability checks as ordinary Bash generation.
    found = next((item for item in local_catalog("/api/xc") if item["id"] == protocol["xc"]), None)
    if not found or found.get("status") == "proxy":
        raise ValueError("design requires a native XC functional; functional proxies cannot match its references")
    for candidate, command in zip(protocol["candidates"], commands):
        if reason := command_refusal(command):
            raise ValueError(f"{candidate['id']}: unsupported generation settings: {reason}")


def execution_identity_for_engines(engine_names, pw, env, *, extra_engine_binaries=None):
    # Fingerprint installed source as well as the actual engine paths; this
    # also works for installations that do not have Git metadata.
    source = hashlib.sha256()
    paths = [ROOT / "pseudoforge", *ROOT.glob("lib/*.sh"), *ROOT.glob("tools/*.py"),
             *ROOT.glob("lib/patches/**/*"), *ROOT.glob("tools/awk/*.awk"), *ROOT.glob("data/**/*")]
    for path in sorted(p for p in paths if p.is_file()):
        source.update(f"{path.relative_to(ROOT)}={digest(path)}\n".encode())
    engines = {}
    for name in sorted(set(engine_names)):
        resolved = subprocess.run([str(ROOT / "pseudoforge"), "engines", "path", name],
                                  env=env, capture_output=True, text=True, timeout=30)
        path = Path(resolved.stdout.strip())
        engines[name] = ({"path": str(path.resolve()), "sha256": digest(path)}
                         if not resolved.returncode and path.is_file() else None)
    if extra_engine_binaries:
        for key, value in extra_engine_binaries.items():
            engines[key] = value
    rc = Path(env.get("PF_RC") or (Path.home() / ".pseudoforgerc")).resolve()
    return {
        "source_sha256": source.hexdigest(),
        "engine_binaries": engines,
        "config_sha256": digest(rc) if rc.is_file() else None,
        "solver": {"path": str(Path(pw).resolve()), "sha256": digest(pw)} if pw else None,
        "mpi_btl": env.get("OMPI_MCA_btl"),
    }


def execution_identity(protocol, pw, env):
    return execution_identity_for_engines((c["engine"] for c in protocol["candidates"]), pw, env)


def archive_protocol(protocol, original, archive):
    if any(archive.is_relative_to(Path(c["params"])) for c in protocol["candidates"] if "params" in c):
        raise ValueError("use a design output outside the supplied native input directory")
    archive.mkdir()
    (archive / "original.json").write_bytes(original)
    portable = json.loads(json.dumps(protocol))
    for case in portable["benchmarks"]:
        snapshot = archive / (case["id"] + ".in")
        shutil.copyfile(case["input"], snapshot)
        if digest(snapshot) != case.pop("input_sha256"):
            raise ValueError("a benchmark changed during validation; repeat with immutable inputs")
        case["input"] = snapshot.name
        case.pop("composition")
    for symbol, file in portable["fixed_pseudos"].items():
        snapshot = archive / (symbol + ".fixed.UPF")
        original_digest = digest(file)
        shutil.copyfile(file, snapshot)
        if digest(snapshot) != original_digest:
            raise ValueError(f"{symbol}: fixed pseudopotential changed during snapshot")
        portable["fixed_pseudos"][symbol] = snapshot.name
    sources = {}
    for candidate in portable["candidates"]:
        candidate.pop("grid", None)
        if "params" in candidate:
            source = Path(candidate["params"])
            if source not in sources:
                target = archive / "native" / candidate["id"]
                for file in native_files(source):
                    snapshot = target / file.relative_to(source)
                    snapshot.parent.mkdir(parents=True, exist_ok=True)
                    checksum = digest(file)
                    shutil.copyfile(file, snapshot)
                    if digest(snapshot) != checksum:
                        raise ValueError("a native input changed during snapshot")
                sources[source] = str(target.relative_to(archive))
            candidate["params"] = sources[source]
    write_json(archive / "protocol.json", portable)
    files = sorted(file for file in archive.rglob("*") if file.is_file())
    sync_evidence(files, archive)
    return {str(file.relative_to(archive)): digest(file) for file in files}


def verify_inputs(archive, hashes):
    files = native_files(archive)
    if {str(file.relative_to(archive)) for file in files} != hashes.keys():
        raise ValueError("checkpoint input inventory differs from its recorded files")
    for name, checksum in hashes.items():
        if digest(archive / name) != checksum:
            raise ValueError(f"checkpoint input differs from its recorded checksum: {name}")


def project_hashes(project):
    return {file.name: digest(file) for file in sorted((project / "pseudos").iterdir())
            if file.is_file() and file.suffix.lower() == ".upf"}


def system_id(path):
    try:
        return Path(path).read_text().strip() or None
    except OSError:
        return None


def boot_id():
    return system_id("/proc/sys/kernel/random/boot_id")


def machine_id():
    identifier = system_id("/etc/machine-id")
    return hashlib.sha256(identifier.encode()).hexdigest() if identifier else None


def active_attempt(candidate_id, path, phase, **fields):
    return {"id": candidate_id, "path": str(path), "phase": phase,
            "boot_id": boot_id(), "machine_id": machine_id(), "started_unix": time.time(), **fields}


def training_budget(search):
    if "training_core_hours" in search:
        return search["training_core_hours"] * 3600
    if "training_wall_hours" in search and search["training_wall_hours"] is not None:
        return search["training_wall_hours"] * 3600
    return search.get("training_wall_seconds")


def recover_attempt(report):
    """Cross a verified reboot boundary, keeping uncertain work out of CPU totals."""
    checkpoint = report["checkpoint"]
    active = checkpoint["active"]
    current = boot_id()
    machine = machine_id()
    if (not machine or active.get("machine_id") != machine or
            not current or not active.get("boot_id") or active["boot_id"] == current):
        raise ValueError("an unclean active attempt requires a verified system reboot before recovery")
    accounting = report["resource_accounting"]
    elapsed = time.time() - active["started_unix"]
    charged = max(0, elapsed)
    budget_cfg = report.get("search") or report.get("limits", {})
    if active["phase"] == "training":
        budget = training_budget(budget_cfg)
        spent = accounting["training_active_wall_seconds"]
        if budget is not None:
            remaining = max(0, budget - spent)
            charged = remaining if elapsed < 0 else min(charged, remaining)
        accounting["training_active_wall_seconds"] += charged
        if "training_core_hours" in budget_cfg:
            accounting["training_elapsed_core_hours"] = accounting["training_active_wall_seconds"] / 3600
    else:
        # Actual CPU and wall time lost on reboot cannot be reconstructed.
        charged = 0
    checkpoint["interruptions"].append({**active, "reason": "verified_reboot",
                                        "cpu_seconds": None, "wall_seconds": None,
                                        "charged_training_wall_seconds": charged})
    checkpoint["active"] = None


def outcome(report):
    checkpoint = report.get("checkpoint", {})
    if report.get("plan_only"):
        return "planned"
    if checkpoint.get("paused"):
        return "paused"
    if report.get("mode") == "native-screen":
        if checkpoint.get("phase") in ("training", "qualifying"):
            return checkpoint["phase"]
        if report.get("material_reference"):
            return "selected_qualified" if report.get("material_recommendations") else "no_verified_candidate"
        if report.get("recommendations"):
            return "cutoff_qualified"
        if report.get("native_finalists") or any(arm.get("native_choice") for arm in report.get("arms", [])):
            return "native_screened"
        if any(row.get("status") == "generated" for arm in report.get("arms", []) for row in arm.get("trials", [])):
            return "generated"
        return "no_verified_candidate"
    if checkpoint.get("phase") in ("training", "heldout"):
        return checkpoint["phase"]
    if report.get("qualify_top"):
        choice = report.get("recommended")
        if not choice:
            return "no_verified_candidate"
        if choice["id"] == report["selected"]:
            return "selected_qualified"
        if choice["id"] == (report.get("baseline") or {}).get("id"):
            return "baseline_qualified"
        return "alternative_qualified"
    if report.get("meets_reference_constraints"):
        return "selected_qualified"
    if (report.get("baseline") or {}).get("qualified"):
        return "baseline_qualified"
    return "no_verified_candidate"


def progress(report):
    checkpoint = report.get("checkpoint", {})
    if report.get("mode") == "native-screen":
        arms = report.get("arms", [])
        completed_trials = sum(len(arm.get("trials", [])) for arm in arms)
        recs = report.get("material_recommendations")
        if recs is None:
            recs = report.get("recommendations", [])
        return {
            "schema_version": 1,
            "mode": "native-screen",
            "outcome": outcome(report),
            "phase": checkpoint.get("phase", "plan" if report.get("plan_only") else "legacy"),
            "stop_reason": report.get("stop_reason"),
            "limits": report.get("limits"),
            "paused": checkpoint.get("paused", False),
            "active": checkpoint.get("active"),
            "completed_trials": completed_trials,
            "attempts": checkpoint.get("scheduler", {}).get("attempts", completed_trials),
            "selection_objective": report.get("selection_objective", "accuracy"),
            "recommended": recs,
            "material_recommendations": report.get("material_recommendations"),
            "verified_material_finalists": report.get("verified_material_finalists", []),
            "overall_material_recommendation": report.get("overall_material_recommendation"),
            "pareto": report.get("pareto"),
            "native_finalists": report.get("native_finalists", []),
            "resource_accounting": report.get("resource_accounting"),
            "arms": [
                {
                    "engine": arm["engine"],
                    "family": arm["family"],
                    "completed_trials": len(arm.get("trials", [])),
                    "available_controls": sorted(arm.get("search_space") or {}),
                    "tested_controls": sorted({key for trial in arm.get("trials", [])
                                               for key in trial.get("search_values", {})}),
                    "optimization": arm.get("optimization"),
                    "material_selection": (arm.get("material_selection") or {}).get("id")
                    if isinstance(arm.get("material_selection"), dict) else None,
                }
                for arm in arms
            ],
        }
    return {
        "schema_version": 1,
        "outcome": outcome(report),
        "phase": checkpoint.get("phase", "plan" if report.get("plan_only") else "legacy"),
        "paused": checkpoint.get("paused", False),
        "active": checkpoint.get("active"),
        "completed_trials": len(report["results"]),
        "selected": report["selected"],
        "recommended": report.get("recommended"),
        "meets_reference_constraints": report.get("meets_reference_constraints", False),
        "baseline": (report.get("baseline") or {}).get("id"),
        "resource_accounting": report.get("resource_accounting"),
    }


def save_report(path, report):
    report["outcome"] = outcome(report)
    write_json(path, report)


def rank_trial(item, assessment, objective, *, on_frontier=True, scale=None):
    return rank_tuple(
        assessment["worst_normalized_error"],
        assessment["cost_seconds"],
        objective,
        item["id"],
        on_frontier=on_frontier,
        scale=scale,
    )


def recommend(report, candidate_id, scope):
    item = next(item for item in report["results"] if item["id"] == candidate_id)
    pseudos = {name: checksum for name, checksum in item["pseudo_sha256"].items()
               if not name.endswith(".fixed.UPF")}
    report["recommended"] = {
        "id": candidate_id, "candidate": item["candidate"], "project": item["project"],
        "pseudo_sha256": pseudos, "scope": scope,
    }


def design_exit_status(report):
    qualified = report.get("recommended") if report.get("qualify_top") else report["meets_reference_constraints"]
    return 0 if qualified else 2


def run_training(protocol, output, report, commands, pw, env, check_stop, *, solver_env=None):
    dft_env = solver_env or env
    checkpoint = report["checkpoint"]
    search = report["search"]
    accounting = report["resource_accounting"]
    results = report["results"]
    elapsed_before = accounting["training_active_wall_seconds"]
    started = time.monotonic()
    budget = training_budget(search)
    deadline = None if budget is None else started + max(0, budget - elapsed_before)

    def save():
        elapsed = elapsed_before + time.monotonic() - started
        accounting["training_active_wall_seconds"] = elapsed
        if "training_core_hours" in search:
            accounting["training_elapsed_core_hours"] = elapsed / 3600
        save_report(output / "report.json", report)

    train = [case for case in protocol["benchmarks"] if case["split"] == "train"]
    trials = list(zip(protocol["candidates"], commands))
    decisions = []
    adaptive = search["strategy"] in ("adaptive", "bayesian")
    fraction = protocol.get("convergence", {}).get("tolerance_fraction", 1.0)
    selection_obj = report.get("selection_objective", "cost")
    schedule = (adaptive_trials(trials, search, results, decisions, fraction, selection=selection_obj)
                if adaptive else order_trials(trials, search))
    for index, (candidate, command) in enumerate(schedule):
        candidate_id = candidate["id"]
        if index < len(results):
            if (results[index]["id"] != candidate_id or
                    (adaptive and decisions[-1] != search["decisions"][index])):
                raise ValueError("checkpoint search history does not match the replayed schedule")
            continue
        try:
            check_stop()
        except DesignInterrupted:
            save()
            raise
        if deadline is not None and time.monotonic() >= deadline:
            search["stop_reason"] = "training budget exhausted"
            break
        prior = [entry for entry in checkpoint["interruptions"] if entry.get("id") == candidate_id
                 and entry["phase"] == "training"]
        path = Path(candidate_id) if not prior else Path(".attempts", candidate_id, str(len(prior) + 1))
        project = output / path
        log = output / (candidate_id + ".generation.log") if not prior else project.with_suffix(".generation.log")
        log.parent.mkdir(parents=True, exist_ok=True)
        checkpoint["active"] = active_attempt(candidate_id, path, "training")
        save()
        item = {"id": candidate_id, "candidate": candidate, "status": "failed", "project": str(path)}
        trial_start = time.monotonic()
        cpu_before = child_cpu_seconds()
        interrupted = None
        try:
            try:
                execute([*command[:-1], str(project)], ROOT, log, env, protocol["timeout_seconds"],
                        deadline=deadline, check_stop=check_stop)
            finally:
                item["generation_wall_seconds"] = time.monotonic() - trial_start
                item["generation_cpu_seconds"] = child_cpu_seconds() - cpu_before
            for symbol, file in protocol["fixed_pseudos"].items():
                shutil.copyfile(file, project / "pseudos" / (symbol + ".fixed.UPF"))
            item["pseudo_sha256"] = project_hashes(project)
            sync_evidence((project / "pseudos" / name for name in item["pseudo_sha256"]), output)
            item["training"] = evaluate(protocol, candidate, project, train, pw, dft_env,
                                        deadline=deadline, check_stop=check_stop, evidence_root=output)
            item["status"] = "evaluated"
        except DesignInterrupted as error:
            interrupted = error
        except (ValueError, OSError) as error:
            item["error"] = str(error)
        item["trial_wall_seconds"] = time.monotonic() - trial_start
        item["trial_cpu_seconds"] = child_cpu_seconds() - cpu_before
        accounting["generation_cpu_seconds"] += item["generation_cpu_seconds"]
        accounting["training_trial_cpu_seconds"] += item["trial_cpu_seconds"]
        accounting["training_trial_wall_seconds"] += item["trial_wall_seconds"]
        active = checkpoint["active"]
        checkpoint["active"] = None
        if interrupted:
            checkpoint["paused"] = True
            checkpoint["interruptions"].append({**active, "signal": interrupted.signum,
                                                "cpu_seconds": item["trial_cpu_seconds"],
                                                "wall_seconds": item["trial_wall_seconds"]})
            save()
            raise interrupted
        if prior:
            item["prior_interrupted_cpu_seconds"] = sum(entry["cpu_seconds"] or 0 for entry in prior)
        results.append(item)
        search["trial_order"].append(candidate_id)
        if adaptive:
            search["decisions"].append(decisions[-1])
        save()
        print(candidate_id, item["status"], flush=True)
    if deadline is not None and time.monotonic() >= deadline:
        search["stop_reason"] = "training budget exhausted"
    if "portfolio" in report:
        stock_trials = [item for item in results if item["candidate"].get("stock")]
        report["portfolio"]["stock_attempts"] = len(stock_trials)
        report["portfolio"]["stock_evaluations"] = sum(item["status"] == "evaluated" for item in stock_trials)
    if search.get("transfer_radii"):
        search["transfer_trials"] = sum("transfer" in entry for entry in search["decisions"])

    report["pareto"] = pareto(results)
    feasible = [item for item in results if item.get("training", {}).get("passes")]
    if feasible:
        ranked = rank_candidates(
            feasible,
            report["selection_objective"],
            get_id=lambda item: item["id"],
            get_error=lambda item: item["training"]["worst_normalized_error"],
            get_cost=lambda item: item["training"]["cost_seconds"],
        )
        feasible = ranked["ranked"]
        report["pareto_domain"] = {
            "selection_objective": report["selection_objective"],
            "frontier_ids": ranked["frontier_ids"],
            "utopia_scale": ranked["utopia_scale"],
            "note": "Comparable training candidates for the declared element, XC, relativity, and QE settings.",
        }
        winner = feasible[0]
        report["selected"] = winner["id"]
        arm = (winner["candidate"]["engine"], winner["candidate"]["family"])
        baseline = next((item for item in results if item["candidate"].get("stock") and
                         (item["candidate"]["engine"], item["candidate"]["family"]) == arm and
                         item.get("pseudo_sha256")), None)
        if baseline:
            report["baseline"] = {"id": baseline["id"], "test": None, "qualified": False}
        if limit := report.get("qualify_top"):
            finalists = feasible[:limit]
            ids = [item["id"] for item in finalists]
            arms = {(item["candidate"]["engine"], item["candidate"]["family"]) for item in finalists}
            ids.extend(item["id"] for item in results if item["id"] not in ids and
                       item["candidate"].get("stock") and item.get("pseudo_sha256") and
                       (item["candidate"]["engine"], item["candidate"]["family"]) in arms)
            report["qualification"] = {"shortlist": ids, "results": [], "locked": None, "audit": None}
        checkpoint["phase"] = "heldout"
    else:
        checkpoint["phase"] = "complete"
    save()


def holdout_attempt(protocol, output, report, pw, env, check_stop, *, role, candidate_id):
    check_stop()
    checkpoint = report["checkpoint"]
    item = next(item for item in report["results"] if item["id"] == candidate_id)
    project = output / item["project"]
    split = "audit" if role == "audit" else "test"
    heldout = [case for case in protocol["benchmarks"] if case["split"] == split]
    retries = sum(entry["phase"] == "heldout" and entry["id"] == candidate_id and
                  entry.get("role", role) == role
                  for entry in checkpoint["interruptions"])
    work_dir = project / role if role in ("qualification", "audit") else project
    if retries:
        work_dir = work_dir / ".heldout-retries" / str(retries + 1)
    path = work_dir.relative_to(output)
    checkpoint["active"] = active_attempt(candidate_id, path, "heldout", role=role)
    save_report(output / "report.json", report)
    started = time.monotonic()
    cpu_before = child_cpu_seconds()
    interrupted = None
    try:
        assessment = evaluate(protocol, item["candidate"], project, heldout, pw, env,
                              check_stop=check_stop, work_dir=work_dir, evidence_root=output)
    except DesignInterrupted as error:
        interrupted = error
    except (ValueError, OSError) as error:
        assessment = {"passes": False, "error": str(error)}
    cpu = child_cpu_seconds() - cpu_before
    elapsed = time.monotonic() - started
    accounting = report["resource_accounting"]
    accounting["heldout_cpu_seconds"] = accounting.get("heldout_cpu_seconds", 0) + cpu
    accounting["heldout_wall_seconds"] = accounting.get("heldout_wall_seconds", 0) + elapsed
    active = checkpoint["active"]
    checkpoint["active"] = None
    if interrupted:
        checkpoint["paused"] = True
        checkpoint["interruptions"].append({**active, "signal": interrupted.signum,
                                            "cpu_seconds": cpu, "wall_seconds": elapsed})
    else:
        assessment["project"] = str(path)
        assessment["wall_seconds"] = elapsed
        assessment["cpu_seconds"] = cpu
        qualified = assessment["passes"] and "synthetic-test" not in report["reference_kinds"]
        if role == "selected":
            report["test"] = assessment
            report["meets_reference_constraints"] = qualified
        elif role == "baseline":
            report["baseline"].update(test=assessment, qualified=qualified)
        elif role == "audit":
            report["qualification"]["audit"] = {"id": candidate_id, "test": assessment, "qualified": qualified}
        else:
            report["qualification"]["results"].append({"id": candidate_id, "test": assessment, "qualified": qualified})
    save_report(output / "report.json", report)
    if interrupted:
        raise interrupted


def run_heldout(protocol, output, report, pw, env, check_stop):
    pool = report.get("qualification")
    if pool is not None:
        independent = any(case["split"] == "audit" for case in protocol["benchmarks"])
        completed = {entry["id"] for entry in pool["results"]}
        for candidate_id in pool["shortlist"]:
            if candidate_id not in completed:
                holdout_attempt(protocol, output, report, pw, env, check_stop,
                                role="qualification", candidate_id=candidate_id)
        by_id = {entry["id"]: entry for entry in pool["results"]}
        selection = by_id[report["selected"]]
        report["test"] = selection["test"]
        report["meets_reference_constraints"] = selection["qualified"] and not independent
        if baseline := report.get("baseline"):
            entry = by_id[baseline["id"]]
            baseline.update(test=entry["test"], qualified=entry["qualified"])
        qualified = [entry for entry in pool["results"] if entry["qualified"]]
        if qualified:
            if pool["locked"] is None:
                pool["locked"] = rank_candidates(
                    qualified,
                    report["selection_objective"],
                    get_id=lambda entry: entry["id"],
                    get_error=lambda entry: entry["test"]["worst_normalized_error"],
                    get_cost=lambda entry: entry["test"]["cost_seconds"],
                )["ranked"][0]["id"]
                save_report(output / "report.json", report)
            if independent:
                if pool["audit"] is None:
                    holdout_attempt(protocol, output, report, pw, env, check_stop,
                                    role="audit", candidate_id=pool["locked"])
                if pool["audit"]["qualified"]:
                    recommend(report, pool["locked"], "independent_audit")
                    report["meets_reference_constraints"] = pool["locked"] == report["selected"]
            else:
                recommend(report, pool["locked"], "qualification_cases")
    else:
        run_paired_heldout(protocol, output, report, pw, env, check_stop)
        if report["meets_reference_constraints"]:
            recommend(report, report["selected"], "heldout_selection")
        elif (baseline := report.get("baseline")) and baseline["qualified"]:
            recommend(report, baseline["id"], "heldout_baseline")
    report["checkpoint"]["phase"] = "complete"
    save_report(output / "report.json", report)


def run_paired_heldout(protocol, output, report, pw, env, check_stop):
    if report["test"] is None:
        holdout_attempt(protocol, output, report, pw, env, check_stop,
                        role="selected", candidate_id=report["selected"])
    baseline = report.get("baseline")
    if baseline is not None and baseline["test"] is None:
        if baseline["id"] == report["selected"]:
            baseline.update(test=report["test"], qualified=report["meets_reference_constraints"])
        else:
            holdout_attempt(protocol, output, report, pw, env, check_stop,
                            role="baseline", candidate_id=baseline["id"])


def design_run(args, output, check_stop):
    setup_start = time.monotonic()
    setup_cpu = child_cpu_seconds()
    path = output / "report.json"
    archive = output / "protocol-inputs"
    if args.resume:
        report = json.loads(path.read_text())
        checkpoint = report.get("checkpoint", {})
        if checkpoint.get("version") != 1:
            raise ValueError("this report has no resumable design checkpoint")
        if checkpoint["phase"] == "complete":
            print(json.dumps(progress(report)))
            return design_exit_status(report)
        verify_inputs(archive, checkpoint["inputs"])
        protocol = load_protocol(archive / "protocol.json")
        for item in report["results"]:
            if item.get("pseudo_sha256") is not None and project_hashes(output / item["project"]) != item["pseudo_sha256"]:
                raise ValueError(f"{item['id']}: checkpoint pseudopotential checksum mismatch")
    else:
        if any(output.iterdir()):
            raise ValueError("output must be a new or empty directory; existing runs are never removed")
        protocol_path = args.protocol.resolve(strict=True)
        original = protocol_path.read_bytes()
        protocol = load_protocol(
            protocol_path,
            args.auto_settings,
            args.fixed_native,
            args.vary_native,
            args.qualify_top,
            selection=getattr(args, "selection", None),
        )
        if args.expect and tuple(args.expect) != (protocol["element"], protocol["xc"], protocol["relativity"]):
            raise ValueError("reference protocol must match the selected element, XC and relativity")
        if protocol_path.read_bytes() != original:
            raise ValueError("the protocol changed while loading it")
    commands = [generation_args(protocol, candidate, output / candidate["id"])
                for candidate in protocol["candidates"]]
    trials = list(zip(protocol["candidates"], commands))
    search = protocol.get("search", {"strategy": "grid", "max_trials": len(trials)})
    if not args.resume and "portfolio_discovery" in protocol:
        included = sorted({f"{c['engine']}/{c['family']}" for c in protocol["candidates"]})
        print("Included for QE: " + ", ".join(included), flush=True)
        for item in protocol["portfolio_discovery"]["excluded"]:
            print(f"Skipped {item['engine']}/{item['family']}: {item['reason']}", flush=True)
    adaptive = search["strategy"] in ("adaptive", "bayesian")
    validate_commands(protocol, commands)
    cores = resolve_design_cores(args)
    omp_threads = resolve_omp_threads(cores)
    env = dict(os.environ, OMP_NUM_THREADS="1", OPENBLAS_NUM_THREADS="1", MKL_NUM_THREADS="1")
    env.setdefault("OMPI_MCA_btl", "^uct")
    solver_env = dict(env, OMP_NUM_THREADS=str(omp_threads), PF_QE_CORES=str(cores))
    check_stop()

    with core_allocation(search, plan=args.plan, cores=cores) as cpu:
        if not args.plan:
            requested_pw = args.pw or (report["solver"]["path"] if args.resume else env.get("PW_BIN", "pw.x"))
            pw = shutil.which(requested_pw)
            if not pw:
                raise ValueError("pw.x not found; specify --pw /absolute/path/to/pw.x")
            pw = str(Path(pw).resolve())
            identity = execution_identity(protocol, pw, env)
        if args.resume:
            if identity != checkpoint["execution"]:
                raise ValueError("solver, generator, configuration or source changed since the checkpoint")
            if checkpoint["active"]:
                recover_attempt(report)
            checkpoint["resume_count"] += 1
        else:
            hashes = archive_protocol(protocol, original, archive)
            protocol = load_protocol(archive / "protocol.json")
            commands = [generation_args(protocol, candidate, output / candidate["id"])
                        for candidate in protocol["candidates"]]
            trials = list(zip(protocol["candidates"], commands))
            report = {
                "schema_version": 1, "protocol_sha256": hashes["original.json"], "selection_uses": "train only",
                "selection_objective": protocol.get("selection", "cost"), "frozen_protocol_sha256": hashes["protocol.json"],
                "host": {"platform": platform.platform(), "machine": platform.machine(),
                         "python": platform.python_version(), "threads": omp_threads, "cores": cores},
                "reference_description": protocol.get("reference_description", ""),
                "verification_scope": "only the supplied cases, reference theory and tolerances; no guarantee for other materials",
                "reference_kinds": sorted({case["reference"]["kind"] for case in protocol["benchmarks"]}),
                "solver": None if args.plan else identity["solver"],
                "results": [], "selected": None, "pareto": [], "test": None, "baseline": None,
                "qualify_top": protocol.get("qualify_top", 0), "recommended": None,
                "meets_reference_constraints": False, "plan_only": args.plan,
                "commands": [shlex.join(command) for command in commands],
                "fixed_pseudos": {el: {"path": file, "sha256": digest(file)}
                                   for el, file in protocol["fixed_pseudos"].items()},
                "search": {**search, "trial_order": [], "candidate_count": len(commands)},
            }
            if "portfolio_discovery" in protocol:
                report["portfolio"] = protocol["portfolio_discovery"]
            if not adaptive:
                report["search"]["planned_order"] = [candidate["id"] for candidate, _ in order_trials(trials, search)]
            if args.plan:
                previews = []
                refusals = []
                regular = [trial for trial in trials if not trial[0].get("transfer_only")]
                reserves = [trial for trial in trials if trial[0].get("transfer_only")]
                preview_search = {**search, "strategy": "uniform"} if adaptive else search
                for candidate, command in [*order_trials(regular, preview_search), *reserves]:
                    preview = output / "previews" / candidate["id"]
                    command = command[:-1] + [str(preview), "--dry-run"]
                    try:
                        execute(command, ROOT, output / (candidate["id"] + ".preview.log"), env,
                                protocol["timeout_seconds"], check_stop=check_stop)
                    except ValueError as error:
                        probe = f"{candidate['engine']}-{candidate['family']}-probe-"
                        if not (candidate.get("transfer_only") or
                                ("portfolio_discovery" in protocol and candidate["id"].startswith(probe))):
                            raise
                        refusals.append({"id": candidate["id"], "error": str(error)})
                        continue
                    previews.append({"id": candidate["id"], "project": str(preview)})
                report["search"]["trial_order"] = [preview["id"] for preview in previews]
                if adaptive:
                    report["search"]["preview_schedule"] = "uniform preview; actual allocation depends on training results"
                report["previews"] = previews
                report["preview_refusals"] = refusals
                save_report(path, report)
                print(f"Checked {len(commands)} candidates and {len(protocol['benchmarks'])} cases; "
                      f"generated {len(previews)} plan decks, refused {len(refusals)}; report: {path}")
                return 0
            if adaptive:
                report["search"]["decisions"] = []
            checkpoint = {"version": 1, "phase": "training", "paused": False, "active": None,
                          "resume_count": 0, "interruptions": [], "inputs": hashes, "execution": identity}
            report["checkpoint"] = checkpoint
            report["resource_accounting"] = {
                "scope": "local elapsed time and OS CPU time for reaped child processes",
                "generation_cpu_seconds": 0.0, "training_trial_cpu_seconds": 0.0,
                "training_trial_wall_seconds": 0.0, "training_active_wall_seconds": 0.0,
                "setup_wall_seconds": 0.0, "setup_cpu_seconds": 0.0,
            }
        accounting = report["resource_accounting"]
        accounting["setup_wall_seconds"] += time.monotonic() - setup_start
        accounting["setup_cpu_seconds"] += child_cpu_seconds() - setup_cpu
        if cpu is not None:
            accounting.setdefault("training_cpu_affinity_sessions", []).append(cpu)
        checkpoint["paused"] = False
        save_report(path, report)
        try:
            if checkpoint["phase"] == "training":
                run_training(protocol, output, report, commands, pw, env, check_stop, solver_env=solver_env)
            if checkpoint["phase"] == "heldout":
                run_heldout(protocol, output, report, pw, solver_env, check_stop)
        except DesignInterrupted:
            if not checkpoint["paused"]:
                checkpoint["paused"] = True
                save_report(path, report)
            print(f"Design paused; resume with pseudoforge design --resume -o {shlex.quote(str(output))}", file=sys.stderr)
            raise
    print(f"Selected using training data: {report['selected'] or 'none'}; report: {path}")
    if pool := report.get("qualification"):
        accepted = sum(entry["qualified"] for entry in pool["results"])
        print(f"Qualification: {accepted}/{len(pool['shortlist'])} finalists passed.")
        if audit := pool.get("audit"):
            print(f"Independent audit of {audit['id']}: " + ("passed" if audit["qualified"] else "failed"))
    else:
        print("Selection verified on supplied held-out references." if report["meets_reference_constraints"]
              else "The training selection did not qualify on the supplied held-out references.")
        if (baseline := report.get("baseline")) and baseline["id"] != report["selected"]:
            print(f"Declared baseline {baseline['id']}: " +
                  ("verified on the same held-out references." if baseline["qualified"] else "not verified."))
    if recommendation := report.get("recommended"):
        print(f"Recommended potential: {recommendation['id']} ({recommendation['scope']})")
        candidate = recommendation["candidate"]
        print(f"{candidate['engine']} / {candidate['family']} / {candidate['profile']}  "
              + json.dumps(candidate["options"], sort_keys=True))
        for filename in recommendation["pseudo_sha256"]:
            print(output / recommendation["project"] / "pseudos" / filename)
    elif report.get("qualify_top"):
        print("No verified recommendation on the supplied reference cases.")
    return design_exit_status(report)


def main(argv=None):
    parser = argparse.ArgumentParser(
        prog="pseudoforge design",
        description=__doc__,
        epilog="Material searches count active elapsed training time on a single logical CPU. "
               "Native screens count elapsed time including requested source builds."
    )
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--plan", action="store_true", help="validate inputs without running solvers")
    mode.add_argument("--resume", action="store_true", help="continue a checkpoint from its archived inputs")
    mode.add_argument("--status", action="store_true", help="print checkpoint progress as JSON")
    mode.add_argument("--discover-engines", dest="discover_engines", action="store_true",
                      help="inspect all 9 engines for --target compatibility without running solvers")
    mode.add_argument("--check-compatibility", dest="discover_engines", action="store_true",
                      help="alias for --discover-engines")
    mode.add_argument("--safe-controls", action="store_true",
                      help="list only safe searchable/lockable controls per engine")
    parser.add_argument("protocol", type=Path, nargs="?")
    parser.add_argument("--target", metavar="ELEMENT", help="choose a pinned all-electron ACWF PBE/scalar unary benchmark automatically")
    parser.add_argument("--json", action="store_true", help="emit machine-readable JSON for --discover-engines or --safe-controls")
    parser.add_argument("--libraries-only", action="store_true", help="consider only published library recipes (exclude pseudoforge-auto)")
    parser.add_argument("--protocol-out", type=Path, metavar="PATH", help="save the auto-generated guided protocol JSON to PATH")
    parser.add_argument("--extend-trials", type=int, metavar="N",
                        help="add this many proposals to a budget-limited joint search with --resume")
    parser.add_argument("--extend-hours", type=float, metavar="H",
                        help="add this many hours to a budget-limited joint search with --resume")
    parser.add_argument("--native-screen", action="store_true", help="run automatic native probing for --target without a material reference")
    parser.add_argument("--joint-search", action="store_true", help="tune compatible generators using cutoff convergence or matched native diagnostics")
    parser.add_argument("--optimize", action="store_true", help="tune every compatible generator and use an all-electron material reference when available")
    parser.add_argument("--material-reference", type=Path, metavar="PROTOCOL",
                        help="use matching all-electron material benchmarks in --optimize")
    parser.add_argument("--reference-source", choices=("auto", "acwf", "elk"),
                        help="require an all-electron reference: pinned ACWF, local Elk, or try ACWF then Elk")
    parser.add_argument("--reference-only", action="store_true", help="prepare and archive a reference without running generators")
    parser.add_argument("--elk", dest="elk_bin", metavar="PATH", help="Elk executable; defaults to ELK_BIN or PATH")
    parser.add_argument("--elk-species", dest="elk_species_dir", type=Path, help="directory containing Elk species files")
    parser.add_argument("--elk-cache", type=Path, help="cache directory for converged Elk points")
    parser.add_argument("--elk-k-mesh", type=int, default=8, metavar="N", help="base Elk k mesh (default 8)")
    parser.add_argument("--elk-fine-k-mesh", type=int, default=12, metavar="N", help="refined Elk k mesh (default 12)")
    parser.add_argument("--elk-max-k-mesh", type=int, metavar="N", help="stop refining Elk at this mesh (default at least 20)")
    parser.add_argument("--elk-volume", action="append", default=[], metavar="PHASE=A3",
                        help="reference cell volume in Å³ for each chosen phase; defaults to ACWF geometries")
    parser.add_argument("--reference-hours", type=float, default=.5, help="Elk wall-clock limit, separate from search (default 0.5 h)")
    parser.add_argument("--stocks-only", action="store_true", help="compare only the starting recipe for each compatible generator")
    parser.add_argument("--native-input", action="append", default=[], metavar="ENGINE=DIR",
                        help="supply a directory of native starting decks for one engine in joint search")
    parser.add_argument("--compare-native", action="append", default=[], metavar="ENGINE=DIR",
                        help="compare an unchanged manual deck to the default recipe with --stocks-only")
    parser.add_argument("--no-native-transfer", action="store_true", help="disable parameter transfer during joint search")
    parser.add_argument("--binary-variant", action="append", default=[], metavar="ENGINE:LABEL=EXECUTABLE",
                        help="compare an alternate compiled engine under matched native inputs in --native-screen")
    parser.add_argument("--rebuild-variant", action="append", default=[], metavar="ENGINE|all",
                        help="rebuild an engine under an isolated prefix and compare it in --native-screen")
    parser.add_argument("--xc", help="exchange-correlation functional for --target")
    parser.add_argument("--rel", choices=("nonrel", "scalar", "full"), help="relativity for --target")
    parser.add_argument("--phases", help="comma-separated training, qualification and audit structures for --target")
    parser.add_argument("--valence", type=float, help="override the intended valence count for --target")
    parser.add_argument("--reference-cache", type=Path, help="location of the pinned ACWF JSON cache for --target")
    parser.add_argument("--reference-k-mesh", type=int, metavar="N",
                        help="base N x N x N mesh for an automatic material reference (default 6)")
    parser.add_argument("--reference-fine-k-mesh", type=int, metavar="N",
                        help="refined N x N x N mesh for an automatic material reference (default 8)")
    parser.add_argument("--qe-refinements", type=int, choices=range(4), metavar="N",
                        help="additional QE cutoff and mesh refinements after measured drift (default 2 for an explicit automatic reference)")
    parser.add_argument("-o", "--output", type=Path, default=None,
                        help="output directory (auto-generated under cache when omitted with --target)")
    parser.add_argument("--pw", help="QE executable (defaults to PW_BIN or pw.x on new runs)")
    parser.add_argument("--auto", action="store_true", help="discover installed QE-compatible candidates for a reference protocol")
    parser.add_argument("--auto-probes", action="store_true", help="propose additional engine-native and coupled parameter changes")
    parser.add_argument("--families", help="comma-separated formulations to consider (nc,us,paw)")
    parser.add_argument("--engines", help="optional comma-separated generator allowlist")
    parser.add_argument("--ecutwfc", type=float, help="common initial QE wavefunction cutoff in Ry for --auto")
    parser.add_argument("--ecutrho", type=float, help="common initial QE charge cutoff in Ry for --auto")
    parser.add_argument("--budget-core-hours", type=float, help="active single-core training limit for --auto")
    parser.add_argument("--cores", metavar="N|auto",
                        help="CPU cores / OpenMP threads for Elk and QE pw.x (default DESIGN_CORES or 1)")
    parser.add_argument("--pw-timeout", type=int, metavar="SECONDS",
                        help="per-command pw.x wall timeout in seconds (default PW_TIMEOUT, 1800 for full-rel, else 600)")
    parser.add_argument("--stop-on-pass", action="store_true",
                        help="stop early as soon as a candidate passes training, qualification, and independent audit")
    parser.add_argument("--max-trials", type=int, help="candidate limit for --auto")
    parser.add_argument("--no-time-limit", action="store_true", help="use a trial limit without a wall budget in joint search")
    parser.add_argument("--plateau-tolerance", type=float, help="minimum relative gain for a joint-search move (default 0.01)")
    parser.add_argument("--plateau-patience", type=int, help="minimum comparable probes per arm for local convergence (default 1)")
    parser.add_argument("--search-strategy", choices=("random", "uniform", "adaptive", "bayesian"),
                        help="trial allocation for --auto")
    parser.add_argument("--radius-scales", help="comma-separated radius scales for --auto (empty means baselines only)")
    parser.add_argument("--fixed-native", action="append", default=[], metavar="ENGINE:KEY=VALUE",
                        help="lock a common or engine-specific control; e.g. ld1:beta=0.25 or oncvpsp:qcut.s=5.12")
    parser.add_argument("--vary-native", action="append", default=[], metavar="ENGINE:KEY=VALUE,VALUE",
                        help="vary an engine-specific control for --auto")
    parser.add_argument("--transfer-radii", action="store_true", help="allow an evidence-gated NC radius proposal for --auto")
    parser.add_argument("--transfer-exact", action="store_true", help="map resolved NC radius scales onto recipient-native decks for --auto")
    parser.add_argument("--transfer-native", action="store_true", help="transfer resolved controls between compatible native QE generator/formulation pairs")
    parser.add_argument("--qualify-top", type=int, help="evaluate up to N training finalists plus stock and recommend a qualified result")
    parser.add_argument("--selection", choices=("cost", "accuracy", "pareto"),
                        help="ranking objective for feasible candidates: cost, accuracy, or pareto tradeoff")
    parser.add_argument("--consumer", action="append", help="consumer override for non-UPF native search (e.g. abinit, cp2k, openmx, or gth=cp2k)")
    parser.add_argument("--pao-dir", type=Path, help="OpenMX PAO basis directory for --consumer openmx")
    parser.add_argument("--cp2k-basis", type=Path, help="CP2K basis file for --consumer cp2k")
    parser.add_argument("--expect", nargs=3, metavar=("ELEMENT", "XC", "RELATIVITY"), help=argparse.SUPPRESS)
    args = parser.parse_args(argv)
    import pf_discover
    if args.safe_controls:
        eng_list = [e.strip().lower() for e in args.engines.split(",") if e.strip()] if args.engines else None
        controls = pf_discover.safe_controls_for_engines(sys.modules[__name__], eng_list)
        if args.json:
            print(json.dumps(controls, indent=2))
        else:
            for eid, rows in controls.items():
                print(f"[{eid}] ({len(rows)} safe controls)")
                for row in rows:
                    bounds = ""
                    if row.get("min") != "" or row.get("max") != "":
                        bounds = f" [{row.get('min', '')}..{row.get('max', '')}]"
                    unit = f" {row['unit']}" if row.get("unit") else ""
                    print(f"  {row['spec_key']} ({row['status']}/{row['mode']}){bounds}{unit}: {row.get('description', '')}")
        return 0
    if args.discover_engines:
        if not args.target:
            parser.error("--discover-engines/--check-compatibility requires --target ELEMENT")
        fams = [f.strip().lower() for f in args.families.split(",") if f.strip()] if args.families else ["nc", "us", "paw"]
        req_engs = [e.strip().lower() for e in args.engines.split(",") if e.strip()] if args.engines else None
        target_dict = {"element": args.target.capitalize(), "xc": (args.xc or "pbe").lower(), "relativity": args.rel or "scalar"}
        if args.valence is not None:
            target_dict["valence_electrons"] = finite(args.valence, "valence count", positive=True)
        fixed_map = {}
        if args.fixed_native:
            portfolio_controls(fixed_map, args.fixed_native, ())
        disc = pf_discover.discover_engines(
            sys.modules[__name__], target_dict,
            families=fams,
            requested_engines=req_engs,
            consumer_overrides=args.consumer,
            pw_bin=args.pw,
            profile_preference="library" if args.libraries_only else "auto",
            dry_run_checks=True,
            fixed_overrides=fixed_map.get("overrides"),
            reference_cache=args.reference_cache,
        )
        saved_proto = None
        if args.protocol_out:
            proto_mode = "library" if args.libraries_only else ("stock" if args.stocks_only else "auto-plan")
            guided = pf_discover.generate_guided_protocol(
                disc, mode=proto_mode,
                budget_core_hours=args.budget_core_hours,
                max_trials=args.max_trials,
                selection=args.selection or "accuracy",
                reference_source=args.reference_source,
                fixed_native=args.fixed_native,
                libraries_only=args.libraries_only,
                output_dir=str(args.output.resolve()) if args.output else None,
            )
            saved_proto = pf_discover.save_guided_protocol(guided, args.protocol_out)
            disc["generated_protocol"] = str(saved_proto)
        if args.json:
            print(json.dumps(disc, indent=2))
        else:
            print(pf_discover.format_discovery_table(disc))
            if saved_proto:
                print(f"\nGenerated protocol: {saved_proto}")
        return 1 if disc["requested_refusals"] else 0
    if args.protocol and not (args.resume or args.status):
        p_resolved = args.protocol.expanduser()
        if p_resolved.is_file():
            try:
                loaded_proto = json.loads(p_resolved.read_text(encoding="utf-8"))
            except (ValueError, OSError):
                loaded_proto = None
            if isinstance(loaded_proto, dict) and loaded_proto.get("kind") == "pseudoforge-guided-protocol":
                t = loaded_proto.get("target") or {}
                if not args.target and t.get("element"):
                    args.target = t["element"]
                if not args.xc and t.get("xc"):
                    args.xc = t["xc"]
                if not args.rel and t.get("relativity"):
                    args.rel = t["relativity"]
                if args.valence is None and t.get("valence_electrons") is not None:
                    args.valence = float(t["valence_electrons"])
                if not args.families and loaded_proto.get("families"):
                    args.families = ",".join(loaded_proto["families"])
                if not args.engines and loaded_proto.get("engines"):
                    args.engines = ",".join(loaded_proto["engines"])
                if loaded_proto.get("libraries_only"):
                    args.libraries_only = True
                srch = loaded_proto.get("search") or {}
                if args.budget_core_hours is None and srch.get("training_core_hours") is not None:
                    args.budget_core_hours = srch["training_core_hours"]
                if args.max_trials is None and srch.get("max_trials") is not None:
                    args.max_trials = srch["max_trials"]
                if not args.selection and srch.get("selection"):
                    args.selection = srch["selection"]
                if not args.fixed_native and srch.get("fixed_native"):
                    args.fixed_native = list(srch["fixed_native"])
                if srch.get("transfer_native") is False:
                    args.no_native_transfer = True
                if srch.get("no_time_limit") and args.budget_core_hours is None:
                    args.no_time_limit = True
                if srch.get("stop_on_pass"):
                    args.stop_on_pass = True
                if args.pw_timeout is None and srch.get("pw_timeout") is not None:
                    args.pw_timeout = int(srch["pw_timeout"])
                ref = loaded_proto.get("reference") or {}
                if not args.reference_source and ref.get("source") in ("auto", "acwf", "elk"):
                    args.reference_source = ref["source"]
                if not args.phases and ref.get("phases"):
                    args.phases = ",".join(ref["phases"])
                if args.ecutwfc is None and ref.get("ecutwfc") is not None:
                    args.ecutwfc = ref["ecutwfc"]
                if args.ecutrho is None and ref.get("ecutrho") is not None:
                    args.ecutrho = ref["ecutrho"]
                pmode = loaded_proto.get("mode", "")
                if pmode in ("native-run", "native-screen") and not args.optimize:
                    args.native_screen = True
                elif not args.native_screen:
                    args.optimize = True
                    if pmode == "stock":
                        args.stocks_only = True
                args.protocol = None
    if args.extend_trials is not None or args.extend_hours is not None:
        if not args.resume:
            parser.error("--extend-trials and --extend-hours require --resume")
        if args.extend_trials is not None and args.extend_trials < 1:
            parser.error("--extend-trials must be positive")
        if args.extend_hours is not None and (not math.isfinite(args.extend_hours) or args.extend_hours <= 0):
            parser.error("--extend-hours must be finite and positive")
    needs_protocol = not (args.resume or args.status)
    if int(bool(args.protocol)) + int(bool(args.target)) != int(needs_protocol):
        parser.error("provide a protocol or --target for a new run, or use --resume or --status")
    if (args.phases or args.reference_cache or args.valence is not None) and not args.target:
        parser.error("--phases, --valence and --reference-cache require --target")
    if (args.optimize or args.material_reference or args.reference_source or args.reference_only) and not args.target:
        parser.error("automatic and imported material references require --target")
    if args.reference_source and args.material_reference:
        parser.error("choose either --reference-source or --material-reference")
    if args.reference_source or args.reference_only:
        args.optimize = True
    if args.reference_only and not args.material_reference and not args.reference_source:
        args.reference_source = "auto"
    if args.qe_refinements is not None and (not args.optimize or args.material_reference):
        parser.error("--qe-refinements requires an automatic material reference; set max_refinements in an imported protocol")
    if args.qe_refinements is None and args.reference_source:
        args.qe_refinements = 2
    if (args.elk_bin or args.elk_species_dir or args.elk_cache or args.elk_volume
            or args.elk_k_mesh != 8 or args.elk_fine_k_mesh != 12 or args.elk_max_k_mesh is not None
            or args.reference_hours != .5):
        if args.reference_source not in ("elk", "auto"):
            parser.error("Elk settings require --reference-source elk or auto")
    if args.elk_k_mesh < 1 or args.elk_fine_k_mesh <= args.elk_k_mesh:
        parser.error("Elk k meshes must satisfy 1 <= base < fine")
    if args.elk_max_k_mesh is not None and args.elk_max_k_mesh < args.elk_fine_k_mesh:
        parser.error("--elk-max-k-mesh cannot be smaller than --elk-fine-k-mesh")
    if args.elk_volume and args.reference_source != "elk":
        parser.error("--elk-volume requires --reference-source elk")
    if not math.isfinite(args.reference_hours) or args.reference_hours <= 0:
        parser.error("--reference-hours requires a finite positive value")
    if args.material_reference:
        args.optimize = True
        if args.phases or args.reference_cache or args.reference_k_mesh is not None or args.reference_fine_k_mesh is not None:
            parser.error("a supplied material reference defines its own structures and k meshes")
    if args.optimize:
        args.joint_search = True
    if args.target and not args.native_screen and ((args.xc or "pbe").lower() != "pbe" or args.rel in ("nonrel", "full")):
        args.joint_search = True
    if args.joint_search:
        args.native_screen = True
    if args.stocks_only and (not args.native_screen or args.reference_only or args.binary_variant or args.rebuild_variant):
        parser.error("--stocks-only requires a generator screen without separate binary variants")
    if args.compare_native and (not args.stocks_only or args.native_input or args.fixed_native):
        parser.error("--compare-native requires --stocks-only with no --native-input or --fixed-native")
    if (args.reference_k_mesh is not None or args.reference_fine_k_mesh is not None) and (
            not args.target or (args.native_screen and not args.optimize)):
        parser.error("reference k meshes require --target with a material reference")
    base_mesh = (10 if args.reference_source == "elk" else 6) if args.reference_k_mesh is None else args.reference_k_mesh
    fine_mesh = (14 if args.reference_source == "elk" else 8) if args.reference_fine_k_mesh is None else args.reference_fine_k_mesh
    if base_mesh < 1 or fine_mesh <= base_mesh:
        parser.error("reference k meshes must satisfy 1 <= base < fine")
    if (args.consumer or args.pao_dir or args.cp2k_basis) and not (args.optimize or not needs_protocol):
        parser.error("--consumer, --pao-dir and --cp2k-basis require --optimize (or --material-reference)")
    if args.stop_on_pass:
        if not args.joint_search:
            parser.error("--stop-on-pass requires --optimize or --joint-search")
        if args.max_trials is None:
            args.max_trials = 200
        if args.budget_core_hours is None:
            args.no_time_limit = True
    if (args.no_time_limit or args.plateau_tolerance is not None or args.plateau_patience is not None
            or args.no_native_transfer or args.native_input) and not args.joint_search:
        parser.error("plateau, clock, native transfer and native input options require a joint search")
    if args.no_time_limit and (args.budget_core_hours is not None or not args.max_trials or args.max_trials < 1):
        parser.error("--no-time-limit requires a positive --max-trials and no explicit wall budget")
    if args.plateau_tolerance is not None and not 0 < args.plateau_tolerance < 1:
        parser.error("--plateau-tolerance must be a fraction between zero and one")
    if args.plateau_patience is not None and args.plateau_patience < 1:
        parser.error("--plateau-patience requires a positive trial count")
    if (args.xc or args.rel) and not args.target:
        parser.error("--xc and --rel require --target")
    if (args.binary_variant or args.rebuild_variant) and not args.native_screen:
        parser.error("binary comparison options require --native-screen")
    if args.native_screen and (not args.target or
                               (not args.optimize and (args.phases or args.reference_cache or
                                                       args.ecutwfc is not None or args.ecutrho is not None)) or
                               (args.valence is not None and not args.joint_search)
                               or args.qualify_top is not None or (args.pw and not args.joint_search)
                               or args.transfer_exact or args.transfer_radii or args.transfer_native
                               or (args.fixed_native and not args.joint_search)
                               or args.vary_native or args.radius_scales is not None
                               or args.search_strategy):
        parser.error("--native-screen uses --target and native search bounds. Use a material design for QE or transfer options.")
    if args.target and not args.native_screen:
        args.auto = True
        if args.qualify_top is None:
            args.qualify_top = 3
        if args.qualify_top == 0:
            parser.error("--target uses a separate audit and requires --qualify-top of at least one")
        if not any((args.transfer_radii, args.transfer_exact, args.transfer_native)):
            args.transfer_native = args.search_strategy in (None, "adaptive", "bayesian")
    auto_settings = {"ecutwfc": args.ecutwfc, "ecutrho": args.ecutrho,
                     "training_core_hours": args.budget_core_hours, "max_trials": args.max_trials,
                     "strategy": args.search_strategy}
    if args.radius_scales is not None:
        auto_settings["radius_scales"] = [float(v) for v in args.radius_scales.split(",")] if args.radius_scales else []
    if args.families is not None:
        auto_settings["families"] = [family.strip() for family in args.families.split(",")]
    if args.engines is not None:
        auto_settings["engines"] = [engine.strip() for engine in args.engines.split(",")]
    if args.transfer_radii or args.transfer_exact or args.transfer_native:
        auto_settings["transfer_radii"] = True
    if args.transfer_exact or args.transfer_native:
        auto_settings["transfer_exact"] = True
    if args.transfer_native:
        auto_settings["transfer_native"] = True
    auto_settings = {key: value for key, value in auto_settings.items() if value is not None}
    if args.target and not args.native_screen:
        auto_settings.setdefault("families", ["nc", "us", "paw"])
        auto_settings.setdefault("ecutwfc", 90.0)
        auto_settings.setdefault("ecutrho", 4 * auto_settings["ecutwfc"]
                                 if auto_settings["families"] == ["nc"] else 10 * auto_settings["ecutwfc"])
        auto_settings.setdefault("training_core_hours", 0.25)
    if args.libraries_only:
        auto_settings["libraries_only"] = True
    if args.auto_probes or args.target:
        auto_settings["auto_probes"] = True
    has_overrides = args.fixed_native or args.vary_native
    if (args.auto or auto_settings or has_overrides or args.expect or args.qualify_top is not None or args.selection is not None) and not needs_protocol:
        parser.error("automatic discovery and reference checks apply only to a new run or plan")
    if (auto_settings or has_overrides) and not (args.auto or args.native_screen):
        parser.error("automatic discovery options require --auto")
    args.auto_settings = auto_settings if args.auto else None
    if args.output is not None:
        output = args.output.resolve()
    elif args.target and not (args.resume or args.status or args.reference_only):
        fams = auto_settings.get("families") or ([f.strip().lower() for f in args.families.split(",") if f.strip()] if args.families else ["nc", "us", "paw"])
        target_dict = {"element": args.target.capitalize(), "xc": (args.xc or "pbe").lower(), "relativity": args.rel or "scalar"}
        output = pf_discover.default_design_output_dir(target_dict, fams).resolve()
        print(f"Output directory: {output}", flush=True)
    else:
        parser.error("-o/--output is required for --resume, --status, --reference-only, or custom protocol files")
    if "'" in str(output) or "\n" in str(output) or "\r" in str(output):
        raise ValueError("output path cannot contain apostrophes or newlines because QE consumes it as a Fortran path")
    if args.status:
        report_file = output / "report.json"
        native_file = output / "native-screen.json"
        ref_file = output / "reference.json"
        if ref_file.is_file() and not (report_file.is_file() or native_file.is_file()):
            print(ref_file.read_text(), end="")
            return 0
        source_file = report_file if report_file.is_file() else native_file
        if not source_file.is_file():
            raise ValueError(f"no checkpoint report found in {output}")
        print(json.dumps(progress(json.loads(source_file.read_text())), indent=2))
        return 0
    if not args.resume:
        if output.exists() and not output.is_dir():
            raise ValueError("output must be a directory")
        output.mkdir(parents=True, exist_ok=True)
    with lock_run(output), capture_stop() as check_stop:
        if args.reference_only:
            from pf_material_search import prepare_reference
            if any(output.iterdir()):
                raise ValueError("output must be a new or empty directory")
            target = {"element": args.target.capitalize(), "xc": (args.xc or "pbe").lower(),
                      "relativity": args.rel or "scalar"}
            arms = [{"engine": "ld1", "family": "nc", "format": "upf", "profile": "psl-high"}]
            _, reference = prepare_reference(sys.modules[__name__], args, output, target, arms, auto_settings, check_stop)
            write_json(output / "reference.json", {"schema_version": 1, "mode": "material-reference",
                                                   "target": target, "plan_only": args.plan, **reference})
            print(f"{'Planned' if args.plan else 'Prepared'} reference: {output / 'reference.json'}")
            return 0
        if args.native_screen or (args.resume and (output / "native-screen.json").is_file()
                                  and not (output / "report.json").is_file()):
            from pf_native_screen import run
            return run(sys.modules[__name__], args, output, auto_settings, check_stop)
        if args.extend_trials is not None or args.extend_hours is not None:
            raise ValueError("budget extension requires a joint-search checkpoint")
        if args.target:
            from pf_auto_reference import prepare
            if any(output.iterdir()):
                raise ValueError("output must be a new or empty directory; existing runs are never removed")
            phases = [s.strip().lower() for s in (args.phases or "diamond,fcc,bcc").split(",")]
            wave = finite(auto_settings["ecutwfc"], "ecutwfc", positive=True)
            rho = finite(auto_settings["ecutrho"], "ecutrho", positive=True)
            with TemporaryDirectory(prefix="pseudoforge-reference-") as temporary:
                args.protocol = prepare(Path(temporary), args.target, phases, args.valence,
                                        wave=wave, rho=rho, cache=args.reference_cache,
                                        base_mesh=6 if args.reference_k_mesh is None else args.reference_k_mesh,
                                        fine_mesh=8 if args.reference_fine_k_mesh is None else args.reference_fine_k_mesh)
                return design_run(args, output, check_stop)
        return design_run(args, output, check_stop)


if __name__ == "__main__":
    try:
        sys.exit(main())
    except DesignInterrupted as error:
        sys.exit(128 + error.signum)
    except (ValueError, OSError, subprocess.SubprocessError) as error:
        print(f"design: {error}", file=sys.stderr)
        sys.exit(1)
