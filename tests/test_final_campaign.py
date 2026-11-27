"""Offline verification tests for the pre-registered final PseudoForge solid campaign."""
from __future__ import annotations

import json
from pathlib import Path
import shutil
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
CAMPAIGN_DIR = ROOT / "experiments" / "final-campaign"
sys.path.insert(0, str(ROOT / "tools"))
sys.path.insert(0, str(CAMPAIGN_DIR))

import pf_design  # noqa: E402
from donor import (  # noqa: E402
    atomic_distance,
    atomic_signature,
    build_donor_transfer_plan,
    check_mechanism_compatibility,
)
from intake import write_protocol_bundle  # noqa: E402
from plot import make_figures  # noqa: E402
from provenance import build_delivery_bundle  # noqa: E402
from replay import evaluate_decision_rule, replay_campaign  # noqa: E402
from report import generate_reports  # noqa: E402
from study import (  # noqa: E402
    DECISION_RULE,
    RY_TO_MEV,
    SEEDS,
    build_blocks,
    canonical_json,
    sha256_file,
)


RETIRED_ELEMENTS = {"Si", "Ti", "Ge", "C", "Al", "Li", "Mg", "He", "Ne"}


class FinalCampaignTests(unittest.TestCase):
    def test_block_panel_excludes_retired_calibration_elements(self):
        blocks = build_blocks()
        self.assertGreaterEqual(len(blocks), 4)
        self.assertEqual(len(SEEDS), 3)
        for blk in blocks:
            self.assertNotIn(blk["element"], RETIRED_ELEMENTS)
            train_p = [p for p in blk["prototypes"] if p["split"] == "train"]
            test_p = [p for p in blk["prototypes"] if p["split"] == "test"]
            self.assertEqual(len(train_p), 1)
            self.assertEqual(len(test_p), 2)
            for p in blk["prototypes"]:
                for sp in p["species"]:
                    self.assertNotIn(sp, RETIRED_ELEMENTS)

    def test_protocol_bundles_clear_pf_design_validation(self):
        blocks = build_blocks()
        with tempfile.TemporaryDirectory() as td:
            td_path = Path(td)
            dummy_upfs = {}
            for blk in blocks:
                for _, pk in blk["partners"].items():
                    if pk not in dummy_upfs:
                        p = td_path / f"{pk}.UPF"
                        p.write_text("<UPF version=\"2.0.1\"></UPF>\n")
                        dummy_upfs[pk] = {"upf_path": str(p), "sha256": sha256_file(p)}
            refs = {"prototypes": {}}
            for blk in blocks:
                for p in blk["prototypes"]:
                    nat = len(p["p1"]) + len(p["p2_eq"])
                    refs["prototypes"][p["id"]] = {
                        "c94_meV_atom": 20.0,
                        "c94_uncertainty_meV_atom": 0.1,
                        "c94_source": "synthetic-check",
                        "dp_meV_atom": 1.0,
                        "dp_uncertainty_meV_atom": 0.05,
                        "forces_Ry_bohr": [[0.0, 0.0, 0.01 * (i + 1)] for i in range(nat)],
                        "force_uncertainty_Ry_bohr": 0.0002,
                        "elk_k_mesh": [6, 6, 6],
                    }
            for blk in blocks:
                ppath = write_protocol_bundle(
                    td_path / f"proto_{blk['block_id']}",
                    blk,
                    blk["candidates"],
                    dummy_upfs,
                    refs,
                    {
                        "strategy": "bayesian",
                        "seed": SEEDS[0],
                        "max_trials": len(blk["candidates"]),
                        "training_core_hours": blk["training_core_hours"],
                    },
                )
                loaded = pf_design.load_protocol(ppath)
                self.assertEqual(loaded["element"], blk["element"])
                self.assertEqual(loaded["search"]["training_core_hours"], blk["training_core_hours"])

    def test_atomic_signature_symmetric_and_mechanism_gate(self):
        with tempfile.TemporaryDirectory() as td:
            td_path = Path(td)
            upf_v1 = td_path / "Sn.UPF"
            upf_v1.write_text(
                "<PP_INFO>\n</PP_INFO>\n<PP_HEADER>\n"
                "  14   Z valence\n  2   Max angular momentum\n</PP_HEADER>\n"
                "<PP_MESH><PP_R>0.1 0.5 1.0 2.0 3.0</PP_R></PP_MESH>\n"
                "<PP_PSWFC>\nS  0  2.0  Wavefunction\n0.1 0.4 0.8 0.3 0.05\n"
                "D  2  10.0  Wavefunction\n0.5 0.9 0.3 0.05 0.0\n</PP_PSWFC>\n"
                "<PP_RHOATOM>0.1 0.8 1.5 0.4 0.02</PP_RHOATOM>\n"
            )
            upf_v2 = td_path / "O.UPF"
            upf_v2.write_text(
                '<UPF version="2.0.1">\n'
                '<PP_HEADER z_valence="6.0" l_max="1"/>\n'
                '<PP_MESH><PP_R>0.1 0.4 0.8 1.4 2.2</PP_R></PP_MESH>\n'
                '<PP_PSWFC><PP_CHI.1 l="0">0.2 0.7 0.5 0.1 0.0</PP_CHI.1></PP_PSWFC>\n'
                '<PP_RHOATOM>0.2 1.2 1.0 0.2 0.0</PP_RHOATOM>\n</UPF>\n'
            )
            sig_sn = atomic_signature(upf_v1)
            sig_o = atomic_signature(upf_v2)
            self.assertAlmostEqual(atomic_distance(sig_sn, sig_sn), 0.0, places=12)
            self.assertAlmostEqual(atomic_distance(sig_sn, sig_o), atomic_distance(sig_o, sig_sn), places=12)

            blocks = {b["block_id"]: b for b in build_blocks()}
            sigs = {
                "beryllium-ld1-Be": {**sig_sn, "z_valence": 2.0, "lmax": 1},
                "zinc-ld1-Zn": {**sig_sn, "z_valence": 12.0, "lmax": 2},
                "oxide-opium-O": {**sig_o, "z_valence": 6.0, "lmax": 1},
                "telluride-opium-Te": {**sig_sn, "z_valence": 16.0, "lmax": 2},
                "indium-opium-In": {**sig_sn, "z_valence": 13.0, "lmax": 2},
                "beryllium-atompaw-Be": {**sig_sn, "z_valence": 2.0, "lmax": 1},
            }
            compat = check_mechanism_compatibility(blocks["indium-opium-In"], blocks["telluride-opium-Te"], sigs["indium-opium-In"], sigs["telluride-opium-Te"])
            self.assertTrue(compat["compatible"])
            incompat_lmax = check_mechanism_compatibility(blocks["oxide-opium-O"], blocks["telluride-opium-Te"], sigs["oxide-opium-O"], sigs["telluride-opium-Te"])
            self.assertFalse(incompat_lmax["compatible"])
            incompat_eng = check_mechanism_compatibility(blocks["zinc-ld1-Zn"], blocks["telluride-opium-Te"], sigs["zinc-ld1-Zn"], sigs["telluride-opium-Te"])
            self.assertFalse(incompat_eng["compatible"])
            incompat_fam = check_mechanism_compatibility(blocks["beryllium-ld1-Be"], blocks["beryllium-atompaw-Be"], sigs["beryllium-ld1-Be"], sigs["beryllium-atompaw-Be"])
            self.assertFalse(incompat_fam["compatible"])

            plan_te = build_donor_transfer_plan(
                blocks["telluride-opium-Te"],
                [{"block": blocks["indium-opium-In"], "train_trials": [{"candidate": blocks["indium-opium-In"]["candidates"][0], "score": 0.9}]}],
                sigs,
            )
            self.assertEqual(plan_te["gate_status"], "ACCEPT_COMPATIBLE_DONORS")
            plan_o = build_donor_transfer_plan(
                blocks["oxide-opium-O"],
                [{"block": blocks["indium-opium-In"], "train_trials": [{"candidate": blocks["indium-opium-In"]["candidates"][0], "score": 0.9}]}],
                sigs,
            )
            self.assertEqual(plan_o["gate_status"], "ABSTAIN_NO_COMPATIBLE_DONOR")
            self.assertEqual(len(plan_o["selected_candidate_ids"]), len(blocks["oxide-opium-O"]["candidates"]))

    def test_decision_rule_positive_and_negative_pivot_replay(self):
        blocks = build_blocks()
        blk = blocks[0]
        stock_test = {
            "bes_zb": {"c94_err_meV_atom": 12.0, "dp_err_meV_atom": 4.0, "max_rel_err_meV_atom": 12.0, "drift_ecut_meV_atom": 0.1, "drift_total_meV_atom": 0.1, "force_err_max_Ry_bohr": 0.0050, "drift_force_qe_Ry_bohr": 0.0001, "ref_c94_unc_meV_atom": 0.5, "ref_dp_unc_meV_atom": 0.05, "ref_force_unc_Ry_bohr": 0.0003},
            "bese_zb": {"c94_err_meV_atom": 10.0, "dp_err_meV_atom": 2.0, "max_rel_err_meV_atom": 10.0, "drift_ecut_meV_atom": 0.1, "drift_total_meV_atom": 0.1, "force_err_max_Ry_bohr": 0.0040, "drift_force_qe_Ry_bohr": 0.0001, "ref_c94_unc_meV_atom": 0.2, "ref_dp_unc_meV_atom": 0.08, "ref_force_unc_Ry_bohr": 0.00025},
        }
        good_policy = {
            "bes_zb": {**stock_test["bes_zb"], "c94_err_meV_atom": -1.5, "dp_err_meV_atom": -0.3, "max_rel_err_meV_atom": 1.5, "drift_total_meV_atom": 0.2, "force_err_max_Ry_bohr": 0.0005},
            "bese_zb": {**stock_test["bese_zb"], "c94_err_meV_atom": -2.5, "dp_err_meV_atom": -0.4, "max_rel_err_meV_atom": 2.5, "drift_total_meV_atom": 0.2, "force_err_max_Ry_bohr": 0.0008},
        }
        pos = evaluate_decision_rule(blk, stock_test, good_policy, DECISION_RULE)
        self.assertTrue(pos["passes_all_three"])

        # Fails if numerical drift >= 1.0 meV/atom
        bad_drift = {**good_policy, "bes_zb": {**good_policy["bes_zb"], "drift_total_meV_atom": 1.15}}
        self.assertFalse(evaluate_decision_rule(blk, stock_test, bad_drift, DECISION_RULE)["passes_all_three"])

        # Fails if force error improvement does not exceed combined QE + AE uncertainty
        weak_force = {
            "bes_zb": {**good_policy["bes_zb"], "force_err_max_Ry_bohr": 0.0048},
            "bese_zb": {**good_policy["bese_zb"], "force_err_max_Ry_bohr": 0.0039},
        }
        self.assertFalse(evaluate_decision_rule(blk, stock_test, weak_force, DECISION_RULE)["passes_all_three"])

    def test_offline_replay_and_report_negative_pivot_branch(self):
        blocks = build_blocks()
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            refs = {"schema_version": 1, "elk_sha256": "deadbeef", "prototypes": {}}
            for blk in blocks:
                for p in blk["prototypes"]:
                    nat = len(p["p1"]) + len(p["p2_eq"])
                    refs["prototypes"][p["id"]] = {
                        "proto_id": p["id"],
                        "elk_k_mesh": [6, 6, 6],
                        "elk_binary_sha256": "deadbeef",
                        "c94_meV_atom": 20.0,
                        "c94_uncertainty_meV_atom": 0.1,
                        "c94_source": "synthetic",
                        "dp_meV_atom": 1.0,
                        "dp_uncertainty_meV_atom": 0.05,
                        "forces_Ry_bohr": [[0.0, 0.0, 0.005] for _ in range(nat)],
                        "force_uncertainty_Ry_bohr": 0.0002,
                    }
            (root / "references.json").write_text(canonical_json(refs))
            lock = {
                "lock_version": 1,
                "frozen_utc": "2026-11-27T00:00:00Z",
                "decision_rule": DECISION_RULE,
                "hardware_policy": {"physical_cores": [0, 2, 4, 6, 8, 10]},
                "seeds": [37],
                "references_sha256": sha256_file(root / "references.json"),
                "blocks": blocks[:1],
            }
            (root / "campaign-lock.json").write_text(canonical_json(lock))

            blk = blocks[0]
            bid = blk["block_id"]

            def mk_assess(protos, err_mev=12.0, fz=0.005):
                cases = []
                for p in protos:
                    nat = len(p["p1"]) + len(p["p2_eq"])
                    cases.append({"id": f"{p['id']}_eq", "measurements": [{"energy_Ry": -10.0, "forces_Ry_bohr": [[0.0, 0.0, 0.0]] * nat}]})
                    cases.append({"id": f"{p['id']}_c94", "measurements": [{"energy_Ry": -10.0 + (20.0 + err_mev) * nat / RY_TO_MEV}]})
                    cases.append({"id": f"{p['id']}_dp", "measurements": [{"energy_Ry": -10.0 + 1.0 * nat / RY_TO_MEV, "forces_Ry_bohr": [[0.0, 0.0, fz]] * nat}]})
                return {"cases": cases}

            tr_p = [p for p in blk["prototypes"] if p["split"] == "train"]
            te_p = [p for p in blk["prototypes"] if p["split"] == "test"]
            all_p = blk["prototypes"]
            sdir = root / "intake" / bid
            (sdir / "design_base_fine").mkdir(parents=True)
            (sdir / "design_kfine").mkdir(parents=True)
            (sdir / "design_base_fine" / "report.json").write_text(canonical_json({
                "results": [{"training": {**mk_assess(tr_p, 12.0), "convergence": {"levels": [{"assessment": mk_assess(tr_p, 12.0)}]}}}],
                "test": {**mk_assess(te_p, 12.0), "convergence": {"levels": [{"assessment": mk_assess(te_p, 12.0)}]}},
            }))
            (sdir / "design_kfine" / "report.json").write_text(canonical_json({
                "results": [{"training": mk_assess(tr_p, 12.0)}],
                "test": mk_assess(te_p, 12.0),
            }))
            rdir = root / "runs" / bid / "bayesian" / "seed_37"
            rdir.mkdir(parents=True)
            cand = blk["candidates"][0]
            (rdir / "report.json").write_text(canonical_json({
                "selected": cand["id"],
                "results": [{"id": cand["id"], "candidate": cand, "training": {**mk_assess(tr_p, 9.0), "convergence": {"levels": [{"assessment": mk_assess(tr_p, 9.0)}]}}}],
                "test": {**mk_assess(te_p, 9.0), "convergence": {"levels": [{"assessment": mk_assess(te_p, 9.0)}]}},
                "resource_accounting": {"training_cpu_seconds": 100.0, "training_core_hours": 0.0278},
            }))
            (rdir / "fine_confirmation.json").write_text(canonical_json(mk_assess(all_p, 9.0)))
            with self.assertRaisesRegex(ValueError, "missing frozen run"):
                replay_campaign(root)
            for policy in ("uniform", "donor"):
                empty = root / "runs" / bid / policy / "seed_37"
                empty.mkdir(parents=True)
                (empty / "report.json").write_text(canonical_json({"selected": None, "results": []}))

            summary = replay_campaign(root)
            self.assertEqual(summary["verdict"], "negative_pivot")
            self.assertEqual(summary["qualifying_blocks"], [])
            figs = make_figures(root)
            self.assertEqual(len(figs), 6)
            out = generate_reports(root)
            self.assertTrue(Path(out["decision_memo"]).is_file())
            self.assertTrue(Path(out["manuscript_pdf"]).is_file())
            self.assertIn("negative_pivot", Path(out["decision_memo"]).read_text())
            bundle = build_delivery_bundle(root, verify=True, include_native=False)
            self.assertTrue(bundle["clean_extract_verified"])


if __name__ == "__main__":
    unittest.main()
