#!/usr/bin/env bash
set -uo pipefail
export BASE_DIR=$HOME/arms/base HEAD_DIR=$HOME/arms/head SHOTS="$1/shots"
cat /proc/version
cd "$1/.github/probe25023" && ~/venv/bin/python ui_wsl.py
