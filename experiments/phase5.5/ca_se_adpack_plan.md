# Phase 5.5 Step 2a Plan: Root-Cause Investigation of `CaSe` / `adpack` (`openmx`) Drift

**Status**: DESIGNED ONLY (read-only preparation while `barium-BaSe` Phase 5 confirmatory campaign completes; **do NOT execute until `task-14010` exits**).

## 1. Observed Failure Receipt to Preserve
- Cached artifact: `~/.cache/pseudoforge/phase5-confirmatory/runs/selenium-CaSe/native_adpack_nc/native_result.json`
- Recorded Phase 5 metrics (`adpack/nc` full-Dirac `Se` in OpenMX `4.0`, companion `Ca_adpack_adpack` on `CaSe` rocksalt):
  - `passes = False`
  - `error_meV_atom = 2.9891 meV/atom` (below the 5 meV/atom accuracy target)
  - `drift = 0.421783` (**`2.1089 meV/atom`** > `1.0 meV/atom` drift gate) -> `failure_stage = "unconverged_numerical_drift"`
  - Cached level-by-level OpenMX `delta/atom` (`train-b - train-a`):
    - `base` (`180 Ry`, `[6,6,6]` k-mesh): `32.2604 meV/at`
    - `level-1` (`240 Ry`, `[6,6,6]` k-mesh): `30.8329 meV/at` (`-1.4275 meV/at` purely from real-space grid cutoff `180 -> 240 Ry`)
    - `level-2` (`300 Ry`, `[8,8,8]` k-mesh): `30.1515 meV/at` (`-0.6814 meV/at` across `240->300 Ry` + `[6,6,6]->[8,8,8]`)
- Cached ADPACK generation log (`Se.log`):
  - Exited cleanly (`gen_rc = 0`) and wrote `Se_CA11.vps`,
  - Triggered **20 `Log_DeriF.c` non-convergence warnings** (`SO=1 L=0`: 17 points `-2.0..1.8 Ha` with `dif <= 5.56e-5 > 1.0e-5`; `SO=1 L=2`: 3 points with `dif <= 1.52e-5`), plus large unoccupied `L=3` log-derivative discrepancy (`I0 = 20.6331` / `20.2056`).

## 2. Diagnostic Hypotheses & Pre-Designed Experiments (`diagnose_case_adpack.py`)

1. **Test 2a-1: Pure OpenMX Real-Space Grid Cutoff Ladder (`350 / 400 / 450 Ry`)**:
   - Evaluate `CaSe` `train-a` & `train-b` at **fixed** `k_mesh=[8,8,8]` across `scf.energycutoff in {180, 240, 300, 350, 400, 450} Ry` AND separately compare `k_mesh=[6,6,6]` vs `[8,8,8]` at fixed `300 Ry`.
   - **Decision Rule**: If `350 -> 400` and `400 -> 450 Ry` incremental drift drops below `0.5 meV/atom` (or `0.3 meV/atom`), then `180/240/300 Ry` in `campaign.py` was **under-converged schedule**, NOT an unrecoverable ADPACK physics failure — and we fix the OpenMX evaluation ladder. If it stays noisy or fails to converge even at `450 Ry`, inspect PAO/VPS generation.

2. **Test 2a-2: ADPACK Radial Output & Internal Grid / `ASIZE1=20000` Check**:
   - Note that `Se_CA11` stock sets `grid.num = 12000` (below `ASIZE1 = 20000` in `adpack.h:14`, so NOT saturating `ASIZE1`!), whereas `grid.num.output = 500` writes a coarse 500-point `.vps` table (`grid.num.output` max = `ASIZE1 = 20000`).
   - Test `grid.num = 19999` vs `12000` and `grid.num.output = 2000` / `4000` vs `500` to quantify whether coarse output spline resampling (`500` points) contributes to real-space eggbox/grid sensitivity. Also verify explicit refusal when requesting `grid.num = 20001` (`> ASIZE1=20000`).

3. **Test 2a-3: `Log_DeriF.c` Non-Convergence Inspection (vs `Zr` finding)**:
   - Compare `Se` (`20` warnings, `SO=1 L=0` `dif <= 5.56e-5`) vs `Zr` (`30` warnings, `L=0` `dif <= 3.0e-5`, plus `L=1` `I0=23171/286162`).
   - Diagnose why `Log_DeriF.c:275,312` (`dif_c < 1.0e-5`, `max_iter=500`, damped `mixing 0.01 -> 1e-4` simple mixing) stalls asymptotically near `1e-5..5e-5` on separable Kleinman-Bylander multi-projector iterations — and verify numerically whether raising `Log_DeriF.c` iteration limit or using Aitken/Pulay acceleration alters the pseudopotential itself (Note: `Log_DeriF.c` runs *after* pseudization solely for diagnostic printing, so it cannot explain OpenMX solid-state drift unless the underlying Blochl/MBK projectors have ghost/high-cutoff Fourier components, OR `Log_DeriF` false-positives block atomic precheck!).

4. **Test 2a-4: Same-Reference Head-to-Head (`Elk highq` + `ACWF` separately)**:
   - Compare `CaSe` across `adpack/openmx` (at converged cutoffs), `oncvpsp/qe` (`0.596 meV/at`), and `ld1/qe` (`1.039 meV/at`), computing both absolute split errors AND Birch-Murnaghan Δ-factor against converged `Elk highq` AND `ACWF` separately.
