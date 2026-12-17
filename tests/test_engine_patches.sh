#!/usr/bin/env bash
# Regression checks for Phase 3 engine source patches and build fixes.
set -euo pipefail

ROOT=$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)
PF="$ROOT/pseudoforge"
TMP=$(mktemp -d)
trap 'rm -rf "$TMP"' EXIT

BIN_DIR="${PF_ENGINE_BIN_DIR:-$HOME/.pseudoforge/engines/bin}"
if [ ! -d "$BIN_DIR" ] && [ -n "${ORIG_HOME:-}" ] && [ -d "$ORIG_HOME/.pseudoforge/engines/bin" ]; then
    BIN_DIR="$ORIG_HOME/.pseudoforge/engines/bin"
fi
export ENGINE_DIR="${ENGINE_DIR:-$(dirname "$BIN_DIR")}"
_PF_HOME_BASE=$(dirname "$ENGINE_DIR")
if [ -z "${PARAMS_CACHE:-}" ] && [ -d "$_PF_HOME_BASE/params" ]; then
    export PARAMS_CACHE="$_PF_HOME_BASE/params"
fi

pass=0 fail=0 skip=0

ok()   { printf 'PASS  %s\n' "$1"; pass=$((pass + 1)); }
bad()  { printf 'FAIL  %s\n' "$1"; fail=$((fail + 1)); }
skp()  { printf 'SKIP  %s\n' "$1"; skip=$((skip + 1)); }

check() {
    local label=$1; shift
    if "$@"; then ok "$label"; else bad "$label"; fi
}

expect_nonzero() {
    local label=$1; shift
    local rc=0
    "$@" >/dev/null 2>&1 || rc=$?
    if [ "$rc" -ne 0 ]; then ok "$label (rc=$rc)"
    else bad "$label (expected non-zero exit, got rc=0)"; fi
}

# 1. Static patch inventory and lib/build.sh contracts
for p in \
    lib/patches/adpack/0003-optimize-hartree-logderif-and-fix-gl-exit.patch \
    lib/patches/gth/0002-nonzero-stop-on-errors.patch \
    lib/patches/uspp/0001-nonzero-exit-on-errors.patch \
    lib/patches/fhi98pp/0001-nonzero-stop-on-errors.patch \
    lib/patches/oncvpsp/0001-nonzero-stop-and-error-index.patch \
    lib/patches/opium/0002-nonzero-stop-on-errors.patch \
    lib/patches/atompaw/0001-nonzero-error-exits.patch \
    lib/patches/ape/0001-nonzero-fatal-exit.patch
do
    check "patch exists: ${p##*/}" test -s "$ROOT/$p"
done

check "lib/build.sh builds and installs USPP reform.x" \
    grep -q 'build_install_binaries "\$src/Utils" reform.x' "$ROOT/lib/build.sh"

check "lib/build.sh passes -cpp when building GTH atom.f unless unpatched" \
    grep -q 'PF_BUILD_UNPATCHED' "$ROOT/lib/build.sh"

unpatched_rc=0
(
    export PF_ROOT="$ROOT" PF_LIB="$ROOT/lib" PF_DATA="$ROOT/data"
    export PF_RC="$TMP/rc" ENGINE_DIR="$TMP/eng"
    export PF_BUILD_UNPATCHED=1 PF_BUILD_ISOLATED=0
    mkdir -p "$TMP/eng"
    : > "$TMP/rc"
    # shellcheck disable=SC1091
    . "$ROOT/lib/core.sh"
    # shellcheck disable=SC1091
    . "$ROOT/lib/config.sh"
    # shellcheck disable=SC1091
    . "$ROOT/lib/engines.sh"
    # shellcheck disable=SC1091
    . "$ROOT/lib/deps.sh"
    # shellcheck disable=SC1091
    . "$ROOT/lib/build.sh"
    build_prepare_src uspp Source/runatom.f
) >/dev/null 2>&1 || unpatched_rc=$?
check "PF_BUILD_UNPATCHED=1 refuses non-isolated build" test "$unpatched_rc" -ne 0

# 2. Live binary defect checks (only when real binaries are installed)
if [ -x "$BIN_DIR/adpack" ]; then
    d_adp="$TMP/adpack"
    mkdir -p "$d_adp"
    "$PF" prepare -e Be -t nc -p adpack --engine adpack -x pz -r full -o "$d_adp/prep" >/dev/null 2>&1
    be_inp=$(find "$d_adp/prep/inputs" -name '*.inp' | head -n 1)
    # Invalid BHS multistate input -> exit(EXIT_FAILURE) rc=1
    python3 - "$be_inp" "$d_adp/bad_bhs.inp" <<'PY'
import pathlib, re, sys
txt = pathlib.Path(sys.argv[1]).read_text()
txt = re.sub(r"(?im)^vp\.type\s+\S+", "vp.type   BHS", txt)
txt = re.sub(r"(?im)^number\.vps\s+\d+", "number.vps  2", txt)
txt = re.sub(r"(?is)<pseudo\.NandL.*?pseudo\.NandL>",
             "<pseudo.NandL\n  0  2  0  2.0  1.40\n  1  2  0  3.0  1.40\npseudo.NandL>", txt)
pathlib.Path(sys.argv[2]).write_text(txt)
PY
    expect_nonzero "adpack exits non-zero on unsupported BHS multistate" \
        bash -c 'cd "$1" && timeout 20 "$2" bad_bhs.inp -nt 1' _ "$d_adp" "$BIN_DIR/adpack"
    # Valid fast grid run without -nt still succeeds (0002 fallback + 0003 speedup)
    sed -E 's/^(grid\.num\.output|Grid_Num|grid\.num)[ \t]+[0-9]+/\1 500/I' "$be_inp" > "$d_adp/fast.inp"
    rc=0
    (cd "$d_adp" && timeout 30 "$BIN_DIR/adpack" fast.inp >/dev/null 2>&1) || rc=$?
    check "adpack runs without -nt flag and succeeds (rc=$rc)" test "$rc" -eq 0
else
    skp "adpack binary not installed"
fi

if [ -x "$BIN_DIR/pseudo.x" ]; then
    check "gth exposes --pf-seed-info" timeout 5 "$BIN_DIR/pseudo.x" --pf-seed-info
    d_gth="$TMP/gth"
    mkdir -p "$d_gth"
    expect_nonzero "gth exits non-zero on missing atom.ae" \
        bash -c 'cd "$1" && timeout 10 "$2" -orth -c1 -n10' _ "$d_gth" "$BIN_DIR/pseudo.x"
else
    skp "gth pseudo.x binary not installed"
fi

if [ -x "$BIN_DIR/runatom.x" ]; then
    check "uspp reform.x is installed as a regular executable beside runatom.x" \
        bash -c 'test -x "$1/reform.x" && test ! -L "$1/reform.x"' _ "$BIN_DIR"
else
    skp "uspp runatom.x binary not installed"
fi

if [ -x "$BIN_DIR/fhipp.x" ]; then
    d_fhi="$TMP/fhi"
    mkdir -p "$d_fhi/wd"
    "$PF" prepare -e Si -t nc -p pseudoforge-auto --engine fhi98pp -x pbe -r scalar -o "$d_fhi/prep" >/dev/null 2>&1
    cp "$d_fhi/prep/inputs/Si.fort20" "$d_fhi/wd/fort.20"
    python3 - "$d_fhi/prep/inputs/Si.ini" "$d_fhi/wd/fort.22" <<'PY'
import pathlib, re, sys
txt = pathlib.Path(sys.argv[1]).read_text()
pathlib.Path(sys.argv[2]).write_text(re.sub(r"(\n\s*\d+\s+)[TtHh]\b", r"\1'Z'", txt, count=1))
PY
    expect_nonzero "fhi98pp exits non-zero on invalid fort.22 pseudotype" \
        bash -c 'cd "$1" && timeout 15 "$2"' _ "$d_fhi/wd" "$BIN_DIR/fhipp.x"
else
    skp "fhi98pp fhipp.x binary not installed"
fi

if [ -x "$BIN_DIR/oncvpsp.x" ]; then
    d_oncv="$TMP/oncv"
    mkdir -p "$d_oncv"
    "$PF" prepare -e Si -t nc -p sg15 --engine oncvpsp -x pbe -r scalar -o "$d_oncv/prep" >/dev/null 2>&1
    si_dat=$(find "$d_oncv/prep/inputs" -type f | head -n 1)
    python3 - "$si_dat" "$d_oncv/bad_xc.dat" "$d_oncv/bad_debl.dat" <<'PY'
import pathlib, re, sys
txt = pathlib.Path(sys.argv[1]).read_text()
pathlib.Path(sys.argv[2]).write_text(
    re.sub(r"(?m)^(\s*Si\s+14\.00\s+3\s+2\s+)4(\s+)both", r"\g<1>-106012\g<2>upf", txt)
)
parts = txt.split("VANDERBILT")
pathlib.Path(sys.argv[3]).write_text(
    parts[0] + "VANDERBILT" + re.sub(r"(?m)^(\s*0\s+2\s+)\S+", r"\g<1>0.0", parts[1], count=1)
)
PY
    out_xc="$d_oncv/xc.out"
    rc_xc=0
    (cd "$d_oncv" && timeout 15 "$BIN_DIR/oncvpsp.x" < "$d_oncv/bad_xc.dat" > "$out_xc" 2>&1) || rc_xc=$?
    check "oncvpsp unsupported UPF iexc exits non-zero (rc=$rc_xc)" test "$rc_xc" -ne 0
    check "oncvpsp formats negative iexc cleanly without binary garbage" \
        grep -q 'iexc = -106012' "$out_xc"

    rc_debl=0
    (cd "$d_oncv" && timeout 15 "$BIN_DIR/oncvpsp.x" < "$d_oncv/bad_debl.dat" > "$d_oncv/debl.out" 2>&1) || rc_debl=$?
    check "oncvpsp debl=0 exits cleanly with STOP 1 (rc=$rc_debl)" test "$rc_debl" -eq 1
    check "oncvpsp debl=0 prints clean diagnostic" grep -q 'not allowed with 2 or more' "$d_oncv/debl.out"
else
    skp "oncvpsp.x binary not installed"
fi

if [ -x "$BIN_DIR/opium" ]; then
    d_opi="$TMP/opium"
    mkdir -p "$d_opi"
    "$PF" prepare -e Si -t nc -p opium --engine opium -x pbe -r scalar -o "$d_opi/prep" >/dev/null 2>&1
    cp "$d_opi/prep/inputs/"*.param "$d_opi/si.param"
    : > "$d_opi/BESSEL"
    expect_nonzero "opium exits non-zero on broken BESSEL scratch file" \
        bash -c 'cd "$1" && timeout 15 "$2" si.param bad.log all upf' _ "$d_opi" "$BIN_DIR/opium"
else
    skp "opium binary not installed"
fi

if [ -x "$BIN_DIR/atompaw" ]; then
    d_apw="$TMP/atompaw"
    mkdir -p "$d_apw"
    "$PF" prepare -e Si -t paw -p atompaw --engine atompaw -x pbe -r scalar -o "$d_apw/prep" >/dev/null 2>&1
    si_apw=$(find "$d_apw/prep/inputs" -type f | head -n 1)
    python3 - "$si_apw" "$d_apw/bad_cmd.in" "$d_apw/bad_upf.in" <<'PY'
import pathlib, re, sys
txt = pathlib.Path(sys.argv[1]).read_text()
pathlib.Path(sys.argv[2]).write_text(re.sub(r"(?im)^(UPFOUT|PWSCFOUT)", "BADCMD\nUPFOUT", txt, count=1))
pathlib.Path(sys.argv[3]).write_text(re.sub(r"(?im)^GGA-PBE", "XC_MGGA_X_R2SCAN+XC_MGGA_C_R2SCAN", txt, count=1))
PY
    expect_nonzero "atompaw exits non-zero on unrecognized menu command" \
        bash -c 'cd "$1" && timeout 20 "$2" < "$3"' _ "$d_apw" "$BIN_DIR/atompaw" "$d_apw/bad_cmd.in"
    expect_nonzero "atompaw exits non-zero when UPFOUT fails" \
        bash -c 'cd "$1" && timeout 20 "$2" < "$3"' _ "$d_apw" "$BIN_DIR/atompaw" "$d_apw/bad_upf.in"
else
    skp "atompaw binary not installed"
fi

if [ -x "$BIN_DIR/ape" ]; then
    d_ape="$TMP/ape"
    mkdir -p "$d_ape"
    printf 'CalculationMode = ae\nNuclearCharge = 14\nEigenSolverTolerance = -1.0\n' > "$d_ape/bad.inp"
    expect_nonzero "ape exits non-zero on fatal negative EigenSolverTolerance" \
        bash -c 'cd "$1" && timeout 15 "$2" < "$3"' _ "$d_ape" "$BIN_DIR/ape" "$d_ape/bad.inp"
else
    skp "ape binary not installed"
fi

printf '\n%d passed, %d failed, %d skipped\n' "$pass" "$fail" "$skip"
[ "$fail" -eq 0 ]
