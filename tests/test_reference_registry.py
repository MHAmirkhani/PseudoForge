#!/usr/bin/env python3
"""Tests for tools/pf_reference_registry.py and 118-element reference coverage."""

from __future__ import annotations

import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
import pf_reference_registry as reg_mod  # noqa: E402


class ReferenceRegistryTests(unittest.TestCase):
    def test_coverage_map_spans_all_118_and_discloses_104_to_118(self):
        with tempfile.TemporaryDirectory() as tmp:
            acwf = Path(tmp) / "acwf.json"
            acwf.write_text(json.dumps({"BM_fit_data": {"Si-X/Diamond": {}}}), encoding="utf-8")
            elk_sp = Path(tmp) / "species"
            elk_sp.mkdir()
            (elk_sp / "Si.in").write_text("species\n", encoding="utf-8")
            cov = reg_mod.build_coverage_map(acwf_cache=acwf, elk_species_dir=elk_sp)
            self.assertEqual(cov["total_elements"], 118)
            self.assertEqual(cov["supported_elements"], 103)
            self.assertEqual(cov["unsupported_elements"][0], "Rf")
            self.assertEqual(cov["unsupported_elements"][-1], "Og")
            self.assertEqual(len(cov["unsupported_elements"]), 15)
            si = cov["elements"][13]
            self.assertEqual(si["symbol"], "Si")
            self.assertIn("acwf_pbe_scalar_unary", si["providers"])
            self.assertIn("elk_ae_unary", si["providers"])

    def test_registry_deduplication_and_tamper_detection(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            inp = root / "in.txt"
            out = root / "out.txt"
            inp.write_text("input", encoding="utf-8")
            out.write_text("output", encoding="utf-8")
            reg = reg_mod.ReferenceRegistry(root / "registry.json")
            rec = reg.register(
                composition="Si",
                prototype="diamond",
                volume_or_displacement="eq",
                xc="pbe",
                relativity="scalar",
                spin="unpolarized",
                prop="relative_energy_Ry_atom",
                method="Elk FP-LAPW",
                numerical_settings={"k_mesh": [12, 12, 12]},
                provider_version="elk:test",
                evidence_tier="all_electron_solid_unary",
                license_id="GPL-3.0-or-later",
                inputs={"volume": 40.9},
                outputs={"energy": 0.00165},
                convergence={"max_drift_meV_atom": 0.1},
                uncertainty={"drift_bound_meV_atom": 1.0},
                input_hashes={"in.txt": reg_mod._digest_file(inp)},
                output_hashes={"out.txt": reg_mod._digest_file(out)},
                domain_note="Unary diamond only",
            )
            # Duplicate call with identical hashes returns same entry cleanly
            dup = reg.register(
                composition="Si",
                prototype="diamond",
                volume_or_displacement="eq",
                xc="pbe",
                relativity="scalar",
                spin="unpolarized",
                prop="relative_energy_Ry_atom",
                method="Elk FP-LAPW",
                numerical_settings={"k_mesh": [12, 12, 12]},
                provider_version="elk:test",
                evidence_tier="all_electron_solid_unary",
                license_id="GPL-3.0-or-later",
                inputs={"volume": 40.9},
                outputs={"energy": 0.00165},
                convergence={"max_drift_meV_atom": 0.1},
                uncertainty={"drift_bound_meV_atom": 1.0},
                input_hashes={"in.txt": reg_mod._digest_file(inp)},
                output_hashes={"out.txt": reg_mod._digest_file(out)},
                domain_note="Unary diamond only",
            )
            self.assertEqual(rec["key"], dup["key"])
            self.assertTrue(reg.verify_entry(rec["key"], base_dir=root))
            out.write_text("tampered", encoding="utf-8")
            self.assertFalse(reg.verify_entry(rec["key"], base_dir=root))
            self.assertEqual(len(reg.compatible_entries(composition="Si", xc="pbe", relativity="scalar")), 1)
            self.assertEqual(len(reg.compatible_entries(composition="Si", xc="pbe", relativity="full")), 0)

    def test_elk_prepare_populates_verified_registry_entry(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "Si.in").write_text("mock species file\n", encoding="utf-8")
            elk = root / "elk"
            elk.write_text(
                "#!/usr/bin/env python3\n"
                "from pathlib import Path\n"
                "deck = Path('elk.in').read_text().splitlines()\n"
                "scale = float(deck[deck.index('scale') + 1])\n"
                "Path('INFO.OUT').write_text(f'Convergence targets achieved\\n total energy : {scale ** 3 * 0.00001:.12f}\\n')\n",
                encoding="utf-8",
            )
            elk.chmod(0o755)
            cache = root / "ref" / "elk-v1"
            out = root / "out"
            proc = subprocess.run(
                [
                    sys.executable, str(ROOT / "tools/pf_design.py"),
                    "--target", "Si", "--rel", "full", "--reference-only", "--reference-source", "elk",
                    "--elk", str(elk), "--elk-species", str(root), "--elk-cache", str(cache),
                    "--elk-volume", "diamond=40", "--elk-volume", "fcc=15", "--elk-volume", "bcc=15",
                    "-o", str(out),
                ],
                capture_output=True, text=True, check=False,
            )
            self.assertEqual(proc.returncode, 0, msg=proc.stderr + proc.stdout)
            reg_path = root / "ref" / "registry.json"
            self.assertTrue(reg_path.is_file())
            reg = reg_mod.ReferenceRegistry(reg_path)
            entries = reg.compatible_entries(composition="Si", xc="pbe", relativity="full", spin="spinorb")
            self.assertEqual(len(entries), 3)
            # Every registered phase checksum must verify against archived material-inputs!
            for row in entries:
                self.assertTrue(reg.verify_entry(row["key"], base_dir=out / "material-inputs"))


if __name__ == "__main__":
    unittest.main(verbosity=2)
