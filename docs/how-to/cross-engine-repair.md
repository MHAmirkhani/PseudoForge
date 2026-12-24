# Repair a pseudopotential defect

Inspect an existing PseudoForge project before attempting a repair.

```bash
pseudoforge repair ./my-silicon-project --dry-run
pseudoforge list defects
```

The project must identify its generator in `PROVENANCE.txt`. The dry run looks
for evidence of the listed defects. Missing diagnostics leave the defect status
unknown. Some entries in the taxonomy provide diagnostic guidance only.

## APE silicon

The automated repair handles scalar-relativistic PBE silicon when APE's native
log contains a positive bound-ghost finding. It uses the original complete
`inputs/Si.inp.ape` deck and runs APE again with `LLocal = 0`.

```bash
pseudoforge repair ./my-silicon-project --defect ape-si-ghost
```

The donor-assisted option additionally takes the s and p radii from the bundled
PseudoDojo ONCVPSP Si deck. The target still uses APE's native construction and
its own s local channel.

```bash
pseudoforge repair ./my-silicon-project --defect ape-si-ghost \
  --strategy cross_engine_repair --donor-engine oncvpsp
```

Both paths require a newly generated, structurally valid UPF and an explicit
clean bound-ghost diagnostic. A material accuracy claim requires a separate
consumer calculation against a suitable reference. In the Si repair example,
changing APE's local channel alone gave a smaller EOS error than also
importing the donor radii at the tested settings.

## Vanderbilt USPP export

For a corrupt `PP_QFCOEF` block, retain the original native `.van` potential
alongside the damaged UPF in the project's `pseudos/` directory. The repair
uses Quantum ESPRESSO's `upfconv.x` and validates the regenerated export.
If the native file is missing, regenerate the project from the original deck.

## Reports and local web use

Each attempt keeps its report and any diagnostic logs under
`repair/<defect>/<attempt>/`. A successful attempt records checksums for the
new input and output files. The original potential stays in place.
`reports/repairs.json` records the attempts. The CLI returns a nonzero status
for unsupported, unavailable, or failed repairs.

The deployed website exposes the defect taxonomy (9 registered entries via
`GET /api/defects`). To enable project operations on a trusted local instance,
start the local server with a repair root and enter a project path relative to
that directory.

```bash
PF_REPAIR_ROOT="$PWD/pseudoforge-output" deploy/scripts/serve-local.sh
```

See [Design against reference data](reference-design.md) to evaluate a
candidate against energies, forces or stresses.
