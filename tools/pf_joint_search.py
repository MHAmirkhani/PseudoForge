"""Extract and explore typed generator controls with tiered, sensitivity-guided search."""
from __future__ import annotations

from dataclasses import dataclass
from itertools import combinations
import math
import random
import re

from pf_control_transfer import map_value, routes
from pf_engine_constraints import (
    CHANNELS, control_tier, is_axis_active, is_log_scaled, ordered_axis_keys, validate_and_adapt,
)
from pf_native_diagnostics import REJECTED_GHOSTS, atomic_comparison, matched_atomic_score
from pf_search_policy import (
    candidate_cost, rank_candidates, rank_tuple, resolution_stop_reason, validate_selection,
)

NUMBER = r"[-+]?(?:\d+\.?\d*|\.\d+)(?:[eEdD][-+]?\d+)?"


def numeric(value):
    return float(str(value).replace("D", "E").replace("d", "e"))


@dataclass(frozen=True)
class Axis:
    """Bounded continuous, integer, logarithmic, or discrete generator axis."""

    baseline: object
    lower: float = 0
    upper: float = 0
    step: float = 0
    integer: bool = False
    choices: tuple = ()
    tier: str = "physics"
    log_scale: bool = False

    def neighbours(self, center, scale):
        if self.choices:
            return tuple(choice for choice in self.choices if choice != center)
        values = set()
        if self.log_scale and isinstance(center, (int, float)) and center > 0 and self.lower > 0:
            ratio = ((1.0 + self.step) ** scale) if self.step >= 0.5 else ((10.0 ** 0.5) ** scale)
            for factor in (1.0 / max(ratio, 1.01), max(ratio, 1.01)):
                value = max(self.lower, min(self.upper, float(center) * factor))
                value = round(value) if self.integer else float(f"{value:.8g}")
                if not math.isclose(float(value), float(center), rel_tol=1e-9):
                    values.add(value)
            return tuple(sorted(values))
        for sign in (-1, 1):
            value = max(self.lower, min(self.upper, center + sign * self.step * scale))
            value = round(value) if self.integer else float(f"{value:.8g}")
            if value != center:
                values.add(value)
        return tuple(sorted(values))


def section(text, label, end):
    match = re.search(r"(?ms)^\s*" + re.escape(label) + r"[^\n]*\n(.*?)(?:^\s*" + end + r"|\Z)", text)
    return match[1].splitlines() if match else []


def stock_values(engine, element, project):
    """Parse baseline control values from a prepared stock input snapshot."""
    files = project / "inputs"

    def read(pattern):
        path = next(iter(sorted(files.glob(pattern))), None)
        return path.read_text(errors="replace") if path and path.is_file() else ""

    base = {}
    text = ""
    if engine == "oncvpsp":
        text = read(f"{element}.dat")
        rows = [line.split() for line in text.splitlines() if line.strip() and not line.lstrip().startswith("#")]
        if rows:
            offset = int(rows[0][2]) + int(rows[0][3]) + 1
            count = int(rows[offset][0]) + 1
            local = offset + count + 1
            for angular, channel in enumerate(CHANNELS[:count]):
                _, radius, energy, continuity, basis, cutoff = rows[offset + angular + 1][:6]
                _, projectors, separation = rows[local + angular + 1][:3]
                base.update({f"radius:{channel}": numeric(radius), f"native:ncon.{channel}": int(continuity),
                             f"native:nbas.{channel}": int(basis), f"native:qcut.{channel}": numeric(cutoff),
                             f"native:nproj.{channel}": int(projectors), f"native:debl.{channel}": numeric(separation),
                             f"native:ref.energy.{channel}": numeric(energy)})
            a, lpopt, r, v = rows[local][:4]
            base.update(lloc=int(a), rcloc=numeric(r), **{"native:lpopt": int(lpopt), "native:dvloc0": numeric(v)})
            if len(rows) > local + count + 1 and rows[local + count + 1]:
                crow = rows[local + count + 1]
                icmod = int(float(crow[0]))
                base["nlcc"] = "on" if icmod > 0 else "off"
                base["native:icmod"] = icmod
                base["native:fcfact"] = numeric(crow[1]) if (icmod > 0 and len(crow) >= 2 and numeric(crow[1]) > 0) else 5.0
                base["native:rcfact"] = numeric(crow[2]) if (icmod == 3 and len(crow) >= 3 and numeric(crow[2]) > 0) else 1.3
                if icmod > 0 and len(crow) >= 3:
                    base["rcore"] = numeric(crow[2])
            if len(rows) > local + count + 3:
                extent, spacing = rows[local + count + 3][:2]
                base.update({"native:grid.rlmax": numeric(extent), "native:grid.drl": numeric(spacing)})
    elif engine == "ld1":
        text = read("*.in")
        for key, native in (("nlcc", "nlcc"), ("native:nlcc.new_core", "new_core_ps"),
                            ("native:augmentation.at_rcut", "rmatch_augfun_nc")):
            value = re.search(r"(?im)(?:^|,)\s*" + native + r"\s*=\s*\.(true|false)\.", text)
            base[key] = "on" if value and value[1].lower() == "true" else "off"
        base["tr2"] = 1e-14
        base["rmatch_augfun"] = .5
        records = re.findall(r"(?m)^\s*([1-9][SPDFspdf])\s+\d+\s+([0-3])\s+(" + NUMBER + r")\s+(" +
                             NUMBER + r")\s+(" + NUMBER + r")\s+(" + NUMBER + ")", text)
        for orbital, angular, occ, energy, radius, aug in records:
            channel = CHANNELS[int(angular)]
            base.setdefault(f"radius:{channel}", numeric(radius))
            base.setdefault(f"augmentation:{channel}", numeric(aug))
            if numeric(occ) == 0:
                base.setdefault(f"projector:{orbital.upper()}", numeric(energy))
                base[f"native:projector.shift.{channel}"] = 0.0
        first = next((record[0].upper() for record in records if numeric(record[2]) == 0), None)
        if first:
            base["projector_orbital"] = first
    elif engine == "ape":
        text = read(f"{element}.inp.ape")
        cc_match = re.search(r"(?im)^\s*CoreCorrection\s*=\s*(\d+)", text)
        base["nlcc"] = "on" if cc_match and int(cc_match[1]) != 0 else "off"
        rc_match = re.search(r"(?im)^\s*CoreCorrectionCutoff\s*=\s*(" + NUMBER + ")", text)
        if rc_match:
            base["rcore"] = numeric(rc_match[1])
        charge = re.search(r"(?im)^\s*NuclearCharge\s*=\s*(" + NUMBER + ")", text)
        if charge and numeric(charge[1]) > 0:
            z = math.sqrt(numeric(charge[1]))
            base.update({"native:MeshNumberOfPoints": int(z * 200),
                         "native:MeshStartingPoint": z * 1e-5, "native:MeshOutmostPoint": z * 30})
            for key in tuple(base):
                if not key.startswith("native:"):
                    continue
                field = re.search(r"(?im)^\s*" + key.split(":", 1)[1] + r"\s*=\s*(" + NUMBER + ")", text)
                if field:
                    base[key] = numeric(field[1])
        pp_lines = section(text, "%PPComponents", r"%")
        four_col = True
        for line in pp_lines:
            fields = [value.strip() for value in line.split("|")]
            if len(fields) >= 4 and fields[1] in "0123" and fields[1]:
                base.setdefault(f"radius:{CHANNELS[int(fields[1])]}", numeric(fields[2]))
                if len(fields) == 4:
                    base["native:scheme"] = fields[3]
                else:
                    four_col = False
        base["_ape_single_proj_scheme_ok"] = four_col
    elif engine == "fhi98pp":
        text = read(f"{element}.ini")
        rows = [line.split() for line in text.splitlines() if line.strip() and not line.lstrip().startswith(("#", "!"))]
        if rows:
            core, valence = map(int, rows[0][1:3])
            rnlc = numeric(rows[0][4]) if len(rows[0]) >= 5 else 0.0
            base["nlcc"] = "on" if rnlc > 0 else "off"
            base["rcore"] = rnlc
            channels = rows[core + valence + 1:]
            if channels and len(channels[0]) >= 2 and channels[0][1].lower() in ("t", "h"):
                base["native:scheme"] = "tm" if channels[0][1].lower() == "t" else "ham"
            occupied = {int(row[1]) for row in rows[core + 1:core + valence + 1]
                        if numeric(row[2]) > 0 or (len(row) >= 4 and numeric(row[3]) > 0 and numeric(row[2]) >= 0)}
            lmax = int(channels[0][0])
            energies = {int(row[0]): numeric(row[2]) for row in channels[1:] if len(row) >= 4}
            for l, channel in enumerate(CHANNELS[:lmax + 1]):
                if l not in occupied:
                    base[f"native:ref.energy.{channel}"] = energies.get(l, 0.0)
        fhipp = project / "tests" / f"{element}.fhi" / "fhipp.out"
        if fhipp.is_file():
            for angular, radius in re.findall(r"(?m)^x\s*([0-3])\s+\d+\s+\S+\s+\S+\s+([\d.]+)", fhipp.read_text()):
                base[f"radius:{CHANNELS[int(angular)]}"] = numeric(radius)
    elif engine == "opium":
        text = read("*.param")
        pseudo = section(text, "[Pseudo]", r"\[")
        atom = section(text, "[Atom]", r"\[")
        fit = section(text, "[Optinfo]", r"\[")
        tolerance = section(text, "[Tol]", r"\[")
        kbdesign = section(text, "[KBdesign]", r"\[")
        pcc_sec = section(text, "[Pcc]", r"\[")
        grid_sec = section(text, "[Grid]", r"\[")
        if pcc_sec:
            rpcc = numeric(pcc_sec[0].split()[0])
            base["nlcc"] = "on" if rpcc > 1e-6 else "off"
            if rpcc > 1e-6:
                base["rcore"] = rpcc
            if len(pcc_sec) > 1 and pcc_sec[1].strip():
                tok_m = pcc_sec[1].strip().split()[0].lower()
                base["native:pcc.method"] = "fuchs" if tok_m.startswith("f") else "lfc"
        else:
            base.setdefault("nlcc", "off")
            base.setdefault("native:pcc.method", "lfc")
        if grid_sec and grid_sec[0].strip():
            base["native:grid.ngrid"] = int(float(grid_sec[0].split()[0]))
        if kbdesign and kbdesign[0].strip():
            tok = kbdesign[0].strip().split()[0].lower()
            if tok in CHANNELS:
                base["lloc"] = CHANNELS.index(tok)
            elif tok.isdigit() and 0 <= int(tok) <= 3:
                base["lloc"] = int(tok)
        if tolerance and len(tolerance[0].split()) >= 2:
            etol, vtol = map(numeric, tolerance[0].split()[:2])
            base.update({"native:tol.energy": etol, "native:tol.potential": vtol})
        if len(pseudo) > 1 and len(atom) > 2:
            entries = pseudo[0].split()
            size = int(entries[0])
            shells = [r.split()[0] for r in atom[2:] if r.strip()]
            for index, (shell, radius) in enumerate(zip(shells[-size:], entries[1:])):
                if len(shell) == 3 and shell[1] in "0123":
                    channel = CHANNELS[int(shell[1])]
                    base[f"radius:{channel}"] = numeric(radius)
                    if index < len(fit) and len(fit[index].split()) >= 2:
                        cutoff, basis = fit[index].split()[:2]
                        base[f"native:opt.qcut.{channel}"] = numeric(cutoff)
                        base[f"native:opt.nbasis.{channel}"] = int(basis)
            base["native:method"] = pseudo[1].strip().split()[0]
    elif engine == "uspp":
        text = read(f"{element}.ps.adat")
        records = text.splitlines()
        if len(records) > 2:
            iteration_field = records[2][30:35].strip()
            if iteration_field.isdigit() and int(iteration_field):
                base["native:maxit"] = int(iteration_field)
        labels = {"thresh,tol.damp": ("native:thresh", "native:tol", "native:damp"),
                  "keyps,ifpcor,rinner": (None, "_ifpcor", "native:rinner", "rcore"),
                  "nbeta,rcloc": (None, "rcloc"),
                  "ifqopt": (None, None, "native:qtryc")}
        for label, keys in labels.items():
            line = next((line.split(label)[0] for line in text.splitlines() if label in line), "")
            for key, value in zip(keys, line.split()):
                if key == "_ifpcor":
                    base["nlcc"] = "on" if int(numeric(value)) > 0 else "off"
                elif key:
                    base[key] = numeric(value)
        for line in text.splitlines():
            if re.search(r"\brc\s*\(", line):
                for channel, value in zip(CHANNELS, line.split("rc", 1)[0].split()):
                    base[f"radius:{channel}"] = numeric(value)
    elif engine == "adpack":
        text = read(f"{element}.adpack.inp")
        pcc = re.search(r"(?im)^\s*charge\.pcc\.calc\s+(on|off)\b", text)
        base["nlcc"] = pcc[1].lower() if pcc else "off"
        for key, native, default in (("rcloc", "local.cutoff", None), ("beta", "scf.Init.Mixing.Weight", .3),
                                     ("tr2", "scf.criterion", 1e-9)):
            value = re.search(r"(?im)^\s*" + re.escape(native) + r"[ \t]+(" + NUMBER + ")", text)
            if value or default is not None:
                base[key] = numeric(value[1]) if value else default
        for row in section(text, "<pseudo.NandL", r"pseudo\.NandL>"):
            fields = row.split()
            if len(fields) >= 5 and fields[2] in ("0", "1", "2", "3"):
                base.setdefault(f"radius:{CHANNELS[int(fields[2])]}", numeric(fields[3]))
    elif engine == "atompaw":
        text = read(f"{element}.atompaw.input")
        paw = re.search(r"(?im)^VANDERBILT[ \t]+(\w+)\s*\n[ \t]*(\d+)", text)
        if paw:
            base.update({"native:paw.shape": paw[1], "native:paw.local_channel": int(paw[2])})
        energy = re.search(r"(?im)^\s*y\s*\n\s*(" + NUMBER + ")", text)
        if energy:
            base["native:paw.projector_energy"] = numeric(energy[1])
        elif text:
            base["no_unbound_projectors"] = True
        rows = [line.split() for line in text.splitlines() if line.strip() and not line.lstrip().startswith("#")]
        if paw and len(rows) >= 8:
            marks = sum(max(0, int(value) - angular) for angular, value in enumerate(rows[2]))
            first = 3
            while first < len(rows) and rows[first] != ["0", "0", "0"]:
                first += 1
            counts = [sum(row[1] == str(angular) for row in rows[3:first]) for angular in range(5)]
            first += marks + 1
            angular_max = int(rows[first][0])
            base["_atompaw_lmax"] = angular_max
            main = numeric(rows[first + 1][0])
            radii = rows[first + 1][:4]
            for i, name in enumerate(("rc", "rc_shape", "rc_vloc", "rc_core")):
                base[f"native:paw.{name}"] = numeric(radii[i]) if i < len(radii) and re.fullmatch(NUMBER, radii[i]) else main
            slot = first + 2
            for angular in range(angular_max + 1):
                while rows[slot][0].lower() == "y":
                    counts[angular] += 1
                    slot += 2
                if rows[slot][0].lower() != "n":
                    raise ValueError("unexpected AtomPAW projector declaration")
                slot += 1
            if len(rows[slot + 1]) >= 2 and re.fullmatch(NUMBER, rows[slot + 1][1]):
                base["native:paw.local_energy"] = numeric(rows[slot + 1][1])
            slot += 2
            for angular, channel in enumerate(CHANNELS[:angular_max + 1]):
                if counts[angular]:
                    base[f"radius:{channel}"] = numeric(rows[slot][0])
                slot += counts[angular]
    elif engine == "gth":
        atom = read("*.gth-inputs/atom/atom.dat").splitlines()
        if len(atom) >= 5:
            base.update({"native:atom.rmax": numeric(atom[3].split()[0]),
                         "native:atom.aa": numeric(atom[3].split()[1]),
                         "native:atom.bb": numeric(atom[3].split()[2]),
                         "native:atom.rcov": numeric(atom[4].split()[0]),
                         "native:atom.rprb": numeric(atom[4].split()[1])})
            base.update({"native:fit.eigenvalue_weight": 1.0, "native:fit.charge_weight": 1.0,
                         "native:fit.penalty_weight": 1.0})
        fit = read("*.gth-inputs/psp_*/FITPAR").splitlines()
        if len(fit) >= 4:
            base["native:fit.rloc_free"] = "1" if fit[1].split()[0].lower() == "t" else "0"
            switches = [row.split()[0].lower() for row in fit[3:4 + int(fit[2].split()[0])]]
            if len(set(switches)) == 1:
                base["native:fit.radius_free"] = "1" if switches[0] == "t" else "0"
        potential = read("*.gth-inputs/psp_*/psp.par").splitlines()
        if len(potential) >= 7:
            base["rcloc"] = numeric(potential[4].split()[2])
            for channel, row in zip(CHANNELS, (line for line in potential[6:] if "so=+0.5" in line)):
                base[f"radius:{channel}"] = numeric(row.split()[0])
    return base, text


DEFAULTS = {"rcut_scale": 1.0, "rcore": .5, "rho0": .02, "rcloc": 1.5, "rmatch_augfun": 1.0,
            "beta": .2, "tr2": 1e-12, "dx": .0125, "xmin": -7, "rmax": 100,
            "native:dvloc0": 0.0, "native:lpopt": 5, "native:icmod": 0, "native:fcfact": 5.0, "native:rcfact": 1.3,
            "native:paw.projector_energy": .5, "native:pcc.ratio": 1.0,
            "native:pcc.ratio.origin": 6.0, "native:Blochl.projector.num": 2,
            "native:maxit": 250, "native:qtryc": 10.0, "native:tol.energy": 1e-8, "native:tol.potential": 1e-6,
            "native:pcc.method": "lfc", "native:grid.ngrid": 1201,
            "native:MaximumIter": 300, "native:ConvRelDens": 1e-8, "native:Mixing": .3,
            "native:MixingScheme": "broyden", "native:MixingSteps": 3,
            "native:MeshDerivMethod": "cubic_spline", "native:MeshFiniteDiffOrder": 4,
            "native:grid.num.output": 2000, "native:scf.Mixing.History": 5, "native:scf.Mixing.StartPulay": 6,
            "native:scf.Min.Mixing.Weight": 0.001, "native:scf.Max.Mixing.Weight": 0.8,
            "native:local.origin.ratio": 3.0, "native:local.part.vps": 0}
ENUM = {"nlcc": ("on", "off"), "nc_form": ("separable", "semilocal"),
        "which_augfun": ("AE", "PSQ", "BESSEL", "GAUSS", "BG"), "lloc": (0, 1, 2, 3, 4)}
LOCKED = {"zed", "zval", "config", "core_hole", "author", "variant", "lsd", "gipaw",
          "native:paw.semicore_s", "native:paw.semicore_p", "native:ghost.check"}


def catalogue(engine, family, element, project, fixed=None):
    """Build typed, tiered search axes from a generator's stock input snapshot."""
    name = engine["id"]
    fixed = fixed or {}
    stock, text = stock_values(name, element, project)
    axes, held = {}, {}

    def add(key, axis):
        if key not in fixed:
            axes[key] = axis
        else:
            held[key] = "explicitly fixed by the recipe"

    def common_number(key, value):
        tier = control_tier(name, key)
        log_scale = is_log_scaled(key)
        if key == "rcut_scale":
            return Axis(value, .75, 1.25, .05, tier=tier)
        lower = -20 if key in ("xmin", "rho0") or key.startswith("projector:") else 1e-10
        if key == "tr2":
            lower = 1e-16
        upper = 1 if key in ("beta", "dx") else 1e3
        if key == "xmin":
            upper = -.01
        if log_scale:
            step = 0.25 if key == "tr2" else 1.0
        else:
            if name == "opium" and key.startswith("radius:"):
                # OPIUM transition-metal pseudopotentials enter ghost windows quickly under +-10% jumps.
                step = max(abs(value) * .04, .03)
            else:
                step = abs(value) * .12 if value and key == "dx" else max(abs(value) * .10, .03)
        return Axis(value, lower, upper, step, tier=tier, log_scale=log_scale)

    for control in engine["controls"]:
        key, mode = control["key"], control["mode"]
        if mode not in ("native", "construction", "metadata") or key == "engine_options":
            continue
        if key in LOCKED:
            held[key] = "part of the requested physics, output or recipe identity"
        elif key == "channel_radii":
            for axis, value in stock.items():
                if axis.startswith("radius:") and value > 0:
                    add(axis, common_number(axis, value))
                if axis.startswith("augmentation:") and value > 0 and family != "nc":
                    add(axis, common_number(axis, value))
            if not any(axis.startswith("radius:") for axis in axes):
                held[key] = "no individually editable stock radius found"
        elif key == "extra_projectors":
            orbital = stock.get("projector_orbital")
            if orbital:
                add("extra_projector", Axis(None, choices=(None, orbital + ":0.25", orbital + ":0.75", orbital + ":1.5"),
                                            tier=control_tier(name, "extra_projector")))
            else:
                held[key] = "no unoccupied stock channel found"
        elif key in ("which_augfun", "rmatch_augfun") and family == "nc" or key == "nc_form" and family != "nc":
            held[key] = "inapplicable to this formulation"
        elif key in ENUM:
            if key == "lloc":
                match = re.search(r"(?im)^\s*lloc\s*=\s*(-?\d+)", text)
                choices = ENUM[key]
                present = tuple(CHANNELS.index(k[-1]) for k in stock if k.startswith("radius:"))
                if name in ("ape", "opium", "oncvpsp") and present:
                    choices = present + ((4,) if name == "oncvpsp" else ())
                elif name == "ld1":
                    choices = (-1,) + (present or (0, 1, 2, 3))
                if choices:
                    add(key, Axis(stock.get(key, int(match[1]) if match else None),
                                  choices=tuple(dict.fromkeys(choices)), tier=control_tier(name, key)))
            else:
                add(key, Axis(stock.get(key), choices=ENUM[key], tier=control_tier(name, key)))
        elif key in DEFAULTS:
            match = re.search(r"(?im)^\s*" + re.escape(key) + r"\s*[= \t]\s*(" + NUMBER + ")", text)
            add(key, common_number(key, numeric(match[1]) if match else stock.get(key, DEFAULTS[key])))
        else:
            held[key] = "requires editing the native deck or a declared construction family"

    # Provide virtual rcut_scale for fhi98pp once resolved stock channel radii exist.
    if name == "fhi98pp" and any(k.startswith("radius:") for k in axes) and "rcut_scale" not in axes:
        add("rcut_scale", Axis(1.0, 0.75, 1.25, 0.05, tier="physics"))

    for option in engine.get("native_options", []):
        key = "native:" + option["key"]
        if key in LOCKED:
            held[key] = "fixed partition or required validity check"
            continue
        if key == "native:augmentation.at_rcut" and family == "nc":
            held[key] = "requires PSQ augmentation in US or PAW"
            continue
        if name == "ape" and key == "native:scheme" and not stock.get("_ape_single_proj_scheme_ok", True):
            held[key] = "scheme change requires single-projector 4-column %PPComponents rows"
            continue
        if name == "adpack" and key in ("native:local.origin.ratio", "native:local.part.vps"):
            mode = re.search(r"(?im)^local\.type[ \t]+(\w+)", text)
            if (mode[1].lower() if mode else "simple") != ("simple" if key.endswith(".vps") else "polynomial"):
                held[key] = "requires the matching local-potential construction"
                continue
        split = key.rsplit(".", 1)
        if name == "oncvpsp" and len(split) == 2 and split[1] in tuple(CHANNELS) and f"radius:{split[1]}" not in stock:
            held[key] = "channel is absent in the stock recipe"
            continue
        if name == "ld1" and key.startswith("native:projector.shift.") and key not in stock:
            held[key] = "no unoccupied ld1 projector row exists in this channel"
            continue
        if name == "atompaw" and key == "native:paw.projector_energy" and stock.get("no_unbound_projectors"):
            held[key] = "no unbound projector is defined in this stock recipe"
            continue
        field = re.search(r"(?im)^\s*" + re.escape(option["key"]) + r"\s*(?:=\s*|[ \t]+)([^\s!#]+)", text)
        value = stock.get(key, field[1] if field else DEFAULTS.get(key))
        tier = control_tier(name, key)
        log_scale = is_log_scaled(key)
        if option["type"] == "enum":
            choices = tuple(dict.fromkeys(option["minimum"].split(",")))
            if name == "opium" and key == "native:method":
                choices = tuple(choice for choice in choices if choice != "rrkj")
                value = "opt" if value == "rrkj" else value
            add(key, Axis(value, choices=choices, tier=tier))
        elif value is not None:
            value = numeric(value)
            lower, upper = numeric(option["minimum"]), numeric(option["maximum"])
            integer = option["type"] == "integer"
            if option["type"] == "positive":
                lower = max(1e-17, lower)
            if name == "atompaw" and key == "native:paw.local_channel":
                req = min(4, stock.get("_atompaw_lmax", 3) + 1)
                upper = min(upper, float(req))
                if value >= req:
                    held[key] = "Vanderbilt local channel must stay above occupied projector lmax"
                    continue
                value = min(max(value, lower), upper)
            if name == "atompaw" and key in ("native:paw.local_energy", "native:paw.projector_energy"):
                lower, upper = max(lower, value - 2.0), min(upper, value + 2.0)
                step = min(max(abs(value) * .12, .08), .4)
            elif name == "ld1" and key.startswith("native:projector.shift."):
                step = max(abs(value) * .15, .4)
            elif log_scale:
                if key.startswith("native:fit.") and key.endswith("_weight"):
                    lower, upper, step = max(lower, 1e-2), min(upper, 1e4), 1.0
                else:
                    step = 0.25
            else:
                step = max(1, abs(value) * .1) if integer else (abs(value) * .15 if value else .025)
            add(key, Axis(value, lower, upper, step, integer=integer, tier=tier, log_scale=log_scale))
        else:
            held[key] = "numeric default is unavailable for this native recipe"
    return axes, held


def _infer_engine_family(axes, fixed=None):
    """Best-effort inference when encode() is called directly without explicit engine/family."""
    keys = set(axes) | set(fixed or ())
    if any(k.startswith("native:paw.") for k in keys):
        return "atompaw", "paw"
    if any(k.startswith(("native:ncon.", "native:qcut.", "native:nbas.", "native:debl.")) for k in keys):
        return "oncvpsp", "nc"
    if any(k.startswith("native:opt.") or k == "native:method" for k in keys):
        return "opium", "nc"
    if "native:rinner" in keys or any(k in keys for k in ("native:thresh", "native:damp")):
        return "uspp", "us"
    if any(k.startswith(("native:Blochl.", "native:vps.", "native:pcc.", "native:scf.")) for k in keys):
        return "adpack", "nc"
    if any(k.startswith("native:fit.") or k.startswith("native:atom.") for k in keys):
        return "gth", "nc"
    if any(k.startswith(("native:Mesh", "native:ODEInt", "native:ConvRel")) for k in keys):
        return "ape", "nc"
    if any(k.startswith(("native:nlcc.", "native:augmentation.", "native:projector.shift.")) for k in keys) or any(
        k.startswith("augmentation:") for k in keys
    ):
        return "ld1", "paw" if any(k.startswith("augmentation:") for k in keys) else "nc"
    if "native:scheme" in keys:
        return "fhi98pp", "nc"
    return "", "nc"


def encode(values, axes, fixed=None, *, engine=None, family=None):
    """Convert typed axis values into validated pseudo CLI overrides."""
    settings = dict(fixed or {})
    native = dict(entry.split("=", 1) for entry in settings.pop("engine_options", []))
    fixed_native = set(native)
    radii = {entry.split(":")[0]: entry.split(":")[1:] for entry in settings.pop("channel_radii", [])}
    if not engine:
        engine, inferred_fam = _infer_engine_family(axes, fixed)
        family = family or inferred_fam
    family = family or "nc"

    if any(key in values for key in ("xmin", "dx", "rmax")):
        settings["grid"] = ":".join(str(values.get(key, axes[key].baseline)) for key in ("xmin", "dx", "rmax"))
    for key, value in values.items():
        if key.startswith("native:"):
            native[key.split(":", 1)[1]] = value
        elif key.startswith("radius:") or key.startswith("augmentation:"):
            kind, channel = key.split(":")
            if channel not in radii:
                radii[channel] = [axes[f"radius:{channel}"].baseline]
            fields = radii[channel]
            if kind == "radius":
                fields[0] = value
            else:
                fields[1:] = [value]
        elif key == "extra_projector":
            if value is not None:
                settings["extra_projectors"] = [*settings.get("extra_projectors", []), value]
        elif key not in ("xmin", "dx", "rmax"):
            settings[key] = value

    # Coupled ONCVPSP basis & projector integrity rules.
    if "dvloc0" in native:
        if "lloc" in settings and settings["lloc"] != 4:
            raise ValueError("dvloc0 requires the independent local potential")
        settings["lloc"] = 4
    if any(key.startswith("opt.") for key in native):
        if native.get("method", "opt") not in ("opt", "rrkj"):
            raise ValueError("OPIUM optimization axes require the optimized construction")
    for channel in CHANNELS:
        ncon, nbas, nproj, debl = (f"{p}.{channel}" for p in ("ncon", "nbas", "nproj", "debl"))
        if not any(key in native for key in (ncon, nbas, nproj, debl)):
            continue
        if not all("native:" + key in axes or key in native for key in (ncon, nbas, nproj)):
            continue

        def chosen(key):
            return int(float(native[key])) if key in native else int(axes["native:" + key].baseline)

        continuity, basis, projectors = map(chosen, (ncon, nbas, nproj))
        if debl in native and projectors < 2:
            if nproj in fixed_native:
                raise ValueError("projector separation requires a second projector")
            projectors = native[nproj] = 2
        minimum = continuity + (3 if projectors == 2 else 2)
        if not minimum <= basis <= continuity + 5:
            if nbas in fixed_native:
                raise ValueError("the fixed basis is incompatible with the proposed projector or continuity count")
            native[nbas] = max(minimum, min(continuity + 5, basis))

    # Shared NLCC cleanup rules.
    if "pcc.ratio" in native or "pcc.ratio.origin" in native:
        if settings.get("nlcc") == "off":
            raise ValueError("partial-core ratios require NLCC")
        settings["nlcc"] = "on"
    if "nlcc.new_core" in native:
        if settings.get("nlcc") == "off":
            raise ValueError("ld1 partial-core construction requires NLCC")
        settings["nlcc"] = "on"
    if "augmentation.at_rcut" in native:
        if settings.get("which_augfun", "PSQ") != "PSQ":
            raise ValueError("channel-dependent augmentation requires PSQ")
        settings["which_augfun"] = "PSQ"
    if settings.get("nlcc") == "off":
        if (fixed or {}).keys() & {"rcore", "rho0"}:
            raise ValueError("the fixed core-correction controls require NLCC")
        settings.pop("rcore", None)
        settings.pop("rho0", None)

    validate_and_adapt(engine, family, settings, native, radii, axes, values, fixed=fixed)

    if settings.get("nlcc") == "on" and "rcore" not in settings and "rcore" in axes:
        nlcc_axis = axes.get("nlcc")
        if nlcc_axis is not None and nlcc_axis.baseline in (None, "off"):
            baseline = axes["rcore"].baseline
            settings["rcore"] = baseline if (baseline is not None and baseline > 0) else DEFAULTS["rcore"]

    if native:
        settings["engine_options"] = [f"{key}={value}" for key, value in sorted(native.items())]
    if radii:
        settings["channel_radii"] = [":".join(map(str, (key, *items))) for key, items in sorted(radii.items())]
    return settings


def proposals(axes, incumbent, step=1.0, *, single_first=False, coupling="all"):
    """Yield candidate setting dicts around ``incumbent`` (singles and diagonal pairs)."""
    changes = [(key, axes[key].neighbours(incumbent.get(key, axes[key].baseline), step))
               for key in axes]
    changes = [(key, values) for key, values in changes if values]
    seen = set()

    def unique(item):
        token = tuple((k, tuple(v) if isinstance(v, list) else v) for k, v in sorted(item.items()))
        if token in seen:
            return False
        seen.add(token)
        return True

    def corners(first_key, first_vals, second_key, second_vals):
        pairs = (
            (first_vals[0], second_vals[-1]),
            (first_vals[-1], second_vals[0]),
            (first_vals[0], second_vals[0]),
            (first_vals[-1], second_vals[-1]),
        )
        for a_val, b_val in pairs:
            candidate = {**incumbent, first_key: a_val, second_key: b_val}
            if unique(candidate):
                yield candidate

    singles = [
        candidate
        for key, values in changes
        for value in values
        if unique(candidate := {**incumbent, key: value})
    ]
    if single_first:
        yield from singles
        if coupling == "none":
            return
    for i, (key, values) in enumerate(changes):
        if len(changes) > 1:
            second, options = changes[(i + 1) % len(changes)]
            yield from corners(key, values, second, options)
    if not single_first:
        yield from singles
    if coupling != "all":
        return
    for (a, av), (b, bv) in combinations(changes, 2):
        yield from corners(a, av, b, bv)


def valid_proposals(axes, candidates, fixed=None, *, engine=None, family=None):
    for candidate in candidates:
        try:
            yield encode(candidate, axes, fixed, engine=engine, family=family), candidate
        except ValueError:
            continue


def transferable(axes, donor_axes, values, engine, donor_engine, family, donor_family=None):
    """Express a donor's measured changes relative to the recipient's stock."""
    arm, donor = (engine, family), (donor_engine, donor_family or family)
    result = {}
    for key, source in routes(arm, donor, axes, donor_axes):
        if source in values:
            value = map_value(
                key, values[source], axes[key], donor_axes[source], arm,
                recipient_axes=axes, donor_axes=donor_axes, donor_arm=donor,
            )
            if value is not None:
                result[key] = value
    return result


def donor_channel_priorities(arm, arms):
    """Rank angular channels ('d','p','s','f') by verified relative drops observed in other engines."""
    scores = {}
    target_engine = arm["engine"]
    for donor in arms:
        if donor["engine"] == target_engine or not donor.get("trials"):
            continue
        stock = donor["trials"][0]
        base = resolved_score(donor["engine"], stock, stock)
        if not base or base[1] <= 0:
            continue
        for row in donor["trials"][1:]:
            sc = resolved_score(donor["engine"], stock, row)
            if not sc or sc[0] != base[0]:
                continue
            drop = (base[1] - sc[1]) / base[1]
            if drop <= 0.01:
                continue
            for key in row.get("search_values", {}):
                if key.startswith("radius:"):
                    ch = key.split(":", 1)[1]
                    if drop > scores.get(ch, 0.0):
                        scores[ch] = drop
    return tuple(ch for ch, _ in sorted(scores.items(), key=lambda item: (-item[1], item[0])))


def incumbent(trials, engine=""):
    attempts = [trial for trial in trials if trial["status"] == "generated" and
                trial.get("valence_compatible", True) and
                (not trial["binary_variant"] or trial.get("search_values") or trial.get("same_native_inputs"))]
    if not attempts:
        return None
    resolved = [row for row in attempts if row.get("cutoff_comparison", {}).get("resolved")]
    if resolved:
        return min(resolved, key=lambda row: row["cutoff_comparison"]["error_Ry_atom"])
    unresolved = [row for row in attempts if "cutoff_comparison" in row]
    if unresolved:
        return min(unresolved, key=lambda row: (row["cutoff_comparison"]["drift_Ry_atom"],
                                                row["cutoff_comparison"]["error_Ry_atom"]))
    comparison = atomic_comparison(engine, attempts, "stock") if attempts[0]["id"] == "stock" else None
    if comparison:
        return next(row for row in attempts if row["id"] == comparison["selected"])
    if engine == "gth":
        residuals = [(numeric(row["native"]["max_dE_Ry"]), row) for row in attempts
                     if row.get("native", {}).get("transferability") in ("excellent", "good", "marginal", "poor")
                     and row["native"].get("max_dE_Ry")]
        valid = [pair for pair in residuals if math.isfinite(pair[0])]
        if valid:
            return min(valid, key=lambda pair: pair[0])[1]
    return attempts[0]


def record_key(options):
    return tuple((key, tuple(value) if isinstance(value, list) else value) for key, value in sorted(options.items()))


def trial_valence(trial):
    return trial.get("valence_electrons", trial.get("cutoff_comparison", {}).get("valence_electrons"))


def plateau_score(engine, baseline, row):
    if (row.get("status", "generated") != "generated" or not row.get("valence_compatible", True)
            or row.get("native", {}).get("transferability") == "ghost"):
        return None
    stock_charge, charge = trial_valence(baseline), trial_valence(row)
    if stock_charge is not None and charge != stock_charge:
        return None
    if "material_training" in baseline:
        material = row.get("material_training", {})
        if material.get("resolved"):
            return "material reference error", material["error"], material["passes"]
        return None
    measured = row.get("cutoff_comparison", {})
    charge = baseline.get("cutoff_comparison", {}).get("valence_electrons")
    if measured.get("resolved") and (charge is None or measured.get("valence_electrons") == charge):
        return "QE cutoff error", measured["error_Ry_atom"], measured.get("passes", False)
    if engine == "gth":
        native = row.get("native", {})
        if native.get("transferability") in ("good", "excellent", "marginal", "poor") and native.get("max_dE_Ry"):
            return "GTH occupied-state fit residual", numeric(native["max_dE_Ry"]), native["transferability"] in ("good", "excellent")
    if score := matched_atomic_score(engine, baseline, row):
        return (*score, True)
    return None


def comparison_allowance(metric, before, after, error, tolerance):
    if metric == "material reference error":
        drift = sum(row["material_training"]["drift"] for row in (before, after))
    elif metric == "QE cutoff error":
        drift = sum(row["cutoff_comparison"].get("drift_Ry_atom", 0) for row in (before, after))
    else:
        drift = 0
    return max(error * tolerance, drift)


def resolved_score(engine, baseline, row):
    score = plateau_score(engine, baseline, row)
    return score if score and math.isfinite(score[1]) and score[1] >= 0 else None


def _row_uncertainty(row):
    if "material_training" in row:
        return float(row["material_training"].get("drift") or 0.0)
    if "cutoff_comparison" in row:
        return float(row["cutoff_comparison"].get("drift_Ry_atom") or 0.0)
    return 0.0


def _is_better_trial(score, row, center_score, anchor, tolerance, selection):
    if center_score is None or (score[2] and not center_score[2]):
        return True
    if score[2] == center_score[2]:
        allowance = comparison_allowance(score[0], anchor, row, center_score[1], tolerance)
        if center_score[1] - score[1] > allowance:
            return True
        if (selection in ("cost", "pareto") and score[2]
                and abs(center_score[1] - score[1]) <= allowance
                and candidate_cost(row) < candidate_cost(anchor)):
            return True
    return False


def _rank_winners(better, selection):
    return min(
        better,
        key=lambda item: (not item[0][2], *rank_tuple(item[0][1], candidate_cost(item[1]), selection, item[1]["id"])),
    )[1]


def _single_axis_values(axis, center_val, step):
    return axis.neighbours(center_val, step)


def _clamp_axis(axis, val):
    clamped = max(axis.lower, min(axis.upper, float(val)))
    return round(clamped) if axis.integer else float(f"{clamped:.8g}")


def _clean_values(values, axes):
    return {name: val for name, val in values.items() if name in axes and val != axes[name].baseline}


def _subspace_gp_proposal(
    arm, axes, anchor, trials, fixed, status, history, binary, active_keys, center_score, seed
):
    """Fit a whitened Gaussian-process surrogate on top sensitive Tier-1 axes and pick highest EI."""
    engine, family = arm["engine"], arm["family"]
    baseline = trials[0]
    sens = status.get("sensitivities") or {}
    numeric_keys = [
        k for k in active_keys
        if k in axes and not axes[k].choices and isinstance(axes[k].baseline, (int, float))
    ]
    if len(numeric_keys) < 2:
        return None

    # Rank subspace coordinates: measured sensitivities first, then Tier-1 priority (radii/qcut).
    ranked_sub = sorted(
        numeric_keys,
        key=lambda k: (-float(sens.get(k, 0.0)), not k.startswith("radius:"), active_keys.index(k)),
    )[:4]

    center_vals = _clean_values(anchor.get("search_values", {}), axes)
    step_scale = float(status.get("step", 1.0) or 1.0)
    rng = random.Random(hash((seed, engine, family, anchor["id"], len(trials), len(status.get("sweeps", [])))))

    # Gather resolved observations on comparable metric for surrogate fitting.
    obs = []
    for row in trials:
        if row["binary_variant"] != binary:
            continue
        sc = resolved_score(engine, baseline, row)
        if sc and (center_score is None or sc[0] == center_score[0]):
            rv = _clean_values(row.get("search_values", {}), axes)
            obs.append((rv, float(sc[1])))

    best_err = center_score[1] if center_score else (min((e for _, e in obs), default=1.0))

    raw_candidates = []
    # 1. Coupled corners along top sensitive pairs at current and half step.
    for s_mult in (step_scale, step_scale * 0.5):
        for ka, kb in combinations(ranked_sub[:3], 2):
            va_c = center_vals.get(ka, axes[ka].baseline)
            vb_c = center_vals.get(kb, axes[kb].baseline)
            nas = axes[ka].neighbours(va_c, s_mult)
            nbs = axes[kb].neighbours(vb_c, s_mult)
            if nas and nbs:
                for va in (nas[0], nas[-1]):
                    for vb in (nbs[0], nbs[-1]):
                        raw_candidates.append({**center_vals, ka: va, kb: vb})

    # 2. Midpoints & gentle extrapolations from top-3 measured trials cleanly combined.
    top_obs = sorted(obs, key=lambda pair: pair[1])[:3]
    for ov, _ in top_obs:
        if ov != center_vals:
            mid = dict(center_vals)
            changed = False
            for k in ranked_sub:
                c_k = float(center_vals.get(k, axes[k].baseline))
                o_k = float(ov.get(k, axes[k].baseline))
                if not math.isclose(c_k, o_k):
                    mid[k] = _clamp_axis(axes[k], 0.5 * (c_k + o_k))
                    changed = True
            if changed:
                raw_candidates.append(mid)

    # 3. Deterministic interior trust-region samples inside top-4 subspace.
    for _ in range(96):
        cand = dict(center_vals)
        k_sub = rng.sample(ranked_sub, min(len(ranked_sub), rng.choice((2, 3))))
        for k in k_sub:
            ax = axes[k]
            cur = float(center_vals.get(k, ax.baseline))
            span = (cur * (0.12 * step_scale) if ax.log_scale and cur > 0 else ax.step * step_scale * 1.4)
            delta = rng.uniform(-span, span)
            cand[k] = _clamp_axis(ax, cur + delta)
        raw_candidates.append(cand)

    # Deduplicate and constrain cleanly BEFORE scoring.
    feasible = []
    seen = set(history)
    for enc, vals in valid_proposals(axes, (_clean_values(c, axes) for c in raw_candidates),
                                      fixed, engine=engine, family=family):
        rk = record_key(enc)
        if rk not in seen:
            seen.add(rk)
            feasible.append((enc, _clean_values(vals, axes)))
    if not feasible:
        return None

    # Score feasible pool using RBF GP posterior (minimize predicted error - kappa * std).
    if len(obs) >= 3:
        widths = {}
        for k in ranked_sub:
            vals_k = [float(rv.get(k, axes[k].baseline)) for rv, _ in obs]
            span = max(vals_k) - min(vals_k)
            widths[k] = max(span, float(axes[k].step or 0.05), 1e-4)

        def vec(rv):
            return [((float(rv.get(k, axes[k].baseline)) - float(center_vals.get(k, axes[k].baseline))) / widths[k])
                    for k in ranked_sub]

        def kern(u, v):
            return math.exp(-sum((a - b) ** 2 for a, b in zip(u, v)))

        xs = [vec(rv) for rv, _ in obs]
        ys = [e for _, e in obs]
        mean_y = sum(ys) / len(ys)
        scale_y = max(max(ys) - min(ys), 1e-6)
        norm_ys = [(y - mean_y) / scale_y for y in ys]

        # Cholesky of K + noise * I
        chol = []
        alpha = []
        for i in range(len(xs)):
            row = []
            for j in range(i):
                row.append((kern(xs[i], xs[j]) - sum(a * b for a, b in zip(row, chol[j]))) / chol[j][j])
            diag = math.sqrt(max(1e-8, 1.02 - sum(x * x for x in row)))
            alpha.append((norm_ys[i] - sum(a * b for a, b in zip(row, alpha))) / diag)
            chol.append([*row, diag])

        def acq(pair):
            v = vec(pair[1])
            proj = []
            for j, ch_row in enumerate(chol):
                proj.append((kern(xs[j], v) - sum(a * b for a, b in zip(proj, ch_row))) / ch_row[j])
            pred = mean_y + scale_y * sum(a * b for a, b in zip(proj, alpha))
            std = scale_y * math.sqrt(max(0.0, 1.0 - sum(p * p for p in proj)))
            # Lower LCB (lower predicted error with uncertainty exploration bonus) wins.
            return (pred - 0.65 * std, -std, tuple(sorted(pair[1].items())))

        chosen_enc, chosen_vals = min(feasible, key=acq)
    else:
        chosen_enc, chosen_vals = feasible[0]

    return chosen_enc, chosen_vals, {
        "kind": "adaptive", "parent": anchor["id"], "step": step_scale,
        "binary_variant": binary, "subspace": ranked_sub, "expected_improvement": True,
    }


def _propose_line_search(arm, axes, anchor, trials, fixed, status, history, binary):
    """After a winning numeric step on one axis, test extrapolation or midpoint along that direction."""
    engine, family = arm["engine"], arm["family"]
    info = status.get("line_search")
    if not info or info.get("trials_used", 0) >= 2:
        return None
    key = info.get("axis")
    prev_val = info.get("prev_val")
    if key not in axes or axes[key].choices or prev_val is None:
        return None
    center_vals = _clean_values(anchor.get("search_values", {}), axes)
    cur_val = center_vals.get(key, axes[key].baseline)
    if not isinstance(cur_val, (int, float)) or not isinstance(prev_val, (int, float)):
        return None
    delta = float(cur_val) - float(prev_val)
    if math.isclose(delta, 0.0):
        return None

    targets = [
        _clamp_axis(axes[key], float(cur_val) + delta),        # extrapolate winning trend
        _clamp_axis(axes[key], float(cur_val) - 0.5 * delta),  # bisect if extrapolation hits edge
    ]
    for target_val in targets:
        if math.isclose(float(target_val), float(cur_val)):
            continue
        cand = {**center_vals, key: target_val}
        for enc, vals in valid_proposals(axes, [_clean_values(cand, axes)], fixed, engine=engine, family=family):
            if record_key(enc) not in history:
                info["trials_used"] = info.get("trials_used", 0) + 1
                return enc, _clean_values(vals, axes), {
                    "kind": "adaptive", "parent": anchor["id"],
                    "step": abs(delta), "binary_variant": binary, "line_search": key,
                }
    return None


def _propose_tier2_repair(arm, axes, anchor, trials, fixed, history, binary):
    """Escalate to Tier-2 solver/grid repair knobs ONLY when numerical drift or SCF failures happen."""
    engine, family = arm["engine"], arm["family"]
    needs_repair = False
    for row in trials[-4:]:
        if row["binary_variant"] != binary:
            continue
        mt = row.get("material_training") or {}
        if mt.get("failure_stage") in ("unconverged_numerical_drift", "consumer_failed"):
            needs_repair = True
        elif row.get("status") == "failed" and "tolerance" in (row.get("error") or "").lower():
            needs_repair = True
        elif row.get("cutoff_comparison") and not row["cutoff_comparison"].get("resolved"):
            needs_repair = True
    if not needs_repair:
        return None

    center_vals = _clean_values(anchor.get("search_values", {}), axes)
    repair_keys = ordered_axis_keys(axes, tier="repair", engine=engine, values=center_vals, fixed=fixed)
    for key in repair_keys:
        ax = axes[key]
        cur = center_vals.get(key, ax.baseline)
        for cand_val in ax.neighbours(cur, 1.0):
            cand = {**center_vals, key: cand_val}
            for enc, vals in valid_proposals(axes, [_clean_values(cand, axes)], fixed, engine=engine, family=family):
                if record_key(enc) not in history:
                    return enc, _clean_values(vals, axes), {
                        "kind": "adaptive", "parent": anchor["id"],
                        "step": 1.0, "binary_variant": binary, "repair_axis": key,
                    }
    return None


def _refine_1d(arm, axes, anchor, trials, tolerance, patience, *, selection="accuracy"):
    """Exact 1D single-axis neighborhood loop preserving classic regression behavior."""
    steps = (1.0, .5, .25, .125)
    status = arm.setdefault("optimization", {"state": "searching", "sweeps": [], "level": 0})
    fixed = arm.get("fixed_options")
    baseline = trials[0]
    engine, family = arm["engine"], arm["family"]
    by_id = {row["id"]: row for row in trials}
    if status.get("center") in by_id:
        anchor = by_id[status["center"]]
    anchor = anchor or baseline
    center_score = resolved_score(engine, baseline, anchor)

    def evaluate_step(step, coupling):
        nonlocal anchor, center_score
        status.update(center=anchor["id"], step=step)
        binary = anchor["binary_variant"]
        values = _clean_values(anchor.get("search_values", {}), axes)
        history = {record_key(row["options"]): row for row in trials if row["binary_variant"] == binary}
        neighbors = {}
        options = proposals(axes, values, step, single_first=True, coupling=coupling)
        normalized = (_clean_values(changes, axes) for changes in options)
        for encoded, changes in valid_proposals(axes, normalized, fixed, engine=engine, family=family):
            key = record_key(encoded)
            if key not in history:
                return encoded, changes, {"kind": "adaptive", "parent": anchor["id"],
                                          "step": step, "binary_variant": binary}
            if history[key] is not anchor:
                neighbors[key] = history[key]
        for row in trials:
            decision = row.get("decision", {})
            if (decision.get("kind") == "transfer" and decision.get("parent") == anchor["id"]
                    and row["binary_variant"] == binary):
                neighbors[record_key(row["options"])] = row
        center_score = resolved_score(engine, baseline, anchor)
        center_charge = trial_valence(anchor)
        measured = [(score, row) for row in neighbors.values()
                    if (score := resolved_score(engine, baseline, row)) and
                    (center_score is None or (score[0] == center_score[0] and trial_valence(row) == center_charge))]
        better = [(score, row) for score, row in measured
                  if _is_better_trial(score, row, center_score, anchor, tolerance, selection)]
        status["sweeps"].append({"center": anchor["id"], "step": step, "neighbors": len(neighbors),
                                 "comparable": len(measured),
                                 "metric": center_score[0] if center_score else None})
        if better:
            anchor = _rank_winners(better, selection)
            status.update(center=anchor["id"], level=0)
            return "recentered"
        return None

    while True:
        while status["level"] < len(steps):
            res = evaluate_step(steps[status["level"]], "none")
            if isinstance(res, tuple):
                return res
            if res == "recentered":
                continue
            status["level"] += 1
        if anchor is baseline and not status.get("coarse_attempted"):
            res = evaluate_step(2.0, "none")
            if isinstance(res, tuple):
                return res
            status["coarse_attempted"] = True
            if res == "recentered":
                continue
        break

    evidence = {row["id"] for row in trials if row.get("decision", {}).get("kind") in ("adaptive", "transfer")
                and (score := resolved_score(engine, baseline, row)) and center_score and score[0] == center_score[0]}
    last = next((sweep for sweep in reversed(status["sweeps"]) if sweep["neighbors"]), status["sweeps"][-1])
    state = ("locally converged" if center_score and center_score[2] and len(evidence) >= patience
             and last["neighbors"] == last["comparable"] else "inconclusive")
    status["state"] = state
    status["resolution_stop"] = resolution_stop_reason(
        state=state, anchor_id=anchor["id"], final_step=last.get("step", steps[-1]),
        sweeps=status["sweeps"], axes=axes, center_score=center_score,
        tolerance=tolerance, patience=patience, evidence_count=len(evidence),
        comparable_neighbors=last["comparable"], total_neighbors=last["neighbors"],
        remaining_moves=0, uncertainty=_row_uncertainty(anchor),
    )
    return None


def refine_neighborhood(arm, axes, anchor, trials, tolerance, patience, *,
                      selection="accuracy", preferred_channels=(), seed=42):
    """Multi-axis tiered search with immediate recentering, line search, and GP subspace refinement."""
    validate_selection(selection)
    status = arm.setdefault("optimization", {"state": "searching", "sweeps": [], "level": 0})
    fixed = arm.get("fixed_options")
    baseline = trials[0]
    engine, family = arm["engine"], arm["family"]
    if not axes:
        state = "catalogue unavailable" if arm.get("search_space_error") else "no tunable controls"
        status["state"] = state
        status["resolution_stop"] = resolution_stop_reason(
            state=state, anchor_id=baseline.get("id"), final_step=None, sweeps=status["sweeps"],
            axes=axes, center_score=None, tolerance=tolerance, patience=patience,
            evidence_count=0, comparable_neighbors=0, total_neighbors=0,
        )
        return None
    if len(axes) == 1:
        return _refine_1d(arm, axes, anchor, trials, tolerance, patience, selection=selection)

    steps = (1.0, .5, .25, .125)
    by_id = {row["id"]: row for row in trials}
    if status.get("center") in by_id:
        anchor = by_id[status["center"]]
    anchor = anchor or baseline
    status.setdefault("sensitivities", {})
    status.setdefault("axis_index", 0)
    status.setdefault("subspace_centers", [])
    status.setdefault("repair_attempted", False)

    def maybe_recenter():
        nonlocal anchor
        center_score = resolved_score(engine, baseline, anchor)
        center_charge = trial_valence(anchor)
        binary = anchor["binary_variant"]
        better = []
        for row in trials:
            if row is anchor or row["binary_variant"] != binary:
                continue
            dec = row.get("decision") or {}
            # Only recenter on newly generated adaptive/transfer trials descended from anchor or strictly better.
            sc = resolved_score(engine, baseline, row)
            if not sc or (center_score is not None and (sc[0] != center_score[0] or trial_valence(row) != center_charge)):
                continue
            # Update axis sensitivity for single-axis steps relative to parent.
            parent_row = by_id.get(dec.get("parent"))
            if parent_row and dec.get("kind") == "adaptive":
                p_vals = _clean_values(parent_row.get("search_values", {}), axes)
                r_vals = _clean_values(row.get("search_values", {}), axes)
                changed = [k for k in axes if r_vals.get(k, axes[k].baseline) != p_vals.get(k, axes[k].baseline)]
                p_sc = resolved_score(engine, baseline, parent_row)
                if len(changed) == 1 and p_sc and p_sc[0] == sc[0] and p_sc[1] > 0:
                    k = changed[0]
                    ax = axes[k]
                    pv = p_vals.get(k, ax.baseline)
                    rv = r_vals.get(k, ax.baseline)
                    rel_step = (abs(float(rv) - float(pv)) / max(abs(float(pv or 1.0)), 1e-6)
                                if isinstance(rv, (int, float)) and isinstance(pv, (int, float)) else 0.1)
                    sens = abs(p_sc[1] - sc[1]) / max(p_sc[1] * max(rel_step, 1e-3), 1e-6)
                    status["sensitivities"][k] = max(float(status["sensitivities"].get(k, 0.0)), sens)
            if _is_better_trial(sc, row, center_score, anchor, tolerance, selection):
                better.append((sc, row))
        if not better:
            return False

        # Wait for the opposite sign ONLY when currently in the middle of checking a 2-sided single axis.
        winner = _rank_winners(better, selection)
        win_dec = winner.get("decision") or {}
        if win_dec.get("kind") == "adaptive" and win_dec.get("parent") == anchor["id"] and "line_search" not in win_dec:
            p_vals = _clean_values(anchor.get("search_values", {}), axes)
            w_vals = _clean_values(winner.get("search_values", {}), axes)
            diff_axes = [k for k in axes if w_vals.get(k, axes[k].baseline) != p_vals.get(k, axes[k].baseline)]
            if len(diff_axes) == 1:
                k = diff_axes[0]
                prev_v = p_vals.get(k, axes[k].baseline)
                cur_v = w_vals.get(k, axes[k].baseline)
                status["line_search"] = {"axis": k, "prev_val": prev_v, "cur_val": cur_v, "trials_used": 0}
        else:
            status.pop("line_search", None)

        anchor = winner
        status.update(center=anchor["id"], level=0, axis_index=0)
        return True

    # Before proposing next probe, recenter immediately if the latest run won.
    maybe_recenter()

    while True:
        binary = anchor["binary_variant"]
        center_vals = _clean_values(anchor.get("search_values", {}), axes)
        history = {record_key(row["options"]): row for row in trials if row["binary_variant"] == binary}
        center_score = resolved_score(engine, baseline, anchor)
        active_keys = ordered_axis_keys(
            axes, tier="physics", engine=engine, values=center_vals, fixed=fixed,
            preferred_channels=preferred_channels,
        )
        if not active_keys:
            active_keys = ordered_axis_keys(
                axes, tier=None, engine=engine, values=center_vals, fixed=fixed,
                preferred_channels=preferred_channels,
            )

        # 1. Immediate extrapolation / bracket along an active winning line-search axis.
        line_cand = _propose_line_search(arm, axes, anchor, trials, fixed, status, history, binary)
        if line_cand is not None:
            return line_cand

        # 2. Scan active Tier-1 axes sequentially around anchor at current resolution step.
        while status["level"] < len(steps):
            step = steps[status["level"]]
            status.update(center=anchor["id"], step=step)
            idx = status.get("axis_index", 0)
            while idx < len(active_keys):
                key = active_keys[idx]
                cur = center_vals.get(key, axes[key].baseline)
                cands = [{**center_vals, key: val} for val in _single_axis_values(axes[key], cur, step)]
                for enc, chg in valid_proposals(axes, (_clean_values(c, axes) for c in cands),
                                                fixed, engine=engine, family=family):
                    if record_key(enc) not in history:
                        status["axis_index"] = idx
                        return enc, _clean_values(chg, axes), {
                            "kind": "adaptive", "parent": anchor["id"],
                            "step": step, "binary_variant": binary, "axis": key,
                        }
                idx += 1
                status["axis_index"] = idx

            # Coordinate sweep over active Tier-1 axes at `step` finished; summarize sweep.
            sweep_keys = [
                record_key(enc)
                for key in active_keys
                for val in _single_axis_values(axes[key], center_vals.get(key, axes[key].baseline), step)
                for enc, _ in valid_proposals(axes, [_clean_values({**center_vals, key: val}, axes)],
                                              fixed, engine=engine, family=family)
            ]
            neighbors = [history[rk] for rk in sweep_keys if rk in history and history[rk] is not anchor]
            center_charge = trial_valence(anchor)
            measured = [
                r for r in neighbors
                if (sc := resolved_score(engine, baseline, r))
                and (center_score is None or (sc[0] == center_score[0] and trial_valence(r) == center_charge))
            ]
            status["sweeps"].append({
                "center": anchor["id"], "step": step,
                "neighbors": len(neighbors), "comparable": len(measured),
                "metric": center_score[0] if center_score else None,
            })

            # 3. After level-0 or level-1 coordinate sweep stalls, run coupled Top-K GP subspace refinement!
            sub_token = f"{anchor['id']}@{step}"
            sub_used = [t for t in trials if (t.get("decision") or {}).get("parent") == anchor["id"]
                        and (t.get("decision") or {}).get("subspace") and t["binary_variant"] == binary]
            sub_budget = min(4, max(2, len(active_keys)))
            if status["level"] in (0, 1) and len(sub_used) < sub_budget:
                sub_cand = _subspace_gp_proposal(
                    arm, axes, anchor, trials, fixed, status, history, binary,
                    active_keys, center_score, seed,
                )
                if sub_cand is not None:
                    return sub_cand
            if sub_token not in status["subspace_centers"]:
                status["subspace_centers"].append(sub_token)

            status["level"] += 1
            status["axis_index"] = 0

        # 4. Coarse escape jump if stalled around baseline without moving.
        if anchor is baseline and not status.get("coarse_attempted"):
            status["coarse_attempted"] = True
            for key in active_keys:
                cur = center_vals.get(key, axes[key].baseline)
                cands = [{**center_vals, key: val} for val in _single_axis_values(axes[key], cur, 2.0)]
                for enc, chg in valid_proposals(axes, (_clean_values(c, axes) for c in cands),
                                                fixed, engine=engine, family=family):
                    if record_key(enc) not in history:
                        return enc, _clean_values(chg, axes), {
                            "kind": "adaptive", "parent": anchor["id"],
                            "step": 2.0, "binary_variant": binary, "coarse": True, "axis": key,
                        }

        # 5. Tier-2 numerical repair escalation if convergence drift / SCF failure occurred.
        if not status.get("repair_attempted"):
            repair_used = sum(1 for t in trials if (t.get("decision") or {}).get("repair_axis"))
            if repair_used < 3:
                rep_cand = _propose_tier2_repair(arm, axes, anchor, trials, fixed, history, binary)
                if rep_cand is not None:
                    return rep_cand
            status["repair_attempted"] = True
        break

    evidence = {row["id"] for row in trials if row.get("decision", {}).get("kind") in ("adaptive", "transfer")
                and (score := resolved_score(engine, baseline, row)) and center_score and score[0] == center_score[0]}
    sweeps = status["sweeps"] or [{"center": anchor["id"], "step": steps[-1], "neighbors": 0, "comparable": 0}]
    last = next((sweep for sweep in reversed(sweeps) if sweep["neighbors"]), sweeps[-1])
    state = ("locally converged" if center_score and center_score[2] and len(evidence) >= patience
             and last["neighbors"] == last["comparable"] else "inconclusive")
    status["state"] = state
    status["resolution_stop"] = resolution_stop_reason(
        state=state, anchor_id=anchor["id"], final_step=last.get("step", steps[-1]),
        sweeps=status["sweeps"], axes=active_keys, center_score=center_score,
        tolerance=tolerance, patience=patience, evidence_count=len(evidence),
        comparable_neighbors=last["comparable"], total_neighbors=last["neighbors"],
        remaining_moves=0, uncertainty=_row_uncertainty(anchor),
    )
    return None


def best_measured(arm, tolerance, selection="accuracy"):
    validate_selection(selection)
    trials = [row for row in arm["trials"] if not row.get("baseline_only")]
    if not trials:
        return None
    baseline = trials[0]
    engine = arm["engine"]
    stock_score = resolved_score(engine, baseline, baseline)
    contenders = []
    for row in trials:
        if row["binary_variant"] and not (row.get("same_native_inputs") or row.get("search_values")):
            continue
        score = resolved_score(engine, baseline, row)
        if not score or (stock_score and score[0] != stock_score[0]):
            continue
        if stock_score and row is not baseline and (not score[2] or stock_score[2]):
            gain = stock_score[1] - score[1]
            allowance = comparison_allowance(score[0], baseline, row, stock_score[1], tolerance)
            if selection == "accuracy":
                if gain <= allowance:
                    continue
            elif gain < -allowance:
                continue
            elif abs(gain) <= allowance and candidate_cost(row) >= candidate_cost(baseline):
                continue
        contenders.append((score, row))
    if not contenders:
        return None
    feasible = [item for item in contenders if item[0][2]]
    if feasible:
        ranked = rank_candidates(
            feasible,
            selection,
            get_id=lambda item: item[1]["id"],
            get_error=lambda item: item[0][1],
            get_cost=lambda item: candidate_cost(item[1]),
        )
        return ranked["ranked"][0][1]
    return min(contenders, key=lambda item: (not item[0][2], item[0][1], candidate_cost(item[1]), item[1]["id"]))[1]


def mapped_proposals(arm, arms, spaces, anchor, tolerance, *, selection="accuracy", rescue_charge=None):
    if not anchor:
        return []
    recipient = arm["trials"][0]
    received = plateau_score(arm["engine"], recipient, anchor)
    rescue = received is None and rescue_charge is not None
    charge = rescue_charge if rescue else trial_valence(anchor)
    if not rescue and (received is None or charge is None or trial_valence(recipient) != charge):
        return []
    result = []
    target = (arm["engine"], arm["family"])
    for donor in arms:
        key = (donor["engine"], donor["family"])
        if key[0] == target[0] or not donor["trials"]:
            continue
        best = best_measured(donor, tolerance, selection=selection)
        stock = donor["trials"][0]
        if not best or trial_valence(best) != charge or trial_valence(stock) != charge:
            continue
        baseline, score = (plateau_score(key[0], stock, trial) for trial in (stock, best))
        if not baseline or not score or baseline[0] != score[0] or (rescue and not score[2]):
            continue
        metric, base, _ = baseline
        gain = base - score[1]
        resolution = comparison_allowance(metric, stock, best, base, tolerance)
        if not math.isfinite(gain) or gain <= resolution or gain <= 0:
            continue
        changed = transferable(spaces[target], spaces[key], best.get("search_values", {}),
                               target[0], key[0], target[1], key[1])
        if changed:
            recipient_metric = received[0] if received else None
            result.append((metric == recipient_metric, gain / base, {
                "engine": key[0], "family": key[1], "candidate": best["id"], "controls": changed,
                "donor_metric": metric, "recipient_metric": recipient_metric, "donor_reduction_fraction": gain / base,
                "same_formulation": key[1] == target[1],
            }))
    return [row for _, _, row in sorted(result, key=lambda entry: (-entry[0], -entry[1]))]


def next_trial(arm, arms, spaces, *, transfer=True, tolerance=.01, patience=1, selection="accuracy", seed=42,
               expected_valence=None):
    validate_selection(selection)
    key = (arm["engine"], arm["family"])
    axes = spaces[key]
    old = [row for row in arm["trials"] if not row.get("baseline_only")]
    if not old:
        return None
    center_id = arm.get("optimization", {}).get("center")
    anchor = next((row for row in old if row["id"] == center_id), None)
    if not anchor:
        recovery = next((row for row in old if row["status"] == "generated"
                         and row.get("ghost_check", {}).get("status") == "clear"), None)
        anchor = best_measured(arm, tolerance, selection=selection) or recovery or old[0]
    binary = anchor["binary_variant"] if anchor else None
    fixed = arm.get("fixed_options")
    observed = {record_key(trial["options"]) for trial in old if trial["binary_variant"] == binary}
    active_profile = arm.get("active_profile") or arm.get("profile")
    diagnosed = [
        row for row in old
        if row.get("ghost_check", {}).get("status") in REJECTED_GHOSTS
        and (not active_profile or (row.get("profile") or active_profile) == active_profile)
    ]
    generated = [row for row in old if row["status"] == "generated"]
    material_search = any("material_training" in row for row in old)
    if diagnosed and (not generated or (material_search and not any(
            row.get("material_training", {}).get("passes") for row in generated))):
        failed = diagnosed[0]
        if transfer and not generated:
            for donor in mapped_proposals(arm, arms, spaces, anchor, tolerance, selection=selection,
                                          rescue_charge=expected_valence):
                for options, changes in valid_proposals(axes, [donor["controls"]], fixed,
                                                        engine=key[0], family=key[1]):
                    if record_key(options) not in observed:
                        return options, changes, {"kind": "transfer", "purpose": "ghost_repair", "donor": donor,
                                                  "parent": failed["id"], "binary_variant": binary}
        channels = failed["ghost_check"].get("channels", [])
        candidates = []
        if "lloc" in axes:
            local_channels = axes["lloc"].choices
            priorities = ("spdfg".index(channel) for channel in sorted(channels))
            candidates.extend({"lloc": value} for value in dict.fromkeys((*priorities, *local_channels))
                              if value in local_channels and value != axes["lloc"].baseline)
        radii = sorted((axis.baseline, name) for name, axis in axes.items()
                       if name.startswith("radius:") and axis.baseline > 0)
        for _, name in reversed(radii):
            axis = axes[name]
            candidates.extend({name: value} for value in axis.neighbours(axis.baseline, 1.0))
        for options, changes in valid_proposals(axes, candidates, fixed, engine=key[0], family=key[1]):
            if record_key(options) not in observed:
                return options, changes, {"kind": "ghost_repair", "parent": failed["id"], "binary_variant": binary}
    # Cooldown transfer rules that previously failed generation or regressed from a donor.
    rejected_transfers = set()
    for trial in old:
        dec = trial.get("decision") or {}
        if dec.get("kind") == "transfer":
            donor = dec.get("donor") or {}
            sig = (donor.get("engine"), donor.get("family"), tuple(sorted((donor.get("controls") or {}).items())))
            rr = dec.get("recipient_result") or {}
            if trial.get("status") != "generated" or rr.get("status") == "regressed":
                rejected_transfers.add(sig)

    center = anchor.get("search_values", {}) if anchor else {}
    status = arm.get("optimization", {})
    finished = status.get("state") in ("locally converged", "inconclusive")
    if transfer and len(old) >= 2 and (finished or len(old) % 2 == 0):
        for donor in mapped_proposals(arm, arms, spaces, anchor, tolerance, selection=selection):
            sig = (donor["engine"], donor["family"], tuple(sorted(donor["controls"].items())))
            if sig in rejected_transfers:
                continue
            for options, changes in valid_proposals(
                axes, [{**center, **donor["controls"]}], fixed,
                engine=key[0], family=key[1],
            ):
                if record_key(options) not in observed:
                    if finished:
                        status.update(state="searching", level=0)
                        status.pop("resolution_stop", None)
                    return options, changes, {"kind": "transfer", "donor": donor, "parent": anchor["id"],
                                              "binary_variant": binary}
    if finished:
        return None
    preferred_channels = donor_channel_priorities(arm, arms) if transfer else ()
    return refine_neighborhood(
        arm, axes, anchor, old, tolerance, patience,
        selection=selection, preferred_channels=preferred_channels, seed=seed,
    )
