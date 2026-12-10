#!/usr/bin/env bash
# Serialize NPU work across processes/agents.
# Usage:
#   tools/npu_lock.sh <command> [args...]
#   NPU_LOCK=/path/to/npu.lock tools/npu_lock.sh ./run_bench.sh
set -euo pipefail

lock="${NPU_LOCK:-/tmp/cann-npu.lock}"
mkdir -p "$(dirname "$lock")"
if ! command -v flock >/dev/null 2>&1; then
  echo "[npu_lock] flock not found; refusing to run without a lock" >&2
  exit 2
fi
# Keep the owned PID when the Worker re-execs; terminating an idle Worker must
# not leave a grandchild polling forever behind an exited flock parent.
exec flock --no-fork "$lock" "$@"
