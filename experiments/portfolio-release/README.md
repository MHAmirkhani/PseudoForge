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
