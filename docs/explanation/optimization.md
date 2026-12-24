# How Multi-Engine Optimization Works

Ordinary pseudopotential generation answers *"does this input deck run and pass
atomic checks?"* Reference-constrained design (`pseudoforge design`) answers a
different question: **among compatible engines and safe parameter variations,
which potential best reproduces converged all-electron or material reference
observables — and how do we know the improvement is real rather than numerical
noise?**

This page explains the algorithms, safeguards, and design choices behind
`tools/pf_*.py`. For commands and flags see
[Reference Design CLI](../reference/design-cli.md) and
[Design against reference data](../how-to/reference-design.md).

---

## End-to-end architecture

```mermaid
flowchart TD
    A["Target (element, XC, rel, families)"] --> B["Capability Discovery (pf_discover.py)"]
    B --> C["Compatible Arms + Safe Controls + Valence Partition"]
    C --> D["Reference Setup: ACWF (scalar PBE) or Adaptive Elk (rgkmax / k-mesh)"]
    D --> E["Training Loop: Stock First -> UCB1 Arm Choice -> GP-UCB / Line Search"]
    E --> F{"Guardrails"}
    F -- "Unrecoverable / persistent Z_val mismatch" --> G["[PARK] arm immediately"]
    F -- "Bound or pos-E ghost" --> H["Reject & record diagnostic"]
    F -- "Valid candidate" --> I["Material Eval (QE MPI -nk / ABINIT / CP2K / OpenMX)"]
    I --> J{"Gain > numerical drift?"}
    J -- "Yes" --> K["Update best & propose Transfer v2 to compatible peers"]
    J -- "No" --> E
    K --> E
    E --> L["Freeze Shortlist -> Qualification Split -> Locked Independent Audit"]
    L --> M["Report: BEST/TOL, Separate Elk vs ACWF Δ-factors, SHA-256 Replays"]
```

---

## 1. Real capability discovery before any search

Before proposing a single candidate, `tools/pf_discover.py` inspects all nine
engines (`ld1`, `oncvpsp`, `uspp`, `fhi98pp`, `opium`, `gth`, `atompaw`, `ape`,
`adpack`) for:

- binary availability on this machine;
- family, exchange-correlation, and relativity compatibility (for instance,
  `gth` refuses spin-orbit `full` runs because no validated SOC route exists);
- matching published library recipes (`pseudodojo`, `sg15`, `psl-*`, etc.) vs
  `pseudoforge-auto` fallback;
- cheap preflight checks and consumer availability (`qe`, `abinit`, `cp2k`,
  `openmx`), degrading gracefully when optional consumers are absent.

Incompatible engines are excluded **with exact reasons** before budget is
spent. When `--valence` is required by Elk or ACWF, valid physical core/valence
partitions are derived directly from `data/elements/table.tsv` (for example,
iron offers `16` semicore `3s2 3p6 3d6 4s2` vs `8` outer `3d6 4s2`).

---

## 2. Two distinct parameter tiers and safe bounds

`data/physics-controls.tsv` and the Phase 5.5 parameter audit classify **368**
physics-relevant parameters across all nine engines:

- **Searchable (`161`) and lockable (`41`)** — safe, bounded controls exposed
  by `pseudoforge design --safe-controls` and the TUI's per-engine lock menu.
- **Invariant, unsupported, or hardcoded (`166`)** — strictly excluded from
  automated search and editing (compile-time bounds, ghost/crash hazards,
  identity constants, or format constraints).

Out-of-range overrides are refused explicitly rather than silently clamped or
ignored. Every search candidate also runs with `--no-autofix` so the evaluator
measures **the exact parameters requested**, never a silent retry.

---

## 3. Atomic screens vs material benchmarks

PseudoForge keeps three levels of evidence strictly separate:

1. **Atomic / native diagnostics (`--native-screen`)** — fast, no DFT consumer
   required. Good for checking generation boundaries, ghost states, and
   source-rebuild parity. Not a substitute for solid-state accuracy.
2. **Cutoff convergence (`--joint-search` without AE ref)** — measures how fast
   relative deformation energies stabilize across plane-wave cutoffs. Useful for
   softness checks when no matching AE reference exists.
3. **All-electron material benchmarks (`--optimize` / `--reference-source`)** —
   compares relative energies (and, where provided, forces and stress) against
   converged ACWF or local Elk references under separate `train`, `test`
   (qualification), and `audit` (independent) splits.

Native engine grades (`ld1 iswitch=2`, ONCVPSP tests, `atompaw leakage/overlap`,
OPIUM design diagnostics) are **never** pooled into one cross-engine score: each
measures a different quantity.

---

## 4. Adaptive arm scheduling (UCB1) and intra-arm search (GP-UCB)

Within a run, PseudoForge alternates between **which engine/formulation arm to
try next** and **which parameter vector to probe inside that arm**:

- **Stock-first evaluation**: every eligible arm runs its unmodified starting
  recipe first, creating a fair baseline for both accuracy and transfer checks.
- **Arm scheduling (`--search-strategy`)**:
  - `random`: seeded uniform draw from the expanded candidate pool.
  - `uniform`: round-robin across eligible arms.
  - `adaptive` / `bayesian`: gives each arm an initial sweep, then uses a
    cost-aware upper confidence bound (UCB1) combining observed feasibility,
    error reduction, exploration bonus, and median trial cost.
- **Intra-arm exploration**: `pf_joint_search.py` performs bounded
  plus/minus sweeps around the current best vector, reduces step size when
  locally converged, tries coarse step `2.0` escapes and coupled adjacent-axis
  perturbations if stalled around `stock`, and uses a Gaussian-process
  acquisition model (GP-UCB / GP-LCB) over normalized continuous and discrete
  controls within the declared search space.
- **Engine-aware step tuning**: `opium` uses gentler **`±4%`** radius steps
  instead of `±10%` because larger jumps in OPIUM frequently cross into ghost
  states while stock sits cleanly inside its ghost-free window (observed live on
  `Fe`).

---

## 5. Cross-engine parameter transfer (Transfer v2)

Different engines use different units, sign conventions, and matching schemes,
so raw parameter values are never copied blindly. Instead,
`data/transfer-mappings.json` encodes **96 eligible arm pairs** across **64
eligible engine pairs** (with **8 spin-orbit pairs explicitly blocked**):

- Shared channel radii travel as **dimensionless relative changes** relative
  to each engine's own stock radii (e.g., `-10%` on a d-channel or `0.84×`
  overall scale).
- Reference energies convert explicitly across `Ha ↔ Ry ↔ eV`.
- Compatible discrete settings (`lloc` s/p/d, `nlcc` on/off) map only when
  both engines support the same physical meaning and pass matching valence,
  theory, and numerical-convergence gates.
- A donor proposal is **only** activated when the donor beat its own stock by
  more than both the practical margin (`--plateau-tolerance`, default `1%`) and
  measured numerical drift. The recipient regenerates in its own native deck
  and must win on its own measurements.

Transfer v2 can be disabled cleanly with `--no-native-transfer` for matched
ablation studies.

---

## 6. Safeguards: ghosts, early-park, and normalized `BEST/TOL`

- **Bound ghosts** are hard rejections even with optional tests disabled;
  ONCVPSP positive-energy ghosts are recorded separately with the lowest basis
  cutoff at which they appeared.
- **Smart early-park (`[PARK]`)**:
  - Arms hitting unrecoverable engine/model failures on `stock` (such as `APE`
    on open-`d` GGA transition metals) park immediately as `unsupported`.
  - Arms hitting `valence_mismatch` park immediately as `valence mismatch` if
    no `auto-start` fallback exists or the fallback also fails valence matching.
  - Four consecutive ghost/precheck failures after stock emit a `[WARN]`.
- **Normalized error metric (`BEST/TOL`)**: live progress lines
  (`best 2.48x tol`) and summary tables (`BEST/TOL`) report the **worst error
  divided by tolerance** (`<= 1.000x` passes). This keeps energy, force, and
  stress observables on a common, unit-safe scale without assuming a fixed
  tolerance of 5 meV/atom.

---

## 7. Cohort-stratified Pareto selection (`--selection`)

Not all engines share the same consumer or representation. `pf_search_policy.py`
therefore enforces two distinct ranking scopes:

- **`pareto.cohorts`** — native/cutoff comparisons are stratified strictly
  within matched `(family, valence, consumer, comparator_mode)` cohorts.
- **`cross_cohort_material`** — cross-formulation ranking is permitted **only**
  when all candidates are evaluated against a shared all-electron material
  reference.

Feasible candidates are ranked by `cost` (lowest base SCF time), `accuracy`
(lowest worst normalized error), or `pareto` (normalized accuracy–cost utopia
distance on the nondominated frontier).

---

## 8. Numerical drift, adaptive Elk refinement, and separate Δ-factors

A pseudopotential error claim is meaningless if discretization drift is larger
than the difference between candidates:

- **Adaptive Elk reference (`pf_elk_reference.py`)**: checks both basis
  (`rgkmax 7.5 → 9 → 10 → 11`) and cubic `k`-mesh drift, refining whichever
  axis dominates instead of blindly thickening the wrong axis (for example,
  `Fe` diamond drift was basis-dominated at `10.069 meV/atom` vs `0.335 meV/atom`
  k-mesh drift). Converged Elk points are cached by input + binary SHA-256.
- **QE numerical ladder (`--qe-refinements`)**: re-evaluates candidates at
  tighter cutoffs and denser k-meshes (with OpenMX using a `400/450/500 Ry`
  real-space cutoff floor to avoid eggbox grid drift). An apparent accuracy
  gain smaller than the paired drift is rejected.
- **Separate Elk and ACWF Birch-Murnaghan Δ-factors (`pf_delta_factor.py`)**:
  uses 7 equidistant volumes in `±6%` around the **reference** equilibrium
  volume V₀ and reports `Elk highq` and `ACWF` **separately — never
  averaged** — with an explicit disagreement flag when `|Elk − ACWF|` exceeds
  threshold.

---

## 9. Checkpointing, locking, and independent audit

- Every attempt writes into an immutable directory under `.attempts/` with
  SHA-256 digests of inputs, binaries, and outputs.
- `SIGINT`/`SIGTERM` pauses cleanly; `--resume` verifies archived checksums
  and recovers interrupted attempts across Linux reboots using the kernel boot
  ID while preserving budget accounting.
- Once training finishes (or `--stop-on-pass` finds a passing candidate), a
  shortlist is frozen **before** opening the qualification split. The single
  locked winner is then evaluated **once** on the independent `audit` split.
  A candidate that passes training and qualification but fails audit is
  reported honestly as a failed audit — PseudoForge never keeps shopping on
  the test or audit splits.

---

## Further reading

- [Reference Design CLI & Protocol Schema](../reference/design-cli.md)
- [Design against reference data](../how-to/reference-design.md)
- [Tutorial 8: Discover, plan, and optimize](../tutorials/08-design-optimize.md)
- [Evidence status & scientific ledger](../contributing/evidence-status.md)
