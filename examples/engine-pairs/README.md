# Matched native engine trials

Run from the repository root to use the installed engine paths in the
PseudoForge configuration:

```sh
work=$(mktemp -d)
python3 examples/engine-pairs/run.py -o "$work/native" --jobs 3
```

The run attempts a baseline and two controlled variants per generator. Each
arm preserves its starting element, profile, functional, relativity and format.
GTH uses an 80-cycle refit for all three trials. Its weight changes alter the
fit objective, so use unweighted residuals or a common material test to
compare candidates. ADPACK records its native integrated logarithmic-derivative
error for He using the same energy window. For fhi98PP it reports the RMS
difference between arctangents of the all-electron and separable logarithmic
derivatives, modulo pi, over −0.5 to 0.5 Ha at the same diagnostic radius.
This describes the atomic boundary condition for the evaluated channel.
The native report retains the
binary and output digests, generation status and engine-specific diagnostics.
A generation error remains visible even when another trial in the arm works.
Elapsed generation times from parallel arms are descriptive.

## Compare compiled source variants

Use the same pinned source tree, dependencies and patches in each build.
Set `PF_BUILD_ISOLATED=1` and `PF_BUILD_OPT_LEVEL=2` or `3` and give
each build a separate `PF_RC` with its own `ENGINE_DIR`. The compiler
setting is rejected for ordinary installations. ONCVPSP disables fast
math for both comparison levels. Other build arguments and floating-point
settings must match within each pair. Save the build logs and dependency
versions with the benchmark.

```sh
python3 examples/engine-pairs/source_panel.py -o "$work/source-pairs" \
  --pair oncvpsp /path/to/o2/oncvpsp.x /path/to/o3/oncvpsp.x \
  --pair opium /path/to/o2/opium /path/to/o3/opium \
  --pw /absolute/path/to/pw.x
```

Repeat `--pair` for any of the nine generators. This example uses one fixed
recipe per generator. It supplies the same ghost-free local channel to
both APE binaries and the same eight fit cycles to both GTH binaries. It
keeps executable and companion fingerprints, both native input manifests
and both generated potentials. Optional QE calculations assess the
30–75 Ry deformation-energy cutoff error. Byte differences alone do not
identify a physical change. A single elapsed time per pair is descriptive.

## Reproduce the OPIUM potassium convergence case

The supplied scalar-PBE deck puts nine electrons in the valence region.
Build OPIUM twice at `-O2` and generate from the same deck with both
executables. The second build changes the potential-mixing coefficient
inside the pseudoatom SCF solver.

```bash
run_dir=$(mktemp -d)
for variant in stock damped; do
    printf 'ENGINE_DIR=%q\n' "$run_dir/$variant-engine" > "$run_dir/$variant.rc"
    coefficient=
    [ "$variant" = stock ] || coefficient=0.45
    PF_RC="$run_dir/$variant.rc" PF_BUILD_ISOLATED=1 PF_BUILD_OPT_LEVEL=2 \
        PF_OPIUM_PSEUDO_MIXING="$coefficient" ./pseudoforge engines build opium
    PF_RC="$run_dir/$variant.rc" ./pseudoforge generate --engine opium \
        --family nc --profile pseudoforge-auto --xc pbe --rel scalar \
        --elements K --formats upf --no-autofix \
        --params examples/engine-pairs/opium-k -o "$run_dir/$variant" || \
        printf '%s generation failed. See its atomic log.\n' "$variant"
done
```

The stock run exhausts its atomic SCF procedure. The 0.45 build completes
the atomic run and clears OPIUM's native ghost check. PseudoForge rejects
the exported operator because its local Coulomb tail corresponds to
charge 8 and the UPF header declares charge 9. A direct QE development
run on the archived operator found a 12.632 eV/atom compression-energy
error for BCC potassium. The scalar-PBE silicon control produced the
same UPF data with both builds.

The `opium-k-ionic/opt` and `opium-k-ionic/tm` directories provide
two alternative native inputs. Each uses an ionized atomic reference
with the \(4s\) occupation set to zero while retaining the same frozen
core and nine-electron output. Pass the chosen directory to `--params`
in the generation command above. Each deck reproduces its UPF data
under both stock and 0.45 mixing. Both passed the scalar-PBE QE BCC,
FCC and simple-cubic compression protocol, with final audit errors of
0.382 and 1.218 meV/atom for OPT and TM.

## Evaluate compatible silicon UPFs

Prepare the Si EOS input as described in the sibling `design-si-eos` example.
For example, use the pinned unary reference with `--k-mesh 8 --convergence-mesh 12`.
Once the native trial report exists:

```sh
python3 examples/engine-pairs/evaluate_qe.py "$work/native/report.json" \
  "$work/si/oncv-nc-default.json" --pw /absolute/path/to/pw.x -o "$work/qe"
```

The evaluator filters for scalar-PBE Si UPFs. It selects a tuned candidate
using training error among numerically stable, feasible variants, then checks
the locked candidate and feasible baseline on the other Si diamond volumes.
The reference is the fitted all-electron EOS. The split is by volume within
one family. These runs measure neither force and stress transferability nor
the minimum converged production cutoff.

## Check GTH with CP2K

Use CP2K's own `BASIS_MOLOPT_UZH` file. Each fitted GTH block is copied exactly
and identified by its checksum. The default ladder increases the plane-wave
grid cutoff, relative cutoff, Gaussian basis and k mesh in separate steps.

```sh
python3 examples/engine-pairs/evaluate_cp2k.py "$work/native/report.json" \
  "$work/si/oncv-nc-default.json" --cp2k /absolute/path/to/cp2k \
  --basis /absolute/path/to/BASIS_MOLOPT_UZH --smoke -o "$work/cp2k"
```

The smoke mode runs only the first level. The default run reports the whole
ladder on the training volumes. With `--select` in place of `--smoke`,
the evaluator checks the reference limits and signed numerical drift,
locks the best feasible training candidate, then evaluates the locked
candidate on the other volumes. It uses the protocol's declared
`tolerance_fraction` with the CP2K basis and grid ladder. The CP2K grid cutoff
and QE wavefunction cutoff describe different numerical settings.
Use `--jobs`, `--threads` and `--timeout` to fit the available CPU and memory.

For a fixed-potential diagnostic, repeat `--level BASIS CUTOFF_RY REL_CUTOFF_RY K`
to specify the CP2K levels. Compare two values of one setting at a time.
A shell launcher can be supplied as the executable, with `--solver-binary`
recording the digest of the CP2K binary it invokes.

### Replay the same scalar GTH potential with plane waves

The distributed Si GTH-PBE-q4 blocks for CP2K and ABINIT encode the same
scalar local coefficients and nonlocal matrices. The ABINIT format includes
spin–orbit coefficients and an extra zero-coupled p projector. The replay
checks exact scalar coefficients before running ABINIT with `nspinor 1`. It
uses the same Si diamond training cells and the Monkhorst–Pack mesh convention
from the CP2K run. Compare signed deformation energies in meV/atom at matching
meshes after independently checking the two consumers' numerical settings.

```sh
python3 examples/engine-pairs/evaluate_gth_abinit.py "$work/si/oncv-nc-default.json" \
  --abinit /path/to/abinit --level 30 3 --level 45 3 --level 45 4 \
  --level 45 6 --level 55 8 -o "$work/gth-plane-wave"
```

To replay a scalar Si PBE q4 GTH refit, use `--from-cp2k` with
`--cp2k-potential /path/to/refit.gth`. The evaluator writes an ABINIT format
10 file and reparses its local coefficients and projector matrices before
running ABINIT. The serialized spin–orbit matrices are zero. Choose
`--split test` after locking a candidate on training data.

## Check fhi98PP CPI records with ABINIT

```sh
python3 examples/engine-pairs/evaluate_abinit.py "$work/native/report.json" \
  --abinit /absolute/path/to/abinit -o "$work/abinit"
```

The replay writes the [ABINIT format-6 header](https://docs.abinit.org/developers/psp6_info/)
for the scalar Si/PW panel, with the highest constructed channel local. It
appends the CPI radial records byte for byte and requires the tested layout
without nonlinear core charge. It compares the energy difference for two Si
diamond volumes. The ladder first raises the cutoff from 30 to 45 Ha at
the same mesh, then checks meshes up to 10³ at 45 Ha. The report retains
both CPI and PSP6 checksums. There is no independent PW92 reference in this
replay. A separate `--reference /path/to/oncv-nc-default.json` run accepts a
scalar-PBE CPI catalog and compares to the archived ACWF Si diamond reference.
For that catalog, copy the vendor TM and Hamann Si decks and change their
native XC code from 8 (PW92) to 6 (PBE). Generate both with `-x pbe`,
`--params` and `--format cpi`. Declare the TM artifact as `default` and retain
both source-deck hashes. The same PBE Hamiltonian is used in ABINIT for both
trials. Training and validation use different volumes of the same family.

## Check ADPACK VPS files with OpenMX

```sh
python3 examples/engine-pairs/evaluate_openmx.py "$work/native/report.json" \
  --openmx /absolute/path/to/openmx --pao-dir /path/to/DFT_DATA19/PAO -o "$work/openmx"
```

The OpenMX test loads the three generated He VPS files and uses the same
He8.0 basis at two integration cutoffs, then repeats with He10.0. It records
the original VPS and basis checksums, SCF outcome and isolated-atom energies.
Use the output to compare numerical sensitivity and verify native consumption.
To calculate He₂ deformation energies, run with `--dimer --trials default grid14000`
using a Python environment with PySCF. The 3 Å geometry anchors the comparison
at 1.5 and 2.25 Å. The report compares the scalar VPS result with an all-electron
spin-free X2C PZ-LDA reference, includes the nonrelativistic sensitivity, and
tests whether the improvement exceeds the observed basis and integration
drift. This He₂ case measures one bonding environment.

For a separate Ne₂ check, prepare the published eight-valence Ne deck and its
radial-grid variants with `run.py --engine adpack --adpack-element Ne`.
Pass that catalog to the OpenMX evaluator with `--element Ne --dimer`.
The four OpenMX levels use the Ne9.0 and Ne11.0 PAOs and a fixed set of
neon dimer separations. The PySCF reference uses scalar, spin-free X2C
at the same PZ-LDA functional.

## Compare equal-size panels on independent silicon families

Use the unary and oxide data paths from the sibling Si EOS example and provide
one scalar-PBE oxygen UPF held fixed across every arm.

```sh
python3 examples/design-si-eos/make_si_oxide_protocol.py \
  "$work/reference.json" "$work/oxides.json" "$work/O.UPF" -o "$work/si-oxides"
python3 examples/engine-pairs/compare_qe_panels.py "$work/si-oxides/protocol.json" \
  "$work/panels.json" --pw /absolute/path/to/pw.x -o "$work/si-comparison"
```

The manifest has a `baseline` candidate ID, a `panels` object mapping names
to equal-length alternative ID lists, and a `candidates` object mapping IDs
to records with `file`, `sha256`, `engine`, `family` and `provenance`. Paths
are relative to the manifest or absolute. Each panel gets the same number
of candidates and the same QE settings. The report records elapsed training
time separately. Pre-generation effort can differ by method.

The silicon example trains on diamond and records the selection lock before
testing rocksalt SiO and fluorite SiO₂. `--replay-fixed` additionally measures
every predeclared challenger in singleton panels on the held-out cases.
Ineligible challengers keep their diagnostic results and remain excluded from
the verified comparisons.

### Diagnose numerical drift with a frozen UPF

Use `evaluate_qe_convergence.py` to test a fixed potential on one protocol
split. The study JSON maps IDs to `settings` and names the settings and
changed fields for each comparison. The runner saves exact UPFs, templates
and solver digests, and compares signed energy differences, forces or stress
against the protocol's numerical tolerance. The raw `assessments` report
reference errors separately. A numerical pass applies to the fixed input
and the tested range.

```json
{
  "settings": {
    "base": {"ecutwfc": 105, "ecutrho": 840, "k_mesh": [12, 12, 12]},
    "mesh14": {"ecutwfc": 105, "ecutrho": 840, "k_mesh": [14, 14, 14]}
  },
  "comparisons": {
    "mesh": {"from": "base", "to": "mesh14", "changed": ["k_mesh"]}
  }
}
```

```sh
python3 examples/engine-pairs/evaluate_qe_convergence.py "$work/si-oxides/protocol.json" \
  "$work/study.json" --upf "$work/Si.UPF" --upf-sha256 "$si_sha256" \
  --pw /absolute/path/to/pw.x --split test -o "$work/si-numerical"
```

An explicit `degauss` or `conv_thr` field must appear in every setting
if used in the study. The protocol inputs must declare the corresponding
assignments, and `degauss` requires smearing occupations. Exit status 2
indicates that a comparison exceeded its allowed drift or an SCF failed.

## Measure a Ti/O interaction

After running the Ti example with grouped oxide cases, supply the default and
modified UPFs for each species. Keep the same diagnostic settings in all four
runs.

```sh
python3 examples/engine-pairs/swap_qe.py "$work/ti-protocols/oncv-nc-default.json" \
  --ti-default "$work/Ti-baseline.UPF" --ti-tuned "$work/Ti-tuned.UPF" \
  --o-default "$work/O-baseline.UPF" --o-tuned "$work/O-tuned.UPF" \
  --pw /absolute/path/to/pw.x --jobs 4 -o "$work/ti-o-swaps"
```

The interaction is the signed relative energy of the combined swap minus
the two individual swaps plus the baseline. It is reported at the tightest
settings when all four runs meet the declared numerical stability criterion.
This experiment diagnoses already examined materials. A joint search must
choose the pair on separate training structures before evaluating a fresh
material family.

## Screen a wider parameter panel

Use `run.py --extended` to add physically specific candidates such as
ONCV projector energy and residual kinetic-energy cutoff changes, additional
matching-radius choices, GTH fit weights, and ADPACK radial grid sizes. Each
generator has its own starting profile and supported controls. Run all nine
or repeat `--engine ENGINE` to select a subset.

Pass `--screen 4 40 2` to `evaluate_qe.py` to rank alternatives on the
training volumes at a 4×4×4 k mesh and 40 Ry. The baseline and best two
screened alternatives then run the protocol's full convergence ladder.
The evaluator records both stages. The tight training score determines the
locked candidate for the same-family test volumes.

The paired result reports a percentage only when the locked candidate passes
the reference and numerical checks and decreases the test error by more than
the sum of the two observed ladder drifts. The baseline may exceed the
accuracy target if its measured error is numerically stable. An absent
baseline, a failed candidate, or a difference within the observed drift has
its own outcome and leaves the improvement percentage unset.

The native report also records a paired atomic screen for fhi98PP and
ADPACK. The fhi98PP screen uses the worst channel RMS phase discrepancy
at matched diagnostic radii, energy windows and sample counts. ADPACK uses
the maximum integrated logarithmic-derivative error at matched channel
counts and requires converged native diagnostics. These quantities
describe the reference atom and are evaluated separately from solid-state
or molecular accuracy.
