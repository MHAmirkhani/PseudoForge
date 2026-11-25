# Molecular pseudopotential qualification study

The study compares native norm-conserving ONCVPSP and Quantum ESPRESSO
`ld1.x` potentials under matched PBE, scalar relativity and valence.
The targets are signed deformation energies and Cartesian forces for
neutral closed-shell molecular single points. Force references come from
analytic all-electron PySCF gradients on the same geometries. The two
physical observables share the same Hamiltonian and are independently
computed. Bond lengths identify reproducible nominal geometries.
PBE references give the comparison targets.

## Why these materials

Published ACWF fits provide solid-state screening information. The
discovery tool reconstructs signed energies at 94% and 100% of the
same all-electron equilibrium volume. It records deviations for QE
with SSSP and PseudoDojo, ABINIT with PseudoDojo, FLEUR and WIEN2k wherever
available. A small deviation in that dataset is evidence for the named
prototype and settings. This campaign uses fresh molecular deformation
panels, where a Gamma-only numerical screen removes the Brillouin-zone
integration variable and permits comparison with isolated all-electron
forces. [ACWF data](https://archive.materialscloud.org/records/yf0rj-w3r97)
[GBRV benchmark](https://arxiv.org/abs/1305.5973)
[SSSP design](https://www.nature.com/articles/s41524-018-0127-2)

| Target | Training | Evaluation | Bonding sampled |
| --- | --- | --- | --- |
| B | BH | BF, BCl | H and halogen bonds |
| N | N₂ | PN, N₂O | Homonuclear multiple bond, nitride, polar oxide |
| F | HF | F₂, ClF | Polar hydride, homonuclear and heteronuclear halogens |
| P | P₂ | PH₃, PF₃ | Homonuclear bond and two trigonal-pyramidal environments |
| S | CS | SiS, H₂S | Chalcogenide diatomics and bent hydride |
| Cl | HCl | Cl₂, AlCl | Covalent and polar chloride environments |
| O | CO | SiO, H₂O | Molecular oxides and bent hydride |

Diatomic spectroscopy motivates the approximated geometries. BCl also
samples bonding relevant to BClₓ fragments in surface chemistry. This
is an isolated-molecule qualification, with no surface reactions or bulk
properties inferred from it. Fixed partner UPFs are the same for all
arms within each block. Shared partners and chemically similar blocks can
correlate errors across blocks. [NIST diatomics](https://www.nist.gov/pml/diatomic-spectral-database)
[BClₓ surface study](https://doi.org/10.1021/acs.jpcc.5c07066)
[External molecular benchmark](https://doi.org/10.1039/D6CP00528D)

The starting wide-cell feasibility run was discontinued before tuning.
The offered Be and Na profiles had unmatched valence. A stock training
pair on the larger cells also took too large a share of the original
432-second budget. The compact design uses smaller molecules and cells
and gives each policy 900 seconds on one logical CPU with at most
three trials. The attempted common PseudoDojo Si partner encountered a
native bound ghost in the subsequent partner preflight. The final lock
uses the verified SG15 Si provider and PSlibrary Al provider as fixed
partners. The failures and original locks form part of the evidence.

## Frozen gates

The two QE numerical axes are the cutoff and the isolated-cell size.
The active work setting uses 50/200 Ry and an 11 bohr cell. The crossed
settings used for screening and audit are 70/280 Ry at 11 bohr,
70/280 Ry at 13 bohr, and 90/360 Ry at 13 bohr. The all-electron reference
uses scalar PBE/sf-X2C-1e, analytic gradients, and the aug-pcseg3 and
aug-pcseg4 basis sets with grid refinement. The declared all-electron
resolution is the sum of the measured basis and quadrature changes.
A change in the density-fitting approximation or scalar relativistic
Hamiltonian would require a separate reference sensitivity test.
[PySCF molecular methods](https://pyscf.org/quickstart)
[Error decomposition in the UZH protocol](https://arxiv.org/abs/2606.11064)

Admission requires both stock arms, for every prototype, to show less
than 0.3 meV/atom movement in signed deformation energy on each required
numerical edge and less than 0.0004 Ry/bohr in the largest force-component
movement. An all-electron reference must have no more than 0.12 meV/atom
and 0.00035 Ry/bohr observed movement. A block stops at a witnessed
mandatory rejection. A comparison cannot proceed with fewer than four
eligible blocks. The native and AE logs preceding a stop are retained and
replayed. Unrun points after an exclusion stay visible.

The ordinary and adaptive policies use the same sealed candidate spaces.
The adaptive decision screens each training candidate at the work
setting using its stock arm's empirical bias allowance. When the
allowance leaves a feasible outcome possible, the candidate is refined.
This compares decision routes on shared measurements with full
one-core charges for every action used by each route. The actual
gallery-computation cost is separate from those replayed charges.

Under seeds 37, 73 and 109 compare single-engine ONCV GP-UCB, uniform
pooling, and the same uniform schedule with one donor-derived replacement.
The donor shares an occupied angular channel with the receiver. Its proposed
shift is capped at 15%. Symmetric native receiver probes estimate the
signed training response. Run its proposal only if the predicted
absolute error improvement clears the practical floor of 1 meV/atom,
three times the measured stock and reference resolution, and twice the
curvature-defect allowance. Calibration costs remain visible.

An audited winner must meet 5 meV/atom and 0.004 Ry/bohr accuracy after
adding the observed numerical and reference variation. A conclusion
about practical improvement requires a gain of at least 1 meV/atom,
greater than three times the paired empirical variation, in both
evaluation prototypes. Its force error must also pass without resolved
regression. The finite-ladder variation is descriptive resolution.
Calculate claim uncertainty across chemistry blocks, with shared-seed
results treated as replicated decisions on the same physics.

## Reproduction

Create a fresh working directory with a `references/` subdirectory.
Use each published fit listed in the archive lock from ACWF commit
`83837daf4532b3bfdc03bceaa28a649d698f62d2`. The archive preserves those
exact JSONs. From the repository root, use local binary paths and
distinct available physical CPU IDs.

```bash
python3 experiments/high-signal/intake.py "$work" \
  --launcher /path/to/single-rank-pw-launcher --qe /path/to/pw.x \
  --ld1 /path/to/ld1.x --oncv /path/to/oncvpsp.x \
  --ae-python /path/to/pyscf-environment/bin/python --cores 0 2 4 6 8 10
python3 experiments/high-signal/campaign.py "$work" --cores 0 2 4 6 8 10
python3 experiments/high-signal/replay.py "$work"
python3 tests/test_high_signal.py
```

The main campaign returns status 2 when the locked eligibility stop
rule fires. Replay accepts this outcome after reproducing the recorded
admission decisions from the archived raw QE outputs and PySCF point
records. The solver-agnostic replay can run from a clean extraction.

## Measured applicability

The compact numerical screen failed for all seven stock blocks before
any search. A subsequent exploratory test replayed 42 native QE SCFs
with separate numerical refinement directions. The tested HF, HCl and
N₂ ONCVPSP stock geometries cleared their refined numerical checks.
Their original all-electron basis/grid paths still exceeded at least
one reference gate. The measured conditions identify where a numerical
refinement can remove one rejection while leaving a separate reference
requirement in force.

The exploratory HF cross-engine check held the valence, ligand,
geometry, cutoff and cell fixed. The two largest all-electron basis
families agreed within 0.0359 meV/atom. The measured stock energy-error
improvement of 1.001 meV/atom was within the 1.530 meV/atom paired
resolution allowance. Both stock operators missed the force target at
every measured level with both reference bases. The smallest measured
maximum force errors were 0.011544 and 0.007400 Ry/bohr against a 0.004
Ry/bohr target. This boundary concerns the tested HF deformation only.

For the completed archive, `report.py` recomputes the manuscript table
and `provenance.py` checks the native UPFs used by the consumer. The
separate diagnostic locks include the inputs and affinity for the
directional, translation, cross-basis and matched-stock follow-ups.
