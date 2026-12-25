# Optimize & Auto-Design (Auto-plan, Auto-run & Expert)

`pseudoforge design` searches candidate generation parameters across compatible
atomic engines and selects a candidate that meets physical error limits on training
structures. It then evaluates the locked choice on held-out structures.
For the complete button-by-button terminal menu map, see
[All TUI menus & buttons](../reference/tui-menus.md); for every flag and the
auto-generated protocol schema, see
[All design CLI flags & protocol JSON](../reference/design-cli.md).
Search strategies include a deterministic explicit grid, seeded random, uniform
engine/formulation allocation, cost-aware adaptive allocation and conditional
Bayesian search (GP-UCB). They search the candidates declared in the protocol. The
runner incorporates a robust runtime ledger with file locking, SHA-256 protocol validation,
and orderly checkpoint/resume under measured training budgets. The
reported verification applies to the evaluated structures and tolerances.
For molecular systems with independent all-electron force references, see the
molecular force benchmark in `examples/design-forces/README.md`.

The atomic generators and ordinary generation remain in Bash. This optional
command needs Python 3.10 or newer (standard library only). UPF material
comparisons use Quantum ESPRESSO `pw.x`. Other supported artifacts can use
ABINIT, CP2K or OpenMX. The public server does not run these calculations. Its
[design page](https://pseudo.amirkhani.me/design/) prepares protocol files and
reads local reports; [custom generation](https://pseudo.amirkhani.me/customize/)
shows engine-specific controls and builds commands.

Open **Reference design → Guided search wizard** from the main terminal menu
to run multi-engine discovery, preview, or optimization without typing a
protocol JSON path or guessing engine names. Every guided choice maps cleanly
onto one CLI workflow and writes a transparent protocol JSON under
`~/.cache/pseudoforge/tui-protocols/<run-id>/protocol.json` (output defaults to
`~/.cache/pseudoforge/design-runs/<run-id>/`).

### Choose the right mode

| TUI mode | CLI equivalent | What it does | Best when |
| --- | --- | --- | --- |
| **Auto-plan** (`auto-plan`) | `--target ... --plan --protocol-out ...` | Discovers compatible engines, checks AE reference availability, saves `protocol.json`, runs **no** solvers | Checking compatibility, valence options, and reference readiness first |
| **Auto-run** (`auto-run`) | `--target ... --optimize` | Budgeted multi-engine search starting from stock recipes, with Transfer v2 enabled | Finding the best verified potential across engines automatically |
| **Stock recipes** (`stock`) | `--target ... --optimize --stocks-only` | Evaluates each compatible engine's unmodified default recipe only | Benchmarking starting libraries fairly without tuning |
| **Published library** (`library`) | `--target ... --libraries-only --stocks-only` | Restricts to published libraries (PseudoDojo/SG15/PSlibrary); excludes `pseudoforge-auto` | Comparing only curated published recipes |
| **Expert plan** (`expert-plan`) | `--target ... --plan` + expert flags | Lets you pick engines, strategy, budget mode, objective, valence, and per-engine safe locks, then previews | Inspecting a locked custom search before spending CPU time |
| **Expert run** (`expert-run`) | `--target ... --optimize` + expert flags | Runs that exact locked/configured multi-engine search | Controlled tuning, ablations (`--no-native-transfer`), or locking `qcut`/`beta`/radii |
| **Native screen** (`native-run`) | `--target ... --native-screen` | Probes compatible generators with atomic diagnostics only (no DFT consumer) | Fast sanity checks, ghost boundary probing, or `--rebuild-variant` tests |
| **Manual deck** (`manual`) | `--stocks-only --compare-native ENGINE=DIR` | Evaluates an exact user-edited native deck alongside engine defaults | Testing a hand-edited deck from `pseudoforge prepare` |
| **Load existing protocol JSON** | `pseudoforge design protocol.json` | Explicit opt-in for running a custom `schema_version: 1` protocol JSON | Custom compounds, forces/stress, or archived campaign replay |
| **Status / Resume / Extend** | `--status` / `--resume` / `--extend-trials` / `--extend-hours` | Inspects, resumes, or adds budget to a paused/exhausted run | Long multi-core searches and interrupted runs |

See the complete flag table and JSON schema in
[Reference Design CLI](../reference/design-cli.md), the algorithmic details in
[How multi-engine optimization works](../explanation/optimization.md), and the
end-to-end worked example in
[Tutorial 8: Discover, plan, and optimize](../tutorials/08-design-optimize.md).

### Reading live progress, `[PARK]`, and the summary table

During execution, each completed trial prints:

- a live status line: `[k/N | %] ld1:parked(2) oncvpsp:1(best 2.48x tol) opium:parked(1) | elapsed 26m42s | rem_budget ... | until-pass`;
- **`best X.XXx tol`** and the summary table column **`BEST/TOL`** report the
  **normalized worst error divided by tolerance** (`<= 1.000x` passes) — never
  raw `meV/atom`;
- **`[PARK]`** notices when an arm stops early because its `stock` hit an
  unrecoverable engine/model limit (such as `APE` open-`d` GGA) or persistent
  `valence_mismatch` after `auto-start` failed or was absent;
- a **`[WARN]`** after 4 consecutive ghost/precheck failures post-stock;
- a final table (`ENGINE/FAM`, `PROFILE`, `TRIALS`, `STATE`, `BEST/TOL`,
  `Z_VAL`, `DETAIL`) showing qualified candidates and stop reasons.

## Discover compatible engines (no manual JSON or engine guessing)

```bash
pseudoforge design --discover-engines --target Fe --xc pbesol --rel full --families nc
pseudoforge design --check-compatibility --target Fe --xc pbesol --rel full --families nc --json
pseudoforge design --safe-controls --engines oncvpsp,ld1 --json
pseudoforge design --target Fe --xc pbesol --rel full --families nc --optimize --budget-core-hours 2
pseudoforge design --target Fe --xc pbesol --rel full --families nc --plan --protocol-out ./fe-protocol.json
pseudoforge design ./fe-protocol.json --plan
```

| Flag | Purpose |
| --- | --- |
| `--discover-engines`, `--check-compatibility` | Inspect all 9 engines (`ld1`, `oncvpsp`, `uspp`, `fhi98pp`, `opium`, `gth`, `atompaw`, `ape`, `adpack`) for availability, family/relativity/XC support, matching published library recipes, and cheap `--dry-run` checks. Prints exact refusal reasons, recommended consumer/format, material-reference guidance, and alternatives. |
| `--safe-controls` | List only safe `searchable` and `lockable` controls per engine (strictly excluding `invariant`, `unsupported`, and `hardcoded` parameters). |
| `--json` | Emit machine-readable JSON output for `--discover-engines` / `--check-compatibility` or `--safe-controls`. |
| `--libraries-only` | Restrict engine selection to published library recipes (e.g., PseudoDojo, SG15, PSlibrary) and exclude `pseudoforge-auto`. |
| `--protocol-out PATH` | Save the auto-generated guided protocol JSON (`kind: "pseudoforge-guided-protocol"`) to `PATH` (defaults to `<output>/protocol.json` during `--plan`). |
| `--cores` | Number of CPU cores / OpenMP threads (`N` or `auto`) for Elk all-electron calculations and QE `pw.x` (defaults to `DESIGN_CORES` or `1` for strict single-core benchmark comparability; atomic generators remain single-threaded). When `mpirun` is available and `cores > 1`, `pw.x` automatically uses MPI with `-nk` k-point pooling on periodic meshes (unwrapping single-rank wrappers so `mpirun` is never nested). |
| `--pw-timeout` | Per-command `pw.x` wall-clock timeout in seconds (defaults to `PW_TIMEOUT`, `1800` for fully relativistic spin-orbit runs, else `600`). |
| `--stop-on-pass` | Stop early as soon as a candidate passes training, numerical convergence drift, held-out qualification, and independent audit. Defaults to `--no-time-limit` with a `--max-trials 200` safety cap when no explicit budget is supplied. |

In the TUI **Settings** menu, **DESIGN_CORES** and **OMP_THREADS** control
multi-core Elk and `pw.x` runs, **Generator engines (9 codes)** lets you set
`<ENGINE>_BIN` paths or build missing engines, and **Reference and DFT
solvers** supports manual paths, **Auto-detect and save**, OS package-manager
installation (`apt`/`dnf`/`pacman`/`brew`) with automatic path configuration,
and `install.sh --deps`. In **Reference design**, **Budget mode** lets you
choose a **Time limit**, a **Trial-count limit** (`--no-time-limit
--max-trials N`), or **Run until a candidate passes full audit**
(`--stop-on-pass`). Expert mode groups safe parameter locks **by engine**
(showing bounds, units, defaults, and locked counts per engine; blank value
unlocks). During execution, the runner prints live progress, per-arm
status/best error, elapsed time, and ETA/remaining budget after every trial,
automatically parks arms hitting unrecoverable engine limits (e.g., open-`d`
GGA in APE) or persistent `valence_mismatch` after fallback failure, uses
gentler `±4%` radius steps for OPIUM to stay inside its ghost-free window,
and prints a summary table on completion.

When `--engines` is omitted, PseudoForge auto-selects all compatible engines
and prints the selection rationale and every excluded engine with its reason.
When you pass an explicit `--engines` entry that is incompatible with the
requested target, XC, relativity, or formulation, the command fails immediately
with the exact refusal reason and compatible alternative engines. When `-o` /
`--output` is omitted with `--target`, PseudoForge creates a fresh timestamped
directory under `~/.cache/pseudoforge/design-runs/<run-id>/` (respecting
`XDG_CACHE_HOME`) and prints its path.

Generated guided protocol JSON files record `schema_version`, `kind`
(`"pseudoforge-guided-protocol"`), `run_id`, `mode`, `target`, `families`,
`engines`, `libraries_only`, `engine_recommendations`, `search`, `reference`
(including ACWF/Elk availability guidance), `discovery`, and the exact
reproducible `cli_command`. You can pass a saved guided protocol JSON file back
as the positional `protocol` argument to `pseudoforge design`.

## Start from an element

```bash
pseudoforge design --target Si --plan -o ./si-plan
pseudoforge design --target Si --budget-core-hours 0.5 -o ./si-design
```

The first run downloads and verifies a pinned ACWF all-electron dataset. The
runner caches it, fingerprints it in the archived protocol and writes the
Quantum ESPRESSO inputs itself. The automatic reference covers scalar PBE
compression energies of cubic elemental phases. Diamond, FCC and BCC
are the default training, qualification and audit phases, respectively.
Use `--phases` to choose three different supported phases or `--reference-cache`
to point to a verified copy for offline use. Use `--valence` to specify the
intended partition for elements without a default or when you want to
include semicore shells. See the [ACWF dataset](https://archive.materialscloud.org/records/yf0rj-w3r97).

Set `--reference-k-mesh` and `--reference-fine-k-mesh` to use a
measured numerical ladder. Each supplies the dimension of a cubic
k-point mesh, with a finer second value. For example, this previews a
denser run for the ten-electron ultrasoft Sr task.

```bash
pseudoforge design --target Sr --valence 10 --families us \
  --phases bcc,fcc,sc --ecutwfc 55 --ecutrho 440 \
  --reference-k-mesh 10 --reference-fine-k-mesh 12 --plan -o ./sr-plan
```

The [calibration record](../contributing/nine-engine-calibration.md) gives
the BCC measurement for the `ld1` starting deck. Each candidate still
undergoes the numerical checks in its own phase splits.

The search considers NC, US and PAW by default, subject to installed
generators and compatibility. It proposes bounded changes and some
coupled controls, uses its training results to allocate remaining trials, and
retains a stock comparator. It reads the stock ONCVPSP channel cutoffs and
USPP inner augmentation radius when preparing the search axes. Override the
candidate set with `--families`,
`--engines`, `--fixed-native` or `--vary-native`. Use `--auto-probes`
to enable these built-in probes on a user-supplied protocol. The normal
generation wizard can launch the automatic search from a scalar PBE
selection. In the main terminal menu select **Reference design**, choose your
target, XC, relativity, and formulation, then pick **Auto-plan** or **Auto-run**
(no manual protocol JSON path needed).

## Screen all compatible native generators

```bash
pseudoforge design --target Si --native-screen --xc pbe --rel scalar \
  --plan -o ./si-native-plan
pseudoforge design --target Si --native-screen --xc pbe --rel scalar \
  --budget-core-hours 0.5 -o ./si-native
pseudoforge design --target He --native-screen --xc pz --rel full \
  --engines adpack --rebuild-variant adpack -o ./he-source-build
```

Use this path to probe generators without a QE or material reference. It
starts from each compatible native stock recipe, varies supported controls
and saves decks, outputs, failures and diagnostics. For example, it reads
the stock ONCVPSP channel cutoffs, USPP inner augmentation radius, FHI98PP
matching radii or ADPACK radial grid and proposes values above and below the
recorded numbers. If an initial radius sweep finds both failed and successful
generation, it also tests the midpoint at the nearest observed boundary
when the budget permits. This path can include
FHI98PP CPI, refitted GTH and ADPACK VPS. Its rankings are confined to
matched atomic diagnostics within a generator. Choose **Probe compatible
generators with native atomic checks** in the terminal for the same workflow.

Use `--rebuild-variant ENGINE` to build a source variant under the run
directory using the normal builder and bundled patches. Build tools and
dependencies must already be available. Use
`--binary-variant ENGINE:LABEL=EXECUTABLE` to add a previously compiled
upstream or experimental version. Each option may be repeated. The report
includes executable, native input and output fingerprints and compares each
variant using the stock input. Source improvements are explicit patches
reviewed and built through the engine's supported build process. Pass
`--rebuild-variant all` to queue the included engines. The stock trial of
each arm runs before any rebuild, and the native time budget includes builds.
The checkpoint records the isolated build settings that affect the requested
engines. A resumed rebuild requires the same settings. Byte comparison is
available when both runs produced a valid artifact.

## Tune coupled parameters for a requested theory

```bash
pseudoforge design --target Si --optimize -o ./si-optimized
pseudoforge design --target Si --rel full --families nc --optimize \
  --max-trials 96 --plateau-tolerance 0.01 -o ./si-full
```

Choose **Auto-run**, **Stock recipes**, or **Manual deck** under **Reference
design** in the TUI. In each run, PseudoForge discovers compatible
engine/formulation pairs and takes turns running each pair. It starts with
the stock recipe and measures increases and decreases in each applicable
control, along with coarse coupled changes. When a complete sweep finds a
resolved improvement, it moves the center and sweeps again. Otherwise it
reduces the step size. Categorical choices and discrete values are tested
when the native input can represent them. Failed attempts are retained.
When the generator detects a bound ghost state, the joint search tries
supported local-channel and radius changes before the general sweep.
APE reports the checked states and identifies the affected angular
channel when available. APE trials with missing or inconclusive native
bound-state evidence are refused. Each recovery is a separate trial
subject to the same physics, fixed controls and numerical gates.
Joint design also refuses ONCVPSP trials with a reported positive-energy
ghost and records the lowest basis cutoff at which it was reported.
The report keeps that diagnostic separate from bound-state evidence.
Direct `generate` uses the selected recipe and manual settings for one
generation.

Successful donors can reopen a finished recipient search. Shared channel
radii travel as relative
changes from each engine's own stock. GTH Gaussian widths can receive a
relative-radius hypothesis and are refitted in their native representation.
The same rule can propose a radius change between formulations when both
are requested and their measured recipes have the same valence count. A
transfer is a new experiment in the recipient, with its own before-and-after
metric, numerical allowance and outcome. Native optimizer controls such as
ONCVPSP projector separation and OPIUM optimization basis size are evaluated
in the engine that defines them.

Each report records the search space, attempted axes, fixed controls and
exclusion reasons, including the possible transfer paths for the actual
decks. The requested element and theory stay fixed. Each generator writes
its requested formulation. Use `--valence` to enforce one core/valence
partition. Comparative scores require a matching partition.
Use `--native-input ENGINE=DIR` to start tuning from a compatible native
deck and `--fixed-native ENGINE:KEY=VALUE` to keep a supported control
fixed. For example, `ld1:beta=0.25` locks an SCF control and
`oncvpsp:qcut.s=5.12` locks a native channel control. Pass an explicit
channel list as `ld1:channel_radii=s:1.9,p:2.1`. The run archives the deck
and verifies its hashes before each trial
for that engine. With a custom starting deck or lock, an unmodified recipe
runs as `stock` for comparison. Only candidates from the customized search
can be selected for that engine.

```bash
pseudoforge design --target Si --optimize \
  --fixed-native oncvpsp:qcut.s=5.12 --plan -o ./si-joint-plan

pseudoforge design --target Si --optimize \
  --no-native-transfer --max-trials 24 -o ./si-joint-control
```

Use `--no-native-transfer` to compare search policies with the same decks,
candidate limit, wall budget and input settings. In joint search, selected
binary variants receive the same assessment as the installed executable.
When a same-input variant wins, later trials can explore deck
changes with that executable and retain its identity in the report.

Use `--stocks-only` to evaluate one default recipe per eligible arm.
Add `--compare-native ENGINE=DIR` to also run a user-supplied native deck
without tuning it. If you have one particular engine in mind, add
`--engines ENGINE`. You can create an editable input with
`pseudoforge prepare` before using either manual path.

`--optimize` defaults to at most 600 attempted candidates and no wall-clock
limit for training. Set `--max-trials`, `--budget-core-hours`, or both to
control the search, and send `--resume -o <dir>` to continue an interrupted
`--optimize` or `--native-screen` run from its saved `.attempts/` and
`checkpoint` ledger (`--status` reports current phase and usage). A short run
may stop partway through a sweep. The default minimum relative gain for a move
is 1%, and QE/DFT comparisons also require the gain to exceed the measured
numerical drift. When local sweeps at step 1.0 stall around `stock` without
improvement, the search tries a coarse step 2.0 escape and coupled adjacent
axis perturbations on refined steps; the report records the best measured
inputs, `resolution_stop.reason`, `failure_stage`, and `pareto.cohorts`
(ranking native/cutoff metrics only within matched formulation, valence, and
consumer cohorts, while allowing `cross_cohort_material` ranking only against
a shared all-electron material reference). Pass `--selection {cost,accuracy,pareto}`
to rank feasible candidates by base SCF time, worst normalized error, or
accuracy–cost Pareto utopia distance. Local convergence requires comparable
observations in the final measured neighborhood and at least one valid probe.
Use `--plateau-patience` to raise that minimum. Local convergence describes the
tested neighborhoods and step sizes within this bounded search.

The scheduler gives each eligible search arm an initial sweep before
concentrating on promising candidates. When no arm has a feasible
training result yet, the arms with the fewest attempts have priority.
For a recipe rejected by a ghost diagnostic, a donor from the same
portfolio can seed a repair using validated mapped controls when its
measured valence partition matches the target. The recipient runs its
own generation, spectral checks and material evaluation.

If a joint search reaches its budget while it still has queued proposals,
add trials or training time in **Reference design → Add budget and
continue searching**, or use the CLI.

```bash
pseudoforge design --resume -o ./si-design --extend-trials 24 --extend-hours 1
```

Omit the extension for a limit the task does not use or has not reached.
The checkpoint retains the completed trials, the measured artifacts, and
the search queue. If an independent audit has already been locked, a
fresh audit split is needed for additional training. The report lists
each engine's verified finalist and picks the highest-ranked passing
finalist using the original training ranking.
Each arm works through its feasible training candidates on the
qualification split until one passes. It locks that candidate before
opening the independent audit.

### Evaluate candidates against an all-electron reference

With `--reference-source auto`, PseudoForge tries pinned ACWF when the
requested theory is scalar PBE, then tries local Elk if ACWF is unavailable.
Choose `--reference-source elk` to calculate the reference with Elk. The
unary preset supports PBE, PBEsol and Perdew–Zunger LDA (`pz`) with scalar
or full relativity. The preset uses nonmagnetic cubic cells and compares
electronic free-energy changes under 6% compression. It defaults to ACWF
volumes, which can be replaced with one `--elk-volume PHASE=A3` for each
chosen phase. Volumes are in Å³ per primitive cell. The reference checks
three basis and k-point settings and rejects numerical drift over 1 meV per
atom. These checks cover compression for the selected structures.

~~~bash
# Point to an existing installation, or use ./install.sh --with-solver elk
pseudoforge config --set ELK_BIN=/path/to/elk
pseudoforge config --set ELK_SPECIES_DIR=/path/to/species

# Preview the all-electron run before starting
pseudoforge design --target Si --xc pbe --rel full --reference-source elk \
  --phases diamond,fcc,sc --reference-only --plan -o ./si-elk-plan

# Prepare the reference without running generators
pseudoforge design --target Si --xc pbe --rel full --reference-source elk \
  --phases diamond,fcc,sc --reference-only --reference-hours 1 -o ./si-elk
~~~

In the terminal, configure these tools under **Settings → Reference and DFT
solvers**. The design runner stores converged Elk points by input and binary
checksum. Later runs reuse matching points. Each completed reference writes
`reference.json` and `material-inputs/protocol.json`, with raw Elk files and
checksums in `material-inputs/elk/`. Reuse the protocol with
`--material-reference` and keep its original report and evidence beside it.
A failed convergence check retains
completed points in the cache. Set the initial Elk integration meshes with
`--elk-k-mesh` and `--elk-fine-k-mesh`. If a phase exceeds the drift limit,
the runner increases that phase's mesh within the reference budget and
`--elk-max-k-mesh`. The independent QE comparison has its own
`--reference-k-mesh` and `--reference-fine-k-mesh`. The reference budget
is separate from the generator training budget.
If the QE observable exceeds its numerical drift allowance, an explicit
automatic reference permits up to two additional refinement windows by
default. Set `--qe-refinements 0..3` to choose that limit. The finer window
reuses the previous finest calculation and tests a higher cutoff and a
denser mesh. The result retains the rejected windows and requires both
numerical stability and the original physical tolerances in the accepted
window. A separate retry handles an explicit QE SCF nonconvergence
message by reducing density mixing and allowing more electronic
iterations. The input, output and timing of both attempts remain
traceable. An imported protocol can opt in with `max_refinements` in
its convergence settings. Training refinements and retries consume the
same configured wall budget as other trials.

For compounds, other theory, or your own benchmark properties, supply a
protocol for the same element, XC, relativity and valence partition. It must
include convergence settings and separate all-electron `train`, `test` and
`audit` splits. A compound protocol freezes the other elements' UPFs while
the selected element is tuned. The optimizer uses native stock recipes and a
shared numerical schedule, with starting cutoffs set by `--ecutwfc` and
`--ecutrho` in Ry. The protocol supplies the material references and tighter
convergence levels.

```bash
pseudoforge design --target Si --material-reference references.json \
  --ecutwfc 90 --ecutrho 360 --families nc -o ./si-material
```

An explicit reference request fails early if the reference or every usable
consumer is unavailable. With plain `--optimize`, PseudoForge uses the
catalog if available and can fall back to numerical or atomic checks.
Material finalists are selected using training and qualification results
before the independent audit. Its report includes stock audit results
when measurable. Qualification and audit run after the training budget.
If the automatic material reference is unavailable, compatible UPFs use the
QE cutoff ladder and a second structure for cutoff qualification. This
measures numerical convergence of the deformation energy. FHI98PP CPI, GTH
and ADPACK OpenMX VPS use matched engine-local diagnostics. The report
identifies the evidence used by each engine and loads on the website's
**Reference Design** page. `selected_qualified` records a successful
all-electron material audit for this workflow. `cutoff_qualified`,
`native_screened` and `generated` record their respective evidence.
Use `--pw` to select a QE executable.

## Automatic engine discovery

Use a protocol containing the training and held-out references and a
`valence_electrons` value for the target. Set common initial plane-wave
cutoffs in Ry and a single-core training budget. Preview first.

```bash
pseudoforge design references.json --auto --families nc --ecutwfc 90 \
  --ecutrho 360 --budget-core-hours 0.5 --plan -o ./engine-plan
pseudoforge design references.json --auto --families nc --ecutwfc 90 \
  --ecutrho 360 --budget-core-hours 0.5 --qualify-top 3 -o ./engine-search
```

Use `--engines ld1,oncvpsp,opium` to narrow the list. Multiple
formulations can be requested with `--families nc,us,paw`. The generator
registry and the local CLI checks decide which arm has a usable route to
QE. The report records included profiles and reasons for exclusion. The
automatic runner evaluates UPFs in QE. OpenMX VPS, GTH, and other engine
outputs remain available through their own generation workflows and
consumers. A compatible input can still fail native generation; its
attempt and reason remain visible. Adaptive and uniform schedules start
each arm with its declared baseline as budget permits.

Choose **Expert plan** (or **Expert run**) in the TUI to set an
engine list, strategy, candidate limit, budget mode, and per-engine safe locks
without editing the reference file. For example, the CLI version fixes the
ONCVPSP s-channel basis size and varies its p-channel optimization cutoff:

```bash
pseudoforge design references.json --auto --families nc --engines oncvpsp \
  --ecutwfc 90 --ecutrho 360 --budget-core-hours 0.5 --search-strategy uniform \
  --fixed-native oncvpsp:nbas.s=8 --vary-native oncvpsp:qcut.p=5.0,5.4 \
  --plan -o ./expert-plan
```

Repeat `--vary-native` for independent axes. Each engine's native
capability checker validates the expanded combinations. A custom native
grid replaces the default radius sweep for that engine. Use
`--radius-scales ""` to turn off the default sweep entirely. Expert
controls set in the protocol remain available in the automatic workflow.

To keep all choices in the reference JSON, replace `candidates` with a
`portfolio` object. These fields can also override the defaults when
using `--auto`.

```json
{
  "families": ["nc"],
  "ecutwfc": 90,
  "ecutrho": 360,
  "training_core_hours": 0.5,
  "radius_scales": [0.96, 1.04],
  "overrides": {
    "opium": {
      "profile": "opium",
      "options": {"engine_options": ["method=tm"]},
      "grid": {"rcut_scale": [0.92, 0.96, 1.04]}
    }
  }
}
```

Each override belongs to its engine. It can supply a profile, fixed native
options, a search grid, and a `params` directory from `prepare` or an
existing vetted native deck. An empty `radius_scales` list requests only
the baselines plus explicit overrides. With a manual `candidates` list,
`params` is also available per candidate. The runner archives the
directory and checks it on resume. Keep output outside the input directory.

### Optional NC radius transfer

`--transfer-radii` (or `portfolio.transfer_radii: true`) allows a single
transfer-guided proposal on an adaptive or Bayesian run with fixed valence
and convergence data. When a bounded radius-only change beats its donor
baseline by more than the measured QE drift and a practical margin, it may
prioritize a same-direction trial already in a different recipient
engine's NC grid. The supported mappings are limited to `ld1`,
`oncvpsp`, and `opium`. The recipient retains its own native deck, and
its trial consumes the ordinary budget. The result still needs its own
training and held-out measurements. Each activated proposal is recorded
with the donor candidate in `search.decisions`. A nonzero proposal count
records an attempt, and the report gives its measured outcome.

Use `--transfer-exact` with automatic discovery, or set both
`search.transfer_exact` and `search.transfer_radii` in a manual protocol, to
map the donor's exact dimensionless radius scale onto another generator's own
NC stock radii. For example, a resolved donor scale of 0.94 means scaling the
recipient's native radii by 0.94. Both engines keep their own base radii and
native files. This mode freezes any missing recipient deck before running
the search and reserves it for an evidence-gated proposal. It accepts donor
scales within 0.80–1.20, allows one mapped trial per recipient engine, and
charges each to the existing training budget and candidate limit. Records
in `search.decisions` carry the donor ID and applied scale. Rank the
recipient using its own measurements. The map currently supports only the
three NC paths listed above.

`--transfer-native` enables the broader, exact mapping and is the default
for adaptive and Bayesian `--target` searches. It can carry one or several
jointly measured changes from a donor. It supports dimensionless matching
radius scales for NC (`ld1`, ONCVPSP, OPIUM, APE), US (`ld1`, USPP), and
PAW (`ld1`, AtomPAW). The mapper also handles s, p or d local channels for
NC (`ld1`, ONCVPSP, APE), and switching NLCC on or off for NC (`ld1`,
ONCVPSP, APE) and US (`ld1`, USPP). Donor and recipient must pass
the theory, valence and convergence checks. A recipient can get up to two
mapped trials and must earn its own ranking. A mapped trial that shows its
own resolved gain can nominate the controls for another eligible generator
within the same budget. Exact controls that lack a
validated shared meaning stay in the native search for their own engine.

### Recommend an evaluated finalist

Use `--qualify-top 3` or set `"qualify_top": 3` in the protocol. The
runner freezes a shortlist from feasible training results and adds the
generated stock of each represented engine/formulation. It evaluates them
on the cases marked `test` and ranks the candidates that pass according
to the protocol's cost or accuracy objective. These cases are now a
qualification set. Their measurements contribute to the recommendation.
For an independent assessment, add separate cases and groups marked
`audit`. The locked recommendation is evaluated once on that split.
The run reports an empty recommendation if the independent audit fails.

The `recommended` object identifies the chosen generator, native options,
project path and UPF fingerprints. Its scope tells you which assessments
were run. With a shortlist, exit code 0 means a qualified recommendation
was recorded. Exit code 2 means none was recorded. Training limits cover
generation and training runs. Qualification and independent audit are
accounted separately.

### Reproduce the settings of a reported candidate

Read the candidate's engine, profile and options from its report. For example,
the solid campaign's OPIUM oxygen candidate `ox-011` uses these settings:

```bash
pseudoforge generate -e O --engine opium -p opium -t nc -x pbe -r scalar \
  --rcut-scale 0.84 --engine-option method=tm --no-autofix -o ./oxygen-ox-011
```

Use the archived UPF for byte-for-byte benchmark reproduction. A fresh OPIUM
run can record a different execution timestamp even when the operator's
data match. The default OPIUM profile retains its ordinary recipe. The
strength and scope of the tuned case are recorded in the
[evidence status](../contributing/evidence-status.md).

## Run the worked Si example

From the repository root, with `ld1`, ONCVPSP and AtomPAW installed:

```bash
python3 examples/design-si/make_reference.py --pw /path/to/pw.x -o ./si-reference
pseudoforge design si-reference/protocol.json --plan -o ./si-plan
pseudoforge design si-reference/protocol.json --pw /path/to/pw.x -o ./si-design
```

The first command computes the reference; it does not contain invented reference
values. It uses the repository's Si PBE ONCV fixture at 80 and 100 Ry and checks
the change in forces and stress before writing the protocol. Both calculations
use the same small 2×2×2 k mesh. This is a demonstration against a
cutoff-checked pseudopotential reference, **not an all-electron verification**.
Increase and converge the k mesh and extend the environments for a research study.

The example compares five candidates from three generators: two ld1 PAW radius
scales, two ONCVPSP NC radius scales, and AtomPAW PAW. Training uses displaced
diamond Si; the test uses a displaced, compressed cell. Change the candidate
list if an engine is unavailable. All candidates use the same functional and
relativity as the reference. Candidate failures are kept in the report.

Output directories must be new or empty. Neither this command nor `optimise`
deletes previous projects. A failing held-out test leaves the training choice
unchanged; the program does not try alternatives until the test set passes.

## Protocol

A protocol is JSON with `schema_version: 1`, `element`, native `xc`, `relativity`,
`candidates`, and `benchmarks`. Unknown and duplicate keys are rejected.
Paths are relative to the protocol file. There must be both `train` and `test`
cases. Identical input templates in both splits are refused. For scientific
benchmarks, give each case a `group` for its structural family or material.
The runner refuses a declared group in both splits and energy anchors from
different groups. Group labels should follow the protocol's physical design.
Set `valence_electrons` to a positive number when comparing a fixed valence
partition. The runner checks the generated UPF header before starting QE and
keeps a mismatch as a failed attempt.

A candidate describes `id`, `engine`, `family`, `profile`, `ecutwfc`, `ecutrho`,
and `options`. The supported option keys follow the shared physics specification:
`config`, `core_hole`, `zed`, `zval`, `nlcc`, `rcore`, `rho0`, `which_augfun`,
`rmatch_augfun`, `lloc`, `rcloc`, `rcut_scale`, `nc_form`, `beta`, `tr2`, `lsd`,
`gipaw`, `extra_projectors`, `channel_radii`, and `engine_options`.

Boolean flags use JSON booleans. `extra_projectors` and `channel_radii` use lists
of strings, such as `{"channel_radii": ["s:1.7", "p:1.8"]}`.
`engine_options` is also a list, for example `["qcut.s=5.12", "nbas.s=8"]`;
the same typed native catalogue validates it. Other values are
scalars. An optional `grid` maps option keys to lists of alternative values;
their Cartesian product is expanded, up to 256 candidates. A key cannot be in
both `options` and `grid`. Unsupported engine controls are refused by the same
core validation used for ordinary generation. Published ONCVPSP and OPIUM decks
cannot have their configuration rewritten with `--config`; supply a complete
edited native input to ordinary generation, or choose a supported construction.

For a finite-pool random baseline, set the top-level
`"search": {"strategy": "random", "seed": 19, "max_trials": 8}`. The seed
determines the order of distinct candidate IDs in the expanded pool. The report
records that order before generation and a failed attempt counts toward the
trial limit. Limit trials to the available candidate count. This matches
methods by number of trials. A comparison by CPU-hour needs separate resource
accounting.
Use `"strategy": "uniform"` for seed-controlled round-robin allocation
across distinct engine/formulation pairs. The runner skips exhausted pairs
and continues with the remaining candidates.

Use `"strategy": "adaptive"` to update allocation from completed training
trials. The scheduler tries each available engine/formulation pair once when
the budget permits. It then uses an upper confidence bound on the observed
feasibility and error score, normalized by the square root of relative median
trial CPU cost. Candidate order within each pair is seeded. The report records
each decision and the scores used. An adaptive `--plan` shows a uniform
preview because no training observations exist yet.

Use `"strategy": "bayesian"` to retain the adaptive arm policy and select
parameters within each arm with a Gaussian-process upper confidence bound.
The model learns the bounded score from completed training trials, including
failed attempts. Its kernel normalizes numeric settings, including named
controls such as `qcut.s`, matching and augmentation radii by channel, and
extra-projector energies. It handles categorical choices within the same
engine/formulation. It chooses among declared grid
points and records the acquisition score. It does not fit the atomic solver
or extrapolate outside the supplied candidate space.

Each seeded strategy can set `"training_wall_seconds"` alongside
`"max_trials"`. The clock starts before the first training trial. Running
commands receive the remaining time, and a trial interrupted at the deadline
is charged to the budget. Held-out verification starts after the selection
and is recorded separately. For reproducible performance comparisons, use
the same resources, settings and budget across strategies. A serial local
elapsed-time budget is distinct from a scheduler's allocated core-hours.

On Linux, use `"training_core_hours"` in place of `"training_wall_seconds"`
to restrict the run to one inherited logical CPU and cap elapsed training time
on that CPU. `training_core_hours` is single-logical-CPU active training wall time enforced by CPU affinity. It is not a scheduler reservation; cluster-accounting adapters are future work. For example, `0.05` allows 180 seconds of active training. Setup,
held-out evaluation and measured child-process CPU time have separate fields
in the report. A CPU affinity mask can share the physical core with other
processes. Use the same host and an isolated CPU allocation for comparisons.

## Continue an interrupted run

```bash
pseudoforge design --status -o ./si-design
pseudoforge design --resume -o ./si-design
```

Use Ctrl+C or send SIGTERM to pause the process. The checkpoint retains
completed trials, the seeded search history and the elapsed budget already used.
An interrupted attempt keeps its logs and retries in a new directory if
training budget remains. A paused held-out evaluation keeps the candidate
chosen from training. The output directory has one writer at a time.

Resume uses the archived protocol and checksums, including fixed
pseudopotentials. It checks the identified generator and solver executables,
configuration, installed sources and saved pseudopotentials. Keep any external
engine parameters and runtime libraries pinned for the run. An unclean active
attempt can be recovered when the same Linux installation reports a different
kernel boot ID.
Completed measurements remain intact. Recovery preserves interrupted files
and starts any retry in a new directory. For training, the elapsed wall
interval since the attempt began is charged up to the remaining budget. A
clock rollback charges the remaining capped budget. Lost CPU time stays
unknown. An unchanged or missing boot ID leaves recovery blocked because
an earlier solver group may still be running. The viewer shows phase and usage.

Every benchmark has an `id`, `split`, local `input` template, `reference` and
`tolerances`. A reference contains:

- `source`: a citation or traceable calculation identifier;
- `kind`: `all-electron`, `converged-pseudopotential`, or `synthetic-test`;
- `xc` and `relativity`, matching the generation specification;
- the required measurements: `forces_Ry_bohr`, `stress_kbar`, or `energy_Ry`.

Force references contain one three-component row per atom. Stress is a 3×3
matrix in kbar. The available constraints are:

| Tolerance key | Error evaluated |
| --- | --- |
| `force_max_Ry_bohr` | Maximum absolute Cartesian component error across atoms |
| `stress_max_kbar` | Maximum absolute component error in the stress tensor |
| `relative_energy_Ry_atom` | Error in an energy difference per atom, relative to `relative_to` |

Absolute total energies from different pseudopotentials do not share an energy
zero. Energy constraints therefore require `relative_to`: another case in the
same split with the same composition and atom count. The reference energy
difference is subtracted from the candidate's energy difference before division
by atom count. Training and test anchors cannot cross splits.

## Consumer backends, QE templates and mixtures

UPF material protocols evaluate generated pseudopotentials through Quantum
ESPRESSO `pw.x`. Under `--native-screen` and `--optimize`, `tools/pf_consumer.py`
also evaluates native formats through configured external consumers (`abinit`
for FHI98PP `cpi` and GTH `gth`, `cp2k` for GTH via `--cp2k-basis`, and
`openmx` for ADPACK `openmx` VPS via `--pao-dir` or `--consumer`, using a
`400/450/500 Ry` default real-space cutoff floor to eliminate eggbox drift),
recording resolved consumer paths, hashes, and availability in the report's
`consumers` map. Multi-engine comparisons across distinct DFT consumers and
basis sets stay stratified into comparable `(family, valence, consumer)` cohorts
unless normalized against a shared all-electron material reference.

Templates must request a single-point `calculation='scf'`, declare matching
`nat`, `ntyp`, `ATOMIC_SPECIES` and `ATOMIC_POSITIONS`, and contain:

```text
{{PSEUDO_DIR}}  {{UPF}}  {{ECUTWFC}}  {{ECUTRHO}}  {{OUTDIR}}  {{PREFIX}}
```

`{{ELEMENT}}` is optional. Request `tprnfor=.true.` for force measurements and
`tstress=.true.` for stress. `input_dft` is refused so it cannot override a
candidate's functional. For fully relativistic calculations, the author must
include the appropriate spinor settings and match the reference treatment.

To study a compound, supply the other elements' UPFs in `fixed_pseudos`, a map
of element symbols to paths. Their species records use `SYMBOL.fixed.UPF`;
the generated species uses `{{UPF}}`. The fixed files are copied and hashed so
every candidate sees the same environment. The protocol author is responsible
for their functional and relativistic consistency with the reference.

## Selection, records and limits

`repeats` defaults to 3. Each repeat uses a fresh scratch directory (and one
OpenMP/BLAS thread by default; pass `--cores` or set `DESIGN_CORES` for
multi-core OpenMP Elk and MPI `-nk` QE `pw.x`). The sum of the median times per
training case is the cost.
The worst physical error over repeats is divided by each stated tolerance.
A candidate is feasible only when every training constraint is satisfied.
The report includes the nondominated training candidates in cost/error space
and records `pareto_domain` alongside `selection_objective`.
By default (`"selection": "cost"`), selection chooses the feasible candidate
with the lowest measured base-setting SCF time. Ties use its worst normalized
error across all completed numerical levels and then its ID. With
`"selection": "accuracy"`, error comes first and time breaks ties. With
`"selection": "pareto"`, feasible candidates are ranked by normalized
accuracy–cost utopia distance after filtering to nondominated frontier choices.
Use `"accuracy"` or `"pareto"` for matched fixed-cutoff comparisons. A loaded
machine can change wall-time rankings. The report records the host and solver
identity.

### Test numerical stability

Add an optional block at the protocol's top level. For example, a candidate
using 60/480 Ry can be checked with three successive increases.

```json
{
  "convergence": {
    "base_k_mesh": [8, 8, 8],
    "tolerance_fraction": 0.1,
    "levels": [
      {"ecutwfc": 80, "ecutrho": 480, "k_mesh": [8, 8, 8]},
      {"ecutwfc": 80, "ecutrho": 640, "k_mesh": [8, 8, 8]},
      {"ecutwfc": 80, "ecutrho": 640, "k_mesh": [12, 12, 12]}
    ]
  }
}
```

In every template, use `K_POINTS automatic` followed by
`{{K_MESH}} 0 0 0`, or the desired three shifts. To use QE's specialized
gamma-only solver, use `K_POINTS gamma` and declare a `1 1 1` mesh at
every level. Every level must increase
at least one setting and keep the others the same or tighter. The evaluator
runs each tighter level once. It compares forces, stress and signed energy
differences with the preceding level and with all base repeats. For each
metric, the maximum drift must fit within the specified fraction of the
benchmark tolerance. The physical reference limits must also pass at every
level. A failed level stays in the report. `cost_seconds` is the sum of
per-case median SCF times at the base settings. `qualification_scf_seconds`
extends this sum to completed tighter levels. The report also retains the
base error ratio as `base_worst_normalized_error` and the actual elapsed
generation and training trial times. A pass establishes stability across the
declared levels and structures.

The report also records OS-reported CPU time for local child processes in
each generation and training trial, including completed failed attempts.
Held-out and setup CPU and elapsed time have separate counters. The active
training clock includes scheduling and checkpoint overhead. Child-process
CPU measurements cover the workers the operating system reports as reaped.

Every generation runs with `--no-autofix`; the search must evaluate the requested
parameters. A bound ghost detected by ONCVPSP is refused even with optional
tests off. Engine-specific atomic grades are retained as diagnostics, never
used as a common cross-engine accuracy score. A force/stress test is not a
complete ghost search or a proof of transferability in other environments.

`report.json` records commands, failed candidates, training measurements,
the locked selection, held-out results, reference kinds, checksums and scope.
`protocol-inputs/protocol.json` and the copied inputs form a portable snapshot.
Generated inputs, UPFs, atomic diagnostics and every QE input/log remain in
the candidate directories. Timeouts terminate the complete solver process group.

When the selected engine and formulation have a generated candidate declared
with `"stock": true`, the runner locks that baseline before starting the
held-out calculations. It evaluates both operators on the same cases and
records the baseline under `baseline`, including its own accuracy, drift
and runtime. If the selected candidate is the baseline, its assessment is
reused. A fixed native override on a stock definition also applies to that
declared baseline. The `selected` field always identifies the training pick.
No alternative is promoted after inspecting the test data.

The [version 1 report schema](../reference/design-report.schema.json) includes
`outcome`. The final states are `selected_qualified`, `baseline_qualified`
and `no_verified_candidate`. When only the baseline passes the outcome is
`baseline_qualified`. In that case the baseline is verified on the supplied
cases and `meets_reference_constraints` for the training pick remains false.
Synthetic fixtures leave both qualification flags false.
Exit code 0 means the training selection qualified, 2 means it did not
qualify, and 1 means an input or setup error. A successful `--plan` returns 0
and records no physical measurement. Older schema version 1 reports may omit
`baseline` and `outcome`.
An orderly SIGINT or SIGTERM exits with 130 or 143 after saving the pause.

This implements the measurement and selection workflow. Establishing a new
scientific advantage requires a broader benchmark, independent reference data,
comparison to published libraries and equal-budget search baselines. This
workflow and a successful example cannot guarantee journal acceptance.
