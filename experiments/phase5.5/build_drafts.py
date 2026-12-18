#!/usr/bin/env python3
"""Build Phase 5.5 draft artifacts (parameter_matrix.tsv and transfer_mapping.json) read-only from verified repo specs."""
from __future__ import annotations

import csv
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
P4_DIR = ROOT / "experiments" / "phase4-pilots"
P55_DIR = ROOT / "experiments" / "phase5.5"

# Individual unbundled upstream parameters from data/native-engine-inventory.tsv and source audit,
# expanding every grouped row from Phase 4 into explicit single-parameter records for 2b/2c/2f audit.
UPSTREAM_UNBUNDLED_EXTRA: dict[str, list[dict]] = {
    "ld1": [
        {
            "native_name": "rel / rel_dist",
            "alias": "rel (-r)",
            "units": "enum(0..2)",
            "meaning": "Atomic Hamiltonian relativity level (0=nonrel, 1=scalar-Dirac, 2=full Dirac) and radial spin-orbit distribution",
            "default": "per request",
            "safe_bounds": "0, 1, 2",
            "status": "invariant",
            "reason": "Defines relativistic theory of the reference operator; immutable across search",
            "provenance": "PW/atomic/src/ld1.f90; lib/physics.sh",
            "patch_target": "Host QE 7.6 /opt/espresso/7.6/ld1.x",
        },
        {
            "native_name": "dft",
            "alias": "xc (-x)",
            "units": "string",
            "meaning": "Exchange-correlation functional keyword in &INPUT",
            "default": "per request",
            "safe_bounds": "QE Modules/funct.f90 XC keywords",
            "status": "invariant",
            "reason": "Defines exchange-correlation functional; must match DFT consumer",
            "provenance": "Modules/funct.f90; lib/xc.sh",
            "patch_target": "none",
        },
        {
            "native_name": "rpwe",
            "alias": "not_exposed",
            "units": "bohr",
            "meaning": "Radius for PAW/US all-electron partial-wave integration matching",
            "default": "stock / ld1 internal",
            "safe_bounds": "> 0 (<= rmax)",
            "status": "lockable",
            "reason": "Phase 5.5 2c safe candidate or manual --params lock; changes PAW matching cutoff convention",
            "provenance": "data/native-engine-inventory.tsv:3; QE Doc/INPUT_LD1.html",
            "patch_target": "candidate_lockable_manual_only (changes PAW matching convention)",
        },
        {
            "native_name": "nld / rlderiv / eminld / emaxld / deld",
            "alias": "not_exposed",
            "units": "count / bohr / Ry",
            "meaning": "Atomic logarithmic-derivative scattering analysis grid and window in &INPUT",
            "default": "stock deck",
            "safe_bounds": "nld>=1, rlderiv>0, eminld<emaxld",
            "status": "lockable",
            "reason": "Post-generation diagnostic sampling window; does not alter UPF pseudopotential physics",
            "provenance": "data/native-engine-inventory.tsv:8; QE Doc/INPUT_LD1.html",
            "patch_target": "none",
        },
        {
            "native_name": "tm",
            "alias": "not_exposed",
            "units": "logical",
            "meaning": "Use Troullier-Martins instead of Rappe/RRKJ norm-conserving pseudization in &INPUTP",
            "default": ".false. (or stock)",
            "safe_bounds": ".true., .false.",
            "status": "lockable",
            "reason": "NC-only formulation toggle strongly coupled to lloc and cutoff conventions; audited in 2c and kept under manual --params lock",
            "provenance": "data/native-engine-inventory.tsv:4; PW/atomic/src/pseudovloc.f90",
            "patch_target": "none (audited_2c_kept_lockable)",
        },
        {
            "native_name": "relpert",
            "alias": "not_exposed",
            "units": "logical",
            "meaning": "Perturbative relativistic spin-orbit option in &INPUT",
            "default": ".false.",
            "safe_bounds": ".true., .false.",
            "status": "lockable",
            "reason": "Theory approximation switch kept under manual deck control",
            "provenance": "data/native-engine-inventory.tsv:2; QE Doc/INPUT_LD1.html",
            "patch_target": "none",
        },
        {
            "native_name": "vdw / lgipaw_reconstruction / use_paw_as_gipaw / write_coulomb",
            "alias": "not_exposed",
            "units": "logical / string",
            "meaning": "UPF output/GIPAW metadata and auxiliary export flags in &INPUT/&INPUTP",
            "default": ".false.",
            "safe_bounds": "boolean / filename",
            "status": "lockable",
            "reason": "Output serialization metadata; kept constant during search",
            "provenance": "data/native-engine-inventory.tsv:8-9",
            "patch_target": "none",
        },
        {
            "native_name": "rytoev_fact / cau_fact / array_bounds",
            "alias": "hardcoded_internal",
            "units": "compile-time",
            "meaning": "QE physical conversion factors and compiled radial/channel array sizes",
            "default": "QE 7.6 compiled",
            "safe_bounds": "immutable",
            "status": "hardcoded",
            "reason": "Compiled constants inside QE 7.6 /opt/espresso/7.6/ld1.x",
            "provenance": "data/native-engine-inventory.tsv:10; QE Modules/constants.f90",
            "patch_target": "none (upstream QE 7.6)",
        },
    ],
    "oncvpsp": [
        {
            "native_name": "atsym / zz / nc / nv / iexc / psfile",
            "alias": "element / zed / zval / xc / format",
            "units": "header tokens",
            "meaning": "Element symbol, atomic number Z, core/valence shell counts, Libxc/internal functional ID, output UPF/PSML tag",
            "default": "per request",
            "safe_bounds": "valid atom + XC + format",
            "status": "invariant",
            "reason": "Physical element, valence electron count, and theory identity; immutable across search",
            "provenance": "oncvpsp/src/oncvpsp.F90; data/native-engine-inventory.tsv:11",
            "patch_target": "lib/patches/oncvpsp/0001",
        },
        {
            "native_name": "epsh1 / epsh2 / depsh / rxpsh",
            "alias": "not_exposed",
            "units": "Ha / bohr",
            "meaning": "Logarithmic derivative diagnostic energy window and evaluation radius",
            "default": "-2.0, 2.0, 0.02",
            "safe_bounds": "epsh1<epsh2, depsh>0, rxpsh>0",
            "status": "lockable",
            "reason": "Post-fit diagnostic analysis range; does not change UPF operator",
            "provenance": "data/native-engine-inventory.tsv:14",
            "patch_target": "none",
        },
        {
            "native_name": "mmax=20000 / nproj<=5 / Fortran array limits",
            "alias": "hardcoded_internal",
            "units": "compile-time",
            "meaning": "Compiled radial grid ceiling mmax=20000 and projector array sizes in ONCVPSP",
            "default": "oncvpsp.F90",
            "safe_bounds": "10..20000 intervals (enforced in native-controls.awk)",
            "status": "hardcoded",
            "reason": "Upstream Fortran array bounds protected by grid.rlmax/grid.drl interval guard",
            "provenance": "oncvpsp.F90; tools/awk/native-controls.awk:88",
            "patch_target": "lib/patches/oncvpsp/0001-nonzero-stop-and-error-index.patch",
        },
    ],
    "uspp": [
        {
            "native_name": "z / xion / exfact / ncspvs / irel / nnlz / wwnl / ee",
            "alias": "element / xc / rel / config",
            "units": "AE header",
            "meaning": "Nuclear charge, ionization, XC index, shell counts, scalar/nonrel switch, occupations, eigenvalues",
            "default": "per request",
            "safe_bounds": "valid AE state",
            "status": "invariant",
            "reason": "Defines all-electron atomic Hamiltonian and valence partition",
            "provenance": "uspp Source/runatom.f; data/native-engine-inventory.tsv:17",
            "patch_target": "none",
        },
        {
            "native_name": "ifqopt / nqf",
            "alias": "not_exposed",
            "units": "integer",
            "meaning": "RRKJ augmentation Bessel optimization mode and function count per L",
            "default": "stock Work/",
            "safe_bounds": "ifqopt in 0..3, nqf in 1..8",
            "status": "lockable",
            "reason": "Tightly coupled to fixed-width multi-line Work/ records; manual --params lock only",
            "provenance": "uspp Doc/TUTORIAL; data/native-engine-inventory.tsv:21",
            "patch_target": "none (fixed-width multi-record format)",
        },
        {
            "native_name": "nfix / ibfix / rfix / qfix / keyps / lloc",
            "alias": "not_exposed",
            "units": "fixed-width tokens",
            "meaning": "Extra norm/hardness constraints and local-potential construction flags in USPP input",
            "default": "stock Work/",
            "safe_bounds": "fixed-width Fortran records",
            "status": "lockable",
            "reason": "Strongly coupled multi-line fixed-width record layout; edit via manual --params",
            "provenance": "data/native-engine-inventory.tsv:19-21",
            "patch_target": "none",
        },
        {
            "native_name": "rwsubs.f fixed-width formats & max radius 9999.99999",
            "alias": "hardcoded_internal",
            "units": "compile-time",
            "meaning": "Fixed (2i5,2f10.5)/(3f10.5) I/O record widths and stack limits",
            "default": "uspp rwsubs.f",
            "safe_bounds": "[1e-5, 9999.99999]",
            "status": "hardcoded",
            "reason": "Fortran fixed-width input record parser limits precision below 1e-5 or >=10000",
            "provenance": "tools/awk/native-controls.awk:96,107",
            "patch_target": "lib/patches/uspp/0001-nonzero-exit-on-errors.patch",
        },
    ],
    "fhi98pp": [
        {
            "native_name": "z / nc / nv / iexc / tdopsp / tnrl",
            "alias": "element / zval / xc / rel",
            "units": "fort.20 header",
            "meaning": "Element Z, core/valence counts, native XC integer code, pseudize/AE switch, nonrel/scalar switch",
            "default": "per request",
            "safe_bounds": "native iexc table",
            "status": "invariant",
            "reason": "Physical atomic Hamiltonian and functional identity",
            "provenance": "fhi98PP/src/fhipp.f; data/native-engine-inventory.tsv:25",
            "patch_target": "lib/patches/fhi98pp/0001-nonzero-stop-on-errors.patch",
        },
        {
            "native_name": "ltmx",
            "alias": "not_exposed",
            "units": "l index",
            "meaning": "Maximum angular momentum pseudized in fort.20",
            "default": "stock deck",
            "safe_bounds": "0 .. 4",
            "status": "lockable",
            "reason": "Changes angular channel table cardinality; locked per element valence deck",
            "provenance": "fhi98PP/src/fhipp.f; data/native-engine-inventory.tsv:27",
            "patch_target": "none",
        },
        {
            "native_name": "tsic / internal 500-pt logarithmic mesh",
            "alias": "hardcoded_internal",
            "units": "compile-time",
            "meaning": "Hardcoded self-interaction toggle and logarithmic grid size (~500 points) in fhipp.f",
            "default": "fhipp.f internal",
            "safe_bounds": "immutable",
            "status": "hardcoded",
            "reason": "Hardcoded in upstream fhipp.f; license restricts modification/redistribution without confirmation",
            "provenance": "fhi98PP/src/fhipp.f; data/native-engine-inventory.tsv:29",
            "patch_target": "lib/patches/fhi98pp/0001-nonzero-stop-on-errors.patch",
        },
    ],
    "opium": [
        {
            "native_name": "[Atom] / [Relativity] / [XC]",
            "alias": "element / rel / xc",
            "units": "sections",
            "meaning": "Element symbol, orbital list, srl/nrl relativity, functional definition",
            "default": "per request",
            "safe_bounds": "valid OPIUM tokens",
            "status": "invariant",
            "reason": "Defines atomic reference state and exchange-correlation theory",
            "provenance": "opium/src/; data/native-engine-inventory.tsv:30",
            "patch_target": "lib/patches/opium/0001,0002",
        },
        {
            "native_name": "[Grid] a / b",
            "alias": "not_exposed",
            "units": "log params",
            "meaning": "Logarithmic radial grid origin and spacing coefficients r(i) = a * Z^-1/3 * exp(b*i) in [Grid]",
            "default": "0.0001 / 0.013",
            "safe_bounds": "a>0, b>0",
            "status": "lockable",
            "reason": "Grid origin/spacing held constant while grid.ngrid is searchable safely in [Grid]",
            "provenance": "data/native-engine-inventory.tsv:31; opium/src/parameter.c",
            "patch_target": "none (grid.ngrid wired in Phase 5.5 2c)",
        },
        {
            "native_name": "[HFsmooth] / [Conmax] / [Average] / [KBdesign] boxes",
            "alias": "not_exposed",
            "units": "optional blocks",
            "meaning": "Hardness/tail smoothing and augbox local tuning blocks",
            "default": "omitted",
            "safe_bounds": "native block syntax",
            "status": "lockable",
            "reason": "Multi-row variable-cardinality blocks editable in prepared manual decks (--params)",
            "provenance": "data/native-engine-inventory.tsv:33-34",
            "patch_target": "none",
        },
        {
            "native_name": "MAXIT & SCF mixing in parameter.c",
            "alias": "hardcoded_internal",
            "units": "compile-time",
            "meaning": "Compiled SCF iteration cap and default mixing fraction in parameter.c",
            "default": "parameter.c",
            "safe_bounds": "1..15000",
            "status": "hardcoded",
            "reason": "Compile-time constants in OPIUM parameter.c; parity build preserves default mixing",
            "provenance": "lib/patches/opium/set-maxit.sh; data/native-engine-inventory.tsv:37",
            "patch_target": "lib/patches/opium/0002,set-maxit.sh",
        },
    ],
    "gth": [
        {
            "native_name": "znuc / zion / xc / rel / atom occupations",
            "alias": "zed / zval / xc / rel / config",
            "units": "atom.dat & psp.par",
            "meaning": "Nuclear/ionic charge, XC functional, nonrel/scalar theory, atomic occupations",
            "default": "per request",
            "safe_bounds": "valid element/XC/scalar-or-nonrel",
            "status": "invariant",
            "reason": "Atomic Hamiltonian and valence partition identity; spin-orbit tables excluded from refit",
            "provenance": "lib/physics.sh:81; docs/reference/engines/gth.md",
            "patch_target": "none",
        },
        {
            "native_name": "gpot(1..4) / hsep(1..6)",
            "alias": "not_exposed",
            "units": "Ha (analytic Gauss coeffs)",
            "meaning": "Fitted local polynomial coefficients C1..C4 and separable nonlocal projector matrix elements",
            "default": "published table or pseudo.x output",
            "safe_bounds": "real analytic tensors",
            "status": "lockable",
            "reason": "Output parameters determined by pseudo.x nonlinear optimization given weights and radii",
            "provenance": "data/native-engine-inventory.tsv:40; lib/gth.sh",
            "patch_target": "lib/patches/gth/0001,0002",
        },
        {
            "native_name": "GTH_SEED / fit.cycles",
            "alias": "CLI --refit-seed / --refit-cycles",
            "units": "integer",
            "meaning": "Deterministic PRNG seed and simplex fit cycle count in patched pseudo.x",
            "default": "fixed deterministic seed",
            "safe_bounds": "seed>=1, cycles in 1..20",
            "status": "lockable",
            "reason": "Exposed on CLI (--refit-seed / --refit-cycles); kept fixed during Bayesian search to preserve deterministic reproducibility",
            "provenance": "lib/patches/gth/0001-allow-repeatable-native-refits.patch; data/native-engine-inventory.tsv:43",
            "patch_target": "lib/patches/gth/0001-allow-repeatable-native-refits.patch",
        },
        {
            "native_name": "Nelder-Mead step sizes & Gaussian basis nng/rij internals",
            "alias": "hardcoded_internal",
            "units": "compile-time",
            "meaning": "Simplex optimization constants and analytic Gaussian basis array dimensions",
            "default": "pseudo_v2.2",
            "safe_bounds": "immutable",
            "status": "hardcoded",
            "reason": "Compiled inside pseudo.x",
            "provenance": "data/native-engine-inventory.tsv:45",
            "patch_target": "lib/patches/gth/0002-nonzero-stop-on-errors.patch",
        },
    ],
    "atompaw": [
        {
            "native_name": "symbol / Z / XC / scalarrel",
            "alias": "element / zed / xc / rel",
            "units": "header",
            "meaning": "Atomic species, nuclear charge, XC functional, nonrel/scalarrel switch",
            "default": "per request",
            "safe_bounds": "valid AtomPAW header",
            "status": "invariant",
            "reason": "Atomic Hamiltonian identity (AtomPAW lacks validated full-Dirac PAW in this pipeline)",
            "provenance": "lib/physics.sh:60; data/native-engine-inventory.tsv:46",
            "patch_target": "lib/patches/atompaw/0001-nonzero-error-exits.patch",
        },
        {
            "native_name": "coreshapemod",
            "alias": "not_exposed",
            "units": "keyword",
            "meaning": "Modified core charge / smooth core tail matching option in radius record",
            "default": "omitted",
            "safe_bounds": "native AtomPAW tokens",
            "status": "lockable",
            "reason": "Optional 5th token on radius row; audited in 2c and kept under manual --params lock for Vanderbilt PAW stability",
            "provenance": "data/native-engine-inventory.tsv:49; native-controls.awk:262",
            "patch_target": "none (audited_2c_kept_lockable)",
        },
        {
            "native_name": "logderivrange / PWSCFOUT dx,xmin,rmax",
            "alias": "not_exposed",
            "units": "Ry / log(bohr)",
            "meaning": "Logarithmic derivative sampling window and exported UPF logarithmic grid settings",
            "default": "stock deck",
            "safe_bounds": "native keyword syntax",
            "status": "lockable",
            "reason": "Diagnostic window & format export grid; keep invariant or manual lock",
            "provenance": "data/native-engine-inventory.tsv:51-52",
            "patch_target": "none",
        },
        {
            "native_name": "AtomPAW radial mesh/SCF tolerances",
            "alias": "hardcoded_internal",
            "units": "compile-time",
            "meaning": "Internal Fortran solver array allocations and rootfinder tolerances",
            "default": "atompaw src/",
            "safe_bounds": "immutable",
            "status": "hardcoded",
            "reason": "Compile-time constants in AtomPAW Fortran build",
            "provenance": "data/native-engine-inventory.tsv:53",
            "patch_target": "lib/patches/atompaw/0001-nonzero-error-exits.patch",
        },
    ],
    "ape": [
        {
            "native_name": "NuclearCharge / WaveEquation / SpinMode / XCFunctionals / Orbitals",
            "alias": "zed / rel / lsd / xc / config",
            "units": "oct-input",
            "meaning": "Element Z, Schrodinger/scalar/Dirac equation, spin mode, Libxc functionals, orbital list",
            "default": "per request",
            "safe_bounds": "valid APE/Libxc blocks",
            "status": "invariant",
            "reason": "Atomic Hamiltonian, functional, and valence partition identity",
            "provenance": "lib/physics.sh:67; data/native-engine-inventory.tsv:54",
            "patch_target": "lib/patches/ape/0001-nonzero-fatal-exit.patch",
        },
        {
            "native_name": "ConvAbsDens / ConvRelEnergy / ConvAbsEnergy",
            "alias": "not_exposed",
            "units": "fraction / Ha",
            "meaning": "Additional secondary atomic SCF density/energy stopping tolerances in APE",
            "default": "APE defaults",
            "safe_bounds": "Conv* in (0,1)",
            "status": "lockable",
            "reason": "Redundant SCF tolerances superseded by ConvRelDens (searchable); MixingScheme/MixingSteps/MeshDerivMethod/MeshFiniteDiffOrder wired in Phase 5.5 2c",
            "provenance": "data/native-engine-inventory.tsv:57; ape/src/scf.F90",
            "patch_target": "none (audited_2c_kept_lockable)",
        },
        {
            "native_name": "PPTests / LogDerivativeRadius / PPOutputFileFormat",
            "alias": "not_exposed",
            "units": "diagnostic/output",
            "meaning": "Atomic transferability checks and UPF2 writer format selection",
            "default": "upf2",
            "safe_bounds": "native blocks",
            "status": "lockable",
            "reason": "Diagnostic & consumer format contract locked by pipeline",
            "provenance": "data/native-engine-inventory.tsv:59-60",
            "patch_target": "none",
        },
        {
            "native_name": "ODE stepper constants & Libxc backend limits",
            "alias": "hardcoded_internal",
            "units": "compile-time",
            "meaning": "Runge-Kutta stepping internals and Libxc compilation settings",
            "default": "ape src/",
            "safe_bounds": "immutable",
            "status": "hardcoded",
            "reason": "Compiled inside APE binary",
            "provenance": "data/native-engine-inventory.tsv:61",
            "patch_target": "lib/patches/ape/0001-nonzero-fatal-exit.patch",
        },
    ],
    "adpack": [
        {
            "native_name": "eq.type / calc.type / xc.type / AtomSpecies / occupied.electrons",
            "alias": "rel / calc / xc / element / config",
            "units": "keywords",
            "meaning": "Dirac/sdirac/sch equation, VPS/PAO mode, XC functional, Z, orbital occupations",
            "default": "per request",
            "safe_bounds": "eq.type must match shipped *_VPS.inp log.deri.R parity",
            "status": "invariant",
            "reason": "Atomic Hamiltonian and occupation identity; shipped *_VPS.inp requires dirac parity",
            "provenance": "data/native-engine-inventory.tsv:62; docs/reference/engines/adpack.md",
            "patch_target": "lib/patches/adpack/0001,0002,0003",
        },
        {
            "native_name": "SO.factor",
            "alias": "not_exposed",
            "units": "dimensionless",
            "meaning": "Spin-orbit coupling scale factor multiplier per angular channel",
            "default": "1.0",
            "safe_bounds": "0.0 .. 2.0",
            "status": "lockable",
            "reason": "Alters physical spin-orbit Hamiltonian scaling if !=1.0; kept locked at physical 1.0",
            "provenance": "data/native-engine-inventory.tsv:66; adpack.h:63",
            "patch_target": "none",
        },
        {
            "native_name": "maxL.pao / num.pao / radial.cutoff.pao / PAOsearch",
            "alias": "OpenMX PAO basis controls",
            "units": "angular / count / bohr",
            "meaning": "OpenMX numerical atomic orbital basis extent and multiplicity controls (distinct from VPS)",
            "default": "7.0 .. 11.0 bohr",
            "safe_bounds": "maxL<=4, num.pao<=22 (ASIZE5=22)",
            "status": "lockable",
            "reason": "Basis-set definition (PAO) rather than pseudopotential; evaluated separately via --pao-dir / companion",
            "provenance": "data/native-engine-inventory.tsv:67; adpack.h:18",
            "patch_target": "Phase 4 pf_consumer.py Zr7/Zr9/Zr11 PAO benchmark",
        },
        {
            "native_name": "Log_DeriF.c SCF tol (1e-5) & maxIter (500)",
            "alias": "hardcoded_internal",
            "units": "compile-time C literal",
            "meaning": "Hardcoded separable logarithmic-derivative fixed-point convergence threshold (dif_c<1.0e-5) and cap (j<500) with decaying simple mixing (0.01->1e-4)",
            "default": "1.0e-5 / 500",
            "safe_bounds": "Log_DeriF.c:275,312",
            "status": "hardcoded",
            "reason": "Compile-time literal in upstream Log_DeriF.c; triggers warnings on deep s/d states (Zr:30, Se:40, Ca:0). Isolated j<2500 rebuild proves stagnation on Zr (30->30 warnings) and computes only post-generation LogDF curves without changing VPS operators.",
            "provenance": "adpack2.2/source/Log_DeriF.c:275,312; adpack.c:137; data/native-engine-inventory.tsv:68",
            "patch_target": "algorithmic_hard_limit (verified Phase 5.5 2a/2f; upstream fix: Anderson/DIIS in Log_DeriF)",
        },
        {
            "native_name": "ASIZE1..ASIZE15 (#define bounds)",
            "alias": "hardcoded_internal",
            "units": "compile-time #define",
            "meaning": "Static array dimensions (ASIZE1=20000 radial grid, ASIZE4=15 VPS, ASIZE5=22 PAO, ASIZE9=20 history, ASIZE10=2000 SCF)",
            "default": "adpack.h:14..28",
            "safe_bounds": "adpack.h",
            "status": "hardcoded",
            "reason": "Compile-time #define static array limits guarded by runtime checks; ASIZE1=20000 verified non-saturating in Phase 5.5 2a/2f (12000 vs 19999 grid unchanged).",
            "provenance": "adpack2.2/source/adpack.h:14-28; data/native-engine-inventory.tsv:70",
            "patch_target": "lib/patches/adpack/0001-check-radial-grid-and-scf-bounds.patch (verified 2a/2f)",
        },
    ],
}

ROLE_EQUIVALENCES = {
    "channel_radius": {
        "description": "Core pseudization matching radius r_c per angular momentum channel l in {s,p,d,f}, or uniform multiplier rcut_scale",
        "controls_by_engine": {
            "ld1": "radius:s/p/d/f, rcut_scale",
            "oncvpsp": "radius:s/p/d/f, rcut_scale",
            "uspp": "radius:s/p/d/f, rcut_scale",
            "fhi98pp": "radius:s/p/d/f, rcut_scale (virtual)",
            "opium": "radius:s/p/d/f, rcut_scale",
            "gth": "radius:s/p/d/f (Gaussian r_l), rcut_scale",
            "atompaw": "radius:s/p/d/f, rcut_scale",
            "ape": "radius:s/p/d/f, rcut_scale",
            "adpack": "radius:s/p/d/f, rcut_scale",
        },
        "units": "bohr (dimensionless ratio for rcut_scale)",
        "unit_conversion": "exact 1:1 bohr; cross-engine perturbation mapped via calibrated relative ratio v_rec = v_rec_stock * (v_don / v_don_stock), clamped [0.75, 1.25]",
        "semantic_constraints": [
            "Match same valence orbital angular channel l between donor and recipient.",
            "Enforce generator-specific upper/lower bounds (e.g. AtomPAW r_c(l) <= paw.rc; ONCVPSP r_c(l) < grid.rlmax; USPP 1e-5 <= r_c < 1e4).",
            "Cross-formulation (NC <-> US/PAW) transfers exclude formulation-specific augmentation shapes unless explicitly mapped.",
        ],
    },
    "spin_j_quantum_number": {
        "description": "Relativistic theory domain and j = l +/- 1/2 spin-orbit channel alignment",
        "controls_by_engine": {
            "ld1": "rel (0/1/2), jjs column",
            "oncvpsp": "relativistic solver flavor + kappa-split projectors",
            "opium": "[Relativity] (nrl/srl)",
            "ape": "WaveEquation (schrodinger/scalar/dirac)",
            "adpack": "eq.type (sch/sdirac/dirac) + kappa SO=(0,1)",
            "uspp": "irel (nonrel/scalar only)",
            "fhi98pp": "tnrl (nonrel/scalar only)",
            "gth": "rel (nonrelativistic/relativistic scalar only)",
            "atompaw": "scalarrel (nonrel/scalar only)",
        },
        "units": "quantum number j = l +/- 1/2 (kappa = -l-1 or +l)",
        "unit_conversion": "exact spin-orbit split (full) cannot transfer with scalar-averaged/nonrel arms lacking j-resolved operators",
        "semantic_constraints": [
            "Hard domain gate: ADPACK shipped *_VPS.inp requires -r full (Dirac), making ADPACK <-> {uspp, fhi98pp, gth, atompaw} physically impossible (8 directed pairs).",
            "Within full Dirac (ld1/oncvpsp/ape/adpack), donor radii for angular channel l map onto the matched l manifold with spin-orbit parity preserved.",
        ],
    },
    "valence_partition": {
        "description": "Number of explicit valence/semicore electrons z_val and shell occupancy partition",
        "controls_by_engine": {e: "zval / occupied valence config (invariant)" for e in ("ld1", "oncvpsp", "uspp", "fhi98pp", "opium", "gth", "atompaw", "ape", "adpack")},
        "units": "electrons",
        "unit_conversion": "exact integer/float identity match",
        "semantic_constraints": [
            "Donor and recipient must represent the same z_val when comparing or transferring valence/semicore sensitivity (or block explicitly rejects valence_mismatch).",
            "Semicore promotion knobs (atompaw paw.semicore_s/p) remain LOCKED invariants during search and transfer.",
        ],
    },
    "reference_energy": {
        "description": "Scattering / unoccupied projector reference energy shift per angular channel l",
        "controls_by_engine": {
            "ld1": "native:projector.shift.{s,p,d,f} (Ry relative to stock)",
            "oncvpsp": "native:ref.energy.{s,p,d,f} (Ha absolute)",
            "fhi98pp": "native:ref.energy.{s,p,d,f} (eV unoccupied channel)",
            "atompaw": "native:paw.projector_energy (Ry/Ha native-energy), native:paw.local_energy",
            "adpack": "pseudo.NandL column 5 reference energy (Ha, manual/stock)",
        },
        "units": "Ry (ld1) | Ha (oncvpsp, adpack) | eV (fhi98pp)",
        "unit_conversion": "1 Ha = 2.0 Ry = 27.211386245988 eV; shifts mapped via Delta_E_rec = Delta_E_don * conv_factor where unoccupied channel exists",
        "semantic_constraints": [
            "Channel l must correspond to an unbound/unoccupied scattering projector in both donor and recipient (fhi98pp rejects occupied channels).",
            "Requires identical zero-reference convention (shift-to-shift or vacuum-aligned scattering energy); phase 5.5 validates explicit unit-converted shifts.",
        ],
    },
    "projector_count": {
        "description": "Number of separable Kleinman-Bylander / Vanderbilt / Blochl projectors per angular channel l",
        "controls_by_engine": {
            "oncvpsp": "native:nproj.{s,p,d,f} (1..2) + native:debl.{s,p,d,f} (Ha)",
            "adpack": "native:Blochl.projector.num (1..10)",
            "ld1": "extra_projectors (unbound nl:E rows in generation table)",
            "atompaw": "y/n unbound projector count per channel",
            "uspp": "nbeta / per-L projectors (coupled in Work/)",
        },
        "units": "integer count",
        "unit_conversion": "discrete multiplicity increase (1 -> 2 KB projectors)",
        "semantic_constraints": [
            "ONCVPSP requires nbas - ncon >= (3 if nproj==2 else 2) and <= 5.",
            "Adding projector multiplicity changes basis structure and requires debl/shift energy placement and ghost screening.",
        ],
    },
    "local_region_construction": {
        "description": "Choice of local potential channel, smoothing scheme, wavevector cutoff, and local cutoff radius",
        "controls_by_engine": {
            "ld1": "lloc (-1..3), rcloc (bohr, when lloc=-1), nc_form, which_augfun, rmatch_augfun",
            "oncvpsp": "lloc (0..4), rcloc (bohr, when lloc=4), native:dvloc0 (Ha), native:qcut.{s,p,d,f} (bohr^-1), native:ncon/nbas",
            "opium": "lloc (0..3), native:method (opt/rrkj/tm/kerker), native:opt.qcut.{s,p,d,f}, native:opt.nbasis.{s,p,d,f}",
            "ape": "lloc (0..3), native:scheme (tm/ham)",
            "fhi98pp": "native:scheme (tm/ham)",
            "adpack": "native:vps.type (BHS/TM/MBK), native:local.type (simple/polynomial), rcloc/local.cutoff, native:local.origin.ratio",
            "uspp": "rcloc (bohr), native:rinner (bohr)",
            "gth": "rcloc (Gaussian r_loc, bohr)",
            "atompaw": "native:paw.local_channel, native:paw.rc_vloc, native:paw.rc_shape, native:paw.shape",
        },
        "units": "index / enum / bohr / bohr^-1",
        "unit_conversion": "oncvpsp:qcut <-> opium:opt.qcut (1:1 bohr^-1, ratio in [0.70, 1.45]); scheme tm<->tm, ham<->ham; rcloc relative ratio in [0.75, 1.25]",
        "semantic_constraints": [
            "ONCVPSP rcloc requires lloc=4 and rcloc <= min(channel_rc).",
            "ld1 rcloc requires lloc=-1.",
            "AtomPAW requires paw.rc_vloc < paw.rc and paw.local_channel >= lmax+1 for Vanderbilt decks.",
        ],
    },
    "core_correction": {
        "description": "Nonlinear / partial core density switch and matching radius",
        "controls_by_engine": {
            "ld1": "nlcc (on/off), rcore (bohr), rho0, native:nlcc.new_core",
            "oncvpsp": "nlcc (on/off), rcore (bohr, model-core icmod>=1)",
            "ape": "nlcc (on/off), rcore (CoreCorrectionCutoff, bohr)",
            "fhi98pp": "nlcc (on/off), rcore (rnlc, bohr)",
            "uspp": "nlcc (on/off), rcore (rpcor, bohr)",
            "adpack": "nlcc (charge.pcc.calc on/off), native:pcc.ratio, native:pcc.ratio.origin",
        },
        "units": "on/off | bohr | density ratio",
        "unit_conversion": "rcore mapped proportionally via rcore_rec = rcore_don * (r_min_rec / r_min_don)",
        "semantic_constraints": [
            "Any rcore/rho0/pcc mutation requires nlcc=on (explicit conflict raises error).",
            "fhi98pp NLCC=on requires rcore > 0.",
        ],
    },
}


def build_parameter_matrix() -> list[dict]:
    p4_pc = json.loads((P4_DIR / "parameter_completeness.json").read_text(encoding="utf-8"))
    # Parse live data/physics-controls.tsv so all 13 Phase 5.5 2c newly wired parameters are included authoritatively.
    live_tsv: dict[tuple[str, str], dict] = {}
    with (ROOT / "data" / "physics-controls.tsv").open(encoding="utf-8") as fh:
        for line in fh:
            line = line.strip()
            if not line or line.startswith("#"):
                continue
            eng, key, ctype, cmin, cmax, unit, desc = line.split("\t", 6)
            live_tsv[(eng, key)] = {
                "engine": eng, "key": key, "type": ctype,
                "bounds": f"enum({cmin})" if ctype == "enum" else f"{cmin} .. {cmax}",
                "units": unit, "meaning": desc,
            }

    rows_out: list[dict] = []
    seen_pairs: set[tuple[str, str]] = set()

    for eng, blk in p4_pc["engines"].items():
        for p in blk["parameters"]:
            layer = p["layer"]
            if layer == "upstream_record":
                continue
            pname = p["parameter_name"]
            if " (CLI/search: " in pname:
                desc_part, alias_part = pname.split(" (CLI/search: ", 1)
                alias = alias_part.rstrip(")")
                native_name = f"shared:{alias}"
                meaning = p["meaning"] or desc_part
            elif " (native:" in pname:
                native_name, alias_part = pname.split(" (native:", 1)
                alias = "native:" + alias_part.rstrip(")")
                meaning = p["meaning"]
            else:
                native_name, alias, meaning = pname, pname, p["meaning"]

            status = p["status"]
            reason = p["non_searchable_reason"] or "-"
            patch_ref = p["patch_or_defect_ref"]
            # Reflect Phase 5.5 2c promotion of OPIUM native [Pcc] NLCC & rcore.
            if eng == "opium" and alias in ("nlcc", "rcore"):
                status = "searchable"
                reason = "-"
                patch_ref = "wired_in_phase5.5_2c (lib/input_builder.sh + tools/awk/native-controls.awk)"
                if alias == "nlcc":
                    meaning = "Enable or disable [Pcc] partial-core density construction in OPIUM"
                else:
                    meaning = "OPIUM [Pcc] rpcc partial-core matching cutoff radius"

            if alias.startswith("native:"):
                seen_pairs.add((eng, alias[7:]))

            rows_out.append({
                "engine": eng,
                "native_name": native_name,
                "pseudoforge_alias": alias,
                "units": p["units"],
                "meaning": meaning,
                "default": p["default"],
                "safe_bounds": p["safe_bounds"],
                "status": status,
                "non_searchable_reason": reason,
                "provenance": p["provenance"],
                "phase3_patch_or_phase6_target": patch_ref,
            })

        # Add newly wired Phase 5.5 2c live physics-controls.tsv keys for this engine.
        for (l_eng, l_key), meta in sorted(live_tsv.items()):
            if l_eng != eng or (l_eng, l_key) in seen_pairs:
                continue
            seen_pairs.add((l_eng, l_key))
            rows_out.append({
                "engine": eng,
                "native_name": l_key,
                "pseudoforge_alias": f"native:{l_key}",
                "units": meta["units"],
                "meaning": meta["meaning"],
                "default": "stock deck / PF_DEFAULTS",
                "safe_bounds": meta["bounds"],
                "status": "searchable",
                "non_searchable_reason": "-",
                "provenance": "data/physics-controls.tsv; tools/pf_engine_constraints.py; tools/awk/native-controls.awk",
                "phase3_patch_or_phase6_target": "wired_in_phase5.5_2c",
            })

        for extra in UPSTREAM_UNBUNDLED_EXTRA.get(eng, []):
            rows_out.append({
                "engine": eng,
                "native_name": extra["native_name"],
                "pseudoforge_alias": extra["alias"],
                "units": extra["units"],
                "meaning": extra["meaning"],
                "default": extra["default"],
                "safe_bounds": extra["safe_bounds"],
                "status": extra["status"],
                "non_searchable_reason": extra["reason"] if extra["status"] != "searchable" else "-",
                "provenance": extra["provenance"],
                "phase3_patch_or_phase6_target": extra["patch_target"],
            })

    tsv_path = P55_DIR / "parameter_matrix.tsv"
    fieldnames = [
        "engine", "native_name", "pseudoforge_alias", "units", "meaning",
        "default", "safe_bounds", "status", "non_searchable_reason",
        "provenance", "phase3_patch_or_phase6_target",
    ]
    with tsv_path.open("w", encoding="utf-8", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=fieldnames, delimiter="\t")
        w.writeheader()
        w.writerows(rows_out)

    # Also write machine-readable parameter_matrix_summary.json cleanly for Step 2b/2g verification.
    from collections import Counter
    by_status = dict(Counter(r["status"] for r in rows_out))
    by_engine = {}
    for eng in p4_pc["engines"]:
        sub = [r for r in rows_out if r["engine"] == eng]
        by_engine[eng] = dict(Counter(r["status"] for r in sub))
    summary = {
        "schema_version": 2,
        "status": "final_phase5_5_step_2b",
        "total_parameters": len(rows_out),
        "counts_by_status": by_status,
        "counts_by_engine": by_engine,
    }
    (P55_DIR / "parameter_matrix_summary.json").write_text(json.dumps(summary, indent=2) + "\n", encoding="utf-8")
    print(f"Wrote {tsv_path} with {len(rows_out)} authoritative rows across 9 engines: {by_status}.")
    return rows_out


def build_transfer_mapping_draft() -> None:
    d_map = json.loads((ROOT / "data" / "transfer-mappings.json").read_text(encoding="utf-8"))
    p4_map = json.loads((P4_DIR / "transfer_mapping.json").read_text(encoding="utf-8"))

    # Pair Phase 4 engine pairs with live accounting receipts (summarized per engine pair to keep draft crisp + verifiable).
    receipts_by_pair: dict[tuple[str, str], list[dict]] = {}
    for rec in p4_map.get("execution_receipts", []):
        don_eng = rec["donor"]["engine"]
        rec_eng = rec["recipient"]["engine"]
        receipts_by_pair.setdefault((don_eng, rec_eng), []).append({
            "pair": rec["pair"],
            "donor_arm": f"{rec['donor']['engine']}/{rec['donor']['family']}",
            "recipient_arm": f"{rec['recipient']['engine']}/{rec['recipient']['family']}",
            "element": rec["element"],
            "xc": rec["xc"],
            "relativity": rec["relativity"],
            "donor_control": rec["donor_control"],
            "donor_stock_value": rec["donor_stock_value"],
            "donor_perturbed_value": rec["donor_perturbed_value"],
            "recipient_control": rec["recipient_control"],
            "recipient_stock_value": rec["recipient_stock_value"],
            "recipient_mapped_value": rec["recipient_mapped_value"],
            "predicted_response": rec["predicted_response"],
            "observed_response": rec["observed_response"],
            "recipient_stock_sha256": rec["recipient_stock_sha256"],
            "recipient_mapped_sha256": rec["recipient_mapped_sha256"],
            "status": rec["status"],
        })

    draft = {
        "schema_version": 2,
        "status": "draft_phase5_5_pending_2d_execution",
        "source_registries": [
            "data/transfer-mappings.json",
            "experiments/phase4-pilots/transfer_mapping.json",
            "tools/pf_control_transfer.py",
        ],
        "unit_conversions": {
            "energy_Ha_to_Ry": 2.0,
            "energy_Ha_to_eV": 27.211386245988,
            "energy_Ry_to_eV": 13.605693122994,
            "length_bohr_to_angstrom": 0.529177210903,
        },
        "calibrated_relative_shift_rules": {
            "channel_radius_and_rcloc": "v_rec = v_rec_stock * (v_don / v_don_stock), clamped to ratio in [0.75, 1.25]",
            "nlcc_rcore": "v_rec = v_don * (r_min_rec_stock / r_min_don_stock)",
            "qcut_softness": "v_rec = v_rec_stock * (v_don / v_don_stock), clamped to ratio in [0.70, 1.45]",
            "reference_energy_shift": "Delta_E_rec = Delta_E_don * unit_factor (Ha <-> Ry <-> eV) for matched unoccupied angular channel l",
            "projector_count": "discrete multiplicity parity (1 <-> 2 projectors) gated by nbas/ncon and ghost checks",
        },
        "physical_role_equivalences": ROLE_EQUIVALENCES,
        "engine_pairs_total": d_map["engine_pairs_total"],
        "engine_pairs_eligible": d_map["engine_pairs_eligible"],
        "arm_pairs_total": d_map["arm_pairs_total"],
        "arm_pairs_eligible": d_map["arm_pairs_eligible"],
        "engine_pairs": [],
    }

    for ep in d_map["engine_pairs"]:
        de, re_ = ep["donor_engine"], ep["recipient_engine"]
        extended_roles = list(ep.get("mapped_roles", []))
        if ep["eligible"]:
            extended_roles.append("zval == zval (valence_partition invariance)")
            if de in ("ld1", "oncvpsp", "ape", "adpack") and re_ in ("ld1", "oncvpsp", "ape", "adpack"):
                extended_roles.append("spin/j relativity parity (full Dirac j=l+/-1/2 vs scalar)")
            if de in ("ld1", "oncvpsp", "fhi98pp", "atompaw") and re_ in ("ld1", "oncvpsp", "fhi98pp", "atompaw"):
                extended_roles.append("reference_energy shift (Ha <-> Ry <-> eV)")
            if de in ("oncvpsp", "adpack", "ld1", "atompaw") and re_ in ("oncvpsp", "adpack", "ld1", "atompaw"):
                extended_roles.append("projector_count parity (nproj / Blochl.projector.num / unbound states)")
        draft["engine_pairs"].append({
            **ep,
            "extended_role_matrix": extended_roles,
            "phase4_empirical_receipts": receipts_by_pair.get((de, re_), []),
            "phase5_5_live_transfer_status": "queued_for_step_2d_execution" if ep["eligible"] else "physically_impossible_documented",
        })

    out_path = P55_DIR / "transfer_mapping.json"
    out_path.write_text(json.dumps(draft, indent=2) + "\n", encoding="utf-8")
    print(f"Wrote {out_path} ({len(draft['engine_pairs'])} engine pairs, 7 physical role domains).")


def main() -> int:
    P55_DIR.mkdir(parents=True, exist_ok=True)
    build_parameter_matrix()
    tpath = P55_DIR / "transfer_mapping.json"
    if not tpath.is_file() or json.loads(tpath.read_text(encoding="utf-8")).get("status") != "verified_phase5_5":
        build_transfer_mapping_draft()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
