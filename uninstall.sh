#!/usr/bin/env bash
# Remove the installed PseudoForge symlink (pass --purge to also delete user data).
set -euo pipefail
ROOT=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
exec "$ROOT/install.sh" --uninstall "$@"
