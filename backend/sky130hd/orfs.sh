#!/usr/bin/env bash
# ORFS の Docker イメージの中でコマンドを走らせる。リポジトリを /work に載せ、build/ に書く。
#   backend/sky130hd/orfs.sh <command...>
# 中では PLATFORM_DIR, LIB, LEFS（tech LEF とセル LEF）が使える。
set -euo pipefail
IMAGE=${ORFS_IMAGE:-openroad/orfs:26Q4-192-g0b5664359}
ROOT=$(cd "$(dirname "$0")/../.." && pwd)
P=/OpenROAD-flow-scripts/flow/platforms/sky130hd
lib=$P/lib/sky130_fd_sc_hd__tt_025C_1v80.lib
mounts=()
if [[ -n ${ORFS_CORNER_LIB:-} ]]; then
    [[ -f $ORFS_CORNER_LIB ]] || { echo "Missing Liberty file: $ORFS_CORNER_LIB" >&2; exit 1; }
    lib=/corner.lib
    mounts+=(--volume "$ORFS_CORNER_LIB:$lib:ro")
fi
exec docker run --rm -u "$(id -u):$(id -g)" -v "$ROOT:/work" -w /work \
    -e PLATFORM_DIR=$P \
    "${mounts[@]}" -e LIB="$lib" \
    -e LEFS="$P/lef/sky130_fd_sc_hd.tlef $P/lef/sky130_fd_sc_hd_merged.lef" \
    ${ORFS_ENV:-} "$IMAGE" bash -c 'source /OpenROAD-flow-scripts/env.sh >/dev/null; "$@"' _ "$@"
