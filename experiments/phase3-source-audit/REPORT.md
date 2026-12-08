# Phase 3 Source Audit Report (All Nine Engines)

Generated strictly from isolated builds ([builds_manifest.json](file:///home/mammadzi/Pseudo%20Maker/pseudoforge/experiments/phase3-source-audit/builds_manifest.json)) and checkpointed runs ([audit_results.json](file:///home/mammadzi/Pseudo%20Maker/pseudoforge/experiments/phase3-source-audit/audit_results.json)).

## Scope and Separation of Concerns

- **Upstream pinning & isolation**: Every buildable archive in `engines-src/MANIFEST.txt` plus local `/home/mammadzi/Pseudo Maker/fhi98PP.zip` was SHA-256 verified and built inside isolated prefixes (`PF_BUILD_ISOLATED=1`, `PF_BUILD_PREFER_ARCHIVE=1`) comparing unpatched stock (`PF_BUILD_UNPATCHED=1`), patched source, and isolated compiler/mixing variants (`26/26` expected-buildable variants succeeded; `adpack/stock` failed as expected under strict `-std=c99` without `0001`).
- **Consumer convergence note**: All `eval_qe`/`eval_native` runs here intentionally used a fast fixed `[6,6,6] -> [10,10,10]` k-mesh ladder against a `0.005 meV/atom` tolerance (`0.2 * 0.005 = 0.001 meV/atom` drift gate) solely to separate pseudopotential accuracy (`err_meV_atom`) from k-mesh underconvergence (`DEF-010`, repaired in Phase 4).
- **Executable parity fixes (`lib/build.sh`)**: Fixed `build_uspp()` to compile and install `Utils/reform.x` directly beside `runatom.x` (replacing manual symlink workarounds via `rm -f` before `cp -f` in `build_install_binaries`), added `-cpp` for GTH `atom.f`, added `LDFLAGS` propagation for `fhi98pp`, added `python3 -m zipfile` fallback in `build_extract()`, and enforced `PF_BUILD_UNPATCHED=1` requires `PF_BUILD_ISOLATED=1`.

## Nine-Engine Summary

| Engine | License / Redistribution | Defect / Source Fix (Before -> After) | Compiler / Optimization | Si Downstream & Controls | Host Decision |
| --- | --- | --- | --- | --- | --- |
| **oncvpsp** | GPL-3.0 | badxc rc=0 (raw binary garbage) -> rc=1 (-106012 printed cleanly); debl=0 rc=2 (SIGFPE/backtrace) -> rc=1 (clean STOP 1) | -O2 -ffast-math (3.3856s) vs -O3 -fno-fast-math (3.8589s) on Fe; Si UPF max_abs_diff=7.10e-08; Si QE err=2.0756 meV/atom identical | QE PBE Si error 2.0756 meV/atom (stock == patched == o3_ieee; aggressive tuned_deck rcut=0.94/qcut=8.0 failed pspot rc=1) | ADOPTED 0001; retain upstream -O2 -ffast-math with Libxc; rebuilt host oncvpsp.x/nr/r |
| **uspp** | GPL-2.0-or-later | Missing Utils/reform.x in build_uspp prevented UPF conversion in clean prefixes; pssubs.f 6 internal exit(0) guards converted to exit(1) (front-end rinner/rcmax bounds hit readin/scpgef rc=1 first) | -O2 (2.7119s) vs -O3 (2.6612s, ratio=1.019); upf_max_diff=0.0 | QE PBE Si error 0.7147 meV/atom (stock == patched == o3); tuned rcut-scale 0.90 degraded error to 158.9341 meV/atom | ADOPTED 0001 + build_uspp reform.x fix; retain -O2; rebuilt host runatom.x + reform.x |
| **fhi98pp** | Restricted upstream license (not redistributed in repo) | Invalid fort.22 pseudotype: stock rc=0 -> patched rc=1 | -O2 (1.4012s) vs -O3 (1.4002s, ratio=1.001); cpi_max_diff=0.0 | ABINIT Si CPI error 2.0963 meV/atom (stock == patched == o3); Al CPI control identical (92b633af41a2) | ADOPTED 0001 + LDFLAGS; retain -O2; keep local restricted build instructions; rebuilt host fhipp.x/pslp.x |
| **opium** | GPL-2.0 | Fe FHI d-shell gap: stock rc=1 -> patched rc=0; Broken BESSEL scratch: stock rc=0 -> patched rc=1 | Isolated Fe timing (-O2,mix=0.9,maxit=1000 1.8482s vs -O3,mix=0.3,maxit=15000 1.8631s, ratio=0.992) | QE PBE Si error 36.2054 meV/atom (stock == patched == o3_mix); rcut-scale 0.94/qcut=7.5 gave 36.5743 meV/atom | ADOPTED 0001+0002; REJECTED -O3+mix=0.3+maxit=15000 hardcoded change (no gain); rebuilt host opium |
| **gth** | GPL-2.0-or-later | Warnings 22->10; atom.ae max_diff(-cpp)=2.02e-05; --refit-seed stock=False -> patched=True; missing atom.ae rc=0 -> rc=1 | -O2 (18.0061s) vs -O3 (17.8962s, ratio=1.006); bit-identical refit SHA at seed=73 | CP2K 5x5x5 Si error improved 0.335 -> 0.3034 -> 0.296 meV/atom; ABINIT 3.7148 -> 3.6685 meV/atom | ADOPTED -cpp + 0001 + 0002; retain -O2; rebuilt host atom.x + pseudo.x |
| **atompaw** | GPL-3.0 | Unrecognized BADCMD rc=0 -> rc=1; unsupported UPFOUT rc=0 -> rc=1 | Upstream -O3 (3.3136s) vs -O2 (3.7805s, -O3 12.4% faster); identical Si QE accuracy | QE PBE Si error 1.8872 meV/atom (stock == patched == o2); tuned rcut-scale 0.92 gave 2.3725 meV/atom; Li r2SCAN nonrel control rc=0 on stock & patched | ADOPTED 0001; retain upstream -O3; rebuilt host atompaw + atompaw_aeonly |
| **ape** | GPL-2.0-or-later | EigenSolverTolerance=-1.0 fatal error: stock rc=0 -> patched rc=1; atom_ps_inc.F90 added missing write_fatal(1) check | Upstream -O3 (2.7632s) vs -O2 (2.741s, ratio=1.008) | Stock pseudoforge-auto Si hit 3s ghost state (rc=1); tuned rcut-scale 0.92 cleared ghost (rc=0, QE err=77.5405 meV/atom); unaffected C control identical (621fd7342861) | ADOPTED 0001; retain upstream -O3; rebuilt host ape |
| **adpack** | GPL-2.0-or-later | Upstream strict -std=c99 build fails without 0001 (True); BHS multistate exit: stock_compat rc=0 -> patched rc=1; host Oct-28 build lacked 0003 algorithmic optimization & exit(EXIT_FAILURE) fixes | Be (Grid_Num=10000) VPS: pre0003 22.679s -> 0003 5.5167s (4.111x speedup); Be PAO 80.72s -> 37.28s; Ge VPS 127.25s -> 46.52s | Be VPS max_abs_diff=1.03e-08, PAO=7.20e-12; Ge Pseudo.Potentials max_diff=4.38e-09 (log.deri pole rel_diff=8.7e-09); Ge OpenMX convergence drift 0.0016955371997084967 matched to 16 digits | ADOPTED 0001+0002+0003; rebuilt host adpack |
| **ld1** | GPL-2.0-or-later | Malformed namelist &input badkey=1 exits rc=1 cleanly; cached qe-7.5.tar.gz is truncated at 51M so source recompilation is intentionally blocked/infeasible locally | N/A (prebuilt host /opt/espresso/7.6/ld1.x) | QE PBE Si errors: nc_stock=5.2551, us_stock=0.0411, paw_stock=0.0396 meV/atom; note all eval_qe runs flagged drift from fixed [6,6,6]->[10,10,10] k-mesh step vs 0.001 meV/atom check (addressed in Phase 4 DEF-010) | BINARY-ONLY HOST ASSET; no wrapper/source hacks; parameter tuning evaluated via native CLI controls |

## Rebuilt Host Binaries (`~/.pseudoforge/engines/bin/` & `/opt/espresso/7.6/ld1.x`)

| Engine | Binary | SHA-256 |
| --- | --- | --- |
| oncvpsp | `oncvpsp.x` | `16857d8a4978b1a89fe42b857f57b12e0a00d909a5ea544e905f4b9a72367cff` |
| uspp | `runatom.x` | `bd839fe50c1f7928f1adcb19efa08ca3feaf5e140751feb8b35b17b352b19e0e` |
| uspp | `reform.x` | `44c975cb16861a6da0d95b48b3ad46683f4586a23ca3ef4a144c3b5fee59415f` |
| fhi98pp | `fhipp.x` | `6c9fadfebfacf424bf96db11d8a6618e8b8c927d0b9996679929088455fd928c` |
| fhi98pp | `pslp.x` | `6fd4ff7642c6aa7efa9d3014f2e00785a7c8f4551165ba47f94db1729156c28c` |
| opium | `opium` | `e6662624e54f0aad21586cf35d7d159fffe7ee8a63b818a4a768cb797740ec0d` |
| gth | `pseudo.x` | `8b2590e75d6359507d1b5da87666c1993b9b7a1f93d572ab05fb4c6154de5c4e` |
| gth | `atom.x` | `5240df1a66ac61e91bc2b1315ac6d2118bc8c019eab2756365c518c78043b56c` |
| atompaw | `atompaw` | `8599ec6f07c0cfbad3f263a99a6b25a8b8d7cd7d69c09c51d9cff85546434ebe` |
| atompaw | `atompaw_aeonly` | `3f85427ce0e6eb351f08bfb0b453d34a66e59331514bedc63e49b1d6a91de8c5` |
| ape | `ape` | `838b538a540d08b3b146e9f515f90a2b64cda813a6de43086663c21055fea862` |
| adpack | `adpack` | `41c65f61d44a6f7badce448af9a2dac23a91a427cbda9a189b2d45b9268064cf` |
| ld1 | `ld1.x` | `7de3694ef3fd50cd13efb9f799c9a4ca1b2d79296c401addda6e0c68cae81afa` |

## Per-Engine Details & Honest Rejections

- **ADPACK (`0001 + 0002 + 0003`)**: Profiled `gprof` hotspot showed `Hartree.c` + binary search `dVF` inside `Hamming_O.c` / `Hamming_I.c` (221.8M calls, 70.3% CPU) and repeated trig in `Log_DeriF.c`. `0003` switched Hartree to $O(N)$ prefix sums, fixed `Gauss_Legendre.c` `sizeof(double)*n` cache allocation, replaced `dVF` binary search with $O(1)$ neighbor indexing + fused Hamming predictor-corrector, vectorized logarithmic derivative stencils, and fixed silent `exit(0)` aborts in `All_Electron.c`, `Init_VPS.c`, and `TM.c`. Measured `Be` (`Grid_Num=10000`) median runtime dropped `22.679s -> 5.5167s` (`4.111x` speedup), `Be` PAO generation `80.72s -> 37.28s`, and `Ge` VPS `127.25s -> 46.52s`, while `Ge` `<Pseudo.Potentials>` matched within `4.38e-09` (`<VPS>` log-derivative diagnostic tangent pole `8.14e5` = `8.7e-09` relative) and `Ge` OpenMX crystal convergence drift matched to all 16 reported digits (`0.0016955371997084967`).
- **ONCVPSP (`0001`)**: Fixed out-of-bounds `na(ii),la(ii)` indexing in error reporting, fixed `(t8,a)` format bug dumping garbage bytes in `upfout.f90` for unsupported Libxc functionals, fixed `debl=0` crash (`SIGFPE` `rc=2 -> STOP 1` `rc=1`), and converted error stops to `stop 1`. Kept upstream `-O2 -ffast-math` + Libxc (`Fe` `3.3856s` vs `-O3 -fno-fast-math` `3.8589s`, Si UPF `max_abs_diff = 7.10e-08`, identical `2.0756 meV/atom`).
- **GTH (`-cpp + 0001 + 0002`)**: Adding `-cpp` on `atom.f` eliminated 12 illegal preprocessor directive warnings (`22 -> 10`) and prevented both `#if defined(_LD1)` and `#if defined(_NIST)` constants from taking effect simultaneously (`atom.ae` `max_abs_diff = 2.02e-05`). `0002` turned `pseudo.f` error stops into `stop 1` (`rc=0 -> rc=1`). Native deck tuning (`--refit-cycles 10 --engine-option fit.eigenvalue_weight=2.0` at `--refit-seed 73`) improved converged `5x5x5` CP2K Si error (`0.335 -> 0.3034 -> 0.296 meV/atom`). Rejected `-O3` (`18.01s vs 17.90s`, zero improvement, bit-identical output).
- **USPP (`0001` + `reform.x` build fix)**: Compiled/installed `Utils/reform.x` beside `runatom.x` in `lib/build.sh`. Converted 6 `pssubs.f` internal `call exit(0)` guards to `call exit(1)` (honestly noting front-end `readin`/`scpgef` checks already caught test out-of-bounds inputs at `rc=1`). Retained `-O2` (`2.71s vs 2.66s`, `upf_max_diff = 0.0`).
- **fhi98PP (`0001` + `LDFLAGS`)**: Fixed silent `stop -> stop 1` on bad `fort.22` (`rc=0 -> rc=1`) without altering `pslp.x` or `cpi` bytes (`cpi_max_diff = 0.0`). Preserved restricted local-source redistribution boundary.
- **OPIUM (`0001 + 0002`)**: Verified `0001` fixes `Fe` `d`-shell `fhi` writer failure (`stock rc=1 -> patched rc=0`) and `0002` makes broken `BESSEL` exit `rc=1` instead of `rc=0`. Explicitly **rejected** isolated `-O3 + maxit=15000 + mixing=0.3` source changes (Fe timing `1.8482s vs 1.8631s`, identical `36.2054 meV/atom`).
- **AtomPAW (`0001`)**: Fixed `BADCMD` (`rc=0 -> rc=1`) and unsupported `UPFOUT` (`rc=0 -> rc=1`) silent exits. Retained upstream `-O3` (`3.3136s` vs `-O2` `3.7805s`, 12.4% faster, identical `1.8872 meV/atom`). Verified `Li` `r2SCAN` `-r nonrel` passes identically (`rc=0`).
- **APE (`0001`)**: Fixed fatal `write_fatal` exit code (`EigenSolverTolerance = -1.0`: `rc=0 -> rc=1`) and missing `write_fatal(1)` call in `atom_ps_inc.F90`. Note `pseudoforge-auto` stock Si hit a `3s` ghost state (`rc=1`) cleared cleanly by `--rcut-scale 0.92` (`rc=0`), while `C` control matched identically.
- **LD1 (`ld1.x`)**: Documented `/opt/espresso/7.6/ld1.x` as a binary-only host asset (cached `qe-7.5.tar.gz` truncated at 51M; inspected pre-EOF `atomic/src` confirming non-zero `errore` exit). Benchmarked stock/tuned `NC`/`US`/`PAW` (`us_stock = 0.0411 meV/atom`, `paw_stock = 0.0396 meV/atom`).

## Verification & Regression Commands

```bash
./tests/test_engine_patches.sh   # 25 passed, 0 failed, 0 skipped
./tests/test_gth.sh              # 23 passed, 0 failed, 1 skipped
./tests/test_engine_matrix.sh    # 36 passed, 0 failed, 0 skipped
```
