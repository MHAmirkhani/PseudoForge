"""Matched native atomic diagnostics shared by the runner and benchmark examples."""
from bisect import bisect_right
import math
import re
import statistics

NUMBER = r"[-+]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eEdD][-+]?\d+)?"
REJECTED_GHOSTS = {"detected", "positive_energy_detected"}


def ghost_diagnostic(engine, project, element, message=""):
    """Keep positive, negative, and missing evidence distinct."""
    if engine in ("ape", "oncvpsp"):
        log = project / "logs" / f"{element}.log"
        text = log.read_text(errors="replace") if log.is_file() else ""
        if engine == "ape":
            lines = text.partition("Ghost state analysis:")[2]
            states = re.split(r"(?m)^\s*State:\s*(\S+)[^\n]*\n", lines)
            outcomes = dict(zip(states[1::2], states[2::2]))
            trapped = [state for state, result in outcomes.items() if "Ghost state found" in result]
            if trapped or (outcomes and all("No ghost states" in result for result in outcomes.values())):
                return {"status": "detected" if trapped else "clear", "states": trapped,
                        "channels": sorted({match[1] for state in trapped if (match := re.match(r"\d+([spdfg])", state))}),
                        "source": "APE native bound-state analysis", "checked_states": list(outcomes)}
        if engine == "oncvpsp":
            if re.search(r"GHOST\(-\)|bound ghost.*(?:found|detected)", text, re.I):
                return {"status": "detected", "states": [], "source": "ONCVPSP native bound-state analysis"}
            if "WARNING - GHOST(+)" in text:
                marker = r"(?m)^[ \t]*(\d+)[ \t]+(?:" + NUMBER + r"[ \t]+){2}(" + NUMBER + r")[ \t]+WARNING - GHOST\(\+\)"
                rows = re.findall(marker, text)
                cutoffs = [float(cutoff.lower().replace("d", "e")) for _, cutoff in rows]
                return {"status": "positive_energy_detected", "states": [],
                        "channels": sorted({"spdfg"[int(channel)] for channel, _ in rows if int(channel) < 5}),
                        "basis_cutoff_Ry": min((cutoff for cutoff in cutoffs if math.isfinite(cutoff)), default=None),
                        "source": "ONCVPSP native positive-energy analysis"}
    if re.search(r"reported a (?:bound )?ghost state|rejected: ghost state detected|"
                 r"finds a ghost state", message, re.I):
        return {"status": "detected", "states": [], "source": "generator or atomic validator"}
    return {"status": "unresolved", "states": [], "source": "no matching diagnostic recorded"}


def fhi_scattering(project, element):
    directory = project / "tests" / f"{element}.fhi"
    if not (directory / "pslp.out").is_file():
        return {}
    diagnostic = (directory / "pslp.out").read_text(errors="replace")
    radius = re.search(r"logarithmic derivatives: at radius =\s*(" + NUMBER + ")", diagnostic)
    if not radius:
        return {}
    verdict = (project / "tests/transferability.tsv").read_text()
    if "reported no ghost states" not in verdict:
        return {}
    result = {}
    for file in sorted(directory.glob("fort.7[0-4]")):
        channel = file.name[-1]
        reference = [tuple(map(float, row.split())) for row in
                     (directory / f"fort.6{channel}").read_text().splitlines() if row.strip()]
        energies = [energy for energy, _ in reference]
        differences = []
        for row in file.read_text().splitlines():
            if not row.strip():
                continue
            energy, derivative = map(float, row.split())
            index = bisect_right(energies, energy)
            if not -0.5 <= energy <= 0.5 or not 0 < index < len(reference):
                continue
            x0, y0 = reference[index - 1]
            x1, y1 = reference[index]
            phase0 = math.atan(y0)
            phase = phase0 + math.remainder(math.atan(y1) - phase0, math.pi) * (energy - x0) / (x1 - x0)
            differences.append(math.remainder(math.atan(derivative) - phase, math.pi))
        if differences:
            result[channel] = {"samples": len(differences),
                               "rms_radians": math.sqrt(statistics.mean(value * value for value in differences))}
    return {"phase_comparison": {"energy_window_Ha": [-0.5, 0.5],
                                 "radius_bohr": float(radius[1]), "channels": result}}

def matched_atomic_score(engine, baseline, row):
    """Return a native error only when the sampling scope matches the stock."""
    if engine == "adpack":
        key = "max_integrated_logderivative_error"
        if (baseline.get(key) is not None and row.get(key) is not None
                and row["channel_count"] == baseline["channel_count"]
                and not row["logderivative_nonconvergence_count"]):
            return key, row[key]
    if engine == "fhi98pp" and baseline.get("phase_comparison", {}).get("channels"):
        reference = baseline["phase_comparison"]
        samples = {name: row["samples"] for name, row in reference["channels"].items()}
        phase = row.get("phase_comparison", {})
        channels = phase.get("channels", {})
        if (phase.get("radius_bohr"), phase.get("energy_window_Ha"),
                {name: chan["samples"] for name, chan in channels.items()}) == (
                    reference["radius_bohr"], reference["energy_window_Ha"], samples):
            return "worst_channel_rms_phase_error_radians", max(chan["rms_radians"] for chan in channels.values())
    return None


def atomic_comparison(engine, trials, stock_id="default"):
    """Compare native atomic diagnostics at the same sampled scope."""
    matched = [(score[1], row["id"], score[0]) for row in trials
               if (score := matched_atomic_score(engine, trials[0], row))]
    if not matched or not any(name == stock_id for _, name, _ in matched):
        return None
    base = next(value for value, name, _ in matched if name == stock_id)
    best, name, metric = min(matched, key=lambda pair: (pair[0], pair[1] != stock_id, pair[1]))
    return {"scope": "same-atom native diagnostic", "metric": metric, "baseline": base,
            "selected": name, "value": best, "screening_reduction_percent": 100 * (base - best) / base if base > 0 else None}

def native_diagnostics(engine, project, element):
    if engine == "fhi98pp":
        return fhi_scattering(project, element)
    if engine == "adpack":
        file = project / "logs" / f"{element}.log"
        if not file.is_file():
            return {}
        log = file.read_text(errors="replace")
        values = re.findall(r"I0, dif of log deris for all electrons\s*=\s*(" + NUMBER + ")", log)
        return {"max_integrated_logderivative_error": max(float(value.replace("D", "E").replace("d", "e"))
                                                           for value in values) if values else None,
                "channel_count": len(values),
                "logderivative_nonconvergence_count": log.count("in LogDeriF.c"),
                "scope": "same-atom integrated native diagnostic over the input energy grid"}
    return {}
