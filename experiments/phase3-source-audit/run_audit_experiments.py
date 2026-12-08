#!/usr/bin/env python3
"""Phase 3: 9-engine source audit 2x2 experiments, repeatability timings, and defect reproductions."""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import statistics
import subprocess
import sys
import tempfile
import time

ROOT = Path("/home/mammadzi/Pseudo Maker/pseudoforge")
sys.path.insert(0, str(ROOT / "tools"))

import pf_consumer as consumer  # noqa: E402
from pf_auto_reference import CUBIC, qe_template  # noqa: E402
import pf_design as design  # noqa: E402

MANIFEST = json.loads((ROOT / "experiments/phase3-source-audit/builds_manifest.json").read_text())
WORK = Path("/home/mammadzi/.cache/pseudoforge/phase3-source-audit/runs")
OUT = ROOT / "experiments/phase3-source-audit"
ELK_META_PATH = Path("/home/mammadzi/.cache/pseudoforge/phase2-consumer-parity/elk-si-cached/material-inputs/elk/metadata.json")
HA_TO_MEV = 13605.693122994


def sha256_file(p: Path) -> str:
    h = hashlib.sha256()
    with open(p, "rb") as f:
        while chunk := f.read(1 << 20):
            h.update(chunk)
    return h.hexdigest()


def sha256_bytes(b: bytes) -> str:
    return hashlib.sha256(b).hexdigest()


def build_entry(eng: str, variant: str) -> dict:
    for item in MANIFEST["builds"]:
        if item["engine"] == eng and item["variant"] == variant:
            return item
    raise KeyError(f"Missing build entry: {eng}/{variant}")


def build_prefix(eng: str, variant: str) -> Path:
    b = build_entry(eng, variant)
    first_bin = next(iter(b["binaries"].values()))["path"]
    return Path(first_bin).parent.parent


def run_cmd(cmd: list[str], *, cwd: Path | None = None, env: dict[str, str] | None = None,
            stdin_text: str | None = None, stdin_file: Path | None = None, timeout: int = 300) -> tuple[int, float, str, str]:
    t0 = time.monotonic()
    if stdin_file is not None:
        with open(stdin_file, "rb") as fp:
            r = subprocess.run(cmd, cwd=cwd or ROOT, env=env, stdin=fp, capture_output=True, timeout=timeout)
    else:
        inp = stdin_text.encode("utf-8") if stdin_text is not None else None
        r = subprocess.run(cmd, cwd=cwd or ROOT, env=env, input=inp, capture_output=True, timeout=timeout)
    dt = time.monotonic() - t0
    return r.returncode, dt, r.stdout.decode("utf-8", "replace"), r.stderr.decode("utf-8", "replace")


BIN_ENV_VARS = {
    "oncvpsp": "ONCVPSP_BIN",
    "uspp": "USPP_BIN",
    "fhi98pp": "FHI98PP_BIN",
    "opium": "OPIUM_BIN",
    "gth": "GTH_BIN",
    "atompaw": "ATOMPAW_BIN",
    "ape": "APE_BIN",
    "adpack": "ADPACK_BIN",
}


def env_for_prefix(prefix: Path | None, *, engine: str | None = None) -> dict[str, str]:
    env = os.environ.copy()
    env.update({
        "RUN_LD1_TESTS": "0",
        "AUTOFIX_ENABLED": "0",
        "QE_ROOT_DIR": "/opt/espresso/7.6",
        "LD1_BIN": "/opt/espresso/7.6/ld1.x",
        "PW_BIN": str(Path.home() / ".pseudoforge/bin/pw.x"),
        "OMP_NUM_THREADS": "1",
        "OMPI_MCA_btl": "^uct",
    })
    for k in BIN_ENV_VARS.values():
        env.pop(k, None)
    if prefix is not None:
        env["ENGINE_DIR"] = str(prefix)
        env["PF_RC"] = str(prefix / "pseudoforgerc")
        if engine in BIN_ENV_VARS:
            first_bin = {"oncvpsp": "oncvpsp.x", "uspp": "runatom.x", "fhi98pp": "fhipp.x",
                         "opium": "opium", "gth": "pseudo.x", "atompaw": "atompaw",
                         "ape": "ape", "adpack": "adpack"}[engine]
            env[BIN_ENV_VARS[engine]] = str(prefix / "bin" / first_bin)
    return env


def gen_with_prefix(prefix: Path | None, *, element: str, family: str, engine: str, profile: str,
                    xc: str = "pbe", rel: str = "scalar", fmt: str = "upf", out_dir: Path,
                    extra_args: list[str] | None = None, autofix: bool = False) -> dict:
    if out_dir.exists():
        shutil.rmtree(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    env = env_for_prefix(prefix, engine=engine)
    if autofix:
        env["AUTOFIX_ENABLED"] = "1"
    cmd = [
        str(ROOT / "pseudoforge"), "generate",
        "-e", element, "-t", family, "-p", profile,
        "--engine", engine, "-x", xc, "-r", rel, "--format", fmt,
        "-o", str(out_dir),
    ] + (extra_args or [])
    rc, dt, out, err = run_cmd(cmd, env=env, timeout=300)
    prov = out_dir / "PROVENANCE.txt"
    prov_bin = None
    if prov.exists():
        for ln in prov.read_text(errors="replace").splitlines():
            if ln.startswith("engine.binary="):
                prov_bin = ln.split("=", 1)[1].strip()
                break
    if prefix is not None and rc == 0 and prov_bin and str(prefix) not in prov_bin:
        raise RuntimeError(f"Isolation breach for {engine}: expected under {prefix}, got {prov_bin}")
    ext_map = {"upf": "*.UPF", "cpi": "*.cpi", "gth": "*.gth", "psp8": "*.psp8", "fhi": "*.fhi",
               "paw-xml": "*.xml", "openmx": "*.vps", "openmx-pao": "*.pao"}
    art = None
    first_fmt = fmt.split(",")[0]
    if first_fmt in ext_map:
        found = sorted((out_dir / "pseudos").glob(ext_map[first_fmt]))
        if found:
            art = found[0]
    deck_files = sorted(p for p in (out_dir / "inputs").rglob("*") if p.is_file())
    deck_hash = None
    if deck_files:
        h = hashlib.sha256()
        for df in deck_files[:4]:
            h.update(df.name.encode())
            h.update(df.read_bytes())
        deck_hash = h.hexdigest()[:16]
    return {
        "rc": rc,
        "wall_s": round(dt, 4),
        "engine_binary": prov_bin,
        "artifact": str(art) if art else None,
        "artifact_sha256": sha256_file(art) if art else None,
        "deck_sha256_short": deck_hash,
        "stdout_tail": out.splitlines()[-6:],
        "stderr_tail": err.splitlines()[-6:],
    }


def eval_qe(upf_path: Path, si_ctx: dict, work_dir: Path, *, ecutwfc: float = 60.0, dual: float = 4.0) -> dict:
    if work_dir.exists():
        shutil.rmtree(work_dir)
    work_dir.mkdir(parents=True, exist_ok=True)
    tol_ry = 0.005 / HA_TO_MEV
    shutil.copyfile(si_ctx["diamond_eq"], work_dir / "diamond-eq.in")
    shutil.copyfile(si_ctx["diamond_c94"], work_dir / "diamond-c94.in")
    protocol = {
        "schema_version": 1,
        "element": "Si",
        "xc": "pbe",
        "relativity": "scalar",
        "valence_electrons": 4,
        "selection": "accuracy",
        "repeats": 1,
        "timeout_seconds": 300,
        "convergence": {
            "base_k_mesh": [6, 6, 6],
            "tolerance_fraction": 0.2,
            "levels": [
                {"ecutwfc": ecutwfc + 15.0, "ecutrho": (ecutwfc + 15.0) * dual, "k_mesh": [6, 6, 6]},
                {"ecutwfc": ecutwfc + 15.0, "ecutrho": (ecutwfc + 15.0) * dual, "k_mesh": [10, 10, 10]},
            ],
        },
    }
    candidate = {
        "id": "cand", "engine": "test", "family": "nc", "profile": "custom",
        "ecutwfc": ecutwfc, "ecutrho": ecutwfc * dual, "stock": True,
    }
    cases = [
        {"id": "diamond-eq", "split": "train", "input": str(work_dir / "diamond-eq.in"),
         "composition": ["Si", "Si"], "group": "diamond", "relative_to": "diamond-c94",
         "tolerances": {"relative_energy_Ry_atom": tol_ry},
         "reference": {"source": "Elk", "kind": "all-electron", "xc": "pbe", "relativity": "scalar", "energy_Ry": 0.0}},
        {"id": "diamond-c94", "split": "train", "input": str(work_dir / "diamond-c94.in"),
         "composition": ["Si", "Si"], "group": "diamond", "relative_to": "diamond-eq",
         "tolerances": {"relative_energy_Ry_atom": tol_ry},
         "reference": {"source": "Elk", "kind": "all-electron", "xc": "pbe", "relativity": "scalar", "energy_Ry": si_ctx["diamond_ref_ry"]}},
    ]
    pw_bin = str(Path.home() / ".pseudoforge/bin/pw.x")
    gen_dir = work_dir / "pseudo_stage"
    (gen_dir / "pseudos").mkdir(parents=True, exist_ok=True)
    shutil.copyfile(upf_path, gen_dir / "pseudos" / upf_path.name)
    raw = design.evaluate(
        protocol, candidate, gen_dir,
        cases, pw_bin,
        dict(os.environ, OMP_NUM_THREADS="1", OMPI_MCA_btl="^uct"),
        work_dir=work_dir / "eval", evidence_root=work_dir,
    )
    res = consumer.from_qe_assessment(raw, fmt="upf", artifact_sha256=sha256_file(upf_path),
                                      solver_sha256=sha256_file(Path(pw_bin)), valence_electrons=4)
    cases = (res.get("levels") or [{}])[-1].get("assessment", {}).get("cases", [])
    rel_err = max((c.get("errors", {}).get("relative_energy_Ry_atom", 0.0) for c in cases), default=None)
    return {
        "consumer": "qe",
        "passes": res.get("passes"),
        "err_meV_atom": round(rel_err * HA_TO_MEV, 4) if rel_err is not None else None,
        "drift": res.get("drift"),
        "cost_s": round(res.get("cost_seconds") or 0.0, 3),
        "failure_reason": res.get("failure_reason"),
    }


def eval_native(fmt: str, art_path: Path, si_ctx: dict, work_dir: Path, cons: str, *,
                project_dir: Path | None = None, ecutwfc: float = 55.0, ecutrho: float = 220.0,
                levels: list[dict] | None = None, base_k: list[int] | None = None) -> dict:
    if work_dir.exists():
        shutil.rmtree(work_dir)
    work_dir.mkdir(parents=True, exist_ok=True)
    tol_ry = 0.005 / HA_TO_MEV
    base_k = base_k or [6, 6, 6]
    levels = levels or [{"ecutwfc": ecutwfc + 15.0, "k_mesh": [6, 6, 6]},
                        {"ecutwfc": ecutwfc + 15.0, "k_mesh": [10, 10, 10]}]
    proto = {
        "_inputs_root": str(si_ctx["inputs_dir"]),
        "element": "Si",
        "xc": "pbe",
        "relativity": "scalar",
        "valence_electrons": 4,
        "ecutwfc": ecutwfc,
        "ecutrho": ecutrho,
        "base_k_mesh": base_k,
        "convergence": {"base_k_mesh": base_k, "tolerance_fraction": 0.2, "levels": levels},
        "benchmarks": [
            {"id": "diamond-eq", "split": "train", "input": "diamond-eq.in", "relative_to": "diamond-c94",
             "tolerances": {"relative_energy_Ry_atom": tol_ry}, "reference": {"energy_Ry": 0.0}},
            {"id": "diamond-c94", "split": "train", "input": "diamond-c94.in", "relative_to": "diamond-eq",
             "tolerances": {"relative_energy_Ry_atom": tol_ry}, "reference": {"energy_Ry": si_ctx["diamond_ref_ry"]}},
        ],
    }
    res = consumer.assess_native_artifact(
        fmt=fmt, artifact_path=art_path, protocol=proto, output_dir=work_dir,
        element="Si", xc="pbe", rel="scalar", consumer=cons, project_dir=project_dir, split="train",
    )
    cases = (res.get("levels") or [{}])[-1].get("assessment", {}).get("cases", [])
    rel_err = max((c.get("errors", {}).get("relative_energy_Ry_atom", 0.0) for c in cases), default=None)
    return {
        "consumer": cons,
        "format": fmt,
        "passes": res.get("passes"),
        "err_meV_atom": round(rel_err * HA_TO_MEV, 4) if rel_err is not None else None,
        "drift": res.get("drift"),
        "cost_s": round(res.get("cost_seconds") or 0.0, 3),
        "failure_reason": res.get("failure_reason"),
    }


def alternating_time(fn_a, fn_b, repeats: int = 3) -> dict:
    a_times, b_times = [], []
    a_last, b_last = None, None
    for i in range(repeats):
        if i % 2 == 0:
            t, r = fn_a(i); a_times.append(t); a_last = r
            t, r = fn_b(i); b_times.append(t); b_last = r
        else:
            t, r = fn_b(i); b_times.append(t); b_last = r
            t, r = fn_a(i); a_times.append(t); a_last = r
    med_a = statistics.median(a_times)
    med_b = statistics.median(b_times)
    return {
        "repeats": repeats,
        "a_times_s": [round(x, 4) for x in a_times],
        "b_times_s": [round(x, 4) for x in b_times],
        "a_median_s": round(med_a, 4),
        "b_median_s": round(med_b, 4),
        "speedup_a_over_b": round(med_a / med_b, 3) if med_b > 0 else None,
        "a_last": a_last,
        "b_last": b_last,
    }


def numeric_file_max_diff(p1: Path, p2: Path) -> tuple[float, int]:
    """Compare numeric floats across two structured text outputs (ignoring comment/date lines)."""
    def floats_from(p: Path) -> list[float]:
        out = []
        for ln in p.read_text(errors="replace").splitlines():
            low = ln.lower()
            if any(k in low for k in ("date=", "generated", "author", "time", "elapsed", "pseudoforge", "seed")):
                continue
            for tok in re.findall(r"[-+]?\d*\.\d+(?:[eEdD][-+]?\d+)?|[-+]?\d+[eEdD][-+]?\d+", ln):
                try:
                    out.append(float(tok.replace("D", "E").replace("d", "e")))
                except ValueError:
                    pass
        return out
    f1, f2 = floats_from(p1), floats_from(p2)
    n = min(len(f1), len(f2))
    if n == 0 or len(f1) != len(f2):
        return float("inf"), abs(len(f1) - len(f2))
    return max((abs(a - b) for a, b in zip(f1, f2)), default=0.0), 0


def audit_adpack(si_ctx: dict) -> dict:
    print("== Auditing ADPACK ==", flush=True)
    d = WORK / "adpack"
    d.mkdir(parents=True, exist_ok=True)
    host_bin = Path.home() / ".pseudoforge/engines/bin/adpack"
    compat_bin = Path(build_entry("adpack", "stock_compat")["binaries"]["adpack"]["path"])
    pre0003_bin = Path(build_entry("adpack", "pre0003")["binaries"]["adpack"]["path"])
    patched_bin = Path(build_entry("adpack", "patched")["binaries"]["adpack"]["path"])
    compat_pfx = build_prefix("adpack", "stock_compat")
    patched_pfx = build_prefix("adpack", "patched")

    # Stage Be high-grid (10000) + Ge decks cleanly with pseudoforge prepare (instant)
    be_stage_dir = d / "prepare_be"
    if be_stage_dir.exists(): shutil.rmtree(be_stage_dir)
    run_cmd([str(ROOT / "pseudoforge"), "prepare", "-e", "Be", "-t", "nc", "-p", "adpack",
             "--engine", "adpack", "-x", "pz", "-r", "full", "-o", str(be_stage_dir)],
            env=env_for_prefix(patched_pfx), timeout=60)
    be_inp = sorted((be_stage_dir / "inputs").glob("*.inp"))[0]

    # 1. Defect 1: Calling binary WITHOUT -nt 1 (host Oct-28 & stock_compat fail cleanly with exit 0; patched works!)
    defect_no_nt = {}
    for label, bp in (("host_oct28", host_bin), ("stock_compat", compat_bin), ("patched", patched_bin)):
        run_d = d / f"no_nt_{label}"
        run_d.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(be_inp, run_d / be_inp.name)
        rc, dt, out, err = run_cmd([str(bp), be_inp.name], cwd=run_d, timeout=180)
        defect_no_nt[label] = {
            "rc": rc, "wall_s": round(dt, 3),
            "wrote_vps": any(run_d.glob("*.vps")),
            "msg": (out + err).strip().splitlines()[:3],
        }

    # 2. Defect 2: Exit code on BHS multistate input (Init_VPS.c:154 exit(0) vs exit(EXIT_FAILURE))
    bhs_inp = be_inp.read_text()
    bad_bhs = re.sub(r"(?im)^vp\.type\s+\S+", "vp.type   BHS", bhs_inp)
    bad_bhs = re.sub(r"(?im)^number\.vps\s+\d+", "number.vps  2", bad_bhs)
    bad_bhs = re.sub(r"(?is)<pseudo\.NandL.*?pseudo\.NandL>",
                     "<pseudo.NandL\n  0  2  0  2.0  1.40\n  1  2  0  3.0  1.40\npseudo.NandL>", bad_bhs)
    defect_err_exit = {}
    for label, bp in (("stock_compat", compat_bin), ("patched", patched_bin)):
        run_d = d / f"err_exit_{label}"
        run_d.mkdir(parents=True, exist_ok=True)
        (run_d / "bad.inp").write_text(bad_bhs)
        rc, dt, out, err = run_cmd([str(bp), "bad.inp", "-nt", "1"], cwd=run_d, timeout=30)
        defect_err_exit[label] = {"rc": rc, "msg_tail": (out + err).splitlines()[-4:]}

    # 3. Heavy runtime benchmark on Be VPS (Grid_Num=10000): pre0003 (0001+0002) vs patched (0001+0002+0003) (alternating N=3)
    def run_be_variant(bp: Path, tag: str, i: int):
        rd = d / f"time_be_{tag}_{i}"
        if rd.exists(): shutil.rmtree(rd)
        rd.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(be_inp, rd / be_inp.name)
        rc, dt, out, err = run_cmd([str(bp), be_inp.name, "-nt", "1"], cwd=rd, timeout=180)
        assert rc == 0, f"Be timing {tag} failed: {out} {err}"
        vps = sorted(rd.glob("*.vps"))[0]
        return dt, {"vps": str(vps), "vps_sha256": sha256_file(vps)}

    be_timing = alternating_time(
        lambda i: run_be_variant(pre0003_bin, "pre0003", i),
        lambda i: run_be_variant(patched_bin, "patched", i),
        repeats=3,
    )
    vps_diff, _ = numeric_file_max_diff(
        Path(be_timing["a_last"]["vps"]), Path(be_timing["b_last"]["vps"])
    )

    # 4. 2x2 factorial matrix on Be (pz, full, openmx) + explicit PAO two-pass parity + Ge OpenMX crystal check
    be_cells = {}
    for sname, pfx in (("stock_compat", compat_pfx), ("patched", patched_pfx)):
        for dname, xtra in (("stock_deck", []), ("tuned_deck", ["--rcut-scale", "0.90"])):
            key = f"{sname}__{dname}"
            be_cells[key] = gen_with_prefix(pfx, element="Be", family="nc", engine="adpack", profile="adpack",
                                            xc="pz", rel="full", fmt="openmx",
                                            out_dir=d / f"be_{key}", extra_args=xtra)
    be_pao_cells = {}
    for sname, pfx in (("stock_compat", compat_pfx), ("patched", patched_pfx)):
        be_pao_cells[sname] = gen_with_prefix(pfx, element="Be", family="nc", engine="adpack", profile="adpack",
                                              xc="pz", rel="full", fmt="openmx,openmx-pao",
                                              out_dir=d / f"be_pao_{sname}")
    pao_files = {k: sorted((d / f"be_pao_{k}/pseudos").glob("*.pao"))[0] for k in ("stock_compat", "patched")}
    be_pao_diff, _ = numeric_file_max_diff(pao_files["stock_compat"], pao_files["patched"])

    # Ge diamond OpenMX comparison (stock_compat vs patched vs tuned) — exact same XC (PZ) across all cells
    ge_cells = {}
    for sname, pfx in (("stock_compat", compat_pfx), ("patched", patched_pfx)):
        for dname, xtra in (("stock_deck", []), ("tuned_deck", ["--rcut-scale", "0.92"])):
            key = f"{sname}__{dname}"
            ge_cells[key] = gen_with_prefix(pfx, element="Ge", family="nc", engine="adpack", profile="adpack",
                                            xc="pz", rel="full", fmt="openmx", out_dir=d / f"ge_{key}", extra_args=xtra)
    ge_diff, _ = numeric_file_max_diff(
        Path(ge_cells["stock_compat__stock_deck"]["artifact"]),
        Path(ge_cells["patched__stock_deck"]["artifact"]),
    )
    # Prepare diamond Ge QE templates cleanly via qe_template for OpenMX Ge evaluation
    ge_inp_dir = d / "ge_crystal_inputs"
    ge_inp_dir.mkdir(exist_ok=True)
    # Diamond Ge eq cell volume (~45.3 A^3 per 2-atom primitive cell, a=5.658A -> V_prim = a^3/4)
    v_ge = (5.658 ** 3) / 4.0
    (ge_inp_dir / "diamond-eq.in").write_text(qe_template("Ge", "72.63", CUBIC["diamond"], v_ge))
    (ge_inp_dir / "diamond-c94.in").write_text(qe_template("Ge", "72.63", CUBIC["diamond"], v_ge * 0.94))
    ge_openmx_evals = {}
    for key in ("stock_compat__stock_deck", "patched__stock_deck", "patched__tuned_deck"):
        vps_p = Path(ge_cells[key]["artifact"])
        ge_proto = {
            "_inputs_root": str(ge_inp_dir),
            "element": "Ge", "xc": "pz", "relativity": "scalar", "valence_electrons": 4,
            "ecutwfc": 60.0, "ecutrho": 240.0, "base_k_mesh": [4, 4, 4],
            "convergence": {"base_k_mesh": [4, 4, 4], "tolerance_fraction": 0.2,
                            "levels": [{"ecutrho": 300.0, "k_mesh": [4, 4, 4]}]},
            "benchmarks": [
                {"id": "diamond-eq", "split": "train", "input": "diamond-eq.in", "relative_to": "diamond-c94",
                 "tolerances": {"relative_energy_Ry_atom": 0.005}, "reference": {"energy_Ry": 0.0}},
                {"id": "diamond-c94", "split": "train", "input": "diamond-c94.in", "relative_to": "diamond-eq",
                 "tolerances": {"relative_energy_Ry_atom": 0.005}, "reference": {"energy_Ry": 0.0}},
            ],
        }
        res_omx = consumer.assess_native_artifact(
            fmt="openmx", artifact_path=vps_p, protocol=ge_proto, output_dir=d / f"omx_ge_{key}",
            element="Ge", xc="pz", rel="scalar", consumer="openmx", split="train",
        )
        lvl = (res_omx.get("levels") or [{}])[-1].get("assessment", {}).get("cases", [])
        c94_meas = next((c.get("measured_relative_energy_Ry_atom") for c in lvl if c.get("id") == "diamond-c94"), None)
        ge_openmx_evals[key] = {
            "resolved": res_omx.get("resolved"),
            "c94_deltaE_meV_atom": round(c94_meas * HA_TO_MEV, 4) if c94_meas is not None else None,
            "drift": res_omx.get("drift"),
            "cost_s": round(res_omx.get("cost_seconds") or 0.0, 3),
        }

    return {
        "engine": "adpack",
        "upstream_strict_c99_build_failed": build_entry("adpack", "stock")["returncode"] != 0,
        "defect_no_nt": defect_no_nt,
        "defect_err_exit": defect_err_exit,
        "be_timing_pre0003_vs_0003": {k: v for k, v in be_timing.items() if k not in ("a_last", "b_last")},
        "be_vps_max_abs_diff": vps_diff,
        "be_pao_max_abs_diff": be_pao_diff,
        "be_2x2": be_cells,
        "be_pao_parity": be_pao_cells,
        "ge_2x2": ge_cells,
        "ge_vps_max_abs_diff_stock_vs_patched": ge_diff,
        "ge_openmx_downstream": ge_openmx_evals,
        "decision": "ADOPTED (0001+0002+0003)",
    }


def audit_gth(si_ctx: dict) -> dict:
    print("== Auditing GTH ==", flush=True)
    d = WORK / "gth"
    d.mkdir(parents=True, exist_ok=True)
    stock_pfx = build_prefix("gth", "stock")
    patched_pfx = build_prefix("gth", "patched")
    o3_pfx = build_prefix("gth", "patched_o3")

    # 1. Seed support, compiler warnings, -cpp atom.ae parity, error stop exit code
    seed_check = {}
    for label, pfx in (("stock", stock_pfx), ("patched", patched_pfx), ("patched_o3", o3_pfx)):
        px = pfx / "bin/pseudo.x"
        rc, _, out, err = run_cmd([str(px), "--pf-seed-info"], cwd=d, timeout=10)
        seed_check[label] = {"rc": rc, "supported": "PseudoForge GTH seed support" in out}

    # Test missing atom.ae error exit: stock stops 0, patched stops 1
    err_exit = {}
    for label, pfx in (("stock", stock_pfx), ("patched", patched_pfx)):
        rd = d / f"err_{label}"
        rd.mkdir(parents=True, exist_ok=True)
        (rd / "atom.ae").write_text("CORRUPT_HEADER\n")
        rc, _, out, err = run_cmd([str(pfx / "bin/pseudo.x")], cwd=rd, timeout=15)
        err_exit[label] = {"rc": rc, "out_tail": (out + err).splitlines()[-3:]}

    # Check atom.x -cpp difference (ai = _NIST vs Goedecker)
    atom_dat = sorted((ROOT / "data/params/cp2k-gth/generate/pbe/Si").rglob("atom.dat"))[0]
    atom_outputs = {}
    for label, pfx in (("stock_nocpp", stock_pfx), ("patched_cpp", patched_pfx)):
        rd = d / f"atom_{label}"
        rd.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(atom_dat, rd / "atom.dat")
        rc, dt, out, err = run_cmd([str(pfx / "bin/atom.x"), "Si"], cwd=rd, timeout=60)
        atom_outputs[label] = {"rc": rc, "ae": str(rd / "atom.ae"), "ae_sha256": sha256_file(rd / "atom.ae")}
    ae_diff, _ = numeric_file_max_diff(Path(atom_outputs["stock_nocpp"]["ae"]), Path(atom_outputs["patched_cpp"]["ae"]))

    # 2. 2x2 + O3 refit matrix on Si + unaffected C control + repeatability timing
    cells = {}
    for sname, pfx, extra_seed in (
        ("stock", stock_pfx, []),
        ("patched", patched_pfx, ["--refit-seed", "73"]),
        ("patched_o3", o3_pfx, ["--refit-seed", "73"]),
    ):
        for dname, xtra in (
            ("stock_deck", ["--refit", "--refit-cycles", "5"]),
            ("tuned_deck", ["--refit", "--refit-cycles", "10", "--engine-option", "fit.eigenvalue_weight=2.0"]),
        ):
            key = f"{sname}__{dname}"
            cells[key] = gen_with_prefix(pfx, element="Si", family="nc", engine="gth", profile="cp2k-gth",
                                         xc="pbe", rel="scalar", fmt="gth", out_dir=d / f"si_{key}",
                                         extra_args=extra_seed + xtra)

    # Alternating refit timing O2 vs O3 (using exact same seed=73!)
    gth_timing = alternating_time(
        lambda i: (lambda r: (r["wall_s"], r))(gen_with_prefix(
            patched_pfx, element="Si", family="nc", engine="gth", profile="cp2k-gth",
            xc="pbe", rel="scalar", fmt="gth", out_dir=d / f"t_o2_{i}", extra_args=["--refit", "--refit-cycles", "3", "--refit-seed", "73"])),
        lambda i: (lambda r: (r["wall_s"], r))(gen_with_prefix(
            o3_pfx, element="Si", family="nc", engine="gth", profile="cp2k-gth",
            xc="pbe", rel="scalar", fmt="gth", out_dir=d / f"t_o3_{i}", extra_args=["--refit", "--refit-cycles", "3", "--refit-seed", "73"])),
        repeats=3,
    )

    abinit_evals = {}
    for key in ("stock__stock_deck", "patched__stock_deck", "stock__tuned_deck", "patched__tuned_deck", "patched_o3__stock_deck"):
        if cells[key]["artifact"]:
            abinit_evals[key] = eval_native("gth", Path(cells[key]["artifact"]), si_ctx, d / f"ab_{key}", "abinit",
                                            ecutwfc=50.0, levels=[{"ecutwfc": 65.0, "k_mesh": [6, 6, 6]},
                                                                  {"ecutwfc": 65.0, "k_mesh": [10, 10, 10]}])
    # Converged 5^3 CP2K check on stock vs patched vs tuned (avoid Phase 2 4^3 underconvergence!)
    cp2k_evals = {}
    for key in ("stock__stock_deck", "patched__stock_deck", "patched__tuned_deck"):
        if cells[key]["artifact"]:
            cp2k_evals[key] = eval_native("gth", Path(cells[key]["artifact"]), si_ctx, d / f"cp2k_{key}", "cp2k",
                                          ecutwfc=60.0, ecutrho=300.0, base_k=[5, 5, 5],
                                          levels=[{"ecutrho": 400.0, "k_mesh": [5, 5, 5]}])

    c_ctrl_stock = gen_with_prefix(stock_pfx, element="C", family="nc", engine="gth", profile="cp2k-gth",
                                   xc="pbe", rel="scalar", fmt="gth", out_dir=d / "c_stock", extra_args=["--refit", "--refit-cycles", "5"])
    c_ctrl_patched = gen_with_prefix(patched_pfx, element="C", family="nc", engine="gth", profile="cp2k-gth",
                                     xc="pbe", rel="scalar", fmt="gth", out_dir=d / "c_patched", extra_args=["--refit", "--refit-cycles", "5", "--refit-seed", "73"])

    return {
        "engine": "gth",
        "warnings_stock_vs_patched": (build_entry("gth", "stock")["warning_count"], build_entry("gth", "patched")["warning_count"]),
        "seed_support": seed_check,
        "defect_err_exit": err_exit,
        "atom_ae_max_diff_nocpp_vs_cpp": ae_diff,
        "si_2x2": cells,
        "timing_o2_vs_o3": {k: v for k, v in gth_timing.items() if k not in ("a_last", "b_last")},
        "si_abinit_downstream": abinit_evals,
        "si_cp2k_5x5x5_downstream": cp2k_evals,
        "c_control": {"stock": c_ctrl_stock, "patched": c_ctrl_patched},
        "decision": "ADOPTED (-cpp + 0001 + 0002; test -O3 effect on fitness)",
    }


def audit_uspp(si_ctx: dict) -> dict:
    print("== Auditing USPP ==", flush=True)
    d = WORK / "uspp"
    d.mkdir(parents=True, exist_ok=True)
    stock_pfx = build_prefix("uspp", "stock")
    patched_pfx = build_prefix("uspp", "patched")
    o3_pfx = build_prefix("uspp", "patched_o3")

    # 1. Prepare Si USPP deck via pseudoforge prepare so we can test bounds error (rcut > mesh)
    st_si = d / "prepare_si"
    if st_si.exists(): shutil.rmtree(st_si)
    run_cmd([str(ROOT / "pseudoforge"), "prepare", "-e", "Si", "-t", "us", "-p", "gbrv",
             "--engine", "uspp", "-x", "pbe", "-r", "scalar", "-o", str(st_si)],
            env=env_for_prefix(stock_pfx), timeout=60)
    bad_rc = {}
    ae_inp = st_si / "inputs/Si.ae.adat"
    ps_inp_orig = st_si / "inputs/Si.ps.adat"
    # Stage 1 AE run once
    ae_wd = d / "ae_stage"
    ae_wd.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(ae_inp, ae_wd / "Si.ae.adat")
    rc_ae, _, _, _ = run_cmd([str(stock_pfx / "bin/runatom.x"), "Si.ae.adat", "Si.ae.out", "Si.ae", "Si.ae.atwf", "Si.ae.logd", "dummy"], cwd=ae_wd, timeout=30)
    for label, pfx in (("stock", stock_pfx), ("patched", patched_pfx)):
        rd = d / f"err_{label}"
        if rd.exists(): shutil.rmtree(rd)
        rd.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(ae_wd / "Si.ae", rd / "Si.ae")
        lines = ps_inp_orig.read_text().splitlines()
        new_lines = []
        boosted = False
        for idx, ln in enumerate(lines):
            if not boosted and idx >= 6 and re.match(r"^\s*\d+\s+\d+\s+\d+\.\d+", ln):
                ln = re.sub(r"\d+\.\d+", "999.0", ln)
                boosted = True
            new_lines.append(ln)
        (rd / "Si.ps.adat").write_text("\n".join(new_lines) + "\n")
        cmd = [str(pfx / "bin/runatom.x"), "Si.ps.adat", "err.out", "Si.ae", "err.atwf", "err.logd", "err.uspp"]
        rc, _, out, err = run_cmd(cmd, cwd=rd, timeout=20)
        err_rc_detail = (out + err + ((rd / "err.out").read_text(errors="replace") if (rd / "err.out").exists() else ""))
        bad_rc[label] = {"rc": rc, "ae_rc": rc_ae, "found_illegal": "illegal" in err_rc_detail, "tail": err_rc_detail.splitlines()[-4:]}

    # 2. 2x2 + O3 matrix on Si (+ Mg unaffected control)
    cells = {}
    for sname, pfx in (("stock", stock_pfx), ("patched", patched_pfx), ("patched_o3", o3_pfx)):
        for dname, xtra in (("stock_deck", []), ("tuned_deck", ["--rcut-scale", "0.90"])):
            key = f"{sname}__{dname}"
            cells[key] = gen_with_prefix(pfx, element="Si", family="us", engine="uspp", profile="gbrv",
                                         xc="pbe", rel="scalar", fmt="upf", out_dir=d / f"si_{key}", extra_args=xtra)

    timing = alternating_time(
        lambda i: (lambda r: (r["wall_s"], r))(gen_with_prefix(
            patched_pfx, element="Si", family="us", engine="uspp", profile="gbrv",
            xc="pbe", rel="scalar", fmt="upf", out_dir=d / f"t_o2_{i}")),
        lambda i: (lambda r: (r["wall_s"], r))(gen_with_prefix(
            o3_pfx, element="Si", family="us", engine="uspp", profile="gbrv",
            xc="pbe", rel="scalar", fmt="upf", out_dir=d / f"t_o3_{i}")),
        repeats=3,
    )
    qe_evals = {}
    for key in ("stock__stock_deck", "patched__stock_deck", "patched__tuned_deck", "patched_o3__stock_deck"):
        if cells[key]["artifact"]:
            qe_evals[key] = eval_qe(Path(cells[key]["artifact"]), si_ctx, d / f"qe_{key}", ecutwfc=50.0, dual=8.0)

    upf_diff_o2_o3, _ = numeric_file_max_diff(
        Path(cells["patched__stock_deck"]["artifact"]),
        Path(cells["patched_o3__stock_deck"]["artifact"]),
    )
    mg_stock = gen_with_prefix(stock_pfx, element="Mg", family="us", engine="uspp", profile="gbrv",
                               xc="pbe", rel="scalar", fmt="upf", out_dir=d / "mg_stock")
    mg_patched = gen_with_prefix(patched_pfx, element="Mg", family="us", engine="uspp", profile="gbrv",
                                 xc="pbe", rel="scalar", fmt="upf", out_dir=d / "mg_patched")

    return {
        "engine": "uspp",
        "defect_bounds_error_exit": bad_rc,
        "si_2x2": cells,
        "timing_o2_vs_o3": {k: v for k, v in timing.items() if k not in ("a_last", "b_last")},
        "upf_max_diff_o2_vs_o3": upf_diff_o2_o3,
        "si_qe_downstream": qe_evals,
        "mg_control": {"stock": mg_stock, "patched": mg_patched},
        "decision": "ADOPTED (0001; retain -O2 per upstream safety)",
    }


def audit_fhi98pp(si_ctx: dict) -> dict:
    print("== Auditing fhi98PP ==", flush=True)
    d = WORK / "fhi98pp"
    d.mkdir(parents=True, exist_ok=True)
    stock_pfx = build_prefix("fhi98pp", "stock")
    patched_pfx = build_prefix("fhi98pp", "patched")
    o3_pfx = build_prefix("fhi98pp", "patched_o3")

    # 1. Defect test: bad fort.22 -> stock returns rc=0, patched returns rc=1
    st_dir = d / "prepare_si"
    if st_dir.exists(): shutil.rmtree(st_dir)
    run_cmd([str(ROOT / "pseudoforge"), "prepare", "-e", "Si", "-t", "nc", "-p", "pseudoforge-auto",
             "--engine", "fhi98pp", "-x", "pbe", "-r", "scalar", "-o", str(st_dir)],
            env=env_for_prefix(stock_pfx), timeout=60)
    err_exit = {}
    for label, pfx in (("stock", stock_pfx), ("patched", patched_pfx)):
        rd = d / f"err_{label}"
        if rd.exists(): shutil.rmtree(rd)
        rd.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(st_dir / "inputs/Si.fort20", rd / "fort.20")
        txt = (st_dir / "inputs/Si.ini").read_text()
        (rd / "fort.22").write_text(re.sub(r"(\n\s*\d+\s+)[TtHh]\b", r"\1'Z'", txt, count=1))
        rc, dt, out, err = run_cmd([str(pfx / "bin/fhipp.x")], cwd=rd, timeout=20)
        f23 = (rd / "fort.23").read_text(errors="replace") if (rd / "fort.23").exists() else ""
        err_exit[label] = {"rc": rc, "combined_tail": (out + err + f23).splitlines()[-4:]}

    # 2. 2x2 + O3 matrix on Si (+ Al control) using pseudoforge-auto (pbe)
    cells = {}
    for sname, pfx in (("stock", stock_pfx), ("patched", patched_pfx), ("patched_o3", o3_pfx)):
        for dname, xtra in (("stock_deck", []), ("tuned_deck", ["--channel-rc", "s:1.75", "--channel-rc", "p:1.95"])):
            key = f"{sname}__{dname}"
            cells[key] = gen_with_prefix(pfx, element="Si", family="nc", engine="fhi98pp", profile="pseudoforge-auto",
                                         xc="pbe", rel="scalar", fmt="cpi", out_dir=d / f"si_{key}", extra_args=xtra)

    timing = alternating_time(
        lambda i: (lambda r: (r["wall_s"], r))(gen_with_prefix(
            patched_pfx, element="Si", family="nc", engine="fhi98pp", profile="pseudoforge-auto",
            xc="pbe", rel="scalar", fmt="cpi", out_dir=d / f"t_o2_{i}")),
        lambda i: (lambda r: (r["wall_s"], r))(gen_with_prefix(
            o3_pfx, element="Si", family="nc", engine="fhi98pp", profile="pseudoforge-auto",
            xc="pbe", rel="scalar", fmt="cpi", out_dir=d / f"t_o3_{i}")),
        repeats=3,
    )
    ab_evals = {}
    for key in ("stock__stock_deck", "patched__stock_deck", "patched__tuned_deck", "patched_o3__stock_deck"):
        if cells[key]["artifact"]:
            ab_evals[key] = eval_native("cpi", Path(cells[key]["artifact"]), si_ctx, d / f"ab_{key}", "abinit",
                                        project_dir=d / f"si_{key}", ecutwfc=50.0)
    cpi_diff_o2_o3, _ = numeric_file_max_diff(
        Path(cells["patched__stock_deck"]["artifact"]),
        Path(cells["patched_o3__stock_deck"]["artifact"]),
    )
    al_stock = gen_with_prefix(stock_pfx, element="Al", family="nc", engine="fhi98pp", profile="pseudoforge-auto",
                               xc="pbe", rel="scalar", fmt="cpi", out_dir=d / "al_stock")
    al_patched = gen_with_prefix(patched_pfx, element="Al", family="nc", engine="fhi98pp", profile="pseudoforge-auto",
                                 xc="pbe", rel="scalar", fmt="cpi", out_dir=d / "al_patched")
    return {
        "engine": "fhi98pp",
        "defect_err_exit": err_exit,
        "si_2x2": cells,
        "timing_o2_vs_o3": {k: v for k, v in timing.items() if k not in ("a_last", "b_last")},
        "cpi_max_diff_o2_vs_o3": cpi_diff_o2_o3,
        "al_control": {"stock": al_stock, "patched": al_patched},
        "si_abinit_downstream": ab_evals,
        "decision": "ADOPTED (0001; retain -O2 or -O3 parity)",
    }


def audit_oncvpsp(si_ctx: dict) -> dict:
    print("== Auditing ONCVPSP ==", flush=True)
    d = WORK / "oncvpsp"
    d.mkdir(parents=True, exist_ok=True)
    stock_pfx = build_prefix("oncvpsp", "stock")
    patched_pfx = build_prefix("oncvpsp", "patched")
    o2_ieee = build_prefix("oncvpsp", "patched_o2_ieee")
    o3_ieee = build_prefix("oncvpsp", "patched_o3_ieee")

    st_dir = d / "prepare_si"
    if st_dir.exists(): shutil.rmtree(st_dir)
    run_cmd([str(ROOT / "pseudoforge"), "prepare", "-e", "Si", "-t", "nc", "-p", "sg15",
             "--engine", "oncvpsp", "-x", "pbe", "-r", "scalar", "-o", str(st_dir)],
            env=env_for_prefix(stock_pfx), timeout=60)
    si_in = sorted((st_dir / "inputs").glob("*"))[0]

    # 1. Defect test: unsupported UPF iexc (-106012 via seekable file stdin) & debl=0 format bug
    err_exit = {}
    bad_xc_path = d / "bad_xc.dat"
    bad_xc_path.write_text(re.sub(r"(?m)^(\s*Si\s+14\.00\s+3\s+2\s+)4(\s+)both", r"\g<1>-106012\g<2>upf", si_in.read_text()))
    parts = si_in.read_text().split("VANDERBILT")
    bad_debl_path = d / "bad_debl.dat"
    bad_debl_path.write_text(parts[0] + "VANDERBILT" + re.sub(r"(?m)^(\s*0\s+2\s+)\S+", r"\g<1>0.0", parts[1], count=1))
    for label, pfx in (("stock", stock_pfx), ("patched", patched_pfx)):
        rc1, _, out1, err1 = run_cmd([str(pfx / "bin/oncvpsp.x")], cwd=d, stdin_file=bad_xc_path, timeout=20)
        rc2, _, out2, err2 = run_cmd([str(pfx / "bin/oncvpsp.x")], cwd=d, stdin_file=bad_debl_path, timeout=20)
        err_exit[label] = {
            "badxc_rc": rc1, "badxc_tail": (out1 + err1).splitlines()[-3:],
            "debl0_rc": rc2, "debl0_tail": (out2 + err2).splitlines()[-4:],
        }

    # 2. 4 compiler variants x 2 decks on Si (+ C control & Fe hard case)
    cells = {}
    for sname, pfx in (("stock", stock_pfx), ("patched", patched_pfx), ("o2_ieee", o2_ieee), ("o3_ieee", o3_ieee)):
        for dname, xtra in (
            ("stock_deck", []),
            ("tuned_deck", ["--rcut-scale", "0.94", "--engine-option", "qcut.s=8.0", "--engine-option", "qcut.p=8.0"]),
        ):
            key = f"{sname}__{dname}"
            cells[key] = gen_with_prefix(pfx, element="Si", family="nc", engine="oncvpsp", profile="sg15",
                                         xc="pbe", rel="scalar", fmt="upf", out_dir=d / f"si_{key}", extra_args=xtra)

    timing = alternating_time(
        lambda i: (lambda r: (r["wall_s"], r))(gen_with_prefix(
            stock_pfx, element="Fe", family="nc", engine="oncvpsp", profile="sg15",
            xc="pbe", rel="scalar", fmt="upf", out_dir=d / f"fe_fast_{i}")),
        lambda i: (lambda r: (r["wall_s"], r))(gen_with_prefix(
            o3_ieee, element="Fe", family="nc", engine="oncvpsp", profile="sg15",
            xc="pbe", rel="scalar", fmt="upf", out_dir=d / f"fe_o3ieee_{i}")),
        repeats=3,
    )
    ffast_diff, _ = numeric_file_max_diff(
        Path(cells["stock__stock_deck"]["artifact"]),
        Path(cells["o3_ieee__stock_deck"]["artifact"]),
    )
    qe_evals = {}
    for key in ("stock__stock_deck", "patched__stock_deck", "o3_ieee__stock_deck", "o3_ieee__tuned_deck"):
        if cells[key]["artifact"]:
            qe_evals[key] = eval_qe(Path(cells[key]["artifact"]), si_ctx, d / f"qe_{key}", ecutwfc=60.0, dual=4.0)

    c_stock = gen_with_prefix(stock_pfx, element="C", family="nc", engine="oncvpsp", profile="sg15",
                              xc="pbe", rel="scalar", fmt="upf", out_dir=d / "c_stock")
    c_patched = gen_with_prefix(o3_ieee, element="C", family="nc", engine="oncvpsp", profile="sg15",
                                xc="pbe", rel="scalar", fmt="upf", out_dir=d / "c_patched")

    return {
        "engine": "oncvpsp",
        "defect_err_exit": err_exit,
        "si_4x2": cells,
        "fe_timing_fastmath_vs_o3ieee": {k: v for k, v in timing.items() if k not in ("a_last", "b_last")},
        "upf_max_diff_fastmath_vs_o3ieee": ffast_diff,
        "si_qe_downstream": qe_evals,
        "c_control": {"stock": c_stock, "patched_o3_ieee": c_patched},
        "decision": "ADOPTED (0001; compare -ffast-math vs -fno-fast-math precision/speed)",
    }


def audit_opium(si_ctx: dict) -> dict:
    print("== Auditing OPIUM ==", flush=True)
    d = WORK / "opium"
    d.mkdir(parents=True, exist_ok=True)
    stock_pfx = build_prefix("opium", "stock")
    patched_pfx = build_prefix("opium", "patched")
    mix_pfx = build_prefix("opium", "patched_o3_mix")

    # 1. Defect 1: Fe d-shell FHI writer SIGSEGV on unpatched archive stock vs clean PASS on patched!
    fe_defect = {}
    for label, pfx in (("stock", stock_pfx), ("patched", patched_pfx), ("patched_o3_mix", mix_pfx)):
        fe_defect[label] = gen_with_prefix(pfx, element="Fe", family="nc", engine="opium", profile="opium",
                                           xc="pbe", rel="scalar", fmt="fhi", out_dir=d / f"fe_fhi_{label}")

    # 2. Defect 2: non-zero exit on broken BESSEL (optsolve.F:109) -> stock exits rc=0, patched exits rc=1
    st_dir = d / "prepare_si"
    if st_dir.exists(): shutil.rmtree(st_dir)
    run_cmd([str(ROOT / "pseudoforge"), "prepare", "-e", "Si", "-t", "nc", "-p", "opium",
             "--engine", "opium", "-x", "pbe", "-r", "scalar", "-o", str(st_dir)],
            env=env_for_prefix(patched_pfx), timeout=60)
    si_param = sorted((st_dir / "inputs").glob("*.param"))[0]
    err_exit = {}
    for label, pfx in (("stock", stock_pfx), ("patched", patched_pfx)):
        rd = d / f"err_{label}"
        rd.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(si_param, rd / "si.param")
        (rd / "BESSEL").write_text("")
        rc, _, out, err = run_cmd([str(pfx / "bin/opium"), "si.param", "bad.log", "all", "upf"], cwd=rd, timeout=20)
        err_exit[label] = {"rc": rc, "out_tail": (out + err).splitlines()[-3:]}

    # 3. 2x2 + O3/maxit/mixing matrix on Si (control) + Fe (upf)
    cells = {}
    for sname, pfx in (("stock", stock_pfx), ("patched", patched_pfx), ("patched_o3_mix", mix_pfx)):
        for dname, xtra in (
            ("stock_deck", []),
            ("tuned_deck", ["--rcut-scale", "0.94", "--engine-option", "opt.qcut.s=7.5", "--engine-option", "opt.qcut.p=7.5"]),
        ):
            key = f"{sname}__{dname}"
            cells[key] = gen_with_prefix(pfx, element="Si", family="nc", engine="opium", profile="opium",
                                         xc="pbe", rel="scalar", fmt="upf", out_dir=d / f"si_{key}", extra_args=xtra)

    # Fe (srl, upf) timing & SCF test between patched (-O2, 0.9 mix, maxit=1000) and patched_o3_mix (-O3, 0.3 mix, maxit=15000)
    fe_timing = alternating_time(
        lambda i: (lambda r: (r["wall_s"], r))(gen_with_prefix(
            patched_pfx, element="Fe", family="nc", engine="opium", profile="opium",
            xc="pbe", rel="scalar", fmt="upf", out_dir=d / f"fe_p2_{i}")),
        lambda i: (lambda r: (r["wall_s"], r))(gen_with_prefix(
            mix_pfx, element="Fe", family="nc", engine="opium", profile="opium",
            xc="pbe", rel="scalar", fmt="upf", out_dir=d / f"fe_mix_{i}")),
        repeats=3,
    )
    qe_evals = {}
    for key in ("stock__stock_deck", "patched__stock_deck", "patched__tuned_deck", "patched_o3_mix__stock_deck"):
        if cells[key]["artifact"]:
            qe_evals[key] = eval_qe(Path(cells[key]["artifact"]), si_ctx, d / f"qe_{key}", ecutwfc=60.0, dual=4.0)

    return {
        "engine": "opium",
        "defect_fe_dshell_fhi": fe_defect,
        "defect_err_exit": err_exit,
        "si_2x2": cells,
        "fe_timing_o2_vs_o3_mix": {k: v for k, v in fe_timing.items() if k not in ("a_last", "b_last")},
        "si_qe_downstream": qe_evals,
        "decision": "ADOPTED (0001+0002; report -O3 + maxit=15000 + mixing=0.3 isolated ablation)",
    }


def audit_atompaw(si_ctx: dict) -> dict:
    print("== Auditing AtomPAW ==", flush=True)
    d = WORK / "atompaw"
    d.mkdir(parents=True, exist_ok=True)
    stock_pfx = build_prefix("atompaw", "stock")
    patched_pfx = build_prefix("atompaw", "patched")
    o2_pfx = build_prefix("atompaw", "patched_o2")

    st_dir = d / "prepare_si"
    if st_dir.exists(): shutil.rmtree(st_dir)
    run_cmd([str(ROOT / "pseudoforge"), "prepare", "-e", "Si", "-t", "paw", "-p", "atompaw",
             "--engine", "atompaw", "-x", "pbe", "-r", "scalar", "-o", str(st_dir)],
            env=env_for_prefix(stock_pfx), timeout=60)
    si_in = sorted((st_dir / "inputs").glob("*"))
    si_deck = max([f for f in si_in if f.is_file()], key=lambda p: p.stat().st_size, default=None)

    # 1. Defect test: bad CLI option + unrecognized menu BADCMD + unsupported R2SCAN UPFOUT
    err_exit = {}
    if si_deck:
        bad_cmd_deck = re.sub(r"(?im)^(UPFOUT|PWSCFOUT)", "BADCMD\nUPFOUT", si_deck.read_text(), count=1)
        bad_xc_deck = re.sub(r"(?im)^GGA-PBE", "XC_MGGA_X_R2SCAN+XC_MGGA_C_R2SCAN", si_deck.read_text(), count=1)
    else:
        bad_cmd_deck = bad_xc_deck = "BAD"
    for label, pfx in (("stock", stock_pfx), ("patched", patched_pfx)):
        rd1 = d / f"err_cmd_{label}"
        rd1.mkdir(parents=True, exist_ok=True)
        rc1, _, out1, err1 = run_cmd([str(pfx / "bin/atompaw")], cwd=rd1, stdin_text=bad_cmd_deck, timeout=30)
        rd2 = d / f"err_upf_{label}"
        rd2.mkdir(parents=True, exist_ok=True)
        rc2, _, out2, err2 = run_cmd([str(pfx / "bin/atompaw")], cwd=rd2, stdin_text=bad_xc_deck, timeout=30)
        err_exit[label] = {
            "badcmd_rc": rc1, "badcmd_tail": (out1 + err1).splitlines()[-3:],
            "unsupported_upf_rc": rc2, "unsupported_upf_tail": (out2 + err2).splitlines()[-4:],
        }

    # 2. 2x2 + O2 vs O3 matrix on Si (+ Li r2scan paw-xml control)
    cells = {}
    for sname, pfx in (("stock", stock_pfx), ("patched", patched_pfx), ("patched_o2", o2_pfx)):
        for dname, xtra in (
            ("stock_deck", []),
            ("tuned_deck", ["--rcut-scale", "0.92"]),
        ):
            key = f"{sname}__{dname}"
            cells[key] = gen_with_prefix(pfx, element="Si", family="paw", engine="atompaw", profile="atompaw",
                                         xc="pbe", rel="scalar", fmt="upf,paw-xml", out_dir=d / f"si_{key}", extra_args=xtra)

    timing = alternating_time(
        lambda i: (lambda r: (r["wall_s"], r))(gen_with_prefix(
            patched_pfx, element="Si", family="paw", engine="atompaw", profile="atompaw",
            xc="pbe", rel="scalar", fmt="upf", out_dir=d / f"t_o3_{i}")),
        lambda i: (lambda r: (r["wall_s"], r))(gen_with_prefix(
            o2_pfx, element="Si", family="paw", engine="atompaw", profile="atompaw",
            xc="pbe", rel="scalar", fmt="upf", out_dir=d / f"t_o2_{i}")),
        repeats=3,
    )
    qe_evals = {}
    for key in ("stock__stock_deck", "patched__stock_deck", "patched__tuned_deck", "patched_o2__stock_deck"):
        if cells[key]["artifact"]:
            qe_evals[key] = eval_qe(Path(cells[key]["artifact"]), si_ctx, d / f"qe_{key}", ecutwfc=60.0, dual=8.0)

    li_stock = gen_with_prefix(stock_pfx, element="Li", family="paw", engine="atompaw", profile="atompaw",
                               xc="r2scan", rel="scalar", fmt="paw-xml", out_dir=d / "li_r2scan_stock")
    li_patched = gen_with_prefix(patched_pfx, element="Li", family="paw", engine="atompaw", profile="atompaw",
                                 xc="r2scan", rel="scalar", fmt="paw-xml", out_dir=d / "li_r2scan_patched")

    return {
        "engine": "atompaw",
        "defect_err_exit": err_exit,
        "si_2x2": cells,
        "timing_o3_vs_o2": {k: v for k, v in timing.items() if k not in ("a_last", "b_last")},
        "si_qe_downstream": qe_evals,
        "li_r2scan_control": {"stock": li_stock, "patched": li_patched},
        "decision": "ADOPTED (0001; retain -O3 default)",
    }


def audit_ape(si_ctx: dict) -> dict:
    print("== Auditing APE ==", flush=True)
    d = WORK / "ape"
    d.mkdir(parents=True, exist_ok=True)
    stock_pfx = build_prefix("ape", "stock")
    patched_pfx = build_prefix("ape", "patched")
    o2_pfx = build_prefix("ape", "patched_o2")

    # 1. Defect test: invalid CalculationMode -> stock write_fatal exits rc=0; patched exits rc=1;
    # Also test negative LogDerivativeEnergyStep = -0.1
    st_dir = d / "prepare_si"
    if st_dir.exists(): shutil.rmtree(st_dir)
    run_cmd([str(ROOT / "pseudoforge"), "prepare", "-e", "Si", "-t", "nc", "-p", "pseudoforge-auto",
             "--engine", "ape", "-x", "pbe", "-r", "scalar", "-o", str(st_dir)],
            env=env_for_prefix(stock_pfx), timeout=60)
    inps = list((st_dir / "inputs").glob("*.ape"))
    inp_ape = inps[0] if inps else None
    base_txt = inp_ape.read_text() if inp_ape and inp_ape.exists() else ""
    err_exit = {}
    for label, pfx in (("stock", stock_pfx), ("patched", patched_pfx)):
        rd1 = d / f"err_fatal_{label}"
        rd1.mkdir(parents=True, exist_ok=True)
        bad_tol = "CalculationMode = ae\nNuclearCharge = 14\nEigenSolverTolerance = -1.0\n"
        rc1, _, out1, err1 = run_cmd([str(pfx / "bin/ape")], cwd=rd1, stdin_text=bad_tol, timeout=20)
        rd2 = d / f"err_de_{label}"
        rd2.mkdir(parents=True, exist_ok=True)
        neg_de = base_txt + "\nLogDerivativeEnergyStep = -0.1\n"
        rc2, _, out2, err2 = run_cmd([str(pfx / "bin/ape")], cwd=rd2, stdin_text=neg_de, timeout=45)
        err_exit[label] = {
            "fatal_rc": rc1, "fatal_err": err1.splitlines()[:4],
            "neg_de_rc": rc2, "neg_de_err": err2.splitlines()[-4:],
        }

    # 2. Prepare tuned APE deck with tighter tolerances (EigenSolverTolerance=1e-10, PPCalculationTolerance=1e-8)
    tuned_inp_dir = d / "tuned_si_params"
    tuned_inp_dir.mkdir(parents=True, exist_ok=True)
    run_cmd([str(ROOT / "pseudoforge"), "prepare", "-e", "Si", "-t", "nc", "-p", "pseudoforge-auto",
             "--engine", "ape", "-x", "pbe", "-r", "scalar", "-o", str(tuned_inp_dir)],
            env=env_for_prefix(patched_pfx), timeout=60)
    # Inject tighter solver tolerances in prepared inp.ape if present
    for f in (tuned_inp_dir / "inputs").glob("*.ape"):
        f.write_text(f.read_text() + "\nEigenSolverTolerance = 1e-10\nPPCalculationTolerance = 1e-8\n")

    cells = {}
    for sname, pfx in (("stock", stock_pfx), ("patched", patched_pfx), ("patched_o2", o2_pfx)):
        for dname, xtra in (("stock_deck", []), ("tuned_deck", ["--rcut-scale", "0.92"])):
            key = f"{sname}__{dname}"
            cells[key] = gen_with_prefix(pfx, element="Si", family="nc", engine="ape", profile="pseudoforge-auto",
                                         xc="pbe", rel="scalar", fmt="upf", out_dir=d / f"si_{key}", extra_args=xtra)

    # Also test exact prepared tighter-tolerance deck on patched
    cells["patched__tol_1e10"] = gen_with_prefix(
        patched_pfx, element="Si", family="nc", engine="ape", profile="pseudoforge-auto",
        xc="pbe", rel="scalar", fmt="upf", out_dir=d / "si_patched_tol1e10",
        extra_args=["--params", str(tuned_inp_dir / "inputs")] if (tuned_inp_dir / "inputs").exists() else [],
    )

    timing = alternating_time(
        lambda i: (lambda r: (r["wall_s"], r))(gen_with_prefix(
            patched_pfx, element="Si", family="nc", engine="ape", profile="pseudoforge-auto",
            xc="pbe", rel="scalar", fmt="upf", out_dir=d / f"t_o3_{i}")),
        lambda i: (lambda r: (r["wall_s"], r))(gen_with_prefix(
            o2_pfx, element="Si", family="nc", engine="ape", profile="pseudoforge-auto",
            xc="pbe", rel="scalar", fmt="upf", out_dir=d / f"t_o2_{i}")),
        repeats=3,
    )
    qe_evals = {}
    for key in ("stock__stock_deck", "patched__stock_deck", "patched__tuned_deck", "patched_o2__stock_deck"):
        if cells[key]["artifact"]:
            qe_evals[key] = eval_qe(Path(cells[key]["artifact"]), si_ctx, d / f"qe_{key}", ecutwfc=60.0, dual=4.0)

    c_stock = gen_with_prefix(stock_pfx, element="C", family="nc", engine="ape", profile="pseudoforge-auto",
                              xc="pbe", rel="scalar", fmt="upf", out_dir=d / "c_stock")
    c_patched = gen_with_prefix(patched_pfx, element="C", family="nc", engine="ape", profile="pseudoforge-auto",
                                xc="pbe", rel="scalar", fmt="upf", out_dir=d / "c_patched")

    return {
        "engine": "ape",
        "defect_err_exit": err_exit,
        "si_2x2": cells,
        "timing_o3_vs_o2": {k: v for k, v in timing.items() if k not in ("a_last", "b_last")},
        "si_qe_downstream": qe_evals,
        "c_control": {"stock": c_stock, "patched": c_patched},
        "decision": "ADOPTED (0001; retain -O3 default)",
    }


def audit_ld1(si_ctx: dict) -> dict:
    print("== Auditing LD1 (QE 7.6 host binary + 7.5 atomic/src) ==", flush=True)
    d = WORK / "ld1"
    d.mkdir(parents=True, exist_ok=True)
    ld1_bin = Path("/opt/espresso/7.6/ld1.x")

    # Verify non-zero exit on malformed input (QE errore)
    rc_bad, _, out_bad, err_bad = run_cmd([str(ld1_bin)], cwd=d, stdin_text="&input badkey=1 /\n", timeout=15)

    # Compare stock vs tightened solver/deck across NC, US, PAW for Si (+ Mg NC control)
    configs = {
        "nc_stock": ("Si", "nc", "psl-high", []),
        "nc_tuned": ("Si", "nc", "psl-high", ["--tr2", "1e-16", "--beta", "0.25", "--nc-form", "separable", "--rcut-scale", "0.92"]),
        "us_stock": ("Si", "us", "psl-high", []),
        "us_tuned": ("Si", "us", "psl-high", ["--tr2", "1e-16", "--beta", "0.25", "--rcut-scale", "0.92"]),
        "paw_stock": ("Si", "paw", "psl-high", []),
        "paw_tuned": ("Si", "paw", "psl-high", ["--tr2", "1e-16", "--beta", "0.25", "--rcut-scale", "0.92"]),
        "mg_nc_stock": ("Mg", "nc", "psl-high", []),
    }
    runs = {}
    qe_evals = {}
    for key, (el, fam, prof, xtra) in configs.items():
        runs[key] = gen_with_prefix(None, element=el, family=fam, engine="ld1", profile=prof,
                                    xc="pbe", rel="scalar", fmt="upf", out_dir=d / f"gen_{key}", extra_args=xtra)
        if el == "Si" and runs[key]["artifact"]:
            dual = 4.0 if fam == "nc" else 8.0
            ecut = 60.0 if fam == "nc" else 50.0
            qe_evals[key] = eval_qe(Path(runs[key]["artifact"]), si_ctx, d / f"qe_{key}", ecutwfc=ecut, dual=dual)

    return {
        "engine": "ld1",
        "source_status": MANIFEST["ld1"],
        "malformed_input_rc": rc_bad,
        "malformed_out_tail": (out_bad + err_bad).splitlines()[-4:],
        "runs": runs,
        "si_qe_downstream": qe_evals,
        "decision": "BINARY-ONLY HOST ASSET (QE source not bundled; audited 7.5 atomic/src; errore exits non-zero)",
    }


def main():
    WORK.mkdir(parents=True, exist_ok=True)
    elk_meta = json.loads(ELK_META_PATH.read_text())
    inp_dir = WORK / "shared-si-inputs"
    inp_dir.mkdir(exist_ok=True)
    v_eq = elk_meta["volumes_A3_cell"]["diamond"]
    deq = inp_dir / "diamond-eq.in"
    dc94 = inp_dir / "diamond-c94.in"
    deq.write_text(qe_template("Si", "28.085", CUBIC["diamond"], v_eq))
    dc94.write_text(qe_template("Si", "28.085", CUBIC["diamond"], v_eq * 0.94))
    si_ctx = {
        "inputs_dir": inp_dir,
        "diamond_eq": deq,
        "diamond_c94": dc94,
        "diamond_ref_ry": elk_meta["results"]["diamond"]["points"][-1]["value_Ry_atom"] * 2.0,
    }

    eng_dir = OUT / "engines"
    eng_dir.mkdir(parents=True, exist_ok=True)
    only_engines = set(os.environ.get("ONLY_ENGINES", "").split(",")) - {""}
    resume_mode = os.environ.get("RESUME_AUDIT", "1") == "1"

    report = {
        "schema_version": 1,
        "si_elk_diamond_c94_ry_2atom": si_ctx["diamond_ref_ry"],
        "engines": {},
    }
    runners = [
        ("adpack", audit_adpack),
        ("gth", audit_gth),
        ("uspp", audit_uspp),
        ("fhi98pp", audit_fhi98pp),
        ("oncvpsp", audit_oncvpsp),
        ("opium", audit_opium),
        ("atompaw", audit_atompaw),
        ("ape", audit_ape),
        ("ld1", audit_ld1),
    ]
    for eng, fn in runners:
        ckpt = eng_dir / f"{eng}.json"
        if only_engines and eng not in only_engines:
            if ckpt.exists():
                report["engines"][eng] = json.loads(ckpt.read_text())
            continue
        if resume_mode and not only_engines and ckpt.exists():
            print(f"Skipping {eng} (cached in {ckpt.name})", flush=True)
            report["engines"][eng] = json.loads(ckpt.read_text())
            continue
        res = fn(si_ctx)
        report["engines"][eng] = res
        ckpt.write_text(json.dumps(res, indent=2) + "\n")

    out_path = OUT / "audit_results.json"
    out_path.write_text(json.dumps(report, indent=2) + "\n")
    print(f"Wrote {out_path}", flush=True)


if __name__ == "__main__":
    main()
