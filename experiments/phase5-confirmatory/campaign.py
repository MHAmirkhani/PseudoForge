#!/usr/bin/env python3
"""Stage 5B: Parallel CPU-pinned confirmatory campaign runner for all 6 preregistered policies."""
from __future__ import annotations

import argparse
import concurrent.futures
import json
import os
import queue
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import pf_consumer as consumer  # noqa: E402
import pf_design as design  # noqa: E402
import study  # noqa: E402


def _clean_scratch(directory: Path) -> None:
    if not directory.is_dir():
        return
    for sc in directory.rglob("scratch"):
        if sc.is_dir():
            shutil.rmtree(sc, ignore_errors=True)
    for wfc in directory.rglob("*.wfc*"):
        if wfc.is_file():
            wfc.unlink(missing_ok=True)


def _write_policy_protocol(blk: dict, template: dict, policy: str, seed: int, out_proto: Path, *, matched_lib_cutoff: bool = True) -> Path:
    proto = json.loads(json.dumps(template))
    proto["selection"] = "accuracy"
    proto["qualify_top"] = 1
    proto["timeout_seconds"] = blk["timeout_seconds"]
    proto["convergence"]["max_refinements"] = 1

    if policy == "stock_per_engine":
        cands = []
        seen = set()
        seen_arms = set()
        for a in blk["arms"]:
            cid = f"{a['engine']}-{a['family']}-{a['profile']}-stock"
            if cid in seen:
                continue
            seen.add(cid)
            is_stock = (a["engine"], a["family"]) not in seen_arms
            seen_arms.add((a["engine"], a["family"]))
            cands.append({
                "id": cid, "engine": a["engine"], "family": a["family"], "profile": a["profile"],
                "ecutwfc": blk["ecutwfc"], "ecutrho": blk["ecutrho"], "stock": is_stock, "options": {},
            })
        proto["candidates"] = cands
        proto["search"] = {"strategy": "uniform", "seed": 37, "max_trials": len(cands), "training_wall_seconds": 3600}
    elif policy == "published_library":
        cands = []
        for lib in blk["library_arms"]:
            ec = blk["ecutwfc"] if matched_lib_cutoff else lib["published_ecut"]
            er = blk["ecutrho"] if matched_lib_cutoff else lib["published_rho"]
            suffix = "matched" if matched_lib_cutoff else "pubcut"
            cands.append({
                "id": f"{lib['id']}-{suffix}",
                "engine": lib["engine"], "family": lib["family"], "profile": lib["profile"],
                "ecutwfc": ec, "ecutrho": er, "stock": False, "options": {},
            })
        proto["candidates"] = cands
        proto["search"] = {"strategy": "uniform", "seed": 37, "max_trials": len(cands), "training_wall_seconds": 3600}
    elif policy == "single_engine_bayesian":
        cands = study.build_candidate_grid(blk, single_engine=True)
        proto["candidates"] = cands
        proto["search"] = {
            "strategy": "bayesian", "seed": seed, "max_trials": blk["max_trials"],
            "training_core_hours": blk["training_core_hours"],
            "transfer_radii": False, "transfer_exact": False, "transfer_native": False,
        }
    elif policy == "uniform":
        cands = study.build_candidate_grid(blk, single_engine=False)
        proto["candidates"] = cands
        proto["search"] = {
            "strategy": "uniform", "seed": seed, "max_trials": blk["max_trials"],
            "training_core_hours": blk["training_core_hours"],
            "transfer_radii": False, "transfer_exact": False, "transfer_native": False,
        }
    elif policy == "adaptive_no_transfer":
        cands = study.build_candidate_grid(blk, single_engine=False)
        proto["candidates"] = cands
        proto["search"] = {
            "strategy": "bayesian", "seed": seed, "max_trials": blk["max_trials"],
            "training_core_hours": blk["training_core_hours"],
            "transfer_radii": False, "transfer_exact": False, "transfer_native": False,
        }
    elif policy == "adaptive_with_transfer":
        cands = study.build_candidate_grid(blk, single_engine=False)
        proto["candidates"] = cands
        proto["search"] = {
            "strategy": "bayesian", "seed": seed, "max_trials": blk["max_trials"],
            "training_core_hours": blk["training_core_hours"],
            "transfer_radii": True, "transfer_exact": True, "transfer_native": True,
        }
    else:
        raise ValueError(f"Unknown policy: {policy}")

    out_proto.parent.mkdir(parents=True, exist_ok=True)
    out_proto.write_text(study.canonical_json(proto), encoding="utf-8")
    return out_proto


def _run_one(job: tuple[dict, dict, str, int, bool], cpu_queue: queue.Queue[int] | None = None) -> tuple[str, str, int, dict]:
    blk, template, policy, seed, matched_lib_cutoff = job
    tag = policy if matched_lib_cutoff else f"{policy}_pubcut"
    run_dir = study.CACHE_ROOT / "runs" / blk["block_id"] / tag / f"seed_{seed}"
    rep_file = run_dir / "report.json"
    if rep_file.is_file():
        rep = json.loads(rep_file.read_text(encoding="utf-8"))
        if rep.get("checkpoint", {}).get("phase") == "complete":
            _clean_scratch(run_dir)
            return blk["block_id"], tag, seed, {"status": "cached", "selected": rep.get("selected"), "outcome": design.outcome(rep)}
    if run_dir.exists():
        shutil.rmtree(run_dir, ignore_errors=True)
    proto_path = _write_policy_protocol(
        blk, template, policy, seed, study.CACHE_ROOT / "protocols" / blk["block_id"] / f"{tag}_s{seed}.json",
        matched_lib_cutoff=matched_lib_cutoff,
    )
    cpu_id = cpu_queue.get() if cpu_queue is not None else None
    try:
        proc = subprocess.run(
            [str(ROOT / "pseudoforge"), "design", str(proto_path), "-o", str(run_dir), "--pw", str(study.PW_BIN)],
            cwd=ROOT,
            env=study.elk_env(),
            preexec_fn=(lambda c=cpu_id: os.sched_setaffinity(0, {c})) if cpu_id is not None else None,
            capture_output=True,
            text=True,
            check=False,
        )
    finally:
        if cpu_queue is not None and cpu_id is not None:
            cpu_queue.put(cpu_id)
    _clean_scratch(run_dir)
    if not rep_file.is_file():
        raise RuntimeError(f"Missing report for {blk['block_id']} {tag} seed={seed}: rc={proc.returncode} stderr={proc.stderr[:300]}")
    rep = json.loads(rep_file.read_text(encoding="utf-8"))
    return blk["block_id"], tag, seed, {"status": "executed", "rc": proc.returncode, "selected": rep.get("selected"), "outcome": design.outcome(rep)}


def _ensure_partner_native_artifact(blk: dict, arm: dict) -> Path | None:
    partner = blk.get("partner")
    if not partner:
        return None
    eng, fmt, prof = arm["engine"], arm["format"], arm.get("partner_profile", arm["profile"])
    rel = arm.get("relativity", "scalar")
    pdir = study.CACHE_ROOT / "protocols" / blk["block_id"] / "partners"
    ext = "vps" if fmt == "openmx" else fmt
    cached = pdir / f"{partner}_{eng}_{prof}.{ext}"
    if cached.is_file():
        return cached
    pdir.mkdir(parents=True, exist_ok=True)
    gen_dir = pdir / f"gen_{partner}_{eng}_{prof}"
    if gen_dir.exists():
        shutil.rmtree(gen_dir, ignore_errors=True)
    cmd = [
        str(ROOT / "pseudoforge"), "generate", "-e", partner, "-t", arm["family"], "-p", prof,
        "--engine", eng, "-x", "pbe", "-r", rel, "--format", fmt, "-j", "1", "-o", str(gen_dir),
    ]
    if fmt != "openmx":
        cmd.insert(-4, "--no-autofix")
    subprocess.run(cmd, cwd=ROOT, env=study.elk_env(), capture_output=True, text=True, check=False)
    ps = gen_dir / "pseudos"
    if not ps.is_dir():
        return None
    files = [f for f in ps.iterdir() if f.is_file() and f.name not in ("CITATION.txt", "LICENSE.txt")]
    art = next((f for f in files if f.suffix.lower() in (f".{fmt}", f".{ext}", ".fhi", ".gth", ".cpi", ".vps")), None)
    if art is None:
        return None
    shutil.copyfile(art, cached)
    shutil.rmtree(gen_dir, ignore_errors=True)
    return cached


def _run_non_upf_native(blk: dict, template: dict) -> list[dict]:
    """Evaluate non-UPF native engine stocks (fhi98pp/ABINIT, gth/ABINIT, adpack/OpenMX) on binary energy splits."""
    out = []
    proto_energy_only = json.loads(json.dumps(template))
    # Force/stress cases are evaluated in QE UPF splits; non-UPF energy checks inspect available compatible splits.
    proto_energy_only["benchmarks"] = [
        {**b, "tolerances": {k: v for k, v in b["tolerances"].items() if k == "relative_energy_Ry_atom"}}
        for b in proto_energy_only["benchmarks"]
        if any(k == "relative_energy_Ry_atom" for k in b["tolerances"])
    ]
    if blk.get("non_upf_arms"):
        proto_energy_only["convergence"] = {
            "base_k_mesh": blk["base_k_mesh"],
            "tolerance_fraction": 0.2,
            "max_refinements": 0,
            "levels": blk["qe_levels"],
        }
    for arm in blk.get("non_upf_arms", []):
        eng, fam, prof, fmt, cons = arm["engine"], arm["family"], arm["profile"], arm["format"], arm["consumer"]
        rel = arm.get("relativity", "scalar")
        rec_dir = study.CACHE_ROOT / "runs" / blk["block_id"] / f"native_{eng}_{fam}"
        res_file = rec_dir / "native_result.json"
        if res_file.is_file():
            out.append(json.loads(res_file.read_text(encoding="utf-8")))
            continue
        rec_dir.mkdir(parents=True, exist_ok=True)
        gen_dir = rec_dir / "gen"
        cmd = [
            str(ROOT / "pseudoforge"), "generate", "-e", blk["element"], "-t", fam, "-p", prof,
            "--engine", eng, "-x", "pbe", "-r", rel, "--format", fmt, "-j", "1", "-o", str(gen_dir),
        ]
        if fmt != "openmx":
            cmd.insert(-4, "--no-autofix")
        gproc = subprocess.run(cmd, cwd=ROOT, env=study.elk_env(), capture_output=True, text=True, check=False)
        entry = {"block_id": blk["block_id"], "element": blk["element"], "engine": eng, "family": fam, "consumer": cons, "format": fmt, "relativity": rel, "gen_rc": gproc.returncode}
        partner_art = _ensure_partner_native_artifact(blk, arm)
        fixed_artifacts = {blk["partner"]: partner_art} if (blk.get("partner") and partner_art) else None
        if gproc.returncode == 0 and (gen_dir / "pseudos").is_dir():
            files = [f for f in (gen_dir / "pseudos").iterdir() if f.is_file() and f.name not in ("CITATION.txt", "LICENSE.txt")]
            art = next((f for f in files if f.suffix.lower() in (f".{fmt}", ".fhi", ".gth", ".cpi", ".vps")), None)
            if art is not None:
                try:
                    p_run = {**proto_energy_only, "ecutwfc": blk["ecutwfc"], "ecutrho": blk["ecutrho"]}
                    if cons == "openmx":
                        p_run["ecutrho"] = 180.0
                        p_run["convergence"] = {
                            "base_k_mesh": [6, 6, 6], "tolerance_fraction": 0.2, "max_refinements": 0,
                            "levels": [{"ecutwfc": 55.0, "ecutrho": 240.0, "k_mesh": [6, 6, 6]}, {"ecutwfc": 65.0, "ecutrho": 300.0, "k_mesh": [8, 8, 8]}],
                        }
                    ev = consumer.assess_native_artifact(
                        fmt=fmt, artifact_path=art, protocol=p_run,
                        output_dir=rec_dir / "eval_train", element=blk["element"], xc="pbe", rel=rel,
                        consumer=cons, project_dir=gen_dir, fixed_artifacts=fixed_artifacts, split="train", timeout=max(blk["timeout_seconds"], 900),
                    )
                    entry.update({"passes": ev.get("passes"), "error_meV_atom": round(ev["error"] * 5.0, 4) if ev.get("error") is not None else None,
                                  "drift": ev.get("drift"), "failure_stage": ev.get("failure_stage"), "failure_reason": ev.get("failure_reason")})
                except Exception as exc:
                    entry.update({"passes": False, "failure_reason": str(exc)})
        res_file.write_text(study.canonical_json(entry), encoding="utf-8")
        out.append(entry)
    return out


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--workers", type=int, default=6, help="Parallel policy job workers")
    args = ap.parse_args()

    if not study.LOCK_PATH.is_file():
        raise FileNotFoundError(f"Missing frozen {study.LOCK_PATH}; run prescreen.py first")
    lock = json.loads(study.LOCK_PATH.read_text(encoding="utf-8"))
    study.validate_non_calibration_blocks(lock["admitted_blocks"])

    jobs = []
    templates = {}
    for blk in lock["admitted_blocks"]:
        ps_row = next(r for r in lock["prescreen_results"] if r["block_id"] == blk["block_id"])
        tmpl = json.loads(Path(ps_row["protocol_template_path"]).read_text(encoding="utf-8"))
        templates[blk["block_id"]] = tmpl
        # Single-seed baseline policies:
        jobs.append((blk, tmpl, "stock_per_engine", 37, True))
        jobs.append((blk, tmpl, "published_library", 37, True))
        jobs.append((blk, tmpl, "published_library", 37, False))
        # Multi-seed search policies across all 3 preregistered seeds:
        for pol in ("single_engine_bayesian", "uniform", "adaptive_no_transfer", "adaptive_with_transfer"):
            for seed in study.SEEDS:
                jobs.append((blk, tmpl, pol, seed, True))

    avail_cpus = sorted(os.sched_getaffinity(0))[: max(1, args.workers)]
    cpu_q: queue.Queue[int] = queue.Queue()
    for cid in avail_cpus:
        cpu_q.put(cid)
    with concurrent.futures.ThreadPoolExecutor(max_workers=len(avail_cpus)) as ex:
        futures = [ex.submit(_run_one, job, cpu_q) for job in jobs]
        for fut in concurrent.futures.as_completed(futures):
            bid, tag, seed, summary = fut.result()
            print(f"[CAMPAIGN] {bid:18s} | {tag:22s} | s={seed:3d} -> {summary['outcome']} (sel={summary['selected']})", flush=True)

    native_rows = []
    for blk in lock["admitted_blocks"]:
        native_rows.extend(_run_non_upf_native(blk, templates[blk["block_id"]]))
    (study.CACHE_ROOT / "non_upf_native_results.json").write_text(study.canonical_json(native_rows), encoding="utf-8")
    print(f"Completed {len(jobs)} UPF policy runs + {len(native_rows)} non-UPF native checks.", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
