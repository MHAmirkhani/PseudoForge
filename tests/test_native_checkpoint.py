#!/usr/bin/env python3
"""Checkpoint, interrupt/resume, tamper detection, and reboot recovery tests for --native-screen."""

from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import shutil
import signal
import stat
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
import pf_design as design  # noqa: E402
import pf_native_screen as native_screen  # noqa: E402


SI_TEMPLATE = """&CONTROL
 calculation='scf', prefix='{{PREFIX}}', outdir='{{OUTDIR}}', pseudo_dir='{{PSEUDO_DIR}}', tprnfor=.true., tstress=.true.
/
&SYSTEM
 ibrav=1, celldm(1)=10.0, nat=1, ntyp=1, ecutwfc={{ECUTWFC}}, ecutrho={{ECUTRHO}}
/
&ELECTRONS
 conv_thr=1.0d-8
/
ATOMIC_SPECIES
 Si 28.085 {{UPF}}
ATOMIC_POSITIONS crystal
 Si 0.0 0.0 0.0
K_POINTS automatic
 {{K_MESH}} 0 0 0
"""


def write_exec(path: Path, body: str) -> Path:
    path.write_text(body, encoding="utf-8")
    path.chmod(path.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
    return path


def make_material_reference(folder: Path) -> Path:
    """Create a minimal three-split all-electron protocol compatible with --optimize."""
    lat = {"t1.in": 10.0, "t2.in": 9.6, "q1.in": 10.2, "q2.in": 9.8, "a1.in": 10.4, "a2.in": 9.9}
    for name, a in lat.items():
        (folder / name).write_text(SI_TEMPLATE.replace("celldm(1)=10.0", f"celldm(1)={a}"), encoding="utf-8")
    cases = [
        ("train-eq", "t1.in", "train", "g-train", "train-comp", 0.0),
        ("train-comp", "t2.in", "train", "g-train", "train-eq", 0.020),
        ("test-eq", "q1.in", "test", "g-test", "test-comp", 0.0),
        ("test-comp", "q2.in", "test", "g-test", "test-eq", 0.020),
        ("audit-eq", "a1.in", "audit", "g-audit", "audit-comp", 0.0),
        ("audit-comp", "a2.in", "audit", "g-audit", "audit-eq", 0.020),
    ]
    benchmarks = []
    for cid, fn, split, group, rel_to, e_ry in cases:
        benchmarks.append({
            "id": cid,
            "input": fn,
            "split": split,
            "group": group,
            "relative_to": rel_to,
            "tolerances": {"relative_energy_Ry_atom": 0.002},
            "reference": {
                "kind": "all-electron",
                "xc": "pbe",
                "relativity": "scalar",
                "energy_Ry": e_ry,
                "source": f"synthetic-ae:{cid}",
            },
        })
    proto = {
        "schema_version": 1,
        "element": "Si",
        "valence_electrons": 4,
        "xc": "pbe",
        "relativity": "scalar",
        "selection": "accuracy",
        "repeats": 1,
        "convergence": {
            "base_k_mesh": [2, 2, 2],
            "tolerance_fraction": 0.25,
            "levels": [{"ecutwfc": 100, "ecutrho": 400, "k_mesh": [4, 4, 4]}],
        },
        "benchmarks": benchmarks,
    }
    proto_path = folder / "material-ref.json"
    proto_path.write_text(json.dumps(proto, indent=2), encoding="utf-8")
    return proto_path


def make_sig_pw(root: Path, trigger_file: Path, *, match_substring: str) -> Path:
    """Create a mock pw.x that gives lower error for tuned rcut and optionally sends SIGTERM once."""
    return write_exec(
        root / "mock_pw.py",
        f"""#!/usr/bin/env python3
import os, re, signal, sys
from pathlib import Path

txt = sys.stdin.read()
trig = Path({str(trigger_file)!r})
if trig.exists() and {match_substring!r} in str(Path.cwd()):
    trig.unlink()
    os.kill(int(os.environ["MOCK_PARENT_PID"]), signal.SIGTERM)
    # Wait briefly for parent/handler shutdown cleanly
    import time
    time.sleep(5)
    sys.exit(143)

compressed = ("9.6" in txt) or ("9.8" in txt) or ("9.9" in txt)
upf_match = re.search(r"Si\\s+[0-9.]+\\s+(\\S+)", txt)
upf_name = upf_match.group(1) if upf_match else ""
pseudo_m = re.search(r"pseudo_dir='([^']+)'", txt)
pdir = Path(pseudo_m.group(1)) if pseudo_m else Path(".")
upf_text = (pdir / upf_name).read_text(errors="replace") if (pdir / upf_name).is_file() else ""
is_tuned = ("PROBE_TUNED" in upf_text) or ("rcut_scale" in str(pdir.parent.parent)) or ("probe-" in str(Path.cwd()))
# Wait: for stock keep slightly off reference (+0.0008), for probe match exact reference (+0.020)
etot = (-10.0 + (0.020 if is_tuned else 0.0208)) if compressed else -10.0
print("     Program PWSCF v.7.6 starts (mock)")
print(f"!    total energy              =     {{etot:.8f}} Ry")
print("     JOB DONE.")
""",
    )


def make_mock_ld1_wrapper(root: Path) -> Path:
    """Wrap tests/mock/ld1.x so tuned decks differing from stock stamp PROBE_TUNED into UPF."""
    base_ld1 = ROOT / "tests/mock/ld1.x"
    stock_sha = root / "stock_deck.sha256"
    return write_exec(
        root / "mock_ld1.sh",
        f"""#!/usr/bin/env bash
deck=$(cat)
deck_hash=$(printf '%s\\n' "$deck" | sha256sum | awk '{{print $1}}')
if [ ! -f "{stock_sha}" ]; then
    printf '%s\\n' "$deck_hash" > "{stock_sha}"
fi
rc=0
printf '%s\\n' "$deck" | "{base_ld1}" || rc=$?
want_hash=$(cat "{stock_sha}")
for f in *.UPF *.upf; do
    [ -f "$f" ] || continue
    if [ "$deck_hash" != "$want_hash" ]; then
        sed -i 's|<PP_INFO>|<PP_INFO>\\nPROBE_TUNED|' "$f" 2>/dev/null || true
    fi
done
exit $rc
""",
    )


class NativeScreenCheckpointTests(unittest.TestCase):
    def test_isolated_source_settings_cannot_change_mid_search(self):
        report = {"checkpoint": {"version": 1, "phase": "training"},
                  "requested_rebuilds": ["opium"], "source_build_settings": {"PF_OPIUM_PSEUDO_MIXING": "0.7"}}
        with self.assertRaisesRegex(ValueError, "isolated source build settings changed"):
            native_screen._verify_resume_state(design, ROOT, report, None, {"PF_OPIUM_PSEUDO_MIXING": "0.8"})
        self.assertEqual(native_screen.source_build_settings({"PF_OPIUM_PSEUDO_MIXING": "0.8"}, ["gth"]), {})

    def _isolated_env(self, root: Path, ld1_bin: Path, pw_bin: Path) -> dict[str, str]:
        rc = root / "pf.rc"
        rc.write_text(f"LD1_BIN={ld1_bin}\n", encoding="utf-8")
        return {
            **os.environ,
            "HOME": str(root / "home"),
            "PF_RC": str(rc),
            "LD1_BIN": str(ld1_bin),
            "PW_BIN": str(pw_bin),
            "ONCVPSP_BIN": "/nonexistent/oncv",
            "USPP_BIN": "/nonexistent/uspp",
            "FHI98PP_BIN": "/nonexistent/fhi",
            "OPIUM_BIN": "/nonexistent/opium",
            "GTH_BIN": "/nonexistent/gth",
            "ATOMPAW_BIN": "/nonexistent/atompaw",
            "APE_BIN": "/nonexistent/ape",
            "ADPACK_BIN": "/nonexistent/adpack",
        }

    def test_locked_controls_and_exact_manual_use_separate_stock(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "home").mkdir()
            refs = root / "refs"
            refs.mkdir()
            proto = make_material_reference(refs)
            env = self._isolated_env(root, make_mock_ld1_wrapper(root),
                                     make_sig_pw(root, root / "never.flag", match_substring="NOPE"))
            command = [str(ROOT / "pseudoforge"), "design", "--target", "Si", "--families", "nc",
                       "--engines", "ld1", "--material-reference", str(proto)]
            locked = root / "locked"
            result = subprocess.run([*command, "--fixed-native", "ld1:beta=0.25",
                                     "--max-trials", "2", "-o", str(locked)],
                                    env=env, capture_output=True, text=True)
            self.assertEqual(result.returncode, 0, result.stderr + result.stdout)
            arm = json.loads((locked / "native-screen.json").read_text())["arms"][0]
            stock, seed = arm["trials"]
            self.assertNotIn("beta", arm["search_space"])
            self.assertEqual((stock["id"], stock["baseline_only"], stock["options"]), ("stock", True, {}))
            self.assertEqual((seed["id"], seed["options"]), ("seed", {"beta": 0.25}))
            self.assertEqual(arm["material_selection"]["id"], "seed")
            ref_inputs = locked / seed["project"] / "inputs"
            exact = root / "exact"
            result = subprocess.run([*command, "--stocks-only", "--compare-native", f"ld1={ref_inputs}",
                                     "-o", str(exact)], env=env, capture_output=True, text=True)
            self.assertEqual(result.returncode, 0, result.stderr + result.stdout)
            report = json.loads((exact / "native-screen.json").read_text())
            stock, manual = report["arms"][0]["trials"]
            self.assertEqual(report["stop_reason"], "stock recipes screened")
            self.assertEqual((stock["id"], manual["id"], manual["status"]), ("stock", "manual", "generated"))
            self.assertIn("ld1", report["manual_inputs"])

    def test_budget_extension_reuses_failed_stock_and_can_find_a_verified_candidate(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "home").mkdir()
            refs = root / "refs"
            refs.mkdir()
            proto = make_material_reference(refs)
            data = json.loads(proto.read_text())
            for case in data["benchmarks"]:
                case["tolerances"]["relative_energy_Ry_atom"] = 0.0005
            proto.write_text(json.dumps(data))
            pw = write_exec(root / "portfolio-pw", r"""#!/usr/bin/env python3
import re
import sys
from pathlib import Path
inp = sys.stdin.read()
cell = float(re.search(r"celldm\(1\)=(\d+\.\d+)", inp)[1])
stock = "stock" in Path.cwd().parts
delta = (0.0208 if stock else 0.0200) if cell in (9.6, 9.8, 9.9) else 0
print(f"!    total energy = {-10 + delta:.8f} Ry")
print("JOB DONE.")
""")
            env = self._isolated_env(root, make_mock_ld1_wrapper(root), pw)
            output = root / "search"
            command = [sys.executable, str(ROOT / "tools/pf_design.py"), "-o", str(output)]
            first = subprocess.run([*command, "--target", "Si", "--families", "nc", "--engines", "ld1",
                                    "--material-reference", str(proto), "--max-trials", "1", "--no-time-limit"],
                                   env=env, capture_output=True, text=True)
            self.assertEqual(first.returncode, 2, first.stderr + first.stdout)
            path = output / "native-screen.json"
            report = json.loads(path.read_text())
            self.assertEqual(report["stop_reason"], "trial limit reached")
            stock = report["arms"][0]["trials"][0]
            result = subprocess.run([*command, "--resume", "--extend-trials", "1"],
                                    env=env, capture_output=True, text=True)
            self.assertEqual(result.returncode, 0, result.stderr + result.stdout)
            report = json.loads(path.read_text())
            self.assertEqual(report["arms"][0]["trials"][0], stock)
            self.assertEqual(report["limits"]["max_trials"], 2)
            self.assertEqual(report["verified_material_finalists"][0]["id"], "probe-01")
            denied = subprocess.run([*command, "--resume", "--extend-trials", "1"],
                                    env=env, capture_output=True, text=True)
            self.assertNotEqual(denied.returncode, 0)
            self.assertIn("fresh audit split", denied.stderr)

    def test_training_interrupt_resume_matches_uninterrupted_and_tracks_attempts(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "home").mkdir()
            ref_dir = root / "ref"
            ref_dir.mkdir()
            proto = make_material_reference(ref_dir)
            ld1_wrap = make_mock_ld1_wrapper(root)
            trig_none = root / "never.flag"
            pw_clean = make_sig_pw(root, trig_none, match_substring="NOPE")
            env_clean = self._isolated_env(root, ld1_wrap, pw_clean)

            uninterrupted = root / "uninterrupted"
            r_ref = subprocess.run(
                [sys.executable, str(ROOT / "tools/pf_design.py"), "--target", "Si", "--families", "nc",
                 "--engines", "ld1", "--optimize", "--material-reference", str(proto),
                 "--max-trials", "3", "--no-time-limit", "-o", str(uninterrupted)],
                env=env_clean, capture_output=True, text=True, check=False,
            )
            self.assertEqual(r_ref.returncode, 0, msg=r_ref.stderr + r_ref.stdout)
            ref_report = json.loads((uninterrupted / "native-screen.json").read_text())

            # Now interrupt during probe-01 training via SIGTERM triggered by mock_pw
            trig_train = root / "interrupt_train.flag"
            trig_train.write_text("1", encoding="utf-8")
            pw_int = write_exec(
                root / "pw_int.sh",
                f"""#!/usr/bin/env python3
import os, signal, subprocess, sys, time
from pathlib import Path
txt = sys.stdin.read()
trig = Path({str(trig_train)!r})
if trig.exists() and "probe-01" in str(Path.cwd()):
    trig.unlink()
    ppid = os.getppid()
    # Walk process tree or signal pf_design process recorded in MOCK_DESIGN_PID_FILE?
    # pf_design runs in its own process; pgid or read PID from output/design.pid isn't needed if we signal our PGID?
    #Wait: execute/run_cases runs pw in same process group as pf_design unless setsid! Let's kill process matching pf_design or parent!
    for line in subprocess.check_output(["ps", "-eo", "pid,args"], text=True).splitlines():
        if "tools/pf_design.py" in line and {str(root / "resumable")!r} in line:
            os.kill(int(line.strip().split()[0]), signal.SIGTERM)
            time.sleep(5)
            sys.exit(143)
proc = subprocess.run([{str(pw_clean)!r}], input=txt, text=True)
sys.exit(proc.returncode)
""",
            )
            res_dir = root / "resumable"
            env_int = self._isolated_env(root, ld1_wrap, pw_int)
            r_pause = subprocess.run(
                [sys.executable, str(ROOT / "tools/pf_design.py"), "--target", "Si", "--families", "nc",
                 "--engines", "ld1", "--optimize", "--material-reference", str(proto),
                 "--max-trials", "3", "--no-time-limit", "-o", str(res_dir)],
                env=env_int, capture_output=True, text=True, check=False,
            )
            self.assertEqual(r_pause.returncode, 143, msg=r_pause.stderr + r_pause.stdout)

            st = subprocess.run(
                [sys.executable, str(ROOT / "tools/pf_design.py"), "--status", "-o", str(res_dir)],
                env=env_int, capture_output=True, text=True, check=True,
            )
            status_json = json.loads(st.stdout)
            self.assertEqual(status_json["mode"], "native-screen")
            self.assertEqual(status_json["outcome"], "paused")
            self.assertEqual(status_json["phase"], "training")
            self.assertTrue(status_json["paused"])
            self.assertEqual(status_json["completed_trials"], 1)  # only stock completed

            r_res = subprocess.run(
                [sys.executable, str(ROOT / "tools/pf_design.py"), "--resume", "-o", str(res_dir)],
                env=env_int, capture_output=True, text=True, check=False,
            )
            self.assertEqual(r_res.returncode, 0, msg=r_res.stderr + r_res.stdout)
            res_report = json.loads((res_dir / "native-screen.json").read_text())
            self.assertEqual(res_report["outcome"], "selected_qualified")
            self.assertEqual(res_report["checkpoint"]["phase"], "complete")
            self.assertEqual(res_report["checkpoint"]["resume_count"], 1)
            self.assertEqual(len(res_report["checkpoint"]["interruptions"]), 1)
            self.assertEqual(res_report["arms"][0]["trials"][1]["project"], ".attempts/ld1-nc/probe-01/2")
            self.assertIn("prior_interrupted_cpu_seconds", res_report["arms"][0]["trials"][1])
            self.assertEqual(
                [t["id"] for t in res_report["arms"][0]["trials"]],
                [t["id"] for t in ref_report["arms"][0]["trials"]],
            )
            self.assertEqual(
                res_report["material_recommendations"][0]["id"],
                ref_report["material_recommendations"][0]["id"],
            )

    def test_qualifying_interrupt_tamper_checks_and_verified_reboot_recovery(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "home").mkdir()
            ref_dir = root / "ref"
            ref_dir.mkdir()
            proto = make_material_reference(ref_dir)
            ld1_wrap = make_mock_ld1_wrapper(root)
            pw_clean = make_sig_pw(root, root / "no.flag", match_substring="NONE")

            trig_qual = root / "interrupt_qual.flag"
            trig_qual.write_text("1", encoding="utf-8")
            run_dir = root / "qual_pause"
            pw_qual = write_exec(
                root / "pw_qual.sh",
                f"""#!/usr/bin/env python3
import os, signal, subprocess, sys, time
from pathlib import Path
txt = sys.stdin.read()
trig = Path({str(trig_qual)!r})
if trig.exists() and "material-audit" in str(Path.cwd()):
    trig.unlink()
    for line in subprocess.check_output(["ps", "-eo", "pid,args"], text=True).splitlines():
        if "tools/pf_design.py" in line and {str(run_dir)!r} in line:
            os.kill(int(line.strip().split()[0]), signal.SIGTERM)
            time.sleep(5)
            sys.exit(143)
proc = subprocess.run([{str(pw_clean)!r}], input=txt, text=True)
sys.exit(proc.returncode)
""",
            )
            env = self._isolated_env(root, ld1_wrap, pw_qual)
            p1 = subprocess.run(
                [sys.executable, str(ROOT / "tools/pf_design.py"), "--target", "Si", "--families", "nc",
                 "--engines", "ld1", "--optimize", "--material-reference", str(proto),
                 "--max-trials", "2", "--no-time-limit", "-o", str(run_dir)],
                env=env, capture_output=True, text=True, check=False,
            )
            self.assertEqual(p1.returncode, 143, msg=p1.stderr + p1.stdout)
            paused = json.loads((run_dir / "native-screen.json").read_text())
            self.assertEqual(paused["checkpoint"]["phase"], "qualifying")
            self.assertTrue(paused["checkpoint"]["paused"])
            self.assertTrue(paused["arms"][0].get("material_selection", {}).get("id"))

            # Tamper detection: alter a saved trial UPF and verify --resume refuses
            pot = run_dir / paused["arms"][0]["trials"][0]["output"]
            orig_bytes = pot.read_bytes()
            pot.write_bytes(orig_bytes + b"\n<!-- tampered -->\n")
            bad_tamper = subprocess.run(
                [sys.executable, str(ROOT / "tools/pf_design.py"), "--resume", "-o", str(run_dir)],
                env=env, capture_output=True, text=True, check=False,
            )
            self.assertNotEqual(bad_tamper.returncode, 0)
            self.assertIn("checksum mismatch", bad_tamper.stderr)
            pot.write_bytes(orig_bytes)

            # Same-boot dirty active attempt MUST be refused; verified different boot_id recovers cleanly
            dirty = json.loads(json.dumps(paused))
            dirty["checkpoint"]["paused"] = False
            dirty["checkpoint"]["active"] = {
                "id": "probe-01", "engine": "ld1", "family": "nc", "phase": "qualifying", "split": "audit",
                "path": str(run_dir / "ld1-nc/probe-01/material-audit"),
                "boot_id": design.boot_id(), "machine_id": design.machine_id(), "started_unix": 1000.0,
            }
            (run_dir / "native-screen.json").write_text(json.dumps(dirty, indent=2), encoding="utf-8")
            same_boot = subprocess.run(
                [sys.executable, str(ROOT / "tools/pf_design.py"), "--resume", "-o", str(run_dir)],
                env=env, capture_output=True, text=True, check=False,
            )
            self.assertNotEqual(same_boot.returncode, 0)
            self.assertIn("verified system reboot", same_boot.stderr)

            dirty["checkpoint"]["active"]["boot_id"] = "00000000-0000-0000-0000-000000000000"
            (run_dir / "native-screen.json").write_text(json.dumps(dirty, indent=2), encoding="utf-8")
            resumed = subprocess.run(
                [sys.executable, str(ROOT / "tools/pf_design.py"), "--resume", "-o", str(run_dir)],
                env=env, capture_output=True, text=True, check=False,
            )
            self.assertEqual(resumed.returncode, 0, msg=resumed.stderr + resumed.stdout)
            final = json.loads((run_dir / "native-screen.json").read_text())
            self.assertEqual(final["outcome"], "selected_qualified")
            self.assertTrue(any(e.get("reason") == "verified_reboot" for e in final["checkpoint"]["interruptions"]))

    def test_valence_mismatch_triggers_pseudoforge_auto(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            sg15_ex = root / "home" / ".pseudoforge" / "params" / "sg15" / "extracted"
            sg15_ex.mkdir(parents=True)
            (sg15_ex / "Si.dat").write_text(
                "# ATOM AND REFERENCE CONFIGURATION\n"
                "  Si 14.00 1 3 4 upf\n"
                "    1 0 2.00\n    2 0 2.00\n    2 1 6.00\n    3 0 2.00\n    3 1 2.00\n"
                "# PSEUDOPOTENTIAL AND OPTIMIZATION\n    1\n"
                "    0 2.40 -0.40 5 8 5.10\n    1 3.56 -0.15 5 8 3.50\n"
                "# LOCAL POTENTIAL\n    4 5 1.28 0.0\n"
                "# VANDERBILT-KLEINMAN-BYLANDER PROJECTORs\n    0 2 1.0\n    1 2 1.0\n",
                encoding="utf-8",
            )
            refs = root / "refs"
            refs.mkdir()
            proto = make_material_reference(refs)
            data = json.loads(proto.read_text())
            for case in data["benchmarks"]:
                case["tolerances"]["relative_energy_Ry_atom"] = 0.0005
            proto.write_text(json.dumps(data))

            mock_oncv = write_exec(
                root / "mock_oncvpsp.sh",
                r"""#!/usr/bin/env bash
deck=$(cat)
zval=4.0
printf '%s\n' "$deck" | grep -qE 'Si[[:space:]]+14(\.0+)?[[:space:]]+1[[:space:]]+3([[:space:]]|$)' && zval=12.0
cat <<EOF
PSP_UPF
<UPF version="2.0.1">
  <PP_INFO>mock oncvpsp</PP_INFO>
  <PP_HEADER generated="mock oncvpsp" element="Si" pseudo_type="NC" relativistic="scalar"
     is_ultrasoft="F" is_paw="F" core_correction="F" functional="PBE"
     z_valence="$zval" ecutwfc="45.000" ecutrho="360.000" l_max="1" number_of_wfc="2" number_of_proj="2"/>
  <PP_MESH><PP_R>0.1 0.2</PP_R></PP_MESH>
  <PP_LOCAL>0.0 0.0</PP_LOCAL>
  <PP_NONLOCAL></PP_NONLOCAL>
  <PP_RHOATOM>0.1 0.1</PP_RHOATOM>
</UPF>
END_PSP
EOF
""",
            )
            mock_pw = make_sig_pw(root, root / "never.flag", match_substring="NOPE")
            env = {**self._isolated_env(root, ROOT / "tests/mock/ld1.x", mock_pw),
                   "LD1_BIN": "/nonexistent/ld1", "ONCVPSP_BIN": str(mock_oncv), "ONCVPSPR_BIN": str(mock_oncv)}
            env["PF_RC"] = str(root / "empty.rc")
            Path(env["PF_RC"]).write_text("# isolated\n", encoding="utf-8")

            run_dir = root / "search"
            res = subprocess.run(
                [sys.executable, str(ROOT / "tools/pf_design.py"),
                 "--target", "Si", "--families", "nc", "--engines", "oncvpsp",
                 "--material-reference", str(proto), "--max-trials", "3", "--no-time-limit",
                 "-o", str(run_dir)],
                env=env, capture_output=True, text=True, check=False,
            )
            self.assertEqual(res.returncode, 0, msg=res.stderr + res.stdout)
            report = json.loads((run_dir / "native-screen.json").read_text())
            arm = report["arms"][0]
            trials = {t["id"]: t for t in arm["trials"]}
            self.assertEqual(trials["stock"]["material_training"]["failure_stage"], "valence_mismatch")
            self.assertIn("auto-start", trials)
            self.assertEqual(trials["auto-start"]["profile"], "pseudoforge-auto")
            self.assertEqual(arm.get("active_profile"), "pseudoforge-auto")


if __name__ == "__main__":
    unittest.main(verbosity=2)
