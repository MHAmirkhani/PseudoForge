#!/usr/bin/env python3
"""Common DFT consumer adapter for native non-UPF pseudopotentials and QE UPFs."""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
from pathlib import Path
import re
import resource
from shutil import which
import subprocess
import sys
import time
from typing import Callable

ROOT = Path(__file__).resolve().parents[1]
ELEMENT_TABLE = ROOT / "data" / "elements" / "table.tsv"

HA_TO_RY = 2.0
HA_TO_EV = 27.211386245988
RY_TO_EV = HA_TO_EV / 2.0
RY_TO_MEV = RY_TO_EV * 1000.0
BOHR_TO_ANG = 0.529177210903
ANG_TO_BOHR = 1.0 / BOHR_TO_ANG
HA_BOHR3_TO_KBAR = 29421.015697

FAILURE_STAGES = (
    "generator_failed",
    "conversion_failed",
    "consumer_failed",
    "unconverged_numerical_drift",
    "reference_failed",
    "scope_incompatible",
)

FHI_IEXC_TO_XC = {
    3: "pz",
    4: "pw91",
    5: "bp",
    6: "pbe",
    8: "pw",
    9: "blyp",
    14: "rpbe",
    15: "revpbe",
}

ABINIT_IXC = {
    "vwn": 1,
    "pz": 2,
    "pw": 7,
    "pbe": 11,
    "pw91": 12,
    "revpbe": 14,
    "rpbe": 15,
    "pbesol": -116133,
    "wc": -118130,
    "blyp": -106131,
    "bp": -106132,
}

CP2K_XC = {
    "pz": "PADE",
    "pw": "PADE",
    "pbe": "PBE",
    "pbesol": "PBESOL",
    "revpbe": "REVPBE",
    "blyp": "BLYP",
    "bp": "BP",
    "olyp": "OLYP",
    "hcth120": "HCTH120",
    "hcth407": "HCTH407",
}

OPENMX_XC = {
    "pz": "LDA",
    "pw": "LDA",
    "vwn": "LDA",
    "pbe": "GGA-PBE",
}

ORBITAL_L = {"s": 0, "p": 1, "d": 2, "f": 3}

_ELEMENTS_CACHE: dict[str, dict[str, float | int | str]] | None = None


class ConsumerFailure(Exception):
    """Typed failure separating generator, conversion, consumer, and numerical drift errors."""

    def __init__(self, stage: str, reason: str):
        if stage not in FAILURE_STAGES:
            raise ValueError(f"unknown failure stage {stage!r}")
        super().__init__(reason)
        self.stage = stage
        self.reason = reason


def file_sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with Path(path).open("rb") as handle:
        while chunk := handle.read(65536):
            digest.update(chunk)
    return digest.hexdigest()


def load_element_table() -> dict[str, dict[str, float | int | str]]:
    global _ELEMENTS_CACHE
    if _ELEMENTS_CACHE is not None:
        return _ELEMENTS_CACHE
    table: dict[str, dict[str, float | int | str]] = {}
    if ELEMENT_TABLE.is_file():
        for line in ELEMENT_TABLE.read_text(encoding="utf-8", errors="replace").splitlines():
            line = line.strip()
            if not line or line.startswith("#"):
                continue
            parts = line.split("\t")
            if len(parts) < 8:
                continue
            sym = parts[1].strip()
            table[sym] = {"z": int(parts[0]), "symbol": sym, "mass": float(parts[7])}
    _ELEMENTS_CACHE = table
    return table


def element_info(symbol: str) -> dict[str, float | int | str]:
    table = load_element_table()
    if symbol not in table:
        raise ConsumerFailure("scope_incompatible", f"unknown chemical element {symbol!r}")
    return table[symbol]


def consumer_for_format(fmt: str | None, preferred: str | None = None) -> str:
    """Resolve the active DFT consumer name for a pseudopotential format."""
    if preferred:
        return preferred.lower()
    key = (fmt or "upf").lower()
    if key in {"cpi", "gth"}:
        return "abinit"
    if key in {"openmx", "vps"}:
        return "openmx"
    return "qe"


def normalize_result(
    *,
    consumer: str,
    fmt: str,
    resolved: bool,
    passes: bool,
    error: float | None = None,
    worst_normalized_error: float | None = None,
    drift: float | None = None,
    levels: list[dict] | None = None,
    cost_seconds: float | None = None,
    cpu_seconds: float | None = None,
    valence_electrons: float | None = None,
    artifact_sha256: str | None = None,
    solver_sha256: str | None = None,
    failure_stage: str | None = None,
    failure_reason: str | None = None,
    cases: list[dict] | None = None,
    convergence: dict | None = None,
) -> dict:
    """Return the common result structure shared across QE and non-UPF DFT consumers."""
    if failure_stage is not None and failure_stage not in FAILURE_STAGES:
        raise ValueError(f"invalid failure_stage {failure_stage!r}")
    payload = {
        "schema_version": 1,
        "consumer": consumer,
        "format": fmt,
        "resolved": bool(resolved),
        "consumer_resolved": bool(resolved or failure_stage == "unconverged_numerical_drift"),
        "passes": bool(passes),
        "error": error,
        "worst_normalized_error": worst_normalized_error if worst_normalized_error is not None else error,
        "drift": drift,
        "levels": list(levels or []),
        "cost_seconds": cost_seconds,
        "cpu_seconds": cpu_seconds,
        "valence_electrons": valence_electrons,
        "artifact_sha256": artifact_sha256,
        "solver_sha256": solver_sha256,
        "failure_stage": failure_stage,
        "failure_reason": failure_reason,
    }
    if cases is not None:
        payload["cases"] = cases
    if convergence is not None:
        payload["convergence"] = convergence
    return payload


def from_qe_assessment(
    assessment: dict | None,
    *,
    fmt: str = "upf",
    artifact_sha256: str | None = None,
    solver_sha256: str | None = None,
    valence_electrons: float | None = None,
) -> dict:
    """Project an existing QE evaluation payload onto the common consumer contract."""
    if not assessment:
        return normalize_result(
            consumer="qe",
            fmt=fmt,
            resolved=False,
            passes=False,
            failure_stage="consumer_failed",
            failure_reason="QE assessment was empty",
            artifact_sha256=artifact_sha256,
            solver_sha256=solver_sha256,
            valence_electrons=valence_electrons,
        )
    conv = assessment.get("convergence")
    levels = conv.get("levels", []) if isinstance(conv, dict) else []
    error_txt = assessment.get("error") or (conv.get("solver_error") if isinstance(conv, dict) else None)
    passes = bool(assessment.get("passes", False))
    wne = assessment.get("worst_normalized_error")
    max_drift = None
    for row in levels:
        for block_key in ("from_previous", "from_base"):
            block = row.get(block_key)
            if isinstance(block, dict):
                w = block.get("worst_normalized_drift", block.get("worst_normalized_change"))
                if isinstance(w, (int, float)):
                    max_drift = max(max_drift or 0.0, float(w))
    failure_stage = None
    failure_reason = error_txt if isinstance(error_txt, str) and error_txt else None
    if failure_reason:
        failure_stage = "consumer_failed"
    elif isinstance(conv, dict) and not conv.get("passes", True):
        failure_stage = "unconverged_numerical_drift"
        failure_reason = "convergence drift exceeded tolerance"
    elif not passes:
        failure_stage = "reference_failed"
        failure_reason = "reference tolerance exceeded"
    resolved = failure_stage not in {"consumer_failed", "conversion_failed", "generator_failed", "unconverged_numerical_drift"}
    return normalize_result(
        consumer="qe",
        fmt=fmt,
        resolved=resolved,
        passes=passes,
        error=float(wne) if isinstance(wne, (int, float)) else None,
        worst_normalized_error=float(wne) if isinstance(wne, (int, float)) else None,
        drift=max_drift,
        levels=levels,
        cost_seconds=assessment.get("cost_seconds"),
        cpu_seconds=assessment.get("cpu_seconds"),
        valence_electrons=valence_electrons if valence_electrons is not None else assessment.get("valence_electrons"),
        artifact_sha256=artifact_sha256,
        solver_sha256=solver_sha256,
        failure_stage=failure_stage,
        failure_reason=failure_reason,
        cases=assessment.get("cases"),
        convergence=conv if isinstance(conv, dict) else None,
    )


def _child_cpu_seconds() -> float:
    usage = resource.getrusage(resource.RUSAGE_CHILDREN)
    return float(usage.ru_utime + usage.ru_stime)


def run_consumer_command(
    command: list[str],
    *,
    cwd: Path,
    timeout: int,
    env: dict[str, str],
    stdin_text: str = "",
) -> tuple[int, str, str, float, float]:
    """Execute a native DFT consumer process in cwd with single-thread math libs."""
    cpu0 = _child_cpu_seconds()
    t0 = time.monotonic()
    run_env = {**env, "OMP_NUM_THREADS": "1", "OPENBLAS_NUM_THREADS": "1", "MKL_NUM_THREADS": "1"}
    try:
        proc = subprocess.run(
            command,
            cwd=cwd,
            input=stdin_text,
            capture_output=True,
            text=True,
            timeout=timeout,
            env=run_env,
        )
    except subprocess.TimeoutExpired as exc:
        dt = time.monotonic() - t0
        raise ConsumerFailure("consumer_failed", f"{Path(command[0]).name} timed out after {timeout}s ({dt:.1f}s)") from exc
    except OSError as exc:
        raise ConsumerFailure("consumer_failed", f"could not launch {command[0]}: {exc}") from exc
    return proc.returncode, proc.stdout, proc.stderr, time.monotonic() - t0, max(0.0, _child_cpu_seconds() - cpu0)


def resolve_binary(preferred: str | Path | None, env_var: str, candidates: list[str | Path]) -> Path:
    """Resolve an executable from explicit path, environment variable, candidates, or PATH."""
    if preferred is not None:
        p = Path(preferred).expanduser()
        if p.is_file() and os.access(p, os.X_OK):
            return p.resolve()
        hit = which(str(preferred))
        if hit:
            return Path(hit).resolve()
        raise ConsumerFailure("consumer_failed", f"explicit consumer executable not found: {preferred}")
    pool: list[str | Path] = []
    if os.environ.get(env_var):
        pool.append(os.environ[env_var])
    pool.extend(candidates)
    for item in pool:
        p = Path(item).expanduser()
        if p.is_file() and os.access(p, os.X_OK):
            return p.resolve()
        hit = which(str(item))
        if hit:
            return Path(hit).resolve()
    raise ConsumerFailure("consumer_failed", f"consumer executable not found (checked {env_var} and PATH)")


CONSUMER_BINARY_CANDIDATES: dict[str, tuple[str, list[str | Path]]] = {
    "abinit": (
        "ABINIT_BIN",
        [
            Path.home() / ".pseudoforge/bin/abinit",
            Path.home() / ".cache/pseudoforge/panel-runtime/mamba/envs/abinit/bin/abinit",
            "abinit",
        ],
    ),
    "cp2k": (
        "CP2K_BIN",
        [
            Path.home() / ".pseudoforge/bin/cp2k.psmp",
            Path.home() / ".pseudoforge/bin/cp2k",
            "cp2k.ssmp",
            "cp2k.psmp",
            "cp2k",
            Path.home() / ".cache/pseudoforge/cp2k-test/root/usr/bin/cp2k.psmp",
        ],
    ),
    "openmx": (
        "OPENMX_BIN",
        [
            Path.home() / ".pseudoforge/bin/openmx",
            Path.home() / ".cache/pseudoforge/final-nine.aP9HDs/openmx-launch",
            "openmx",
        ],
    ),
}


def resolve_consumer_binary(consumer: str, preferred: str | Path | None = None) -> Path:
    """Resolve executable for a named DFT consumer using canonical env and local fallback paths."""
    spec = CONSUMER_BINARY_CANDIDATES.get(consumer.lower())
    if not spec:
        raise ConsumerFailure("scope_incompatible", f"unsupported consumer {consumer!r}")
    env_var, candidates = spec
    return resolve_binary(preferred, env_var, list(candidates))


def _prepare_consumer_env(consumer: str, exe_path: Path, base_env: dict[str, str]) -> dict[str, str]:
    """Enrich consumer subprocess env for unpacked package roots and WSL Open MPI singleton runs."""
    run_env = dict(base_env)
    prefix = exe_path.parent.parent
    lib_dir = prefix / "lib" / "x86_64-linux-gnu"
    if lib_dir.is_dir():
        cur = run_env.get("LD_LIBRARY_PATH", "")
        parts = [p for p in cur.split(":") if p]
        if str(lib_dir) not in parts:
            run_env["LD_LIBRARY_PATH"] = f"{lib_dir}:{cur}" if cur else str(lib_dir)
    if consumer == "cp2k":
        run_env.setdefault("OMPI_MCA_btl", "^uct")
        data_dir = prefix / "share" / "cp2k"
        if data_dir.is_dir():
            run_env.setdefault("CP2K_DATA_DIR", str(data_dir))
    return run_env


# ---------------------------------------------------------------------------
# General QE case geometry & convergence settings extractor
# ---------------------------------------------------------------------------

def _mat_mul_vec(mat: list[list[float]], vec: list[float]) -> list[float]:
    return [sum(row[j] * vec[j] for j in range(3)) for row in mat]


def _mat_T(mat: list[list[float]]) -> list[list[float]]:
    return [[mat[j][i] for j in range(3)] for i in range(3)]


def _det3(m: list[list[float]]) -> float:
    return (
        m[0][0] * (m[1][1] * m[2][2] - m[1][2] * m[2][1])
        - m[0][1] * (m[1][0] * m[2][2] - m[1][2] * m[2][0])
        + m[0][2] * (m[1][0] * m[2][1] - m[1][1] * m[2][0])
    )


def _inv3(m: list[list[float]]) -> list[list[float]]:
    d = _det3(m)
    if abs(d) < 1e-12:
        raise ConsumerFailure("conversion_failed", "degenerate zero-volume simulation cell")
    cof = [
        [
            m[1][1] * m[2][2] - m[1][2] * m[2][1],
            -(m[0][1] * m[2][2] - m[0][2] * m[2][1]),
            m[0][1] * m[1][2] - m[0][2] * m[1][1],
        ],
        [
            -(m[1][0] * m[2][2] - m[1][2] * m[2][0]),
            m[0][0] * m[2][2] - m[0][2] * m[2][0],
            -(m[0][0] * m[1][2] - m[0][2] * m[1][0]),
        ],
        [
            m[1][0] * m[2][1] - m[1][1] * m[2][0],
            -(m[0][0] * m[2][1] - m[0][1] * m[2][0]),
            m[0][0] * m[1][1] - m[0][1] * m[1][0],
        ],
    ]
    return [[cof[i][j] / d for j in range(3)] for i in range(3)]


def _qe_cell_from_ibrav(ibrav: int, celldm: dict[int, float]) -> list[list[float]]:
    a = celldm.get(1)
    if a is None or a <= 0:
        raise ConsumerFailure("conversion_failed", f"missing positive celldm(1)/A for ibrav={ibrav}")
    b = a * celldm.get(2, 1.0)
    c = a * celldm.get(3, 1.0)
    cells = {
        1: [[a, 0.0, 0.0], [0.0, a, 0.0], [0.0, 0.0, a]],
        2: [[-0.5 * a, 0.0, 0.5 * a], [0.0, 0.5 * a, 0.5 * a], [-0.5 * a, 0.5 * a, 0.0]],
        3: [[0.5 * a, 0.5 * a, 0.5 * a], [-0.5 * a, 0.5 * a, 0.5 * a], [-0.5 * a, -0.5 * a, 0.5 * a]],
        4: [[a, 0.0, 0.0], [-0.5 * a, 0.5 * math.sqrt(3.0) * a, 0.0], [0.0, 0.0, c]],
        6: [[a, 0.0, 0.0], [0.0, a, 0.0], [0.0, 0.0, c]],
        7: [[0.5 * a, -0.5 * a, 0.5 * c], [0.5 * a, 0.5 * a, 0.5 * c], [-0.5 * a, -0.5 * a, 0.5 * c]],
        8: [[a, 0.0, 0.0], [0.0, b, 0.0], [0.0, 0.0, c]],
        9: [[0.5 * a, 0.5 * b, 0.0], [-0.5 * a, 0.5 * b, 0.0], [0.0, 0.0, c]],
        10: [[0.5 * a, 0.0, 0.5 * c], [0.5 * a, 0.5 * b, 0.0], [0.0, 0.5 * b, 0.5 * c]],
        11: [[0.5 * a, 0.5 * b, 0.5 * c], [-0.5 * a, 0.5 * b, 0.5 * c], [-0.5 * a, -0.5 * b, 0.5 * c]],
    }
    if ibrav in cells:
        return cells[ibrav]
    if ibrav == 14:
        cos_a, cos_b, cos_g = celldm.get(4, 0.0), celldm.get(5, 0.0), celldm.get(6, 0.0)
        sin_g = math.sqrt(max(1e-12, 1.0 - cos_g * cos_g))
        cx = c * cos_b
        cy = c * (cos_a - cos_b * cos_g) / sin_g
        cz = math.sqrt(max(1e-12, c * c - cx * cx - cy * cy))
        return [[a, 0.0, 0.0], [b * cos_g, b * sin_g, 0.0], [cx, cy, cz]]
    raise ConsumerFailure("conversion_failed", f"unsupported QE ibrav={ibrav} in consumer geometry adapter")


def _fortran_float(token: str) -> float:
    return float(token.replace("D", "e").replace("d", "e"))


def parse_qe_geometry(template_text: str, *, primary_element: str | None = None) -> dict:
    """Extract cell, species, atomic positions, k-mesh, and SCF metadata from a QE template."""
    sanitized = (
        template_text.replace("{{ECUTWFC}}", "50")
        .replace("{{ECUTRHO}}", "400")
        .replace("{{K_MESH}}", "4 4 4")
        .replace("{{UPF}}", f"{primary_element or 'X'}.pseudo")
        .replace("{{ELEMENT}}", primary_element or "X")
        .replace("{{PREFIX}}", "pf")
        .replace("{{OUTDIR}}", "./")
        .replace("{{PSEUDO_DIR}}", "./")
    )
    lines = sanitized.splitlines()

    def kv(pattern: str) -> str | None:
        m = re.search(pattern, sanitized, re.IGNORECASE)
        return m.group(1) if m else None

    ibrav = int(kv(r"\bibrav\s*=\s*(-?\d+)") or 0)
    nat = int(kv(r"\bnat\s*=\s*(\d+)") or 0)
    ntyp = int(kv(r"\bntyp\s*=\s*(\d+)") or 0)
    celldm: dict[int, float] = {}
    for idx in range(1, 7):
        val = kv(rf"\bcelldm\s*\(\s*{idx}\s*\)\s*=\s*([-+0-9.eEdD]+)")
        if val is not None:
            celldm[idx] = _fortran_float(val)
    a_ang = kv(r"(?<![A-Za-z0-9_])A\s*=\s*([-+0-9.eEdD]+)")
    if a_ang is not None and 1 not in celldm:
        celldm[1] = _fortran_float(a_ang) * ANG_TO_BOHR
    for idx, key in ((2, "B"), (3, "C")):
        v = kv(rf"(?<![A-Za-z0-9_]){key}\s*=\s*([-+0-9.eEdD]+)")
        if v is not None and 1 in celldm and idx not in celldm:
            celldm[idx] = (_fortran_float(v) * ANG_TO_BOHR) / celldm[1]

    species: list[tuple[str, float, str]] = []
    positions_raw: list[tuple[str, list[float]]] = []
    pos_unit = "alat"
    cell_raw: list[list[float]] = []
    cell_unit = "bohr"
    k_mesh, k_shift = [1, 1, 1], [0, 0, 0]

    i = 0
    while i < len(lines):
        head = lines[i].strip()
        upper = head.upper()
        if upper.startswith("ATOMIC_SPECIES"):
            for k in range(i + 1, min(len(lines), i + 1 + max(ntyp, 1))):
                parts = lines[k].split()
                if len(parts) >= 3:
                    species.append((parts[0], float(parts[1]), parts[2]))
            i += 1 + max(ntyp, 1)
        elif upper.startswith("ATOMIC_POSITIONS"):
            toks = re.sub(r"[{()}]", " ", head).split()
            if len(toks) >= 2:
                pos_unit = toks[1].lower()
            for k in range(i + 1, min(len(lines), i + 1 + max(nat, 1))):
                parts = lines[k].split()
                if len(parts) >= 4:
                    positions_raw.append((parts[0], [float(parts[1]), float(parts[2]), float(parts[3])]))
            i += 1 + max(nat, 1)
        elif upper.startswith("CELL_PARAMETERS"):
            toks = re.sub(r"[{()}]", " ", head).split()
            if len(toks) >= 2:
                cell_unit = toks[1].lower()
            for k in range(i + 1, min(len(lines), i + 4)):
                parts = lines[k].split()
                if len(parts) >= 3:
                    cell_raw.append([float(parts[0]), float(parts[1]), float(parts[2])])
            i += 4
        elif upper.startswith("K_POINTS"):
            toks = re.sub(r"[{}]", " ", head).split()
            kind = toks[1].lower() if len(toks) >= 2 else "gamma"
            if kind == "gamma":
                k_mesh, k_shift = [1, 1, 1], [0, 0, 0]
            elif i + 1 < len(lines):
                parts = [int(x) for x in lines[i + 1].split()[:6]]
                if len(parts) >= 3:
                    k_mesh = parts[:3]
                if len(parts) >= 6:
                    k_shift = parts[3:6]
            i += 2
        else:
            i += 1

    if len(cell_raw) == 3:
        if cell_unit.startswith("ang"):
            cell_bohr = [[x * ANG_TO_BOHR for x in row] for row in cell_raw]
        elif cell_unit.startswith("alat"):
            alat = celldm.get(1) or math.sqrt(sum(v * v for v in cell_raw[0]))
            cell_bohr = [[x * alat for x in row] for row in cell_raw]
        else:
            cell_bohr = cell_raw
    else:
        cell_bohr = _qe_cell_from_ibrav(ibrav, celldm)

    alat_bohr = celldm.get(1) or math.sqrt(sum(v * v for v in cell_bohr[0]))
    inv_cell_T = _inv3(_mat_T(cell_bohr))
    xred, cart_bohr = [], []
    for _, vec in positions_raw:
        if pos_unit == "crystal":
            frac = list(vec)
            cart = _mat_mul_vec(_mat_T(cell_bohr), frac)
        else:
            scale = ANG_TO_BOHR if pos_unit.startswith("ang") else (1.0 if pos_unit == "bohr" else alat_bohr)
            cart = [x * scale for x in vec]
            frac = _mat_mul_vec(inv_cell_T, cart)
        xred.append(frac)
        cart_bohr.append(cart)

    species_syms = [row[0] for row in species]
    typat = []
    for sym, _ in positions_raw:
        if sym not in species_syms:
            species_syms.append(sym)
        typat.append(species_syms.index(sym) + 1)

    if _det3(cell_bohr) < 0:
        # Negating all three cell vectors preserves lattice and xred symmetry while restoring right-handedness.
        cell_bohr = [[-v for v in row] for row in cell_bohr]
        xred = [[-x for x in row] for row in xred]

    degauss_raw = kv(r"\bdegauss\s*=\s*([-+0-9.eEdD]+)")
    return {
        "nat": len(positions_raw) or nat,
        "ntyp": len(species_syms) or ntyp,
        "species": species,
        "species_symbols": species_syms,
        "typat": typat,
        "cell_bohr": cell_bohr,
        "cell_ang": [[x * BOHR_TO_ANG for x in row] for row in cell_bohr],
        "xred": xred,
        "cart_bohr": cart_bohr,
        "cart_ang": [[x * BOHR_TO_ANG for x in row] for row in cart_bohr],
        "k_mesh": k_mesh,
        "k_shift": k_shift,
        "nspin": int(kv(r"\bnspin\s*=\s*(\d+)") or 1),
        "occupations": (kv(r"\boccupations\s*=\s*['\"]?([A-Za-z0-9_-]+)['\"]?") or "fixed").lower(),
        "smearing": (kv(r"\bsmearing\s*=\s*['\"]?([A-Za-z0-9_-]+)['\"]?") or "gaussian").lower(),
        "degauss_ry": _fortran_float(degauss_raw) if degauss_raw else 0.005,
    }


def _level_setting(protocol: dict, key: str, default):
    if protocol.get(key) is not None:
        return protocol[key]
    cands = protocol.get("candidates")
    if isinstance(cands, list) and cands and isinstance(cands[0], dict) and cands[0].get(key) is not None:
        return cands[0][key]
    conv = protocol.get("convergence")
    if isinstance(conv, dict) and conv.get(key) is not None:
        return conv[key]
    return default


# ---------------------------------------------------------------------------
# CPI (fhi98PP) inspection & ABINIT format-6 conversion
# ---------------------------------------------------------------------------

def _parse_fhi_ini_metadata(ini_path: Path | None) -> tuple[int | None, int | None]:
    if not ini_path or not ini_path.is_file():
        return None, None
    lines = [ln.strip() for ln in ini_path.read_text(encoding="utf-8", errors="replace").splitlines() if ln.strip()]
    if not lines:
        return None, None
    first = lines[0].split(":")[0].split()
    iexc = int(float(first[3])) if len(first) >= 4 else None
    try:
        idx = 1 + int(float(first[1])) + int(float(first[2]))
    except (ValueError, IndexError):
        return iexc, None
    lloc = None
    if idx < len(lines):
        lmax_line = lines[idx].split(":")[0].split()
        if lmax_line:
            lmax = int(float(lmax_line[0]))
            lloc = lmax
            if len(lmax_line) >= 2:
                tok = lmax_line[1].lower()
                lloc = ORBITAL_L.get(tok, int(tok) if tok.isdigit() else lmax)
    return iexc, lloc


def inspect_cpi(cpi_path: Path, *, symbol: str, xc: str, project_dir: Path | None = None) -> dict:
    """Validate an fhi98PP .cpi artifact and extract ABINIT format-6 header metadata."""
    if not cpi_path.is_file() or cpi_path.stat().st_size == 0:
        raise ConsumerFailure("generator_failed", f"missing or empty .cpi file: {cpi_path}")
    lines = cpi_path.read_text(encoding="utf-8", errors="replace").splitlines()
    if len(lines) < 13:
        raise ConsumerFailure("conversion_failed", f"truncated .cpi header in {cpi_path.name}")
    header = lines[0].split()
    if len(header) < 2:
        raise ConsumerFailure("conversion_failed", f"malformed .cpi header line 1: {lines[0]!r}")
    try:
        zion = _fortran_float(header[0])
        n_channels = int(header[1])
    except ValueError as exc:
        raise ConsumerFailure("conversion_failed", f"invalid valence/channel count in {cpi_path.name}") from exc
    if zion <= 0 or n_channels < 1:
        raise ConsumerFailure("conversion_failed", f"non-positive valence ({zion}) or channels ({n_channels})")

    pos = 11
    mmax = None
    for ch in range(n_channels):
        if pos >= len(lines) or not lines[pos].split():
            raise ConsumerFailure("conversion_failed", f"missing channel {ch} block in {cpi_path.name}")
        try:
            count = int(lines[pos].split()[0])
        except ValueError as exc:
            raise ConsumerFailure("conversion_failed", f"bad radial count on channel {ch}: {lines[pos]!r}") from exc
        if mmax is None:
            mmax = count
        pos += 1 + count
        if pos > len(lines):
            raise ConsumerFailure("conversion_failed", f"truncated radial table on channel {ch} in {cpi_path.name}")

    has_nlcc = any(ln.strip() for ln in lines[pos:])
    info = element_info(symbol)
    ini_path = project_dir / "inputs" / f"{symbol}.ini" if project_dir else None
    iexc, ini_lloc = _parse_fhi_ini_metadata(ini_path)
    resolved_xc = xc.lower()
    if iexc is not None:
        mapped_xc = FHI_IEXC_TO_XC.get(iexc)
        if mapped_xc is None:
            raise ConsumerFailure("conversion_failed", f"unmapped fhi98PP iexc={iexc} in {ini_path}")
        if mapped_xc != resolved_xc:
            raise ConsumerFailure("scope_incompatible", f"fhi98PP native input uses {mapped_xc} (iexc={iexc}), not {resolved_xc}")
    if resolved_xc not in ABINIT_IXC:
        raise ConsumerFailure("scope_incompatible", f"ABINIT consumer has no mapped ixc for {resolved_xc}")

    lmax = n_channels - 1
    if lmax > 3:
        raise ConsumerFailure(
            "scope_incompatible",
            f"ABINIT format-6 supports lmax <= 3 (s..f); {cpi_path.name} has n_channels={n_channels} (lmax={lmax})",
        )
    lloc = ini_lloc if ini_lloc is not None and 0 <= ini_lloc <= lmax else lmax
    rchrg = "0.0 0.0 0.0"
    if has_nlcc:
        tail_lines = [ln.split() for ln in lines[pos:] if ln.strip()]
        rchrg = "1.0 1.0 0.0"
        if tail_lines:
            try:
                rchrg = f"{float(tail_lines[-1][0]):.6f} 1.0 0.0"
            except ValueError:
                pass
    return {
        "symbol": symbol,
        "zatom": int(info["z"]),
        "mass": float(info["mass"]),
        "zion": zion,
        "n_channels": n_channels,
        "lmax": lmax,
        "lloc": lloc,
        "mmax": mmax,
        "xc": resolved_xc,
        "pspxc": ABINIT_IXC[resolved_xc],
        "rchrg_line": rchrg,
        "has_nlcc": has_nlcc,
    }


def cpi_to_abinit_format6(cpi_path: Path, out_path: Path, *, symbol: str, xc: str, project_dir: Path | None = None) -> dict:
    """Wrap an fhi98PP .cpi file with the ABINIT format-6 header."""
    meta = inspect_cpi(cpi_path, symbol=symbol, xc=xc, project_dir=project_dir)
    z_out = int(round(meta["zion"])) if abs(meta["zion"] - round(meta["zion"])) < 1e-6 else meta["zion"]
    header = "\n".join([
        f"PseudoForge fhi98PP {symbol}, {meta['xc']}, lmax={meta['lmax']}, lloc={meta['lloc']}",
        f"{meta['zatom']} {z_out} 0",
        f"6 {meta['pspxc']} {meta['lmax']} {meta['lloc']} {meta['mmax']} 0",
        meta["rchrg_line"],
        "0.0 0.0 0.0",
        "",
        "CPI radial records follow",
    ])
    raw = cpi_path.read_text(encoding="utf-8", errors="replace").lstrip("\r\n")
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(f"{header}\n{raw}", encoding="utf-8")
    meta["format6_path"] = str(out_path)
    meta["artifact_sha256"] = file_sha256(cpi_path)
    return meta


# ---------------------------------------------------------------------------
# GTH inspection, ABINIT format-10 serialization, & CP2K basis discovery
# ---------------------------------------------------------------------------

def _coefficient_row(fields: list[str], count: int) -> list[float]:
    if len(fields) < count:
        raise ConsumerFailure("conversion_failed", f"expected {count} GTH coefficients, got {fields}")
    try:
        return [float(x) for x in fields[:count]]
    except ValueError as exc:
        raise ConsumerFailure("conversion_failed", f"non-numeric GTH coefficients: {fields[:count]}") from exc


def parse_gth_block(gth_path: Path, *, expected_symbol: str | None = None) -> dict:
    """Parse a CP2K GTH coefficient block into validated scalar metadata and projectors."""
    if not gth_path.is_file() or gth_path.stat().st_size == 0:
        raise ConsumerFailure("generator_failed", f"missing or empty .gth file: {gth_path}")
    lines = [
        ln.split("#", 1)[0].strip()
        for ln in gth_path.read_text(encoding="utf-8", errors="replace").splitlines()
        if ln.split("#", 1)[0].strip()
    ]
    if len(lines) < 4:
        raise ConsumerFailure("conversion_failed", f"incomplete GTH parameter block in {gth_path.name}")
    title = lines[0].split()
    symbol = title[0]
    if expected_symbol and symbol != expected_symbol:
        raise ConsumerFailure("reference_failed", f"GTH element {symbol} does not match expected {expected_symbol}")
    try:
        occupations = [int(x) for x in lines[1].split()]
        loc_parts = lines[2].split()
        rloc, nloc = float(loc_parts[0]), int(loc_parts[1])
        cloc = _coefficient_row(loc_parts[2:], nloc)
        nnonloc = int(lines[3].split()[0])
    except ConsumerFailure:
        raise
    except (ValueError, IndexError) as exc:
        raise ConsumerFailure("conversion_failed", f"malformed GTH local/header section in {gth_path.name}") from exc

    zion = sum(occupations)
    if zion <= 0 or rloc <= 0:
        raise ConsumerFailure("conversion_failed", f"non-physical GTH zion={zion}, rloc={rloc}")

    projectors: list[dict] = []
    idx = 4
    for l_idx in range(nnonloc):
        if idx >= len(lines):
            raise ConsumerFailure("conversion_failed", f"missing GTH projector block l={l_idx}")
        parts = lines[idx].split()
        idx += 1
        try:
            r_l, nproj = float(parts[0]), int(parts[1])
        except (ValueError, IndexError) as exc:
            raise ConsumerFailure("conversion_failed", f"malformed GTH projector header at l={l_idx}") from exc
        if nproj < 0:
            raise ConsumerFailure("conversion_failed", f"negative projector count {nproj}")
        rows: list[list[float]] = []
        if nproj > 0:
            rows.append(_coefficient_row(parts[2:], nproj))
            for r_i in range(1, nproj):
                if idx >= len(lines):
                    raise ConsumerFailure("conversion_failed", f"truncated GTH projector matrix at l={l_idx}")
                rows.append(_coefficient_row(lines[idx].split(), nproj - r_i))
                idx += 1
        projectors.append({"l": l_idx, "r": r_l, "nproj": nproj, "h_rows": rows})

    return {
        "symbol": symbol,
        "labels": title[1:],
        "zion": zion,
        "occupations": occupations,
        "rloc": rloc,
        "nloc": nloc,
        "cloc": cloc,
        "nnonloc": nnonloc,
        "lmax": nnonloc - 1,
        "projectors": projectors,
    }


def gth_to_abinit_format10(gth_path: Path, out_path: Path, *, symbol: str, xc: str, rel: str = "scalar") -> dict:
    """Serialize a scalar GTH block into ABINIT pspcod=10 format."""
    if rel == "full":
        raise ConsumerFailure("scope_incompatible", "CP2K .gth scalar blocks contain no spin-orbit terms for full relativity")
    resolved_xc = xc.lower()
    if resolved_xc not in ABINIT_IXC:
        raise ConsumerFailure("scope_incompatible", f"ABINIT has no ixc mapping for {resolved_xc}")
    parsed = parse_gth_block(gth_path, expected_symbol=symbol)
    info = element_info(symbol)

    out_lines = [
        f"Goedecker-Teter-Hutter scalar pseudopotential for {symbol} ({parsed['labels'][0] if parsed['labels'] else xc})",
        f"  {info['z']}  {parsed['zion']}  260101  zatom,zion,pspdat",
        f"10 {ABINIT_IXC[resolved_xc]} {parsed['lmax']} 0 2001 0  pspcod,pspxc,lmax,lloc,mmax,r2well",
        f"  {parsed['rloc']:.8f}  {parsed['nloc']}  " + "  ".join(f"{c:.8f}" for c in parsed["cloc"]),
        f"  {parsed['nnonloc']}",
    ]
    for block in parsed["projectors"]:
        nproj = block["nproj"]
        first_row = block["h_rows"][0] if block["h_rows"] else []
        out_lines.append(f"  {block['r']:.8f}  {nproj}  " + "  ".join(f"{v:.8f}" for v in first_row))
        for row in block["h_rows"][1:]:
            out_lines.append("                   " + "  ".join(f"{v:.8f}" for v in row))
        # ABINIT pspcod=10 expects spin-orbit k_ij upper-triangle rows for l >= 1 blocks.
        if block["l"] >= 1 and nproj > 0:
            for r_i in range(nproj):
                zeros = "  ".join("0.00000000" for _ in range(nproj - r_i))
                out_lines.append("                   " + ("  " * r_i * 6) + zeros)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text("\n".join(out_lines) + "\n", encoding="utf-8")
    return {
        **parsed,
        "zatom": int(info["z"]),
        "mass": float(info["mass"]),
        "xc": resolved_xc,
        "pspxc": ABINIT_IXC[resolved_xc],
        "format10_path": str(out_path),
        "artifact_sha256": file_sha256(gth_path),
    }


def detect_cp2k_basis(preferred: str | Path | None = None, *, xc: str = "pbe") -> Path:
    if preferred is not None:
        p = Path(preferred).expanduser()
        if p.is_file():
            return p.resolve()
        raise ConsumerFailure("consumer_failed", f"explicit CP2K basis file not found: {preferred}")
    uzh_paths = [
        Path("/usr/share/cp2k/BASIS_MOLOPT_UZH"),
        Path.home() / ".cache/pseudoforge/cp2k-test/root/usr/share/cp2k/BASIS_MOLOPT_UZH",
        Path.home() / ".cache/pseudoforge/panel-runtime/gth-stock/cp2k/BASIS",
    ]
    molopt_paths = [
        Path("/usr/share/cp2k/BASIS_MOLOPT"),
        Path.home() / ".cache/pseudoforge/cp2k-test/root/usr/share/cp2k/BASIS_MOLOPT",
        Path.home() / "gth/cp2k-data/basis/BASIS_MOLOPT",
    ]
    ordered = ([*molopt_paths, *uzh_paths] if xc.lower() in {"pz", "pw"} else [*uzh_paths, *molopt_paths])
    candidates = [os.environ.get("CP2K_BASIS"), *ordered]
    for cand in candidates:
        if not cand:
            continue
        p = Path(cand).expanduser()
        if p.is_file():
            return p.resolve()
    raise ConsumerFailure("consumer_failed", "CP2K basis file not found (set CP2K_BASIS or --basis)")


def select_cp2k_basis_name(
    basis_path: Path,
    *,
    symbol: str,
    valence: int | float,
    xc: str,
    explicit: str | None = None,
) -> str:
    """Resolve an available CP2K basis set name from basis_path matching symbol, valence, and XC."""
    entries: list[list[str]] = []
    for raw in basis_path.read_text(encoding="utf-8", errors="replace").splitlines():
        line = raw.split("#", 1)[0].strip()
        if not line.startswith(symbol + " ") and not line.startswith(symbol + "\t"):
            continue
        toks = line.split()
        if toks and toks[0] == symbol and len(toks) >= 2:
            entries.append(toks[1:])
    available = {name for aliases in entries for name in aliases}
    if explicit:
        if entries and explicit not in available:
            raise ConsumerFailure("conversion_failed", f"CP2K basis {explicit!r} for {symbol} missing in {basis_path}")
        return explicit
    q_int = int(round(float(valence)))
    q_tag = f"-q{q_int}"
    xc_up = xc.upper()
    if xc.lower() in {"pz", "pw"}:
        xc_aliases = ["GTH", "PBE", "GGA"]
    elif xc.lower() in {"pbe", "pbesol", "revpbe", "blyp", "bp", "olyp"}:
        xc_aliases = [xc_up, "PBE", "GGA"]
    else:
        xc_aliases = [xc_up, "PBE", "GGA"]

    preferred_order: list[str] = []
    for tier in ("DZVP-MOLOPT", "TZVP-MOLOPT", "SZV-MOLOPT"):
        for xtag in xc_aliases:
            if xtag == "GTH":
                preferred_order.append(f"{tier}-GTH{q_tag}")
                preferred_order.append(f"{tier}-SR-GTH{q_tag}")
            else:
                preferred_order.append(f"{tier}-{xtag}-GTH{q_tag}")
        preferred_order.extend([
            f"{tier}-GTH{q_tag}",
            f"{tier}-SR-GTH{q_tag}",
            f"{tier}-GTH",
            f"{tier}-SR-GTH",
        ])

    for name in preferred_order:
        if name in available:
            return name
    q_matches = [aliases[0] for aliases in entries if any(a.endswith(q_tag) for a in aliases)]
    if q_matches:
        return q_matches[0]
    if entries:
        return entries[0][0]
    return f"DZVP-MOLOPT-GGA-GTH-q{q_int}"


# ---------------------------------------------------------------------------
# OpenMX VPS inspection & PAO discovery
# ---------------------------------------------------------------------------

def inspect_vps(vps_path: Path, *, expected_symbol: str | None = None) -> dict:
    """Inspect an ADPACK .vps file for element Z, valence, relativity, and XC type."""
    if not vps_path.is_file() or vps_path.stat().st_size == 0:
        raise ConsumerFailure("generator_failed", f"missing or empty .vps file: {vps_path}")
    text = vps_path.read_text(encoding="utf-8", errors="replace")

    def field(name: str) -> str | None:
        m = re.search(rf"^\s*{re.escape(name)}\s+([^\s#]+)", text, re.MULTILINE)
        return m.group(1).strip() if m else None

    z_raw, val_raw = field("AtomSpecies"), field("valence.electron")
    if z_raw is None or val_raw is None:
        raise ConsumerFailure("conversion_failed", f"missing AtomSpecies or valence.electron in {vps_path.name}")
    try:
        z_atom, valence = int(float(z_raw)), float(val_raw)
    except ValueError as exc:
        raise ConsumerFailure("conversion_failed", f"invalid numeric AtomSpecies/valence in {vps_path.name}") from exc
    if expected_symbol:
        info = element_info(expected_symbol)
        if int(info["z"]) != z_atom:
            raise ConsumerFailure("reference_failed", f"ADPACK AtomSpecies={z_atom} != {expected_symbol} (Z={info['z']})")
    return {
        "zatom": z_atom,
        "valence": valence,
        "xc_type": field("xc.type") or "GGA",
        "eq_type": field("eq.type") or "dirac",
        "artifact_sha256": file_sha256(vps_path),
    }


def resolve_pao_dir(preferred: str | Path | None = None) -> Path:
    if preferred is not None:
        p = Path(preferred).expanduser()
        if p.is_dir() and any(p.glob("*.pao")):
            return p.resolve()
        raise ConsumerFailure("conversion_failed", f"explicit OpenMX PAO directory has no .pao files: {preferred}")
    candidates = [
        os.environ.get("OPENMX_PAO_DIR"),
        os.environ.get("PF_OPENMX_PAO_DIR"),
        Path("/usr/share/openmx/DFT_DATA19/PAO"),
        Path.home() / ".cache/pseudoforge/cpc-qualification.zTdZrw/runtime/openmx/pkg/opt/openmx4.0/DFT_DATA19/PAO",
        Path("/opt/openmx/DFT_DATA19/PAO"),
    ]
    for cand in candidates:
        if not cand:
            continue
        p = Path(cand).expanduser()
        if p.is_dir() and any(p.glob("*.pao")):
            return p.resolve()
    raise ConsumerFailure("conversion_failed", "OpenMX PAO basis directory not found (set OPENMX_PAO_DIR or --pao-dir)")


def find_pao_basis(pao_dir: Path, symbol: str, basis_name: str | None = None) -> Path:
    if basis_name:
        cand = pao_dir / f"{basis_name}.pao"
        if cand.is_file():
            return cand
        raise ConsumerFailure("conversion_failed", f"requested OpenMX basis {basis_name}.pao missing in {pao_dir}")
    def _radius_key(path: Path) -> tuple[float, str]:
        m_num = re.search(rf"^{re.escape(symbol)}([0-9]+(?:\.[0-9]+)?)", path.stem)
        return (float(m_num.group(1)) if m_num else float("inf"), path.name)

    all_matches = sorted(pao_dir.glob(f"{symbol}*.pao"), key=_radius_key)
    # Prefer standard single-species numerical radii (e.g. Si8.0.pao) over alloys (C5Si5.pao) or core-hole/H variants.
    pure = [p for p in all_matches if re.fullmatch(rf"{re.escape(symbol)}[1-9][0-9]*(?:\.[0-9]+)?", p.stem)]
    if not pure:
        pure = [p for p in all_matches if re.fullmatch(rf"{re.escape(symbol)}[1-9][0-9]*(?:\.[0-9]+)?[SHMp]", p.stem)]
    if not pure:
        pure = [p for p in all_matches if "_CH" not in p.stem and "_1s" not in p.stem and "_2p" not in p.stem]
    matches = pure or sorted(pao_dir.glob(f"{symbol}[0-9]*.pao"), key=_radius_key) or all_matches
    if not matches:
        raise ConsumerFailure("conversion_failed", f"no OpenMX PAO basis found for {symbol} in {pao_dir}")
    return matches[len(matches) // 2]


def parse_pao_orbitals(pao_path: Path) -> str:
    text = pao_path.read_text(encoding="utf-8", errors="replace")
    m = re.search(r"maxL\.pao\s+(\d+)", text) or re.search(r"PAO\.Lmax\s+(\d+)", text)
    n_mul = re.search(r"num\.pao\s+(\d+)", text) or re.search(r"PAO\.Mul\s+(\d+)", text)
    m_val = re.search(r"valence\.electron\s+([0-9]+(?:\.[0-9]+)?)", text)
    semicore_d = m_val is not None and float(m_val.group(1)) > 8.0
    if m and n_mul:
        max_l, count = int(m.group(1)), int(n_mul.group(1))
        labels = ["s", "p", "d", "f", "g"]
        parts = [
            f"{labels[l]}{max(1, min(count, (3 if l == 0 else 2 if l <= 2 else 1) if semicore_d else (2 if l <= 1 else 1)))}"
            for l in range(min(max_l + 1, len(labels)))
        ]
        if parts:
            return "".join(parts)
    return "s2p1" if pao_path.stem.startswith(("H", "He")) else "s2p2d1"


# ---------------------------------------------------------------------------
# Shared scoring, drift & multi-level runner
# ---------------------------------------------------------------------------

def score_case_measurements(protocol: dict, cases_measured: dict[str, dict], *, split: str | None = None) -> tuple[bool, list[dict], float | None]:
    """Compare measured per-case energies, forces, and stresses against protocol references."""
    benchmarks = [b for b in protocol.get("benchmarks", []) if split is None or b.get("split") == split]
    rows: list[dict] = []
    worst_norm = 0.0
    all_pass = True

    for b in benchmarks:
        cid = b["id"]
        if cid not in cases_measured:
            raise ConsumerFailure("consumer_failed", f"missing consumer measurement for benchmark {cid}")
        meas = cases_measured[cid]
        ref, tol = b.get("reference", {}), b.get("tolerances", {})
        errors: dict[str, float] = {}
        norms: list[float] = []

        if "relative_energy_Ry_atom" in tol:
            anchor_id = b.get("relative_to")
            anchor_b = next((x for x in benchmarks if x["id"] == anchor_id), None)
            if not anchor_b or anchor_id not in cases_measured:
                raise ConsumerFailure("reference_failed", f"relative_to anchor {anchor_id!r} missing in split for {cid}")
            nat = int(meas.get("nat", 1)) or 1
            pred_diff = (meas["energy_Ry"] - cases_measured[anchor_id]["energy_Ry"]) / nat
            ref_diff = (ref["energy_Ry"] - anchor_b["reference"]["energy_Ry"]) / nat
            err = abs(pred_diff - ref_diff)
            errors["relative_energy_Ry_atom"] = err
            norms.append(err / float(tol["relative_energy_Ry_atom"]))

        if "force_max_Ry_bohr" in tol:
            err = max(abs(meas["forces_Ry_bohr"][a][j] - ref["forces_Ry_bohr"][a][j]) for a in range(len(ref["forces_Ry_bohr"])) for j in range(3))
            errors["force_max_Ry_bohr"] = err
            norms.append(err / float(tol["force_max_Ry_bohr"]))

        if "stress_max_kbar" in tol:
            err = max(abs(meas["stress_kbar"][i][j] - ref["stress_kbar"][i][j]) for i in range(3) for j in range(3))
            errors["stress_max_kbar"] = err
            norms.append(err / float(tol["stress_max_kbar"]))

        max_norm = max(norms) if norms else 0.0
        worst_norm = max(worst_norm, max_norm)
        case_pass = all(v <= 1.0 + 1e-12 for v in norms)
        if not case_pass:
            all_pass = False
        rows.append({
            "id": cid,
            "energy_Ry": meas["energy_Ry"],
            "wall_seconds": meas.get("wall_seconds", 0.0),
            "errors": errors,
            "worst_normalized_error": max_norm,
            "passes": case_pass,
        })
    return all_pass, rows, (worst_norm if rows else None)


def measure_level_drift(protocol: dict, prev_measured: dict[str, dict], curr_measured: dict[str, dict], *, split: str | None = None) -> tuple[bool, float, dict[str, dict[str, float]]]:
    """Compare numerical drift between two evaluated levels."""
    conv = protocol.get("convergence") or {}
    fraction = float(conv.get("tolerance_fraction", 0.1))
    benchmarks = [b for b in protocol.get("benchmarks", []) if split is None or b.get("split") == split]
    worst_drift = 0.0
    changes: dict[str, dict[str, float]] = {}

    for b in benchmarks:
        cid = b["id"]
        tol = b.get("tolerances", {})
        c_chg: dict[str, float] = {}
        mp, mc = prev_measured[cid], curr_measured[cid]
        if "relative_energy_Ry_atom" in tol:
            aid = b.get("relative_to")
            nat = int(mc.get("nat", 1)) or 1
            diff = abs(((mc["energy_Ry"] - curr_measured[aid]["energy_Ry"]) - (mp["energy_Ry"] - prev_measured[aid]["energy_Ry"])) / nat)
            c_chg["relative_energy_Ry_atom"] = diff
            worst_drift = max(worst_drift, diff / (float(tol["relative_energy_Ry_atom"]) * fraction))
        if "force_max_Ry_bohr" in tol:
            diff = max(abs(mc["forces_Ry_bohr"][a][j] - mp["forces_Ry_bohr"][a][j]) for a in range(len(mc["forces_Ry_bohr"])) for j in range(3))
            c_chg["force_max_Ry_bohr"] = diff
            worst_drift = max(worst_drift, diff / (float(tol["force_max_Ry_bohr"]) * fraction))
        if "stress_max_kbar" in tol:
            diff = max(abs(mc["stress_kbar"][i][j] - mp["stress_kbar"][i][j]) for i in range(3) for j in range(3))
            c_chg["stress_max_kbar"] = diff
            worst_drift = max(worst_drift, diff / (float(tol["stress_max_kbar"]) * fraction))
        if not tol:
            diff = abs(mc["energy_Ry"] - mp["energy_Ry"]) / max(1, int(mc.get("nat", 1)))
            c_chg["energy_Ry_atom"] = diff
            worst_drift = max(worst_drift, diff / max(1e-6, 1e-3 * fraction))
        changes[cid] = c_chg
    return worst_drift <= 1.0 + 1e-12, worst_drift, changes


def _evaluate_levels_with_runner(
    *,
    consumer: str,
    fmt: str,
    protocol: dict,
    levels_spec: list[dict],
    inputs_root: Path,
    element: str,
    valence: float,
    artifact_sha256: str | None,
    solver_sha256: str | None,
    split: str | None,
    check_stop,
    run_case: Callable[[dict, dict, dict, Path], tuple[dict, float, float]],
    level_dir_root: Path,
    extra_level_fields: Callable[[dict], dict] | None = None,
) -> dict:
    proto_val = protocol.get("valence_electrons")
    if proto_val is not None and abs(float(proto_val) - float(valence)) > 1e-6:
        raise ConsumerFailure("reference_failed", f"valence electron count {valence} differs from protocol {proto_val}")

    benchmarks = [b for b in protocol.get("benchmarks", []) if split is None or b.get("split") == split]
    total_cpu, base_cost = 0.0, 0.0
    level_results: list[dict] = []
    measured_per_level: list[dict[str, dict]] = []
    overall_pass = True
    worst_error = None
    max_drift = None

    for lv_idx, lv in enumerate(levels_spec):
        measured: dict[str, dict] = {}
        lv_wall = 0.0
        for b in benchmarks:
            if check_stop:
                check_stop()
            case_dir = level_dir_root / lv["label"] / b["id"]
            case_dir.mkdir(parents=True, exist_ok=True)
            tpl_path = Path(b["input"])
            if not tpl_path.is_absolute():
                tpl_path = inputs_root / b["input"]
            geom = parse_qe_geometry(tpl_path.read_text(encoding="utf-8"), primary_element=element)
            parsed, wall, cpu = run_case(lv, b, geom, case_dir)
            parsed["wall_seconds"] = wall
            measured[b["id"]] = parsed
            lv_wall += wall
            total_cpu += cpu

        measured_per_level.append(measured)
        if lv_idx == 0:
            base_cost = lv_wall
        lv_pass, lv_cases, lv_err = score_case_measurements(protocol, measured, split=split)
        if not lv_pass:
            overall_pass = False
        if lv_err is not None:
            worst_error = lv_err

        from_prev = None
        from_base = None
        if lv_idx > 0:
            dp_ok, dp_val, dp_chg = measure_level_drift(protocol, measured_per_level[lv_idx - 1], measured, split=split)
            db_ok, db_val, db_chg = measure_level_drift(protocol, measured_per_level[0], measured, split=split)
            from_prev = {"passes": dp_ok, "worst_normalized_change": dp_val, "changes": dp_chg}
            from_base = {"passes": db_ok, "worst_normalized_change": db_val, "changes": db_chg}
            max_drift = max(max_drift or 0.0, dp_val, db_val)
            if not (dp_ok and db_ok):
                overall_pass = False

        row = {
            "label": lv["label"],
            **(extra_level_fields(lv) if extra_level_fields else {}),
            "wall_seconds": lv_wall,
            "assessment": {"cases": lv_cases, "passes": lv_pass, "worst_normalized_error": lv_err},
            "from_previous": from_prev,
            "from_base": from_base,
        }
        level_results.append(row)

    failure_stage = None
    failure_reason = None
    conv_ok = all(
        (r["from_previous"]["passes"] if r["from_previous"] else True)
        and (r["from_base"]["passes"] if r["from_base"] else True)
        for r in level_results
    )
    fraction = float((protocol.get("convergence") or {}).get("tolerance_fraction", 0.1))
    scaled_drift = (max_drift or 0.0) * fraction if max_drift is not None else None
    if not overall_pass:
        failure_stage = "unconverged_numerical_drift" if not conv_ok else "reference_failed"
        failure_reason = (
            f"{consumer.upper()} convergence drift {max_drift:.4f} exceeded tolerance"
            if not conv_ok
            else f"{consumer.upper()} error {worst_error:.4f} exceeded reference tolerance"
        )

    return normalize_result(
        consumer=consumer,
        fmt=fmt,
        resolved=conv_ok,
        passes=overall_pass,
        error=worst_error,
        worst_normalized_error=worst_error,
        drift=scaled_drift,
        levels=level_results,
        cost_seconds=base_cost,
        cpu_seconds=total_cpu,
        valence_electrons=valence,
        artifact_sha256=artifact_sha256,
        solver_sha256=solver_sha256,
        failure_stage=failure_stage,
        failure_reason=failure_reason,
        cases=level_results[0]["assessment"]["cases"] if level_results else [],
        convergence={
            "passes": conv_ok,
            "levels": level_results,
        },
    )


# ---------------------------------------------------------------------------
# Backend evaluators: ABINIT (.cpi / .gth), CP2K (.gth), OpenMX (.vps)
# ---------------------------------------------------------------------------

def _abinit_input_text(
    geom: dict,
    *,
    species_pseudos: list[tuple[int, str]],
    ixc: int,
    ecut_ry: float,
    k_mesh: list[int],
) -> str:
    ecut_ha = float(ecut_ry) * 0.5
    rprim_lines = "\n".join(f"  {row[0]:.12f} {row[1]:.12f} {row[2]:.12f}" for row in geom["cell_bohr"])
    xred_lines = "\n".join(f"  {row[0]:.12f} {row[1]:.12f} {row[2]:.12f}" for row in geom["xred"])
    typat_str = " ".join(str(t) for t in geom["typat"]) if geom["typat"] else "1"
    shift = geom.get("k_shift") or [0, 0, 0]
    pseudos_str = '"' + ", ".join(name for _, name in species_pseudos) + '"'
    znucl_str = " ".join(str(z) for z, _ in species_pseudos)
    lines = [
        f"pseudos {pseudos_str}",
        f"ixc {ixc}",
        "acell 1.0 1.0 1.0 bohr",
        f"rprim\n{rprim_lines}",
        f"natom {geom['nat']}",
        f"ntypat {len(species_pseudos)}",
        f"znucl {znucl_str}",
        f"typat {typat_str}",
        f"xred\n{xred_lines}",
        f"ecut {ecut_ha:.6f}",
        f"ngkpt {k_mesh[0]} {k_mesh[1]} {k_mesh[2]}",
        "nshiftk 1",
        f"shiftk {shift[0]} {shift[1]} {shift[2]}",
    ]
    if geom.get("occupations") == "smearing":
        lines.append(f"occopt 3\ntsmear {float(geom.get('degauss_ry', 0.005)) * 0.5:.8f}")
    if geom.get("nspin", 1) > 1:
        lines.append(f"nsppol {geom['nspin']}")
    lines.extend(["tolvrs 1.0d-10", "nstep 120", "prtden 0", "prtwf 0"])
    return "\n".join(lines) + "\n"


def _parse_abinit_abo(abo_text: str, *, nat: int, require_forces: bool, require_stress: bool) -> dict:
    if not re.search(r"(converged\.|iterations are completed or convergence reached)", abo_text, re.IGNORECASE):
        raise ConsumerFailure("consumer_failed", "ABINIT SCF did not reach convergence")
    energies = re.findall(r"^\s*etotal\s+([-+0-9.EeDd]+)", abo_text, re.MULTILINE)
    if not energies:
        raise ConsumerFailure("consumer_failed", "ABINIT output omitted etotal")
    etotal_ha = _fortran_float(energies[-1])

    forces_ry: list[list[float]] = []
    if require_forces:
        m = re.search(r"^\s*fcart\s+((?:[-+0-9.EeDd]+\s*)+)", abo_text, re.MULTILINE)
        if not m:
            raise ConsumerFailure("consumer_failed", "ABINIT output omitted fcart forces")
        nums: list[float] = []
        for idx, line in enumerate(abo_text[m.start():].splitlines()):
            toks = line.split()[1:] if idx == 0 else line.split()
            if idx > 0 and toks and not re.match(r"^[-+0-9.]", toks[0]):
                break
            nums.extend(_fortran_float(x) * HA_TO_RY for x in toks)
            if len(nums) >= 3 * nat:
                break
        if len(nums) < 3 * nat:
            raise ConsumerFailure("consumer_failed", "incomplete ABINIT fcart force array")
        forces_ry = [nums[3 * a:3 * a + 3] for a in range(nat)]

    stress_kbar: list[list[float]] = []
    if require_stress:
        m = re.search(r"^\s*strten\s+(.+)", abo_text, re.MULTILINE)
        if not m:
            raise ConsumerFailure("consumer_failed", "ABINIT output omitted strten stress tensor")
        vals: list[float] = []
        for line in abo_text[m.start():].splitlines()[:3]:
            toks = line.split()
            if toks and toks[0].lower() == "strten":
                toks = toks[1:]
            vals.extend(_fortran_float(x) * HA_BOHR3_TO_KBAR for x in toks)
            if len(vals) >= 6:
                break
        if len(vals) < 6:
            raise ConsumerFailure("consumer_failed", "incomplete ABINIT strten stress vector")
        sxx, syy, szz, syz, sxz, sxy = vals[:6]
        stress_kbar = [[-sxx, -sxy, -sxz], [-sxy, -syy, -syz], [-sxz, -syz, -szz]]

    return {"energy_Ry": etotal_ha * HA_TO_RY, "forces_Ry_bohr": forces_ry, "stress_kbar": stress_kbar, "nat": nat}


def _stage_abinit_species(
    geom: dict,
    *,
    primary_element: str,
    primary_pseudo: Path,
    primary_z: int,
    fixed_artifacts: dict[str, Path] | None,
    xc: str,
    rel: str,
    conv_dir: Path,
    case_dir: Path,
) -> list[tuple[int, str]]:
    """Copy converted ABINIT pseudos into case_dir matching geom['species_symbols'] order."""
    species_list: list[tuple[int, str]] = []
    symbols = geom["species_symbols"] or [primary_element]
    fixed = {k: Path(v) for k, v in (fixed_artifacts or {}).items()}
    for sym in symbols:
        if sym == primary_element:
            dest = case_dir / primary_pseudo.name
            dest.write_text(primary_pseudo.read_text(encoding="utf-8"), encoding="utf-8")
            species_list.append((primary_z, primary_pseudo.name))
            continue
        if sym not in fixed or not fixed[sym].is_file():
            raise ConsumerFailure("scope_incompatible", f"missing non-UPF fixed pseudo for compound species {sym!r}")
        src = fixed[sym]
        info = element_info(sym)
        if src.suffix.lower() == ".cpi":
            staged = conv_dir / f"{sym}.fixed.fhi"
            if not staged.is_file():
                cpi_to_abinit_format6(src, staged, symbol=sym, xc=xc)
            name = staged.name
            (case_dir / name).write_text(staged.read_text(encoding="utf-8"), encoding="utf-8")
        elif src.suffix.lower() == ".gth":
            staged = conv_dir / f"{sym}.fixed.psp10"
            if not staged.is_file():
                gth_to_abinit_format10(src, staged, symbol=sym, xc=xc, rel=rel)
            name = staged.name
            (case_dir / name).write_text(staged.read_text(encoding="utf-8"), encoding="utf-8")
        else:
            name = f"{sym}.fixed{src.suffix}"
            (case_dir / name).write_text(src.read_text(encoding="utf-8"), encoding="utf-8")
        species_list.append((int(info["z"]), name))
    return species_list


def evaluate_abinit_protocol(
    artifact_path: Path,
    *,
    fmt: str,
    protocol: dict,
    output_dir: Path,
    element: str,
    xc: str,
    rel: str,
    solver: str | Path | None = None,
    env: dict[str, str] | None = None,
    project_dir: Path | None = None,
    fixed_artifacts: dict[str, Path] | None = None,
    split: str | None = None,
    timeout: int = 1800,
    check_stop=None,
) -> dict:
    """Evaluate a .cpi or scalar .gth artifact using ABINIT under the shared consumer contract."""
    run_env = dict(env or os.environ)
    art_sha = file_sha256(artifact_path) if artifact_path.is_file() else None
    solver_sha = None
    valence = None
    try:
        abinit_bin = resolve_consumer_binary("abinit", solver)
        solver_sha = file_sha256(abinit_bin)
        run_env = _prepare_consumer_env("abinit", abinit_bin, run_env)
        conv_dir = output_dir / "consumer-pseudo"
        if fmt == "cpi":
            abinit_psp = conv_dir / f"{element}.fhi"
            meta = cpi_to_abinit_format6(artifact_path, abinit_psp, symbol=element, xc=xc, project_dir=project_dir)
        elif fmt == "gth":
            abinit_psp = conv_dir / f"{element}.psp10"
            meta = gth_to_abinit_format10(artifact_path, abinit_psp, symbol=element, xc=xc, rel=rel)
        else:
            raise ConsumerFailure("scope_incompatible", f"ABINIT adapter does not accept format {fmt!r}")
        valence = meta["zion"]

        base_ecut = float(_level_setting(protocol, "ecutwfc", 60.0))
        base_k = list(_level_setting(protocol, "base_k_mesh", [4, 4, 4]))
        levels_spec = [{"ecutwfc": base_ecut, "k_mesh": base_k, "label": "base"}]
        conv_cfg = protocol.get("convergence")
        if isinstance(conv_cfg, dict):
            for idx, row in enumerate(conv_cfg.get("levels", []), 1):
                levels_spec.append({
                    "ecutwfc": float(row.get("ecutwfc", base_ecut)),
                    "k_mesh": list(row.get("k_mesh", base_k)),
                    "label": f"level-{idx}",
                })

        inputs_root = Path(protocol.get("_inputs_root") or (project_dir or output_dir))

        def run_case(lv: dict, bench: dict, geom: dict, case_dir: Path) -> tuple[dict, float, float]:
            sp_list = _stage_abinit_species(
                geom,
                primary_element=element,
                primary_pseudo=abinit_psp,
                primary_z=int(meta["zatom"]),
                fixed_artifacts=fixed_artifacts,
                xc=xc,
                rel=rel,
                conv_dir=conv_dir,
                case_dir=case_dir,
            )
            (case_dir / "calc.abi").write_text(
                _abinit_input_text(
                    geom,
                    species_pseudos=sp_list,
                    ixc=int(meta["pspxc"]),
                    ecut_ry=lv["ecutwfc"],
                    k_mesh=lv["k_mesh"],
                ),
                encoding="utf-8",
            )
            rc, _, stderr, wall, cpu = run_consumer_command(
                [str(abinit_bin), "calc.abi"],
                cwd=case_dir,
                timeout=timeout,
                env=run_env,
            )
            abo = case_dir / "calc.abo"
            if rc != 0 or not abo.is_file():
                raise ConsumerFailure("consumer_failed", f"ABINIT failed on {bench['id']} ({lv['label']}): rc={rc} {stderr.strip()[:160]}")
            tol = bench.get("tolerances", {})
            parsed = _parse_abinit_abo(
                abo.read_text(encoding="utf-8", errors="replace"),
                nat=geom["nat"],
                require_forces="force_max_Ry_bohr" in tol,
                require_stress="stress_max_kbar" in tol,
            )
            return parsed, wall, cpu

        return _evaluate_levels_with_runner(
            consumer="abinit",
            fmt=fmt,
            protocol=protocol,
            levels_spec=levels_spec,
            inputs_root=inputs_root,
            element=element,
            valence=valence,
            artifact_sha256=art_sha,
            solver_sha256=solver_sha,
            split=split,
            check_stop=check_stop,
            run_case=run_case,
            level_dir_root=output_dir,
            extra_level_fields=lambda lv: {"ecutwfc": lv["ecutwfc"], "k_mesh": lv["k_mesh"]},
        )
    except ConsumerFailure as exc:
        return normalize_result(
            consumer="abinit",
            fmt=fmt,
            resolved=False,
            passes=False,
            valence_electrons=valence,
            artifact_sha256=art_sha,
            solver_sha256=solver_sha,
            failure_stage=exc.stage,
            failure_reason=exc.reason,
        )


def _cp2k_input_text(
    geom: dict,
    *,
    species_labels: dict[str, tuple[str, str]],
    potential_file: str,
    basis_file: str,
    xc: str,
    cutoff_ry: float,
    k_mesh: list[int] | None = None,
    require_forces: bool = False,
    require_stress: bool = False,
) -> str:
    section = CP2K_XC.get(xc.lower())
    if not section:
        raise ConsumerFailure("scope_incompatible", f"CP2K XC section unknown for {xc!r}")
    cell = geom["cell_ang"]
    coord_lines = "\n".join(
        f"      {geom['species_symbols'][geom['typat'][idx] - 1]} {pos[0]:.10f} {pos[1]:.10f} {pos[2]:.10f}"
        for idx, pos in enumerate(geom["cart_ang"])
    )
    kind_blocks = "\n".join(
        f"    &KIND {sym}\n      BASIS_SET {bname}\n      POTENTIAL {plabel}\n    &END KIND"
        for sym, (bname, plabel) in species_labels.items()
    )
    k = list(k_mesh if k_mesh is not None else geom["k_mesh"])
    kpts = f"      &KPOINTS\n        SCHEME MONKHORST-PACK {k[0]} {k[1]} {k[2]}\n      &END KPOINTS" if any(x > 1 for x in k) else ""
    smear_block = ""
    if geom.get("occupations") == "smearing":
        temp_k = max(50.0, float(geom.get("degauss_ry", 0.0045)) * 157887.66)
        smear_block = (
            "\n      ADDED_MOS 8"
            f"\n      &SMEAR ON\n        METHOD FERMI_DIRAC\n        ELECTRONIC_TEMPERATURE {temp_k:.2f}\n      &END SMEAR"
        )
    run_type = "ENERGY_FORCE" if (require_forces or require_stress) else "ENERGY"
    print_level = "MEDIUM" if require_forces else "LOW"
    stress_line = "  STRESS_TENSOR ANALYTICAL" if require_stress else ""
    print_blocks: list[str] = []
    if require_forces:
        print_blocks.append("    &FORCES ON\n    &END FORCES")
    if require_stress:
        print_blocks.append("    &STRESS_TENSOR ON\n    &END STRESS_TENSOR")
    print_section = ("\n  &PRINT\n" + "\n".join(print_blocks) + "\n  &END PRINT") if print_blocks else ""
    return "\n".join(line for line in [
        "&GLOBAL",
        "  PROJECT pf_cp2k",
        f"  RUN_TYPE {run_type}",
        f"  PRINT_LEVEL {print_level}",
        "&END GLOBAL",
        "&FORCE_EVAL",
        "  METHOD Quickstep",
        stress_line,
        "  &DFT",
        f"    BASIS_SET_FILE_NAME {basis_file}",
        f"    POTENTIAL_FILE_NAME {potential_file}",
        f"    &MGRID\n      CUTOFF {cutoff_ry:.2f}\n      REL_CUTOFF 60\n    &END MGRID",
        "    &QS\n      EPS_DEFAULT 1.0E-12\n    &END QS",
        f"    &SCF\n      SCF_GUESS ATOMIC\n      EPS_SCF 1.0E-7\n      MAX_SCF 120{smear_block}\n    &END SCF",
        f"    &XC\n      &XC_FUNCTIONAL {section}\n      &END XC_FUNCTIONAL\n    &END XC",
        kpts,
        "  &END DFT",
        "  &SUBSYS",
        "    &CELL",
        f"      A {cell[0][0]:.10f} {cell[0][1]:.10f} {cell[0][2]:.10f}",
        f"      B {cell[1][0]:.10f} {cell[1][1]:.10f} {cell[1][2]:.10f}",
        f"      C {cell[2][0]:.10f} {cell[2][1]:.10f} {cell[2][2]:.10f}",
        "    &END CELL",
        f"    &COORD\n{coord_lines}\n    &END COORD",
        kind_blocks,
        "  &END SUBSYS" + print_section,
        "&END FORCE_EVAL",
    ] if line).strip() + "\n"


def _parse_cp2k_output(stdout: str, *, nat: int, require_forces: bool, require_stress: bool) -> dict:
    if "SCF run NOT converged" in stdout:
        raise ConsumerFailure("consumer_failed", "CP2K SCF did not converge")
    energies = re.findall(r"ENERGY\|\s+Total FORCE_EVAL[^:\n]*?(?::|\])\s*([-+0-9.Ee]+)", stdout)
    if not energies:
        raise ConsumerFailure("consumer_failed", "CP2K output omitted ENERGY| Total FORCE_EVAL")
    forces_ry: list[list[float]] = []
    if require_forces:
        m_force = re.search(r"ATOMIC FORCES in \[a\.u\.\]\s*\n(?:[^\n]*\n)+", stdout)
        if not m_force:
            raise ConsumerFailure("consumer_failed", "CP2K output omitted ATOMIC FORCES")
        for line in m_force.group(0).splitlines()[2:]:
            toks = line.split()
            if len(toks) >= 6 and toks[0].isdigit():
                forces_ry.append([float(toks[3]) * HA_TO_RY, float(toks[4]) * HA_TO_RY, float(toks[5]) * HA_TO_RY])
                if len(forces_ry) == nat:
                    break
            elif toks and toks[0].upper() == "SUM":
                break
        if len(forces_ry) < nat:
            raise ConsumerFailure("consumer_failed", "incomplete CP2K ATOMIC FORCES block")
    stress_kbar: list[list[float]] = []
    if require_stress:
        m_stress = re.search(r"STRESS\|\s+Analytical stress tensor\s*\[([^\]]+)\]\s*\n([^\n]+\n(?:[^\n]+\n){3})", stdout)
        if not m_stress:
            raise ConsumerFailure("consumer_failed", "CP2K output omitted STRESS| Analytical stress tensor")
        unit = m_stress.group(1).strip().lower()
        scale = 1e-3 if unit == "bar" else (10.0 if unit == "gpa" else (HA_BOHR3_TO_KBAR if "a.u" in unit else 1.0))
        rows = m_stress.group(2).splitlines()[1:4]
        for row in rows:
            toks = row.split()
            if len(toks) >= 5 and toks[0] == "STRESS|":
                stress_kbar.append([float(toks[2]) * scale, float(toks[3]) * scale, float(toks[4]) * scale])
        if len(stress_kbar) != 3:
            raise ConsumerFailure("consumer_failed", "incomplete CP2K analytical stress tensor block")
    return {"energy_Ry": float(energies[-1]) * HA_TO_RY, "forces_Ry_bohr": forces_ry, "stress_kbar": stress_kbar, "nat": nat}


def evaluate_cp2k_protocol(
    gth_path: Path,
    *,
    protocol: dict,
    output_dir: Path,
    element: str,
    xc: str,
    rel: str,
    solver: str | Path | None = None,
    basis_file: str | Path | None = None,
    basis_name: str | None = None,
    env: dict[str, str] | None = None,
    project_dir: Path | None = None,
    fixed_artifacts: dict[str, Path] | None = None,
    split: str | None = None,
    timeout: int = 1800,
    check_stop=None,
) -> dict:
    """Evaluate a native .gth block using CP2K Quickstep when CP2K and BASIS exist."""
    del fixed_artifacts
    run_env = dict(env or os.environ)
    art_sha = file_sha256(gth_path) if gth_path.is_file() else None
    solver_sha = None
    valence = None
    try:
        if rel == "full":
            raise ConsumerFailure("scope_incompatible", "CP2K GTH path does not cover fully relativistic spin-orbit")
        cp2k_bin = resolve_consumer_binary("cp2k", solver)
        solver_sha = file_sha256(cp2k_bin)
        run_env = _prepare_consumer_env("cp2k", cp2k_bin, run_env)
        basis_path = detect_cp2k_basis(basis_file, xc=xc)
        basis_sha = file_sha256(basis_path)
        parsed = parse_gth_block(gth_path, expected_symbol=element)
        valence = parsed["zion"]
        label = parsed["labels"][0] if parsed["labels"] else f"GTH-{xc.upper()}"
        chosen_basis = select_cp2k_basis_name(basis_path, symbol=element, valence=valence, xc=xc, explicit=basis_name)

        base_cut = float(_level_setting(protocol, "ecutrho", 400.0))
        base_k = list(_level_setting(protocol, "base_k_mesh", [4, 4, 4]))
        levels_spec = [{"cutoff": base_cut, "k_mesh": base_k, "label": "base"}]
        conv_cfg = protocol.get("convergence")
        if isinstance(conv_cfg, dict):
            for idx, row in enumerate(conv_cfg.get("levels", []), 1):
                levels_spec.append({
                    "cutoff": float(row.get("ecutrho", base_cut)),
                    "k_mesh": list(row.get("k_mesh", base_k)),
                    "label": f"level-{idx}",
                })

        inputs_root = Path(protocol.get("_inputs_root") or (project_dir or output_dir))

        def run_case(lv: dict, bench: dict, geom: dict, case_dir: Path) -> tuple[dict, float, float]:
            if len(geom["species_symbols"]) > 1:
                raise ConsumerFailure("scope_incompatible", "multi-species CP2K requires combined GTH potential file")
            tol = bench.get("tolerances", {})
            req_f = "force_max_Ry_bohr" in tol
            req_s = "stress_max_kbar" in tol
            local_pot = case_dir / gth_path.name
            local_pot.write_text(gth_path.read_text(encoding="utf-8"), encoding="utf-8")
            (case_dir / "calc.inp").write_text(
                _cp2k_input_text(
                    geom,
                    species_labels={element: (chosen_basis, label)},
                    potential_file=local_pot.name,
                    basis_file=str(basis_path),
                    xc=xc,
                    cutoff_ry=lv["cutoff"],
                    k_mesh=lv["k_mesh"],
                    require_forces=req_f,
                    require_stress=req_s,
                ),
                encoding="utf-8",
            )
            rc, stdout, stderr, wall, cpu = run_consumer_command([str(cp2k_bin), "-i", "calc.inp"], cwd=case_dir, timeout=timeout, env=run_env)
            (case_dir / "calc.out").write_text(stdout, encoding="utf-8")
            if rc != 0:
                raise ConsumerFailure("consumer_failed", f"CP2K exited {rc}: {(stderr or stdout)[-200:]}")
            parsed_out = _parse_cp2k_output(stdout, nat=geom["nat"], require_forces=req_f, require_stress=req_s)
            return parsed_out, wall, cpu

        return _evaluate_levels_with_runner(
            consumer="cp2k",
            fmt="gth",
            protocol=protocol,
            levels_spec=levels_spec,
            inputs_root=inputs_root,
            element=element,
            valence=valence,
            artifact_sha256=art_sha,
            solver_sha256=solver_sha,
            split=split,
            check_stop=check_stop,
            run_case=run_case,
            level_dir_root=output_dir,
            extra_level_fields=lambda lv: {
                "basis": chosen_basis,
                "basis_sha256": basis_sha,
                "cutoff_Ry": lv["cutoff"],
                "k_mesh": lv["k_mesh"],
            },
        )
    except ConsumerFailure as exc:
        return normalize_result(
            consumer="cp2k",
            fmt="gth",
            resolved=False,
            passes=False,
            valence_electrons=valence,
            artifact_sha256=art_sha,
            solver_sha256=solver_sha,
            failure_stage=exc.stage,
            failure_reason=exc.reason,
        )


def _openmx_input_text(
    geom: dict,
    *,
    species_rows: list[tuple[str, str, str, float]],
    xc: str,
    cutoff_ry: float,
    k_mesh: list[int],
    cluster: bool = False,
) -> str:
    omx_xc = OPENMX_XC.get(xc.lower())
    if not omx_xc:
        raise ConsumerFailure("scope_incompatible", f"OpenMX adapter does not support XC {xc!r}")
    val_by_sym = {sym: val for sym, _, _, val in species_rows}
    coords = "\n".join(
        f" {idx + 1} {sym} {pos[0]:.10f} {pos[1]:.10f} {pos[2]:.10f} "
        f"{max(0.5, val_by_sym[sym] * 0.5):.4f} {max(0.5, val_by_sym[sym] * 0.5):.4f}"
        for idx, (sym, pos) in enumerate((geom["species_symbols"][geom["typat"][k] - 1], geom["cart_ang"][k]) for k in range(len(geom["cart_ang"])))
    )
    lines = [
        "System.CurrrentDir ./",
        f"System.Name {species_rows[0][0]}",
        "DATA.PATH ./data",
        "level.of.stdout 2",
        "level.of.fileout 0",
        f"Species.Number {len(species_rows)}",
        "<Definition.of.Atomic.Species",
        *[f" {sym} {bspec} {vstem}" for sym, bspec, vstem, _ in species_rows],
        "Definition.of.Atomic.Species>",
        f"Atoms.Number {geom['nat']}",
        "Atoms.SpeciesAndCoordinates.Unit Ang",
        "<Atoms.SpeciesAndCoordinates",
        coords,
        "Atoms.SpeciesAndCoordinates>",
        "Atoms.UnitVectors.Unit Ang",
        "<Atoms.UnitVectors",
        *[f" {row[0]:.10f} {row[1]:.10f} {row[2]:.10f}" for row in geom["cell_ang"]],
        "Atoms.UnitVectors>",
        f"scf.XcType {omx_xc}",
        f"scf.SpinPolarization {'on' if geom.get('nspin', 1) > 1 else 'off'}",
        f"scf.EigenvalueSolver {'Cluster' if cluster else 'Band'}",
        f"scf.energycutoff {cutoff_ry:.2f}",
        "scf.maxIter 100",
        "scf.criterion 1e-7",
        "scf.Mixing.Type gr-pulay",
        "scf.Init.Mixing.Weight 0.15",
        "scf.Min.Mixing.Weight 0.02",
        "scf.Max.Mixing.Weight 0.4",
        "scf.Mixing.StartPulay 6",
    ]
    if not cluster:
        lines.append(f"scf.Kgrid {k_mesh[0]} {k_mesh[1]} {k_mesh[2]}")
    return "\n".join(lines) + "\n"


def _parse_openmx_output(out_text: str, ene_path: Path | None) -> float:
    if "SCF calculation did not converge" in out_text or "failed in SCF" in out_text:
        raise ConsumerFailure("consumer_failed", "OpenMX SCF did not converge")
    m = re.findall(r"Utot\.\s+([-+0-9.Ee]+)", out_text)
    if m:
        return float(m[-1]) * HA_TO_RY
    if ene_path and ene_path.is_file():
        tokens = ene_path.read_text(encoding="utf-8", errors="replace").split()
        if len(tokens) >= 15:
            return float(tokens[13]) * HA_TO_RY
    raise ConsumerFailure("consumer_failed", "OpenMX output contained no Utot energy")


def evaluate_openmx_protocol(
    vps_path: Path,
    *,
    protocol: dict,
    output_dir: Path,
    element: str,
    xc: str,
    rel: str,
    solver: str | Path | None = None,
    pao_dir: str | Path | None = None,
    basis_name: str | None = None,
    env: dict[str, str] | None = None,
    project_dir: Path | None = None,
    fixed_artifacts: dict[str, Path] | None = None,
    split: str | None = None,
    timeout: int = 1800,
    check_stop=None,
) -> dict:
    """Evaluate an ADPACK .vps artifact in OpenMX with staged PAO and cutoff verification."""
    del rel
    run_env = dict(env or os.environ)
    art_sha = file_sha256(vps_path) if vps_path.is_file() else None
    solver_sha = None
    valence = None
    try:
        meta = inspect_vps(vps_path, expected_symbol=element)
        valence = meta["valence"]
        openmx_bin = resolve_consumer_binary("openmx", solver)
        solver_sha = file_sha256(openmx_bin)
        run_env = _prepare_consumer_env("openmx", openmx_bin, run_env)
        companion_pao = vps_path.with_suffix(".pao")
        if str(pao_dir) == "companion":
            if not companion_pao.is_file():
                raise ConsumerFailure("conversion_failed", f"companion ADPACK .pao file missing next to {vps_path}")
            pao_file = companion_pao
            resolved_pao_dir = companion_pao.parent
            pao_source = "companion"
        else:
            try:
                resolved_pao_dir = resolve_pao_dir(pao_dir)
                pao_file = find_pao_basis(resolved_pao_dir, element, basis_name=basis_name)
                pao_source = "library"
            except ConsumerFailure:
                if pao_dir is None and companion_pao.is_file():
                    pao_file = companion_pao
                    resolved_pao_dir = companion_pao.parent
                    pao_source = "companion"
                else:
                    raise
        pao_sha = file_sha256(pao_file)
        orb_str = parse_pao_orbitals(pao_file)

        # OpenMX's uniform real-space FFT grid exhibits eggbox drift below ~400 Ry (e.g., 2.11 meV/atom at 180-300 Ry
        # on CaSe vs 0.06 meV/atom across 400->450 Ry). Enforce a converged floor unless caller specifies explicit OpenMX settings.
        raw_base = _level_setting(protocol, "openmx_ecutoff", None)
        explicit_omx = raw_base is not None
        base_cut = float(raw_base) if explicit_omx else max(float(_level_setting(protocol, "ecutrho", 400.0)), 400.0)
        base_k = list(_level_setting(protocol, "base_k_mesh", [4, 4, 4]))
        levels_spec = [{"cutoff_Ry": base_cut, "k_mesh": base_k, "label": "base"}]
        conv_cfg = protocol.get("convergence")
        if isinstance(conv_cfg, dict):
            for idx, row in enumerate(conv_cfg.get("levels", []), 1):
                raw_lv = row.get("openmx_ecutoff") if row.get("openmx_ecutoff") is not None else row.get("ecutrho", base_cut + 50.0 * idx)
                lv_cut = float(raw_lv) if explicit_omx or row.get("openmx_ecutoff") is not None else max(float(raw_lv), base_cut + 50.0 * idx)
                levels_spec.append({
                    "cutoff_Ry": lv_cut,
                    "k_mesh": list(row.get("k_mesh", base_k)),
                    "label": f"level-{idx}",
                })

        inputs_root = Path(protocol.get("_inputs_root") or (project_dir or output_dir))
        fixed = {k: Path(v) for k, v in (fixed_artifacts or {}).items()}

        def run_case(lv: dict, bench: dict, geom: dict, case_dir: Path) -> tuple[dict, float, float]:
            del bench
            data_dir = case_dir / "data"
            (data_dir / "VPS").mkdir(parents=True, exist_ok=True)
            (data_dir / "PAO").mkdir(parents=True, exist_ok=True)
            species_rows: list[tuple[str, str, str, float]] = []
            for sym in geom["species_symbols"] or [element]:
                if sym == element:
                    sp_vps, sp_pao, sp_orb, sp_val = vps_path, pao_file, orb_str, valence
                else:
                    if sym not in fixed or not fixed[sym].is_file():
                        raise ConsumerFailure("scope_incompatible", f"missing OpenMX .vps fixed pseudo for {sym!r}")
                    sp_vps = fixed[sym]
                    sp_val = inspect_vps(sp_vps, expected_symbol=sym)["valence"]
                    sp_pao = find_pao_basis(resolved_pao_dir, sym)
                    sp_orb = parse_pao_orbitals(sp_pao)
                (data_dir / "VPS" / sp_vps.name).write_bytes(sp_vps.read_bytes())
                (data_dir / "PAO" / sp_pao.name).write_bytes(sp_pao.read_bytes())
                species_rows.append((sym, f"{sp_pao.stem}-{sp_orb}", sp_vps.stem, sp_val))

            dat_path = case_dir / f"{element}.dat"
            dat_path.write_text(
                _openmx_input_text(
                    geom,
                    species_rows=species_rows,
                    xc=xc,
                    cutoff_ry=lv["cutoff_Ry"],
                    k_mesh=lv["k_mesh"],
                    cluster=all(k == 1 for k in lv["k_mesh"]),
                ),
                encoding="utf-8",
            )
            rc, stdout, stderr, wall, cpu = run_consumer_command(
                [str(openmx_bin), dat_path.name, "-nt", "1"],
                cwd=case_dir,
                timeout=timeout,
                env=run_env,
            )
            if rc != 0:
                raise ConsumerFailure("consumer_failed", f"OpenMX exited {rc}: {(stderr or stdout)[-200:]}")
            out_file = case_dir / f"{element}.out"
            out_body = out_file.read_text(encoding="utf-8", errors="replace") if out_file.is_file() else stdout
            energy_ry = _parse_openmx_output(out_body, case_dir / f"{element}.ene")
            return {"energy_Ry": energy_ry, "nat": geom["nat"]}, wall, cpu

        return _evaluate_levels_with_runner(
            consumer="openmx",
            fmt="openmx",
            protocol=protocol,
            levels_spec=levels_spec,
            inputs_root=inputs_root,
            element=element,
            valence=valence,
            artifact_sha256=art_sha,
            solver_sha256=solver_sha,
            split=split,
            check_stop=check_stop,
            run_case=run_case,
            level_dir_root=output_dir,
            extra_level_fields=lambda lv: {
                "basis": pao_file.stem,
                "pao_source": pao_source,
                "pao_sha256": pao_sha,
                "cutoff_Ry": lv["cutoff_Ry"],
                "k_mesh": lv["k_mesh"],
            },
        )
    except ConsumerFailure as exc:
        return normalize_result(
            consumer="openmx",
            fmt="openmx",
            resolved=False,
            passes=False,
            valence_electrons=valence,
            artifact_sha256=art_sha,
            solver_sha256=solver_sha,
            failure_stage=exc.stage,
            failure_reason=exc.reason,
        )


def assess_native_artifact(
    *,
    fmt: str,
    artifact_path: Path | None,
    protocol: dict,
    output_dir: Path,
    element: str,
    xc: str,
    rel: str,
    consumer: str | None = None,
    solver: str | Path | None = None,
    env: dict[str, str] | None = None,
    project_dir: Path | None = None,
    fixed_artifacts: dict[str, Path] | None = None,
    pao_dir: str | Path | None = None,
    basis_file: str | Path | None = None,
    split: str | None = None,
    timeout: int = 1800,
    check_stop=None,
) -> dict:
    """Dispatch non-UPF native artifacts cleanly through the common DFT consumer contract."""
    chosen = consumer_for_format(fmt, consumer)
    if artifact_path is None or not Path(artifact_path).is_file():
        return normalize_result(
            consumer=chosen,
            fmt=fmt,
            resolved=False,
            passes=False,
            failure_stage="generator_failed",
            failure_reason=f"missing generated artifact ({artifact_path})",
        )
    art = Path(artifact_path)
    if fmt == "cpi":
        if chosen != "abinit":
            return normalize_result(
                consumer=chosen, fmt=fmt, resolved=False, passes=False,
                failure_stage="scope_incompatible",
                failure_reason=f".cpi artifacts require the ABINIT consumer, not {chosen!r}",
            )
        return evaluate_abinit_protocol(
            art, fmt="cpi", protocol=protocol, output_dir=output_dir,
            element=element, xc=xc, rel=rel, solver=solver, env=env,
            project_dir=project_dir, fixed_artifacts=fixed_artifacts,
            split=split, timeout=timeout, check_stop=check_stop,
        )
    if fmt == "gth":
        if chosen == "cp2k":
            return evaluate_cp2k_protocol(
                art, protocol=protocol, output_dir=output_dir,
                element=element, xc=xc, rel=rel, solver=solver, basis_file=basis_file,
                env=env, project_dir=project_dir, fixed_artifacts=fixed_artifacts,
                split=split, timeout=timeout, check_stop=check_stop,
            )
        if chosen == "abinit":
            return evaluate_abinit_protocol(
                art, fmt="gth", protocol=protocol, output_dir=output_dir,
                element=element, xc=xc, rel=rel, solver=solver, env=env,
                project_dir=project_dir, fixed_artifacts=fixed_artifacts,
                split=split, timeout=timeout, check_stop=check_stop,
            )
        return normalize_result(
            consumer=chosen, fmt=fmt, resolved=False, passes=False,
            failure_stage="scope_incompatible",
            failure_reason=f".gth artifacts require abinit or cp2k, not {chosen!r}",
        )
    if fmt in {"openmx", "vps"}:
        if chosen != "openmx":
            return normalize_result(
                consumer=chosen, fmt="openmx", resolved=False, passes=False,
                failure_stage="scope_incompatible",
                failure_reason=f".vps artifacts require the OpenMX consumer, not {chosen!r}",
            )
        return evaluate_openmx_protocol(
            art, protocol=protocol, output_dir=output_dir,
            element=element, xc=xc, rel=rel, solver=solver, pao_dir=pao_dir,
            env=env, project_dir=project_dir, fixed_artifacts=fixed_artifacts,
            split=split, timeout=timeout, check_stop=check_stop,
        )
    return normalize_result(
        consumer=chosen, fmt=fmt, resolved=False, passes=False,
        failure_stage="scope_incompatible",
        failure_reason=f"unsupported format {fmt!r} for non-UPF consumer adapter",
    )


def main() -> int:
    parser = argparse.ArgumentParser(description="Evaluate native non-UPF pseudopotentials via common DFT consumer adapter")
    parser.add_argument("--format", required=True, choices=["cpi", "gth", "openmx"])
    parser.add_argument("--artifact", required=True, type=Path)
    parser.add_argument("--protocol", required=True, type=Path)
    parser.add_argument("--element", required=True)
    parser.add_argument("--xc", default="pbe")
    parser.add_argument("--rel", default="scalar")
    parser.add_argument("--consumer", default=None)
    parser.add_argument("--solver", default=None)
    parser.add_argument("--project-dir", type=Path, default=None)
    parser.add_argument("--pao-dir", type=Path, default=None)
    parser.add_argument("--basis-file", type=Path, default=None)
    parser.add_argument("--split", default=None)
    parser.add_argument("-o", "--output", required=True, type=Path)
    args = parser.parse_args()

    proto = json.loads(args.protocol.read_text(encoding="utf-8"))
    proto.setdefault("_inputs_root", str(args.protocol.resolve().parent))
    res = assess_native_artifact(
        fmt=args.format,
        artifact_path=args.artifact,
        protocol=proto,
        output_dir=args.output.resolve(),
        element=args.element,
        xc=args.xc,
        rel=args.rel,
        consumer=args.consumer,
        solver=args.solver,
        project_dir=args.project_dir,
        pao_dir=args.pao_dir,
        basis_file=args.basis_file,
        split=args.split,
    )
    args.output.mkdir(parents=True, exist_ok=True)
    (args.output / "consumer-report.json").write_text(json.dumps(res, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(res, indent=2))
    return 0 if res.get("resolved") else 1


if __name__ == "__main__":
    raise SystemExit(main())
