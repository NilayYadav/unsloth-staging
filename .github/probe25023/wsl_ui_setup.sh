#!/usr/bin/env bash
set -euo pipefail
apt-get install -y -qq --no-install-recommends libatomic1 >/dev/null
V=v22.20.0
cd ~ && curl -fsSL "https://nodejs.org/dist/$V/node-$V-linux-x64.tar.xz" -o node.tar.xz && tar xJf node.tar.xz && mv "node-$V-linux-x64" node
export PATH=$HOME/node/bin:$PATH NODE_OPTIONS=--max-old-space-size=6144
cd ~/arms/head/studio/frontend
npm ci --no-audit --no-fund --loglevel=error
npm run build 2>&1 | tail -5
cp -r dist ~/arms/base/studio/frontend/dist
export VIRTUAL_ENV=$HOME/venv
~/venv/bin/uv pip install -q playwright
~/venv/bin/playwright install --with-deps chromium >/dev/null 2>&1 || ~/venv/bin/playwright install --with-deps chromium
