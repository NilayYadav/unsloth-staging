#!/usr/bin/env bash
set -euo pipefail
cd /root
data=/root/marco-20582
mkdir -p "$data"
repo=https://github.com/unslothai/unsloth.git
fork=https://github.com/NilayYadav/unsloth-staging.git
before=e6903c7563a66f117e567be095ab6eb53fc5fcbc
after=9ba2afa91c7eff3411022ae4dd66652b9e8c1c43
model="$data/Marco-DeepResearch-8B-Q4_K_M.gguf"
apt-get update -qq
DEBIAN_FRONTEND=noninteractive apt-get install -y -qq --no-install-recommends ca-certificates curl git unzip xz-utils lsof
for side in before after; do
    git init -q "$data/$side"
    if [[ $side == before ]]; then
        git -C "$data/$side" fetch -q --depth=1 "$repo" "$before"
    else
        git -C "$data/$side" fetch -q --depth=1 "$fork" "$after"
    fi
    git -C "$data/$side" checkout -q --detach FETCH_HEAD
done
curl -fL --retry 3 --silent --show-error -o "$model" 'https://huggingface.co/ATH-MaaS/Marco-DeepResearch-8B-GGUF/resolve/b42b10c59ca50c07c40dbba975cd7d297a44f481/Marco-DeepResearch-8B-Q4_K_M.gguf'
echo "50fc14ffcf2bce4cf8ad0085adebe916dca677408aecaba9ee86756163a3268d  $model" | sha256sum -c
cd "$data/after"
UNSLOTH_SKIP_AUTOSTART=1 bash ./install.sh --local --no-torch
studio_python=/root/.unsloth/studio/unsloth_studio/bin/python
llama=$(find /root/.unsloth/llama.cpp -name llama-server -type f -perm -0100 -print -quit)
test -x "$studio_python"
test -n "$llama"
"$llama" --version
MARCO_TEST_CONTEXT_LENGTH=4096 "$studio_python" -u /root/marco_platform_probe.py --before "$data/before" --after "$data/after" --state "$data/results" --model "$model" --llama "$llama" --platform wsl2 --threads 4 --natural 0 --side after --finish-research
