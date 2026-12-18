#!/usr/bin/env python3
"""Offline contract tests for Phase 5 confirmatory benchmark design, license gating, and error decomposition."""
from __future__ import annotations

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
P5 = ROOT / "experiments" / "phase5-confirmatory"
sys.path.insert(0, str(ROOT / "tools"))
sys.path.insert(0, str(P5))

import pf_design as design  # noqa: E402
import study  # noqa: E402
import export_library  # noqa: E402
import analyze  # noqa: E402
import campaign  # noqa: E402
import prescreen  # noqa: E402


class Phase5ConfirmatoryTests(unittest.TestCase):
    def test_zero_reuse_of_excluded_calibration_elements(self):
        study.validate_non_calibration_blocks()
        used = {b["element"] for b in study.CANDIDATE_BLOCKS} | {b["partner"] for b in study.CANDIDATE_BLOCKS}
        self.assertTrue(used.isdisjoint(study.EXCLUDED_CALIBRATION_ELEMENTS))
        for bad in ("Si", "Al", "Zr", "Ti", "C", "Zn", "K"):
            with self.assertRaises(ValueError):
                study.validate_non_calibration_blocks([{"element": bad}])
            with self.assertRaises(ValueError):
                study.validate_non_calibration_blocks([{"element": "B", "partner": bad}])

    def test_preregistered_policies_and_valid_candidate_options(self):
        self.assertEqual(len(study.PREREGISTERED_POLICIES), 6)
        self.assertEqual(study.SEEDS, (37, 73, 109))
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            for blk in study.CANDIDATE_BLOCKS:
                multi = study.build_candidate_grid(blk, single_engine=False)
                single = study.build_candidate_grid(blk, single_engine=True)
                self.assertEqual({c["id"] for c in multi} & {c["id"] for c in single} != set(), True)
                for cand in [*multi, *single]:
                    design.option_args(cand["options"])
                el = blk["element"]
                partner = blk["partner"]
                bdir = root / blk["block_id"]
                bdir.mkdir()
                partner_upf = bdir / f"{partner}.UPF"
                partner_upf.write_text("<UPF version=\"2.0.1\"></UPF>\n", encoding="utf-8")
                tg, teg, dg, ag = blk["train_geom"], blk["test_geom"], blk["disp_geom"], blk["audit_geom"]
                (bdir / "tr_a.in").write_text(prescreen._qe_binary_template(el, partner, study.scaled_cell_bohr(tg, tg.get("base_scale", 1.0)), tg["positions_eq"]))
                (bdir / "tr_b.in").write_text(prescreen._qe_binary_template(el, partner, study.scaled_cell_bohr(tg, tg["compressed_scale"]), tg["positions_eq"], tstress=True))
                (bdir / "te_a.in").write_text(prescreen._qe_binary_template(el, partner, study.scaled_cell_bohr(teg, teg.get("base_scale", 1.0)), teg["positions_eq"]))
                (bdir / "te_b.in").write_text(prescreen._qe_binary_template(el, partner, study.scaled_cell_bohr(teg, teg["compressed_scale"]), teg["positions_eq"]))
                (bdir / "dp_a.in").write_text(prescreen._qe_binary_template(el, partner, study.scaled_cell_bohr(dg, dg.get("base_scale", 1.0)), dg["positions_eq"]))
                (bdir / "dp_b.in").write_text(prescreen._qe_binary_template(el, partner, study.scaled_cell_bohr(dg, dg.get("base_scale", 1.0)), dg["positions_disp"], tprnfor=True))
                (bdir / "au_a.in").write_text(prescreen._qe_binary_template(el, partner, study.scaled_cell_bohr(ag, ag.get("base_scale", 1.0), 0.0), ag["positions_eq"]))
                (bdir / "au_b.in").write_text(prescreen._qe_binary_template(el, partner, study.scaled_cell_bohr(ag, ag.get("compressed_scale", ag.get("base_scale", 1.0)), ag.get("shear_delta", 0.0)), ag["positions_eq"]))
                tmpl = {
                    "schema_version": 1, "element": el, "valence_electrons": blk["valence_electrons"],
                    "xc": "pbe", "relativity": "scalar", "selection": "accuracy", "repeats": 1, "qualify_top": 1,
                    "timeout_seconds": blk["timeout_seconds"],
                    "fixed_pseudos": {partner: str(partner_upf)},
                    "convergence": {"base_k_mesh": blk["base_k_mesh"], "tolerance_fraction": 0.2, "max_refinements": 1, "levels": blk["qe_levels"]},
                    "benchmarks": [
                        {"id": "tr_a", "input": str(bdir/"tr_a.in"), "split": "train", "group": "t", "relative_to": "tr_b", "tolerances": {"relative_energy_Ry_atom": 0.000367}, "reference": {"energy_Ry": 0.0, "kind": "all-electron", "xc": "pbe", "relativity": "scalar", "source": "s"}},
                        {"id": "tr_b", "input": str(bdir/"tr_b.in"), "split": "train", "group": "t", "relative_to": "tr_a", "tolerances": {"relative_energy_Ry_atom": 0.000367, "stress_max_kbar": 10.0}, "reference": {"energy_Ry": 0.01, "stress_kbar": [[-1,0,0],[0,-1,0],[0,0,-1]], "kind": "all-electron", "xc": "pbe", "relativity": "scalar", "source": "s"}},
                        {"id": "te_a", "input": str(bdir/"te_a.in"), "split": "test", "group": "te", "relative_to": "te_b", "tolerances": {"relative_energy_Ry_atom": 0.000367}, "reference": {"energy_Ry": 0.0, "kind": "all-electron", "xc": "pbe", "relativity": "scalar", "source": "s"}},
                        {"id": "te_b", "input": str(bdir/"te_b.in"), "split": "test", "group": "te", "relative_to": "te_a", "tolerances": {"relative_energy_Ry_atom": 0.000367}, "reference": {"energy_Ry": 0.01, "kind": "all-electron", "xc": "pbe", "relativity": "scalar", "source": "s"}},
                        {"id": "dp_a", "input": str(bdir/"dp_a.in"), "split": "test", "group": "df", "relative_to": "dp_b", "tolerances": {"relative_energy_Ry_atom": 0.000367}, "reference": {"energy_Ry": 0.0, "kind": "all-electron", "xc": "pbe", "relativity": "scalar", "source": "s"}},
                        {"id": "dp_b", "input": str(bdir/"dp_b.in"), "split": "test", "group": "df", "relative_to": "dp_a", "tolerances": {"relative_energy_Ry_atom": 0.000367, "force_max_Ry_bohr": 0.002}, "reference": {"energy_Ry": 0.001, "forces_Ry_bohr": [[0.01,0,0],[-0.01,0,0]], "kind": "all-electron", "xc": "pbe", "relativity": "scalar", "source": "s"}},
                        {"id": "au_a", "input": str(bdir/"au_a.in"), "split": "audit", "group": "au", "relative_to": "au_b", "tolerances": {"relative_energy_Ry_atom": 0.000367}, "reference": {"energy_Ry": 0.0, "kind": "all-electron", "xc": "pbe", "relativity": "scalar", "source": "s"}},
                        {"id": "au_b", "input": str(bdir/"au_b.in"), "split": "audit", "group": "au", "relative_to": "au_a", "tolerances": {"relative_energy_Ry_atom": 0.000367}, "reference": {"energy_Ry": 0.01, "kind": "all-electron", "xc": "pbe", "relativity": "scalar", "source": "s"}},
                    ],
                }
                for pol in study.PREREGISTERED_POLICIES:
                    pp = campaign._write_policy_protocol(blk, tmpl, pol, 37, bdir / f"{pol}.json")
                    d_proto = design.load_protocol(pp)
                    self.assertIn("search", d_proto)

    def test_export_library_excludes_fhi98pp_and_unqualified_entries_and_verifies_sha256(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            inp = root / "inp"
            inp.mkdir()
            (inp / "V.in").write_text("dummy deck\n", encoding="utf-8")
            upf_ok = root / "V_ok.UPF"
            upf_ok.write_text("<UPF version=\"2.0.1\"></UPF>\n", encoding="utf-8")
            upf_fhi = root / "V.cpi"
            upf_fhi.write_text("dummy cpi\n", encoding="utf-8")

            cands = [
                {
                    "id": "ld1-paw-stock", "entry_tag": "stock", "element": "V", "engine": "ld1", "family": "paw",
                    "profile": "psl-high", "valence_electrons": 13, "ecutwfc": 60.0, "ecutrho": 480.0,
                    "train_passes": True, "test_passes": True, "audit_passes": True,
                    "metrics": {"train_meV_atom": 0.5, "test_meV_atom": 0.6, "audit_meV_atom": 0.7},
                    "reference_identity": {"elk_max_drift_meV_atom": 0.05},
                    "upf_path": str(upf_ok), "inputs_dir": str(inp),
                },
                {
                    "id": "fhi-stock", "entry_tag": "stock", "element": "V", "engine": "fhi98pp", "family": "nc",
                    "profile": "pseudoforge-auto", "valence_electrons": 5, "ecutwfc": 60.0, "ecutrho": 240.0,
                    "train_passes": True, "test_passes": True, "audit_passes": True,
                    "metrics": {"train_meV_atom": 1.0}, "reference_identity": {},
                    "upf_path": str(upf_fhi), "inputs_dir": str(inp),
                },
                {
                    "id": "oncv-unqual", "entry_tag": "unqual", "element": "V", "engine": "oncvpsp", "family": "nc",
                    "profile": "sg15", "valence_electrons": 13, "ecutwfc": 60.0, "ecutrho": 480.0,
                    "train_passes": True, "test_passes": True, "audit_passes": False,
                    "metrics": {}, "reference_identity": {}, "upf_path": str(upf_ok), "inputs_dir": str(inp),
                },
            ]
            dest = root / "lib"
            manifest = export_library.export_curated_library(cands, dest)
            self.assertEqual(manifest["entries_count"], 1)
            self.assertEqual(manifest["entries"][0]["engine"], "ld1")
            excluded_engs = {x["engine"] for x in manifest["excluded_entries"]}
            self.assertIn("fhi98pp", excluded_engs)
            self.assertIn("oncvpsp", excluded_engs)
            chk = subprocess.run(["sha256sum", "-c", "SHA256SUMS"], cwd=dest, capture_output=True, text=True, check=False)
            self.assertEqual(chk.returncode, 0, msg=chk.stderr)

    def test_error_separation_extracts_energy_force_stress_and_drift(self):
        assess = {
            "cases": [
                {"id": "c94", "errors": {"relative_energy_Ry_atom": 0.0001, "stress_max_kbar": 3.5}},
                {"id": "disp", "errors": {"relative_energy_Ry_atom": 0.00005, "force_max_Ry_bohr": 0.00042}},
            ],
            "convergence": {"levels": [{"from_previous": {"changes": {"c94": {"relative_energy_Ry_atom": 1e-5}}}}]},
        }
        out = analyze._extract_case_errors(assess)
        self.assertAlmostEqual(out["max_energy_meV_atom"], 0.0001 * analyze.RY_EV * 1000.0, places=3)
        self.assertAlmostEqual(out["max_force_Ry_bohr"], 0.00042, places=6)
        self.assertAlmostEqual(out["max_stress_kbar"], 3.5, places=3)
        self.assertAlmostEqual(out["max_energy_drift_meV_atom"], 1e-5 * analyze.RY_EV * 1000.0, places=3)


if __name__ == "__main__":
    unittest.main()
