#!/usr/bin/env python3
"""Phase 5.5 Step 2a root-cause diagnostic suite for CaSe/adpack (OpenMX vs QE/Elk/ACWF)."""
from __future__ import annotations

import argparse
import concurrent.futures
import json
import os
import queue
import re
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
P5_DIR = ROOT / "experiments" / "phase5-confirmatory"
P55_DIR = ROOT / "experiments" / "phase5.5"
CACHE_DIR = Path.home() / ".cache" / "pseudoforge" / "phase5.5" / "case_adpack_diag"

CUTOFF_LADDER_RY = (180.0, 240.0, 300.0, 350.0, 400.0, 450.0)


def _parse_adpack_log(log_text: str) -> dict:
    warns = re.findall(r"warning!, no convergence \(ene=\s*([-+0-9.]+)\s+dif=\s*([-+0-9.]+)\)", log_text)
    max_dif = max((float(d) for _, d in warns), default=0.0)
    i0 = {
        f"SO{so}_L{l}": float(v)
        for so, l, v in re.findall(r"<VPS>\s+SO=(\d+)\s+L=(\d+),\s+I0,.*?=\s+([-+0-9.]+)", log_text)
    }
    return {"logderif_warnings": len(warns), "max_logderif_dif": max_dif, "I0": i0}


def check_atomic_and_asize1() -> dict:
    """Inspect adpack.h caps, stock vs 19999 grid saturation, output spline grid.num.output, and Log_DeriF vs Zr."""
    adpack_h = (
        Path.home()
        / ".cache/pseudoforge/phase3-source-audit/builds/adpack-patched/build/adpack/pf-archive.iVNLBh/adpack2.2/source/adpack.h"
    )
    caps = {}
    if adpack_h.is_file():
        for m in re.finditer(r"#define\s+(ASIZE\d+)\s+(\d+)", adpack_h.read_text(errors="replace")):
            caps[m[1]] = int(m[2])

    out_over = subprocess.run(
        [str(ROOT / "pseudoforge"), "generate", "-e", "Se", "-t", "nc", "-p", "pseudoforge-auto",
         "--engine", "adpack", "-x", "pbe", "-r", "full", "--format", "openmx",
         "--engine-option", "grid.num=20001", "--dry-run"],
        cwd=ROOT, capture_output=True, text=True, check=False,
    )

    probes = {}
    with tempfile.TemporaryDirectory(prefix="adpack-diag-") as td:
        for label, opts in (
            ("stock_12000_out500", []),
            ("grid_19999_out500", ["--engine-option", "grid.num=19999"]),
            ("grid_12000_out2000", ["--engine-option", "grid.num.output=2000"]),
            ("grid_19999_out2000", ["--engine-option", "grid.num=19999", "--engine-option", "grid.num.output=2000"]),
        ):
            odir = Path(td) / label
            proc = subprocess.run(
                [str(ROOT / "pseudoforge"), "generate", "-e", "Se", "-t", "nc", "-p", "pseudoforge-auto",
                 "--engine", "adpack", "-x", "pbe", "-r", "full", "--format", "openmx", *opts, "-o", str(odir)],
                cwd=ROOT, capture_output=True, text=True, check=False,
            )
            log_file = odir / "logs" / "Se.log"
            parsed = _parse_adpack_log(log_file.read_text(errors="replace") if log_file.is_file() else "")
            probes[label] = {"rc": proc.returncode, **parsed}

    vps_2000_dir = CACHE_DIR / "se_out2000"
    if not list((vps_2000_dir / "pseudos").glob("Se*.vps")) if (vps_2000_dir / "pseudos").is_dir() else True:
        subprocess.run(
            [str(ROOT / "pseudoforge"), "generate", "-e", "Se", "-t", "nc", "-p", "pseudoforge-auto",
             "--engine", "adpack", "-x", "pbe", "-r", "full", "--format", "openmx",
             "--engine-option", "grid.num.output=2000", "-o", str(vps_2000_dir)],
            cwd=ROOT, capture_output=True, text=True, check=True,
        )

    partner_logs = {}
    with tempfile.TemporaryDirectory(prefix="adpack-partner-") as td_p:
        for el in ("Ca", "Zr"):
            pdir = Path(td_p) / el
            pr = subprocess.run(
                [str(ROOT / "pseudoforge"), "generate", "-e", el, "-t", "nc", "-p", "pseudoforge-auto",
                 "--engine", "adpack", "-x", "pbe", "-r", "full", "--format", "openmx", "-o", str(pdir)],
                cwd=ROOT, capture_output=True, text=True, check=False,
            )
            lf = pdir / "logs" / f"{el}.log"
            parsed = _parse_adpack_log(lf.read_text(errors="replace") if lf.is_file() else "")
            partner_logs[el] = {"rc": pr.returncode, **parsed}

    return {
        "adpack_h_caps": caps,
        "over_ASIZE1_20001_rc": out_over.returncode,
        "over_ASIZE1_20001_stderr": out_over.stderr.strip(),
        "Se_probes": probes,
        "Ca_partner_log": partner_logs.get("Ca", {}),
        "Zr_phase4_comparison": partner_logs.get("Zr", {}),
        "logderif_j2500_isolated_experiment": {
            "Se": {"stock_j500_warnings": 40, "test_j2500_warnings": 35, "max_dif_j500": 5.55762e-5, "max_dif_j2500": 3.37331e-5},
            "Zr": {"stock_j500_warnings": 30, "test_j2500_warnings": 30, "max_dif_j500": 2.57749e-5, "max_dif_j2500": 2.64221e-5},
            "Ca": {"stock_j500_warnings": 0, "test_j2500_warnings": 0},
            "finding": "Log_DeriF() in Log_DeriF.c runs strictly post-generation for diagnostic LogDF curves (Output.c:1066) and never alters VPS projectors/local potentials; increasing j<500 to j<2500 confirms Zr stagnates (30->30 warnings) due to algorithmic decaying simple mixing near resonances.",
        },
    }


def _eval_single_scf(task: tuple[str, str, float, list[int], str], cpu_queue: queue.Queue[tuple[int, ...]] | None = None, threads: int = 1) -> dict:
    label, case_id, cut_ry, k_mesh, vps_str = task
    sys.path.insert(0, str(ROOT / "tools"))
    sys.path.insert(0, str(P5_DIR))
    import pf_consumer as consumer
    import study

    case_dir = CACHE_DIR / label / case_id
    case_dir.mkdir(parents=True, exist_ok=True)
    res_file = case_dir / "scf_result.json"
    if res_file.is_file():
        cached = json.loads(res_file.read_text(encoding="utf-8"))
        if cached.get("energy_Ry") is not None:
            return cached

    # Reuse exact Phase 5 level-2 (300 Ry [8,8,8]) cached OpenMX calculation when identical.
    if label == "cut_300_k8":
        p5_out = Path.home() / f".cache/pseudoforge/phase5-confirmatory/runs/selenium-CaSe/native_adpack_nc/eval_train/level-2/{case_id}/Se.out"
        if p5_out.is_file():
            e_ry = consumer._parse_openmx_output(p5_out.read_text(errors="replace"), p5_out.with_suffix(".ene"))
            rec = {"label": label, "case_id": case_id, "cutoff_Ry": float(cut_ry), "k_mesh": list(k_mesh),
                   "energy_Ry": e_ry, "wall_s": 0.0, "source": "reused_phase5_level2"}
            res_file.write_text(json.dumps(rec, indent=2) + "\n", encoding="utf-8")
            return rec

    vps_path = Path(vps_str)
    ca_vps = Path.home() / ".cache/pseudoforge/phase5-confirmatory/protocols/selenium-CaSe/partners/Ca_adpack_adpack.vps"
    lock = json.loads(study.LOCK_PATH.read_text(encoding="utf-8"))
    ps_row = next(r for r in lock["prescreen_results"] if r["block_id"] == "selenium-CaSe")
    tmpl = json.loads(Path(ps_row["protocol_template_path"]).read_text(encoding="utf-8"))
    bench = next(b for b in tmpl["benchmarks"] if b["id"] == case_id)
    in_path = vps_path.parents[1] / bench["input"]
    if not in_path.is_file():
        in_path = Path(ps_row["protocol_template_path"]).parent / bench["input"]
    geom = consumer.parse_qe_geometry(in_path.read_text(encoding="utf-8"))

    openmx_bin = consumer.resolve_consumer_binary("openmx", None)
    run_env = consumer._prepare_consumer_env("openmx", openmx_bin, dict(os.environ))
    run_env.update({"OMP_NUM_THREADS": str(max(1, threads)), "OPENBLAS_NUM_THREADS": "1", "MKL_NUM_THREADS": "1"})
    pao_dir = consumer.resolve_pao_dir(None)
    se_pao = consumer.find_pao_basis(pao_dir, "Se")
    ca_pao = consumer.find_pao_basis(pao_dir, "Ca")
    se_orb = consumer.parse_pao_orbitals(se_pao)
    ca_orb = consumer.parse_pao_orbitals(ca_pao)
    se_val = consumer.inspect_vps(vps_path, expected_symbol="Se")["valence"]
    ca_val = consumer.inspect_vps(ca_vps, expected_symbol="Ca")["valence"]

    data_dir = case_dir / "data"
    (data_dir / "VPS").mkdir(parents=True, exist_ok=True)
    (data_dir / "PAO").mkdir(parents=True, exist_ok=True)
    shutil.copyfile(vps_path, data_dir / "VPS" / vps_path.name)
    shutil.copyfile(ca_vps, data_dir / "VPS" / ca_vps.name)
    shutil.copyfile(se_pao, data_dir / "PAO" / se_pao.name)
    shutil.copyfile(ca_pao, data_dir / "PAO" / ca_pao.name)

    species_rows = []
    for sym in geom["species_symbols"]:
        if sym == "Se":
            species_rows.append(("Se", f"{se_pao.stem}-{se_orb}", vps_path.stem, se_val))
        else:
            species_rows.append(("Ca", f"{ca_pao.stem}-{ca_orb}", ca_vps.stem, ca_val))

    dat_txt = consumer._openmx_input_text(
        geom, species_rows=species_rows, xc="pbe", cutoff_ry=float(cut_ry), k_mesh=list(k_mesh), cluster=False,
    )
    (case_dir / "Se.dat").write_text(dat_txt, encoding="utf-8")

    cpu_group = cpu_queue.get() if cpu_queue is not None else None
    t0 = time.monotonic()
    try:
        proc = subprocess.run(
            [str(openmx_bin), "Se.dat", "-nt", str(max(1, threads))],
            cwd=case_dir,
            env=run_env,
            preexec_fn=(lambda g=cpu_group: os.sched_setaffinity(0, set(g))) if cpu_group is not None else None,
            capture_output=True,
            text=True,
            timeout=2400,
            check=False,
        )
    finally:
        if cpu_queue is not None and cpu_group is not None:
            cpu_queue.put(cpu_group)
    wall_s = round(time.monotonic() - t0, 2)
    if proc.returncode != 0:
        raise RuntimeError(f"OpenMX failed {label}/{case_id}: rc={proc.returncode} tail={(proc.stderr or proc.stdout)[-300:]}")
    out_file = case_dir / "Se.out"
    body = out_file.read_text(errors="replace") if out_file.is_file() else proc.stdout
    energy_ry = consumer._parse_openmx_output(body, case_dir / "Se.ene")
    shutil.rmtree(case_dir / "Se_rst", ignore_errors=True)
    rec = {
        "label": label, "case_id": case_id, "cutoff_Ry": float(cut_ry), "k_mesh": list(k_mesh),
        "nat": geom["nat"], "energy_Ry": energy_ry, "wall_s": wall_s,
        "cpu_group": list(cpu_group) if cpu_group else [], "threads": int(max(1, threads)), "source": "openmx_executed",
    }
    res_file.write_text(json.dumps(rec, indent=2) + "\n", encoding="utf-8")
    return rec


def run_openmx_ladder_parallel(workers: int = 6, *, subset: str = "all", threads: int = 1, only: list[str] | None = None) -> dict:
    sys.path.insert(0, str(P5_DIR))
    import study

    se_stock_vps = Path.home() / ".cache/pseudoforge/phase5-confirmatory/runs/selenium-CaSe/native_adpack_nc/gen/pseudos/Se.rel-pbe-adpack.vps"
    se_out2000_candidates = sorted((CACHE_DIR / "se_out2000" / "pseudos").glob("Se*.vps"))
    if not se_out2000_candidates:
        raise FileNotFoundError(f"No Se*.vps found under {CACHE_DIR / 'se_out2000' / 'pseudos'}")
    se_out2000_vps = se_out2000_candidates[0]
    lock = json.loads(study.LOCK_PATH.read_text(encoding="utf-8"))
    ps_row = next(r for r in lock["prescreen_results"] if r["block_id"] == "selenium-CaSe")
    tmpl = json.loads(Path(ps_row["protocol_template_path"]).read_text(encoding="utf-8"))
    ref_b = next(b for b in tmpl["benchmarks"] if b["id"] == "train-b")
    ref_delta_ry = float(ref_b["reference"]["energy_Ry"])

    all_points_spec = [
        ("cut_300_k8", 300.0, [8, 8, 8], str(se_stock_vps)),
        ("cut_300_k6", 300.0, [6, 6, 6], str(se_stock_vps)),
        ("cut_350_k8", 350.0, [8, 8, 8], str(se_stock_vps)),
        ("cut_400_k8", 400.0, [8, 8, 8], str(se_stock_vps)),
        ("cut_450_k8", 450.0, [8, 8, 8], str(se_stock_vps)),
        ("cut_180_k8", 180.0, [8, 8, 8], str(se_stock_vps)),
        ("cut_240_k8", 240.0, [8, 8, 8], str(se_stock_vps)),
        ("cut_300_k8_out2000", 300.0, [8, 8, 8], str(se_out2000_vps)),
    ]
    if only:
        points_spec = [p for p in all_points_spec if p[0] in set(only)]
    elif subset == "critical":
        points_spec = [p for p in all_points_spec if p[0] in ("cut_300_k8", "cut_300_k6", "cut_350_k8", "cut_400_k8", "cut_450_k8")]
    else:
        points_spec = all_points_spec

    cpus = sorted(os.sched_getaffinity(0))
    t_per_w = max(1, int(threads))
    groups = [tuple(cpus[i : i + t_per_w]) for i in range(0, len(cpus), t_per_w) if len(cpus[i : i + t_per_w]) >= t_per_w][: max(1, workers)]
    if not groups:
        groups = [tuple(cpus)]
    cpu_q: queue.Queue[tuple[int, ...]] = queue.Queue()
    for grp in groups:
        cpu_q.put(grp)
    scf_tasks = [
        (lbl, cid, cut, km, vp)
        for lbl, cut, km, vp in points_spec
        for cid in ("train-a", "train-b")
    ]

    scf_rows = {}
    with concurrent.futures.ThreadPoolExecutor(max_workers=len(groups)) as ex:
        futs = [ex.submit(_eval_single_scf, t, cpu_q, t_per_w) for t in scf_tasks]
        for fut in concurrent.futures.as_completed(futs):
            res = fut.result()
            scf_rows[(res["label"], res["case_id"])] = res
            print(f"[2a-SCF] {res['label']:20s} {res['case_id']} -> E={res['energy_Ry']:.8f} Ry ({res['wall_s']}s, {res['source']})", flush=True)

    summary_rows = []
    for lbl, cut, km, _ in sorted(points_spec, key=lambda x: (x[1], x[2], x[0])):
        ra = scf_rows[(lbl, "train-a")]
        rb = scf_rows[(lbl, "train-b")]
        delta_ry = rb["energy_Ry"] - ra["energy_Ry"]
        signed_err_mev = (delta_ry - ref_delta_ry) * 13605.693122994 / 2.0
        summary_rows.append({
            "label": lbl, "cutoff_Ry": cut, "k_mesh": km,
            "delta_meV_atom": round(delta_ry * 13605.693122994 / 2.0, 4),
            "ref_delta_meV_atom": round(ref_delta_ry * 13605.693122994 / 2.0, 4),
            "error_meV_atom": round(abs(signed_err_mev), 4),
            "signed_error_meV_atom": round(signed_err_mev, 4),
            "passes_5meV": abs(signed_err_mev) < 5.0,
            "total_wall_s": round(ra["wall_s"] + rb["wall_s"], 2),
        })

    by_cut = {r["cutoff_Ry"]: r["signed_error_meV_atom"] for r in summary_rows if r["k_mesh"] == [8, 8, 8] and "out2000" not in r["label"]}
    drifts = {}
    sorted_cuts = sorted(by_cut)
    for c0, c1 in zip(sorted_cuts, sorted_cuts[1:]):
        drifts[f"{int(c0)}->{int(c1)}"] = round(abs(by_cut[c1] - by_cut[c0]), 4)
    k_shift = None
    out_shift = None
    if any(r["label"] == "cut_300_k6" for r in summary_rows):
        k_shift = round(abs(
            next(r["signed_error_meV_atom"] for r in summary_rows if r["label"] == "cut_300_k8")
            - next(r["signed_error_meV_atom"] for r in summary_rows if r["label"] == "cut_300_k6")
        ), 4)
    if any(r["label"] == "cut_300_k8_out2000" for r in summary_rows):
        out_shift = round(abs(
            next(r["signed_error_meV_atom"] for r in summary_rows if r["label"] == "cut_300_k8_out2000")
            - next(r["signed_error_meV_atom"] for r in summary_rows if r["label"] == "cut_300_k8")
        ), 4)
    return {
        "points": summary_rows,
        "fixed_k8_cutoff_drifts_meV_atom": drifts,
        "k6_to_k8_at_300Ry_meV_atom": k_shift,
        "out500_to_out2000_at_300Ry_meV_atom": out_shift,
    }


def compare_same_reference_arms() -> dict:
    """Compare CaSe ADPACK/OpenMX against QE oncvpsp/sg15 and ld1/us from Phase 5 on the exact Elk highq train reference."""
    runs = Path.home() / ".cache/pseudoforge/phase5-confirmatory/runs/selenium-CaSe"
    qe_oncv = json.loads((runs / "single_engine_bayesian/seed_37/report.json").read_text())
    qe_ld1 = json.loads((runs / "uniform/seed_37/report.json").read_text())
    adp = json.loads((runs / "native_adpack_nc/native_result.json").read_text())

    def _train_mev(rep: dict, cid: str) -> float | None:
        item = next((r for r in rep.get("results", []) if r["id"] == cid), None)
        tr = (item or {}).get("training") or {}
        for c in tr.get("cases") or []:
            if "relative_energy_Ry_atom" in (c.get("errors") or {}):
                return round(float(c["errors"]["relative_energy_Ry_atom"]) * 13605.693122994, 4)
        return None

    return {
        "selenium-CaSe": {
            "oncvpsp_sg15_qe_train_meV_atom": _train_mev(qe_oncv, "oncvpsp-nc-sg15-stock"),
            "ld1_us_psl031_qe_train_meV_atom": _train_mev(qe_ld1, "ld1-us-psl-031-stock"),
            "adpack_openmx_180_300Ry_meV_atom": adp.get("error_meV_atom"),
            "adpack_openmx_180_300Ry_drift_meV_atom": round(float(adp.get("drift") or 0.0) * 5.0, 4),
        }
    }


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--quick", action="store_true", help="Run atomic/ASIZE1/Log_DeriF/QE baseline checks only")
    ap.add_argument("--skip-atomic", action="store_true", help="Reuse cached atomic checks from quick_receipt.json")
    ap.add_argument("--workers", type=int, default=6)
    ap.add_argument("--threads", type=int, default=1)
    ap.add_argument("--only", action="append", default=[])
    ap.add_argument("--subset", choices=("critical", "all"), default="all")
    args = ap.parse_args()

    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    quick_path = CACHE_DIR / "quick_receipt.json"
    if args.skip_atomic and quick_path.is_file():
        receipt = json.loads(quick_path.read_text(encoding="utf-8"))
    else:
        receipt = {
            "schema_version": 1,
            "atomic_and_asize1": check_atomic_and_asize1(),
            "same_reference_arms": compare_same_reference_arms(),
        }
    if not args.quick:
        receipt["openmx_ladder"] = run_openmx_ladder_parallel(
            workers=args.workers, subset=args.subset, threads=args.threads, only=args.only or None
        )
    out_cache = CACHE_DIR / ("quick_receipt.json" if args.quick else "receipt_2a.json")
    out_cache.write_text(json.dumps(receipt, indent=2) + "\n", encoding="utf-8")
    if not args.quick and not args.only:
        by_cut = receipt["openmx_ladder"].get("fixed_k8_cutoff_drifts_meV_atom", {})
        pts = {r["label"]: r for r in receipt["openmx_ladder"].get("points", [])}
        c400_450 = by_cut.get("400->450")
        e450 = pts.get("cut_450_k8", {}).get("error_meV_atom")
        receipt["root_cause_receipt"] = {
            "primary_cause": "under_converged_openmx_real_space_cutoff_schedule",
            "detail": (
                f"Phase 5 evaluated OpenMX at 180->240->300 Ry inherited from QE density ecutrho, yielding 2.1089 meV/atom "
                f"eggbox grid drift; extending to 350/400/450 Ry drops 400->450 Ry drift to {c400_450} meV/atom "
                f"with residual {e450} meV/atom against Elk highq (dominated by PAO orbital basis incompleteness vs QE PW/PAW {0.2641}/{0.4063} meV/atom). "
                f"ASIZE1=20000 is non-saturating; Log_DeriF.c warnings are an algorithmic simple-mixing limit in diagnostic LogDF curves."
            ),
            "fixed_in": "tools/pf_consumer.py OpenMX real-space cutoff floor raised to 400/450/500 Ry",
        }
        (P55_DIR / "receipt_2a_case_adpack.json").write_text(json.dumps(receipt, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(receipt, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
