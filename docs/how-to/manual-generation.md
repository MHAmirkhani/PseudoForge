# Prepare, edit and generate with any engine

All nine adapters can prepare complete native inputs, adopt them with
`--params`, and execute from a separate project. This is the expert path for
reference configurations, semicore partitions, occupations, projector bases,
and coupled settings that cannot be expressed by a single common flag.

## What your choices control

- Typed options such as `--channel-rc` and `--engine-option` update the
  selected recipe in its native units. Review the resulting deck with
  `generate --dry-run`.
- Full deck edits become the input for the follow-up `generate --params`
  command. PseudoForge prepares a working copy and handles runtime filenames,
  metadata and adapter validation. Keep an explicit XC or relativity change
  consistent with the command as well as all coupled native records.
- Failure recovery may change the physics for supported engines. The command
  printed by `prepare` disables it. The TUI does the same when you adopt a
  directory in Advanced settings. When writing a CLI command yourself, include
  `--no-autofix` to request this behavior.
- Use [reference design](reference-design.md) when you want candidate settings
  to be searched against explicit material references. A normal or manual
  generation run checks the chosen deck and creates the requested output.

## One workflow

```bash
pseudoforge physics atompaw
pseudoforge prepare -e Si -t paw -p atompaw --engine atompaw -x pbe \
  --rcut-scale 1.02 --engine-option paw.shape=Besselshape -o ./si-inputs
# Edit the files under ./si-inputs/inputs, then:
pseudoforge generate -e Si -t paw -p atompaw --engine atompaw -x pbe \
  --params ./si-inputs/inputs --no-autofix -o ./si-result
cd si-result
sha256sum -c inputs.sha256
```

`prepare` requires a new or empty directory and runs no atomic generator.
Its inputs already include requested overrides. Its printed follow-up command
clears those overrides, adopts the snapshot, and disables automatic physics
changes. Repeating a global scale on the imported input would scale it again.
The printed command targets a sibling result project. Choose another distinct
output directory when you need to retain results from multiple edits.
Resuming an existing manual project checks the input and generation
settings fingerprint. A changed deck needs its own project or an explicit
`--no-resume` run.
Source and output input directories must not overlap. Ordinary generation also
writes `inputs.sha256` for retained native files. Successful APE/ADPACK retries
retain both requested and executed input versions, so both are hashed.

The terminal advanced menu offers **Prepare / edit complete native inputs**,
**Use an existing native-input directory**, and **Native physics controls and
units**. The editor comes from `VISUAL` or `EDITOR` (default `vi`); editor text
is not evaluated as a shell program. The web Customize page exposes typed
controls and produces both preparation and import commands. Files stay on your
computer; the public API does not execute generators.

The common XC and relativity choices remain part of the specification. Native
headers must agree with them: adapters retarget supported standalone fields or
refuse mismatches. For example, changing ADPACK's solver also requires changing
its coupled logarithmic-derivative table. A supplied input can use a physical
mode different from a library's published default, provided the adapter and
native input actually support it. Merely renaming the output is insufficient.

## Native files and physical choices

`El` means the selected element. The names below are emitted by preparation;
legacy element-named library inputs remain accepted where previously supported.

| Engine | Editable files | Important native physics |
| --- | --- | --- |
| ld1 | `El.*.in` (or `El.in`) | Reference configuration, frozen core/semicore, charge, occupations, NC/US/PAW construction, augmentation, local potential and wavefunction/projector cards |
| ONCVPSP | `El.dat` | Core/valence counts and matching state list; channel radii/reference energies; continuity and optimization basis; kinetic optimization; projector number/separation; local potential; model core charge; unfitted test configurations |
| USPP | `El.ae.adat`, `El.ps.adat` | Paired AE/PS occupations and state counts, beta projectors, local potential, partial core and augmentation-charge radii, SCF and construction settings |
| fhi98PP | `El.ini`, `El.fort20` | Core/valence partition, orbital occupations, XC code, pseudocore radius, TM/Hamann construction, optional channel radii/energies, scalar/nonrel solver and explicit spin occupations |
| OPIUM | `el.param` | `[Atom]` states, `[Pseudo]` valence radii/method, `[Optinfo]`, native local/core sections, XC/relativity and independent `[Configs]` |
| GTH fit | `El.gth-inputs/atom/atom.dat`, `psp_XC/{psp.par,FITPAR,weights.par}` | Atomic references/confinement/grid, analytic Gaussian parameters, which parameters may vary, and fitting weights |
| GTH coefficients | `El.gth-source` (or `El.gth`) | Direct analytic coefficient input; copying this file performs no fitting |
| AtomPAW | `El.atompaw.input` | Reference states and c/v markers, PAW/shape/local radii, additional projector states/energies, pseudization and compensation-charge shape |
| APE | `El.inp.ape` | Explicit orbital/core blocks and XC pair, wave equation, component radii/method, local channel, core correction, and numerical tolerances |
| ADPACK | `El.adpack.inp` (or `El_VPS.inp`) | Occupation and valence counts, solver and coupled tables, radial grid, SCF, pseudization channels, local potential, projectors, partial core and ghost search |

USPP uses **fixed-width Fortran records**: integers occupy five columns and many
radii ten columns. Preserve those widths when editing state counts or complete
records. Typed controls preserve them automatically. Counts and their dependent
tables must agree in every generator; changing `nval` or `lmax` alone is unsafe.
In AtomPAW the c/v markers, extra-state prompts and matching-radius counts are
coupled. The typed radius adapter checks the prepared VANDERBILT layout; other
native constructions can be edited in the complete input instead.

## Shared controls, native meanings

`pseudoforge physics ENGINE` is the live catalogue; use
`pseudoforge design --safe-controls --engines ENGINE` to list only the
searchable/lockable subset eligible for reference-constrained search. Native
`KEY=VALUE` settings are repeated with `--engine-option`; unknown, duplicate,
nonfinite and out-of-range values are refused. Their schema and units come from
`data/physics-controls.tsv` and are also returned by `GET /api/engines`. A
requested channel must exist. Phase 5.5 also added native `[Pcc]` NLCC support
for OPIUM and fixed `4f10.5` fixed-width card parsing for `nang=4` USPP decks.
Native-energy/tolerance conventions are explicitly labelled; those numbers are
not treated as a common cross-engine accuracy measure.

The same command lists the native record inventory for the engine, including
solver settings, pseudization records, validation-only inputs and build
constants. The inventory is maintained in `data/native-engine-inventory.tsv`
and exposed as `native_inventory` by the engine API. The `native_options`
array lists fields that accept typed `--engine-option` overrides. Complete
native inputs remain the edit route for coupled records such as occupations,
projector tables, and method-specific blocks.

The inventory follows the parser or input documentation for each supported
implementation. Quantum ESPRESSO uses `ld1_readin.f90`.
[Quantum ESPRESSO ld1.x input documentation](https://www.quantum-espresso.org/Doc/INPUT_LD1.html).
The other entry points are ONCVPSP's
`input_text_m.f90`, USPP's `rwsubs.f`, fhi98PP's `fhipp.f`, OPIUM's
`parameter.c`, GTH's `atom.f` and `pseudo.f`, AtomPAW's
`input_dataset_mod.F90`, APE's `doc/input.md`, and ADPACK's
`readfile.c`. An option can require a particular layout or solver version.

| Engine | Mapped controls beyond the complete native input |
| --- | --- |
| ld1 | Reference configuration, radii, partial-core method, augmentation, grid, SCF and projector controls |
| ONCVPSP | Matching and local radii, NLCC, channel reference energy, optimizer basis and projectors, local shift and output mesh |
| USPP | Matching, local, partial-core and augmentation radii, NLCC, damping, SCF tolerances and iteration limit in both stages |
| fhi98PP | Explicit channel radii and unoccupied-channel energies, partial core, explicit spin occupations and TM/Hamann method |
| OPIUM | Global and per-channel radii, construction method, optimization wavevector and basis size, SCF tolerances |
| GTH | Gaussian radii, atomic grid and radii, fitting weights and free/fixed radius masks during refitting |
| AtomPAW | Configuration, semicore promotion, independent PAW/shape/local/core radii, channel matching radii, local and additional projector energies |
| APE | Configuration, component radii and method, local channel, core correction, mesh, SCF mixing and tolerances |
| ADPACK | Matching and local radii, partial core, SCF mixing, solve and output grids, construction, projectors and ghost search |

`--rcut-scale` cannot scale fhi98PP's implicit, internally computed default
radii. Set explicit `--channel-rc` values instead. GTH Gaussian widths are not
the same physical quantity as NC matching radii. Explicit GTH radii are fixed
in `FITPAR` unless the user explicitly frees them. Atomic `rcov/rprb` changes
update both atomic and fitting inputs. Custom GTH runs currently deliver the
GTH/CP2K representation: published CPMD/ABINIT variants are not substituted for
newly fitted coefficients. A second projector is required for an ONCVPSP
projector separation, and partial-core ratios require enabled core correction.
ONCVPSP basis size is checked against continuity order and projector count.
AtomPAW accepts `--engine-option paw.semicore_s=on` and
`--engine-option paw.semicore_p=on` to promote the outermost occupied core
shell in the selected channel. For Ti these are 3s and 3p. This adjusts the
occupation records, core/valence markers and projector layout together.
If a native deck is supplied, edit those records in the deck.
ADPACK 2.2 grid and SCF array limits are enforced, including for supplied
inputs; its upstream grid-limit check compares the wrong variable.
Imported coefficient blocks need an explicit matching `GTH-XC` header and use
the scalar table convention; a nonrelativistic construction requires fitting
from an explicit nonrelativistic atomic input. A coefficient block alone does
not identify the atomic solver that produced it. Typed native overrides add
a `-phys` checksum tag to generated names; imported files retain supplied-input
provenance and their archived checksums.

### Build-only settings

Some controls are compiled into the solver. For example the OPIUM 4.1.0
iteration limit is shared by C and Fortran code. To test a different limit
against the installed binary using the same input, rebuild an isolated variant:

```bash
PF_OPIUM_MAXIT=4500 pseudoforge design --target Si --native-screen \
  --families nc --engines opium --rebuild-variant opium --max-trials 2 \
  --budget-core-hours 0.2 -o ./opium-iterations
```

The comparison keeps the source copy and build log in the run directory.
Compiled array capacities and physical definitions are recorded separately
from search parameters.

## What a successful run establishes

The native generator can reject a well-formed parameter choice: matching
conditions, root finding, overlap positivity and ghost checks impose additional
physical constraints. Such failures are retained, not replaced by another
recipe under the requested name. ADPACK and APE respect `--no-autofix`; detected
bound ghosts are rejected before delivery. A nonconverged ghost search does
not establish absence of ghosts. Numerical accuracy and transferability still
require independent checks for the intended material and property.
