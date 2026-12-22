#!/usr/bin/env bash
set -uo pipefail
cp -r ~/arms/head/studio/frontend/dist ~/arms/fix/studio/frontend/dist
export BASE_DIR=$HOME/arms/base HEAD_DIR=$HOME/arms/fix SHOTS="$2/shots"; mkdir -p ~/probe
cd "$1" && ~/venv/bin/python ui_wsl.py
