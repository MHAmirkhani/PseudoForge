# APE silicon repair demonstration

This exploratory example evaluates the stock APE Si deck, an s-local
variant, and an s-local variant using fixed ONCV-inspired matching radii. The program
records APE's native bound-ghost output and uses five Si diamond volumes
and a fixed 40 Ry QE setup for the EOS comparison.

```bash
python3 examples/design-repair/run.py ./acwf-unary-reference.json \
  --pw /path/to/pw.x --upfconv /path/to/upfconv.x -o ./ape-si-calibration
```

Use the pinned ACWF unary reference described in the Si EOS example. Use a new output directory for each run. Full SCF logs go beside their
inputs. All arms use converted UPF v2 files carrying the PBE label from
the generating deck. The report records both native and normalized file
digests. With `--skip-qe`, the report leaves material accuracy unmeasured.
The checked-in raw files under `results/` predate this normalization.
The example uses Si calibration volumes. Use the separate
`examples/engine-pairs/evaluate_qe.py` convergence workflow to evaluate a
paired claim under an explicit numerical ladder.
