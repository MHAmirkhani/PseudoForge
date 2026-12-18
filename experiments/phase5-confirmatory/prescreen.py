#!/usr/bin/env python3
"""Stage 5A: Criterion A/E all-electron reference & convergence pre-screen (runs BEFORE campaign lock)."""
from __future__ import annotations

import concurrent.futures
import json
import re
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import pf_auto_reference as ar  # noqa: E402
import pf_delta_factor as df  # noqa: E402
import pf_elk_reference as elk_ref  # noqa: E402
import pf_design as design  # noqa: E402
import study  # noqa: E402

RY_KBAR = 147105.0784826  # 1 Ry / bohr^3 in kbar


def _det3(m: list[list[float]]) -> float:
    return (
        m[0][0] * (m[1][1] * m[2][2] - m[1][2] * m[2][1])
        - m[0][1] * (m[1][0] * m[2][2] - m[1][2] * m[2][0])
        + m[0][2] * (m[1][0] * m[2][1] - m[1][1] * m[2][0])
    )


def _clean_elk_scratch(cdir: Path) -> None:
    for heavy in ("STATE.OUT", "EVECFV.OUT", "EVECSV.OUT", "EVALFV.OUT", "EVALSV.OUT", "OCCSV.OUT", "PMAT.OUT"):
        hp = cdir / heavy
        if hp.is_file():
            hp.unlink()


def _binary_elk_in(
    element: str,
    partner: str,
    cell_bohr: list[list[float]],
    positions: list[list[float]],
    k_mesh: int,
    rgkmax: float,
    *,
    tforce: bool = False,
) -> str:
    # Always keep blank lines between Elk keyword blocks so readinput never exits silently with code 0.
    avec_lines = "\n".join(f" {r[0]:.10f} {r[1]:.10f} {r[2]:.10f}" for r in cell_bohr)
    p0, p1 = positions[0], positions[1]
    tforce_block = "tforce\n .true.\n\n" if tforce else ""
    return (
        "highq\n"
        " .true.\n\n"
        "tasks\n"
        " 0\n\n"
        f"{tforce_block}"
        "xctype\n"
        " 20\n\n"
        "avec\n"
        f"{avec_lines}\n\n"
        "scale\n"
        " 1.0\n\n"
        "sppath\n"
        " './'\n\n"
        "atoms\n"
        " 2\n"
        f" '{element}.in'\n"
        " 1\n"
        f" {p0[0]:.6f} {p0[1]:.6f} {p0[2]:.6f} 0 0 0\n"
        f" '{partner}.in'\n"
        " 1\n"
        f" {p1[0]:.6f} {p1[1]:.6f} {p1[2]:.6f} 0 0 0\n\n"
        "ngridk\n"
        f" {k_mesh} {k_mesh} {k_mesh}\n\n"
        "vkloff\n"
        " 0 0 0\n\n"
        "rgkmax\n"
        f" {rgkmax:g}\n\n"
        "gmaxvr\n"
        " 17\n\n"
        "lradstp\n"
        " 1\n\n"
        "epsengy\n"
        " 1.e-7\n\n"
        "epspot\n"
        " 1.e-6\n\n"
        "maxscl\n"
        " 200\n"
    )


def _run_elk_job(task: dict) -> tuple[str, str, dict]:
    cdir = Path(task["cdir"])
    cdir.mkdir(parents=True, exist_ok=True)
    elk_in = task["elk_in"]
    in_path = cdir / "elk.in"
    info_path = cdir / "INFO.OUT"
    if not (in_path.is_file() and info_path.is_file() and not (cdir / "RUNNING").is_file() and in_path.read_text() == elk_in):
        for sym, sp_bytes in task["species_bytes"].items():
            (cdir / f"{sym}.in").write_bytes(sp_bytes)
        in_path.write_text(elk_in, encoding="utf-8")
        proc = subprocess.run([task["elk_bin"]], cwd=cdir, env=task["env"], text=True, capture_output=True, check=False)
        (cdir / "elk.log").write_text(proc.stdout + proc.stderr, encoding="utf-8")
        if proc.returncode != 0 or not info_path.is_file():
            raise RuntimeError(f"Elk failed in {cdir}: rc={proc.returncode}")
    e_ry = elk_ref.energy(cdir)
    forces_ry_bohr = None
    if task.get("parse_force"):
        info = info_path.read_text(errors="replace")
        # Elk reports Forces in Ha/bohr -> multiply by 2.0 for exact Ry/bohr matching QE pw.x.
        matches = re.findall(
            r"atom\s*:\s*\d+[\s\S]*?total force\s*:\s*(" + elk_ref.NUMBER + r")\s+(" + elk_ref.NUMBER + r")\s+(" + elk_ref.NUMBER + r")",
            info,
        )
        if len(matches) < 2:
            raise RuntimeError(f"Missing Elk Total force in {info_path}")
        forces_ry_bohr = [[2.0 * float(x), 2.0 * float(y), 2.0 * float(z)] for x, y, z in matches[:2]]
    _clean_elk_scratch(cdir)
    return task["block_id"], task["key"], {"energy_Ry": e_ry, "forces_Ry_bohr": forces_ry_bohr}


def _qe_binary_template(
    element: str,
    partner: str,
    cell_bohr: list[list[float]],
    positions: list[list[float]],
    *,
    tprnfor: bool = False,
    tstress: bool = False,
) -> str:
    cell_txt = "\n".join(f" {r[0]:.10f} {r[1]:.10f} {r[2]:.10f}" for r in cell_bohr)
    p0, p1 = positions[0], positions[1]
    return (
        "&CONTROL\n"
        f" calculation='scf', tprnfor={'.true.' if tprnfor else '.false.'}, tstress={'.true.' if tstress else '.false.'}, "
        "prefix='{{PREFIX}}', outdir='{{OUTDIR}}', pseudo_dir='{{PSEUDO_DIR}}', disk_io='none'\n"
        "/\n"
        "&SYSTEM\n"
        " ibrav=0, nat=2, ntyp=2, ecutwfc={{ECUTWFC}}, ecutrho={{ECUTRHO}}, occupations='fixed'\n"
        "/\n"
        "&ELECTRONS\n"
        " conv_thr=1.0d-10\n"
        "/\n"
        "ATOMIC_SPECIES\n"
        f" {element} {study.ATOMIC_MASSES[element]:.5f} {{{{UPF}}}}\n"
        f" {partner} {study.ATOMIC_MASSES[partner]:.5f} {partner}.fixed.UPF\n"
        "CELL_PARAMETERS bohr\n"
        f"{cell_txt}\n"
        "ATOMIC_POSITIONS crystal\n"
        f" {element} {p0[0]:.6f} {p0[1]:.6f} {p0[2]:.6f}\n"
        f" {partner} {p1[0]:.6f} {p1[1]:.6f} {p1[2]:.6f}\n"
        "K_POINTS automatic\n"
        " {{K_MESH}} 0 0 0\n"
    )


def _ensure_fixed_partner_upf(blk: dict) -> Path:
    partner = blk["partner"]
    eng, fam, prof = blk["partner_arm"]
    pdir = study.CACHE_ROOT / "protocols" / blk["block_id"] / "partners"
    out_upf = pdir / f"{partner}.UPF"
    if out_upf.is_file():
        return out_upf
    pdir.mkdir(parents=True, exist_ok=True)
    gen_dir = pdir / f"gen_{partner}"
    if gen_dir.exists():
        shutil.rmtree(gen_dir, ignore_errors=True)
    cmd = [
        str(ROOT / "pseudoforge"), "generate", "-e", partner, "-t", fam, "-p", prof,
        "--engine", eng, "-x", "pbe", "-r", "scalar", "--no-autofix", "-j", "1", "-o", str(gen_dir),
    ]
    proc = subprocess.run(cmd, cwd=ROOT, env=study.elk_env(), capture_output=True, text=True, check=False)
    ps = gen_dir / "pseudos"
    upfs = (sorted(ps.glob("*.UPF")) + sorted(ps.glob("*.upf"))) if ps.is_dir() else []
    if proc.returncode != 0 or not upfs:
        raise RuntimeError(f"Failed generating fixed partner {partner} UPF for {blk['block_id']}: {proc.stderr[-250:]}")
    shutil.copyfile(upfs[0], out_upf)
    shutil.rmtree(gen_dir, ignore_errors=True)
    return out_upf


def _elk_species_bytes(elk_bin: Path, sym: str, rmt_override: float | None) -> bytes:
    txt = elk_ref.species_file(elk_bin, sym).read_text(encoding="utf-8")
    if rmt_override is not None:
        txt = re.sub(r"(\S+\s+)[0-9.]+(\s+\S+\s+\d+\s*:\s*rminsp)", rf"\g<1>{rmt_override:.4f}\2", txt)
    return txt.encode("utf-8")


def _build_elk_tasks_for_block(blk: dict, elk_bin: Path, env: dict[str, str]) -> list[dict]:
    el, partner = blk["element"], blk["partner"]
    rmts = blk.get("elk_rmt") or {}
    sp_bytes = {
        el: _elk_species_bytes(elk_bin, el, rmts.get(el)),
        partner: _elk_species_bytes(elk_bin, partner, rmts.get(partner)),
    }
    rdir = study.CACHE_ROOT / "references" / blk["block_id"]
    kb, kf = blk["elk_k_base"], blk["elk_k_fine"]
    tkb, tkf = blk.get("elk_test_k_base", kb), blk.get("elk_test_k_fine", kf)
    fkb, fkf = blk["elk_force_k_base"], blk["elk_force_k_fine"]
    akb, akf = blk.get("elk_audit_k_base", kb), blk.get("elk_audit_k_fine", kf)
    rgk = blk["elk_rgkmax"]

    def _job(key: str, cell: list[list[float]], pos: list[list[float]], km: int, parse_force: bool = False) -> dict:
        return {
            "block_id": blk["block_id"],
            "key": key,
            "cdir": str(rdir / key),
            "species_bytes": sp_bytes,
            "elk_in": _binary_elk_in(el, partner, cell, pos, km, rgk, tforce=parse_force),
            "elk_bin": str(elk_bin),
            "env": env,
            "parse_force": parse_force,
        }

    jobs: list[dict] = []
    # Train EOS + hydrostatic finite-difference stress around compressed_scale.
    tg = blk["train_geom"]
    tr_base = tg.get("base_scale", 1.0)
    tr_comp = tg["compressed_scale"]
    for km in (kb, kf):
        jobs.append(_job(f"train-a-k{km}", study.scaled_cell_bohr(tg, tr_base), tg["positions_eq"], km))
        jobs.append(_job(f"train-b-k{km}", study.scaled_cell_bohr(tg, tr_comp), tg["positions_eq"], km))
    dv = 0.005
    jobs.append(_job(f"train-p-lo-k{kf}", study.scaled_cell_bohr(tg, tr_comp - dv), tg["positions_eq"], kf))
    jobs.append(_job(f"train-p-hi-k{kf}", study.scaled_cell_bohr(tg, tr_comp + dv), tg["positions_eq"], kf))

    # Held-out EOS (test_geom).
    teg = blk["test_geom"]
    te_base, te_comp = teg.get("base_scale", 1.0), teg["compressed_scale"]
    for km in (tkb, tkf):
        jobs.append(_job(f"test-a-k{km}", study.scaled_cell_bohr(teg, te_base), teg["positions_eq"], km))
        jobs.append(_job(f"test-b-k{km}", study.scaled_cell_bohr(teg, te_comp), teg["positions_eq"], km))

    # Held-out displaced force pair (disp_geom).
    dg = blk["disp_geom"]
    d_scale = dg.get("base_scale", 1.0)
    d_cell = study.scaled_cell_bohr(dg, d_scale)
    jobs.append(_job(f"disp-b-k{fkb}", d_cell, dg["positions_disp"], fkb, parse_force=True))
    jobs.append(_job(f"disp-b-k{fkf}", d_cell, dg["positions_disp"], fkf, parse_force=True))
    same_as_test_base = (
        dg["lattice_vecs"] == teg["lattice_vecs"]
        and abs(dg["a0_bohr"] - teg["a0_bohr"]) < 1e-9
        and abs(d_scale - te_base) < 1e-9
        and dg["positions_eq"] == teg["positions_eq"]
        and fkf == kf
    )
    if not same_as_test_base:
        jobs.append(_job(f"disp-a-k{fkf}", d_cell, dg["positions_eq"], fkf))

    # Independent audit (audit_geom: shear or polymorph).
    ag = blk["audit_geom"]
    au_base = ag.get("base_scale", 1.0)
    au_sh = ag.get("shear_delta", 0.0)
    au_comp = ag.get("compressed_scale", au_base)
    for km in (akb, akf):
        jobs.append(_job(f"audit-a-k{km}", study.scaled_cell_bohr(ag, au_base, 0.0), ag["positions_eq"], km))
        jobs.append(_job(f"audit-b-k{km}", study.scaled_cell_bohr(ag, au_comp, au_sh), ag["positions_eq"], km))
    return jobs


def _assemble_and_check_qe(blk: dict, elk_res: dict[str, dict]) -> dict:
    el, partner = blk["element"], blk["partner"]
    kb, kf = blk["elk_k_base"], blk["elk_k_fine"]
    tkb, tkf = blk.get("elk_test_k_base", kb), blk.get("elk_test_k_fine", kf)
    fkb, fkf = blk["elk_force_k_base"], blk["elk_force_k_fine"]
    akb, akf = blk.get("elk_audit_k_base", kb), blk.get("elk_audit_k_fine", kf)

    partner_upf = _ensure_fixed_partner_upf(blk)
    input_dir = study.CACHE_ROOT / "protocols" / blk["block_id"] / "inputs"
    input_dir.mkdir(parents=True, exist_ok=True)
    benchmarks = []

    # 1. Train EOS + Stress (pf_design.measure_errors divides (delta - ref_delta) by len(comp)=2, so pass CELL energy_Ry!).
    tg = blk["train_geom"]
    tr_base, tr_comp = tg.get("base_scale", 1.0), tg["compressed_scale"]
    de_tr_b_cell = elk_res[f"train-b-k{kb}"]["energy_Ry"] - elk_res[f"train-a-k{kb}"]["energy_Ry"]
    de_tr_f_cell = elk_res[f"train-b-k{kf}"]["energy_Ry"] - elk_res[f"train-a-k{kf}"]["energy_Ry"]
    train_drift = abs(de_tr_f_cell - de_tr_b_cell) / 2.0 * ar.RY_EV * 1000.0
    cell0_tr = study.scaled_cell_bohr(tg, 1.0)
    dv_bohr3 = 2.0 * 0.005 * abs(_det3(cell0_tr))
    p_elk_kbar = -((elk_res[f"train-p-hi-k{kf}"]["energy_Ry"] - elk_res[f"train-p-lo-k{kf}"]["energy_Ry"]) / dv_bohr3) * RY_KBAR
    (input_dir / "train-a.in").write_text(_qe_binary_template(el, partner, study.scaled_cell_bohr(tg, tr_base), tg["positions_eq"]))
    (input_dir / "train-b.in").write_text(_qe_binary_template(el, partner, study.scaled_cell_bohr(tg, tr_comp), tg["positions_eq"], tstress=True))
    benchmarks.extend([
        {
            "id": "train-a", "input": str(input_dir / "train-a.in"), "split": "train", "group": tg["phase_id"],
            "relative_to": "train-b", "tolerances": {"relative_energy_Ry_atom": 0.005 / ar.RY_EV},
            "reference": {"energy_Ry": 0.0, "kind": "all-electron", "xc": "pbe", "relativity": "scalar", "source": f"Elk highq {kf}^3 ({tg['phase_id']})"},
        },
        {
            "id": "train-b", "input": str(input_dir / "train-b.in"), "split": "train", "group": tg["phase_id"],
            "relative_to": "train-a",
            "tolerances": {"relative_energy_Ry_atom": 0.005 / ar.RY_EV, "stress_max_kbar": 10.0},
            "reference": {
                "energy_Ry": de_tr_f_cell,
                "stress_kbar": [[p_elk_kbar, 0.0, 0.0], [0.0, p_elk_kbar, 0.0], [0.0, 0.0, p_elk_kbar]],
                "kind": "all-electron", "xc": "pbe", "relativity": "scalar",
                "source": f"Elk highq {kf}^3 ({tg['phase_id']} {tr_comp}*V0 + dE/dV stress)",
            },
        },
    ])

    # 2. Test EOS + Displaced Forces.
    teg = blk["test_geom"]
    te_base, te_comp = teg.get("base_scale", 1.0), teg["compressed_scale"]
    de_te_b_cell = elk_res[f"test-b-k{tkb}"]["energy_Ry"] - elk_res[f"test-a-k{tkb}"]["energy_Ry"]
    de_te_f_cell = elk_res[f"test-b-k{tkf}"]["energy_Ry"] - elk_res[f"test-a-k{tkf}"]["energy_Ry"]
    test_drift = abs(de_te_f_cell - de_te_b_cell) / 2.0 * ar.RY_EV * 1000.0
    (input_dir / "test-a.in").write_text(_qe_binary_template(el, partner, study.scaled_cell_bohr(teg, te_base), teg["positions_eq"]))
    (input_dir / "test-b.in").write_text(_qe_binary_template(el, partner, study.scaled_cell_bohr(teg, te_comp), teg["positions_eq"]))
    benchmarks.extend([
        {
            "id": "test-a", "input": str(input_dir / "test-a.in"), "split": "test", "group": teg["phase_id"],
            "relative_to": "test-b", "tolerances": {"relative_energy_Ry_atom": 0.005 / ar.RY_EV},
            "reference": {"energy_Ry": 0.0, "kind": "all-electron", "xc": "pbe", "relativity": "scalar", "source": f"Elk highq {tkf}^3 ({teg['phase_id']})"},
        },
        {
            "id": "test-b", "input": str(input_dir / "test-b.in"), "split": "test", "group": teg["phase_id"],
            "relative_to": "test-a", "tolerances": {"relative_energy_Ry_atom": 0.005 / ar.RY_EV},
            "reference": {"energy_Ry": de_te_f_cell, "kind": "all-electron", "xc": "pbe", "relativity": "scalar", "source": f"Elk highq {tkf}^3 ({teg['phase_id']})"},
        },
    ])

    dg = blk["disp_geom"]
    d_scale = dg.get("base_scale", 1.0)
    d_cell = study.scaled_cell_bohr(dg, d_scale)
    same_as_test_base = (
        dg["lattice_vecs"] == teg["lattice_vecs"]
        and abs(dg["a0_bohr"] - teg["a0_bohr"]) < 1e-9
        and abs(d_scale - te_base) < 1e-9
        and dg["positions_eq"] == teg["positions_eq"]
        and fkf == tkf
    )
    f_b = elk_res[f"disp-b-k{fkb}"]["forces_Ry_bohr"]
    f_f = elk_res[f"disp-b-k{fkf}"]["forces_Ry_bohr"]
    force_drift = max(abs(a - b) for r1, r2 in zip(f_b, f_f) for a, b in zip(r1, r2))
    (input_dir / "disp-b.in").write_text(_qe_binary_template(el, partner, d_cell, dg["positions_disp"], tprnfor=True))
    if same_as_test_base:
        e_disp_a = elk_res[f"test-a-k{fkf}"]["energy_Ry"]
        disp_anchor = "test-a"
    else:
        e_disp_a = elk_res[f"disp-a-k{fkf}"]["energy_Ry"]
        disp_anchor = "disp-a"
        (input_dir / "disp-a.in").write_text(_qe_binary_template(el, partner, d_cell, dg["positions_eq"]))
        benchmarks.append({
            "id": "disp-a", "input": str(input_dir / "disp-a.in"), "split": "test", "group": dg["phase_id"],
            "relative_to": "disp-b", "tolerances": {"relative_energy_Ry_atom": 0.005 / ar.RY_EV},
            "reference": {"energy_Ry": 0.0, "kind": "all-electron", "xc": "pbe", "relativity": "scalar", "source": f"Elk highq {fkf}^3 ({dg['phase_id']} eq)"},
        })
    disp_de_cell = elk_res[f"disp-b-k{fkf}"]["energy_Ry"] - e_disp_a
    benchmarks.append({
        "id": "disp-b", "input": str(input_dir / "disp-b.in"), "split": "test", "group": dg["phase_id"],
        "relative_to": disp_anchor,
        "tolerances": {"relative_energy_Ry_atom": 0.005 / ar.RY_EV, "force_max_Ry_bohr": 0.002},
        "reference": {
            "energy_Ry": disp_de_cell, "forces_Ry_bohr": f_f,
            "kind": "all-electron", "xc": "pbe", "relativity": "scalar",
            "source": f"Elk highq tforce {fkf}^3 ({dg['phase_id']})",
        },
    })

    # 3. Audit (Shear or Polymorph).
    ag = blk["audit_geom"]
    au_base = ag.get("base_scale", 1.0)
    au_sh = ag.get("shear_delta", 0.0)
    au_comp = ag.get("compressed_scale", au_base)
    de_au_b_cell = elk_res[f"audit-b-k{akb}"]["energy_Ry"] - elk_res[f"audit-a-k{akb}"]["energy_Ry"]
    de_au_f_cell = elk_res[f"audit-b-k{akf}"]["energy_Ry"] - elk_res[f"audit-a-k{akf}"]["energy_Ry"]
    audit_drift = abs(de_au_f_cell - de_au_b_cell) / 2.0 * ar.RY_EV * 1000.0
    (input_dir / "audit-a.in").write_text(_qe_binary_template(el, partner, study.scaled_cell_bohr(ag, au_base, 0.0), ag["positions_eq"]))
    (input_dir / "audit-b.in").write_text(_qe_binary_template(el, partner, study.scaled_cell_bohr(ag, au_comp, au_sh), ag["positions_eq"]))
    benchmarks.extend([
        {
            "id": "audit-a", "input": str(input_dir / "audit-a.in"), "split": "audit", "group": ag["phase_id"],
            "relative_to": "audit-b", "tolerances": {"relative_energy_Ry_atom": 0.005 / ar.RY_EV},
            "reference": {"energy_Ry": 0.0, "kind": "all-electron", "xc": "pbe", "relativity": "scalar", "source": f"Elk highq {akf}^3 ({ag['phase_id']})"},
        },
        {
            "id": "audit-b", "input": str(input_dir / "audit-b.in"), "split": "audit", "group": ag["phase_id"],
            "relative_to": "audit-a", "tolerances": {"relative_energy_Ry_atom": 0.005 / ar.RY_EV},
            "reference": {"energy_Ry": de_au_f_cell, "kind": "all-electron", "xc": "pbe", "relativity": "scalar", "source": f"Elk highq {akf}^3 ({ag['phase_id']})"},
        },
    ])

    lead = blk["arms"][0]
    proto = {
        "schema_version": 1,
        "element": el,
        "valence_electrons": blk["valence_electrons"],
        "xc": "pbe",
        "relativity": "scalar",
        "selection": "accuracy",
        "repeats": 1,
        "qualify_top": 1,
        "timeout_seconds": blk["timeout_seconds"],
        "fixed_pseudos": {partner: str(partner_upf)},
        "convergence": {
            "base_k_mesh": blk["base_k_mesh"],
            "tolerance_fraction": 0.2,
            "max_refinements": 1,
            "levels": blk["qe_levels"],
        },
        "benchmarks": benchmarks,
        "candidates": [
            {"id": f"pre-{lead['engine']}-{lead['family']}", **lead, "ecutwfc": blk["ecutwfc"], "ecutrho": blk["ecutrho"], "stock": True, "options": {}},
        ],
    }
    proto_path = study.CACHE_ROOT / "protocols" / blk["block_id"] / "prescreen_protocol.json"
    proto_path.write_text(study.canonical_json(proto), encoding="utf-8")

    qe_dir = study.CACHE_ROOT / "prescreen_qe" / blk["block_id"]
    if qe_dir.exists():
        shutil.rmtree(qe_dir)
    subprocess.run(
        [str(ROOT / "pseudoforge"), "design", str(proto_path), "-o", str(qe_dir), "--pw", str(study.PW_BIN)],
        cwd=ROOT, env=study.elk_env(), capture_output=True, text=True, check=False,
    )
    rep = json.loads((qe_dir / "report.json").read_text()) if (qe_dir / "report.json").is_file() else {}
    qe_train = (rep.get("results") or [{}])[0].get("training", {})
    qe_levels = (qe_train.get("convergence") or {}).get("levels") or []
    qe_drift_mev = None
    if qe_levels and "from_previous" in qe_levels[-1]:
        ch = qe_levels[-1]["from_previous"].get("changes", {})
        rel_diffs = [
            float(m["relative_energy_Ry_atom"]) * ar.RY_EV * 1000.0
            for m in ch.values() if isinstance(m, dict) and "relative_energy_Ry_atom" in m
        ]
        qe_drift_mev = max(rel_diffs) if rel_diffs else (qe_levels[-1]["from_previous"]["worst_normalized_drift"] * 1.0)
    for scratch in qe_dir.rglob("scratch"):
        if scratch.is_dir():
            shutil.rmtree(scratch, ignore_errors=True)

    phase_drifts = {tg["phase_id"]: round(train_drift, 4), teg["phase_id"]: round(test_drift, 4), ag["phase_id"]: round(audit_drift, 4)}
    max_ref_drift = max(train_drift, test_drift, audit_drift)
    acwf_spread = None
    try:
        acwf_spread = df.acwf_delta_uncertainty(el, "SC", study.ACWF_REFS_DIR)["delta_fleur_vs_wien2k_meV_atom"]
    except Exception:
        acwf_spread = None
    criterion_a_ok = max_ref_drift < 0.30 and force_drift < 0.00035 and (qe_drift_mev is not None and qe_drift_mev < 0.30)
    lead_case_errs = [
        float(c["errors"]["relative_energy_Ry_atom"]) * ar.RY_EV * 1000.0
        for c in (qe_train.get("cases") or []) if "relative_energy_Ry_atom" in (c.get("errors") or {})
    ]
    return {
        "block_id": blk["block_id"],
        "element": el,
        "partner": partner,
        "valence_electrons": blk["valence_electrons"],
        "period": blk["period"],
        "elk_phase_drifts_meV_atom": phase_drifts,
        "max_elk_energy_drift_meV_atom": round(max_ref_drift, 4),
        "elk_force_fx_Ry_bohr": round(max((c for r in f_f for c in r), key=abs), 6),
        "elk_forces_Ry_bohr": f_f,
        "elk_force_drift_Ry_bohr": round(force_drift, 6),
        "stress_elk_kbar": round(p_elk_kbar, 2),
        "acwf_spread_meV_atom": acwf_spread,
        "qe_lead_stock_passes_train": bool(qe_train.get("passes")),
        "qe_lead_stock_error_meV_atom": round(max(lead_case_errs), 4) if lead_case_errs else None,
        "qe_second_to_finest_drift_meV_atom": round(qe_drift_mev, 4) if qe_drift_mev is not None else None,
        "qe_test_passes": bool((rep.get("test") or {}).get("passes")),
        "qe_audit_passes": bool(((rep.get("qualification") or {}).get("audit") or {}).get("qualified")),
        "criterion_a_and_e_pass": criterion_a_ok,
        "protocol_template_path": str(proto_path),
    }


def main() -> int:
    study.validate_non_calibration_blocks()
    study.CACHE_ROOT.mkdir(parents=True, exist_ok=True)
    elk_bin = elk_ref.executable()
    env = study.elk_env()

    all_elk_tasks = []
    for blk in study.CANDIDATE_BLOCKS:
        all_elk_tasks.extend(_build_elk_tasks_for_block(blk, elk_bin, env))
    all_elk_tasks.sort(key=lambda t: (("audit-b" in t["key"] or "disp-b" in t["key"]), int(t["key"].rsplit("-k", 1)[-1])), reverse=True)

    elk_by_block: dict[str, dict[str, dict]] = {blk["block_id"]: {} for blk in study.CANDIDATE_BLOCKS}
    workers = min(12, max(4, len(all_elk_tasks)))
    with concurrent.futures.ProcessPoolExecutor(max_workers=workers) as ex:
        for bid, key, val in ex.map(_run_elk_job, all_elk_tasks):
            elk_by_block[bid][key] = val

    out_rows = []
    with concurrent.futures.ProcessPoolExecutor(max_workers=len(study.CANDIDATE_BLOCKS)) as ex:
        futs = [ex.submit(_assemble_and_check_qe, blk, elk_by_block[blk["block_id"]]) for blk in study.CANDIDATE_BLOCKS]
        for blk, fut in zip(study.CANDIDATE_BLOCKS, futs):
            res = fut.result()
            out_rows.append(res)
            print(
                f"[PRESCREEN] {res['block_id']:14s}: elk_drift={res['max_elk_energy_drift_meV_atom']:.4f} meV/at | "
                f"F={res['elk_force_fx_Ry_bohr']:+.6f} (drift={res['elk_force_drift_Ry_bohr']:.6f}) Ry/b | "
                f"P_elk={res['stress_elk_kbar']:.2f} kbar | "
                f"QE lead err={res['qe_lead_stock_error_meV_atom']} drift={res['qe_second_to_finest_drift_meV_atom']} | "
                f"admit={res['criterion_a_and_e_pass']}",
                flush=True,
            )

    admitted = [r for r in out_rows if r["criterion_a_and_e_pass"]][:4]
    admitted_ids = {r["block_id"] for r in admitted}
    lock_payload = {
        "schema_version": 1,
        "excluded_calibration_elements": sorted(study.EXCLUDED_CALIBRATION_ELEMENTS),
        "preregistered_policies": list(study.PREREGISTERED_POLICIES),
        "seeds": list(study.SEEDS),
        "gates": {
            "accuracy_energy_meV_atom": 5.0,
            "accuracy_force_Ry_bohr": 0.002,
            "accuracy_stress_kbar": 10.0,
            "drift_limit_meV_atom": 1.0,
            "prescreen_reference_drift_meV_atom": 0.3,
            "prescreen_force_drift_Ry_bohr": 0.00035,
            "prescreen_qe_drift_meV_atom": 0.3,
        },
        "decision_rule": (
            "If >=1 admitted block achieves max relative-energy error < 5 meV/at, max drift < 1 meV/at, "
            "and an independent force/stress observable resolving policy differences above combined "
            "numerical + reference uncertainty, frame positive contribution; otherwise report boundary/null cleanly."
        ),
        "prescreen_results": out_rows,
        "admitted_blocks": [blk for blk in study.CANDIDATE_BLOCKS if blk["block_id"] in admitted_ids],
    }
    study.LOCK_PATH.write_text(study.canonical_json(lock_payload), encoding="utf-8")
    (study.P5_DIR / "prescreen_summary.json").write_text(study.canonical_json(out_rows), encoding="utf-8")
    print(f"Wrote {study.LOCK_PATH} ({len(admitted)}/{len(out_rows)} blocks admitted)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
