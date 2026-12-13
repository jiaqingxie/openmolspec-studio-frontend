#!/usr/bin/env bash
# Reuse configured credentials in memory and keep the loopback preview isolated.
set -euo pipefail
[[ "${1:-}" == preview ]]
cd "$(dirname "$0")/.."
grep -qF -- "-m online_api.serve " .runtime/precision/start.sh
exec bash -s -- preview < <(sed 's/-m online_api.serve /-m online_api.silicon_research /' .runtime/precision/start.sh)
