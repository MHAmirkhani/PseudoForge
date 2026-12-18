"""Engine-specific control tiers, scaling modes, and coupled constraints across all nine generators."""
from __future__ import annotations

import math

CHANNELS = "spdf"

# Numerical solver, grid, and SCF controls belong to Tier-2 repair escalation rather than
# crowding primary physics sweeps. Physical construction and cutoff knobs stay Tier-1.
SHARED_REPAIR_KEYS = frozenset({"xmin", "dx", "rmax", "beta", "tr2"})

ENGINE_REPAIR_KEYS = {
    "ld1": frozenset(),
    "oncvpsp": frozenset({"native:grid.rlmax", "native:grid.drl"}),
    "uspp": frozenset({"native:thresh", "native:tol", "native:damp", "native:maxit"}),
    "fhi98pp": frozenset(),
    "opium": frozenset({"native:tol.energy", "native:tol.potential", "native:grid.ngrid"}),
    "gth": frozenset({
        "native:atom.rcov", "native:atom.rprb", "native:atom.rmax",
        "native:atom.aa", "native:atom.bb",
    }),
    "atompaw": frozenset(),
    "ape": frozenset({
        "native:PPCalculationTolerance", "native:EigenSolverTolerance", "native:ODEIntTolerance",
        "native:MeshNumberOfPoints", "native:MeshStartingPoint", "native:MeshOutmostPoint",
        "native:MaximumIter", "native:ConvRelDens", "native:Mixing",
        "native:MixingScheme", "native:MixingSteps", "native:MeshDerivMethod", "native:MeshFiniteDiffOrder",
    }),
    "adpack": frozenset({
        "native:grid.num", "native:grid.xmin", "native:grid.xmax", "native:scf.maxIter",
        "native:scf.Mixing.Type", "native:grid.num.output", "native:scf.Mixing.History",
        "native:scf.Mixing.StartPulay", "native:scf.Min.Mixing.Weight", "native:scf.Max.Mixing.Weight",
    }),
}

# Orders-of-magnitude hyperparameters (weights, strict tolerances) must step multiplicatively.
LOG_WEIGHT_KEYS = frozenset({
    "native:fit.eigenvalue_weight", "native:fit.charge_weight", "native:fit.penalty_weight",
})
LOG_TOLERANCE_KEYS = frozenset({
    "tr2", "native:thresh", "native:tol", "native:tol.energy", "native:tol.potential",
    "native:ConvRelDens", "native:PPCalculationTolerance", "native:EigenSolverTolerance",
    "native:ODEIntTolerance",
})

NLCC_DEPENDENT_KEYS = frozenset({
    "rcore", "rho0", "native:nlcc.new_core", "native:pcc.ratio", "native:pcc.ratio.origin",
    "native:fcfact", "native:rcfact", "native:pcc.method",
})

# Lower rank runs earlier during Tier-1 sensitivity scans.
PHYSICAL_KEY_ORDER = {
    "rcut_scale": 10,
    "lloc": 20,
    "rcloc": 22,
    "nlcc": 24,
    "native:icmod": 24.5,
    "native:scheme": 25,
    "native:method": 25,
    "native:vps.type": 25,
    "which_augfun": 26,
    "nc_form": 27,
    "native:paw.shape": 28,
    "native:lpopt": 29,
    "native:paw.rc": 30,
    "native:paw.local_channel": 32,
    "native:rinner": 33,
    "native:qtryc": 33.5,
    "native:Blochl.projector.num": 34,
    "native:local.type": 35,
    "native:fit.eigenvalue_weight": 36,
    "native:fit.charge_weight": 37,
    "native:fit.penalty_weight": 38,
    "native:fit.rloc_free": 39,
    "native:fit.radius_free": 40,
    "rcore": 42,
    "native:fcfact": 43,
    "native:rcfact": 43.5,
    "native:pcc.method": 43.8,
    "rho0": 44,
    "native:paw.rc_shape": 46,
    "native:paw.rc_vloc": 47,
    "native:paw.rc_core": 48,
    "native:dvloc0": 50,
    "native:pcc.ratio": 52,
    "native:pcc.ratio.origin": 54,
    "native:local.origin.ratio": 55,
    "native:local.part.vps": 56,
    "native:nlcc.new_core": 58,
    "native:augmentation.at_rcut": 59,
    "rmatch_augfun": 60,
    "native:paw.local_energy": 64,
    "native:paw.projector_energy": 65,
    "extra_projector": 80,
}


def control_tier(engine, key):
    """Return 'repair' for solver/grid/SCF knobs or 'physics' for physical controls."""
    if key in SHARED_REPAIR_KEYS or key in ENGINE_REPAIR_KEYS.get(engine, ()):
        return "repair"
    return "physics"


def is_log_scaled(key):
    """Return True if control spans orders of magnitude and needs multiplicative stepping."""
    return key in LOG_WEIGHT_KEYS or key in LOG_TOLERANCE_KEYS


def axis_priority(key, preferred_channels=()):
    """Deterministic ordering prioritizing physical radii/donor channels before fine basis knobs."""
    if key.startswith("radius:"):
        ch = key.split(":", 1)[1]
        if ch in preferred_channels:
            return (0, preferred_channels.index(ch), key)
        # Transition metals and III-V solids are typically most sensitive on d/p before s/f.
        ch_rank = {"d": 0, "p": 1, "s": 2, "f": 3}.get(ch, 4)
        return (1, ch_rank, key)
    if key in PHYSICAL_KEY_ORDER:
        return (2, PHYSICAL_KEY_ORDER[key], key)
    if key.startswith(("native:qcut.", "native:opt.qcut.")):
        ch = key.rsplit(".", 1)[-1]
        return (3, {"d": 0, "p": 1, "s": 2, "f": 3}.get(ch, 4), key)
    if key.startswith(("native:nproj.", "native:debl.")):
        return (4, 0, key)
    if key.startswith(("native:ncon.", "native:nbas.", "native:opt.nbasis.")):
        return (5, 0, key)
    if key.startswith("augmentation:"):
        return (6, 0, key)
    if key.startswith(("native:ref.energy.", "native:projector.shift.", "projector:")):
        return (7, 0, key)
    return (8, 0, key)


def ordered_axis_keys(axes, *, tier=None, engine=None, values=None, fixed=None,
                      preferred_channels=()):
    """Filter active, unlocked axes (optionally by tier and live conditional activity) and sort by priority."""
    values = values or {}
    fixed_native = _fixed_native_keys(fixed)
    keys = []
    for key in axes:
        if fixed and (key in fixed or (key.startswith("native:") and key[7:] in fixed_native)):
            continue
        if tier is not None:
            axis_tier = getattr(axes[key], "tier", None) or control_tier(engine or "", key)
            if axis_tier != tier:
                continue
        if engine and not is_axis_active(engine, key, values, axes, fixed=fixed):
            continue
        keys.append(key)
    return sorted(keys, key=lambda k: axis_priority(k, preferred_channels=preferred_channels))


def _eff(key, values, axes, fixed=None):
    if fixed and key in fixed:
        return fixed[key]
    if key in values:
        return values[key]
    if key in axes:
        return axes[key].baseline
    return None


def _eff_native(short, values, axes, fixed=None):
    full = "native:" + short
    if fixed:
        if full in fixed:
            return fixed[full]
        for entry in fixed.get("engine_options", []):
            if entry.split("=", 1)[0] == short:
                return entry.split("=", 1)[1]
    if full in values:
        return values[full]
    if full in axes:
        return axes[full].baseline
    return None


def _eff_radii(values, axes, fixed=None):
    scale = _eff("rcut_scale", values, axes, fixed)
    sf = float(scale) if isinstance(scale, (int, float)) and scale > 0 else 1.0
    radii = {}
    if fixed and "channel_radii" in fixed:
        for entry in fixed["channel_radii"]:
            parts = entry.split(":")
            radii[parts[0]] = float(parts[1])
    for key, axis in axes.items():
        if key.startswith("radius:"):
            ch = key.split(":", 1)[1]
            if ch in radii:
                continue
            if key in values:
                radii[ch] = float(values[key])
            elif axis.baseline is not None:
                radii[ch] = float(axis.baseline) * sf
    return radii


def is_axis_active(engine, key, values, axes, *, fixed=None):
    """Return False when a conditional axis has no effect or cannot run under current choices."""
    eff_nlcc = _eff("nlcc", values, axes, fixed)
    if key in NLCC_DEPENDENT_KEYS and eff_nlcc in ("off", None):
        # Allow rcore/rho0 only when stock nlcc is already on; changing nlcc itself flips first.
        if "nlcc" in axes and axes["nlcc"].baseline != "on" and values.get("nlcc") != "on":
            return False

    if engine == "oncvpsp":
        eff_lloc = _eff("lloc", values, axes, fixed)
        if key in ("native:dvloc0", "rcloc", "native:lpopt") and eff_lloc != 4:
            return False
        eff_icmod = _eff_native("icmod", values, axes, fixed)
        eff_ic_i = int(float(eff_icmod)) if eff_icmod is not None else (3 if eff_nlcc == "on" else 0)
        if key == "native:fcfact" and (eff_nlcc != "on" or eff_ic_i < 1):
            return False
        if key == "native:rcfact" and (eff_nlcc != "on" or eff_ic_i != 3):
            return False
        if key.startswith("native:debl."):
            ch = key.rsplit(".", 1)[-1]
            eff_nproj = _eff_native(f"nproj.{ch}", values, axes, fixed)
            if eff_nproj is not None and int(float(eff_nproj)) < 2:
                return False

    elif engine == "opium":
        eff_method = str(_eff_native("method", values, axes, fixed) or "opt").lower()
        if key.startswith("native:opt.") and eff_method not in ("opt", "rrkj"):
            return False

    elif engine == "ld1":
        eff_lloc = _eff("lloc", values, axes, fixed)
        if key == "rcloc" and eff_lloc != -1:
            return False
        eff_aug = str(_eff("which_augfun", values, axes, fixed) or "PSQ").upper()
        if key in ("rmatch_augfun", "native:augmentation.at_rcut") and eff_aug != "PSQ":
            return False
        if key == "extra_projector" and "extra_projector" in axes:
            choices = axes["extra_projector"].choices
            first = next((c for c in choices if c), None)
            if first and ":" in str(first) and eff_lloc is not None:
                sh = str(first).split(":", 1)[0]
                if len(sh) >= 2 and sh[1].lower() in CHANNELS and CHANNELS.index(sh[1].lower()) == eff_lloc:
                    return False

    elif engine == "adpack":
        eff_ltype = str(_eff_native("local.type", values, axes, fixed) or "simple").lower()
        if key == "native:local.part.vps" and eff_ltype != "simple":
            return False
        if key == "native:local.origin.ratio" and eff_ltype != "polynomial":
            return False
        eff_mix = str(_eff_native("scf.Mixing.Type", values, axes, fixed) or "Pulay")
        if key in ("native:scf.Mixing.History", "native:scf.Mixing.StartPulay") and eff_mix.lower() == "simple":
            return False

    elif engine == "ape":
        eff_mscheme = str(_eff_native("MixingScheme", values, axes, fixed) or "broyden").lower()
        if key == "native:MixingSteps" and eff_mscheme != "broyden":
            return False
        eff_deriv = str(_eff_native("MeshDerivMethod", values, axes, fixed) or "cubic_spline").lower()
        if key == "native:MeshFiniteDiffOrder" and eff_deriv != "finite_diff":
            return False

    return True


def _fixed_native_keys(fixed):
    if not fixed:
        return set()
    keys = {entry.split("=", 1)[0] for entry in fixed.get("engine_options", [])}
    keys.update(k[7:] for k in fixed if k.startswith("native:"))
    return keys


def validate_and_adapt(engine, family, settings, native, radii, axes, values, fixed=None):
    """Enforce engine-specific physical/format invariants BEFORE calling the generator binary.

    Mutates ``settings``, ``native``, and ``radii`` cleanly for auto-coupled parameters
    (for instance expanding AtomPAW free ``paw.rc`` or preserving ``ld1`` PAW augmentation),
    or raises ``ValueError`` when a requested combination contradicts a locked constraint.
    """
    fixed = fixed or {}
    fixed_native = _fixed_native_keys(fixed)
    eff_radii = _eff_radii(values, axes, fixed)
    min_r = min(eff_radii.values()) if eff_radii else None
    max_r = max(eff_radii.values()) if eff_radii else None
    scale = settings.get("rcut_scale")
    sf = float(scale) if isinstance(scale, (int, float)) and scale > 0 else 1.0

    # Shared NLCC coupling across all engines.
    nlcc_touch = (
        any(k in values for k in ("rcore", "rho0"))
        or any(k in native for k in ("nlcc.new_core", "pcc.ratio", "pcc.ratio.origin", "fcfact", "rcfact", "pcc.method"))
        or ("icmod" in native and int(float(native["icmod"])) > 0)
    )
    if nlcc_touch:
        if settings.get("nlcc") == "off" or fixed.get("nlcc") == "off":
            raise ValueError("core-correction parameters cannot be combined with nlcc=off")
        if "nlcc" in axes and axes["nlcc"].baseline in ("off", None) and "nlcc" not in settings:
            settings["nlcc"] = "on"

    if engine == "fhi98pp":
        # fhi98pp refuses CLI --rcut-scale; translate uniform scale into explicit channel_radii.
        if "rcut_scale" in settings:
            scale_val = float(settings.pop("rcut_scale"))
            if not eff_radii:
                raise ValueError("fhi98pp rcut_scale requires resolved stock channel radii")
            for key, axis in axes.items():
                if key.startswith("radius:") and axis.baseline:
                    ch = key.split(":", 1)[1]
                    if ch not in radii:
                        radii[ch] = [float(f"{float(axis.baseline) * scale_val:.8g}")]
                    else:
                        radii[ch][0] = float(f"{float(radii[ch][0]) * scale_val:.8g}")
            eff_radii = _eff_radii({**values, **{f"radius:{c}": v[0] for c, v in radii.items()}}, axes, fixed)
            min_r = min(eff_radii.values()) if eff_radii else None
            max_r = max(eff_radii.values()) if eff_radii else None
        if settings.get("nlcc") == "on" or _eff("nlcc", values, axes, fixed) == "on":
            eff_rcore = settings.get("rcore", _eff("rcore", values, axes, fixed))
            if eff_rcore is None or float(eff_rcore) <= 0:
                if "rcore" in fixed or "rcore" in settings:
                    raise ValueError("fhi98pp NLCC=on requires a positive --rcore")
                settings["rcore"] = 0.5

    if engine == "ld1":
        # Preserve existing US/PAW augmentation radius when only radius:l is varied (recipe.sh copies r onto aug if omitted).
        if family != "nc":
            for ch, fields in radii.items():
                aug_key = f"augmentation:{ch}"
                if len(fields) == 1 and aug_key in axes and axes[aug_key].baseline is not None:
                    fields.append(axes[aug_key].baseline)
        eff_lloc = _eff("lloc", values, axes, fixed)
        if "rcloc" in settings and eff_lloc != -1:
            if "lloc" in fixed or "lloc" not in axes or -1 not in (axes["lloc"].choices or ()):
                raise ValueError("ld1 rcloc requires lloc=-1")
            settings["lloc"] = -1
            eff_lloc = -1
        if "extra_projectors" in settings and eff_lloc is not None:
            for item in settings["extra_projectors"]:
                sh = str(item).split(":", 1)[0]
                if len(sh) >= 2 and sh[1].lower() in CHANNELS and CHANNELS.index(sh[1].lower()) == eff_lloc:
                    raise ValueError(f"ld1 extra projector {sh} cannot target local channel lloc={eff_lloc}")
        if "augmentation.at_rcut" in native:
            if family == "nc" or str(_eff("which_augfun", values, axes, fixed) or "PSQ").upper() != "PSQ":
                raise ValueError("ld1 augmentation.at_rcut requires PSQ augmentation in US/PAW")

    elif engine == "oncvpsp":
        eff_lloc = settings.get("lloc", _eff("lloc", values, axes, fixed))
        if "dvloc0" in native or "lpopt" in native:
            if eff_lloc != 4 and ("lloc" in fixed or "lloc" in settings):
                raise ValueError("oncvpsp dvloc0 and lpopt require independent local potential lloc=4")
            settings["lloc"] = 4
            eff_lloc = 4
        if "icmod" in native and int(float(native["icmod"])) == 0:
            if settings.get("nlcc") == "on" or fixed.get("nlcc") == "on" or "fcfact" in native or "rcfact" in native:
                raise ValueError("oncvpsp icmod=0 conflicts with NLCC=on, fcfact, or rcfact")
            settings.setdefault("nlcc", "off")
        if "rcfact" in native:
            eff_ic = int(float(native.get("icmod", _eff_native("icmod", values, axes, fixed) or 3)))
            if eff_ic != 3:
                if "icmod" in fixed_native or "icmod" in native:
                    raise ValueError("oncvpsp rcfact requires icmod=3")
                native["icmod"] = 3
        if "rcloc" in settings:
            if eff_lloc != 4:
                if "lloc" in fixed or "lloc" not in axes or 4 not in (axes["lloc"].choices or ()):
                    raise ValueError("oncvpsp rcloc requires lloc=4")
                settings["lloc"] = 4
                eff_lloc = 4
        # Enforce ONCVPSP's rule: local_rc <= min(channel_rc) and all radii < rlmax.
        if min_r is not None:
            if eff_lloc == 4:
                raw_rcloc = settings.get("rcloc", _eff("rcloc", values, axes, fixed))
                if raw_rcloc is not None:
                    eff_rcloc = float(raw_rcloc) * (1.0 if "rcloc" in settings or "rcloc" in fixed else sf)
                    if eff_rcloc > min_r + 1e-9:
                        if "rcloc" in fixed or ("rcut_scale" in settings and "rcloc" not in settings):
                            raise ValueError("oncvpsp local radius exceeds channel radius")
                        settings["rcloc"] = float(f"{min_r * 0.96:.6g}")
            elif isinstance(eff_lloc, int) and 0 <= eff_lloc <= 3:
                ch_name = CHANNELS[eff_lloc]
                if ch_name in eff_radii and eff_radii[ch_name] > min_r + 1e-9:
                    raise ValueError(f"oncvpsp local channel {ch_name} radius exceeds another channel radius")
        rlmax = _eff_native("grid.rlmax", values, axes, fixed)
        if rlmax is not None and max_r is not None and max_r >= float(rlmax):
            raise ValueError("oncvpsp channel radius reaches output grid rlmax")

    elif engine == "atompaw":
        lmax = max((CHANNELS.index(ch) for ch in eff_radii if ch in CHANNELS), default=2)
        if "paw.local_channel" in native:
            loc_ch = int(float(native["paw.local_channel"]))
            if loc_ch > min(4, lmax + 1):
                raise ValueError(f"AtomPAW paw.local_channel exceeds lmax+1={min(4, lmax + 1)}")
            base_loc = axes["native:paw.local_channel"].baseline if "native:paw.local_channel" in axes else None
            if loc_ch <= lmax and base_loc is not None and int(float(base_loc)) >= min(4, lmax + 1):
                raise ValueError(f"AtomPAW Vanderbilt local channel must stay >= lmax+1={min(4, lmax + 1)}")
        eff_rc = native.get("paw.rc", _eff_native("paw.rc", values, axes, fixed))
        if eff_rc is not None:
            eff_rc_val = float(eff_rc) * (1.0 if "paw.rc" in native or "paw.rc" in fixed_native else sf)
            if max_r is not None and max_r > eff_rc_val - 1e-6:
                if "paw.rc" in fixed_native or "native:paw.rc" not in axes:
                    raise ValueError("AtomPAW channel radius exceeds PAW sphere radius paw.rc")
                target_rc = min(float(axes["native:paw.rc"].upper), round(max_r * 1.03, 4))
                if target_rc < max_r - 1e-6:
                    raise ValueError("AtomPAW channel radius exceeds paw.rc upper bound")
                native["paw.rc"] = target_rc
                eff_rc_val = target_rc
            for rel_key in ("paw.rc_core", "paw.rc_shape", "paw.rc_vloc"):
                full_k = "native:" + rel_key
                val = native.get(rel_key, _eff_native(rel_key, values, axes, fixed))
                if val is not None:
                    vnum = float(val) * (1.0 if rel_key in native or rel_key in fixed_native else sf)
                    if vnum >= eff_rc_val - 1e-4:
                        if rel_key in fixed_native:
                            raise ValueError(f"AtomPAW {rel_key} must be strictly below paw.rc")
                        if rel_key in native or full_k in axes:
                            # AtomPAW requires rc_shape, rc_vloc, rc_core < paw.rc strictly; floor avoids rounding up.
                            clamped = int((eff_rc_val - 0.005) * 1000.0) / 1000.0
                            if clamped <= 0.05:
                                raise ValueError(f"AtomPAW {rel_key} cannot fit strictly below paw.rc={eff_rc_val}")
                            native[rel_key] = clamped

    elif engine == "opium":
        eff_method = str(native.get("method", _eff_native("method", values, axes, fixed) or "opt")).lower()
        opt_keys = [k for k in native if k.startswith("opt.")]
        if opt_keys and eff_method not in ("opt", "rrkj"):
            raise ValueError("OPIUM optimization axes require the optimized construction")
        for k in opt_keys:
            if k.startswith("opt.qcut."):
                ch = k.rsplit(".", 1)[-1]
                r_ch = eff_radii.get(ch, 1.5)
                base_q = axes.get("native:" + k)
                min_q = max(1.5, 1.8 / max(0.3, r_ch))
                if base_q and base_q.baseline is not None:
                    min_q = min(min_q, float(base_q.baseline) * 0.75)
                if float(native[k]) < min_q:
                    raise ValueError(f"OPIUM {k} too small for channel radius {r_ch}")
            elif k.startswith("opt.nbasis.") and int(float(native[k])) < 4:
                raise ValueError(f"OPIUM {k} requires >= 4 Bessel basis functions")

    elif engine == "uspp":
        rinner = native.get("rinner", _eff_native("rinner", values, axes, fixed))
        if rinner is not None and min_r is not None:
            rinner_v = float(rinner) * (1.0 if "rinner" in native or "rinner" in fixed_native else sf)
            if rinner_v <= 0 or rinner_v > min_r * 0.99:
                if "rinner" in fixed_native or "native:rinner" not in axes or "rinner" in native:
                    raise ValueError("USPP rinner must be positive and below channel cutoff radii")
                native["rinner"] = float(f"{min_r * 0.95:.5g}")
        if settings.get("nlcc") == "on" or _eff("nlcc", values, axes, fixed) == "on":
            eff_rcore = settings.get("rcore", _eff("rcore", values, axes, fixed))
            if eff_rcore is not None and float(eff_rcore) < 1e-4:
                raise ValueError("USPP NLCC requires rcore >= 1e-4")

    elif engine == "gth":
        # Changing explicit radii requires fixing FITPAR switches unless the user locked radius_free=1.
        if (radii or "rcut_scale" in settings) and "fit.radius_free" not in fixed_native:
            if _eff_native("fit.radius_free", values, axes, fixed) == "1":
                native.setdefault("fit.radius_free", "0")
        if ("rcloc" in settings or "rcut_scale" in settings) and "fit.rloc_free" not in fixed_native:
            if _eff_native("fit.rloc_free", values, axes, fixed) == "1":
                native.setdefault("fit.rloc_free", "0")

    elif engine == "adpack":
        eff_ltype = str(native.get("local.type", _eff_native("local.type", values, axes, fixed) or "simple")).lower()
        if "local.part.vps" in native and eff_ltype != "simple":
            raise ValueError("ADPACK local.part.vps requires local.type=simple")
        if "local.origin.ratio" in native and eff_ltype != "polynomial":
            raise ValueError("ADPACK local.origin.ratio requires local.type=polynomial")
        eff_maxit = native.get("scf.maxIter", _eff_native("scf.maxIter", values, axes, fixed))
        eff_hist = native.get("scf.Mixing.History", _eff_native("scf.Mixing.History", values, axes, fixed))
        if eff_maxit is not None and eff_hist is not None and int(float(eff_hist)) > int(float(eff_maxit)):
            raise ValueError("ADPACK scf.Mixing.History cannot exceed scf.maxIter")
        eff_wmin = native.get("scf.Min.Mixing.Weight", _eff_native("scf.Min.Mixing.Weight", values, axes, fixed))
        eff_wmax = native.get("scf.Max.Mixing.Weight", _eff_native("scf.Max.Mixing.Weight", values, axes, fixed))
        eff_beta = settings.get("beta", _eff("beta", values, axes, fixed))
        if eff_wmin is not None and eff_wmax is not None and float(eff_wmin) > float(eff_wmax):
            raise ValueError("ADPACK scf.Min.Mixing.Weight cannot exceed scf.Max.Mixing.Weight")
        if eff_beta is not None:
            if eff_wmin is not None and float(eff_wmin) > float(eff_beta):
                raise ValueError("ADPACK scf.Min.Mixing.Weight cannot exceed beta")
            if eff_wmax is not None and float(eff_wmax) < float(eff_beta):
                raise ValueError("ADPACK scf.Max.Mixing.Weight cannot be less than beta")

    elif engine == "ape":
        eff_mscheme = str(native.get("MixingScheme", _eff_native("MixingScheme", values, axes, fixed) or "broyden")).lower()
        if "MixingSteps" in native and eff_mscheme != "broyden":
            raise ValueError("APE MixingSteps requires MixingScheme=broyden")
        eff_deriv = str(native.get("MeshDerivMethod", _eff_native("MeshDerivMethod", values, axes, fixed) or "cubic_spline")).lower()
        if "MeshFiniteDiffOrder" in native and eff_deriv != "finite_diff":
            raise ValueError("APE MeshFiniteDiffOrder requires MeshDerivMethod=finite_diff")
        rlmax = _eff_native("MeshOutmostPoint", values, axes, fixed)
        if rlmax is not None and max_r is not None and max_r >= float(rlmax):
            raise ValueError("APE radius reaches MeshOutmostPoint")
