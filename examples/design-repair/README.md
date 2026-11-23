# APE silicon repair demonstration

This exploratory example evaluates the stock APE Si deck, an s-local
variant, and an s-local variant using donor matching radii. The program
records APE's native bound-ghost output and uses five Si diamond volumes
and a fixed 40 Ry QE setup for the EOS comparison.

```bash
python3 examples/design-repair/run.py ./acwf-unary-reference.json --pw /path/to/pw.x -o ./ape-si-calibration
```

Use the pinned ACWF unary reference described in the Si EOS example. Use a new output directory for each run. Full SCF logs go beside their
inputs. With `--skip-qe`, the report leaves material accuracy unmeasured.
The example uses Si calibration volumes. Use the separate
`examples/engine-pairs/evaluate_qe.py` convergence workflow to evaluate a
paired claim under an explicit numerical ladder.
