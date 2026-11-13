#!/usr/bin/env bash
# ORFS で合成〜配置配線を回す。結果は build/orfs/{results,logs,reports,objects}/sky130hd/<design>/base/
#   backend/sky130hd/run_orfs.sh <design> [make のターゲット...]   （既定は finish）
set -euo pipefail
D=${1:?design 名（backend/sky130hd/<design>/config.mk）}; shift
HERE=$(cd "$(dirname "$0")" && pwd)
ORFS_ENV="-e HOME=/tmp" exec "$HERE/orfs.sh" make -C /OpenROAD-flow-scripts/flow \
    DESIGN_CONFIG=/work/backend/sky130hd/$D/config.mk WORK_HOME=/work/build/orfs "${@:-finish}"
