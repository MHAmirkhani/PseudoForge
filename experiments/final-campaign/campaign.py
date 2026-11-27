"""Resumable multi-block campaign orchestrator pinned to physical CPU cores."""
from __future__ import annotations

import argparse
import concurrent.futures
import json
import os
from pathlib import Path
import queue
import shutil
import subprocess
import threading

from donor import build_donor_transfer_plan
from intake import write_protocol_bundle
from study import (
    CACHE_ROOT,
    LOCK_PATH,
    PHYSICAL_CORES,
    PW_BIN,
    ROOT,
    canonical_json,
)

_KFINE_GUARD = threading.Lock()
_KFINE_LOCKS: dict[tuple[str, str], threading.Lock] = {}


def _kfine_lock(block_id: str, cand_id: str) -> threading.Lock:
    """Serialize k_fine cache generation per (block_id, candidate_id) across worker threads."""
    key = (block_id, cand_id)
    with _KFINE_GUARD:
        lock = _KFINE_LOCKS.get(key)
        if lock is None:
            lock = threading.Lock()
            _KFINE_LOCKS[key] = lock
        return lock


def _cpu_env() -> dict[str, str]:
    return dict(
        os.environ,
        OMP_NUM_THREADS="1",
        OPENBLAS_NUM_THREADS="1",
        MKL_NUM_THREADS="1",
        OMPI_MCA_btl="^uct",
    )


def _run_design_job(
    proto_path: Path,
    out_dir: Path,
    cpu: int,
) -> dict:
    """Execute one `./pseudoforge design` run (or resume/load completed checkpoint) on a pinned core."""
    rep_path = out_dir / "report.json"
    if rep_path.is_file():
        rep = json.loads(rep_path.read_text())
        if rep.get("checkpoint", {}).get("active") is None and "results" in rep and (
            rep.get("selected") is None or "test" in rep
        ):
            return rep
        if (out_dir / "archive" / "protocol.json").is_file():
            subprocess.run(
                [str(ROOT / "pseudoforge"), "design", "--resume", "-o", str(out_dir), "--pw", str(PW_BIN)],
                cwd=ROOT,
                env=_cpu_env(),
                capture_output=True,
                text=True,
                preexec_fn=lambda: os.sched_setaffinity(0, {cpu}),
            )
            return json.loads(rep_path.read_text())
    if out_dir.exists():
        shutil.rmtree(out_dir)
    subprocess.run(
        [str(ROOT / "pseudoforge"), "design", str(proto_path), "-o", str(out_dir), "--pw", str(PW_BIN)],
        cwd=ROOT,
        env=_cpu_env(),
        capture_output=True,
        text=True,
        preexec_fn=lambda: os.sched_setaffinity(0, {cpu}),
    )
    return json.loads(rep_path.read_text())


def _run_kfine_confirmation(
    block: dict,
    cand: dict,
    partner_upfs: dict[str, dict],
    refs: dict,
    run_dir: Path,
    cpu: int,
) -> dict:
    """Run (fine_ecut, k_fine) confirmation across all prototypes of block for a selected winner."""
    kf_target = run_dir / "fine_confirmation.json"
    if kf_target.is_file():
        return json.loads(kf_target.read_text())

    with _kfine_lock(block["block_id"], cand["id"]):
        cache_dir = CACHE_ROOT / "kfine_cache" / block["block_id"] / cand["id"]
        cache_dir.mkdir(parents=True, exist_ok=True)
        cache_rep = cache_dir / "report.json"
        rep = json.loads(cache_rep.read_text()) if cache_rep.is_file() else None
        if rep is None or rep.get("results", [{}])[0].get("status") != "evaluated":
            cand_fine = dict(cand)
            cand_fine["ecutwfc"] = block["fine_ecut"]
            cand_fine["ecutrho"] = block["fine_ecut"] * 4
            proto_path = write_protocol_bundle(
                cache_dir / "bundle",
                block,
                [cand_fine],
                partner_upfs,
                refs,
                None,
                use_k_fine=True,
                measurement_only=True,
            )
            design_out = cache_dir / "design_out"
            if design_out.exists() and (cache_rep.is_file() or rep is not None):
                shutil.rmtree(design_out)
            rep = _run_design_job(proto_path, design_out, cpu)
            tmp_rep = cache_dir / "report.json.tmp"
            shutil.copyfile(design_out / "report.json", tmp_rep)
            os.replace(tmp_rep, cache_rep)

    merged_cases = list(rep["results"][0]["training"]["cases"]) + list((rep.get("test") or {}).get("cases", []))
    entry = {"cases": merged_cases, "report": rep}
    kf_target.write_text(canonical_json(entry))
    return entry


def _run_one_trial(
    block: dict,
    policy: str,
    seed: int,
    candidates: list[dict],
    strategy: str,
    partner_upfs: dict[str, dict],
    refs: dict,
    cpu: int,
    donor_plan: dict | None = None,
) -> dict:
    run_dir = CACHE_ROOT / "runs" / block["block_id"] / policy / f"seed_{seed}"
    run_dir.mkdir(parents=True, exist_ok=True)
    if donor_plan is not None:
        (run_dir / "donor_plan.json").write_text(canonical_json(donor_plan))
    proto_path = write_protocol_bundle(
        run_dir / "bundle",
        block,
        candidates,
        partner_upfs,
        refs,
        {
            "strategy": strategy,
            "seed": seed,
            "max_trials": len(candidates),
            "training_core_hours": block["training_core_hours"],
        },
    )
    rep = _run_design_job(proto_path, run_dir / "design_out", cpu)
    shutil.copyfile(run_dir / "design_out" / "report.json", run_dir / "report.json")
    sel_id = rep.get("selected")
    if sel_id is not None:
        sel_cand = next(r["candidate"] for r in rep["results"] if r["id"] == sel_id)
        _run_kfine_confirmation(block, sel_cand, partner_upfs, refs, run_dir, cpu)
    return rep


def _collect_donor_records(lock: dict, source_policy: str = "bayesian") -> list[dict]:
    """Collect strictly TRAINING-stage candidate scores from completed runs for leave-one-out donor transfer."""
    records = []
    for blk in lock["blocks"]:
        bid = blk["block_id"]
        by_cid: dict[str, list[float]] = {}
        cands_by_id = {c["id"]: c for c in blk["candidates"]}
        for seed in lock["seeds"]:
            rpath = CACHE_ROOT / "runs" / bid / source_policy / f"seed_{seed}" / "report.json"
            if not rpath.is_file():
                continue
            rep = json.loads(rpath.read_text())
            for r in rep.get("results", []):
                tr = r.get("training", {})
                err = tr.get("worst_normalized_error")
                if err is None:
                    score = 0.0
                elif tr.get("passes"):
                    score = 1.0 - 0.5 * err
                else:
                    score = 0.49 / (1.0 + err)
                by_cid.setdefault(r["id"], []).append(score)
        trials = [
            {"candidate": cands_by_id[cid], "score": sum(scores) / len(scores)}
            for cid, scores in sorted(by_cid.items())
        ]
        records.append({"block": blk, "train_trials": trials})
    return records


def run_campaign(block_filter: set[str] | None = None, policy_filter: set[str] | None = None) -> None:
    if not LOCK_PATH.is_file():
        raise FileNotFoundError(f"Missing frozen campaign lock at {LOCK_PATH}; run intake.py first")
    lock = json.loads(LOCK_PATH.read_text())
    refs = json.loads(Path(lock["references_path"]).read_text())
    partner_upfs = lock["partner_upfs"]
    blocks = [b for b in lock["blocks"] if block_filter is None or b["block_id"] in block_filter]
    policies = policy_filter or {"uniform", "bayesian", "donor"}

    # Phase 1: uniform + bayesian (independent across blocks and seeds)
    phase1_jobs = []
    for blk in blocks:
        for pol in ("uniform", "bayesian"):
            if pol not in policies:
                continue
            for seed in lock["seeds"]:
                phase1_jobs.append((blk, pol, seed))

    phase1_jobs.sort(key=lambda item: -float(item[0]["training_core_hours"]))
    if phase1_jobs:
        core_q: queue.Queue[int] = queue.Queue()
        for c in PHYSICAL_CORES:
            core_q.put(c)

        def _p1_worker(blk: dict, pol: str, seed: int) -> dict:
            cpu = core_q.get()
            try:
                return _run_one_trial(blk, pol, seed, blk["candidates"], pol, partner_upfs, refs, cpu)
            finally:
                core_q.put(cpu)

        with concurrent.futures.ThreadPoolExecutor(max_workers=len(PHYSICAL_CORES)) as ex:
            futs = {}
            for blk, pol, seed in phase1_jobs:
                futs[ex.submit(_p1_worker, blk, pol, seed)] = (blk["block_id"], pol, seed)
            for fut in concurrent.futures.as_completed(futs):
                bid, pol, seed = futs[fut]
                rep = fut.result()
                print(
                    f"DONE {bid:20s} {pol:8s} seed={seed:3d}: selected={str(rep.get('selected')):10s} "
                    f"trials={len(rep.get('results', [])):2d} pass_ref={rep.get('meets_reference_constraints')}",
                    flush=True,
                )

    # Phase 2: donor warm-start / mechanism-compatibility gate (uses Phase 1 train outcomes only)
    if "donor" in policies:
        donor_records = _collect_donor_records(lock, source_policy="bayesian")
        phase2_jobs = []
        for blk in blocks:
            plan = build_donor_transfer_plan(blk, donor_records, lock["stock_atomic_signatures"])
            cand_by_id = {c["id"]: c for c in blk["candidates"]}
            donor_cands = [cand_by_id[cid] for cid in plan["selected_candidate_ids"]]
            for seed in lock["seeds"]:
                phase2_jobs.append((blk, seed, donor_cands, plan))
        phase2_jobs.sort(key=lambda item: -float(item[0]["training_core_hours"]))
        core_q2: queue.Queue[int] = queue.Queue()
        for c in PHYSICAL_CORES:
            core_q2.put(c)

        def _p2_worker(blk: dict, seed: int, donor_cands: list[dict], plan: dict) -> dict:
            cpu = core_q2.get()
            try:
                return _run_one_trial(blk, "donor", seed, donor_cands, "bayesian", partner_upfs, refs, cpu, plan)
            finally:
                core_q2.put(cpu)

        with concurrent.futures.ThreadPoolExecutor(max_workers=len(PHYSICAL_CORES)) as ex:
            futs = {}
            for blk, seed, donor_cands, plan in phase2_jobs:
                futs[ex.submit(_p2_worker, blk, seed, donor_cands, plan)] = (blk["block_id"], seed, plan["gate_status"])
            for fut in concurrent.futures.as_completed(futs):
                bid, seed, gate = futs[fut]
                rep = fut.result()
                print(
                    f"DONE {bid:20s} donor    seed={seed:3d}: gate={gate} selected={str(rep.get('selected')):10s} "
                    f"trials={len(rep.get('results', [])):2d} pass_ref={rep.get('meets_reference_constraints')}",
                    flush=True,
                )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--blocks", nargs="*", help="Optional subset of block_ids to run")
    parser.add_argument("--policies", nargs="*", choices=["uniform", "bayesian", "donor"])
    args = parser.parse_args(argv)
    run_campaign(
        set(args.blocks) if args.blocks else None,
        set(args.policies) if args.policies else None,
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
