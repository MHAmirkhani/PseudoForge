#!/usr/bin/env python3
"""Comparative pseudopotential repair demonstration.

Executes a three-way comparison on Silicon:
1. Baseline: unrepaired APE output (default ghost state in s-channel)
2. Single-engine repair: APE with native parameter tweak (LLocal = 0)
3. Donor-inspired repair: APE with fixed ONCV-style radii (LLocal = 0, rc_s=1.60, rc_p=1.71)

Evaluates all three arms across the L1-L5 evidence ladder:
- L1: Native generation success & runtime
- L2: Valid UPF serialization
- L3: Consumer SCF convergence in Quantum ESPRESSO
- L4: Atomic diagnostics (logarithmic derivatives and ghost states)
- L5: Material accuracy vs independent all-electron reference (Si diamond EOS)
"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import time

RY_TO_EV = 13.605693122994
ANGSTROM_PER_BOHR = 0.529177210903

REFERENCE_SHA256 = "d7844caa127eae860fe5087ead42f80d1b6b5eb952a686ff4b912ddaed7db48b"
ROOT = Path(__file__).resolve().parents[2]


def eos_energy(volume, v0, b0, bp):
    """Third-order Birch-Murnaghan relative energy in eV/cell."""
    eta = (v0 / volume) ** (2.0 / 3.0)
    strain = eta - 1.0
    return 9.0 * v0 * b0 / 16.0 * (
        bp * (strain ** 3) + (6.0 - 4.0 * eta) * (strain ** 2)
    )


def make_ape_input(title, llocal, rc_s, rc_p, hamann=False):
    scheme = "ham" if hamann else "tm"
    ll_line = f"LLocal = {llocal}\n" if llocal is not None else ""
    return f"""Title = "{title}"
CalculationMode = ae + pp
Verbose = 30
WaveEquation = scalar_rel
PPOutputFileFormat = upf
SpinMode = unpolarized

%XCFunctionals
 gga_x_pbe
 gga_c_pbe
%

NuclearCharge = 14

%Orbitals
"Ne"
  3  |  0  |  2
  3  |  1  |  2
%

%PPComponents
  3  |  0  |  {rc_s} | {scheme}
  3  |  1  |  {rc_p} | {scheme}
%

PPCalculationTolerance = 1e-6
EigenSolverTolerance = 1e-8
ODEIntTolerance = 1e-12
{ll_line}"""


def make_qe_input(upf_dir, upf_name, volume, ecutwfc=40, ecutrho=160):
    alat = (4.0 * volume) ** (1.0 / 3.0) / ANGSTROM_PER_BOHR
    abs_upf_dir = Path(upf_dir).resolve()
    return f"""&CONTROL
 calculation='scf', prefix='si_eos', outdir='scratch',
 pseudo_dir='{abs_upf_dir}', disk_io='none'
/
&SYSTEM
 ibrav=2, celldm(1)={alat:.10f}, nat=2, ntyp=1,
 ecutwfc={ecutwfc}, ecutrho={ecutrho},
 occupations='smearing', smearing='fd', degauss=0.0045
/
&ELECTRONS
 conv_thr=1.0d-8, mixing_beta=0.3
/
ATOMIC_SPECIES
 Si 28.0855 {upf_name}
ATOMIC_POSITIONS crystal
 Si 0.00 0.00 0.00
 Si 0.25 0.25 0.25
K_POINTS automatic
 4 4 4 0 0 0
"""


def run_ape_engine(deck_text, work_dir):
    work_dir = Path(work_dir)
    work_dir.mkdir(parents=True, exist_ok=True)
    deck_path = work_dir / "inp.ape"
    deck_path.write_text(deck_text)
    
    engine_bin = Path(os.path.expanduser("~/.pseudoforge/engines/bin/ape"))
    prefix = Path(os.path.expanduser("~/.pseudoforge/engines"))

    t0 = time.perf_counter()
    if engine_bin.exists():
        env = dict(os.environ, OMP_NUM_THREADS="1",
                   LD_LIBRARY_PATH=f"{prefix}/lib:{os.environ.get('LD_LIBRARY_PATH', '')}")
        log_path = work_dir / "ape.log"
        with open(log_path, "w") as log_f:
            res = subprocess.run([str(engine_bin)], cwd=str(work_dir), stdin=subprocess.DEVNULL,
                                 stdout=log_f, stderr=subprocess.STDOUT, env=env, timeout=120)
        dt = time.perf_counter() - t0
        log_content = log_path.read_text(errors="replace")
        upf_candidates = list(work_dir.glob("*.UPF")) + list(work_dir.glob("*.upf"))
        upf_file = upf_candidates[0] if upf_candidates else None
        ghost_free = ("=>  No ghost states" in log_content and "Ghost state found" not in log_content
                      and "Illdefined" not in log_content)
        return {
            "success": res.returncode == 0 and upf_file is not None,
            "seconds": round(dt, 3),
            "upf_path": str(upf_file) if upf_file else None,
            "ghost_free": ghost_free,
            "log": log_content
        }
    raise FileNotFoundError(f"APE binary is required: {engine_bin}")


def normalize_ape_upf(source, destination, converter):
    """Apply the same UPF header and serialization steps as APE generation."""
    staged = destination.with_name("ape-v1.UPF")
    shutil.copyfile(source, staged)
    env = dict(os.environ, UPFCONV_BIN=str(converter))
    env.setdefault("OMPI_MCA_btl", "^uct")
    log = destination.parent.parent / "upfconv.log"
    subprocess.run(["bash", "-c", r'''
        source "$1/lib/core.sh"
        source "$1/lib/upf.sh"
        source "$1/lib/executor.sh"
        upf_v1_set_functional "$2" PBE &&
            exec_upfconv "$2" "$3" "$4" &&
            sed -i -E '0,/relativistic="[^"]*"/s//relativistic="scalar"/' "$3" &&
            upf_validate "$3" >> "$4"
    ''', "ape-upf", str(ROOT), str(staged), str(destination), str(log)],
        env=env, check=True, timeout=330)
    staged.unlink()
    return {"native_upf_sha256": hashlib.sha256(Path(source).read_bytes()).hexdigest(),
            "normalized_upf_sha256": hashlib.sha256(destination.read_bytes()).hexdigest()}


def run_qe_scf(pw_bin, upf_dir, upf_name, volume, work_dir):
    work_dir = Path(work_dir)
    work_dir.mkdir(parents=True, exist_ok=True)
    scratch = (work_dir / "scratch").resolve()
    scratch.mkdir(exist_ok=True)
    
    inp_text = make_qe_input(upf_dir, upf_name, volume)
    inp_file = work_dir / "input.in"
    inp_file.write_text(inp_text)
    
    env = dict(os.environ, OMP_NUM_THREADS="1", OPENBLAS_NUM_THREADS="1", MKL_NUM_THREADS="1")
    env.setdefault("OMPI_MCA_btl", "^uct")
    
    t0 = time.perf_counter()
    res = subprocess.run([str(pw_bin)], input=inp_text.encode(), cwd=str(work_dir), capture_output=True, env=env, timeout=120)
    dt = time.perf_counter() - t0
    
    out_text = res.stdout.decode(errors="replace")
    (work_dir / "output.out").write_bytes(res.stdout + b"\n" + res.stderr)
    energy_ry = None
    for line in out_text.splitlines():
        if "!    total energy" in line:
            parts = line.split("=")
            if len(parts) >= 2:
                try:
                    energy_ry = float(parts[1].replace("Ry", "").strip())
                except ValueError:
                    pass
    
    converged = res.returncode == 0 and energy_ry is not None and "JOB DONE" in out_text
    return {
        "converged": converged,
        "seconds": round(dt, 3),
        "energy_Ry": energy_ry,
        "energy_eV": (energy_ry * RY_TO_EV) if energy_ry else None,
        "output_snippet": "\n".join(out_text.splitlines()[-10:])
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("reference", type=Path, help="pinned ACWF unary all-electron EOS JSON")
    parser.add_argument("-o", "--output", type=Path, required=True,
                        help="output directory for repair demonstration")
    parser.add_argument("--pw", type=str, default=os.environ.get("PW_BIN", str(Path.home() / ".pseudoforge/bin/pw.x")),
                        help="path to Quantum ESPRESSO pw.x")
    parser.add_argument("--upfconv", default=os.environ.get("UPFCONV_BIN"), help="QE upfconv.x executable")
    parser.add_argument("--skip-qe", action="store_true", help="skip material evaluation and report it as unmeasured")
    args = parser.parse_args()

    raw_reference = args.reference.read_bytes()
    if hashlib.sha256(raw_reference).hexdigest() != REFERENCE_SHA256:
        parser.error("reference SHA-256 differs from the pinned ACWF data")
    reference = json.loads(raw_reference)
    key = "Si-X/Diamond"
    if reference["num_atoms_in_sim_cell"][key] != 2:
        parser.error("expected the two-atom silicon reference")
    fit = reference["BM_fit_data"][key]
    v0, b0, bp = (fit[name] for name in ("min_volume", "bulk_modulus_ev_ang3", "bulk_deriv"))
    args.output = args.output.resolve()
    args.output.mkdir(parents=True)
    (args.output / "reference-source.json").write_bytes(raw_reference)

    pw_solver = shutil.which(args.pw) if not args.skip_qe else None
    if not args.skip_qe and not pw_solver:
        parser.error("provide an installed pw.x or use --skip-qe")
    converter = shutil.which(args.upfconv or "upfconv.x")
    if not args.skip_qe and not converter:
        parser.error("provide QE upfconv.x via --upfconv to validate every arm with UPF v2")
    converter = Path(converter).resolve() if converter else None

    # Volume points around equilibrium: 0.96, 0.98, 1.00, 1.02, 1.04
    vol_fractions = [0.96, 0.98, 1.00, 1.02, 1.04]
    volumes = [f * v0 for f in vol_fractions]
    ref_energies = [eos_energy(v, v0, b0, bp) for v in volumes]

    # Arms configuration
    arms_config = [
        {
            "id": "baseline_unrepaired",
            "name": "Baseline (Unrepaired APE)",
            "description": "Default APE Si construction; omitting LLocal produces bound ghost state in s-channel",
            "llocal": None,
            "rc_s": 2.38,
            "rc_p": 3.56,
            "hamann": False,
        },
        {
            "id": "single_engine_repair",
            "name": "Single-Engine Repair",
            "description": "Native APE parameter adjustment setting LLocal = 0 (s-channel local)",
            "llocal": 0,
            "rc_s": 2.38,
            "rc_p": 3.56,
            "hamann": False,
        },
        {
            "id": "cross_engine_repair",
            "name": "Repair with ONCV-Inspired Radii",
            "description": "Fixed ONCV-inspired test radii: LLocal = 0, rc_s = 1.60, rc_p = 1.71 bohr",
            "llocal": 0,
            "rc_s": 1.60,
            "rc_p": 1.71,
            "hamann": False,
        }
    ]

    results = {
        "timestamp": time.strftime("%Y-%m-%d %H:%M:%S"),
        "element": "Si",
        "crystal": "Diamond (FCC 2-atom primitive cell)",
        "functional": "PBE (Scalar relativistic)",
        "reference_source": "ACWF all-electron FLEUR/WIEN2k (Bosoni et al., 2023)",
        "reference_eos": {
            "sha256": REFERENCE_SHA256,
            "v0_ang3": v0,
            "b0_eV_ang3": b0,
            "b0_prime": bp
        },
        "arms": []
    }

    for arm in arms_config:
        arm_dir = args.output / arm["id"]
        arm_dir.mkdir(parents=True, exist_ok=True)
        pseudos_dir = arm_dir / "pseudos"
        pseudos_dir.mkdir(exist_ok=True)

        deck_text = make_ape_input(arm["name"], arm["llocal"], arm["rc_s"], arm["rc_p"], arm["hamann"])
        (arm_dir / "Si.inp.ape").write_text(deck_text)

        # 1. L1 & L2: Native Generation
        gen_result = run_ape_engine(deck_text, arm_dir / "gen")
        upf_dest = pseudos_dir / "Si.pbe-ape.UPF"
        serialization = None
        if gen_result["upf_path"] and Path(gen_result["upf_path"]).exists():
            if converter:
                serialization = normalize_ape_upf(gen_result["upf_path"], upf_dest, converter)
            else:
                shutil.copyfile(gen_result["upf_path"], upf_dest)

        l1_pass = gen_result["success"]
        l2_pass = serialization is not None
        l4_pass = l1_pass and gen_result["ghost_free"]

        # 2. L3 & L5: Consumer SCF and Material Accuracy
        scf_runs = []
        l3_pass = False
        worst_error = None
        measured_errors = []

        if pw_solver and l2_pass:
            l3_pass = True
            for frac, vol, ref_e in zip(vol_fractions, volumes, ref_energies):
                vol_dir = arm_dir / f"scf_{frac:.2f}"
                scf_res = run_qe_scf(pw_solver, pseudos_dir, upf_dest.name, vol, vol_dir)
                scf_runs.append({
                    "fraction": frac,
                    "volume": vol,
                    "converged": scf_res["converged"],
                    "energy_Ry": scf_res["energy_Ry"],
                    "seconds": scf_res["seconds"]
                })
                if not scf_res["converged"]:
                    l3_pass = False

            if l3_pass and len(scf_runs) >= 3:
                e0_candidate = scf_runs[2]["energy_Ry"] * RY_TO_EV  # at frac = 1.00
                for item, ref_e in zip(scf_runs, ref_energies):
                    cand_rel = (item["energy_Ry"] * RY_TO_EV) - e0_candidate
                    # 2 atoms per primitive cell -> meV / atom
                    diff_mev_atom = abs(cand_rel - ref_e) / 2.0 * 1000.0
                    measured_errors.append(diff_mev_atom)
                worst_error = max(measured_errors)
        arm_summary = {
            "id": arm["id"],
            "name": arm["name"],
            "description": arm["description"],
            "scf_runs": scf_runs,
            "parameters": {
                "llocal": arm["llocal"],
                "rc_s": arm["rc_s"],
                "rc_p": arm["rc_p"],
                "scheme": "tm"
            },
            "serialization": serialization,
            "gates": {
                "L1_generation": {"passed": l1_pass, "seconds": gen_result["seconds"]},
                "L2_serialization": {"passed": l2_pass, "format": "UPF v2" if serialization else None},
                "L3_consumer_scf": {"passed": l3_pass, "consumer": "Quantum ESPRESSO pw.x"},
                "L4_atomic_diagnostics": {"passed": l4_pass, "ghost_free": l4_pass},
                "L5_material_accuracy": {
                    "passed": worst_error is not None and worst_error < 2.0,
                    "worst_eos_error_meV_per_atom": round(worst_error, 2) if worst_error is not None else None,
                    "acwf_all_electron_reference": "Bosoni et al. (2023)"
                }
            },
            "status": ("NOT_EVALUATED" if args.skip_qe else "PASS"
                       if l1_pass and l2_pass and l3_pass and l4_pass
                       and worst_error is not None and worst_error < 2.0 else "FAIL")
        }
        results["arms"].append(arm_summary)

    # Save results JSON
    json_path = args.output / "results.json"
    json_path.write_text(json.dumps(results, indent=2))
    print(f"Wrote {json_path}")

    # Emit Markdown table
    md_table = """
# Three-Way Comparative Repair Demonstration: Silicon Diamond

| Arm | Strategy / Donor | L1 (Gen) | L2 (UPF) | L3 (SCF) | L4 (Ghost) | L5 (EOS Error) | Verdict |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- |
"""
    for a in results["arms"]:
        g = a["gates"]
        l1 = f"PASS ({g['L1_generation']['seconds']}s)" if g['L1_generation']['passed'] else "FAIL"
        l2 = "PASS" if g['L2_serialization']['passed'] else "FAIL"
        l3 = "PASS" if g['L3_consumer_scf']['passed'] else "UNMEASURED" if args.skip_qe else "FAIL"
        l4 = "PASS" if g['L4_atomic_diagnostics']['passed'] else "FAIL"
        error = g['L5_material_accuracy']['worst_eos_error_meV_per_atom']
        l5 = f"{error:.2f} meV/atom" if error is not None else "UNMEASURED"
        verdict = a["status"]
        md_table += f"| **{a['name']}** | `{a['parameters']['llocal']}` (rc={a['parameters']['rc_s']}/{a['parameters']['rc_p']}) | {l1} | {l2} | {l3} | {l4} | {l5} | {verdict} |\n"

    md_path = args.output / "comparison_summary.md"
    md_path.write_text(md_table)
    print(md_table)


if __name__ == "__main__":
    main()
