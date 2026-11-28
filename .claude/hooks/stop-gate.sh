#!/usr/bin/env bash
# stop-gate.sh v1.0.0 — Claude Code Stop hook.
# If the working tree changed, Claude can't finish its turn while `mise run check` is red:
# exit 2 sends the failures back to Claude so it fixes them. Gives up after 3 tries per session
# (so a genuinely blocked task gets handed back to you instead of looping).
set -uo pipefail
input="$(cat)"
session="$(jq -r '.session_id // "unknown"' <<<"$input" 2>/dev/null || echo unknown)"
cd "${CLAUDE_PROJECT_DIR:-.}" || exit 0
command -v mise >/dev/null || exit 0

# nothing changed → nothing to verify
if git rev-parse --verify -q HEAD >/dev/null && git diff --quiet HEAD -- \
   && [[ -z "$(git ls-files --others --exclude-standard)" ]]; then
  exit 0
fi

counter="${TMPDIR:-/tmp}/claude-stop-gate-${session}"
tries=$(( $(cat "$counter" 2>/dev/null || echo 0) + 1 ))
echo "$tries" > "$counter"

mise run fmt >/dev/null 2>&1 || true
if out="$(mise run check 2>&1)"; then
  rm -f "$counter"
  exit 0
fi
if (( tries > 3 )); then
  rm -f "$counter"
  echo "stop-gate: checks still failing after 3 attempts — handing back to the human." >&2
  exit 0
fi
{
  echo "Quality gate failed (attempt $tries/3). The task is not done until \`mise run check\` passes."
  echo "Fix the code, not the rules: don't weaken lint/type/coverage settings or skip tests."
  echo "----"
  tail -80 <<<"$out"
} >&2
exit 2
