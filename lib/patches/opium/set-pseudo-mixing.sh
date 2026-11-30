#!/usr/bin/env bash
# Change only the pseudoatom potential-mixing coefficient in a comparison build.
set -euo pipefail

python3 - "$1" "$2" <<'PY'
from pathlib import Path
import re
import sys

source, coefficient = Path(sys.argv[1]), sys.argv[2]
if not re.fullmatch(r"0\.[0-9]{1,6}", coefficient) or float(coefficient) <= 0:
    raise SystemExit("PF_OPIUM_PSEUDO_MIXING must be a decimal between 0 and 1")

path = source / "src" / "atom" / "dftsolve.F"
text = path.read_text()
site = re.compile(r"(?m)^( {9}xmix = 0\.9\n)(?: {9}if \(ipsp\.eq\.1\) xmix = 0\.[0-9]+d0\n)?")
updated, matches = site.subn(lambda match: f"{match[1]}         if (ipsp.eq.1) xmix = {coefficient}d0\n", text)
if matches != 1:
    raise SystemExit("unexpected OPIUM dftsolve potential mixing declaration")
path.write_text(updated)
PY
