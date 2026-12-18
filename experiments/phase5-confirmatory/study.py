"""Preregistered configuration, exclusions, block catalog, and helpers for Phase 5 confirmatory study."""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
P5_DIR = Path(__file__).resolve().parent
CACHE_ROOT = Path.home() / ".cache" / "pseudoforge" / "phase5-confirmatory"
PW_BIN = Path.home() / ".pseudoforge" / "bin" / "pw.x"
ACWF_REFS_DIR = Path.home() / ".cache" / "pseudoforge" / "qualification-next.Abm5pJ" / "frozen" / "references"
LOCK_PATH = P5_DIR / "campaign_lock.json"

EXCLUDED_CALIBRATION_ELEMENTS = frozenset({
    "Si", "Al", "Zr", "Be", "O", "Ti", "Ge", "C", "Li", "Mg", "Sc",
    "Ag", "Ga", "Sb", "In", "Te", "Zn", "P", "S", "Na", "K",
})

ATOMIC_MASSES = {
    "B": 10.81, "As": 74.9216,
    "Se": 78.971, "Ca": 40.078,
    "Sr": 87.62, "Ba": 137.327,
}

# Canonical primitive Bravais vectors (scaled by a0_bohr * volume_scale**(1/3)).
FCC_VECS = [
    [0.0, 0.5, 0.5],
    [0.5, 0.0, 0.5],
    [0.5, 0.5, 0.0],
]
SC_VECS = [
    [1.0, 0.0, 0.0],
    [0.0, 1.0, 0.0],
    [0.0, 0.0, 1.0],
]


def apply_shear(vecs: list[list[float]], delta: float) -> list[list[float]]:
    """Apply volume-preserving symmetric orthorhombic/shear strain to 3x3 lattice vectors."""
    if abs(delta) < 1e-12:
        return [list(r) for r in vecs]
    inv = 1.0 / (1.0 - delta * delta)
    return [[vx + delta * vy, delta * vx + vy, inv * vz] for vx, vy, vz in vecs]


def scaled_cell_bohr(geom: dict, volume_scale: float = 1.0, shear_delta: float = 0.0) -> list[list[float]]:
    """Compute exact 3x3 cell matrix in bohr shared identically between QE and Elk."""
    lin = float(geom["a0_bohr"]) * (float(volume_scale) ** (1.0 / 3.0))
    sheared = apply_shear(geom["lattice_vecs"], shear_delta)
    return [[lin * c for c in row] for row in sheared]


# Six preregistered comparison arms required by Phase 5.
PREREGISTERED_POLICIES = (
    "stock_per_engine",
    "published_library",
    "single_engine_bayesian",
    "uniform",
    "adaptive_no_transfer",
    "adaptive_with_transfer",
)

SEEDS = (37, 73, 109)

# Four empirically verified binary semiconductor/halide insulator blocks (zero Fermi-surface noise, <0.3 meV/at drift).
# All four target elements (B, Rb, Se, Cs) and fixed partner elements (As, Cl, Ca, Br) are disjoint from the 21 excluded elements.
CANDIDATE_BLOCKS = [
    {
        "block_id": "boron-BAs",
        "element": "B",
        "valence_electrons": 3,
        "period": 2,
        "partner": "As",
        "partner_arm": ("ld1", "paw", "psl-high"),
        "partner_valence": 15,
        "application": "Ultra-hard cubic BAs high-thermal-conductivity semiconductor and BN/BAs power electronics",
        "single_engine_arm": ("oncvpsp", "nc", "sg15"),
        "ecutwfc": 70.0,
        "ecutrho": 560.0,
        "base_k_mesh": [8, 8, 8],
        "qe_levels": [
            {"ecutwfc": 80.0, "ecutrho": 640.0, "k_mesh": [8, 8, 8]},
            {"ecutwfc": 85.0, "ecutrho": 680.0, "k_mesh": [10, 10, 10]},
        ],
        "elk_k_base": 8,
        "elk_k_fine": 10,
        "elk_force_k_base": 6,
        "elk_force_k_fine": 8,
        "elk_audit_k_base": 8,
        "elk_audit_k_fine": 10,
        "elk_rgkmax": 8.5,
        "elk_rmt": {"B": 1.56, "As": 2.08},
        "max_trials": 10,
        "training_core_hours": 0.65,
        "timeout_seconds": 600,
        "train_geom": {
            "phase_id": "zb",
            "lattice_vecs": FCC_VECS,
            "a0_bohr": 9.03,
            "positions_eq": [[0.0, 0.0, 0.0], [0.25, 0.25, 0.25]],
            "base_scale": 1.00,
            "compressed_scale": 0.94,
        },
        "test_geom": {
            "phase_id": "zb-wide",
            "lattice_vecs": FCC_VECS,
            "a0_bohr": 9.03,
            "positions_eq": [[0.0, 0.0, 0.0], [0.25, 0.25, 0.25]],
            "base_scale": 1.04,
            "compressed_scale": 0.88,
        },
        "disp_geom": {
            "phase_id": "zb-disp",
            "lattice_vecs": FCC_VECS,
            "a0_bohr": 9.03,
            "base_scale": 1.02,
            "positions_eq": [[0.0, 0.0, 0.0], [0.25, 0.25, 0.25]],
            "positions_disp": [[0.025, 0.0, 0.0], [0.25, 0.25, 0.25]],
        },
        "audit_geom": {
            "phase_id": "zb-shear",
            "lattice_vecs": FCC_VECS,
            "a0_bohr": 9.03,
            "base_scale": 0.97,
            "positions_eq": [[0.0, 0.0, 0.0], [0.25, 0.25, 0.25]],
            "shear_delta": 0.06,
        },
        "arms": [
            {"engine": "ld1", "family": "paw", "profile": "psl-high"},
            {"engine": "ld1", "family": "us", "profile": "psl-high"},
            {"engine": "ld1", "family": "nc", "profile": "psl-high"},
            {"engine": "oncvpsp", "family": "nc", "profile": "sg15"},
            {"engine": "oncvpsp", "family": "nc", "profile": "pseudodojo"},
            {"engine": "opium", "family": "nc", "profile": "opium"},
            {"engine": "atompaw", "family": "paw", "profile": "atompaw"},
            {"engine": "ape", "family": "nc", "profile": "pseudoforge-auto"},
        ],
        "library_arms": [
            {"id": "lib-sg15", "engine": "oncvpsp", "family": "nc", "profile": "sg15", "published_ecut": 55.0, "published_rho": 220.0},
            {"id": "lib-pseudodojo", "engine": "oncvpsp", "family": "nc", "profile": "pseudodojo", "published_ecut": 55.0, "published_rho": 220.0},
            {"id": "lib-pslhigh-paw", "engine": "ld1", "family": "paw", "profile": "psl-high", "published_ecut": 55.0, "published_rho": 440.0},
            {"id": "lib-psl031-paw", "engine": "ld1", "family": "paw", "profile": "psl-031", "published_ecut": 55.0, "published_rho": 440.0},
        ],
        "non_upf_arms": [
            {"engine": "fhi98pp", "family": "nc", "profile": "pseudoforge-auto", "format": "cpi", "consumer": "abinit", "relativity": "scalar", "partner_profile": "pseudoforge-auto"},
            {"engine": "gth", "family": "nc", "profile": "cp2k-gth", "format": "gth", "consumer": "abinit", "relativity": "scalar", "partner_profile": "cp2k-gth"},
        ],
    },
    {
        "block_id": "strontium-SrSe",
        "element": "Sr",
        "valence_electrons": 10,
        "period": 5,
        "partner": "Se",
        "partner_arm": ("oncvpsp", "nc", "sg15"),
        "partner_valence": 6,
        "application": "Alkaline-earth chalcogenide SrSe phosphor host and wide-gap optoelectronic lattice-matched barrier",
        "single_engine_arm": ("oncvpsp", "nc", "sg15"),
        "ecutwfc": 55.0,
        "ecutrho": 440.0,
        "base_k_mesh": [6, 6, 6],
        "qe_levels": [
            {"ecutwfc": 65.0, "ecutrho": 520.0, "k_mesh": [8, 8, 8]},
            {"ecutwfc": 75.0, "ecutrho": 600.0, "k_mesh": [8, 8, 8]},
        ],
        "elk_k_base": 6,
        "elk_k_fine": 8,
        "elk_test_k_base": 8,
        "elk_test_k_fine": 10,
        "elk_force_k_base": 4,
        "elk_force_k_fine": 6,
        "elk_audit_k_base": 6,
        "elk_audit_k_fine": 8,
        "elk_rgkmax": 8.5,
        "max_trials": 8,
        "training_core_hours": 0.45,
        "timeout_seconds": 600,
        "train_geom": {
            "phase_id": "rs",
            "lattice_vecs": FCC_VECS,
            "a0_bohr": 11.78,
            "positions_eq": [[0.0, 0.0, 0.0], [0.5, 0.5, 0.5]],
            "base_scale": 1.00,
            "compressed_scale": 0.94,
        },
        "test_geom": {
            "phase_id": "rs-wide",
            "lattice_vecs": FCC_VECS,
            "a0_bohr": 11.78,
            "positions_eq": [[0.0, 0.0, 0.0], [0.5, 0.5, 0.5]],
            "base_scale": 1.04,
            "compressed_scale": 0.90,
        },
        "disp_geom": {
            "phase_id": "rs-disp",
            "lattice_vecs": FCC_VECS,
            "a0_bohr": 11.78,
            "base_scale": 1.02,
            "positions_eq": [[0.0, 0.0, 0.0], [0.5, 0.5, 0.5]],
            "positions_disp": [[0.025, 0.0, 0.0], [0.5, 0.5, 0.5]],
        },
        "audit_geom": {
            "phase_id": "rs-shear",
            "lattice_vecs": FCC_VECS,
            "a0_bohr": 11.78,
            "base_scale": 0.97,
            "positions_eq": [[0.0, 0.0, 0.0], [0.5, 0.5, 0.5]],
            "shear_delta": 0.06,
        },
        "arms": [
            {"engine": "ld1", "family": "paw", "profile": "psl-high"},
            {"engine": "ld1", "family": "us", "profile": "psl-high"},
            {"engine": "oncvpsp", "family": "nc", "profile": "sg15"},
            {"engine": "oncvpsp", "family": "nc", "profile": "pseudodojo"},
            {"engine": "uspp", "family": "us", "profile": "gbrv"},
        ],
        "library_arms": [
            {"id": "lib-sssp-gbrv", "engine": "uspp", "family": "us", "profile": "gbrv", "published_ecut": 30.0, "published_rho": 240.0},
            {"id": "lib-sg15", "engine": "oncvpsp", "family": "nc", "profile": "sg15", "published_ecut": 50.0, "published_rho": 200.0},
            {"id": "lib-pseudodojo", "engine": "oncvpsp", "family": "nc", "profile": "pseudodojo", "published_ecut": 55.0, "published_rho": 220.0},
            {"id": "lib-pslhigh-paw", "engine": "ld1", "family": "paw", "profile": "psl-high", "published_ecut": 50.0, "published_rho": 400.0},
        ],
        "non_upf_arms": [],
    },
    {
        "block_id": "selenium-CaSe",
        "element": "Se",
        "valence_electrons": 6,
        "period": 4,
        "partner": "Ca",
        "partner_arm": ("oncvpsp", "nc", "sg15"),
        "partner_valence": 10,
        "application": "Alkaline-earth chalcogenide optoelectronic buffers, phosphors, and high-pressure II-VI/VI semiconductors",
        "single_engine_arm": ("oncvpsp", "nc", "sg15"),
        "ecutwfc": 55.0,
        "ecutrho": 440.0,
        "base_k_mesh": [6, 6, 6],
        "qe_levels": [
            {"ecutwfc": 65.0, "ecutrho": 520.0, "k_mesh": [8, 8, 8]},
            {"ecutwfc": 75.0, "ecutrho": 600.0, "k_mesh": [8, 8, 8]},
        ],
        "elk_k_base": 6,
        "elk_k_fine": 8,
        "elk_force_k_base": 4,
        "elk_force_k_fine": 6,
        "elk_audit_k_base": 6,
        "elk_audit_k_fine": 8,
        "elk_rgkmax": 8.5,
        "max_trials": 8,
        "training_core_hours": 0.45,
        "timeout_seconds": 600,
        "train_geom": {
            "phase_id": "rs",
            "lattice_vecs": FCC_VECS,
            "a0_bohr": 11.18,
            "positions_eq": [[0.0, 0.0, 0.0], [0.5, 0.5, 0.5]],
            "base_scale": 1.00,
            "compressed_scale": 0.94,
        },
        "test_geom": {
            "phase_id": "rs-wide",
            "lattice_vecs": FCC_VECS,
            "a0_bohr": 11.18,
            "positions_eq": [[0.0, 0.0, 0.0], [0.5, 0.5, 0.5]],
            "base_scale": 1.04,
            "compressed_scale": 0.88,
        },
        "disp_geom": {
            "phase_id": "rs-disp",
            "lattice_vecs": FCC_VECS,
            "a0_bohr": 11.18,
            "base_scale": 1.02,
            "positions_eq": [[0.0, 0.0, 0.0], [0.5, 0.5, 0.5]],
            "positions_disp": [[0.025, 0.0, 0.0], [0.5, 0.5, 0.5]],
        },
        "audit_geom": {
            "phase_id": "rs-shear",
            "lattice_vecs": FCC_VECS,
            "a0_bohr": 11.18,
            "base_scale": 0.97,
            "positions_eq": [[0.0, 0.0, 0.0], [0.5, 0.5, 0.5]],
            "shear_delta": 0.06,
        },
        "arms": [
            {"engine": "ld1", "family": "paw", "profile": "psl-031"},
            {"engine": "ld1", "family": "us", "profile": "psl-031"},
            {"engine": "ld1", "family": "nc", "profile": "psl-high"},
            {"engine": "oncvpsp", "family": "nc", "profile": "sg15"},
            {"engine": "oncvpsp", "family": "nc", "profile": "pseudodojo"},
        ],
        "library_arms": [
            {"id": "lib-sg15", "engine": "oncvpsp", "family": "nc", "profile": "sg15", "published_ecut": 55.0, "published_rho": 220.0},
            {"id": "lib-pseudodojo", "engine": "oncvpsp", "family": "nc", "profile": "pseudodojo", "published_ecut": 55.0, "published_rho": 220.0},
            {"id": "lib-psl031-paw", "engine": "ld1", "family": "paw", "profile": "psl-031", "published_ecut": 50.0, "published_rho": 400.0},
            {"id": "lib-psllow-paw", "engine": "ld1", "family": "paw", "profile": "psl-low", "published_ecut": 50.0, "published_rho": 400.0},
            {"id": "lib-pslhigh-nc", "engine": "ld1", "family": "nc", "profile": "psl-high", "published_ecut": 60.0, "published_rho": 240.0},
        ],
        "non_upf_arms": [
            {"engine": "adpack", "family": "nc", "profile": "adpack", "format": "openmx", "consumer": "openmx", "relativity": "full", "partner_profile": "adpack"},
        ],
    },
    {
        "block_id": "barium-BaSe",
        "element": "Ba",
        "valence_electrons": 10,
        "period": 6,
        "partner": "Se",
        "partner_arm": ("oncvpsp", "nc", "sg15"),
        "partner_valence": 6,
        "application": "Heavy alkaline-earth chalcogenide BaSe photocathode, X-ray phosphor, and high-k optical substrate",
        "single_engine_arm": ("oncvpsp", "nc", "sg15"),
        "ecutwfc": 55.0,
        "ecutrho": 440.0,
        "base_k_mesh": [6, 6, 6],
        "qe_levels": [
            {"ecutwfc": 65.0, "ecutrho": 520.0, "k_mesh": [8, 8, 8]},
            {"ecutwfc": 75.0, "ecutrho": 600.0, "k_mesh": [8, 8, 8]},
        ],
        "elk_k_base": 6,
        "elk_k_fine": 8,
        "elk_force_k_base": 6,
        "elk_force_k_fine": 8,
        "elk_audit_k_base": 6,
        "elk_audit_k_fine": 8,
        "elk_rgkmax": 8.5,
        "max_trials": 8,
        "training_core_hours": 0.45,
        "timeout_seconds": 600,
        "train_geom": {
            "phase_id": "rs",
            "lattice_vecs": FCC_VECS,
            "a0_bohr": 12.47,
            "positions_eq": [[0.0, 0.0, 0.0], [0.5, 0.5, 0.5]],
            "base_scale": 1.00,
            "compressed_scale": 0.94,
        },
        "test_geom": {
            "phase_id": "rs-wide",
            "lattice_vecs": FCC_VECS,
            "a0_bohr": 12.47,
            "positions_eq": [[0.0, 0.0, 0.0], [0.5, 0.5, 0.5]],
            "base_scale": 1.04,
            "compressed_scale": 0.90,
        },
        "disp_geom": {
            "phase_id": "rs-disp",
            "lattice_vecs": FCC_VECS,
            "a0_bohr": 12.47,
            "base_scale": 1.02,
            "positions_eq": [[0.0, 0.0, 0.0], [0.5, 0.5, 0.5]],
            "positions_disp": [[0.025, 0.0, 0.0], [0.5, 0.5, 0.5]],
        },
        "audit_geom": {
            "phase_id": "rs-shear",
            "lattice_vecs": FCC_VECS,
            "a0_bohr": 12.47,
            "base_scale": 0.97,
            "positions_eq": [[0.0, 0.0, 0.0], [0.5, 0.5, 0.5]],
            "shear_delta": 0.06,
        },
        "arms": [
            {"engine": "ld1", "family": "paw", "profile": "psl-high"},
            {"engine": "ld1", "family": "us", "profile": "psl-high"},
            {"engine": "oncvpsp", "family": "nc", "profile": "sg15"},
            {"engine": "oncvpsp", "family": "nc", "profile": "pseudodojo"},
            {"engine": "uspp", "family": "us", "profile": "gbrv"},
        ],
        "library_arms": [
            {"id": "lib-sssp-pslhigh", "engine": "ld1", "family": "paw", "profile": "psl-high", "published_ecut": 30.0, "published_rho": 240.0},
            {"id": "lib-gbrv", "engine": "uspp", "family": "us", "profile": "gbrv", "published_ecut": 40.0, "published_rho": 320.0},
            {"id": "lib-sg15", "engine": "oncvpsp", "family": "nc", "profile": "sg15", "published_ecut": 50.0, "published_rho": 200.0},
            {"id": "lib-pseudodojo", "engine": "oncvpsp", "family": "nc", "profile": "pseudodojo", "published_ecut": 55.0, "published_rho": 220.0},
        ],
        "non_upf_arms": [],
    },
]


def validate_non_calibration_blocks(blocks: list[dict] | None = None) -> None:
    """Abort if any Phase 5 block or fixed partner reuses a Phase 1-4 calibration or holdout element."""
    for blk in (blocks or CANDIDATE_BLOCKS):
        for role in ("element", "partner"):
            el = blk.get(role)
            if el and el in EXCLUDED_CALIBRATION_ELEMENTS:
                raise ValueError(f"Calibration element leakage detected ({role}): {el}")


def canonical_json(data: object) -> str:
    return json.dumps(data, indent=2, sort_keys=True, allow_nan=False) + "\n"


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with Path(path).open("rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def build_candidate_grid(blk: dict, *, single_engine: bool = False) -> list[dict]:
    """Build deterministic matched-cutoff candidate portfolio covering stock + perturbations."""
    ecut = blk["ecutwfc"]
    rho = blk["ecutrho"]
    arms = (
        [next(a for a in blk["arms"] if (a["engine"], a["family"], a["profile"]) == tuple(blk["single_engine_arm"]))]
        if single_engine
        else blk["arms"]
    )
    scales = (0.94, 0.97, 1.00, 1.03, 1.06)
    cands: list[dict] = []
    seen_ids: set[str] = set()
    seen_stock_arms: set[tuple[str, str]] = set()

    def _add(cand: dict) -> None:
        if cand["id"] not in seen_ids:
            seen_ids.add(cand["id"])
            cands.append(cand)

    for arm in arms:
        eng, fam, prof = arm["engine"], arm["family"], arm["profile"]
        tag = f"{eng}-{fam}-{prof}"
        is_stock = (eng, fam) not in seen_stock_arms
        seen_stock_arms.add((eng, fam))
        _add({
            "id": f"{tag}-stock",
            "engine": eng,
            "family": fam,
            "profile": prof,
            "ecutwfc": ecut,
            "ecutrho": rho,
            "stock": is_stock,
            "options": {},
        })
        if single_engine:
            for sc in (0.88, 0.91, 0.94, 0.97, 1.03, 1.06, 1.09, 1.12):
                for nlcc in ("off", "on"):
                    _add({
                        "id": f"{tag}-rc{int(round(sc*100))}-nlcc-{nlcc}",
                        "engine": eng, "family": fam, "profile": prof,
                        "ecutwfc": ecut, "ecutrho": rho,
                        "options": {"rcut_scale": sc, "nlcc": nlcc},
                    })
        else:
            for sc in scales:
                if sc != 1.0:
                    _add({
                        "id": f"{tag}-rc{int(round(sc*100))}",
                        "engine": eng, "family": fam, "profile": prof,
                        "ecutwfc": ecut, "ecutrho": rho,
                        "options": {"rcut_scale": sc},
                    })
            if eng in ("ld1", "oncvpsp", "uspp"):
                _add({
                    "id": f"{tag}-nlcc-on",
                    "engine": eng, "family": fam, "profile": prof,
                    "ecutwfc": ecut, "ecutrho": rho,
                    "options": {"nlcc": "on"},
                })
    return cands


def elk_env() -> dict[str, str]:
    env = dict(os.environ, OMP_NUM_THREADS="1", OPENBLAS_NUM_THREADS="1", MKL_NUM_THREADS="1")
    env.setdefault("OMPI_MCA_btl", "^uct")
    lib_dir = Path.home() / ".cache/pseudoforge/elk-test/root/usr/lib/x86_64-linux-gnu"
    if lib_dir.is_dir():
        cur = env.get("LD_LIBRARY_PATH", "")
        if str(lib_dir) not in cur.split(":"):
            env["LD_LIBRARY_PATH"] = f"{lib_dir}:{cur}" if cur else str(lib_dir)
    return env
