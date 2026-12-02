# PseudoForge CPC submission and evidence checklist

The proposed article type is **Computer Programs in Physics**. Recent CPC
software papers give a Program Summary, a version-specific library record,
and a precise account of the computational problem and method. The CPC
article on cross-verifying DDA executables is a relevant example of how to
frame a contribution centered on interoperability and fair benchmarks.
[CPC cross-verification paper](https://www.sciencedirect.com/science/article/pii/S0010465526001542)
· [CPC Program Library](https://data.mendeley.com/journal/00104655)

The journal-specific author guide returned HTTP 403 when checked on
30 November 2026. Confirm the current article type, upload fields and
required declarations in Editorial Manager before submitting.
[CPC guide for authors](https://www.sciencedirect.com/journal/computer-physics-communications/publish/guide-for-authors)
· [Elsevier author policies](https://www.elsevier.com/en-gb/researcher/author/policies-and-guidelines)

## Scientific question and evidence

The primary question is whether reusing a measured, physically compatible
parameter change across independent atomic generators yields a higher
qualification rate or a lower time to a qualified potential for new material
families at the same training budget. Quantify this with a matched portfolio
that disables transfer. Archive the exact donor and recipient inputs and the
recipient's independent measurement, including transfers that fail.

PseudoDojo already performs systematic pseudopotential construction,
training and validation. Bayesian optimization with ADPACK already exists
for fractional nuclear charges. Explain what the gated transfer and common
verification add relative to those methods. Reference curves need a
matching functional, relativity and material structure. ACWF scalar PBE
curves cover a specific subset of that space.
[PseudoDojo](https://arxiv.org/abs/1710.10138)
· [Yamashita and Shiihara 2026](https://doi.org/10.2472/jsms.2025.00095)
· [ACWF all-electron data](https://archive.materialscloud.org/records/yf0rj-w3r97)

| Item | Required evidence for this manuscript |
| --- | --- |
| Starting point | Freeze the exact source, patches, toolchain, vendor or derived deck, XC, relativity, formulation, valence and consumer for each baseline. Identify prequalified stock and generation failures. |
| Nine-generator coverage | Show usable formats, an actual generation and a suitable consumer calculation per engine. List conditional controls and independent unsupported fields, with the reason for each exclusion. |
| Source effect | Rebuild both sides from the same source and dependencies. Change one source intervention per pair and keep the deck fixed. For a speed claim repeat runs in alternating order and report dispersion and scientific equivalence. |
| Deck effect | Keep the executable fixed when measuring changes to radii, projector energies, core charge, fitting settings and their interactions. Compare complete generated artifacts with their own baseline. |
| Search effect | Compare stock, tuned single engine, budget-matched uniform or seeded random, adaptive without transfer, and adaptive with transfer. Include failed and interrupted runs in the declared accounting rule. Separate build/setup, training and validation cost. |
| Physical accuracy | Compare signed differences of like observables to a matching all-electron reference. Report cutoff, mesh, basis and reference uncertainty separately. Percentage change needs a positive, measurable denominator. |
| Independent evaluation | Lock disjoint chemical or structural groups and decision rules before seeing results. Use training for search, qualification for the shortlist and an untouched audit for the locked result. Retire development families from future prospective claims. |
| Main figure | Show paired qualification and cost per block with uncertainty across seeds. Add a trace of a transfer from nominal settings through the recipient and the untouched audit. Include a null or adverse transfer as an informative control. |
| Failure table | Include invalid native inputs, ghost states, nonconvergent SCF, excluded Hamiltonians, unstable rankings, rejected transfers and abstentions. Keep native, cutoff and physical outcomes in their appropriate units. |

All prior archived oxide, solid-state, historical Phase D (41 runs across Sc,
Ag, and Elk GaSb), and Phase R5 remediation studies (28 completed runs across
all nine generators and QE/ABINIT/OpenMX) support scoped engineering and
empirical claims—demonstrating constraint-enforced multi-consumer execution,
cohort-stratified Pareto ranking, GP-UCB and cross-formulation transfer speedups,
six end-to-end `selected_qualified` outcomes under converged grids, and
transparent reporting of Brillouin-zone drift and atom-scope boundaries.

## Submission package

| Item | Current artifact or closure check |
| --- | --- |
| Article | `main.tex`, bibliography and script-generated tables. Tie each quantitative claim to a report entry and record the applicable setting and denominator. |
| Program Summary | Title and frozen version, developer repository, license, language, platform, dependencies, nature of the problem, solution method, runtime and version-specific library record. Fill the archive DOI once assigned. |
| Software | Versioned source, dependency and engine manifests, build recipes, sample inputs, expected outputs, checksums and Linux/WSL installation instructions. Include licensed dependencies only where permitted and document acquisition of the remaining ones. |
| Data and replay | Frozen inputs, source and binary identities, exact potentials, solver logs, references, split membership and scoring scripts. Verify replay from a clean extraction and repeat a small representative run on an independent installation. Cite the permanent data record and add a data availability statement. |
| Editorial files | Source and PDF, figures, supplementary methods/data, existing highlights and cover letter. Confirm upload fields and limits against the live author guide. |
| Author-verified declarations | Author order and affiliations, contributions, funding, competing interests, acknowledgments and any applicable AI-use disclosure. Record author approval of the submitted version. |

[Elsevier research data guidelines](https://www.elsevier.com/researcher/author/tools-and-resources/research-data/data-guidelines)
· [Elsevier publishing ethics](https://www.elsevier.com/about/policies-and-standards/publishing-ethics)
