#!/usr/bin/env python3
"""Contract checks for Phase 4 deliverables: parameter completeness, transfer mappings, and configurability checklist."""
from __future__ import annotations

import json
from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
PILOT_EXP = ROOT / "experiments" / "phase4-pilots"
TRANSFER_DATA = ROOT / "data" / "transfer-mappings.json"

ENGINES = ("ld1", "oncvpsp", "uspp", "fhi98pp", "opium", "gth", "atompaw", "ape", "adpack")
ALLOWED_STATUSES = {"searchable", "lockable", "invariant", "unsupported", "hardcoded"}


class Phase4ContractTests(unittest.TestCase):
    def test_parameter_completeness_covers_all_nine_engines(self):
        path = PILOT_EXP / "parameter_completeness.json"
        if not path.is_file():
            self.skipTest("parameter_completeness.json not generated yet")
        data = json.loads(path.read_text(encoding="utf-8"))
        self.assertEqual(set(data["engines"].keys()), set(ENGINES))
        for eng in ENGINES:
            blk = data["engines"][eng]
            self.assertGreater(blk["counts"]["searchable"], 0, msg=f"{eng} missing searchable controls")
            for row in blk["parameters"]:
                self.assertIn(row["status"], ALLOWED_STATUSES)
                if row["status"] != "searchable":
                    self.assertTrue(row["non_searchable_reason"], msg=f"{eng}/{row['parameter_name']} missing reason")

    def test_versioned_transfer_mapping_covers_all_72_engine_pairs_and_eligible_live_receipts(self):
        if not TRANSFER_DATA.is_file():
            self.skipTest("data/transfer-mappings.json not generated yet")
        cat = json.loads(TRANSFER_DATA.read_text(encoding="utf-8"))
        self.assertEqual(cat["engine_pairs_total"], 72)
        self.assertEqual(cat["arm_pairs_total"], 110)
        self.assertEqual(cat["engine_pairs_eligible"], 64)
        self.assertEqual(cat["arm_pairs_eligible"], 96)
        for ep in cat["engine_pairs"]:
            self.assertNotEqual(ep["donor_engine"], ep["recipient_engine"])
            if ep["eligible"]:
                self.assertTrue(ep["mapped_roles"])
                self.assertTrue(ep["eligible_arm_pairs"])
            else:
                self.assertTrue(ep["impossibility_reasons"])
        live = PILOT_EXP / "transfer_mapping.json"
        if live.is_file():
            ldata = json.loads(live.read_text(encoding="utf-8"))
            summary = ldata["live_execution_summary"]
            self.assertEqual(summary["executed_verified"], summary["eligible_directed_arm_pairs"])
            self.assertEqual(summary["cross_engine_pairs_covered"], cat["engine_pairs_eligible"])
            self.assertEqual(summary["executed_failed"], 0)

    def test_configurability_checklist_passes_all_nine_engines(self):
        path = PILOT_EXP / "configurability_checklist.json"
        if not path.is_file():
            self.skipTest("configurability_checklist.json not generated yet")
        data = json.loads(path.read_text(encoding="utf-8"))
        self.assertTrue(data["all_passed"])
        self.assertEqual(set(data["engines"].keys()), set(ENGINES))
        for eng in ENGINES:
            blk = data["engines"][eng]
            self.assertTrue(blk["overall_pass"], msg=f"{eng} configurability checklist failed")
            for k in ("completeness_coverage", "bounds_enforced", "lock_semantics", "identity_preserved", "locked_replay_byte_exact"):
                self.assertTrue(blk[k]["pass"], msg=f"{eng}/{k} failed")


if __name__ == "__main__":
    unittest.main()
