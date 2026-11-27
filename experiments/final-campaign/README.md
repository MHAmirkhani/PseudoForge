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
- `native_audit.py`: Reparse the native QE outputs, compare measurements to the recorded reports, and verify the fingerprints of the UPFs consumed in each case.
- `oxide_transfer.py`: Run or replay the fixed OPIUM oxygen comparison on additional MgO and CaO structures.
- `provenance.py`: Build a separate archive and check its manifest, source, decision replay and native measurements from a fresh extraction.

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

The solid campaign compares policies inside each fixed engine/formulation
block. Two Be blocks share evaluation structures. Donor arms can abstain and
run the fallback search. The historical verdict field `positive_cpc` names
the frozen benchmark rule.

## Verify an extracted evidence archive

From its top-level directory, run:

```bash
sha256sum -c SHA256SUMS
(cd source && sha256sum -c SOURCE_SHA256)
mkdir checkout
tar -xzf source/PseudoForge-source.tar.gz -C checkout
cp replay-summary.json replay-summary.expected.json
python3 harness/replay.py --cache-root .
cmp replay-summary.expected.json replay-summary.json
python3 checkout/experiments/final-campaign/native_audit.py . > native-audit-replayed.json
cmp native-ledger.json native-audit-replayed.json
python3 checkout/experiments/final-campaign/oxide_transfer.py oxide-transfer --replay > oxide-replayed.json
cmp oxide-transfer/results.json oxide-replayed.json
python3 checkout/experiments/final-campaign/reference.py --replay-verification .
```

Native verification covers the recorded QE measurements and fingerprints.
The original all-electron reference summaries stay locked. Where included,
`headline-elk/` contains separate repeat calculations for the two headline
oxides and `oxide-transfer/` contains both solver logs for the new oxides.
Solver restart files and wavefunctions are excluded.
