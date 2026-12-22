#!/usr/bin/env bash
set -uo pipefail
mkdir -p ~/probe/models
cp /mnt/c/models/stories260K.gguf ~/probe/models/
ln -sfn /mnt/c/Windows ~/probe/winlink
export BASE_DIR=$HOME/arms/base HEAD_DIR=$HOME/arms/head WIN_USER_DIR="$2" RAG_EMBED_BACKEND=sentence-transformers
cat /proc/version
cd "$1/.github/probe25023" && ~/venv/bin/python probe_wsl.py
