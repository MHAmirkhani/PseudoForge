#!/usr/bin/env python3
"""Unit and mock-consumer tests for tools/pf_consumer.py."""

from __future__ import annotations

import json
import os
from pathlib import Path
import stat
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
import pf_consumer as consumer  # noqa: E402


SI_QE_DIAMOND_EQ = """&CONTROL
 calculation='scf', prefix='{{PREFIX}}', outdir='{{OUTDIR}}', pseudo_dir='{{PSEUDO_DIR}}'
/
&SYSTEM
 ibrav=2, celldm(1)=10.336643261321, nat=2, ntyp=1,
 ecutwfc={{ECUTWFC}}, ecutrho={{ECUTRHO}}, occupations='smearing', smearing='fd', degauss=0.0045
/
ATOMIC_SPECIES
 Si 28.085 {{UPF}}
ATOMIC_POSITIONS alat
 Si 0.0 0.0 0.0
 Si 0.25 0.25 0.25
K_POINTS automatic
 {{K_MESH}} 0 0 0
"""

SI_QE_DIAMOND_C94 = SI_QE_DIAMOND_EQ.replace("10.336643261321", "10.125737906")

SAMPLE_GTH = """Si GTH-PBE-PSEUDOFORGE
    2    2
     0.44000000    1    -6.05530456
    2
     0.43600072    2     8.86083856    -2.66752608
                                        3.44376136
     0.49517983    2     2.48020289    -0.05818075
                                        0.06884039
"""


def make_sample_cpi(path: Path, zion: float = 4.0, n_channels: int = 2, count: int = 3) -> None:
    lines = [f"{zion:.14E} {n_channels}"]
    lines.append("  0.0000    0.0000    0.0000   0.0000")
    lines.extend(["  0.0000    .00e+00   .00e+00"] * 9)
    for ch in range(n_channels):
        lines.append(f"{count} 1.02470000000000E+01")
        for idx in range(1, count + 1):
            lines.append(f"   {idx}  {0.01 * idx:.6E}  0.100000E+00  0.200000E+00")
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def write_executable(path: Path, script: str) -> Path:
    path.write_text(script, encoding="utf-8")
    path.chmod(path.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
    return path


class ConsumerAdapterTests(unittest.TestCase):
    def test_geometry_extractor_handles_ibrav2_and_multielement_cell_parameters(self):
        geom = consumer.parse_qe_geometry(SI_QE_DIAMOND_EQ, primary_element="Si")
        self.assertEqual(geom["nat"], 2)
        self.assertEqual(geom["ntyp"], 1)
        self.assertAlmostEqual(geom["cart_bohr"][1][0], 0.25 * 10.336643261321, places=6)
        self.assertAlmostEqual(geom["cart_bohr"][1][1], 0.25 * 10.336643261321, places=6)

        tio2 = """&SYSTEM
 ibrav=0, nat=3, ntyp=2
/
CELL_PARAMETERS angstrom
 4.59 0.0 0.0
 0.0 4.59 0.0
 0.0 0.0 2.96
ATOMIC_SPECIES
 Ti 47.867 {{UPF}}
 O  15.999 O.fixed.UPF
ATOMIC_POSITIONS crystal
 Ti 0.0 0.0 0.0
 O  0.3 0.3 0.0
 O  0.7 0.7 0.0
K_POINTS automatic
 4 4 6 1 1 1
"""
        g2 = consumer.parse_qe_geometry(tio2, primary_element="Ti")
        self.assertEqual(g2["species_symbols"], ["Ti", "O"])
        self.assertEqual(g2["typat"], [1, 2, 2])
        self.assertEqual(g2["k_mesh"], [4, 4, 6])
        self.assertEqual(g2["k_shift"], [1, 1, 1])

    def test_from_qe_assessment_maps_failures_into_common_contract(self):
        passing = consumer.from_qe_assessment({
            "passes": True,
            "worst_normalized_error": 0.42,
            "cost_seconds": 1.25,
            "cpu_seconds": 1.1,
            "convergence": {"passes": True, "levels": [{"from_previous": {"worst_normalized_change": 0.05}}]},
        }, valence_electrons=4)
        self.assertTrue(passing["resolved"] and passing["passes"])
        self.assertAlmostEqual(passing["drift"], 0.05)
        self.assertIsNone(passing["failure_stage"])

        drift_fail = consumer.from_qe_assessment({
            "passes": False,
            "worst_normalized_error": 0.3,
            "convergence": {"passes": False, "levels": [{"from_previous": {"worst_normalized_change": 1.8}}]},
        })
        self.assertTrue(drift_fail["consumer_resolved"])
        self.assertFalse(drift_fail["resolved"])
        self.assertFalse(drift_fail["passes"])
        self.assertEqual(drift_fail["failure_stage"], "unconverged_numerical_drift")

    def test_cpi_and_gth_and_vps_failure_stage_separation(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            proto = {"valence_electrons": 4, "benchmarks": []}
            missing = consumer.assess_native_artifact(
                fmt="cpi", artifact_path=root / "missing.cpi", protocol=proto,
                output_dir=root / "o1", element="Si", xc="pbe", rel="scalar",
            )
            self.assertEqual(missing["failure_stage"], "generator_failed")

            bad_cpi = root / "bad.cpi"
            bad_cpi.write_text("corrupt header\n", encoding="utf-8")
            res_bad_cpi = consumer.assess_native_artifact(
                fmt="cpi", artifact_path=bad_cpi, protocol=proto,
                output_dir=root / "o2", element="Si", xc="pbe", rel="scalar", solver="/bin/true",
            )
            self.assertEqual(res_bad_cpi["failure_stage"], "conversion_failed")

            gth_path = root / "Si.gth"
            gth_path.write_text(SAMPLE_GTH, encoding="utf-8")
            res_full = consumer.assess_native_artifact(
                fmt="gth", artifact_path=gth_path, protocol=proto,
                output_dir=root / "o3", element="Si", xc="pbe", rel="full", solver="/bin/true",
            )
            self.assertEqual(res_full["failure_stage"], "scope_incompatible")

            psp10 = root / "Si.psp10"
            meta = consumer.gth_to_abinit_format10(gth_path, psp10, symbol="Si", xc="pbe", rel="scalar")
            self.assertEqual(meta["zion"], 4)
            self.assertIn("0.00000000", psp10.read_text())

            vps = root / "He.vps"
            vps.write_text("AtomSpecies 2\nvalence.electron 2.0\nxc.type GGA\n", encoding="utf-8")
            res_val = consumer.assess_native_artifact(
                fmt="openmx", artifact_path=vps, protocol={"valence_electrons": 4, "benchmarks": []},
                output_dir=root / "o4", element="He", xc="pbe", rel="full",
                solver="/bin/true", pao_dir=root,
            )
            # PAO missing in root triggers conversion_failed before protocol runs
            self.assertEqual(res_val["failure_stage"], "conversion_failed")

    def test_mock_abinit_passes_and_detects_convergence_drift_and_forces_stress(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            inp_dir = root / "inputs"
            inp_dir.mkdir()
            (inp_dir / "eq.in").write_text(SI_QE_DIAMOND_EQ, encoding="utf-8")
            (inp_dir / "c94.in").write_text(SI_QE_DIAMOND_C94, encoding="utf-8")
            cpi = root / "Si.cpi"
            make_sample_cpi(cpi)

            mock_abinit = write_executable(
                root / "mock-abinit",
                """#!/usr/bin/env python3
from pathlib import Path
txt = Path("calc.abi").read_text()
is_c94 = "10.125737906" in txt or "9.85" in txt or "-0.25" not in txt and "5.06" in txt
import re
rprim = [float(x) for x in re.search(r"rprim\\n([^\\n]+)", txt).group(1).split()]
compressed = abs(rprim[0]) < 5.10
high_ecut = "ecut 30." in txt or "ecut 40." in txt
mode = __import__("os").environ.get("MOCK_MODE", "pass")
if mode == "fail_scf":
    Path("calc.abo").write_text("scf failed\\n")
    raise SystemExit(0)
if compressed:
    etotal = -7.85630 if (high_ecut and mode == "pass") else (-7.85200 if high_ecut else -7.85634)
else:
    etotal = -7.85900
Path("calc.abo").write_text(
    f" At SCF step 5 vres2 = 1.0E-13 < tolvrs= 1.00E-10 =>converged.\\n"
    f"           etotal     {etotal:.10E}\\n"
    f"            fcart      0.0000000000E+00  0.0000000000E+00  0.0000000000E+00\\n"
    f"                       0.0000000000E+00  0.0000000000E+00  0.0000000000E+00\\n"
    f"           strten     -1.0E-04 -1.0E-04 -1.0E-04  0.0E+00  0.0E+00  0.0E+00\\n"
)
""",
            )
            proto = {
                "_inputs_root": str(inp_dir),
                "valence_electrons": 4,
                "ecutwfc": 40.0,
                "base_k_mesh": [4, 4, 4],
                "convergence": {"base_k_mesh": [4, 4, 4], "tolerance_fraction": 0.1, "levels": [{"ecutwfc": 60.0, "k_mesh": [6, 6, 6]}]},
                "benchmarks": [
                    {
                        "id": "eq", "split": "train", "input": "eq.in", "relative_to": "c94",
                        "tolerances": {"relative_energy_Ry_atom": 0.001, "force_max_Ry_bohr": 0.01, "stress_max_kbar": 5.0},
                        "reference": {
                            "energy_Ry": 0.0,
                            "forces_Ry_bohr": [[0.0, 0.0, 0.0], [0.0, 0.0, 0.0]],
                            "stress_kbar": [[2.9421, 0.0, 0.0], [0.0, 2.9421, 0.0], [0.0, 0.0, 2.9421]],
                        },
                    },
                    {
                        "id": "c94", "split": "train", "input": "c94.in", "relative_to": "eq",
                        "tolerances": {"relative_energy_Ry_atom": 0.001},
                        "reference": {"energy_Ry": 0.00540},
                    },
                ],
            }

            ok_res = consumer.assess_native_artifact(
                fmt="cpi", artifact_path=cpi, protocol=proto, output_dir=root / "run_ok",
                element="Si", xc="pbe", rel="scalar", solver=mock_abinit,
                env={**os.environ, "MOCK_MODE": "pass"}, split="train",
            )
            self.assertTrue(ok_res["resolved"])
            self.assertTrue(ok_res["passes"])
            self.assertIsNone(ok_res["failure_stage"])
            self.assertEqual(len(ok_res["levels"]), 2)
            self.assertIsNotNone(ok_res["levels"][1]["from_base"])

            drift_res = consumer.assess_native_artifact(
                fmt="cpi", artifact_path=cpi, protocol=proto, output_dir=root / "run_drift",
                element="Si", xc="pbe", rel="scalar", solver=mock_abinit,
                env={**os.environ, "MOCK_MODE": "drift"}, split="train",
            )
            self.assertTrue(drift_res["consumer_resolved"])
            self.assertFalse(drift_res["resolved"])
            self.assertFalse(drift_res["passes"])
            self.assertEqual(drift_res["failure_stage"], "unconverged_numerical_drift")

            scf_res = consumer.assess_native_artifact(
                fmt="cpi", artifact_path=cpi, protocol=proto, output_dir=root / "run_scf",
                element="Si", xc="pbe", rel="scalar", solver=mock_abinit,
                env={**os.environ, "MOCK_MODE": "fail_scf"}, split="train",
            )
            self.assertFalse(scf_res["resolved"])
            self.assertFalse(scf_res["passes"])
            self.assertEqual(scf_res["failure_stage"], "consumer_failed")

    def test_mock_cp2k_openmx_and_cli_contract(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            inp_dir = root / "inputs"
            inp_dir.mkdir()
            (inp_dir / "eq.in").write_text(SI_QE_DIAMOND_EQ, encoding="utf-8")
            (inp_dir / "c94.in").write_text(SI_QE_DIAMOND_C94, encoding="utf-8")

            gth = root / "Si.gth"
            gth.write_text(SAMPLE_GTH, encoding="utf-8")
            basis = root / "BASIS"
            basis.write_text("Si DZVP-MOLOPT-GGA-GTH-q4\n", encoding="utf-8")
            mock_cp2k = write_executable(
                root / "mock-cp2k",
                """#!/usr/bin/env python3
from pathlib import Path
txt = Path("calc.inp").read_text()
c94 = "5.3583" in txt or "2.679" in txt
e = -7.85630 if c94 else -7.85900
print(f" ENERGY| Total FORCE_EVAL ( QS ) energy (a.u.): {e:.10f}")
""",
            )
            proto = {
                "_inputs_root": str(inp_dir),
                "valence_electrons": 4,
                "ecutrho": 300.0,
                "base_k_mesh": [4, 4, 4],
                "convergence": {"base_k_mesh": [4, 4, 4], "tolerance_fraction": 0.1, "levels": [{"ecutrho": 400.0, "k_mesh": [4, 4, 4]}]},
                "benchmarks": [
                    {"id": "eq", "split": "train", "input": "eq.in", "relative_to": "c94",
                     "tolerances": {"relative_energy_Ry_atom": 0.001}, "reference": {"energy_Ry": 0.0}},
                    {"id": "c94", "split": "train", "input": "c94.in", "relative_to": "eq",
                     "tolerances": {"relative_energy_Ry_atom": 0.001}, "reference": {"energy_Ry": 0.00540}},
                ],
            }
            cp2k_res = consumer.assess_native_artifact(
                fmt="gth", artifact_path=gth, protocol=proto, output_dir=root / "cp2k_run",
                element="Si", xc="pbe", rel="scalar", consumer="cp2k",
                solver=mock_cp2k, basis_file=basis, split="train",
            )
            self.assertTrue(cp2k_res["resolved"] and cp2k_res["passes"])
            self.assertEqual(cp2k_res["consumer"], "cp2k")

            pao_dir = root / "pao"
            pao_dir.mkdir()
            (pao_dir / "Si7.0.pao").write_text("maxL.pao 2\nnum.pao 2\n", encoding="utf-8")
            vps = root / "Si.vps"
            vps.write_text("AtomSpecies 14\nvalence.electron 4.0\nxc.type GGA\n", encoding="utf-8")
            mock_omx = write_executable(
                root / "mock-openmx",
                """#!/usr/bin/env python3
from pathlib import Path
import sys
dat = Path(sys.argv[1]).read_text()
c94 = "2.679" in dat
e = -7.85630 if c94 else -7.85900
Path("Si.out").write_text(f"  Utot.   {e:.10f}\\n")
""",
            )
            omx_res = consumer.assess_native_artifact(
                fmt="openmx", artifact_path=vps, protocol=proto, output_dir=root / "omx_run",
                element="Si", xc="pbe", rel="scalar", consumer="openmx",
                solver=mock_omx, pao_dir=pao_dir, split="train",
            )
            self.assertTrue(omx_res["resolved"] and omx_res["passes"])
            self.assertEqual(omx_res["consumer"], "openmx")

            # Verify CLI entry point writes consumer-report.json and returns 0 when resolved
            import subprocess
            proto_path = inp_dir / "proto.json"
            proto_path.write_text(json.dumps(proto), encoding="utf-8")
            cli_out = root / "cli_out"
            proc = subprocess.run(
                [
                    sys.executable, str(ROOT / "tools/pf_consumer.py"),
                    "--format", "openmx", "--artifact", str(vps), "--protocol", str(proto_path),
                    "--element", "Si", "--xc", "pbe", "--rel", "scalar",
                    "--solver", str(mock_omx), "--pao-dir", str(pao_dir),
                    "--split", "train", "-o", str(cli_out),
                ],
                capture_output=True, text=True, check=False,
            )
            self.assertEqual(proc.returncode, 0, msg=proc.stderr + proc.stdout)
            report_data = json.loads((cli_out / "consumer-report.json").read_text(encoding="utf-8"))
            self.assertTrue(report_data["resolved"] and report_data["passes"])

    def test_abinit_cpi_rejects_lmax_above_3(self):
        with tempfile.TemporaryDirectory() as tmp:
            cpi = Path(tmp) / "Bi.cpi"
            make_sample_cpi(cpi, zion=5.0, n_channels=5, count=3)
            with self.assertRaises(consumer.ConsumerFailure) as ctx:
                consumer.inspect_cpi(cpi, symbol="Bi", xc="pbe")
            self.assertEqual(ctx.exception.stage, "scope_incompatible")

    def test_cp2k_2025_output_basis_selection_and_kmesh_ladder(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            basis_uzh = root / "BASIS_MOLOPT_UZH"
            basis_uzh.write_text(
                "Si DZVP-MOLOPT-PBE-GTH-q4 DZVP-MOLOPT-GGA-GTH-q4\n"
                "Si TZVP-MOLOPT-SCAN-GTH-q4\n",
                encoding="utf-8",
            )
            self.assertEqual(
                consumer.select_cp2k_basis_name(basis_uzh, symbol="Si", valence=4, xc="pbe"),
                "DZVP-MOLOPT-PBE-GTH-q4",
            )
            basis_lda = root / "BASIS_MOLOPT"
            basis_lda.write_text("Si DZVP-MOLOPT-SR-GTH DZVP-MOLOPT-SR-GTH-q4\n", encoding="utf-8")
            self.assertEqual(
                consumer.select_cp2k_basis_name(basis_lda, symbol="Si", valence=4, xc="pz"),
                "DZVP-MOLOPT-SR-GTH-q4",
            )
            with self.assertRaises(consumer.ConsumerFailure) as ctx:
                consumer.select_cp2k_basis_name(basis_lda, symbol="Si", valence=4, xc="pz", explicit="MISSING-BASIS")
            self.assertEqual(ctx.exception.stage, "conversion_failed")

            sample_2025 = """
 ENERGY| Total FORCE_EVAL ( QS ) energy [hartree]             -7.896119636417005
 ATOMIC FORCES in [a.u.]

 # Atom   Kind   Element          X              Y              Z
      1      1      Si         -0.01000000     0.00000000     0.00000000
      2      1      Si          0.01000000     0.00000000     0.00000000
 SUM OF ATOMIC FORCES           0.00000000     0.00000000     0.00000000
 STRESS| Analytical stress tensor [bar]
 STRESS|                        x                   y                   z
 STRESS|      x        2.50000000000E+04   0.00000000000E+00   0.00000000000E+00
 STRESS|      y        0.00000000000E+00   2.50000000000E+04   0.00000000000E+00
 STRESS|      z        0.00000000000E+00   0.00000000000E+00   2.50000000000E+04
"""
            parsed = consumer._parse_cp2k_output(sample_2025, nat=2, require_forces=True, require_stress=True)
            self.assertAlmostEqual(parsed["energy_Ry"], -7.896119636417005 * 2.0, places=9)
            self.assertAlmostEqual(parsed["forces_Ry_bohr"][0][0], -0.02, places=8)
            self.assertAlmostEqual(parsed["stress_kbar"][0][0], 25.0, places=6)

            geom = consumer.parse_qe_geometry(SI_QE_DIAMOND_EQ, primary_element="Si")
            inp_txt = consumer._cp2k_input_text(
                geom,
                species_labels={"Si": ("DZVP-MOLOPT-PBE-GTH-q4", "GTH-PBE")},
                potential_file="Si.gth",
                basis_file=str(basis_uzh),
                xc="pbe",
                cutoff_ry=300.0,
                k_mesh=[8, 8, 8],
                require_forces=True,
                require_stress=True,
            )
            self.assertIn("SCHEME MONKHORST-PACK 8 8 8", inp_txt)
            self.assertIn("&SMEAR ON", inp_txt)
            self.assertIn("&FORCES ON", inp_txt)

    def test_find_pao_basis_skips_alloys_and_supports_companion(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            pao_dir = root / "PAO"
            pao_dir.mkdir()
            for name in ("C02.pao", "C5.0.pao", "C6.0.pao", "C6.0_1s.pao", "C5Si5.pao", "C7.0.pao"):
                (pao_dir / name).write_text("PAO.Lmax 2\nPAO.Mul 2\n", encoding="utf-8")
            picked_c = consumer.find_pao_basis(pao_dir, "C")
            self.assertEqual(picked_c.name, "C6.0.pao")

            for name in ("Si7.0.pao", "Si8.0.pao", "Si8.0H.pao", "Si9.0.pao", "Si9.0_SCH2p.pao"):
                (pao_dir / name).write_text("maxL.pao 3\nnum.pao 15\n", encoding="utf-8")
            picked_si = consumer.find_pao_basis(pao_dir, "Si")
            self.assertEqual(picked_si.name, "Si8.0.pao")

            for name in ("Zr7.0.pao", "Zr9.0.pao", "Zr11.0.pao"):
                (pao_dir / name).write_text("valence.electron 12.0\nmaxL.pao 3\nnum.pao 15\n", encoding="utf-8")
            picked_zr = consumer.find_pao_basis(pao_dir, "Zr")
            self.assertEqual(picked_zr.name, "Zr9.0.pao")
            self.assertEqual(consumer.parse_pao_orbitals(picked_zr), "s3p2d2f1")
            self.assertEqual(consumer._level_setting({"candidates": [{"ecutrho": 480.0}]}, "ecutrho", 240.0), 480.0)

            inp_dir = root / "inputs"
            inp_dir.mkdir()
            (inp_dir / "eq.in").write_text(SI_QE_DIAMOND_EQ, encoding="utf-8")
            (inp_dir / "c94.in").write_text(SI_QE_DIAMOND_C94, encoding="utf-8")
            vps = root / "Si.vps"
            vps.write_text("AtomSpecies 14\nvalence.electron 4.0\nxc.type GGA\n", encoding="utf-8")
            (root / "Si.pao").write_text("PAO.Lmax 2\nPAO.Mul 2\n", encoding="utf-8")
            mock_omx = write_executable(
                root / "mock-openmx",
                """#!/usr/bin/env python3
from pathlib import Path
import sys
dat = Path(sys.argv[1]).read_text()
e = -7.85630 if "2.679" in dat else -7.85900
Path("Si.out").write_text(f"  Utot.   {e:.10f}\\n")
""",
            )
            proto = {
                "_inputs_root": str(inp_dir),
                "valence_electrons": 4,
                "ecutrho": 240.0,
                "base_k_mesh": [4, 4, 4],
                "benchmarks": [
                    {"id": "eq", "split": "train", "input": "eq.in", "relative_to": "c94",
                     "tolerances": {"relative_energy_Ry_atom": 0.001}, "reference": {"energy_Ry": 0.0}},
                    {"id": "c94", "split": "train", "input": "c94.in", "relative_to": "eq",
                     "tolerances": {"relative_energy_Ry_atom": 0.001}, "reference": {"energy_Ry": 0.00540}},
                ],
            }
            res = consumer.assess_native_artifact(
                fmt="openmx", artifact_path=vps, protocol=proto, output_dir=root / "comp_out",
                element="Si", xc="pbe", rel="scalar", consumer="openmx",
                solver=mock_omx, pao_dir="companion", split="train",
            )
            self.assertTrue(res["resolved"] and res["passes"])
            self.assertEqual(res["levels"][0]["pao_source"], "companion")
            self.assertEqual(res["levels"][0]["basis"], "Si")
            self.assertTrue(res["levels"][0]["pao_sha256"])

    def test_abinit_multispecies_pseudos_single_quoted_list(self):
        geom = {"cell_bohr": [[0, 4.5, 4.5], [4.5, 0, 4.5], [4.5, 4.5, 0]], "xred": [[0, 0, 0], [0.25, 0.25, 0.25]], "nat": 2, "typat": [1, 2]}
        abi = consumer._abinit_input_text(geom, species_pseudos=[(5, "B.fhi"), (33, "As.fixed.fhi")], ixc=11, ecut_ry=60.0, k_mesh=[6, 6, 6])
        self.assertIn('pseudos "B.fhi, As.fixed.fhi"', abi)
        self.assertNotIn('"B.fhi", "As.fixed.fhi"', abi)


if __name__ == "__main__":
    unittest.main(verbosity=2)
