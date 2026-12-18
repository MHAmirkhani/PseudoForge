"""Physical meanings and cross-engine knowledge transfer shared across all generators."""
from __future__ import annotations

import math

CHANNELS = ("s", "p", "d", "f")

RADIUS_SCALE_ARMS = {
    "nc": {"ld1", "oncvpsp", "opium", "ape", "adpack", "gth", "fhi98pp"},
    "us": {"ld1", "uspp"},
    "paw": {"ld1", "atompaw"},
}
CHANNEL_RADIUS_ARMS = {
    "nc": RADIUS_SCALE_ARMS["nc"] | {"fhi98pp"},
    "us": RADIUS_SCALE_ARMS["us"],
    "paw": RADIUS_SCALE_ARMS["paw"],
}
LOCAL_CHANNEL_ARMS = {"nc": {"ld1", "oncvpsp", "opium", "ape"}}
CORE_SWITCH_ARMS = {
    "nc": {"ld1", "oncvpsp", "opium", "ape", "fhi98pp", "adpack"},
    "us": {"ld1", "uspp"},
}
CORE_RADIUS_ARMS = {
    "nc": {"ld1", "opium", "ape", "fhi98pp"},
    "us": {"ld1", "uspp"},
}
LOCAL_RADIUS_ARMS = {
    "nc": {"ld1", "oncvpsp", "gth", "adpack"},
    "us": {"ld1", "uspp"},
}
SCHEME_CONTROLS = {
    "fhi98pp": "native:scheme",
    "ape": "native:scheme",
    "opium": "native:method",
    "adpack": "native:vps.type",
}
SHARED_SCHEMES = {"tm", "ham"}
QCUT_PREFIX = {"oncvpsp": "native:qcut.", "opium": "native:opt.qcut."}
# (key prefix, multiplicative factor converting 1 native unit -> Ry)
REF_ENERGY_SPECS = {
    "ld1": ("native:projector.shift.", 1.0),
    "oncvpsp": ("native:ref.energy.", 2.0),
    "fhi98pp": ("native:ref.energy.", 1.0 / 13.605693122994),
}

OPERATORS = {
    "rcut_scale": RADIUS_SCALE_ARMS,
    "radius": CHANNEL_RADIUS_ARMS,
    "lloc": LOCAL_CHANNEL_ARMS,
    "nlcc": CORE_SWITCH_ARMS,
    "rcore": CORE_RADIUS_ARMS,
    "rcloc": LOCAL_RADIUS_ARMS,
}


def role(key):
    return "radius" if key.startswith("radius:") else key


def supports(arm, key):
    engine, family = arm
    return engine in OPERATORS.get(role(key), {}).get(family, ())


def portable_control(arm, key, value):
    """Portable values with a meaning that needs no stock deck extraction."""
    if not supports(arm, key):
        return False
    if key == "rcut_scale":
        return type(value) in (int, float) and 0.75 <= value <= 1.25 and value != 1
    if key == "lloc":
        return type(value) is int and 0 <= value <= 3
    return key == "nlcc" and value in ("on", "off")


def routes(recipient, donor, recipient_axes, donor_axes):
    """Yield the (recipient_key, donor_key) pairs for physically interpretable experiments."""
    if recipient[0] == donor[0]:
        return
    for key in sorted(recipient_axes.keys() & donor_axes.keys()):
        if (supports(recipient, key) and supports(donor, key)
                and (recipient[1] == donor[1] or role(key) in ("radius", "rcut_scale", "rcore"))):
            yield key, key
    target, source = SCHEME_CONTROLS.get(recipient[0]), SCHEME_CONTROLS.get(donor[0])
    if recipient[1] == donor[1] == "nc" and target in recipient_axes and source in donor_axes:
        a, b = ({str(choice).lower() for choice in axis.choices}
                for axis in (recipient_axes[target], donor_axes[source]))
        if a & b & SHARED_SCHEMES:
            yield target, source
    # Softness wavevector equivalence (qcut <-> opt.qcut) between ONCVPSP and OPIUM NC.
    t_q, s_q = QCUT_PREFIX.get(recipient[0]), QCUT_PREFIX.get(donor[0])
    if recipient[1] == donor[1] == "nc" and t_q and s_q:
        for ch in CHANNELS:
            rk, dk = t_q + ch, s_q + ch
            if rk in recipient_axes and dk in donor_axes:
                yield rk, dk
    # Unoccupied scattering / projector reference-energy shift with explicit Ry/Ha/eV unit conversion.
    t_e, s_e = REF_ENERGY_SPECS.get(recipient[0]), REF_ENERGY_SPECS.get(donor[0])
    if recipient[1] == donor[1] == "nc" and t_e and s_e:
        for ch in CHANNELS:
            rk, dk = t_e[0] + ch, s_e[0] + ch
            if rk in recipient_axes and dk in donor_axes:
                yield rk, dk
    # Projector multiplicity parity between ONCVPSP (nproj.<ch>) and ADPACK (Blochl.projector.num).
    if recipient[1] == donor[1] == "nc":
        if recipient[0] == "adpack" and donor[0] == "oncvpsp" and "native:Blochl.projector.num" in recipient_axes:
            for ch in CHANNELS:
                dk = f"native:nproj.{ch}"
                if dk in donor_axes:
                    yield "native:Blochl.projector.num", dk
        elif recipient[0] == "oncvpsp" and donor[0] == "adpack" and "native:Blochl.projector.num" in donor_axes:
            for ch in CHANNELS:
                rk = f"native:nproj.{ch}"
                if rk in recipient_axes:
                    yield rk, "native:Blochl.projector.num"


def map_roles(recipient, donor, recipient_axes, donor_axes):
    return [key if key == source else f"{key} ← {source}"
            for key, source in routes(recipient, donor, recipient_axes, donor_axes)]


def _min_stock_radius(axes):
    radii = [float(ax.baseline) for k, ax in axes.items()
             if k.startswith("radius:") and isinstance(ax.baseline, (int, float)) and ax.baseline > 0]
    return min(radii) if radii else None


def _infer_donor_engine(donor_axis, donor_axes, donor_arm):
    if donor_arm:
        return donor_arm[0]
    if donor_axes:
        if any(k.startswith("native:qcut.") for k in donor_axes):
            return "oncvpsp"
        if any(k.startswith("native:projector.shift.") for k in donor_axes):
            return "ld1"
        if "native:Blochl.projector.num" in donor_axes:
            return "adpack"
        if any(k.startswith("native:ref.energy.") for k in donor_axes):
            return "fhi98pp"
    return None


def map_value(key, value, recipient_axis, donor_axis, arm, *,
              recipient_axes=None, donor_axes=None, donor_arm=None):
    if key == SCHEME_CONTROLS.get(arm[0]):
        name = str(value).lower()
        if name in SHARED_SCHEMES and name != str(recipient_axis.baseline).lower():
            return next((choice for choice in recipient_axis.choices if str(choice).lower() == name), None)
        return None
    if key in ("rcut_scale", "lloc", "nlcc"):
        if portable_control(arm, key, value) and (not recipient_axis.choices or value in recipient_axis.choices):
            return value if value != recipient_axis.baseline else None
        return None
    if key in ("native:Blochl.projector.num",) or key.startswith("native:nproj."):
        if (isinstance(value, (int, float)) and isinstance(donor_axis.baseline, (int, float))
                and isinstance(recipient_axis.baseline, (int, float))):
            delta = int(round(float(value) - float(donor_axis.baseline)))
            if delta == 0:
                return None
            mapped_int = int(round(float(recipient_axis.baseline) + delta))
            if recipient_axis.lower <= mapped_int <= recipient_axis.upper and mapped_int != int(round(recipient_axis.baseline)):
                return mapped_int
        return None
    t_e = REF_ENERGY_SPECS.get(arm[0])
    if t_e and key.startswith(t_e[0]):
        don_eng = _infer_donor_engine(donor_axis, donor_axes, donor_arm)
        s_e = REF_ENERGY_SPECS.get(don_eng)
        if s_e and isinstance(value, (int, float)) and isinstance(donor_axis.baseline, (int, float)) and isinstance(recipient_axis.baseline, (int, float)):
            delta_ry = (float(value) - float(donor_axis.baseline)) * s_e[1]
            if math.isclose(delta_ry, 0.0, abs_tol=1e-9):
                return None
            mapped_e = round(float(recipient_axis.baseline) + delta_ry / t_e[1], 7)
            if (recipient_axis.lower == recipient_axis.upper
                    or recipient_axis.lower <= mapped_e <= recipient_axis.upper):
                return mapped_e
        return None
    if key == "rcore" and recipient_axes is not None and donor_axes is not None:
        # Scale core-correction radius proportionally to minimum channel cutoff when available.
        d_min = _min_stock_radius(donor_axes)
        r_min = _min_stock_radius(recipient_axes)
        if d_min and r_min and isinstance(value, (int, float)) and value > 0:
            mapped = round(float(value) * (r_min / d_min), 6)
            if (recipient_axis.lower == recipient_axis.upper
                    or recipient_axis.lower <= mapped <= recipient_axis.upper):
                return mapped
    initial, recipient_stock = donor_axis.baseline, recipient_axis.baseline
    if not isinstance(initial, (int, float)) or not isinstance(recipient_stock, (int, float)):
        return None
    if initial <= 0 or recipient_stock <= 0:
        return None
    ratio = float(value) / float(initial)
    lower_r, upper_r = (0.7, 1.45) if "qcut" in key else (0.75, 1.25)
    if not lower_r <= ratio <= upper_r or math.isclose(ratio, 1.0):
        return None
    mapped = round(float(recipient_stock) * ratio, 7)
    if (recipient_axis.lower == recipient_axis.upper
            or recipient_axis.lower <= mapped <= recipient_axis.upper):
        return mapped
    return None
