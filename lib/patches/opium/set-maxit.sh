#!/usr/bin/env bash
# Set the coupled C and Fortran iteration constants in an isolated workspace.
set -euo pipefail
python3 - "$1" "$2" <<'PY'
from pathlib import Path
import re
import sys

source = Path(sys.argv[1])
value = int(sys.argv[2])
if not 1 <= value <= 20000:
    raise SystemExit("OPIUM iteration limit must be in 1..20000")
patterns = {
    "main/parameter.c": r"(consts_\.maxit\s*=\s*)\d+(\s*;)",
    "pseudo/optsolve.F": r"(parameter\(maxitn=)\d+(\))",
    "pseudo/conmaxdriver.F": r"(parameter\(maxitn=)\d+(\))",
}
updates = {}
for name, pattern in patterns.items():
    path = source / "src" / name
    updated, matches = re.subn(pattern, lambda m: m[1] + str(value) + m[2], path.read_text())
    if matches != 1:
        raise SystemExit(f"unexpected OPIUM iteration limit declaration in {name}")
    updates[path] = updated
for path, updated in updates.items():
    path.write_text(updated)
PY
