#!/bin/sh
# The reset request is forwarded to the shared startup path so the backup and shutdown order is
# maintained in one place.
# Compatibility entry point. Startup owns cleanup ordering and health checks.
set -eu
cd "$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd)"
exec sh ./start.sh --reset-execution-history
