#!/usr/bin/env python3
"""Phase 5.5 Red Line resolution: open-budget --optimize runs for boron-BAs (newly wired 2c controls) and barium-BaSe (cleared timeout)."""
from __future__ import annotations

import argparse
import concurrent.futures
import json
import os
import queue
import subprocess
import sys
from pathlib import Path

RY_TO_MEV = 13605.693122994

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools"))
sys.path.insert(0, str(ROOT / "experiments" / "phase5-confirmatory"))

import study  # noqa: E402

CACHE_DIR = Path.home() / ".cache" / "pseudoforge" / "phase5.5" / "red_line"
P5_PROTO = Path.home() / ".cache" / "pseudoforge" / "phase5-confirmatory" / "protocols"
OUT_JSON = ROOT / "experiments" / "phase5.5" / "receipt_red_line_runs.json"


def _patched_reference(blk: str, *, timeout_seconds: int = 1800) -> Path:
    src = P5_PROTO / blk / "single_engine_bayesian_s37.json"
    dst = CACHE_DIR / "protocols" / f"{blk}_open.json"
    dst.parent.mkdir(parents=True, exist_ok=True)
    data = json.loads(src.read_text(encoding="utf-8"))
    data["timeout_seconds"] = int(timeout_seconds)
    dst.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
    return dst


def _run_job(spec: dict, cpu_queue: queue.Queue[int]) -> dict:
    run_dir = CACHE_DIR / "runs" / spec["id"]
    run_dir.mkdir(parents=True, exist_ok=True)
    ref_proto = _patched_reference(spec["block_id"], timeout_seconds=spec["timeout_seconds"])

    # Restart-safe: resume if already initialized and not yet complete.
    ns_file = run_dir / "native-screen.json"
    is_complete = False
    if ns_file.is_file():
        try:
            d = json.loads(ns_file.read_text(encoding="utf-8"))
            is_complete = d.get("checkpoint", {}).get("phase") == "complete"
        except Exception:
            is_complete = False

    if is_complete:
        return {"id": spec["id"], "status": "cached_complete", "run_dir": str(run_dir)}

    if ns_file.is_file() or (run_dir / "checkpoint.json").is_file():
        cmd = [str(ROOT / "pseudoforge"), "design", "--resume", "-o", str(run_dir)]
    else:
        cmd = [
            str(ROOT / "pseudoforge"), "design",
            "--target", spec["element"],
            "--material-reference", str(ref_proto),
            "--valence", str(spec["valence"]),
            "--engines", spec["engines"],
            "--families", spec["families"],
            "--ecutwfc", str(spec["ecutwfc"]),
            "--ecutrho", str(spec["ecutrho"]),
            "--budget-core-hours", str(spec["budget_core_hours"]),
            "--max-trials", str(spec["max_trials"]),
            "--pw", str(study.PW_BIN),
            "-o", str(run_dir),
        ]
        if not spec["transfer"]:
            cmd.append("--no-native-transfer")

    cpu_id = cpu_queue.get()
    print(f"[REDLINE-START] {spec['id']} on CPU {cpu_id}: {' '.join(cmd)}", flush=True)
    try:
        proc = subprocess.run(
            cmd,
            cwd=ROOT,
            env=study.elk_env(),
            preexec_fn=lambda c=cpu_id: os.sched_setaffinity(0, {c}),
            capture_output=True,
            text=True,
            check=False,
        )
    finally:
        cpu_queue.put(cpu_id)

    (run_dir / "runner_stdout.log").write_text(proc.stdout, encoding="utf-8")
    (run_dir / "runner_stderr.log").write_text(proc.stderr, encoding="utf-8")
    print(f"[REDLINE-DONE]  {spec['id']} rc={proc.returncode}", flush=True)
    return {
        "id": spec["id"],
        "block_id": spec["block_id"],
        "rc": proc.returncode,
        "run_dir": str(run_dir),
        "stderr_tail": proc.stderr.strip()[-400:] if proc.returncode != 0 else "",
    }


def _split_energy_meV(split_obj: dict | None) -> float | None:
    if not isinstance(split_obj, dict):
        return None
    ass = split_obj.get("assessment")
    if not isinstance(ass, dict):
        err = split_obj.get("error")
        return round(float(err) * 5.0, 4) if isinstance(err, (int, float)) else None
    lvls = [ass] + [lv["assessment"] for lv in ass.get("convergence", {}).get("levels", []) if isinstance(lv.get("assessment"), dict)]
    vals = [float(c["errors"]["relative_energy_Ry_atom"]) * RY_TO_MEV for lv in lvls for c in lv.get("cases", []) if isinstance(c.get("errors", {}).get("relative_energy_Ry_atom"), (int, float))]
    if vals:
        return round(max(vals), 4)
    err = split_obj.get("error")
    return round(float(err) * 5.0, 4) if isinstance(err, (int, float)) else None


def _split_extra_obs(split_obj: dict | None) -> tuple[float | None, float | None]:
    if not isinstance(split_obj, dict):
        return None, None
    ass = split_obj.get("assessment")
    if not isinstance(ass, dict):
        return None, None
    lvls = [ass] + [lv["assessment"] for lv in ass.get("convergence", {}).get("levels", []) if isinstance(lv.get("assessment"), dict)]
    forces = [float(c["errors"]["force_max_Ry_bohr"]) for lv in lvls for c in lv.get("cases", []) if isinstance(c.get("errors", {}).get("force_max_Ry_bohr"), (int, float))]
    stresses = [float(c["errors"]["stress_max_kbar"]) for lv in lvls for c in lv.get("cases", []) if isinstance(c.get("errors", {}).get("stress_max_kbar"), (int, float))]
    return (round(max(forces), 6) if forces else None, round(max(stresses), 4) if stresses else None)


def _extract_outcome(spec: dict) -> dict:
    run_dir = CACHE_DIR / "runs" / spec["id"]
    ns_path = run_dir / "native-screen.json"
    if not ns_path.is_file():
        return {"id": spec["id"], "block_id": spec["block_id"], "status": "missing_native_screen"}
    ns_data = json.loads(ns_path.read_text(encoding="utf-8"))
    best_arm = None
    best_err = None
    qualified_arms = []
    total_trials = 0
    xfer_trials = 0
    for arm in ns_data.get("arms", []):
        trials = arm.get("trials", [])
        total_trials += len(trials)
        for tr in trials:
            if isinstance(tr.get("decision"), dict) and tr["decision"].get("kind") == "transfer":
                xfer_trials += 1
        ms = arm.get("material_selection")
        if isinstance(ms, dict):
            tr_e = _split_energy_meV(ms.get("training"))
            te_e = _split_energy_meV(ms.get("qualification"))
            au_e = _split_energy_meV(ms.get("audit"))
            errs = [v for v in (tr_e, te_e, au_e) if v is not None]
            max_e = max(errs) if errs else None
            aud_blk = ms.get("audit") if isinstance(ms.get("audit"), dict) else {}
            qual_blk = ms.get("qualification") if isinstance(ms.get("qualification"), dict) else {}
            tr_blk = ms.get("training") if isinstance(ms.get("training"), dict) else {}
            aud_passes = bool(aud_blk.get("passes") and qual_blk.get("passes") and tr_blk.get("passes"))
            force_max, _ = _split_extra_obs(qual_blk)
            _, stress_max = _split_extra_obs(tr_blk)
            row = {
                "engine": arm["engine"],
                "family": arm["family"],
                "profile": arm.get("profile"),
                "selected_id": ms.get("id"),
                "options": ms.get("options"),
                "output": str(run_dir / ms["output"]) if ms.get("output") else None,
                "audit_passes": aud_passes,
                "max_energy_meV_atom": round(max_e, 4) if max_e is not None else None,
                "train_meV_atom": tr_e,
                "test_meV_atom": te_e,
                "audit_meV_atom": au_e,
                "heldout_force_max_Ry_bohr": force_max,
                "train_stress_max_kbar": stress_max,
            }
            if aud_passes:
                qualified_arms.append(row)
            if max_e is not None and (best_err is None or (row["audit_passes"] and not best_arm.get("audit_passes")) or (row["audit_passes"] == best_arm.get("audit_passes") and max_e < best_err)):
                best_err = max_e
                best_arm = row
    best_failed_mq = None
    for arm in ns_data.get("arms", []):
        for row in arm.get("material_qualification") or []:
            ass = row.get("assessment") or {}
            err_val = round(float(ass["error"]) * 5.0, 4) if isinstance(ass.get("error"), (int, float)) else None
            tid = row.get("id")
            if err_val is None:
                continue
            tr_row = next((t for t in arm.get("trials", []) if t.get("id") == tid), {})
            upf_cand = None
            out_dir = arm.get("output_dir") or f"{arm['engine']}-{arm['family']}"
            cand_dir = run_dir / out_dir / str(tid) / "pseudos"
            if cand_dir.is_dir():
                ups = sorted(p for p in cand_dir.glob("*.UPF") if "fixed" not in p.name.lower())
                if ups:
                    upf_cand = str(ups[0])
            cand_info = {
                "engine": arm["engine"],
                "family": arm["family"],
                "selected_id": tid,
                "options": tr_row.get("options"),
                "output": upf_cand,
                "passes": bool(ass.get("passes")),
                "train_meV_atom": _split_energy_meV(tr_row.get("material_training")),
                "qual_worst_equiv_meV_atom": err_val,
                "failure_reason": ass.get("failure_reason"),
            }
            if best_failed_mq is None or err_val < best_failed_mq["qual_worst_equiv_meV_atom"]:
                best_failed_mq = cand_info
    return {
        "id": spec["id"],
        "block_id": spec["block_id"],
        "phase": ns_data.get("checkpoint", {}).get("phase"),
        "total_trials": total_trials,
        "transfer_trials": xfer_trials,
        "qualified_arms_count": len(qualified_arms),
        "qualified_arms": sorted(qualified_arms, key=lambda r: r["max_energy_meV_atom"] if r["max_energy_meV_atom"] is not None else 999.0),
        "best_selected": best_arm,
        "best_heldout_attempt": best_failed_mq,
    }


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--collect-only", action="store_true", help="Aggregate existing run results without launching new searches.")
    args = ap.parse_args()

    specs = [
        {
            "id": "BAs_oncvpsp_open",
            "block_id": "boron-BAs",
            "element": "B",
            "valence": 3,
            "engines": "oncvpsp",
            "families": "nc",
            "ecutwfc": 70.0,
            "ecutrho": 560.0,
            "timeout_seconds": 1200,
            "budget_core_hours": 1.25,
            "max_trials": 14,
            "transfer": False,
        },
        {
            "id": "BAs_adaptive_transfer",
            "block_id": "boron-BAs",
            "element": "B",
            "valence": 3,
            "engines": "oncvpsp,ld1,opium,ape,uspp",
            "families": "nc,us,paw",
            "ecutwfc": 70.0,
            "ecutrho": 560.0,
            "timeout_seconds": 1200,
            "budget_core_hours": 1.5,
            "max_trials": 18,
            "transfer": True,
        },
        {
            "id": "BaSe_oncvpsp_open",
            "block_id": "barium-BaSe",
            "element": "Ba",
            "valence": 10,
            "engines": "oncvpsp",
            "families": "nc",
            "ecutwfc": 55.0,
            "ecutrho": 440.0,
            "timeout_seconds": 1800,
            "budget_core_hours": 1.5,
            "max_trials": 10,
            "transfer": False,
        },
        {
            "id": "BaSe_uspp_open",
            "block_id": "barium-BaSe",
            "element": "Ba",
            "valence": 10,
            "engines": "uspp",
            "families": "us",
            "ecutwfc": 55.0,
            "ecutrho": 440.0,
            "timeout_seconds": 1800,
            "budget_core_hours": 1.5,
            "max_trials": 12,
            "transfer": False,
        },
        {
            "id": "BaSe_ld1_paw_open",
            "block_id": "barium-BaSe",
            "element": "Ba",
            "valence": 10,
            "engines": "ld1",
            "families": "paw",
            "ecutwfc": 55.0,
            "ecutrho": 440.0,
            "timeout_seconds": 1800,
            "budget_core_hours": 2.0,
            "max_trials": 12,
            "transfer": False,
        },
        {
            "id": "BaSe_ld1_us_open",
            "block_id": "barium-BaSe",
            "element": "Ba",
            "valence": 10,
            "engines": "ld1",
            "families": "us",
            "ecutwfc": 55.0,
            "ecutrho": 440.0,
            "timeout_seconds": 1800,
            "budget_core_hours": 2.0,
            "max_trials": 12,
            "transfer": False,
        },
        {
            "id": "BaSe_adaptive_transfer",
            "block_id": "barium-BaSe",
            "element": "Ba",
            "valence": 10,
            "engines": "oncvpsp,ld1,uspp,opium",
            "families": "nc,us,paw",
            "ecutwfc": 55.0,
            "ecutrho": 440.0,
            "timeout_seconds": 1800,
            "budget_core_hours": 1.8,
            "max_trials": 14,
            "transfer": True,
        },
    ]

    if args.collect_only:
        raw_runs = [{"id": s["id"], "status": "collected"} for s in specs]
    else:
        cpus = sorted(os.sched_getaffinity(0))[: len(specs)]
        cpu_q: queue.Queue[int] = queue.Queue()
        for c in cpus:
            cpu_q.put(c)

        with concurrent.futures.ThreadPoolExecutor(max_workers=len(cpus)) as ex:
            raw_runs = list(ex.map(lambda s: _run_job(s, cpu_q), specs))

    outcomes = [_extract_outcome(s) for s in specs]
    payload = {"schema_version": 1, "runs": raw_runs, "outcomes": outcomes}
    OUT_JSON.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(outcomes, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
