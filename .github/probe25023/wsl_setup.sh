#!/usr/bin/env bash
set -euo pipefail
export DEBIAN_FRONTEND=noninteractive
apt-get update -qq
apt-get install -y -qq --no-install-recommends ca-certificates curl git python3 python3-venv >/dev/null
for pair in base:425d11beab38668ddd5c1e82f0a35c620c6b4ea4 head:1e4d3c9ea5e9a009f73fe31b5ff338220f60237f; do
  dir="$HOME/arms/${pair%%:*}"
  git init -q "$dir"
  git -C "$dir" fetch -q --depth 1 https://github.com/unslothai/unsloth.git "${pair##*:}"
  git -C "$dir" checkout -q FETCH_HEAD
  git -C "$dir" log --oneline -1
done
python3 -m venv ~/venv
~/venv/bin/pip install -q uv
R=$HOME/arms/head/studio/backend/requirements
export VIRTUAL_ENV=$HOME/venv
~/venv/bin/uv pip install -q torch --index-url https://download.pytorch.org/whl/cpu
~/venv/bin/uv pip install -q -r "$R/studio.txt"
~/venv/bin/uv pip install -q --no-deps -r "$R/no-torch-runtime.txt"
~/venv/bin/uv pip install -q sentence-transformers
~/venv/bin/python -c "import torch, sentence_transformers, sqlite_vec; print('torch', torch.__version__)"
