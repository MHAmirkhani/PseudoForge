# Installation

PseudoForge's core is a Bash program. There is nothing to compile and nothing
to install into your system directories for PseudoForge itself — clone it, point
it at Quantum ESPRESSO (or build bundled engines into `~/.pseudoforge/engines`),
and run `doctor`.

The engines are a separate question, and the answer depends on which ones you
need. You do not need all nine to do useful work.

## Quick install

```bash
git clone https://github.com/MHAmirkhani/PseudoForge.git
cd PseudoForge
./install.sh --bootstrap
./install.sh --with-solver elk   # optional: elk, qe, abinit, cp2k, openmx
```

Seven generator archives plus `libxc` and `gsl` are bundled in `engines-src/`
and build automatically with all patches in `lib/patches/`. Obtain `fhi98PP`
separately from its authors (`FHI98PP_SRC_DIR`), and install `ld1.x` via
`./install.sh --with-solver qe` or `pseudoforge engines build ld1`.

`./install.sh --deps` checks and installs `whiptail`/`newt` and `python3` even
when skipping engine compilation. `./install.sh --with-solver <solver>` maps
packages across **Debian/Ubuntu (`apt`)**, **Fedora/RHEL (`dnf`)**,
**Arch (`pacman`)**, and **macOS (`brew`)**, prints explicit hints where a
solver is absent from default repositories, and automatically detects and saves
binary/data paths into `~/.pseudoforgerc` after installation. You can run the
same setup interactively from **Settings → Generator engines (9 codes)** and
**Settings → Reference and DFT solvers**.

For multi-core `pseudoforge design` runs (OpenMP Elk and MPI `-nk` QE `pw.x`),
configure cores in **Settings** or via:

```bash
pseudoforge config --set DESIGN_CORES=auto OMP_THREADS=auto
```

Atomic generators remain single-threaded, and the default `DESIGN_CORES=1`
preserves strict single-core benchmark comparability.

## Requirements

### System requirements and dependencies

| Type | Needed for | What |
|---|---|---|
| **Required** | PseudoForge itself | `bash` 4.0 or newer, standard POSIX tools (`coreutils`, `sed`, `awk`, `grep`), and `curl` |
| **Optional** | Reference design & helpers | `python3` 3.10+ (standard library for `pseudoforge design`; also used for `matplotlib` plotting and the OPIUM patch script) |
| **Optional** | Default engine (`ld1`) | Quantum ESPRESSO (`ld1.x`) |
| **Optional** | Building other engines | `gcc`, `gfortran`, `make`, `git`, `unzip`, BLAS/LAPACK |
| **Optional** | Material & AE solvers (`design`) | `elk`, `pw.x` (QE), `abinit`, `cp2k`, `openmx` (via `--with-solver` or **Settings**) |
| **Optional** | Cutoff convergence scans | Quantum ESPRESSO (`pw.x`) |
| **Optional** | The guided wizard & TUI | `whiptail` or `dialog` (Debian/Ubuntu: `whiptail`, Fedora: `newt`, macOS: `brew install newt`) |
| **Optional** | Plotting | `gnuplot`, **or** `python3` with `matplotlib` |

Everything marked optional degrades gracefully rather than failing when absent.
What degrades is listed at the bottom of this page.

## Install

### Clone and symlink

```bash
git clone https://github.com/MHAmirkhani/pseudoforge.git
cd pseudoforge
./install.sh
```

`./install.sh` creates a symlink to `pseudoforge` in `~/.local/bin` (or a custom directory passed as an argument) so `pseudoforge` is accessible on your `PATH`. There is no compilation step for PseudoForge itself, and you can also run `./pseudoforge` directly out of the clone.

If you invoke PseudoForge via an external wrapper or non-standard location, set `PF_ROOT` to point to the clone directory:

```bash
export PF_ROOT=/path/to/pseudoforge
export PATH="$PF_ROOT:$PATH"
```

### Environment variables and configuration

PseudoForge honors several environment variables:

- `PF_ROOT` — root directory of PseudoForge (inferred automatically from the script location).
- `PF_RC` — path to the configuration file (defaults to `~/.pseudoforgerc`).
- `MIRROR_URL` — upstream mirror URL for downloading published libraries (default: `https://pseudo.amirkhani.me/library/`).
- `ENGINE_DIR` — directory where built engine binaries are installed (defaults to `~/.pseudoforge/engines`).

On the first run PseudoForge writes `~/.pseudoforgerc` with commented
defaults. That file is plain shell, sourced at startup, so you can put logic in
it — deriving paths from a module system, for instance.

## Verification

Verify your installation with:

```bash
pseudoforge version
pseudoforge doctor
pseudoforge config --show
```

## Point it at Quantum ESPRESSO

`ld1.x` is the default engine and the only one PseudoForge does not build,
because it ships with Quantum ESPRESSO. Tell PseudoForge where that is:

```bash
pseudoforge config --set QE_ROOT_DIR=/opt/espresso/7.6
```

which is enough if `ld1.x` and `pw.x` are in that directory or its `bin/`. If
they are somewhere else, or named something else, set them individually:

```bash
pseudoforge config --set LD1_BIN=/opt/qe/bin/ld1.x
pseudoforge config --set PW_BIN=/opt/qe/bin/pw.x
```

Any of these can be overridden for a single run by an environment variable:

```bash
LD1_BIN=~/qe-7.4/bin/ld1.x pseudoforge generate -e Si -t paw -p psl-high -x pbe
```

!!! tip "Quantum ESPRESSO with OpenMP"
    On some builds `ld1.x` will spin on all cores waiting for threads it does
    not use. PseudoForge sets `OMP_NUM_THREADS=1` for the engine processes it
    launches. If you run `ld1.x` by hand and it appears to hang, that is why.

## Build the engines

```bash
pseudoforge engines list          # what is present and what is missing
pseudoforge engines build all     # fetch, patch, build, verify
pseudoforge engines build ape     # or one at a time
```

`build all` builds seven bundled engines: `oncvpsp`, `uspp`, `opium`, `gth`,
`atompaw`, `ape` and `adpack`. It checks their source archives against
`engines-src/MANIFEST.txt`, applies any build patches, and compiles into
`~/.pseudoforge/engines`. Provenance records the resulting build fingerprint.
To build [fhi98PP](../reference/engines/fhi98pp.md#installing), supply its upstream
source separately.

Quantum ESPRESSO (`ld1.x`) comes from upstream QE rather than `engines-src/`, and PseudoForge prompts to download and build `ld1.x` the first time a run needs it.

It also builds two supporting libraries when an engine needs them:

- **libxc** — the exchange-correlation library. APE needs it; ONCVPSP can be
  linked against it.
- **GSL** — the GNU Scientific Library, which APE needs.

and will fetch `cmake` and `ninja` if the system ones are absent or too old.
Those are fetched on demand rather than required up front, which is why
`doctor` reports them as *optional*.

## First run without QE

`./install.sh --bootstrap` does not install Quantum ESPRESSO.
The default profile `psl-high` uses ld1.x, so a bare
`pseudoforge generate -e Si` will prompt to install QE if it
is missing. To skip that prompt and use the engines you have:

```bash
pseudoforge generate -e Si -t nc -p oncvpsp -x pbe
```

!!! note "The patches are documented"
    Sixteen patches and helper scripts under `lib/patches/` are applied
    automatically during `pseudoforge engines build`. They fix modern-compiler
    build issues, enforce non-zero exit codes on fatal solver errors, repair
    upstream defects (e.g., OPIUM's d-shell writers and ADPACK's `gl` exit and
    Hartree/`Log_DeriF` performance/bounds), enable repeatable GTH refits, and
    provide opt-in OPIUM iteration/mixing hooks. Every patch is versioned in
    `lib/patches/` and recorded in build provenance.

To see what one engine actually is on your machine:

```bash
pseudoforge engines show atompaw
pseudoforge engines path atompaw     # just the binary
```

If you already have an engine installed elsewhere, point at it instead of
building a second copy:

```bash
pseudoforge config --set ONCVPSP_BIN=/usr/local/bin/oncvpsp.x
```

## Run doctor

```bash
pseudoforge doctor
```

`doctor` checks the toolchain, the engines, the recipe database and the
optional extras, and prints one line per finding with a command that fixes it.
It is also available as `pseudoforge doctor --json` for scripts, and as a panel
in the wizard — the same checks, rendered three ways.

### What doctor reports, and what to do

| Status | Meaning | What to do |
|---|---|---|
| `ok` | present and usable | nothing |
| `missing` | needed, and absent | run the fix command shown |
| `optional` | absent, and that is fine | nothing, unless you want the feature |
| `info` | a fact worth recording | nothing |

Findings you are likely to see on a fresh machine:

**`Quantum ESPRESSO ld1.x — not found`**
: The default engine is unavailable. Set `QE_ROOT_DIR` or `LD1_BIN` as above.
  Without it you can still use the engines PseudoForge builds itself.

**`<engine> — not built`**
: Run `pseudoforge engines build <name>`. Nothing else is affected; the other
  engines and the other profiles work.

**`plotting backend — none`**
: Install `gnuplot`, or `python3` with `matplotlib`. `--plot` says so and exits
  0 without one.

**`mirror — unreachable`**
: Only affects `--source online`. The mirror URL (`MIRROR_URL`) defaults to
  `https://pseudo.amirkhani.me/library/`. Local generation is unaffected.

## What degrades without the optional pieces

This is the honest list, because "optional" should mean something specific.

| Without | What stops working | What still works |
|---|---|---|
| `whiptail` | the curses dialog wizard | `wizard_main` text mode in the terminal, and everything on the command line |
| `python3` 3.10+ | `pseudoforge design`, OPIUM d-shell patch, `matplotlib` plots | ordinary Bash generation, validation, conversion, and reporting |
| `elk` / `abinit` / `cp2k` / `openmx` | those specific `design` reference or consumer paths | generation and QE UPF workflows |
| `gnuplot` and `matplotlib` | `--plot` draws nothing | the run itself, and the plot *data* is still written to `tests/`, so you can plot it later elsewhere |
| `pw.x` | `--cutoff-scan` | generation and the transferability tests, which use `ld1.x` |
| network access | `--source online`, `engines build` | everything already installed |

No optional component is allowed to turn a successful generation into a
failure. A missing plotting program is not a bad pseudopotential.

## Uninstalling

```bash
./uninstall.sh                   # removes the symlink, preserves user data
./uninstall.sh --dry-run         # preview without deleting anything
./install.sh --uninstall --purge # also remove ~/.pseudoforge, ~/.cache/pseudoforge, ~/.pseudoforgerc
```

`OUTPUT_BASE_DIR` (your generated pseudopotentials and reports) and the git
clone itself are never deleted by `--uninstall` or `--purge`.

---

Next: [Quick start](quickstart.md) makes a pseudopotential, or
[Concepts](concepts.md) explains what the choices mean first.
