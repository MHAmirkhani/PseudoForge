#!/usr/bin/env python3
"""Verify Step 2e per-engine configurability checklist across all 9 engines."""
from __future__ import annotations

import concurrent.futures
import hashlib
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools"))

import pf_consumer as consumer  # noqa: E402
import pf_cutoff_reference as cutref  # noqa: E402
import pf_design as design  # noqa: E402
import pf_joint_search as js  # noqa: E402
import pf_native_screen as ns  # noqa: E402

COMPLETENESS_JSON = ROOT / "experiments" / "phase4-pilots" / "parameter_completeness.json"
OUT_JSON = ROOT / "experiments" / "phase4-pilots" / "configurability_checklist.json"
OUT_MD = ROOT / "experiments" / "phase4-pilots" / "configurability_checklist.md"

ENGINE_FIXTURES = {
    "ld1": {"el": "Si", "fam": "nc", "prof": "psl-high", "xc": "pbe", "rel": "scalar", "bad_opt": "projector.shift.p=999", "lock_opt": ("nlcc", "on"), "extra_args": [], "bad_xc": "invalidxc", "bad_rel": "invalid"},
    "oncvpsp": {"el": "Si", "fam": "nc", "prof": "sg15", "xc": "pbe", "rel": "scalar", "bad_opt": "ncon.s=99", "lock_opt": ("native:qcut.s", 6.5), "extra_args": [], "bad_xc": "pz", "bad_rel": "invalid"},
    "uspp": {"el": "Si", "fam": "us", "prof": "gbrv", "xc": "pbe", "rel": "scalar", "bad_opt": "damp=0.000001", "lock_opt": ("native:maxit", 300), "extra_args": [], "bad_xc": "pz", "bad_rel": "full"},
    "fhi98pp": {"el": "Si", "fam": "nc", "prof": "pseudoforge-auto", "xc": "pw", "rel": "scalar", "bad_opt": "ref.energy.d=-5", "lock_opt": ("native:scheme", "ham"), "extra_args": [], "bad_xc": "blyp", "bad_rel": "full"},
    "opium": {"el": "Si", "fam": "nc", "prof": "opium", "xc": "pbe", "rel": "scalar", "bad_opt": "opt.nbasis.s=2", "lock_opt": ("native:method", "tm"), "extra_args": [], "bad_xc": "blyp", "bad_rel": "invalid"},
    "gth": {"el": "Si", "fam": "nc", "prof": "cp2k-gth", "xc": "pbe", "rel": "scalar", "bad_opt": "atom.rcov=-1", "lock_opt": ("native:fit.radius_free", "0"), "extra_args": ["--refit", "--refit-cycles", "5", "--refit-seed", "37"], "bad_xc": "scan", "bad_rel": "full"},
    "atompaw": {"el": "Si", "fam": "paw", "prof": "atompaw", "xc": "pbe", "rel": "scalar", "bad_opt": "paw.rc=99", "lock_opt": ("native:paw.shape", "SINC2"), "extra_args": [], "bad_xc": "pz", "bad_rel": "full"},
    "ape": {"el": "Si", "fam": "nc", "prof": "pseudoforge-auto", "xc": "pbe", "rel": "scalar", "bad_opt": "Mixing=2.5", "lock_opt": ("lloc", 0), "extra_args": [], "bad_xc": "invalidxc", "bad_rel": "invalid"},
    "adpack": {"el": "Be", "fam": "nc", "prof": "adpack", "xc": "pbe", "rel": "full", "bad_opt": "grid.num=25000", "lock_opt": ("native:Blochl.projector.num", 1), "extra_args": ["--format", "openmx"], "bad_xc": "pbesol", "bad_rel": "nonrel"},
}


def _run_pf(args: list[str], env: dict[str, str] | None = None) -> subprocess.CompletedProcess:
    return subprocess.run(
        [str(ROOT / "pseudoforge"), *args],
        cwd=ROOT, env=env, text=True, capture_output=True, check=False,
    )


def _tree_sha(directory: Path) -> dict[str, str]:
    return {
        str(p.relative_to(directory)): hashlib.sha256(p.read_bytes()).hexdigest()
        for p in sorted(directory.rglob("*")) if p.is_file()
    }


def _verify_engine(item: tuple[str, dict]) -> tuple[str, dict]:
    eng, cfg = item
    comp_data = json.loads(COMPLETENESS_JSON.read_text(encoding="utf-8"))
    reg_map = {e["id"]: e for e in design.local_catalog("/api/engines")}
    env = dict(os.environ, RUN_LD1_TESTS="0", OMP_NUM_THREADS="1", OPENBLAS_NUM_THREADS="1", MKL_NUM_THREADS="1")

    # 1. Cross-reference 2c parameter completeness classification.
    eng_comp = comp_data["engines"][eng]
    expected_statuses = {"searchable", "lockable", "invariant", "unsupported", "hardcoded"}
    all_classified = all(
        r["status"] in expected_statuses and (r["status"] == "searchable" or bool(r["non_searchable_reason"]))
        for r in eng_comp["parameters"]
    )
    c1 = {
        "pass": all_classified and eng_comp["counts"]["searchable"] > 0,
        "counts": eng_comp["counts"],
    }

    with tempfile.TemporaryDirectory(prefix=f"chk-{eng}-") as td:
        root = Path(td)
        prep_dir = root / "prep"
        # Prepare baseline editable deck without touching stock caches.
        r_prep = _run_pf([
            "prepare", "-e", cfg["el"], "-t", cfg["fam"], "-p", cfg["prof"],
            "--engine", eng, "-x", cfg["xc"], "-r", cfg["rel"], *cfg["extra_args"], "-o", str(prep_dir),
        ], env=env)
        if r_prep.returncode != 0:
            raise RuntimeError(f"prepare failed for {eng}: {r_prep.stderr}")
        orig_hashes = _tree_sha(prep_dir / "inputs")

        # 2. Safe bounds enforced cleanly on out-of-range --engine-option & --rcut-scale.
        bad_opt_run = _run_pf([
            "prepare", "-e", cfg["el"], "-t", cfg["fam"], "-p", cfg["prof"],
            "--engine", eng, "-x", cfg["xc"], "-r", cfg["rel"], *cfg["extra_args"],
            "--engine-option", cfg["bad_opt"], "-o", str(root / "bad-opt"),
        ], env=env)
        bad_scale_run = _run_pf([
            "prepare", "-e", cfg["el"], "-t", cfg["fam"], "-p", cfg["prof"],
            "--engine", eng, "-x", cfg["xc"], "-r", cfg["rel"], *cfg["extra_args"],
            "--rcut-scale", "-0.5", "-o", str(root / "bad-scale"),
        ], env=env)
        # Also verify non-mutation of prepared inputs on invalid --engine-option with --params.
        inp_target = root / "bad-in-place"
        bad_in_place = _run_pf([
            "prepare", "-e", cfg["el"], "-t", cfg["fam"], "-p", cfg["prof"],
            "--engine", eng, "-x", cfg["xc"], "-r", cfg["rel"], *cfg["extra_args"],
            "--params", str(prep_dir / "inputs"), "--engine-option", cfg["bad_opt"], "-o", str(inp_target),
        ], env=env)
        c2 = {
            "pass": (bad_opt_run.returncode != 0 and bad_scale_run.returncode != 0 and bad_in_place.returncode != 0
                     and _tree_sha(prep_dir / "inputs") == orig_hashes),
            "bad_option_rc": bad_opt_run.returncode,
            "bad_scale_rc": bad_scale_run.returncode,
            "bad_params_rc": bad_in_place.returncode,
            "source_inputs_preserved": _tree_sha(prep_dir / "inputs") == orig_hashes,
        }

        # 3. Lock semantics in catalogue() + next_trial().
        lock_k, lock_v = cfg["lock_opt"]
        fixed_map = {lock_k: lock_v}
        axes, held = ns.arm_catalogue(
            {"engine": eng, "family": cfg["fam"], "profile": cfg["prof"], "fixed_options": {}},
            reg_map[eng], {"element": cfg["el"], "xc": cfg["xc"], "relativity": cfg["rel"]}, prep_dir,
        )
        # Build catalogue again with fixed lock key via pf_joint_search.catalogue directly.
        axes_locked, held_locked = js.catalogue(reg_map[eng], cfg["fam"], cfg["el"], prep_dir, fixed=fixed_map)
        arm_stub = {"engine": eng, "family": cfg["fam"], "profile": cfg["prof"], "fixed_options": {}, "trials": [{"id": "stock", "status": "generated", "binary_variant": None, "options": {}, "search_values": {}, "material_training": {"resolved": True, "passes": False, "error": 1.5, "drift": 0.01}}]}
        prop = js.next_trial(arm_stub, [arm_stub], {(eng, cfg["fam"]): axes_locked}, transfer=False)
        prop_opts = prop[0] if prop else {}
        lock_short = lock_k.split(":", 1)[1] if lock_k.startswith("native:") else lock_k
        never_mutated = (
            lock_k not in axes_locked
            and lock_k in held_locked
            and lock_k not in prop_opts
            and not any(str(eo).startswith(f"{lock_short}=") for eo in prop_opts.get("engine_options", []))
        )
        c3 = {
            "pass": never_mutated,
            "locked_key": lock_k,
            "in_held_controls": lock_k in held_locked,
            "absent_from_axes": lock_k not in axes_locked,
            "sample_proposal_options": prop_opts,
        }

        # 4. Identity preservation across generation (real binary run + mismatch refusal).
        gen_dir = root / "gen"
        gen_args = [
            "generate", "-e", cfg["el"], "-t", cfg["fam"], "-p", cfg["prof"],
            "--engine", eng, "-x", cfg["xc"], "-r", cfg["rel"], *cfg["extra_args"],
            "-o", str(gen_dir),
        ]
        if eng == "ape" and cfg["el"] == "Si":
            # APE Si stock has a known ghost on default lloc unless lloc=0 is requested.
            gen_args.extend(["--lloc", "0"])
        r_gen = _run_pf(gen_args, env=env)
        bad_xc_run = _run_pf([
            "prepare", "-e", cfg["el"], "-t", cfg["fam"], "-p", cfg["prof"],
            "--engine", eng, "-x", cfg["bad_xc"], "-r", cfg["rel"], "-o", str(root / "bad-xc"),
        ], env=env)
        bad_rel_run = _run_pf([
            "prepare", "-e", cfg["el"], "-t", cfg["fam"], "-p", cfg["prof"],
            "--engine", eng, "-x", cfg["xc"], "-r", cfg["bad_rel"], "-o", str(root / "bad-rel"),
        ], env=env)
        out_files = sorted(p for p in (gen_dir / "pseudos").glob("*") if p.is_file() and p.name != "CITATION.txt")
        val_ok = False
        parsed_val = None
        upf_files = [f for f in out_files if f.suffix.lower() == ".upf"]
        vps_files = [f for f in out_files if f.suffix.lower() == ".vps"]
        cpi_files = [f for f in out_files if f.suffix.lower() in (".cpi", ".fhi")]
        gth_files = [f for f in out_files if f.suffix.lower() == ".gth" or (eng == "gth" and "." not in f.name)]
        if upf_files:
            parsed_val = cutref.upf_identity(
                upf_files[0], {"element": cfg["el"], "relativity": cfg["rel"]}, cfg["fam"]
            )
        elif vps_files:
            parsed_val = consumer.inspect_vps(vps_files[0], expected_symbol=cfg["el"])["valence"]
        elif eng == "fhi98pp" and cpi_files:
            parsed_val = consumer.inspect_cpi(cpi_files[0], symbol=cfg["el"], xc=cfg["xc"], project_dir=gen_dir)["zion"]
        elif eng == "gth" and gth_files:
            parsed_val = consumer.parse_gth_block(gth_files[0], expected_symbol=cfg["el"])["zion"]
        want_val = 2.0 if cfg["el"] == "Be" else 4.0
        val_ok = parsed_val is not None and abs(float(parsed_val) - want_val) < 1e-6
        c4 = {
            "pass": r_gen.returncode == 0 and bad_xc_run.returncode != 0 and bad_rel_run.returncode != 0 and val_ok,
            "generated_rc": r_gen.returncode,
            "parsed_valence": parsed_val,
            "bad_xc_refused_rc": bad_xc_run.returncode,
            "bad_rel_refused_rc": bad_rel_run.returncode,
            "gen_stderr": r_gen.stderr.strip()[:200] if r_gen.returncode != 0 else "",
        }

        # 5. Locked deck replay reproduces identical native inputs byte-for-byte.
        replay_dir = root / "replay"
        replay_args = [
            "prepare", "-e", cfg["el"], "-t", cfg["fam"], "-p", cfg["prof"],
            "--engine", eng, "-x", cfg["xc"], "-r", cfg["rel"], *cfg["extra_args"],
            "--params", str(prep_dir / "inputs"), "--no-autofix", "-o", str(replay_dir),
        ]
        if eng == "gth":
            replay_args = [
                "prepare", "-e", cfg["el"], "-t", cfg["fam"], "-p", cfg["prof"],
                "--engine", eng, "-x", cfg["xc"], "-r", cfg["rel"], *cfg["extra_args"],
                "--params", str(prep_dir / "inputs" / f"{cfg['el']}.gth-inputs"), "--no-autofix", "-o", str(replay_dir),
            ]
        r_rep = _run_pf(replay_args, env=env)
        rep_hashes = _tree_sha(replay_dir / "inputs") if r_rep.returncode == 0 and (replay_dir / "inputs").is_dir() else {}
        exact_byte_match = (
            r_rep.returncode == 0
            and set(orig_hashes).issubset(set(rep_hashes))
            and all(rep_hashes[k] == v for k, v in orig_hashes.items())
        )
        c5 = {
            "pass": exact_byte_match,
            "replay_rc": r_rep.returncode,
            "input_files_checked": sorted(orig_hashes.keys()),
            "stderr": r_rep.stderr.strip()[:200] if r_rep.returncode != 0 else "",
        }

    overall = all(blk["pass"] for blk in (c1, c2, c3, c4, c5))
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
    with concurrent.futures.ThreadPoolExecutor(max_workers=9) as ex:
        for eng, res in ex.map(_verify_engine, ENGINE_FIXTURES.items()):
            results[eng] = res
            print(f"[{eng:8s}] overall={'PASS' if res['overall_pass'] else 'FAIL'} "
                  f"(cov={res['completeness_coverage']['pass']}, bounds={res['bounds_enforced']['pass']}, "
                  f"lock={res['lock_semantics']['pass']}, id={res['identity_preserved']['pass']}, "
                  f"replay={res['locked_replay_byte_exact']['pass']})", flush=True)

    payload = {"schema_version": 1, "engines": results, "all_passed": all(r["overall_pass"] for r in results.values())}
    OUT_JSON.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")

    md = [
        "# Nine-Engine Configurability Checklist (Step 2e)",
        "",
        f"Overall verified across all 9 engines: **`{payload['all_passed']}`**",
        "",
        "| Engine | Parameter coverage (2c) | Safe bounds enforced | Lock semantics | Identity preserved | Exact locked replay | Status |",
        "| --- | :---: | :---: | :---: | :---: | :---: | :---: |",
    ]
    for eng in ENGINE_FIXTURES:
        r = results[eng]
        f = lambda ok: "PASS" if ok else "FAIL"
        md.append(
            f"| `{eng}` | {f(r['completeness_coverage']['pass'])} | {f(r['bounds_enforced']['pass'])} | "
            f"{f(r['lock_semantics']['pass'])} | {f(r['identity_preserved']['pass'])} | "
            f"{f(r['locked_replay_byte_exact']['pass'])} | **{f(r['overall_pass'])}** |"
        )
    md.append("")
    md.append("## Per-Engine Verification Receipts")
    md.append("")
    for eng in ENGINE_FIXTURES:
        r = results[eng]
        md.append(
            f"- **`{eng}`**: counts=`{r['completeness_coverage']['counts']}`, "
            f"bad_opt_rc=`{r['bounds_enforced']['bad_option_rc']}`, "
            f"locked_key=`{r['lock_semantics']['locked_key']}` (held={r['lock_semantics']['in_held_controls']}), "
            f"parsed_valence=`{r['identity_preserved']['parsed_valence']}`, "
            f"replay_files=`{r['locked_replay_byte_exact']['input_files_checked']}`"
        )
    OUT_MD.write_text("\n".join(md) + "\n", encoding="utf-8")
    print(f"Wrote {OUT_JSON} and {OUT_MD}")
    return 0 if payload["all_passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
