# Paired numerical resolution pilot

This calibration pilot compares a diagonal cutoff and mesh refinement with
a crossed refinement. It uses four newly generated SG15 ONCVPSP potentials
(stock and channel/local radii scaled by 0.97 for each of Li and Mg).
The calculations use scalar PBE with 3 and 10 valence electrons, fixed by
element, and QE finite smearing of 0.0045 Ry. Each test measures the
compressed-minus-equilibrium energy at 0.94 and 1.00 times the ACWF average
equilibrium volume. BCC and FCC supply two relative energies per block.
The SC templates are present to satisfy the existing design protocol
reader. The convergence runner executes only BCC and FCC cases.

This is a within-ONCV method development panel. Earlier PseudoForge work
already used Mg BCC with a different formulation. Li and Mg from this
pilot belong to calibration from here on.

| Level | Wavefunction and density cutoff (Ry) | k mesh |
| --- | --- | --- |
| Low | 60, 480 | 12³ |
| Cutoff | 90, 720 | 12³ |
| Mesh | 60, 480 | 20³ |
| Crossed | 90, 720 | 20³ |
| Audit | 110, 880 | 28³ |
| Guard | 120, 960 | 36³ |

## Decision and cost

The three methods share the same rule and differ in which numerical
transitions they see. The diagonal checks Low → Crossed. The crossed
method checks both Low → Cutoff → Crossed and Low → Mesh → Crossed. The
audit uses only Audit → Guard. The latter two levels are withheld from the
coarse decisions. A calculation failure leaves the affected decision
unresolved.

For a signed relative energy, use the maximum, over the method's
paths, of the sum of the absolute changes along each path. A diagonal
may miss opposite-signed changes along different axes. The crossed
quantity captures their observed magnitudes and includes the two-axis
interaction through the two paths. Its scope is the observed variation
over the tested settings. This pilot keeps charge-density and wavefunction
cutoffs linked and keeps the smearing and mesh offset fixed.

Both stock and candidate must pass the 1 meV/atom numerical gate to
make a positive selection. Qualification at the final level requires
a worst absolute residual plus the corresponding path variation of at
most 5 meV/atom, across phases and both all-electron reference codes
plus their average. For each reference method the improvement is the
stock worst-phase absolute error minus the new worst-phase absolute
error at the same setting. The final improvement must remain positive
after subtracting its observed path variation, for each reference
method. The stock can be retained if it qualifies and the challenger
has no resolved gain.

The SCF-time columns sum the measured subprocess durations at the
levels available to each decision. They include both potentials and
both phases and describe the cost of these fixed diagnostic designs.
[ACWF reference data](https://archive.materialscloud.org/records/yf0rj-w3r97)

## Reproduce

Run from the repository root with Python 3, Bash, Linux CPU affinity,
ONCVPSP and Quantum ESPRESSO. Use a launcher that executes the declared
QE binary, with one rank and no affinity override. Assign distinct
available physical cores for a parallel run. A CPU list with one available
logical ID runs the four variants serially.

```bash
work=$(mktemp -d)
revision=83837daf4532b3bfdc03bceaa28a649d698f62d2
reference_url=https://raw.githubusercontent.com/aiidateam/acwf-verification-scripts/$revision/acwf_paper_plots/code-data
mkdir "$work/references"
for source in AE-average fleur wien2k-dk_0.06; do
  name="results-unaries-verification-PBE-v1-$source.json"
  curl --fail --location "$reference_url/$name" -o "$work/references/$name"
done
python3 experiments/paired-resolution/prepare.py "$work/references" "$work/frozen"
python3 experiments/paired-resolution/run.py "$work" \
  --pw /path/to/pw-launcher --binary /path/to/pw.x \
  --oncv /path/to/oncvpsp.x --cpus 0
python3 experiments/paired-resolution/score.py "$work" > "$work/replayed.json"
python3 tests/test_paired_resolution.py
```

The run script checks the frozen files before generation. Replay verifies
the locked study and UPFs, reconstructs the expected rendered SCF decks
and recomputes relative energies from the raw QE logs. The runner
records failures. Replaying an existing result needs neither a solver
nor a new reference download.

### Recover a solver timeout

Keep the first attempt. For a variant with a recorded timeout, use the
same QE executable and a launcher for the available CPU allocation. This
example uses two MPI ranks and two k-point pools on distinct cores.

```bash
taskset -c 0,2 python3 experiments/paired-resolution/retry.py "$work" Li stock \
  --pw /path/to/pw-two-pools-launcher --binary /path/to/pw.x --timeout 900
python3 experiments/paired-resolution/score.py "$work" --use-recovery \
  > "$work/replayed-with-recovery.json"
```

The recovery report records the launcher, affinity, reused cases and
repeated SCFs. A larger allocation can use `--lanes 0,8 2,10` after pinning
the script to the union of those cores. Each lane runs a distinct group of
cases and preserves its generated launcher. Replay retains the original
result and calculates a second decision. It accepts the recovered settings
when the two signed relative energies on the Low level reproduce within
0.01 meV/atom. The paired physical input decks and potential digests are
verified in both runs.

See the [research plan](RESEARCH-PLAN.md) for prospective endpoints,
literature comparators and the criterion for a CPC submission.

## Measured calibration outcome

The 24 setting and potential combinations each supplied four converged
volume calculations, for 96 unique SCFs. Six initial attempts hit the
single-rank timeout. Their original logs were retained. The final replay
also included 16 successful repeated Low calculations. Each repeated
relative energy matched at the precision printed by QE.

| Element | Diagonal and crossed decisions | Finest stock error | Finest scaled-radius error | Paired gain |
| --- | --- | --- | --- | --- |
| Li | Retain stock | 0.155395 | 0.150769 | 0.004626 |
| Mg | Advance the challenger | 0.768521 | 0.707839 | 0.060681 |

Values are in meV/atom and use the worst phase residual against the
all-electron mean EOS. On the two finest settings, the measured paired
gain exceeded the observed gain variation for both elements. The
magnitudes are small. Diagonal and crossed selected the same outcomes
while the crossed evaluations cost more. These cases establish neither
a cost advantage for crossing nor transfer to a different chemical domain.
