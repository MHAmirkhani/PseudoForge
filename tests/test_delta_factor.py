#!/usr/bin/env python3
"""Unit tests for 7-point Birch-Murnaghan fitting and Delta-factor evaluation."""

import json
import math
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))

import pf_delta_factor as df  # noqa: E402


class DeltaFactorTests(unittest.TestCase):
    def test_exact_recovery_from_7_equidistant_birch_murnaghan_points(self):
        ref = df.BirchMurnaghanFit(
            e0_ev_atom=-105.2, v0_ang3_atom=16.5, b0_ev_ang3=0.4838,
            b0_gpa=0.4838 * df.EV_A3_TO_GPA, b1=4.623, rms_residual_meV_atom=0.0,
            poly_coeffs_x=(0.0, 0.0, 0.0, 0.0),
        )
        vols = df.seven_equidistant_volumes(ref.v0_ang3_atom)
        self.assertEqual(len(vols), 7)
        self.assertAlmostEqual(vols[0], 0.94 * ref.v0_ang3_atom, places=10)
        self.assertAlmostEqual(vols[3], 1.00 * ref.v0_ang3_atom, places=10)
        self.assertAlmostEqual(vols[6], 1.06 * ref.v0_ang3_atom, places=10)
        energies = [ref.e0_ev_atom + df.birch_murnaghan_shifted_ev(v, ref) for v in vols]
        fitted = df.fit_birch_murnaghan(vols, energies)
        self.assertAlmostEqual(fitted.v0_ang3_atom, ref.v0_ang3_atom, places=8)
        self.assertAlmostEqual(fitted.b0_ev_ang3, ref.b0_ev_ang3, places=8)
        self.assertAlmostEqual(fitted.b1, ref.b1, places=6)
        self.assertAlmostEqual(fitted.rms_residual_meV_atom, 0.0, places=9)
        self.assertAlmostEqual(df.compute_delta_factor(ref, fitted), 0.0, places=9)

    def test_delta_factor_positive_on_perturbed_eos_and_invariant_to_energy_offset(self):
        ref = df.BirchMurnaghanFit(
            e0_ev_atom=0.0, v0_ang3_atom=20.0, b0_ev_ang3=0.55,
            b0_gpa=0.55 * df.EV_A3_TO_GPA, b1=4.0, rms_residual_meV_atom=0.0,
            poly_coeffs_x=(0.0, 0.0, 0.0, 0.0),
        )
        cand_a = df.BirchMurnaghanFit(
            e0_ev_atom=-50.0, v0_ang3_atom=20.1, b0_ev_ang3=0.54,
            b0_gpa=0.54 * df.EV_A3_TO_GPA, b1=4.1, rms_residual_meV_atom=0.0,
            poly_coeffs_x=(0.0, 0.0, 0.0, 0.0),
        )
        cand_b = df.BirchMurnaghanFit(**{**cand_a.__dict__, "e0_ev_atom": +9999.0})
        d1 = df.compute_delta_factor(ref, cand_a)
        d2 = df.compute_delta_factor(ref, cand_b)
        self.assertGreater(d1, 0.05)
        self.assertLess(d1, 5.0)
        self.assertAlmostEqual(d1, d2, places=12)

    def test_acwf_fleur_vs_wien2k_uncertainty_when_cache_present(self):
        refs_dir = Path.home() / ".cache/pseudoforge/qualification-next.Abm5pJ/frozen/references"
        if not (refs_dir / "results-unaries-verification-PBE-v1-fleur.json").is_file():
            self.skipTest("ACWF individual code files not cached")
        unc = df.acwf_delta_uncertainty("Al", "fcc", refs_dir)
        self.assertGreater(unc["delta_fleur_vs_wien2k_meV_atom"], 0.0)
        self.assertLess(unc["delta_fleur_vs_wien2k_meV_atom"], 0.5)
        si_unc = df.acwf_delta_uncertainty("Si", "diamond", refs_dir)
        self.assertGreater(si_unc["delta_fleur_vs_wien2k_meV_atom"], 0.0)
        self.assertLess(si_unc["delta_fleur_vs_wien2k_meV_atom"], 0.12)
        si_fit = df.acwf_reference_fit("Si", "diamond")
        self.assertAlmostEqual(si_fit.v0_ang3_atom, 40.914946909495136 / 2.0, places=6)

    def test_si_diamond_lattice_constant_matches_primitive_cell_multiplicity(self):
        v0_cell_si = 40.914946909495136
        qe_in = df.build_qe_eos_input(
            "Si", "diamond", v0_cell_si / 2.0,
            upf_name="Si.UPF", pseudo_dir=Path("/tmp"), outdir=Path("/tmp/out"),
            ecutwfc=60.0, ecutrho=240.0, k_mesh=[10, 10, 10], metallic=True, noncolin=True,
        )
        self.assertIn("celldm(1) = 10.33664", qe_in)
        self.assertIn("nat = 2", qe_in)
        self.assertIn("ATOMIC_POSITIONS alat", qe_in)

    def test_fcc_and_bcc_use_one_atom_primitive_cell(self):
        al_fit = df.acwf_reference_fit("Al", "fcc")
        zr_fit = df.acwf_reference_fit("Zr", "fcc")
        self.assertAlmostEqual(al_fit.v0_ang3_atom, 16.49535905981626, places=6)
        self.assertAlmostEqual(zr_fit.v0_ang3_atom, 23.213378511600922, places=6)
        al_qe = df.build_qe_eos_input(
            "Al", "fcc", al_fit.v0_ang3_atom,
            upf_name="Al.UPF", pseudo_dir=Path("/tmp"), outdir=Path("/tmp/out"),
            ecutwfc=62.5, ecutrho=500.0, k_mesh=[16, 16, 16], metallic=True, noncolin=False,
        )
        self.assertIn("nat = 1", al_qe)
        self.assertIn("celldm(1) = 7.63612", al_qe)  # (16.495359 * 4)**(1/3) / 0.52917721
        zr_bcc = df.build_qe_eos_input(
            "Zr", "bcc", zr_fit.v0_ang3_atom,
            upf_name="Zr.UPF", pseudo_dir=Path("/tmp"), outdir=Path("/tmp/out"),
            ecutwfc=60.0, ecutrho=480.0, k_mesh=[12, 12, 12], metallic=True, noncolin=True,
        )
        self.assertIn("nat = 1", zr_bcc)
        self.assertIn("ibrav = 3", zr_bcc)


if __name__ == "__main__":
    unittest.main(verbosity=2)
