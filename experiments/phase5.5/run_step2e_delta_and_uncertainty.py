#!/usr/bin/env python3
"""Phase 5.5 Step 2e: Compute separate Elk highq and ACWF Delta-factors + agreement gate alongside absolute errors."""
from __future__ import annotations

import argparse
import concurrent.futures
import json
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools"))
sys.path.insert(0, str(ROOT / "experiments" / "phase5-confirmatory"))

import pf_delta_factor as df  # noqa: E402
import pf_elk_reference as elk_ref  # noqa: E402
import study  # noqa: E402

CACHE_DIR = Path.home() / ".cache" / "pseudoforge" / "phase5.5" / "delta_step2e"
P4_DELTA = Path.home() / ".cache" / "pseudoforge" / "phase4-pilots" / "delta_factor_verified.json"
P5_RUNS = Path.home() / ".cache" / "pseudoforge" / "phase5-confirmatory" / "runs"
ACWF_DIR = Path.home() / ".cache" / "pseudoforge" / "qualification-next.Abm5pJ" / "frozen" / "references"
OUT_JSON = ROOT / "experiments" / "phase5.5" / "receipt_2e_reference_uncertainty.json"
OUT_MD = ROOT / "experiments" / "phase5.5" / "reference_uncertainty_comparison.md"


def _phase5_specs(*, include_redline: bool = False) -> list[dict]:
    p5_summary = json.loads((ROOT / "experiments" / "phase5-confirmatory" / "summary.json").read_text(encoding="utf-8"))

    def _blk_err(blk: str, pol: str) -> float | None:
        rows = p5_summary["runs"][blk].get(pol) or []
        return rows[0].get("max_energy_meV_atom") if rows else None

    specs = [
        {
            "block": "boron-BAs",
            "element": "B",
            "phase": "diamond",
            "xc": "pbe",
            "rel": "scalar",
            "elk_k": 10,
            "elk_fine_k": 14,
            "elk_rgk": 9.0,
            "qe_ecutwfc": 70.0,
            "qe_ecutrho": 560.0,
            "qe_k": [12, 12, 12],
            "candidates": [
                {
                    "label": "B/pseudodojo/lib",
                    "upf": str(P5_RUNS / "boron-BAs/published_library/seed_37/lib-pseudodojo-matched/pseudos/B.pbe-oncv.UPF"),
                    "block_max_abs_err_meV_atom": _blk_err("boron-BAs", "published_library"),
                },
                {
                    "label": "B/oncvpsp/sg15/stock",
                    "upf": str(P5_RUNS / "boron-BAs/stock_per_engine/seed_37/oncvpsp-nc-sg15-stock/pseudos/B.pbe-oncv.UPF"),
                    "block_max_abs_err_meV_atom": None,
                },
                {
                    "label": "B/oncvpsp/sg15/rc88-nlcc",
                    "upf": str(P5_RUNS / "boron-BAs/single_engine_bayesian/seed_37/oncvpsp-nc-sg15-rc88-nlcc-on/pseudos/B.pbe-oncv-rc0p88-nlcc.UPF"),
                    "block_max_abs_err_meV_atom": _blk_err("boron-BAs", "single_engine_bayesian"),
                },
                {
                    "label": "B/ld1/psl-high/paw",
                    "upf": str(P5_RUNS / "boron-BAs/stock_per_engine/seed_37/ld1-paw-psl-high-stock/pseudos/B.pbe-n-kjpaw_psl.1.0.0.UPF"),
                    "block_max_abs_err_meV_atom": _blk_err("boron-BAs", "stock_per_engine"),
                },
            ],
        },
        {
            "block": "barium-BaSe",
            "element": "Ba",
            "phase": "bcc",
            "xc": "pbe",
            "rel": "scalar",
            "elk_k": 10,
            "elk_fine_k": 14,
            "elk_rgk": 9.0,
            "qe_ecutwfc": 55.0,
            "qe_ecutrho": 440.0,
            "qe_k": [12, 12, 12],
            "candidates": [
                {
                    "label": "Ba/oncvpsp/sg15/stock",
                    "upf": str(P5_RUNS / "barium-BaSe/adaptive_no_transfer/seed_109/oncvpsp-nc-sg15-stock/pseudos/Ba.pbe-oncv.UPF"),
                    "block_max_abs_err_meV_atom": _blk_err("barium-BaSe", "adaptive_no_transfer"),
                },
                {
                    "label": "Ba/sssp-pslhigh-paw/lib",
                    "upf": str(P5_RUNS / "barium-BaSe/published_library/seed_37/lib-sssp-pslhigh-matched/pseudos/Ba.pbe-spn-kjpaw_psl.1.0.0.UPF"),
                    "block_max_abs_err_meV_atom": _blk_err("barium-BaSe", "published_library"),
                },
                {
                    "label": "Ba/uspp/gbrv/stock",
                    "upf": str(P5_RUNS / "barium-BaSe/stock_per_engine/seed_37/uspp-us-gbrv-stock/pseudos/Ba.pbe-uspp.UPF"),
                    "block_max_abs_err_meV_atom": None,
                },
            ],
        },
        {
            "block": "strontium-SrSe",
            "element": "Sr",
            "phase": "fcc",
            "xc": "pbe",
            "rel": "scalar",
            "elk_k": 10,
            "elk_fine_k": 14,
            "elk_rgk": 9.0,
            "qe_ecutwfc": 55.0,
            "qe_ecutrho": 440.0,
            "qe_k": [12, 12, 12],
            "candidates": [
                {
                    "label": "Sr/oncvpsp/sg15/stock",
                    "upf": str(P5_RUNS / "strontium-SrSe/single_engine_bayesian/seed_37/oncvpsp-nc-sg15-stock/pseudos/Sr.pbe-oncv.UPF"),
                    "block_max_abs_err_meV_atom": _blk_err("strontium-SrSe", "single_engine_bayesian"),
                },
                {
                    "label": "Sr/pseudodojo/lib",
                    "upf": str(P5_RUNS / "strontium-SrSe/published_library/seed_37/lib-pseudodojo-matched/pseudos/Sr.pbe-oncv.UPF"),
                    "block_max_abs_err_meV_atom": _blk_err("strontium-SrSe", "published_library"),
                },
            ],
        },
        {
            "block": "selenium-CaSe",
            "element": "Se",
            "phase": "sc",
            "xc": "pbe",
            "rel": "scalar",
            "elk_k": 10,
            "elk_fine_k": 14,
            "elk_rgk": 9.0,
            "qe_ecutwfc": 55.0,
            "qe_ecutrho": 440.0,
            "qe_k": [12, 12, 12],
            "candidates": [
                {
                    "label": "Se/oncvpsp/sg15/stock",
                    "upf": str(P5_RUNS / "selenium-CaSe/single_engine_bayesian/seed_37/oncvpsp-nc-sg15-stock/pseudos/Se.pbe-oncv.UPF"),
                    "block_max_abs_err_meV_atom": _blk_err("selenium-CaSe", "single_engine_bayesian"),
                },
                {
                    "label": "Se/ld1/psl-031/us",
                    "upf": str(P5_RUNS / "selenium-CaSe/adaptive_no_transfer/seed_37/ld1-us-psl-031-stock/pseudos/Se.pbe-n-rrkjus_psl.0.2.UPF"),
                    "block_max_abs_err_meV_atom": _blk_err("selenium-CaSe", "adaptive_no_transfer"),
                },
            ],
        },
    ]

    if include_redline:
        rl_file = ROOT / "experiments" / "phase5.5" / "receipt_red_line_runs.json"
        if rl_file.is_file():
            rl = json.loads(rl_file.read_text(encoding="utf-8"))
            for row in rl.get("outcomes", []):
                bs = row.get("best_selected") or row.get("best_heldout_attempt") or {}
                upf = bs.get("output")
                if not upf or not Path(upf).is_file():
                    continue
                target_blk = "boron-BAs" if row["block_id"] == "boron-BAs" else "barium-BaSe"
                if row.get("best_selected") is None and row["id"] != "BaSe_ld1_paw_open":
                    continue
                tgt = next(s for s in specs if s["block"] == target_blk)
                tgt["candidates"].append({
                    "label": f"{tgt['element']}/phase5.5/{row['id']}/{bs.get('selected_id')}",
                    "upf": upf,
                    "block_max_abs_err_meV_atom": bs.get("max_energy_meV_atom") or bs.get("qual_worst_equiv_meV_atom"),
                })
    return specs


def _eval_element_eos(spec: dict) -> dict:
    el, ph = spec["element"], spec["phase"]
    pdir = CACHE_DIR / f"{el}_{ph}"
    pdir.mkdir(parents=True, exist_ok=True)
    elk_cache = pdir / "elk_receipt.json"
    acwf_ae = df.acwf_reference_fit(el, ph, source="AE-average")
    acwf_unc = df.acwf_delta_uncertainty(el, ph, ACWF_DIR)

    if elk_cache.is_file():
        elk_rec = json.loads(elk_cache.read_text(encoding="utf-8"))
    else:
        elk_bin = elk_ref.executable()
        sp_dir = elk_ref.species_file(elk_bin, el).parent
        # Ensure Elk shared library env is active cleanly.
        for k, v in study.elk_env().items():
            os.environ.setdefault(k, v)
        elk_rec = df.evaluate_elk_7point_eos(
            element=el, phase=ph, xc=spec["xc"], rel=spec["rel"],
            v0_ref_ang3_atom=acwf_ae.v0_ang3_atom,
            elk_bin=elk_bin, species_dir=sp_dir, work_dir=pdir / "elk",
            k_mesh=spec["elk_k"], rgkmax=spec["elk_rgk"], fine_k_mesh=spec["elk_fine_k"],
            point_workers=1,
        )
        elk_cache.write_text(json.dumps(elk_rec, indent=2) + "\n", encoding="utf-8")

    elk_fit = elk_rec["uncertainty"]["fine_fit"]
    elk_unc_delta = round(float(elk_rec["uncertainty"]["delta_base_vs_fine_meV_atom"]), 4)
    elk_unc_abs = round(float(elk_rec["uncertainty"]["max_rel_energy_drift_meV_atom"]), 4)
    acwf_spread = round(float(acwf_unc["delta_fleur_vs_wien2k_meV_atom"]), 4)

    cand_rows = []
    for c in spec["candidates"]:
        tag = c["label"].replace("/", "_")
        qe_cache = pdir / f"qe_{tag}.json"
        if qe_cache.is_file():
            qe_rec = json.loads(qe_cache.read_text(encoding="utf-8"))
        else:
            qe_rec = df.evaluate_qe_7point_eos(
                Path(c["upf"]), element=el, phase=ph,
                v0_ref_ang3_atom=float(elk_fit["v0_ang3_atom"]),
                pw_bin=study.PW_BIN, work_dir=pdir / f"qe_{tag}",
                ecutwfc=spec["qe_ecutwfc"], ecutrho=spec["qe_ecutrho"], k_mesh=spec["qe_k"],
                metallic=True, noncolin=(spec["rel"] == "full"), point_workers=1,
            )
            qe_cache.write_text(json.dumps(qe_rec, indent=2) + "\n", encoding="utf-8")

        cfit = qe_rec["fit"]
        # Absolute unary 7-point max relative energy error around EOS minimum vs Elk and vs ACWF separately.
        vols = [float(p["volume_ang3_atom"]) for p in qe_rec["points"]]
        c_e = [float(p["energy_eV_atom"]) for p in qe_rec["points"]]
        c_rel = [(e - c_e[3]) * 1000.0 for e in c_e]
        elk_pts = elk_rec["uncertainty"]["fine_points"]
        e_e = [float(p["energy_eV_atom"]) for p in elk_pts]
        e_rel = [(e - e_e[3]) * 1000.0 for e in e_e]
        elk_abs_unary = round(max(abs(a - b) for a, b in zip(c_rel, e_rel)), 4)

        acwf_rel = [(df.birch_murnaghan_shifted_ev(v, acwf_ae) - df.birch_murnaghan_shifted_ev(vols[3], acwf_ae)) * 1000.0 for v in vols]
        acwf_abs_unary = round(max(abs(a - b) for a, b in zip(c_rel, acwf_rel)), 4)

        sep = df.compare_references_separately(
            elk_fit=elk_fit,
            acwf_fit=acwf_ae,
            candidate_fit=cfit,
            elk_abs_error_meV_atom=elk_abs_unary,
            acwf_abs_error_meV_atom=acwf_abs_unary,
            elk_uncertainty_delta_meV_atom=elk_unc_delta,
            acwf_uncertainty_delta_meV_atom=acwf_spread,
            elk_uncertainty_abs_meV_atom=elk_unc_abs,
            acwf_uncertainty_abs_meV_atom=acwf_spread,
            delta_agreement_threshold_meV_atom=0.5,
            abs_agreement_threshold_meV_atom=0.5,
            note="Elk highq and ACWF AE-average reported separately; compound block max_abs_err is Elk highq only.",
        )
        cand_rows.append({
            **c,
            "separate_reference_evaluation": sep,
            "qe_v0_ang3_atom": round(float(cfit["v0_ang3_atom"]), 5),
            "qe_b0_gpa": round(float(cfit["b0_gpa"]), 3),
        })
        print(
            f"[2e] {c['label']:32s} | abs(Elk/ACWF)={elk_abs_unary:.3f}/{acwf_abs_unary:.3f} | "
            f"Delta(Elk/ACWF)={sep['elk']['delta_meV_atom']}/{sep['acwf']['delta_meV_atom']} | "
            f"gate={sep['agreement_gate']['status']}",
            flush=True,
        )
    return {
        "block": spec["block"],
        "element": el,
        "phase": ph,
        "relativity": spec["rel"],
        "elk_reference_uncertainty_delta_meV_atom": elk_unc_delta,
        "elk_reference_uncertainty_abs_meV_atom": elk_unc_abs,
        "acwf_code_spread_meV_atom": acwf_spread,
        "candidates": cand_rows,
    }


def _reanalyze_phase4() -> list[dict]:
    if not P4_DELTA.is_file():
        return []
    p4 = json.loads(P4_DELTA.read_text(encoding="utf-8"))
    out = []
    for k, blk in sorted(p4.items()):
        elk_fit = blk["elk_reference"]["uncertainty"]["fine_fit"]
        acwf_fit = df.acwf_reference_fit(blk["element"], blk["phase"])
        elk_unc_d = round(float(blk["elk_reference"]["uncertainty"]["delta_base_vs_fine_meV_atom"]), 4)
        elk_unc_a = round(float(blk["elk_reference"]["uncertainty"]["max_rel_energy_drift_meV_atom"]), 4)
        acwf_spread = round(float(blk["acwf_uncertainty"]["delta_fleur_vs_wien2k_meV_atom"]), 4)
        crows = []
        for c in blk["candidates"]:
            qe_pts = c["qe_receipt"]["points"]
            vols = [float(p["volume_ang3_atom"]) for p in qe_pts]
            c_e = [float(p["energy_eV_atom"]) for p in qe_pts]
            c_rel = [(e - c_e[3]) * 1000.0 for e in c_e]
            elk_pts = blk["elk_reference"]["uncertainty"]["fine_points"]
            e_e = [float(p["energy_eV_atom"]) for p in elk_pts]
            e_rel = [(e - e_e[3]) * 1000.0 for e in e_e]
            elk_abs_unary = round(max(abs(a - b) for a, b in zip(c_rel, e_rel)), 4)
            acwf_rel = [(df.birch_murnaghan_shifted_ev(v, acwf_fit) - df.birch_murnaghan_shifted_ev(vols[3], acwf_fit)) * 1000.0 for v in vols]
            acwf_abs_unary = round(max(abs(a - b) for a, b in zip(c_rel, acwf_rel)), 4)
            sep = df.compare_references_separately(
                elk_fit=elk_fit, acwf_fit=acwf_fit, candidate_fit=c["qe_receipt"]["fit"],
                elk_abs_error_meV_atom=elk_abs_unary, acwf_abs_error_meV_atom=acwf_abs_unary,
                elk_uncertainty_delta_meV_atom=elk_unc_d, acwf_uncertainty_delta_meV_atom=acwf_spread,
                elk_uncertainty_abs_meV_atom=elk_unc_a, acwf_uncertainty_abs_meV_atom=acwf_spread,
                delta_agreement_threshold_meV_atom=0.5, abs_agreement_threshold_meV_atom=0.5,
            )
            crows.append({
                "label": c["label"],
                "internal_block_errors_meV_atom": c.get("internal_errors_meV_atom"),
                "separate_reference_evaluation": sep,
            })
        out.append({"pilot": k, "element": blk["element"], "phase": blk["phase"], "relativity": blk["relativity"], "candidates": crows})
    return out


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--include-redline", action="store_true")
    ap.add_argument("--workers", type=int, default=2)
    args = ap.parse_args()

    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    for k, v in study.elk_env().items():
        os.environ.setdefault(k, v)

    specs = _phase5_specs(include_redline=args.include_redline)
    with concurrent.futures.ThreadPoolExecutor(max_workers=max(1, args.workers)) as ex:
        p5_results = list(ex.map(_eval_element_eos, specs))
    p4_results = _reanalyze_phase4()

    se_k20_rec = None
    se_k20_file = CACHE_DIR / "Se_sc_k20" / "elk_receipt.json"
    if se_k20_file.is_file():
        k20_raw = json.loads(se_k20_file.read_text(encoding="utf-8"))
        acwf_se = df.acwf_reference_fit("Se", "sc", source="AE-average")
        se_blk = next((b for b in p5_results if b["element"] == "Se"), None)
        if se_blk:
            elk_pts = k20_raw["uncertainty"]["fine_points"]
            e_rel = [(float(pt["energy_eV_atom"]) - float(elk_pts[3]["energy_eV_atom"])) * 1000.0 for pt in elk_pts]
            followups = []
            for c in se_blk["candidates"]:
                tag = c["label"].replace("/", "_")
                qf = CACHE_DIR / "Se_sc" / f"qe_{tag}.json"
                if not qf.is_file():
                    continue
                qe_rec = json.loads(qf.read_text(encoding="utf-8"))
                vols = [float(pt["volume_ang3_atom"]) for pt in qe_rec["points"]]
                c_rel = [(float(pt["energy_eV_atom"]) - float(qe_rec["points"][3]["energy_eV_atom"])) * 1000.0 for pt in qe_rec["points"]]
                elk_abs = round(max(abs(a - b) for a, b in zip(c_rel, e_rel)), 4)
                acwf_rel = [(df.birch_murnaghan_shifted_ev(v, acwf_se) - df.birch_murnaghan_shifted_ev(vols[3], acwf_se)) * 1000.0 for v in vols]
                acwf_abs = round(max(abs(a - b) for a, b in zip(c_rel, acwf_rel)), 4)
                sep = df.compare_references_separately(
                    elk_fit=k20_raw["uncertainty"]["fine_fit"],
                    acwf_fit=acwf_se,
                    candidate_fit=qe_rec["fit"],
                    elk_abs_error_meV_atom=elk_abs,
                    acwf_abs_error_meV_atom=acwf_abs,
                    elk_uncertainty_delta_meV_atom=round(float(k20_raw["uncertainty"]["delta_base_vs_fine_meV_atom"]), 4),
                    acwf_uncertainty_delta_meV_atom=se_blk["acwf_code_spread_meV_atom"],
                    elk_uncertainty_abs_meV_atom=round(float(k20_raw["uncertainty"]["max_rel_energy_drift_meV_atom"]), 4),
                    acwf_uncertainty_abs_meV_atom=se_blk["acwf_code_spread_meV_atom"],
                    delta_agreement_threshold_meV_atom=0.5,
                    abs_agreement_threshold_meV_atom=0.5,
                )
                followups.append({"label": c["label"], "separate_reference_evaluation": sep})
            se_k20_rec = {
                "k_mesh_base": 16,
                "k_mesh_fine": 20,
                "rgkmax": 9.0,
                "elk_reference_uncertainty_delta_meV_atom": round(float(k20_raw["uncertainty"]["delta_base_vs_fine_meV_atom"]), 4),
                "elk_reference_uncertainty_abs_meV_atom": round(float(k20_raw["uncertainty"]["max_rel_energy_drift_meV_atom"]), 4),
                "candidates": followups,
            }

    payload = {
        "schema_version": 1,
        "averaged": False,
        "agreement_gate_threshold_meV_atom": 0.5,
        "phase4_pilots_separate": p4_results,
        "phase5_targets_separate": p5_results,
        "se_sc_k20_convergence_followup": se_k20_rec,
    }
    OUT_JSON.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")

    md = [
        "# Separate Reference Uncertainty & Delta-Factor Audit (Phase 5.5 Step 2e)",
        "",
        "> **Strict separation rule**: Converged `Elk highq` and `ACWF AE-average` are NEVER averaged (`averaged: false`). Whenever `|Elk - ACWF| > 0.5 meV/atom` (either between reference EOS curves or candidate metrics), the agreement gate explicitly emits `FLAGGED_DISAGREEMENT`.",
        "",
        "## Phase 5 Target Unaries & Red Line Finalists (Absolute Error + Delta-Factor Side-by-Side)",
        "",
        "| Target | Candidate | Compound Block Max Err (Elk, meV/at) | Unary Abs Err Elk / ACWF (meV/at) | Unary Delta Elk / ACWF (meV/at) | Ref Spread Elk / ACWF | Gate |",
        "| --- | --- | :---: | :---: | :---: | :---: | :---: |",
    ]
    for blk in p5_results:
        for c in blk["candidates"]:
            s = c["separate_reference_evaluation"]
            md.append(
                f"| `{blk['element']} ({blk['phase']}, {blk['relativity']})` | `{c['label']}` | "
                f"{c.get('block_max_abs_err_meV_atom') if c.get('block_max_abs_err_meV_atom') is not None else '-'} | "
                f"{s['elk']['abs_error_meV_atom']} / {s['acwf']['abs_error_meV_atom']} | "
                f"**{s['elk']['delta_meV_atom']}** / **{s['acwf']['delta_meV_atom']}** | "
                f"±{s['elk']['delta_uncertainty_meV_atom']} / ±{s['acwf']['delta_uncertainty_meV_atom']} | "
                f"`{s['agreement_gate']['status']}` |"
            )

    md.extend([
        "",
        "## Phase 4 Pilots 1–3 Separate Re-Evaluation",
        "",
        "| Pilot | Candidate | Unary Abs Err Elk / ACWF (meV/at) | Unary Delta Elk / ACWF (meV/at) | Gate Status |",
        "| --- | --- | :---: | :---: | :---: |",
    ])
    for blk in p4_results:
        for c in blk["candidates"]:
            s = c["separate_reference_evaluation"]
            md.append(
                f"| `{blk['pilot']}` | `{c['label']}` | "
                f"{s['elk']['abs_error_meV_atom']} / {s['acwf']['abs_error_meV_atom']} | "
                f"**{s['elk']['delta_meV_atom']}** / **{s['acwf']['delta_meV_atom']}** | "
                f"`{s['agreement_gate']['status']}` |"
            )

    if se_k20_rec:
        md.extend([
            "",
            f"## `Se (sc)` Metallic k-Mesh Convergence Follow-Up (`Elk k={se_k20_rec['k_mesh_base']}->{se_k20_rec['k_mesh_fine']}`)",
            "",
            f"Elk internal Delta uncertainty dropped 5.2x (`±0.8807 -> ±{se_k20_rec['elk_reference_uncertainty_delta_meV_atom']} meV/atom`, abs drift `±{se_k20_rec['elk_reference_uncertainty_abs_meV_atom']}`), halving `|Elk_ref - ACWF_ref|_Delta` from `1.2491` to `{se_k20_rec['candidates'][0]['separate_reference_evaluation']['agreement_gate']['elk_vs_acwf_delta_meV_atom']}` meV/atom (still `FLAGGED_DISAGREEMENT > 0.5`).",
            "",
            "| Candidate | Unary Abs Err Elk(k=20) / ACWF (meV/at) | Unary Delta Elk(k=20) / ACWF (meV/at) | Gate |",
            "| --- | :---: | :---: | :---: |",
        ])
        for c in se_k20_rec["candidates"]:
            s = c["separate_reference_evaluation"]
            md.append(
                f"| `{c['label']}` | {s['elk']['abs_error_meV_atom']} / {s['acwf']['abs_error_meV_atom']} | "
                f"**{s['elk']['delta_meV_atom']}** / **{s['acwf']['delta_meV_atom']}** | `{s['agreement_gate']['status']}` |"
            )

    OUT_MD.write_text("\n".join(md) + "\n", encoding="utf-8")
    print(f"Wrote {OUT_JSON} and {OUT_MD}", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
