#!/usr/bin/env bash
# cron entrypoint -- SPEC.md section 8.
#
# Collectors fetch bytes and write them to the archive. They do not parse.
# Tier A sources have backfillable history, so this is a top-up rather than the
# critical path (SPEC.md section 10, M0 removed).
#
# Skeleton: no collector is implemented yet.
set -euo pipefail

echo "run_collectors.sh: not implemented" >&2
exit 1
