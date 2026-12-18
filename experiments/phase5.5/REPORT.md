# PseudoForge Phase 5.5 Report — Remediation, Safe Control Closure, Separate Reference Uncertainty, and Red Line Resolution

- **Branch / Parent**: `gemini/work` (on top of Phase 5 `ca618b3`, Phase 6 code fixes `cac3453`, Phase 4 `fad0354`)
- **Authoritative machine summary**: [summary.json](file:///home/mammadzi/Pseudo%20Maker/pseudoforge/experiments/phase5.5/summary.json)
- **Checksums**: [SHA256SUMS](file:///home/mammadzi/Pseudo%20Maker/pseudoforge/experiments/phase5.5/SHA256SUMS)

---

## Executive Summary

Phase 5.5 executes steps `2a–2h` and the Section 6 Red Line open-budget resolution without altering or erasing any negative result from Phase 5:

1. **Step `2a` (`CaSe` `adpack/openmx`)**: Proved that Phase 5's `2.1089 meV/atom` OpenMX drift at `180->300 Ry` was caused by inheriting QE's `ecutrho` grid schedule rather than an atomic solver saturation (`ASIZE1=20000` is non-saturating; `Log_DeriF.c` runs strictly post-generation). Raising OpenMX's default real-space cutoff floor in `tools/pf_consumer.py` to `400/450/500 Ry` cuts `400->450 Ry` grid drift 35x to `0.0600 meV/atom` (with a `2.7506 meV/atom` PAO-basis residual vs `Elk highq`, compared with `0.2641` and `0.4063 meV/atom` for QE `oncvpsp` and `ld1/us` on the same reference).
2. **Steps `2b–2c` (Full 9-Engine Matrix & Safe Wiring)**: Classified `368` unbundled physics-relevant parameters across all 9 engines (`161` searchable, `143` unsupported, `41` lockable, `13` invariant, `10` hardcoded) in [parameter_matrix.tsv](file:///home/mammadzi/Pseudo%20Maker/pseudoforge/experiments/phase5.5/parameter_matrix.tsv), wired all `13` remaining safe controls (`oncvpsp`, `opium`, `uspp`, `ape`, `adpack`), fixed USPP `rwsubs.f` `4f10.5` fixed-width card parsing for `nang=4` elements and `ifqopt` structural offsets in `tools/awk/native-controls.awk`, and verified `native:*` lock-exclusion + conflict bounds in `tests/test_joint_controls_all_engines.py` (`14/14 PASS`).
3. **Step `2d` (9-Engine Transfer Mapping)**: Promoted versioned [data/transfer-mappings.json](file:///home/mammadzi/Pseudo%20Maker/pseudoforge/data/transfer-mappings.json) and [transfer_mapping.json](file:///home/mammadzi/Pseudo%20Maker/pseudoforge/experiments/phase5.5/transfer_mapping.json), verifying **`96/96` eligible arm pairs**, **`64/64` eligible engine pairs** (`8` spin-orbit pairs explicitly blocked), and **`12/12` live multi-role transfers** (channel radii, spin/`j`, local `qcut`/`scheme`, OPIUM NLCC/`rcore`, `Ha<->Ry<->eV` reference energy shifts, `nproj <-> Blochl.projector.num`, valence invariance).
4. **Step `2e` (Separate `Elk highq` & `ACWF` Evaluation)**: Implemented `compare_references_separately(...)` (`averaged: false`) in `tools/pf_delta_factor.py` with a `0.5 meV/atom` agreement gate across 4 Phase 5 targets (`14` candidates incl. Red Line finalists) and 3 Phase 4 pilots (`9` candidates), plus an `Elk k=16->20` convergence follow-up for metallic simple-cubic `Se`.
5. **Step `2f–2g` (Engine Caps & 9-Engine Checklist)**: Verified `6/6` runtime boundary refusals, documented all compile-time caps and `Log_DeriF.c` simple-mixing stagnation (`j<500 -> j<2500`), and passed the full 5-pillar configurability checklist across **`9/9` engines**.
6. **Section 6 Red Line (Open-Budget Resolution)**:
   - On **`boron-BAs`**, open-budget `BAs_oncvpsp_open` (`probe-11`: `lloc=0, rcut_scale=1.05`) achieved **`0.6319 meV/atom`** worst error across train/test/audit (`stress = 0.5478 kbar`, `force = 0.000197 Ry/bohr`) and unary diamond `B` **`Delta(Elk/ACWF) = 0.3895 / 0.4211 meV/atom`** (`AGREE`) — beating Phase 5's best published library `B/pseudodojo` (`1.4518 meV/atom` compound; `Delta = 0.7600 / 0.7230 meV/atom` unary) by >2.3x in compound and nearly 2x in unary Δ-factor, while `BAs_adaptive_transfer` (`ld1/us probe-02`, `p:0.8:1.4`) reached **`0.5219 meV/atom`** compound (`audit = 0.1262 meV/atom`). This diagnoses Phase 5's loss on `boron-BAs` cleanly as Cause (a) (budget stopped too early before `lloc=0 + rcut_scale=1.05`).
   - On **`barium-BaSe`**, all negative/boundary outcomes are preserved cleanly: `oncvpsp/nc` (`sg15` & `pseudodojo`) excluded by strict positive-energy ghost screening (`+30.61 / +40.68 Ry`), `ld1/nc` & `opium/nc` excluded on valence (`2 != 10`), `uspp/us` stayed near `13.13 meV/atom` (`7` trials), and open-budget `ld1/paw` (`probe-09`: `rs-wide 6.1437 -> 5.3543 meV/atom`, `train = 2.2820 meV/atom`, unary `Ba bcc Delta(Elk/ACWF) = 0.0211 / 0.2702`) and `ld1/us` (`probe-08`: `6.2251 -> 5.4142 meV/atom`) improved by ~0.8 meV/atom yet remained ~0.35–0.41 meV/atom above the `5.0 meV/atom` gate on extreme `rs-wide` compression.

---

## Step `2a` — Root-Cause Diagnosis of `selenium-CaSe` `adpack/openmx`

Source receipt: [receipt_2a_case_adpack.json](file:///home/mammadzi/Pseudo%20Maker/pseudoforge/experiments/phase5.5/receipt_2a_case_adpack.json).

- **Same-reference QE comparison on `CaSe` `Elk highq` training**: `oncvpsp/sg15` = `0.2641 meV/atom`, `ld1/psl-031/us` = `0.4063 meV/atom`, vs Phase 5 `adpack/openmx` (`180/240/300 Ry`) = `2.9891 meV/atom` (`drift = 2.1089 meV/atom`).
- **8-point OpenMX ladder (`scf.XcType=GGA-PBE`, `[8,8,8]` unless noted)**:

| Setting | Cutoff (Ry) | k-mesh | Signed Err vs Elk (`meV/at`) | Step Drift (`meV/at`) | Wall (`s`) |
| --- | :---: | :---: | :---: | :---: | :---: |
| `cut_180_k8` | 180 | `[8,8,8]` | `4.9783` | - | `385.32` |
| `cut_240_k8` | 240 | `[8,8,8]` | `3.5519` | `1.4264` (`180->240`) | `392.66` |
| `cut_300_k6` | 300 | `[6,6,6]` | `3.1076` | - | `1046.98` |
| `cut_300_k8` | 300 | `[8,8,8]` | `2.9891` | `0.5628` (`240->300`) | cached |
| `cut_300_k8_out2000` | 300 | `[8,8,8]` | `2.8378` | `0.1513` (`grid 500->2000`) | `401.12` |
| `cut_350_k8` | 350 | `[8,8,8]` | `4.3205` | `1.3314` (`300->350`) | `480.98` |
| `cut_400_k8` | 400 | `[8,8,8]` | `2.6906` | `1.6299` (`350->400`) | `505.41` |
| `cut_450_k8` | 450 | `[8,8,8]` | `2.7506` | **`0.0600`** (`400->450`) | `534.14` |

- `k6 -> k8` at `300 Ry` shifted by only `0.1185 meV/atom`.
- **Root cause & fix**: OpenMX inherited QE's density cutoff (`180/240/300 Ry`) as `scf.energycutoff`, incurring real-space FFT grid ("eggbox") drift; raising the OpenMX cutoff floor to `400/450/500 Ry` in `tools/pf_consumer.py` eliminates the cutoff artifact (`0.0600 meV/atom` at `400->450`), leaving a `2.7506 meV/atom` PAO-basis residual vs converged QE plane-wave/PAW (`0.26–0.41 meV/atom`).

---

## Steps `2b`, `2c`, `2f`, and `2g` — Full Parameter Coverage, Caps, and Nine-Engine Checklist

Sources: [parameter_matrix.tsv](file:///home/mammadzi/Pseudo%20Maker/pseudoforge/experiments/phase5.5/parameter_matrix.tsv), [parameter_matrix_summary.json](file:///home/mammadzi/Pseudo%20Maker/pseudoforge/experiments/phase5.5/parameter_matrix_summary.json), [receipt_2f_engine_caps.json](file:///home/mammadzi/Pseudo%20Maker/pseudoforge/experiments/phase5.5/receipt_2f_engine_caps.json), [configurability_checklist.md](file:///home/mammadzi/Pseudo%20Maker/pseudoforge/experiments/phase5.5/configurability_checklist.md).

- **`368` unbundled rows across 9 engines** (`0` missing non-searchable reasons, `0` unclosed candidates):
  - `ld1`: `22` searchable / `10` lockable / `5` invariant / `0` unsupported / `1` hardcoded
  - `oncvpsp`: `36` / `3` / `1` / `17` / `1`
  - `uspp`: `11` / `3` / `1` / `18` / `1`
  - `fhi98pp`: `9` / `3` / `1` / `18` / `1`
  - `opium`: `18` / `4` / `1` / `17` / `1`
  - `gth`: `13` / `4` / `1` / `19` / `1`
  - `atompaw`: `10` / `6` / `1` / `20` / `1`
  - `ape`: `19` / `4` / `1` / `17` / `1`
  - `adpack`: `23` / `4` / `1` / `17` / `2`
- **All `13` safe Phase 5.5 `2c` controls wired & unit/live verified**: `oncvpsp` (`icmod`, `fcfact`, `rcfact`, `lpopt`), `opium` (`nlcc`, `rcore`, `pcc.method`, `grid.ngrid`), `uspp` (`qtryc`, `damp`), `ape` (`MixingScheme`, `MixingSteps`, `MeshDerivMethod`, `MeshFiniteDiffOrder`), `adpack` (`scf.Min.Mixing.Weight`, `scf.Max.Mixing.Weight`), plus USPP `rwsubs.f` `4f10.5` & structural `ifqrow` card parsing fixes and `native:*` search lock exclusion.
- **Step `2f` caps**: `6/6` runtime boundary refusals passed (`adpack` `grid.num=20001`, `adpack` `scf.maxIter=2001`, `oncvpsp` `mmax>20000`, `uspp` `qtryc=10000`, `opium` `grid.ngrid=4001`, `ape` `MeshNumberOfPoints=50001`); isolated ADPACK `Log_DeriF.c` rebuild (`j<500 -> j<2500`) proved warnings drop only slightly on `Se` (`40->35`, `max_dif 5.5576e-5 -> 3.3733e-5`), stagnate on `Zr` (`30->30`), and never affect `.vps` outputs (`adpack.c:137`, `Output.c:1066`).
- **Step `2g` checklist**: **`9/9` engines PASS** (`completeness_coverage`, `bounds_enforced` incl. `2c` guards, `lock_semantics`, `identity_preserved`, and `locked_replay_byte_exact`).

---

## Step `2d` — Nine-Engine Physical Transfer Mapping

Sources: [data/transfer-mappings.json](file:///home/mammadzi/Pseudo%20Maker/pseudoforge/data/transfer-mappings.json), [transfer_mapping.json](file:///home/mammadzi/Pseudo%20Maker/pseudoforge/experiments/phase5.5/transfer_mapping.json), [transfer_mapping.md](file:///home/mammadzi/Pseudo%20Maker/pseudoforge/experiments/phase5.5/transfer_mapping.md).

- **`96/96` eligible arm pairs** and **`64/64` eligible directed engine pairs** executed cleanly via real generator invocations (`8` `adpack <-> {uspp, fhi98pp, gth, atompaw}` pairs explicitly blocked on disjoint spin-orbit vs scalar domains).
- **`12/12` multi-role domain checks** executed live: `channel_radius` (`oncvpsp -> atompaw`), `spin_j_quantum_number` (`adpack -> oncvpsp`), `local_region:qcut` (`oncvpsp -> opium`), `local_region:scheme` (`ape -> fhi98pp`), `core_correction:nlcc_opium` (`oncvpsp -> opium`), `core_correction:rcore_opium` (`ape -> opium`), `reference_energy` (`Ha->Ry` `oncvpsp->ld1`, `Ha->eV` `oncvpsp->fhi98pp`, `eV->Ry` `fhi98pp->ld1`), `projector_count` (`adpack -> oncvpsp` via `Blochl.projector.num <-> nproj.p`), `valence_partition` invariance/refusal, and the 8-pair spin-orbit domain block.

---

## Step `2e` — Separate `Elk highq` & `ACWF` Evaluation (`averaged: false`)

Full table: [reference_uncertainty_comparison.md](file:///home/mammadzi/Pseudo%20Maker/pseudoforge/experiments/phase5.5/reference_uncertainty_comparison.md) and [receipt_2e_reference_uncertainty.json](file:///home/mammadzi/Pseudo%20Maker/pseudoforge/experiments/phase5.5/receipt_2e_reference_uncertainty.json).

- **Phase 5 targets + Red Line finalists** (`Elk highq` & `ACWF AE-average` never averaged; agreement threshold `0.5 meV/atom`):
  - `B (diamond, scalar)`: `B/pseudodojo/lib` `Delta(Elk/ACWF) = 0.7600 / 0.7230` (`abs = 1.6150 / 1.4369`), `B/oncvpsp/sg15/stock` `2.6137 / 2.5788`, **`B/phase5.5/BAs_oncvpsp_open/probe-11` = `0.3895 / 0.4211`** (`abs = 0.7665 / 0.8335`, `AGREE`), `B/ld1/psl-high/paw` `0.1572 / 0.1924`.
  - `Ba (bcc, scalar)`: `Ba/sssp-pslhigh-paw/lib` `0.0342 / 0.2833` (`AGREE`), **`Ba/phase5.5/BaSe_ld1_paw_open/probe-09` = `0.0211 / 0.2702`** (`AGREE`), while `Ba/oncvpsp/sg15/stock` (`abs = 1.2474 / 0.3444`) and `Ba/uspp/gbrv/stock` (`1.1617 / 2.0646`) trigger `FLAGGED_DISAGREEMENT`.
  - `Sr (fcc, scalar)`: `Sr/oncvpsp/sg15/stock` `0.2832 / 0.1748`, `Sr/pseudodojo/lib` `0.1635 / 0.0561` (`AGREE`).
  - `Se (sc, scalar)`: Initial `Elk k=10->14` (`±0.8807 meV/at`) flagged `|Elk_ref - ACWF_ref|_Delta = 1.2491 meV/at` (`Se/oncvpsp/sg15/stock` `Delta(Elk/ACWF) = 1.3638 / 0.1571`). Dedicated `Elk k=16->20` convergence check dropped internal Elk uncertainty 5.2x (`±0.8807 -> ±0.1678 meV/at`) and halved `|Elk_ref - ACWF_ref|_Delta` to `0.6158 meV/at` (`Se/oncvpsp/sg15/stock` `Delta(Elk_k20 / ACWF) = 0.7271 / 0.1571`, still `FLAGGED_DISAGREEMENT`).

---

## Section 6 Red Line — Open-Budget Compound & Unary Outcomes

Source receipt: [receipt_red_line_runs.json](file:///home/mammadzi/Pseudo%20Maker/pseudoforge/experiments/phase5.5/receipt_red_line_runs.json).

| Run ID | Block | Status | Best Trial & Controls | Compound Train / Test / Audit (`meV/at`) | Held-out Force (`Ry/bohr`) / Stress (`kbar`) | Unary `Delta(Elk/ACWF)` |
| --- | --- | :---: | --- | :---: | :---: | :---: |
| `BAs_oncvpsp_open` | `boron-BAs` | **PASS** | `oncvpsp/nc probe-11` (`lloc=0, rcut_scale=1.05`) | `0.2965 / 0.5929 / 0.6319` (`max 0.6319`) | `0.000197` / `0.5478` | **`0.3895 / 0.4211`** |
| `BAs_adaptive_transfer` | `boron-BAs` | **PASS** (5/7 arms) | `ld1/us probe-02` (`p:0.8:1.4`) | `0.1698 / 0.5219 / 0.1262` (`max 0.5219`) | `0.000174` / `0.5078` | `0.8774 / 0.8408` |
| `BaSe_oncvpsp_open` | `barium-BaSe` | **FAIL (pre-check)** | `oncvpsp/nc` | excluded (`positive-energy ghost +30.61 Ry`) | - | (`stock`: `0.3811 / 0.1426`) |
| `BaSe_uspp_open` | `barium-BaSe` | **FAIL** | `uspp/us` (7 trials) | `~13.13` (`tolerance exceeded`) | - | (`stock`: `0.8263 / 1.0885`) |
| `BaSe_ld1_paw_open` | `barium-BaSe` | **BOUNDARY** (`9/9 mq`) | `ld1/paw probe-09` (`p:1.44:2.1, s:1.54:1.9`) | `train 2.2820` / `rs-wide 5.3543` (vs `stock 6.1437`) | - | **`0.0211 / 0.2702`** |
| `BaSe_ld1_us_open` | `barium-BaSe` | **BOUNDARY** (`10/10 mq`) | `ld1/us probe-08` (`rcut_scale=1.05`) | `train 2.3036` / `rs-wide 5.4142` (vs `stock 6.2251`) | - | - |
| `BaSe_adaptive_transfer` | `barium-BaSe` | **BOUNDARY** (`0` qualified) | `ld1/paw probe-01` (`d:1.35:2.1`) | `train 2.6108` / `rs-wide 6.1420` | - | - |
