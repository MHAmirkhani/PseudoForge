"""Test decisions that a signed diagonal refinement can conceal."""

from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "experiments/paired-resolution"))
from score import PATHS, decision


def levels(low, cutoff, mesh, crossed, audit, guard):
    return {name: {"BCC": value, "FCC": value}
            for name, value in zip(("low", "cutoff", "mesh", "crossed", "audit", "guard"),
                                   (low, cutoff, mesh, crossed, audit, guard))}


class PairedResolutionTests(unittest.TestCase):
    def setUp(self):
        self.references = {"BCC": {"average": 5, "fleur": 5, "wien2k": 5},
                           "FCC": {"average": 5, "fleur": 5, "wien2k": 5}}

    def assess(self, stock, tuned, policy):
        return decision({"stock": stock, "rc97": tuned}, self.references, PATHS[policy], 5, 1)

    def test_opposing_changes_can_cancel_on_the_diagonal(self):
        stock = levels(8, 8.8, 7.2, 8, 8, 8)
        tuned = levels(6, 6, 6, 6, 6, 6)
        self.assertEqual(self.assess(stock, tuned, "diagonal")["decision"], "promote")
        crossed = self.assess(stock, tuned, "crossed")
        self.assertEqual(crossed["reason"], "numerical-limit")
        self.assertAlmostEqual(crossed["observed_path_excursion_meV_atom"]["stock"]["FCC"], 1.6)

    def test_fine_audit_can_reject_a_coarse_selection(self):
        stock = levels(7, 7, 7, 7, 6, 6)
        tuned = levels(5.25, 5.25, 5.25, 5.25, 6.1, 6.12)
        self.assertEqual(self.assess(stock, tuned, "crossed")["decision"], "promote")
        self.assertEqual(self.assess(stock, tuned, "independent")["decision"], "retain-stock")

    def test_resolved_positive_control_with_two_material_phases(self):
        stock = levels(8, 8.1, 8.1, 8.2, 8.25, 8.26)
        tuned = levels(6, 6.01, 6.01, 6.02, 6.025, 6.026)
        tuned["guard"]["FCC"] = 6.12
        results = self.assess(stock, tuned, "independent")
        self.assertEqual(results["decision"], "promote")
        self.assertGreater(results["minimum_gain_after_excursion_meV_atom"], 1.9)

    def test_reference_disagreement_protects_against_sign_flip(self):
        self.references["FCC"]["wien2k"] = 7
        stock = levels(6.1, 6.1, 6.1, 6.1, 6.1, 6.1)
        tuned = levels(5.1, 5.1, 5.1, 5.1, 5.1, 5.1)
        result = self.assess(stock, tuned, "independent")
        self.assertEqual(result["decision"], "retain-stock")
        self.assertGreater(result["paired_gain_meV_atom"]["average"], 0)
        self.assertLess(result["paired_gain_meV_atom"]["wien2k"], 0)

    def test_unavailable_crossed_cell_abstains(self):
        stock = levels(7, 7, 7, 7, 7, 7)
        tuned = levels(5.2, None, 5.2, 5.2, 5.2, 5.2)
        result = self.assess(stock, tuned, "crossed")
        self.assertEqual(result["reason"], "missing-converged-scf")
        self.assertEqual(result["missing"], ["rc97/cutoff/BCC", "rc97/cutoff/FCC"])


if __name__ == "__main__":
    unittest.main()
