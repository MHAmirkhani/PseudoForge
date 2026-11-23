# shellcheck shell=bash
# ---------------------------------------------------------------------------
# repair.sh -- defect taxonomy, automated diagnosis and single-engine repair
#
# Detects known physics, serialization, and convergence defects from the
# taxonomy registry and applies controlled native repairs in an isolated
# repair workspace, preserving original outputs and recording full provenance.
# ---------------------------------------------------------------------------

TAXONOMY_FILE="${PF_DATA:-$ROOT/data}/defects/taxonomy.tsv"

# In-memory taxonomy entries
declare -gA TAX_ENGINE TAX_CLASS TAX_DETECTOR TAX_DETECTOR_LOC TAX_STRATEGY TAX_PARAMS TAX_EVIDENCE TAX_CROSS_STRAT TAX_CROSS_SOURCE
declare -ga TAX_IDS=()

tax_load() {
    [ ${#TAX_IDS[@]} -gt 0 ] && return 0
    [ -f "$TAXONOMY_FILE" ] || die "defect taxonomy not found: $TAXONOMY_FILE"
    while IFS=$'\t' read -r did eng dclass det det_loc strat params evid cross_strat cross_src; do
        case $did in ''|\#*) continue ;; esac
        TAX_IDS+=("$did")
        TAX_ENGINE["$did"]="$eng"
        TAX_CLASS["$did"]="$dclass"
        TAX_DETECTOR["$did"]="$det"
        TAX_DETECTOR_LOC["$did"]="$det_loc"
        TAX_STRATEGY["$did"]="$strat"
        TAX_PARAMS["$did"]="$params"
        TAX_EVIDENCE["$did"]="$evid"
        TAX_CROSS_STRAT["$did"]="${cross_strat:-}"
        TAX_CROSS_SOURCE["$did"]="${cross_src:-}"
    done < "$TAXONOMY_FILE"
}

# ---------------------------------------------------------------------------
# Detectors
# Return 0 on a matching diagnostic and 1 otherwise.
# ---------------------------------------------------------------------------

detect_bound_ghost() {
    local proj=$1
    [ -f "$proj/inputs/Si.inp.ape" ] || return 1
    grep -qE '=>[[:space:]]*Ghost state found' "$proj/logs/Si.log" 2>/dev/null
}

detect_training_selection_gate() {
    local proj=$1
    grep -riqE "failed metallic|transferability failure|gate rejected" "$proj/logs" "$proj/reports" 2>/dev/null
}

detect_l5_tolerance_gate() {
    local proj=$1
    grep -riqE "tolerance exceeded|error > tolerance" "$proj/logs" "$proj/reports" 2>/dev/null
}

detect_unbound_ghost_detector() {
    local proj=$1
    grep -riqE "ghost risk|unbound ghost|scattering ghost" "$proj/logs" "$proj/reports" 2>/dev/null
}

detect_upf_reflow_validator() {
    local proj=$1 upf
    for upf in "$proj/pseudos"/*.UPF "$proj/pseudos"/*.upf; do
        [ -f "$upf" ] || continue
        if grep -q 'ERROR: malformed numeric token in PP_QFCOEF' <<< "$(upf_validate "$upf")"; then
            return 0
        fi
    done
    return 1
}

detect_abinit_psp6_reader() {
    local proj=$1
    grep -riqE 'unknown pseudopotential format|unsupported pspcod|invalid PSP6' "$proj/logs" "$proj/reports" 2>/dev/null
}

detect_kmesh_ladder_stability_gate() {
    local proj=$1
    grep -riqE "ranking inversion|k-mesh drift" "$proj/reports" "$proj/logs" 2>/dev/null
}

detect_native_bounds_guard() {
    local proj=$1 file
    for file in "$proj/inputs/"*.adpack.inp; do
        [ -f "$file" ] || continue
        if awk -F= '$1 ~ /^[[:space:]]*grid\.num[[:space:]]*$/ && $2 + 0 > 20000 { found=1 } END { exit !found }' "$file"; then
            return 0
        fi
    done
    return 1
}

repair_engine() {
    local project=$1
    local engine=""
    if [ -f "$project/PROVENANCE.txt" ]; then
        engine=$(awk -F= '$1=="engine.id" { sub(/\r$/, "", $2); print $2; exit }' "$project/PROVENANCE.txt")
    fi
    if [ -z "$engine" ] && [ -f "$project/reports/summary.json" ]; then
        engine=$(awk -F'"' '$2=="engine" { print $4; exit }' "$project/reports/summary.json")
    fi
    printf '%s\n' "$engine"
}

repair_detect() {
    local project=$1 engine=$2 filter=${3:-} id detector
    [ -n "$engine" ] || return 0
    for id in "${TAX_IDS[@]}"; do
        [ "${TAX_ENGINE[$id]}" = "$engine" ] || continue
        [ -z "$filter" ] || [ "$id" = "$filter" ] || continue
        detector="${TAX_DETECTOR[$id]}"
        [ "$detector" != none ] || continue
        case $detector in detect_*) ;; *) detector="detect_$detector" ;; esac
        if "$detector" "$project" "$engine"; then
            printf '%s\n' "$id"
        fi
    done
}

repair_available() {
    local id=$1 strategy=$2
    case "$id:$strategy" in
        ape-si-ghost:single_engine_repair|ape-si-ghost:cross_engine_repair|uspp-qfcoef-concatenation:single_engine_repair) return 0 ;;
        *) return 1 ;;
    esac
}

repair_validate_upf() {
    local file=$1 validation
    validation=$(upf_validate "$file") || return 1
    ! grep -qE '^WARN: (no z_valence|missing <)' <<< "$validation"
}

repair_ape_candidate() (
    local project=$1 stage=$2 strategy=$3 deck="$1/inputs/Si.inp.ape"
    local donor="$PF_DATA/params/pseudodojo/ONCVPSP-PBE-PDv0.4/Si/Si.in"
    local radii="" rcs="" rcp="" candidate
    local source_xc
    source_xc=$(awk -F= '$1=="functional.requested" {print $2; exit}' "$project/PROVENANCE.txt")
    [ "$source_xc" = pbe ] \
        && grep -qiE '^[[:space:]]*NuclearCharge[[:space:]]*=[[:space:]]*14([[:space:]]|$)' "$deck" \
        && grep -qiE '^[[:space:]]*WaveEquation[[:space:]]*=[[:space:]]*scalar_rel([[:space:]]|$)' "$deck" \
        && grep -qx '[[:space:]]*gga_x_pbe[[:space:]]*' "$deck" \
        && grep -qx '[[:space:]]*gga_c_pbe[[:space:]]*' "$deck" || return 2

    if [ "$strategy" = cross_engine_repair ]; then
        [ -s "$donor" ] || return 2
        radii=$(awk '
            /^# l rc ep / { within=1; next }
            /^#/ { within=0 }
            within && $1==0 { s=$2 }
            within && $1==1 { p=$2 }
            END { if (s > 0 && p > 0) print s, p; else exit 1 }
        ' "$donor") || return 2
        read -r rcs rcp <<< "$radii"
        sha256sum "$donor" > "$stage/donor.sha256" || return 1
    fi

    cp "$deck" "$stage/work/original.inp.ape" || return 1
    awk -v rs="$rcs" -v rp="$rcp" '
        BEGIN { FS=OFS="|" }
        tolower($0) ~ /^[[:space:]]*(llocal|local_channel)[[:space:]]*=/ { next }
        tolower($0) ~ /^[[:space:]]*%ppcomponents[[:space:]]*$/ { within=1; print; next }
        within && /^[[:space:]]*%/ { within=0 }
        within && NF==4 {
            if ($2 + 0 == 0) { s++; if (rs != "") $3=" " rs " " }
            if ($2 + 0 == 1) { p++; if (rp != "") $3=" " rp " " }
        }
        { print }
        END { if (s != 1 || p != 1) exit 2; print "LLocal = 0" }
    ' "$stage/work/original.inp.ape" > "$stage/inputs/Si.inp.ape" || return 2

    local EXEC_MESSAGE="" EXEC_NOTE="" EXEC_AUTOFIX="" EXEC_WARNING=""
    SPEC[engine]=ape
    SPEC[xc]=pbe
    SPEC[rel]=scalar
    SPEC[family]=nc
    local binary
    binary=$(eng_resolve ape) || return 2
    sha256sum "$binary" > "$stage/engine.sha256" || return 1
    candidate=$(AUTOFIX_ENABLED=0 APE_NO_RETRY=1 exec_ape Si "$stage/inputs/Si.inp.ape" "" "$stage/work" "$stage/logs/Si.log") || return 1
    [ -s "$candidate" ] || return 1
    # Require an explicit clean result from APE's own bound-ghost diagnostic.
    grep -qE '=>[[:space:]]*No ghost states' "$stage/logs/Si.log" \
        && ! grep -qiE '=>[[:space:]]*Ghost state found|ill[- ]?defined' "$stage/logs/Si.log" \
        && repair_validate_upf "$candidate" \
        && [ "$(upf_get "$candidate" element)" = Si ] || return 1
    local original
    for original in "$project/pseudos/"Si*.UPF "$project/pseudos/"Si*.upf; do
        [ -f "$original" ] || continue
        if cmp -s "$candidate" "$original"; then return 1; fi
        sha256sum "$original" >> "$stage/original.sha256" || return 1
    done
    cp "$candidate" "$stage/pseudos/${candidate##*/}"
)

repair_uspp_candidate() (
    local project=$1 stage=$2
    local -a matches=()
    local file candidate converter native
    for file in "$project/pseudos/"*.UPF "$project/pseudos/"*.upf; do
        [ -f "$file" ] || continue
        if grep -q 'ERROR: malformed numeric token in PP_QFCOEF' <<< "$(upf_validate "$file")"; then
            matches+=("$file")
        fi
    done
    [ "${#matches[@]}" -eq 1 ] || return 2
    file="${matches[0]}"
    native="${file%.*}.van"
    [ -s "$native" ] || return 2
    # Re-export the native records from the same generated potential.
    converter=$(exec_find_upfconv) || return 2
    sha256sum "$converter" > "$stage/engine.sha256" || return 1
    cp "$native" "$stage/inputs/${native##*/}" || return 1
    candidate="$stage/work/reexported.UPF"
    exec_upfconv "$stage/inputs/${native##*/}" "$candidate" "$stage/logs/export.log" || return 1
    repair_validate_upf "$candidate" || return 1
    [ "$(upf_get "$file" element)" = "$(upf_get "$candidate" element)" ] \
        && [ "$(upf_get "$file" z_valence)" = "$(upf_get "$candidate" z_valence)" ] || return 1
    sha256sum "$file" > "$stage/original.sha256" || return 1
    local rel
    rel=$(upf_get "${matches[0]}" relativistic)
    case $rel in scalar|no|full) ;; *) return 2 ;; esac
    sed -i -E "0,/relativistic=\"[^\"]*\"/s//relativistic=\"$rel\"/" "$candidate" || return 1
    [ "$(upf_get "${matches[0]}" functional)" = "$(upf_get "$candidate" functional)" ] \
        && repair_validate_upf "$candidate" || return 1
    cp "$candidate" "$stage/pseudos/${matches[0]##*/}"
)

repair_attempt() (
    local project=$1 id=$2 strategy=$3 donor=$4
    local root="$project/repair/$id" stage final rc=2 outcome detail ghost=null
    mkdir -p "$root" "$project/reports" || return 1
    stage=$(mktemp -d "$root/.attempt.XXXXXXXX") || return 1
    trap 'rm -rf -- "$stage"' EXIT
    final="$root/$(date -u '+%Y%m%d-%H%M%S')-${stage##*.}"
    [ "$strategy" != cross_engine_repair ] || final="$root/cross-$donor-${final##*/}"
    mkdir "$stage"/{inputs,pseudos,logs,work} || return 1
    case $id in
        ape-si-ghost)
            ghost=false
            repair_ape_candidate "$project" "$stage" "$strategy"; rc=$?
            [ "$rc" -ne 0 ] || ghost=true
            ;;
        uspp-qfcoef-concatenation) repair_uspp_candidate "$project" "$stage"; rc=$? ;;
    esac

    case $rc in
        0) outcome=repaired; detail="Generated a new artifact and passed the defect-specific checks." ;;
        2) outcome=unavailable; detail="Missing compatible native input, native potential, or engine." ;;
        *) outcome=failed; detail="Regeneration or validation failed. Inspect the attempt logs." ;;
    esac
    if [ "$rc" -eq 0 ]; then
        (
            cd "$stage" || exit 1
            local -a files=(inputs/* pseudos/* logs/* engine.sha256)
            [ ! -f donor.sha256 ] || files+=(donor.sha256)
            [ ! -f original.sha256 ] || files+=(original.sha256)
            [ ! -f work/original.inp.ape ] || files+=(work/original.inp.ape)
            sha256sum "${files[@]}" > SHA256SUMS
        ) || return 1
    fi

    printf '{\n  "defect_id": %s,\n  "engine": %s,\n  "strategy_applied": %s,\n  "donor_engine": %s,\n  "outcome": %s,\n  "message": %s,\n  "checks": {"artifact_validated": %s, "ape_bound_ghost_check_passed": %s},\n  "original_project": %s,\n  "repaired_workspace": %s\n}\n' \
        "$(http_json_str "$id")" "$(http_json_str "${TAX_ENGINE[$id]}")" \
        "$(http_json_str "$strategy")" "$(http_json_str "$donor")" \
        "$(http_json_str "$outcome")" "$(http_json_str "$detail")" \
        "$([ "$rc" -eq 0 ] && printf true || printf false)" "$ghost" \
        "$(http_json_str "$project")" "$(http_json_str "$final")" > "$stage/repair-report.json" || return 1

    # Serialise publication of the workspace and the project history.
    local lock registry tmp
    registry="$project/reports/repairs.json"
    exec {lock}>"$project/reports/.repairs.lock" || return 1
    flock -x "$lock" || return 1
    tmp=$(mktemp "$project/reports/.repairs.XXXXXXXX") || return 1
    if [ -s "$registry" ]; then
        awk 'NR>1 {print hold} {hold=$0} END {exit hold !~ /^\][[:space:]]*$/}' "$registry" > "$tmp" \
            && printf ',\n' >> "$tmp" || { rm -f "$tmp"; return 1; }
    else
        printf '[\n' > "$tmp" || return 1
    fi
    cat "$stage/repair-report.json" >> "$tmp" && printf ']\n' >> "$tmp" \
        && mv -T -- "$stage" "$final" && mv -T -- "$tmp" "$registry" \
        || { rm -f "$tmp"; return 1; }
    cat "$final/repair-report.json"
)

cmd_repair() {
    tax_load
    local project="" engine="" id="" strategy=single_engine_repair donor="" dry_run=0 json=0
    while [ $# -gt 0 ]; do
        case $1 in
            -h|--help)
                printf '%s\n' 'usage: pseudoforge repair <project> [--engine NAME] [--defect ID] [--strategy single_engine_repair|cross_engine_repair] [--donor-engine NAME] [--dry-run]'
                return 0 ;;
            --engine|--defect|--strategy|--donor-engine)
                [ $# -ge 2 ] && [ -n "$2" ] || die "missing value for $1"
                case $1 in
                    --engine) engine=$2 ;; --defect) id=$2 ;;
                    --strategy) strategy=$2 ;; --donor-engine) donor=$2 ;;
                esac
                shift ;;
            --dry-run) dry_run=1 ;;
            --json) json=1 ;;
            -*) die "unknown option: $1" ;;
            *) [ -z "$project" ] || die "unexpected argument: $1"; project=$1 ;;
        esac
        shift
    done
    [ -n "$project" ] && [ -d "$project" ] || die "specify an existing project directory"
    project=$(cd -- "$project" && pwd -P) || return 1
    [[ "$project" != *$'\n'* && "$project" != *$'\r'* ]] || die "project path must be a single line"
    local actual
    actual=$(repair_engine "$project")
    [ -n "$actual" ] || die "project provenance does not identify its engine"
    [ -z "$engine" ] || [ "$engine" = "$actual" ] || die "engine does not match project provenance"
    [ -z "$id" ] || [[ "$id" =~ ^[a-z0-9-]+$ && -v TAX_ENGINE[$id] ]] || die "unknown defect: $id"
    case "$strategy:$donor" in
        single_engine_repair:) ;;
        cross_engine_repair:|cross_engine_repair:oncvpsp) donor=oncvpsp ;;
        *) die "unsupported repair strategy or donor" ;;
    esac
    [ "$json" -eq 0 ] || [ -n "$id" ] || die "--json requires a single --defect"
    local -a ids=()
    mapfile -t ids < <(repair_detect "$project" "$actual" "$id")
    if [ "${#ids[@]}" -eq 0 ]; then
        if [ "$json" -eq 1 ]; then printf '{"outcome":"no_defect"}\n'
        else info "repair: no known defect detected in $project"; fi
        return 0
    fi
    local report outcome status=0
    for id in "${ids[@]}"; do
        if [ "$dry_run" -eq 1 ]; then
            printf '%s (%s)' "$id" "${TAX_CLASS[$id]}"
            if repair_available "$id" "$strategy"; then printf ' — %s available\n' "$strategy"
            else printf ' — diagnostic only\n'; fi
            continue
        fi
        if ! repair_available "$id" "$strategy"; then
            if [ "$json" -eq 1 ]; then printf '{"outcome":"unsupported","message":"No automated repair for this defect and strategy."}\n'
            else warn "$id: diagnostic only for $strategy"; fi
            status=2
            continue
        fi
        command -v flock >/dev/null || die "repair requires flock"
        report=$(repair_attempt "$project" "$id" "$strategy" "$donor") || return 1
        outcome=$(awk -F'"' '$2=="outcome" {print $4}' <<< "$report")
        if [ "$json" -eq 1 ]; then printf '%s\n' "$report"
        else
            info "$id: $outcome"
            awk -F'"' '$2=="message" || $2=="repaired_workspace" {print $4}' <<< "$report"
        fi
        [ "$outcome" = repaired ] || status=2
    done
    return "$status"
}
