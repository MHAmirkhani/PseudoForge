#!/usr/bin/env python3
"""Phase 5.5 Step 2g: Verify 9-engine configurability checklist including Step 2b matrix & Step 2c controls."""
from __future__ import annotations

import concurrent.futures
import csv
import json
import os
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools"))
sys.path.insert(0, str(ROOT / "experiments" / "phase4-pilots"))

import pf_consumer as consumer  # noqa: E402
import pf_cutoff_reference as cutref  # noqa: E402
import pf_design as design  # noqa: E402
import pf_joint_search as js  # noqa: E402
import pf_native_screen as ns  # noqa: E402
import verify_configurability_checklist as p4_chk  # noqa: E402

MATRIX_TSV = ROOT / "experiments" / "phase5.5" / "parameter_matrix.tsv"
MATRIX_SUM = ROOT / "experiments" / "phase5.5" / "parameter_matrix_summary.json"
OUT_JSON = ROOT / "experiments" / "phase5.5" / "configurability_checklist.json"
OUT_MD = ROOT / "experiments" / "phase5.5" / "configurability_checklist.md"

STEP2C_EXTRA_GUARDS = {
    "oncvpsp": {
        "valid_args": ["-e", "B", "-t", "nc", "-p", "sg15", "--engine", "oncvpsp", "-x", "pbe", "-r", "scalar",
                       "--engine-option", "icmod=3", "--engine-option", "fcfact=2.9", "--engine-option", "rcfact=1.45", "--engine-option", "lpopt=4"],
        "invalid_args": ["-e", "B", "-t", "nc", "-p", "sg15", "--engine", "oncvpsp", "-x", "pbe", "-r", "scalar",
                         "--nlcc", "on", "--engine-option", "icmod=0"],
        "expect_tokens": ["4 4 ", "3 2.9 1.45"],
        "input_glob": "B.dat",
    },
    "opium": {
        "valid_args": ["-e", "Si", "-t", "nc", "-p", "opium", "--engine", "opium", "-x", "pbe", "-r", "scalar",
                       "--nlcc", "on", "--rcore", "1.5", "--engine-option", "pcc.method=lfc", "--engine-option", "grid.ngrid=1200"],
        "invalid_args": ["-e", "Si", "-t", "nc", "-p", "opium", "--engine", "opium", "-x", "pbe", "-r", "scalar",
                         "--engine-option", "grid.ngrid=200"],
        "expect_tokens": ["1200 0.0001 0.013", "lfc"],
        "input_glob": "*.param",
    },
    "uspp": {
        "valid_args": ["-e", "Ba", "-t", "us", "-p", "gbrv", "--engine", "uspp", "-x", "pbe", "-r", "scalar",
                       "--engine-option", "qtryc=12.5", "--engine-option", "damp=0.25"],
        "invalid_args": ["-e", "Ba", "-t", "us", "-p", "gbrv", "--engine", "uspp", "-x", "pbe", "-r", "scalar",
                         "--engine-option", "qtryc=0"],
        "expect_tokens": ["12.50000"],
        "input_glob": "Ba.ps.adat",
    },
    "ape": {
        "valid_args": ["-e", "Si", "-t", "nc", "-p", "sg15", "--engine", "ape", "-x", "pbe", "-r", "scalar",
                       "--engine-option", "MixingScheme=broyden", "--engine-option", "MixingSteps=5",
                       "--engine-option", "MeshDerivMethod=finite_diff", "--engine-option", "MeshFiniteDiffOrder=3"],
        "invalid_args": ["-e", "Si", "-t", "nc", "-p", "sg15", "--engine", "ape", "-x", "pbe", "-r", "scalar",
                         "--engine-option", "MixingScheme=linear", "--engine-option", "MixingSteps=4"],
        "expect_tokens": ["MixingScheme = broyden", "MixingSteps = 5", "MeshDerivMethod = finite_diff", "MeshFiniteDiffOrder = 3"],
        "input_glob": "Si.inp.ape",
    },
    "adpack": {
        "valid_args": ["-e", "Se", "-t", "nc", "-p", "adpack", "--engine", "adpack", "-x", "pbe", "-r", "full",
                       "--engine-option", "scf.Min.Mixing.Weight=0.02", "--engine-option", "scf.Max.Mixing.Weight=0.2"],
        "invalid_args": ["-e", "Se", "-t", "nc", "-p", "adpack", "--engine", "adpack", "-x", "pbe", "-r", "full",
                         "--engine-option", "scf.Min.Mixing.Weight=0.8", "--engine-option", "scf.Max.Mixing.Weight=0.2"],
        "expect_tokens": ["scf.Min.Mixing.Weight 0.02", "scf.Max.Mixing.Weight 0.2"],
        "input_glob": "*.adpack*",
    },
}


def _verify_engine_p55(item: tuple[str, dict]) -> tuple[str, dict]:
    eng, cfg = item
    matrix_rows = [r for r in csv.DictReader(MATRIX_TSV.open(encoding="utf-8"), delimiter="\t") if r["engine"] == eng]
    matrix_sum = json.loads(MATRIX_SUM.read_text(encoding="utf-8"))["counts_by_engine"][eng]
    expected_statuses = {"searchable", "lockable", "invariant", "unsupported", "hardcoded"}
    all_classified = bool(matrix_rows) and all(
        r["status"] in expected_statuses
        and (r["status"] == "searchable" or r["non_searchable_reason"] not in ("", "-"))
        and "candidate_phase5.5_2c" not in r["phase3_patch_or_phase6_target"]
        for r in matrix_rows
    )

    # Run core Phase 4 5-pillar configurability check using live tools.
    reg_map = {e["id"]: e for e in design.local_catalog("/api/engines")}
    env = dict(os.environ, RUN_LD1_TESTS="0", OMP_NUM_THREADS="1", OPENBLAS_NUM_THREADS="1", MKL_NUM_THREADS="1")

    with tempfile.TemporaryDirectory(prefix=f"chk55-{eng}-") as td:
        root = Path(td)
        prep_dir = root / "prep"
        r_prep = p4_chk._run_pf([
            "prepare", "-e", cfg["el"], "-t", cfg["fam"], "-p", cfg["prof"],
            "--engine", eng, "-x", cfg["xc"], "-r", cfg["rel"], *cfg["extra_args"], "-o", str(prep_dir),
        ], env=env)
        if r_prep.returncode != 0:
            raise RuntimeError(f"prepare failed for {eng}: {r_prep.stderr}")
        orig_hashes = p4_chk._tree_sha(prep_dir / "inputs")

        bad_opt = p4_chk._run_pf([
            "prepare", "-e", cfg["el"], "-t", cfg["fam"], "-p", cfg["prof"],
            "--engine", eng, "-x", cfg["xc"], "-r", cfg["rel"], *cfg["extra_args"],
            "--engine-option", cfg["bad_opt"], "-o", str(root / "bad-opt"),
        ], env=env)
        bad_scale = p4_chk._run_pf([
            "prepare", "-e", cfg["el"], "-t", cfg["fam"], "-p", cfg["prof"],
            "--engine", eng, "-x", cfg["xc"], "-r", cfg["rel"], *cfg["extra_args"],
            "--rcut-scale", "-0.5", "-o", str(root / "bad-scale"),
        ], env=env)
        bad_in_place = p4_chk._run_pf([
            "prepare", "-e", cfg["el"], "-t", cfg["fam"], "-p", cfg["prof"],
            "--engine", eng, "-x", cfg["xc"], "-r", cfg["rel"], *cfg["extra_args"],
            "--params", str(prep_dir / "inputs"), "--engine-option", cfg["bad_opt"], "-o", str(root / "bad-in-place"),
        ], env=env)

        # Extra Step 2c safe-wiring + conflict check when applicable.
        extra_ok = True
        extra_detail = {"checked": False}
        if eng in STEP2C_EXTRA_GUARDS:
            eg = STEP2C_EXTRA_GUARDS[eng]
            r_v1 = p4_chk._run_pf(["prepare", *eg["valid_args"], "-o", str(root / "e2c_v1")], env=env)
            r_v2 = p4_chk._run_pf(["prepare", *eg["valid_args"], "-o", str(root / "e2c_v2")], env=env)
            r_inv = p4_chk._run_pf(["prepare", *eg["invalid_args"], "-o", str(root / "e2c_inv")], env=env)
            inps1 = sorted((root / "e2c_v1" / "inputs").glob(eg["input_glob"]))
            inps2 = sorted((root / "e2c_v2" / "inputs").glob(eg["input_glob"]))
            txt1 = inps1[0].read_text(errors="replace") if inps1 else ""
            txt2 = inps2[0].read_text(errors="replace") if inps2 else ""
            toks_ok = all(t in txt1 for t in eg["expect_tokens"]) and txt1 == txt2
            extra_ok = (r_v1.returncode == 0 and r_v2.returncode == 0 and r_inv.returncode != 0 and toks_ok)
            extra_detail = {
                "checked": True,
                "valid_rc": r_v1.returncode,
                "invalid_conflict_rc": r_inv.returncode,
                "tokens_and_deterministic_replay": toks_ok,
            }

        c2 = {
            "pass": (bad_opt.returncode != 0 and bad_scale.returncode != 0 and bad_in_place.returncode != 0
                     and p4_chk._tree_sha(prep_dir / "inputs") == orig_hashes and extra_ok),
            "bad_option_rc": bad_opt.returncode,
            "bad_scale_rc": bad_scale.returncode,
            "bad_params_rc": bad_in_place.returncode,
            "step2c_new_controls_guard": extra_detail,
        }

        lock_k, lock_v = cfg["lock_opt"]
        axes_locked, held_locked = js.catalogue(reg_map[eng], cfg["fam"], cfg["el"], prep_dir, fixed={lock_k: lock_v})
        arm_stub = {"engine": eng, "family": cfg["fam"], "profile": cfg["prof"], "fixed_options": {}, "trials": [{"id": "stock", "status": "generated", "binary_variant": None, "options": {}, "search_values": {}, "material_training": {"resolved": True, "passes": False, "error": 1.5, "drift": 0.01}}]}
        prop = js.next_trial(arm_stub, [arm_stub], {(eng, cfg["fam"]): axes_locked}, transfer=False)
        prop_opts = prop[0] if prop else {}
        lock_short = lock_k.split(":", 1)[1] if lock_k.startswith("native:") else lock_k
        never_mutated = (
            lock_k not in axes_locked and lock_k in held_locked and lock_k not in prop_opts
            and not any(str(eo).startswith(f"{lock_short}=") for eo in prop_opts.get("engine_options", []))
        )
        c3 = {"pass": never_mutated, "locked_key": lock_k, "in_held_controls": lock_k in held_locked}

        gen_args = [
            "generate", "-e", cfg["el"], "-t", cfg["fam"], "-p", cfg["prof"],
            "--engine", eng, "-x", cfg["xc"], "-r", cfg["rel"], *cfg["extra_args"], "-o", str(root / "gen"),
        ]
        if eng == "ape" and cfg["el"] == "Si":
            gen_args.extend(["--lloc", "0"])
        r_gen = p4_chk._run_pf(gen_args, env=env)
        bad_xc = p4_chk._run_pf(["prepare", "-e", cfg["el"], "-t", cfg["fam"], "-p", cfg["prof"], "--engine", eng, "-x", cfg["bad_xc"], "-r", cfg["rel"], "-o", str(root / "bxc")], env=env)
        bad_rel = p4_chk._run_pf(["prepare", "-e", cfg["el"], "-t", cfg["fam"], "-p", cfg["prof"], "--engine", eng, "-x", cfg["xc"], "-r", cfg["bad_rel"], "-o", str(root / "brel")], env=env)
        out_files = sorted(p for p in ((root / "gen" / "pseudos").glob("*")) if p.is_file() and p.name != "CITATION.txt")
        parsed_val = None
        upf_files = [f for f in out_files if f.suffix.lower() == ".upf"]
        vps_files = [f for f in out_files if f.suffix.lower() == ".vps"]
        cpi_files = [f for f in out_files if f.suffix.lower() in (".cpi", ".fhi")]
        gth_files = [f for f in out_files if f.suffix.lower() == ".gth" or (eng == "gth" and "." not in f.name)]
        if upf_files:
            parsed_val = cutref.upf_identity(upf_files[0], {"element": cfg["el"], "relativity": cfg["rel"]}, cfg["fam"])
        elif vps_files:
            parsed_val = consumer.inspect_vps(vps_files[0], expected_symbol=cfg["el"])["valence"]
        elif eng == "fhi98pp" and cpi_files:
            parsed_val = consumer.inspect_cpi(cpi_files[0], symbol=cfg["el"], xc=cfg["xc"], project_dir=root / "gen")["zion"]
        elif eng == "gth" and gth_files:
            parsed_val = consumer.parse_gth_block(gth_files[0], expected_symbol=cfg["el"])["zion"]
        want_val = 2.0 if cfg["el"] == "Be" else 4.0
        val_ok = parsed_val is not None and abs(float(parsed_val) - want_val) < 1e-6
        c4 = {
            "pass": r_gen.returncode == 0 and bad_xc.returncode != 0 and bad_rel.returncode != 0 and val_ok,
            "generated_rc": r_gen.returncode, "parsed_valence": parsed_val,
            "bad_xc_refused_rc": bad_xc.returncode, "bad_rel_refused_rc": bad_rel.returncode,
        }

        rep_params = str(prep_dir / "inputs" / f"{cfg['el']}.gth-inputs") if eng == "gth" else str(prep_dir / "inputs")
        r_rep = p4_chk._run_pf([
            "prepare", "-e", cfg["el"], "-t", cfg["fam"], "-p", cfg["prof"],
            "--engine", eng, "-x", cfg["xc"], "-r", cfg["rel"], *cfg["extra_args"],
            "--params", rep_params, "--no-autofix", "-o", str(root / "replay"),
        ], env=env)
        rep_hashes = p4_chk._tree_sha(root / "replay" / "inputs") if r_rep.returncode == 0 else {}
        exact = r_rep.returncode == 0 and set(orig_hashes).issubset(set(rep_hashes)) and all(rep_hashes[k] == v for k, v in orig_hashes.items())
        c5 = {"pass": exact, "replay_rc": r_rep.returncode, "input_files_checked": sorted(orig_hashes)}

    c1 = {"pass": all_classified and matrix_sum.get("searchable", 0) > 0, "counts": matrix_sum}
    overall = all(b["pass"] for b in (c1, c2, c3, c4, c5))
    return eng, {
        "overall_pass": overall,
        "completeness_coverage": c1,
        "bounds_enforced": c2,
        "lock_semantics": c3,
        "identity_preserved": c4,
        "locked_replay_byte_exact": c5,
    }


def main() -> int:
    results = {}
    with concurrent.futures.ThreadPoolExecutor(max_workers=2) as ex:
        for eng, res in ex.map(_verify_engine_p55, p4_chk.ENGINE_FIXTURES.items()):
            results[eng] = res
            print(f"[2g:{eng:8s}] overall={'PASS' if res['overall_pass'] else 'FAIL'} (cov={res['completeness_coverage']['pass']}, bounds={res['bounds_enforced']['pass']}, lock={res['lock_semantics']['pass']}, id={res['identity_preserved']['pass']}, replay={res['locked_replay_byte_exact']['pass']})", flush=True)

    payload = {"schema_version": 2, "engines": results, "all_passed": all(r["overall_pass"] for r in results.values())}
    OUT_JSON.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
    md = [
        "# Nine-Engine Configurability Checklist (Phase 5.5 Step 2g)",
        "",
        f"Overall verified across all 9 engines (after Step 2b matrix & Step 2c safe-wiring): **`{payload['all_passed']}`**",
        "",
        "| Engine | Step 2b counts (searchable/lockable/inv/unsup/hard) | Bounds + 2c guards | Lock semantics | Identity | Locked replay | Status |",
        "| --- | :---: | :---: | :---: | :---: | :---: | :---: |",
    ]
    for eng in p4_chk.ENGINE_FIXTURES:
        r = results[eng]
        cnt = r["completeness_coverage"]["counts"]
        c_str = f"{cnt.get('searchable',0)}/{cnt.get('lockable',0)}/{cnt.get('invariant',0)}/{cnt.get('unsupported',0)}/{cnt.get('hardcoded',0)}"
        f = lambda ok: "PASS" if ok else "FAIL"
        md.append(
            f"| `{eng}` | `{c_str}` | {f(r['bounds_enforced']['pass'])} | "
            f"{f(r['lock_semantics']['pass'])} | {f(r['identity_preserved']['pass'])} | "
            f"{f(r['locked_replay_byte_exact']['pass'])} | **{f(r['overall_pass'])}** |"
        )
    OUT_MD.write_text("\n".join(md) + "\n", encoding="utf-8")
    print(f"Wrote {OUT_JSON} and {OUT_MD}", flush=True)
    return 0 if payload["all_passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
