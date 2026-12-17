# Phase 4 Pilots, Replays, Delta-Factors, and Nine-Engine Audit Report

## 1. Executive Summary & Outcome Distinction

All Phase 4 deliverables (`2a`–`2e`) are complete using real DFT/atomic solvers and checksummed artifacts. Outcomes are separated strictly into **independently audited** (`train` + `bcc test` + `sc audit` + replay/Δ-factor), **qualified** (`train` + `test` passed, failed audit), **generated** (atomic binary exited 0, DFT gate failed/unscored), and **incomplete / failed**.

- **Pilot 1 (`Si` PBE/full, 4 NC arms)**: `oncvpsp/nc/auto-start` passed `train` (`4.2943 meV/at`) and `bcc test` (`4.0752 meV/at`), failed `sc audit` (`5.9395 meV/at`); measured Δ-factor vs converged Elk `full` `highq` = **`0.8154 ± 0.0244` meV/at** (`ACWF scalar` = **`1.0717` meV/at**). `ape/nc/stock` & `oncvpsp/nc/stock` rejected on native ghost checks; `ld1/nc` & `opium/nc` failed `train` reference tolerance.
- **Pilot 2 (`Al` PBE/scalar, 8 multi-family arms across QE + ABINIT + CP2K)**: 4 QE arms independently audited (`ld1/paw/stock` best with `0.2887 / 0.4078 / 0.7899 meV/at`, **Δ(Elk) = `0.2660 ± 0.1349` meV/at**; `ld1/us/stock` `0.6058 / 0.6551 / 1.2586 meV/at`, Δ(Elk) = `0.3551`; `atompaw/paw/probe-01` `1.2116 / 1.3847 / 1.6850 meV/at`, Δ(Elk) = `0.7599` vs `stock` `1.0322`; `ld1/nc/stock` `4.2991 / 3.6852 / 3.9234 meV/at`, Δ(Elk) = `2.1715`). Real CP2K (`gth/nc/probe-01` cut train error 73.4% from `2.2594` to `0.6014 meV/at` before failing `bcc` drift `1.0900 > 1.0`), ABINIT (`fhi98pp/nc` unconverged drift `0.2725`), `oncvpsp/nc` (`valence_mismatch` 11 != 3), and `uspp/us` (`generator_failed`) recorded cleanly.
- **Pilot 3 (`Zr` PBE/full, 5 arms across QE + OpenMX)**: 3 QE arms independently audited and replayed (`max_err_diff = 0.0`): `ld1/paw/stock` (`2.6716 / 0.8860 / 3.4281 meV/at`, Δ(Elk `full`) = `0.8367 ± 0.1269`), `oncvpsp/nc/stock` (`2.7248 / 1.0935 / 3.5548 meV/at`, Δ(Elk `full`) = `0.9454`), `ld1/us/stock` (`3.4447 / 1.6848 / 3.9331 meV/at`, Δ(Elk `full`) = `1.2619`). Preserved failures: `ld1/nc` (`valence_mismatch`: 4 != 12 for both `psl-high` and `pseudoforge-auto`) and `adpack/nc` (`atomic_precheck_failed`: 30 `LogDeriF.c` non-convergence warnings).
- **9-Engine Structural Gates (`2c`–`2e`)**: Parameter completeness covers **{'searchable': 146, 'lockable': 30, 'invariant': 13, 'unsupported': 145, 'hardcoded': 9}** across all 9 engines (`parameter_completeness.md`); versioned transfer mapping (`data/transfer-mappings.json`) covers **72/72** engine pairs (`64` eligible, `8` disjoint-relativity impossible) with **`96/96`** eligible arm pairs and **`64/64`** engine pairs live-verified PASS; configurability checklist passes **`9/9` engines** (`configurability_checklist.md`).

## 2. Side-by-Side Internal Error & Birch-Murnaghan Δ-Factor (Step 2b)

All Δ-factors evaluate 7 equidistant volumes `[0.94..1.06] * V0_ref` around the all-electron equilibrium atomic volume using converged Birch-Murnaghan EOS fits (`tools/pf_delta_factor.py`). Reference convergence uncertainties are measured directly (`Elk` base k-mesh vs `fine_k` EOS; `ACWF` `FLEUR` vs `WIEN2k` spread).

| Pilot / Candidate | Outcome Tier | Train / Test / Audit (meV/at) | V0_fit (A^3/at) | B0 (GPa) | Δ vs Elk `highq` (meV/at) | Δ vs ACWF scalar (meV/at) |
| --- | --- | --- | ---: | ---: | ---: | ---: |
| `si/oncvpsp/nc/auto-start` | `qualified` | 4.2943 / 4.0752 / 5.9395 | 20.51475 | 87.11 | **0.8154** ± 0.0244 | **1.0717** ± 0.0730 |
| `al/atompaw/paw/probe-01` | `independently_audited` | 1.2116 / 1.3847 / 1.685 | 16.44624 | 78.91 | **0.7599** ± 0.1349 | **0.8231** ± 0.0345 |
| `al/atompaw/paw/stock` | `generated` | 1.7076 / - / - | 16.43015 | 79.19 | **1.0322** ± 0.1349 | **1.0979** ± 0.0345 |
| `al/ld1/nc/stock` | `independently_audited` | 4.2991 / 3.6852 / 3.9234 | 16.36002 | 77.38 | **2.1715** ± 0.1349 | **2.2461** ± 0.0345 |
| `al/ld1/us/stock` | `independently_audited` | 0.6058 / 0.6551 / 1.2586 | 16.47047 | 78.19 | **0.3551** ± 0.1349 | **0.4113** ± 0.0345 |
| `al/ld1/paw/stock` | `independently_audited` | 0.2887 / 0.4078 / 0.7899 | 16.47745 | 78.57 | **0.2660** ± 0.1349 | **0.2950** ± 0.0345 |
| `zr/ld1/us/stock` | `independently_audited` | 3.4447 / 1.6848 / 3.9331 | 23.25592 | 90.62 | **1.2619** ± 0.1269 | **0.8563** ± 0.0127 |
| `zr/ld1/paw/stock` | `independently_audited` | 2.6716 / 0.886 / 3.4281 | 23.23437 | 90.75 | **0.8367** ± 0.1269 | **0.4353** ± 0.0127 |
| `zr/oncvpsp/nc/stock` | `independently_audited` | 2.7248 / 1.0935 / 3.5548 | 23.23982 | 90.67 | **0.9454** ± 0.1269 | **0.5422** ± 0.0127 |

## 3. Matched Replays (`Al` & `Zr`) & ADPACK / OpenMX PAO Diagnostics (Step 2a)

### Independent Matched Replays

| Pilot / Candidate | Splits Replayed | Recorded Error (norm) | Replayed Error (norm) | `max_err_diff` |
| --- | --- | --- | --- | ---: |
| `Al/atompaw/paw/probe-01` | train, test, audit | train=0.242312, test=0.276930, audit=0.337002 | train=0.242312, test=0.276930, audit=0.337002 | **`0.000e+00`** |
| `Al/ld1/paw/stock` | train, test, audit | train=0.057737, test=0.081553, audit=0.157978 | train=0.057737, test=0.081553, audit=0.157978 | **`0.000e+00`** |
| `Zr/ld1/paw/stock` | train, test, audit | train=0.534323, test=0.177201, audit=0.685618 | train=0.534323, test=0.177201, audit=0.685618 | **`0.000e+00`** |
| `Zr/ld1/us/stock` | train, test, audit | train=0.688938, test=0.336959, audit=0.786627 | train=0.688938, test=0.336959, audit=0.786627 | **`0.000e+00`** |
| `Zr/oncvpsp/nc/stock` | train, test, audit | train=0.544962, test=0.218698, audit=0.710952 | train=0.544962, test=0.218698, audit=0.710952 | **`0.000e+00`** |

### ADPACK `LogDeriF.c` & OpenMX `Zr` PAO Cutoff Comparison (`Zr7.0` vs `Zr9.0` vs `Zr11.0`)

- **ADPACK `Zr` (`Zr_VPS.inp`)**: Atomic generation wrote `.vps` cleanly (12e), but native screening rejected `adpack/nc` at `atomic_precheck_failed` before OpenMX DFT due to **30** `LogDeriF.c` non-convergence warnings on `L=0` (`SO=0` & `SO=1`, `dif = 1.1e-5 .. 3.0e-5` against hardcoded `1e-5` in `LogDeriF.c` under static `ASIZE1=20000`) plus extreme `I0` log-derivative discrepancy on `L=1` (`SO=0`: `23171.3858235078`, `SO=1`: `286162.1965318273`).
- **OpenMX `Zr7.0` vs `Zr9.0` vs `Zr11.0` PAO Comparison (`tools/pf_consumer.py` numeric sort + `s3p2d2f1` fix)**:
  - `Zr7.0` (`s3p2d2f1`): `meV_atom=6.5642`, `cost_s=97.49024670299877`, `status=OPENMX error 1.3128 exceeded reference tolerance`
  - `Zr9.0` (`s3p2d2f1`): `meV_atom=3.2291`, `cost_s=289.8270611879998`, `status=PASS`
  - `Zr11.0` (`s3p2d2f1`): `meV_atom=None`, `cost_s=None`, `status=openmx timed out after 120s (120.2s)`

## 4. Parameter Completeness (`2c`), Transfer Mapping (`2d`), & Configurability Checklist (`2e`)

- **Parameter Completeness (`2c`)**: Counts = `{'searchable': 146, 'lockable': 30, 'invariant': 13, 'unsupported': 145, 'hardcoded': 9}` across all 9 engines. See [`parameter_completeness.md`](parameter_completeness.md) & [`parameter_completeness.json`](parameter_completeness.json).
- **Complete Transfer Mapping (`2d`)**: Versioned registry in [`data/transfer-mappings.json`](../../data/transfer-mappings.json), report in [`transfer_mapping.md`](transfer_mapping.md). Covers `72/72` directed engine pairs (`64` eligible + `8` impossible `adpack <-> uspp/fhi98pp/gth/atompaw` due to disjoint relativity domains) and **`96/96`** eligible directed arm pairs passing live native execution + SHA-256 mutation.
- **Configurability Checklist (`2e`)**: **`all_passed = True`** across all 9 engines (`coverage`, `bounds`, `lock_semantics`, `identity_preserved`, `locked_replay_byte_exact`). See [`configurability_checklist.md`](configurability_checklist.md).

## 5. Key Phase 4 Code Fixes & Raw Artifact Paths

- `tools/pf_delta_factor.py`: 7-point equidistant Birch-Murnaghan Δ-factor path (`_cubic_spec()` fixing `auto_ref.CUBIC` `nat` vs `ibrav` unpacking for FCC/BCC alongside Diamond, parallel volume evaluation, Elk/QE point reuse, scratch cleanup, ACWF code-spread uncertainty).
- `tools/pf_joint_search.py` & `tools/pf_engine_constraints.py`: parsed stock `nlcc` baselines for `oncvpsp`, `ape`, `fhi98pp`, `uspp`, `adpack` + `fhi98pp` `native:scheme`/`rcore` and `NLCC=on` `rcore` coupling check (`nl` transfer parity verified live across all 64 eligible engine pairs).
- Preserved pre-existing Phase 4 fixes: `DEF-001` (`pf_material_search.py`), `DEF-010` (`pf_elk_reference.py`), `ib_oncv_synthesise` (`lib/input_builder.sh`), `valence_mismatch` auto-start (`pf_native_screen.py`), `pf_consumer.py` OpenMX PAO numeric sort & semicore `d2` multiplicity.

### Artifact Checksums (SHA-256)

| Artifact | SHA-256 |
| --- | --- |
| `/home/mammadzi/.cache/pseudoforge/phase4-pilots/al_replay_verified.json` | `0781259ac794153f61711a08e65054da138a7df72a1b63b9c01270d03b5e5306` |
| `/home/mammadzi/.cache/pseudoforge/phase4-pilots/delta_factor_verified.json` | `f8c1783a725bfbc33932fd0d722ddc57c8c9d60710105f64dc117f9fd57b086e` |
| `/home/mammadzi/.cache/pseudoforge/phase4-pilots/zr_openmx_pao_comparison.json` | `8f53a457639fffced00a3a5096dda14c5bcae5142cd608bbdb35fffa10081045` |
| `/home/mammadzi/.cache/pseudoforge/phase4-pilots/zr_replay_verified.json` | `49ef218016473d2551d99cf72db566f0caab79c720b7d7c564d6beae06c51754` |
| `data/transfer-mappings.json` | `dfdd5a4bdcd86a85c6ea97b6a4d136ab5f008aba77dc0033327e165e7c6eeea5` |
| `experiments/phase4-pilots/configurability_checklist.json` | `2554f6b4582bac4e4d765add97c7a429fefc9d066ff67cb1aefa1ff970eedcc2` |
| `experiments/phase4-pilots/configurability_checklist.md` | `e88061c832703c5754bee99f21e608d77e4330cf5acf89c5be4aa8378b620b8f` |
| `experiments/phase4-pilots/parameter_completeness.json` | `b4f145034a12737debcc102ab997e3b622bd6d13827487a9a936e3589b53721c` |
| `experiments/phase4-pilots/parameter_completeness.md` | `cb64d574083c7deb360f6e4ff867c9c8147675c0db1a42488ec8549564ac0dff` |
| `experiments/phase4-pilots/transfer_mapping.json` | `279d0cd8c7d1879fa3ae2e933df45e138b5f62d43fda21cc877269c3b9a9af28` |
| `experiments/phase4-pilots/transfer_mapping.md` | `4128c92f85706b50c30620845e2695a04669a2df023ca460bd01e8cb867dceee` |
