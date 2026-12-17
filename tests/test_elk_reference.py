#!/usr/bin/env python3
"""Check reference preparation, convergence and reuse through the CLI."""

import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]


class ElkReferenceTest(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        (self.root / "Si.in").write_text("mock species file\n")
        self.count = self.root / "calls"
        self.elk = self.root / "elk"
        self.elk.write_text(f"""#!/usr/bin/env python3
import os
from pathlib import Path
deck = Path("elk.in").read_text().splitlines()
scale = float(deck[deck.index("scale") + 1])
mesh = int(deck[deck.index("ngridk") + 1].split()[0])
mode = os.getenv("PF_MOCK_DRIFT")
factor = 0.01 * mesh if mode == "diverge" else 0.01 if mode == "refine" and mesh < 12 else 0.00001
energy = scale ** 3 * factor
with Path({str(self.count)!r}).open("a") as log:
    log.write("called\\n")
Path("INFO.OUT").write_text(f"Convergence targets achieved\\n total energy : {{energy:.12f}}\\n")
""")
        self.elk.chmod(0o755)
        self.cache = self.root / "points"

    def cli(self, name, *options, drift=""):
        return subprocess.run(
            [sys.executable, str(ROOT / "tools/pf_design.py"), "--target", "Si", "--rel", "full",
             "--reference-only", "--reference-source", "elk", "--elk", str(self.elk),
             "--elk-species", str(self.root), "--elk-cache", str(self.cache),
             "--elk-volume", "diamond=40", "--elk-volume", "fcc=15", "--elk-volume", "bcc=15",
             "-o", str(self.root / name), *options],
            env={**os.environ, "PF_MOCK_DRIFT": drift}, capture_output=True, text=True,
        )

    def test_plan_and_reference_cache(self):
        plan = self.cli("preview", "--plan")
        self.assertEqual(plan.returncode, 0, plan.stderr)
        self.assertFalse(self.count.exists())
        metadata = json.loads((self.root / "preview/reference.json").read_text())
        self.assertTrue(metadata["plan_only"])
        self.assertAlmostEqual(metadata["max_reference_drift_meV_atom"], 1.)
        for name in ("first", "second"):
            result = self.cli(name)
            self.assertEqual(result.returncode, 0, result.stderr)
            meta = json.loads((self.root / name / "reference.json").read_text())
            self.assertEqual(meta["provider"], "elk")
            self.assertIn("elk/diamond/k12-rgk9-c94/INFO.OUT", meta["input_hashes"])
            archive = self.root / name / "material-inputs"
            self.assertIn("lspinorb=.true.", (archive / "diamond-eq.in").read_text())
            elk_src = (archive / "elk/diamond/k12-rgk9-c94/elk.in").read_text()
            self.assertIn("highq", elk_src)
            self.assertLess(elk_src.index("highq"), elk_src.index("ngridk"))
            evidence = json.loads((archive / "elk/metadata.json").read_text())
            self.assertEqual(set(evidence["results"]), {"diamond", "fcc", "bcc"})
            self.assertEqual(self.count.read_text().count("called"), 18)
        imported = subprocess.run(
            [sys.executable, str(ROOT / "tools/pf_design.py"), "--target", "Si", "--rel", "full",
             "--reference-only", "--material-reference", str(archive / "protocol.json"), "-o", str(self.root / "import")],
            capture_output=True, text=True,
        )
        self.assertEqual(imported.returncode, 0, imported.stderr)
        meta = json.loads((self.root / "import/reference.json").read_text())
        self.assertEqual(meta["provider"], "elk")
        self.assertIn("elk/diamond/k12-rgk9-c94/INFO.OUT", meta["input_hashes"])
        entry = next(self.cache.glob("*/INFO.OUT"))
        entry.write_text("changed\n")
        result = self.cli("tampered")
        self.assertEqual(result.returncode, 1)
        self.assertIn("cached Elk evidence checksum mismatch", result.stderr)

    def test_unconverged_reference_is_refused(self):
        result = self.cli("drift", "--elk-max-k-mesh", "12", drift="diverge")
        self.assertEqual(result.returncode, 1)
        self.assertIn("drift", result.stderr)
        self.assertIn("1.000 meV/atom", result.stderr)
        self.assertFalse((self.root / "drift/reference.json").exists())

    def test_refined_elk_mesh_keeps_separate_qe_schedule(self):
        result = self.cli("refined", drift="refine")
        self.assertEqual(result.returncode, 0, result.stderr)
        archive = self.root / "refined/material-inputs"
        provenance = json.loads((archive / "elk/metadata.json").read_text())
        points = provenance["results"]["diamond"]["points"]
        self.assertEqual([p["mesh"] for p in points if p["accepted"]], [12, 12, 16])
        protocol = json.loads((archive / "protocol.json").read_text())
        self.assertEqual(protocol["convergence"]["base_k_mesh"], [10, 10, 10])
        self.assertEqual(protocol["convergence"]["max_refinements"], 2)

    def test_pz_full_spinorbit_refusal(self):
        sys.path.insert(0, str(ROOT / "tools"))
        import pf_elk_reference as elk_ref
        with self.assertRaisesRegex(ValueError, "spin-unpolarised"):
            elk_ref.elk_input("Ge", "pz", "full", "diamond", 40.0, 8, 7.5)


if __name__ == "__main__":
    unittest.main()
