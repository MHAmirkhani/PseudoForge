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

The six-block campaign has separate report-level and native QE archives.
The report replay retabulates 54 main-policy runs and their decision gate.
From the extracted native archive, the following command reparses the
input/output records and checks the potentials.

~~~bash
python3 source/experiments/final-campaign/native_audit.py evidence > replayed.json
cmp native-audit.json replayed.json
~~~

The OPIUM source-intervention archive includes `verify-qe.py` for its
matched potassium comparison. The matched Ca/Sr study has its own lock,
native starting decks, reference cases and results. The replay entry point
is `experiments/portfolio-release/semicore_policy.py STUDY --verify`.
Pass `--semicore STUDY` to `make_tables.py` to regenerate its policy table
along with the two earlier tables.

For a small real run, use the silicon example and its cutoff-checked
pseudopotential reference. The oxide and P/S studies use all-electron
reference data. Read the [ACWF dataset record](https://archive.materialscloud.org/records/yf0rj-w3r97)
and the generator license and attribution records in the release.

The [reference design guide](../../docs/how-to/reference-design.md#evaluate-candidates-against-an-all-electron-reference)
describes the local Elk preparation route. The fully relativistic PBE Si
pilot ran diamond, FCC and simple cubic at two volumes per phase. The
largest observed sensitivity across the accepted numerical settings was
0.075, 0.447 and 0.553 meV/atom, respectively. Simple cubic needed
automatic refinement from a 12³ to a 16³ mesh. These numbers characterize
the reference calculation. Compare the locked candidates with their
stocks in downstream calculations to measure changes in potential quality.

## Editorial verification before deposit

Use the [submission and evidence checklist](submission-checklist.md) to link
each claim in the manuscript to a frozen protocol and a reproducible result.

The corresponding author should confirm authorship, affiliations,
contributions, funding and competing-interest declarations in the current
submission form. Link the version-specific program and data records to
the checked review artifacts when depositing them. Check the current
journal instructions and upload the PDF, source, highlights and review
material under their corresponding fields.
