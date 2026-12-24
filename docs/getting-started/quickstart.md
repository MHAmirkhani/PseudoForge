# Quick start

From nothing to a validated pseudopotential. Five minutes, assuming
[installation](installation.md) is done and `pseudoforge doctor` is happy.

Running `pseudoforge` with no arguments opens the full interactive Terminal
User Interface (TUI). If you prefer a step-by-step guided flow, run
`pseudoforge wizard`. For scripts and automated runs, use the command-line
interface (CLI) shown below.

In the guided flow, choose the formulation, functional and relativity, then
open **Elements**. **Type a selection** accepts symbols, ranges and exclusions.
The menu shows your current selection. Reopen the input to edit it or use
**Back** to keep the previous selection.

**Generate** runs the selected native parameter recipe. Use **Advanced
settings → Prepare / edit complete native inputs** to control the actual
input deck, or choose **Reference design** from the main TUI menu to plan
and run a separate QE search against your material references.
[Manual generation](../how-to/manual-generation.md) ·
[Reference design](../how-to/reference-design.md)

## 1. Check the machine

```bash
pseudoforge doctor
```

You need at least `ld1.x` found. Everything else can wait.

## 2. See what would happen, before it happens

```bash
pseudoforge recipe Si -t paw -p psl-high -x pbe
```

```text
 &input
   title='Si',
   zed=14.,
   rel=1,
   config='[Ne] 3s2 3p2 3d-1',
   iswitch=3,
   dft='PBE'
 /
 &inputp
   lpaw=.true.,
   pseudotype=3,
   file_pseudopw='Si.pbe-n-kjpaw_psl.1.0.0.UPF',
   ...
```

That is PSlibrary's own input deck for silicon, rendered with the functional
and relativity you asked for. Nothing has run yet.

## 3. Generate

```bash
pseudoforge generate -e Si -t paw -p psl-high -x pbe -o ./my-first
```

```text
== Generating ==
INFO  generating 1 element(s) with 4 parallel job(s)
OK    Si  ->  Si.pbe-n-kjpaw_psl.1.0.0.UPF  (1s)

== Transferability tests (ld1.x, iswitch=2) ==

 ELEM PSEUDOPOTENTIAL                    STATUS    PARAMS      TRANSFER   ECUT/RHO     NOTE
 ----------------------------------------------------------------------------------------------------
 Si   Si.pbe-n-kjpaw_psl.1.0.0.UPF       ok        n.1.0.0     excellent  -

 1 succeeded, 0 succeeded with warnings, 0 failed, 0 skipped (1 total)

 TRANSFER measured by: ld1 iswitch=2
```

`excellent` means the pseudopotential reproduced all-electron eigenvalues to
better than 1 mRy in five configurations it was **not** fitted to. See
[Validate a pseudopotential](../how-to/validate.md).

## 4. Use it

```bash
cp ./my-first/pseudos/*.UPF $ESPRESSO_PSEUDO/
```

```text
ATOMIC_SPECIES
  Si  28.0855  Si.pbe-n-kjpaw_psl.1.0.0.UPF
```

PAW wants `ecutrho` around 8× `ecutwfc`. To measure rather than guess, add
`--cutoff-scan` (needs `pw.x`).

## 5. Know what you made

The generated project directory is completely self-contained:

```text
my-first/
├── PROVENANCE.txt
├── manifest
├── state.tsv
├── inputs/
│   └── Si.pbe-n-kjpaw_psl.1.0.0.in
├── logs/
│   ├── Si.log
│   └── pseudoforge.log
├── pseudos/
│   ├── CITATION.txt
│   ├── LICENSE.txt
│   └── Si.pbe-n-kjpaw_psl.1.0.0.UPF
├── reports/
│   ├── summary.csv
│   ├── summary.html
│   ├── summary.json
│   └── summary.txt
└── tests/
    ├── Si.test.in
    ├── Si.test.out
    └── transferability.tsv
```

Check the provenance record written at generation time (sample captured from
v1.3.2; newer runs stamp the current version and also write `inputs.sha256`):

```bash
cat ./my-first/PROVENANCE.txt
```

```text
# PseudoForge 1.3.2 -- run provenance
# Generated 2026-10-23 20:47:37 +0330

tool.name=PseudoForge
tool.version=1.3.2
engine.id=ld1
engine.label=Quantum ESPRESSO ld1.x
engine.version=v.7.4
engine.build=445810ceecf7
engine.binary=/usr/local/bin/ld1.x
engine.upstream=https://gitlab.com/QEF/q-e
profile=psl-high
family=paw
functional=PBE
functional.requested=pbe
relativity=scalar
source=local

# element	file	provenance	status
Si	Si.pbe-n-kjpaw_psl.1.0.0.UPF	n.1.0.0	ok
```

Keep this with your project. It is what answers "which of these three libraries
did the published numbers come from?" six months later.

---

## The same thing, guided

```bash
pseudoforge wizard
```

walks the same decisions as screens, explains each one, and ends on a review
screen showing the exact command line your choices add up to. It is a way of
learning the flags, not only of avoiding them.

Needs `whiptail` or `dialog` for the full-screen view; without either, `pseudoforge wizard` falls back to a plain-text flow. For reference-constrained multi-engine search without writing JSON, run `pseudoforge design --discover-engines --target Fe --xc pbesol --rel full --families nc` or open **Reference design** from the TUI.

---

## Part B: Discover, plan, and optimize across engines (`v1.5`)

When you do not know which generator will best fit a solid-state reference —
or want to tune safe native controls without writing JSON by hand — use
**Reference design**:

```bash
# 1. Check which of the 9 engines support your target and theory
pseudoforge design --discover-engines --target Fe --xc pbesol --rel full --families nc

# 2. Preview and save a reproducible guided protocol (auto-plan; runs no solvers)
pseudoforge design --target Fe --xc pbesol --rel full --families nc \
  --valence 16 --plan --protocol-out ./fe-protocol.json -o ./fe-plan

# 3. Run a multi-core optimization (auto-run; stops on first audited pass)
pseudoforge design --target Fe --xc pbesol --rel full --families nc \
  --valence 16 --optimize --reference-source elk --cores 6 --stop-on-pass \
  -o ./fe-run
```

In the TUI (`pseudoforge` → **Reference design** → **Guided search wizard**),
the same flow offers **Auto-plan**, **Auto-run**, **Stock recipes**,
**Published library**, **Expert plan/run** (per-engine safe locks and budget
modes), **Native screen**, and **Manual deck**, saving the protocol under
`~/.cache/pseudoforge/tui-protocols/<run-id>/protocol.json`.

See [Tutorial 8: Discover, plan, and optimize](../tutorials/08-design-optimize.md),
[Reference Design CLI](../reference/design-cli.md), and
[How multi-engine optimization works](../explanation/optimization.md).

---

## What to do next

**Learn the shape of it**
: [Tutorial 1: Carbon](../tutorials/01-carbon.md) — the same run, explained
  line by line, including why a column can be empty.

**Understand the choices**
: [Concepts](concepts.md) — the ten layers a pseudopotential is decided by.

**Do a specific thing**
: [Choose an engine](../how-to/choose-an-engine.md) ·
  [Choose a functional](../how-to/choose-a-functional.md) ·
  [Troubleshoot a failure](../how-to/troubleshoot.md)

**Make a lot of them**
: [Tutorial 7: A batch](../tutorials/07-batch.md) — 29 elements, parallelism,
  resume.

---

## Three things worth knowing early

**The functional must match.** A PBE pseudopotential used in an LDA
calculation is a real, measurable error. Generate with what you will run with.
[Why](../how-to/choose-a-functional.md).

**`-o` is where, not what.** Every run writes a self-contained project
directory: `pseudos/`, `inputs/`, `logs/`, `tests/`, `reports/`,
`PROVENANCE.txt`, `state.tsv`. Copy `pseudos/` into your `pseudo_dir`; keep the
rest.

**Re-running is cheap.** A second run of the same command skips what is already
done. Delete a file from `pseudos/` to regenerate just that element.
