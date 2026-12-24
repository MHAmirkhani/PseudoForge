#!/usr/bin/env python3
"""Physics-oriented regression tests; solver fixtures are never reference data."""
import copy
import importlib.util
import json
import os
from pathlib import Path
import signal
import subprocess
import sys
import tempfile
import time
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "examples/engine-pairs"))
sys.path.insert(0, str(ROOT / "tools"))
import pf_auto_reference
from pf_native_screen import archive_native_inputs, measured_probes, refine_radius
from pf_joint_search import Axis, encode, next_trial, resolved_score, stock_values
from pf_cutoff_reference import upf_identity
from pf_material_search import audit_difference, qualify

spec = importlib.util.spec_from_file_location("pf_design", ROOT / "tools/pf_design.py")
design = importlib.util.module_from_spec(spec)
spec.loader.exec_module(design)

paired_spec = importlib.util.spec_from_file_location(
    "evaluate_qe", ROOT / "examples/engine-pairs/evaluate_qe.py")
paired = importlib.util.module_from_spec(paired_spec)
paired_spec.loader.exec_module(paired)

TEMPLATE = """&CONTROL
 calculation='scf', pseudo_dir='{{PSEUDO_DIR}}', outdir='{{OUTDIR}}', prefix='{{PREFIX}}', tprnfor=.true., tstress=.true.
/
&SYSTEM
 ibrav=1, celldm(1)=10, nat=1, ntyp=1, ecutwfc={{ECUTWFC}}, ecutrho={{ECUTRHO}}
/
&ELECTRONS
 conv_thr=1d-10
/
ATOMIC_SPECIES
 Si 28.085 {{UPF}}
ATOMIC_POSITIONS crystal
 Si 0 0 0
K_POINTS gamma
! CASE
"""


class PairedEvidenceTests(unittest.TestCase):
    @unittest.skipUnless(hasattr(os, "pidfd_open") and hasattr(signal, "pidfd_send_signal") and Path("/proc").is_dir(),
                         "requires Linux process handles")
    def test_deadline_terminates_a_solver_child_in_another_process_group(self):
        source = """import os, subprocess, sys
from pathlib import Path
child = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(20)"], start_new_session=True)
Path("child.pid").write_text(str(child.pid))
child.wait()
"""
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            with self.assertRaisesRegex(ValueError, "wall budget exhausted"):
                design.execute([sys.executable, "-c", source], root, root / "log", os.environ,
                               timeout=15, deadline=time.monotonic() + 0.75)
            pid = int((root / "child.pid").read_text())
            proc = Path(f"/proc/{pid}/stat")
            for _ in range(25):
                try:
                    if proc.read_text().rsplit(")", 1)[1].split()[0] in ("Z", "X"):
                        return
                except FileNotFoundError:
                    return
                time.sleep(.02)
            if Path(f"/proc/{pid}/cwd").resolve() == root:
                os.kill(pid, signal.SIGKILL)
            self.fail("the detached solver rank survived the training deadline")

    def test_qe_scf_retry_keeps_first_log_and_original_physical_settings(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            job = root / "initial"
            job.mkdir()
            deck = (f"&CONTROL\n outdir='{job / 'scratch'}'\n/\n&SYSTEM\n ecutwfc=40\n/\n"
                    "&ELECTRONS\n conv_thr=1.d-10, mixing_beta=0.3\n/\n")
            calls = []

            def execute(_cmd, cwd, out, _env, _timeout, stdin, **_kwargs):
                calls.append((cwd, stdin.decode()))
                out.write_text("convergence NOT achieved after 100 iterations\nJOB DONE.\n" if len(calls) == 1
                               else "!    total energy = -9.0 Ry\nJOB DONE.\n")
                return 1

            with patch.object(design, "execute", side_effect=execute):
                value, _ = design.qe_scf_point(
                    {"timeout_seconds": 30, "convergence": {"max_refinements": 1}}, job, deck, "mock", {},
                    nat=1, deadline=None, check_stop=None, evidence_root=root,
                )
            self.assertTrue(value["scf_retry"])
            self.assertEqual(value["energy_Ry"], -9.0)
            self.assertIn("NOT achieved", (job / "output.out").read_text())
            retried = calls[1][1]
            self.assertIn("mixing_beta=0.15", retried)
            self.assertIn("electron_maxstep=200", retried)
            self.assertIn("conv_thr=1.d-10", retried)
            self.assertIn("ecutwfc=40", retried)
            self.assertIn(str(job / "scf-retry/scratch"), retried)

    def test_qe_refines_only_when_drift_requires_it_and_rechecks_at_a_new_base(self):
        cases = [
            {"id": "a", "composition": ["Si"], "tolerances": {}, "reference": {"energy_Ry": 0.0}},
            {"id": "b", "relative_to": "a", "composition": ["Si"],
             "tolerances": {"relative_energy_Ry_atom": 0.005}, "reference": {"energy_Ry": 0.003}},
        ]
        energies = (0.010, 0.008, 0.003, 0.0032, 0.0033)
        candidate = {"ecutwfc": 40, "ecutrho": 160}
        base_mesh, fine_mesh = [4] * 3, [6] * 3
        protocol = {"convergence": {
            "base_k_mesh": base_mesh, "tolerance_fraction": 0.2, "max_refinements": 1,
            "levels": [{"ecutwfc": 50, "ecutrho": 200, "k_mesh": base_mesh},
                       {"ecutwfc": 50, "ecutrho": 200, "k_mesh": fine_mesh}],
        }}

        def fake_run(*args, index=0, **kwargs):
            ratio = abs(energies[index] - 0.003) / 0.005
            return {"cases": [{"id": "a", "measurements": [{"energy_Ry": -10.0}]},
                              {"id": "b", "measurements": [{"energy_Ry": -10.0 + energies[index]}]}],
                    "worst_normalized_error": ratio, "passes": ratio <= 1, "cost_seconds": 1}

        with patch.object(design, "run_cases", side_effect=fake_run) as mock:
            result = design.evaluate(protocol, candidate, None, cases, None, {})
        self.assertTrue(result["passes"])
        self.assertEqual(mock.call_count, 5)
        final = result["convergence"]
        self.assertEqual(final["base_settings"]["k_mesh"], fine_mesh)
        self.assertEqual(final["levels"][-1]["settings"]["k_mesh"], [8] * 3)
        self.assertFalse(final["refinement_history"][0]["levels"][-1]["from_base"]["passes"])
        self.assertEqual(result["qualification_scf_seconds"], 5)
        protocol["convergence"]["max_refinements"] = 0
        with patch.object(design, "run_cases", side_effect=fake_run) as mock:
            result = design.evaluate(protocol, candidate, None, cases, None, {})
        self.assertFalse(result["passes"])
        self.assertEqual(mock.call_count, 3)

    def test_improvement_must_exceed_drift_and_pass_the_test(self):
        def trial(error, drift, *, passes=True):
            metric = "relative_energy_Ry_atom"
            return {"test": {"passes": passes, "convergence": {"passes": True, "levels": [{
                "assessment": {"cases": [{"errors": {metric: error / paired.RY_TO_MEV}}]},
                "from_base": {"changes": {"si": {metric: drift / paired.RY_TO_MEV}}},
                "from_previous": {"changes": {"si": {metric: drift / paired.RY_TO_MEV}}},
            }]}}}
        default = trial(1.8, 0.1)
        better = paired.paired_result(default, trial(1.0, 0.1))
        self.assertEqual(better["outcome"], "improved")
        self.assertAlmostEqual(better["improvement_percent"], 100 * 0.8 / 1.8)
        self.assertEqual(paired.paired_result(default, trial(1.7, 0.1))["outcome"],
                         "within_numerical_drift")
        failed = paired.paired_result(default, trial(1.0, 0.1, passes=False))
        self.assertIsNone(failed["improvement_percent"])
        self.assertEqual(paired.paired_result(default, None)["outcome"], "no_feasible_alternative")


class AutomaticReferenceTests(unittest.TestCase):
    def test_catalog_builds_distinct_splits_and_refuses_corrupt_cache(self):
        with tempfile.TemporaryDirectory() as work:
            directory = Path(work)
            cached = directory / "cache.json"
            fits = {f"Si-X/{phase}": {"min_volume": 20, "bulk_modulus_ev_ang3": .6, "bulk_deriv": 4}
                    for phase in ("Diamond", "FCC", "BCC")}
            raw = json.dumps({"BM_fit_data": fits,
                              "num_atoms_in_sim_cell": dict(zip(fits, (2, 1, 1)))}).encode()
            cached.write_bytes(raw)
            with patch.object(pf_auto_reference, "SHA256", design.hashlib.sha256(raw).hexdigest()):
                path = pf_auto_reference.prepare(
                    directory, "Si", ["diamond", "fcc", "bcc"], None, wave=90, rho=360, cache=cached)
                protocol = json.loads(path.read_text())
                self.assertEqual(protocol["valence_electrons"], 4)
                self.assertEqual([(c["split"], c["group"]) for c in protocol["benchmarks"][::2]],
                                 [("train", "diamond"), ("test", "fcc"), ("audit", "bcc")])
                self.assertGreater(protocol["benchmarks"][1]["reference"]["energy_Ry"], 0)
                tuned = pf_auto_reference.prepare(
                    directory, "Si", ["diamond", "fcc", "bcc"], None, wave=90, rho=360, cache=cached,
                    base_mesh=10, fine_mesh=12)
                levels = json.loads(tuned.read_text())["convergence"]
                self.assertEqual(levels["base_k_mesh"], [10, 10, 10])
                self.assertEqual([row["k_mesh"] for row in levels["levels"]], [[10, 10, 10], [12, 12, 12]])
                with self.assertRaisesRegex(ValueError, "base < fine"):
                    pf_auto_reference.prepare(directory, "Si", ["diamond", "fcc", "bcc"], None, wave=90, rho=360,
                                              cache=cached, base_mesh=12, fine_mesh=10)
                cached.write_bytes(b"{}")
                with self.assertRaisesRegex(ValueError, "checksum"):
                    pf_auto_reference.fetch_reference(cached)

    def test_numeric_probes_use_values_from_the_stock_input(self):
        with tempfile.TemporaryDirectory() as work:
            project = Path(work)
            inputs = project / "inputs"
            inputs.mkdir()
            (inputs / "He.adpack.inp").write_text("grid.num 15000\n")
            (inputs / "Si.dat").write_text("# l, rc, ep, ncon, nbas, qcut\n0 1.4 -0.1 3 7 5.0\n")
            self.assertEqual(measured_probes("adpack", "He", project),
                             [{"engine_options": ["grid.num=12000"]}, {"engine_options": ["grid.num=18000"]}])
            self.assertEqual(measured_probes("oncvpsp", "Si", project),
                             [{"engine_options": ["qcut.s=4.5"]}, {"engine_options": ["qcut.s=5.5"]}])

    def test_native_radius_refines_a_measured_boundary(self):
        def row(name, options, status):
            return {"id": name, "binary_variant": None, "options": options, "status": status}

        outcomes = [row("stock", {}, "failed"), row("probe-01", {"rcut_scale": .96}, "generated"),
                    row("probe-02", {"rcut_scale": 1.04}, "failed")]
        self.assertEqual(refine_radius(outcomes), {"options": {"rcut_scale": .98},
                                                  "generated_scale": .96, "refused_scale": 1.0})
        outcomes[0]["status"] = outcomes[2]["status"] = "generated"
        self.assertIsNone(refine_radius(outcomes))


class JointSearchTests(unittest.TestCase):
    def test_supplied_native_decks_are_snapshotted_and_hash_checked(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            source = root / "input with spaces"
            source.mkdir()
            deck = source / "Si.adpack.inp"
            deck.write_text("eq.type sdirac\n")
            output = root / "project"
            result = archive_native_inputs(design, [f"adpack={source}"], output)["adpack"]
            snapshot = output / result["directory"]
            deck.write_text("eq.type dirac\n")
            self.assertEqual((snapshot / deck.name).read_text(), "eq.type sdirac\n")
            design.verify_inputs(snapshot, result["hashes"])
            (snapshot / deck.name).write_text("eq.type dirac\n")
            with self.assertRaises(ValueError):
                design.verify_inputs(snapshot, result["hashes"])

    def test_refines_both_directions_around_new_center_and_tracks_each_engine(self):
        def trial(name, options, values, decision, *, drift=0, resolved=True):
            radius = values.get("rcut_scale", 1.)
            return {"id": name, "status": "generated", "options": options, "binary_variant": None,
                    "search_values": values, "decision": decision, "valence_electrons": 4,
                    "material_training": {"resolved": resolved, "passes": True, "drift": drift,
                                          "error": .01 + (radius - 1.125)**2}}

        spaces = {(engine, "nc"): {"rcut_scale": Axis(1., .75, 1.25, .1)} for engine in ("oncvpsp", "opium")}
        arms = [{"engine": engine, "family": "nc", "trials": [trial("stock", {}, {}, {})]}
                for engine in ("oncvpsp", "opium")]
        self.assertEqual(next_trial(arms[0], arms, spaces, transfer=False)[0], {"rcut_scale": .9})
        self.assertEqual(next_trial(arms[1], arms, spaces, transfer=False)[0], {"rcut_scale": .9})
        for arm in arms:
            for index in range(60):
                choice = next_trial(arm, arms, spaces, transfer=False)
                if choice is None:
                    break
                options, values, decision = choice
                arm["trials"].append(trial(f"p{index}", options, values, decision,
                                           resolved=arm["engine"] == "oncvpsp"))
            else:
                self.fail("the fixture did not finish its neighborhood search")
        self.assertEqual([row["options"]["rcut_scale"] for row in arms[0]["trials"][1:3]], [.9, 1.1])
        status = arms[0]["optimization"]
        self.assertEqual(status["state"], "locally converged")
        center = next(row for row in arms[0]["trials"] if row["id"] == status["center"])
        self.assertEqual(center["options"], {"rcut_scale": 1.125})
        self.assertEqual(arms[1]["optimization"]["state"], "inconclusive")

    def test_drift_and_incompatible_scope_cannot_justify_improvement(self):
        stock = {"valence_electrons": 4, "channel_count": 2, "max_integrated_logderivative_error": .01,
                 "logderivative_nonconvergence_count": 0}
        self.assertIsNotNone(resolved_score("adpack", stock, stock))
        self.assertIsNone(resolved_score("adpack", stock, {**stock, "channel_count": 3}))
        self.assertIsNone(resolved_score("adpack", stock, {**stock, "valence_electrons": 6}))
        baseline = {"resolved": True, "error": .2, "drift": .01}
        self.assertEqual(audit_difference(baseline, {**baseline, "error": .19}, .01)["status"], "unresolved")
        self.assertEqual(audit_difference(baseline, {**baseline, "error": .15}, .01)["status"], "improved")

    def test_material_selection_keeps_a_failed_independent_audit(self):
        def assessment(error, passes=True):
            return {"resolved": True, "passes": passes, "error": error, "drift": .01}

        def trial(name, score):
            return {"id": name, "binary_variant": None, "status": "generated", "output": name + ".UPF",
                    "sha256": name, "options": {}, "binary": {}, "valence_electrons": 4,
                    "material_training": assessment(score)}

        arm = {"engine": "oncvpsp", "family": "nc",
               "trials": [trial("stock", .8), trial("best-training", .2), trial("runner-up", .4)]}
        calls = []

        def inspect(module, protocol, row, output, pw, env, check_stop, split):
            calls.append((row["id"], split))
            return assessment(1.2, False) if row["id"] == "best-training" and split == "audit" else assessment(.6)

        report = {}
        with tempfile.TemporaryDirectory() as folder, patch("pf_material_search.assess", side_effect=inspect):
            qualify(design, {"valence_electrons": 4}, Path(folder), [arm], report, "pw", {}, None, .01)
        self.assertEqual(calls, [("best-training", "test"), ("best-training", "audit"), ("stock", "audit")])
        self.assertEqual(arm["material_selection"]["id"], "best-training")
        self.assertFalse(arm["material_selection"]["audit"]["passes"])
        self.assertFalse(report["material_recommendations"])

    def test_failed_leader_does_not_hide_other_independently_verified_engines(self):
        def result(error, passes=True):
            return {"resolved": True, "passes": passes, "error": error, "drift": .01}

        arms = [{"engine": engine, "family": "nc", "trials": [{
            "id": engine, "binary_variant": None, "status": "generated", "output": engine + ".UPF",
            "sha256": engine, "options": {}, "binary": {}, "valence_electrons": 4,
            "material_training": result(error),
        }]} for engine, error in (("ld1", .1), ("ape", .2), ("oncvpsp", .3))]

        def assess(_design, _protocol, row, _output, _pw, _env, _stop, split):
            if split == "audit" and row["id"] == "ld1":
                return result(1.2, False)
            return result(.05 if row["id"] == "oncvpsp" else .4)

        report = {}
        with tempfile.TemporaryDirectory() as folder, patch("pf_material_search.assess", side_effect=assess):
            qualify(design, {"valence_electrons": 4}, Path(folder), arms, report, "pw", {}, None, .01)
        self.assertEqual([row["engine"] for row in report["verified_material_finalists"]], ["ape", "oncvpsp"])
        self.assertNotIn("overall_material_recommendation", report)
        self.assertEqual(report["overall_selection_status"], "locked_winner_failed_audit")
        self.assertEqual([row["engine"] for row in report["material_recommendations"]], ["ape"])

    def test_qualification_checks_all_feasible_fallbacks_before_locking_audit(self):
        names = ["stock", "one", "two", "three"]
        rows = [{"id": name, "binary_variant": None, "status": "generated", "output": name + ".UPF",
                 "sha256": name, "options": {}, "binary": {}, "valence_electrons": 4,
                 "material_training": {"resolved": True, "passes": True, "error": .4 + .01 * i, "drift": .01}}
                for i, name in enumerate(names)]
        arm = {"engine": "ape", "family": "nc", "trials": rows}
        calls = []

        def assess(_design, _protocol, row, _output, _pw, _env, _stop, split):
            name = row["id"]
            calls.append((name, split))
            return {"resolved": True, "passes": name == "three" or split == "audit", "error": .4, "drift": .01}

        report = {}
        with tempfile.TemporaryDirectory() as folder, patch("pf_material_search.assess", side_effect=assess):
            qualify(design, {"valence_electrons": 4}, Path(folder), [arm], report, "pw", {}, None, .01)
        self.assertEqual(calls, [(name, "test") for name in names] + [("three", "audit"), ("stock", "audit")])
        self.assertEqual(report["overall_material_recommendation"]["id"], "three")

    def test_reuses_resolved_coupled_values_and_rechecks_transfers(self):
        base = {"status": "generated", "id": "stock", "binary_variant": None, "options": {}}

        def score(error, valence=4):
            return {"resolved": True, "error_Ry_atom": error, "drift_Ry_atom": 1e-5,
                    "valence_electrons": valence}

        oncv = {"engine": "oncvpsp", "family": "nc", "optimization": {"center": "stock"}, "trials": [
            {**base, "cutoff_comparison": score(.004)},
            {**base, "id": "improved", "cutoff_comparison": score(.001),
             "search_values": {"radius:s": 2.2, "rcut_scale": .95},
             "options": {"channel_radii": ["s:2.2"], "rcut_scale": .95}}]}
        opium = {"engine": "opium", "family": "nc", "trials": [
            {**base, "cutoff_comparison": score(.002)},
            {**base, "id": "local", "cutoff_comparison": score(.0015),
             "options": {"lloc": 0}, "search_values": {"lloc": 0}}]}
        spaces = {("oncvpsp", "nc"): {"radius:s": Axis(2), "rcut_scale": Axis(1)},
                  ("opium", "nc"): {"radius:s": Axis(1, .7, 1.3, .1), "rcut_scale": Axis(1, .8, 1.2, .05),
                                    "lloc": Axis(None, choices=(0, 1))}}
        options, values, decision = next_trial(opium, [oncv, opium], spaces)
        self.assertEqual(options, {"channel_radii": ["s:1.1"], "rcut_scale": .95, "lloc": 0})
        self.assertEqual(decision["donor"]["candidate"], "improved")
        oncv["trials"][1]["cutoff_comparison"] = score(.001, valence=6)
        self.assertEqual(next_trial(opium, [oncv, opium], spaces)[2]["kind"], "adaptive")
        self.assertEqual(values["rcut_scale"], .95)

    def test_coupled_oncv_basis_constraints_and_upf_theory_gate(self):
        axes = {"native:ncon.s": Axis(4), "native:nbas.s": Axis(7), "native:nproj.s": Axis(2)}
        options = encode({"native:ncon.s": 5, "native:debl.s": .4}, axes)
        self.assertIn("nbas.s=8", options["engine_options"])
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "test.UPF"
            path.write_text('<UPF><PP_HEADER element="Si" pseudo_type="NC" z_valence="4" has_so="T"/></UPF>')
            self.assertEqual(upf_identity(path, {"element": "Si", "relativity": "full"}, "nc"), 4)
            with self.assertRaisesRegex(ValueError, "spin-orbit"):
                upf_identity(path, {"element": "Si", "relativity": "scalar"}, "nc")

    def test_upf_family_uses_the_engine_ultrasoft_header_spelling(self):
        target = {"element": "Ca", "relativity": "scalar"}
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "Ca.UPF"
            path.write_text('<PP_HEADER element="Ca" pseudo_type="USPP" z_valence="10" has_so="false"/>')
            self.assertEqual(upf_identity(path, target, "us"), 10)
            with self.assertRaisesRegex(ValueError, "formulation"):
                upf_identity(path, target, "nc")

    def test_transfer_uses_native_scheme_spelling_and_keeps_fixed_values(self):
        from pf_joint_search import transferable

        donor = {"native:method": Axis("opt", choices=("opt", "tm")),
                 "radius:s": Axis(2.0, 1.0, 3.0, .1)}
        recipient = {"native:vps.type": Axis("BHS", choices=("BHS", "TM", "MBK")),
                     "radius:s": Axis(1.5, 1.0, 2.0, .1)}
        values = {"native:method": "tm", "radius:s": 1.8}
        self.assertEqual(transferable(recipient, donor, values, "adpack", "opium", "nc"),
                         {"native:vps.type": "TM", "radius:s": 1.35})
        self.assertEqual(transferable({"radius:s": recipient["radius:s"]}, donor, values,
                                      "atompaw", "opium", "paw", "nc"), {"radius:s": 1.35})
        axes = {"native:ncon.s": Axis(4), "native:nbas.s": Axis(7)}
        with self.assertRaisesRegex(ValueError, "second projector"):
            encode({"native:debl.s": .3}, axes, {"engine_options": ["nproj.s=1"]})

    def test_cutoff_ranking_keeps_stock_when_the_gain_is_within_paired_drift(self):
        from pf_native_screen import recommendation_order

        def trial(error):
            return {"status": "generated", "cutoff_comparison": {
                "valence_electrons": 4, "error_Ry_atom": error, "drift_Ry_atom": 1e-5,
                "resolved": True, "passes": True,
            }}

        stock, close, improved = (trial(error) for error in (6e-5, 5e-5, 3e-5))
        arm = {"engine": "opium", "trials": [stock, close, improved]}
        self.assertLess(recommendation_order(stock, arm), recommendation_order(close, arm))
        self.assertLess(recommendation_order(improved, arm), recommendation_order(stock, arm))

    def test_positional_oncv_stock_without_canonical_comment_spacing(self):
        with tempfile.TemporaryDirectory() as folder:
            project = Path(folder)
            (project / "inputs").mkdir()
            (project / "inputs/Si.dat").write_text(
                "Si 14.0 1 1 4 upf\n1 0 2\n3 0 2\n0\n0 1.60 -0.4 5 8 4.2\n4 5 1.1 0\n0 2 0.8\n")
            values, _ = stock_values("oncvpsp", "Si", project)
            self.assertEqual(values["native:qcut.s"], 4.2)
            self.assertEqual(values["native:debl.s"], .8)
            self.assertEqual(values["radius:s"], 1.6)


class DesignTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix="pf design tests ")
        self.root = Path(self.temp.name)
        self.addCleanup(self.temp.cleanup)
        for split in ("train", "test"):
            (self.root / (split + ".in")).write_text(TEMPLATE.replace("! CASE", "! " + split).replace("celldm(1)=10", "celldm(1)=" + ("10" if split == "train" else "11")))
        self.protocol = {
            "schema_version": 1, "element": "Si", "xc": "pbe", "relativity": "scalar", "repeats": 1,
            "candidates": [{"id": "si", "engine": "ld1", "family": "paw", "profile": "psl-high",
                            "options": {}, "ecutwfc": 30, "ecutrho": 240}],
            "benchmarks": [{"id": split, "split": split, "input": split + ".in",
                            "reference": {"source": "synthetic unit-test fixture, not physical reference data", "kind": "synthetic-test",
                                          "xc": "pbe", "relativity": "scalar", "forces_Ry_bohr": [[0, 0, 0]]},
                            "tolerances": {"force_max_Ry_bohr": 0.001}} for split in ("train", "test")],
        }

    def load(self, protocol=None):
        path = self.root / "protocol.json"
        path.write_text(json.dumps(self.protocol if protocol is None else protocol))
        return design.load_protocol(path)

    def test_valid_protocol_with_spaces(self):
        protocol = self.load()
        self.assertEqual(protocol["benchmarks"][0]["composition"], ("Si",))

    def test_frozen_valence_is_checked_before_running_qe(self):
        self.protocol["valence_electrons"] = 4
        protocol = self.load()
        pseudo = self.root / "pseudos" / "Si.UPF"
        pseudo.parent.mkdir()
        pseudo.write_text('<PP_HEADER element="Si" z_valence="1.4D+01"/>')
        with self.assertRaisesRegex(ValueError, "14 valence electrons, expected 4"):
            design.run_cases(protocol, protocol["candidates"][0], self.root, [], None, {})
        pseudo.write_text('<PP_HEADER element="Si" z_valence="    4.0E+00 "/>')
        self.assertTrue(design.run_cases(protocol, protocol["candidates"][0], self.root, [], None, {})["passes"])

    def test_gamma_convergence_checks_cutoffs_with_a_fixed_unit_mesh(self):
        self.protocol["convergence"] = {
            "base_k_mesh": [1, 1, 1], "tolerance_fraction": .25,
            "levels": [{"ecutwfc": 40, "ecutrho": 320, "k_mesh": [1, 1, 1]}],
        }
        self.assertEqual(self.load()["convergence"]["base_k_mesh"], [1, 1, 1])
        self.protocol["convergence"]["levels"][0]["k_mesh"] = [2, 2, 2]
        with self.assertRaisesRegex(ValueError, "gamma-only convergence"):
            self.load()

    def test_grid_expansion_preserves_physics(self):
        self.protocol["candidates"][0]["grid"] = {"rcut_scale": [0.9, 1.1], "nlcc": ["on", "off"]}
        protocol = self.load()
        self.assertEqual(len(protocol["candidates"]), 4)
        args = design.generation_args(protocol, protocol["candidates"][0], self.root / "candidate")
        self.assertIn("--no-autofix", args)
        self.assertIn("--rcut-scale", args)

    def test_portfolio_discovers_compatible_arms_and_freezes_options(self):
        self.protocol.pop("candidates")
        self.protocol["valence_electrons"] = 4
        self.protocol["portfolio"] = {"families": ["nc"], "ecutwfc": 40, "ecutrho": 160,
                                      "training_core_hours": 0.1,
                                      "overrides": {"ld1": {"grid": {"rcut_scale": [0.95]}}}}
        control = [{"key": "rcut_scale", "mode": "native"}]
        engines = [
            {"id": name, "available": available, "formats": formats, "families": "nc",
             "controls": control, "default_profile": profile}
            for name, available, formats, profile in [
                ("ld1", True, ["upf"], "psl-high"), ("oncvpsp", True, ["upf"], "sg15"),
                ("gth", True, ["gth"], "cp2k-gth"), ("ape", False, ["upf"], "pseudoforge-auto"),
            ]
        ]
        with patch.object(design, "local_catalog", return_value=engines), patch.object(design, "command_refusal", return_value=None):
            protocol = self.load()
        self.assertEqual(len(protocol["candidates"]), 5)
        self.assertEqual({item["engine"] for item in protocol["portfolio_discovery"]["excluded"]}, {"gth", "ape"})
        self.assertEqual(protocol["search"]["training_core_hours"], 0.1)
        trials = [(item, None) for item in protocol["candidates"]]
        self.assertTrue(all(t[0]["stock"] for t in design.order_trials(trials, {**protocol["search"], "strategy": "uniform"})[:2]))
        archive = self.root / "archive"
        design.archive_protocol(protocol, b"{}", archive)
        with patch.object(design, "local_catalog", side_effect=AssertionError("unexpected rediscovery")):
            self.assertEqual(design.load_protocol(archive / "protocol.json")["candidates"],
                             [{k: v for k, v in item.items() if k != "grid"} for item in protocol["candidates"]])

    def test_manual_native_inputs_are_snapshotted_and_checked(self):
        source = self.root / "editable inputs"
        source.mkdir()
        deck = source / "Si.in"
        deck.write_text("native input\n")
        self.protocol["candidates"][0]["params"] = source.name
        protocol = self.load()
        archive = self.root / "archive"
        manifest = design.archive_protocol(protocol, b"{}", archive)
        deck.write_text("later edit\n")
        frozen = design.load_protocol(archive / "protocol.json")
        params = Path(frozen["candidates"][0]["params"])
        self.assertEqual((params / "Si.in").read_text(), "native input\n")
        self.assertIn(str(params), design.generation_args(frozen, frozen["candidates"][0], self.root / "output"))
        design.verify_inputs(archive, manifest)
        (params / "new.in").touch()
        with self.assertRaisesRegex(ValueError, "inventory"):
            design.verify_inputs(archive, manifest)

    def test_transfer_nominates_a_radius_only_trial_in_another_engine(self):
        def candidate(engine, scale=None, **options):
            if scale is not None:
                options["rcut_scale"] = scale
            return {"id": engine + str(scale), "engine": engine, "family": "nc", "profile": engine,
                    "ecutwfc": 50, "ecutrho": 200, "stock": scale is None, "options": options}

        def result(item, error, drift):
            level = {edge: {"worst_normalized_drift": drift} for edge in ("from_base", "from_previous")}
            return {"id": item["id"], "candidate": item, "training": {"worst_normalized_error": error,
                    "convergence": {"passes": True, "levels": [level]}}}

        stock, improved, receiver = candidate("opium"), candidate("opium", 0.94), candidate("oncvpsp")
        pending = [candidate("oncvpsp", 1.04), candidate("oncvpsp", 0.94, nlcc="on"), candidate("oncvpsp", 0.96)]
        arms = {("oncvpsp", "nc"): [(item, None) for item in pending]}
        data = [result(stock, 1.2, 0.2), result(improved, 0.5, 0.25), result(receiver, 0.8, 0.1)]
        self.assertEqual(design.transfer_proposal(arms, data, 0.2)[-1], 2)
        data[1]["training"]["worst_normalized_error"] = 1.15
        self.assertIsNone(design.transfer_proposal(arms, data, 0.2))

        decisions, results = [], []
        trials = [(item, None) for item in (stock, improved, receiver, *pending)]
        search = {"strategy": "bayesian", "seed": 73, "max_trials": 4, "transfer_radii": True}
        for item, _ in design.adaptive_trials(trials, search, results, decisions, 0.2):
            error = {stock["id"]: 0.5, receiver["id"]: 2, improved["id"]: 0.2}.get(item["id"], 0.3)
            outcome = result(item, error, 0.1)
            outcome["training"]["passes"] = error <= 1
            outcome["trial_cpu_seconds"] = 1
            results.append(outcome)
        self.assertEqual(decisions[-1]["id"], pending[-1]["id"])
        self.assertEqual(decisions[-1]["transfer"]["donor_id"], improved["id"])
        replay = []
        list(design.adaptive_trials(trials, search, results, replay, 0.2))
        self.assertEqual(replay, decisions)

        # The exact choice remains unavailable to the ordinary scheduler.
        regular = [stock, improved, receiver]
        mapped = design.attach_radius_maps(regular)
        self.assertEqual(design.attach_radius_maps(mapped), mapped)
        self.assertTrue(mapped[-1]["transfer_only"])
        self.assertEqual(mapped[-1]["options"]["rcut_scale"], 0.94)
        decisions, results = [], []
        trials = [(item, None) for item in mapped]
        for item, _ in design.adaptive_trials(trials, {**search, "transfer_exact": True}, results, decisions, 0.2):
            error = {stock["id"]: 0.5, receiver["id"]: 2, improved["id"]: 0.2}.get(item["id"], 0.3)
            observation = result(item, error, 0.1)
            observation["training"]["passes"] = error <= 1
            observation["trial_cpu_seconds"] = 1
            results.append(observation)
        self.assertEqual(decisions[-1]["id"], mapped[-1]["id"])
        self.assertEqual(decisions[-1]["transfer"]["applied_scale"], 0.94)
        replay = []
        list(design.adaptive_trials(trials, {**search, "transfer_exact": True}, results, replay, 0.2))
        self.assertEqual(replay, decisions)

    def test_transfer_combined_controls_preserves_recipient_family_and_stock(self):
        def stock(engine, family):
            return {"id": engine + "-" + family, "engine": engine, "family": family,
                    "profile": engine, "options": {}, "stock": True}

        donor = stock("ld1", "nc")
        nc = stock("oncvpsp", "nc")
        us = stock("uspp", "us")
        options = {"rcut_scale": .94, "lloc": 1, "nlcc": "off"}
        tuned = {**donor, "id": "measured", "options": options, "stock": False}
        no_map = {**donor, "id": "local", "options": {"rcloc": .94}, "stock": False}
        regular = [donor, tuned, no_map, nc, us]
        mapped = design.attach_control_maps(regular)
        self.assertEqual(design.attach_control_maps(mapped), mapped)
        self.assertEqual(len(mapped), len(regular) + 1)
        self.assertEqual(mapped[-1]["options"], options)
        self.assertEqual(mapped[-1]["engine"], "oncvpsp")
        self.assertEqual(mapped[-1]["profile"], nc["profile"])
        self.assertTrue(mapped[-1]["transfer_only"])
        self.assertEqual(nc["options"], {})

    def test_mapped_winner_can_donate_to_another_compatible_engine(self):
        def result(engine, name, score, *, scale=None, mapped=False):
            level = {edge: {"worst_normalized_drift": .02} for edge in ("from_base", "from_previous")}
            return {"id": name, "candidate": {"id": name, "engine": engine, "family": "nc",
                                             "stock": scale is None, "transfer_only": mapped,
                                             "options": {} if scale is None else {"rcut_scale": scale}},
                    "training": {"worst_normalized_error": score, "convergence": {"passes": True, "levels": [level]}}}

        first = result("opium", "opium-base", 1.0)
        probe = result("opium", "opium-small", .8, scale=.95)
        second = result("oncvpsp", "oncv-base", 1.2)
        winner = result("oncvpsp", "oncv-mapped", .6, scale=.95, mapped=True)
        third = result("ld1", "ld1-base", .9)
        receiver = result("ld1", "ld1-mapped", 0, scale=.95, mapped=True)["candidate"]
        proposal = design.transfer_proposal(
            {("ld1", "nc"): [(receiver, None)]}, [first, probe, second, winner, third], .2, exact=True, native=True)
        self.assertEqual(proposal[-3:], ("oncv-mapped", ("ld1", "nc"), 0))

    def test_shortlist_locks_only_one_candidate_for_independent_audit(self):
        cases = [{"split": "test"}, {"split": "audit"}]
        report = {
            "selected": "train-choice", "qualify_top": 3, "selection_objective": "accuracy",
            "reference_kinds": ["all-electron"], "test": None, "baseline": None,
            "resource_accounting": {}, "checkpoint": {"phase": "heldout", "interruptions": []},
            "qualification": {"shortlist": ["train-choice", "alt", "third"],
                              "results": [], "locked": None, "audit": None},
            "results": [{"id": name, "candidate": {"id": name}, "project": name,
                         "pseudo_sha256": {"Si.UPF": "digest", "C.fixed.UPF": "partner"}}
                        for name in ("train-choice", "alt", "third")],
        }

        def assess(protocol, candidate, project, group, *args, **kwargs):
            name = candidate["id"]
            observations.append((name, group[0]["split"]))
            if group[0]["split"] == "audit":
                return {"passes": audit_pass}
            error = {"train-choice": 2, "alt": .3, "third": .5}[name]
            return {"passes": error <= 1, "worst_normalized_error": error, "cost_seconds": 2}

        for audit_pass in (True, False):
            data, observations = copy.deepcopy(report), []
            with patch.object(design, "evaluate", side_effect=assess):
                design.run_heldout({"benchmarks": cases}, self.root, data, None, None, lambda: None)
            self.assertEqual(observations, [("train-choice", "test"), ("alt", "test"), ("third", "test"), ("alt", "audit")])
            self.assertEqual(data["qualification"]["locked"], "alt")
            self.assertEqual(data["selected"], "train-choice")
            if audit_pass:
                self.assertEqual(data["recommended"]["pseudo_sha256"], {"Si.UPF": "digest"})
                self.assertEqual(data["outcome"], "alternative_qualified")
                self.assertEqual(design.design_exit_status(data), 0)
            else:
                self.assertIsNone(data.get("recommended"))
                self.assertEqual(data["outcome"], "no_verified_candidate")
                self.assertEqual(design.design_exit_status(data), 2)

    def test_seeded_plan_reports_and_limits_trials(self):
        self.protocol["candidates"][0]["grid"] = {"rcut_scale": [0.95, 1.0, 1.05]}
        self.protocol["search"] = {"strategy": "random", "seed": 19, "max_trials": 2}
        self.load()
        rc = self.root / "rc"
        rc.touch()
        env = dict(os.environ, PF_RC=str(rc), LD1_BIN=str(ROOT / "tests/mock/ld1.x"))
        orders = []
        for name in ("first", "second"):
            out = self.root / name
            command = [str(ROOT / "pseudoforge"), "design", str(self.root / "protocol.json"),
                       "--plan", "-o", str(out)]
            result = subprocess.run(command, env=env, text=True, capture_output=True, timeout=90)
            self.assertEqual(result.returncode, 0, result.stderr + result.stdout)
            report = json.loads((out / "report.json").read_text())
            orders.append(report["search"]["trial_order"])
            self.assertEqual(report["search"]["candidate_count"], 3)
            self.assertEqual([item["id"] for item in report["previews"]], orders[-1])
        self.assertEqual(orders[0], orders[1])
        self.assertEqual(len(set(orders[0])), 2)
        self.protocol["search"]["max_trials"] = 4
        with self.assertRaisesRegex(ValueError, "max_trials"):
            self.load()

    def test_uniform_search_balances_available_engine_formulation_pairs(self):
        trials = [({"id": f"{engine}-{family}-{index}", "engine": engine, "family": family}, [])
                  for engine, family, size in (("ld1", "us", 1), ("ld1", "paw", 4), ("oncvpsp", "nc", 3))
                  for index in range(size)]
        spec = {"strategy": "uniform", "seed": 42, "max_trials": 6}
        ordered = design.order_trials(trials, spec)
        arms = [(candidate["engine"], candidate["family"]) for candidate, _ in ordered]
        self.assertEqual(len(set(arms[:3])), 3)
        self.assertEqual(len(set(arms[3:5])), 2)
        self.assertEqual(len({candidate["id"] for candidate, _ in ordered}), 6)
        self.assertEqual(ordered, design.order_trials(list(reversed(trials)), spec))

    def test_adaptive_search_uses_completed_results_and_keeps_failures(self):
        trials = [({"id": f"{engine}-{i}", "engine": engine, "family": "nc"}, [])
                  for engine in ("ld1", "oncvpsp") for i in range(3)]
        results, decisions = [], []
        schedule = design.adaptive_trials(trials, {"seed": 5, "max_trials": 4}, results, decisions)
        for candidate, _ in schedule:
            if candidate["engine"] == "oncvpsp":
                results.append({"training": {"passes": True, "worst_normalized_error": 0.2},
                                "trial_cpu_seconds": 2})
            else:
                results.append({"status": "failed", "trial_cpu_seconds": 12})
        self.assertEqual({value["engine"] for value in decisions[:2]}, {"oncvpsp", "ld1"})
        self.assertEqual(decisions[2]["engine"], "oncvpsp")
        self.assertEqual(decisions[2]["stage"], "cost-aware UCB")
        self.assertEqual(len({decision["id"] for decision in decisions}), 4)

    def test_command_uses_remaining_training_budget(self):
        import time
        start = time.monotonic()
        with self.assertRaisesRegex(ValueError, "training wall budget exhausted"):
            design.execute(["sleep", "10"], self.root, self.root / "timeout.log", os.environ,
                           30, deadline=start + 0.15)
        self.assertLess(time.monotonic() - start, 5)

    def test_gp_uses_native_parameter_distance_within_one_engine(self):
        def candidate(radius):
            return {"options": {"rcut_scale": radius}, "profile": "psl-high",
                    "ecutwfc": 40, "ecutrho": 320}
        best, nearby, distant, worst = map(candidate, (0.9, 0.91, 1.09, 1.1))
        scores = design.posterior_scores([nearby, distant], [(best, 0.99), (worst, 0.01)],
                                         [best, nearby, distant, worst])
        self.assertGreater(scores[0], scores[1])

    def test_gp_respects_named_controls_radii_and_projector_energy(self):
        for make_options in (
            lambda value: {"engine_options": [f"qcut.s={value}", "ncon.s=4"]},
            lambda value: {"channel_radii": [f"s:{value}:2.1", "p:1.8"]},
            lambda value: {"extra_projectors": [f"3D:{value}", "4F:0.5"]},
        ):
            def candidate(value):
                return {"options": make_options(value), "profile": "reference", "ecutwfc": 40, "ecutrho": 320}
            best, nearby, distant, worst = map(candidate, ("1.8d0", "1.81", "2.19", "2.2"))
            scores = design.posterior_scores([nearby, distant], [(best, 0.99), (worst, 0.01)],
                                             [best, nearby, distant, worst])
            self.assertGreater(scores[0], scores[1])

    def test_missing_reference_or_mismatched_theory_is_refused(self):
        for change in ({"source": ""}, {"xc": "pz"}, {"relativity": "full"}, {"forces_Ry_bohr": [[0, 0]]}):
            with self.subTest(change=change):
                protocol = copy.deepcopy(self.protocol)
                protocol["benchmarks"][0]["reference"].update(change)
                with self.assertRaises(ValueError):
                    self.load(protocol)

    def test_unknown_options_and_nonfinite_values_are_refused(self):
        for options in ({"unknown": 1}, {"rcut_scale": float("nan")}, {"lsd": "yes"}, {"extra_projectors": "3D:0.5"}):
            with self.subTest(options=options), self.assertRaises(ValueError):
                design.option_args(options)

    def test_training_test_duplication_and_missing_split_are_refused(self):
        (self.root / "test.in").write_text((self.root / "train.in").read_text())
        with self.assertRaisesRegex(ValueError, "more than one benchmark split"):
            self.load()
        self.protocol["benchmarks"][1]["split"] = "train"
        with self.assertRaisesRegex(ValueError, "both train and held-out"):
            self.load()

    def test_incompatible_energy_anchors_are_refused(self):
        self.protocol["benchmarks"][0]["tolerances"] = {"relative_energy_Ry_atom": 0.001}
        self.protocol["benchmarks"][0]["relative_to"] = "test"
        for case in self.protocol["benchmarks"]:
            case["reference"]["energy_Ry"] = -10
        with self.assertRaisesRegex(ValueError, "same composition and split"):
            self.load()

    def test_declared_group_cannot_leak_across_splits(self):
        self.protocol["benchmarks"][0]["group"] = "diamond"
        self.protocol["benchmarks"][1]["group"] = "diamond"
        with self.assertRaisesRegex(ValueError, "group diamond appears in both"):
            self.load()
        self.protocol["benchmarks"][1]["group"] = "fluorite"
        self.load()

    def test_energy_gauge_cancels_in_relative_energy(self):
        case = {"id": "b", "relative_to": "a", "composition": ["Si", "Si"], "tolerances": {"relative_energy_Ry_atom": 0.01}, "reference": {"energy_Ry": -8}}
        anchor = {"reference": {"energy_Ry": -10}}
        actual = {"a": {"energy_Ry": -100}, "b": {"energy_Ry": -98.002}}
        error = design.measure_errors(case, actual["b"], actual, {"a": anchor})
        self.assertAlmostEqual(error["relative_energy_Ry_atom"], 0.001)

    def test_qe_parser_requires_convergence_and_correct_units(self):
        text = """!    total energy = -1.25D+01 Ry
atom 1 type 1 force = 1.0D-03 0.0 -2.0D-03
total   stress (Ry/bohr**3) (kbar) P= 0.0
 0.1 0.2 0.3 1.0 2.0 3.0
 0.4 0.5 0.6 4.0 5.0 6.0
 0.7 0.8 0.9 7.0 8.0 9.0
JOB DONE.
"""
        value = design.parse_qe(text, 1)
        self.assertEqual(value["energy_Ry"], -12.5)
        self.assertEqual(value["stress_kbar"][0], [1, 2, 3])
        self.assertEqual(value["forces_Ry_bohr"][0], [0.001, 0, -0.002])
        for invalid in (text.replace("JOB DONE.", ""), text + "convergence NOT achieved", text.replace("-1.25D+01", "NaN")):
            with self.assertRaises(ValueError):
                design.parse_qe(invalid, 1)

    def test_convergence_levels_must_tighten_and_require_mesh_token(self):
        self.protocol["convergence"] = {
            "base_k_mesh": [4, 4, 4], "tolerance_fraction": 0.1,
            "levels": [{"ecutwfc": 40, "ecutrho": 240, "k_mesh": [4, 4, 4]}],
        }
        for path in self.root.glob("*.in"):
            path.write_text(path.read_text().replace("K_POINTS gamma", "K_POINTS automatic\n4 4 4 0 0 0"))
        with self.assertRaisesRegex(ValueError, "K_POINTS automatic"):
            self.load()
        for path in self.root.glob("*.in"):
            path.write_text(path.read_text().replace("4 4 4 0 0 0", "{{K_MESH}} 0 0 0"))
        self.load()
        for change in ({"k_mesh": [4, 3, 4]}, {"ecutwfc": 30}, {"ecutrho": 200}):
            with self.subTest(change=change), self.assertRaises(ValueError):
                protocol = copy.deepcopy(self.protocol)
                protocol["convergence"]["levels"][0].update(change)
                self.load(protocol)

    def test_numerical_drift_uses_signed_difference_not_absolute_error_delta(self):
        anchor = {"id": "a", "composition": ["Si"], "tolerances": {}}
        case = {"id": "b", "relative_to": "a", "composition": ["Si"],
                "tolerances": {"relative_energy_Ry_atom": 0.01}}
        earlier = {"cases": [{"id": "a", "measurements": [{"energy_Ry": -100.0}]},
                             {"id": "b", "measurements": [{"energy_Ry": -99.998}]}]}
        later = {"cases": [{"id": "a", "measurements": [{"energy_Ry": -101.0}]},
                           {"id": "b", "measurements": [{"energy_Ry": -101.002}]}]}
        drift = design.numerical_drift([anchor, case], earlier, later, 0.1)
        self.assertAlmostEqual(drift["changes"]["b"]["relative_energy_Ry_atom"], 0.004)
        self.assertFalse(drift["passes"])

    def test_numerical_drift_checks_every_repeat_in_both_settings(self):
        cases = [
            {"id": "a", "composition": ("Si",), "tolerances": {}},
            {"id": "b", "relative_to": "a", "composition": ("Si", "Si"),
             "tolerances": {"relative_energy_Ry_atom": 0.01}},
        ]
        def observations(anchor, relative):
            return {"cases": [{"id": key, "measurements": [{"energy_Ry": x} for x in values]}
                              for key, values in (("a", anchor), ("b", relative))]}
        first = observations([-100, -102], [-100, -102])
        second = observations([-110, -111], [-110, -111.004])
        forward = design.numerical_drift(cases, first, second, 0.1)
        backward = design.numerical_drift(cases, second, first, 0.1)
        self.assertEqual(forward, backward)
        self.assertAlmostEqual(forward["changes"]["b"]["relative_energy_Ry_atom"], 0.002)
        self.assertFalse(forward["passes"])

    def test_fixed_upf_study_isolates_declared_axis_and_archives_input(self):
        self.protocol["convergence"] = {
            "base_k_mesh": [1, 1, 1], "tolerance_fraction": 0.1,
            "levels": [{"ecutwfc": 40, "ecutrho": 320, "k_mesh": [1, 1, 1]}],
        }
        self.load()
        data = {"settings": {
            "base": {"ecutwfc": 30, "ecutrho": 240, "k_mesh": [1, 1, 1], "conv_thr": 1e-10},
            "tight": {"ecutwfc": 30, "ecutrho": 240, "k_mesh": [1, 1, 1], "conv_thr": 1e-12},
        }, "comparisons": {"scf": {"from": "base", "to": "tight", "changed": ["ecutwfc"]}}}
        manifest, output, upf, solver = (self.root / name for name in ("study.json", "study", "Si.UPF", "pw-stub"))
        upf.write_text("fixed mock UPF")
        solver.write_text("""#!/usr/bin/env python3
import sys
source = sys.stdin.read()
assert 'celldm(1)=11' in source
force = 0.0005 if 'conv_thr=1e-12' in source else 0
print('! total energy = -10 Ry')
print(f'atom 1 type 1 force = {force} 0 0')
print('JOB DONE.')
""")
        solver.chmod(0o755)
        command = [sys.executable, str(ROOT / "examples/engine-pairs/evaluate_qe_convergence.py"),
                   str(self.root / "protocol.json"), str(manifest), "--upf", str(upf),
                   "--upf-sha256", design.digest(upf), "--pw", str(solver), "--split", "test", "-o", str(output)]
        design.write_json(manifest, data)
        invalid = subprocess.run(command, text=True, capture_output=True, timeout=15)
        self.assertIn("changed must list exactly", invalid.stderr)
        self.assertFalse(output.exists())
        data["comparisons"]["scf"]["changed"] = ["conv_thr"]
        design.write_json(manifest, data)
        result = subprocess.run(command, text=True, capture_output=True, timeout=15)
        self.assertEqual(result.returncode, 2, result.stderr)
        report = json.loads((output / "report.json").read_text())
        self.assertEqual(report["stage"], "complete")
        self.assertEqual(report["input_sha256"]["pseudos/Si.UPF"], design.digest(upf))
        self.assertTrue(report["assessments"]["tight"]["passes"])
        self.assertFalse(report["numerical_passes"])
        self.assertAlmostEqual(report["comparisons"]["scf"]["worst_normalized_drift"], 5.0)
        solver.write_text("#!/bin/sh\nprintf '%s\\n' 'S matrix not positive definite'\nexit 28\n")
        failed_output = self.root / "overlap-failure"
        failed = subprocess.run([*command[:-1], str(failed_output)], text=True, capture_output=True, timeout=15)
        self.assertEqual(failed.returncode, 2, failed.stderr)
        report = json.loads((failed_output / "report.json").read_text())
        self.assertIn("QE overlap matrix is not positive definite", report["assessments"]["tight"]["error"])

    def test_gth_scalar_replay_accepts_zero_padding_but_detects_changed_coefficient(self):
        from evaluate_gth_abinit import TABLES, scalar_payload, serialize_scalar_abinit

        cp2k = scalar_payload(TABLES / "cp2k/pbe/Si-q4", abinit=False)
        source = TABLES / "abinit/pbe/Si-q4"
        self.assertEqual(cp2k, scalar_payload(source, abinit=True))
        different = self.root / "Si.abinit"
        different.write_text(serialize_scalar_abinit(cp2k))
        self.assertEqual(cp2k, scalar_payload(different, abinit=True))
        different.write_text(source.read_text().replace("2.43127673", "2.43127674"))
        self.assertNotEqual(cp2k, scalar_payload(different, abinit=True))

    def test_end_to_end_rejects_numerical_drift_even_with_reference_passes(self):
        self.protocol["convergence"] = {
            "base_k_mesh": [4, 4, 4], "tolerance_fraction": 0.1,
            "levels": [{"ecutwfc": 40, "ecutrho": 240, "k_mesh": [6, 6, 6]}],
        }
        for path in self.root.glob("*.in"):
            path.write_text(path.read_text().replace("K_POINTS gamma", "K_POINTS automatic\n{{K_MESH}} 0 0 0"))
        self.load()
        solver = self.root / "pw-fixture"
        solver.write_text("#!/usr/bin/env python3\nimport sys\ns = sys.stdin.read()\nf = 0.0005 if '6 6 6 0 0 0' in s else 0\nprint('! total energy = -10 Ry')\nprint(f'atom 1 type 1 force = {f} 0 0')\nprint('JOB DONE.')\n")
        solver.chmod(0o755)
        rc = self.root / "rc"
        rc.touch()
        output = self.root / "report"
        env = dict(os.environ, PF_RC=str(rc), LD1_BIN=str(ROOT / "tests/mock/ld1.x"),
                   MOCK_FAIL_ELEMENTS="", MOCK_FAIL_ALWAYS="")
        command = [str(ROOT / "pseudoforge"), "design", str(self.root / "protocol.json"),
                   "--pw", str(solver), "-o", str(output)]
        result = subprocess.run(command, env=env, text=True, capture_output=True, timeout=90)
        self.assertEqual(result.returncode, 2, result.stderr + result.stdout)
        report = json.loads((output / "report.json").read_text())
        assessment = report["results"][0]["training"]
        self.assertTrue(assessment["reference_passes"])
        self.assertTrue(assessment["convergence"]["levels"][0]["assessment"]["passes"])
        self.assertEqual(assessment["base_worst_normalized_error"], 0)
        self.assertAlmostEqual(assessment["worst_normalized_error"], 0.5)
        self.assertGreater(assessment["qualification_scf_seconds"], assessment["cost_seconds"])
        self.assertFalse(assessment["convergence"]["passes"])
        self.assertIsNone(report["selected"])

    def test_pareto_uses_feasible_training_results_only(self):
        results = [{"id": str(i), "training": {"passes": p, "cost_seconds": c, "worst_normalized_error": e}}
                   for i, (p, c, e) in enumerate([(True, 1, .5), (True, 2, .6), (True, 3, .2), (False, .1, 2)])]
        self.assertEqual(design.pareto(results), ["0", "2"])

    def test_verified_reboot_charges_time_and_keeps_completed_attempts(self):
        report = {"results": [{"id": "completed"}],
                  "search": {"training_core_hours": 0.01},
                  "checkpoint": {"active": {"id": "running", "path": "running",
                                               "phase": "training", "boot_id": "before", "machine_id": "local",
                                               "started_unix": 10}, "interruptions": []},
                  "resource_accounting": {"training_active_wall_seconds": 8}}
        with patch.object(design, "boot_id", return_value="before"), patch.object(design, "machine_id", return_value="local"):
            with self.assertRaisesRegex(ValueError, "verified system reboot"):
                design.recover_attempt(report)
        with patch.object(design, "boot_id", return_value="after"), patch.object(design, "machine_id", return_value="different"):
            with self.assertRaisesRegex(ValueError, "verified system reboot"):
                design.recover_attempt(report)
        with patch.object(design, "boot_id", return_value="after"), patch.object(design, "machine_id", return_value="local"), patch.object(design.time, "time", return_value=200):
            design.recover_attempt(report)
        self.assertIsNone(report["checkpoint"]["active"])
        interrupted = report["checkpoint"]["interruptions"][0]
        self.assertEqual(interrupted["charged_training_wall_seconds"], 28)
        self.assertIsNone(interrupted["cpu_seconds"])
        self.assertEqual(report["resource_accounting"]["training_elapsed_core_hours"], 0.01)
        self.assertEqual(report["results"], [{"id": "completed"}])

    def test_end_to_end_baseline_is_locked_and_reported_when_selection_fails(self):
        stock = self.protocol["candidates"][0]
        stock["stock"] = True
        self.protocol["selection"] = "accuracy"
        self.protocol["candidates"].append({**stock, "id": "tuned", "stock": False, "ecutwfc": 40})
        for case in self.protocol["benchmarks"]:
            # Mock numerical values exercise report classification; this is a test fixture.
            case["reference"]["kind"] = "converged-pseudopotential"
        self.load()
        solver = self.root / "pw-fixture"
        solver.write_text("""#!/usr/bin/env python3
import sys
text = sys.stdin.read()
tuned = 'ecutwfc=40,' in text
force = (0.01 if tuned else 0) if '! test' in text else (0 if tuned else 0.0005)
print('! total energy = -10 Ry')
print('atom 1 type 1 force =', force, '0 0')
print('JOB DONE.')
""")
        solver.chmod(0o755)
        rc_file = self.root / "rc"
        rc_file.touch()
        env = dict(os.environ, PF_RC=str(rc_file), LD1_BIN=str(ROOT / "tests/mock/ld1.x"),
                   MOCK_FAIL_ELEMENTS="", MOCK_FAIL_ALWAYS="")
        output = self.root / "paired"
        command = [str(ROOT / "pseudoforge"), "design", "-o", str(output)]
        run = subprocess.run([*command, str(self.root / "protocol.json"), "--pw", str(solver)],
                             env=env, text=True, capture_output=True, timeout=120)
        self.assertEqual(run.returncode, 2, run.stdout + run.stderr)
        report = json.loads((output / "report.json").read_text())
        self.assertEqual(report["selected"], "tuned")
        self.assertEqual(report["baseline"]["id"], "si")
        self.assertTrue(report["baseline"]["qualified"])
        self.assertFalse(report["test"]["passes"])
        self.assertEqual(report["outcome"], "baseline_qualified")
        status = subprocess.run([*command, "--status"], capture_output=True, check=True, timeout=15)
        self.assertEqual(json.loads(status.stdout)["outcome"], "baseline_qualified")

    def test_expert_controls_expand_independent_native_axes(self):
        settings = {}
        design.portfolio_controls(settings, ["oncvpsp:nbas.s=8"],
                                  ["oncvpsp:qcut.s=5.0,5.2", "oncvpsp:qcut.p=5.4,5.6"])
        native = settings["overrides"]["oncvpsp"]
        self.assertEqual(native["options"]["engine_options"], ["nbas.s=8"])
        self.assertEqual(native["grid"]["engine_options"], [
            ["qcut.s=5.0", "qcut.p=5.4"], ["qcut.s=5.0", "qcut.p=5.6"],
            ["qcut.s=5.2", "qcut.p=5.4"], ["qcut.s=5.2", "qcut.p=5.6"],
        ])

    def test_end_to_end_keeps_held_out_failure_and_never_certifies_synthetic_data(self):
        self.load()
        # This is an execution fixture, explicitly labelled synthetic-test.
        # The real Bash generator is run with the existing mock atomic solver.
        pw = self.root / "pw-fixture"
        pw.write_text("#!/usr/bin/env python3\nimport sys\ns=sys.stdin.read()\nf=0.0 if '! train' in s else 0.01\nprint('! total energy = -10.0 Ry')\nprint(f'atom 1 type 1 force = {f} 0 0')\nprint('JOB DONE.')\n")
        pw.chmod(0o755)
        rc = self.root / "rc"
        rc.write_text("# isolated execution fixture\n")
        env = dict(os.environ, PF_RC=str(rc), LD1_BIN=str(ROOT / "tests/mock/ld1.x"), MOCK_FAIL_ELEMENTS="", MOCK_FAIL_ALWAYS="")
        output = self.root / "out"
        command = [str(ROOT / "pseudoforge"), "design", str(self.root / "protocol.json"), "--pw", str(pw), "-o", str(output)]
        result = subprocess.run(command, env=env, text=True, capture_output=True, timeout=90)
        self.assertEqual(result.returncode, 2, result.stderr + result.stdout)
        report = json.loads((output / "report.json").read_text())
        self.assertEqual(report["selected"], "si")
        self.assertTrue(report["results"][0]["training"]["passes"])
        self.assertFalse(report["test"]["passes"])
        self.assertFalse(report["meets_reference_constraints"])
        self.assertEqual(report["reference_kinds"], ["synthetic-test"])
        usage = report["resource_accounting"]
        self.assertGreater(usage["heldout_cpu_seconds"], 0)
        self.assertGreater(usage["generation_cpu_seconds"], 0)
        self.assertGreaterEqual(usage["training_trial_cpu_seconds"], usage["generation_cpu_seconds"])
        second = subprocess.run(command, env=env, text=True, capture_output=True, timeout=30)
        self.assertNotEqual(second.returncode, 0)
        self.assertIn("existing runs are never removed", second.stderr)

    @unittest.skipUnless(hasattr(os, "sched_getaffinity"), "Linux CPU affinity")
    def test_resume_replays_adaptive_history_and_keeps_the_heldout_selection(self):
        second = dict(self.protocol["candidates"][0], id="second", ecutwfc=40)
        self.protocol["candidates"].append(second)
        self.protocol["search"] = {"strategy": "bayesian", "seed": 0, "max_trials": 2,
                                   "training_core_hours": 0.025}
        self.protocol["selection"] = "accuracy"
        protocol = self.load()
        seeded = design.order_trials([(c, None) for c in protocol["candidates"]],
                                     {**protocol["search"], "strategy": "random"})
        first, interrupted = [candidate for candidate, _ in seeded]
        solver = self.root / "pw-fixture"
        solver.write_text(f"""#!/usr/bin/env python3
import os, pathlib, sys, time
assert len(os.sched_getaffinity(0)) == 1
text = sys.stdin.read()
small_error = 'ecutwfc={first["ecutwfc"]},' in text
phase = 'heldout' if '! test' in text else 'training'
marker = pathlib.Path(__file__).with_name(phase + '.marker')
if (phase == 'heldout' or not small_error) and not marker.exists():
    marker.touch()
    time.sleep(60)
print('! total energy = -10 Ry')
print('atom 1 type 1 force =', '0.0001' if small_error else '0.0', '0 0')
print('JOB DONE.')
""")
        solver.chmod(0o755)
        rc = self.root / "rc"
        rc.touch()
        env = dict(os.environ, PF_RC=str(rc), LD1_BIN=str(ROOT / "tests/mock/ld1.x"),
                   MOCK_FAIL_ELEMENTS="", MOCK_FAIL_ALWAYS="")
        output = self.root / "out"
        cmd = [str(ROOT / "pseudoforge"), "design", "-o", str(output)]

        def paused_run(command, phase, signum, check_lock=False):
            process = subprocess.Popen(command, env=env, text=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
            try:
                until = time.monotonic() + 90
                while not (self.root / (phase + ".marker")).exists() and process.poll() is None:
                    self.assertLess(time.monotonic(), until, "fixture solver never entered " + phase)
                    time.sleep(0.05)
                self.assertIsNone(process.poll())
                if check_lock:
                    busy = subprocess.run([*cmd, "--resume"], env=env, text=True, capture_output=True, timeout=15)
                    self.assertIn("owns this output directory", busy.stderr)
                process.send_signal(signum)
                stdout, stderr = process.communicate(timeout=15)
                self.assertEqual(process.returncode, 128 + signum, stdout + stderr)
            finally:
                if process.poll() is None:
                    process.kill()
                    process.communicate()
            return json.loads((output / "report.json").read_text())

        training = paused_run([*cmd, str(self.root / "protocol.json"), "--pw", str(solver)],
                              "training", signal.SIGINT, check_lock=True)
        self.assertEqual([r["id"] for r in training["results"]], [first["id"]])
        self.assertEqual(training["checkpoint"]["interruptions"][0]["id"], interrupted["id"])
        self.assertTrue(training["checkpoint"]["paused"])

        status = subprocess.run([*cmd, "--status"], text=True, capture_output=True, check=True, timeout=15)
        self.assertTrue(json.loads(status.stdout)["paused"])
        (self.root / "protocol.json").unlink()
        frozen = output / "protocol-inputs/train.in"
        original = frozen.read_bytes()
        frozen.write_bytes(original + b"\n")
        refused = subprocess.run([*cmd, "--resume"], env=env, text=True, capture_output=True, timeout=15)
        self.assertIn("checksum", refused.stderr)
        frozen.write_bytes(original)

        heldout = paused_run([*cmd, "--resume"], "heldout", signal.SIGTERM)
        self.assertEqual(heldout["results"][0], training["results"][0])
        self.assertEqual(heldout["selected"], interrupted["id"])
        self.assertEqual(heldout["checkpoint"]["phase"], "heldout")
        self.assertEqual(heldout["checkpoint"]["resume_count"], 1)
        self.assertIsNone(heldout["test"])
        self.assertGreater(heldout["resource_accounting"]["training_elapsed_core_hours"],
                           training["resource_accounting"]["training_elapsed_core_hours"])

        final = subprocess.run([*cmd, "--resume"], env=env, text=True, capture_output=True, timeout=90)
        self.assertEqual(final.returncode, 2, final.stdout + final.stderr)
        report = json.loads((output / "report.json").read_text())
        self.assertEqual(report["checkpoint"]["phase"], "complete")
        self.assertEqual(report["results"], heldout["results"])
        self.assertEqual(report["selected"], heldout["selected"])
        self.assertEqual(report["search"]["trial_order"], [first["id"], interrupted["id"]])
        self.assertEqual(len(report["search"]["decisions"]), 2)
        self.assertTrue(report["test"]["passes"])

    def test_sync_evidence_flushes_files_before_nested_directory_entries(self):
        folder = self.root / "attempt" / "benchmark"
        folder.mkdir(parents=True)
        files = [folder / "input.in", folder / "output.out"]
        for path in files:
            path.write_text("sample")

        synced = []

        def record(fd):
            synced.append(Path(os.readlink(f"/proc/self/fd/{fd}")))

        with patch.object(design.os, "fsync", side_effect=record):
            design.sync_evidence(files, self.root)

        self.assertEqual(synced, [*files, folder, folder.parent, self.root])

    def test_upf_v1_z_valence_is_checked(self):
        self.load()
        v1_upf = self.root / "Si.v1.UPF"
        v1_upf.write_text(
            "<PP_INFO>\n</PP_INFO>\n<PP_HEADER>\n"
            "  0  Version Number\n  Si  Element\n  NC  Norm-Conserving\n"
            "  4  Z valence\n</PP_HEADER>\n"
        )
        project = self.root / "proj"
        (project / "pseudos").mkdir(parents=True)
        (project / "pseudos" / "Si.UPF").write_text(v1_upf.read_text())
        pw = self.root / "pw-v1"
        pw.write_text("#!/usr/bin/env python3\nprint('! total energy = -10.0 Ry')\nprint('atom 1 type 1 force = 0 0 0')\nprint('JOB DONE.')\n")
        pw.chmod(0o755)
        protocol = self.load()
        protocol["valence_electrons"] = 4
        case = protocol["benchmarks"][0]
        res = design.run_cases(protocol, {"id": "v1", "ecutwfc": 30, "ecutrho": 120}, project, [case], str(pw), dict(os.environ))
        self.assertTrue(res["passes"])
        protocol["valence_electrons"] = 14
        with self.assertRaises(ValueError):
            design.run_cases(protocol, {"id": "v1", "ecutwfc": 30, "ecutrho": 120}, project, [case], str(pw), dict(os.environ))


class GuidedDiscoveryUxTests(unittest.TestCase):
    def _mock_env(self, tmpdir):
        mock = ROOT / "tests" / "mock"
        cache = Path(tmpdir) / "cache"
        rc = Path(tmpdir) / "pseudoforgerc"
        rc.touch()
        env = dict(os.environ)
        env["XDG_CACHE_HOME"] = str(cache)
        env["PF_RC"] = str(rc)
        env["ENGINE_DIR"] = str(Path(tmpdir) / "engines")
        env["LD1_BIN"] = str(mock / "ld1.x")
        env["ONCVPSP_BIN"] = str(mock / "oncvpsp.x")
        env["GTH_BIN"] = str(mock / "gth_opt.x")
        env["USPP_BIN"] = str(mock / "uspp.x")
        env["ATOMPAW_BIN"] = str(mock / "atompaw.x")
        return env

    def test_discover_engines_json_and_table_fe_pbesol_full_nc(self):
        with tempfile.TemporaryDirectory(prefix="pf-ux-disc-") as td:
            env = self._mock_env(td)
            res = subprocess.run(
                [str(ROOT / "pseudoforge"), "design", "--discover-engines", "--json",
                 "--target", "Fe", "--xc", "pbesol", "--rel", "full", "--families", "nc"],
                capture_output=True, text=True, env=env, timeout=120,
            )
            self.assertEqual(res.returncode, 0, res.stderr)
            data = json.loads(res.stdout)
            by_id = {row["engine"]: row for row in data["engines"]}
            self.assertEqual(len(by_id), 9)
            self.assertTrue(by_id["ld1"]["eligible"])
            self.assertEqual(by_id["ld1"]["recommended_profile"], "psl-high")
            self.assertEqual(by_id["ld1"]["profile_kind"], "library")
            self.assertTrue(by_id["oncvpsp"]["eligible"])
            self.assertEqual(by_id["oncvpsp"]["recommended_profile"], "pseudoforge-auto")
            self.assertFalse(by_id["gth"]["eligible"])
            self.assertIn("spin-orbit", by_id["gth"]["reason"])
            self.assertFalse(by_id["uspp"]["eligible"])
            self.assertIn("does not generate nc", by_id["uspp"]["reason"])
            self.assertFalse(by_id["atompaw"]["eligible"])
            self.assertIn("does not generate nc", by_id["atompaw"]["reason"])
            mr = data["material_reference_status"]
            self.assertFalse(mr["acwf_scope"])
            self.assertIn("scalar-relativistic PBE", mr["reason"])
            # Also verify --check-compatibility table alias with --libraries-only
            tbl = subprocess.run(
                [str(ROOT / "pseudoforge"), "design", "--check-compatibility",
                 "--target", "Fe", "--xc", "pbesol", "--rel", "full", "--families", "nc",
                 "--libraries-only"],
                capture_output=True, text=True, env=env, timeout=120,
            )
            self.assertEqual(tbl.returncode, 0, tbl.stderr)
            self.assertIn("psl-high (lib)", tbl.stdout)
            self.assertNotIn("pseudoforge-auto", tbl.stdout)
            self.assertIn("Selected:", tbl.stdout)
            self.assertIn("Reference:", tbl.stdout)
            # When the local ENGINE_DIR holds PseudoDojo decks, verify it is preferred over pseudoforge-auto.
            host_engines = Path.home() / ".pseudoforge" / "engines"
            if any(host_engines.rglob("*pseudodojo*")):
                host_env = dict(os.environ, XDG_CACHE_HOME=str(Path(td) / "host-cache"))
                real_res = subprocess.run(
                    [str(ROOT / "pseudoforge"), "design", "--discover-engines", "--json",
                     "--target", "Fe", "--xc", "pbesol", "--rel", "full", "--families", "nc",
                     "--engines", "ld1,oncvpsp"],
                    capture_output=True, text=True, env=host_env, timeout=120,
                )
                self.assertEqual(real_res.returncode, 0, real_res.stderr)
                real_by_id = {row["engine"]: row for row in json.loads(real_res.stdout)["engines"]}
                self.assertEqual(real_by_id["oncvpsp"]["recommended_profile"], "pseudodojo")
                self.assertEqual(real_by_id["oncvpsp"]["profile_kind"], "library")

    def test_incompatible_explicit_engine_refused_with_alternatives(self):
        with tempfile.TemporaryDirectory(prefix="pf-ux-refuse-") as td:
            env = self._mock_env(td)
            res = subprocess.run(
                [str(ROOT / "pseudoforge"), "design", "--discover-engines",
                 "--target", "Fe", "--xc", "pbesol", "--rel", "full", "--families", "nc",
                 "--engines", "gth,uspp"],
                capture_output=True, text=True, env=env, timeout=120,
            )
            self.assertNotEqual(res.returncode, 0)
            self.assertIn("Refused:  gth", res.stdout)
            self.assertIn("Refused:  uspp", res.stdout)
            self.assertIn("Alternatives:", res.stdout)
            self.assertIn("oncvpsp", res.stdout)
            # Also verify execution path refuses incompatible explicit --engines clearly
            run_res = subprocess.run(
                [str(ROOT / "pseudoforge"), "design", "--target", "Fe", "--xc", "pbesol",
                 "--rel", "full", "--families", "nc", "--engines", "gth", "--plan",
                 "-o", str(Path(td) / "out")],
                capture_output=True, text=True, env=env, timeout=120,
            )
            self.assertNotEqual(run_res.returncode, 0)
            self.assertIn("gth", run_res.stderr)
            self.assertIn("Compatible alternatives:", run_res.stderr)

    def test_plan_without_output_or_engines_generates_and_replays_guided_protocol(self):
        with tempfile.TemporaryDirectory(prefix="pf-ux-proto-") as td:
            env = self._mock_env(td)
            proto_path = Path(td) / "guided.json"
            plan_res = subprocess.run(
                [str(ROOT / "pseudoforge"), "design", "--target", "Fe", "--xc", "pbesol",
                 "--rel", "full", "--families", "nc", "--plan", "--protocol-out", str(proto_path)],
                capture_output=True, text=True, env=env, timeout=120,
            )
            self.assertEqual(plan_res.returncode, 0, plan_res.stderr)
            self.assertIn("Output directory:", plan_res.stdout)
            self.assertIn("Generated protocol:", plan_res.stdout)
            self.assertTrue(proto_path.is_file())
            proto = json.loads(proto_path.read_text(encoding="utf-8"))
            self.assertEqual(proto["kind"], "pseudoforge-guided-protocol")
            self.assertEqual(proto["target"]["element"], "Fe")
            self.assertIn("oncvpsp", proto["engines"])
            self.assertIn("ld1", proto["engines"])
            # Feed the saved guided protocol back as positional arg
            replay_out = Path(td) / "replay"
            replay = subprocess.run(
                [str(ROOT / "pseudoforge"), "design", str(proto_path), "--plan", "-o", str(replay_out)],
                capture_output=True, text=True, env=env, timeout=120,
            )
            self.assertEqual(replay.returncode, 0, replay.stderr)
            self.assertIn("Planned ", replay.stdout)

    def test_safe_controls_exclude_unsafe_parameter_matrix_entries(self):
        import csv
        with tempfile.TemporaryDirectory(prefix="pf-ux-safe-") as td:
            env = self._mock_env(td)
            res = subprocess.run(
                [str(ROOT / "pseudoforge"), "design", "--safe-controls", "--json"],
                capture_output=True, text=True, env=env, timeout=60,
            )
            self.assertEqual(res.returncode, 0, res.stderr)
            safe = json.loads(res.stdout)
            self.assertEqual(len(safe), 9)
            matrix_path = ROOT / "experiments" / "phase5.5" / "parameter_matrix.tsv"
            if matrix_path.is_file():
                banned = set()
                with matrix_path.open(encoding="utf-8") as fh:
                    for row in csv.DictReader(fh, delimiter="\t"):
                        if row["status"] in ("invariant", "unsupported", "hardcoded"):
                            banned.add((row["engine"], row["native_name"]))
                            if row.get("pseudoforge_alias") and row["pseudoforge_alias"] != "-":
                                banned.add((row["engine"], row["pseudoforge_alias"]))
                for eid, rows in safe.items():
                    for r in rows:
                        self.assertIn(r["status"], ("searchable", "lockable"))
                        self.assertNotIn((eid, r["key"]), banned)

    def test_acwf_automatic_portfolio_refuses_incompatible_explicit_engine(self):
        protocol = self.load() if hasattr(self, "load") else {
            "element": "Si", "xc": "pbe", "relativity": "scalar", "valence_electrons": 4,
        }
        engines = [
            {"id": "ld1", "available": True, "formats": ["upf"], "families": "nc",
             "controls": [{"key": "rcut_scale", "mode": "native"}], "default_profile": "psl-high"},
            {"id": "gth", "available": True, "formats": ["gth"], "families": "nc",
             "controls": [], "default_profile": "cp2k-gth"},
        ]
        with patch.object(design, "local_catalog", return_value=engines), \
             patch.object(design, "command_refusal", return_value=None):
            with self.assertRaisesRegex(ValueError, "gth.*Compatible alternatives: ld1"):
                design.automatic_portfolio(protocol, {
                    "families": ["nc"], "engines": ["gth"], "ecutwfc": 40, "ecutrho": 160,
                })

    def test_missing_valence_reports_valid_physical_partitions(self):
        opts = pf_auto_reference.valence_options("Fe")
        by_val = {o["valence"]: o for o in opts}
        self.assertIn(16, by_val)
        self.assertIn(8, by_val)
        self.assertEqual(by_val[16]["shells"], "3s2 3p6 3d6 4s2")
        self.assertEqual(by_val[16]["core_label"], "Ne core")
        self.assertTrue(by_val[16]["recommended"])
        self.assertEqual(by_val[8]["shells"], "3d6 4s2")
        self.assertEqual(by_val[8]["core_label"], "Ar core")
        msg = pf_auto_reference.format_valence_guidance("Fe", "Elk needs the intended core/valence partition")
        self.assertIn("--valence 16", msg)
        self.assertIn("--valence 8", msg)
        self.assertIn("3s2 3p6 3d6 4s2", msg)
        self.assertIn("3d6 4s2", msg)
        # Verify CLI emits this exact guidance instead of an opaque error when Elk needs valence for Fe.
        with tempfile.TemporaryDirectory(prefix="pf-ux-val-") as td:
            env = self._mock_env(td)
            fake_elk = Path(td) / "elk-lapw"
            fake_elk.write_text("#!/bin/sh\nexit 0\n")
            fake_elk.chmod(0o755)
            fake_pw = Path(td) / "pw.x"
            fake_pw.write_text("#!/bin/sh\nexit 0\n")
            fake_pw.chmod(0o755)
            env["ELK_BIN"] = str(fake_elk)
            env["PW_BIN"] = str(fake_pw)
            res = subprocess.run(
                [str(ROOT / "pseudoforge"), "design", "--target", "Fe", "--xc", "pbesol",
                 "--rel", "full", "--families", "nc", "--engines", "ld1", "--optimize",
                 "--reference-source", "elk", "--plan", "-o", str(Path(td) / "out")],
                capture_output=True, text=True, env=env, timeout=120,
            )
            self.assertNotEqual(res.returncode, 0)
            self.assertIn("--valence 16", res.stderr)
            self.assertIn("--valence 8", res.stderr)
            self.assertIn("3s2 3p6 3d6 4s2", res.stderr)

    def test_resolve_design_cores_and_omp_threads(self):
        class Args:
            def __init__(self, cores=None):
                self.cores = cores
        with patch.dict(os.environ, {"DESIGN_CORES": "", "OMP_THREADS": ""}, clear=False):
            os.environ.pop("DESIGN_CORES", None)
            os.environ.pop("OMP_THREADS", None)
            self.assertEqual(design.resolve_design_cores(Args(None)), 1)
            self.assertEqual(design.resolve_omp_threads(1), 1)
            self.assertGreaterEqual(design.resolve_design_cores(Args("auto")), 1)
            with self.assertRaises(ValueError):
                design.resolve_design_cores(Args("0"))
            with self.assertRaises(ValueError):
                design.resolve_design_cores(Args("bad"))
        with patch.dict(os.environ, {"DESIGN_CORES": "2", "OMP_THREADS": "4"}, clear=False):
            self.assertEqual(design.resolve_design_cores(Args(None)), min(2, max(1, len(os.sched_getaffinity(0)) if hasattr(os, "sched_getaffinity") else 2)))
            self.assertEqual(design.resolve_omp_threads(2), 2)
        with patch.dict(os.environ, {"OMP_THREADS": "auto"}, clear=False):
            self.assertEqual(design.resolve_omp_threads(3), 3)

    def test_qe_launch_command_mpi_pooling_and_wrapper_unwrap(self):
        with tempfile.TemporaryDirectory(prefix="pf-qe-mpi-") as td:
            real_pw = Path(td) / "pw.x"
            real_pw.write_bytes(b"\x7fELFfake-binary")
            real_pw.chmod(0o755)
            wrapper = Path(td) / "wrap-pw.x"
            wrapper.write_text(f'#!/usr/bin/env bash\nexec /usr/bin/mpirun --bind-to none -n 1 {real_pw} "$@"\n')
            wrapper.chmod(0o755)
            mock_pw = Path(td) / "mock-pw.x"
            mock_pw.write_text("#!/bin/sh\necho mock\n")
            mock_pw.chmod(0o755)
            rendered_14 = "K_POINTS automatic\n 14 14 14 0 0 0\n"
            rendered_1 = "K_POINTS automatic\n 1 1 1 0 0 0\n"

            with patch.object(design.shutil, "which", return_value="/usr/bin/mpirun"):
                cmd1, _ = design.qe_launch_command(str(wrapper), {"PF_QE_CORES": "1"}, rendered_14)
                self.assertEqual(cmd1, [str(wrapper)])

                cmd6, env6 = design.qe_launch_command(str(wrapper), {"PF_QE_CORES": "6", "OMP_NUM_THREADS": "6"}, rendered_14)
                self.assertEqual(cmd6, ["/usr/bin/mpirun", "--bind-to", "none", "-n", "6", str(real_pw), "-nk", "6"])
                self.assertEqual(env6["OMP_NUM_THREADS"], "1")
                self.assertEqual(env6["OPENBLAS_NUM_THREADS"], "1")

                cmd_g, _ = design.qe_launch_command(str(wrapper), {"PF_QE_CORES": "6"}, rendered_1)
                self.assertEqual(cmd_g, [str(wrapper)])

                cmd_m, _ = design.qe_launch_command(str(mock_pw), {"PF_QE_CORES": "6"}, rendered_14)
                self.assertEqual(cmd_m, [str(mock_pw)])

    def test_resolve_pw_timeout_and_stop_on_pass_protocol(self):
        import pf_discover
        class Args:
            def __init__(self, pw_timeout=None):
                self.pw_timeout = pw_timeout
        with patch.dict(os.environ, {}, clear=False):
            os.environ.pop("PW_TIMEOUT", None)
            self.assertEqual(design.resolve_pw_timeout(Args(None), None, "full"), 1800)
            self.assertEqual(design.resolve_pw_timeout(Args(None), None, "scalar"), 600)
            self.assertEqual(design.resolve_pw_timeout(Args(2400), 600, "full"), 2400)
            with self.assertRaises(ValueError):
                design.resolve_pw_timeout(Args(0), None, "full")
        with patch.dict(os.environ, {"PW_TIMEOUT": "3600"}, clear=False):
            self.assertEqual(design.resolve_pw_timeout(Args(None), 600, "full"), 3600)
        disc_stub = {
            "target": {"element": "Fe", "xc": "pbesol", "relativity": "full", "valence_electrons": 16},
            "families": ["nc"],
            "engines": [{"engine": "ld1", "eligible": True, "recommended_family": "nc",
                         "recommended_profile": "psl-high", "profile_kind": "library",
                         "recommended_format": "upf", "recommended_consumer": "qe"}],
            "compatible_engines": ["ld1"], "incompatible_engines": [],
            "selected_engines": ["ld1"], "selection_reason": "test",
            "material_reference_status": {},
        }
        proto = pf_discover.generate_guided_protocol(
            disc_stub, mode="auto-run", budget_core_hours=1.0, max_trials=200,
            no_time_limit=True, stop_on_pass=True, budget_mode="until-pass", pw_timeout=2400,
        )
        cli = proto["cli_command"]
        self.assertIn("--no-time-limit", cli)
        self.assertIn("--stop-on-pass", cli)
        self.assertIn("--pw-timeout", cli)
        self.assertNotIn("--budget-core-hours", cli)
        self.assertEqual(proto["search"]["budget_mode"], "until-pass")
        self.assertTrue(proto["search"]["stop_on_pass"])

    def test_early_park_progress_summary_and_opium_step(self):
        import pf_native_screen as ns
        import pf_joint_search as js
        self.assertIsNotNone(ns._unrecoverable_arm_reason({
            "status": "failed",
            "error": "State: 3d1.5 is unbound -- APE has no working GGA path for an open-d transition metal.",
        }))
        self.assertIsNone(ns._unrecoverable_arm_reason({
            "status": "generated",
            "error": "State: 3d1.5 is unbound -- APE has no working GGA path",
        }))
        arms = [
            {"engine": "ape", "family": "nc", "profile": "pseudoforge-auto",
             "optimization": {"state": "unsupported", "stopped_by": "open-d GGA"},
             "trials": [{"id": "stock", "status": "failed"}]},
            {"engine": "opium", "family": "nc", "profile": "pseudoforge-auto",
             "optimization": {"state": "searching"},
             "trials": [{"id": "stock", "status": "generated", "valence_electrons": 8.0,
                         "material_training": {"error": 3.736}}]},
        ]
        line = ns._format_progress_line(2, 60, arms, 120.0, None, True)
        self.assertIn("[2/60 | 3.3%]", line)
        self.assertIn("ape:parked(1)", line)
        self.assertIn("opium:1(best 3.74x tol)", line)
        self.assertIn("until-pass", line)
        tbl = ns._format_summary_table(arms)
        self.assertIn("ENGINE/FAM", tbl)
        self.assertIn("BEST/TOL", tbl)
        self.assertIn("ape/nc", tbl)
        self.assertIn("3.736x", tbl)
        # Verify gentle +-4% radius step on OPIUM vs +-10% on other engines.
        with tempfile.TemporaryDirectory(prefix="pf-opium-step-") as td:
            proj = Path(td)
            (proj / "inputs").mkdir()
            (proj / "inputs" / "fe.param").write_text("[Atom]\nFe\n1\n320 6.0 -\n[Pseudo]\n2 2.42 2.42\nopt\n")
            eng_op = {"id": "opium", "controls": [{"key": "channel_radii", "mode": "native"}], "native_options": []}
            eng_ld = {"id": "ld1", "controls": [{"key": "channel_radii", "mode": "native"}], "native_options": []}
            (proj / "inputs" / "Fe.in").write_text("&inputp\n/\n3D 3 2 6.0 0.0 2.42 2.42\n")
            op_axes, _ = js.catalogue(eng_op, "nc", "Fe", proj)
            if "radius:d" in op_axes:
                self.assertAlmostEqual(op_axes["radius:d"].step, 2.42 * 0.04, places=4)
            # Direct check on formula via mock stock_values for ld1
            with patch.object(js, "stock_values", return_value=({"radius:d": 2.42}, "")):
                ld_axes, _ = js.catalogue(eng_ld, "nc", "Fe", proj)
                op_axes2, _ = js.catalogue(eng_op, "nc", "Fe", proj)
            self.assertAlmostEqual(op_axes2["radius:d"].step, 2.42 * 0.04, places=4)
            self.assertAlmostEqual(ld_axes["radius:d"].step, 2.42 * 0.10, places=4)


if __name__ == "__main__":
    suite = unittest.defaultTestLoader.loadTestsFromModule(__import__(__name__))
    result = unittest.TextTestRunner(verbosity=2).run(suite)
    failed = len(result.failures) + len(result.errors)
    print(f"{result.testsRun - failed - len(result.skipped)} passed, {failed} failed, {len(result.skipped)} skipped")
    raise SystemExit(not result.wasSuccessful())
