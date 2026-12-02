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
    "nc": {"ld1", "oncvpsp", "ape", "fhi98pp", "adpack"},
    "us": {"ld1", "uspp"},
}
CORE_RADIUS_ARMS = {
    "nc": {"ld1", "ape", "fhi98pp"},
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


def map_roles(recipient, donor, recipient_axes, donor_axes):
    return [key if key == source else f"{key} ← {source}"
            for key, source in routes(recipient, donor, recipient_axes, donor_axes)]


def _min_stock_radius(axes):
    radii = [float(ax.baseline) for k, ax in axes.items()
             if k.startswith("radius:") and isinstance(ax.baseline, (int, float)) and ax.baseline > 0]
    return min(radii) if radii else None


def map_value(key, value, recipient_axis, donor_axis, arm, *,
              recipient_axes=None, donor_axes=None):
    if key == SCHEME_CONTROLS.get(arm[0]):
        name = str(value).lower()
        if name in SHARED_SCHEMES and name != str(recipient_axis.baseline).lower():
            return next((choice for choice in recipient_axis.choices if str(choice).lower() == name), None)
        return None
    if key in ("rcut_scale", "lloc", "nlcc"):
        if portable_control(arm, key, value) and (not recipient_axis.choices or value in recipient_axis.choices):
            return value if value != recipient_axis.baseline else None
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
