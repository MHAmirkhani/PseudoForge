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

    def test_separate_elk_and_acwf_comparison_never_averages_and_flags_disagreement(self):
        sys.path.insert(0, str(ROOT / "tools"))
        import pf_delta_factor as df
        vols = df.seven_equidistant_volumes(20.0)
        # Quadratic E(V) around V0=20, V0_shifted=20.3 (larger disagreement)
        elk_e = [-10.0 + 0.05 * (v - 20.0) ** 2 for v in vols]
        acwf_agree_e = [-12.0 + 0.05 * (v - 20.0) ** 2 for v in vols]
        acwf_disagree_e = [-12.0 + 0.12 * (v - 20.6) ** 2 for v in vols]
        cand_e = [-8.0 + 0.051 * (v - 20.02) ** 2 for v in vols]

        elk_fit = df.fit_birch_murnaghan(vols, elk_e)
        agree_fit = df.fit_birch_murnaghan(vols, acwf_agree_e)
        disagree_fit = df.fit_birch_murnaghan(vols, acwf_disagree_e)
        cand_fit = df.fit_birch_murnaghan(vols, cand_e)

        res_ok = df.compare_references_separately(
            elk_fit=elk_fit, acwf_fit=agree_fit, candidate_fit=cand_fit,
            elk_abs_error_meV_atom=1.2, acwf_abs_error_meV_atom=1.35,
        )
        self.assertFalse(res_ok["averaged"])
        self.assertEqual(res_ok["agreement_gate"]["status"], "AGREE")
        self.assertIsNotNone(res_ok["elk"]["delta_meV_atom"])
        self.assertIsNotNone(res_ok["acwf"]["delta_meV_atom"])
        self.assertAlmostEqual(res_ok["elk"]["abs_error_meV_atom"], 1.2)
        self.assertAlmostEqual(res_ok["acwf"]["abs_error_meV_atom"], 1.35)

        res_flag = df.compare_references_separately(
            elk_fit=elk_fit, acwf_fit=disagree_fit, candidate_fit=cand_fit,
            elk_abs_error_meV_atom=1.2, acwf_abs_error_meV_atom=2.4,
            delta_agreement_threshold_meV_atom=0.5, abs_agreement_threshold_meV_atom=0.5,
        )
        self.assertFalse(res_flag["averaged"])
        self.assertEqual(res_flag["agreement_gate"]["status"], "FLAGGED_DISAGREEMENT")
        self.assertGreaterEqual(len(res_flag["agreement_gate"]["flags"]), 2)
        self.assertNotIn("mean", res_flag)

    def test_point_honors_omp_threads_without_blas_oversubscription(self):
        sys.path.insert(0, str(ROOT / "tools"))
        import pf_elk_reference as elk_mod
        with tempfile.TemporaryDirectory(prefix="pf-elk-omp-") as td:
            root = Path(td)
            species = root / "Fe.in"
            species.write_text("'Fe'\n")
            binary = root / "elk-lapw"
            binary.write_text("#!/bin/sh\nexit 0\n")
            binary.chmod(0o755)
            cache = root / "cache"
            cache.mkdir()
            seen = {}

            class FakeDesign:
                @staticmethod
                def digest(p):
                    return "abc"
                @staticmethod
                def execute(cmd, work, log, env, timeout, deadline=None, check_stop=None):
                    seen["env"] = dict(env)
                    (work / "INFO.OUT").write_text("Convergence targets achieved\n total energy : -10.0\n")
                    log.write_text("ok\n")
                @staticmethod
                def write_json(path, data):
                    path.write_text(json.dumps(data))
                @staticmethod
                def sync_evidence(files, root):
                    pass
                @staticmethod
                def sync_directory(d):
                    pass

            val, entry, reused = elk_mod.point(
                FakeDesign, cache, "tasks\n0\n", binary, species, "abc",
                {"binary_sha256": "abc", "species_sha256": "abc"}, lambda: None, 1e18, omp_threads=4,
            )
            self.assertFalse(reused)
            self.assertAlmostEqual(val, -20.0)
            self.assertEqual(seen["env"]["OMP_NUM_THREADS"], "4")
            self.assertEqual(seen["env"]["OPENBLAS_NUM_THREADS"], "1")
            self.assertEqual(seen["env"]["MKL_NUM_THREADS"], "1")

    def test_basis_dominated_drift_refines_rgkmax_not_k_mesh(self):
        rgk_elk = self.root / "elk-rgk"
        rgk_elk.write_text("""#!/usr/bin/env python3
from pathlib import Path
deck = Path("elk.in").read_text().splitlines()
scale = float(deck[deck.index("scale") + 1])
rgk = float(deck[deck.index("rgkmax") + 1])
# Strong basis error at rgk=7.5, converged by rgk>=9.0 regardless of k-mesh.
factor = 0.01 if rgk < 8.5 else 0.00001
energy = scale ** 3 * factor
Path("INFO.OUT").write_text(f"Convergence targets achieved\\n total energy : {energy:.12f}\\n")
""")
        rgk_elk.chmod(0o755)
        result = subprocess.run(
            [sys.executable, str(ROOT / "tools/pf_design.py"), "--target", "Si", "--rel", "full",
             "--reference-only", "--reference-source", "elk", "--elk", str(rgk_elk),
             "--elk-species", str(self.root), "--elk-cache", str(self.root / "rgk-cache"),
             "--elk-volume", "diamond=40", "--elk-volume", "fcc=15", "--elk-volume", "bcc=15",
             "-o", str(self.root / "rgk-refined")],
            capture_output=True, text=True,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("basis drift vs", result.stdout)
        self.assertIn("rgkmax 7.5->9->10", result.stdout)
        provenance = json.loads((self.root / "rgk-refined/material-inputs/elk/metadata.json").read_text())
        points = provenance["results"]["diamond"]["points"]
        accepted = [(p["mesh"], p["rgkmax"]) for p in points if p["accepted"]]
        self.assertEqual(accepted, [(8, 9.0), (8, 10.0), (12, 10.0)])


if __name__ == "__main__":
    unittest.main()
