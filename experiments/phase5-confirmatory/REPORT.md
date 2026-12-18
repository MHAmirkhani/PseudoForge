# Phase 5 Confirmatory Multi-Block Study Report

**Decision Rule Outcome**: **`NULL_BOUNDARY_METHODOLOGICAL`** (`0/4` blocks resolved cross-engine/transfer superiority beyond combined numerical + reference uncertainty on independent force/energy observables).

## 1. Benchmark Blocks & Zero Calibration Reuse

- **Admitted Fresh Blocks**: `['boron-BAs', 'strontium-SrSe', 'selenium-CaSe', 'barium-BaSe']` (targets `['B', 'Sr', 'Se', 'Ba']`, partners `['As', 'Se', 'Ca', 'Se']`; strictly disjoint from the 21 excluded calibration/holdout elements).
- **Observables & Reference Precision**: Relative compression & shear energies (`train`, `test`, `audit`), held-out displaced crystal Hellmann-Feynman forces (`force_max_Ry_bohr`), and hydrostatic compressed stress (`stress_max_kbar`) against converged Elk `highq` all-electron references.

## 2. Six-Policy Comparison (Clustered by Material Block)

| Block | Policy | Qualified Seeds | Winner | Cutoff (wfc/rho) | Max ΔE (meV/at) | Drift (meV/at) | Force Err (Ry/bohr) | Stress Err (kbar) | Mean Wall (s) |
| --- | --- | :---: | --- | --- | ---: | ---: | ---: | ---: | ---: |
| `B` | `stock_per_engine` | 1/1 | `ld1-paw-psl-high-stock` | 70.0/560.0 | 4.2446 | 0.1720 | 0.000200 | 3.352 | 3600.1 |
| `B` | `published_library` | 1/1 | `lib-pseudodojo-matched` | 70.0/560.0 | 1.4518 | 0.1723 | 0.000199 | 0.542 | 695.5 |
| `B` | `single_engine_bayesian` | 3/3 | `oncvpsp-nc-sg15-rc88-nlcc-on` | 70.0/560.0 | 3.4332 | 0.1700 | 0.000144 | 2.678 | 2340.1 |
| `B` | `uniform` | 2/3 | `ld1-paw-psl-high-stock` | 70.0/560.0 | 4.2446 | 0.1720 | 0.000200 | 3.352 | 2340.1 |
| `B` | `adaptive_no_transfer` | 2/3 | `ld1-paw-psl-high-stock` | 70.0/560.0 | 4.2446 | 0.1720 | 0.000200 | 3.352 | 2340.1 |
| `B` | `adaptive_with_transfer` | 2/3 | `ld1-paw-psl-high-stock` | 70.0/560.0 | 4.2446 | 0.1720 | 0.000200 | 3.352 | 2340.1 |
| `B` | `published_library_pubcut` | 1/1 | `lib-psl031-paw-pubcut` | 55.0/440.0 | 3.3931 | 0.1958 | 0.000187 | 1.622 | 3600.1 |
| `Sr` | `stock_per_engine` | 1/1 | `oncvpsp-nc-sg15-stock` | 55.0/440.0 | 0.3848 | 0.1637 | 0.000203 | 0.397 | 3600.1 |
| `Sr` | `published_library` | 1/1 | `lib-pseudodojo-matched` | 55.0/440.0 | 0.3703 | 0.1931 | 0.000201 | 0.407 | 3180.8 |
| `Sr` | `single_engine_bayesian` | 3/3 | `oncvpsp-nc-sg15-stock` | 55.0/440.0 | 0.3848 | 0.1637 | 0.000203 | 0.397 | 1620.1 |
| `Sr` | `uniform` | 3/3 | `oncvpsp-nc-sg15-stock` | 55.0/440.0 | 0.3848 | 0.1637 | 0.000203 | 0.397 | 1620.1 |
| `Sr` | `adaptive_no_transfer` | 3/3 | `oncvpsp-nc-sg15-stock` | 55.0/440.0 | 0.3848 | 0.1637 | 0.000203 | 0.397 | 1620.1 |
| `Sr` | `adaptive_with_transfer` | 3/3 | `oncvpsp-nc-sg15-stock` | 55.0/440.0 | 0.3848 | 0.1637 | 0.000203 | 0.397 | 1620.1 |
| `Sr` | `published_library_pubcut` | 1/1 | `lib-pseudodojo-pubcut` | 55.0/220.0 | 0.3719 | 0.1937 | 0.000201 | 0.407 | 3301.5 |
| `Se` | `stock_per_engine` | 1/1 | `oncvpsp-nc-sg15-stock` | 55.0/440.0 | 0.9239 | 0.3283 | 0.000448 | 0.483 | 2940.8 |
| `Se` | `published_library` | 1/1 | `lib-sg15-matched` | 55.0/440.0 | 0.9239 | 0.3283 | 0.000448 | 0.483 | 2957.5 |
| `Se` | `single_engine_bayesian` | 3/3 | `oncvpsp-nc-sg15-stock` | 55.0/440.0 | 0.9239 | 0.3283 | 0.000448 | 0.483 | 1620.1 |
| `Se` | `uniform` | 3/3 | `ld1-us-psl-031-stock` | 55.0/440.0 | 1.0757 | 0.3326 | 0.000448 | 0.536 | 1620.1 |
| `Se` | `adaptive_no_transfer` | 3/3 | `ld1-us-psl-031-stock` | 55.0/440.0 | 1.0757 | 0.3326 | 0.000448 | 0.536 | 1620.1 |
| `Se` | `adaptive_with_transfer` | 3/3 | `ld1-us-psl-031-stock` | 55.0/440.0 | 1.0757 | 0.3326 | 0.000448 | 0.536 | 1620.1 |
| `Se` | `published_library_pubcut` | 1/1 | `lib-psllow-paw-pubcut` | 50.0/400.0 | 1.2000 | 0.3553 | 0.000445 | 0.593 | 3600.1 |
| `Ba` | `stock_per_engine` | 0/1 | `oncvpsp-nc-sg15-stock` | 55.0/440.0 | - | - | - | - | 3600.1 |
| `Ba` | `published_library` | 0/1 | `lib-sssp-pslhigh-matched` | 55.0/440.0 | - | - | - | - | 3600.1 |
| `Ba` | `single_engine_bayesian` | 0/3 | `oncvpsp-nc-sg15-stock` | 55.0/440.0 | - | - | - | - | 1620.1 |
| `Ba` | `uniform` | 0/3 | `oncvpsp-nc-sg15-stock` | 55.0/440.0 | - | - | - | - | 1620.1 |
| `Ba` | `adaptive_no_transfer` | 1/3 | `oncvpsp-nc-sg15-stock` | 55.0/440.0 | 2.3277 | 0.1021 | 0.000237 | 0.418 | 1620.1 |
| `Ba` | `adaptive_with_transfer` | 0/3 | `oncvpsp-nc-sg15-stock` | 55.0/440.0 | - | - | - | - | 1620.0 |
| `Ba` | `published_library_pubcut` | 0/1 | `lib-sssp-pslhigh-pubcut` | 30.0/240.0 | - | - | - | - | 3600.1 |

## 3. Paired Cluster Inference & Error/Runtime/Cutoff Separation

- **Paired difference (`adaptive_with_transfer` minus `single_engine_bayesian`, energy meV/at)**: `{'n': 3, 'mean_diff': 0.3211, 'se': 0.2491}`
- **Paired difference (`adaptive_with_transfer` minus `adaptive_no_transfer`, energy meV/at)**: `{'n': 3, 'mean_diff': 0.0, 'se': 0.0}`
- **Paired difference (`adaptive_with_transfer` minus `single_engine_bayesian`, held-out force Ry/bohr)**: `{'n': 3, 'mean_diff': 0.0, 'se': 0.0}`

Published external libraries (`SG15`, `PseudoDojo`, `GBRV`, `PSlibrary`, `SSSP`) are evaluated BOTH at their published cutoffs (`published_library_pubcut`) and at identical block cutoffs (`published_library`) to separate cutoff-basis error from potential construction accuracy.

## 4. Per-Engine Native Consumer Summary & Redistributable Library

- Curated redistributable UPF library (`experiments/phase5-confirmatory/redistributable_library/`): **10** audited entries exported with `manifest.json`, `SHA256SUMS`, and `REPLAY.sh`.
- Excluded non-redistributable / unqualified entries: `1` (strictly excludes `fhi98PP` unless confirmed redistributable).
- Non-UPF native check `B fhi98pp/nc` (`abinit`): `passes=False`, `err_meV_at=17.2953`, `drift=0.020848819913354563`, `stage=reference_failed`, `note=ABINIT error 3.4591 exceeded reference tolerance`
- Non-UPF native check `B gth/nc` (`abinit`): `passes=True`, `err_meV_at=0.4151`, `drift=0.08035930529494253`, `stage=None`, `note=ok`
- Non-UPF native check `Se adpack/nc` (`openmx`): `passes=False`, `err_meV_at=2.9891`, `drift=0.4217831100618578`, `stage=unconverged_numerical_drift`, `note=OPENMX convergence drift 2.1089 exceeded tolerance`

## 5. Preserved Negative Results, Censoring & Boundary Diagnosis

| Block | Policy / Check | Seed | Finalist | Outcome | Evaluated / Transfer Trials | Failure / Boundary Detail |
| --- | --- | :---: | --- | --- | :---: | --- |
| `B` | `stock_per_engine` | 37 | `ld1-paw-psl-high-stock` | `selected_qualified` | 8 / xfer=0 | training budget exhausted |
| `B` | `single_engine_bayesian` | 37 | `oncvpsp-nc-sg15-rc88-nlcc-on` | `selected_qualified` | 6 / xfer=0 | training budget exhausted |
| `B` | `single_engine_bayesian` | 73 | `oncvpsp-nc-sg15-rc88-nlcc-on` | `selected_qualified` | 5 / xfer=0 | training budget exhausted |
| `B` | `single_engine_bayesian` | 109 | `oncvpsp-nc-sg15-rc88-nlcc-on` | `selected_qualified` | 5 / xfer=0 | training budget exhausted |
| `B` | `uniform` | 37 | `ld1-nc-psl-high-stock` | `no_verified_candidate` | 5 / xfer=0 | failed_cases=test-a(zb-wide),test-b(zb-wide) |
| `B` | `uniform` | 73 | `ld1-paw-psl-high-stock` | `selected_qualified` | 5 / xfer=0 | training budget exhausted |
| `B` | `uniform` | 109 | `ld1-paw-psl-high-stock` | `selected_qualified` | 5 / xfer=0 | training budget exhausted |
| `B` | `adaptive_no_transfer` | 37 | `ld1-nc-psl-high-stock` | `no_verified_candidate` | 5 / xfer=0 | failed_cases=test-a(zb-wide),test-b(zb-wide) |
| `B` | `adaptive_no_transfer` | 73 | `ld1-paw-psl-high-stock` | `selected_qualified` | 5 / xfer=0 | training budget exhausted |
| `B` | `adaptive_no_transfer` | 109 | `ld1-paw-psl-high-stock` | `selected_qualified` | 5 / xfer=0 | training budget exhausted |
| `B` | `adaptive_with_transfer` | 37 | `ld1-nc-psl-high-stock` | `no_verified_candidate` | 5 / xfer=0 | failed_cases=test-a(zb-wide),test-b(zb-wide) |
| `B` | `adaptive_with_transfer` | 73 | `ld1-paw-psl-high-stock` | `selected_qualified` | 5 / xfer=0 | training budget exhausted |
| `B` | `adaptive_with_transfer` | 109 | `ld1-paw-psl-high-stock` | `selected_qualified` | 5 / xfer=0 | training budget exhausted |
| `B` | `published_library_pubcut` | 37 | `lib-psl031-paw-pubcut` | `selected_qualified` | 3 / xfer=0 | training budget exhausted |
| `Sr` | `stock_per_engine` | 37 | `oncvpsp-nc-sg15-stock` | `selected_qualified` | 5 / xfer=0 | training budget exhausted |
| `Sr` | `single_engine_bayesian` | 37 | `oncvpsp-nc-sg15-stock` | `baseline_qualified` | 3 / xfer=0 | training budget exhausted |
| `Sr` | `single_engine_bayesian` | 73 | `oncvpsp-nc-sg15-stock` | `baseline_qualified` | 3 / xfer=0 | training budget exhausted |
| `Sr` | `single_engine_bayesian` | 109 | `oncvpsp-nc-sg15-stock` | `baseline_qualified` | 3 / xfer=0 | training budget exhausted |
| `Sr` | `uniform` | 37 | `oncvpsp-nc-sg15-stock` | `selected_qualified` | 3 / xfer=0 | training budget exhausted |
| `Sr` | `uniform` | 73 | `oncvpsp-nc-sg15-stock` | `selected_qualified` | 3 / xfer=0 | training budget exhausted |
| `Sr` | `uniform` | 109 | `oncvpsp-nc-sg15-stock` | `selected_qualified` | 3 / xfer=0 | training budget exhausted |
| `Sr` | `adaptive_no_transfer` | 37 | `oncvpsp-nc-sg15-stock` | `selected_qualified` | 2 / xfer=0 | training budget exhausted |
| `Sr` | `adaptive_no_transfer` | 73 | `oncvpsp-nc-sg15-stock` | `selected_qualified` | 3 / xfer=0 | training budget exhausted |
| `Sr` | `adaptive_no_transfer` | 109 | `oncvpsp-nc-sg15-stock` | `selected_qualified` | 3 / xfer=0 | training budget exhausted |
| `Sr` | `adaptive_with_transfer` | 37 | `oncvpsp-nc-sg15-stock` | `selected_qualified` | 3 / xfer=0 | training budget exhausted |
| `Sr` | `adaptive_with_transfer` | 73 | `oncvpsp-nc-sg15-stock` | `selected_qualified` | 3 / xfer=0 | training budget exhausted |
| `Sr` | `adaptive_with_transfer` | 109 | `oncvpsp-nc-sg15-stock` | `selected_qualified` | 3 / xfer=0 | training budget exhausted |
| `Se` | `single_engine_bayesian` | 37 | `oncvpsp-nc-sg15-stock` | `selected_qualified` | 5 / xfer=0 | training budget exhausted |
| `Se` | `single_engine_bayesian` | 73 | `oncvpsp-nc-sg15-stock` | `selected_qualified` | 5 / xfer=0 | training budget exhausted |
| `Se` | `single_engine_bayesian` | 109 | `oncvpsp-nc-sg15-stock` | `selected_qualified` | 5 / xfer=0 | training budget exhausted |
| `Se` | `uniform` | 37 | `ld1-us-psl-031-stock` | `selected_qualified` | 3 / xfer=0 | training budget exhausted |
| `Se` | `uniform` | 73 | `oncvpsp-nc-sg15-stock` | `selected_qualified` | 4 / xfer=0 | training budget exhausted |
| `Se` | `uniform` | 109 | `oncvpsp-nc-sg15-stock` | `selected_qualified` | 4 / xfer=0 | training budget exhausted |
| `Se` | `adaptive_no_transfer` | 37 | `ld1-us-psl-031-stock` | `selected_qualified` | 3 / xfer=0 | training budget exhausted |
| `Se` | `adaptive_no_transfer` | 73 | `oncvpsp-nc-sg15-stock` | `selected_qualified` | 4 / xfer=0 | training budget exhausted |
| `Se` | `adaptive_no_transfer` | 109 | `oncvpsp-nc-sg15-stock` | `selected_qualified` | 4 / xfer=0 | training budget exhausted |
| `Se` | `adaptive_with_transfer` | 37 | `ld1-us-psl-031-stock` | `selected_qualified` | 3 / xfer=0 | training budget exhausted |
| `Se` | `adaptive_with_transfer` | 73 | `oncvpsp-nc-sg15-stock` | `selected_qualified` | 4 / xfer=0 | training budget exhausted |
| `Se` | `adaptive_with_transfer` | 109 | `oncvpsp-nc-sg15-stock` | `selected_qualified` | 4 / xfer=0 | training budget exhausted |
| `Se` | `published_library_pubcut` | 37 | `lib-psllow-paw-pubcut` | `selected_qualified` | 5 / xfer=0 | training budget exhausted |
| `Ba` | `stock_per_engine` | 37 | `oncvpsp-nc-sg15-stock` | `no_verified_candidate` | 4 / xfer=0 | command timed out |
| `Ba` | `published_library` | 37 | `lib-sssp-pslhigh-matched` | `no_verified_candidate` | 3 / xfer=0 | command timed out |
| `Ba` | `single_engine_bayesian` | 37 | `oncvpsp-nc-sg15-stock` | `no_verified_candidate` | 2 / xfer=0 | command timed out |
| `Ba` | `single_engine_bayesian` | 73 | `oncvpsp-nc-sg15-stock` | `no_verified_candidate` | 2 / xfer=0 | command timed out |
| `Ba` | `single_engine_bayesian` | 109 | `oncvpsp-nc-sg15-stock` | `no_verified_candidate` | 2 / xfer=0 | command timed out |
| `Ba` | `uniform` | 37 | `oncvpsp-nc-sg15-stock` | `no_verified_candidate` | 2 / xfer=0 | command timed out |
| `Ba` | `uniform` | 73 | `oncvpsp-nc-sg15-stock` | `no_verified_candidate` | 2 / xfer=0 | command timed out |
| `Ba` | `uniform` | 109 | `oncvpsp-nc-sg15-stock` | `no_verified_candidate` | 2 / xfer=0 | command timed out |
| `Ba` | `adaptive_no_transfer` | 37 | `oncvpsp-nc-sg15-stock` | `no_verified_candidate` | 2 / xfer=0 | command timed out |
| `Ba` | `adaptive_no_transfer` | 73 | `oncvpsp-nc-sg15-stock` | `no_verified_candidate` | 2 / xfer=0 | command timed out |
| `Ba` | `adaptive_no_transfer` | 109 | `oncvpsp-nc-sg15-stock` | `selected_qualified` | 2 / xfer=0 | training budget exhausted |
| `Ba` | `adaptive_with_transfer` | 37 | `oncvpsp-nc-sg15-stock` | `no_verified_candidate` | 2 / xfer=0 | command timed out |
| `Ba` | `adaptive_with_transfer` | 73 | `oncvpsp-nc-sg15-stock` | `no_verified_candidate` | 2 / xfer=0 | command timed out |
| `Ba` | `adaptive_with_transfer` | 109 | `oncvpsp-nc-sg15-stock` | `no_verified_candidate` | 2 / xfer=0 | command timed out |
| `Ba` | `published_library_pubcut` | 37 | `lib-sssp-pslhigh-pubcut` | `no_verified_candidate` | 3 / xfer=0 | command timed out |
| `B` | `native_fhi98pp_nc` (`abinit`) | - | `fhi98pp/nc` | `reference_failed` | native | err=17.2953 meV/at; ABINIT error 3.4591 exceeded reference tolerance |
| `Se` | `native_adpack_nc` (`openmx`) | - | `adpack/nc` | `unconverged_numerical_drift` | native | err=2.9891 meV/at; OPENMX convergence drift 2.1089 exceeded tolerance |
