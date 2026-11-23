# Single-engine control

A fair donor-transfer comparison starts from the same native engine profile,
physical targets, adjustable parameters and evaluation budget. Compare the
unchanged profile, a target-only search and the same search seeded with donor
information. Allow the target-only search to explore the same parameter ranges.
Charge candidate generation, failures and training solver calls to each arm.

Freeze the selected candidate and tolerances before evaluating independent
families. Report the measured reference error, numerical drift and compute cost
for both the baseline and candidate. The previous multi-family tabulation had
no solver execution or raw outputs and establishes no comparative result.

The [Si evidence notes](v1.4.0-verification.md) describe an exploratory
single-vs-donor comparison. Both candidates used APE and the same Si
structure. This case belongs to calibration.
