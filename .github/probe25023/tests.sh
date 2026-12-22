#!/usr/bin/env bash
# the PR's test files plus every linked-folder test file, at the PR head and with the fix; compared by test name
set -uo pipefail
here=$1; bash "$here/arms.sh" "$here" || exit 1; python -m pip install -q uv; R="$HOME/arms/pr/studio/backend/requirements"
python -m uv pip install -q --system -r "$R/studio.txt" pytest'<9.2' pytest-asyncio pytest-timeout pytest-xdist httpx; python -m uv pip install -q --system --no-deps -r "$R/no-torch-runtime.txt"
for a in pr fix; do cd "$HOME/arms/$a/studio/backend"
  F=$(ls tests/test_rag_folder*.py tests/test_rag_linked*.py tests/test_folder_sync*.py tests/test_{account_integration_wiring,account_path_hardening,browse_denylist,comfy_scan_folders,diffusion_lora_scan_folders,launch_models_dir,linux_external_media_paths,openai_auto_switch,recursive_scan_folders,scan_folder_scan_budget,library_routes}.py)
  PYTHONPATH="$HOME/arms/$a" PYTHONUTF8=1 python -m pytest $F -q -rfE --tb=line -n 3 --timeout=300 > "$HOME/$a.log" 2>&1; tail -1 "$HOME/$a.log" | sed "s/^/RESULT $a: /"
  grep -E "^(FAILED|ERROR)" "$HOME/$a.log" | sed 's/ - .*//' | sort > "$HOME/$a.txt"; done
echo "NEW FAILURES WITH THE FIX:"; comm -13 "$HOME/pr.txt" "$HOME/fix.txt"; echo "END"; [ -z "$(comm -13 "$HOME/pr.txt" "$HOME/fix.txt")" ] && echo TESTS_OK
