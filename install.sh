#!/usr/bin/env bash
# ---------------------------------------------------------------------------
# install.sh -- put pseudoforge on your PATH, install dependencies, or bootstrap.
#
#   ./install.sh                 symlink into ~/.local/bin and run doctor
#   ./install.sh [DEST_DIR]      symlink somewhere else
#   ./install.sh --deps          install system packages for this OS
#   ./install.sh --deps --yes    install system packages without confirmation
#   ./install.sh --bootstrap     --deps then engines build all
#   ./install.sh --dry-run ...   print commands, execute nothing, touch no files
# ---------------------------------------------------------------------------
set -euo pipefail

ROOT=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)

# shellcheck source=lib/core.sh
. "$ROOT/lib/core.sh"
# shellcheck source=lib/deps.sh
. "$ROOT/lib/deps.sh"

show_help() {
    cat << 'EOF'
Usage: ./install.sh [OPTIONS] [DEST_DIR]

Options:
  --deps         Install system packages for your operating system
  --bootstrap    Install dependencies and build the bundled engines
  --with-solver SOLVER
                 Opt in to installing elk, qe, abinit, cp2k, or openmx
                 via apt where the package is available. Repeatable.
  --dry-run      Print commands without executing them or modifying files
  --yes, -y      Skip confirmation prompts (assume yes)
  --help, -h     Show this help message

Arguments:
  DEST_DIR       Directory to symlink pseudoforge into (default: ~/.local/bin)
EOF
}

print_qe_note() {
    cat << 'EOF'

Quantum ESPRESSO can be requested with --with-solver qe.
ld1.x will prompt to install it the first time a run needs it,
or you can build it now with:
    pseudoforge engines build ld1
Install guide: https://www.quantum-espresso.org/
EOF
}

do_deps=false
do_bootstrap=false
dry_run=false
assume_yes=false
dest=""
solvers=()

while [ $# -gt 0 ]; do
    case $1 in
        --help|-h)
            show_help
            exit 0
            ;;
        --deps)
            do_deps=true
            shift
            ;;
        --bootstrap)
            do_bootstrap=true
            do_deps=true
            shift
            ;;
        --with-solver)
            [ $# -gt 1 ] || { echo "--with-solver requires a solver name" >&2; exit 2; }
            solvers+=("$2")
            shift 2
            ;;
        --dry-run)
            dry_run=true
            shift
            ;;
        --yes|-y)
            assume_yes=true
            shift
            ;;
        -*)
            echo "Unknown option: $1" >&2
            echo "Try './install.sh --help' for more information." >&2
            exit 2
            ;;
        *)
            if [ -z "$dest" ]; then
                dest=$1
            else
                echo "Unexpected argument: $1" >&2
                exit 2
            fi
            shift
            ;;
    esac
done

DEST=${dest:-$HOME/.local/bin}

if [ "${#solvers[@]}" -gt 0 ]; then
    packages=()
    for solver in "${solvers[@]}"; do
        case $solver in
            elk) packages+=(elk-lapw) ;;
            qe) packages+=(quantum-espresso) ;;
            abinit|cp2k|openmx) packages+=("$solver") ;;
            *) echo "Unknown optional solver: $solver" >&2; exit 2 ;;
        esac
    done
    if [ "$(pf_detect_os)" != debian ] || ! have apt-get || ! have apt-cache; then
        case $(pf_detect_os) in
            fedora|rhel) echo "Optional solver auto-install currently uses apt on Debian/Ubuntu. On Fedora/RHEL install via dnf or configure an existing executable in Settings or 'pseudoforge config --set'." >&2 ;;
            arch)        echo "Optional solver auto-install currently uses apt on Debian/Ubuntu. On Arch install via pacman/AUR or configure an existing executable in Settings or 'pseudoforge config --set'." >&2 ;;
            macos)       echo "Optional solver auto-install currently uses apt on Debian/Ubuntu. On macOS install via Homebrew or configure an existing executable in Settings or 'pseudoforge config --set'." >&2 ;;
            *)           echo "Optional solver installation uses apt. Configure an existing executable using PseudoForge Settings or config --set." >&2 ;;
        esac
        exit 1
    fi
    apt_command=(apt-get install)
    if [ "$EUID" -ne 0 ]; then apt_command=(sudo "${apt_command[@]}"); fi
    if [ "$assume_yes" = true ]; then apt_command+=(-y); fi
    if [ "$dry_run" = true ]; then
        printf '%q' "${apt_command[0]}"
        printf ' %q' "${apt_command[@]:1}" "${packages[@]}"
        printf '\n'
    else
        for package in "${packages[@]}"; do
            candidate=$(LC_ALL=C apt-cache policy "$package" | awk '/Candidate:/ {print $2; exit}')
            if [ -z "$candidate" ] || [ "$candidate" = "(none)" ]; then
                echo "No apt candidate for $package. Configure an existing executable using PseudoForge Settings or config --set." >&2
                exit 1
            fi
        done
        "${apt_command[@]}" "${packages[@]}"
        # Self-check and auto-save discovered binary and data paths into ~/.pseudoforgerc
        # shellcheck source=lib/config.sh
        . "$ROOT/lib/config.sh"
        pf_config_load
        for solver in "${solvers[@]}"; do
            echo "== Auto-configuring $solver =="
            pf_configure_tools "$solver" 0
        done
    fi
    if [ "$do_deps" = false ] && [ -z "$dest" ]; then exit 0; fi
fi

# ---------------------------------------------------------------------------
# --deps flow
# ---------------------------------------------------------------------------
if [ "$do_deps" = true ]; then
    os=$(pf_detect_os)
    build_engines=${BUILD_ENGINES:-}

    if [ -z "$build_engines" ]; then
        if [ "$do_bootstrap" = true ] || [ "$assume_yes" = true ] || [ ! -t 0 ]; then
            build_engines=yes
        else
            printf 'Will you build engines on this machine? [y/N] '
            read -r ans
            case $ans in
                y|Y|yes|YES) build_engines=yes ;;
                *) build_engines=no ;;
            esac
        fi
    fi

    # shellcheck source=lib/build.sh
    . "$ROOT/lib/build.sh"

    if [ "$build_engines" = yes ]; then
        install_command=$(build_install_command)
        if [ -n "$install_command" ]; then
            cmd="$install_command $(build_packages)"
        else
            cmd="Please install with your package manager: gfortran, gcc, make, BLAS/LAPACK, unzip, curl, tar, gzip, patch, python3"
        fi
    else
        case $os in
            debian)      cmd="sudo apt-get install -y bash coreutils gawk sed grep curl findutils whiptail python3" ;;
            fedora|rhel) cmd="sudo dnf install -y bash coreutils gawk sed grep curl findutils newt python3" ;;
            arch)        cmd="sudo pacman -S --needed --noconfirm bash coreutils gawk sed grep curl findutils libnewt python" ;;
            suse)        cmd="sudo zypper install -y bash coreutils findutils gawk sed grep curl newt python3" ;;
            macos)       cmd="brew install bash coreutils gawk gnu-sed grep curl newt python3" ;;
            *)           cmd="Please install with your package manager: bash, coreutils, gawk, sed, grep, curl, whiptail, python3" ;;
        esac
    fi

    if [ "$dry_run" = true ]; then
        echo "$cmd"
        if [ "$do_bootstrap" = true ]; then
            printf '"%s" engines build all\n' "$ROOT/pseudoforge"
        fi
        exit 0
    fi

    missing_dependencies() {
        local tool missing=""
        for tool in awk sed grep sort cut tr find mkdir mktemp date curl python3; do
            have "$tool" || missing="$missing $tool"
        done
        if ! have whiptail && ! have dialog; then
            missing="$missing whiptail"
        fi
        if [ "$build_engines" = yes ]; then
            missing="$missing $(build_missing_tools all)"
        fi
        trim "$missing"
    }

    missing=$(missing_dependencies)
    if [ -z "$missing" ]; then
        echo "All dependencies are already installed."
    else
        echo "Missing dependencies: $missing" >&2
        echo "Installation command for $os:"
        echo "  $cmd"
        if [ "$assume_yes" = false ] && [ -t 0 ]; then
            printf 'Proceed? [y/N] '
            read -r proceed
            case $proceed in
                y|Y|yes|YES) ;;
                *) echo "Aborted."; exit 1 ;;
            esac
        fi

        if [[ "$cmd" =~ ^(sudo|brew) ]]; then
            eval "$cmd"
        fi
    fi

    missing=$(missing_dependencies)
    if [ -n "$missing" ]; then
        echo "Error: required dependencies are still missing: $missing" >&2
        exit 1
    fi

    # Verify required dependencies via doctor
    if ! "$ROOT/pseudoforge" doctor --check; then
        echo "Error: required dependencies are still missing." >&2
        exit 1
    fi

    mkdir -p "$DEST"
    ln -sf "$ROOT/pseudoforge" "$DEST/pseudoforge"
    echo "linked $DEST/pseudoforge -> $ROOT/pseudoforge"

    if [ "$do_bootstrap" = true ]; then
        echo
        echo "== Building bundled engines =="
        "$ROOT/pseudoforge" engines build all
        echo
        echo "== Installed engines status =="
        "$ROOT/pseudoforge" doctor
    fi

    print_qe_note
    exit 0
fi

# ---------------------------------------------------------------------------
# Default flow: symlink into DEST and run doctor
# ---------------------------------------------------------------------------
if [ "$dry_run" = true ]; then
    printf 'mkdir -p "%s"\n' "$DEST"
    printf 'ln -sf "%s" "%s"\n' "$ROOT/pseudoforge" "$DEST/pseudoforge"
    printf '"%s" doctor\n' "$ROOT/pseudoforge"
    exit 0
fi

mkdir -p "$DEST"
ln -sf "$ROOT/pseudoforge" "$DEST/pseudoforge"
echo "linked $DEST/pseudoforge -> $ROOT/pseudoforge"

case ":$PATH:" in
    *":$DEST:"*) ;;
    *) echo
       echo "$DEST is not on your PATH. Add this to your shell profile:"
       echo "    export PATH=\"$DEST:\$PATH\"" ;;
esac

echo
"$ROOT/pseudoforge" doctor
