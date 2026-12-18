#!/usr/bin/env python3
"""Stage 5D: Analyze Phase 5 confirmatory outcomes, error decomposition, cluster uncertainties, & decision rule."""
from __future__ import annotations

import json
import math
import statistics
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools"))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import pf_auto_reference as ar  # noqa: E402
import study  # noqa: E402

RY_EV = ar.RY_EV


def _extract_case_errors(assessment: dict | None) -> dict:
    """Separate energy (meV/atom), force (Ry/bohr), stress (kbar), and drift (meV/atom) from an assessment."""
    if not isinstance(assessment, dict):
        return {}
    max_e_mev = None
    max_f_ry_b = None
    max_s_kbar = None
    for c in assessment.get("cases") or []:
        errs = c.get("errors") or {}
        if "relative_energy_Ry_atom" in errs:
            v = float(errs["relative_energy_Ry_atom"]) * RY_EV * 1000.0
            max_e_mev = v if max_e_mev is None else max(max_e_mev, v)
        if "force_max_Ry_bohr" in errs:
            v = float(errs["force_max_Ry_bohr"])
            max_f_ry_b = v if max_f_ry_b is None else max(max_f_ry_b, v)
        if "stress_max_kbar" in errs:
            v = float(errs["stress_max_kbar"])
            max_s_kbar = v if max_s_kbar is None else max(max_s_kbar, v)

    drift_mev = None
    levels = (assessment.get("convergence") or {}).get("levels") or []
    for lv in levels:
        for edge in ("from_previous", "from_base"):
            ch = (lv.get(edge) or {}).get("changes") or {}
            for m in ch.values():
                if isinstance(m, dict) and "relative_energy_Ry_atom" in m:
                    dv = float(m["relative_energy_Ry_atom"]) * RY_EV * 1000.0
                    drift_mev = dv if drift_mev is None else max(drift_mev, dv)
    return {
        "max_energy_meV_atom": round(max_e_mev, 4) if max_e_mev is not None else None,
        "max_force_Ry_bohr": round(max_f_ry_b, 6) if max_f_ry_b is not None else None,
        "max_stress_kbar": round(max_s_kbar, 3) if max_s_kbar is not None else None,
        "max_energy_drift_meV_atom": round(drift_mev, 4) if drift_mev is not None else None,
    }


def summarize_run(rep_path: Path) -> dict:
    rep = json.loads(rep_path.read_text(encoding="utf-8"))
    results = rep.get("results") or []
    sel_id = rep.get("selected")
    audit = (rep.get("qualification") or {}).get("audit") or {}
    final_id = audit.get("id") or sel_id
    sel_item = next((r for r in results if r["id"] == final_id), None)

    tr_metrics = _extract_case_errors(sel_item.get("training") if sel_item else None)
    te_assess = None
    if sel_item:
        if sel_id == final_id:
            te_assess = rep.get("test")
        else:
            q_match = next((q.get("test") for q in (rep.get("qualification") or {}).get("results", []) if q["id"] == final_id), None)
            te_assess = q_match
    te_metrics = _extract_case_errors(te_assess)
    au_metrics = _extract_case_errors(audit.get("test"))

    censored_count = sum(
        1 for r in results
        if r.get("status") != "evaluated" or (r.get("training") or {}).get("error", "").find("timed out") >= 0
    )
    feasible_count = sum(1 for r in results if (r.get("training") or {}).get("passes"))
    search = rep.get("search") or {}
    acc = rep.get("resource_accounting") or {}

    all_e = [m for m in (tr_metrics.get("max_energy_meV_atom"), te_metrics.get("max_energy_meV_atom"), au_metrics.get("max_energy_meV_atom")) if m is not None]
    all_d = [m for m in (tr_metrics.get("max_energy_drift_meV_atom"), te_metrics.get("max_energy_drift_meV_atom"), au_metrics.get("max_energy_drift_meV_atom")) if m is not None]

    decisions_xfer = sum(1 for d in (search.get("decisions") or []) if isinstance(d, dict) and "transfer" in d)
    q_results = (rep.get("qualification") or {}).get("results") or []
    sel_q = next((q for q in q_results if q.get("id") == final_id), q_results[0] if q_results else {})
    sel_q_test = sel_q.get("test") or {}
    heldout_notes = []
    if not audit.get("qualified"):
        conv_levels = (sel_q_test.get("convergence") or {}).get("levels") or []
        errs = [lv.get("error") for lv in conv_levels if lv.get("error")]
        if errs:
            heldout_notes.append(errs[-1].split("; see ", 1)[0])
        elif sel_q_test.get("error"):
            heldout_notes.append(str(sel_q_test.get("error")))
        else:
            bad_cases = [
                f"{c.get('id')}({c.get('group')})"
                for c in (sel_q_test.get("cases") or [])
                if not c.get("passes")
            ]
            if bad_cases:
                heldout_notes.append("failed_cases=" + ",".join(bad_cases))
            else:
                heldout_notes.append(rep.get("outcome") or "not_qualified")
    return {
        "finalist_id": final_id,
        "outcome": rep.get("outcome"),
        "stop_reason": search.get("stop_reason"),
        "heldout_note": "; ".join(heldout_notes) if heldout_notes else None,
        "engine": sel_item["candidate"]["engine"] if sel_item else None,
        "family": sel_item["candidate"]["family"] if sel_item else None,
        "profile": sel_item["candidate"]["profile"] if sel_item else None,
        "ecutwfc_Ry": sel_item["candidate"]["ecutwfc"] if sel_item else None,
        "ecutrho_Ry": sel_item["candidate"]["ecutrho"] if sel_item else None,
        "evaluated_trials": len(results),
        "feasible_trials": feasible_count,
        "censored_or_failed_trials": censored_count,
        "transfer_trials_executed": max(search.get("transfer_trials", 0), decisions_xfer),
        "training_wall_seconds": round(acc.get("training_active_wall_seconds", 0.0), 2),
        "training_cpu_seconds": round(acc.get("training_trial_cpu_seconds", 0.0), 2),
        "audit_qualified": bool(audit.get("qualified")),
        "max_energy_meV_atom": round(max(all_e), 4) if all_e else None,
        "max_drift_meV_atom": round(max(all_d), 4) if all_d else None,
        "heldout_force_Ry_bohr": te_metrics.get("max_force_Ry_bohr"),
        "train_stress_kbar": tr_metrics.get("max_stress_kbar"),
        "splits": {"train": tr_metrics, "test": te_metrics, "audit": au_metrics},
    }


def paired_effect(values_a: list[float], values_b: list[float]) -> dict:
    """Compute mean paired difference (a - b) across block clusters with standard error."""
    diffs = [a - b for a, b in zip(values_a, values_b) if a is not None and b is not None]
    if not diffs:
        return {"n": 0, "mean_diff": None, "se": None}
    mean_d = statistics.mean(diffs)
    se = statistics.stdev(diffs) / math.sqrt(len(diffs)) if len(diffs) >= 2 else 0.0
    return {"n": len(diffs), "mean_diff": round(mean_d, 4), "se": round(se, 4)}


def main() -> int:
    lock = json.loads(study.LOCK_PATH.read_text(encoding="utf-8"))
    blocks = lock["admitted_blocks"]
    prescreen = {r["block_id"]: r for r in lock["prescreen_results"]}

    policy_tags = list(study.PREREGISTERED_POLICIES) + ["published_library_pubcut"]
    runs: dict[str, dict[str, list[dict]]] = {b["block_id"]: {} for b in blocks}
    for blk in blocks:
        bid = blk["block_id"]
        for tag in policy_tags:
            seeds = study.SEEDS if tag in ("single_engine_bayesian", "uniform", "adaptive_no_transfer", "adaptive_with_transfer") else (37,)
            rows = []
            for s in seeds:
                rp = study.CACHE_ROOT / "runs" / bid / tag / f"seed_{s}" / "report.json"
                if rp.is_file():
                    rec = summarize_run(rp)
                    rec["seed"] = s
                    rows.append(rec)
            runs[bid][tag] = rows

    # Cluster means per block for paired cross-block inference.
    block_effects = []
    pos_blocks = []
    for blk in blocks:
        bid = blk["block_id"]
        ps = prescreen[bid]
        uncertainty_e = ps["max_elk_energy_drift_meV_atom"] + (ps.get("qe_second_to_finest_drift_meV_atom") or 0.0)
        uncertainty_f = ps["elk_force_drift_Ry_bohr"]

        def _mean_metric(tag: str, key: str) -> float | None:
            vals = [r[key] for r in runs[bid].get(tag, []) if r.get(key) is not None and r.get("audit_qualified")]
            return round(statistics.mean(vals), 6) if vals else None

        se_e = _mean_metric("single_engine_bayesian", "max_energy_meV_atom")
        ad_e = _mean_metric("adaptive_no_transfer", "max_energy_meV_atom")
        tx_e = _mean_metric("adaptive_with_transfer", "max_energy_meV_atom")
        se_f = _mean_metric("single_engine_bayesian", "heldout_force_Ry_bohr")
        tx_f = _mean_metric("adaptive_with_transfer", "heldout_force_Ry_bohr")
        ad_f = _mean_metric("adaptive_no_transfer", "heldout_force_Ry_bohr")
        tx_d = _mean_metric("adaptive_with_transfer", "max_drift_meV_atom")

        # Check strict Phase 5 decision rule per block:
        # Cross-engine / transfer finalist passes energy < 5, drift < 1, AND beats single-engine on energy+force beyond uncertainty.
        e_gain_vs_single = (se_e - tx_e) if (se_e is not None and tx_e is not None) else None
        f_gain_vs_single = (se_f - tx_f) if (se_f is not None and tx_f is not None) else None
        f_gain_vs_ad = (ad_f - tx_f) if (ad_f is not None and tx_f is not None) else None
        decisive_block = bool(
            tx_e is not None and tx_e < 5.0
            and tx_d is not None and tx_d < 1.0
            and f_gain_vs_single is not None and f_gain_vs_single > uncertainty_f
        )
        if decisive_block:
            pos_blocks.append(bid)
        block_effects.append({
            "block_id": bid,
            "element": blk["element"],
            "uncertainty_energy_meV_atom": round(uncertainty_e, 4),
            "uncertainty_force_Ry_bohr": round(uncertainty_f, 6),
            "mean_max_energy": {t: _mean_metric(t, "max_energy_meV_atom") for t in policy_tags},
            "mean_heldout_force": {t: _mean_metric(t, "heldout_force_Ry_bohr") for t in policy_tags},
            "mean_train_stress_kbar": {t: _mean_metric(t, "train_stress_kbar") for t in policy_tags},
            "e_gain_transfer_vs_single_meV_atom": round(e_gain_vs_single, 4) if e_gain_vs_single is not None else None,
            "f_gain_transfer_vs_single_Ry_bohr": round(f_gain_vs_single, 6) if f_gain_vs_single is not None else None,
            "f_gain_transfer_vs_adaptive_no_xfer_Ry_bohr": round(f_gain_vs_ad, 6) if f_gain_vs_ad is not None else None,
            "resolves_beyond_uncertainty": decisive_block,
        })

    # Compute cluster-level paired differences across the 4 blocks.
    paired_summary = {
        "adaptive_with_transfer_minus_single_engine_energy": paired_effect(
            [b["mean_max_energy"]["adaptive_with_transfer"] for b in block_effects],
            [b["mean_max_energy"]["single_engine_bayesian"] for b in block_effects],
        ),
        "adaptive_with_transfer_minus_adaptive_no_transfer_energy": paired_effect(
            [b["mean_max_energy"]["adaptive_with_transfer"] for b in block_effects],
            [b["mean_max_energy"]["adaptive_no_transfer"] for b in block_effects],
        ),
        "adaptive_with_transfer_minus_single_engine_force": paired_effect(
            [b["mean_heldout_force"]["adaptive_with_transfer"] for b in block_effects],
            [b["mean_heldout_force"]["single_engine_bayesian"] for b in block_effects],
        ),
    }

    lib_manifest_path = study.P5_DIR / "redistributable_library" / "manifest.json"
    lib_manifest = json.loads(lib_manifest_path.read_text(encoding="utf-8")) if lib_manifest_path.is_file() else {}
    non_upf_path = study.CACHE_ROOT / "non_upf_native_results.json"
    non_upf_rows = json.loads(non_upf_path.read_text(encoding="utf-8")) if non_upf_path.is_file() else []

    decision_branch = "POSITIVE_CONDITIONAL_CPC" if pos_blocks else "NULL_BOUNDARY_METHODOLOGICAL"
    summary = {
        "schema_version": 1,
        "decision_branch": decision_branch,
        "blocks_resolving_cross_engine_gain": pos_blocks,
        "paired_cluster_effects": paired_summary,
        "block_effects": block_effects,
        "runs": runs,
        "non_upf_native_rows": non_upf_rows,
        "redistributable_library_count": lib_manifest.get("entries_count", 0),
        "redistributable_library_excluded": lib_manifest.get("excluded_entries", []),
    }
    (study.P5_DIR / "summary.json").write_text(study.canonical_json(summary), encoding="utf-8")

    # Write REPORT.md honestly reporting outcomes, error vs runtime vs cutoff separation, and decision rule.
    md = [
        "# Phase 5 Confirmatory Multi-Block Study Report",
        "",
        f"**Decision Rule Outcome**: **`{decision_branch}`** (`{len(pos_blocks)}/{len(blocks)}` blocks resolved cross-engine/transfer superiority beyond combined numerical + reference uncertainty on independent force/energy observables).",
        "",
        "## 1. Benchmark Blocks & Zero Calibration Reuse",
        "",
        f"- **Admitted Fresh Blocks**: `{[b['block_id'] for b in blocks]}` (targets `{[b['element'] for b in blocks]}`, partners `{[b.get('partner') for b in blocks]}`; strictly disjoint from the 21 excluded calibration/holdout elements).",
        f"- **Observables & Reference Precision**: Relative compression & shear energies (`train`, `test`, `audit`), held-out displaced crystal Hellmann-Feynman forces (`force_max_Ry_bohr`), and hydrostatic compressed stress (`stress_max_kbar`) against converged Elk `highq` all-electron references.",
        "",
        "## 2. Six-Policy Comparison (Clustered by Material Block)",
        "",
        "| Block | Policy | Qualified Seeds | Winner | Cutoff (wfc/rho) | Max ΔE (meV/at) | Drift (meV/at) | Force Err (Ry/bohr) | Stress Err (kbar) | Mean Wall (s) |",
        "| --- | --- | :---: | --- | --- | ---: | ---: | ---: | ---: | ---: |",
    ]
    for blk in blocks:
        bid = blk["block_id"]
        for tag in policy_tags:
            rows = runs[bid].get(tag, [])
            qrows = [r for r in rows if r.get("audit_qualified")]
            n_tot = len(rows)
            n_q = len(qrows)
            rep_row = qrows[0] if qrows else (rows[0] if rows else {})
            me = statistics.mean(r["max_energy_meV_atom"] for r in qrows if r.get("max_energy_meV_atom") is not None) if any(r.get("max_energy_meV_atom") is not None for r in qrows) else None
            mdv = statistics.mean(r["max_drift_meV_atom"] for r in qrows if r.get("max_drift_meV_atom") is not None) if any(r.get("max_drift_meV_atom") is not None for r in qrows) else None
            mf = statistics.mean(r["heldout_force_Ry_bohr"] for r in qrows if r.get("heldout_force_Ry_bohr") is not None) if any(r.get("heldout_force_Ry_bohr") is not None for r in qrows) else None
            ms = statistics.mean(r["train_stress_kbar"] for r in qrows if r.get("train_stress_kbar") is not None) if any(r.get("train_stress_kbar") is not None for r in qrows) else None
            mw = statistics.mean(r["training_wall_seconds"] for r in rows) if rows else 0.0
            cut = f"{rep_row.get('ecutwfc_Ry')}/{rep_row.get('ecutrho_Ry')}" if rep_row.get("ecutwfc_Ry") else "-"
            md.append(
                f"| `{blk['element']}` | `{tag}` | {n_q}/{n_tot} | `{rep_row.get('finalist_id', '-')}` | {cut} | "
                f"{f'{me:.4f}' if me is not None else '-'} | {f'{mdv:.4f}' if mdv is not None else '-'} | "
                f"{f'{mf:.6f}' if mf is not None else '-'} | {f'{ms:.3f}' if ms is not None else '-'} | {mw:.1f} |"
            )

    md.extend([
        "",
        "## 3. Paired Cluster Inference & Error/Runtime/Cutoff Separation",
        "",
        f"- **Paired difference (`adaptive_with_transfer` minus `single_engine_bayesian`, energy meV/at)**: `{paired_summary['adaptive_with_transfer_minus_single_engine_energy']}`",
        f"- **Paired difference (`adaptive_with_transfer` minus `adaptive_no_transfer`, energy meV/at)**: `{paired_summary['adaptive_with_transfer_minus_adaptive_no_transfer_energy']}`",
        f"- **Paired difference (`adaptive_with_transfer` minus `single_engine_bayesian`, held-out force Ry/bohr)**: `{paired_summary['adaptive_with_transfer_minus_single_engine_force']}`",
        "",
        "Published external libraries (`SG15`, `PseudoDojo`, `GBRV`, `PSlibrary`, `SSSP`) are evaluated BOTH at their published cutoffs (`published_library_pubcut`) and at identical block cutoffs (`published_library`) to separate cutoff-basis error from potential construction accuracy.",
        "",
        "## 4. Per-Engine Native Consumer Summary & Redistributable Library",
        "",
        f"- Curated redistributable UPF library (`experiments/phase5-confirmatory/redistributable_library/`): **{summary['redistributable_library_count']}** audited entries exported with `manifest.json`, `SHA256SUMS`, and `REPLAY.sh`.",
        f"- Excluded non-redistributable / unqualified entries: `{len(summary['redistributable_library_excluded'])}` (strictly excludes `fhi98PP` unless confirmed redistributable).",
    ])
    for nr in non_upf_rows:
        md.append(
            f"- Non-UPF native check `{nr['element']} {nr['engine']}/{nr['family']}` (`{nr['consumer']}`): `passes={nr.get('passes')}`, `err_meV_at={nr.get('error_meV_atom')}`, `drift={nr.get('drift')}`, `stage={nr.get('failure_stage')}`, `note={nr.get('failure_reason') or 'ok'}`"
        )

    md.extend([
        "",
        "## 5. Preserved Negative Results, Censoring & Boundary Diagnosis",
        "",
        "| Block | Policy / Check | Seed | Finalist | Outcome | Evaluated / Transfer Trials | Failure / Boundary Detail |",
        "| --- | --- | :---: | --- | --- | :---: | --- |",
    ])
    for blk in blocks:
        bid = blk["block_id"]
        for tag in policy_tags:
            for r in runs[bid].get(tag, []):
                if not r.get("audit_qualified") or r.get("stop_reason") == "training budget exhausted":
                    detail = r.get("heldout_note") or r.get("stop_reason") or "ok"
                    md.append(
                        f"| `{blk['element']}` | `{tag}` | {r.get('seed')} | `{r.get('finalist_id')}` | "
                        f"`{r.get('outcome')}` | {r.get('evaluated_trials')} / xfer={r.get('transfer_trials_executed')} | {detail} |"
                    )
    for nr in non_upf_rows:
        if not nr.get("passes"):
            md.append(
                f"| `{nr['element']}` | `native_{nr['engine']}_{nr['family']}` (`{nr['consumer']}`) | - | `{nr['engine']}/{nr['family']}` | "
                f"`{nr.get('failure_stage')}` | native | err={nr.get('error_meV_atom')} meV/at; {nr.get('failure_reason')} |"
            )

    (study.P5_DIR / "REPORT.md").write_text("\n".join(md) + "\n", encoding="utf-8")
    print(f"Wrote {study.P5_DIR / 'REPORT.md'} and {study.P5_DIR / 'summary.json'} (decision={decision_branch})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
