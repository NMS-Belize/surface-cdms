#!/usr/bin/env bash
# Full repository entry point. Make owns step ordering, even when invoked
# directly inside installer/. Neither route publishes or modifies Git.
set -euo pipefail
root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
exec make -C "$root/installer" release
