#!/usr/bin/env python3
"""Generate machine-readable and Markdown Parameter Completeness Reports across all 9 engines."""
from __future__ import annotations

import json
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT / "tools") not in sys.path:
    sys.path.insert(0, str(ROOT / "tools"))

import pf_design as design  # noqa: E402
import pf_engine_constraints as ec  # noqa: E402
import pf_joint_search as js  # noqa: E402

OUT_JSON = ROOT / "experiments" / "phase4-pilots" / "parameter_completeness.json"
OUT_MD = ROOT / "experiments" / "phase4-pilots" / "parameter_completeness.md"

SHARED_META = {
    "zed": ("Z (nuclear charge)", "proton count", "from elements/table.tsv", "> 0, element Z", "lib/input_builder.sh; data/elements/table.tsv", "physics/chemical element identity"),
    "zval": ("Z_val", "electrons", "from stock deck", "> 0, <= Z", "lib/input_builder.sh:259 ib_check_valence", "valence/semicore partition identity"),
    "config": ("electron configuration", "shells/occ", "ground state", "valid noble-gas + orbital string", "lib/input_builder.sh:94; data/elements/table.tsv", "atomic reference state (construction/lock only)"),
    "core_hole": ("core hole orbital", "nl label", "none", "[1-9][spdf]", "lib/input_builder.sh:98; data/native-engine-inventory.tsv", "core-hole excited identity"),
    "lsd": ("spin-polarized atomic calc", "boolean", "off", "on/off (scalar)", "lib/input_builder.sh:10; docs/reference/engines/ld1.md", "magnetic atomic theory setting (user lock)"),
    "gipaw": ("GIPAW reconstruction data", "boolean", "off", "on/off (PAW)", "lib/input_builder.sh:10; tests/mock/ld1.x", "NMR/EPR reconstruction output metadata (user lock)"),
    "author": ("author string", "text", "PseudoForge", "single-line printable", "lib/input_builder.sh:45", "output metadata provenance (not a physics DOF)"),
    "variant": ("published library / table flavor", "enum", "profile default", "profile-dependent", "lib/profiles.sh; docs/reference/engines/*.md", "upstream table selection identity (e.g. GTH table vs refit)"),
    "nlcc": ("nonlinear / partial core correction", "enum", "stock deck", "on, off", "tools/awk/native-controls.awk; lib/input_builder.sh:92", "Tier-1 pseudization switch"),
    "rcore": ("NLCC core radius", "bohr", "0.5 / stock", "(0, rmax)", "lib/input_builder.sh:81; tools/pf_joint_search.py:274", "Tier-1 NLCC radius"),
    "rho0": ("NLCC matching density", "a.u.", "0.02 / stock", "finite real", "lib/input_builder.sh:89; tools/pf_joint_search.py:274", "Tier-1 ld1 rho0 matching control"),
    "channel_radii": ("per-channel pseudization matching radius (radius:l)", "bohr", "stock per channel", "> 0 (< rlmax)", "tools/awk/native-controls.awk; lib/input_builder.sh:136", "Tier-1 per-l matching radius"),
    "which_augfun": ("US/PAW augmentation function", "enum", "PSQ", "AE,PSQ,BESSEL,GAUSS,BG", "data/native-engine-inventory.tsv; pf_joint_search.py:283", "Tier-1 US/PAW augmentation form"),
    "rmatch_augfun": ("PSQ augmentation radius", "bohr", "0.5 / stock", "> 0", "tools/pf_joint_search.py:100,274", "Tier-1 US/PAW augmentation matching radius"),
    "lloc": ("local angular-momentum channel", "l index", "stock lloc", "-1..4 (engine-dependent)", "lib/input_builder.sh:91; pf_engine_constraints.py", "Tier-1 local channel choice"),
    "rcloc": ("local potential cutoff radius", "bohr", "stock rcloc", "> 0 (bounded by channel r_c / rlmax)", "tools/awk/native-controls.awk; pf_engine_constraints.py", "Tier-1 local radius"),
    "rcut_scale": ("uniform radial cutoff multiplier", "dimensionless", "1.0", "[0.75, 1.25] (CLI finite > 0)", "tools/awk/native-controls.awk; pf_joint_search.py:305", "Tier-1 coupled global radius scale"),
    "nc_form": ("NC operator form (separable/semilocal)", "enum", "separable", "separable, semilocal", "tools/pf_joint_search.py:282; ld1 namelist", "Tier-1 NC representation switch"),
    "extra_projectors": ("additional unbound projector orbital:E", "nL:Ry", "stock unoccupied", "1-9[spdf]:E", "lib/input_builder.sh:131; pf_joint_search.py:333", "Tier-1 ld1 projector placement"),
    "beta": ("atomic SCF charge mixing factor", "fraction", "0.2 / 0.3", "(0, 1]", "lib/input_builder.sh:86", "Tier-2 atomic SCF convergence repair knob"),
    "tr2": ("atomic SCF convergence threshold", "Ry / Ha", "1e-12 / 1e-14", "[1e-16, 1e-4] positive", "lib/input_builder.sh:81; pf_joint_search.py:307", "Tier-2 atomic SCF precision repair knob"),
    "xmin": ("logarithmic grid minimum x", "log(bohr)", "-7.0 / stock", "[-20, -0.01]", "pf_joint_search.py:275,306", "Tier-2 atomic radial grid lower bound"),
    "dx": ("logarithmic grid step", "log(bohr)", "0.0125 / stock", "(0, 1]", "pf_joint_search.py:275,309", "Tier-2 atomic radial grid spacing"),
    "rmax": ("atomic radial box extent", "bohr", "100 / stock", "(0, 1000]", "pf_joint_search.py:275,309", "Tier-2 atomic radial domain extent"),
}

INVARIANT_FIELDS_BY_ENGINE = {
    "ld1": [
        ("rel / rel_dist", "integer(0..2)", "Schrodinger / scalar-Dirac / Dirac relativity", "per request", "{0,1,2}", "upstream QE PW/atomic/src/ld1.f90; docs/reference/engines/ld1.md", "hamiltonian theory identity"),
        ("dft", "string", "exchange-correlation functional keyword", "per request", "supported XC keywords", "lib/xc.sh; QE Modules/funct.f90", "XC functional identity"),
        ("rytoev_fact / cau_fact", "unit constant", "compiled Rydberg/speed-of-light constants & table bounds", "QE compile-time", "immutable", "data/native-engine-inventory.tsv:10; QE Modules/constants.f90", "hardcoded", "compiled QE constants/array bounds"),
    ],
    "oncvpsp": [
        ("atsym / zz / nc / nv / iexc", "atomic header", "element, Z, core/valence counts, Libxc/internal XC id", "per request", "integer > 0 / Libxc ID", "oncvpsp/src/oncvpsp.F90; docs/reference/engines/oncvpsp.md", "physical element/theory identity"),
        ("icmod / fcfact / rcfact", "integer/real", "Teter/model-4 NLCC charge profile parameters", "3 / 0.25..4 / ...", "icmod in 0..4", "oncvpsp/src/oncvpsp.F90; data/native-engine-inventory.tsv:13", "lockable", "coupled NLCC profile tuning requires manual deck (--nlcc toggles on/off cleanly; fine model-4 shape not yet in CLI)"),
        ("lpopt / epsh1 / epsh2 / depsh / rxpsh", "integer/Ha", "local polynomial order and log-derivative diagnostic window", "5 / -2 / 2 / 0.02", "native bounds", "data/native-engine-inventory.tsv:12,14", "lockable", "diagnostic window or fixed polynomial order (manual deck via pseudoforge prepare)"),
        ("oncvpsp array bounds", "compile-time", "mmax=20000 radial points / nproj<=5 / Fortran solver constants", "oncvpsp.F90", "immutable", "data/native-engine-inventory.tsv:16; experiments/phase3-source-audit/summary.json", "hardcoded", "upstream compile-time array bounds (lib/patches/oncvpsp/0001 fixes non-zero stop exit)"),
    ],
    "uspp": [
        ("z / xion / exfact / ncspvs / irel / nnlz / wwnl / ee", "AE card", "all-electron atomic state, XC code, relativity, occupations", "per request", "integer/float", "uspp Source/runatom.f; data/native-engine-inventory.tsv:17", "physical atomic/XC/relativity identity"),
        ("ifqopt / nqf / qtryc / nfix / ibfix / rfix / qfix", "augmentation block", "Rappe-Rabe-Kaxiras-Joannopoulos augmentation Bessel fit controls", "stock Work/", "format-coupled", "data/native-engine-inventory.tsv:21; uspp Work/", "lockable", "strongly coupled to fixed-width multi-line records; manual deck only (--params)"),
        ("Fortran fixed-width formats & stack limits", "compile-time", "(2i5,2f10.5) rwsubs.f format widths & 10000 max radius bound", "uspp rwsubs.f", "[-, 9999.99999]", "tools/awk/native-controls.awk:96,107; lib/patches/uspp/0001-nonzero-exit-on-errors.patch", "hardcoded", "Fortran fixed-width format precision guard (Phase 3 patch 0001 fixes silent exit(0) + installs Utils/reform.x)"),
    ],
    "fhi98pp": [
        ("z / nc / nv / iexc / tdopsp / tnrl", "fort.20 header", "element Z, shell counts, functional code, TM/Hamann & nonrel/scalar switch", "per request", "iexc table", "fhi98PP/src/fhipp.f; data/native-engine-inventory.tsv:25", "physical identity (libxc not used; fixed functional codes)"),
        ("radial discretization & tsic", "compile-time", "internal logarithmic mesh size (~500 pts) & self-interaction switch", "fhi98PP internal", "immutable", "data/native-engine-inventory.tsv:29; fhi98PP/src/fhipp.f", "hardcoded", "hardcoded logarithmic mesh constants in fhipp.f; Phase 3 patch 0001 adds non-zero stop on fatal errors"),
    ],
    "opium": [
        ("[Atom] / [Relativity] / [XC]", "sections", "symbol, occupations, srl/nrl relativity, functional keyword", "per request", "native tokens", "opium/src/; data/native-engine-inventory.tsv:30", "physical identity"),
        ("[HFsmooth] / [Conmax] / [Average] / [KBdesign] boxes", "optional blocks", "Hartree-Fock smoothing, tail matching, semi-local KB design boxes", "omitted unless in deck", "native block syntax", "data/native-engine-inventory.tsv:33-34", "lockable", "multi-field optional blocks editable in prepared manual decks (--params)"),
        ("[Grid] / SCF internal loop constants", "compile-time", "MAXIT & default mixing in parameter.c / radial grid coupling", "parameter.c", "1..15000", "lib/patches/opium/set-maxit.sh; data/native-engine-inventory.tsv:37", "hardcoded", "compiled SCF/grid constants in parameter.c (Phase 3 tested 0001+0002 patches; kept default mixing after parity check)"),
    ],
    "gth": [
        ("znuc / zion / xc / rel / atom occupations", "atom.dat & psp.par", "nuclear/valence charge, XC, scalar/nonrel atomic Hamiltonian", "per request", "native tokens", "lib/physics.sh:81; docs/reference/engines/gth.md", "physical identity (spin-orbit tables excluded from scalar refit)"),
        ("gpot(1..4) / rloc / r_l / hsep(1..6)", "Gaussian coeffs", "direct Gaussian analytic pseudopotential coefficients", "table or refit output", "real tensors", "data/native-engine-inventory.tsv:40; lib/gth.sh", "lockable", "table coefficients are locked/imported verbatim unless --refit enables pseudo.x non-linear optimization"),
        ("Nelder-Mead simplex & pseudo.x RNG internals", "compile-time", "Nelder-Mead step sizes, fit cycles & RNG seeding in pseudo.x", "pseudo_v2.2", "GTH_SEED / cycles", "lib/patches/gth/0001-allow-repeatable-native-refits.patch; 0002-nonzero-stop-on-errors.patch", "hardcoded", "internal optimizer constants (Phase 3 patches 0001+0002 make refit RNG deterministic and nonzero-exit)"),
    ],
    "atompaw": [
        ("symbol / Z / XC / scalarrel", "header", "atomic number, Libxc/native XC, scalar-relativistic/nonrel switch", "per request", "PAW dataset theory", "lib/physics.sh:60; atompaw src/", "physical theory identity (nonrel/scalar only; no full-rel PAW in stock AtomPAW)"),
        ("coreshapemod / tail match / extra projector states", "optional tokens", "additional core-shape modifiers & custom partial-wave counts", "default block", "native keyword rules", "data/native-engine-inventory.tsv:48-50", "lockable", "structural projector count changes require paired log-derivative & radial sphere validation in manual decks"),
        ("AtomPAW Fortran build allocations", "compile-time", "internal mesh/solver convergence tolerances in atompaw", "atompaw src/", "immutable", "data/native-engine-inventory.tsv:53; lib/patches/atompaw/0001-nonzero-error-exits.patch", "hardcoded", "compiled solver tolerances (Phase 3 patch 0001 ensures nonzero error exits)"),
    ],
    "ape": [
        ("NuclearCharge / WaveEquation / XCFunctionals / Orbitals", "oct-input", "element Z, Dirac/Schrodinger wave equation, Libxc IDs, shell list", "per request", "native block syntax", "lib/physics.sh:67; ape src/", "physical identity"),
        ("PPTests / LogDerivativeRadius / PPOutputFileFormat", "validation/output", "atomic transferability test directives & UPF/FHI/ABINIT writers", "upf2 output", "native tokens", "data/native-engine-inventory.tsv:59-60", "lockable", "output format and internal atomic test config fixed by pipeline contract"),
        ("APE ODE stepper & Libxc internal limits", "compile-time", "radial ODE RK step limits and Libxc backend", "ape src/", "immutable", "data/native-engine-inventory.tsv:61; lib/patches/ape/0001-nonzero-fatal-exit.patch", "hardcoded", "internal integrator constants (Phase 3 patch 0001 fixes fatal error exit status)"),
    ],
    "adpack": [
        ("eq.type / xc.type / AtomSpecies / occupied.electrons", "input keywords", "Dirac/scalar-Dirac/Schr equation, LDA/GGA XC, atomic configuration", "per request", "native keywords", "data/native-engine-inventory.tsv:62; docs/reference/engines/adpack.md", "physical identity (adpack relativity cannot be freely retargeted)"),
        ("maxL.pao / num.pao / radial.cutoff.pao / PAOsearch", "PAO block", "OpenMX PAO basis generation parameters (separate from VPS weights)", "7.0-11.0 Bohr", "Lmax<=4, Mul<=22", "data/native-engine-inventory.tsv:67; pf_consumer.py:998", "lockable", "PAO basis set generation parameters live alongside VPS; evaluated via --pao-dir / companion .pao"),
        ("ASIZE1..ASIZE15 & Log_DeriF tolerance (1e-5)", "compile-time", "static array bounds ASIZE1=20000, ASIZE9=20, ASIZE10=2000 in adpack.h & Log_DeriF.c 1e-5 fixed-point tolerance", "adpack.h", "ASIZE1=20000, ASIZE10=2000", "adpack2.2/source/adpack.h:14; Log_DeriF.c:206; lib/patches/adpack/0001..0003", "hardcoded", "compile-time static C arrays protected by bounds check + Phase 3 patches 0001-0003"),
    ],
}

PATCH_REFS = {
    ("ld1", "*"): "Host binary /opt/espresso/7.6/ld1.x (no local QE patch applied; ib_check_valence guards >Z upstream PSL errors)",
    ("oncvpsp", "grid.rlmax"): "tools/awk/native-controls.awk:88 caps intervals <= 20000; lib/patches/oncvpsp/0001-nonzero-stop-and-error-index.patch",
    ("oncvpsp", "*"): "lib/patches/oncvpsp/0001-nonzero-stop-and-error-index.patch",
    ("uspp", "thresh"): "lib/patches/uspp/0001-nonzero-exit-on-errors.patch + fixed-width (2i5,2f10.5) guard in native-controls.awk",
    ("uspp", "tol"): "lib/patches/uspp/0001-nonzero-exit-on-errors.patch",
    ("uspp", "damp"): "tools/awk/native-controls.awk:28 enforces damp >= 1e-5 for fixed-width format",
    ("uspp", "*"): "lib/patches/uspp/0001-nonzero-exit-on-errors.patch + Utils/reform.x installation in lib/build.sh",
    ("fhi98pp", "*"): "lib/patches/fhi98pp/0001-nonzero-stop-on-errors.patch",
    ("opium", "method"): "lib/patches/opium/0001-dshell-writers.patch + 0002-nonzero-stop-on-errors.patch",
    ("opium", "*"): "lib/patches/opium/0001-dshell-writers.patch + 0002-nonzero-stop-on-errors.patch",
    ("gth", "fit.eigenvalue_weight"): "lib/patches/gth/0001-allow-repeatable-native-refits.patch",
    ("gth", "fit.charge_weight"): "lib/patches/gth/0001-allow-repeatable-native-refits.patch",
    ("gth", "*"): "lib/patches/gth/0001-allow-repeatable-native-refits.patch + 0002-nonzero-stop-on-errors.patch",
    ("atompaw", "*"): "lib/patches/atompaw/0001-nonzero-error-exits.patch (Phase R5 paw.rc_shape/rc_vloc/rc_core < paw.rc clamping in pf_engine_constraints.py)",
    ("ape", "*"): "lib/patches/ape/0001-nonzero-fatal-exit.patch",
    ("adpack", "grid.num"): "lib/patches/adpack/0001-check-radial-grid-and-scf-bounds.patch (ASIZE1=20000); lib/physics.sh:117",
    ("adpack", "grid.num.output"): "lib/patches/adpack/0001-check-radial-grid-and-scf-bounds.patch + 0002",
    ("adpack", "scf.maxIter"): "lib/patches/adpack/0001-check-radial-grid-and-scf-bounds.patch (ASIZE10=2000)",
    ("adpack", "scf.Mixing.History"): "lib/patches/adpack/0001-check-radial-grid-and-scf-bounds.patch (ASIZE9=20)",
    ("adpack", "*"): "lib/patches/adpack/0001, 0002, 0003-optimize-hartree-logderif-and-fix-gl-exit.patch",
}


def _patch_note(eng: str, key: str) -> str:
    return PATCH_REFS.get((eng, key)) or PATCH_REFS.get((eng, "*")) or "none"


def main() -> int:
    engines_api = design.local_catalog("/api/engines")

    report = {"schema_version": 1, "engines": {}, "summary": {}}
    total_counts = {"searchable": 0, "lockable": 0, "invariant": 0, "unsupported": 0, "hardcoded": 0}

    for eng_obj in engines_api:
        eng = eng_obj["id"]
        rows = []

        # 1) Shared CLI / portfolio controls
        for ctrl in eng_obj["controls"]:
            key = ctrl["key"]
            mode = ctrl["mode"]
            if key == "engine_options":
                continue  # meta wrapper; underlying keys enumerated in layer 2
            alias, unit, default, bounds, prov, role_desc = SHARED_META.get(
                key, (key, "-", "-", "engine-specific", "lib/input_builder.sh", "control")
            )
            if key in ("zed", "zval", "core_hole"):
                status = "invariant" if mode != "unsupported" else "unsupported"
                reason = f"Physical atomic identity ({role_desc}); immutable across search" if status == "invariant" else f"Unsupported via CLI on {eng} (set implicitly by stock/native deck)"
            elif key in js.LOCKED:
                status = "lockable" if mode != "unsupported" else "unsupported"
                reason = f"Construction/identity lock ({role_desc}); preserved when user specifies it, excluded from automated search" if status == "lockable" else f"Not exposed cleanly via CLI on {eng}; use manual --params deck"
            elif eng == "fhi98pp" and key == "rcut_scale":
                status = "searchable"
                reason = "Virtual uniform radius scaling synthesized in tools/pf_engine_constraints.py:269 (CLI --rcut-scale refuses implicit radii)"
            elif mode == "unsupported":
                status = "unsupported"
                reason = f"Inapplicable or unexposed in {eng} CLI adapter (lib/input_builder.sh ib_option_mode_r)"
            else:
                tier = ec.control_tier(eng, key)
                status = "searchable"
                reason = f"Active Tier-{'2 (repair)' if tier == 'repair' else '1 (physics)'} searchable parameter in pf_joint_search.py"
            rows.append({
                "parameter_name": f"{alias} (CLI/search: {key})",
                "layer": "shared",
                "units": unit,
                "meaning": role_desc,
                "default": default,
                "safe_bounds": bounds,
                "status": status,
                "non_searchable_reason": "" if status == "searchable" else reason,
                "provenance": prov,
                "patch_or_defect_ref": _patch_note(eng, key),
            })

        # 2) Typed native KEY=VALUE controls from data/physics-controls.tsv
        for nopt in eng_obj["native_options"]:
            nkey = nopt["key"]
            full = f"native:{nkey}"
            tier = ec.control_tier(eng, full)
            default = js.DEFAULTS.get(full, "from stock deck")
            bounds = f"{nopt['minimum']} .. {nopt['maximum']}" if nopt["type"] != "enum" else f"enum({nopt['minimum']})"
            if full in js.LOCKED:
                status = "lockable"
                reason = "Locked identity/partition/diagnostic guard (e.g. semicore shell promotion or native ghost check); excluded from search"
            else:
                status = "searchable"
                reason = ""
            rows.append({
                "parameter_name": f"{nkey} ({full})",
                "layer": "native_kv",
                "units": nopt["unit"],
                "meaning": nopt["description"],
                "default": str(default),
                "safe_bounds": bounds,
                "status": status,
                "non_searchable_reason": reason if status != "searchable" else "",
                "provenance": f"data/physics-controls.tsv ({eng}/{nkey}); tools/awk/native-controls.awk",
                "patch_or_defect_ref": _patch_note(eng, nkey),
            })

        # 3) Upstream invariant / lockable-manual / hardcoded internal parameters
        for item in INVARIANT_FIELDS_BY_ENGINE[eng]:
            if len(item) == 7:
                pname, unit, meaning, default, bounds, prov, why = item
                status = "invariant" if "identity" in why or "identity" in pname else ("hardcoded" if "hardcoded" in pname or "compile-time" in unit else "lockable")
            else:
                pname, unit, meaning, default, bounds, prov, status, why = item
            rows.append({
                "parameter_name": pname,
                "layer": "upstream_record",
                "units": unit,
                "meaning": meaning,
                "default": default,
                "safe_bounds": bounds,
                "status": status,
                "non_searchable_reason": why,
                "provenance": prov,
                "patch_or_defect_ref": _patch_note(eng, "*"),
            })

        counts = {k: sum(1 for r in rows if r["status"] == k) for k in total_counts}
        for k, v in counts.items():
            total_counts[k] += v
        report["engines"][eng] = {"counts": counts, "parameters": rows}

    report["summary"] = total_counts
    OUT_JSON.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")

    md = [
        "# Parameter Completeness Report (All Nine Engines)",
        "",
        f"Summary counts across 9 engines: `{json.dumps(total_counts)}`",
        "",
        "Statuses classify the gap between upstream engine parameters and the automated search space:",
        "- `searchable`: exposed in `pf_joint_search.py` and validated in `physics.sh` / `native-controls.awk` (`Tier-1` physics or `Tier-2` numerical repair).",
        "- `lockable`: configurable/lockable via CLI flags, `--fixed-native`, or prepared `--params` manual decks, intentionally excluded from automated mutation.",
        "- `invariant`: physical/chemical identity (`Z`, `Z_val`, XC, relativity, configuration) preserved across generation and consumer evaluation.",
        "- `unsupported`: shared CLI key explicitly refused by that engine's interface contract.",
        "- `hardcoded`: compile-time array/format/solver constants inside upstream binaries (tracked against Phase 3 patches).",
        "",
        "| Engine | searchable | lockable | invariant | unsupported | hardcoded |",
        "| --- | ---: | ---: | ---: | ---: | ---: |",
    ]
    for eng, blk in report["engines"].items():
        c = blk["counts"]
        md.append(f"| `{eng}` | {c['searchable']} | {c['lockable']} | {c['invariant']} | {c['unsupported']} | {c['hardcoded']} |")
    md.append("")
    for eng, blk in report["engines"].items():
        md.append(f"## `{eng}`")
        md.append("")
        md.append("| Parameter (native / alias) | Units | Default | Safe bounds | Status | Reason (if non-searchable) | Provenance | Patch / Fix ref |")
        md.append("| --- | --- | --- | --- | --- | --- | --- | --- |")
        for r in blk["parameters"]:
            md.append(
                f"| `{r['parameter_name']}` | {r['units']} | `{r['default']}` | `{r['safe_bounds']}` | "
                f"`{r['status']}` | {r['non_searchable_reason'] or '-'} | {r['provenance']} | {r['patch_or_defect_ref']} |"
            )
        md.append("")

    OUT_MD.write_text("\n".join(md), encoding="utf-8")
    print("Parameter completeness summary:", total_counts)
    print(f"Wrote {OUT_JSON} and {OUT_MD}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
