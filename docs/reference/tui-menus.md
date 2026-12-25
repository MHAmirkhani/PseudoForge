# Complete TUI Menus, Buttons & Submenus

Every screen, button, menu item, toggle, and submenu in PseudoForge's terminal
interfaces — verified directly against `lib/tui.sh`, `lib/ui.sh`, and
`lib/wizard.sh`.

```bash
pseudoforge            # full TUI (10-layer wizard + Reference design + Tools + Settings)
pseudoforge tui        # same full TUI explicitly (alias: menu)
pseudoforge wizard     # shorter 6-step guided flow (text fallback without whiptail)
```

For the CLI counterparts of every item below, see
[Command line reference](cli.md) and [Reference Design CLI](design-cli.md).

---

## 1. Main Menu (`tui_main`)

All **17** top-level entries:

| Tag | Menu label | What it opens | CLI equivalent |
| --- | --- | --- | --- |
| `guided` | Generate -- guided, layer by layer | 10-layer generation wizard (`tui_wizard`) | `pseudoforge generate ...` |
| `quick` | Generate -- I know what I want | Quick single-prompt generation (`ui_quick`) | `pseudoforge generate ...` |
| `design` | Reference design -- automatically search compatible engines | Guided optimization wizard (no manual JSON needed) | `pseudoforge design ...` |
| `recipe` | Start from a recipe saved earlier | Pick a saved recipe (`tui_load_recipe`), then review | `pseudoforge generate --recipe NAME` |
| `advanced` | Advanced options are hidden / shown | Toggles whether layer 10 (**Advanced settings**) runs in the guided flow | physics override flags |
| `tools` | Advisory, provenance, coverage, and more | Opens the **Tools** submenu (9 items) | `advise`, `compare`, `cutoff`, etc. |
| `profiles` | Library profiles and what they cover | Browses all library profiles (`*` = catalog-only) | `pseudoforge list profiles` / `show` |
| `recipes` | Browse the recipe database | Browses shipped PSlibrary/native recipe decks | `pseudoforge list recipes EL` |
| `xc` | Exchange-correlation functionals | Browses native vs proxied XC functionals | `pseudoforge list functionals` |
| `validate` | Validate existing pseudopotentials | Structural validation of files in a directory | `pseudoforge validate <file>...` |
| `repair` | Detect and repair defects in pseudopotential outputs | 5-step non-destructive repair flow (`tui_repair`) | `pseudoforge repair <project>` |
| `import` | Import a third-party library and test it | Registers external UPFs into a project and validates | `pseudoforge import <dir>` |
| `reports` | Open a previous project's report | Picks a project and views `reports/summary.txt` | `pseudoforge report <project>` |
| `settings` | Settings (`$PF_RC`) | Cores, threads, 9 engines, 5 solvers, paths, defaults | `pseudoforge config ...` |
| `doctor` | Check this machine | Same `doctor_checks` records as CLI and HTTP API | `pseudoforge doctor` |
| `history` | History of commands run here | Last 20 commands saved in `~/.pseudoforge/history` | — |
| `help` | Help | Opens the 5-item Help menu | `pseudoforge help` |

---

## 2. Reference Design (`tui_design`) — Optimize & Auto-Design

### Top-level Reference design menu

| Tag | Menu label | What it does |
| --- | --- | --- |
| `guided` | Guided search wizard -- pick element, preview or run | Collects target element, formulations checklist (`nc`/`us`/`paw`), XC (`pbe`/`pbesol`/`pz`/`pw91`/`revpbe`/`blyp`/`other`), and relativity (`scalar`/`full`/`nonrel`), then runs discovery and opens the action menu |
| `load-protocol` | Load existing protocol JSON (advanced opt-in) | Opens the 6-item **Load existing protocol** submenu below |
| `status` | Read an existing project's status | Runs `pseudoforge design --status -o <dir>` |
| `resume` | Resume an existing project | Runs `pseudoforge design --resume -o <dir>` |
| `extend` | Add budget and continue searching | Prompts additional trials and/or wall hours, then runs `--resume --extend-trials N --extend-hours H` |
| `help` | Read protocol, manual controls and examples | Opens `docs/how-to/reference-design.md` |

### Guided action menu (all 10 buttons)

Reached after picking element, formulations, XC, and relativity — protocol JSON
is generated automatically under `~/.cache/pseudoforge/tui-protocols/<run-id>/protocol.json`:

| Tag | Menu label | Runs DFT? | AE ref? | Safe locks? | CLI equivalent |
| --- | --- | --- | --- | --- | --- |
| `auto-plan` | Auto-plan -- preview compatible engines & save protocol | No | Checks availability | No | `--plan --protocol-out ...` |
| `auto-run` | Auto-run -- budgeted multi-engine search | Yes | Auto | No | `--optimize` |
| `stock` | Stock recipes -- compare each engine's default recipe | Yes (if available) | Auto | No | `--optimize --stocks-only` |
| `library` | Published library -- PseudoDojo/SG15/PSlibrary if present | Yes (if available) | Auto | No | `--libraries-only --stocks-only` |
| `expert-plan` | Expert plan -- pick controls, locks & budget, preview | No | Checks availability | Yes | expert flags + `--plan` |
| `expert-run` | Expert run -- pick controls, locks & budget, run | Yes | Chosen | Yes | expert flags + `--optimize` |
| `native-run` | Native screen -- atomic checks only (no DFT consumer) | No | No | No | `--native-screen` |
| `manual` | Manual deck -- compare exact native deck to defaults | Yes (if available) | Auto | N/A | `--optimize --stocks-only --compare-native ENGINE=DIR` |
| `load-protocol` | Load existing protocol JSON (advanced opt-in) | Depends on file | Depends on file | Inside file | `pseudoforge design <protocol.json>` |
| `help` | Read design help and protocol schema | — | — | — | — |

### Submenus inside the guided optimization flow

1. **Compatible engines** (checklist): runs `tools/pf_discover.py` across all 9
   engines; compatible engines are pre-selected `on` with `family | profile | format/consumer`; incompatible ones are shown disabled with their exact reason.
2. **Valence partition**: shown automatically when Elk or ACWF requires an
   explicit partition, listing physical core/valence splits from
   `data/elements/table.tsv` (plus `default` in expert mode and `custom`).
3. **Expert search mode** (`expert-plan` / `expert-run`):
   - `joint` — Tune eligible engines and share mapped controls (Transfer v2)
   - `separate` — Tune eligible engines independently (`--no-native-transfer`)
   - `stock` — Compare default/stock recipes only
4. **Search strategy** (`expert-plan` / `expert-run`):
   - `adaptive` — Adaptive cost-aware allocation (UCB1)
   - `bayesian` — Bayesian (GP-UCB)
   - `uniform` — Uniform round-robin
   - `random` — Seeded random
5. **Budget mode**:
   - `time` — Wall hours (e.g. `0.5`, `1.0`, `2.0`) + optional max trials in expert mode
   - `trials` — Trial-count limit (`--no-time-limit --max-trials N`, default `30`)
   - `until-pass` — Run until a candidate passes full audit (`--stop-on-pass`, default safety cap `200` trials)
6. **Selection objective**: `accuracy` (lowest error), `pareto` (accuracy-cost
   tradeoff), or `cost` (lowest wall time).
7. **Material reference**: `acwf` (pinned scalar-PBE catalog), `elk` (local
   all-electron generation), or `available` (numerical/atomic fallback).
8. **Expert parameter locks (by engine)**:
   - Engine list shows `<locked> locked / <total> safe controls` for each chosen engine.
   - `done` — Continue to review.
   - `clear` — Clear all parameter locks.
   - Per-engine **Safe controls** list shows `searchable`/`lockable` controls with bounds, units, and default (blank value unlocks). Invariant, unsupported, and hardcoded controls are excluded.
9. **Manual deck** (`manual`): pick **Manual deck engine**, then enter **Native deck directory**.
10. **Review generated plan** (5 buttons):
    - `run` — `Run now` (or `Preview now (--plan)`)
    - `view-proto` — Inspect the generated `protocol.json`
    - `change-out` — Change output directory
    - `back` — Return to engine/options step
    - `cancel` — Return without running

### Load existing protocol submenu (`tui_design_load_protocol`)

All **6** options for an existing `protocol.json`:

| Tag | Meaning |
| --- | --- |
| `plan` | Validate a protocol file without running solvers (`--plan`) |
| `run` | Run a protocol file in a new project |
| `auto-plan` | Compatibility discovery + `--auto --plan` on a protocol file |
| `auto-run` | Budgeted `--auto --qualify-top 3` search (asks cutoff, budget, optional `--transfer-native`) |
| `auto-expert-plan` | Same as `auto-expert-run`, with `--plan` |
| `auto-expert-run` | Adds engine list, search strategy (`protocol`/`bayesian`/`adaptive`/`uniform`/`random`), radius scales (`stock` = none), trial limit, `--fixed-native`, `--vary-native`, and selection objective |

---

## 3. Guided Generation Wizard (10 layers) & Review Screen

When **Generate -- guided, layer by layer** runs, `tui_layers` walks:

1. **Formulation** (`family`): `nc`, `us`, `paw`
2. **Functional** (`xc`): family picker → functional picker
3. **Relativity** (`rel`): `scalar`, `full`, `nonrel`
4. **Elements** (`elements`): manual entry, **Periodic table by period** checklist (`ui_elements_by_period`), or **Presets** (`ui_elements_preset`)
5. **Library** (`profile`): filtered compatible profiles
6. **Source** (`source`): `local` or `online`
7. **Engine** (`engine`): compatible atomic engine (offers **Install** or **Enter path** if missing, plus shortcut to **Reference design**)
8. **Output format** (`format`): single format or multi-format checklist
9. **Validation** (`validation`): opens **Validation and execution** below
10. **Advanced** (`advanced`, shown when toggled on from main menu): opens **Advanced settings** below

### Review screen (`tui_review`) — all 7 buttons

| Tag | Button | Action |
| --- | --- | --- |
| `run` | Run it now | Records command in history and runs `ui_review_and_run` |
| `design` | Search compatible engines with reference data | Hands the selected element/XC/rel/family directly into `tui_design` |
| `copy` | Show it on its own, to copy | Displays the exact CLI command line |
| `save` | Save these choices as a recipe | Saves via `rcp_save` (reload with `pseudoforge generate --recipe NAME`) |
| `back` | Change something | Steps back into the layer wizard |
| `help` | What do these options mean? | Opens docs |
| `quit` | Leave without running | Returns to main menu |

### Validation and execution (`ui_validation_settings`) — all 8 items

| Tag | Control | Flag / Setting |
| --- | --- | --- |
| `tests` | Transferability check | `RUN_LD1_TESTS` (`--test` / `--no-test`) |
| `scan` | `pw.x` cutoff convergence scan | `RUN_CUTOFF_SCAN` (`--cutoff-scan`) |
| `ladder` | Cutoff ladder (Ry) | `CUTOFF_SCAN_LIST` (`--cutoffs`) |
| `tol` | Convergence target (mRy/atom) | `CUTOFF_TOL_MRY` (`--cutoff-tol`) |
| `jobs` | Parallel elements | `MAX_PARALLEL_JOBS` (`-j`) |
| `autofix` | Auto-fix failures + attempt count | `AUTOFIX_ENABLED`, `AUTOFIX_MAX_ATTEMPTS` |
| `resume` | Resume finished elements | `RESUME` (`--resume` / `--no-resume`) |
| `back` | Back | Return |

### Advanced settings (`ui_advanced`) — all 23 items

Only controls implemented for the selected engine appear; unsupported ones are
hidden.

| Tag | Control | Flag / Action |
| --- | --- | --- |
| `config` | Atomic configuration | `--config` |
| `variant` | Library variant tag (e.g. `spn`, `dn`, `nl`) | `--variant` |
| `author` | Author / provenance string | `--author` |
| `corehole` | Core hole (e.g. `1s`, `2p`) | `--core-hole` |
| `zed` | Fractional nuclear charge (VCA) | `--zed` |
| `zval` | Valence charge | `--zval` |
| `nlcc` | Nonlinear core correction (+ `rcore`, `rho0` on `ld1`) | `--nlcc`, `--rcore`, `--rho0` |
| `augfun` | Augmentation functions (`PSQ`/`AE`/`BESSEL`/`GAUSS`/`BG`) + `rmatch` | `--augfun`, `--rmatch` |
| `lloc` | Local channel + local radius | `--lloc`, `--rcloc` |
| `proj` | Extra projectors (e.g. `3D:0.5`) | `--projector` |
| `rcut` | Scale all cutoff radii | `--rcut-scale` |
| `channels` | Radii by angular channel (bohr) | `--channel-rc` |
| `grid` | Radial grid (`xmin:dx:rmax`) | `--grid` |
| `scf` | SCF mixing (`beta`) & threshold (`tr2`) | `--beta`, `--tr2` |
| `gipaw` | GIPAW reconstruction | `--gipaw` |
| `lsd` | Spin-polarised reference atom | `--lsd` |
| `ncform` | Norm-conserving form (`separable`/`semilocal`) | `--nc-form` |
| `gthfit` | GTH refit toggle + fit cycles (GTH only) | `--refit`, `--refit-cycles` |
| `engineopts` | Native physics controls and units | Runs `pseudoforge physics ENGINE`, then sets `--engine-option` |
| `native` | Prepare / edit complete native inputs | Runs `cmd_prepare` and opens editor menu (`ui_prepare_native`) |
| `params` | Use an existing native-input directory | Sets `--params DIR` and disables autofix |
| `reset` | Clear override controls | Clears all physics overrides except `author` |
| `valid` | Validation and execution options | Opens `ui_validation_settings` |

---

## 4. Tools Submenu (`tui_tools`) — all 9 items

| Tag | Label | CLI equivalent | Notes |
| --- | --- | --- | --- |
| `advise` | Which pseudopotential for my calculation? | `pseudoforge advise -e EL --calculation CALC` | Follow-up menu: `run` (generate now), `recipe` (save), `copy`, `done` |
| `compare` | Diff two pseudopotentials across all dimensions | `pseudoforge compare A B` | Compares store IDs or local files |
| `cutoff` | Recommended kinetic-energy cutoff for an element | `pseudoforge cutoff -e EL` | Picks `efficiency`/`precision` and `PBE`/`PBEsol` |
| `build-command` | Turn physics choices into exact CLI invocation | `pseudoforge build-command ...` | Picks family, XC, relativity |
| `provenance` | Where did a file come from? | `pseudoforge provenance <id>` | Full provenance record |
| `element` | What exists for element X? | `pseudoforge element <symbol>` | Lists holdings and missing profiles |
| `coverage` | What's available, what's not | `pseudoforge coverage` | Optional profile or element filter |
| `recent` | Recently added files | `pseudoforge recent --count N` | Default `10` |
| `capabilities` | What this installation can and cannot do | `pseudoforge capabilities` | 3-tier deployment matrix |

---

## 5. Interactive Repair (`tui_repair`) — 5 steps

1. **Select Project to Repair** — lists projects under `$OUTPUT_BASE_DIR` or lets you enter a custom path.
2. **Detected Defects** — runs `repair_detect` against the nine-engine taxonomy.
3. **Repair Strategy** — offers `single_engine_repair` and/or `cross_engine_repair` (when available).
4. **Dry-run Preview** — runs `--dry-run`, shows taxonomy metadata and the non-destructive path `$proj/repair/<defect>/<attempt>/`.
5. **Apply Repair** — executes the repair and records the attempt in `reports/repairs.json` while keeping original files untouched.

---

## 6. Settings (`ui_settings`) & Submenus

All **15** top-level entries (stored in `~/.pseudoforgerc`):

| Tag | Setting | Purpose |
| --- | --- | --- |
| `cores` | `DESIGN_CORES` | CPU cores for `pseudoforge design` (`1`, `N`, or `auto`) |
| `omp` | `OMP_THREADS` | OpenMP threads for Elk/QE (`1`, `N`, or `auto`; atomic generators stay single-threaded) |
| `engines` | **Generator engines (9 codes)** | Opens `ui_engine_settings`: pick any of 9 codes → `path` (manual), `build` (compile/install), or `buildall` |
| `solvers` | **Reference and DFT solvers** | Opens `ui_solver_settings`: set `ELK_BIN`, `ELK_SPECIES_DIR`, `PW_BIN`, `ABINIT_BIN`, `CP2K_BIN`, `CP2K_BASIS`, `OPENMX_BIN`, `OPENMX_PAO_DIR`, plus **Auto-detect and save** (`autodetect`), **Install a solver via OS package manager** (`install`: `elk`/`qe`/`abinit`/`cp2k`/`openmx`), and **Install/repair system prerequisites** (`deps` → `install.sh --deps`) |
| `qe` | `QE_ROOT_DIR` | Also updates `LD1_BIN` and `PW_BIN` |
| `ld1` | `LD1_BIN` | Path to `ld1.x` |
| `pw` | `PW_BIN` | Path to `pw.x` |
| `para` | `PARA_PREFIX` | Parallel launcher (e.g. `mpirun -np 8`) |
| `out` | `OUTPUT_BASE_DIR` | Default output root for projects |
| `scratch` | `SCRATCH_DIR` | Scratch space for QE temporary files |
| `jobs` | `MAX_PARALLEL_JOBS` | Parallel elements per batch |
| `author` | `AUTHOR` | Default UPF author string |
| `defs` | **Generation defaults** | `type` (`DEFAULT_PSEUDOTYPE`), `xc` (`DEFAULT_XC`), `rel` (`DEFAULT_RELATIVITY`), `prof` (`DEFAULT_PROFILE`), and `upf` (`DEFAULT_UPF_VERSION` — currently displayed in the menu; edit via `pseudoforge config --set DEFAULT_UPF_VERSION=2` or `$PF_RC` directly) |
| `edit` | Edit `$PF_RC` | Opens `~/.pseudoforgerc` in `$EDITOR` and reloads |
| `back` | Back | Return to main menu |

---

## 7. Help Menu (`tui_help_menu`) — all 5 items

| Tag | Item | Opens |
| --- | --- | --- |
| `evidence` | Evidence ladder (L1-L6) & verification status overlay | L1–L6 summary dialog |
| `overview` | Getting started and quickstart guide | `docs/getting-started/quickstart.md` |
| `physics` | Physics choices: family, functional, relativity | `docs/explanation/physics.md` |
| `repair` | Cross-engine repair and defect taxonomy | `docs/how-to/cross-engine-repair.md` |
| `engines` | Engine capabilities, licenses and binaries | `docs/reference/engines.md` |

---

## 8. Short 6-Step Wizard (`pseudoforge wizard`)

Separate streamlined flow in `lib/wizard.sh` (with plain-text fallback when
`whiptail`/`dialog` is absent):

1. Optional **Guidance?** prompt (`advise_top_one` for `phonons`, `elastic`, `eos`, `gw`, `optics`, `xas`, `magnetism`, `dft-u`, `md`)
2. Step 1: **pseudopotential type** (`paw`, `us`, `nc`)
3. Step 2: **exchange-correlation functional** (top 10 + `more`)
4. Step 3: **relativity** (`scalar`, `full`, `nonrel`)
5. Step 4: **library** (+ licence & citation dialog)
6. Step 5: **source** (`online` or `local`)
7. Step 6: **elements** (selectors, ranges, exclusions) → engine check → SOC check → output dir → confirmation → generate → optional validation (`transferability` + `pw.x cutoff scan`) → reports.
