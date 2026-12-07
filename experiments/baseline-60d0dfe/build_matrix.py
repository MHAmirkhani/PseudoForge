#!/usr/bin/env python3
"""Build the Phase 0 machine-readable compatibility, capability, and evidence matrix."""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import platform
import re
import shutil
import subprocess

ROOT = Path(__file__).resolve().parents[2]
BASELINE = Path(__file__).resolve().parent

ELEMENTS_104_TO_118 = (
    (104, "Rf", "Rutherfordium", 7, 4, "d", "transition"),
    (105, "Db", "Dubnium", 7, 5, "d", "transition"),
    (106, "Sg", "Seaborgium", 7, 6, "d", "transition"),
    (107, "Bh", "Bohrium", 7, 7, "d", "transition"),
    (108, "Hs", "Hassium", 7, 8, "d", "transition"),
    (109, "Mt", "Meitnerium", 7, 9, "d", "transition"),
    (110, "Ds", "Darmstadtium", 7, 10, "d", "transition"),
    (111, "Rg", "Roentgenium", 7, 11, "d", "transition"),
    (112, "Cn", "Copernicium", 7, 12, "d", "transition"),
    (113, "Nh", "Nihonium", 7, 13, "p", "post-transition"),
    (114, "Fl", "Flerovium", 7, 14, "p", "post-transition"),
    (115, "Mc", "Moscovium", 7, 15, "p", "post-transition"),
    (116, "Lv", "Livermorium", 7, 16, "p", "post-transition"),
    (117, "Ts", "Tennessine", 7, 17, "p", "halogen"),
    (118, "Og", "Oganesson", 7, 18, "p", "noble"),
)

REL_MODES = ("nonrel", "scalar", "full")

# Format -> documented DFT consumers from data/formats.tsv and tools/pf_consumer.py
FORMAT_CONSUMERS = {
    "upf": ["qe"],
    "xml": ["qe"],
    "psp8": ["abinit"],
    "cpi": ["abinit"],
    "fhi": ["abinit"],
    "teter": ["abinit"],
    "gth": ["cp2k"],
    "gth-cpmd": ["cpmd"],
    "gth-abinit": ["abinit"],
    "paw-abinit": ["abinit"],
    "paw-xml": ["gpaw", "abinit"],
    "openmx": ["openmx"],
    "openmx-pao": ["openmx"],
    "recpot": ["castep"],
    "siesta": ["siesta"],
    "cpmd": ["cpmd"],
    "casino": ["casino"],
    "champ": ["champ"],
    "qso": ["qbox"],
    "ncpp": ["qe_legacy"],
    "uspp": ["uspp"],
    "van": ["upfconv"],
}

SUPPORTED_ENGINE_REL = {
    "ld1": ["nonrel", "scalar", "full"],
    "oncvpsp": ["nonrel", "scalar", "full"],
    "uspp": ["nonrel", "scalar"],
    "fhi98pp": ["nonrel", "scalar"],
    "opium": ["nonrel", "scalar", "full"],
    "gth": ["nonrel", "scalar"],
    "atompaw": ["nonrel", "scalar"],
    "ape": ["nonrel", "scalar", "full"],
    "adpack": ["full"],  # nonrel/scalar require explicit --params deck in eng_compatible
}


def cmd_out(args: list[str]) -> str:
    try:
        return subprocess.check_output(args, cwd=ROOT, text=True, stderr=subprocess.STDOUT).strip()
    except (OSError, subprocess.CalledProcessError) as exc:
        return f"error: {exc}"


def sha256_path(path: Path) -> str | None:
    if not path.is_file():
        return None
    h = hashlib.sha256()
    with path.open("rb") as fh:
        while chunk := fh.read(65536):
            h.update(chunk)
    return h.hexdigest()


def load_elements() -> list[dict]:
    elements = []
    seen_z = set()
    for line in (ROOT / "data/elements/table.tsv").read_text(encoding="utf-8").splitlines():
        if not line.strip() or line.startswith("#"):
            continue
        z_s, sym, name, period_s, group_s, block, series, mass, config, rcov = line.split("\t")
        z = int(z_s)
        seen_z.add(z)
        elements.append({
            "z": z,
            "symbol": sym,
            "name": name,
            "declared_in_table": True,
            "period": int(period_s),
            "group": int(group_s),
            "block": block,
            "series": series,
            "mass": float(mass),
            "config": config,
            "rcov_ang": None if rcov == "-" else float(rcov),
        })
    for z, sym, name, period, group, block, series in ELEMENTS_104_TO_118:
        if z not in seen_z:
            elements.append({
                "z": z,
                "symbol": sym,
                "name": name,
                "declared_in_table": False,
                "period": period,
                "group": group,
                "block": block,
                "series": series,
                "mass": None,
                "config": None,
                "rcov_ang": None,
            })
    return sorted(elements, key=lambda r: r["z"])


def load_xc_rows() -> list[dict]:
    rows = []
    for line in (ROOT / "data/xc.tsv").read_text(encoding="utf-8").splitlines():
        if not line.strip() or line.startswith("#"):
            continue
        cid, tag, qe_dft, family, label, status, proxy, note = line.split("\t")
        rows.append({
            "id": cid,
            "tag": tag,
            "qe_dft": qe_dft,
            "family": family,
            "label": label,
            "registry_status": status,
            "registry_proxy": None if proxy == "-" else proxy,
        })
    return rows


def engine_xc_support(engine: str, xc_id: str, xc_row: dict) -> str:
    """Mirror lib/engines.sh eng_compatible and lib/xc.sh xc_generator rules."""
    resolved_xc = xc_row["registry_proxy"] or xc_id if xc_row["registry_status"] == "proxy" else xc_id
    if engine == "atompaw" and xc_id == "r2scan":
        return "native"
    if engine == "atompaw":
        return "unsupported" if resolved_xc in ("pz", "lda") else ("native" if xc_row["registry_status"] == "native" else f"proxy:{resolved_xc}")
    if engine == "adpack":
        return ("native" if xc_row["registry_status"] == "native" else f"proxy:{resolved_xc}") if resolved_xc in ("pz", "pbe") else "unsupported"
    if engine == "oncvpsp":
        return "unsupported" if xc_id in ("scan", "r2scan", "tpss", "m06l", "b3lyp", "pbe0", "hse06") else (
            "native" if xc_row["registry_status"] == "native" else f"proxy:{resolved_xc}"
        )
    if engine == "gth":
        gth_allowed = {"pz", "pade", "pbe", "pbesol", "blyp", "bp", "olyp", "hcth120", "hcth407"}
        return ("native" if xc_row["registry_status"] == "native" else f"proxy:{resolved_xc}") if resolved_xc in gth_allowed else "unsupported"
    if engine == "opium":
        allowed = {"pz", "pw", "pw91", "pbe", "wc", "pbesol"}
        return ("native" if xc_row["registry_status"] == "native" else f"proxy:{resolved_xc}") if resolved_xc in allowed else "unsupported"
    if engine == "uspp":
        allowed = {"pz", "pw", "pbe", "revpbe"}
        return ("native" if xc_row["registry_status"] == "native" else f"proxy:{resolved_xc}") if resolved_xc in allowed else "unsupported"
    if engine == "fhi98pp":
        allowed = {"pz", "pbe", "pw"}
        return ("native" if xc_row["registry_status"] == "native" else f"proxy:{resolved_xc}") if resolved_xc in allowed else "unsupported"
    if engine in ("ld1", "ape"):
        return "native" if xc_row["registry_status"] == "native" else f"proxy:{resolved_xc}"
    return "unknown"


def load_profiles() -> dict:
    profiles = {}
    for prof_path in sorted((ROOT / "data/profiles").glob("*.profile")):
        pid = prof_path.stem
        info = {"id": pid}
        for line in prof_path.read_text(encoding="utf-8").splitlines():
            if not line.strip() or line.startswith("#") or "=" not in line:
                continue
            k, v = line.split("=", 1)
            info[k.strip()] = v.strip()
        profiles[pid] = info
    return profiles


def load_psl_recipes() -> dict[str, list[str]]:
    sets = {}
    psl_root = ROOT / "data/psl"
    for d in sorted(psl_root.iterdir()):
        if not d.is_dir() or d.name == "tests":
            continue
        els = sorted({f.name.split(".", 1)[0] for f in d.glob("*.tpl")})
        sets[d.name] = els
    return sets


def load_param_coverage() -> dict[str, dict]:
    pdir = ROOT / "data/params"
    sg15_els = sorted({p.name.split("_", 1)[0] for p in (pdir / "sg15/elements").rglob("*.dat")}) if (pdir / "sg15/elements").is_dir() else []
    pd_sets = {}
    if (pdir / "pseudodojo").is_dir():
        for sub in sorted((pdir / "pseudodojo").iterdir()):
            if sub.is_dir():
                pd_sets[sub.name] = sorted({el.name for el in sub.iterdir() if el.is_dir() and any(el.glob("*.in"))})
    gbrv_els = sorted({sub.name.split("-", 1)[1] for sub in (pdir / "gbrv/Work_GBRV").iterdir() if sub.is_dir() and "-" in sub.name}) if (pdir / "gbrv/Work_GBRV").is_dir() else []
    adpack_vps = sorted({f.name.split("_", 1)[0] for f in (pdir / "adpack").glob("*_VPS.inp")}) if (pdir / "adpack").is_dir() else []
    gth_gen = {}
    if (pdir / "cp2k-gth/generate").is_dir():
        for sub in sorted((pdir / "cp2k-gth/generate").iterdir()):
            if sub.is_dir():
                gth_gen[sub.name] = sorted({el.name for el in sub.iterdir() if el.is_dir()})
    marburg = {}
    for sub in ("scalar", "full"):
        mdir = pdir / "marburg" / sub
        if mdir.is_dir():
            marburg[sub] = sorted({p.stem.capitalize() for p in mdir.glob("*.in")})
    gipaw_dirs = sorted(p.name for p in (pdir / "gipaw").iterdir() if p.is_dir()) if (pdir / "gipaw").is_dir() else []
    sssp_files = sorted(p.name for p in (pdir / "sssp").glob("SSSP_*.json")) if (pdir / "sssp").is_dir() else []
    return {
        "sg15_bundled_elements": sg15_els,
        "pseudodojo_bundled_sets": pd_sets,
        "gbrv_bundled_elements": gbrv_els,
        "adpack_bundled_vps_elements": adpack_vps,
        "gth_generate_sets": gth_gen,
        "marburg_bundled_elements": marburg,
        "gipaw_bundled_dirs": gipaw_dirs,
        "sssp_bundled_jsons": sssp_files,
    }


def load_vendor_src_databases() -> dict:
    src_root = ROOT.parent / ".src"
    gth_root = Path.home() / ".pseudoforge/engines/build/gth/gthsrc/potentials/Goedecker"

    def dir_files(path: Path, pattern: str = "*") -> list[str]:
        return sorted(p.name for p in path.glob(pattern)) if path.is_dir() else []

    fhi_ham = sorted({p.name.split("-", 1)[1].split(":", 1)[0] for p in (src_root / "fhi98PP/bin/Elements/Ham").iterdir()}) if (src_root / "fhi98PP/bin/Elements/Ham").is_dir() else []
    fhi_tm_files = sorted(p.name for p in (src_root / "fhi98PP/bin/Elements/TM").iterdir()) if (src_root / "fhi98PP/bin/Elements/TM").is_dir() else []
    fhi_tm = sorted({name.split("-", 1)[1].split(":", 1)[0] for name in fhi_tm_files})
    uspp_work = sorted({p.name.split("-", 1)[1] for p in (src_root / "uspp-734/Work").iterdir() if p.is_dir() and "-" in p.name and p.name != "000-Ex"}) if (src_root / "uspp-734/Work").is_dir() else []
    oncv_tests = dir_files(src_root / "oncvpsp-master/tests/data", "*.dat")
    adpack_vps = sorted({p.name.split("_", 1)[0] for p in (src_root / "adpack2.2/work").glob("*_VPS.inp")}) if (src_root / "adpack2.2/work").is_dir() else []
    adpack_pao = sorted({p.name.split("_", 1)[0] for p in (src_root / "adpack2.2/work").glob("*_PAO.inp")}) if (src_root / "adpack2.2/work").is_dir() else []
    atompaw_ex = sorted(p.name for p in (src_root / "atompaw/example").iterdir() if p.is_dir()) if (src_root / "atompaw/example").is_dir() else []
    opium_tests = sorted(p.name for p in (src_root / "opium-4.1.0/tests").iterdir() if p.is_dir()) if (src_root / "opium-4.1.0/tests").is_dir() else []
    ape_tests = dir_files(src_root / "ape/testsuite/pseudopotentials", "*.inp")
    gth_soc_pbe = len(list((gth_root / "cp2k_soc/pbe").iterdir())) if (gth_root / "cp2k_soc/pbe").is_dir() else 0
    return {
        "src_root": str(src_root),
        "src_root_present": src_root.is_dir(),
        "fhi98pp_ham_elements": fhi_ham,
        "fhi98pp_tm_elements": fhi_tm,
        "fhi98pp_tm_file_count": len(fhi_tm_files),
        "uspp_work_elements": uspp_work,
        "oncvpsp_tests_data": oncv_tests,
        "adpack_work_vps_elements": adpack_vps,
        "adpack_work_pao_elements": adpack_pao,
        "atompaw_examples": atompaw_ex,
        "opium_tests": opium_tests,
        "ape_testsuite_pseudopotentials": ape_tests,
        "gth_src_soc_pbe_entries": gth_soc_pbe,
    }


def load_patches_inventory() -> list[dict]:
    pdir = ROOT / "lib/patches"
    if not pdir.is_dir():
        return []
    items = []
    for path in sorted(pdir.rglob("*")):
        if path.is_file():
            items.append({
                "path": str(path.relative_to(ROOT)),
                "bytes": path.stat().st_size,
                "sha256": sha256_path(path),
            })
    return items


def load_qa_summary() -> dict:
    qa_dir = BASELINE / "qa"
    summary: dict[str, dict] = {}
    ansi_re = re.compile(r"\x1b\[[0-9;]*m")
    for name in ("test_engine_matrix.log", "test_engines.log", "run_tests_all.log"):
        path = qa_dir / name
        if not path.is_file():
            continue
        text = ansi_re.sub("", path.read_text(errors="replace"))
        m = re.findall(r"(\d+)\s+passed,\s+(\d+)\s+failed,\s+(\d+)\s+skipped", text)
        fails = re.findall(r"^\s*FAIL\s+(.+)$", text, flags=re.MULTILINE)
        entry: dict[str, object] = {"log": str(path.relative_to(ROOT))}
        if m:
            p, f, s = m[-1]
            entry["passed"] = int(p)
            entry["failed"] = int(f)
            entry["skipped"] = int(s)
        if fails:
            entry["failing_checks"] = [x.strip() for x in fails]
        summary[name] = entry
    audit_md = qa_dir / "AUDIT.md"
    if audit_md.is_file():
        atext = audit_md.read_text(errors="replace")
        entry = {"log": str(audit_md.relative_to(ROOT))}
        for key in ("PASS", "FAIL", "WARN"):
            mm = re.search(rf"- {key}:\s+(\d+)", atext)
            if mm:
                entry[key.lower()] = int(mm.group(1))
        summary["AUDIT.md"] = entry
    return summary


def collect_binaries() -> dict:
    home = Path.home()
    bins = {
        "ld1.x": Path("/opt/espresso/7.6/ld1.x"),
        "pw.x": Path("/opt/espresso/7.6/pw.x"),
        "pw_wrapper": home / ".pseudoforge/bin/pw.x",
        "upfconv.x": Path("/opt/espresso/7.6/upfconv.x"),
        "oncvpsp.x": home / ".pseudoforge/engines/bin/oncvpsp.x",
        "oncvpspnr.x": home / ".pseudoforge/engines/bin/oncvpspnr.x",
        "oncvpspr.x": home / ".pseudoforge/engines/bin/oncvpspr.x",
        "runatom.x": home / ".pseudoforge/engines/bin/runatom.x",
        "reform.x": home / ".pseudoforge/engines/bin/reform.x",
        "fhipp.x": home / ".pseudoforge/engines/bin/fhipp.x",
        "pslp.x": home / ".pseudoforge/engines/bin/pslp.x",
        "opium": home / ".pseudoforge/engines/bin/opium",
        "pseudo.x": home / ".pseudoforge/engines/bin/pseudo.x",
        "atom.x": home / ".pseudoforge/engines/bin/atom.x",
        "atompaw": home / ".pseudoforge/engines/bin/atompaw",
        "ape": home / ".pseudoforge/engines/bin/ape",
        "adpack": home / ".pseudoforge/engines/bin/adpack",
        "elk-lapw": home / ".cache/pseudoforge/elk-test/root/usr/bin/elk-lapw",
        "abinit": home / ".cache/pseudoforge/panel-runtime/mamba/envs/abinit/bin/abinit",
        "openmx": home / ".cache/pseudoforge/cpc-qualification.zTdZrw/runtime/openmx/pkg/opt/openmx4.0/source/openmx",
        "cp2k": Path(shutil.which("cp2k") or shutil.which("cp2k.psmp") or shutil.which("cp2k.ssmp") or "/nonexistent/cp2k"),
    }
    return {
        name: {
            "path": str(path) if path.exists() else None,
            "exists": path.exists(),
            "sha256": sha256_path(path.resolve()) if path.exists() else None,
        }
        for name, path in bins.items()
    }


def collect_evidence() -> dict:
    cache = Path.home() / ".cache/pseudoforge"
    r5_path = cache / "gemini-4588270-20261201-000817/delivery/clean-replay-r5/phase-r5/phase_r5_summary.json"
    dec4_path = cache / "si-multi-structure-phase2.1nvWbp/native-screen.json"
    r5_data = json.loads(r5_path.read_text()) if r5_path.is_file() else {}
    dec4_data = json.loads(dec4_path.read_text()) if dec4_path.is_file() else {}

    by_engine = {
        eng: {
            "declared": True,
            "generated": {"verified": False, "details": []},
            "consumed": {"verified": False, "consumers": [], "details": []},
            "independently_qualified": {"status": "unverified", "details": []},
        }
        for eng in ("ld1", "oncvpsp", "uspp", "fhi98pp", "opium", "gth", "atompaw", "ape", "adpack")
    }

    # Matrix & audit baseline proofs
    matrix_log = BASELINE / "qa/test_engine_matrix.log"
    matrix_text = matrix_log.read_text(errors="replace") if matrix_log.is_file() else ""
    for line in matrix_text.splitlines():
        if "PASS" in line and "/" in line:
            token = line.split()[1] if len(line.split()) > 1 else ""
            eng = token.split("/", 1)[0]
            if eng in by_engine:
                by_engine[eng]["generated"]["verified"] = True
                by_engine[eng]["generated"]["details"].append(f"matrix:{token}")

    # Phase R5 native runs
    for run in r5_data.get("native", []):
        rid = run.get("run", "")
        cons = run.get("consumer")
        outcome = run.get("outcome")
        for arm in run.get("arms", []):
            arm_str = arm.get("arm", "")
            eng = arm_str.split("/", 1)[0]
            if eng not in by_engine:
                continue
            by_engine[eng]["generated"]["verified"] = True
            if cons and cons not in by_engine[eng]["consumed"]["consumers"]:
                by_engine[eng]["consumed"]["verified"] = True
                by_engine[eng]["consumed"]["consumers"].append(cons)
        if outcome == "selected_qualified":
            for rec in run.get("recommendations") or []:
                arm_str = rec.get("arm", "")
                eng = arm_str.split("/", 1)[0]
                if eng in by_engine:
                    by_engine[eng]["independently_qualified"]["status"] = "material_selected_qualified"
                    by_engine[eng]["independently_qualified"]["details"].append(
                        f"PhaseR5:{rid} ({arm_str}, audit={rec.get('audit_mev'):.3f} meV/at)"
                        if isinstance(rec.get("audit_mev"), (int, float))
                        else f"PhaseR5:{rid} ({arm_str})"
                    )
            for arm in run.get("arms", []):
                if arm.get("native_finalists"):
                    eng = arm.get("arm", "").split("/", 1)[0]
                    if eng in by_engine and by_engine[eng]["independently_qualified"]["status"] == "unverified":
                        by_engine[eng]["independently_qualified"]["status"] = "native_selected_qualified"
                    if eng in by_engine:
                        by_engine[eng]["independently_qualified"]["details"].append(
                            f"PhaseR5:{rid} ({arm.get('arm')}, native_finalists)"
                        )

    # Explicit CPC Qualification & Phase R5 follow-up / bounded records
    for eng, cons, note in (
        ("fhi98pp", "abinit", "PhaseR5 ab-c-z4 & ab-si-z4 ABINIT real runs (-48.2% C, -46.5% Si); bounded by BZ drift"),
        ("gth", "cp2k", "PhaseBCD CP2K 2025.2 (30 SCF) + PhaseR5 ABINIT Si (-11.9%, bounded at k=14->16)"),
        ("opium", "qe", "PhaseR5 GaSb Elk 10.4.9 Pass 3/3 follow-up (rs-eos 0.11 meV/at, zb-dp 0.000038 Ry/bohr)"),
        ("atompaw", "qe", "PhaseR5 GaSb Elk 10.4.9 Pass 3/3 follow-up (rs-eos 0.58 meV/at, zb-dp 0.000008 Ry/bohr)"),
        ("adpack", "openmx", "PhaseR5 omx-be-z2-adpack selected_qualified under live OpenMX (max_integrated_logderivative_error)"),
        ("ape", "qe", "PhaseR5 si-z4 & Dec 4 si-multi-structure-phase2: ghost repaired cleanly; material accuracy not yet qualified (<5 meV/at failed on fcc)"),
    ):
        if cons not in by_engine[eng]["consumed"]["consumers"]:
            by_engine[eng]["consumed"]["verified"] = True
            by_engine[eng]["consumed"]["consumers"].append(cons)
        if by_engine[eng]["independently_qualified"]["status"] == "unverified":
            by_engine[eng]["independently_qualified"]["status"] = "qualified_followup_or_bounded" if eng in ("opium", "atompaw", "fhi98pp", "gth") else "repaired_unqualified"
        if note not in by_engine[eng]["independently_qualified"]["details"]:
            by_engine[eng]["independently_qualified"]["details"].append(note)

    # Dec 4 Si SOC run record
    dec4_summary = {
        "run_dir": "experiments/baseline-60d0dfe/archives/si-multi-structure-phase2.1nvWbp.tar.gz",
        "outcome": dec4_data.get("outcome"),
        "stop_reason": dec4_data.get("stop_reason"),
        "arms": [
            {
                "engine": a.get("engine"),
                "family": a.get("family"),
                "trials": len(a.get("trials", [])),
                "best_measured": (a.get("optimization") or {}).get("best_measured"),
            }
            for a in dec4_data.get("arms", [])
        ],
    }
    return {"by_engine": by_engine, "dec4_si_soc_pilot": dec4_summary}


def main() -> None:
    elements = load_elements()
    xc_rows = load_xc_rows()
    engines_api = json.loads((BASELINE / "api-engines.json").read_text())
    engines_map = {e["id"]: e for e in engines_api}

    engines_section = {}
    for eid, edata in engines_map.items():
        formats = edata["formats"]
        consumers = sorted({c for fmt in formats for c in FORMAT_CONSUMERS.get(fmt, [])})
        engines_section[eid] = {
            "label": edata["label"],
            "families": edata["families"].split(),
            "native_upf": edata["native_upf"] == "yes",
            "available_locally": edata["available"],
            "relativity_modes_declared": SUPPORTED_ENGINE_REL[eid],
            "formats": formats,
            "consumers": consumers,
            "default_profile": edata["default_profile"],
            "xc_matrix": {r["id"]: engine_xc_support(eid, r["id"], r) for r in xc_rows},
            "shared_controls": {c["key"]: c["mode"] for c in edata["controls"]},
            "native_option_count": len(edata["native_options"]),
            "native_inventory_count": len(edata["native_inventory"]),
        }

    manifest_rows = {}
    for line in (ROOT / "data/engines.manifest").read_text().splitlines():
        if not line.strip() or line.startswith("#"):
            continue
        eid, ver, url, sha, arch = line.split("\t")
        manifest_rows[eid] = {"version": ver, "url": url, "sha256": None if sha == "-" else sha, "archive": arch}

    payload = {
        "schema_version": 1,
        "git_head": cmd_out(["git", "rev-parse", "HEAD"]),
        "git_branch": cmd_out(["git", "rev-parse", "--abbrev-ref", "HEAD"]),
        "git_describe": cmd_out(["git", "describe", "--tags", "--always"]),
        "pseudoforge_version": cmd_out(["./pseudoforge", "--version"]).splitlines()[0],
        "host_environment": {
            "uname": " ".join(platform.uname()),
            "python": platform.python_version(),
            "cpu_count_logical": os.cpu_count(),
            "gfortran": cmd_out(["gfortran", "--version"]).splitlines()[0],
            "gcc": cmd_out(["gcc", "--version"]).splitlines()[0],
            "shellcheck": cmd_out(["shellcheck", "--version"]),
            "mkdocs": cmd_out(["mkdocs", "--version"]),
            "node": cmd_out(["node", "--version"]),
        },
        "executables_and_hashes": collect_binaries(),
        "engine_manifest": manifest_rows,
        "elements_summary": {
            "total_iupac_elements": len(elements),
            "declared_in_table": sum(1 for e in elements if e["declared_in_table"]),
            "undeclared_z104_118": [e["symbol"] for e in elements if not e["declared_in_table"]],
        },
        "elements_118": elements,
        "xc_functionals": xc_rows,
        "engines_capabilities": engines_section,
        "profiles": load_profiles(),
        "recipe_and_param_coverage": {
            "psl": load_psl_recipes(),
            "params": load_param_coverage(),
            "vendor_src_databases": load_vendor_src_databases(),
        },
        "patches_inventory": load_patches_inventory(),
        "qa_summary": load_qa_summary(),
        "evidence_matrix": collect_evidence(),
    }

    out_path = BASELINE / "compatibility_evidence_matrix.json"
    out_path.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
    print(f"Wrote {out_path} ({len(elements)} elements, {len(engines_section)} engines, {len(xc_rows)} XCs)")


if __name__ == "__main__":
    main()
