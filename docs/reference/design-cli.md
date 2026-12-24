# Reference Design CLI & Protocol Schema

Complete categorized reference for every flag accepted by `pseudoforge design`,
every guided TUI action mode, the auto-generated `pseudoforge-guided-protocol`
JSON schema, and the relevant `~/.pseudoforgerc` configuration variables.

For conceptual background see [How multi-engine optimization works](../explanation/optimization.md).
For step-by-step workflows see [Design against reference data](../how-to/reference-design.md)
and [Tutorial 8: Discover, plan, and optimize](../tutorials/08-design-optimize.md).

---

## Discovery, preview, and status modes

These flags are mutually exclusive top-level modes:

| Flag | Purpose |
|---|---|
| `--discover-engines` | Inspect all 9 engines (`ld1`, `oncvpsp`, `uspp`, `fhi98pp`, `opium`, `gth`, `atompaw`, `ape`, `adpack`) for `--target` compatibility without running solvers. |
| `--check-compatibility` | Alias for `--discover-engines`. |
| `--safe-controls` | List only safe `searchable` and `lockable` parameters per engine (strictly excludes `invariant`, `unsupported`, and `hardcoded` entries from the parameter matrix). |
| `--plan` | Validate target/protocol, generate guided protocol JSON (when used with `--target` or `--protocol-out`), and preview the plan without executing DFT solvers. |
| `--status` | Print checkpoint phase, active trial, and budget usage as JSON for an existing `-o DIR`. |
| `--resume` | Continue an interrupted checkpoint from its archived protocol, inputs, and `.attempts/` ledger. |

Common discovery modifiers:

| Flag | Default | Purpose |
|---|---|---|
| `--json` | off | Emit machine-readable JSON for `--discover-engines` / `--check-compatibility` or `--safe-controls`. |
| `--libraries-only` | off | Restrict selection to published library recipes (`pseudodojo`, `sg15`, `psl-*`, etc.) and exclude `pseudoforge-auto`. |
| `--protocol-out PATH` | `<output>/protocol.json` (on `--plan`) | Write the auto-generated `pseudoforge-guided-protocol` JSON to `PATH`. |

---

## Target and theory selection

| Flag | Values / Type | Purpose |
|---|---|---|
| `protocol` | positional `PATH` | Optional path to a custom `schema_version: 1` benchmark protocol JSON or a saved `pseudoforge-guided-protocol` JSON. |
| `--target ELEMENT` | element symbol | Element to discover, screen, or optimize (e.g. `Fe`, `Si`, `Zr`). |
| `--xc XC` | functional ID | Exchange-correlation functional (e.g. `pbe`, `pbesol`, `pz`). |
| `--rel REL` | `nonrel` \| `scalar` \| `full` | Relativistic treatment. |
| `--families LIST` | comma-separated `nc,us,paw` | Formulations to consider (defaults depend on mode and installed generators). |
| `--engines LIST` | comma-separated engine IDs | Optional allowlist. When omitted, all compatible engines are auto-selected; passing an incompatible engine fails with the exact reason and alternatives. |
| `--valence FLOAT` | positive number | Enforce one core/valence partition (e.g. `16` or `8` for Fe). Required when Elk/ACWF needs an explicit choice; valid physical partitions are derived from `data/elements/table.tsv`. |
| `--phases LIST` | comma-separated phase names | Override the three default cubic phases (`train,qualify,audit`; defaults to `diamond,fcc,bcc`). |

---

## Search modes and ranking objectives

| Flag | Values / Default | Purpose |
|---|---|---|
| `--optimize` | flag | Tune every compatible generator and use an all-electron material reference when available (falls back to cutoff ladder or matched atomic diagnostics otherwise). |
| `--joint-search` | flag | Tune compatible generators using cutoff convergence or matched native diagnostics. |
| `--native-screen` | flag | Probe compatible generators with native atomic diagnostics only (no QE/DFT consumer required). |
| `--stocks-only` | flag | Evaluate and compare only the unmodified starting recipe for each eligible arm. |
| `--auto` | flag | Discover installed QE-compatible candidates for a supplied reference protocol. |
| `--auto-probes` | flag | Enable built-in engine-native and coupled parameter probes on a supplied protocol. |
| `--search-strategy` | `random` \| `uniform` \| `adaptive` \| `bayesian` | Trial allocation strategy for `--auto` and guided protocols. |
| `--selection` | `cost` \| `accuracy` \| `pareto` | Ranking objective for feasible candidates: lowest base SCF time (`cost`), lowest worst normalized error (`accuracy`), or Pareto utopia tradeoff (`pareto`). |
| `--qualify-top N` | integer | Evaluate up to `N` training finalists (plus generated stock) on the qualification split and lock the best before independent audit. |

---

## Budgets, parallelism, timeouts, and extensions

| Flag | Default | Purpose |
|---|---|---|
| `--budget-core-hours H` | unset (`600` trials cap in `--optimize`) | Active training budget in core-hours (single-logical-CPU active training wall time enforced by CPU affinity on Linux when `DESIGN_CORES=1`; not a scheduler reservation). |
| `--max-trials N` | `600` (`--optimize`); `200` safety cap with `--stop-on-pass` | Maximum attempted candidates across all eligible arms. |
| `--no-time-limit` | off | Run using `--max-trials` with no wall-clock training budget in joint search. |
| `--stop-on-pass` | off | Stop early as soon as a candidate passes training, numerical drift, held-out qualification, and independent audit. Defaults to `--no-time-limit` with a `200`-trial safety cap when no explicit budget is supplied. |
| `--extend-trials N` | unset | Add `N` proposals to a paused/exhausted joint search when used with `--resume`. |
| `--extend-hours H` | unset | Add `H` training wall hours to a paused/exhausted joint search when used with `--resume`. |
| `--cores N\|auto` | `DESIGN_CORES` or `1` | CPU cores / OpenMP threads for Elk and QE `pw.x` (atomic generators stay single-threaded). When `mpirun` is available and `cores > 1`, `pw.x` automatically uses MPI `-nk` k-point pooling (unwrapping single-rank wrappers). |
| `--pw-timeout SECONDS` | `PW_TIMEOUT` (`1800` for `rel=full`, `600` otherwise) | Per-command `pw.x` wall-clock timeout in seconds. |
| `--plateau-tolerance F` | `0.01` | Minimum relative gain (1%) required to accept a joint-search move. |
| `--plateau-patience N` | `1` | Minimum comparable probes per arm required before declaring local convergence. |

---

## Native controls, starting decks, and binary variants

| Flag | Format | Purpose |
|---|---|---|
| `--radius-scales LIST` | comma-separated floats | Override default radius sweep for `--auto` (empty string `""` means baselines only). |
| `--native-input ENGINE=DIR` | repeatable | Start joint search for `ENGINE` from an existing directory of complete native decks (snapshotted and SHA-256 checked). |
| `--compare-native ENGINE=DIR` | repeatable | Compare an unchanged manual deck against the default recipe under `--stocks-only`. |
| `--fixed-native ENGINE:KEY=VALUE` | repeatable | Lock a common or engine-specific safe control (e.g. `ld1:beta=0.25`, `oncvpsp:qcut.s=5.12`, `ld1:channel_radii=s:1.9,p:2.1`). |
| `--vary-native ENGINE:KEY=V1,V2,...` | repeatable | Vary a safe engine-specific control across discrete values for `--auto`. |
| `--binary-variant ENGINE:LABEL=EXEC` | repeatable | Compare an alternate pre-compiled engine executable against stock in `--native-screen`. |
| `--rebuild-variant ENGINE\|all` | repeatable | Rebuild an engine (or `all`) under an isolated prefix using the bundled builder/patches and compare against the installed executable in `--native-screen`. |

---

## Cross-engine parameter transfer

| Flag | Purpose |
|---|---|
| `--transfer-radii` | Allow an evidence-gated NC radius proposal between `ld1`, `oncvpsp`, and `opium` for `--auto`. |
| `--transfer-exact` | Map a donor's exact dimensionless radius scale (within `0.80–1.20`) onto recipient-native decks for `--auto`. |
| `--transfer-native` | Enable exact multi-control Transfer v2 across compatible native generator/formulation pairs (default for adaptive/Bayesian `--target` searches; backed by `data/transfer-mappings.json`). |
| `--no-native-transfer` | Disable cross-engine parameter transfer during joint search (used for matched no-transfer ablations). |

---

## All-electron references and Elk settings

| Flag | Default | Purpose |
|---|---|---|
| `--material-reference PATH` | unset | Use an existing matching all-electron benchmark protocol JSON inside `--optimize`. |
| `--reference-source` | `auto` | `auto` (pinned ACWF for scalar PBE, else local Elk), `acwf` (require pinned ACWF), or `elk` (require local Elk). |
| `--reference-only` | off | Prepare, converge, and archive the reference (`reference.json` + `material-inputs/`) without running generators. |
| `--reference-cache PATH` | default cache | Override location of the pinned ACWF JSON cache for `--target`. |
| `--elk PATH` | `ELK_BIN` or `PATH` | Path to the Elk executable. |
| `--elk-species PATH` | `ELK_SPECIES_DIR` | Directory containing Elk species files (`Fe.in`, `Si.in`, etc.). |
| `--elk-cache PATH` | `~/.cache/pseudoforge/reference/elk-v1` | Cache directory for converged Elk SCF points (keyed by input + binary SHA-256). |
| `--elk-k-mesh N` | `8` | Base cubic Elk k-point mesh (`N×N×N`). |
| `--elk-fine-k-mesh N` | `12` | Refined cubic Elk k-point mesh (`N×N×N`). |
| `--elk-max-k-mesh N` | `>= 20` | Upper cap for adaptive Elk k-mesh refinement. |
| `--elk-volume PHASE=A3` | repeatable | Override primitive-cell volume (in Å³) for a phase; defaults to ACWF geometries. |
| `--reference-hours H` | `0.5` | Wall-clock limit for Elk reference preparation, separate from the generator training budget. |

Elk adaptively refines whichever axis dominates drift (`rgkmax 7.5 → 9 → 10 → 11`
vs cubic `k`-mesh), reusing converged cached points across runs. Birch-Murnaghan
Δ-factors against Elk highq and ACWF are reported **separately** (never averaged)
via `tools/pf_delta_factor.py`.

---

## DFT consumer and QE settings

| Flag | Default | Purpose |
|---|---|---|
| `--pw PATH` | `PW_BIN` or `pw.x` | Quantum ESPRESSO `pw.x` executable. |
| `--ecutwfc RY` | auto/profile | Common initial QE wavefunction cutoff in Ry for `--auto`. |
| `--ecutrho RY` | auto/profile | Common initial QE charge-density cutoff in Ry for `--auto`. |
| `--reference-k-mesh N` | `6` | Base `N×N×N` k-mesh for an automatic material reference. |
| `--reference-fine-k-mesh N` | `8` | Refined `N×N×N` k-mesh for an automatic material reference. |
| `--qe-refinements N` | `2` (`0..3`) | Maximum extra QE cutoff + mesh refinement windows triggered when measured drift exceeds allowance. |
| `--consumer SPEC` | auto | Consumer override for non-UPF native search (e.g. `abinit`, `cp2k`, `openmx`, or `gth=cp2k`). |
| `--pao-dir PATH` | `OPENMX_PAO_DIR` | OpenMX PAO basis directory for `--consumer openmx` (default cutoff floor raised to `400/450/500 Ry` to suppress eggbox drift). |
| `--cp2k-basis PATH` | `CP2K_BASIS` | CP2K basis file for `--consumer cp2k`. |
| `-o, --output PATH` | auto under `~/.cache/pseudoforge/design-runs/<run-id>/` | Output directory (must be new or empty for new runs). |

---

## TUI Guided Action Modes → CLI Mapping

Every action inside **Reference design → Guided search wizard** saves a
transparent protocol JSON under `~/.cache/pseudoforge/tui-protocols/<run-id>/protocol.json`
and invokes the corresponding CLI workflow:

| TUI action | DFT consumer? | AE reference? | Safe locks? | Equivalent CLI behavior |
| --- | --- | --- | --- | --- |
| `auto-plan` | No (preview only) | Checks availability | No | `--plan --protocol-out ...` (validates & saves protocol JSON; runs no solvers) |
| `auto-run` | Yes | Auto (`acwf` / `elk` / fallback) | No | `--optimize` with chosen budget mode and objective |
| `stock` | Yes (when available) | Auto | No | `--optimize --stocks-only` (unmodified default recipe per engine) |
| `library` | Yes (when available) | Auto | No | `--libraries-only --stocks-only` (published recipes only; excludes `pseudoforge-auto`) |
| `expert-plan` | No (preview only) | Checks availability | Yes (by engine) | Same config as `expert-run`, with `--plan` |
| `expert-run` | Yes | Chosen (`acwf`/`elk`/`available`) | Yes (by engine) | `--optimize` with chosen mode (`joint`/`separate`/`stock`), strategy, budget mode, objective, valence, and `--fixed-native` locks |
| `native-run` | No (atomic only) | No | No | `--native-screen` across compatible engines |
| `manual` | Yes (when available) | Auto | N/A | `--optimize --stocks-only --compare-native ENGINE=DIR` |
| `load-protocol` | Depends on file | Depends on file | Inside file | Explicit opt-in: runs a user-supplied `protocol.json` |
| `status` / `resume` / `extend` | — | — | — | `--status` / `--resume` / `--resume --extend-trials N --extend-hours H` |

---

## Guided Protocol JSON Schema (`pseudoforge-guided-protocol`)

Auto-generated guided protocols carry `schema_version: 1` and
`kind: "pseudoforge-guided-protocol"`:

| Top-level key | Contents |
|---|---|
| `schema_version` | Always `1`. |
| `kind` | `"pseudoforge-guided-protocol"` (distinguishes guided configs from raw benchmark protocols). |
| `run_id`, `created_utc` | Unique timestamped identifier and ISO-8601 UTC timestamp. |
| `mode` | One of `auto-plan`, `auto-run`, `stock`, `library`, `expert-plan`, `expert-run`, `native-run`. |
| `target` | `{element, xc, relativity, valence_electrons}`. |
| `families`, `engines`, `libraries_only` | Selected formulations, engine IDs, and published-library filter flag. |
| `engine_recommendations` | Per-engine `{family, profile, profile_kind, format, consumer}`. |
| `search` | `{strategy, selection, budget_mode, training_core_hours, no_time_limit, stop_on_pass, pw_timeout, max_trials, transfer_native, radius_scales, fixed_native, vary_native}`. |
| `reference` | `{source, phases, ecutwfc, ecutrho, status}` — including `acwf_scope`, `elk_available`, `valence_required`, `valence_options`, `reason`, and `recommended_action`. |
| `discovery` | `{compatible_engines, incompatible_engines, selection_reason}`. |
| `cli_command`, `cli_command_shell` | Exact reproducible command array and shell string. |

A saved guided protocol can be passed directly back as the positional argument:
`pseudoforge design /path/to/protocol.json` (add `--plan` to preview without
running solvers).

---

## Relevant `~/.pseudoforgerc` Settings

| Key | Default | Purpose |
|---|---|---|
| `DESIGN_CORES` | `1` | CPU cores for `pseudoforge design` (Elk & QE `pw.x`); `1` preserves strict single-core benchmark comparability; accepts `N` or `auto`. |
| `OMP_THREADS` | `1` | OpenMP threads for Elk and DFT solvers (`N` or `auto`). Atomic generators always stay single-threaded (`OMP_NUM_THREADS=1`). |
| `PW_TIMEOUT` | `3600` (shell); `design` uses `1800` for `rel=full`, `600` otherwise | Per-command `pw.x` wall-clock timeout in seconds. |
| `ELK_BIN`, `ELK_SPECIES_DIR` | auto-detect | Local Elk executable and species directory. |
| `PW_BIN`, `LD1_BIN`, `QE_ROOT_DIR` | auto-detect | Quantum ESPRESSO binaries. |
| `ABINIT_BIN`, `CP2K_BIN`, `CP2K_BASIS`, `OPENMX_BIN`, `OPENMX_PAO_DIR` | auto-detect | Optional non-UPF DFT consumers and basis/PAO data. |
| `PF_REPAIR_ROOT` | unset | Local project root required to enable `/api/repair/plan` and `/api/repair/apply` over HTTP. |

See [Design report schema](design-report.schema.json) for the `report.json` v1
output structure.
