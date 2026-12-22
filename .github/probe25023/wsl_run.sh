#!/usr/bin/env bash
set -uo pipefail
mkdir -p ~/probe /mnt/v; mountpoint -q /mnt/v || mount -t drvfs V: /mnt/v; mount | grep -E "/mnt/(c|v) "; cat /proc/version
export RAG_EMBED_BACKEND=sentence-transformers; cd "$1" && ~/venv/bin/python probe_fix.py
