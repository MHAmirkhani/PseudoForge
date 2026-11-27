"""Pre-registered study definitions and decision rule for the final PseudoForge campaign."""
from __future__ import annotations

import hashlib
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
CACHE_ROOT = Path.home() / ".cache" / "pseudoforge" / "final-campaign"
LOCK_PATH = CACHE_ROOT / "campaign-lock.json"

RY_TO_MEV = 13605.693122994
HA_TO_MEV = 27211.386245988
BOHR_PER_ANG = 1.0 / 0.529177210903

PW_BIN = Path.home() / ".pseudoforge" / "bin" / "pw.x"
ELK_BIN = Path.home() / ".cache" / "pseudoforge" / "elk-test" / "root" / "usr" / "bin" / "elk-lapw"
ELK_SPECIES_DIR = Path.home() / ".cache" / "pseudoforge" / "elk-test" / "root" / "usr" / "share" / "elk-lapw" / "species"
ELK_LIB_DIR = Path.home() / ".cache" / "pseudoforge" / "elk-test" / "root" / "usr" / "lib" / "x86_64-linux-gnu"

ACWF_DIR = Path.home() / ".cache" / "pseudoforge" / "qualification-next.Abm5pJ" / "references"
ACWF_OXIDES_AE = ACWF_DIR / "results-oxides-verification-PBE-v1-AE-average.json"
ACWF_OXIDES_FLEUR = ACWF_DIR / "results-oxides-verification-PBE-v1-fleur.json"
ACWF_OXIDES_WIEN2K = ACWF_DIR / "results-oxides-verification-PBE-v1-wien2k-dk_0.06.json"
ACWF_OXIDES_AE_SHA256 = "6dd6873cde0d80da9126ef9b5bc8f0489ee3e1ad27d2860fab719591579c11f9"
ACWF_OXIDES_FLEUR_SHA256 = "2b62b357a9d2f25017f8c13804d7605aff9200cc3736c347dea903bbea613424"
ACWF_OXIDES_WIEN2K_SHA256 = "b5ab624eb2c9e83ecb1d3f315abd59c2b14fd1e5da19e4239d092afab8633309"

SEEDS = [37, 73, 109]
PHYSICAL_CORES = [0, 2, 4, 6, 8, 10]
ATOMIC_MASSES = {
    "Be": 9.01218,
    "O": 15.999,
    "Mg": 24.305,
    "S": 32.06,
    "Se": 78.971,
    "Te": 127.60,
    "Zn": 65.38,
    "Zr": 91.224,
    "Sn": 118.71,
    "In": 114.818,
    "N": 14.007,
    "P": 30.97376,
    "As": 74.9216,
    "Ba": 137.327,
    "Ca": 40.078,
    "Cl": 35.45,
}

# Frozen Decision Rule evaluated mechanically on held-out replayed data only.
DECISION_RULE = {
    "version": 1,
    "criterion_a_stock_drift_meV_atom": 0.3,
    "positive_cpc_thresholds": {
        "max_relative_energy_error_meV_atom": 5.0,
        "max_numerical_drift_meV_atom": 1.0,
        "require_resolved_force_observable": True,
        "force_resolution_rule": (
            "|F_err(stock)| - |F_err(policy)| > combined_force_uncertainty, where "
            "combined_force_uncertainty = sqrt(drift_force_qe^2 + ref_force_uncertainty^2) "
            "and ref_force_uncertainty = max(|F_r9 - F_r8|, |F_rmt96 - F_r8|) on Elk FP-LAPW+lo"
        ),
        "min_qualifying_blocks": 1,
    },
    "pivot_branch": {
        "trigger": "zero blocks satisfy all three positive_cpc_thresholds simultaneously",
        "action": "deliver honest negative/mixed reproducibility and null-result manuscript package",
    },
}

# Partner pseudopotentials held fixed during single-element optimization.
# Note: O_tight uses tightened ONCVPSP rcut_scale=0.76 (converged to <0.1 meV/atom vs ACWF AE).
PARTNER_SPECS = {
    "Be_pd": {"element": "Be", "engine": "oncvpsp", "family": "nc", "profile": "pseudodojo", "options": {}},
    "Zn_pd": {"element": "Zn", "engine": "oncvpsp", "family": "nc", "profile": "pseudodojo", "options": {}},
    "Zr_pd": {"element": "Zr", "engine": "oncvpsp", "family": "nc", "profile": "pseudodojo", "options": {}},
    "O_tight": {"element": "O", "engine": "oncvpsp", "family": "nc", "profile": "pseudodojo", "options": {"rcut_scale": 0.76}},
    "S_pd": {"element": "S", "engine": "oncvpsp", "family": "nc", "profile": "pseudodojo", "options": {}},
    "Se_pd": {"element": "Se", "engine": "oncvpsp", "family": "nc", "profile": "pseudodojo", "options": {}},
    "N_pd": {"element": "N", "engine": "oncvpsp", "family": "nc", "profile": "pseudodojo", "options": {}},
    "P_pd": {"element": "P", "engine": "oncvpsp", "family": "nc", "profile": "pseudodojo", "options": {}},
    "Cl_pd": {"element": "Cl", "engine": "oncvpsp", "family": "nc", "profile": "pseudodojo", "options": {}},
}


def prototype_record(
    proto_id: str,
    split: str,
    s1: str,
    s2: str,
    ibrav: int,
    a_bohr: float,
    p1: list[tuple[float, float, float]],
    p2_eq: list[tuple[float, float, float]],
    p2_dp: list[tuple[float, float, float]],
    rmt1: float,
    rmt2: float,
    smearing: bool,
    k_mesh: list[int],
    k_fine: list[int],
    acwf_oxide_key: str | None = None,
) -> dict:
    return {
        "id": proto_id,
        "split": split,
        "species": [s1, s2],
        "ibrav": ibrav,
        "a_bohr": a_bohr,
        "p1": [list(x) for x in p1],
        "p2_eq": [list(x) for x in p2_eq],
        "p2_dp": [list(x) for x in p2_dp],
        "rmts": {s1: rmt1, s2: rmt2},
        "smearing": smearing,
        "k_mesh": k_mesh,
        "k_fine": k_fine,
        "acwf_oxide_key": acwf_oxide_key,
    }


def build_blocks() -> list[dict]:
    """Return the pre-registered non-calibration solid blocks across 5 elements and 3 engines."""
    # Displaced anion by (0.02, 0.02, -0.02) in FCC (= (0, 0, +0.02)*a Cartesian)
    # and (0, 0, +0.02) in fluorite (= (0, 0, +0.02)*a Cartesian).
    def opium_cands(prefix: str, rcs: tuple[float, ...], methods: tuple[str, ...], ecut: int):
        out = []
        n = 0
        for rc in rcs:
            for m in methods:
                n += 1
                if rc == 1.00 and m == "opt":
                    opts = {}
                    cid = f"{prefix}-stock"
                else:
                    opts = {"rcut_scale": rc, "engine_options": [f"method={m}"]}
                    cid = f"{prefix}-{n:03d}"
                out.append({
                    "id": cid,
                    "engine": "opium",
                    "family": "nc",
                    "profile": "opium",
                    "options": opts,
                    "ecutwfc": ecut,
                    "ecutrho": ecut * 4,
                })
        return out

    be_ld1_cands = []
    n = 0
    for rc in (0.96, 1.00, 1.03, 1.045, 1.06, 1.09):
        for nc_form in ("separable", "semilocal"):
            for nlcc in ("off", "on"):
                n += 1
                if rc == 1.00 and nc_form == "separable" and nlcc == "off":
                    opts = {}
                    cid = "be-stock"
                else:
                    opts = {"rcut_scale": rc, "nc_form": nc_form, "nlcc": nlcc}
                    cid = f"be-{n:03d}"
                be_ld1_cands.append({
                    "id": cid,
                    "engine": "ld1",
                    "family": "nc",
                    "profile": "psl-high",
                    "options": opts,
                    "ecutwfc": 85,
                    "ecutrho": 340,
                })

    be_paw_cands = []
    n = 0
    for rc in (0.78, 0.82, 0.85, 0.88, 0.94, 1.00):
        for loc in (None, "0", "1"):
            n += 1
            if rc == 1.00 and loc is None:
                opts = {}
                cid = "bep-stock"
            else:
                opts = {"rcut_scale": rc}
                if loc is not None:
                    opts["engine_options"] = [f"paw.local_channel={loc}"]
                cid = f"bep-{n:03d}"
            be_paw_cands.append({
                "id": cid,
                "engine": "atompaw",
                "family": "paw",
                "profile": "atompaw",
                "options": opts,
                "ecutwfc": 85,
                "ecutrho": 340,
            })

    ld1_cands = []
    n = 0
    for d_rc in (1.50, 1.65, 1.80, 2.00, 2.30):
        for nc_form in ("separable", "semilocal"):
            for nlcc in ("off", "on"):
                n += 1
                if d_rc == 2.30 and nc_form == "separable" and nlcc == "off":
                    opts = {}
                    cid = "zn-stock"
                else:
                    opts = {"channel_radii": [f"2:{d_rc:.2f}"], "nc_form": nc_form, "nlcc": nlcc}
                    cid = f"zn-{n:03d}"
                ld1_cands.append({
                    "id": cid,
                    "engine": "ld1",
                    "family": "nc",
                    "profile": "psl-high",
                    "options": opts,
                    "ecutwfc": 85,
                    "ecutrho": 340,
                })

    return [
        {
            "block_id": "beryllium-ld1-Be",
            "title": "Alkaline-earth chalcogenides and oxide (Be 2e, QE ld1 NC)",
            "application": "Wide-gap UV optoelectronics, radiation windows, and neutron moderators",
            "element": "Be",
            "valence_electrons": 2,
            "engine": "ld1",
            "family": "nc",
            "profile": "psl-high",
            "period": 2,
            "base_ecut": 85,
            "fine_ecut": 105,
            "convergence_k_mesh": [8, 8, 8],
            "training_core_hours": 0.22,
            "timeout_seconds": 360,
            "tolerances": {"relative_energy_meV_atom": 5.0, "force_max_Ry_bohr": 0.0020},
            "partners": {"O": "O_tight", "S": "S_pd", "Se": "Se_pd"},
            "prototypes": [
                prototype_record("beo_zb_be", "train", "Be", "O", 2, 7.180, [(0, 0, 0)], [(0.25, 0.25, 0.25)], [(0.27, 0.27, 0.23)], 1.40, 1.40, False, [8, 8, 8], [10, 10, 10], None),
                prototype_record("bes_zb", "test", "Be", "S", 2, 9.190, [(0, 0, 0)], [(0.25, 0.25, 0.25)], [(0.27, 0.27, 0.23)], 1.65, 1.95, False, [8, 8, 8], [10, 10, 10], None),
                prototype_record("bese_zb", "test", "Be", "Se", 2, 9.750, [(0, 0, 0)], [(0.25, 0.25, 0.25)], [(0.27, 0.27, 0.23)], 1.70, 2.15, False, [8, 8, 8], [10, 10, 10], None),
            ],
            "candidates": be_ld1_cands,
        },
        {
            "block_id": "zinc-ld1-Zn",
            "title": "II-VI chalcogenides (Zn 12e, QE ld1 NC)",
            "application": "Piezoelectric actuators and wide-gap visible/UV emitters",
            "element": "Zn",
            "valence_electrons": 12,
            "engine": "ld1",
            "family": "nc",
            "profile": "psl-high",
            "period": 4,
            "base_ecut": 85,
            "fine_ecut": 110,
            "convergence_k_mesh": [6, 6, 6],
            "training_core_hours": 0.45,
            "timeout_seconds": 600,
            "tolerances": {"relative_energy_meV_atom": 5.0, "force_max_Ry_bohr": 0.0020},
            "partners": {"S": "S_pd", "Se": "Se_pd", "O": "O_tight"},
            "prototypes": [
                prototype_record("zns_zb", "train", "Zn", "S", 2, 10.220, [(0, 0, 0)], [(0.25, 0.25, 0.25)], [(0.27, 0.27, 0.23)], 2.15, 2.00, False, [6, 6, 6], [8, 8, 8], None),
                prototype_record("znse_zb", "test", "Zn", "Se", 2, 10.710, [(0, 0, 0)], [(0.25, 0.25, 0.25)], [(0.27, 0.27, 0.23)], 2.20, 2.15, False, [6, 6, 6], [8, 8, 8], None),
                prototype_record("zno_rs_zn", "test", "Zn", "O", 2, 8.180, [(0, 0, 0)], [(0.50, 0.50, 0.50)], [(0.52, 0.52, 0.48)], 2.00, 1.60, True, [6, 6, 6], [8, 8, 8], "Zn-XO"),
            ],
            "candidates": ld1_cands,
        },
        {
            "block_id": "oxide-opium-O",
            "title": "Wide-gap dielectric and ceramic oxides (O 6e, OPIUM)",
            "application": "High-k gate dielectrics and optical/refractory ceramic oxides",
            "element": "O",
            "valence_electrons": 6,
            "engine": "opium",
            "family": "nc",
            "profile": "opium",
            "period": 2,
            "base_ecut": 90,
            "fine_ecut": 105,
            "convergence_k_mesh": [6, 6, 6],
            "training_core_hours": 0.09,
            "timeout_seconds": 600,
            "tolerances": {"relative_energy_meV_atom": 5.0, "force_max_Ry_bohr": 0.0020},
            "partners": {"Be": "Be_pd", "Zn": "Zn_pd", "Zr": "Zr_pd"},
            "prototypes": [
                prototype_record("beo_zb", "train", "Be", "O", 2, 7.180, [(0, 0, 0)], [(0.25, 0.25, 0.25)], [(0.27, 0.27, 0.23)], 1.40, 1.40, False, [6, 6, 6], [8, 8, 8], None),
                prototype_record("zno_rs", "test", "Zn", "O", 2, 8.180, [(0, 0, 0)], [(0.50, 0.50, 0.50)], [(0.52, 0.52, 0.48)], 2.00, 1.60, True, [6, 6, 6], [8, 8, 8], "Zn-XO"),
                prototype_record("zro2_fl", "test", "Zr", "O", 2, 9.668, [(0, 0, 0)], [(0.25, 0.25, 0.25), (0.75, 0.75, 0.75)], [(0.27, 0.27, 0.23), (0.75, 0.75, 0.75)], 2.25, 1.60, False, [6, 6, 6], [8, 8, 8], "Zr-XO2"),
            ],
            "candidates": opium_cands("ox", (0.64, 0.70, 0.76, 0.84, 0.92, 1.00), ("opt", "tm", "kerker"), 90),
        },
        {
            "block_id": "telluride-opium-Te",
            "title": "Optoelectronic tellurides and tellurium oxide (Te 16e, OPIUM)",
            "application": "Infrared detectors, solar absorbers, and acousto-optic crystals",
            "element": "Te",
            "valence_electrons": 16,
            "engine": "opium",
            "family": "nc",
            "profile": "opium",
            "period": 5,
            "base_ecut": 95,
            "fine_ecut": 120,
            "convergence_k_mesh": [8, 8, 8],
            "training_core_hours": 1.60,
            "timeout_seconds": 900,
            "tolerances": {"relative_energy_meV_atom": 5.0, "force_max_Ry_bohr": 0.0020},
            "partners": {"O": "O_tight", "Zn": "Zn_pd", "Be": "Be_pd"},
            "prototypes": [
                prototype_record("teo2_fl", "train", "Te", "O", 2, 10.178, [(0, 0, 0)], [(0.25, 0.25, 0.25), (0.75, 0.75, 0.75)], [(0.27, 0.27, 0.23), (0.75, 0.75, 0.75)], 2.35, 1.65, True, [8, 8, 8], [10, 10, 10], "Te-XO2"),
                prototype_record("znte_zb", "test", "Zn", "Te", 2, 11.530, [(0, 0, 0)], [(0.25, 0.25, 0.25)], [(0.27, 0.27, 0.23)], 2.30, 2.40, False, [8, 8, 8], [10, 10, 10], None),
                prototype_record("bete_zb", "test", "Be", "Te", 2, 10.620, [(0, 0, 0)], [(0.25, 0.25, 0.25)], [(0.27, 0.27, 0.23)], 1.75, 2.40, False, [8, 8, 8], [10, 10, 10], None),
            ],
            "candidates": opium_cands("te", (0.94, 1.00, 1.08, 1.16), ("opt", "tm", "kerker"), 95),
        },
        {
            "block_id": "indium-opium-In",
            "title": "III-V and halide indium semiconductors (In 13e, OPIUM)",
            "application": "High-speed photonics, telecom lasers, and halide scintillators",
            "element": "In",
            "valence_electrons": 13,
            "engine": "opium",
            "family": "nc",
            "profile": "opium",
            "period": 5,
            "base_ecut": 85,
            "fine_ecut": 110,
            "convergence_k_mesh": [6, 6, 6],
            "training_core_hours": 0.85,
            "timeout_seconds": 600,
            "tolerances": {"relative_energy_meV_atom": 5.0, "force_max_Ry_bohr": 0.0020},
            "partners": {"P": "P_pd", "N": "N_pd", "Cl": "Cl_pd"},
            "prototypes": [
                prototype_record("inp_zb", "train", "In", "P", 2, 11.090, [(0, 0, 0)], [(0.25, 0.25, 0.25)], [(0.27, 0.27, 0.23)], 2.20, 1.95, False, [6, 6, 6], [8, 8, 8], None),
                prototype_record("inn_zb", "test", "In", "N", 2, 9.410, [(0, 0, 0)], [(0.25, 0.25, 0.25)], [(0.27, 0.27, 0.23)], 2.15, 1.55, True, [6, 6, 6], [8, 8, 8], None),
                prototype_record("incl_rs", "test", "In", "Cl", 2, 12.200, [(0, 0, 0)], [(0.50, 0.50, 0.50)], [(0.52, 0.52, 0.48)], 2.60, 2.35, False, [6, 6, 6], [8, 8, 8], None),
            ],
            "candidates": opium_cands("in", (0.94, 1.00, 1.08, 1.14, 1.18, 1.24), ("opt", "tm", "kerker"), 85),
        },
        {
            "block_id": "beryllium-atompaw-Be",
            "title": "Alkaline-earth chalcogenides and oxide (Be 2e, AtomPAW PAW)",
            "application": "Cross-formulation PAW comparison for UV dielectrics and chalcogenides",
            "element": "Be",
            "valence_electrons": 2,
            "engine": "atompaw",
            "family": "paw",
            "profile": "atompaw",
            "period": 2,
            "base_ecut": 85,
            "fine_ecut": 105,
            "convergence_k_mesh": [8, 8, 8],
            "training_core_hours": 0.19,
            "timeout_seconds": 360,
            "tolerances": {"relative_energy_meV_atom": 5.0, "force_max_Ry_bohr": 0.0020},
            "partners": {"O": "O_tight", "S": "S_pd", "Se": "Se_pd"},
            "prototypes": [
                prototype_record("beo_zb_paw", "train", "Be", "O", 2, 7.180, [(0, 0, 0)], [(0.25, 0.25, 0.25)], [(0.27, 0.27, 0.23)], 1.40, 1.40, False, [8, 8, 8], [10, 10, 10], None),
                prototype_record("bes_zb_paw", "test", "Be", "S", 2, 9.190, [(0, 0, 0)], [(0.25, 0.25, 0.25)], [(0.27, 0.27, 0.23)], 1.65, 1.95, False, [8, 8, 8], [10, 10, 10], None),
                prototype_record("bese_zb_paw", "test", "Be", "Se", 2, 9.750, [(0, 0, 0)], [(0.25, 0.25, 0.25)], [(0.27, 0.27, 0.23)], 1.70, 2.15, False, [8, 8, 8], [10, 10, 10], None),
            ],
            "candidates": be_paw_cands,
        },
    ]


def canonical_json(data: object) -> str:
    return json.dumps(data, indent=2, sort_keys=True, allow_nan=False) + "\n"


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with Path(path).open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def render_qe_template(proto: dict, target_element: str, kind: str, k_mesh_override: list[int] | None = None) -> str:
    """Render a pf_design.py-compatible QE template for eq, c94, or dp geometry."""
    s1, s2 = proto["species"]
    nat = len(proto["p1"]) + len(proto["p2_eq"])
    alat = proto["a_bohr"] * (0.94 ** (1.0 / 3.0)) if kind == "c94" else proto["a_bohr"]
    p2 = proto["p2_dp"] if kind == "dp" else proto["p2_eq"]
    tprnfor = ".true." if kind in ("eq", "dp") else ".false."
    occ = "occupations='smearing', smearing='mv', degauss=0.005" if proto["smearing"] else "occupations='fixed'"
    sp1 = "{{UPF}}" if s1 == target_element else f"{s1}.fixed.UPF"
    sp2 = "{{UPF}}" if s2 == target_element else f"{s2}.fixed.UPF"
    pos_lines = [f" {s1} {q[0]:.6f} {q[1]:.6f} {q[2]:.6f}" for q in proto["p1"]]
    pos_lines.extend(f" {s2} {q[0]:.6f} {q[1]:.6f} {q[2]:.6f}" for q in p2)
    k_str = "{{K_MESH}}" if k_mesh_override is None else " ".join(map(str, k_mesh_override))
    return (
        "&CONTROL\n"
        f" calculation='scf', pseudo_dir='{{{{PSEUDO_DIR}}}}', outdir='{{{{OUTDIR}}}}', prefix='{{{{PREFIX}}}}', tprnfor={tprnfor}\n"
        "/\n"
        "&SYSTEM\n"
        f" ibrav={proto['ibrav']}, celldm(1)={alat:.8f}, nat={nat}, ntyp=2, ecutwfc={{{{ECUTWFC}}}}, ecutrho={{{{ECUTRHO}}}}, {occ}\n"
        "/\n"
        "&ELECTRONS\n"
        " conv_thr=1d-10\n"
        "/\n"
        "ATOMIC_SPECIES\n"
        f" {s1} {ATOMIC_MASSES[s1]:.5f} {sp1}\n"
        f" {s2} {ATOMIC_MASSES[s2]:.5f} {sp2}\n"
        "ATOMIC_POSITIONS crystal\n"
        + "\n".join(pos_lines)
        + "\n"
        "K_POINTS automatic\n"
        f" {k_str} 0 0 0\n"
    )
