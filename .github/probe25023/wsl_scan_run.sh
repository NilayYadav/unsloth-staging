#!/usr/bin/env bash
set -uo pipefail
mkdir -p ~/probe "/mnt/c/Program Files/ProbeApp/oldmodels/demo-model"
cp /mnt/c/models/stories260K.gguf "/mnt/c/Program Files/ProbeApp/oldmodels/demo-model/demo-model-Q8_0.gguf"
cp /mnt/c/models/stories260K.gguf "/mnt/c/Program Files/ProbeApp/oldmodels/loose.gguf"
export BASE_DIR=$HOME/arms/base HEAD_DIR=$HOME/arms/head OLD_FOLDER="/mnt/c/Program Files/ProbeApp/oldmodels"
cat /proc/version
cd "$1/.github/probe25023" && ~/venv/bin/python probe_scan.py
