# 8. Discover, plan, and optimize across engines

Tutorials 1–7 generated one recipe (or a batch) using a single chosen engine.
This tutorial walks through PseudoForge v1.5's **guided reference-design
workflow**: discovering compatible engines automatically, inspecting safe
controls, generating a reproducible protocol JSON without hand-authoring it,
and running a multi-core optimization with live progress, early-park, and
normalized `BEST/TOL` reporting.

Every command output below was captured verbatim from real runs on this
repository (version `1.5.0-beta.1`, `Fe`, `pbesol`, `full` relativity, `nc`).
Where a run was stopped intentionally after verifying stock behavior, that is
stated explicitly.

---

## Step 1: Discover compatible engines (no guessing)

Ask PseudoForge which of the nine engines can build fully relativistic PBEsol
norm-conserving iron:

```bash
pseudoforge design --discover-engines --target Fe --xc pbesol --rel full --families nc
```

Captured output:

```text
Engine compatibility for Fe (xc=pbesol [native], rel=full, families=nc):

ENGINE    STATUS       FAM   PROFILE           FORMAT/CONS     DETAIL
------------------------------------------------------------------------------------------------
adpack    incompatible -     -                 -               Fe no input available for pseudoforge-auto/nc with adpack
ape       compatible   nc    pseudoforge-auto  upf/qe          bound-ghost screening runs during generation
atompaw   unsupported  -     -                 -               does not generate nc (supports: paw)
fhi98pp   incompatible -     -                 -               Fe no input available for pseudoforge-auto/nc with fhi98pp
gth       unsupported  -     -                 -               GTH fitting/export route has no validated spin-orbit output
ld1       compatible   nc    psl-high (lib)    upf/qe          ready
oncvpsp   compatible   nc    pseudodojo (lib)  upf/qe          positive-energy ghost screening runs post-generation
opium     compatible   nc    pseudoforge-auto  upf/qe          ready
uspp      unsupported  -     -                 -               does not generate nc (supports: us)

Selected: ape, ld1, oncvpsp, opium
Reason:   Auto-selected all 4 compatible engine(s) supporting Fe, pbesol, full, nc.
Reference: Pinned ACWF catalog covers scalar-relativistic PBE only; Fe/pbesol/full requires local Elk all-electron generation or an imported protocol JSON.
Next step: Use --reference-source elk with --valence 16 (options: 16/8) (local Elk detected), --material-reference FILE, or --native-screen (atomic checks only).
```

Three things happen before a single solver starts:

1. Incompatible engines are filtered out with **exact reasons** (`gth` lacks a
   validated spin-orbit route; `atompaw` is PAW-only; `uspp` is US-only).
2. The reference check explains honestly that ACWF covers scalar PBE only, so
   `Fe/pbesol/full` needs local Elk (detected!) or an imported protocol.
3. Because Fe has two valid physical core/valence partitions, PseudoForge tells
   you the exact choices: `16` (Ne core, semicore `3s/3p` included — recommended
   for AE/Elk) or `8` (Ar core, shallow valence).

---

## Step 2: Inspect safe searchable and lockable controls

Before running or locking anything in `expert-run`, inspect only the safe
controls (invariant, unsupported, and hardcoded parameters are excluded):

```bash
pseudoforge design --safe-controls --engines oncvpsp,opium
```

Excerpt of captured output:

```text
[oncvpsp] (39 safe controls)
  oncvpsp:author (lockable/metadata): output metadata provenance (not a physics DOF)
  oncvpsp:config (lockable/construction): atomic reference state (construction/lock only)
  oncvpsp:nlcc (searchable/native): Tier-1 pseudization switch
  oncvpsp:channel_radii (searchable/native): Tier-1 per-l matching radius
  oncvpsp:lloc (searchable/native) [-1..4 (engine-dependent)]: Tier-1 local channel choice
  oncvpsp:rcloc (searchable/native): Tier-1 local radius
  oncvpsp:rcut_scale (searchable/native): Tier-1 coupled global radius scale
  oncvpsp:qcut.s (searchable/native) [0..1000] bohr^-1: Residual kinetic energy optimization wavevector (s)
  oncvpsp:ncon.s (searchable/native) [3..5] count: Continuity constraints (s)
  oncvpsp:nbas.s (searchable/native) [5..10] count: Optimization basis size (s; coupled to ncon and nproj)
  oncvpsp:nproj.s (searchable/native) [1..2] count: Vanderbilt projectors (s)
  oncvpsp:debl.s (searchable/native) [0..100] Ha: Projector energy separation (s)
  ...
  opium:nlcc (searchable/native): Enable or disable [Pcc] partial-core density construction in OPIUM
  opium:rcore (searchable/native): OPIUM [Pcc] rpcc partial-core matching cutoff radius
```

In the TUI **Reference design → Expert** flow, **Expert parameter locks (by
engine)** groups these exact controls under each engine with `<locked>/<total>`
counts, bounds, units, and defaults (leaving a value blank unlocks it).

---

## Step 3: Preview and save a protocol (`auto-plan`)

Generate a reproducible guided protocol JSON without running any solvers:

```bash
pseudoforge design --target Fe --xc pbesol --rel full --families nc \
  --valence 16 --plan --protocol-out ./fe-protocol.json -o ./fe-plan
```

Captured stdout:

```text
Engine discovery for Fe (xc=pbesol, rel=full, families=nc):
  Selected (4): ape/nc (pseudoforge-auto), ld1/nc (psl-high), oncvpsp/nc (pseudodojo), opium/nc (pseudoforge-auto)
  Excluded (5): adpack/nc: ...; atompaw/nc: does not generate nc (supports: paw); fhi98pp/nc: ...; gth/nc: GTH fitting/export route has no validated spin-orbit output; uspp/nc: does not generate nc (supports: us)
Generated protocol: ./fe-protocol.json
Planned 4 native engine/formulation pairs: ./fe-plan/native-screen.json
```

Inside `./fe-protocol.json` (excerpt from the real saved output):

```json
{
  "schema_version": 1,
  "kind": "pseudoforge-guided-protocol",
  "mode": "native-run",
  "target": {
    "element": "Fe",
    "xc": "pbesol",
    "relativity": "full",
    "valence_electrons": 16.0
  },
  "engines": ["ape", "ld1", "oncvpsp", "opium"],
  "reference": {
    "status": {
      "acwf_scope": false,
      "elk_available": true,
      "valence_required": true,
      "recommended_source": "elk",
      "valence_options": [
        {"valence": 16, "core_label": "Ne core", "shells": "3s2 3p6 3d6 4s2", "recommended": true},
        {"valence": 8,  "core_label": "Ar core", "shells": "3d6 4s2",         "recommended": false}
      ]
    }
  }
}
```

In the TUI, selecting **Reference design → Guided search wizard → Auto-plan**
runs this exact preview and writes the file under
`~/.cache/pseudoforge/tui-protocols/<run-id>/protocol.json`, displaying the path
on the review screen so you can inspect, keep, or replay it directly.

---

## Step 4: Run a multi-core optimization (`auto-run` / `--optimize`)

First configure cores once if you want multi-core Elk (OpenMP) and QE `pw.x`
(MPI `-nk` k-point pooling), while atomic generators stay single-threaded:

```bash
pseudoforge config --set DESIGN_CORES=6 OMP_THREADS=auto
```

Then run the optimization with `--stop-on-pass` (stops early as soon as a
candidate passes training, convergence drift, held-out qualification, and
independent audit; default safety cap is `200` trials):

```bash
pseudoforge design --target Fe --xc pbesol --rel full --families nc \
  --engines ld1,oncvpsp,opium --valence 16 --optimize \
  --reference-source elk --reference-hours 1.5 \
  --cores 6 --stop-on-pass --selection accuracy \
  -o ./fe-v16-run
```

Real output from `fe-nc-pbesol-full-v16-verify-20261225-004417` (Elk points
were already cached from an earlier run):

```text
Using 6 CPU core(s) for Elk/DFT solvers (OMP_NUM_THREADS=6; QE uses MPI -nk pooling when mpirun is available; atomic generators stay single-threaded).
...
Elk reference bcc/eq 16³ rgkmax=10 cached
Elk reference bcc/c94 16³ rgkmax=10 cached
ld1 nc stock generated
  [1/200 | 0.5%] ld1:1(1ok) oncvpsp:0(0ok) opium:0(0ok) | elapsed 5s | ETA(cap) ~17m26s | until-pass
oncvpsp nc stock generated
  [2/200 | 1.0%] ld1:1(1ok) oncvpsp:1(best 2.48 meV) opium:0(0ok) | elapsed 26m34s | ETA(cap) ~43h50m | until-pass
  [PARK] opium/nc: stock Z_val=8.0 != protocol 16.0 (no auto-start fallback) (skipping remaining probes)
opium nc stock generated
  [3/200 | 1.5%] ld1:1(1ok) oncvpsp:1(best 2.48 meV) opium:parked(1) | elapsed 26m37s | ETA(cap) ~29h08m | until-pass
  [PARK] ld1/nc: stock Z_val=8.0 != protocol 16.0; fallback failed (valence_mismatch) (skipping remaining probes)
ld1 nc auto-start generated
  [4/200 | 2.0%] ld1:parked(2) oncvpsp:1(best 2.48 meV) opium:parked(1) | elapsed 26m42s | ETA(cap) ~21h48m | until-pass
```

*(Note on the captured line above: that run surfaced a unit-label bug where the
normalized error ratio `2.48` was printed as `meV`; commit `2a76c87` fixed live
progress lines and the summary table to print **`best 2.48x tol`** and column
**`BEST/TOL`** so normalized ratios are never confused with raw `meV/atom`!)*

### Reading what actually happened

- **Cached Elk reuse**: all three phases (`diamond`, `fcc`, `bcc`) loaded from
  `~/.cache/pseudoforge/reference/elk-v1/` in 0 seconds.
- **QE MPI `-nk 6`**: `pw.x -nk 6` ran on 6 MPI ranks at ~95–98.8% CPU each
  without nested `mpirun`.
- **Smart early-park (`[PARK]`)**: `opium/nc` (`Z_val=8`, no `auto-start`
  fallback) parked in **3 seconds** and `ld1/nc` (`stock` and `auto-start`
  both `Z_val=8`) parked in **5 seconds**, saving hours of wasted trials.
- **`oncvpsp/pseudodojo` `stock` (`Z_val=16`)**: generated ghost-free, converged
  cleanly (`drift = 0.00388x` limit), and scored `0.000911 Ry/atom` =
  **`12.39 meV/atom`** (**`2.479x`** the `5.0 meV/atom` tolerance).
- This verification run was stopped intentionally after entering `probe-01`
  once cached Elk reuse, MPI pooling, early-park, and the `BEST/TOL` label fix
  were confirmed.

---

## Step 5: Fine-tuning with `expert-run`, locks, and budget extension

In the CLI, pass `--fixed-native` to lock safe controls, choose a strategy, and
cap either wall time or trial count:

```bash
pseudoforge design --target Si --xc pbe --rel scalar --families nc \
  --engines oncvpsp,opium --optimize --search-strategy bayesian \
  --fixed-native oncvpsp:qcut.s=5.12 --no-time-limit --max-trials 24 \
  --selection pareto -o ./si-expert
```

Check progress or extend a paused/exhausted run without restarting from zero:

```bash
pseudoforge design --status -o ./si-expert
pseudoforge design --resume -o ./si-expert --extend-trials 24 --extend-hours 0.5
```

---

## Where to go next

- [How multi-engine optimization works](../explanation/optimization.md) — UCB1, GP-UCB, Transfer v2, cohort-stratified Pareto, and separate Elk/ACWF Δ-factors
- [Reference Design CLI & Protocol Schema](../reference/design-cli.md) — every flag, TUI mode, and JSON key
- [Design against reference data](../how-to/reference-design.md) — full task-oriented guide
- [The wizard](../reference/wizard.md) — walkthrough of every TUI screen
