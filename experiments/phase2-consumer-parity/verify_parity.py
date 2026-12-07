#!/usr/bin/env python3
"""Phase 2 end-to-end verification across QE, Elk, ABINIT, CP2K, OpenMX, and PySCF."""

from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import time

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools"))

import pf_consumer as consumer  # noqa: E402
from pf_auto_reference import CUBIC, qe_template  # noqa: E402
import pf_elk_reference as elk_ref  # noqa: E402
from pf_reference_registry import ReferenceRegistry, build_coverage_map  # noqa: E402


def _run(cmd: list[str], *, cwd: Path | None = None, env: dict[str, str] | None = None, timeout: int = 900) -> subprocess.CompletedProcess:
    return subprocess.run(cmd, cwd=cwd or ROOT, env=env, capture_output=True, text=True, timeout=timeout, check=False)


def _generate_stock(element: str, family: str, engine: str, fmt: str, out_dir: Path) -> Path:
    env = dict(os.environ, RUN_LD1_TESTS="0")
    res = _run(
        [
            str(ROOT / "pseudoforge"), "generate",
            "-e", element, "-t", family, "-p", "pseudoforge-auto",
            "--engine", engine, "-x", "pbe", "-r", "scalar",
            "--format", fmt, "-o", str(out_dir),
        ],
        env=env,
        timeout=600,
    )
    if res.returncode != 0:
        raise RuntimeError(f"generation failed for {engine}/{element}/{fmt}: {res.stderr}\n{res.stdout}")
    ext = {"upf": "*.UPF", "cpi": "*.cpi", "gth": "*.gth", "openmx": "*.vps", "openmx-pao": "*.pao"}[fmt]
    files = sorted((out_dir / "pseudos").glob(ext))
    if not files:
        raise RuntimeError(f"no {ext} artifact found in {out_dir / 'pseudos'}")
    return files[0]


def verify_all(work_dir: Path) -> dict:
    work_dir.mkdir(parents=True, exist_ok=True)
    report: dict = {"schema_version": 1, "work_dir": str(work_dir), "stages": {}}

    # 1. Doctor solver discovery + 118-element coverage map
    doc = _run([str(ROOT / "pseudoforge"), "doctor", "--json"])
    doc_records = [json.loads(line) for line in doc.stdout.splitlines() if line.strip()]
    solver_records = [r for r in doc_records if r.get("category") == "solver"]
    cov = build_coverage_map()
    report["stages"]["discovery_and_coverage"] = {
        "doctor_rc": doc.returncode,
        "solvers": solver_records,
        "coverage_total": cov["total_elements"],
        "coverage_supported": cov["supported_elements"],
        "coverage_unsupported": cov["unsupported_elements"],
    }

    # 2. Elk reference: cached reuse + fresh point + import replay + registry verification
    elk_bin = elk_ref.executable()
    elk_sp = elk_ref.species_file(elk_bin, "Si").parent
    # First test persistent cache reuse using unpacked elk-test binary so existing SHA-256 cache hits cleanly
    elk_deb_bin = Path.home() / ".cache/pseudoforge/elk-test/root/usr/bin/elk-lapw"
    elk_use = elk_deb_bin if elk_deb_bin.is_file() else elk_bin
    elk_out = work_dir / "elk-si-cached"
    p_elk = _run([
        sys.executable, str(ROOT / "tools/pf_design.py"),
        "--target", "Si", "--rel", "full", "--reference-only", "--reference-source", "elk",
        "--elk", str(elk_use), "--elk-species", str(elk_sp),
        "--elk-k-mesh", "8", "--elk-fine-k-mesh", "12",
        "-o", str(elk_out),
    ])
    if p_elk.returncode != 0:
        raise RuntimeError(f"Elk reference prep failed: {p_elk.stderr}\n{p_elk.stdout}")
    elk_meta = json.loads((elk_out / "material-inputs/elk/metadata.json").read_text())

    # Replay imported protocol
    imp_out = work_dir / "elk-si-import"
    p_imp = _run([
        sys.executable, str(ROOT / "tools/pf_design.py"),
        "--target", "Si", "--rel", "full", "--reference-only",
        "--material-reference", str(elk_out / "material-inputs/protocol.json"),
        "-o", str(imp_out),
    ])
    if p_imp.returncode != 0:
        raise RuntimeError(f"Elk import replay failed: {p_imp.stderr}")

    # Fresh uncached Elk diamond generation in an isolated cache + registry entry verification
    fresh_cache = work_dir / "elk-fresh-cache" / "elk-v1"
    fresh_cache.mkdir(parents=True, exist_ok=True)
    fresh_reg = ReferenceRegistry(fresh_cache.parent / "registry.json")
    v_eq = elk_meta["volumes_A3_cell"]["diamond"]
    sp_file = elk_sp / "Si.in"
    sp_sha = consumer.file_sha256(sp_file)
    bin_sha = consumer.file_sha256(elk_bin)
    import pf_design as design
    fresh_vals = {}
    fresh_in_hashes = {"Si.in": sp_sha}
    fresh_out_hashes = {}
    fresh_archive = work_dir / "elk-fresh-archive"
    for label, factor in (("eq", 1.0), ("c94", 0.94)):
        src = elk_ref.elk_input("Si", "pbe", "scalar", "diamond", v_eq * factor, 8, 9.0)
        total, entry, reused = elk_ref.point(
            design, fresh_cache, src, elk_bin, sp_file, sp_sha,
            {"binary_sha256": bin_sha, "species_sha256": sp_sha},
            lambda: None, time.monotonic() + 600,
        )
        assert reused is False
        sub = fresh_archive / f"k8-rgk9-{label}"
        shutil.copytree(entry, sub)
        fresh_in_hashes[f"k8-rgk9-{label}/elk.in"] = consumer.file_sha256(sub / "elk.in")
        fresh_out_hashes[f"k8-rgk9-{label}/INFO.OUT"] = consumer.file_sha256(sub / "INFO.OUT")
        fresh_vals[label] = total
    shutil.copyfile(sp_file, fresh_archive / "Si.in")
    reg_row = fresh_reg.register(
        composition="Si", prototype="diamond", volume_or_displacement=f"eq_and_0.94V:{v_eq}",
        xc="pbe", relativity="scalar", spin="unpolarized", prop="relative_energy_Ry_atom",
        method="Elk FP-LAPW", numerical_settings={"mesh": 8, "rgkmax": 9.0},
        provider_version=f"elk:{bin_sha[:12]}", evidence_tier="all_electron_solid_unary",
        license_id="GPL-3.0-or-later", inputs={"volume_A3_cell": v_eq},
        outputs={"deformation_energy_Ry_atom": (fresh_vals["c94"] - fresh_vals["eq"]) / 2.0},
        convergence={"mesh": 8, "rgkmax": 9.0}, uncertainty={"drift_bound_meV_atom": 1.0},
        input_hashes=fresh_in_hashes, output_hashes=fresh_out_hashes,
        domain_note="Fresh uncached Si diamond AE regeneration",
    )
    fresh_entries = fresh_reg.compatible_entries(composition="Si", xc="pbe", relativity="scalar")
    fresh_verified = fresh_reg.verify_entry(reg_row["key"], base_dir=fresh_archive)

    diamond_ref_ry = elk_meta["results"]["diamond"]["points"][-1]["value_Ry_atom"] * 2.0
    report["stages"]["elk_reference"] = {
        "binary_used": str(elk_use),
        "diamond_c94_Ry_2atom": diamond_ref_ry,
        "diamond_drift_meV_atom": elk_meta["results"]["diamond"]["max_drift_Ry_atom"] * 13605.693123,
        "import_replay_ok": p_imp.returncode == 0,
        "fresh_registry_entries": len(fresh_entries),
        "fresh_registry_checksums_ok": fresh_verified,
    }

    # 3. PySCF converged all-electron molecular reference (spawn ae Python cleanly)
    ae_python = Path.home() / ".cache/pseudoforge/panel-runtime/ae/bin/python"
    pyscf_out = work_dir / "pyscf-sih4.json"
    pyscf_code = (
        "import json, sys; sys.path.insert(0, 'tools'); "
        "from pf_reference_registry import evaluate_pyscf_molecular_reference; "
        "geom=[('Si',(0.0,0.0,0.0)),('H',(1.48,0.0,0.0)),('H',(-0.493,1.395,0.0)),"
        "('H',(-0.493,-0.698,1.208)),('H',(-0.493,-0.698,-1.208))]; "
        "res=evaluate_pyscf_molecular_reference(composition='SiH4', geometry=geom, xc='pbe', relativity='scalar', "
        "spin=0, levels=(('def2-tzvp',4),('def2-qzvp',5))); "
        f"open({str(pyscf_out)!r}, 'w').write(json.dumps(res, indent=2))"
    )
    p_pyscf = _run([str(ae_python), "-c", pyscf_code])
    if p_pyscf.returncode != 0:
        raise RuntimeError(f"PySCF reference failed: {p_pyscf.stderr}")
    report["stages"]["pyscf_reference"] = json.loads(pyscf_out.read_text())

    # 4. Shared Si diamond material protocol across QE, ABINIT, CP2K, OpenMX
    inp_dir = work_dir / "shared-inputs"
    inp_dir.mkdir(exist_ok=True)
    v_eq = elk_meta["volumes_A3_cell"]["diamond"]
    (inp_dir / "diamond-eq.in").write_text(qe_template("Si", "28.085", CUBIC["diamond"], v_eq))
    (inp_dir / "diamond-c94.in").write_text(qe_template("Si", "28.085", CUBIC["diamond"], v_eq * 0.94))

    tol_ry = 0.005 / 13.605693122994  # 5 meV/atom standard ACWF tolerance
    def make_proto(*, ecutwfc: float, ecutrho: float, base_k: list[int], levels: list[dict]) -> dict:
        return {
            "_inputs_root": str(inp_dir),
            "element": "Si",
            "xc": "pbe",
            "relativity": "scalar",
            "valence_electrons": 4,
            "ecutwfc": ecutwfc,
            "ecutrho": ecutrho,
            "base_k_mesh": base_k,
            "convergence": {"base_k_mesh": base_k, "tolerance_fraction": 0.2, "levels": levels},
            "benchmarks": [
                {"id": "diamond-eq", "split": "train", "input": "diamond-eq.in", "relative_to": "diamond-c94",
                 "tolerances": {"relative_energy_Ry_atom": tol_ry}, "reference": {"energy_Ry": 0.0}},
                {"id": "diamond-c94", "split": "train", "input": "diamond-c94.in", "relative_to": "diamond-eq",
                 "tolerances": {"relative_energy_Ry_atom": tol_ry}, "reference": {"energy_Ry": diamond_ref_ry}},
            ],
        }

    # 4a. QE UPF (ONCVPSP scalar Si)
    oncv_upf = _generate_stock("Si", "nc", "oncvpsp", "upf", work_dir / "gen-oncv")
    v_fcc = elk_meta["volumes_A3_cell"]["fcc"]
    (inp_dir / "fcc-eq.in").write_text(qe_template("Si", "28.085", CUBIC["fcc"], v_fcc))
    (inp_dir / "fcc-c94.in").write_text(qe_template("Si", "28.085", CUBIC["fcc"], v_fcc * 0.94))
    fcc_ref_ry = elk_meta["results"]["fcc"]["points"][-1]["value_Ry_atom"]
    qe_proto_file = inp_dir / "qe-proto.json"
    qe_proto_dict = {
        "schema_version": 1,
        "element": "Si",
        "xc": "pbe",
        "relativity": "scalar",
        "valence_electrons": 4,
        "selection": "accuracy",
        "repeats": 1,
        "reference_description": "Elk Si diamond parity check",
        "candidates": [{"id": "oncv-stock", "engine": "oncvpsp", "family": "nc", "profile": "pseudoforge-auto",
                        "ecutwfc": 60.0, "ecutrho": 240.0, "stock": True}],
        "benchmarks": [
            {"id": "diamond-eq", "split": "train", "input": "diamond-eq.in", "group": "diamond",
             "relative_to": "diamond-c94", "tolerances": {"relative_energy_Ry_atom": tol_ry},
             "reference": {"energy_Ry": 0.0, "kind": "all-electron", "xc": "pbe", "relativity": "scalar", "source": "Elk"}},
            {"id": "diamond-c94", "split": "train", "input": "diamond-c94.in", "group": "diamond",
             "relative_to": "diamond-eq", "tolerances": {"relative_energy_Ry_atom": tol_ry},
             "reference": {"energy_Ry": diamond_ref_ry, "kind": "all-electron", "xc": "pbe", "relativity": "scalar", "source": "Elk"}},
            {"id": "fcc-eq", "split": "test", "input": "fcc-eq.in", "group": "fcc",
             "relative_to": "fcc-c94", "tolerances": {"relative_energy_Ry_atom": tol_ry},
             "reference": {"energy_Ry": 0.0, "kind": "all-electron", "xc": "pbe", "relativity": "scalar", "source": "Elk"}},
            {"id": "fcc-c94", "split": "test", "input": "fcc-c94.in", "group": "fcc",
             "relative_to": "fcc-eq", "tolerances": {"relative_energy_Ry_atom": tol_ry},
             "reference": {"energy_Ry": fcc_ref_ry, "kind": "all-electron", "xc": "pbe", "relativity": "scalar", "source": "Elk"}},
        ],
        "convergence": {
            "base_k_mesh": [6, 6, 6],
            "tolerance_fraction": 0.2,
            "levels": [
                {"ecutwfc": 75.0, "ecutrho": 300.0, "k_mesh": [6, 6, 6]},
                {"ecutwfc": 75.0, "ecutrho": 300.0, "k_mesh": [10, 10, 10]},
            ],
        },
    }
    qe_proto_file.write_text(json.dumps(qe_proto_dict, indent=2) + "\n")
    loaded_qe = design.load_protocol(qe_proto_file)
    pw_bin = shutil.which(os.environ.get("PW_BIN") or "pw.x") or str(Path.home() / ".pseudoforge/bin/pw.x")
    train_cases = [c for c in loaded_qe["benchmarks"] if c["split"] == "train"]
    qe_raw = design.evaluate(
        loaded_qe, loaded_qe["candidates"][0], work_dir / "gen-oncv",
        train_cases, pw_bin, dict(os.environ, OMP_NUM_THREADS="1", OMPI_MCA_btl="^uct"),
        work_dir=work_dir / "eval-qe", evidence_root=work_dir,
    )
    qe_res = consumer.from_qe_assessment(qe_raw, fmt="upf", artifact_sha256=consumer.file_sha256(oncv_upf),
                                          solver_sha256=consumer.file_sha256(Path(pw_bin)), valence_electrons=4)

    # 4b. ABINIT (fhi98pp .cpi and gth .gth)
    fhi_cpi = _generate_stock("Si", "nc", "fhi98pp", "cpi", work_dir / "gen-fhi")
    gth_pot = _generate_stock("Si", "nc", "gth", "gth", work_dir / "gen-gth")
    ab_proto = make_proto(
        ecutwfc=50.0, ecutrho=200.0, base_k=[6, 6, 6],
        levels=[{"ecutwfc": 65.0, "k_mesh": [6, 6, 6]}, {"ecutwfc": 65.0, "k_mesh": [10, 10, 10]}],
    )
    ab_cpi = consumer.assess_native_artifact(
        fmt="cpi", artifact_path=fhi_cpi, protocol=ab_proto, output_dir=work_dir / "eval-abinit-cpi",
        element="Si", xc="pbe", rel="scalar", consumer="abinit", project_dir=work_dir / "gen-fhi", split="train",
    )
    ab_gth = consumer.assess_native_artifact(
        fmt="gth", artifact_path=gth_pot, protocol=ab_proto, output_dir=work_dir / "eval-abinit-gth",
        element="Si", xc="pbe", rel="scalar", consumer="abinit", project_dir=work_dir / "gen-gth", split="train",
    )

    # 4c. CP2K (gth .gth, k-mesh 4x4x4 -> 5x5x5, 300 -> 400 Ry)
    cp2k_proto = make_proto(
        ecutwfc=60.0, ecutrho=300.0, base_k=[4, 4, 4],
        levels=[{"ecutrho": 400.0, "k_mesh": [4, 4, 4]}, {"ecutrho": 400.0, "k_mesh": [5, 5, 5]}],
    )
    cp2k_res = consumer.assess_native_artifact(
        fmt="gth", artifact_path=gth_pot, protocol=cp2k_proto, output_dir=work_dir / "eval-cp2k",
        element="Si", xc="pbe", rel="scalar", consumer="cp2k", project_dir=work_dir / "gen-gth", split="train",
    )

    # 4d. OpenMX (Si_PBE19.vps with cleaned PAO auto-selection 240 -> 320 Ry)
    omx_vps_src = Path.home() / ".cache/pseudoforge/cpc-qualification.zTdZrw/runtime/openmx/pkg/opt/openmx4.0/DFT_DATA19/VPS/Si_PBE19.vps"
    omx_vps = work_dir / "Si_PBE19.vps"
    shutil.copyfile(omx_vps_src, omx_vps)
    omx_proto = make_proto(
        ecutwfc=60.0, ecutrho=240.0, base_k=[6, 6, 6],
        levels=[{"ecutrho": 320.0, "k_mesh": [6, 6, 6]}],
    )
    omx_res = consumer.assess_native_artifact(
        fmt="openmx", artifact_path=omx_vps, protocol=omx_proto, output_dir=work_dir / "eval-openmx",
        element="Si", xc="pbe", rel="scalar", consumer="openmx", split="train",
    )

    def summarize(res: dict, tol_val: float) -> dict:
        err_norm = res.get("worst_normalized_error")
        cases = res.get("levels", [{}])[-1].get("assessment", {}).get("cases", [])
        rel_err = max((c.get("errors", {}).get("relative_energy_Ry_atom", 0.0) for c in cases), default=None)
        return {
            "consumer": res.get("consumer"),
            "format": res.get("format"),
            "resolved": res.get("resolved"),
            "passes": res.get("passes"),
            "worst_normalized_error": err_norm,
            "relative_energy_err_meV_atom": (rel_err * 13605.693123) if rel_err is not None else None,
            "drift": res.get("drift"),
            "cost_seconds": res.get("cost_seconds"),
            "cpu_seconds": res.get("cpu_seconds"),
            "failure_stage": res.get("failure_stage"),
            "failure_reason": res.get("failure_reason"),
            "basis": (res.get("levels") or [{}])[0].get("basis"),
            "solver_sha256": res.get("solver_sha256"),
        }

    report["stages"]["consumers_si_diamond"] = {
        "qe_oncvpsp": summarize(qe_res, tol_ry),
        "abinit_cpi": summarize(ab_cpi, tol_ry),
        "abinit_gth": summarize(ab_gth, tol_ry),
        "cp2k_gth": summarize(cp2k_res, tol_ry),
        "openmx_vps": summarize(omx_res, tol_ry),
    }

    # 5. Live ADPACK companion PAO + VPS smoke test on Be (also exercises PZ/scalar -> companion .pao)
    gen_adp = work_dir / "gen-adpack-be"
    _run(
        [
            str(ROOT / "pseudoforge"), "generate",
            "-e", "Be", "-t", "nc", "-p", "adpack",
            "-x", "pz", "-r", "full", "--format", "openmx,openmx-pao", "-o", str(gen_adp),
        ],
        env=dict(os.environ, RUN_LD1_TESTS="0"),
        timeout=600,
    )
    vps_be = sorted((gen_adp / "pseudos").glob("*.vps"))[0]
    pao_be = sorted((gen_adp / "pseudos").glob("*.pao"))[0]
    report["stages"]["adpack_pao_companion_check"] = {
        "vps_exists": vps_be.is_file(),
        "pao_exists": pao_be.is_file(),
        "parsed_orbitals": consumer.parse_pao_orbitals(pao_be),
        "vps_sha256": consumer.file_sha256(vps_be),
        "pao_sha256": consumer.file_sha256(pao_be),
    }

    # 6. End-to-end pf_design.py resource accounting & multi-consumer cohort separation (QE UPF + ABINIT CPI)
    acct_out = work_dir / "native-screen-acct"
    p_acct = _run(
        [
            sys.executable, str(ROOT / "tools/pf_design.py"),
            "--target", "Si", "--xc", "pbe", "--rel", "scalar",
            "--stocks-only", "--optimize", "--reference-source", "acwf",
            "--engines", "oncvpsp,fhi98pp", "--families", "nc",
            "--phases", "diamond,fcc,bcc",
            "--reference-k-mesh", "4", "--reference-fine-k-mesh", "6",
            "-o", str(acct_out),
        ],
        timeout=600,
    )
    acct_json = json.loads((acct_out / "native-screen.json").read_text()) if (acct_out / "native-screen.json").is_file() else {}
    report["stages"]["resource_accounting_check"] = {
        "returncode": p_acct.returncode,
        "scope": acct_json.get("scope"),
        "consumers": {k: {"consumer": v.get("consumer"), "available": v.get("available")}
                      for k, v in (acct_json.get("consumers") or {}).items()},
        "resource_accounting": acct_json.get("resource_accounting"),
    }

    return report


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--work-dir", type=Path, default=Path(tempfile.gettempdir()) / f"pf-phase2-{int(time.time())}")
    parser.add_argument("--json-out", type=Path, default=ROOT / "experiments/phase2-consumer-parity/summary.json")
    args = parser.parse_args()
    res = verify_all(args.work_dir.resolve())
    args.json_out.parent.mkdir(parents=True, exist_ok=True)
    args.json_out.write_text(json.dumps(res, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(res["stages"]["consumers_si_diamond"], indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
