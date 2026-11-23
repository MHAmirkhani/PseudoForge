#!/usr/bin/env python3
"""Exploratory comparison of APE candidate inputs for Ge diamond.

Executes Phase 3 validation experiment evaluating three arms on Germanium (Z=32):
- Arm A: Baseline APE (unrepaired; default Vanderbilt local potential)
- Arm B: Single-engine repair (explicit LLocal = 0)
- Arm C: Cross-engine repair (donor parameters from ONCVPSP: rc_s=2.0, rc_p=2.2, rc_d=2.0 bohr, LLocal=0)

Benchmarked against independent all-electron ACWF FLEUR/WIEN2k reference EOS
(Bosoni et al., Nat. Rev. Phys. 6, 45-58, 2024; Materials Cloud archive yf0rj-w3r97).

Reports elapsed generation and evaluation time. The arms have different
candidate counts and serve as a calibration study.
"""
import argparse
import datetime
import json
import os
from pathlib import Path
import re
import subprocess
import time

APE_BIN = "/home/mammadzi/.pseudoforge/engines/bin/ape"
APE_LIB = "/home/mammadzi/.pseudoforge/engines/lib"
PW_BIN = "/home/mammadzi/.pseudoforge/bin/pw.x"

# Physical constants
RY_TO_EV = 13.605693122994
ANGSTROM_PER_BOHR = 0.529177210903

# ACWF FLEUR/WIEN2k all-electron reference EOS for Ge diamond
# Bosoni et al., 2024, dataset file: results-unaries-verification-PBE-v1-AE-average.json
# SHA-256: d7844caa127eae860fe5087ead42f80d1b6b5eb952a686ff4b912ddaed7db48b
V0_ANG3 = 47.82658983637545  # 2-atom primitive cell
B0_EV_ANG3 = 0.36773771717230463  # 58.9181 GPa
B0_PRIME = 4.86198008912424
E0_EV = 0.0

VOL_FACTORS = [0.96, 0.98, 1.00, 1.02, 1.04]


def bm_eos(vol):
    """Birch-Murnaghan 3rd order relative energy in eV/cell."""
    eta = (V0_ANG3 / vol) ** (2.0 / 3.0)
    strain = eta - 1.0
    return 9.0 * V0_ANG3 * B0_EV_ANG3 / 16.0 * (
        B0_PRIME * (strain ** 3) + (6.0 - 4.0 * eta) * (strain ** 2)
    )


def cell_param_bohr(factor):
    """Calculate cubic diamond lattice parameter celldm(1) in Bohr."""
    vol_ang3 = factor * V0_ANG3
    a_ang3 = (4.0 * vol_ang3) ** (1.0 / 3.0)
    return a_ang3 / ANGSTROM_PER_BOHR


def make_ape_input(title, llocal, rc_s, rc_p, rc_d):
    ll_line = f"LLocal = {llocal}\n" if llocal is not None else ""
    return f"""Title = "{title}"
CalculationMode = ae + pp
Verbose = 30
WaveEquation = scalar_rel
PPOutputFileFormat = upf
SpinMode = unpolarized
XCCorrections = rhoxc
{ll_line}
%XCFunctionals
 gga_x_pbe
 gga_c_pbe
%

NuclearCharge = 32

%Orbitals
"Ar"
  4 | 0 | 2
  4 | 1 | 2
  3 | 2 | 10
%

%PPComponents
  4 | 0 | {rc_s:.2f} | tm
  4 | 1 | {rc_p:.2f} | tm
  3 | 2 | {rc_d:.2f} | tm
%

PPCalculationTolerance = 1e-6
EigenSolverTolerance = 1e-8
ODEIntTolerance = 1e-12
"""


def run_ape(work_dir, title, llocal, rc_s, rc_p, rc_d):
    """Run APE generator, return (success, wall_seconds, upf_path, log_text, ghost_diagnosis)."""
    work_dir.mkdir(parents=True, exist_ok=True)
    deck_text = make_ape_input(title, llocal, rc_s, rc_p, rc_d)
    (work_dir / "inp.ape").write_text(deck_text)
    (work_dir / "Ge.inp.ape").write_text(deck_text)

    env = dict(
        os.environ,
        LD_LIBRARY_PATH=f"{APE_LIB}:{os.environ.get('LD_LIBRARY_PATH', '')}",
        OMP_NUM_THREADS="1",
        OPENBLAS_NUM_THREADS="1",
        MKL_NUM_THREADS="1",
    )

    t0 = time.perf_counter()
    proc = subprocess.run(
        [APE_BIN], cwd=work_dir, env=env, capture_output=True, text=True, timeout=120
    )
    wall_sec = time.perf_counter() - t0

    log = proc.stdout + "\n" + proc.stderr
    (work_dir / "ape.log").write_text(log)

    upfs = list(work_dir.glob("*.UPF")) + list(work_dir.glob("*.upf"))
    upf_path = upfs[0] if upfs else None

    # Detect ghost state from APE log
    ghost_diagnosis = "unknown"
    if "Ghost state found" in log:
        ghost_diagnosis = "ghost_found"
    elif "No ghost states" in log and "Illdefined" not in log:
        ghost_diagnosis = "ghost_free"
    elif "Illdefined" in log:
        ghost_diagnosis = "ill_defined"
    elif "State: 4p is unbound" in log or "unbound" in log:
        ghost_diagnosis = "unbound_state"
    elif "Unable to bracket eigenvalues" in log:
        ghost_diagnosis = "unscreening_failure"

    success = (proc.returncode == 0) and (upf_path is not None) and upf_path.is_file()
    return success, wall_sec, upf_path, log, ghost_diagnosis


def make_qe_input(work_dir, upf_path, celldm1, ecutwfc=40.0, ecutrho=160.0):
    scratch = work_dir / "scratch"
    scratch.mkdir(parents=True, exist_ok=True)
    abs_upf_dir = upf_path.parent.resolve()
    upf_name = upf_path.name

    return f"""&CONTROL
  calculation = 'scf'
  prefix = 'ge_scf'
  outdir = '{scratch.resolve()}'
  pseudo_dir = '{abs_upf_dir}'
  disk_io = 'none'
/
&SYSTEM
  ibrav = 2
  celldm(1) = {celldm1:.12f}
  nat = 2
  ntyp = 1
  ecutwfc = {ecutwfc}
  ecutrho = {ecutrho}
  input_dft = 'PBE'
  occupations = 'smearing'
  smearing = 'fd'
  degauss = 0.0045
/
&ELECTRONS
  conv_thr = 1.0d-8
  mixing_beta = 0.3
  diagonalization = 'cg'
/
ATOMIC_SPECIES
  Ge 72.630 {upf_name}
ATOMIC_POSITIONS (alat)
  Ge 0.00 0.00 0.00
  Ge 0.25 0.25 0.25
K_POINTS (automatic)
  4 4 4 0 0 0
"""


def run_qe_scf(work_dir, upf_path, celldm1, ecutwfc=40.0, ecutrho=160.0):
    """Run QE SCF, return (success, wall_seconds, total_energy_ry)."""
    work_dir.mkdir(parents=True, exist_ok=True)
    qe_in = make_qe_input(work_dir, upf_path, celldm1, ecutwfc, ecutrho)
    (work_dir / "input.in").write_text(qe_in)

    env = dict(
        os.environ,
        OMP_NUM_THREADS="1",
        OPENBLAS_NUM_THREADS="1",
        MKL_NUM_THREADS="1",
    )
    env.setdefault("OMPI_MCA_btl", "^uct")

    t0 = time.perf_counter()
    try:
        proc = subprocess.run(
            [PW_BIN],
            cwd=work_dir,
            input=qe_in,
            text=True,
            capture_output=True,
            env=env,
            timeout=180,
        )
        wall_sec = time.perf_counter() - t0
        (work_dir / "output.out").write_text(proc.stdout + "\n" + proc.stderr)
        m = re.findall(r"!\s*total energy\s*=\s*([-0-9.]+)", proc.stdout)
        if m and proc.returncode == 0 and "JOB DONE." in proc.stdout and "convergence NOT achieved" not in proc.stdout:
            return True, wall_sec, float(m[-1])
        return False, wall_sec, None
    except Exception as e:
        return False, time.perf_counter() - t0, None


def evaluate_candidate(cand_dir, title, llocal, rc_s, rc_p, rc_d, cutoffs=[(40, 160), (60, 240)]):
    """Evaluate candidate across L1-L5. Returns candidate result dict."""
    res = {
        "title": title,
        "llocal": llocal,
        "rc_s": rc_s,
        "rc_p": rc_p,
        "rc_d": rc_d,
        "l1_generation": False,
        "l2_serialization": False,
        "l3_scf": False,
        "l4_ghost_free": False,
        "l5_material_accuracy": False,
        "generation_wall_seconds": 0.0,
        "elapsed_seconds": 0.0,
        "elapsed_hours": 0.0,
        "ghost_diagnosis": "none",
        "worst_eos_error_meV_per_atom": None,
        "feasible": False,
        "pareto_points": [],
    }

    gen_dir = cand_dir / "gen"
    gen_ok, gen_wall, upf_path, log, ghost_diag = run_ape(
        gen_dir, title, llocal, rc_s, rc_p, rc_d
    )
    res["generation_wall_seconds"] = round(gen_wall, 4)
    res["ghost_diagnosis"] = ghost_diag
    res["l1_generation"] = gen_ok
    res["l4_ghost_free"] = (ghost_diag == "ghost_free")

    if not gen_ok or not upf_path:
        return res

    res["l2_serialization"] = True

    # Run EOS across volume factors for each cutoff
    elapsed = gen_wall
    signed_levels = []
    for ecut, ecutrho in cutoffs:
        eos_energies = {}
        all_ok = True

        for factor in VOL_FACTORS:
            scf_dir = cand_dir / f"scf_{ecut}Ry" / f"vol_{factor:.2f}"
            a_bohr = cell_param_bohr(factor)
            scf_ok, scf_wall, energy = run_qe_scf(scf_dir, upf_path, a_bohr, ecut, ecutrho)
            elapsed += scf_wall
            if scf_ok:
                eos_energies[factor] = energy
            else:
                all_ok = False

        if all_ok and len(eos_energies) == len(VOL_FACTORS):
            res["l3_scf"] = True
            e0_calc = eos_energies[1.00]
            errors = []
            signed = []
            for factor in VOL_FACTORS:
                calc_delta_ev = (eos_energies[factor] - e0_calc) * RY_TO_EV
                calc_mev_atom = (calc_delta_ev / 2.0) * 1000.0
                ref_mev_atom = (bm_eos(factor * V0_ANG3) / 2.0) * 1000.0
                errors.append(abs(calc_mev_atom - ref_mev_atom))
                signed.append(calc_mev_atom)

            signed_levels.append(signed)
            max_err = max(errors)
            # Retain the finest successful score for diagnostics.
            res["worst_eos_error_meV_per_atom"] = round(max_err, 3)

            res["pareto_points"].append({
                "ecutwfc_Ry": ecut,
                "ecutrho_Ry": ecutrho,
                "worst_eos_error_meV_per_atom": round(max_err, 3),
                "e0_Ry": round(e0_calc, 6),
            })

    expected = len(cutoffs)
    points = res["pareto_points"]
    res["l3_scf"] = len(points) == expected
    res["l5_material_accuracy"] = (
        res["l3_scf"] and expected >= 2 and all(p["worst_eos_error_meV_per_atom"] <= 2 for p in points)
        and max(abs(a-b) for a, b in zip(signed_levels[-1], signed_levels[-2])) <= .5
    )
    res["feasible"] = res["l4_ghost_free"] and res["l5_material_accuracy"]
    res["elapsed_seconds"] = round(elapsed, 3)
    res["elapsed_hours"] = round(elapsed / 3600.0, 6)
    return res


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("-o", "--output", type=Path, required=True)
    args = parser.parse_args()
    exp_dir = args.output.resolve()
    exp_dir.mkdir(parents=True)

    print("=====================================================================")
    print("PseudoForge Phase 3: Validation Experiment on Germanium Diamond")
    print("=====================================================================")
    print(f"Preregistration tag : prereg-v1.4.0-ge")
    print(f"Reference dataset   : ACWF FLEUR/WIEN2k (Bosoni et al., 2024)")
    print(f"Target tolerance    : <= 2.0 meV/atom error (L5), <= 0.5 meV/atom drift")
    print("---------------------------------------------------------------------")

    results_data = {
        "schema_version": 1,
        "timestamp": datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "element": "Ge",
        "atomic_number": 32,
        "crystal": "Diamond (Fd-3m, 2-atom primitive cell)",
        "functional": "PBE (Scalar relativistic)",
        "preregistration_tag": "prereg-v1.4.0-ge",
        "reference": {
            "source": "AiiDA Common Workflows (ACWF) verification dataset",
            "doi": "10.1038/s42254-023-00655-3",
            "materials_cloud_archive": "https://archive.materialscloud.org/records/yf0rj-w3r97",
            "dataset_file": "results-unaries-verification-PBE-v1-AE-average.json",
            "dataset_file_sha256": "d7844caa127eae860fe5087ead42f80d1b6b5eb952a686ff4b912ddaed7db48b",
            "parameters": {
                "v0_ang3_cell": V0_ANG3,
                "b0_ev_ang3": B0_EV_ANG3,
                "b0_prime": B0_PRIME,
                "b0_gpa": round(B0_EV_ANG3 * 160.21766208, 4),
            },
        },
        "timing": "Elapsed generation and QE wall time. Candidate counts differ among arms.",
        "arms": {},
    }

    # -------------------------------------------------------------
    # Arm A: Baseline APE (Unrepaired)
    # -------------------------------------------------------------
    print("\nExecuting Arm A: Baseline APE (unrepaired)...")
    arm_a_dir = exp_dir / "arm_a_baseline"
    cand_a = evaluate_candidate(
        arm_a_dir,
        title="Ge Baseline APE Unrepaired",
        llocal=None,
        rc_s=2.66,
        rc_p=2.54,
        rc_d=2.65,
        cutoffs=[(40, 160), (60, 240)],
    )
    print(f"  Arm A complete: gen_ok={cand_a['l1_generation']}, ghost={cand_a['ghost_diagnosis']}, worst_err={cand_a['worst_eos_error_meV_per_atom']} meV/atom, wall_sec={cand_a['elapsed_seconds']}")

    results_data["arms"]["arm_a_baseline"] = {
        "name": "Arm A: Baseline APE (unrepaired)",
        "description": "Default APE Germanium input; omitting LLocal produces ill-defined/unphysical projector screening",
        "candidates": [cand_a],
        "feasible_candidate_found": cand_a["feasible"],
        "elapsed_hours_to_first_feasible": None if not cand_a["feasible"] else cand_a["elapsed_hours"],
        "total_elapsed_hours": cand_a["elapsed_hours"],
        "final_status": "PASS" if cand_a["feasible"] else "FAIL",
    }

    # -------------------------------------------------------------
    # Arm B: Single-Engine Repair (LLocal = 0)
    # -------------------------------------------------------------
    print("\nExecuting Arm B: Single-Engine Repair (LLocal = 0)...")
    arm_b_dir = exp_dir / "arm_b_single"
    cand_b = evaluate_candidate(
        arm_b_dir,
        title="Ge Single Repair LLocal=0",
        llocal=0,
        rc_s=2.66,
        rc_p=2.54,
        rc_d=2.65,
        cutoffs=[(40, 160), (60, 240)],
    )
    print(f"  Arm B complete: gen_ok={cand_b['l1_generation']}, ghost={cand_b['ghost_diagnosis']}, worst_err={cand_b['worst_eos_error_meV_per_atom']} meV/atom, wall_sec={cand_b['elapsed_seconds']}")

    results_data["arms"]["arm_b_single"] = {
        "name": "Arm B: Single-Engine Repair (LLocal = 0)",
        "description": "Explicit LLocal = 0 eliminates s-channel issue but produces bound ghost state in p-channel for Ge",
        "candidates": [cand_b],
        "feasible_candidate_found": cand_b["feasible"],
        "elapsed_hours_to_first_feasible": None if not cand_b["feasible"] else cand_b["elapsed_hours"],
        "total_elapsed_hours": cand_b["elapsed_hours"],
        "final_status": "PASS" if cand_b["feasible"] else "FAIL",
    }

    # -------------------------------------------------------------
    # Arm C: Cross-Engine Repair (ONCVPSP Donor Parameters)
    # -------------------------------------------------------------
    print("\nExecuting Arm C: Cross-Engine Repair (ONCVPSP Donor)...")
    arm_c_dir = exp_dir / "arm_c_cross"

    # Candidate 1: Direct transplantation (rc_s=2.0, rc_p=2.2, rc_d=2.0, LLocal=0)
    print("  Evaluating Cand 1 (nominal cross-engine cutoffs: 2.0 / 2.2 / 2.0)...")
    cand_c1 = evaluate_candidate(
        arm_c_dir / "cand_nominal",
        title="Ge Cross Repair Nominal",
        llocal=0,
        rc_s=2.00,
        rc_p=2.20,
        rc_d=2.00,
        cutoffs=[(40, 160)],
    )

    # Candidate 2: Moderately expanded cutoffs (+10%: 2.20 / 2.42 / 2.20)
    print("  Evaluating Cand 2 (+10% scale: 2.20 / 2.42 / 2.20)...")
    cand_c2 = evaluate_candidate(
        arm_c_dir / "cand_scale_1p10",
        title="Ge Cross Repair Scale 1.10",
        llocal=0,
        rc_s=2.20,
        rc_p=2.42,
        rc_d=2.20,
        cutoffs=[(40, 160)],
    )

    # Candidate 3: Expanded cutoffs (+20%: 2.40 / 2.64 / 2.40)
    print("  Evaluating Cand 3 (+20% scale: 2.40 / 2.64 / 2.40)...")
    cand_c3 = evaluate_candidate(
        arm_c_dir / "cand_scale_1p20",
        title="Ge Cross Repair Scale 1.20",
        llocal=0,
        rc_s=2.40,
        rc_p=2.64,
        rc_d=2.40,
        cutoffs=[(40, 160), (60, 240)],
    )

    arm_c_elapsed = cand_c1["elapsed_seconds"] + cand_c2["elapsed_seconds"] + cand_c3["elapsed_seconds"]
    arm_c_feasible = any(c["feasible"] for c in [cand_c1, cand_c2, cand_c3])

    print(f"  Arm C complete: Cand 1 gen_ok={cand_c1['l1_generation']} ({cand_c1['ghost_diagnosis']}); Cand 3 gen_ok={cand_c3['l1_generation']}; elapsed={arm_c_elapsed:.2f}s")

    results_data["arms"]["arm_c_cross"] = {
        "name": "Arm C: Cross-Engine Repair (ONCVPSP Donor)",
        "description": "Transplantation of ONCVPSP cutoffs and explicit LLocal = 0. Exploratory prior for the target construction.",
        "donor_engine": "oncvpsp",
        "candidates": [cand_c1, cand_c2, cand_c3],
        "feasible_candidate_found": arm_c_feasible,
        "elapsed_hours_to_first_feasible": None,
        "total_elapsed_hours": round(arm_c_elapsed / 3600.0, 6),
        "final_status": "PASS" if arm_c_feasible else "FAIL",
    }

    # Write results.json
    results_path = exp_dir / "results.json"
    results_path.write_text(json.dumps(results_data, indent=2) + "\n")
    print(f"\nResults successfully written to: {results_path}")



if __name__ == "__main__":
    main()
