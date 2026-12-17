#!/usr/bin/env python3
"""Unit tests for the unified search, selection, Pareto, coupled-probe, and transfer policies."""

import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))

import pf_design as design
import pf_joint_search as joint_search
import pf_material_search as material_search
import pf_native_screen as native_screen
import pf_search_policy as policy


class SearchPolicyTests(unittest.TestCase):
    def test_shared_selection_objectives_cost_accuracy_pareto(self):
        candidates = [
            {"id": "accurate-slow", "error": 0.10, "cost_seconds": 20.0, "passes": True},
            {"id": "knee-balanced", "error": 0.15, "cost_seconds": 3.0, "passes": True},
            {"id": "cheap-loose", "error": 0.80, "cost_seconds": 2.0, "passes": True},
            {"id": "dominated-bad", "error": 0.50, "cost_seconds": 10.0, "passes": True},
            {"id": "infeasible", "error": 0.01, "cost_seconds": 0.5, "passes": False},
        ]
        by_acc = policy.rank_candidates(
            candidates, "accuracy",
            get_id=lambda r: r["id"], get_error=lambda r: r["error"],
            get_cost=lambda r: r["cost_seconds"], get_passes=lambda r: r["passes"],
        )
        by_cost = policy.rank_candidates(
            candidates, "cost",
            get_id=lambda r: r["id"], get_error=lambda r: r["error"],
            get_cost=lambda r: r["cost_seconds"], get_passes=lambda r: r["passes"],
        )
        by_pareto = policy.rank_candidates(
            candidates, "pareto",
            get_id=lambda r: r["id"], get_error=lambda r: r["error"],
            get_cost=lambda r: r["cost_seconds"], get_passes=lambda r: r["passes"],
        )
        self.assertEqual(by_acc["selected_id"], "accurate-slow")
        self.assertEqual(by_cost["selected_id"], "cheap-loose")
        self.assertEqual(by_pareto["frontier_ids"], ["accurate-slow", "knee-balanced", "cheap-loose"])
        self.assertNotIn("dominated-bad", by_pareto["frontier_ids"])
        self.assertNotIn("infeasible", by_pareto["ordered_ids"])
        self.assertEqual(by_pareto["selected_id"], "knee-balanced")

        # Verify pf_design.pareto agrees on the same underlying points.
        results = [
            {"id": c["id"], "training": {"passes": c["passes"], "worst_normalized_error": c["error"], "cost_seconds": c["cost_seconds"]}}
            for c in candidates
        ]
        self.assertEqual(design.pareto(results), ["accurate-slow", "knee-balanced", "cheap-loose"])

    def test_pareto_cohorts_separates_noncomparable_and_allows_shared_ae(self):
        records = [
            {"id": "nc-cutoff", "engine": "oncvpsp", "family": "nc", "valence_electrons": 4,
             "consumer": "qe", "format": "upf", "passes": True, "error": 0.001, "cost_seconds": 5.0,
             "comparator_mode": "cutoff"},
            {"id": "paw-cutoff", "engine": "atompaw", "family": "paw", "valence_electrons": 4,
             "consumer": "qe", "format": "upf", "passes": True, "error": 0.002, "cost_seconds": 3.0,
             "comparator_mode": "cutoff"},
            {"id": "nc-ae", "engine": "fhi98pp", "family": "nc", "valence_electrons": 4,
             "consumer": "abinit", "format": "cpi", "passes": True, "error": 0.25, "cost_seconds": 8.0,
             "comparator_mode": "material_reference"},
            {"id": "paw-ae", "engine": "ld1", "family": "paw", "valence_electrons": 12,
             "consumer": "qe", "format": "upf", "passes": True, "error": 0.12, "cost_seconds": 14.0,
             "comparator_mode": "material_reference"},
        ]
        summary = policy.pareto_cohorts(records, selection="pareto")
        self.assertIn("non_comparability_note", summary)
        self.assertEqual(len(summary["cohorts"]), 4)
        cross = summary["cross_cohort_material"]
        self.assertIsNotNone(cross)
        self.assertTrue(cross["validity_domain"]["comparable_on_ae_reference"])
        self.assertEqual(cross["validity_domain"]["formulations_included"], ["nc", "paw"])
        self.assertEqual(cross["validity_domain"]["consumers_included"], ["abinit", "qe"])
        self.assertEqual(set(cross["frontier_ids"]), {"nc-ae", "paw-ae"})

    def test_overall_material_recommendation_respects_selection_and_audit_lock(self):
        def assess_fn(error, cost, passes=True):
            return {"resolved": True, "passes": passes, "error": error, "drift": 0.005,
                    "cost_seconds": cost, "consumer": "qe"}

        def mk_trial(tid, error, cost):
            return {"id": tid, "binary_variant": None, "status": "generated",
                    "output": tid + ".UPF", "sha256": tid, "options": {}, "binary": {},
                    "valence_electrons": 4, "material_training": assess_fn(error, cost)}

        # Case 1: cross-formulation Pareto favors fast accurate PAW over slower slightly lower-error NC.
        arms = [
            {"engine": "oncvpsp", "family": "nc",
             "trials": [mk_trial("stock", 0.50, 20.0), mk_trial("nc-best", 0.10, 30.0)]},
            {"engine": "ld1", "family": "paw",
             "trials": [mk_trial("stock", 0.60, 4.0), mk_trial("paw-knee", 0.12, 5.0)]},
            {"engine": "uspp", "family": "us",
             "trials": [mk_trial("stock", 0.70, 2.0), mk_trial("us-cheap", 0.45, 2.0)]},
        ]

        def mock_assess(mod, proto, row, out, pw, env, stop, split):
            return assess_fn(row["material_training"]["error"], row["material_training"]["cost_seconds"], True)

        report_pareto = {}
        with tempfile.TemporaryDirectory() as folder, patch("pf_material_search.assess", side_effect=mock_assess):
            material_search.qualify(design, {"valence_electrons": 4}, Path(folder), arms, report_pareto,
                                    "pw", {}, None, 0.01, selection="pareto")
        self.assertEqual(len(report_pareto["material_recommendations"]), 3)
        self.assertEqual(report_pareto["overall_material_recommendation"]["engine"], "ld1")
        self.assertEqual(report_pareto["overall_material_recommendation"]["family"], "paw")
        self.assertEqual(report_pareto["overall_material_recommendation"]["validity_domain"]["scope"], "cross-formulation")

        # Case 2: if top training arm fails audit, do not leak audit result to promote runner-up.
        arms_fail = [
            {"engine": "oncvpsp", "family": "nc",
             "trials": [mk_trial("stock", 0.50, 10.0), mk_trial("nc-top", 0.05, 5.0)]},
            {"engine": "ld1", "family": "paw",
             "trials": [mk_trial("stock", 0.60, 10.0), mk_trial("paw-second", 0.20, 6.0)]},
        ]

        def fail_top_audit(mod, proto, row, out, pw, env, stop, split):
            passes = not (row["id"] == "nc-top" and split == "audit")
            return assess_fn(row["material_training"]["error"], row["material_training"]["cost_seconds"], passes)

        report_leak = {}
        with tempfile.TemporaryDirectory() as folder, patch("pf_material_search.assess", side_effect=fail_top_audit):
            material_search.qualify(design, {"valence_electrons": 4}, Path(folder), arms_fail, report_leak,
                                    "pw", {}, None, 0.01, selection="accuracy")
        self.assertNotIn("overall_material_recommendation", report_leak)
        self.assertEqual([r["family"] for r in report_leak["material_recommendations"]], ["paw"])

    def test_proposals_cover_same_and_opposite_sign_coupled_corners(self):
        axes = {
            "radius:s": joint_search.Axis(2.0, 1.5, 2.5, 0.1),
            "radius:p": joint_search.Axis(2.0, 1.5, 2.5, 0.1),
            "lloc": joint_search.Axis(1, choices=(0, 1, 2)),
        }
        items = list(joint_search.proposals(axes, {}, step=1.0, single_first=True, coupling="all"))
        # First proposals remain single-axis moves starting with negative then positive radius:s.
        self.assertEqual(items[0], {"radius:s": 1.9})
        self.assertEqual(items[1], {"radius:s": 2.1})
        # All 4 coupled radius:s x radius:p quadrants must be generated without duplicates.
        rp_pairs = {(p.get("radius:s"), p.get("radius:p")) for p in items if "radius:s" in p and "radius:p" in p}
        self.assertEqual(rp_pairs, {(1.9, 1.9), (1.9, 2.1), (2.1, 1.9), (2.1, 2.1)})
        serialized = [tuple(sorted(p.items())) for p in items]
        self.assertEqual(len(serialized), len(set(serialized)))

    def test_coarse_restart_escapes_stock_plateau_and_logs_resolution_stop(self):
        def make_trial(tid, options, values, decision):
            r = values.get("rcut_scale", 1.0)
            # Flat plateau for 0.85..1.15 equal to stock; genuine basin around 0.80.
            err = 0.05 + (r - 0.80) ** 2 if r <= 0.82 else 0.50
            return {
                "id": tid, "status": "generated", "options": options, "binary_variant": None,
                "search_values": values, "decision": decision, "valence_electrons": 4,
                "material_training": {"resolved": True, "passes": True, "drift": 0.001, "error": err},
            }

        spaces = {("oncvpsp", "nc"): {"rcut_scale": joint_search.Axis(1.0, 0.75, 1.25, 0.1)}}
        arm = {"engine": "oncvpsp", "family": "nc", "trials": [make_trial("stock", {}, {}, {})]}
        for idx in range(50):
            choice = joint_search.next_trial(arm, [arm], spaces, transfer=False)
            if choice is None:
                break
            options, values, decision = choice
            arm["trials"].append(make_trial(f"p{idx}", options, values, decision))
        else:
            self.fail("local+coarse search did not terminate within 50 steps")

        status = arm["optimization"]
        self.assertTrue(status["coarse_attempted"])
        self.assertEqual(status["state"], "locally converged")
        center = next(row for row in arm["trials"] if row["id"] == status["center"])
        self.assertAlmostEqual(center["options"]["rcut_scale"], 0.8, places=4)
        stop = status["resolution_stop"]
        self.assertEqual(stop["state"], "locally converged")
        self.assertEqual(stop["directions_tested"], ["rcut_scale"])
        self.assertEqual(stop["remaining_feasible_moves"], 0)
        self.assertTrue(stop["all_neighbors_comparable"])

    def test_bidirectional_transfer_reopens_parked_arm(self):
        def score(err):
            return {"resolved": True, "error_Ry_atom": err, "drift_Ry_atom": 1e-5, "valence_electrons": 4}

        oncv = {
            "engine": "oncvpsp", "family": "nc",
            "trials": [
                {"id": "stock", "status": "generated", "binary_variant": None, "options": {}, "cutoff_comparison": score(0.004)},
                {"id": "oncv-lloc", "status": "generated", "binary_variant": None, "options": {"lloc": 1},
                 "search_values": {"lloc": 1}, "cutoff_comparison": score(0.001)},
            ],
        }
        opium = {
            "engine": "opium", "family": "nc",
            "optimization": {"state": "locally converged", "center": "stock", "sweeps": []},
            "trials": [
                {"id": "stock", "status": "generated", "binary_variant": None, "options": {}, "cutoff_comparison": score(0.002)},
                {"id": "opium-r", "status": "generated", "binary_variant": None, "options": {"rcut_scale": 0.95},
                 "search_values": {"rcut_scale": 0.95}, "cutoff_comparison": score(0.0015)},
            ],
        }
        spaces = {
            ("oncvpsp", "nc"): {"lloc": joint_search.Axis(0, choices=(0, 1)), "rcut_scale": joint_search.Axis(1.0, 0.8, 1.2, 0.05)},
            ("opium", "nc"): {"lloc": joint_search.Axis(0, choices=(0, 1)), "rcut_scale": joint_search.Axis(1.0, 0.8, 1.2, 0.05)},
        }
        # Parked/converged opium arm reopens when oncvpsp offers an unexplored transferable control.
        proposal = joint_search.next_trial(opium, [oncv, opium], spaces, transfer=True)
        self.assertIsNotNone(proposal)
        options, values, decision = proposal
        self.assertEqual(decision["kind"], "transfer")
        self.assertEqual(decision["donor"]["engine"], "oncvpsp")
        self.assertEqual(options, {"lloc": 1})
        self.assertEqual(opium["optimization"]["state"], "searching")

    def test_cli_selection_pareto_validation(self):
        import json
        template = (
            "&CONTROL\n calculation='scf', pseudo_dir='{{PSEUDO_DIR}}', outdir='{{OUTDIR}}', prefix='{{PREFIX}}', tprnfor=.true., tstress=.true.\n/\n"
            "&SYSTEM\n ibrav=1, celldm(1)=__CELL__, nat=1, ntyp=1, ecutwfc={{ECUTWFC}}, ecutrho={{ECUTRHO}}\n/\n"
            "&ELECTRONS\n conv_thr=1d-10\n/\nATOMIC_SPECIES\n Si 28.085 {{UPF}}\nATOMIC_POSITIONS crystal\n Si 0 0 0\nK_POINTS gamma\n"
        )
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            for split, cell in (("train", 10), ("test", 11)):
                (root / f"{split}.in").write_text(template.replace("__CELL__", str(cell)))
            base = {
                "schema_version": 1, "element": "Si", "xc": "pbe", "relativity": "scalar", "repeats": 1,
                "candidates": [{"id": "si", "engine": "ld1", "family": "paw", "profile": "psl-high",
                                "options": {}, "ecutwfc": 30, "ecutrho": 240}],
                "benchmarks": [{"id": split, "split": split, "input": f"{split}.in",
                                "reference": {"source": "synthetic unit-test fixture, not physical reference data",
                                              "kind": "synthetic-test", "xc": "pbe", "relativity": "scalar",
                                              "forces_Ry_bohr": [[0, 0, 0]]},
                                "tolerances": {"force_max_Ry_bohr": 0.001}} for split in ("train", "test")],
            }
            proto_pareto = root / "protocol_pareto.json"
            proto_pareto.write_text(json.dumps({**base, "selection": "pareto"}))
            loaded = design.load_protocol(proto_pareto)
            self.assertEqual(loaded["selection"], "pareto")

            proto = root / "protocol.json"
            proto.write_text(json.dumps(base))
            # Verify --selection pareto overrides protocol.json cleanly via --plan
            out = root / "out"
            rc = design.main(["--plan", "--selection", "pareto", "-o", str(out), str(proto)])
            self.assertEqual(rc, 0)
            report = json.loads((out / "report.json").read_text())
            self.assertEqual(report["selection_objective"], "pareto")

            # Verify --selection with --resume raises SystemExit(2)
            with self.assertRaises(SystemExit) as ctx:
                design.main(["--resume", "--selection", "cost", "-o", str(out)])
            self.assertEqual(ctx.exception.code, 2)

    def test_consumer_override_parses_paths_and_repeated_flags(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder) / "UpperCaseDir"
            root.mkdir()
            ab_bin = root / "abinit"
            omx_bin = root / "openmx-launch"
            for exe in (ab_bin, omx_bin):
                exe.write_text("#!/bin/sh\nexit 0\n")
                exe.chmod(0o755)
            parsed = native_screen._parse_consumer_overrides([f"cpi={ab_bin}", f"openmx={omx_bin}"])
            self.assertEqual(parsed["cpi"], str(ab_bin))
            self.assertEqual(parsed["openmx"], str(omx_bin))
            resolved_cpi = native_screen._resolve_consumer_for_fmt(design, "cpi", parsed["cpi"], None)
            self.assertTrue(resolved_cpi["available"])
            self.assertEqual(resolved_cpi["consumer"], "abinit")
            self.assertEqual(resolved_cpi["path"], str(ab_bin))

    def test_active_profile_isolates_prior_stock_ghost_on_fallback(self):
        axes = {
            "radius:s": joint_search.Axis(1.89, 1.5, 2.3, 0.1),
            "radius:p": joint_search.Axis(1.89, 1.5, 2.3, 0.1),
        }
        arm = {
            "engine": "oncvpsp",
            "family": "nc",
            "profile": "sg15",
            "active_profile": "pseudoforge-auto",
            "optimization": {"state": "searching", "sweeps": [], "level": 0, "center": "auto-start"},
            "trials": [
                {
                    "id": "stock",
                    "profile": "sg15",
                    "status": "failed",
                    "binary_variant": None,
                    "options": {},
                    "ghost_check": {"status": "detected", "channels": ["p"], "source": "ONCVPSP"},
                },
                {
                    "id": "auto-start",
                    "profile": "pseudoforge-auto",
                    "status": "generated",
                    "binary_variant": None,
                    "output": "oncvpsp-nc/auto-start/pseudos/Si.UPF",
                    "sha256": "auto",
                    "options": {},
                    "search_values": {},
                    "ghost_check": {"status": "clear"},
                    "material_training": {"resolved": True, "passes": False, "error": 1.2, "drift": 0.01, "cost_seconds": 5.0},
                },
            ],
        }
        proposal = joint_search.next_trial(arm, [arm], {("oncvpsp", "nc"): axes}, transfer=False, tolerance=0.01)
        self.assertIsNotNone(proposal)
        _, _, decision = proposal
        self.assertNotEqual(decision["kind"], "ghost_repair")
        self.assertEqual(decision["parent"], "auto-start")


if __name__ == "__main__":
    unittest.main(verbosity=2)
