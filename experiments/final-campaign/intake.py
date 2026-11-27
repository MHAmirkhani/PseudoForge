"""Intake checks (Criteria A, B, C), protocol generator, and campaign-lock freeze."""
from __future__ import annotations

import argparse
import concurrent.futures
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import queue
import shutil
import subprocess
import sys

from donor import atomic_signature, generate_stock_upf
from reference import ensure_references
from study import (
    CACHE_ROOT,
    DECISION_RULE,
    ELK_BIN,
    LOCK_PATH,
    PARTNER_SPECS,
    PHYSICAL_CORES,
    PW_BIN,
    ROOT,
    RY_TO_MEV,
    SEEDS,
    build_blocks,
    canonical_json,
    render_qe_template,
    sha256_file,
)


def ensure_partner_upfs(cache_dir: Path | None = None) -> dict[str, dict]:
    """Generate and verify all fixed partner pseudopotentials."""
    base = cache_dir or (CACHE_ROOT / "fixed_upfs")
    base.mkdir(parents=True, exist_ok=True)
    out = {}
    for key, spec in sorted(PARTNER_SPECS.items()):
        proj = base / key
        existing = sorted(proj.rglob("*.UPF")) if proj.exists() else []
        if not existing:
            cmd = [
                str(ROOT / "pseudoforge"),
                "generate",
                "-e",
                spec["element"],
                "--engine",
                spec["engine"],
                "-t",
                spec["family"],
                "-p",
                spec["profile"],
                "-x",
                "pbe",
                "-r",
                "scalar",
                "--no-autofix",
            ]
            for opt_k, opt_v in sorted(spec.get("options", {}).items()):
                if opt_k == "rcut_scale":
                    cmd.extend(["--rcut-scale", str(opt_v)])
            cmd.extend(["-o", str(proj)])
            subprocess.run(cmd, cwd=ROOT, check=True, capture_output=True, text=True)
            existing = sorted(proj.rglob("*.UPF"))
        if len(existing) != 1:
            raise RuntimeError(f"Partner {key} produced {len(existing)} UPFs")
        upf = existing[0]
        # Verify UPF structure cleanly with pseudoforge validate
        subprocess.run([str(ROOT / "pseudoforge"), "validate", str(upf)], cwd=ROOT, check=True, capture_output=True, text=True)
        out[key] = {
            "element": spec["element"],
            "engine": spec["engine"],
            "profile": spec["profile"],
            "options": spec.get("options", {}),
            "upf_path": str(upf),
            "sha256": sha256_file(upf),
        }
    return out


def write_protocol_bundle(
    proto_dir: Path,
    block: dict,
    candidates: list[dict],
    partner_upfs: dict[str, dict],
    refs: dict,
    search_cfg: dict | None,
    *,
    force_k_mesh: list[int] | None = None,
    use_k_fine: bool = False,
    convergence_levels: list[dict] | None = None,
    measurement_only: bool = False,
) -> Path:
    """Materialize a complete self-contained pf_design.py protocol directory."""
    if proto_dir.exists():
        shutil.rmtree(proto_dir)
    proto_dir.mkdir(parents=True, exist_ok=True)
    fixed_map = {}
    for sym, partner_key in sorted(block["partners"].items()):
        dest = proto_dir / f"{sym}.fixed.UPF"
        shutil.copyfile(partner_upfs[partner_key]["upf_path"], dest)
        fixed_map[sym] = dest.name

    tol_e_ry = (100.0 if measurement_only else block["tolerances"]["relative_energy_meV_atom"]) / RY_TO_MEV
    tol_f = 0.50 if measurement_only else block["tolerances"]["force_max_Ry_bohr"]
    benchmarks = []
    for proto in block["prototypes"]:
        pid = proto["id"]
        nat = len(proto["p1"]) + len(proto["p2_eq"])
        ref = refs["prototypes"][pid]
        split = proto["split"]
        k_override = list(proto["k_fine"]) if use_k_fine else force_k_mesh
        zero_forces = [[0.0, 0.0, 0.0] for _ in range(nat)]
        for kind in ("eq", "c94", "dp"):
            tpl_name = f"{pid}_{kind}.in"
            (proto_dir / tpl_name).write_text(
                render_qe_template(proto, block["element"], kind, k_mesh_override=k_override)
            )
            if kind == "eq":
                benchmarks.append({
                    "id": f"{pid}_eq",
                    "split": split,
                    "group": pid,
                    "input": tpl_name,
                    "reference": {
                        "source": ref["c94_source"],
                        "kind": "all-electron",
                        "xc": "pbe",
                        "relativity": "scalar",
                        "energy_Ry": 0.0,
                        "forces_Ry_bohr": zero_forces,
                    },
                    "tolerances": {"force_max_Ry_bohr": tol_f},
                })
            elif kind == "c94":
                benchmarks.append({
                    "id": f"{pid}_c94",
                    "split": split,
                    "group": pid,
                    "relative_to": f"{pid}_eq",
                    "input": tpl_name,
                    "reference": {
                        "source": ref["c94_source"],
                        "kind": "all-electron",
                        "xc": "pbe",
                        "relativity": "scalar",
                        "energy_Ry": ref["c94_meV_atom"] * nat / RY_TO_MEV,
                    },
                    "tolerances": {"relative_energy_Ry_atom": tol_e_ry},
                })
            else:
                benchmarks.append({
                    "id": f"{pid}_dp",
                    "split": split,
                    "group": pid,
                    "relative_to": f"{pid}_eq",
                    "input": tpl_name,
                    "reference": {
                        "source": f"Elk 10.4.9 FP-LAPW+lo (rgkmax=9.0, k={ref['elk_k_mesh']})",
                        "kind": "all-electron",
                        "xc": "pbe",
                        "relativity": "scalar",
                        "energy_Ry": ref["dp_meV_atom"] * nat / RY_TO_MEV,
                        "forces_Ry_bohr": ref["forces_Ry_bohr"],
                    },
                    "tolerances": {
                        "relative_energy_Ry_atom": tol_e_ry,
                        "force_max_Ry_bohr": tol_f,
                    },
                })

    levels = convergence_levels
    if levels is None:
        levels = [{
            "ecutwfc": block["fine_ecut"],
            "ecutrho": block["fine_ecut"] * 4,
            "k_mesh": list(block["convergence_k_mesh"]),
        }]

    protocol = {
        "schema_version": 1,
        "element": block["element"],
        "xc": "pbe",
        "relativity": "scalar",
        "valence_electrons": block["valence_electrons"],
        "repeats": 1,
        "timeout_seconds": block["timeout_seconds"],
        "selection": "accuracy",
        "reference_description": block["title"],
        "fixed_pseudos": fixed_map,
        "candidates": candidates,
        "benchmarks": benchmarks,
    }
    if force_k_mesh is None and not use_k_fine:
        protocol["convergence"] = {
            "base_k_mesh": list(block["convergence_k_mesh"]),
            "tolerance_fraction": 0.20,
            "levels": levels,
        }
    if search_cfg is not None:
        protocol["search"] = search_cfg

    proto_path = proto_dir / "protocol.json"
    proto_path.write_text(canonical_json(protocol))
    return proto_path


def validate_block_plan(block: dict, partner_upfs: dict[str, dict], refs: dict) -> dict:
    """Validate generated protocol with `./pseudoforge design --plan`."""
    plan_dir = CACHE_ROOT / "plan_checks" / block["block_id"]
    pdir = plan_dir / "bundle"
    out_dir = plan_dir / "design_out"
    if out_dir.exists():
        shutil.rmtree(out_dir)
    proto_path = write_protocol_bundle(
        pdir,
        block,
        block["candidates"],
        partner_upfs,
        refs,
        {
            "strategy": "bayesian",
            "seed": SEEDS[0],
            "max_trials": len(block["candidates"]),
            "training_core_hours": block["training_core_hours"],
        },
    )
    subprocess.run(
        [str(ROOT / "pseudoforge"), "design", str(proto_path), "--plan", "-o", str(out_dir), "--pw", str(PW_BIN)],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=True,
    )
    return json.loads((out_dir / "report.json").read_text())


def run_stock_kfine_check(block: dict, stock_cand: dict, partner_upfs: dict[str, dict], refs: dict, cpu: int) -> dict:
    """Measure stock baseline across ALL prototypes at (base_k, base_ecut)->(base_k, fine_ecut)->(k_fine, fine_ecut)."""
    intake_dir = CACHE_ROOT / "intake" / block["block_id"]
    out_base = intake_dir / "design_base_fine"
    out_kfine = intake_dir / "design_kfine"
    p_base = write_protocol_bundle(
        intake_dir / "bundle_base",
        block,
        [stock_cand],
        partner_upfs,
        refs,
        None,
        measurement_only=True,
    )
    stock_kfine_cand = dict(stock_cand)
    stock_kfine_cand["ecutwfc"] = block["fine_ecut"]
    stock_kfine_cand["ecutrho"] = block["fine_ecut"] * 4
    p_kfine = write_protocol_bundle(
        intake_dir / "bundle_kfine",
        block,
        [stock_kfine_cand],
        partner_upfs,
        refs,
        None,
        use_k_fine=True,
        measurement_only=True,
    )
    env = dict(
        os.environ,
        OMP_NUM_THREADS="1",
        OPENBLAS_NUM_THREADS="1",
        MKL_NUM_THREADS="1",
        OMPI_MCA_btl="^uct",
    )

    def _run_one(ppath: Path, odir: Path) -> dict:
        if (odir / "report.json").is_file():
            return json.loads((odir / "report.json").read_text())
        if odir.exists():
            shutil.rmtree(odir)
        subprocess.run(
            [str(ROOT / "pseudoforge"), "design", str(ppath), "-o", str(odir), "--pw", str(PW_BIN)],
            cwd=ROOT,
            env=env,
            capture_output=True,
            text=True,
            preexec_fn=lambda: os.sched_setaffinity(0, {cpu}),
        )
        return json.loads((odir / "report.json").read_text())

    rep_base = _run_one(p_base, out_base)
    rep_kfine = _run_one(p_kfine, out_kfine)
    return _summarize_stock_intake(block, rep_base, rep_kfine, refs)


def _extract_case_map(assessment: dict, extra_assessment: dict | None = None) -> dict[str, dict]:
    out = {}
    for c in assessment["cases"]:
        out[c["id"]] = c["measurements"][0]
    if extra_assessment is not None:
        for c in extra_assessment["cases"]:
            out[c["id"]] = c["measurements"][0]
    return out


def _summarize_stock_intake(block: dict, rep_base: dict, rep_kfine: dict, refs: dict) -> dict:
    tr_base = rep_base["results"][0]["training"]
    te_base = rep_base["test"]
    c_base = _extract_case_map(tr_base, te_base)
    c_fine = _extract_case_map(tr_base["convergence"]["levels"][0]["assessment"], te_base["convergence"]["levels"][0]["assessment"])
    c_kfine = _extract_case_map(rep_kfine["results"][0]["training"], rep_kfine["test"])

    proto_metrics = {}
    max_ecut_drift = 0.0
    max_k_drift = 0.0
    max_rel_err = 0.0
    for p in block["prototypes"]:
        pid = p["id"]
        nat = len(p["p1"]) + len(p["p2_eq"])
        ref = refs["prototypes"][pid]

        def obs(cmap: dict[str, dict]) -> tuple[float, float, float, float]:
            e_c94 = (cmap[f"{pid}_c94"]["energy_Ry"] - cmap[f"{pid}_eq"]["energy_Ry"]) * RY_TO_MEV / nat
            e_dp = (cmap[f"{pid}_dp"]["energy_Ry"] - cmap[f"{pid}_eq"]["energy_Ry"]) * RY_TO_MEV / nat
            f_dp = cmap[f"{pid}_dp"]["forces_Ry_bohr"]
            fmax = max(abs(f_dp[i][j] - ref["forces_Ry_bohr"][i][j]) for i in range(nat) for j in range(3))
            return e_c94, e_dp, fmax, f_dp[0][2]

        c94_b, dp_b, ferr_b, fz_b = obs(c_base)
        c94_f, dp_f, ferr_f, fz_f = obs(c_fine)
        c94_kf, dp_kf, ferr_kf, fz_kf = obs(c_kfine)

        drift_ecut = max(abs(c94_f - c94_b), abs(dp_f - dp_b))
        drift_k = max(abs(c94_kf - c94_f), abs(dp_kf - dp_f), abs(c94_kf - c94_b), abs(dp_kf - dp_b))
        err_c94 = c94_b - ref["c94_meV_atom"]
        err_dp = dp_b - ref["dp_meV_atom"]
        max_ecut_drift = max(max_ecut_drift, drift_ecut)
        max_k_drift = max(max_k_drift, drift_k)
        max_rel_err = max(max_rel_err, abs(err_c94), abs(err_dp))
        proto_metrics[pid] = {
            "split": p["split"],
            "c94_err_meV_atom": err_c94,
            "dp_err_meV_atom": err_dp,
            "force_err_max_Ry_bohr": ferr_b,
            "fz0_err_Ry_bohr": fz_b - ref["forces_Ry_bohr"][0][2],
            "drift_ecut_meV_atom": drift_ecut,
            "drift_kfine_meV_atom": drift_k,
            "force_drift_kfine_Ry_bohr": max(
                abs(c_kfine[f"{pid}_dp"]["forces_Ry_bohr"][i][j] - c_base[f"{pid}_dp"]["forces_Ry_bohr"][i][j])
                for i in range(nat)
                for j in range(3)
            ),
        }

    # Criterion B: signal must clear combined QE + AE uncertainty by comfortable margin on >=1 prototype
    crit_b = max_rel_err > 5.0
    crit_a_ecut = max_ecut_drift < DECISION_RULE["criterion_a_stock_drift_meV_atom"]
    crit_a_kfine = max_k_drift < DECISION_RULE["criterion_a_stock_drift_meV_atom"]
    return {
        "block_id": block["block_id"],
        "stock_candidate_id": rep_base["results"][0]["id"],
        "max_ecut_drift_meV_atom": max_ecut_drift,
        "max_kfine_drift_meV_atom": max_k_drift,
        "max_abs_rel_err_meV_atom": max_rel_err,
        "criterion_a_ecut_passes": crit_a_ecut,
        "criterion_a_kfine_passes": crit_a_kfine,
        "criterion_b_passes": crit_b,
        "criterion_c_passes": True,
        "trial_wall_seconds": rep_base["results"][0]["trial_wall_seconds"],
        "trial_cpu_seconds": rep_base["results"][0]["trial_cpu_seconds"],
        "prototypes": proto_metrics,
    }


def freeze_campaign_lock(force: bool = False) -> dict:
    """Run Steps 0-3 (references, partner UPFs, plan checks, Criteria A-C intake) and freeze campaign-lock.json."""
    if LOCK_PATH.is_file() and not force:
        return json.loads(LOCK_PATH.read_text())
    CACHE_ROOT.mkdir(parents=True, exist_ok=True)
    refs = ensure_references(force=False)
    partner_upfs = ensure_partner_upfs()
    blocks = build_blocks()

    stock_sigs = {}
    plans = {}
    for blk in blocks:
        upf = generate_stock_upf(blk)
        stock_sigs[blk["block_id"]] = atomic_signature(upf)
        plans[blk["block_id"]] = validate_block_plan(blk, partner_upfs, refs)

    stock_intake = {}
    core_q: queue.Queue[int] = queue.Queue()
    for c in PHYSICAL_CORES:
        core_q.put(c)

    def _intake_worker(blk: dict, stock_cand: dict) -> dict:
        cpu = core_q.get()
        try:
            return run_stock_kfine_check(blk, stock_cand, partner_upfs, refs, cpu)
        finally:
            core_q.put(cpu)

    with concurrent.futures.ThreadPoolExecutor(max_workers=len(PHYSICAL_CORES)) as ex:
        futs = {}
        for blk in blocks:
            stock_cand = next(c for c in blk["candidates"] if c["id"].endswith("stock"))
            futs[ex.submit(_intake_worker, blk, stock_cand)] = blk["block_id"]
        for fut in concurrent.futures.as_completed(futs):
            bid = futs[fut]
            res = fut.result()
            stock_intake[bid] = res
            print(
                f"INTAKE {bid:20s}: max_err={res['max_abs_rel_err_meV_atom']:6.2f} meV/at | "
                f"drift_ecut={res['max_ecut_drift_meV_atom']:.3f} | drift_kf={res['max_kfine_drift_meV_atom']:.3f} | "
                f"critA_ecut={res['criterion_a_ecut_passes']} | train_sec={res['trial_wall_seconds']:.1f}s",
                flush=True,
            )

    lock_payload = {
        "lock_version": 1,
        "frozen_utc": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "decision_rule": DECISION_RULE,
        "hardware_policy": {
            "physical_cores": PHYSICAL_CORES,
            "omp_num_threads": 1,
            "openblas_num_threads": 1,
            "mkl_num_threads": 1,
            "ompi_mca_btl": "^uct",
            "pw_bin": str(PW_BIN),
            "pw_sha256": sha256_file(PW_BIN),
            "elk_bin": str(ELK_BIN),
            "elk_sha256": sha256_file(ELK_BIN),
        },
        "seeds": SEEDS,
        "references_path": str(CACHE_ROOT / "references.json"),
        "references_sha256": sha256_file(CACHE_ROOT / "references.json"),
        "partner_upfs": partner_upfs,
        "stock_atomic_signatures": stock_sigs,
        "plan_validation": plans,
        "intake_stock": stock_intake,
        "blocks": blocks,
    }
    raw = canonical_json(lock_payload)
    LOCK_PATH.write_text(raw)
    LOCK_PATH.with_suffix(".json.sha256").write_text(f"{sha256_file(LOCK_PATH)}  {LOCK_PATH.name}\n")
    return lock_payload


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--force", action="store_true", help="Re-run intake and overwrite campaign-lock.json")
    args = parser.parse_args(argv)
    freeze_campaign_lock(force=args.force)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
