# Separate Reference Uncertainty & Delta-Factor Audit (Phase 5.5 Step 2e)

> **Strict separation rule**: Converged `Elk highq` and `ACWF AE-average` are NEVER averaged (`averaged: false`). Whenever `|Elk - ACWF| > 0.5 meV/atom` (either between reference EOS curves or candidate metrics), the agreement gate explicitly emits `FLAGGED_DISAGREEMENT`.

## Phase 5 Target Unaries & Red Line Finalists (Absolute Error + Delta-Factor Side-by-Side)

| Target | Candidate | Compound Block Max Err (Elk, meV/at) | Unary Abs Err Elk / ACWF (meV/at) | Unary Delta Elk / ACWF (meV/at) | Ref Spread Elk / ACWF | Gate |
| --- | --- | :---: | :---: | :---: | :---: | :---: |
| `B (diamond, scalar)` | `B/pseudodojo/lib` | 1.4518 | 1.615 / 1.4369 | **0.76** / **0.723** | ±0.1195 / ±0.0323 | `AGREE` |
| `B (diamond, scalar)` | `B/oncvpsp/sg15/stock` | - | 5.2224 / 5.0443 | **2.6137** / **2.5788** | ±0.1195 / ±0.0323 | `AGREE` |
| `B (diamond, scalar)` | `B/oncvpsp/sg15/rc88-nlcc` | 3.4332 | 4.4362 / 4.2581 | **2.2119** / **2.1767** | ±0.1195 / ±0.0323 | `AGREE` |
| `B (diamond, scalar)` | `B/ld1/psl-high/paw` | 4.2446 | 0.2435 / 0.3572 | **0.1572** / **0.1924** | ±0.1195 / ±0.0323 | `AGREE` |
| `B (diamond, scalar)` | `B/phase5.5/BAs_oncvpsp_open/probe-11` | 0.6319 | 0.7665 / 0.8335 | **0.3895** / **0.4211** | ±0.1195 / ±0.0323 | `AGREE` |
| `B (diamond, scalar)` | `B/phase5.5/BAs_adaptive_transfer/probe-02` | 0.5219 | 1.8217 / 1.6436 | **0.8774** / **0.8408** | ±0.1195 / ±0.0323 | `AGREE` |
| `Ba (bcc, scalar)` | `Ba/oncvpsp/sg15/stock` | 2.3277 | 1.2474 / 0.3444 | **0.3811** / **0.1426** | ±0.0372 / ±0.014 | `FLAGGED_DISAGREEMENT` |
| `Ba (bcc, scalar)` | `Ba/sssp-pslhigh-paw/lib` | 6.1437 | 0.3944 / 0.5085 | **0.0342** / **0.2833** | ±0.0372 / ±0.014 | `AGREE` |
| `Ba (bcc, scalar)` | `Ba/uspp/gbrv/stock` | - | 1.1617 / 2.0646 | **0.8263** / **1.0885** | ±0.0372 / ±0.014 | `FLAGGED_DISAGREEMENT` |
| `Ba (bcc, scalar)` | `Ba/phase5.5/BaSe_ld1_paw_open/probe-09` | 5.3543 | 0.4159 / 0.487 | **0.0211** / **0.2702** | ±0.0372 / ±0.014 | `AGREE` |
| `Sr (fcc, scalar)` | `Sr/oncvpsp/sg15/stock` | 0.3848 | 0.7167 / 0.3271 | **0.2832** / **0.1748** | ±0.0405 / ±0.0521 | `AGREE` |
| `Sr (fcc, scalar)` | `Sr/pseudodojo/lib` | 0.3703 | 0.4954 / 0.1058 | **0.1635** / **0.0561** | ±0.0405 / ±0.0521 | `AGREE` |
| `Se (sc, scalar)` | `Se/oncvpsp/sg15/stock` | 0.9239 | 5.244 / 0.5086 | **1.3638** / **0.1571** | ±0.8807 / ±0.0264 | `FLAGGED_DISAGREEMENT` |
| `Se (sc, scalar)` | `Se/ld1/psl-031/us` | 1.3792 | 7.583 / 2.8476 | **2.5937** / **1.2914** | ±0.8807 / ±0.0264 | `FLAGGED_DISAGREEMENT` |

## Phase 4 Pilots 1–3 Separate Re-Evaluation

| Pilot | Candidate | Unary Abs Err Elk / ACWF (meV/at) | Unary Delta Elk / ACWF (meV/at) | Gate Status |
| --- | --- | :---: | :---: | :---: |
| `pilot1_si_pbe_full` | `si/oncvpsp/nc/auto-start` | 1.1795 / 1.9292 | **0.8154** / **1.0717** | `FLAGGED_DISAGREEMENT` |
| `pilot2_al_pbe_scalar` | `al/atompaw/paw/probe-01` | 1.4476 / 1.468 | **0.7599** / **0.8231** | `AGREE` |
| `pilot2_al_pbe_scalar` | `al/atompaw/paw/stock` | 1.9061 / 1.9265 | **1.0322** / **1.0979** | `AGREE` |
| `pilot2_al_pbe_scalar` | `al/ld1/nc/stock` | 3.9594 / 4.4617 | **2.1715** / **2.2461** | `FLAGGED_DISAGREEMENT` |
| `pilot2_al_pbe_scalar` | `al/ld1/us/stock` | 0.7099 / 0.7303 | **0.3551** / **0.4113** | `AGREE` |
| `pilot2_al_pbe_scalar` | `al/ld1/paw/stock` | 0.5908 / 0.6112 | **0.266** / **0.295** | `AGREE` |
| `pilot3_zr_pbe_full` | `zr/ld1/us/stock` | 3.2187 / 1.756 | **1.2619** / **0.8563** | `FLAGGED_DISAGREEMENT` |
| `pilot3_zr_pbe_full` | `zr/ld1/paw/stock` | 2.4444 / 0.9817 | **0.8367** / **0.4353** | `FLAGGED_DISAGREEMENT` |
| `pilot3_zr_pbe_full` | `zr/oncvpsp/nc/stock` | 2.6384 / 1.1757 | **0.9454** / **0.5422** | `FLAGGED_DISAGREEMENT` |

## `Se (sc)` Metallic k-Mesh Convergence Follow-Up (`Elk k=16->20`)

Elk internal Delta uncertainty dropped 5.2x (`±0.8807 -> ±0.1678 meV/atom`, abs drift `±0.381`), halving `|Elk_ref - ACWF_ref|_Delta` from `1.2491` to `0.6158` meV/atom (still `FLAGGED_DISAGREEMENT > 0.5`).

| Candidate | Unary Abs Err Elk(k=20) / ACWF (meV/at) | Unary Delta Elk(k=20) / ACWF (meV/at) | Gate |
| --- | :---: | :---: | :---: |
| `Se/oncvpsp/sg15/stock` | 4.1273 / 0.5086 | **0.7271** / **0.1571** | `FLAGGED_DISAGREEMENT` |
| `Se/ld1/psl-031/us` | 6.4662 / 2.8476 | **1.933** / **1.2914** | `FLAGGED_DISAGREEMENT` |
