"""Extract and explore typed generator controls from a frozen stock recipe."""
from dataclasses import dataclass
from itertools import combinations
import math
import re

from pf_native_diagnostics import atomic_comparison, matched_atomic_score
from pf_control_transfer import map_value, routes
from pf_search_policy import (
    candidate_cost, rank_candidates, rank_tuple, resolution_stop_reason, validate_selection,
)


CHANNELS = "spdf"
NUMBER = r"[-+]?(?:\d+\.?\d*|\.\d+)(?:[eEdD][-+]?\d+)?"


def numeric(value):
    return float(str(value).replace("D", "E").replace("d", "e"))


@dataclass(frozen=True)
class Axis:
    baseline: object
    lower: float = 0
    upper: float = 0
    step: float = 0
    integer: bool = False
    choices: tuple = ()

    def neighbours(self, center, scale):
        if self.choices:
            return tuple(choice for choice in self.choices if choice != center)
        values = set()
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
            a, _, r, v = rows[local][:4]
            base.update(lloc=int(a), rcloc=numeric(r), **{"native:dvloc0": numeric(v)})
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
        charge = re.search(r"(?im)^\s*NuclearCharge\s*=\s*(" + NUMBER + ")", text)
        if charge and numeric(charge[1]) > 0:
            z = math.sqrt(numeric(charge[1]))
            base.update({"native:MeshNumberOfPoints": int(z * 200),
                         "native:MeshStartingPoint": z * 1e-5, "native:MeshOutmostPoint": z * 30})
            for key in tuple(base):
                field = re.search(r"(?im)^\s*" + key.split(":", 1)[1] + r"\s*=\s*(" + NUMBER + ")", text)
                if field:
                    base[key] = numeric(field[1])
        for line in section(text, "%PPComponents", r"%"):
            fields = [value.strip() for value in line.split("|")]
            if len(fields) >= 4 and fields[1] in "0123" and fields[1]:
                base.setdefault(f"radius:{CHANNELS[int(fields[1])]}", numeric(fields[2]))
                if len(fields) == 4:
                    base["native:scheme"] = fields[3]
    elif engine == "fhi98pp":
        text = read(f"{element}.ini")
        rows = [line.split() for line in text.splitlines() if line.strip() and not line.lstrip().startswith(("#", "!"))]
        if rows:
            core, valence = map(int, rows[0][1:3])
            channels = rows[core + valence + 1:]
            occupied = {int(row[1]) for row in rows[core + 1:core + valence + 1] if numeric(row[2]) > 0}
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
                  "keyps,ifpcor,rinner": (None, None, "native:rinner", "rcore"),
                  "nbeta,rcloc": (None, "rcloc")}
        for label, keys in labels.items():
            line = next((line.split(label)[0] for line in text.splitlines() if label in line), "")
            for key, value in zip(keys, line.split()):
                if key:
                    base[key] = numeric(value)
        for line in text.splitlines():
            if re.search(r"\brc\s*\(", line):
                for channel, value in zip(CHANNELS, line.split("rc", 1)[0].split()):
                    base[f"radius:{channel}"] = numeric(value)
    elif engine == "adpack":
        text = read(f"{element}.adpack.inp")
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
            "native:dvloc0": 0.0, "native:paw.projector_energy": .5, "native:pcc.ratio": 1.0,
            "native:pcc.ratio.origin": 6.0, "native:Blochl.projector.num": 2,
            "native:maxit": 250, "native:tol.energy": 1e-8, "native:tol.potential": 1e-6,
            "native:MaximumIter": 300, "native:ConvRelDens": 1e-8, "native:Mixing": .3,
            "native:grid.num.output": 2000, "native:scf.Mixing.History": 5, "native:scf.Mixing.StartPulay": 6,
            "native:local.origin.ratio": 3.0, "native:local.part.vps": 0}
ENUM = {"nlcc": ("on", "off"), "nc_form": ("separable", "semilocal"),
        "which_augfun": ("AE", "PSQ", "BESSEL", "GAUSS", "BG"), "lloc": (0, 1, 2, 3, 4)}
LOCKED = {"zed", "zval", "config", "core_hole", "author", "variant", "lsd", "gipaw",
          "native:paw.semicore_s", "native:paw.semicore_p", "native:ghost.check"}


def catalogue(engine, family, element, project, fixed=None):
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
        if key == "rcut_scale":
            return Axis(value, .75, 1.25, .05)
        lower = -20 if key in ("xmin", "rho0") or key.startswith("projector:") else 1e-10
        if key == "tr2":
            lower = 1e-16
        upper = 1 if key in ("beta", "dx") else 1e3
        if key == "xmin":
            upper = -.01
        step = abs(value) * .12 if value and key in ("tr2", "dx") else max(abs(value) * .10, .03)
        return Axis(value, lower, upper, step)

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
                add("extra_projector", Axis(None, choices=(None, orbital + ":0.25", orbital + ":0.75", orbital + ":1.5")))
            else:
                held[key] = "no unoccupied stock channel found"
        elif key in ("which_augfun", "rmatch_augfun") and family == "nc" or key == "nc_form" and family != "nc":
            held[key] = "inapplicable to this formulation"
        elif key in ENUM:
            if key == "lloc":
                match = re.search(r"(?im)^\s*lloc\s*=\s*(-?\d+)", text)
                choices = ENUM[key]
                if name in ("ape", "opium", "oncvpsp"):
                    choices = tuple(CHANNELS.index(k[-1]) for k in stock if k.startswith("radius:"))
                    if name == "oncvpsp":
                        choices += (4,)
                if choices:
                    add(key, Axis(stock.get(key, int(match[1]) if match else None), choices=choices))
            else:
                choices = ENUM[key]
                add(key, Axis(stock.get(key), choices=choices))
        elif key in DEFAULTS:
            match = re.search(r"(?im)^\s*" + re.escape(key) + r"\s*[= \t]\s*(" + NUMBER + ")", text)
            add(key, common_number(key, numeric(match[1]) if match else stock.get(key, DEFAULTS[key])))
        else:
            held[key] = "requires editing the native deck or a declared construction family"
    for option in engine.get("native_options", []):
        key = "native:" + option["key"]
        if key in LOCKED:
            held[key] = "fixed partition or required validity check"
            continue
        if key == "native:augmentation.at_rcut" and family == "nc":
            held[key] = "requires PSQ augmentation in US or PAW"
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
        if name == "atompaw" and key == "native:paw.projector_energy" and stock.get("no_unbound_projectors"):
            held[key] = "no unbound projector is defined in this stock recipe"
            continue
        field = re.search(r"(?im)^\s*" + re.escape(option["key"]) + r"\s*(?:=\s*|[ \t]+)([^\s!#]+)", text)
        value = stock.get(key, field[1] if field else DEFAULTS.get(key))
        if option["type"] == "enum":
            choices = tuple(dict.fromkeys(option["minimum"].split(",")))
            if name == "opium" and key == "native:method":
                choices = tuple(choice for choice in choices if choice != "rrkj")
                value = "opt" if value == "rrkj" else value
            add(key, Axis(value, choices=choices))
        elif value is not None:
            value = numeric(value)
            lower, upper = numeric(option["minimum"]), numeric(option["maximum"])
            integer = option["type"] == "integer"
            if option["type"] == "positive":
                lower = max(1e-17, lower)
            step = max(1, abs(value) * .1) if integer else (abs(value) * .15 if value else .025)
            add(key, Axis(value, lower, upper, step, integer=integer))
        else:
            held[key] = "numeric default is unavailable for this native recipe"
    return axes, held


def encode(values, axes, fixed=None):
    settings = dict(fixed or {})
    native = dict(entry.split("=", 1) for entry in settings.pop("engine_options", []))
    fixed_native = set(native)
    radii = {entry.split(":")[0]: entry.split(":")[1:] for entry in settings.pop("channel_radii", [])}
    if any(key in values for key in ("xmin", "dx", "rmax")):
        settings["grid"] = ":".join(str(values.get(key, axes[key].baseline)) for key in ("xmin", "dx", "rmax"))
    for key, value in values.items():
        if key.startswith("native:"):
            native[key.split(":", 1)[1]] = value
        elif key.startswith("radius:") or key.startswith("augmentation:"):
            kind, channel = key.split(":")
            fields = radii.setdefault(channel, [axes[f"radius:{channel}"].baseline])
            if kind == "radius":
                fields[0] = value
            else:
                fields[1:] = [value]
        elif key == "extra_projector":
            if value is not None:
                settings["extra_projectors"] = [*settings.get("extra_projectors", []), value]
        elif key not in ("xmin", "dx", "rmax"):
            settings[key] = value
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
        settings.pop("rcore", None)
        settings.pop("rho0", None)
    elif settings.get("nlcc") == "on" and "rcore" not in settings and "rcore" in axes:
        # Engines like fhi98pp/uspp reject NLCC=on if stock had no core radius unless positive --rcore is emitted.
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
    """Yield complete settings around the current evaluated incumbent."""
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
    # Couple non-neighbour axes with both opposite-sign and same-sign corners.
    for (a, av), (b, bv) in combinations(changes, 2):
        yield from corners(a, av, b, bv)


def valid_proposals(axes, candidates, fixed=None):
    for candidate in candidates:
        try:
            yield encode(candidate, axes, fixed), candidate
        except ValueError:
            continue


def transferable(axes, donor_axes, values, engine, donor_engine, family, donor_family=None):
    """Express a donor's measured changes relative to the recipient's stock."""
    arm, donor = (engine, family), (donor_engine, donor_family or family)
    result = {}
    for key, source in routes(arm, donor, axes, donor_axes):
        if source in values:
            value = map_value(key, values[source], axes[key], donor_axes[source], arm)
            if value is not None:
                result[key] = value
    return result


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


def mapped_proposals(arm, arms, spaces, anchor, tolerance, *, selection="accuracy"):
    if not anchor:
        return []
    recipient = arm["trials"][0]
    received = plateau_score(arm["engine"], recipient, anchor)
    charge = trial_valence(anchor)
    if received is None or charge is None or trial_valence(recipient) != charge:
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
        if not baseline or not score or baseline[0] != score[0]:
            continue
        metric, base, _ = baseline
        gain = base - score[1]
        resolution = comparison_allowance(metric, stock, best, base, tolerance)
        if not math.isfinite(gain) or gain <= resolution or gain <= 0:
            continue
        changed = transferable(spaces[target], spaces[key], best.get("search_values", {}),
                               target[0], key[0], target[1], key[1])
        if changed:
            result.append((metric == received[0], gain / base, {
                "engine": key[0], "family": key[1], "candidate": best["id"], "controls": changed,
                "donor_metric": metric, "recipient_metric": received[0], "donor_reduction_fraction": gain / base,
                "same_formulation": key[1] == target[1],
            }))
    return [row for _, _, row in sorted(result, key=lambda entry: (-entry[0], -entry[1]))]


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


def refine_neighborhood(arm, axes, anchor, trials, tolerance, patience, *, selection="accuracy"):
    """Evaluate both directions around a frozen center before moving or refining."""
    validate_selection(selection)
    steps = (1.0, .5, .25, .125)
    status = arm.setdefault("optimization", {"state": "searching", "sweeps": [], "level": 0})
    fixed = arm.get("fixed_options")
    baseline = trials[0]
    engine = arm["engine"]
    if not axes:
        state = "catalogue unavailable" if arm.get("search_space_error") else "no tunable controls"
        status["state"] = state
        status["resolution_stop"] = resolution_stop_reason(
            state=state, anchor_id=baseline.get("id"), final_step=None, sweeps=status["sweeps"],
            axes=axes, center_score=None, tolerance=tolerance, patience=patience,
            evidence_count=0, comparable_neighbors=0, total_neighbors=0,
        )
        return None
    by_id = {row["id"]: row for row in trials}
    if status.get("center") in by_id:
        anchor = by_id[status["center"]]
    anchor = anchor or baseline
    center_score = resolved_score(engine, baseline, anchor)
    last_neighbors = 0
    last_comparable = 0

    def evaluate_step(step, coupling):
        nonlocal anchor, center_score, last_neighbors, last_comparable
        status.update(center=anchor["id"], step=step)
        binary = anchor["binary_variant"]
        values = {name: value for name, value in anchor.get("search_values", {}).items()
                  if name in axes and value != axes[name].baseline}
        history = {record_key(row["options"]): row for row in trials if row["binary_variant"] == binary}
        neighbors = {}
        options = proposals(axes, values, step, single_first=True, coupling=coupling)
        normalized = ({name: value for name, value in changes.items() if value != axes[name].baseline}
                      for changes in options)
        for encoded, changes in valid_proposals(axes, normalized, fixed):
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
        better = []
        for score, row in measured:
            if center_score is None or (score[2] and not center_score[2]):
                better.append((score, row))
                continue
            if score[2] == center_score[2]:
                allowance = comparison_allowance(score[0], anchor, row, center_score[1], tolerance)
                if center_score[1] - score[1] > allowance:
                    better.append((score, row))
                elif (selection in ("cost", "pareto") and score[2]
                      and abs(center_score[1] - score[1]) <= allowance
                      and candidate_cost(row) < candidate_cost(anchor)):
                    better.append((score, row))
        status["sweeps"].append({"center": anchor["id"], "step": step, "neighbors": len(neighbors),
                                 "comparable": len(measured),
                                 "metric": center_score[0] if center_score else None})
        last_neighbors, last_comparable = len(neighbors), len(measured)
        if better:
            best_better = min(
                better,
                key=lambda item: (not item[0][2], *rank_tuple(item[0][1], candidate_cost(item[1]), selection, item[1]["id"])),
            )
            anchor = best_better[1]
            status.update(center=anchor["id"], level=0)
            return "recentered"
        return None

    while True:
        while status["level"] < len(steps):
            level = status["level"]
            step = steps[level]
            coupling = "all" if level == 0 else ("adjacent" if level == 1 and len(axes) > 1 else "none")
            res = evaluate_step(step, coupling)
            if isinstance(res, tuple):
                return res
            if res == "recentered":
                continue
            status["level"] += 1

        # Coarse escape jump if refinement stalled around stock without improvement.
        if anchor is baseline and not status.get("coarse_attempted"):
            res = evaluate_step(2.0, "adjacent" if len(axes) > 1 else "none")
            if isinstance(res, tuple):
                return res
            status["coarse_attempted"] = True
            if res == "recentered":
                continue
        break

    evidence = {row["id"] for row in trials if row.get("decision", {}).get("kind") in ("adaptive", "transfer")
                and (score := resolved_score(engine, baseline, row)) and center_score and score[0] == center_score[0]}
    # Discrete coordinates can have no new representable move at the final scale.
    last = next((sweep for sweep in reversed(status["sweeps"]) if sweep["neighbors"]), status["sweeps"][-1])
    state = ("locally converged" if center_score and center_score[2] and len(evidence) >= patience
             and last["neighbors"] == last["comparable"] else "inconclusive")
    status["state"] = state
    status["resolution_stop"] = resolution_stop_reason(
        state=state,
        anchor_id=anchor["id"],
        final_step=last.get("step", steps[-1]),
        sweeps=status["sweeps"],
        axes=axes,
        center_score=center_score,
        tolerance=tolerance,
        patience=patience,
        evidence_count=len(evidence),
        comparable_neighbors=last["comparable"],
        total_neighbors=last["neighbors"],
        remaining_moves=0,
        uncertainty=_row_uncertainty(anchor),
    )
    return None


def best_measured(arm, tolerance, selection="accuracy"):
    validate_selection(selection)
    baseline = arm["trials"][0]
    engine = arm["engine"]
    stock_score = resolved_score(engine, baseline, baseline)
    contenders = []
    for row in arm["trials"]:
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


def next_trial(arm, arms, spaces, *, transfer=True, tolerance=.01, patience=1, selection="accuracy"):
    validate_selection(selection)
    key = (arm["engine"], arm["family"])
    axes = spaces[key]
    old = arm["trials"]
    center_id = arm.get("optimization", {}).get("center")
    anchor = next((row for row in old if row["id"] == center_id), None)
    if not anchor:
        anchor = best_measured(arm, tolerance, selection=selection) or old[0]
    binary = anchor["binary_variant"] if anchor else None
    fixed = arm.get("fixed_options")
    observed = {record_key(trial["options"]) for trial in old if trial["binary_variant"] == binary}
    center = anchor.get("search_values", {}) if anchor else {}
    status = arm.get("optimization", {})
    finished = status.get("state") in ("locally converged", "inconclusive")
    if transfer and len(old) >= 2 and (finished or len(old) % 2 == 0):
        for donor in mapped_proposals(arm, arms, spaces, anchor, tolerance, selection=selection):
            for options, changes in valid_proposals(axes, [{**center, **donor["controls"]}], fixed):
                if record_key(options) not in observed:
                    if finished:
                        status.update(state="searching", level=0)
                        status.pop("resolution_stop", None)
                    return options, changes, {"kind": "transfer", "donor": donor, "parent": anchor["id"],
                                              "binary_variant": binary}
    if finished:
        return None
    return refine_neighborhood(arm, axes, anchor, old, tolerance, patience, selection=selection)
