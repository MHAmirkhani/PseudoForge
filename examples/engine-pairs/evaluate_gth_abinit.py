#!/usr/bin/env python3
"""Replay the scalar Si PBE GTH coefficients in ABINIT's plane-wave basis."""
import argparse
from concurrent.futures import ThreadPoolExecutor, as_completed
from decimal import Decimal, InvalidOperation
import os
from pathlib import Path
import shutil

from evaluate_abinit import design, input_text, parse_energy
from evaluate_cp2k import BOHR_ANGSTROM, RY_TO_MEV, diamond_length

TABLES = design.ROOT / "data/params/cp2k-gth/tables"


def coefficient_row(fields, count):
    coeffs = tuple(Decimal(field) for field in fields[:count])
    if len(coeffs) != count or any(not value.is_finite() for value in coeffs):
        raise ValueError("invalid GTH coefficient row")
    return coeffs


def scalar_payload(path, *, abinit):
    rows = [line.split() for line in path.read_text().splitlines() if line.strip()]
    if abinit:
        if rows[1][:2] != ["14", "4"] or rows[2][:3] != ["10", "11", "1"]:
            raise ValueError("expected an ABINIT format-10 Si q4 PBE potential with s and p channels")
        index = 3
    else:
        if (rows[0][0] != "Si" or rows[0][1] not in ("GTH-PBE-q4", "GTH-PBE-PSEUDOFORGE")
                or tuple(map(int, rows[1])) != (2, 2)):
            raise ValueError("expected a four-valence scalar Si PBE GTH potential")
        index = 2
    local_terms = int(rows[index][1])
    if (not 0 <= local_terms <= 4 or int(rows[index + 1][0]) != 2
            or not abinit and len(rows[index]) != local_terms + 2):
        raise ValueError("expected a finite GTH local term and two nonlocal channels")
    local = coefficient_row(rows[index][:1] + rows[index][2:2 + local_terms], local_terms + 1)
    if local[0] <= 0:
        raise ValueError("local GTH radius must be positive")
    cursor = index + 2
    channels = []
    # Compare both scalar matrices in a common 3-projector space.
    # An explicit zero-coupled extra projector gives the same operator.
    for _ in range(2):
        radius, = coefficient_row(rows[cursor], 1)
        n = int(rows[cursor][1])
        if not 1 <= n <= 3 or radius <= 0:
            raise ValueError("expected a positive radius and one to three GTH projectors")
        matrix = [[Decimal(0)] * 3 for _ in range(3)]
        for row_index in range(n):
            fields = rows[cursor + row_index][2:] if row_index == 0 else rows[cursor + row_index]
            if not abinit and len(fields) != n - row_index:
                raise ValueError("invalid CP2K GTH triangular coefficient row")
            matrix[row_index][row_index:n] = coefficient_row(fields, n - row_index)
        cursor += n
        channels.append((radius, matrix))
    if not abinit and cursor != len(rows):
        raise ValueError("unexpected records in the scalar CP2K file")
    return local, channels


def serialize_scalar_abinit(payload):
    """Write format 10 with the scalar coefficients and explicit zero SOC terms."""
    (local_radius, *local_coefficients), channels = payload
    lines = ["Scalar Si PBE GTH in ABINIT format 10", "14 4 0", "10 11 1 0 2001 0",
             " ".join(map(str, (local_radius, len(local_coefficients), *local_coefficients))),
             str(len(channels))]
    for angular_momentum, (radius, matrix) in enumerate(channels):
        count = max((column + 1 for row in matrix for column, value in enumerate(row) if value), default=1)
        for i in range(count):
            header = (radius, count) if i == 0 else ()
            lines.append(" ".join(map(str, (*header, *matrix[i][i:count]))))
        if angular_momentum:
            lines.extend(" ".join(["0.0"] * remaining) for remaining in range(count, 0, -1))
    return "\n".join(lines) + "\n"


def evaluate(cases, folder, solver, env, cutoff, mesh, timeout):
    energies, times = {}, {}
    # Match the CP2K MONKHORST-PACK convention. Its even shifted grid in
    # primitive coordinates lacks the full FCC point symmetry.
    shift = "3*0.5" if mesh % 2 == 0 else "0 0 0"
    for case in cases:
        name = case["id"]
        run = folder / name
        run.mkdir(parents=True)
        length = diamond_length(case) / BOHR_ANGSTROM
        deck = input_text(length, cutoff, mesh, "pbe", pseudo="../../Silicon.abinit", shift=shift)
        (run / "si.abi").write_text(deck + "nspinor 1\nkptopt 2\nchksymbreak 0\n")
        times[name] = design.execute([solver, "si.abi"], run, run / "stdout.log", env, timeout)
        energy = parse_energy((run / "si.abo").read_text(errors="replace"), run)
        energies[name] = {"energy_Ry": energy * 2}
    signed = {
        case["id"]: (energies[case["id"]]["energy_Ry"] - energies[case["relative_to"]]["energy_Ry"])
        * RY_TO_MEV / len(case["composition"]) for case in cases
    }
    return {"ecut_Ha": cutoff, "mesh": mesh, "shift": shift, "energy_Ry": energies,
            "wall_seconds": times, "signed_meV_atom": signed}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("protocol", type=Path)
    parser.add_argument("--abinit", required=True)
    parser.add_argument("--cp2k-potential", type=Path, default=TABLES / "cp2k/pbe/Si-q4")
    representation = parser.add_mutually_exclusive_group()
    representation.add_argument("--abinit-potential", type=Path, default=TABLES / "abinit/pbe/Si-q4")
    representation.add_argument("--from-cp2k", action="store_true",
                                help="serialize the supplied scalar coefficients in ABINIT format 10")
    parser.add_argument("--split", choices=("train", "test"), default="train")
    parser.add_argument("--level", action="append", nargs=2, type=int, required=True, metavar=("ECUT_HA", "K"))
    parser.add_argument("--jobs", type=int, default=1)
    parser.add_argument("--timeout", type=int, default=900)
    parser.add_argument("-o", "--output", type=Path, required=True)
    args = parser.parse_args()
    solver = shutil.which(args.abinit)
    levels = [tuple(level) for level in args.level]
    if (not solver or min(args.jobs, args.timeout) < 1 or any(min(level) < 1 for level in levels)
            or len(set(levels)) != len(levels)):
        parser.error("supply an executable ABINIT and distinct positive cutoff/mesh levels")
    solver = str(Path(solver).resolve())
    try:
        original = args.protocol.read_bytes()
        protocol = design.load_protocol(args.protocol)
        if args.protocol.read_bytes() != original or (protocol["element"], protocol["xc"], protocol["relativity"]) != (
                "Si", "pbe", "scalar"):
            raise ValueError("provide an unchanged scalar-PBE Si diamond EOS protocol")
        cases = [case for case in protocol["benchmarks"] if case["split"] == args.split]
        for case in cases:
            diamond_length(case)
            if "relative_to" not in case:
                raise ValueError("each EOS case needs a relative-energy anchor")
        out = args.output.resolve()
        out.mkdir()
        cp2k, abinit = out / "Silicon.gth", out / "Silicon.abinit"
        shutil.copyfile(args.cp2k_potential, cp2k)
        payload = scalar_payload(cp2k, abinit=False)
        if args.from_cp2k:
            abinit.write_text(serialize_scalar_abinit(payload))
        else:
            shutil.copyfile(args.abinit_potential, abinit)
        if payload != scalar_payload(abinit, abinit=True):
            raise ValueError("CP2K and ABINIT scalar GTH operators differ")
        archive = out / "protocol-inputs"
        hashes = design.archive_protocol(protocol, original, archive)
        cases = [case for case in design.load_protocol(archive / "protocol.json")["benchmarks"]
                 if case["split"] == args.split]
    except (ValueError, OSError, IndexError, InvalidOperation) as error:
        parser.error(str(error))
    report = {
        "schema_version": 1, "scope": "fixed scalar Si GTH plane-wave convergence diagnostic",
        "solver_sha256": design.digest(solver), "cp2k_gth_sha256": design.digest(cp2k),
        "abinit_gth_sha256": design.digest(abinit), "input_sha256": hashes,
        "scalar_payload_verified": True, "serialized_from_cp2k": args.from_cp2k, "split": args.split,
        "levels": {}, "complete": False,
    }
    report_path = out / "report.json"
    design.write_json(report_path, report)
    env = dict(os.environ, OMP_NUM_THREADS="1", OPENBLAS_NUM_THREADS="1", MKL_NUM_THREADS="1")
    env.setdefault("OMPI_MCA_btl", "^uct")
    with ThreadPoolExecutor(max_workers=args.jobs) as pool:
        jobs = {}
        for cutoff, mesh in levels:
            name = f"ecut{cutoff}-k{mesh}"
            jobs[pool.submit(evaluate, cases, out / name, solver, env, cutoff, mesh, args.timeout)] = name
        for job in as_completed(jobs):
            try:
                result = job.result()
            except (ValueError, OSError) as error:
                result = {"error": str(error)}
            report["levels"][jobs[job]] = result
            design.write_json(report_path, report)
    report["complete"] = True
    design.write_json(report_path, report)
    return 2 if any("error" in row for row in report["levels"].values()) else 0


if __name__ == "__main__":
    raise SystemExit(main())
