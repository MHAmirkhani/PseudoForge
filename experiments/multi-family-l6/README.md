# Multi-family benchmark plan

The v1.4.0 tag contains a historical tabulation with literal errors and pass
flags. Its runner did not call a generator or consumer. The tabulation and its
single-engine control are withdrawn as experimental evidence.

Before running a new campaign, verify a phase-specific all-electron source
for each structure, publish the protocol and selection rule, pin the generator
and consumer inputs, and retain the raw outputs and measured resource ledger.
The existing QE Si EOS workflow in `examples/design-si-eos` and
`examples/engine-pairs` provides a real same-family execution path. Its Si
volumes are already part of calibration.

## Frozen QE comparison

The `prepare.py`, `run.py` and `replay.py` tools run the four-policy
comparison against the all-electron ACWF equation-of-state fits. Carbon uses
diamond for training and face-centred and simple cubic prototypes for
evaluation. Aluminium uses face-centred cubic metal for training and
rocksalt AlO and fluorite AlO₂ prototypes for evaluation. The oxide structures
serve as computational benchmarks. A fixed scalar-PBE oxygen potential
appears in all aluminium oxide calculations. Silicon diamond is a separate
same-family control for the proposed donor rule.

Every policy receives one logical CPU, 0.16 training core-hours and up to
three trials at seed 73. Stock PseudoDojo ONCVPSP and PSlibrary `ld1` NC
potentials define the two candidate families. Bayesian ONCVPSP is the
prespecified fixed-engine comparator, based on the previous silicon
calibration. Uniform and adaptive pooling see the same five candidates.
The donor policy changes one `ld1` proposal in the adaptive pool and retains
its ID, slot and trial budget. All generated potentials pass an explicit
valence check before entering QE. Cutoffs and mesh levels are identical
between all policies and their stock candidates.

The donor rule uses the occupied, nonlocal p-channel matching radius in
bohr. It moves the receiver one quarter of the distance towards the donor
and admits a maximum change of 10 percent. The matching radii are a proxy for
proposing a search point across distinct pseudization schemes. The rule
preserves the core partition, element, PBE, scalar relativity and NC
formulation and records the rendered decks and their hashes. The silicon
control evaluates the stock, fixed 3 percent shrink and donor proposals
under the same physical gates before interpreting any transfer effect.

Every evaluated structure uses two volumes, a 5 meV/atom relative-energy
limit and a 1 meV/atom numerical-drift limit. At each stage QE uses PBE with
Fermi–Dirac smearing at 0.0045 Ry and `conv_thr=1e-10`. The joint refinement
goes from 70/560 Ry with a 12³ mesh to 90/720 Ry with a 16³ mesh. The
primary endpoint is the number of complete element blocks passing every
held-out group. The measured FLEUR/WIEN2k disagreement with the average is
recorded at the same volumes. A paired error reduction must exceed both
numerical drifts and twice the largest absolute reference discrepancy.
Logged stresses are diagnostic. These ACWF fits supply relative energies
for the frozen protocol. The one-seed two-block design reports observed
outcomes and cannot estimate population-level performance.

## Reproduce

Run from the repository root with scalar ONCVPSP, `ld1.x` and `pw.x` installed.
The archive of a completed run already contains the checksummed reference
files, frozen protocols, native inputs, and oxygen UPF.

```bash
work=$(mktemp -d)
pw=/absolute/path/to/pw.x
revision=83837daf4532b3bfdc03bceaa28a649d698f62d2
base=https://raw.githubusercontent.com/aiidateam/acwf-verification-scripts/$revision/acwf_paper_plots/code-data
mkdir "$work/references"
for set in unaries oxides; do
  for method in AE-average fleur wien2k-dk_0.06; do
    name="results-$set-verification-PBE-v1-$method.json"
    curl --fail --location "$base/$name" -o "$work/references/$name"
  done
done
./pseudoforge generate -e O -t nc -x pbe -r scalar -p sg15 --engine oncvpsp \
  --format upf --source local --no-autofix -j 1 -o "$work/oxygen"
python3 experiments/multi-family-l6/prepare.py "$work/references" \
  "$work/oxygen/pseudos/O.pbe-oncv.UPF" --pw "$pw" -o "$work/frozen"
for element in Si C Al; do
  python3 experiments/multi-family-l6/run.py "$work/frozen" "$element" \
    --pw "$pw" -o "$work/run-$element"
done
python3 experiments/multi-family-l6/replay.py "$work" > "$work/replayed-results.json"
```

For the original study, use the solver hashes, script hashes and affinity
logged with its immutable campaign. Retain failed attempts and their solver
outputs when reporting the complete denominator. The raw replay checks each
decision against its evaluation logs and recomputes the reference comparison
from the published fits. [Bosoni et al.](https://doi.org/10.1038/s42254-023-00655-3)
[Reference-data record](https://archive.materialscloud.org/records/yf0rj-w3r97)
