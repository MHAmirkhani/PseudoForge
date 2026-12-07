# Phase 2 Report: Reference Acquisition & 5-Consumer Parity

**Summary archive:** [summary.json](file:///home/mammadzi/Pseudo%20Maker/pseudoforge/experiments/phase2-consumer-parity/summary.json)  
**Verification script:** [verify_parity.py](file:///home/mammadzi/Pseudo%20Maker/pseudoforge/experiments/phase2-consumer-parity/verify_parity.py)

## 1. Solver & Reference Discovery (`DEF-007` Resolved Locally)

Durable user wrappers are staged in `~/.pseudoforge/bin/` alongside `pw.x`, and `lib/doctor.sh`, `tools/pf_consumer.py`, `tools/pf_elk_reference.py`, and `tools/pf_native_screen.py` automatically discover, enrich runtime library/data env vars (`LD_LIBRARY_PATH`, `CP2K_DATA_DIR`, `OMPI_MCA_btl=^uct`), and fingerprint each executable with SHA-256:

| Solver | Discovered Path | Short SHA-256 | Data / Basis Discovery |
| --- | --- | --- | --- |
| `pw.x` | `/home/mammadzi/.pseudoforge/bin/pw.x` | `2898d74916f0` | QE UPF path |
| `elk-lapw` | `/home/mammadzi/.pseudoforge/bin/elk-lapw` (`10.4.9`) | `98a06b350d82` | `~/.cache/pseudoforge/elk-test/root/usr/share/elk-lapw/species` |
| `abinit` | `/home/mammadzi/.pseudoforge/bin/abinit` (`10.0.3`) | `7a3188a4bee0` | Native `.fhi` / `.psp10` staging |
| `cp2k` | `/home/mammadzi/.pseudoforge/bin/cp2k.psmp` (`2025.2`) | `29567dde9f88` | `~/.cache/pseudoforge/cp2k-test/root/usr/share/cp2k/BASIS_MOLOPT_UZH` |
| `openmx` | `/home/mammadzi/.pseudoforge/bin/openmx` (`4.0`) | `4629d8a45300` | `.../DFT_DATA19/PAO` (or ADPACK companion `.pao`) |
| `pyscf` | `~/.cache/pseudoforge/panel-runtime/ae/bin/python` (`2.15.1`) | `fa67443527ed` | `libxc 7.1.2`, `sfx2c1e`, `def2-tzvp`/`def2-qzvp` |

## 2. Reference Registry, 118-Element Coverage & Replay

- Implemented `tools/pf_reference_registry.py` (`ReferenceRegistry`, `build_coverage_map`, `record_elk_run`, `evaluate_pyscf_molecular_reference`) and verified with `tests/test_reference_registry.py` (3/3 passing).
- Coverage map spans all **118** IUPAC elements: **103** supported (`Z=1..103` in `data/elements/table.tsv`), **15** superheavy elements (`Rf`..`Og`, `Z=104..118`) explicitly disclosed as absent/unsupported.
- **Elk AE reference verification**:
  - Reused cached `elk-v1` points for `Si` (`full` relativity, `diamond` `c94 - eq = 0.00331126 Ry` / 2 atoms, drift `0.0750 meV/atom`).
  - Verified `--material-reference .../protocol.json` imported replay (`import_replay_ok: true`).
  - Verified fresh uncached `elk_ref.point()` execution on isolated cache + deterministic registry entry registration (`fresh_registry_checksums_ok: true`).
  - Empirical metallic convergence finding during uncached `Si fcc` probe: `6->8` (`19.063 meV/atom`), `8->10` (`2.227 meV/atom`), `14->16` (`1.189 meV/atom`), `16->18` (`2.659 meV/atom`), `18->20` (`3.296 meV/atom` at `swidth = 0.00225 Ha`), illuminating why coarse `8->12` checks can alias on metallic `fcc` Si (`DEF-010`).
- **PySCF molecular AE cross-check (`SiH4`, PBE, `sfx2c1e`, RKS)**:
  - `def2-tzvp / grid=4`: `-584.53106463 Ry` (`4.94s`).
  - `def2-qzvp / grid=5`: `-584.60734635 Ry` (`30.55s`), basis/grid force drift `0.000492 Ry/bohr`.

## 3. Defects Uncovered & Fixed in Consumer Parity

1. **CP2K 2025.2 output & convergence parity (`tools/pf_consumer.py`)**:
   - CP2K `2025.2` changed stdout from `ENERGY| Total FORCE_EVAL ( QS ) energy (a.u.):` to `[hartree]` with no colon; `_parse_cp2k_output()` now accepts both and parses `[bar]` analytical stress (`1 bar = 1e-3 kbar`) and `ATOMIC FORCES in [a.u.]`.
   - `evaluate_cp2k_protocol()` now honors `k_mesh` per convergence level (`levels_spec`), emits `&SMEAR ON` / `FERMI_DIRAC` when QE geometry uses smearing, and dynamically selects an existing basis alias (`select_cp2k_basis_name`) matched to element, valence, and XC (`BASIS_MOLOPT_UZH` vs `BASIS_MOLOPT`).
2. **OpenMX PAO basis selection (`tools/pf_consumer.py`)**:
   - Fixed `find_pao_basis()` which previously matched `glob(f"{symbol}[0-9]*.pao")` and could pick alloy files (`C5Si5.pao`) or diffuse/core-hole variants (`Si8.0H.pao`, which produced `643 meV/atom` error and `33.1x` drift at 180->240 Ry) instead of standard pure single-species bases (`Si8.0.pao`, `C6.0.pao`). Also added `pao_dir="companion"` support for Phase-1 ADPACK `.pao` outputs.
3. **Separate resource accounting (`tools/pf_native_screen.py`, `tools/pf_material_search.py`)**:
   - Added separate `reference_*`, `setup_*`, `generation_*`, `material_assessment_*`, and `failure_*` wall and child-CPU buckets alongside `training_trial_*` and `qualifying_*`.

## 4. Shared `Si` Diamond Parity Results (vs Elk `0.001656 Ry/atom` = `22.526 meV/atom`, tol `5 meV/atom`)

| Path | Consumer | Basis / Cutoff Ladder | Error (meV/atom) | Drift (`drift` / norm) | Wall Base (s) | Child CPU (s) | Outcome |
| --- | --- | --- | --- | --- | --- | --- | --- |
| `oncvpsp` UPF | `qe` (`pw.x`) | PW `60->75 Ry`, `6³->10³` | `2.076` | `0.634` | `8.99` | tracked in `pf_material_search` | `PASS` |
| `fhi98pp` CPI | `abinit` (`fmt=6`) | PW `50->65 Ry`, `6³->10³` | `2.096` | `0.114` | `7.88` | `35.29` | `PASS` |
| `cp2k-gth` GTH | `abinit` (`fmt=10`) | PW `50->65 Ry`, `6³->10³` | `3.720` | `0.126` | `7.36` | `35.41` | `PASS` |
| `cp2k-gth` GTH | `cp2k` (`2025.2`) | `DZVP-MOLOPT-PBE-GTH-q4`, `300->400 Ry`, `4³->5³` | `0.340` (`5³`) | `0.352` (change `1.760` at `4³->5³`) | `85.66` | `225.66` | `unconverged_numerical_drift` (`4³` under-converged vs `5³`) |
| `Si_PBE19.vps` | `openmx` (`4.0`) | `Si8.0` (`s2p2d1f1`), `240->320 Ry`, `6³` | `3.915` | `0.0018` | `99.19` | `215.88` | `PASS` |

- Companion ADPACK VPS+PAO verification (`Be`, `pz`, `full`, `--format openmx,openmx-pao`): both `.vps` (`204727...`) and `.pao` (`0f7577...`, `s2p2d1f1`) generated cleanly.
- Native-screen cohort accounting check (`pf_design.py --target Si --stocks-only --optimize --engines oncvpsp,fhi98pp`): cleanly separated `setup_wall_seconds=12.62s`, `reference_wall_seconds=0.042s`, `generation_wall_seconds=4.98s` (`4.82s` CPU), `material_assessment_wall_seconds=33.40s` (`30.11s` CPU), and `failure_wall_seconds=39.44s` (`35.73s` CPU).
