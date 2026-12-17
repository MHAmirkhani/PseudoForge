#!/usr/bin/env python3
"""Prepare converged Elk highq references for Phase 4 pilots (Si PBE full-rel 4-phase and Al PBE scalar)."""
from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
import shutil
import sys
import time

ROOT = Path("/home/mammadzi/Pseudo Maker/pseudoforge")
sys.path.insert(0, str(ROOT / "tools"))

import pf_design as design  # noqa: E402
from pf_auto_reference import CUBIC, fetch_reference, qe_template  # noqa: E402
import pf_elk_reference as elk_ref  # noqa: E402


def build_reference(
    *,
    element: str,
    mass: str,
    valence: int,
    xc: str,
    rel: str,
    phase_specs: list[tuple[str, str, int, int]],
    out_dir: Path,
    ecutwfc: float,
    ecutrho: float,
    qe_k_base: int,
    qe_k_fine: int,
    rgk_base: float = 7.5,
) -> Path:
    if out_dir.exists():
        shutil.rmtree(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    binary = elk_ref.executable()
    species = elk_ref.species_file(binary, element)
    species_hash = design.digest(species)
    catalog = fetch_reference(None)
    cache = Path.home() / ".cache/pseudoforge/reference/elk-v1"
    cache.mkdir(parents=True, exist_ok=True)
    provenance = {"binary_sha256": design.digest(binary), "species_sha256": species_hash}
    deadline = time.monotonic() + 7200

    volumes = {}
    cases = []
    records = {}
    staging = out_dir / "_staging"
    raw = staging / "elk"
    raw.mkdir(parents=True, exist_ok=True)

    for phase, split, coarse, fine in phase_specs:
        label, _, _, positions = CUBIC[phase]
        key = f"{element}-X/{label}"
        fit = catalog["BM_fit_data"][key]
        volume = float(fit["min_volume"])
        volumes[phase] = volume
        nat = len(positions)
        observed = {}
        base_mesh, fine_mesh = coarse, fine
        max_mesh = max(20, fine)
        while True:
            levels = ((base_mesh, rgk_base), (base_mesh, 9.0), (fine_mesh, 9.0))
            for mesh, basis in levels:
                if (mesh, basis) in observed:
                    continue
                values = {}
                for tag, factor in (("eq", 1.0), ("c94", 0.94)):
                    src = elk_ref.elk_input(element, xc, rel, phase, factor * volume, mesh, basis)
                    total, entry, reused = elk_ref.point(
                        design, cache, src, binary, species, species_hash, provenance, lambda: None, deadline
                    )
                    shutil.copytree(entry, raw / phase / f"k{mesh}-rgk{basis:g}-{tag}")
                    values[tag] = total
                    print(f"Elk {element} {xc}/{rel} {phase}/{tag} {mesh}^3 rgk={basis:g} ({'cached' if reused else 'computed'})", flush=True)
                observed[mesh, basis] = (values["c94"] - values["eq"]) / nat
            accepted = [observed[lvl] for lvl in levels]
            drift = max(accepted) - min(accepted)
            if drift <= elk_ref.DRIFT_LIMIT:
                break
            if fine_mesh == max_mesh:
                raise RuntimeError(f"Elk {phase} drift {drift * 13605.693:.3f} meV/atom > 1.0 at max={max_mesh}")
            print(f"Refining {phase}: drift={drift * 13605.693:.3f} meV/atom", flush=True)
            base_mesh, fine_mesh = fine_mesh, min(max_mesh, fine_mesh + (fine - coarse))
        records[phase] = {
            "points": [{"mesh": k, "rgkmax": b, "value_Ry_atom": v, "accepted": (k, b) in levels} for (k, b), v in observed.items()],
            "max_drift_Ry_atom": drift,
        }
        for tag, factor, anchor, delta in (("eq", 1.0, "c94", 0.0), ("c94", 0.94, "eq", accepted[-1] * nat)):
            cid = f"{phase}-{tag}"
            (staging / f"{cid}.in").write_text(qe_template(element, mass, CUBIC[phase], volume * factor, relativity=rel))
            cases.append({
                "id": cid, "input": f"{cid}.in", "split": split, "group": phase, "relative_to": f"{phase}-{anchor}",
                "tolerances": {"relative_energy_Ry_atom": elk_ref.ERROR_LIMIT},
                "reference": {
                    "energy_Ry": delta, "kind": "all-electron", "xc": xc, "relativity": rel,
                    "source": f"Elk highq SHA-256 {provenance['binary_sha256']}, {phase}, FD {elk_ref.SMEARING_RY} Ry; see elk/metadata.json",
                },
            })

    metadata = {
        "provider": "elk", "binary": str(binary), **provenance, "species": str(species),
        "geometry": "ACWF unary equilibrium cell volumes and 94% volume",
        "reference_observable": "electronic free energy difference in Ry per atom",
        "volumes_A3_cell": volumes, "max_reference_drift_meV_atom": 1.0,
        "qe_meshes": [qe_k_base, qe_k_fine],
        "results": records,
    }
    design.write_json(raw / "metadata.json", metadata)
    protocol = {
        "schema_version": 1, "element": element, "valence_electrons": valence, "xc": xc, "relativity": rel,
        "selection": "accuracy", "repeats": 1,
        "reference_description": f"Elk highq {element} {xc} {rel} compression free energies",
        "benchmarks": cases,
        "convergence": {
            "base_k_mesh": [qe_k_base] * 3,
            "tolerance_fraction": 0.2,
            "levels": [
                {"ecutwfc": round(ecutwfc * 1.25, 4), "ecutrho": round(ecutrho * 1.25, 4), "k_mesh": [qe_k_base] * 3},
                {"ecutwfc": round(ecutwfc * 1.25, 4), "ecutrho": round(ecutrho * 1.25, 4), "k_mesh": [qe_k_fine] * 3},
            ],
            "max_refinements": 2,
        },
    }
    raw_proto = staging / "protocol.json"
    design.write_json(raw_proto, protocol)
    cand = {"id": "reference-settings", "engine": "oncvpsp", "family": "nc",
            "profile": "pseudoforge-auto", "ecutwfc": ecutwfc, "ecutrho": ecutrho, "stock": True}
    loaded = design.load_protocol(raw_proto, reference_candidate=cand)
    archive = out_dir / "material-inputs"
    hashes = design.archive_protocol(loaded, raw_proto.read_bytes(), archive)
    shutil.copytree(raw, archive / "elk")
    receipts = design.native_files(archive / "elk")
    design.sync_evidence(receipts, archive)
    hashes.update({str(file.relative_to(archive)): design.digest(file) for file in receipts})
    proto_path = archive / "protocol.json"
    ref_manifest = {
        "material_reference": {
            "description": protocol["reference_description"],
            "ecutwfc": ecutwfc,
            "ecutrho": ecutrho,
            "valence_electrons": valence,
            "input_hashes": hashes,
            "qe_refinements": protocol["convergence"]["max_refinements"],
            "provider": "elk",
            "provider_evidence": "material-inputs/elk/metadata.json",
            "protocol": "material-inputs/protocol.json",
        }
    }
    design.write_json(out_dir / "reference.json", ref_manifest)
    shutil.rmtree(staging)
    print(f"Wrote converged reference protocol: {proto_path}", flush=True)
    return proto_path


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--target", choices=("si", "al", "mg", "ge", "zr"), required=True)
    args = p.parse_args()
    base = Path("/home/mammadzi/.cache/pseudoforge/phase4-refs")
    if args.target == "si":
        build_reference(
            element="Si", mass="28.085", valence=4, xc="pbe", rel="full",
            phase_specs=[("diamond", "train", 8, 12), ("fcc", "train", 16, 20), ("bcc", "test", 16, 20), ("sc", "audit", 12, 16)],
            out_dir=base / "si-pbe-full-4phase", ecutwfc=60.0, ecutrho=240.0, qe_k_base=10, qe_k_fine=14,
        )
    elif args.target == "al":
        build_reference(
            element="Al", mass="26.9815385", valence=3, xc="pbe", rel="scalar",
            phase_specs=[("fcc", "train", 16, 20), ("bcc", "test", 16, 20), ("sc", "audit", 12, 16)],
            out_dir=base / "al-pbe-scalar-3phase", ecutwfc=50.0, ecutrho=400.0, qe_k_base=12, qe_k_fine=16,
        )
    elif args.target == "mg":
        build_reference(
            element="Mg", mass="24.305", valence=8, xc="pz", rel="full",
            phase_specs=[("fcc", "train", 16, 20), ("bcc", "test", 16, 20), ("sc", "audit", 12, 16)],
            out_dir=base / "mg-pz-full-3phase", ecutwfc=50.0, ecutrho=400.0, qe_k_base=12, qe_k_fine=16,
        )
    elif args.target == "ge":
        build_reference(
            element="Ge", mass="72.630", valence=4, xc="pz", rel="full",
            phase_specs=[("diamond", "train", 8, 12), ("fcc", "test", 16, 20), ("bcc", "audit", 16, 20)],
            out_dir=base / "ge-pz-full-3phase", ecutwfc=55.0, ecutrho=220.0, qe_k_base=10, qe_k_fine=14,
        )
    elif args.target == "zr":
        build_reference(
            element="Zr", mass="91.224", valence=12, xc="pbe", rel="full",
            phase_specs=[("fcc", "train", 16, 20), ("bcc", "test", 16, 20), ("sc", "audit", 12, 16)],
            out_dir=base / "zr-pbe-full-3phase", ecutwfc=60.0, ecutrho=480.0, qe_k_base=10, qe_k_fine=14,
            rgk_base=8.5,
        )


if __name__ == "__main__":
    main()
