"""Prepare a benchmark from pinned ACWF all-electron unary equations of state."""
import hashlib
import json
import math
import os
from pathlib import Path
from tempfile import NamedTemporaryFile
from urllib.error import URLError
from urllib.request import urlopen

ROOT = Path(__file__).resolve().parents[1]
FILENAME = "results-unaries-verification-PBE-v1-AE-average.json"
SHA256 = "d7844caa127eae860fe5087ead42f80d1b6b5eb952a686ff4b912ddaed7db48b"
URL = ("https://raw.githubusercontent.com/aiidateam/acwf-verification-scripts/"
       "83837daf4532b3bfdc03bceaa28a649d698f62d2/acwf_paper_plots/code-data/" + FILENAME)
DOI = "10.24435/materialscloud:gv-91"
RY_EV = 13.605693122994
BOHR_ANG = 0.529177210903
CUBIC = {
    "diamond": ("Diamond", 2, 4, ((0, 0, 0), (.25, .25, .25))),
    "fcc": ("FCC", 2, 4, ((0, 0, 0),)),
    "bcc": ("BCC", 3, 2, ((0, 0, 0),)),
    "sc": ("SC", 1, 1, ((0, 0, 0),)),
}
VALENCE = {"B": 3, "C": 4, "N": 5, "O": 6, "F": 7, "Al": 3, "Si": 4,
           "P": 5, "S": 6, "Cl": 7, "Ge": 4, "As": 5, "Se": 6, "Br": 7}
SEMICORE_RECOMMENDED_VALENCE = {
    "Sc": 11, "Ti": 12, "V": 13, "Cr": 14, "Mn": 15, "Fe": 16, "Co": 17, "Ni": 18,
    "Cu": 11, "Zn": 12, "Ga": 13, "Y": 11, "Zr": 12, "Nb": 13, "Mo": 14,
    "Ag": 11, "In": 13, "Sn": 14,
}


_NOBLE_CORES = {"[He]": 2, "[Ne]": 10, "[Ar]": 18, "[Kr]": 36, "[Xe]": 54, "[Rn]": 86}
_CORE_LABELS = {
    0: "all-electron",
    2: "He core",
    10: "Ne core",
    18: "Ar core",
    28: "[Ar] 3d10 core",
    36: "Kr core",
    46: "[Kr] 4d10 core",
    54: "Xe core",
    68: "[Xe] 4f14 core",
    78: "[Xe] 4f14 5d10 core",
    86: "Rn core",
}
_AUFBAU_SUBSHELLS = (
    ("1s", 2), ("2s", 2), ("2p", 6), ("3s", 2), ("3p", 6), ("4s", 2), ("3d", 10),
    ("4p", 6), ("5s", 2), ("4d", 10), ("5p", 6), ("6s", 2), ("4f", 14), ("5d", 10),
    ("6p", 6), ("7s", 2), ("5f", 14), ("6d", 10), ("7p", 6),
)
_L_ORDER = {"s": 0, "p": 1, "d": 2, "f": 3}


def _element_table_row(element):
    el = element.capitalize()
    for line in (ROOT / "data/elements/table.tsv").read_text(encoding="utf-8").splitlines():
        if not line or line.startswith("#"):
            continue
        row = line.split("\t")
        if len(row) >= 9 and row[1] == el:
            return int(row[0]), row[1], row[8].strip()
    return None


def _expand_config(z_num, config_str):
    import re
    tokens = config_str.split()
    occ = {}
    core_e = 0
    for tok in tokens:
        if tok in _NOBLE_CORES:
            rem = _NOBLE_CORES[tok]
            for name, cap in _AUFBAU_SUBSHELLS:
                if rem <= 0:
                    break
                take = min(cap, rem)
                occ[name] = take
                rem -= take
            core_e = _NOBLE_CORES[tok]
        elif m := re.fullmatch(r"([1-7][spdf])(\d+)", tok):
            occ[m.group(1)] = int(m.group(2))
    ordered = sorted(occ.items(), key=lambda kv: (int(kv[0][0]), _L_ORDER[kv[0][1]]))
    total = sum(v for _, v in ordered)
    if total != z_num:
        return [], core_e
    return ordered, core_e


def _partition_entry(z_num, ordered, zval, role_note, recommended=False):
    core_e = z_num - zval
    rem = core_e
    val_shells = []
    for name, count in ordered:
        if rem >= count:
            rem -= count
        elif rem > 0:
            val_shells.append(f"{name}{count - rem}")
            rem = 0
        else:
            val_shells.append(f"{name}{count}")
    core_lbl = _CORE_LABELS.get(core_e, f"{core_e}-electron core")
    shells = " ".join(val_shells) if val_shells else f"{zval} valence e-"
    return {
        "valence": zval,
        "core_electrons": core_e,
        "core_label": core_lbl,
        "shells": shells,
        "recommended": recommended,
        "note": role_note,
        "label": f"{shells} ({core_lbl}, {core_e} core e-, {role_note})",
    }


def valence_options(element):
    """Return physically grounded core/valence partitions derived from data/elements/table.tsv."""
    row = _element_table_row(element)
    if row is None:
        return []
    z_num, el, cfg = row
    ordered, noble_core_e = _expand_config(z_num, cfg)
    if not ordered:
        return []
    outer_zval = z_num - noble_core_e
    semi_zval = SEMICORE_RECOMMENDED_VALENCE.get(el)
    def_zval = VALENCE.get(el)

    seen = set()
    options = []
    if semi_zval is not None and 0 < semi_zval <= z_num:
        note = "recommended semicore for AE/Elk" if semi_zval != outer_zval else "recommended for AE/Elk"
        options.append(_partition_entry(z_num, ordered, semi_zval, note, recommended=True))
        seen.add(semi_zval)
    if def_zval is not None and def_zval not in seen and 0 < def_zval <= z_num:
        is_rec = not options
        note = "catalog default" + (", recommended" if is_rec else "")
        options.append(_partition_entry(z_num, ordered, def_zval, note, recommended=is_rec))
        seen.add(def_zval)
    if outer_zval not in seen and 0 < outer_zval <= z_num:
        is_rec = not options
        note = "outer valence" if is_rec else "shallow valence (omits semicore)"
        options.append(_partition_entry(z_num, ordered, outer_zval, note, recommended=is_rec))
        seen.add(outer_zval)
    return options


def format_valence_guidance(element, prefix="select the intended core/valence partition"):
    """Format an actionable CLI error message listing physically valid --valence options."""
    el = element.capitalize()
    row = _element_table_row(el)
    opts = valence_options(el)
    if not opts or row is None:
        return f"{prefix} for {el}; pass --valence N"
    z_num = row[0]
    lines = [f"{prefix} for {el}; pass --valence N.", f"Valid options for {el} (Z={z_num}):"]
    for opt in opts:
        lines.append(f"  --valence {opt['valence']:<3d} {opt['label']}")
    return "\n".join(lines)


def valence_advisory(element, valence):
    """Warn explicitly when shallow non-semicore valence is paired against AE references."""
    el = element.capitalize()
    rec = SEMICORE_RECOMMENDED_VALENCE.get(el)
    if rec and valence is not None and valence < rec:
        return (f"{el} selected Z_val={valence:g} omits shallow semicore shells; "
                f"recommended semicore valence vs all-electron references is {rec}")
    return None


def fetch_reference(cache=None):
    path = Path(cache) if cache else (Path(os.environ.get("XDG_CACHE_HOME") or Path.home() / ".cache")
                                     / "pseudoforge" / "reference" / FILENAME)
    try:
        raw = path.read_bytes()
    except FileNotFoundError:
        try:
            with urlopen(URL, timeout=30) as response:
                raw = response.read(1_000_000)
        except URLError as error:
            raise ValueError(f"could not download the pinned ACWF reference: {error}") from error
        if hashlib.sha256(raw).hexdigest() != SHA256:
            raise ValueError("downloaded ACWF reference does not match the pinned SHA-256")
        path.parent.mkdir(parents=True, exist_ok=True)
        with NamedTemporaryFile(dir=path.parent, delete=False) as file:
            temporary = Path(file.name)
            try:
                file.write(raw)
                file.close()
                temporary.replace(path)
            finally:
                temporary.unlink(missing_ok=True)
    if hashlib.sha256(raw).hexdigest() != SHA256:
        raise ValueError(f"cached ACWF reference checksum differs: {path}")
    return json.loads(raw)


def qe_template(element, mass, phase, volume, *, relativity="scalar"):
    _, bravais, multiplicity, positions = phase
    a = (multiplicity * volume) ** (1 / 3) / BOHR_ANG
    rows = "\n".join(f"{element} " + " ".join(map(str, row)) for row in positions)
    spinors = "\n noncolin=.true., lspinorb=.true.," if relativity == "full" else ""
    return f"""&CONTROL
 calculation='scf', prefix='{{{{PREFIX}}}}', outdir='{{{{OUTDIR}}}}',
 pseudo_dir='{{{{PSEUDO_DIR}}}}', disk_io='none'
/
&SYSTEM
 ibrav={bravais}, celldm(1)={a:.12f}, nat={len(positions)}, ntyp=1,
 ecutwfc={{{{ECUTWFC}}}}, ecutrho={{{{ECUTRHO}}}},{spinors}
 occupations='smearing', smearing='fd', degauss=0.0045
/
&ELECTRONS
 conv_thr=1.d-10, mixing_beta=0.3
/
ATOMIC_SPECIES
 {element} {mass} {{{{UPF}}}}
ATOMIC_POSITIONS alat
{rows}
K_POINTS automatic
 {{{{K_MESH}}}} 0 0 0
"""


def prepare(directory, element, phases, valence, *, wave, rho, cache=None, base_mesh=6, fine_mesh=8):
    if base_mesh < 1 or fine_mesh <= base_mesh:
        raise ValueError("reference k meshes require 1 <= base < fine")
    masses = {row[1]: row[7] for line in (ROOT / "data/elements/table.tsv").read_text().splitlines()
              if line and not line.startswith("#") for row in [line.split("\t")]}
    element = element.capitalize()
    if element not in masses:
        raise ValueError(f"unknown element: {element}")
    if valence is None:
        valence = VALENCE.get(element)
    if valence is None:
        raise ValueError(format_valence_guidance(element, "select the intended core/valence partition"))
    if len(set(phases)) != 3 or any(phase not in CUBIC for phase in phases):
        raise ValueError("choose three different phases from diamond,fcc,bcc,sc")
    ref = fetch_reference(cache)
    cases = []
    for split, phase in zip(("train", "test", "audit"), phases):
        structure = CUBIC[phase]
        key = f"{element}-X/{structure[0]}"
        fit = ref["BM_fit_data"].get(key)
        if not fit or ref["num_atoms_in_sim_cell"].get(key) != len(structure[3]):
            raise ValueError(f"ACWF has no compatible {key} reference in this data release")
        v0, bulk, pressure = (fit[name] for name in ("min_volume", "bulk_modulus_ev_ang3", "bulk_deriv"))
        if not all(math.isfinite(n) for n in (v0, bulk, pressure)) or min(v0, bulk) <= 0:
            raise ValueError(f"invalid equation-of-state fit for {key}")
        for label, factor, anchor in (("eq", 1.0, "c94"), ("c94", 0.94, "eq")):
            name = f"{phase}-{label}"
            (directory / f"{name}.in").write_text(qe_template(element, masses[element], structure, v0 * factor))
            eta = factor ** (-2 / 3)
            strain = eta - 1
            energy = 9 * v0 * bulk / 16 * (pressure * strain**3 + (6 - 4 * eta) * strain**2)
            cases.append({"id": name, "input": f"{name}.in", "split": split, "group": phase,
                          "relative_to": f"{phase}-{anchor}",
                          "tolerances": {"relative_energy_Ry_atom": 0.005 / RY_EV},
                          "reference": {"energy_Ry": energy / RY_EV, "kind": "all-electron", "xc": "pbe",
                                        "relativity": "scalar", "source": f"ACWF {DOI} {key} SHA-256 {SHA256}"}})
    high_wave, high_rho = wave * 1.25, rho * 1.25
    protocol = {"schema_version": 1, "element": element, "valence_electrons": valence,
                "xc": "pbe", "relativity": "scalar", "selection": "accuracy", "repeats": 1,
                "reference_description": "ACWF PBE-v1 unary Birch–Murnaghan compression energies",
                "benchmarks": cases,
                "convergence": {"base_k_mesh": [base_mesh] * 3, "tolerance_fraction": 0.2,
                                "levels": [{"ecutwfc": high_wave, "ecutrho": high_rho, "k_mesh": [base_mesh] * 3},
                                           {"ecutwfc": high_wave, "ecutrho": high_rho, "k_mesh": [fine_mesh] * 3}]}}
    path = directory / "protocol.json"
    path.write_text(json.dumps(protocol, indent=2) + "\n")
    return path
