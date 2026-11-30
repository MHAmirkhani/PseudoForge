"""Compare deformation-energy convergence with identical QE calculations."""
import math
import re
import time
from pathlib import Path

from pf_joint_search import NUMBER, numeric


WAVES = (30, 50, 75)
DRIFT_LIMIT_RY = .001
CUTOFF_ERROR_LIMIT_RY = .003
UPF_FAMILIES = {"NC": "nc", "US": "us", "USPP": "us", "PAW": "paw"}


def upf_identity(path, target, family):
    content = Path(path).read_text(errors="replace")
    header = re.search(r"<PP_HEADER\b([^>]*)(?:>(.*?)</PP_HEADER>|/>)", content, re.S)
    if not header:
        raise ValueError("missing UPF pseudopotential header")
    attributes, legacy = header[1], header[2] or ""
    field = lambda key: re.search(r"\b" + key + r"\s*=\s*['\"]([^'\"]+)['\"]", attributes)
    charge = field("z_valence") or re.search(r"(?im)^\s*(" + NUMBER + r")\s+Z valence", legacy)
    pseudo = field("pseudo_type") or re.search(r"(?im)^\s*(NC|USPP|US|PAW)\s+.*pseudopotential", legacy)
    symbol = field("element") or re.search(r"(?im)^\s*([A-Z][a-z]?)\s+Element\b", legacy)
    if not charge or not pseudo or not symbol:
        raise ValueError("UPF header has no verifiable element, valence or formulation")
    if symbol[1].strip().capitalize() != target["element"] or UPF_FAMILIES.get(pseudo[1].strip().upper()) != family:
        raise ValueError("UPF output does not match the requested element or formulation")
    spin = field("has_so")
    full = spin[1].strip().lower() in ("t", "true", ".true.") if spin else "<PP_ADDINFO>" in content
    if full != (target["relativity"] == "full"):
        raise ValueError("UPF spin-orbit support does not match the requested relativity")
    valence = numeric(charge[1])
    if not math.isfinite(valence) or valence <= 0:
        raise ValueError("UPF has an invalid valence count")
    return valence


def qe_input(element, mass, lattice, bravais, wave, family, full, prefix):
    relativity = "noncolin=.true., lspinorb=.true.," if full else ""
    return f"""&CONTROL
 calculation='scf', prefix='{prefix}', pseudo_dir='./', outdir='./scratch', disk_io='none'
/
&SYSTEM
 ibrav={bravais}, celldm(1)={lattice:.9f}, nat=1, ntyp=1, ecutwfc={wave},
 ecutrho={wave * (4 if family == 'nc' else 8)}, occupations='smearing', smearing='fd', degauss=0.015,
 {relativity}
/
&ELECTRONS
 conv_thr=1.d-9, electron_maxstep=100, mixing_beta=.3
/
ATOMIC_SPECIES
 {element} {mass} candidate.UPF
ATOMIC_POSITIONS crystal
 {element} 0 0 0
K_POINTS automatic
 1 1 1 0 0 0
"""


def measure(design, pw, target, family, potential, project, env, deadline, check_stop, *, audit=False):
    valence = upf_identity(potential, target, family)
    if "valence_electrons" in target and not math.isclose(target["valence_electrons"], valence, abs_tol=1e-6):
        raise ValueError("UPF does not match the requested valence count")
    _, _, _, _, _, _, _, mass, _, radius = next(
        line.split("\t") for line in (design.ROOT / "data/elements/table.tsv").read_text().splitlines()
        if line.split("\t")[1] == target["element"])
    radius = numeric(radius) if radius != "-" else 1.4
    lattice = radius * 2.8284271247 * 1.8897259886 * 1.22
    bravais, base, compression = (3, .90, .96) if audit else (2, 1.0, .94)
    folder = project / ("cutoff-audit" if audit else "cutoff-train")
    folder.mkdir()
    (folder / "candidate.UPF").symlink_to(potential)
    started = time.monotonic()
    differences = []
    for wave in WAVES:
        energies = []
        for i, factor in enumerate((base, base * compression ** (1 / 3))):
            prefix = f"pf_{wave}_{i}"
            input_file = folder / (prefix + ".in")
            input_file.write_text(qe_input(target["element"], mass, lattice * factor, bravais, wave, family,
                                          target["relativity"] == "full", prefix))
            log = input_file.with_suffix(".out")
            design.execute([pw, "-in", input_file.name], folder, log, env, 180,
                           deadline=deadline, check_stop=check_stop)
            energies.append(design.parse_qe(log.read_text(), 1)["energy_Ry"])
        differences.append(energies[1] - energies[0])
    cost_seconds = round(max(0.0, time.monotonic() - started), 4)
    error = abs(differences[0] - differences[2])
    drift = abs(differences[1] - differences[2])
    return {"scope": "cutoff convergence of a deformation energy", "structure": "bcc" if audit else "fcc",
            "valence_electrons": valence, "wave_cutoffs_Ry": list(WAVES),
            "deformation_energies_Ry_atom": differences, "error_Ry_atom": error, "drift_Ry_atom": drift,
            "cost_seconds": cost_seconds,
            "resolved": drift <= DRIFT_LIMIT_RY, "passes": drift <= DRIFT_LIMIT_RY and error <= CUTOFF_ERROR_LIMIT_RY}
