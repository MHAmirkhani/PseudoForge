"""Build reusable all-electron unary compression benchmarks with Elk."""

import fcntl
import hashlib
import json
import math
import os
from pathlib import Path
import re
import shutil
from tempfile import TemporaryDirectory
import time

from pf_auto_reference import BOHR_ANG, CUBIC, ROOT, RY_EV, fetch_reference, qe_template


XC = {"pbe": 20, "pbesol": 22, "pz": 2}
LATTICES = {
    1: ((1, 0, 0), (0, 1, 0), (0, 0, 1)),
    2: ((0, .5, .5), (.5, 0, .5), (.5, .5, 0)),
    3: ((-.5, .5, .5), (.5, -.5, .5), (.5, .5, -.5)),
}
SMEARING_RY = .0045
ERROR_LIMIT = .005 / RY_EV
DRIFT_LIMIT = ERROR_LIMIT * .2
NUMBER = r"[-+]?(?:\d+(?:\.\d*)?|\.\d+)(?:[EeDd][-+]?\d+)?"


def executable(explicit=None):
    name = explicit or os.getenv("ELK_BIN")
    choices = ((name,) if name else (
        Path.home() / ".pseudoforge/bin/elk-lapw",
        Path.home() / ".pseudoforge/bin/elk",
        "elk",
        "elk-lapw",
        Path.home() / ".cache/pseudoforge/elk-test/root/usr/bin/elk-lapw",
        Path.home() / ".cache/pseudoforge/elk-test/root/usr/bin/elk",
    ))
    for candidate in choices:
        c_str = str(candidate)
        p = Path(c_str).expanduser()
        if p.is_file() and os.access(p, os.X_OK):
            return p.resolve(strict=True)
        found = shutil.which(os.path.expanduser(c_str))
        if found:
            return Path(found).resolve(strict=True)
    raise ValueError(f"Elk executable not found: {name or 'set ELK_BIN or install elk-lapw'}")


def species_file(binary, element, explicit=None):
    configured = explicit or os.getenv("ELK_SPECIES_DIR")
    prefix = binary.parent.parent
    candidates = ((Path(configured).expanduser(),) if configured else
                  (binary.parent / "species", prefix / "species", prefix / "share/elk-lapw/species",
                   prefix / "share/elk/species",
                   Path.home() / ".cache/pseudoforge/elk-test/root/usr/share/elk-lapw/species",
                   Path("/usr/share/elk-lapw/species")))
    for directory in candidates:
        path = directory / f"{element}.in"
        if path.is_file():
            return path.resolve(strict=True)
    raise ValueError(f"Elk species data for {element} not found; set ELK_SPECIES_DIR")


def geometry(args, target):
    if target["xc"] not in XC or target["relativity"] not in ("scalar", "full"):
        raise ValueError("the Elk unary preset supports PBE, PBEsol and PZ with scalar or full relativity")
    element = target["element"]
    row = next((line.split("\t") for line in (ROOT / "data/elements/table.tsv").read_text().splitlines()
                if line and not line.startswith("#") and line.split("\t")[1] == element), None)
    if row is None:
        raise ValueError(f"unknown element: {element}")
    names = [name.strip().lower() for name in (args.phases or "diamond,fcc,bcc").split(",")]
    if len(names) != 3 or len(set(names)) != 3 or any(name not in CUBIC for name in names):
        raise ValueError("choose three distinct phases from diamond,fcc,bcc,sc")
    if args.elk_volume:
        supplied = {}
        for item in args.elk_volume:
            name, sep, value = item.partition("=")
            if not sep or name not in names or name in supplied:
                raise ValueError("--elk-volume needs one distinct PHASE=A3 for each chosen phase")
            volume = float(value)
            if not math.isfinite(volume) or volume <= 0:
                raise ValueError(f"{name}: Elk reference cell volume must be positive and finite")
            supplied[name] = volume
        if supplied.keys() != set(names):
            raise ValueError("--elk-volume needs one distinct PHASE=A3 for each chosen phase")
        return row[7], {name: supplied[name] for name in names}
    catalog = fetch_reference(args.reference_cache)
    phases = {}
    for name in names:
        label, _, _, positions = CUBIC[name]
        key = f"{element}-X/{label}"
        fit = catalog["BM_fit_data"].get(key)
        if not fit or catalog["num_atoms_in_sim_cell"].get(key) != len(positions):
            raise ValueError(f"no geometry seed for {key}; supply a material protocol")
        volume = fit["min_volume"]
        if not math.isfinite(volume) or volume <= 0:
            raise ValueError(f"invalid geometry seed for {key}")
        phases[name] = volume
    return row[7], phases


def elk_input(element, xc, rel, phase, volume, mesh, basis):
    if xc == "pz" and rel == "full":
        raise ValueError(
            "Elk spin-orbit coupling requires a spin-polarised XC functional; "
            "pz (xctype=2) is spin-unpolarised in Elk (use pbe or pbesol for full relativity, or scalar relativity for pz)"
        )
    _, bravais, multiplicity, positions = CUBIC[phase]
    vectors = "\n".join(" ".join(map(str, vector)) for vector in LATTICES[bravais])
    # CUBIC's only non-origin position is the diamond displacement: its
    # all-equal components are the same in these fcc primitive coordinates.
    atoms = "\n".join(" ".join(map(str, position)) + " 0 0 0" for position in positions)
    scale = (multiplicity * volume)**(1 / 3) / BOHR_ANG
    spin = ".true." if rel == "full" else ".false."
    return f"""highq
 .true.

tasks
0

xctype
{XC[xc]}

spinorb
{spin}

stype
3

swidth
{SMEARING_RY / 2}

avec
{vectors}

scale
{scale:.12f}

sppath
'./'

atoms
1
'{element}.in'
{len(positions)}
{atoms}

ngridk
{mesh} {mesh} {mesh}

vkloff
0 0 0

rgkmax
{basis}

gmaxvr
17

lradstp
1

epsengy
1.e-7

epspot
1.e-6

maxscl
200
"""


def energy(path):
    log = (path / "INFO.OUT").read_text(errors="replace")
    if "Convergence targets achieved" not in log:
        raise ValueError(f"Elk did not converge; see {path / 'elk.log'}")
    values = re.findall(r"^\s*total energy\s*:\s*(" + NUMBER + r")\s*$", log, re.M | re.I)
    total = 2 * float(values[-1].lower().replace("d", "e")) if values else math.nan
    if not math.isfinite(total):
        raise ValueError(f"Elk did not report a finite total energy; see {path / 'INFO.OUT'}")
    return total


def point(design, cache, source, binary, species, species_hash, provenance, check_stop, deadline, *, omp_threads=1):
    # Hash the actual calculation independently of output flavor, QE settings,
    # valence partition and split membership.
    identity = hashlib.sha256((json.dumps(provenance, sort_keys=True) + "\n" + source).encode()).hexdigest()
    entry = cache / identity
    names = ("elk.in", species.name, "INFO.OUT", "elk.log")
    with (cache / (identity + ".lock")).open("a") as lock:
        while True:
            check_stop()
            if time.monotonic() >= deadline:
                raise ValueError("Elk reference wall budget exhausted")
            try:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except BlockingIOError:
                time.sleep(.2)
        if entry.is_dir():
            expected = json.loads((entry / "hashes.json").read_text())
            actual = {name: design.digest(entry / name) for name in names}
            if expected != actual:
                raise ValueError(f"cached Elk evidence checksum mismatch: {entry}")
            return energy(entry), entry, True
        with TemporaryDirectory(prefix="elk-scf-", dir=cache) as temporary:
            work = Path(temporary)
            (work / "elk.in").write_text(source)
            shutil.copyfile(species, work / species.name)
            if design.digest(work / species.name) != species_hash:
                raise ValueError("Elk species data changed since reference planning")
            env = dict(os.environ, OMP_NUM_THREADS=str(max(1, int(omp_threads))),
                       OPENBLAS_NUM_THREADS="1", MKL_NUM_THREADS="1")
            env.setdefault("OMPI_MCA_btl", "^uct")
            lib_dir = binary.parent.parent / "lib" / "x86_64-linux-gnu"
            if lib_dir.is_dir():
                cur = env.get("LD_LIBRARY_PATH", "")
                if str(lib_dir) not in cur.split(":"):
                    env["LD_LIBRARY_PATH"] = f"{lib_dir}:{cur}" if cur else str(lib_dir)
            try:
                design.execute([str(binary)], work, work / "elk.log", env, 900,
                               deadline=deadline, check_stop=check_stop)
                total = energy(work)
            except (ValueError, OSError) as exc:
                msg = str(exc).replace(
                    "training wall budget exhausted",
                    "Elk reference wall budget (--reference-hours) exhausted",
                )
                failed = cache / ("failed-" + work.name)
                failed.mkdir()
                for name in names:
                    if (work / name).is_file():
                        shutil.copyfile(work / name, failed / name)
                raise ValueError(f"Elk reference calculation failed: {msg}; evidence: {failed}") from exc
            with TemporaryDirectory(prefix="elk-publish-", dir=cache) as staging:
                staging = Path(staging)
                for name in names:
                    shutil.copyfile(work / name, staging / name)
                design.write_json(staging / "hashes.json", {name: design.digest(staging / name) for name in names})
                design.sync_evidence(list(staging.iterdir()), staging)
                staging.rename(entry)
                design.sync_directory(cache)
        return total, entry, False


def prepare(design, args, target, directory, *, wave, rho, valence, check_stop):
    mass, phases = geometry(args, target)
    binary = executable(args.elk_bin)
    element, xc, rel = (target[name] for name in ("element", "xc", "relativity"))
    species = species_file(binary, element, args.elk_species_dir)
    species_hash = design.digest(species)
    cores = design.resolve_design_cores(args) if hasattr(design, "resolve_design_cores") else 1
    omp_threads = design.resolve_omp_threads(cores) if hasattr(design, "resolve_omp_threads") else cores
    metadata = {"provider": "elk", "binary": str(binary), "binary_sha256": design.digest(binary),
                "species": str(species), "species_sha256": species_hash,
                "omp_threads": omp_threads,
                "geometry": ("user-supplied cell volumes and 94% volume" if args.elk_volume
                             else "ACWF unary equilibrium cell volumes and 94% volume"),
                "reference_observable": "electronic free energy difference in Ry per atom",
                "volumes_A3_cell": phases, "max_reference_drift_meV_atom": DRIFT_LIMIT * RY_EV * 1000}
    qe_base, qe_fine = args.reference_k_mesh or 10, args.reference_fine_k_mesh or 14
    if qe_fine <= qe_base:
        raise ValueError("Elk's QE comparison k meshes must satisfy 1 <= base < fine")
    metadata["qe_meshes"] = [qe_base, qe_fine]
    coarse, fine = args.elk_k_mesh, args.elk_fine_k_mesh
    max_mesh = args.elk_max_k_mesh or max(20, fine)
    max_rgk = 11.0
    metadata["elk_mesh_policy"] = {"base": coarse, "fine": fine, "max": max_mesh}
    metadata["elk_rgkmax_policy"] = {"base": 7.5, "fine": 9.0, "max": max_rgk}
    if args.plan:
        return None, metadata
    budget = design.finite(args.reference_hours, "Elk reference wall budget", positive=True)
    deadline = time.monotonic() + budget * 3600
    cache = args.elk_cache or (Path(os.getenv("XDG_CACHE_HOME") or Path.home() / ".cache")
                              / "pseudoforge/reference/elk-v1")
    cache = cache.expanduser().resolve()
    cache.mkdir(parents=True, exist_ok=True)
    provenance = {name: metadata[name] for name in ("binary_sha256", "species_sha256")}
    cases = []
    records = {}
    raw = directory / "elk"
    raw.mkdir()
    for (phase, volume), split in zip(phases.items(), ("train", "test", "audit")):
        nat = len(CUBIC[phase][3])
        observed = {}
        base_mesh, fine_mesh = coarse, fine
        base_rgk, fine_rgk = 7.5, 9.0
        while True:
            levels = ((base_mesh, base_rgk), (base_mesh, fine_rgk), (fine_mesh, fine_rgk))
            for mesh, basis in levels:
                if (mesh, basis) in observed:
                    continue
                values = {}
                for label, factor in (("eq", 1.), ("c94", .94)):
                    source = elk_input(element, xc, rel, phase, factor * volume, mesh, basis)
                    total, entry, reused = point(design, cache, source, binary, species, species_hash,
                                                 provenance, check_stop, deadline, omp_threads=omp_threads)
                    shutil.copytree(entry, raw / phase / f"k{mesh}-rgk{basis:g}-{label}")
                    values[label] = total
                    tag = f" (OMP={omp_threads})" if (omp_threads > 1 and not reused) else ""
                    print(f"Elk reference {phase}/{label} {mesh}³ rgkmax={basis:g}{tag} "
                          f"{'cached' if reused else 'calculated'}", flush=True)
                observed[mesh, basis] = (values["c94"] - values["eq"]) / nat
            accepted = [observed[level] for level in levels]
            drift = max(accepted) - min(accepted)
            if drift <= DRIFT_LIMIT:
                break
            rgk_drift = abs(observed[(base_mesh, fine_rgk)] - observed[(base_mesh, base_rgk)])
            k_drift = abs(observed[(fine_mesh, fine_rgk)] - observed[(base_mesh, fine_rgk)])
            if rgk_drift > k_drift and fine_rgk < max_rgk:
                print(
                    f"Elk is refining {phase} basis (rgkmax {base_rgk:g}->{fine_rgk:g}->{min(max_rgk, fine_rgk + 1.0):g}): "
                    f"{rgk_drift * RY_EV * 1000:.3f} meV/atom basis drift vs "
                    f"{k_drift * RY_EV * 1000:.3f} meV/atom k-mesh drift",
                    flush=True,
                )
                base_rgk, fine_rgk = fine_rgk, min(max_rgk, fine_rgk + 1.0)
            elif fine_mesh < max_mesh:
                print(
                    f"Elk is refining {phase} k-mesh ({base_mesh}³->{fine_mesh}³->{min(max_mesh, fine_mesh + fine - coarse)}³): "
                    f"{k_drift * RY_EV * 1000:.3f} meV/atom k-mesh drift vs "
                    f"{rgk_drift * RY_EV * 1000:.3f} meV/atom basis drift",
                    flush=True,
                )
                base_mesh, fine_mesh = fine_mesh, min(max_mesh, fine_mesh + fine - coarse)
            else:
                raise ValueError(
                    f"Elk {phase} deformation energy drift {drift * RY_EV * 1000:.3f} meV/atom exceeds "
                    f"{DRIFT_LIMIT * RY_EV * 1000:.3f} meV/atom at {max_mesh}³ / rgkmax={max_rgk:g} "
                    f"(basis drift {rgk_drift * RY_EV * 1000:.3f} meV/atom, "
                    f"k-mesh drift {k_drift * RY_EV * 1000:.3f} meV/atom); "
                    "try a higher limit or use a calibrated protocol"
                )
        records[phase] = {
            "points": [{"mesh": k, "rgkmax": basis, "value_Ry_atom": value, "accepted": (k, basis) in levels}
                       for (k, basis), value in observed.items()],
            "max_drift_Ry_atom": drift,
        }
        for label, factor, anchor, delta in (("eq", 1., "c94", 0.), ("c94", .94, "eq", accepted[-1] * nat)):
            name = f"{phase}-{label}"
            template = qe_template(element, mass, CUBIC[phase], volume * factor, relativity=rel)
            (directory / f"{name}.in").write_text(template)
            cases.append({"id": name, "input": f"{name}.in", "split": split, "group": phase,
                          "relative_to": f"{phase}-{anchor}",
                          "tolerances": {"relative_energy_Ry_atom": ERROR_LIMIT},
                          "reference": {"energy_Ry": delta, "kind": "all-electron", "xc": xc, "relativity": rel,
                                        "source": f"Elk SHA-256 {metadata['binary_sha256']}, {phase}, FD smearing "
                                                  f"{SMEARING_RY} Ry; see elk/metadata.json"}})
    metadata["results"] = records
    metadata["used_wall_seconds"] = budget * 3600 - (deadline - time.monotonic())
    design.write_json(raw / "metadata.json", metadata)
    default_timeout = 1800 if rel == "full" else 600
    raw_timeout = getattr(args, "pw_timeout", None) or os.environ.get("PW_TIMEOUT")
    if raw_timeout:
        try:
            default_timeout = max(60, min(86400, int(raw_timeout)))
        except ValueError:
            pass
    protocol = {"schema_version": 1, "element": element, "valence_electrons": valence, "xc": xc, "relativity": rel,
                "selection": "accuracy", "repeats": 1, "timeout_seconds": default_timeout,
                "reference_description": "Elk unary compression free energies",
                "benchmarks": cases, "convergence": {"base_k_mesh": [qe_base] * 3, "tolerance_fraction": .2,
                "levels": [{"ecutwfc": wave * 1.25, "ecutrho": rho * 1.25, "k_mesh": [qe_base] * 3},
                           {"ecutwfc": wave * 1.25, "ecutrho": rho * 1.25, "k_mesh": [qe_fine] * 3}]}}
    path = directory / "protocol.json"
    design.write_json(path, protocol)
    from pf_reference_registry import ReferenceRegistry, record_elk_run
    record_elk_run(ReferenceRegistry(cache.parent / "registry.json"), metadata, directory)
    return path, metadata
