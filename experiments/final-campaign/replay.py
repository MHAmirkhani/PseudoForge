"""Pure offline deterministic replay and frozen Decision Rule evaluator."""
from __future__ import annotations

import argparse
import json
import math
from pathlib import Path

from study import CACHE_ROOT, DECISION_RULE, LOCK_PATH, RY_TO_MEV, canonical_json, sha256_file


def _case_map(assessment: dict) -> dict[str, dict]:
    return {c["id"]: c["measurements"][0] for c in assessment["cases"]}


def _extract_metrics(block: dict, assessment_base: dict, assessment_fine: dict | None, assessment_kfine: dict | None, refs: dict, split_filter: str | None = None) -> dict:
    c_base = _case_map(assessment_base)
    c_fine = _case_map(assessment_fine) if assessment_fine is not None else c_base
    c_kfine = _case_map(assessment_kfine) if assessment_kfine is not None else c_fine

    out = {}
    for p in block["prototypes"]:
        if split_filter is not None and p["split"] != split_filter:
            continue
        pid = p["id"]
        if f"{pid}_eq" not in c_base:
            raise ValueError(f"Missing recorded base measurement for {pid}")
        nat = len(p["p1"]) + len(p["p2_eq"])
        ref = refs["prototypes"][pid]

        def obs(cmap: dict[str, dict]) -> tuple[float, float, float, float]:
            c94 = (cmap[f"{pid}_c94"]["energy_Ry"] - cmap[f"{pid}_eq"]["energy_Ry"]) * RY_TO_MEV / nat
            dp = (cmap[f"{pid}_dp"]["energy_Ry"] - cmap[f"{pid}_eq"]["energy_Ry"]) * RY_TO_MEV / nat
            forces = cmap[f"{pid}_dp"]["forces_Ry_bohr"]
            f_err_max = max(abs(forces[i][j] - ref["forces_Ry_bohr"][i][j]) for i in range(nat) for j in range(3))
            return c94, dp, f_err_max, forces[0][2]

        c94_b, dp_b, ferr_b, fz_b = obs(c_base)
        c94_f, dp_f, ferr_f, fz_f = obs(c_fine)
        c94_kf, dp_kf, ferr_kf, fz_kf = obs(c_kfine)

        drift_ecut = max(abs(c94_f - c94_b), abs(dp_f - dp_b))
        drift_total = max(
            drift_ecut,
            abs(c94_kf - c94_f),
            abs(dp_kf - dp_f),
            abs(c94_kf - c94_b),
            abs(dp_kf - dp_b),
        )
        drift_force_qe = max(
            max(abs(c_kfine[f"{pid}_dp"]["forces_Ry_bohr"][i][j] - c_base[f"{pid}_dp"]["forces_Ry_bohr"][i][j]) for i in range(nat) for j in range(3)),
            max(abs(c_fine[f"{pid}_dp"]["forces_Ry_bohr"][i][j] - c_base[f"{pid}_dp"]["forces_Ry_bohr"][i][j]) for i in range(nat) for j in range(3)),
        )
        err_c94 = c94_b - ref["c94_meV_atom"]
        err_dp = dp_b - ref["dp_meV_atom"]
        out[pid] = {
            "split": p["split"],
            "c94_qe_meV_atom": c94_b,
            "c94_ref_meV_atom": ref["c94_meV_atom"],
            "c94_err_meV_atom": err_c94,
            "dp_qe_meV_atom": dp_b,
            "dp_ref_meV_atom": ref["dp_meV_atom"],
            "dp_err_meV_atom": err_dp,
            "max_rel_err_meV_atom": max(abs(err_c94), abs(err_dp)),
            "drift_ecut_meV_atom": drift_ecut,
            "drift_total_meV_atom": drift_total,
            "force_err_max_Ry_bohr": ferr_b,
            "fz0_qe_Ry_bohr": fz_b,
            "fz0_ref_Ry_bohr": ref["forces_Ry_bohr"][0][2],
            "fz0_err_Ry_bohr": fz_b - ref["forces_Ry_bohr"][0][2],
            "drift_force_qe_Ry_bohr": drift_force_qe,
            "ref_c94_unc_meV_atom": ref["c94_uncertainty_meV_atom"],
            "ref_dp_unc_meV_atom": ref["dp_uncertainty_meV_atom"],
            "ref_force_unc_Ry_bohr": ref["force_uncertainty_Ry_bohr"],
        }
    return out


def evaluate_decision_rule(
    block: dict,
    stock_test_metrics: dict[str, dict],
    policy_test_metrics: dict[str, dict],
    rule: dict = DECISION_RULE,
) -> dict:
    """Mechanically evaluate the frozen 3-part positive CPC / negative pivot decision rule on ONE run."""
    thr = rule["positive_cpc_thresholds"]
    max_rel_err = max(m["max_rel_err_meV_atom"] for m in policy_test_metrics.values())
    max_drift = max(m["drift_total_meV_atom"] for m in policy_test_metrics.values())
    max_ecut_drift = max(m["drift_ecut_meV_atom"] for m in policy_test_metrics.values())

    force_checks = {}
    any_force_resolved = False
    for pid, pm in policy_test_metrics.items():
        sm = stock_test_metrics[pid]
        drift_f = max(pm["drift_force_qe_Ry_bohr"], sm["drift_force_qe_Ry_bohr"])
        comb_f_unc = math.sqrt(drift_f * drift_f + pm["ref_force_unc_Ry_bohr"] ** 2)
        impr = sm["force_err_max_Ry_bohr"] - pm["force_err_max_Ry_bohr"]
        resolved = bool(impr > comb_f_unc and pm["force_err_max_Ry_bohr"] < sm["force_err_max_Ry_bohr"])
        if resolved:
            any_force_resolved = True
        force_checks[pid] = {
            "stock_force_err_Ry_bohr": sm["force_err_max_Ry_bohr"],
            "policy_force_err_Ry_bohr": pm["force_err_max_Ry_bohr"],
            "force_improvement_Ry_bohr": impr,
            "combined_force_uncertainty_Ry_bohr": comb_f_unc,
            "resolved": resolved,
        }

    cond_rel_err = bool(max_rel_err < thr["max_relative_energy_error_meV_atom"])
    cond_drift = bool(max_drift < thr["max_numerical_drift_meV_atom"])
    cond_force = bool(any_force_resolved) if thr["require_resolved_force_observable"] else True
    passes_all = cond_rel_err and cond_drift and cond_force
    return {
        "block_id": block["block_id"],
        "max_relative_energy_error_meV_atom": max_rel_err,
        "max_numerical_drift_meV_atom": max_drift,
        "max_ecut_only_drift_meV_atom": max_ecut_drift,
        "cond_rel_energy_passes": cond_rel_err,
        "cond_drift_passes": cond_drift,
        "cond_force_resolved_passes": cond_force,
        "passes_all_three": passes_all,
        "force_observables": force_checks,
        "prototypes": policy_test_metrics,
    }


def replay_campaign(cache_root: Path | None = None) -> dict:
    """Replay all runs deterministically from archived raw JSON outputs and references."""
    root = cache_root or CACHE_ROOT
    lock = json.loads((root / "campaign-lock.json").read_text())
    refs = json.loads((root / "references.json").read_text())
    if sha256_file(root / "references.json") != lock["references_sha256"]:
        raise ValueError("references.json SHA-256 does not match frozen campaign-lock.json")

    runs_dir = root / "runs"
    rule = lock["decision_rule"]
    blocks_by_id = {b["block_id"]: b for b in lock["blocks"]}

    records = []
    block_policy_summary = {}

    for blk in lock["blocks"]:
        bid = blk["block_id"]
        intake_rep_path = root / "intake" / bid / "design_base_fine" / "report.json"
        intake_kf_path = root / "intake" / bid / "design_kfine" / "report.json"
        if not intake_rep_path.is_file() or not intake_kf_path.is_file():
            raise ValueError(f"{bid}: missing stock cutoff or k-mesh report")
        rep_s = json.loads(intake_rep_path.read_text())
        rep_kf = json.loads(intake_kf_path.read_text())
        stock_tr = rep_s["results"][0]["training"]
        stock_te = rep_s["test"]
        stock_fine_tr = stock_tr["convergence"]["levels"][0]["assessment"]
        stock_fine_te = stock_te["convergence"]["levels"][0]["assessment"]
        stock_kf_merged = {"cases": rep_kf["results"][0]["training"]["cases"] + (rep_kf.get("test") or {}).get("cases", [])}
        stock_test = _extract_metrics(
            blk,
            stock_te,
            stock_fine_te,
            stock_kf_merged,
            refs,
            split_filter="test",
        )
        stock_train = _extract_metrics(
            blk,
            stock_tr,
            stock_fine_tr,
            stock_kf_merged,
            refs,
            split_filter="train",
        )
        stock_rule = evaluate_decision_rule(blk, stock_test, stock_test, rule)

        b_sum = {"stock": {"train": stock_train, "decision": stock_rule}, "policies": {}}

        for policy in ("uniform", "bayesian", "donor"):
            seed_runs = []
            for seed in lock["seeds"]:
                rdir = runs_dir / bid / policy / f"seed_{seed}"
                rpath = rdir / "report.json"
                kfpath = rdir / "fine_confirmation.json"
                if not rpath.is_file():
                    raise ValueError(f"{bid}/{policy}/seed_{seed}: missing frozen run")
                rep = json.loads(rpath.read_text())
                if rep.get("checkpoint") and rep["checkpoint"].get("phase") != "complete":
                    raise ValueError(f"{bid}/{policy}/seed_{seed}: campaign run is incomplete")
                sel_id = rep.get("selected")
                kf_assessment = json.loads(kfpath.read_text()) if kfpath.is_file() else None
                if sel_id is None:
                    cpu_s, core_h = _resource_usage(rep)
                    records.append({
                        "block_id": bid,
                        "policy": policy,
                        "seed": seed,
                        "selected_candidate_id": None,
                        "selected_options": None,
                        "trials_completed": len(rep["results"]),
                        "training_cpu_seconds": cpu_s,
                        "training_core_hours": core_h,
                        "train_metrics": {},
                        "test_metrics": {},
                        "decision": _empty_decision(bid),
                        "donor_plan": json.loads((rdir / "donor_plan.json").read_text()) if (rdir / "donor_plan.json").is_file() else None,
                    })
                    seed_runs.append(records[-1])
                    continue
                res_entry = next(r for r in rep["results"] if r["id"] == sel_id)
                tr_base = res_entry["training"]
                tr_fine = tr_base["convergence"]["levels"][0]["assessment"]
                te_base = rep.get("test") or {}
                if "convergence" in te_base and te_base.get("cases") and kf_assessment is None:
                    raise ValueError(f"{bid}/{policy}/seed_{seed}: missing dense-mesh confirmation")
                train_m = _extract_metrics(blk, tr_base, tr_fine, kf_assessment, refs, split_filter="train")
                if "convergence" in te_base and te_base.get("cases"):
                    te_fine = te_base["convergence"]["levels"][0]["assessment"]
                    test_m = _extract_metrics(blk, te_base, te_fine, kf_assessment, refs, split_filter="test")
                    dec = evaluate_decision_rule(blk, stock_test, test_m, rule)
                else:
                    test_m = {}
                    dec = _empty_decision(bid, test_error=te_base.get("error"))
                donor_meta = json.loads((rdir / "donor_plan.json").read_text()) if (rdir / "donor_plan.json").is_file() else None

                cpu_s, core_h = _resource_usage(rep)
                rec = {
                    "block_id": bid,
                    "policy": policy,
                    "seed": seed,
                    "selected_candidate_id": sel_id,
                    "selected_options": res_entry["candidate"]["options"],
                    "trials_completed": len(rep["results"]),
                    "training_cpu_seconds": cpu_s,
                    "training_core_hours": core_h,
                    "train_metrics": train_m,
                    "test_metrics": test_m,
                    "decision": dec,
                    "donor_plan": donor_meta,
                }
                records.append(rec)
                seed_runs.append(rec)
            if seed_runs:
                pass_count = sum(1 for sr in seed_runs if sr["decision"]["passes_all_three"])
                valid_errs = [sr["decision"]["max_relative_energy_error_meV_atom"] for sr in seed_runs if sr["decision"]["max_relative_energy_error_meV_atom"] is not None]
                valid_drifts = [sr["decision"]["max_numerical_drift_meV_atom"] for sr in seed_runs if sr["decision"]["max_numerical_drift_meV_atom"] is not None]
                mean_err = sum(valid_errs) / len(valid_errs) if valid_errs else None
                mean_drift = sum(valid_drifts) / len(valid_drifts) if valid_drifts else None
                b_sum["policies"][policy] = {
                    "n_seeds": len(seed_runs),
                    "passes_all_three_count": pass_count,
                    "all_seeds_pass": pass_count == len(seed_runs),
                    "majority_seeds_pass": pass_count >= (len(seed_runs) // 2 + 1),
                    "mean_max_rel_err_meV_atom": mean_err,
                    "mean_max_drift_meV_atom": mean_drift,
                    "runs": seed_runs,
                }
        block_policy_summary[bid] = b_sum

    qualifying_blocks = sorted(
        bid
        for bid, b_sum in block_policy_summary.items()
        if any(pinfo["majority_seeds_pass"] for pinfo in b_sum["policies"].values())
    )
    verdict = (
        "positive_cpc"
        if len(qualifying_blocks) >= rule["positive_cpc_thresholds"]["min_qualifying_blocks"]
        else "negative_pivot"
    )
    summary = {
        "schema_version": 1,
        "verdict": verdict,
        "qualifying_blocks": qualifying_blocks,
        "decision_rule": rule,
        "blocks": block_policy_summary,
        "runs_count": len(records),
    }
    out_path = root / "replay-summary.json"
    out_path.write_text(canonical_json(summary))
    return summary


def _empty_decision(block_id: str, test_error: str | None = None) -> dict:
    """Return a standardized non-passing decision payload when no valid test evaluation exists."""
    payload = {
        "block_id": block_id,
        "max_relative_energy_error_meV_atom": None,
        "max_numerical_drift_meV_atom": None,
        "max_ecut_only_drift_meV_atom": None,
        "cond_rel_energy_passes": False,
        "cond_drift_passes": False,
        "cond_force_resolved_passes": False,
        "passes_all_three": False,
        "force_observables": {},
        "prototypes": {},
    }
    if test_error:
        payload["test_error"] = test_error
    return payload


def _resource_usage(rep: dict) -> tuple[float, float]:
    """Extract training CPU seconds and elapsed core-hours across schema variants."""
    ra = rep.get("resource_accounting") or {}
    cpu_s = float(ra.get("training_trial_cpu_seconds", ra.get("training_cpu_seconds", 0.0)))
    core_h = float(ra.get("training_elapsed_core_hours", ra.get("training_core_hours", cpu_s / 3600.0)))
    return cpu_s, core_h


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cache-root", type=Path, default=CACHE_ROOT)
    args = parser.parse_args(argv)
    summary = replay_campaign(args.cache_root)
    print(f"REPLAY VERDICT: {summary['verdict']} | qualifying_blocks={summary['qualifying_blocks']} | runs={summary['runs_count']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
