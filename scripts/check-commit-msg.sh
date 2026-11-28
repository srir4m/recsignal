#!/usr/bin/env bash
# check-commit-msg.sh v1.0.0 — enforce Conventional Commits (https://www.conventionalcommits.org)
set -euo pipefail
msg="$(head -1 "$1")"
re='^(feat|fix|docs|style|refactor|perf|test|build|ci|chore|revert)(\([a-z0-9._/-]+\))?!?: .{1,72}$'
if [[ "$msg" =~ $re || "$msg" =~ ^(Merge|Revert|fixup!|squash!) ]]; then exit 0; fi
cat >&2 <<MSG
✗ commit message must look like:  type(scope): summary   (summary ≤ 72 chars)
  types: feat fix docs style refactor perf test build ci chore revert
  e.g.   feat(api): add /health endpoint
         fix: handle empty manifest
  got:   $msg
MSG
exit 1
