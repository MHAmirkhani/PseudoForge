# Nine-engine calibration and source comparisons

The 30 November 2026 calibration separates compiler changes, native-deck
changes and material errors. It uses the starting profiles in
`examples/engine-pairs/run.py`, the scalar-PBE Si diamond reference from
ACWF and a spin-free X2C PZ-LDA He₂ reference for the ADPACK check.
The Si volumes and He₂ geometries are development cases.
[ACWF all-electron dataset](https://archive.materialscloud.org/records/yf0rj-w3r97)

## Independent source builds

All nine generators were rebuilt in separate prefixes at `-O2` and
`-O3` with GCC/gfortran 15. The paired runs used an identical input
manifest for each engine. The comparison uses QE 7.5 source for `ld1`
and the same bundled builder and source patches on each side. The
ONCVPSP pair uses Libxc and disables fast math at both levels. The
compiler arm keeps the ghost-free local s channel fixed for APE and
keeps eight refit cycles fixed for GTH.

| Generator | Output at identical input | Consumer or atomic comparison |
| --- | --- | --- |
| `ld1` | UPF bytes differ | QE Si PAW cutoff error was 0.00556214 Ry/atom for both builds. Both exceeded the 0.003 Ry/atom cutoff-error target. |
| ONCVPSP | UPF bytes identical | Same operator for the tested Si NC deck. |
| Vanderbilt USPP | UPF bytes identical | Same operator for the tested Si US deck. |
| fhi98PP | CPI bytes identical | Worst matched Si PW92 phase error was 0.01006762 rad for both builds. |
| OPIUM | UPF bytes differ | QE Si NC cutoff error was 0.00006665 Ry/atom for both builds. |
| GTH | Coefficients differ | ABINIT Si diamond error was 3.19459 → 3.20566 meV/atom with an observed paired numerical drift of 0.02141 meV/atom. |
| AtomPAW | UPF bytes differ | QE Si PAW cutoff drift was 0.00218529 Ry/atom for both builds, exceeding the 0.001 Ry/atom drift gate. |
| APE | UPF bytes identical | Same operator with the predefined local s channel. The vendor local choice reported a ghost for this Si case. |
| ADPACK | VPS bytes identical | Maximum integrated atomic logarithmic-derivative error was 0.008003214 for both He builds. |

The compiler experiment found no resolved physical gain. The reported
per-run elapsed values include generator orchestration and shared-machine
load. A performance claim would require alternating repeats on controlled
hardware.

## Coupled controls and transfer

The scalar-PBE Si preview included 10 engine/formulation arms, 157
search axes and 74 directed routes between distinct engines. It held
ONCVPSP `qcut.s=5.12` fixed. ADPACK has no bundled Si deck. The full
relativistic PBE Na preview included five NC engines, including ADPACK,
with 20 directed routes. Combined, these two previews exercise discovery
for every generator. Each route is conditional on the target, actual
editable fields and a measured donor gain. Relative radius changes are
mapped to the recipient's own radii. The same construction scheme can be
expressed with different native names and values.

The real scalar-PBE Si joint run made 16 attempts across APE, ONCVPSP
and OPIUM; 12 generated outputs. It evaluated a compiled ONCVPSP
variant as well as coupled changes to native decks. The final OPIUM
candidate tuned its s- and p-channel residual wavevectors jointly.
FCC cutoff error changed from 0.00006665 to 0.00004869 Ry/atom
(26.95% raw reduction) and the candidate passed the separate BCC
cutoff test. The paired drift of 0.00003862 Ry/atom exceeded the observed
gain. The run admitted no donor transfer.

The final ranking logic gives a passing stock deck priority over a proposed
gain inside that engine's paired numerical allowance. Replaying the same
training measurements with that rule selected a jointly changed ONCVPSP
deck. A new BCC calculation on that deck gave a cutoff error of
0.00000034 Ry/atom. Its original ONCVPSP stock comparison was numerically
unresolved. Both runs concern cutoff convergence.

The historical oxygen-oxide replay remains a measured example of
guarded transfer. It regenerated an ONCVPSP recipient using the OPIUM
radius scale, measured the CaO compression-energy error decrease from
1.185 to 0.707 meV/atom and passed the separately assigned MgO audit.
See the [evidence ledger](evidence-status.md) for the locked scope and
adverse transfers.

## Native-deck and material checks

The deck screen generated 79 artifacts from 83 attempts. Each of the nine
engines delivered at least one usable artifact. Numerical and physical
acceptance depend on the corresponding consumer checks below.

| Generator | Calibration on the stock and alternative |
| --- | --- |
| `ld1` | The wider augmentation trial increased the Si PAW EOS error from 0.298097 to 0.361092 meV/atom. The 0.06299 meV/atom regression exceeded the 0.04952 meV/atom paired drift. |
| ONCVPSP | Its changed p-channel cutoff reproduced the Si diamond EOS error decrease from 1.885753 to 0.224082 meV/atom in QE, an 88.12% reduction with a 0.08640 meV/atom paired drift. |
| USPP | The selected 0.97 radius scale increased the Si EOS error from 0.784025 to 0.872598 meV/atom. The 0.08857 meV/atom regression exceeded the 0.08354 meV/atom paired drift. |
| fhi98PP | With scalar PBE, ABINIT reproduced the Si diamond error decrease from 1.729513 to 0.485596 meV/atom, a 71.92% reduction with a 0.04914 meV/atom paired drift. The separate PW92 atomic panel measured 23.32% lower matched phase error for Hamann. |
| OPIUM | The Si diamond EOS selection returned no feasible challenger. The cutoff probe reported the separate, unresolved reduction above. |
| GTH | Native Si fit controls were screened. ABINIT consumed both compiled-variant operators and measured the source comparison above. |
| AtomPAW | QE Si PAW EOS screening found no numerically feasible challenger. Both source variants also exceeded the separate FCC cutoff-drift gate. |
| APE | Two Si decks were rejected for ghosts. The local s trial generated a valid UPF and completed the numerical cutoff probe. A paired stock error percentage is undefined for the rejected deck. |
| ADPACK | Increasing the He grid from 10,000 to 14,000 reduced the matched atomic error by 2.80%. In OpenMX the He₂ reference error increased from 6.634145 to 6.682318 meV/dimer, within the paired allowance of 34.71156 meV/dimer. |

## Na and K search policies

The frozen pilot used BCC for training, FCC for qualification and simple
cubic for audit. The PBE scalar NC tasks required nine valence electrons.
The nominal time cap was 270 active seconds per run. Each of the four
policies ran at seeds 37, 73 and 109 for both elements.

| Element | Fixed ONCVPSP | Uniform portfolio | Adaptive portfolio | Adaptive with transfer enabled |
| --- | --- | --- | --- | --- |
| Na | 0/3 audits passed | 0/3 | 0/3 | 0/3 |
| K | 0/3 | 0/3 | 0/3 | 3/3 |

The three K passes used the ONCVPSP stock deck. Its worst audit error
was 0.29613 meV/atom. The pilot logged zero transfer trials across all
24 runs. The trial count and shared-machine load differed between
policy batches. Several K runs reached the cap on the first stock
candidate. The initial `ld1` Na and K recipes and the OPIUM Na recipe
had one valence electron. OPIUM's derived K recipe stopped with a
breakpoint norm error. The physical comparison therefore exercised a
single matching engine in the affected groups.

The follow-up paired the three adaptive seeds with their three
transfer-enabled counterparts on six distinct physical cores using
the same frozen inputs and cap. Both policies passed the audit on 3/3
seeds with exactly the same ONCVPSP stock deck and 0.29613 meV/atom
error. All six runs again recorded zero transfers. This eliminates
the apparent policy difference in the first K panel under the tested
scheduling conditions.

## Matched ultrasoft starting decks

QE `ld1` with PSlibrary and Vanderbilt USPP with GBRV generated
scalar-PBE ultrasoft UPFs for Na and K with nine valence electrons, and
for Ca, Sr and Ba with ten. Ca and Sr were regenerated from frozen copies
of both libraries' native inputs. The UPF data from the header onward
matched byte for byte in all four round trips. A direct 0.96 radius
multiplier also generated a new UPF for both engines and both elements. The generators
can choose different atomic reference occupations with the same valence
electron count.

QE and Vanderbilt write `USPP` in the UPF header. PseudoForge now
recognizes that spelling in the automatic cutoff-reference search.
The phase-split comparison uses the runner in
`experiments/portfolio-release/semicore_policy.py`. Its three
multi-engine policies share the same candidates and all policies receive
five training attempts. Acceptance is the locked finalist passing a
separate simple-cubic test against ACWF.

Across Ca and Sr the four policies completed 16 runs and 80 training
attempts. No policy activated a donor proposal or returned an audited
recommendation with the original meshes. Each Ca portfolio policy
locked GBRV stock. Its simple-cubic drift was 1.784 meV/atom against
a 1 meV/atom limit. The initial Sr search abstained in training.

On the BCC training split, the `ld1` strontium stock changed the
compression energy by 0.0076 meV/atom when the cutoff increased from
55/440 to 68.75/550 Ry. At the higher cutoff, the change from a
6×6×6 to an 8×8×8 unshifted mesh moved the result by 2.402 meV/atom,
above the 1 meV/atom drift limit. A separate development check used
the same deck and high cutoffs with cold smearing at 0.015 Ry. Its
compression energies were 6.259 and 8.844 meV/atom at the two meshes,
giving 2.585 meV/atom of drift. The BCC `ld1` calcium stock passed
the original ladder with maximum drift of 0.289 meV/atom.
[QE smearing and k-mesh input reference](https://www.quantum-espresso.org/Doc/INPUT_PW.html)

A further Sr BCC development pair kept Fermi–Dirac smearing at 0.0045 Ry
and the cutoff at 55/440 Ry. The compression energy was 7.789 meV/atom on
10×10×10 and 7.551 meV/atom on 12×12×12, a difference of 0.238 meV/atom.
At 14×14×14 it was 7.990 meV/atom. The GBRV USPP starting deck gave
8.268 and 8.028 meV/atom on 10×10×10 and 12×12×12. Both pairs
on the BCC training structure stayed within the 1 meV/atom drift limit.

The two stock decks were then evaluated with base and fine meshes of
10×10×10 and 12×12×12. The cutoff ladder used 55/440 and 68.75/550 Ry.
Both passed BCC training, FCC qualification and the independent
simple-cubic audit. The final errors were 0.632 meV/atom for `ld1`
and 0.770 meV/atom for USPP, with respective maximum drifts of
0.842 and 0.815 meV/atom. The numerical refinement used each original
stock operator.

## Reproduction and publication

The local evidence bundle contains native decks, pseudopotentials, build
logs, solver inputs and outputs, report JSON, and a file manifest. Replay
the executable comparison with `examples/engine-pairs/source_panel.py`
and the physical pairs with the evaluator for each consumer. The
[reference-design guide](../how-to/reference-design.md) explains how the
measurements relate to generation and selection. The example directory's
README gives the evaluator commands and required external binaries.

The matched Ca/Sr experiment estimates the policy outcome on two
specified semicore tasks. Establishing a positive transfer effect across
material families requires measurable donor changes and independent
audits at matched search budgets. The
[CPC execution plan](cpc-execution-plan.md) defines that scientific
closure criterion. The submission files and editorial checklist live
under `paper/cpc/`.
