# Locked P/S polymorph comparison

The experiment asks how often an automatic policy delivers a qualifying
potential under a fixed training cap for these two tasks. The pinned
[ACWF unary dataset](https://archive.materialscloud.org/records/yf0rj-w3r97)
supplies the scalar-PBE all-electron average EOS. The script verifies the
file's SHA-256 before preparing any cases. Simple-cubic P and S are the
training groups. BCC and diamond are held out in both tasks. Each group
contains the equilibrium and 6% compressed volume. The target is the energy
difference per atom between the two cells.

The selected candidate must pass a 5 meV/atom energy-error limit and a
1 meV/atom maximum numerical drift on the declared cutoff/k-mesh ladder.
The policies use seed 73 and a common cap of 0.09 active single-core hours
per training run. The four policies use fixed ONCVPSP with Bayesian sampling,
uniform multi-engine allocation, cost-aware allocation with conditional
GP-UCB, and the same adaptive procedure with guarded NC radius transfer.
The candidate pool includes each eligible engine's stock and two radius
variants. The finite fixed-engine pool can exhaust before the cap.

## Recreate inputs and run

From the repository root, supply the original ACWF unary average data file.

~~~bash
python3 experiments/portfolio-release/prepare.py path/to/results-unaries-verification-PBE-v1-AE-average.json locked
~~~

Record a checksum manifest of the new directory before running. For each
element and policy, pass its JSON file to `pseudoforge design` and use a new
output directory. Set `--pw` to your QE binary and pin equivalent single
cores for matched timing. For example:

~~~bash
pseudoforge design locked/P/transfer.json --pw /path/to/pw.x -o runs/P-transfer
pseudoforge design --status -o runs/P-transfer
~~~

Run all eight element/policy pairs. Results apply to the stated polymorphs,
theories and tolerances. The two tasks share a protocol and a single seed.
This comparison measures material acceptance for those settings.

Use `replay.py` on the archived run directory for offline verification of
QE measurements, potential checksums, frozen inputs, and trial schedules.

## Matched sodium and potassium pilot

`alkali_policy.py` freezes separate scalar-PBE, nine-valence-electron
Na and K tasks. BCC supplies the training energy differences, FCC
qualifies the shortlist and simple cubic supplies the final audit. It
uses three seeds and four policies at the same 0.075 active hours per
logical CPU and a maximum of ten training attempts per run.

```sh
python3 experiments/portfolio-release/alkali_policy.py alkali --pw /path/to/pw.x --prepare
sha256sum alkali/lock.json
python3 experiments/portfolio-release/alkali_policy.py alkali --pw /path/to/pw.x --jobs 2
```

A rerun verifies the lock and resumes incomplete checkpoints. The report
records failures from incompatible starting recipes and candidates that
failed the numerical or material gates. The primary outcome is passing
the final audit. Interpret the results for the specified profiles and
materials.

## Matched ultrasoft semicore pilot

`semicore_policy.py` uses two starting libraries, PSlibrary with QE
`ld1` and GBRV with Vanderbilt USPP. It first builds both stock potentials,
checks their UPF formulation, element, spin–orbit flag and valence count,
then regenerates each from its archived native deck. The Ca, Sr and Ba
tasks require ten valence electrons. Na and K are selectable nine-electron
tasks. The protocol uses scalar PBE throughout.

Every policy has five training attempts. The fixed-engine policy searches
only `ld1`. Uniform allocation and both adaptive policies share the same
ten candidates, comprising two stock decks and four radius scales per
engine. The donor-enabled policy can move an existing recipient trial
earlier when the measured donor effect clears the numerical gate. The
cap applies to trial count. The runner records CPU and active wall time
separately and schedules policies on distinct physical cores when topology
information is available.

BCC compression trains each policy, FCC qualifies the shortlist, and
simple-cubic compression audits the locked finalist. The all-electron
reference and 5 meV/atom error and 1 meV/atom drift limits are shared with
the earlier pilot. This test isolates radius-priority transfer in one
formulation.

```sh
python3 experiments/portfolio-release/semicore_policy.py semicore --pw /path/to/pw.x --prepare \
  --element Ca --element Sr --seed 37 --seed 73
sha256sum semicore/lock.json
python3 experiments/portfolio-release/semicore_policy.py semicore --pw /path/to/pw.x --jobs 6
python3 experiments/portfolio-release/semicore_policy.py semicore --status
python3 experiments/portfolio-release/semicore_policy.py semicore --verify
```

Keep `lock.json`, `inputs/`, `preflight/`, `runs/` and `summary.json`
together for offline replay. Replay checks the frozen fields, trial count,
allocation history and recorded QE energies and potential fingerprints.
