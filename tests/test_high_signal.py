"""Regression tests for the frozen molecular comparison."""

from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "experiments/high-signal"))
from campaign import candidate, donor_prediction, select
from qualification import stock_numerical_rejection
from replay import compare
from study import LIMITS, SEARCH


def value(delta, force=0):
    return {"delta": delta, "forces": [force]}


class HighSignalTests(unittest.TestCase):
    def test_compensating_axes_do_not_pass_stock_gate(self):
        data = {"series": {"cutoff": value(0), "box": value(.4), "audit": value(0)}, "failures": {}}
        self.assertTrue(stock_numerical_rejection(data, LIMITS))

    def test_force_residual_can_reject_small_energy_drift(self):
        data = {"series": {"cutoff": value(0), "box": value(.1, .0005)}, "failures": {}}
        self.assertTrue(stock_numerical_rejection(data, LIMITS))

    def test_missing_level_before_a_witness_is_pending(self):
        self.assertFalse(stock_numerical_rejection(
            {"series": {"box": value(0)}, "failures": {}}, LIMITS))

    def test_unseen_budget_overrun_does_not_supply_a_training_reward(self):
        trial = candidate("oncvpsp-stock", "oncvpsp", "p")
        score = {"passes": True, "cost": 1000, "ratio": .1, "errors": [.1, .0001]}
        result = select([trial], {trial["id"]: score}, "single-oncv-bayesian", 37, SEARCH)
        self.assertIsNone(result["selected"])
        self.assertEqual(result["attempts"][0]["status"], "budget-cut")
        self.assertEqual(result["charged_seconds"], SEARCH["training_core_hours"] * 3600)

    def test_donor_requires_predicted_gain_and_bounded_interpolation(self):
        def probed(delta):
            return {"seconds": 1, "levels": {"series": {"audit": value(delta)}, "seconds": {"audit": 10}}}
        data = {"ld1-m8": probed(2), "ld1-stock": probed(4), "ld1-p8": probed(6)}
        stock = {"receiver": {"drift": {"sum": [.1, 0]}},
                 "reference": {"value": value(0), "resolution": [.04, 0]}}
        spec = {"radii": {"ld1": 1}, "donor": {"radius_bohr": .92}}
        self.assertTrue(donor_prediction(data, stock, spec, LIMITS)["admitted"])
        spec["donor"]["radius_bohr"] = 1.08
        self.assertFalse(donor_prediction(data, stock, spec, LIMITS)["admitted"])

    def test_scope_comparison_requires_gain_in_both_prototypes(self):
        def pair(a, b, force=.001):
            return {"passes": True, "prototypes": {
                name: {"errors": [energy, force], "empirical_resolution": [.1, .0001]}
                for name, energy in (("first", a), ("second", b))}}
        base = pair(4, 4)
        self.assertEqual(compare(base, pair(2, 2), LIMITS)["outcome"], "resolved practical improvement")
        self.assertNotEqual(compare(base, pair(2, 3.6), LIMITS)["outcome"], "resolved practical improvement")
        self.assertNotEqual(compare(base, pair(2, 2, .003), LIMITS)["outcome"], "resolved practical improvement")


if __name__ == "__main__":
    unittest.main()
