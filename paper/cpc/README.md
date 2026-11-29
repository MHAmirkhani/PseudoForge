# CPC manuscript and review material

`main.tex` is the current Computer Programs in Physics manuscript. The
older local manuscript snapshots use earlier PseudoForge versions.
This version describes the editable nine-generator workflow and the
QE/UPF reference runner. The main results include the oxygen-oxide
calibration and the separately locked P/S polymorph comparison. Keep
the negative outcomes and the limits of the two comparisons in revisions.

## Build and reproduce

Build from this directory with `latexmk -pdf main.tex` in a TeX installation
with the Elsevier `elsarticle` bundle. The preprint uses `elsarticle-num.bst`.
`highlights.txt` and `cover-letter.txt` are separate editorial files.

The review bundle contains two evidence directories, exact evaluation
inputs and outputs, the P/S evaluator snapshot and the tagged program
source. To regenerate the tables, run the following from its root.

~~~bash
python3 source/paper/cpc/make_tables.py \
  --oxide evidence/oxide --unary evidence/unary/runs --output manuscript
python3 source/experiments/portfolio-release/replay.py evidence/unary/runs
python3 evidence/oxide/verify-pilot.py --source "$PWD/source"
~~~

For a small real run, use the silicon example and its cutoff-checked
pseudopotential reference. The oxide and P/S studies use all-electron
reference data. Read the [ACWF dataset record](https://archive.materialscloud.org/records/yf0rj-w3r97)
and the generator license and attribution records in the release.

## Editorial verification before deposit

Use the [submission and evidence checklist](submission-checklist.md) to link
each claim in the manuscript to a frozen protocol and a reproducible result.

The corresponding author should confirm authorship, affiliations,
contributions, funding and competing-interest declarations in the current
submission form. Link the version-specific program and data records to
the checked review artifacts when depositing them. Check the current
journal instructions and upload the PDF, source, highlights and review
material under their corresponding fields.
