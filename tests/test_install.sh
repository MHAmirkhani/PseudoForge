#!/usr/bin/env bash
# ---------------------------------------------------------------------------
# test_install.sh -- tests for install.sh flags, distro commands, and dry runs
# ---------------------------------------------------------------------------
set -uo pipefail

HERE=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
ROOT=$(cd "$HERE/.." && pwd)

GREEN=$'\033[32m'; RED=$'\033[31m'; YELLOW=$'\033[33m'; DIM=$'\033[2m'; RESET=$'\033[0m'
pass=0 fail=0 skip=0
ok_()   { printf '  %sPASS%s  %s\n' "$GREEN" "$RESET" "$1"; pass=$((pass + 1)); }
bad_()  { printf '  %sFAIL%s  %s\n' "$RED" "$RESET" "$1"; [ -n "${2:-}" ] && printf '        %s\n' "$2"; fail=$((fail + 1)); }
skip_() { printf '  %sSKIP%s  %s\n' "$YELLOW" "$RESET" "$1"; skip=$((skip + 1)); }

TEST_TMP=$(mktemp -d "${TMPDIR:-/tmp}/pf_test_install_XXXXXX")
trap 'rm -rf "$TEST_TMP"' EXIT

printf '\n%s== Phase 5: install.sh tests%s\n' "$DIM" "$RESET"

# 1. --help lists every flag
help_out=$("$ROOT/install.sh" --help 2>&1)
for flag in "--deps" "--bootstrap" "--dry-run" "--yes" "--help"; do
    if printf '%s\n' "$help_out" | grep -q -- "$flag"; then
        ok_ "help: lists $flag"
    else
        bad_ "help: missing $flag" "$help_out"
    fi
done

# 2. --deps --dry-run --yes on debian
TEST_HOME="$TEST_TMP/fake_home"
mkdir -p "$TEST_HOME"
deb_out=$(HOME="$TEST_HOME" FAKE_DISTRO=debian "$ROOT/install.sh" --deps --dry-run --yes 2>&1)
if printf '%s\n' "$deb_out" | grep -q "apt-get install -y gfortran gcc make libblas-dev liblapack-dev unzip curl tar gzip patch python3"; then
    ok_ "debian dry-run: prints expected apt-get command with build packages"
else
    bad_ "debian dry-run: unexpected output" "$deb_out"
fi

if [ -z "$(ls -A "$TEST_HOME")" ]; then
    ok_ "debian dry-run: does not touch \$HOME"
else
    bad_ "debian dry-run: touched \$HOME" "$(ls -A "$TEST_HOME")"
fi

# 3. Same for fedora, arch, macos via $FAKE_DISTRO
fed_out=$(HOME="$TEST_HOME" FAKE_DISTRO=fedora "$ROOT/install.sh" --deps --dry-run --yes 2>&1)
if printf '%s\n' "$fed_out" | grep -q "dnf install -y gcc-gfortran gcc make blas-devel lapack-devel unzip curl"; then
    ok_ "fedora dry-run: prints expected dnf command"
else
    bad_ "fedora dry-run: unexpected output" "$fed_out"
fi

arch_out=$(HOME="$TEST_HOME" FAKE_DISTRO=arch "$ROOT/install.sh" --deps --dry-run --yes 2>&1)
if printf '%s\n' "$arch_out" | grep -q "pacman -S --needed --noconfirm gcc-fortran gcc make blas lapack unzip curl"; then
    ok_ "arch dry-run: prints expected pacman command"
else
    bad_ "arch dry-run: unexpected output" "$arch_out"
fi

mac_out=$(HOME="$TEST_HOME" FAKE_DISTRO=macos "$ROOT/install.sh" --deps --dry-run --yes 2>&1)
if printf '%s\n' "$mac_out" | grep -q "brew install gcc make openblas unzip curl"; then
    ok_ "macos dry-run: prints expected brew command"
else
    bad_ "macos dry-run: unexpected output" "$mac_out"
fi

# 4. --bootstrap --dry-run prints both commands
boot_out=$(HOME="$TEST_HOME" FAKE_DISTRO=debian "$ROOT/install.sh" --bootstrap --dry-run 2>&1)
if printf '%s\n' "$boot_out" | grep -q "apt-get install -y" && printf '%s\n' "$boot_out" | grep -q "engines build all"; then
    ok_ "bootstrap dry-run: prints both package install and engines build commands"
else
    bad_ "bootstrap dry-run: missing commands" "$boot_out"
fi

# 5. Run where every package is present: exit 0, prints the QE note
# Setup fake bin directory with mock unzip so build_missing_tools is empty
MOCK_BIN="$TEST_TMP/mock_bin"
mkdir -p "$MOCK_BIN"
cat << 'EOF' > "$MOCK_BIN/unzip"
#!/bin/sh
exit 0
EOF
chmod +x "$MOCK_BIN/unzip"

PRES_HOME="$TEST_TMP/present_home"
mkdir -p "$PRES_HOME"
pres_rc=0
pres_out=$(PATH="$MOCK_BIN:$PATH" HOME="$PRES_HOME" "$ROOT/install.sh" --deps --yes "$PRES_HOME/bin" 2>&1) || pres_rc=$?

if [ "$pres_rc" -eq 0 ]; then
    ok_ "all packages present: exits 0"
else
    bad_ "all packages present: exited with code $pres_rc" "$pres_out"
fi

if printf '%s\n' "$pres_out" | grep -qi "Quantum ESPRESSO can be requested with --with-solver qe"; then
    ok_ "all packages present: prints QE note"
else
    bad_ "all packages present: did not print QE note" "$pres_out"
fi

if [ -L "$PRES_HOME/bin/pseudoforge" ]; then
    ok_ "all packages present: creates pseudoforge symlink"
else
    bad_ "all packages present: missing pseudoforge symlink"
fi

# 6. Auto-detect & configure saves discovered solver + species paths into PF_RC
CFG_TMP="$TEST_TMP/autodetect"
mkdir -p "$CFG_TMP/bin" "$CFG_TMP/share/elk-lapw/species"
printf '#!/bin/sh\nexit 0\n' > "$CFG_TMP/bin/elk-lapw"
chmod +x "$CFG_TMP/bin/elk-lapw"
CFG_RC="$CFG_TMP/pseudoforgerc"
: > "$CFG_RC"
cfg_out=$(bash -c '
    PF_ROOT="$1"; ROOT="$1"; PF_RC="$2"; export PF_ROOT ROOT PF_RC
    . "$1/lib/core.sh"; . "$1/lib/config.sh"; . "$1/lib/deps.sh"
    pf_config_load
    PATH="$3/bin:$PATH" pf_configure_tools elk 1
' _ "$ROOT" "$CFG_RC" "$CFG_TMP" 2>&1)
if grep -q "ELK_BIN=.*elk-lapw" "$CFG_RC" && grep -q "ELK_SPECIES_DIR=.*species" "$CFG_RC"; then
    ok_ "auto-configure: saves ELK_BIN and ELK_SPECIES_DIR to PF_RC"
else
    bad_ "auto-configure: missing saved paths" "$cfg_out | $(cat "$CFG_RC")"
fi

# 7. Base dependency dry-runs include whiptail/newt and python3
if printf '%s\n' "$deb_out" | grep -q "whiptail" && printf '%s\n' "$deb_out" | grep -q "python3"; then
    ok_ "debian dry-run: includes whiptail and python3"
else
    bad_ "debian dry-run: missing whiptail or python3" "$deb_out"
fi

# 8. Cross-distro --with-solver dry-runs and safe --uninstall / uninstall.sh
fed_solv=$(HOME="$TEST_HOME" FAKE_DISTRO=fedora "$ROOT/install.sh" --with-solver elk --dry-run --yes 2>&1 || true)
if printf '%s\n' "$fed_solv" | grep -qE "dnf.*elk"; then
    ok_ "fedora --with-solver elk dry-run: maps dnf elk"
else
    bad_ "fedora --with-solver elk dry-run: unexpected" "$fed_solv"
fi
arch_solv=$(HOME="$TEST_HOME" FAKE_DISTRO=arch "$ROOT/install.sh" --with-solver qe --dry-run --yes 2>&1 || true)
if printf '%s\n' "$arch_solv" | grep -qE "pacman.*quantum-espresso"; then
    ok_ "arch --with-solver qe dry-run: maps pacman quantum-espresso"
else
    bad_ "arch --with-solver qe dry-run: unexpected" "$arch_solv"
fi
mac_solv=$(HOME="$TEST_HOME" FAKE_DISTRO=macos "$ROOT/install.sh" --with-solver cp2k --dry-run --yes 2>&1 || true)
if printf '%s\n' "$mac_solv" | grep -qE "brew.*cp2k"; then
    ok_ "macos --with-solver cp2k dry-run: maps brew cp2k"
else
    bad_ "macos --with-solver cp2k dry-run: unexpected" "$mac_solv"
fi
UNINST_HOME="$TEST_TMP/uninst_home"
mkdir -p "$UNINST_HOME/.local/bin" "$UNINST_HOME/.pseudoforge"
ln -sf "$ROOT/pseudoforge" "$UNINST_HOME/.local/bin/pseudoforge"
uninst_dry=$(HOME="$UNINST_HOME" "$ROOT/uninstall.sh" --dry-run 2>&1)
if printf '%s\n' "$uninst_dry" | grep -q "rm -f" && [ -L "$UNINST_HOME/.local/bin/pseudoforge" ]; then
    ok_ "uninstall.sh --dry-run: previews removal without deleting"
else
    bad_ "uninstall.sh --dry-run: unexpected" "$uninst_dry"
fi
HOME="$UNINST_HOME" "$ROOT/uninstall.sh" >/dev/null 2>&1
if [ ! -e "$UNINST_HOME/.local/bin/pseudoforge" ] && [ -d "$UNINST_HOME/.pseudoforge" ]; then
    ok_ "uninstall.sh: removes symlink and preserves user data"
else
    bad_ "uninstall.sh: did not behave safely"
fi

printf '\n%s%d passed%s, %s%d failed%s, %s%d skipped%s\n' \
    "$GREEN" "$pass" "$RESET" \
    "$( [ "$fail" -gt 0 ] && printf '%s' "$RED" || printf '%s' "$DIM" )" "$fail" "$RESET" \
    "$DIM" "$skip" "$RESET"
[ "$fail" -eq 0 ]
