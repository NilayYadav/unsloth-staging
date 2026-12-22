#!/usr/bin/env bash
set -uo pipefail
mkdir -p ~/probe
export BASE_DIR=$HOME/arms/base RAG_EMBED_BACKEND=sentence-transformers
cat /proc/version
apt-get install -y -qq --no-install-recommends patch >/dev/null
cp -r ~/arms/head ~/arms/fix && (cd ~/arms/fix && patch -p1 < "$1/.github/probe25023/suggested.patch")
cd "$1/.github/probe25023"
for label in pr fix; do
  echo "=== $label"; rm -rf ~/probe/home-docs*
  dir=$HOME/arms/head; [ $label = fix ] && dir=$HOME/arms/fix
  HEAD_DIR=$dir PROBE_LABEL=$label ~/venv/bin/python probe_docs.py
done
echo "=== scan"
HEAD_DIR=$HOME/arms/head ~/venv/bin/python probe_scan.py
echo ALL_PROBES_DONE
