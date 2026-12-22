#!/usr/bin/env bash
# ab_tests.sh <label> <pytest args...>: the same test files at the merge base and at the PR head, each with its own source.
set -uo pipefail
L=$1; shift
for arm in base head; do
  cd "$HOME/arms/$arm"
  export PYTHONPATH="$PWD/studio/backend"
  python -m pytest "$@" -q --tb=line -p no:cacheprovider --timeout 300 > "$HOME/$L-$arm.txt" 2>&1
  echo "AB $L $arm $(grep -E '[0-9]+ passed' "$HOME/$L-$arm.txt" | tail -1)"
  grep -E '^(FAILED|ERROR) ' "$HOME/$L-$arm.txt" | sed 's/ - .*//' | sort > "$HOME/$L-$arm.names"
  sed "s/^/AB $L $arm /" "$HOME/$L-$arm.names"
done
echo "AB $L ONLY_BASE:"; comm -23 "$HOME/$L-base.names" "$HOME/$L-head.names"
echo "AB $L ONLY_HEAD:"; comm -13 "$HOME/$L-base.names" "$HOME/$L-head.names"
echo "AB_DONE $L"
