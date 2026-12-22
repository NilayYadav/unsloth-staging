#!/usr/bin/env bash
# base = merge base, pr = PR head, fix = PR head + fix.patch (checked against the commit's tree)
set -euo pipefail
here=$1
for pair in base:425d11beab38668ddd5c1e82f0a35c620c6b4ea4 pr:1e4d3c9ea5e9a009f73fe31b5ff338220f60237f; do
  dir="$HOME/arms/${pair%%:*}"; git init -q "$dir"; git -C "$dir" config core.autocrlf false
  git -C "$dir" fetch -q --depth 1 https://github.com/unslothai/unsloth.git "${pair##*:}"; git -C "$dir" checkout -q FETCH_HEAD; git -C "$dir" log --oneline -1
done
cp -r "$HOME/arms/pr" "$HOME/arms/fix"; tr -d '\r' < "$here/fix.patch" > "$HOME/fix.patch"; git -C "$HOME/arms/fix" apply "$HOME/fix.patch"; git -C "$HOME/arms/fix" add -A
[ "$(git -C "$HOME/arms/fix" write-tree)" = "9b0d8ceb3fdb59281e5a4b314b5e55c054ad7263" ] && echo "fix arm tree matches 085a265d228f64977a9a61f89c63039a12a8b126"
