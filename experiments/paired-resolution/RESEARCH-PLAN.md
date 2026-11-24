# CPC research plan for PseudoForge

## Research question

Can a fixed-compute workflow design or choose a pseudopotential that meets
user-declared accuracy and cost limits in a specified physical domain,
while making fewer unsupported promotions than existing workflows?

The proposed method uses paired, signed differences between a stock
potential and each challenger. It chooses which calculation should be run
next based on what could change the decision. Examples are a denser mesh,
a second consumer with the same potential, an all-electron calculation in
a new bonding environment, or regeneration with a different native knob.
The output includes a qualified candidate, a qualified stock potential, or
an unresolved result. Each decision retains the tested domain, tolerances,
native input, validation settings, evidence and compute cost. Inference is
limited to the stated domain and observables.

## Existing work and the research gap

| Work | Established capability and relevance |
| --- | --- |
| [Schlipf and Gygi, CPC 2015](https://doi.org/10.1016/j.cpc.2015.05.011) | Automatic ONCV parameter optimization against all-electron data with a cutoff objective and independent test materials. |
| [PseudoDojo, CPC 2018](https://doi.org/10.1016/j.cpc.2018.01.012) and [SSSP](https://www.nature.com/articles/s41524-018-0127-2) | Systematic pseudopotential grading and cutoff recommendations. SSSP already assesses several pseudopotential formalisms and uses different solid-state observables. Use established library baselines at identical physical settings. |
| [SPMS, CPC](https://doi.org/10.1016/j.cpc.2022.108594) | Evolutionary multi-objective accuracy and softness optimization and selection along a Pareto frontier. |
| [ACWF, Nature Reviews Physics 2024](https://arxiv.org/abs/2305.17274) and [its public data](https://archive.materialscloud.org/records/yf0rj-w3r97) | Two independent all-electron codes and 960 equations of state. The data enable comparisons at matched volumes, with an observed reference discrepancy. |
| [Janssen et al., 2024](https://pure.mpg.de/rest/items/item_3634461/component/file_3634463/content) | Joint cutoff and k-point error estimation and automated convergence for a chosen potential. Compare convergence decisions or measured compute with this workflow where practical. |
| [Schmitz et al., 2026](https://pmc.ncbi.nlm.nih.gov/articles/PMC12774857/) | DFTK differentiates observables with respect to pseudopotential parameters and demonstrates valence-only Li fitting against a more expensive semicore potential. It supplies a credible NC optimization baseline and a potential source of sensitivity rankings. |
| [Yamashita and Shiihara, 2026](https://doi.org/10.2472/jsms.2025.00095) | Bayesian optimization with an atomic logarithmic-derivative objective for fractional nuclear charges using ADPACK. Extending the same optimizer to multiple backends would have limited methodological novelty. |
| [The UZH protocol, 2026 preprint](https://arxiv.org/abs/2606.11064) | Diagnoses Gaussian basis and GTH pseudopotential errors through matched plane-wave and all-electron comparisons and refits both where appropriate. Compare directly in the GTH stratum if tested. |
| [Gubler et al., 2026](https://pmc.ncbi.nlm.nih.gov/articles/PMC13553045/) and [raw data](https://doi.org/10.17172/nomad.agf3-8cye) | 669 molecular atomization benchmarks and a multipole-conserving construction. Offers a second reference domain with varied oxidation and coordination, separate from solid-state EOS. Verify cells, reference states, relativistic conventions and units before scoring. |

The testable contribution is deciding jointly *what to change, which
evidence to buy with the remaining computation, and when to abstain* for
a paired physics comparison. Multi-fidelity optimization itself is
established. The literature review motivates testing this specific
combination against prior methods. [Multi-fidelity BOCA](https://proceedings.mlr.press/v70/kandasamy17a.html)

## Method to implement and evaluate

1. **Declare the problem.** Fix XC, relativistic Hamiltonian, element,
   valence partition, observable definitions, and allowed electronic
   configurations. Compare matched NC, ultrasoft and PAW arms first.
   Treat different semicore choices as a separate explicit comparison and
   include their computational costs. Use QE for appropriate UPF files and
   a compatible, native consumer for other formats. The nine adapters
   define a portfolio of feasible actions, with measured support per
   formulation, element and observable.
2. **Use signed paired observations.** Compute the same energy differences
   or response components for both candidates at each setting. Compare
   relative energies within reference-consistent groups and preserve signs.
   Measure both numerical variation of each candidate and variation of the
   paired gain. Cross cutoff and mesh to expose cancellation. Add density
   cutoff, occupation/smearing, cell size, and solver convergence where
   relevant. Put cross-consumer comparisons in physically matched blocks.
   Separate uncertainty of the all-electron references from SCF
   discretization and from transfer to a new material family.
3. **Allocate the budget to a decision.** Start with feasibility and
   atomic constraints. Rank the next available actions by estimated
   reduction in decision loss per measured core-hour. A small
   guard-band limits early elimination when low- and high-fidelity ranks
   differ on calibration. Use a frozen calibration-derived model, a
   minimum domain coverage, and a fallback dense calculation on cases
   near thresholds. An example loss charges distinct costs for a false
   promotion, an unnecessary rejection and spending more compute.
4. **Generate and repair conservatively.** Search supported native masks
   for channel radii, local channel, projector energies/counts, reference
   occupancies, NLCC, and native cutoff controls. Ghost checks, log
   derivatives and valid projector equations are feasibility evidence.
   Treat an atomic discrepancy as a proposed repair, then verify it on
   material observables. Learn the signed response of shared observables
   to each engine's own parameters before proposing cross-engine transfer.
   Test that rule against matched random steps and same-engine repair.
   Pin and isolate any source patch and prove valid upstream examples
   reproduce before including it as its own ablation.
5. **Make the release result auditable.** Record raw inputs and outputs,
   binary and dataset identities, signed residuals, failed jobs, fallback
   decisions, and distributed resource use. Expose the awarded scope and
   unresolved reason consistently through CLI, web report and TUI. Keep
   existing library and manually generated potentials accessible with
   their reported scope.

## Prospective benchmark and submission decision

- Retire the explored Si, Ti, Ge, C, Al, Li and Mg panels to development.
  Freeze a list of untouched element and chemistry groups before running
  candidates for the next study. Partition by connected chemical groups
  as needed to avoid leakage from nearby phases, geometries, fixed
  partner potentials or common model calibration. Define metal,
  semiconductor/insulator, oxide/molecule, magnetic and relativistic
  strata only where the matching all-electron reference is available.
- Use at least two observable classes with independent references. Start
  with ACWF relative EOS energies plus a matched force or stress panel.
  Use the published 2026 molecular atomization set as a separate external
  check after validating atomic spin, relativistic and cell protocols.
  Fit-related EOS values and derived pressures share reference data.
  Record that dependency.
- Run paired equal-budget arms for library stock, strong single-engine
  search, pooled fixed search, adaptive generation alone, adaptive
  numerical qualification alone, and the full method. Include the
  ordinary diagonal ladder and an established numerical policy. Treat
  the dense audit as an external measurement with a second finer grid
  or supported equivalent check. Separate its cost from search budgets
  and report total cost with and without the audit. Keep fixed seeds and
  count every failed or unresolved block in the denominator.
- Primary endpoint is false promotions and coverage at an agreed
  compute budget. Co-primary evidence can be less compute to reach the
  same verified accuracy and coverage. Report per-domain values, paired
  effect sizes, intervals grouped by chemical family, and negative
  results. Choose sample size from development variance and the minimum
  useful effect before evaluating the untouched set. An illustrative
  target of a 5% one-sided upper bound with zero false promotions needs
  at least 59 independent promoted decisions under a binomial model.
  Paired checks across volumes, cutoffs and seeds do not create that
  independence. Include predeclared coverage requirements so an
  abstain-on-everything method cannot win.
- For an engine-improvement claim require either a resolved error
  reduction at comparable production cost or measured production-cost
  reduction at a predeclared accuracy limit. Publish the improvement
  per engine with its evaluated physical domain. A successful file
  generation or comparison on an already used prototype supports
  functionality or calibration, respectively.
- Produce an executable main figure (coverage versus false-promotion
  rate with compute budget), an error-attribution case study, and a
  fixed-accuracy cost comparison. Preserve a quick independent replay and
  a full record suitable for the Program Library. Audit third-party
  notices and release only redistributable files or pinned fetch
  recipes. Match the Program Summary and repository to the evaluated
  revision. CPC's CPiP scope calls for significant software under an
  approved open-source license with effectiveness evidenced on a
  substantive physics problem. [Publisher scope](https://shop.elsevier.com/journals/computer-physics-communications/0010-4655)

The development pilot supplies the crossed paired numerical test and a
separate finer audit. The prospective campaign is the submission gate.
A compelling results paper needs an advantage over at least one strong
comparator that survives the independent audit, with coverage and cost
shown. The pilot alone cannot estimate the effect or the chances of
acceptance.
