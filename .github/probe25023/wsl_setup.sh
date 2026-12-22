#!/usr/bin/env bash
set -euo pipefail
export DEBIAN_FRONTEND=noninteractive
apt-get update -qq
apt-get install -y -qq --no-install-recommends ca-certificates curl git python3 python3-venv >/dev/null
bash "$1/arms.sh" "$1"
ln -sfn ~/arms/pr ~/arms/head
python3 -m venv ~/venv
~/venv/bin/pip install -q uv
R=$HOME/arms/head/studio/backend/requirements
export VIRTUAL_ENV=$HOME/venv
~/venv/bin/uv pip install -q torch --index-url https://download.pytorch.org/whl/cpu
~/venv/bin/uv pip install -q -r "$R/studio.txt"
~/venv/bin/uv pip install -q --no-deps -r "$R/no-torch-runtime.txt"
~/venv/bin/uv pip install -q sentence-transformers
~/venv/bin/python -c "import torch, sentence_transformers, sqlite_vec; print('torch', torch.__version__)"
