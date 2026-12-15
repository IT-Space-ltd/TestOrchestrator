#!/usr/bin/env bash
# Run one command under the task system's hard memory budget.  The scope is
# intentionally fail-closed: without a working user cgroup we do not silently
# risk exceeding the user's 4 GiB limit.
set -euo pipefail

limit=${TO_MEMORY_LIMIT:-4G}
if [ "$#" -eq 0 ]; then
    echo "usage: $0 command [args...]" >&2
    exit 64
fi

# Nested invocations must not create a sibling systemd scope: that would
# escape the outer agent cgroup and defeat the user's total 4 GiB budget. The
# first scope exports TO_RUN_CAPPED_ACTIVE; descendants inherit the cgroup and
# therefore execute directly with the same serializing environment.
export CARGO_BUILD_JOBS=1
export CARGO_NET_CONCURRENCY=1
export MAKEFLAGS=-j1
export RAYON_NUM_THREADS=1
export TOKIO_WORKER_THREADS=1
export TO_MEMORY_LIMIT="$limit"
if [ "${TO_RUN_CAPPED_ACTIVE:-0}" = 1 ]; then
    exec "$@"
fi

if ! command -v systemd-run >/dev/null 2>&1; then
    echo "run-capped: systemd-run is required to enforce TO_MEMORY_LIMIT=$limit" >&2
    exit 97
fi
if ! systemd-run --user --scope --collect -p MemoryMax="$limit" /bin/true >/dev/null 2>&1; then
    echo "run-capped: user systemd scopes cannot enforce MemoryMax=$limit here" >&2
    exit 97
fi

# Build/test/runtime parallelism is deliberately serialized. These variables
# are exported above and the explicit TO_RUN_CAPPED_ACTIVE marker makes nested
# heavyweight commands remain in this same memory-limited cgroup.
unit_args=()
if [ -n "${TO_RUN_CAPPED_UNIT:-}" ]; then
    unit_args+=(--unit="$TO_RUN_CAPPED_UNIT")
fi
exec systemd-run --user --scope --collect --expand-environment=no \
    "${unit_args[@]}" -p MemoryMax="$limit" \
    env TO_RUN_CAPPED_ACTIVE=1 "$@"
