#!/usr/bin/env python3
"""Reference registry, 118-element coverage map, and PySCF molecular AE verification."""

from __future__ import annotations

import argparse
from dataclasses import asdict, dataclass
import hashlib
import json
import math
import os
from pathlib import Path
import shutil
import time
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
ELEMENTS_TABLE = ROOT / "data" / "elements" / "table.tsv"
RY_EV = 13.605693122994

# Full IUPAC symbol list for Z=1..118 so Z=104..118 are disclosed alongside supported Z=1..103.
ELEMENTS_118 = (
    "H", "He", "Li", "Be", "B", "C", "N", "O", "F", "Ne",
    "Na", "Mg", "Al", "Si", "P", "S", "Cl", "Ar", "K", "Ca",
    "Sc", "Ti", "V", "Cr", "Mn", "Fe", "Co", "Ni", "Cu", "Zn",
    "Ga", "Ge", "As", "Se", "Br", "Kr", "Rb", "Sr", "Y", "Zr",
    "Nb", "Mo", "Tc", "Ru", "Rh", "Pd", "Ag", "Cd", "In", "Sn",
    "Sb", "Te", "I", "Xe", "Cs", "Ba", "La", "Ce", "Pr", "Nd",
    "Pm", "Sm", "Eu", "Gd", "Tb", "Dy", "Ho", "Er", "Tm", "Yb",
    "Lu", "Hf", "Ta", "W", "Re", "Os", "Ir", "Pt", "Au", "Hg",
    "Tl", "Pb", "Bi", "Po", "At", "Rn", "Fr", "Ra", "Ac", "Th",
    "Pa", "U", "Np", "Pu", "Am", "Cm", "Bk", "Cf", "Es", "Fm",
    "Md", "No", "Lr", "Rf", "Db", "Sg", "Bh", "Hs", "Mt", "Ds",
    "Rg", "Cn", "Nh", "Fl", "Mc", "Lv", "Ts", "Og",
)

PYSCF_XC = {"pz": "lda,vwn", "pw": "lda,pw", "pbe": "pbe", "pbesol": "pbesol", "r2scan": "r2scan"}


def _digest_bytes(raw: bytes) -> str:
    return hashlib.sha256(raw).hexdigest()


def _digest_file(path: Path) -> str:
    return _digest_bytes(path.read_bytes())


def default_registry_path(cache_root: Path | None = None) -> Path:
    root = Path(cache_root) if cache_root else (
        Path(os.environ.get("XDG_CACHE_HOME") or Path.home() / ".cache") / "pseudoforge" / "reference"
    )
    return root / "registry.json"


def _canonical_key(
    *,
    composition: str,
    prototype: str,
    volume_or_displacement: str,
    xc: str,
    relativity: str,
    spin: str,
    prop: str,
    method: str,
    numerical_settings: dict[str, Any],
    provider_version: str,
) -> str:
    payload = {
        "composition": composition,
        "prototype": prototype,
        "volume_or_displacement": volume_or_displacement,
        "xc": xc.lower(),
        "relativity": relativity.lower(),
        "spin": spin.lower(),
        "property": prop,
        "method": method,
        "numerical_settings": numerical_settings,
        "provider_version": provider_version,
    }
    raw = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode()
    return _digest_bytes(raw)


@dataclass
class ReferenceRecord:
    key: str
    composition: str
    prototype: str
    volume_or_displacement: str
    xc: str
    relativity: str
    spin: str
    property: str
    method: str
    numerical_settings: dict[str, Any]
    provider_version: str
    evidence_tier: str
    license: str
    inputs: dict[str, Any]
    outputs: dict[str, Any]
    convergence: dict[str, Any]
    uncertainty: dict[str, Any]
    input_hashes: dict[str, str]
    output_hashes: dict[str, str]
    domain_note: str
    created_utc: str


class ReferenceRegistry:
    """Persistent, content-keyed, checksum-verified reference entry catalog."""

    def __init__(self, path: Path | None = None) -> None:
        self.path = Path(path) if path else default_registry_path()
        self.entries: dict[str, dict[str, Any]] = {}
        self.load()

    def load(self) -> None:
        if self.path.is_file():
            data = json.loads(self.path.read_text(encoding="utf-8"))
            self.entries = dict(data.get("entries", {}))
        else:
            self.entries = {}

    def save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        payload = {"schema_version": 1, "entries": self.entries}
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(payload, indent=2, sort_keys=True) + "\n", encoding="utf-8")
        tmp.replace(self.path)

    def register(
        self,
        *,
        composition: str,
        prototype: str,
        volume_or_displacement: str,
        xc: str,
        relativity: str,
        spin: str,
        prop: str,
        method: str,
        numerical_settings: dict[str, Any],
        provider_version: str,
        evidence_tier: str,
        license_id: str,
        inputs: dict[str, Any],
        outputs: dict[str, Any],
        convergence: dict[str, Any],
        uncertainty: dict[str, Any],
        input_hashes: dict[str, str],
        output_hashes: dict[str, str],
        domain_note: str,
    ) -> dict[str, Any]:
        key = _canonical_key(
            composition=composition,
            prototype=prototype,
            volume_or_displacement=volume_or_displacement,
            xc=xc,
            relativity=relativity,
            spin=spin,
            prop=prop,
            method=method,
            numerical_settings=numerical_settings,
            provider_version=provider_version,
        )
        if key in self.entries:
            existing = self.entries[key]
            if existing.get("input_hashes") != input_hashes or existing.get("output_hashes") != output_hashes:
                raise ValueError(f"reference registry collision with mismatched checksums for key {key}")
            return existing
        rec = ReferenceRecord(
            key=key,
            composition=composition,
            prototype=prototype,
            volume_or_displacement=volume_or_displacement,
            xc=xc.lower(),
            relativity=relativity.lower(),
            spin=spin.lower(),
            property=prop,
            method=method,
            numerical_settings=numerical_settings,
            provider_version=provider_version,
            evidence_tier=evidence_tier,
            license=license_id,
            inputs=inputs,
            outputs=outputs,
            convergence=convergence,
            uncertainty=uncertainty,
            input_hashes=input_hashes,
            output_hashes=output_hashes,
            domain_note=domain_note,
            created_utc=time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        )
        row = asdict(rec)
        self.entries[key] = row
        self.save()
        return row

    def verify_entry(self, key: str, *, base_dir: Path | None = None) -> bool:
        entry = self.entries.get(key)
        if entry is None:
            raise KeyError(f"unknown reference registry key: {key}")
        if base_dir is not None:
            for map_key in ("input_hashes", "output_hashes"):
                for rel, digest in entry.get(map_key, {}).items():
                    target = base_dir / rel
                    if not target.is_file() or _digest_file(target) != digest:
                        return False
        return True

    def compatible_entries(
        self,
        *,
        composition: str,
        xc: str,
        relativity: str,
        spin: str = "unpolarized",
        prop: str | None = None,
    ) -> list[dict[str, Any]]:
        matches = []
        for entry in self.entries.values():
            if entry["composition"] != composition:
                continue
            if entry["xc"] != xc.lower() or entry["relativity"] != relativity.lower():
                continue
            if entry["spin"] != spin.lower():
                continue
            if prop and entry["property"] != prop:
                continue
            matches.append(entry)
        return matches


def record_elk_run(registry: ReferenceRegistry, metadata: dict[str, Any], archive_dir: Path) -> list[dict[str, Any]]:
    """Index all phases produced by pf_elk_reference into the reference registry."""
    written: list[dict[str, Any]] = []
    elk_dir = archive_dir / "elk"
    for phase, info in sorted((metadata.get("results") or {}).items()):
        pts = [p for p in info.get("points", []) if p.get("accepted")]
        fine_pt = pts[-1] if pts else None
        in_hashes: dict[str, str] = {}
        out_hashes: dict[str, str] = {}
        for label in ("eq", "c94"):
            if fine_pt:
                sub = f"k{fine_pt['mesh']}-rgk{fine_pt['rgkmax']:g}-{label}"
                for fname in ("elk.in", Path(metadata["species"]).name):
                    f = elk_dir / phase / sub / fname
                    if f.is_file():
                        in_hashes[str(f.relative_to(archive_dir))] = _digest_file(f)
                for fname in ("INFO.OUT", "elk.log"):
                    f = elk_dir / phase / sub / fname
                    if f.is_file():
                        out_hashes[str(f.relative_to(archive_dir))] = _digest_file(f)
        protocol_data = json.loads((archive_dir / "protocol.json").read_text(encoding="utf-8"))
        row = registry.register(
            composition=protocol_data["element"],
            prototype=phase,
            volume_or_displacement=f"eq_and_0.94V:{(metadata.get('volumes_A3_cell') or {}).get(phase)}",
            xc=protocol_data["xc"],
            relativity=protocol_data["relativity"],
            spin="spinorb" if protocol_data["relativity"] == "full" else "unpolarized",
            prop="relative_energy_Ry_atom",
            method="Elk FP-LAPW",
            numerical_settings={
                "fine_mesh": fine_pt["mesh"] if fine_pt else None,
                "rgkmax": fine_pt["rgkmax"] if fine_pt else None,
                "smearing_Ry": 0.0045,
            },
            provider_version=f"elk:{metadata['binary_sha256'][:12]}",
            evidence_tier="all_electron_solid_unary",
            license_id="GPL-3.0-or-later",
            inputs={"volumes_A3_cell": (metadata.get("volumes_A3_cell") or {}).get(phase)},
            outputs={"deformation_energy_Ry_atom": fine_pt["value_Ry_atom"] if fine_pt else None},
            convergence={
                "points": info.get("points", []),
                "max_drift_Ry_atom": info.get("max_drift_Ry_atom"),
                "max_drift_meV_atom": (info.get("max_drift_Ry_atom") or 0.0) * RY_EV * 1000.0,
            },
            uncertainty={"drift_bound_meV_atom": metadata.get("max_reference_drift_meV_atom")},
            input_hashes=in_hashes,
            output_hashes=out_hashes,
            domain_note=f"Measured unary {phase} phase for {protocol_data['element']} only; does not certify compounds.",
        )
        written.append(row)
    return written


def build_coverage_map(
    *,
    acwf_cache: Path | None = None,
    elk_species_dir: Path | None = None,
) -> dict[str, Any]:
    """Build a 118-element machine-readable reference coverage and evidence-tier map."""
    table_elements: dict[str, int] = {}
    for line in ELEMENTS_TABLE.read_text(encoding="utf-8").splitlines():
        if not line or line.startswith("#"):
            continue
        cols = line.split("\t")
        table_elements[cols[1]] = int(cols[0])

    acwf_file = acwf_cache or (
        Path(os.environ.get("XDG_CACHE_HOME") or Path.home() / ".cache")
        / "pseudoforge" / "reference" / "results-unaries-verification-PBE-v1-AE-average.json"
    )
    acwf_elements: set[str] = set()
    if acwf_file.is_file():
        data = json.loads(acwf_file.read_text(encoding="utf-8"))
        for key in data.get("BM_fit_data", {}):
            sym = key.split("-", 1)[0]
            acwf_elements.add(sym)

    species_dir = elk_species_dir
    if species_dir is None:
        for cand in (
            os.environ.get("ELK_SPECIES_DIR"),
            Path.home() / ".cache/pseudoforge/elk-test/root/usr/share/elk-lapw/species",
            Path("/usr/share/elk-lapw/species"),
        ):
            if cand and Path(cand).is_dir():
                species_dir = Path(cand)
                break
    elk_elements = {p.stem for p in species_dir.glob("*.in")} if species_dir and species_dir.is_dir() else set()

    has_pyscf = False
    for py_cand in (
        os.environ.get("PF_AE_PYTHON"),
        Path.home() / ".cache/pseudoforge/panel-runtime/ae/bin/python",
        shutil.which("python3"),
    ):
        if py_cand and Path(py_cand).is_file():
            # Fast directory probe without spawning a Python interpreter on every call
            site_root = Path(py_cand).resolve().parent.parent
            if any(site_root.glob("lib/python*/site-packages/pyscf/__init__.py")):
                has_pyscf = True
                break

    rows: list[dict[str, Any]] = []
    for z_num, sym in enumerate(ELEMENTS_118, 1):
        supported = sym in table_elements
        providers: list[str] = []
        if sym in acwf_elements:
            providers.append("acwf_pbe_scalar_unary")
        if sym in elk_elements:
            providers.append("elk_ae_unary")
        if supported and has_pyscf and z_num <= 86:
            providers.append("pyscf_ae_molecular")
        if supported:
            providers.append("qe_cutoff_ladder_proxy")
        tier = (
            "all_electron_unary"
            if ("acwf_pbe_scalar_unary" in providers or "elk_ae_unary" in providers)
            else ("molecular_ae" if "pyscf_ae_molecular" in providers else ("cutoff_proxy" if supported else "unsupported"))
        )
        rows.append({
            "z": z_num,
            "symbol": sym,
            "supported_by_pseudoforge_table": supported,
            "providers": providers,
            "highest_evidence_tier": tier,
            "limitation": (
                "Beyond Z=103; absent from data/elements/table.tsv"
                if not supported
                else "Unary/molecular evidence covers tested stoichiometries only, not arbitrary compounds"
            ),
        })
    return {
        "schema_version": 1,
        "total_elements": len(rows),
        "supported_elements": sum(1 for r in rows if r["supported_by_pseudoforge_table"]),
        "unsupported_elements": [r["symbol"] for r in rows if not r["supported_by_pseudoforge_table"]],
        "elements": rows,
    }


def evaluate_pyscf_molecular_reference(
    *,
    composition: str,
    geometry: list[tuple[str, tuple[float, float, float]]],
    xc: str = "pbe",
    relativity: str = "scalar",
    spin: int = 0,
    charge: int = 0,
    levels: tuple[tuple[str, int], ...] = (("def2-tzvp", 4), ("def2-qzvp", 5)),
    auxiliary: str = "def2-universal-jkfit",
) -> dict[str, Any]:
    """Compute converged PySCF AE energy & analytic gradients matching spin and relativistic convention."""
    import pyscf
    from pyscf import dft, gto, lib

    xc_key = xc.lower()
    if xc_key not in PYSCF_XC:
        raise ValueError(f"PySCF reference helper does not support XC {xc!r}")
    if relativity.lower() not in ("nonrel", "scalar"):
        raise ValueError(f"PySCF scalar/nonrel route does not cover relativity={relativity!r}")

    lib.num_threads(1)
    atom_spec = [(sym, tuple(float(c) for c in xyz)) for sym, xyz in geometry]
    level_rows: list[dict[str, Any]] = []
    basis_hashes: dict[str, str] = {}
    species = sorted({sym for sym, _ in atom_spec})
    for b_name in {b for b, _ in levels} | {auxiliary}:
        for sym in species:
            basis_hashes[f"{b_name}:{sym}"] = _digest_bytes(
                json.dumps(gto.basis.load(b_name, sym), sort_keys=True).encode()
            )

    for basis_name, grid_level in levels:
        t0 = time.monotonic()
        mol = gto.M(atom=atom_spec, unit="Angstrom", charge=charge, spin=spin, basis=basis_name, verbose=0)
        mf = dft.RKS(mol) if spin == 0 else dft.UKS(mol)
        if relativity.lower() == "scalar":
            mf = mf.sfx2c1e()
        mf = mf.density_fit(auxbasis=auxiliary)
        mf.xc = PYSCF_XC[xc_key]
        mf.grids.level = int(grid_level)
        mf.conv_tol = 1e-10
        mf.max_cycle = 150
        energy_ha = float(mf.kernel())
        if not mf.converged or not math.isfinite(energy_ha):
            raise RuntimeError(f"PySCF {basis_name}/grid{grid_level} did not converge")
        grad = mf.nuc_grad_method().kernel()
        forces_ry = (-2.0 * grad).tolist()
        level_rows.append({
            "basis": basis_name,
            "grid": int(grid_level),
            "auxiliary": auxiliary,
            "energy_Ry": energy_ha * 2.0,
            "forces_Ry_bohr": forces_ry,
            "wall_seconds": round(time.monotonic() - t0, 4),
        })

    energy_drift = (
        abs(level_rows[-1]["energy_Ry"] - level_rows[-2]["energy_Ry"])
        if len(level_rows) >= 2
        else 0.0
    )
    force_drift = 0.0
    if len(level_rows) >= 2:
        f_prev, f_curr = level_rows[-2]["forces_Ry_bohr"], level_rows[-1]["forces_Ry_bohr"]
        force_drift = max(abs(f_curr[a][j] - f_prev[a][j]) for a in range(len(f_curr)) for j in range(3))

    return {
        "schema_version": 1,
        "provider": "pyscf",
        "pyscf_version": pyscf.__version__,
        "libxc_version": dft.libxc.__version__,
        "composition": composition,
        "xc": xc_key,
        "relativity": relativity.lower(),
        "spin_2s": spin,
        "method": "UKS" if spin != 0 else "RKS",
        "hamiltonian": "sfx2c1e" if relativity.lower() == "scalar" else "nonrelativistic",
        "basis_hashes": basis_hashes,
        "levels": level_rows,
        "energy_Ry": level_rows[-1]["energy_Ry"],
        "forces_Ry_bohr": level_rows[-1]["forces_Ry_bohr"],
        "basis_grid_energy_drift_Ry": energy_drift,
        "basis_grid_force_drift_Ry_bohr": force_drift,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Manage PseudoForge reference registry and coverage map")
    sub = parser.add_subparsers(dest="cmd", required=True)
    p_cov = sub.add_parser("coverage", help="Print 118-element reference coverage JSON")
    p_cov.add_argument("-o", "--output", type=Path)

    p_ins = sub.add_parser("inspect", help="List or verify entries in a registry JSON")
    p_ins.add_argument("--registry", type=Path)
    args = parser.parse_args(argv)

    if args.cmd == "coverage":
        payload = build_coverage_map()
        text = json.dumps(payload, indent=2) + "\n"
        if args.output:
            args.output.write_text(text, encoding="utf-8")
        else:
            print(text, end="")
        return 0
    if args.cmd == "inspect":
        reg = ReferenceRegistry(args.registry)
        print(json.dumps({"path": str(reg.path), "count": len(reg.entries), "keys": sorted(reg.entries)}, indent=2))
        return 0
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
