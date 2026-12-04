# shellcheck shell=bash
# ---------------------------------------------------------------------------
# tui.sh -- the guided interface.
#
# A rebuild of the flow, not of the plumbing. The dialog primitives in ui.sh
# (ui_menu, ui_run, ui_fit_*, ui_check_tags) encode fixes for whiptail
# behaviour that took real debugging to find and that would come straight back
# if they were written again from memory:
#
#   a menu tag beginning with "-" is read by whiptail's option parser, which
#   exits 1 -- indistinguishable from the user pressing Cancel, so the wizard
#   silently bounced to page one;
#
#   a box larger than the terminal fails with no message at all, so every
#   dialog's geometry is clamped to what the terminal actually has;
#
#   whiptail exits 1 for Cancel and 255 for Esc, and both must be told apart
#   from a genuine failure.
#
# What is rebuilt here is everything above that: the flow through the nine
# layers, the explanations, the advanced/basic split, the review screen, the
# history, and the search.
#
# One honest limitation, stated rather than worked around. **Whiptail cannot
# bind Ctrl-key shortcuts.** newt reads its own keys and offers no hook for
# Ctrl+G or Ctrl+S. What is possible is single-letter accelerators inside a
# menu, and those are provided: every screen's actions are reachable by their
# first letter, and `?` opens help. Anything claiming Ctrl+G in a whiptail
# interface would be claiming something newt does not do.
# ---------------------------------------------------------------------------

TUI_HISTORY=${TUI_HISTORY:-$HOME/.pseudoforge/history}
TUI_HISTORY_MAX=20
TUI_ADVANCED=${TUI_ADVANCED:-0}

# ---------------------------------------------------------------------------
# The nine layers, in the order a pseudopotential is actually decided.
#
# Each entry is: key | title | one-line explanation | handler
#
# The explanation is not decoration. A wall of options with no statement of
# what a layer decides is the thing this rebuild exists to replace.
# ---------------------------------------------------------------------------
tui_layers() {
    cat <<'LAYERS'
family|Formulation|NC, ultrasoft or PAW. Decides the cost and which codes can read the result.|tui_layer_family
xc|Functional|The exchange-correlation approximation. Use the one you will run with.|tui_layer_xc
rel|Relativity|Non-relativistic, scalar, or full with spin-orbit. Matters for heavy elements.|tui_layer_rel
elements|Elements|Which elements to build. Filtered by what the settings above can actually make.|tui_layer_elements
profile|Library|Whose published parameters to reproduce, or PseudoForge's own construction.|tui_layer_profile
source|Source|Download a published file, or build one on this machine.|tui_layer_source
engine|Engine|Which atomic code runs. Several can make the same family, and they differ.|tui_layer_engine
format|Output format|What the result is written as. Not every engine writes every format.|tui_layer_format
validation|Validation|Transferability and cut-off checks after generation.|tui_layer_validation
advanced|Advanced|Fine parameters: rcut scale, extra projectors, core holes, auto-fix.|tui_layer_advanced
LAYERS
}

# ---------------------------------------------------------------------------
# tui_help <topic>
#
# Opens the relevant documentation in a pager.  The docs are the explanation of
# record; duplicating them into dialog text would guarantee the two drift.
# ---------------------------------------------------------------------------
tui_help() {
    local topic=$1 doc="" anchor=""
    case $topic in
        family)     doc=explanation/physics.md;  anchor="Pseudopotential type" ;;
        xc)         doc=explanation/physics.md;  anchor="Functional" ;;
        rel)        doc=explanation/physics.md;  anchor="Relativity" ;;
        profile)    doc=explanation/libraries.md ;;
        engine)     doc=reference/engines.md ;;
        format)     doc=explanation/conversion.md ;;
        validation) doc=explanation/physics.md;  anchor="After generation" ;;
        advanced)   doc=explanation/physics.md;  anchor="Cut-off radii" ;;
        design)     doc=how-to/reference-design.md ;;
        elements)   doc=getting-started/quickstart.md ;;
        evidence|ladder) doc=contributing/evidence-status.md; anchor="Evidence ladder" ;;
        repair)     doc=how-to/cross-engine-repair.md ;;
        *)          doc=getting-started/quickstart.md ;;
    esac

    local path=$PF_ROOT/docs/$doc
    if [ ! -f "$path" ]; then
        ui_msg "Help" "No document found for '$topic'.\n\nExpected: docs/$doc" 10 60
        return 0
    fi

    # Jump to the section when the pager can, show the file when it cannot.
    if have less; then
        if [ -n "$anchor" ]; then
            LESSSECURE=1 less -p "$anchor" "$path" </dev/tty >/dev/tty 2>&1
        else
            LESSSECURE=1 less "$path" </dev/tty >/dev/tty 2>&1
        fi
    else
        ui_text "Help -- docs/$doc" "$path" 22 76
    fi
    return 0
}

tui_evidence_ladder() {
    local tmp; tmp=$(mktemp)
    cat <<'EOF' > "$tmp"
PseudoForge Evidence Ladder (L1-L6) & Verification Status
=========================================================

L1: Native Generation
    The requested atomic calculation produces its native output.

L2: Valid Serialisation
    The potential passes the format's structural and numerical checks.

L3: Consumer SCF Convergence
    The intended electronic-structure solver converges on the test case.

L4: Atomic Diagnostics
    The candidate passes the atomic tests applicable to its generator and deck.

L5: Material Accuracy
    The material observables meet limits against an independent reference.

L6: Independent Transferability
    The locked candidate passes a fresh structural or chemical family.

Evidence belongs to a specific candidate, material, solver and tolerance.
Open contributing/evidence-status.md in the documentation for measurements.

Budget
    training_core_hours charges active training time on one logical CPU.
    Held-out evaluation time is reported separately.
EOF
    ui_text "Evidence Ladder (L1-L6)" "$tmp" 24 78
    rm -f "$tmp"
}

tui_help_menu() {
    local hchoice
    UI_OK_LABEL=Select UI_CANCEL_LABEL=Back
    hchoice=$(ui_menu "PseudoForge Help & Documentation" \
        "Select documentation topic or evidence status:" 18 70 \
        evidence  "Evidence ladder (L1-L6) & verification status overlay" \
        overview  "Getting started and quickstart guide" \
        physics   "Physics choices: family, functional, relativity" \
        repair    "Cross-engine repair and defect taxonomy" \
        engines   "Engine capabilities, licenses and binaries") || return 0

    case $hchoice in
        evidence) tui_evidence_ladder ;;
        overview) tui_help overview ;;
        physics)  tui_help family ;;
        repair)   tui_help repair ;;
        engines)  tui_help engine ;;
    esac
}

# ---------------------------------------------------------------------------
# History.
#
# The last 20 commands the wizard built.  Kept as plain command lines so an
# entry can be copied straight to a shell, or replayed.
# ---------------------------------------------------------------------------
tui_history_add() {
    local cmd=$1 tmp
    [ -n "$cmd" ] || return 0
    mkdir -p "$(dirname "$TUI_HISTORY")" 2>/dev/null || return 0
    printf '%s\t%s\n' "$(date '+%Y-%m-%d %H:%M')" "$cmd" >> "$TUI_HISTORY"
    # keep the tail only
    tmp=$(mktemp) || return 0
    tail -n "$TUI_HISTORY_MAX" "$TUI_HISTORY" > "$tmp" 2>/dev/null && mv -f "$tmp" "$TUI_HISTORY"
    rm -f "$tmp" 2>/dev/null
    return 0
}

tui_history_show() {
    if [ ! -s "$TUI_HISTORY" ]; then
        ui_msg "History" "Nothing yet.\n\nCommands you run from the wizard are recorded here." 9 60
        return 0
    fi
    local tmp; tmp=$(mktemp)
    {
        printf 'The last %s commands\n' "$TUI_HISTORY_MAX"
        printf '%s\n\n' "$(printf '%.0s-' $(seq 1 60))"
        awk -F'\t' '{ printf "%s\n  %s\n\n", $1, $2 }' "$TUI_HISTORY"
    } > "$tmp"
    ui_text "History" "$tmp" 22 76
    rm -f "$tmp"
}

# ---------------------------------------------------------------------------
# Progress.
#
# whiptail --gauge reads a percentage on stdin.  Anything that takes more than
# a second or two runs behind one of these, because a wizard that freezes with
# no output looks broken.
# ---------------------------------------------------------------------------
tui_gauge() {   # tui_gauge <title> <text>   (percentages on stdin)
    local title=$1 text=$2
    "$DIA" --title "$title" --gauge "$text" \
           "$(ui_fit_h 8)" "$(ui_fit_w 70)" 0 2>/dev/null
}

# Run a command behind a gauge that advances on its output lines.
tui_run_with_progress() {   # tui_run_with_progress <title> <text> <command...>
    local title=$1 text=$2; shift 2
    local tmp pct=0
    tmp=$(mktemp)
    {
        "$@" > "$tmp" 2>&1 &
        local pid=$!
        while kill -0 "$pid" 2>/dev/null; do
            pct=$(( pct + 3 )); [ "$pct" -gt 95 ] && pct=95
            printf '%s\n' "$pct"
            sleep 1
        done
        local command_rc=0
        wait "$pid" || command_rc=$?
        printf '100\n'
        exit "$command_rc"
    } | tui_gauge "$title" "$text"
    TUI_LAST_RC=${PIPESTATUS[0]}
    TUI_LAST_OUTPUT=$tmp
    return "$TUI_LAST_RC"
}

# ---------------------------------------------------------------------------
# Theme.
#
# newt reads NEWT_COLORS.  The default here is high contrast; a user who wants
# something else writes ~/.pseudoforge/theme and it is picked up.
# ---------------------------------------------------------------------------
tui_theme() {
    local f=${TUI_THEME_FILE:-$HOME/.pseudoforge/theme}
    if [ -f "$f" ]; then
        # shellcheck disable=SC1090
        . "$f" 2>/dev/null && return 0
    fi
    export NEWT_COLORS='
root=white,black
border=white,black
window=white,black
shadow=black,black
title=brightcyan,black
button=black,cyan
actbutton=black,brightcyan
checkbox=white,black
actcheckbox=black,cyan
entry=white,black
label=white,black
listbox=white,black
actlistbox=black,cyan
actsellistbox=black,brightcyan
textbox=white,black
roottext=white,black
helpline=brightcyan,black
'
}

# The wizard's spine.  Returns 0 to go forward, 1 to go back, 2 to quit.
tui_wizard() {
    tui_theme
    ui_init || return 1

    local -a keys=() titles=() notes=() handlers=()
    local key title note handler
    while IFS='|' read -r key title note handler; do
        [ -n "$key" ] || continue
        keys+=("$key"); titles+=("$title"); notes+=("$note"); handlers+=("$handler")
    done < <(tui_layers)

    local n=${#keys[@]} i=0 rc dir=fwd
    while [ "$i" -lt "$n" ]; do
        # The advanced layer is skipped unless the user asked for it.
        if [ "${keys[$i]}" = advanced ] && [ "$TUI_ADVANCED" != 1 ]; then
            [ "$dir" = back ] && [ "$i" -gt 0 ] && i=$((i - 1)) || i=$((i + 1))
            continue
        fi

        TUI_STEP=$((i + 1)); TUI_STEPS=$n
        TUI_KEY=${keys[$i]}; TUI_TITLE=${titles[$i]}; TUI_NOTE=${notes[$i]}
        "${handlers[$i]}"
        rc=$?
        case $rc in
            0) dir=fwd; i=$((i + 1)) ;;
            1)
                dir=back
                # Earlier physics pickers must not inherit a choice made in
                # the later library layer when the user goes back past it.
                [ "${keys[$i]}" != profile ] || SPEC[profile]=pseudoforge-auto
                [ "$i" -gt 0 ] && i=$((i - 1)) || return 1
                ;;
            2) return 1 ;;          # quit
            3) [ "$dir" = back ] && [ "$i" -gt 0 ] && i=$((i - 1)) || i=$((i + 1)) ;; # auto-skipped layer
            4) dir=back; [ "$i" -gt 0 ] && i=$((i - 1)) || return 1 ;; # fallback to previous step
        esac
    done

    tui_review
}

# ---------------------------------------------------------------------------
# tui_review -- the last screen, and the most important one.
#
# It prints the equivalent CLI command before anything runs.  That is what
# turns the wizard from a black box into a teaching tool: whatever the user
# assembled by clicking, they can see, copy, save, or take away and script.
# ---------------------------------------------------------------------------
tui_review() {
    local cmd choice
    cmd=$(ui_cmdline)

    while : ; do
        UI_OK_LABEL=Run UI_CANCEL_LABEL=Back
        choice=$(ui_menu "Review" \
"\n$(ui_generation_mode)\n\nEquivalent command:\n  $cmd\n" \
            22 7 \
            run     "Run it now" \
            design  "Search compatible engines with reference data" \
            copy    "Show it on its own, to copy" \
            save    "Save these choices as a recipe" \
            back    "Change something" \
            help    "What do these options mean?" \
            quit    "Leave without running") || return 1

        case $choice in
            run)  tui_history_add "$cmd"; tui_do_run; return 0 ;;
            design) tui_design_from_selection ;;
            copy) ui_msg "Command" "$cmd\n\nSelect it with the mouse, or read it from\n$TUI_HISTORY after you run it." 12 74 ;;
            save) tui_save_recipe "$cmd" ;;
            back) return 1 ;;
            help) tui_help overview ;;
            quit) return 1 ;;
        esac
    done
}

tui_save_recipe() {
    local name dir
    dir=$(rcp_dir) || { ui_msg "Save failed" "Could not create the recipe directory." 8 60; return 0; }
    name=$(ui_input "Save recipe" \
"A name for these choices.  Saved in\n$dir\n\nReload it later with:\n  pseudoforge generate --recipe <name>" \
        14 70 "") || return 0
    [ -n "$name" ] || return 0
    if ! rcp_name_ok "$name"; then
        ui_msg "Save failed" "Recipe names become file names.\n\nUse letters, digits, dot, dash and underscore." 10 60
        return 0
    fi
    # Written by the same code the CLI uses.  This screen used to write a bare
    # command line of its own, in a format `pseudoforge generate --recipe`
    # could not read -- while telling the user that is how to reload it.
    local f
    pf_sink_use capture; pf_sink_reset
    f=$(rcp_save "$name" "saved from the wizard")
    local rc=$?
    pf_sink_use cli
    if [ "$rc" = 0 ]; then
        ui_msg "Saved" "$f\n\nReload it with:\n  pseudoforge generate --recipe $name" 11 70
    else
        ui_msg "Save failed" "Could not write the recipe." 8 60
    fi
}

# ---------------------------------------------------------------------------
# tui_load_recipe -- start from a saved recipe instead of from the defaults.
#
# The wizard and the CLI read the same files through the same loader, so a
# recipe saved in either is usable in the other.
# ---------------------------------------------------------------------------
tui_load_recipe() {
    local rows args=() n els d choice
    rows=$(rcp_list)
    if [ -z "$rows" ]; then
        ui_msg "No saved recipes" \
"Nothing saved yet.\n\nRun through the layers, then choose\n\"Save these choices as a recipe\" on the review screen." 11 66
        return 1
    fi
    while IFS=$'\t' read -r n els d; do
        [ -n "$n" ] || continue
        [ ${#els} -gt 28 ] && els="${els:0:25}..."
        args+=("$n" "${els}${d:+  -- $d}")
    done <<< "$rows"
    choice=$(ui_menu "Load a recipe" \
        "\nThese are the settings you saved earlier.\n" 18 8 "${args[@]}") || return 1

    pf_sink_use capture; pf_sink_reset
    rcp_load "$choice"
    local rc=$?
    pf_sink_use cli
    if [ "$rc" != 0 ]; then
        ui_msg "Could not load" "$(pf_sink_filter error)" 14 70
        return 1
    fi
    ui_msg "Loaded" "$choice\n\n$(spec_cmdline 2>/dev/null)" 12 74
    return 0
}

tui_do_run() {
    local cmd; cmd=$(ui_cmdline)
    ui_msg "Running" "$cmd\n\nOutput follows once it finishes." 11 74
    # The core reports through the sink; capture it and show the result rather
    # than letting messages scribble over a whiptail screen mid-draw.
    pf_sink_use capture; pf_sink_reset
    ui_review_and_run
    pf_sink_use cli
}

# ---------------------------------------------------------------------------
# The layer screens.
#
# Each is thin: it shows what the layer decides, offers the choices the core
# says are available, and hands Help and Quit back to the spine.
# ---------------------------------------------------------------------------
tui_layer_family()     { tui_simple_layer family     ui_pick_family ; }
tui_layer_xc()         { tui_simple_layer xc         ui_pick_xc ; }
tui_layer_rel()        { tui_simple_layer rel        ui_pick_rel ; }
tui_layer_elements()   { tui_simple_layer elements   ui_pick_elements ; }
tui_layer_profile()    { tui_simple_layer profile    ui_pick_profile ; }
tui_layer_source()     { tui_simple_layer source     ui_pick_source ; }

# The engine layer is two questions in one screen's turn: whether the
# engine is installed at all (only meaningful when building locally), and
# which engine to use.  ui_ensure_engine returns 3 when there is nothing
# to ask -- either the user is downloading, or the engine is already
# present -- and the layer then moves on to the picker.  It returns 1 only
# when the user actively cancelled; that is the one case the layer
# forwards.
tui_layer_engine() {
    local rc enc
    while :; do
        ui_pick_engine --offer-design
        rc=$?
        case $rc in
            0|3)
                ui_ensure_engine
                enc=$?
                [ "$enc" -eq 1 ] && return 1
                return "$rc"
                ;;
            5) tui_design_from_selection ;;
            *) return "$rc" ;;
        esac
    done
}
tui_layer_format()     { tui_simple_layer format     ui_pick_format ; }
tui_layer_validation() { tui_simple_layer validation ui_validation_settings ; }
tui_layer_advanced()   { tui_simple_layer advanced   ui_advanced ; }

# Wraps an existing picker with the header, the help route and the advanced
# toggle.  The pickers themselves already know what the core allows.
tui_simple_layer() {
    local key=$1 picker=$2 rc
    "$picker"; rc=$?
    case $rc in
        0|1|3) return $rc ;;
        *)     return $rc ;;
    esac
}

# ---------------------------------------------------------------------------
# tui_main -- the entry point.
# ---------------------------------------------------------------------------
tui_main() {
    tui_theme
    ui_init || { error "this terminal is too small for the guided interface"; return 1; }

    local choice
    while : ; do
        UI_OK_LABEL=Select UI_CANCEL_LABEL=Exit
        choice=$(ui_menu "$PSEUDOFORGE_NAME $PSEUDOFORGE_VERSION" \
"\n$PSEUDOFORGE_TAGLINE\n\nA pseudopotential is decided by nine layers.  The guided\nroute walks them in order and explains each one.\n" \
            24 17 \
            guided   "Generate -- guided, layer by layer" \
            quick    "Generate -- I know what I want" \
            design   "Reference design -- automatically search compatible engines" \
            recipe   "Start from a recipe saved earlier" \
            advanced "Advanced options are $([ "$TUI_ADVANCED" = 1 ] && echo shown || echo hidden)" \
            tools    "Advisory, provenance, coverage, and more" \
            profiles "Library profiles and what they cover" \
            recipes  "Browse the recipe database" \
            xc       "Exchange-correlation functionals" \
            validate "Validate existing pseudopotentials" \
            repair   "Detect and repair defects in pseudopotential outputs" \
            import   "Import a third-party library and test it" \
            reports  "Open a previous project's report" \
            settings "Settings ($PF_RC)" \
            doctor   "Check this machine" \
            history  "History of commands run here" \
            help     "Help") || return 0

        case $choice in
            guided)   tui_wizard ;;
            quick)    ui_quick ;;
            design)   tui_design ;;
            recipe)   tui_load_recipe && tui_review ;;
            advanced) TUI_ADVANCED=$([ "$TUI_ADVANCED" = 1 ] && echo 0 || echo 1) ;;
            tools)    tui_tools ;;
            profiles) ui_browse_profiles ;;
            recipes)  ui_browse_recipes ;;
            xc)       ui_browse_xc ;;
            validate) ui_validate ;;
            repair)   tui_repair ;;
            import)   ui_import ;;
            reports)  ui_reports ;;
            settings) ui_settings ;;
            doctor)   tui_doctor_panel ;;
            history)  tui_history_show ;;
            help)     tui_help_menu ;;
        esac
    done
}

tui_design_from_selection() {
    local -a targets=() selectors=()
    read -r -a selectors <<< "$CLI_ELEMENTS"
    mapfile -t targets < <(el_expand "${selectors[@]}")
    if [ "${#targets[@]}" -ne 1 ]; then
        ui_msg "Select one element" "Each reference design has one target element." 8 72
    else
        tui_design "${SPEC[family]}" "${targets[0]}" "${SPEC[xc]}" "${SPEC[rel]}"
    fi
}

tui_design() {
    local action protocol dir pw family=${1:-} wave rho budget
    local target=${2:-} functional=${3:-} relativity=${4:-}
    local engines strategy scales limit fixed varied control valence tolerance selection mode reference start
    local -a args=()
    local -a controls=()
    UI_OK_LABEL=Select UI_CANCEL_LABEL=Back
    if [ -n "$target" ]; then
        if [ "$functional" = pbe ] && [ "$relativity" = scalar ]; then
            controls=(catalog-plan "Preview an automatic ACWF reference search"
                      catalog-run "Run an automatic ACWF reference search")
        fi
        action=$(ui_menu "Reference design" \
            "\nSearch compatible generators for $target, $family, $functional, $relativity.\n" 20 7 \
            "${controls[@]}" \
            joint-run "Compare defaults, tune or test a manual deck" \
            native-run "Probe compatible generators with native atomic checks" \
            auto-plan "Preview compatible candidates" \
            auto-run "Start a budgeted multi-engine search" \
            auto-expert-plan "Choose engines and controls, then preview" \
            auto-expert-run "Choose engines and controls, then run") || return 0
        if [[ "$action" = auto-* ]]; then
            args+=(--expect "$target" "$functional" "$relativity")
        fi
    else
        action=$(ui_menu "Reference design" \
            "\nCompare native recipes or choose an all-electron reference.\n" 25 14 \
            plan "Check a protocol without running solvers" \
            run "Run a protocol in a new project" \
            auto-plan "Discover and preview compatible engines" \
            auto-run "Discover and compare compatible engines" \
            auto-expert-plan "Choose engines and controls, then preview" \
            auto-expert-run "Choose engines and controls, then run" \
            catalog-plan "Preview an automatic ACWF reference search" \
            catalog-run "Run an automatic ACWF reference search" \
            joint-run "Compare defaults, tune or test a manual deck" \
            native-run "Probe compatible generators with native atomic checks" \
            status "Read an existing project's status" \
            resume "Resume an existing project" \
            extend "Add budget and continue searching" \
            help "Read protocol, manual controls and examples") || return 0
    fi

    case $action in
        help)
            tui_help design ;;
        catalog-plan|catalog-run|native-run|joint-run)
            if [ -z "$target" ]; then
                target=$(ui_input "Element" "Enter one chemical symbol." 9 74 Si) || return 0
            fi
            [ -n "$target" ] || return 0
            args+=(--target "$target")
            if [ -z "$family" ]; then
                family=$(ui_input "Formulations" "Enter nc, us, paw or a comma-separated list." 9 75 nc,us,paw) || return 0
            fi
            [ -z "$family" ] || args+=(--families "$family")
            if [[ "$action" = native-run || "$action" = joint-run ]]; then
                if [ -z "$functional" ]; then
                    functional=$(ui_input "Functional" "Native exchange-correlation identifier." 9 75 pbe) || return 0
                fi
                if [ -z "$relativity" ]; then
                    relativity=$(ui_menu "Relativity" "Choose the atomic treatment." 14 3 \
                        scalar "Scalar relativistic" full "Fully relativistic" nonrel "Nonrelativistic") || return 0
                fi
                args+=(--xc "$functional" --rel "$relativity")
                if [ "$action" = joint-run ]; then
                    args+=(--optimize)
                else
                    args+=(--native-screen)
                fi
            else
                valence=$(ui_input "Valence partition" "Enter the number of valence electrons, or leave blank to use the catalog default." 10 76 "") || return 0
                [ -z "$valence" ] || args+=(--valence "$valence")
            fi
            [ "$action" != catalog-plan ] || args+=(--plan)
            if [ "$action" = joint-run ]; then
                mode=$(ui_menu "Generation mode" "Choose how PseudoForge should search." 18 4 \
                    joint "Tune eligible engines and share mapped controls" \
                    separate "Tune eligible engines independently" \
                    stock "Compare default recipes only" \
                    manual "Compare an exact native input deck to default recipes") || return 0
                case $mode in
                    separate) args+=(--no-native-transfer) ;;
                    stock|manual) args+=(--stocks-only) ;;
                esac
                engines=$(ui_input "Generators" "Leave blank to use all eligible generators, or enter one or more IDs separated by commas." 10 77 "") || return 0
                [ -z "$engines" ] || args+=(--engines "$engines")
                if [ "$mode" = manual ]; then
                    start=$(ui_input "Exact native deck" "Enter ENGINE=/path/to/native/input-directory. The engine's default recipe will also run." 10 77 "") || return 0
                    [ -n "$start" ] || return 0
                    args+=(--compare-native "$start")
                fi
                reference=$(ui_menu "Material reference" "Choose what the generated potentials will be compared against." 19 5 \
                    auto "Use the ACWF catalog when it matches, otherwise run local Elk" \
                    elk "Run local Elk and reuse converged calculations" \
                    acwf "Use the published scalar PBE ACWF reference" \
                    import "Use an existing all-electron protocol" \
                    available "Use the catalog if available, otherwise report numerical checks") || return 0
                case $reference in
                    import)
                        protocol=$(ui_input "All-electron protocol" "Path to an existing protocol JSON file." 10 76 "") || return 0
                        [ -f "$protocol" ] || { ui_msg "Protocol not found" "Choose an existing JSON file." 8 62; return 0; }
                        args+=(--material-reference "$protocol") ;;
                    available) ;;
                    *) args+=(--reference-source "$reference") ;;
                esac
                valence=$(ui_input "Valence partition" "Optional number of valence electrons. Leave blank to use the reference partition or compare matching native partitions." 10 76 "") || return 0
                [ -z "$valence" ] || args+=(--valence "$valence")
                if [[ $reference = auto || $reference = elk ]]; then
                    budget=$(ui_input "Reference budget" "Wall hours for local Elk. Leave blank for 0.5 hours." 9 75 "") || return 0
                    [ -z "$budget" ] || args+=(--reference-hours "$budget")
                fi
                budget=$(ui_input "Training budget" "Enter wall hours, or leave blank for a trial limit with no wall clock." 9 75 "") || return 0
                [ -z "$budget" ] || args+=(--budget-core-hours "$budget")
                selection=$(ui_menu "Selection objective" "Rank feasible candidates:" 14 3 \
                    accuracy "Accuracy (lowest error)" pareto "Accuracy-cost Pareto tradeoff" cost "Cost (lowest wall time)") || return 0
                args+=(--selection "$selection")
                if [[ $mode = joint || $mode = separate ]]; then
                    limit=$(ui_input "Trial limit" "Maximum attempted candidates across engines. Blank uses 600." 9 75 "") || return 0
                    [ -z "$limit" ] || args+=(--max-trials "$limit")
                    tolerance=$(ui_input "Convergence" "Minimum relative score gain for a move. Leave blank for 1%." 9 75 "") || return 0
                    [ -z "$tolerance" ] || args+=(--plateau-tolerance "$tolerance")
                    start=$(ui_input "Starting native deck" "Optional ENGINE=/path/to/native/input-directory. Leave blank to start from the generator default." 10 77 "") || return 0
                    [ -z "$start" ] || args+=(--native-input "$start")
                    fixed=$(ui_input "Fixed native controls" "Optional assignments, e.g. oncvpsp:qcut.s=5.12. Blank lets the search vary supported controls." 11 76 "") || return 0
                    read -r -a controls <<< "$fixed"
                    for control in "${controls[@]}"; do args+=(--fixed-native "$control"); done
                fi
            else
                budget=$(ui_input "Training budget" "Hours for the local search. Leave blank for its default." 9 75 "") || return 0
                [ -z "$budget" ] || args+=(--budget-core-hours "$budget")
            fi
            ;;
        plan|run|auto-*)
            protocol=$(ui_input "Protocol" "Path to your design protocol JSON." 9 80 "") || return 0
            if [ ! -f "$protocol" ]; then
                ui_msg "Protocol not found" "Choose an existing JSON file." 8 62
                return 0
            fi
            args+=("$protocol")
            if [[ "$action" = auto-* ]]; then
                if [ -z "$family" ]; then
                    family=$(ui_input "Formulations" "Choose nc, us or paw. Separate multiple choices with commas." 10 80 nc) || return 0
                fi
                wave=$(ui_input "QE cutoff" "Common wavefunction cutoff in Ry for the initial comparison." 9 80 "") || return 0
                rho=$(ui_input "QE charge cutoff" "Common charge-density cutoff in Ry for the initial comparison." 9 80 "") || return 0
                budget=$(ui_input "Training budget" "Maximum active single-core hours for the search." 9 80 "") || return 0
                args+=(--auto --families "$family" --ecutwfc "$wave" --ecutrho "$rho" --budget-core-hours "$budget" --qualify-top 3)
                if [[ "$action" = auto-expert-* ]]; then
                    engines=$(ui_input "Engine list" "Comma-separated generator IDs, or blank to use the protocol." 10 80 "") || return 0
                    [ -z "$engines" ] || args+=(--engines "$engines")
                    strategy=$(ui_menu "Search strategy" "Choose how to spend the training budget." 15 5 \
                        protocol "Use the protocol or its default" bayesian "Bayesian" adaptive "Adaptive" \
                        uniform "Uniform" random "Seeded random") || return 0
                    [ "$strategy" = protocol ] || args+=(--search-strategy "$strategy")
                    scales=$(ui_input "Radius scales" "Comma-separated scales, stock for no default sweep, or blank for the protocol." 10 80 "") || return 0
                    if [ "$scales" = stock ]; then args+=(--radius-scales ""); elif [ -n "$scales" ]; then args+=(--radius-scales "$scales"); fi
                    limit=$(ui_input "Trial limit" "Maximum number of candidates. Blank uses the protocol." 10 80 "") || return 0
                    [ -z "$limit" ] || args+=(--max-trials "$limit")
                    fixed=$(ui_input "Fixed native controls" "Space-separated assignments, e.g. oncvpsp:qcut.s=5.12. Blank keeps the protocol." 11 80 "") || return 0
                    read -r -a controls <<< "$fixed"
                    for control in "${controls[@]}"; do args+=(--fixed-native "$control"); done
                    varied=$(ui_input "Native search grid" "Space-separated axes, e.g. oncvpsp:qcut.p=5.0,5.4. Blank keeps the protocol." 11 80 "") || return 0
                    read -r -a controls <<< "$varied"
                    for control in "${controls[@]}"; do args+=(--vary-native "$control"); done
                    selection=$(ui_menu "Selection objective" "Rank feasible candidates:" 14 4 \
                        protocol "Use the protocol or default" accuracy "Accuracy (lowest error)" \
                        pareto "Accuracy-cost Pareto tradeoff" cost "Cost (lowest wall time)") || return 0
                    [ "$selection" = protocol ] || args+=(--selection "$selection")
                fi
                if [[ ${strategy:-} != uniform && ${strategy:-} != random ]] && ui_yesno "Parameter transfer" "Share mapped controls between compatible generators when benchmarks show a resolved gain? Requires convergence checks and fixed valence." 12 76; then
                    args+=(--transfer-native)
                fi
            fi
            if [[ "$action" = *plan ]]; then
                args+=(--plan)
            else
                pw=$(ui_input "Quantum ESPRESSO" "Optional path to pw.x. Leave blank to use your local configuration." 10 80 "") || return 0
                [ -z "$pw" ] || args+=(--pw "$pw")
            fi
            ;;
        status|resume) args+=("--$action") ;;
        extend)
            limit=$(ui_input "Additional trials" "Enter the number of trials to add, or leave blank." 9 75 "") || return 0
            budget=$(ui_input "Additional hours" "Enter training wall hours to add, or leave blank." 9 75 "") || return 0
            [ -n "${limit}${budget}" ] || return 0
            args+=(--resume)
            [ -z "$limit" ] || args+=(--extend-trials "$limit")
            [ -z "$budget" ] || args+=(--extend-hours "$budget")
            ;;
        *) return 0 ;;
    esac
    dir=$(ui_input "Design project" "Enter the project directory. A plan and a new run each need a new or empty directory." 11 80 "") || return 0
    [ -n "$dir" ] || return 0
    clear
    "$PF_ROOT/pseudoforge" design "${args[@]}" -o "$dir"
    ui_pause
}

# The doctor panel: the same records the CLI and the JSON endpoint use.
tui_doctor_panel() {
    local recs text tmp rows cols
    recs=$(doctor_checks)
    text=$(doctor_render_tui "$recs")
    IFS=$'\t' read -r rows cols < <(doctor_tui_size "$text")
    tmp=$(mktemp); printf '%s\n' "$text" > "$tmp"
    ui_text "This machine" "$tmp" "$(ui_fit_h $((rows + 8)))" "$(ui_fit_w $((cols + 8)))"
    rm -f "$tmp"
}

tui_tools() {
    local tchoice
    while : ; do
        UI_OK_LABEL=Select UI_CANCEL_LABEL=Back
        tchoice=$(ui_menu "PseudoForge Tools" \
"\nAdvisory, diagnostic and store exploration tools.\n" \
            20 12 \
            advise        "Which pseudopotential for my calculation?" \
            compare       "Diff two pseudopotentials across all dimensions" \
            cutoff        "Recommended kinetic-energy cutoff for an element" \
            build-command "Turn physics choices into exact CLI invocation" \
            provenance    "Where did a file come from?" \
            element       "What exists for element X?" \
            coverage      "What's available, what's not" \
            recent        "Recently added files" \
            capabilities  "What this installation can and cannot do") || return 0

        case $tchoice in
            advise)        tui_advise ;;
            compare)       tui_compare ;;
            cutoff)        tui_cutoff ;;
            build-command) tui_build_command ;;
            provenance)    tui_provenance ;;
            element)      tui_element ;;
            coverage)     tui_coverage ;;
            recent)       tui_recent ;;
            capabilities) tui_capabilities ;;
        esac
    done
}

tui_advise() {
    local el calc
    el=$(ui_input "Advisory System" \
        "Element symbol (e.g. Fe, Si, Cu):" 10 50 "Fe") || return 0
    [ -n "$el" ] || return 0

    local items=()
    local cid clbl crest
    while IFS=$'\t' read -r cid clbl crest; do
        case $cid in ''|\#*|id) continue ;; esac
        items+=("$cid" "$clbl")
    done < "$PF_DATA/advice/calculations.tsv"

    UI_OK_LABEL=Select UI_CANCEL_LABEL=Back
    calc=$(ui_menu "Calculation Type" \
        "Select the primary calculation you intend to run:" 20 70 "${items[@]}") || return 0

    local out err_tmp
    err_tmp=$(mktemp)
    local ok_advise=0
    if advise_for "$el" "$calc" 2>"$err_tmp"; then
        out=$(advise_render_human)
        ok_advise=1
    else
        out=$(sed -E $'s/\033\\[[0-9;]*[a-zA-Z]//g' "$err_tmp")
        [ -n "$out" ] || out="Could not compute advisory recommendations for $el + $calc."
    fi
    rm -f "$err_tmp"

    ui_msg "Advisory: $el ($calc)" "$out" 24 78

    if [ "$ok_advise" -eq 1 ] && [ "${ADV_OUT_COUNT:-0}" -gt 0 ]; then
        local top_cmd="${ADV_OUT_CLI[0]}"
        UI_OK_LABEL=Select UI_CANCEL_LABEL=Back
        local choice
        choice=$(ui_menu "Recommendation Action" \
            "What would you like to do with the top recommendation?" 16 65 \
            run "Run the recommended command now" \
            recipe "Save it as a recipe" \
            copy "Show the command to copy" \
            "done" "Done") || return 0

        case $choice in
            run)
                local -a rargs=()
                read -r -a rargs <<< "${top_cmd#pseudoforge generate}"
                spec_init
                CLI_ELEMENTS=""
                cli_parse "${rargs[@]}"
                clear
                cmd_generate
                ui_pause
                ;;
            recipe)
                local -a rargs=()
                read -r -a rargs <<< "${top_cmd#pseudoforge generate}"
                spec_init
                CLI_ELEMENTS=""
                cli_parse "${rargs[@]}"
                local rname
                rname=$(ui_input "Save Recipe" "Name for this recipe:" 10 50 "${el,,}-${calc:-recipe}") || return 0
                [ -n "$rname" ] || return 0
                if ! rcp_name_ok "$rname"; then
                    ui_msg "Save failed" "Recipe names become file names.\n\nUse letters, digits, dot, dash and underscore." 10 60
                    return 0
                fi
                local rf
                rf=$(rcp_save "$rname" "Recommended for $el ($calc)")
                local rc=$?
                if [ "$rc" -eq 0 ]; then
                    ui_msg "Saved" "$rf\n\nReload it with:\n  pseudoforge generate --recipe $rname" 11 70
                else
                    ui_msg "Save failed" "Could not write the recipe." 8 60
                fi
                ;;
            copy)
                ui_msg "Recommended Command" "$top_cmd\n\nSelect it with the mouse, or copy from above." 12 76
                ;;
            done)
                return 0
                ;;
        esac
    fi
}

tui_compare() {
    local a b
    a=$(ui_input "Compare Pseudopotentials" \
        "First file ID or path (UPF):" 10 70 "") || return 0
    [ -n "$a" ] || return 0
    b=$(ui_input "Compare Pseudopotentials" \
        "Second file ID or path (UPF):" 10 70 "") || return 0
    [ -n "$b" ] || return 0

    local tmp; tmp=$(mktemp)
    if compare_for "$a" "$b"; then
        compare_render_human > "$tmp"
        ui_text "Comparison: $(basename "$a") vs $(basename "$b")" "$tmp" 24 78
    else
        ui_msg "Comparison Error" "Could not resolve one or both files: '$a', '$b'" 14 70
    fi
    rm -f "$tmp"
}

tui_cutoff() {
    local el acc xc
    el=$(ui_input "Cutoff Finder" \
        "Element symbol (e.g. Fe, Si, Cu):" 10 50 "Fe") || return 0
    [ -n "$el" ] || return 0

    UI_OK_LABEL=Select UI_CANCEL_LABEL=Back
    acc=$(ui_menu "Accuracy Level" \
        "Choose accuracy target:" 12 50 \
        efficiency "Standard efficiency (faster, recommended for screening)" \
        precision  "Stringent precision (tighter convergence)") || return 0

    xc=$(ui_menu "Functional (XC)" \
        "Choose exchange-correlation functional:" 12 50 \
        PBE    "Perdew-Burke-Ernzerhof (standard)" \
        PBEsol "PBEsol (densely packed solids)") || return 0

    local out
    if cutoff_for "$el" "$acc" "$xc"; then
        out=$(cutoff_render_human)
    else
        out="No recommended cutoff found for element $el ($acc, $xc)."
    fi
    ui_msg "Cutoff: $el ($acc, $xc)" "$out" 16 65
}

tui_build_command() {
    local el fam xc rel
    el=$(ui_input "Build Command" \
        "Element symbol (e.g. Fe, Si, Cu):" 10 50 "Fe") || return 0
    [ -n "$el" ] || return 0

    UI_OK_LABEL=Select UI_CANCEL_LABEL=Back
    fam=$(ui_menu "Family" \
        "Pseudopotential family:" 12 50 \
        paw "PAW (Projector Augmented-Wave)" \
        nc  "NC (Norm-Conserving)" \
        us  "Ultrasoft") || return 0

    xc=$(ui_menu "Functional" \
        "Exchange-correlation functional:" 12 50 \
        pbe    "PBE (Perdew-Burke-Ernzerhof)" \
        pbesol "PBEsol (densely packed solids)" \
        pz     "Perdew-Zunger (LDA)") || return 0

    rel=$(ui_menu "Relativity" \
        "Relativistic treatment:" 12 50 \
        scalar "Scalar relativistic" \
        full   "Fully relativistic (spin-orbit)") || return 0

    local args=("-e" "$el" "-t" "$fam" "-x" "$xc" "-r" "$rel")
    if build_command_for "${args[@]}"; then
        ui_msg "Exact Command Line" "\nRun on your machine:\n\n  $BUILD_CMD\n" 14 75
    else
        ui_msg "Incompatible Choices" "\n$BUILD_REFUSAL\n" 14 75
    fi
}

tui_provenance() {
    local id
    id=$(ui_input "Provenance" \
        "File id (e.g. Si.pbe-n-oncv.UPF):" 10 70 "") || return 0
    [ -n "$id" ] || return 0
    local out
    if provenance_for "$id"; then
        out=$(provenance_render_human)
    else
        out="No native file or provenance found for: $id"
    fi
    ui_msg "Provenance: $id" "$out" 24 78
}

tui_element() {
    local sym
    sym=$(ui_input "Element" \
        "Element symbol (e.g. Si, Fe):" 10 70 "Si") || return 0
    [ -n "$sym" ] || return 0
    local out
    if element_summary_for "$sym"; then
        out=$(element_render_human)
    else
        out="No data found for element: $sym"
    fi
    ui_msg "Element: $sym" "$out" 24 78
}

tui_coverage() {
    local filter
    filter=$(ui_input "Coverage Matrix" \
        "Optional filter (profile or element, leave blank for default):" 10 70 "") || return 0
    local p="" e=""
    if [ -n "$filter" ]; then
        case "$filter" in
            psl-high|pseudodojo|gbrv|sssp|atompaw|sg15|cp2k-gth) p=$filter ;;
            *) e=$filter ;;
        esac
    fi
    local tmp; tmp=$(mktemp)
    if coverage_matrix "$p" "$e"; then
        coverage_render_human > "$tmp"
    else
        printf 'Could not compute coverage matrix.\n' > "$tmp"
    fi
    ui_text "Coverage Matrix" "$tmp" 24 78
    rm -f "$tmp"
}

tui_recent() {
    local count
    count=$(ui_input "Recent Files" \
        "Number of recent files to show (default: 10):" 10 50 "10") || return 0
    count=${count:-10}
    local tmp; tmp=$(mktemp)
    if recent_files "$count"; then
        recent_render_human "$count" > "$tmp"
    else
        printf 'Could not retrieve recent files.\n' > "$tmp"
    fi
    ui_text "Recent Files" "$tmp" 24 78
    rm -f "$tmp"
}

tui_capabilities() {
    local tmp; tmp=$(mktemp)
    if capabilities_for; then
        capabilities_render_human > "$tmp"
    else
        printf 'Could not load capabilities.\n' > "$tmp"
    fi
    ui_text "PseudoForge Capabilities" "$tmp" 24 78
    rm -f "$tmp"
}

# ---------------------------------------------------------------------------
# tui_repair -- interactive defect detection and repair
# Flow: select project -> detect defects -> choose strategy -> dry-run -> apply
# Back-navigation preserves project selection but clears strategy selection.
# ---------------------------------------------------------------------------
tui_repair() {
    if ! type cmd_repair >/dev/null 2>&1; then
        . "$PF_LIB/repair.sh" || { ui_msg "Error" "Could not load repair module." 8 50; return 1; }
    fi
    tax_load

    local proj=""
    while : ; do
        # 1. Project selection: if not set, prompt user
        if [ -z "$proj" ]; then
            local items=()
            local d
            if [ -d "$OUTPUT_BASE_DIR" ]; then
                for d in "$OUTPUT_BASE_DIR"/*/; do
                    [ -d "$d" ] || continue
                    [ -f "$d/state.tsv" ] || [ -f "$d/manifest" ] || [ -f "$d/reports/summary.json" ] || continue
                    local pdir="${d%/}"
                    local psum
                    psum=$(basename "$pdir")
                    if [ -f "$d/state.tsv" ]; then
                        psum="$psum ($(awk -F'\t' '!/^#/&&NF{n++} END{printf "%d elements", n+0}' "$d/state.tsv"))"
                    fi
                    items+=("$pdir" "$psum")
                done
            fi

            UI_OK_LABEL=Select UI_CANCEL_LABEL=Back
            if [ ${#items[@]} -gt 0 ]; then
                items=("custom" "Enter custom project directory path..." "${items[@]}")
                proj=$(ui_menu "Select Project to Repair" \
                    "Choose an existing project to inspect for known defects:" 22 76 "${items[@]}") || return 0
                if [ "$proj" = "custom" ]; then
                    proj=$(ui_input "Project Directory" "Path to PseudoForge project:" 9 70 "$OUTPUT_BASE_DIR") || { proj=""; continue; }
                fi
            else
                proj=$(ui_input "Project Directory" "Enter path to PseudoForge project directory:" 9 70 "$OUTPUT_BASE_DIR") || return 0
            fi
            [ -n "$proj" ] || return 0
        fi

        [ -d "$proj" ] || {
            ui_msg "Directory Not Found" "Project directory does not exist:\n\n$proj" 10 70
            proj=""
            continue
        }

        local eng did
        local -a detected=()
        eng=$(repair_engine "$proj")
        mapfile -t detected < <(repair_detect "$proj" "$eng")

        if [ ${#detected[@]} -eq 0 ]; then
            ui_msg "Defect Detection" "No defects detected in project:\n$proj\n\nA repair requires a matching source diagnostic." 12 70
            proj=""
            continue
        fi

        # Defect selection menu
        local d_items=()
        for did in "${detected[@]}"; do
            d_items+=("$did" "${TAX_CLASS[$did]} (${TAX_ENGINE[$did]})")
        done

        UI_OK_LABEL=Select UI_CANCEL_LABEL=Back
        local sel_defect
        sel_defect=$(ui_menu "Detected Defects" \
            "The following defect(s) were found in $(basename "$proj"). Select one to repair:" \
            20 76 "${d_items[@]}") || {
            # User pressed Back: clear project selection to go back to project selector
            proj=""
            continue
        }
        [ -n "$sel_defect" ] || { proj=""; continue; }

        # 3. Strategy selection loop
        # Back-navigation preserves project selection but clears strategy selection
        while : ; do
            local strat_items=()
            if repair_available "$sel_defect" single_engine_repair; then
                strat_items+=("single_engine_repair" "Single-engine: ${TAX_PARAMS[$sel_defect]}")
            fi
            if repair_available "$sel_defect" cross_engine_repair; then
                strat_items+=("cross_engine_repair" "Cross-engine: ${TAX_CROSS_STRAT[$sel_defect]} (donor: ${TAX_CROSS_SOURCE[$sel_defect]})")
            fi

            if [ "${#strat_items[@]}" -eq 0 ]; then
                ui_msg "Diagnostic Only" "No automated fix is implemented for $sel_defect." 9 68
                break
            fi
            UI_OK_LABEL=Select UI_CANCEL_LABEL=Back
            local chosen_strat
            chosen_strat=$(ui_menu "Repair Strategy: $sel_defect" \
                "Select repair strategy to apply for $sel_defect:" \
                18 78 "${strat_items[@]}") || {
                # User pressed Back: breaks strategy loop, returns to defect selection, preserves proj!
                break
            }
            [ -n "$chosen_strat" ] || break

            # 4. Dry-run preview
            local donor=""
            if [ "$chosen_strat" = "cross_engine_repair" ]; then
                donor="${TAX_CROSS_SOURCE[$sel_defect]}"
            fi

            local preview_text
            preview_text=$(cmd_repair "$proj" --defect "$sel_defect" --strategy "$chosen_strat" ${donor:+--donor-engine "$donor"} --dry-run 2>&1)

            local tmp_prev; tmp_prev=$(mktemp)
            cat <<EOF > "$tmp_prev"
REPAIR PREVIEW (DRY-RUN)
========================
Project:    $proj
Defect ID:  $sel_defect
Strategy:   $chosen_strat
${donor:+Donor:      $donor
}
Details from Taxonomy:
  Engine:       ${TAX_ENGINE[$sel_defect]}
  Defect Class: ${TAX_CLASS[$sel_defect]}
  Detector:     ${TAX_DETECTOR[$sel_defect]} (${TAX_DETECTOR_LOC[$sel_defect]})
  Evidence:     ${TAX_EVIDENCE[$sel_defect]}

Dry-run Output:
$preview_text

Non-Destructive Execution Contract:
Original outputs in $proj are permanently preserved.
Repaired outputs will be written to:
  $proj/repair/$sel_defect/<attempt>/
The attempt is recorded in reports/repairs.json.
EOF
            UI_OK_LABEL="Apply Repair" UI_CANCEL_LABEL="Back"
            if ui_yesno "Dry-run Preview: $sel_defect" "$(cat "$tmp_prev")" 22 78; then
                rm -f "$tmp_prev"
                # 5. Apply
                local apply_out
                if apply_out=$(cmd_repair "$proj" --defect "$sel_defect" --strategy "$chosen_strat" ${donor:+--donor-engine "$donor"} 2>&1); then
                    ui_msg "Repair Result" "$apply_out" 20 78
                else
                    ui_msg "Repair Unsuccessful" "$apply_out" 20 78
                fi
                # After apply, return to defect selection for this project
                break
            else
                rm -f "$tmp_prev"
                # User pressed Back from preview: preserves project selection, clears strategy selection
                continue
            fi
        done
    done
}
