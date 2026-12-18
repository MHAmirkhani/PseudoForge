#!/usr/bin/env python3
"""Birch-Murnaghan EOS fitting and 7-point Delta-factor evaluation parallel to relative-energy metrics."""
from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
import re
import subprocess
import sys
from dataclasses import dataclass, asdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT / "tools") not in sys.path:
    sys.path.insert(0, str(ROOT / "tools"))

import pf_auto_reference as auto_ref  # noqa: E402
import pf_elk_reference as elk_ref  # noqa: E402

EV_A3_TO_GPA = 160.2176634
RY_TO_EV = 13.605693122994
BOHR_TO_ANG = 0.529177210903


@dataclass(frozen=True)
class BirchMurnaghanFit:
    e0_ev_atom: float
    v0_ang3_atom: float
    b0_ev_ang3: float
    b0_gpa: float
    b1: float
    rms_residual_meV_atom: float
    poly_coeffs_x: tuple[float, float, float, float]


def seven_equidistant_volumes(v0_ref_ang3_atom: float) -> list[float]:
    """Return the canonical 7 equidistant volume samples spanning [0.94*V0, 1.06*V0]."""
    if not math.isfinite(v0_ref_ang3_atom) or v0_ref_ang3_atom <= 0:
        raise ValueError(f"reference V0 must be positive finite, got {v0_ref_ang3_atom}")
    return [v0_ref_ang3_atom * (0.94 + 0.02 * i) for i in range(7)]


def _solve_linear(a: list[list[float]], b: list[float]) -> list[float]:
    """Solve dense small square system Ax = b by partial-pivoted Gaussian elimination."""
    n = len(b)
    mat = [list(map(float, row)) + [float(b[i])] for i, row in enumerate(a)]
    for col in range(n):
        piv = max(range(col, n), key=lambda r: abs(mat[r][col]))
        if abs(mat[piv][col]) < 1e-24:
            raise ValueError("singular Birch-Murnaghan normal matrix")
        mat[col], mat[piv] = mat[piv], mat[col]
        div = mat[col][col]
        for j in range(col, n + 1):
            mat[col][j] /= div
        for r in range(n):
            if r == col:
                continue
            factor = mat[r][col]
            if factor != 0.0:
                for j in range(col, n + 1):
                    mat[r][j] -= factor * mat[col][j]
    return [mat[i][n] for i in range(n)]


def fit_birch_murnaghan(volumes_ang3_atom: list[float], energies_ev_atom: list[float]) -> BirchMurnaghanFit:
    """Fit 3rd-order Birch-Murnaghan EOS exactly in x = V^(-2/3) polynomial coordinates."""
    if len(volumes_ang3_atom) != len(energies_ev_atom) or len(volumes_ang3_atom) < 4:
        raise ValueError("Birch-Murnaghan fit requires at least 4 (V, E) pairs of equal length")
    xs = [float(v) ** (-2.0 / 3.0) for v in volumes_ang3_atom]
    ys = [float(e) for e in energies_ev_atom]
    if any(not math.isfinite(x) or x <= 0 for x in xs) or any(not math.isfinite(y) for y in ys):
        raise ValueError("EOS volumes and energies must be positive/finite")

    # Rescale x around its mean to preserve conditioning across small/large volumes.
    xm = sum(xs) / len(xs)
    dxs = [x - xm for x in xs]
    ata = [[0.0] * 4 for _ in range(4)]
    atb = [0.0] * 4
    for dx, y in zip(dxs, ys):
        powers = [1.0, dx, dx * dx, dx * dx * dx]
        for i in range(4):
            atb[i] += powers[i] * y
            for j in range(4):
                ata[i][j] += powers[i] * powers[j]
    s = _solve_linear(ata, atb)
    # Shift back p(x) = s0 + s1(x-xm) + s2(x-xm)^2 + s3(x-xm)^3 = c0 + c1 x + c2 x^2 + c3 x^3.
    c0 = s[0] - s[1] * xm + s[2] * xm * xm - s[3] * xm ** 3
    c1 = s[1] - 2.0 * s[2] * xm + 3.0 * s[3] * xm * xm
    c2 = s[2] - 3.0 * s[3] * xm
    c3 = s[3]

    disc = c2 * c2 - 3.0 * c1 * c3
    if disc <= 0:
        raise ValueError("Birch-Murnaghan polynomial has no real minimum")
    sq = math.sqrt(disc)
    denom = c2 + sq
    if denom <= 0 or c1 >= 0 and c2 <= 0:
        # Handle extreme negative curvature cleanly
        raise ValueError("Birch-Murnaghan fit curvature is non-positive at extremum")
    x0 = -c1 / denom
    if x0 <= 0:
        raise ValueError(f"fitted equilibrium V0 is non-positive (x0={x0})")
    v0 = x0 ** (-1.5)
    e0 = c0 + x0 * (c1 + x0 * (c2 + x0 * c3))
    b0 = (8.0 / 9.0) * (x0 ** 3.5) * sq
    b1 = 4.0 + (16.0 * c3 * (x0 ** 3)) / (9.0 * v0 * b0)

    resid_sq = sum((y - (c0 + x * (c1 + x * (c2 + x * c3)))) ** 2 for x, y in zip(xs, ys))
    rms_mev = math.sqrt(resid_sq / len(xs)) * 1000.0
    return BirchMurnaghanFit(
        e0_ev_atom=e0,
        v0_ang3_atom=v0,
        b0_ev_ang3=b0,
        b0_gpa=b0 * EV_A3_TO_GPA,
        b1=b1,
        rms_residual_meV_atom=rms_mev,
        poly_coeffs_x=(c0, c1, c2, c3),
    )


def birch_murnaghan_shifted_ev(volume_ang3_atom: float, fit: BirchMurnaghanFit) -> float:
    """Evaluate E_BM(V) - E0 in eV/atom from fitted V0, B0, B1."""
    eta = (fit.v0_ang3_atom / volume_ang3_atom) ** (2.0 / 3.0)
    strain = eta - 1.0
    return (9.0 * fit.v0_ang3_atom * fit.b0_ev_ang3 / 16.0) * (
        fit.b1 * (strain ** 3) + (6.0 - 4.0 * eta) * (strain ** 2)
    )


def compute_delta_factor(
    ref_fit: BirchMurnaghanFit,
    cand_fit: BirchMurnaghanFit,
    *,
    v0_interval_ref: float | None = None,
    n_intervals: int = 200,
) -> float:
    """Compute Delta in meV/atom over [0.94*V0_ref, 1.06*V0_ref] via composite Simpson quadrature."""
    v0_ref = float(v0_interval_ref if v0_interval_ref is not None else ref_fit.v0_ang3_atom)
    v_lo = 0.94 * v0_ref
    v_hi = 1.06 * v0_ref
    n = n_intervals if n_intervals % 2 == 0 else n_intervals + 1
    h = (v_hi - v_lo) / n

    def integrand(v: float) -> float:
        diff = birch_murnaghan_shifted_ev(v, ref_fit) - birch_murnaghan_shifted_ev(v, cand_fit)
        return diff * diff

    total = integrand(v_lo) + integrand(v_hi)
    for k in range(1, n):
        weight = 4.0 if k % 2 == 1 else 2.0
        total += weight * integrand(v_lo + k * h)
    integral = total * h / 3.0
    mean_sq = integral / (v_hi - v_lo)
    return math.sqrt(max(0.0, mean_sq)) * 1000.0


def _cubic_spec(phase: str) -> tuple[str, int, int, int, tuple[tuple[float, float, float], ...]]:
    """Unpack auto_ref.CUBIC cleanly: (acwf_name, ibrav, nat, nconv_cells, positions)."""
    acwf_name, ibrav, nconv, positions = auto_ref.CUBIC[phase.lower()]
    return acwf_name, ibrav, len(positions), nconv, positions


def acwf_reference_fit(element: str, phase: str, source: str = "AE-average", refs_dir: Path | None = None) -> BirchMurnaghanFit:
    """Load an exact ACWF Birch-Murnaghan reference fit (AE-average, fleur, or wien2k)."""
    if refs_dir is not None and source != "AE-average":
        cand_map = {
            "fleur": refs_dir / "results-unaries-verification-PBE-v1-fleur.json",
            "wien2k": refs_dir / "results-unaries-verification-PBE-v1-wien2k-dk_0.06.json",
        }
        data = json.loads(cand_map[source].read_text(encoding="utf-8"))
    else:
        data = auto_ref.fetch_reference(None)
    ph_name, _, nat, _, _ = _cubic_spec(phase)
    key = f"{element.capitalize()}-X/{ph_name}"
    entry = data["BM_fit_data"].get(key)
    if not entry:
        raise ValueError(f"missing ACWF BM fit for {key}")
    v0 = float(entry["min_volume"]) / nat
    b0 = float(entry["bulk_modulus_ev_ang3"])
    b1 = float(entry["bulk_deriv"])
    return BirchMurnaghanFit(
        e0_ev_atom=float(entry.get("E0", 0.0)) / nat,
        v0_ang3_atom=v0,
        b0_ev_ang3=b0,
        b0_gpa=b0 * EV_A3_TO_GPA,
        b1=b1,
        rms_residual_meV_atom=math.sqrt(max(0.0, float(entry.get("residuals", 0.0)))) * 1000.0 / nat,
        poly_coeffs_x=(0.0, 0.0, 0.0, 0.0),
    )


def acwf_delta_uncertainty(element: str, phase: str, refs_dir: Path) -> dict:
    """Measure ACWF cross-code reference uncertainty as Delta(FLEUR, WIEN2k) in meV/atom."""
    fleur = acwf_reference_fit(element, phase, source="fleur", refs_dir=refs_dir)
    wien = acwf_reference_fit(element, phase, source="wien2k", refs_dir=refs_dir)
    ae = acwf_reference_fit(element, phase, source="AE-average")
    return {
        "delta_fleur_vs_wien2k_meV_atom": compute_delta_factor(fleur, wien, v0_interval_ref=ae.v0_ang3_atom),
        "delta_fleur_vs_ae_meV_atom": compute_delta_factor(ae, fleur, v0_interval_ref=ae.v0_ang3_atom),
        "delta_wien2k_vs_ae_meV_atom": compute_delta_factor(ae, wien, v0_interval_ref=ae.v0_ang3_atom),
    }


def _lattice_bohr_from_volume(phase: str, vol_ang3_per_atom: float) -> tuple[int, float, tuple[tuple[float, float, float], ...]]:
    _, ibrav, nat, nconv, positions = _cubic_spec(phase)
    a_ang = (vol_ang3_per_atom * nat * nconv) ** (1.0 / 3.0)
    return ibrav, a_ang / BOHR_TO_ANG, positions


def _atomic_mass(element: str) -> float:
    table = {
        "H": 1.008, "He": 4.0026, "Li": 6.94, "Be": 9.0122, "B": 10.81, "C": 12.011,
        "N": 14.007, "O": 15.999, "F": 18.998, "Na": 22.990, "Mg": 24.305, "Al": 26.982,
        "Si": 28.085, "P": 30.974, "S": 32.06, "Cl": 35.45, "K": 39.098, "Ca": 40.078,
        "Sc": 44.956, "Ti": 47.867, "V": 50.942, "Cr": 51.996, "Mn": 54.938, "Fe": 55.845,
        "Co": 58.933, "Ni": 58.693, "Cu": 63.546, "Zn": 65.38, "Ga": 69.723, "Ge": 72.630,
        "As": 74.922, "Se": 78.971, "Br": 79.904, "Rb": 85.468, "Sr": 87.62, "Y": 88.906,
        "Zr": 91.224, "Nb": 92.906, "Mo": 95.95, "Pd": 106.42, "Ag": 107.87, "Cd": 112.41,
        "In": 114.82, "Sn": 118.71, "Sb": 121.76, "Te": 127.60, "Cs": 132.91, "Ba": 137.33,
        "Pt": 195.08, "Au": 196.97, "Pb": 207.2, "Bi": 208.98,
    }
    return table.get(element.capitalize(), 50.0)


def build_qe_eos_input(
    element: str,
    phase: str,
    vol_ang3_per_atom: float,
    *,
    upf_name: str,
    pseudo_dir: Path,
    outdir: Path,
    ecutwfc: float,
    ecutrho: float,
    k_mesh: list[int],
    metallic: bool = True,
    noncolin: bool = False,
) -> str:
    _, _, nat, _, positions = _cubic_spec(phase)
    ibrav, a_bohr, _ = _lattice_bohr_from_volume(phase, vol_ang3_per_atom)
    occ = "  occupations = 'smearing', smearing = 'fd', degauss = 0.0045,\n" if metallic else ""
    spin_lines = "  noncolin = .true., lspinorb = .true.,\n" if noncolin else ""
    coords = "\n".join(f" {element} {x:.6f} {y:.6f} {z:.6f}" for x, y, z in positions)
    return (
        "&CONTROL\n"
        "  calculation = 'scf',\n"
        f"  pseudo_dir = '{pseudo_dir}',\n"
        f"  outdir = '{outdir}',\n"
        "  prefix = 'eos',\n"
        "  disk_io = 'none',\n"
        "/\n"
        "&SYSTEM\n"
        f"  ibrav = {ibrav}, celldm(1) = {a_bohr:.8f}, nat = {nat}, ntyp = 1,\n"
        f"  ecutwfc = {ecutwfc:.2f}, ecutrho = {ecutrho:.2f},\n"
        f"{occ}{spin_lines}"
        "/\n"
        "&ELECTRONS\n"
        "  conv_thr = 1.0d-10,\n"
        "  mixing_beta = 0.3,\n"
        "/\n"
        "ATOMIC_SPECIES\n"
        f" {element} {_atomic_mass(element):.4f} {upf_name}\n"
        "ATOMIC_POSITIONS alat\n"
        f"{coords}\n"
        "K_POINTS automatic\n"
        f" {k_mesh[0]} {k_mesh[1]} {k_mesh[2]} 0 0 0\n"
    )


def evaluate_qe_7point_eos(
    upf_path: Path,
    *,
    element: str,
    phase: str,
    v0_ref_ang3_atom: float,
    pw_bin: Path,
    work_dir: Path,
    ecutwfc: float,
    ecutrho: float,
    k_mesh: list[int],
    metallic: bool = True,
    noncolin: bool = False,
    env: dict[str, str] | None = None,
    point_workers: int = 1,
) -> dict:
    """Evaluate 7 equidistant volumes [0.94..1.06]*V0_ref in pw.x and return fit + receipt."""
    volumes = seven_equidistant_volumes(v0_ref_ang3_atom)
    _, _, nat, _, _ = _cubic_spec(phase)
    run_env = dict(os.environ if env is None else env)
    run_env.setdefault("OMP_NUM_THREADS", "1")
    run_env.setdefault("OPENBLAS_NUM_THREADS", "1")
    run_env.setdefault("MKL_NUM_THREADS", "1")
    run_env.setdefault("OMPI_MCA_btl", "^uct")

    work_dir.mkdir(parents=True, exist_ok=True)
    pdir = work_dir / "pseudos"
    pdir.mkdir(exist_ok=True)
    local_upf = pdir / upf_path.name
    local_upf.write_bytes(upf_path.read_bytes())
    upf_sha = hashlib.sha256(local_upf.read_bytes()).hexdigest()

    def _qe_point(item: tuple[int, float]) -> dict:
        idx, vol = item
        cdir = work_dir / f"v_{idx:02d}"
        cdir.mkdir(exist_ok=True)
        inp = build_qe_eos_input(
            element, phase, vol,
            upf_name=upf_path.name, pseudo_dir=pdir, outdir=cdir / "tmp",
            ecutwfc=ecutwfc, ecutrho=ecutrho, k_mesh=k_mesh,
            metallic=metallic, noncolin=noncolin,
        )
        pwin = cdir / "pw.in"
        pwout = cdir / "pw.out"
        matches = None
        if pwin.is_file() and pwout.is_file() and pwin.read_text(encoding="utf-8", errors="replace") == inp:
            out_text = pwout.read_text(encoding="utf-8", errors="replace")
            if "JOB DONE." in out_text:
                cand_matches = re.findall(r"!\s+total energy\s+=\s+([-+0-9.Ee]+)\s+Ry", out_text)
                if cand_matches:
                    matches = cand_matches
        if matches is None:
            pwin.write_text(inp, encoding="utf-8")
            proc = subprocess.run([str(pw_bin)], input=inp, cwd=cdir, env=run_env, text=True, capture_output=True, check=False)
            pwout.write_text(proc.stdout + proc.stderr, encoding="utf-8")
            if proc.returncode != 0 or "JOB DONE." not in proc.stdout:
                raise RuntimeError(f"QE failed at V={vol:.6f} ({cdir / 'pw.out'})")
            matches = re.findall(r"!\s+total energy\s+=\s+([-+0-9.Ee]+)\s+Ry", proc.stdout)
            if not matches:
                raise RuntimeError(f"Missing QE total energy at {cdir / 'pw.out'}")
        tmp_dir = cdir / "tmp"
        if tmp_dir.exists():
            import shutil
            shutil.rmtree(tmp_dir, ignore_errors=True)
        e_ev_atom = float(matches[-1]) * RY_TO_EV / nat
        return {"volume_ang3_atom": vol, "energy_eV_atom": e_ev_atom}

    if point_workers > 1:
        import concurrent.futures
        with concurrent.futures.ThreadPoolExecutor(max_workers=point_workers) as ex:
            points = list(ex.map(_qe_point, enumerate(volumes)))
    else:
        points = [_qe_point(item) for item in enumerate(volumes)]

    fit = fit_birch_murnaghan([p["volume_ang3_atom"] for p in points], [p["energy_eV_atom"] for p in points])
    return {
        "provider": "qe",
        "upf": str(upf_path),
        "upf_sha256": upf_sha,
        "element": element,
        "phase": phase,
        "settings": {"ecutwfc": ecutwfc, "ecutrho": ecutrho, "k_mesh": k_mesh, "metallic": metallic, "noncolin": noncolin},
        "points": points,
        "fit": asdict(fit),
    }


def evaluate_elk_7point_eos(
    *,
    element: str,
    phase: str,
    xc: str,
    rel: str,
    v0_ref_ang3_atom: float,
    elk_bin: Path,
    species_dir: Path,
    work_dir: Path,
    k_mesh: int,
    rgkmax: float = 9.0,
    fine_k_mesh: int | None = None,
    fine_rgkmax: float | None = None,
    point_workers: int = 1,
) -> dict:
    """Evaluate 7 equidistant volumes [0.94..1.06]*V0_ref in converged Elk highq + uncertainty."""
    volumes = seven_equidistant_volumes(v0_ref_ang3_atom)
    _, _, nat, _, _ = _cubic_spec(phase)
    env = dict(os.environ, OMP_NUM_THREADS="1", OPENBLAS_NUM_THREADS="1", MKL_NUM_THREADS="1")
    env.setdefault("OMPI_MCA_btl", "^uct")
    for lib_dir in (
        elk_bin.parent.parent / "lib" / "x86_64-linux-gnu",
        Path.home() / ".cache/pseudoforge/elk-test/root/usr/lib/x86_64-linux-gnu",
    ):
        if lib_dir.is_dir():
            cur = env.get("LD_LIBRARY_PATH", "")
            if str(lib_dir) not in cur.split(":"):
                env["LD_LIBRARY_PATH"] = f"{lib_dir}:{cur}" if cur else str(lib_dir)

    work_dir.mkdir(parents=True, exist_ok=True)
    sp_src = species_dir / f"{element}.in"
    sp_sha = hashlib.sha256(sp_src.read_bytes()).hexdigest()

    def _run_point(cdir: Path, vol_per_atom: float, km: int, rgk: float) -> float:
        cdir.mkdir(parents=True, exist_ok=True)
        txt = elk_ref.elk_input(element, xc, rel, phase, vol_per_atom * nat, km, rgk)
        elk_in = cdir / "elk.in"
        e_ry = None
        if elk_in.is_file() and (cdir / "INFO.OUT").is_file() and not (cdir / "RUNNING").is_file():
            if elk_in.read_text(encoding="utf-8", errors="replace") == txt:
                try:
                    e_ry = elk_ref.energy(cdir)
                except Exception:
                    e_ry = None
        if e_ry is None:
            (cdir / f"{element}.in").write_bytes(sp_src.read_bytes())
            elk_in.write_text(txt, encoding="utf-8")
            proc = subprocess.run([str(elk_bin)], cwd=cdir, env=env, text=True, capture_output=True, check=False)
            (cdir / "elk.log").write_text(proc.stdout + proc.stderr, encoding="utf-8")
            if proc.returncode != 0 or not (cdir / "INFO.OUT").is_file():
                raise RuntimeError(f"Elk failed at {cdir}: rc={proc.returncode}")
            e_ry = elk_ref.energy(cdir)
        for heavy in ("STATE.OUT", "EVECFV.OUT", "EVECSV.OUT", "EVALFV.OUT", "EVALSV.OUT", "OCCSV.OUT", "PMAT.OUT"):
            hp = cdir / heavy
            if hp.is_file():
                hp.unlink()
        return e_ry * RY_TO_EV / nat  # Ry -> eV per atom

    def _run_batch(prefix: str, km: int, rgk: float) -> list[dict]:
        items = [(work_dir / f"{prefix}{idx:02d}", vol, km, rgk) for idx, vol in enumerate(volumes)]
        if point_workers > 1:
            import concurrent.futures
            with concurrent.futures.ThreadPoolExecutor(max_workers=point_workers) as ex:
                energies = list(ex.map(lambda args: _run_point(*args), items))
        else:
            energies = [_run_point(*args) for args in items]
        return [{"volume_ang3_atom": vol, "energy_eV_atom": e} for (_, vol, _, _), e in zip(items, energies)]

    points = _run_batch("v_", k_mesh, rgkmax)
    fit = fit_birch_murnaghan([p["volume_ang3_atom"] for p in points], [p["energy_eV_atom"] for p in points])

    unc = {}
    if fine_k_mesh is not None or fine_rgkmax is not None:
        fk = fine_k_mesh if fine_k_mesh is not None else k_mesh
        fr = fine_rgkmax if fine_rgkmax is not None else rgkmax
        fine_pts = _run_batch("fine_v_", fk, fr)
        fine_fit = fit_birch_murnaghan([p["volume_ang3_atom"] for p in fine_pts], [p["energy_eV_atom"] for p in fine_pts])
        max_rel_drift_mev = max(
            abs((fine_pts[i]["energy_eV_atom"] - fine_pts[3]["energy_eV_atom"]) - (points[i]["energy_eV_atom"] - points[3]["energy_eV_atom"])) * 1000.0
            for i in range(7)
        )
        unc = {
            "fine_k_mesh": fk,
            "fine_rgkmax": fr,
            "delta_base_vs_fine_meV_atom": compute_delta_factor(fine_fit, fit, v0_interval_ref=fine_fit.v0_ang3_atom),
            "max_rel_energy_drift_meV_atom": max_rel_drift_mev,
            "fine_fit": asdict(fine_fit),
            "fine_points": fine_pts,
        }
    return {
        "provider": "elk",
        "species_file": str(sp_src),
        "species_sha256": sp_sha,
        "element": element,
        "phase": phase,
        "xc": xc,
        "relativity": rel,
        "settings": {"k_mesh": k_mesh, "rgkmax": rgkmax, "highq": True, "gmaxvr": 17.0},
        "points": points,
        "fit": asdict(fit),
        "uncertainty": unc,
    }


def _as_bm_fit(obj: BirchMurnaghanFit | dict[str, Any]) -> BirchMurnaghanFit:
    if isinstance(obj, BirchMurnaghanFit):
        return obj
    return BirchMurnaghanFit(
        e0_ev_atom=float(obj["e0_ev_atom"]),
        v0_ang3_atom=float(obj["v0_ang3_atom"]),
        b0_ev_ang3=float(obj["b0_ev_ang3"]),
        b0_gpa=float(obj["b0_gpa"]),
        b1=float(obj["b1"]),
        rms_residual_meV_atom=float(obj.get("rms_residual_meV_atom", 0.0)),
        poly_coeffs_x=tuple(float(v) for v in obj["poly_coeffs_x"]),
    )


def compare_references_separately(
    *,
    elk_fit: BirchMurnaghanFit | dict[str, Any] | None = None,
    acwf_fit: BirchMurnaghanFit | dict[str, Any] | None = None,
    candidate_fit: BirchMurnaghanFit | dict[str, Any] | None = None,
    elk_abs_error_meV_atom: float | None = None,
    acwf_abs_error_meV_atom: float | None = None,
    elk_uncertainty_delta_meV_atom: float | None = None,
    acwf_uncertainty_delta_meV_atom: float | None = None,
    elk_uncertainty_abs_meV_atom: float | None = None,
    acwf_uncertainty_abs_meV_atom: float | None = None,
    delta_agreement_threshold_meV_atom: float = 0.5,
    abs_agreement_threshold_meV_atom: float = 0.5,
    note: str | None = None,
) -> dict[str, Any]:
    """Evaluate a finalist against Elk highq and ACWF separately, never averaging them.

    Applies an explicit |Elk - ACWF| agreement gate on reference-to-reference Delta,
    candidate Delta discrepancy, and candidate absolute-error discrepancy.
    """
    elk_bm = _as_bm_fit(elk_fit) if elk_fit is not None else None
    acwf_bm = _as_bm_fit(acwf_fit) if acwf_fit is not None else None
    cand_bm = _as_bm_fit(candidate_fit) if candidate_fit is not None else None

    elk_delta = (
        round(compute_delta_factor(elk_bm, cand_bm, v0_interval_ref=elk_bm.v0_ang3_atom), 4)
        if elk_bm is not None and cand_bm is not None
        else None
    )
    acwf_delta = (
        round(compute_delta_factor(acwf_bm, cand_bm, v0_interval_ref=acwf_bm.v0_ang3_atom), 4)
        if acwf_bm is not None and cand_bm is not None
        else None
    )
    elk_vs_acwf_delta = (
        round(compute_delta_factor(elk_bm, acwf_bm, v0_interval_ref=elk_bm.v0_ang3_atom), 4)
        if elk_bm is not None and acwf_bm is not None
        else None
    )
    cand_delta_diff = (
        round(abs(elk_delta - acwf_delta), 4)
        if elk_delta is not None and acwf_delta is not None
        else None
    )
    abs_diff = (
        round(abs(float(elk_abs_error_meV_atom) - float(acwf_abs_error_meV_atom)), 4)
        if elk_abs_error_meV_atom is not None and acwf_abs_error_meV_atom is not None
        else None
    )

    flags: list[str] = []
    if elk_vs_acwf_delta is not None and elk_vs_acwf_delta > float(delta_agreement_threshold_meV_atom):
        flags.append(
            f"|Elk_ref - ACWF_ref|_Delta = {elk_vs_acwf_delta:.4f} > {float(delta_agreement_threshold_meV_atom):.4f} meV/atom"
        )
    if cand_delta_diff is not None and cand_delta_diff > float(delta_agreement_threshold_meV_atom):
        flags.append(
            f"|Elk_Delta - ACWF_Delta| = {cand_delta_diff:.4f} > {float(delta_agreement_threshold_meV_atom):.4f} meV/atom"
        )
    if abs_diff is not None and abs_diff > float(abs_agreement_threshold_meV_atom):
        flags.append(
            f"|Elk_abs - ACWF_abs| = {abs_diff:.4f} > {float(abs_agreement_threshold_meV_atom):.4f} meV/atom"
        )

    evaluated_checks = sum(x is not None for x in (elk_vs_acwf_delta, cand_delta_diff, abs_diff))
    gate_status = (
        "FLAGGED_DISAGREEMENT"
        if flags
        else ("AGREE" if evaluated_checks > 0 else "SINGLE_REFERENCE_ONLY")
    )

    return {
        "averaged": False,
        "elk": {
            "available": elk_bm is not None or elk_abs_error_meV_atom is not None,
            "abs_error_meV_atom": round(float(elk_abs_error_meV_atom), 4) if elk_abs_error_meV_atom is not None else None,
            "abs_uncertainty_meV_atom": round(float(elk_uncertainty_abs_meV_atom), 4) if elk_uncertainty_abs_meV_atom is not None else None,
            "delta_meV_atom": elk_delta,
            "delta_uncertainty_meV_atom": round(float(elk_uncertainty_delta_meV_atom), 4) if elk_uncertainty_delta_meV_atom is not None else None,
            "v0_ang3_atom": round(elk_bm.v0_ang3_atom, 5) if elk_bm is not None else None,
            "b0_gpa": round(elk_bm.b0_gpa, 3) if elk_bm is not None else None,
        },
        "acwf": {
            "available": acwf_bm is not None or acwf_abs_error_meV_atom is not None,
            "abs_error_meV_atom": round(float(acwf_abs_error_meV_atom), 4) if acwf_abs_error_meV_atom is not None else None,
            "abs_uncertainty_meV_atom": round(float(acwf_uncertainty_abs_meV_atom), 4) if acwf_uncertainty_abs_meV_atom is not None else None,
            "delta_meV_atom": acwf_delta,
            "delta_uncertainty_meV_atom": round(float(acwf_uncertainty_delta_meV_atom), 4) if acwf_uncertainty_delta_meV_atom is not None else None,
            "v0_ang3_atom": round(acwf_bm.v0_ang3_atom, 5) if acwf_bm is not None else None,
            "b0_gpa": round(acwf_bm.b0_gpa, 3) if acwf_bm is not None else None,
        },
        "agreement_gate": {
            "status": gate_status,
            "flags": flags,
            "delta_threshold_meV_atom": float(delta_agreement_threshold_meV_atom),
            "abs_threshold_meV_atom": float(abs_agreement_threshold_meV_atom),
            "elk_vs_acwf_delta_meV_atom": elk_vs_acwf_delta,
            "candidate_delta_discrepancy_meV_atom": cand_delta_diff,
            "abs_error_discrepancy_meV_atom": abs_diff,
        },
        "note": note,
    }


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--acwf", nargs=2, metavar=("ELEMENT", "PHASE"), help="Print ACWF Birch-Murnaghan reference fit")
    args = ap.parse_args()
    if args.acwf:
        fit = acwf_reference_fit(args.acwf[0], args.acwf[1])
        print(json.dumps(asdict(fit), indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
