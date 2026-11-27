# PseudoForge Final Pre-Registered Solid Campaign

Self-contained benchmark, reference, search, donor-gating, and offline replay harness under `experiments/final-campaign/`.

## Layout

- `study.py`: Pre-registered multi-block non-calibration solid panel (`beryllium-ld1-Be`, `zinc-ld1-Zn`, `oxide-opium-O`, `telluride-opium-Te`, `indium-opium-In`, `beryllium-atompaw-Be`), candidate grids, QE templates, and frozen `DECISION_RULE`.
- `reference.py`: Independent ACWF FLEUR/WIEN2k + Elk 10.4.9 FP-LAPW+lo reference generator (`references.json`).
- `donor.py`: Symmetric UPF physical atomic signature extractor, mechanism-compatibility gate, and leave-one-block-out donor warm-start planner.
- `intake.py`: Criterion A–C intake verification and frozen `campaign-lock.json` generator.
- `campaign.py`: Resumable physical-core-pinned `./pseudoforge design` campaign runner (`uniform`, `bayesian`, `donor` across `SEEDS`).
- `replay.py`: Pure offline deterministic Decision Rule evaluator (`replay-summary.json`).
- `plot.py`: Publication-grade Matplotlib PDF/PNG figures.
- `report.py`: One-page `DECISION_MEMO.md`, `REPORT.md`, `claim-register.json`, and Tectonic-compiled LaTeX manuscript asset generator.
- `provenance.py`: Standalone delivery archive builder (`SHA256SUMS` + tarball) and clean-extract replay verifier.

## Reproduction Order

```bash
python3 experiments/final-campaign/reference.py
python3 experiments/final-campaign/intake.py
python3 experiments/final-campaign/campaign.py
python3 experiments/final-campaign/replay.py
python3 experiments/final-campaign/plot.py
python3 experiments/final-campaign/report.py
python3 experiments/final-campaign/provenance.py
```
