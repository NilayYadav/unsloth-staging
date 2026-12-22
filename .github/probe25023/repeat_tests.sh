#!/usr/bin/env bash
# The two tests that failed only in the PR arm of one Windows run, five times per arm.
set -uo pipefail
for arm in base head; do
  cd "$HOME/arms/$arm"; export PYTHONPATH="$PWD/studio/backend"
  for i in 1 2 3 4 5; do
    echo "REP $arm $i $(python -m pytest studio/backend/tests/test_openai_auto_switch.py -k 'test_idle_reload_keeps_the_launch_settings_it_was_loaded_with or test_swap_waits_until_concurrent_request_finishes_resolving' -q --tb=line -p no:cacheprovider --timeout 300 2>&1 | grep -E '[0-9]+ (passed|failed)' | tail -1)"
  done
done
echo REP_DONE
