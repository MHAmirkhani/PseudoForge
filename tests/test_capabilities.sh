#!/usr/bin/env bash
# ---------------------------------------------------------------------------
# test_capabilities.sh -- test suite for the capabilities tool
# ---------------------------------------------------------------------------
set -uo pipefail

HERE=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
ROOT=$(cd "$HERE/.." && pwd)
export PF_ROOT="$ROOT" PF_LIB="$ROOT/lib" PF_DATA="$ROOT/data"

for m in core sink config deps elements xc namelist profiles metadata formats gth sssp params engines recipe advise provenance element coverage recent capabilities cli http; do
    # shellcheck disable=SC1090
    . "$PF_LIB/$m.sh" || { echo "cannot load $m.sh" >&2; exit 1; }
done

pf_config_defaults 2>/dev/null || true
pf_elements_load; pf_xc_load; pf_profiles_load; pf_engines_load; pf_metadata_load

GREEN=$'\033[32m'; RED=$'\033[31m'; DIM=$'\033[2m'; RESET=$'\033[0m'
pass=0 fail=0 skip=0
ok_()   { printf '  %sPASS%s  %s\n' "$GREEN" "$RESET" "$1"; pass=$((pass + 1)); }
bad_()  { printf '  %sFAIL%s  %s\n' "$RED" "$RESET" "$1"; [ -n "${2:-}" ] && printf '        %s\n' "$2"; fail=$((fail + 1)); }
skip_() { printf '  SKIP  %s\n' "$1"; skip=$((skip + 1)); }

# 1. capabilities_for
if capabilities_for; then
    ok_ "capabilities_for succeeds"
    [ "${CAP_COUNT[engines]}" -eq 9 ] && ok_ "records 9 engines" || bad_ "engine count mismatch"
else
    bad_ "capabilities_for failed"
fi

# 2. Human renderer
h_out=$(capabilities_for && capabilities_render_human 2>&1)
grep -q "With the store alone (this website):" <<< "$h_out" && ok_ "human output includes store alone" || bad_ "store alone missing"
grep -q "With PseudoForge installed, no engines:" <<< "$h_out" && ok_ "human output includes cli no engines" || bad_ "no engines missing"
grep -q "With PseudoForge and engines installed:" <<< "$h_out" && ok_ "human output includes cli with engines" || bad_ "with engines missing"
grep -q "Single-engine defect repair" <<< "$h_out" && ok_ "human output includes single-engine defect repair" || bad_ "single-engine repair missing"
grep -q "Cross-engine parameter repair" <<< "$h_out" && ok_ "human output includes cross-engine parameter repair" || bad_ "cross-engine repair missing"
grep -q "Install:  ./install.sh --bootstrap" <<< "$h_out" && ok_ "human output includes install command" || bad_ "install command missing"
grep -q "docs/getting-started/installation.md" <<< "$h_out" && ok_ "human output includes docs path" || bad_ "docs path missing"

# 3. JSON renderer
j_out=$(capabilities_for && capabilities_render_json 2>&1)
grep -q '"store_alone":' <<< "$j_out" && ok_ "json output includes store_alone" || bad_ "store_alone missing from json"
grep -q '"cli_no_engines":' <<< "$j_out" && ok_ "json output includes cli_no_engines" || bad_ "cli_no_engines missing from json"
grep -q '"cli_with_engines":' <<< "$j_out" && ok_ "json output includes cli_with_engines" || bad_ "cli_with_engines missing from json"
grep -q '"Single-engine defect repair' <<< "$j_out" && ok_ "json includes single-engine repair" || bad_ "json single-engine repair missing"
grep -q '"Cross-engine parameter repair' <<< "$j_out" && ok_ "json includes cross-engine repair" || bad_ "json cross-engine repair missing"
grep -q '"supported": true' <<< "$j_out" && ok_ "json output includes supported true" || bad_ "supported true missing"
grep -q '"supported": false' <<< "$j_out" && ok_ "json output includes supported false" || bad_ "supported false missing"

# 4. CLI pseudoforge capabilities
cli_out=$("$ROOT/pseudoforge" capabilities 2>&1)
grep -q "With the store alone" <<< "$cli_out" && ok_ "CLI capabilities outputs header" || bad_ "CLI header missing"

# 5. CLI help
help_out=$("$ROOT/pseudoforge" capabilities --help 2>&1)
grep -q "pseudoforge capabilities" <<< "$help_out" && ok_ "CLI capabilities --help works" || bad_ "help output missing"

# 6. HTTP API GET /api/capabilities
api_out=$(http_handle GET "/api/capabilities" 2>&1)
grep -q '"store_alone":' <<< "$api_out" && ok_ "HTTP API GET /api/capabilities returns json" || bad_ "HTTP API failed"

tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT
mkdir -p "$tmp/pf-native" "$tmp/empty"
printf 'Si.UPF\tSi\tpbe\tnc\tscalar\tld1\tupf\tpsl-high\tplain\tSi.UPF\n' > "$tmp/pf-native/index.tsv"
printf '# Empty index\n' > "$tmp/empty/index.tsv"
for selected in empty missing; do
    store_out=$(HOME="$tmp" PF_NATIVE_DIR="$tmp/$selected" "$ROOT/pseudoforge" capabilities --json)
    if grep -Fq '"supported": false, "text": "Browse and download existing files (0 available)"' <<< "$store_out"; then
        ok_ "an explicitly $selected store reports zero without falling back to a home index"
    else
        bad_ "an explicitly $selected store advertised downloads" "$store_out"
    fi
done
store_out=$(PF_NATIVE_DIR="$tmp/pf-native" "$ROOT/pseudoforge" capabilities --json)
grep -Fq '"supported": true, "text": "Browse and download existing files (1 available)"' <<< "$store_out" \
    && ok_ "a populated index advertises its count" || bad_ "a populated index did not advertise its count" "$store_out"
grep -Fq '"excluded_z_range": "104-118"' <<< "$store_out" \
    && ok_ "capabilities JSON discloses excluded Z=104..118 superheavy elements" \
    || bad_ "capabilities JSON missing Z=104..118 disclosure" "$store_out"

unset_out=$(env -u PF_NATIVE_DIR -u PF_VAR_DIR HOME="$tmp" PF_VPS_VAR_DIR="$tmp/no-vps" PF_RC="$tmp/empty.rc" "$ROOT/pseudoforge" capabilities --json)
grep -Fq '"supported": true, "text": "Browse and download existing files (1 available)"' <<< "$unset_out" \
    && ok_ "unset PF_NATIVE_DIR falls back cleanly to \$HOME/pf-native" \
    || bad_ "unset PF_NATIVE_DIR failed fallback to \$HOME/pf-native" "$unset_out"

sibling_fb=$(env -u PF_NATIVE_DIR -u PF_VAR_DIR HOME="$tmp" PF_VPS_VAR_DIR="$tmp/no-vps" PF_RC="$tmp/empty.rc" bash -c '
    . "$1/lib/core.sh"; . "$1/lib/sink.sh"; . "$1/lib/config.sh"; pf_config_defaults
    . "$1/lib/capabilities.sh"; . "$1/lib/recent.sh"; . "$1/lib/provenance.sh"
    . "$1/lib/element.sh"; . "$1/lib/coverage.sh"; . "$1/lib/compare.sh"
    printf "%s\n%s\n%s\n%s\n%s\n%s\n" \
        "$(_cap_find_native_dir)" "$(_recent_find_native_dir)" "$(_prov_find_native_dir)" \
        "$(_el_find_native_dir)" "$(_cov_find_native_dir)" "$(_compare_find_native_dir)"
' _ "$ROOT")
bad_sib=$(printf '%s\n' "$sibling_fb" | grep -cvxF "$tmp/pf-native" || true)
[ "$bad_sib" = 0 ] \
    && ok_ "all sibling store lookup helpers fall back to \$HOME/pf-native identically" \
    || bad_ "sibling store helpers disagreed on fallback" "$sibling_fb"

printf '\n%s%d passed%s, %s%d failed%s, %s%d skipped%s\n' \
    "$GREEN" "$pass" "$RESET" \
    "$( [ "$fail" -gt 0 ] && printf '%s' "$RED" || printf '%s' "$DIM" )" "$fail" "$RESET" \
    "$DIM" "$skip" "$RESET"
[ "$fail" -eq 0 ]
