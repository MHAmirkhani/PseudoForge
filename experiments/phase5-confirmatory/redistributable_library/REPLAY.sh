#!/usr/bin/env bash
set -euo pipefail
LIB_DIR="$(cd "$(dirname "$0")" && pwd)"
(cd "$LIB_DIR" && sha256sum -c SHA256SUMS)
REPO="${1:-$(cd "$LIB_DIR/../../.." && pwd)}"
WORK=$(mktemp -d)
trap 'rm -rf "$WORK"' EXIT
cd "$REPO"
./pseudoforge generate -e B -t paw -p psl-high --engine ld1 -x pbe -r scalar --params "$LIB_DIR/inputs/B_ld1_paw_ld1-paw-psl-high-stock_adaptive_no_transfer" --no-autofix -o "$WORK/B_ld1_paw_ld1-paw-psl-high-stock_adaptive_no_transfer"
./pseudoforge generate -e B -t nc -p pseudodojo --engine oncvpsp -x pbe -r scalar --params "$LIB_DIR/inputs/B_oncvpsp_nc_lib-pseudodojo-matched_published_library" --no-autofix -o "$WORK/B_oncvpsp_nc_lib-pseudodojo-matched_published_library"
./pseudoforge generate -e B -t paw -p psl-031 --engine ld1 -x pbe -r scalar --params "$LIB_DIR/inputs/B_ld1_paw_lib-psl031-paw-pubcut_published_library_pubcut" --no-autofix -o "$WORK/B_ld1_paw_lib-psl031-paw-pubcut_published_library_pubcut"
./pseudoforge generate -e B -t nc -p sg15 --engine oncvpsp -x pbe -r scalar --params "$LIB_DIR/inputs/B_oncvpsp_nc_oncvpsp-nc-sg15-rc88-nlcc-on_single_engine_bayesian" --no-autofix -o "$WORK/B_oncvpsp_nc_oncvpsp-nc-sg15-rc88-nlcc-on_single_engine_bayesian"
./pseudoforge generate -e Sr -t nc -p sg15 --engine oncvpsp -x pbe -r scalar --params "$LIB_DIR/inputs/Sr_oncvpsp_nc_oncvpsp-nc-sg15-stock_adaptive_no_transfer" --no-autofix -o "$WORK/Sr_oncvpsp_nc_oncvpsp-nc-sg15-stock_adaptive_no_transfer"
./pseudoforge generate -e Sr -t nc -p pseudodojo --engine oncvpsp -x pbe -r scalar --params "$LIB_DIR/inputs/Sr_oncvpsp_nc_lib-pseudodojo-matched_published_library" --no-autofix -o "$WORK/Sr_oncvpsp_nc_lib-pseudodojo-matched_published_library"
./pseudoforge generate -e Se -t nc -p sg15 --engine oncvpsp -x pbe -r scalar --params "$LIB_DIR/inputs/Se_oncvpsp_nc_oncvpsp-nc-sg15-stock_adaptive_no_transfer" --no-autofix -o "$WORK/Se_oncvpsp_nc_oncvpsp-nc-sg15-stock_adaptive_no_transfer"
./pseudoforge generate -e Se -t us -p psl-031 --engine ld1 -x pbe -r scalar --params "$LIB_DIR/inputs/Se_ld1_us_ld1-us-psl-031-stock_adaptive_no_transfer" --no-autofix -o "$WORK/Se_ld1_us_ld1-us-psl-031-stock_adaptive_no_transfer"
./pseudoforge generate -e Se -t paw -p psl-low --engine ld1 -x pbe -r scalar --params "$LIB_DIR/inputs/Se_ld1_paw_lib-psllow-paw-pubcut_published_library_pubcut" --no-autofix -o "$WORK/Se_ld1_paw_lib-psllow-paw-pubcut_published_library_pubcut"
./pseudoforge generate -e Ba -t nc -p sg15 --engine oncvpsp -x pbe -r scalar --params "$LIB_DIR/inputs/Ba_oncvpsp_nc_oncvpsp-nc-sg15-stock_adaptive_no_transfer" --no-autofix -o "$WORK/Ba_oncvpsp_nc_oncvpsp-nc-sg15-stock_adaptive_no_transfer"
echo "REPLAY_VERIFIED: all curated Phase 5 entries verified against SHA256SUMS and regenerated cleanly."
