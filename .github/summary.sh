#!/bin/bash
# summary.sh NAME FILE: puts what a job of test.yml said on the page of the run, and its failures at the top of that
set -euo pipefail
[ -s "$2" ] || echo "FAIL  $1: it has not begun" >"$2"
{ echo "### $1"; echo '```'; tail -c 60000 "$2"; echo '```'; } >>"$GITHUB_STEP_SUMMARY"
sed -n 's/^FAIL */::error title='"$1"'::/p' "$2" | head -10
