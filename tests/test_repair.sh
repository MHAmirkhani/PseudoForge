#!/usr/bin/env bash
# Exercise the repair contract without requiring installed engines.
set -euo pipefail
ROOT=$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)
PF="$ROOT/pseudoforge"
TMP=$(mktemp -d)
trap 'rm -rf "$TMP"' EXIT
pass=0 fail=0

check() {
    local label=$1
    shift
    if "$@"; then printf 'PASS  %s\n' "$label"; pass=$((pass + 1))
    else printf 'FAIL  %s\n' "$label"; fail=$((fail + 1)); fi
}

project="$TMP/ape test"
mkdir -p "$project"/{inputs,logs,pseudos}
printf 'engine.id=ape\nfunctional.requested=pbe\n' > "$project/PROVENANCE.txt"
printf 'LLocal = 1\n' > "$project/inputs/Si.inp.ape"
printf 'KB energy < 0; Eref > E0 => Ghost state found\n' > "$project/logs/Si.log"
printf '<UPF><PP_HEADER element="Si"/></UPF>\n' > "$project/pseudos/Si.pbe-ape.UPF"
original=$(sha256sum "$project/pseudos/Si.pbe-ape.UPF")
check "repair help" "$PF" repair --help
check "dry run finds explicit APE evidence" grep -q ape-si-ghost <<< "$("$PF" repair "$project" --dry-run)"
check "dry run leaves the project unchanged" test ! -e "$project/repair"

for strategy in single_engine_repair cross_engine_repair; do
    rc=0
    report=$("$PF" repair "$project" --json --defect ape-si-ghost --strategy "$strategy") || rc=$?
    check "$strategy incomplete input exits nonzero" test "$rc" -ne 0
    check "$strategy reports unavailable" grep -q '"outcome": "unavailable"' <<< "$report"
    check "$strategy does not create a fake UPF" test -z "$(find "$project/repair" -name '*.UPF' -print -quit)"
done
check "original file byte-for-byte unchanged" sha256sum -c <<< "$original"
check "repeated attempts keep valid history" python3 -c 'import json,sys; assert len(json.load(open(sys.argv[1]))) == 2' "$project/reports/repairs.json"
rm "$project/logs/Si.log"
report=$("$PF" repair "$project" --json --defect ape-si-ghost)
check "without measured ghost evidence no defect is inferred" grep -q '"outcome":"no_defect"' <<< "$report"

uspp="$TMP/uspp"
mkdir -p "$uspp/pseudos"
printf 'engine.id=uspp\n' > "$uspp/PROVENANCE.txt"
cat > "$uspp/pseudos/bad.UPF" <<'UPF'
<UPF version="2.0.1">
<PP_HEADER element="Si" />
<PP_QFCOEF size="2">
 1.234567891.23456789
</PP_QFCOEF>
</UPF>
UPF
rc=0
report=$("$PF" repair "$uspp" --json --defect uspp-qfcoef-concatenation) || rc=$?
check "USPP requires an unambiguous native record" grep -q '"outcome": "unavailable"' <<< "$report"
check "USPP missing native potential returns nonzero" test "$rc" -ne 0
check "USPP never guesses a split in corrupt coefficients" test -z "$(find "$uspp/repair" -name '*.UPF' -print -quit)"

opium="$TMP/opium"
mkdir -p "$opium/reports"
printf 'engine.id=opium\n' > "$opium/PROVENANCE.txt"
printf 'tolerance exceeded\n' > "$opium/reports/diagnostic.txt"
rc=0
report=$("$PF" repair "$opium" --json --defect opium-si-transferability --strategy cross_engine_repair) || rc=$?
check "unimplemented OPIUM repair is explicit" grep -q '"outcome":"unsupported"' <<< "$report"
check "unsupported repair does not write a workspace" test ! -e "$opium/repair"
check "unsupported repair returns nonzero" test "$rc" -ne 0

printf '\n%d passed, %d failed, 0 skipped\n' "$pass" "$fail"
[ "$fail" -eq 0 ]
