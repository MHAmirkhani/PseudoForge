"""Comprehensive verification of all 9 engines, 100 TSV controls, Optimizer v2, Transfer v2, and UCB."""
from collections import deque
from pathlib import Path
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))

from pf_control_transfer import map_roles, routes  # noqa: E402
from pf_engine_constraints import control_tier, ordered_axis_keys  # noqa: E402
from pf_joint_search import (  # noqa: E402
    Axis, catalogue, donor_channel_priorities, encode, mapped_proposals,
    next_trial, stock_values, transferable,
)
from pf_material_search import ineligible_reason  # noqa: E402
from pf_native_diagnostics import ghost_diagnostic  # noqa: E402
from pf_native_screen import _pop_next_arm  # noqa: E402


class AllEnginesConstraintTests(unittest.TestCase):
    def test_all_tsv_controls_have_explicit_tier_and_catalogue_builds(self):
        tsv_lines = [
            line.split("\t")
            for line in (ROOT / "data/physics-controls.tsv").read_text().splitlines()
            if line and not line.startswith("#")
        ]
        self.assertGreaterEqual(len(tsv_lines), 95)
        engines_seen = set()
        for eng, key, *_ in tsv_lines:
            engines_seen.add(eng)
            self.assertIn(control_tier(eng, "native:" + key), ("physics", "repair"))
        self.assertEqual(
            engines_seen,
            {"ld1", "oncvpsp", "uspp", "fhi98pp", "opium", "gth", "atompaw", "ape", "adpack"},
        )

    def test_atompaw_auto_expands_paw_rc_and_clamps_local_channel(self):
        with tempfile.TemporaryDirectory() as folder:
            proj = Path(folder)
            (proj / "inputs").mkdir()
            (proj / "inputs/Ga.atompaw.input").write_text(
                "\n".join([
                    "Ga 31", "GGA-PBE scalarrelativistic loggridv4 2001",
                    "4 4 3 0 0 0", "3 2 10", "4 0 2", "4 1 1", "0 0 0",
                    "c", "c", "c", "v", "c", "c", "v", "v",
                    "2", "1.96", "n", "n", "n",
                    "VANDERBILT Besselshape", "3 0", "1.96", "1.96", "1.96",
                ]) + "\n"
            )
            eng = {
                "id": "atompaw",
                "controls": [
                    {"key": "channel_radii", "mode": "native"},
                    {"key": "rcut_scale", "mode": "native"},
                ],
                "native_options": [
                    {"key": "paw.shape", "type": "enum", "minimum": "Besselshape,SINC2"},
                    {"key": "paw.local_channel", "type": "integer", "minimum": "0", "maximum": "4"},
                    {"key": "paw.rc", "type": "positive", "minimum": "0", "maximum": "30"},
                    {"key": "paw.rc_core", "type": "positive", "minimum": "0", "maximum": "30"},
                    {"key": "paw.projector_energy", "type": "number", "minimum": "-100", "maximum": "100"},
                ],
            }
            axes, held = catalogue(eng, "paw", "Ga", proj)
            self.assertIn("native:paw.local_channel", held)
            # Expanding radius:d beyond baseline paw.rc=1.96 automatically expands free paw.rc!
            out = encode({"radius:d": 2.3}, axes, engine="atompaw", family="paw")
            self.assertIn("d:2.3", out["channel_radii"])
            opts = dict(e.split("=", 1) for e in out["engine_options"])
            self.assertGreater(float(opts["paw.rc"]), 2.3)
            # Rejects invalid channel when paw.rc is explicitly locked too small.
            with self.assertRaises(ValueError):
                encode({"radius:d": 2.3}, axes, {"engine_options": ["paw.rc=1.96"]},
                       engine="atompaw", family="paw")
            # Rejects lowering local_channel into occupied projector range cleanly.
            with self.assertRaises(ValueError):
                encode({"native:paw.local_channel": 2}, {**axes, "native:paw.local_channel": Axis(3, 0, 3, 1)},
                       engine="atompaw", family="paw")
            # Clamps rc_shape / rc_vloc strictly below paw.rc even when rounded value equals or exceeds rc.
            out_shape = encode(
                {"radius:d": 1.47, "native:paw.rc_shape": 2.019},
                {**axes, "native:paw.rc": Axis(2.0188, 1.4, 3.0, 0.1), "native:paw.rc_shape": Axis(1.96, 1.0, 2.8, 0.1)},
                engine="atompaw", family="paw",
            )
            opts_shape = dict(e.split("=", 1) for e in out_shape["engine_options"])
            self.assertLess(float(opts_shape["paw.rc_shape"]), 2.0188)

    def test_oncvpsp_local_radius_and_lloc4_coupling(self):
        axes = {
            "radius:s": Axis(2.1, 1.5, 2.6, 0.1),
            "radius:p": Axis(2.2, 1.5, 2.6, 0.1),
            "radius:d": Axis(1.9, 1.4, 2.5, 0.1),
            "lloc": Axis(2, choices=(0, 1, 2, 4)),
            "rcloc": Axis(1.8, 1.0, 2.4, 0.1),
            "native:dvloc0": Axis(0.0, -10.0, 10.0, 0.25),
            "native:grid.rlmax": Axis(6.0, 4.0, 12.0, 0.5, tier="repair"),
        }
        # rcloc without lloc=4 flips free lloc to 4 and keeps rcloc <= min_r=1.9.
        out = encode({"rcloc": 2.2}, axes, engine="oncvpsp", family="nc")
        self.assertEqual(out["lloc"], 4)
        self.assertLessEqual(out["rcloc"], 1.9)
        # Shrinking radius:s below local channel radius:d when lloc=2 is rejected pre-binary!
        with self.assertRaises(ValueError):
            encode({"radius:s": 1.6}, axes, {"lloc": 2}, engine="oncvpsp", family="nc")
        # Active keys omit grid.rlmax and dvloc0 while lloc=2.
        active = ordered_axis_keys(axes, tier="physics", engine="oncvpsp", values={})
        self.assertNotIn("native:grid.rlmax", active)
        self.assertNotIn("native:dvloc0", active)
        self.assertNotIn("rcloc", active)

    def test_ld1_paw_preserves_aug_allows_minus1_and_blocks_local_projector(self):
        with tempfile.TemporaryDirectory() as folder:
            proj = Path(folder)
            (proj / "inputs").mkdir()
            (proj / "inputs/Sc.in").write_text(
                "&input config='[Ar] 4s2 3d1' /\n"
                "&inputp lloc=-1 rcloc=1.2 which_augfun='PSQ' nlcc=.false. /\n"
                "3\n3S 1 0 2.0 0.0 0.90 1.30 0.0\n4P 2 1 0.0 0.5 0.90 1.45 0.0\n3D 3 2 1.0 0.0 1.00 1.50 0.0\n"
            )
            eng = {
                "id": "ld1",
                "controls": [
                    {"key": "channel_radii", "mode": "native"},
                    {"key": "lloc", "mode": "native"},
                    {"key": "rcloc", "mode": "native"},
                    {"key": "nlcc", "mode": "native"},
                    {"key": "rcore", "mode": "native"},
                    {"key": "extra_projectors", "mode": "native"},
                    {"key": "tr2", "mode": "native"},
                ],
                "native_options": [],
            }
            axes, _ = catalogue(eng, "paw", "Sc", proj)
            self.assertIn(-1, axes["lloc"].choices)
            self.assertEqual(axes["tr2"].tier, "repair")
            # Changing radius:s on PAW preserves baseline augmentation:s=1.30.
            out = encode({"radius:s": 0.99}, axes, engine="ld1", family="paw")
            self.assertEqual(out["channel_radii"], ["s:0.99:1.3"])
            # Putting extra 4P projector when lloc=1 is blocked before ld1.x!
            with self.assertRaises(ValueError):
                encode({"lloc": 1, "extra_projector": "4P:0.25"}, axes, engine="ld1", family="paw")
            # Changing rcore when stock nlcc=off auto-enables nlcc=on cleanly.
            nlcc_out = encode({"rcore": 0.7}, axes, engine="ld1", family="paw")
            self.assertEqual(nlcc_out["nlcc"], "on")

    def test_fhi98pp_virtual_rcut_scale_opium_ape_uspp_adpack_gth(self):
        # fhi98pp virtual rcut_scale converts cleanly into channel_radii.
        fhi_axes = {"radius:s": Axis(2.0, 1.4, 2.8, 0.1), "radius:p": Axis(2.2, 1.5, 3.0, 0.1),
                    "rcut_scale": Axis(1.0, 0.75, 1.25, 0.05)}
        fhi_out = encode({"rcut_scale": 0.9}, fhi_axes, engine="fhi98pp", family="nc")
        self.assertNotIn("rcut_scale", fhi_out)
        self.assertEqual(fhi_out["channel_radii"], ["p:1.98", "s:1.8"])

        # gth weights step logarithmically and freeze FITPAR on radius changes.
        gth_axes = {
            "radius:s": Axis(0.5, 0.2, 1.2, 0.05),
            "native:fit.eigenvalue_weight": Axis(1.0, 1e-2, 1e4, 1.0, log_scale=True),
            "native:fit.radius_free": Axis("1", choices=("0", "1")),
        }
        self.assertEqual(gth_axes["native:fit.eigenvalue_weight"].neighbours(1.0, 1.0), (0.5, 2.0))
        gth_out = encode({"radius:s": 0.45}, gth_axes, engine="gth", family="nc")
        self.assertIn("fit.radius_free=0", gth_out["engine_options"])

        # uspp rejects rinner > min(channel_radii) cleanly.
        us_axes = {"radius:s": Axis(1.8, 1.2, 2.4, 0.1), "native:rinner": Axis(1.5, 0.5, 3.0, 0.1)}
        with self.assertRaises(ValueError):
            encode({"native:rinner": 2.0}, us_axes, engine="uspp", family="us")

        # adpack hides polynomial/pulay controls in simple mode and enforces History <= maxIter.
        ad_axes = {
            "native:local.type": Axis("simple", choices=("simple", "polynomial")),
            "native:local.part.vps": Axis(0, 0, 14, 1, integer=True),
            "native:local.origin.ratio": Axis(3.0, 0.1, 100.0, 0.3),
            "native:scf.Mixing.Type": Axis("Simple", choices=("Simple", "Pulay"), tier="repair"),
            "native:scf.Mixing.History": Axis(5, 1, 20, 1, integer=True, tier="repair"),
            "native:scf.maxIter": Axis(4, 1, 2000, 1, integer=True, tier="repair"),
        }
        act = ordered_axis_keys(ad_axes, engine="adpack")
        self.assertNotIn("native:local.origin.ratio", act)
        self.assertNotIn("native:scf.Mixing.History", act)
        with self.assertRaises(ValueError):
            encode({"native:scf.Mixing.History": 10}, ad_axes, engine="adpack", family="nc")

        # opium method=tm rejects opt.* and active keys hide opt.* cleanly.
        op_axes = {
            "radius:d": Axis(1.8, 1.2, 2.5, 0.1),
            "native:method": Axis("opt", choices=("opt", "tm")),
            "native:opt.qcut.d": Axis(7.0, 1.0, 30.0, 0.7),
        }
        with self.assertRaises(ValueError):
            encode({"native:method": "tm", "native:opt.qcut.d": 6.0}, op_axes, engine="opium", family="nc")
        act_tm = ordered_axis_keys(op_axes, engine="opium", values={"native:method": "tm"})
        self.assertNotIn("native:opt.qcut.d", act_tm)

        # ape multi-projector deck omits native:scheme cleanly.
        with tempfile.TemporaryDirectory() as folder:
            proj = Path(folder)
            (proj / "inputs").mkdir()
            (proj / "inputs/Si.inp.ape").write_text(
                "NuclearCharge = 14\nODEIntTolerance = 1e-10\n%PPComponents\n3 | 0 | 2.0 | tm | 2\n%\n"
            )
            ape_eng = {
                "id": "ape",
                "controls": [{"key": "channel_radii", "mode": "native"}],
                "native_options": [
                    {"key": "scheme", "type": "enum", "minimum": "tm,ham"},
                    {"key": "ODEIntTolerance", "type": "positive", "minimum": "0", "maximum": "1"},
                ],
            }
            ape_axes, ape_held = catalogue(ape_eng, "nc", "Si", proj)
            self.assertNotIn("native:scheme", ape_axes)
            self.assertIn("native:scheme", ape_held)
            self.assertEqual(ape_axes["native:ODEIntTolerance"].tier, "repair")


class OptimizerAndTransferV2Tests(unittest.TestCase):
    def test_oncv_reports_positive_ghost_separately_and_disqualifies_it(self):
        with tempfile.TemporaryDirectory() as folder:
            project = Path(folder)
            (project / "logs").mkdir()
            (project / "logs/Si.log").write_text(
                "  0  0.917793  2.262292  45.00  WARNING - GHOST(+)\n"
                "  1  0.950510  2.473881  46.00  WARNING - GHOST(+)\n"
            )
            verdict = ghost_diagnostic("oncvpsp", project, "Si")
        self.assertEqual(verdict["status"], "positive_energy_detected")
        self.assertEqual(verdict["basis_cutoff_Ry"], 45)
        self.assertEqual(verdict["channels"], ["p", "s"])
        self.assertEqual(ineligible_reason({"valence_electrons": 4}, {
            "status": "generated", "valence_electrons": 4, "ghost_check": verdict})[0], "atomic_precheck_failed")

    def test_ape_ghost_recovery_uses_the_flagged_channel_and_respects_locks(self):
        with tempfile.TemporaryDirectory() as folder:
            project = Path(folder)
            (project / "logs").mkdir()
            log = project / "logs/Si.log"
            log.write_text("Ghost state analysis:\n State: 3s0.5\n => Ghost state found\n"
                           " State: 3p1.5\n => No ghost states\n")
            verdict = ghost_diagnostic("ape", project, "Si")
            self.assertEqual((verdict["status"], verdict["states"]), ("detected", ["3s0.5"]))
            log.write_text("Ghost state analysis:\n State: 3s0.5\n => No ghost states\n State: 3p1.5\n")
            self.assertEqual(ghost_diagnostic("ape", project, "Si")["status"], "unresolved")
        arm = {"engine": "ape", "family": "nc", "trials": [
            {"id": "stock", "status": "failed", "options": {}, "binary_variant": None, "ghost_check": verdict}]}
        axes = {"lloc": Axis(None, choices=(1, 0)), "radius:p": Axis(3.56, 1, 5, 0.356)}
        options, _, decision = next_trial(arm, [arm], {("ape", "nc"): axes})
        self.assertEqual(options, {"lloc": 0})
        self.assertEqual(decision["kind"], "ghost_repair")
        arm["fixed_options"] = {"lloc": 1}
        axes.pop("lloc")
        options, _, _ = next_trial(arm, [arm], {("ape", "nc"): axes})
        self.assertEqual(options, {"lloc": 1, "channel_radii": ["p:3.204"]})

    def test_multi_axis_optimizer_recenters_immediately_and_converges(self):
        # 6D problem where radius:d dominates optimum at d=1.55, plus noisy grid/tol Tier-2 axes.
        axes = {
            "radius:s": Axis(2.0, 1.3, 2.6, 0.15),
            "radius:p": Axis(2.1, 1.3, 2.6, 0.15),
            "radius:d": Axis(1.85, 1.2, 2.5, 0.15),
            "native:opt.qcut.d": Axis(7.0, 3.0, 15.0, 0.8),
            "native:tol.energy": Axis(1e-8, 1e-12, 1e-4, 0.25, tier="repair", log_scale=True),
            "native:tol.potential": Axis(1e-6, 1e-12, 1e-3, 0.25, tier="repair", log_scale=True),
        }

        def eval_trial(tid, opts, vals, dec):
            rd = vals.get("radius:d", 1.85)
            rp = vals.get("radius:p", 2.1)
            qd = vals.get("native:opt.qcut.d", 7.0)
            err = 0.08 + 12.0 * (rd - 1.55) ** 2 + 0.8 * (rp - 1.95) ** 2 + 0.02 * (qd - 7.8) ** 2
            return {
                "id": tid, "status": "generated", "options": opts, "binary_variant": None,
                "search_values": vals, "decision": dec, "valence_electrons": 13,
                "material_training": {"resolved": True, "passes": err <= 1.0, "drift": 0.005, "error": err},
            }

        arm = {"engine": "opium", "family": "nc", "trials": [eval_trial("stock", {}, {}, {})]}
        spaces = {("opium", "nc"): axes}
        for step in range(18):
            choice = next_trial(arm, [arm], spaces, transfer=False, seed=37)
            if choice is None:
                break
            opts, vals, dec = choice
            # Confirm Tier-2 tolerance keys are NEVER explored during healthy physics convergence.
            self.assertNotIn("tol.energy", " ".join(opts.get("engine_options", [])))
            self.assertNotIn("tol.potential", " ".join(opts.get("engine_options", [])))
            arm["trials"].append(eval_trial(f"p{step}", opts, vals, dec))

        best = min(arm["trials"], key=lambda r: r["material_training"]["error"])
        # Immediate recenter + line search must drive error below 0.25 well within 18 trials!
        self.assertLess(best["material_training"]["error"], 0.25)
        self.assertLess(best["material_training"]["error"], arm["trials"][0]["material_training"]["error"] * 0.25)

    def test_qcut_and_channel_priority_transfer_plus_atompaw_coadapt(self):
        spaces = {
            ("opium", "nc"): {
                "radius:d": Axis(1.87, 1.3, 2.4, 0.1),
                "native:opt.qcut.d": Axis(7.0, 3.0, 15.0, 0.8),
            },
            ("oncvpsp", "nc"): {
                "radius:d": Axis(2.1, 1.4, 2.7, 0.1),
                "native:qcut.d": Axis(6.0, 2.0, 16.0, 0.8),
            },
            ("atompaw", "paw"): {
                "radius:s": Axis(1.9, 1.3, 2.5, 0.1),
                "radius:d": Axis(1.9, 1.3, 2.5, 0.1),
                "native:paw.rc": Axis(2.0, 1.2, 4.0, 0.1),
            },
        }
        self.assertIn(("native:qcut.d", "native:opt.qcut.d"),
                      list(routes(("oncvpsp", "nc"), ("opium", "nc"), spaces[("oncvpsp", "nc")], spaces[("opium", "nc")])))
        self.assertIn("native:qcut.d ← native:opt.qcut.d",
                      map_roles(("oncvpsp", "nc"), ("opium", "nc"), spaces[("oncvpsp", "nc")], spaces[("opium", "nc")]))
        donor_arm = {
            "engine": "opium", "family": "nc",
            "trials": [
                {"id": "stock", "status": "generated", "binary_variant": None, "options": {},
                 "valence_electrons": 13, "material_training": {"resolved": True, "passes": False, "drift": 0.01, "error": 1.4}},
                {"id": "probe-01", "status": "generated", "binary_variant": None,
                 "options": {"channel_radii": ["d:2.10"], "engine_options": ["opt.qcut.d=8.4"]},
                 "search_values": {"radius:d": 2.10, "native:opt.qcut.d": 8.4},
                 "valence_electrons": 13, "material_training": {"resolved": True, "passes": True, "drift": 0.01, "error": 0.7}},
            ],
        }
        paw_arm = {
            "engine": "atompaw", "family": "paw",
            "trials": [
                {"id": "stock", "status": "generated", "binary_variant": None, "options": {},
                 "valence_electrons": 13, "material_training": {"resolved": True, "passes": False, "drift": 0.01, "error": 4.9}},
                {"id": "probe-01", "status": "generated", "binary_variant": None, "options": {"channel_radii": ["s:1.8"]},
                 "search_values": {"radius:s": 1.8},
                 "valence_electrons": 13, "material_training": {"resolved": True, "passes": False, "drift": 0.01, "error": 4.8}},
            ],
        }
        self.assertEqual(donor_channel_priorities(paw_arm, [donor_arm, paw_arm]), ("d",))
        proposal = next_trial(paw_arm, [donor_arm, paw_arm], spaces, transfer=True)
        self.assertIsNotNone(proposal)
        opts, _, dec = proposal
        self.assertEqual(dec["kind"], "transfer")
        # Mapped radius:d = 1.9 * (2.10 / 1.87) ~= 2.1337 > paw.rc (2.0), so paw.rc is auto-expanded!
        self.assertTrue(any(e.startswith("paw.rc=") and float(e.split("=")[1]) > 2.13 for e in opts["engine_options"]))

    def test_ucb_arm_scheduler_and_atomic_precheck(self):
        def make_arm(name, err, trials_count):
            t0 = {"id": "stock", "status": "generated", "valence_electrons": 4,
                  "material_training": {"resolved": True, "passes": False, "drift": 0.01, "error": err}}
            ts = [t0] + [{"id": f"p{i}", "status": "generated", "valence_electrons": 4,
                          "material_training": {"resolved": True, "passes": False, "drift": 0.01, "error": err}}
                         for i in range(1, trials_count)]
            return {"engine": name, "family": "nc", "trials": ts}

        near = make_arm("opium", 1.04, 4)
        far = make_arm("atompaw", 5.0, 4)
        state = deque([(far, deque()), (near, deque())])
        chosen, _ = _pop_next_arm(state, "accuracy", True)
        self.assertEqual(chosen["engine"], "opium")
        underexplored = make_arm("ape", 9.0, 3)
        state = deque([(near, deque()), (underexplored, deque())])
        chosen, _ = _pop_next_arm(state, "accuracy", True)
        self.assertEqual(chosen["engine"], "ape")

        self.assertEqual(
            ineligible_reason({"valence_electrons": 4}, {
                "status": "generated", "valence_electrons": 4, "valence_compatible": True,
                "logderivative_nonconvergence_count": 2, "native": {"transferability": "good"},
            })[0],
            "atomic_precheck_failed",
        )

    def test_matched_donor_can_propose_repair_for_rejected_recipient(self):
        def trial(name, error, values=None):
            return {"id": name, "status": "generated", "binary_variant": None, "options": {},
                    "valence_electrons": 4, "search_values": values or {},
                    "material_training": {"resolved": True, "passes": True, "error": error, "drift": .01}}

        recipient = {"engine": "ape", "family": "nc", "trials": [{
            "id": "stock", "status": "failed", "binary_variant": None, "options": {},
            "ghost_check": {"status": "detected", "channels": ["s"]},
        }]}
        donor = {"engine": "oncvpsp", "family": "nc",
                 "trials": [trial("stock", .8), trial("tuned", .2, {"radius:p": 1.9})]}
        spaces = {("ape", "nc"): {"radius:p": Axis(3, 1, 4, .25)},
                  ("oncvpsp", "nc"): {"radius:p": Axis(2, 1, 3, .1)}}
        _, changed, choice = next_trial(recipient, [recipient, donor], spaces, expected_valence=4)
        self.assertEqual((choice["kind"], choice["purpose"], choice["donor"]["engine"]),
                         ("transfer", "ghost_repair", "oncvpsp"))
        self.assertAlmostEqual(changed["radius:p"], 2.85)
        _, _, other_partition = next_trial(recipient, [recipient, donor], spaces, expected_valence=6)
        self.assertEqual(other_partition["kind"], "ghost_repair")


class Phase55NewControlsAndBoundsTests(unittest.TestCase):
    def test_oncvpsp_nlcc_and_lpopt_constraints_and_replay(self):
        import subprocess
        oncv_axes = {
            "lloc": Axis(4, choices=(4, 2)),
            "nlcc": Axis("off", choices=("on", "off")),
            "native:lpopt": Axis(5, 1, 5, 1, integer=True),
            "native:icmod": Axis(0, 0, 4, 1, integer=True),
            "native:fcfact": Axis(5.0, 0.05, 20.0, 0.5),
            "native:rcfact": Axis(1.3, 0.1, 5.0, 0.1),
        }
        act_off = ordered_axis_keys(oncv_axes, tier="physics", engine="oncvpsp", values={"native:icmod": 0, "lloc": 4})
        self.assertIn("native:lpopt", act_off)
        self.assertNotIn("native:fcfact", act_off)
        self.assertNotIn("native:rcfact", act_off)
        act_ic3 = ordered_axis_keys(oncv_axes, tier="physics", engine="oncvpsp", values={"nlcc": "on", "native:icmod": 3, "lloc": 4})
        self.assertIn("native:fcfact", act_ic3)
        self.assertIn("native:rcfact", act_ic3)
        act_ic2 = ordered_axis_keys(oncv_axes, tier="physics", engine="oncvpsp", values={"nlcc": "on", "native:icmod": 2, "lloc": 4})
        self.assertIn("native:fcfact", act_ic2)
        self.assertNotIn("native:rcfact", act_ic2)
        with self.assertRaises(ValueError):
            encode({"native:icmod": 2, "native:rcfact": 1.3}, oncv_axes, engine="oncvpsp", family="nc")
        with self.assertRaises(ValueError):
            encode({"native:icmod": 0, "native:fcfact": 3.0}, oncv_axes, engine="oncvpsp", family="nc")
        with self.assertRaises(ValueError):
            encode({"nlcc": "on", "native:icmod": 0}, oncv_axes, engine="oncvpsp", family="nc")
        with self.assertRaises(ValueError):
            encode({"lloc": 2, "native:lpopt": 4}, oncv_axes, engine="oncvpsp", family="nc")

        # Lock semantics: locked icmod=3 + lpopt=4 cannot be mutated and drop from active axes.
        fixed = {"lloc": 4, "engine_options": ["icmod=3", "lpopt=4"]}
        locked_active = ordered_axis_keys(oncv_axes, tier="physics", engine="oncvpsp", values={}, fixed=fixed)
        self.assertNotIn("native:lpopt", locked_active)
        self.assertNotIn("native:icmod", locked_active)
        locked_out = encode({"native:fcfact": 2.9, "native:rcfact": 1.45}, oncv_axes, fixed=fixed, engine="oncvpsp", family="nc")
        self.assertIn("icmod=3", locked_out["engine_options"])
        self.assertIn("lpopt=4", locked_out["engine_options"])

        # Exact byte-identical locked replay through native-controls.awk.
        root = Path(__file__).resolve().parent.parent
        deck = (root / "data/params/sg15/elements/05_B/B_ONCV_PBE-1.0.dat").read_text(encoding="utf-8")
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "B.dat"
            p.write_text(deck, encoding="utf-8")
            cmd = ["awk", "-v", "eng=oncvpsp", "-v", "opts=lpopt=4 icmod=3 fcfact=2.9 rcfact=1.45", "-f",
                   str(root / "tools/awk/native-controls.awk"), str(p)]
            r1 = subprocess.run(cmd, check=True, capture_output=True, text=True)
            r2 = subprocess.run(cmd, check=True, capture_output=True, text=True)
            self.assertEqual(r1.stdout, r2.stdout)
            self.assertIn("4 4 ", r1.stdout)
            self.assertIn("3 2.9 1.45", r1.stdout)

    def test_uspp_nang4_qtryc_and_uspp_ae_isolation(self):
        import subprocess
        root = Path(__file__).resolve().parent.parent
        awk_path = str(root / "tools/awk/native-controls.awk")
        for el_path, expected in (
            ("data/params/gbrv/Work_GBRV/056-Ba/ba_pbe_v1/Ba_ps.adat", "    3    6  12.50000"),
            ("data/params/gbrv/Work_GBRV/077-Ir/ir_pbe_v1.2/Ir_ps.adat", "    3   8   12.50000"),
        ):
            r1 = subprocess.run(["awk", "-v", "eng=uspp", "-v", "opts=qtryc=12.5 damp=0.25", "-f", awk_path,
                                 str(root / el_path)], check=True, capture_output=True, text=True)
            r2 = subprocess.run(["awk", "-v", "eng=uspp", "-v", "opts=qtryc=12.5 damp=0.25", "-f", awk_path,
                                 str(root / el_path)], check=True, capture_output=True, text=True)
            self.assertEqual(r1.stdout, r2.stdout)
            self.assertIn(expected, r1.stdout)
        # uspp-ae receives all engine_options alongside thresh/tol/damp/maxit and must NOT look for ifqopt in ae_ref.adat.
        ae = root / "data/params/gbrv/Work_GBRV/056-Ba/ba_pbe_v1/Ba_ae_1.adat"
        rae = subprocess.run(["awk", "-v", "eng=uspp-ae", "-v", "opts=qtryc=12.5 damp=0.25", "-f", awk_path, str(ae)],
                             check=True, capture_output=True, text=True)
        self.assertIn("0.25000", rae.stdout)
        # Out-of-range qtryc must be refused explicitly by native-controls.awk.
        bad = subprocess.run(["awk", "-v", "eng=uspp", "-v", "opts=qtryc=0", "-f", awk_path,
                              str(root / "data/params/gbrv/Work_GBRV/056-Ba/ba_pbe_v1/Ba_ps.adat")],
                             capture_output=True, text=True)
        self.assertNotEqual(bad.returncode, 0)

    def test_opium_ape_and_adpack_new_controls_and_conflict_guards(self):
        import subprocess
        root = Path(__file__).resolve().parent.parent
        awk_path = str(root / "tools/awk/native-controls.awk")
        # OPIUM: pcc.method + grid.ngrid active/conflict guards.
        op_axes = {
            "nlcc": Axis("off", choices=("on", "off")),
            "native:pcc.method": Axis("lfc", choices=("lfc", "fuchs")),
            "native:grid.ngrid": Axis(1201, 400, 4000, 50, integer=True, tier="repair"),
        }
        self.assertNotIn("native:pcc.method", ordered_axis_keys(op_axes, engine="opium", values={"nlcc": "off"}))
        with self.assertRaises(ValueError):
            encode({"nlcc": "off", "native:pcc.method": "fuchs"}, op_axes, engine="opium", family="nc")
        op_out = encode({"nlcc": "on", "native:pcc.method": "lfc", "native:grid.ngrid": 1400},
                        op_axes, engine="opium", family="nc")
        self.assertIn("pcc.method=lfc", op_out["engine_options"])
        self.assertIn("grid.ngrid=1400", op_out["engine_options"])

        # APE: MixingSteps requires MixingScheme=broyden; MeshFiniteDiffOrder requires finite_diff.
        ape_axes = {
            "native:MixingScheme": Axis("broyden", choices=("linear", "broyden"), tier="repair"),
            "native:MixingSteps": Axis(3, 2, 20, 1, integer=True, tier="repair"),
            "native:MeshDerivMethod": Axis("cubic_spline", choices=("cubic_spline", "finite_diff"), tier="repair"),
            "native:MeshFiniteDiffOrder": Axis(4, 1, 10, 1, integer=True, tier="repair"),
        }
        self.assertNotIn("native:MixingSteps",
                         ordered_axis_keys(ape_axes, tier="repair", engine="ape", values={"native:MixingScheme": "linear"}))
        self.assertNotIn("native:MeshFiniteDiffOrder",
                         ordered_axis_keys(ape_axes, tier="repair", engine="ape", values={"native:MeshDerivMethod": "cubic_spline"}))
        with self.assertRaises(ValueError):
            encode({"native:MixingScheme": "linear", "native:MixingSteps": 5}, ape_axes, engine="ape", family="nc")
        with self.assertRaises(ValueError):
            encode({"native:MeshDerivMethod": "cubic_spline", "native:MeshFiniteDiffOrder": 3}, ape_axes, engine="ape", family="nc")

        # ADPACK: scf.Min.Mixing.Weight <= beta <= scf.Max.Mixing.Weight <= 1.
        adp_axes = {
            "beta": Axis(0.3, 0.05, 0.9, 0.05, tier="repair"),
            "native:scf.Min.Mixing.Weight": Axis(0.001, 0.0001, 0.5, 0.01, tier="repair"),
            "native:scf.Max.Mixing.Weight": Axis(0.8, 0.1, 1.0, 0.05, tier="repair"),
        }
        with self.assertRaises(ValueError):
            encode({"native:scf.Min.Mixing.Weight": 0.6, "native:scf.Max.Mixing.Weight": 0.2},
                   adp_axes, engine="adpack", family="nc")
        with self.assertRaises(ValueError):
            encode({"beta": 0.05, "native:scf.Min.Mixing.Weight": 0.1}, adp_axes, engine="adpack", family="nc")

        # Verify APE & ADPACK CLI awk guards reject invalid combos too.
        with tempfile.TemporaryDirectory() as td:
            ape_in = Path(td) / "Si.inp.ape"
            ape_in.write_text("NuclearCharge = 14\n%PPComponents\n3 | 0 | 2.0 | tm\n%\n", encoding="utf-8")
            bad_ape = subprocess.run(["awk", "-v", "eng=ape", "-v", "opts=MixingScheme=linear MixingSteps=4",
                                      "-f", awk_path, str(ape_in)], capture_output=True, text=True)
            self.assertNotEqual(bad_ape.returncode, 0)
            adp_in = Path(td) / "Se.in"
            adp_in.write_text("scf.Init.Mixing.Weight 0.2\n<pseudo.NandL\n0 4 0 2.1 0.0\npseudo.NandL>\n", encoding="utf-8")
            bad_adp = subprocess.run(["awk", "-v", "eng=adpack",
                                      "-v", "opts=scf.Min.Mixing.Weight=0.5 scf.Max.Mixing.Weight=0.1",
                                      "-f", awk_path, str(adp_in)], capture_output=True, text=True)
            self.assertNotEqual(bad_adp.returncode, 0)


if __name__ == "__main__":
    unittest.main()
