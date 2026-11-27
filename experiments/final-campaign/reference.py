"""Independent all-electron reference verification (ACWF FLEUR/WIEN2k + Elk 10.4.9)."""
from __future__ import annotations

import argparse
import concurrent.futures
from contextlib import nullcontext
import json
import os
from pathlib import Path
import queue
import re
import subprocess
import sys
import tempfile

from study import (
    ACWF_OXIDES_AE,
    ACWF_OXIDES_AE_SHA256,
    ACWF_OXIDES_FLEUR,
    ACWF_OXIDES_FLEUR_SHA256,
    ACWF_OXIDES_WIEN2K,
    ACWF_OXIDES_WIEN2K_SHA256,
    CACHE_ROOT,
    ELK_BIN,
    ELK_LIB_DIR,
    ELK_SPECIES_DIR,
    HA_TO_MEV,
    PHYSICAL_CORES,
    ROOT,
    RY_TO_MEV,
    build_blocks,
    canonical_json,
    sha256_file,
)

sys.path.insert(0, str(ROOT / "examples" / "design-si-eos"))
from make_protocols import eos_energy  # noqa: E402


def acwf_c94(key: str) -> dict:
    """Compute exact ACWF AE-average 0.94->1.00 V0 relative energy and FLEUR/WIEN2k spread."""
    if (
        sha256_file(ACWF_OXIDES_AE) != ACWF_OXIDES_AE_SHA256
        or sha256_file(ACWF_OXIDES_FLEUR) != ACWF_OXIDES_FLEUR_SHA256
        or sha256_file(ACWF_OXIDES_WIEN2K) != ACWF_OXIDES_WIEN2K_SHA256
    ):
        raise ValueError("ACWF AE oxide dataset SHA-256 mismatch")
    ae = json.loads(ACWF_OXIDES_AE.read_text())
    fl = json.loads(ACWF_OXIDES_FLEUR.read_text())
    wi = json.loads(ACWF_OXIDES_WIEN2K.read_text())
    fit = ae["BM_fit_data"][key]
    v0 = fit["min_volume"]
    nat = fl["num_atoms_in_sim_cell"][key]

    def rel(book: dict) -> float:
        p = book["BM_fit_data"][key]
        return (eos_energy(0.94 * v0, p["min_volume"], p["bulk_modulus_ev_ang3"], p["bulk_deriv"]) -
                eos_energy(v0, p["min_volume"], p["bulk_modulus_ev_ang3"], p["bulk_deriv"])) * 1000.0 / nat

    val = rel(ae)
    fl_val = rel(fl)
    wi_val = rel(wi)
    return {
        "source": f"ACWF PBE-v1 AE-average ({key})",
        "c94_meV_atom": val,
        "fleur_meV_atom": fl_val,
        "wien2k_meV_atom": wi_val,
        "ae_spread_meV_atom": max(abs(fl_val - val), abs(wi_val - val)),
        "acwf_sha256": ACWF_OXIDES_AE_SHA256,
    }


def _rewrite_species_rmt(sym: str, rmt: float) -> str:
    lines = (ELK_SPECIES_DIR / f"{sym}.in").read_text().splitlines()
    out = []
    for line in lines:
        if ": rminsp, rmt" in line:
            parts = line.split(":")[0].split()
            out.append(f"  {parts[0]}  {rmt:.4f}  {parts[2]}  {parts[3]}  : rminsp, rmt, rmaxsp, nrmt")
        else:
            out.append(line)
    return "\n".join(out) + "\n"


def run_elk_single(
    cpu: int,
    proto: dict,
    kind: str,
    rgkmax: float,
    k_mesh: list[int],
    rmt_scale: float = 1.0,
    timeout: int = 360,
    raw_dir: Path | None = None,
) -> dict:
    """Run one pinned single-core Elk 10.4.9 FP-LAPW+lo SCF calculation."""
    s1, s2 = proto["species"]
    nat = len(proto["p1"]) + len(proto["p2_eq"])
    alat = proto["a_bohr"] * (0.94 ** (1.0 / 3.0)) if kind == "c94" else proto["a_bohr"]
    p2 = proto["p2_dp"] if kind == "dp" else proto["p2_eq"]
    tforce = kind == "dp"
    avec = (
        "  1.00000000 0.00000000 0.00000000\n"
        "  0.00000000 1.00000000 0.00000000\n"
        "  0.00000000 0.00000000 1.00000000"
        if proto["ibrav"] == 1
        else "  0.00000000 0.50000000 0.50000000\n"
        "  0.50000000 0.00000000 0.50000000\n"
        "  0.50000000 0.50000000 0.00000000"
    )
    atoms = f"  2\n  '{s1}.in'\n  {len(proto['p1'])}\n"
    for q in proto["p1"]:
        atoms += f"  {q[0]:.6f} {q[1]:.6f} {q[2]:.6f}  0.0 0.0 0.0\n"
    atoms += f"  '{s2}.in'\n  {len(p2)}\n"
    for q in p2:
        atoms += f"  {q[0]:.6f} {q[1]:.6f} {q[2]:.6f}  0.0 0.0 0.0\n"

    if raw_dir is not None:
        raw_dir.mkdir(parents=True)
    workspace = nullcontext(raw_dir) if raw_dir is not None else tempfile.TemporaryDirectory(prefix="pf_elk_ref_")
    with workspace as td:
        work = Path(td)
        (work / f"{s1}.in").write_text(_rewrite_species_rmt(s1, proto["rmts"][s1] * rmt_scale))
        (work / f"{s2}.in").write_text(_rewrite_species_rmt(s2, proto["rmts"][s2] * rmt_scale))
        (work / "elk.in").write_text(
            f"tasks\n  0\n\ntforce\n  {'.true.' if tforce else '.false.'}\n\n"
            f"mixtype\n  3\n\nxctype\n  20\n\nlradstp\n  1\n\n"
            f"avec\n{avec}\n\nscale\n  {alat:.8f}\n\nsppath\n  './'\n\natoms\n{atoms}"
            f"ngridk\n  {k_mesh[0]} {k_mesh[1]} {k_mesh[2]}\n\nrgkmax\n  {rgkmax:.2f}\n\ngmaxvr\n  16.0\n"
        )
        env = dict(
            os.environ,
            LD_LIBRARY_PATH=str(ELK_LIB_DIR),
            OMP_NUM_THREADS="1",
            OPENBLAS_NUM_THREADS="1",
            MKL_NUM_THREADS="1",
        )
        env.setdefault("OMPI_MCA_btl", "^uct")
        run = subprocess.run(
            ["taskset", "-c", str(cpu), str(ELK_BIN)],
            cwd=work,
            env=env,
            capture_output=True,
            text=True,
            timeout=timeout,
        )
        if raw_dir is not None:
            (work / "stdout.log").write_text(run.stdout)
            (work / "stderr.log").write_text(run.stderr)
        run.check_returncode()
        return parse_elk_point(work, nat, tforce)


def parse_elk_point(work: Path, nat: int, tforce: bool) -> dict:
    info = (work / "INFO.OUT").read_text()
    energies = re.findall(r"total energy\s*:\s*([-+0-9.E]+)", info)
    if not energies or "Convergence targets achieved" not in info:
        raise ValueError(f"{work}: Elk did not report a converged calculation")
    forces = None
    if tforce:
        blocks = re.findall(r"Forces\s*:.*?(?=\n\s*\n|\nTotal atomic)", info, re.S)
        tots = re.findall(r"total force\s*:\s*([-+0-9.E\s]+)", blocks[-1]) if blocks else []
        if len(tots) != nat:
            raise ValueError(f"{work}: missing Elk force rows")
        forces = [[float(v) * 2.0 for v in row.split()] for row in tots]
    warning = work / "WARNING.OUT"
    energy = float(energies[-1])
    return {"energy_Ha": energy, "energy_Ry": energy * 2, "forces_Ry_bohr": forces,
            "warning": warning.read_text().strip() if warning.exists() else ""}


def elk_observables(eq: dict, dp: dict, nat: int) -> dict:
    return {"dp_meV_atom": (dp["energy_Ha"] - eq["energy_Ha"]) * HA_TO_MEV / nat,
            "forces_Ry_bohr": dp["forces_Ry_bohr"], "fz0_Ry_bohr": dp["forces_Ry_bohr"][0][2]}


def compute_prototype_reference(proto: dict, cpu: int, raw_root: Path | None = None) -> dict:
    """Compute Elk fine/medium/rmt96 convergence and attach ACWF AE EOS if present."""
    nat = len(proto["p1"]) + len(proto["p2_eq"])
    k_ref = list(proto["k_mesh"])
    # Run r8_100, r9_100, r8_96 on eq & dp, and also c94 when needed (no ACWF key).
    need_elk_c94 = proto["acwf_oxide_key"] is None
    levels = [("r8", 8.0, 1.0), ("r9", 9.0, 1.0), ("rmt96", 8.0, 0.96)]
    raw = {}
    for label, rgk, rmt_sc in levels:
        directory = raw_root / label if raw_root is not None else None
        eq = run_elk_single(cpu, proto, "eq", rgk, k_ref, rmt_sc, timeout=600,
                            raw_dir=directory / "eq" if directory else None)
        dp = run_elk_single(cpu, proto, "dp", rgk, k_ref, rmt_sc, timeout=600,
                            raw_dir=directory / "dp" if directory else None)
        entry = elk_observables(eq, dp, nat)
        if need_elk_c94:
            c94 = run_elk_single(cpu, proto, "c94", rgk, k_ref, rmt_sc, timeout=600,
                                 raw_dir=directory / "c94" if directory else None)
            entry["c94_meV_atom"] = (c94["energy_Ha"] - eq["energy_Ha"]) * HA_TO_MEV / nat
        raw[label] = entry

    finest = raw["r9"]
    dp_unc = max(abs(finest["dp_meV_atom"] - raw["r8"]["dp_meV_atom"]), abs(raw["rmt96"]["dp_meV_atom"] - raw["r8"]["dp_meV_atom"]))
    f_unc = max(
        max(abs(finest["forces_Ry_bohr"][i][j] - raw["r8"]["forces_Ry_bohr"][i][j]) for i in range(nat) for j in range(3)),
        max(abs(raw["rmt96"]["forces_Ry_bohr"][i][j] - raw["r8"]["forces_Ry_bohr"][i][j]) for i in range(nat) for j in range(3)),
    )

    if proto["acwf_oxide_key"] is not None:
        acwf = acwf_c94(proto["acwf_oxide_key"])
        c94_ref = acwf["c94_meV_atom"]
        c94_unc = acwf["ae_spread_meV_atom"]
        c94_source = acwf["source"]
    else:
        acwf = None
        c94_ref = finest["c94_meV_atom"]
        c94_unc = max(abs(finest["c94_meV_atom"] - raw["r8"]["c94_meV_atom"]), abs(raw["rmt96"]["c94_meV_atom"] - raw["r8"]["c94_meV_atom"]))
        c94_source = f"Elk 10.4.9 FP-LAPW+lo (rgkmax=9.0, k={k_ref})"

    return {
        "proto_id": proto["id"],
        "elk_k_mesh": k_ref,
        "elk_binary_sha256": sha256_file(ELK_BIN),
        "c94_meV_atom": c94_ref,
        "c94_uncertainty_meV_atom": c94_unc,
        "c94_source": c94_source,
        "acwf": acwf,
        "dp_meV_atom": finest["dp_meV_atom"],
        "dp_uncertainty_meV_atom": dp_unc,
        "forces_Ry_bohr": finest["forces_Ry_bohr"],
        "force_uncertainty_Ry_bohr": f_unc,
        "elk_levels": raw,
    }


def ensure_references(force: bool = False) -> dict:
    ref_file = CACHE_ROOT / "references.json"
    protos = [p for b in build_blocks() for p in b["prototypes"]]

    def geom_key(p: dict) -> str:
        return json.dumps({k: p[k] for k in ("species", "ibrav", "a_bohr", "p1", "p2_eq", "p2_dp", "rmts", "smearing", "k_mesh", "acwf_oxide_key")}, sort_keys=True)

    existing_records: dict[str, dict] = {}
    if ref_file.is_file() and not force:
        existing_payload = json.loads(ref_file.read_text())
        existing_records = existing_payload.get("prototypes", {})
        if all(p["id"] in existing_records for p in protos):
            return existing_payload

    CACHE_ROOT.mkdir(parents=True, exist_ok=True)
    # Reuse already-verified records sharing identical geometry & k-mesh before invoking Elk.
    geom_records: dict[str, dict] = {}
    if not force:
        proto_by_id = {p["id"]: p for p in protos}
        for pid, rec in existing_records.items():
            if pid in proto_by_id:
                geom_records.setdefault(geom_key(proto_by_id[pid]), rec)

    missing_by_geom: dict[str, dict] = {}
    for p in protos:
        gk = geom_key(p)
        if gk not in geom_records:
            missing_by_geom.setdefault(gk, p)

    if missing_by_geom:
        core_q: queue.Queue[int] = queue.Queue()
        for c in PHYSICAL_CORES:
            core_q.put(c)

        def _ref_worker(proto: dict) -> dict:
            cpu = core_q.get()
            try:
                return compute_prototype_reference(proto, cpu)
            finally:
                core_q.put(cpu)

        with concurrent.futures.ThreadPoolExecutor(max_workers=len(PHYSICAL_CORES)) as ex:
            futs = {ex.submit(_ref_worker, proto): gk for gk, proto in missing_by_geom.items()}
            for fut in concurrent.futures.as_completed(futs):
                gk = futs[fut]
                rec = fut.result()
                geom_records[gk] = rec
                print(
                    f"REF {rec['proto_id']:10s}: c94={rec['c94_meV_atom']:7.3f} (+-{rec['c94_uncertainty_meV_atom']:.3f}) | "
                    f"dp={rec['dp_meV_atom']:7.3f} (+-{rec['dp_uncertainty_meV_atom']:.3f}) | "
                    f"Fz={rec['forces_Ry_bohr'][0][2]:+.6f} (+-{rec['force_uncertainty_Ry_bohr']:.6f})",
                    flush=True,
                )

    records = dict(existing_records) if not force else {}
    for p in protos:
        rec = dict(geom_records[geom_key(p)])
        rec["proto_id"] = p["id"]
        records[p["id"]] = rec
    payload = {"schema_version": 1, "elk_sha256": sha256_file(ELK_BIN), "prototypes": records}
    ref_file.write_text(canonical_json(payload))
    return payload


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--verify-prototype", nargs="+", metavar="ID")
    parser.add_argument("--raw-dir", type=Path)
    parser.add_argument("--replay-verification", type=Path, metavar="EXTRACTED_CAMPAIGN")
    args = parser.parse_args()
    if args.replay_verification:
        print(canonical_json(replay_verification(args.replay_verification)), end="")
        return 0
    if not args.verify_prototype:
        if args.raw_dir:
            parser.error("--raw-dir requires --verify-prototype")
        ensure_references()
        return 0
    if not args.raw_dir:
        parser.error("--verify-prototype requires a new --raw-dir")
    lock = json.loads((CACHE_ROOT / "campaign-lock.json").read_text())
    prototypes = {p["id"]: p for block in lock["blocks"] for p in block["prototypes"]}
    cpus = [c for c in PHYSICAL_CORES if c in os.sched_getaffinity(0)]
    if len(args.verify_prototype) > len(cpus) or len(set(args.verify_prototype)) != len(args.verify_prototype):
        parser.error("Choose distinct prototypes with one available CPU each")
    if missing := set(args.verify_prototype) - prototypes.keys():
        parser.error("Unknown prototype IDs: " + ", ".join(sorted(missing)))
    args.raw_dir.mkdir(parents=True)
    with concurrent.futures.ThreadPoolExecutor(max_workers=len(args.verify_prototype)) as pool:
        jobs = {pid: pool.submit(compute_prototype_reference, prototypes[pid], cpu, args.raw_dir / pid)
                for pid, cpu in zip(args.verify_prototype, cpus)}
        measurements = {pid: job.result() for pid, job in jobs.items()}
    original = json.loads((CACHE_ROOT / "references.json").read_text())["prototypes"]
    differences = {pid: [key for key, value in record.items() if value != original[pid][key]]
                   for pid, record in measurements.items()}
    (args.raw_dir / "verification.json").write_text(canonical_json({
        "references_sha256": sha256_file(CACHE_ROOT / "references.json"),
        "differences": differences, "measurements": measurements,
    }))
    print(canonical_json(differences), end="")
    return 0


def replay_verification(root: Path) -> dict:
    archive = root / "headline-elk"
    record = json.loads((archive / "verification.json").read_text())
    if record["references_sha256"] != sha256_file(root / "references.json"):
        raise ValueError("Headline verification does not match the locked reference file")
    lock = json.loads((root / "campaign-lock.json").read_text())
    prototypes = {p["id"]: p for block in lock["blocks"] for p in block["prototypes"]}
    for pid, result in record["measurements"].items():
        proto = prototypes[pid]
        nat = len(proto["p1"]) + len(proto["p2_eq"])
        for level, expected in result["elk_levels"].items():
            folder = archive / pid / level
            eq = parse_elk_point(folder / "eq", nat, False)
            dp = parse_elk_point(folder / "dp", nat, True)
            measured = elk_observables(eq, dp, nat)
            if "c94_meV_atom" in expected:
                c94 = parse_elk_point(folder / "c94", nat, False)
                measured["c94_meV_atom"] = (c94["energy_Ha"] - eq["energy_Ha"]) * HA_TO_MEV / nat
            if measured != expected:
                raise ValueError(f"{folder}: raw Elk measurements differ from verification receipt")
    return record["differences"]


if __name__ == "__main__":
    raise SystemExit(main())
