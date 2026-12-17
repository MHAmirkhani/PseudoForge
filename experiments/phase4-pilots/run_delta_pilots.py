#!/usr/bin/env python3
"""Compute 7-point Birch-Murnaghan Delta-factors and reference uncertainties across Phase 4 Pilots 1-3."""
from __future__ import annotations

import concurrent.futures
import json
import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools"))

import pf_auto_reference as auto_ref  # noqa: E402
import pf_delta_factor as df  # noqa: E402
import pf_elk_reference as elk_ref  # noqa: E402

PILOT_ROOT = pathlib.Path("/home/mammadzi/.cache/pseudoforge/phase4-pilots")
ACWF_DIR = pathlib.Path("/home/mammadzi/.cache/pseudoforge/qualification-next.Abm5pJ/frozen/references")
PW_BIN = pathlib.Path.home() / ".pseudoforge/bin/pw.x"
ELK_BIN = elk_ref.executable()
OUT_PATH = PILOT_ROOT / "delta_factor_verified.json"
RECEIPTS_DIR = PILOT_ROOT / "delta_factor_receipts"


def _pilot_specs() -> list[dict]:
    al_d = json.loads((PILOT_ROOT / "al-multi-family-consumer/native-screen.json").read_text())
    zr_d = json.loads((PILOT_ROOT / "zr-pbe-full-openmx/native-screen.json").read_text())
    si_d = json.loads((PILOT_ROOT / "si-nc-pbe-full/native-screen.json").read_text())

    si_cands = []
    for a in si_d["arms"]:
        for t in a.get("trials", []):
            if t["id"] == "auto-start" and a["engine"] == "oncvpsp":
                si_cands.append({
                    "label": "si/oncvpsp/nc/auto-start",
                    "upf": str(PILOT_ROOT / "si-nc-pbe-full" / t["output"]),
                    "internal_errors_meV_atom": {
                        "train_diamond_fcc": round(t["material_training"]["error"] * 5.0, 4),
                        "test_bcc": round(a["material_qualification"][0]["assessment"]["error"] * 5.0, 4) if a.get("material_qualification") else None,
                        "audit_sc": round(a["material_selection"]["audit"]["error"] * 5.0, 4) if isinstance(a.get("material_selection"), dict) and a["material_selection"].get("audit") else None,
                    },
                })

    al_cands = []
    for a in al_d["arms"]:
        ms = a.get("material_selection")
        if isinstance(ms, dict) and "output" in ms:
            al_cands.append({
                "label": f"al/{a['engine']}/{a['family']}/{ms['id']}",
                "upf": str(PILOT_ROOT / "al-multi-family-consumer" / ms["output"]),
                "internal_errors_meV_atom": {
                    "train_fcc": round(ms["training"]["error"] * 5.0, 4),
                    "test_bcc": round(ms["qualification"]["error"] * 5.0, 4),
                    "audit_sc": round(ms["audit"]["error"] * 5.0, 4),
                },
            })
        if a["engine"] == "atompaw":
            st = a["trials"][0]
            al_cands.append({
                "label": "al/atompaw/paw/stock",
                "upf": str(PILOT_ROOT / "al-multi-family-consumer" / st["output"]),
                "internal_errors_meV_atom": {
                    "train_fcc": round(st["material_training"]["error"] * 5.0, 4),
                    "test_bcc": None,
                    "audit_sc": None,
                },
            })

    zr_cands = []
    for a in zr_d["arms"]:
        ms = a.get("material_selection")
        if isinstance(ms, dict) and "output" in ms:
            zr_cands.append({
                "label": f"zr/{a['engine']}/{a['family']}/{ms['id']}",
                "upf": str(PILOT_ROOT / "zr-pbe-full-openmx" / ms["output"]),
                "internal_errors_meV_atom": {
                    "train_fcc": round(ms["training"]["error"] * 5.0, 4),
                    "test_bcc": round(ms["qualification"]["error"] * 5.0, 4),
                    "audit_sc": round(ms["audit"]["error"] * 5.0, 4),
                },
            })

    return [
        {
            "pilot": "pilot2_al_pbe_scalar",
            "element": "Al",
            "phase": "fcc",
            "xc": "pbe",
            "rel": "scalar",
            "elk_k": 16,
            "elk_fine_k": 20,
            "elk_rgk": 9.0,
            "qe_ecutwfc": 62.5,
            "qe_ecutrho": 500.0,
            "qe_k": [16, 16, 16],
            "noncolin": False,
            "candidates": al_cands,
        },
        {
            "pilot": "pilot1_si_pbe_full",
            "element": "Si",
            "phase": "diamond",
            "xc": "pbe",
            "rel": "full",
            "elk_k": 8,
            "elk_fine_k": 12,
            "elk_rgk": 9.0,
            "qe_ecutwfc": 75.0,
            "qe_ecutrho": 300.0,
            "qe_k": [14, 14, 14],
            "noncolin": True,
            "candidates": si_cands,
        },
        {
            "pilot": "pilot3_zr_pbe_full",
            "element": "Zr",
            "phase": "fcc",
            "xc": "pbe",
            "rel": "full",
            "elk_k": 16,
            "elk_fine_k": 20,
            "elk_rgk": 9.0,
            "qe_ecutwfc": 75.0,
            "qe_ecutrho": 600.0,
            "qe_k": [14, 14, 14],
            "noncolin": True,
            "candidates": zr_cands,
        },
    ]


def _run_pilot_delta(spec: dict) -> dict:
    el = spec["element"]
    ph = spec["phase"]
    acwf_ae = df.acwf_reference_fit(el, ph, source="AE-average")
    acwf_unc = df.acwf_delta_uncertainty(el, ph, ACWF_DIR)
    v0_ref = acwf_ae.v0_ang3_atom

    sp_dir = elk_ref.species_file(ELK_BIN, el).parent
    pdir = RECEIPTS_DIR / spec["pilot"]
    pdir.mkdir(parents=True, exist_ok=True)
    elk_rec = df.evaluate_elk_7point_eos(
        element=el, phase=ph, xc=spec["xc"], rel=spec["rel"], v0_ref_ang3_atom=v0_ref,
        elk_bin=ELK_BIN, species_dir=sp_dir, work_dir=pdir / "elk",
        k_mesh=spec["elk_k"], rgkmax=spec["elk_rgk"], fine_k_mesh=spec["elk_fine_k"],
        point_workers=2,
    )
    elk_fit = df.BirchMurnaghanFit(**{**elk_rec["uncertainty"]["fine_fit"], "poly_coeffs_x": tuple(elk_rec["uncertainty"]["fine_fit"]["poly_coeffs_x"])})
    acwf_per_atom = acwf_ae

    cand_rows = []
    for c in spec["candidates"]:
        tag = c["label"].replace("/", "_")
        qe_rec = df.evaluate_qe_7point_eos(
            pathlib.Path(c["upf"]), element=el, phase=ph, v0_ref_ang3_atom=elk_fit.v0_ang3_atom,
            pw_bin=PW_BIN, work_dir=pdir / f"qe_{tag}",
            ecutwfc=spec["qe_ecutwfc"], ecutrho=spec["qe_ecutrho"], k_mesh=spec["qe_k"],
            metallic=True, noncolin=spec["noncolin"], point_workers=2,
        )
        cfit = df.BirchMurnaghanFit(**{**qe_rec["fit"], "poly_coeffs_x": tuple(qe_rec["fit"]["poly_coeffs_x"])})
        delta_elk = df.compute_delta_factor(elk_fit, cfit, v0_interval_ref=elk_fit.v0_ang3_atom)
        delta_acwf = df.compute_delta_factor(acwf_per_atom, cfit, v0_interval_ref=acwf_per_atom.v0_ang3_atom)
        cand_rows.append({
            **c,
            "qe_receipt": qe_rec,
            "delta_vs_elk_highq_meV_atom": round(delta_elk, 4),
            "elk_reference_uncertainty_meV_atom": round(elk_rec["uncertainty"]["delta_base_vs_fine_meV_atom"], 4),
            "delta_vs_acwf_scalar_meV_atom": round(delta_acwf, 4),
            "acwf_code_spread_meV_atom": round(acwf_unc["delta_fleur_vs_wien2k_meV_atom"], 4),
        })
        print(
            f"[DELTA] {c['label']:28s} | internal={c['internal_errors_meV_atom']} | "
            f"Delta(Elk {spec['rel']})={delta_elk:.3f} +/- {elk_rec['uncertainty']['delta_base_vs_fine_meV_atom']:.3f} meV/at | "
            f"Delta(ACWF scalar)={delta_acwf:.3f} +/- {acwf_unc['delta_fleur_vs_wien2k_meV_atom']:.3f}",
            flush=True,
        )

    return {
        "pilot": spec["pilot"],
        "element": el,
        "phase": ph,
        "xc": spec["xc"],
        "relativity": spec["rel"],
        "v0_ref_ang3_atom_elk_fine": elk_fit.v0_ang3_atom,
        "v0_ref_ang3_atom_acwf": acwf_ae.v0_ang3_atom,
        "elk_reference": elk_rec,
        "acwf_uncertainty": acwf_unc,
        "candidates": cand_rows,
    }


def main() -> int:
    specs = _pilot_specs()
    results = {}
    with concurrent.futures.ProcessPoolExecutor(max_workers=len(specs)) as ex:
        futs = {ex.submit(_run_pilot_delta, s): s["pilot"] for s in specs}
        for fut in concurrent.futures.as_completed(futs):
            res = fut.result()
            results[res["pilot"]] = res
            OUT_PATH.write_text(json.dumps(results, indent=2) + "\n")
    print(f"Wrote {OUT_PATH}", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
