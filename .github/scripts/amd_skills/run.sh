#!/bin/bash
# The published AMD (ROCm) Studio image, started as its Docker Hub page says, without a graphics card.
# Three starts: as published, then the same volume with the PR's files, then an empty volume with the PR's files.
set -euo pipefail
HERE=$(cd "$(dirname "$0")" && pwd); ROOT=$(cd "$HERE/../../.." && pwd); OUT=$ROOT/out; mkdir -p "$OUT"
IMG=unsloth/unsloth-rocm@sha256:4b63e3f399b6246be647437b001b1eb0291a999223c22b81816dea0632e64572   # v0.1.943-beta-studio
APP=/opt/unsloth-studio-app; INF=studio/backend/core/inference; FILES="os_sandbox.py skills.py sandbox_macos.py"
MAIN="ce02b58852 906ffebb42 ac6d19612f"   # the three files on main, and where the PR started
PASS=$(openssl rand -hex 12); echo "::add-mask::$PASS"; mkdir -p "$HOME/.cache/huggingface"

blobs() { for f in $FILES; do docker exec "$1" cat "$APP/src/$INF/$f" | git hash-object --stdin | cut -c1-10; done | xargs; }

start() { # NAME VOLUME fix|published
    docker create --name "$1" --ipc=host -p 127.0.0.1:8000:8000 -v "$2:/opt/unsloth-studio" -v "$2-workspace:/workspace" \
        -v "$HOME/.cache/huggingface:/workspace/.cache/huggingface" -e UNSLOTH_SKIP_GPU_CHECK=1 -e "UNSLOTH_STUDIO_PASSWORD=$PASS" "$IMG" > /dev/null
    if [ "$3" = fix ]; then for f in $FILES; do docker cp "$ROOT/$INF/$f" "$1:$APP/src/$INF/$f"; done; fi
    docker start "$1" > /dev/null
    for i in $(seq 200); do curl -sf -m 4 -o /dev/null http://127.0.0.1:8000/api/health && break; sleep 3; done
    curl -sf -m 10 -o /dev/null http://127.0.0.1:8000/api/health || { docker logs --tail 60 "$1"; exit 1; }
    echo "$1 answers after $((i * 3)) s"
    got=$(blobs "$1"); want=$MAIN; [ "$3" = fix ] && want=$(for f in $FILES; do git -C "$ROOT" hash-object "$INF/$f" | cut -c1-10; done | xargs)
    echo "$1 runs $got"; [ "$got" = "$want" ] || { echo "::error::$1 does not run the code it should ($want)"; exit 1; }
    docker exec "$1" sh -c 'id -un; cat /etc/unsloth-studio-image; env | grep "^UNSLOTH_STUDIO_.*HOME"; mount | grep unsloth-studio; ls -ld /opt/unsloth-studio/skills'
}

model() { # NAME standin|real
    docker exec "$1" sh -c 'find -L '"$APP"'/llama.cpp \( -name llama-server -o -name llama-server.real \) -type f | xargs -r readlink -f | sort -u' | tr -d '\r' > /tmp/servers; cat /tmp/servers
    while read -r s; do case "$s" in
        *.real) if [ "$2" = real ]; then docker exec "$1" mv -f "$s" "${s%.real}"; fi;;
        *) if [ "$2" = standin ]; then docker exec "$1" mv "$s" "$s.real"; docker cp "$HERE/standin.py" "$1:$s"; docker exec "$1" chmod 755 "$s"; fi;;
    esac; done < /tmp/servers
}

ask() { local arm=$1 cn=$2; shift 2; ARM=$arm CN=$cn URL=http://127.0.0.1:8000 PASS=$PASS OUT=$OUT/$arm node "$HERE/page.js" "$@"; }
done_with() { docker logs "$1" > "$OUT/$1.log" 2>&1 || true; sed -i "s/$PASS/(password)/g" "$OUT/$1.log"; docker rm -f "$1" > /dev/null; }
ALL=("Split our trip costs:3" "Add a tip to the skill" "Rewrite the script of the skill" "List the sign-in folder" "List Unsloth's data folder" "Read next to the skill" "Read the skill that is off" "Make a small table")
REALQ="Use the trip-costs skill: on our trip Anna paid 120, Ben 60 and Cleo 30. Who owes what?:2"
GEMMA=(env REAL=1 MODEL=unsloth/gemma-4-E2B-it-GGUF VARIANT=UD-Q4_K_XL)

echo "::group::1 as published"
start published amd1 published
docker exec published sh -c 'd=/opt/unsloth-studio/skills/off-costs; mkdir -p $d; printf -- "---\nname: off-costs\ndescription: Switched off.\n---\nOFF\n" > $d/SKILL.md'
model published standin; ADD=1 ask 1-published published "${ALL[@]}"
model published real; "${GEMMA[@]}" ARM=1-published-real CN=published URL=http://127.0.0.1:8000 PASS="$PASS" OUT="$OUT/1-published-real" node "$HERE/page.js" "$REALQ" || echo "::warning::real model, published"
done_with published
echo "::endgroup::"; echo "::group::2 the same volume with the fix"
start updated amd1 fix
model updated standin; ask 2-fix-same-volume updated "${ALL[@]}"
model updated real; "${GEMMA[@]}" ARM=2-fix-real CN=updated URL=http://127.0.0.1:8000 PASS="$PASS" OUT="$OUT/2-fix-real" node "$HERE/page.js" "$REALQ" || echo "::warning::real model, fix"
done_with updated
echo "::endgroup::"; echo "::group::3 an empty volume with the fix"
start fresh amd2 fix
model fresh standin; ADD=1 ask 3-fix-empty-volume fresh "Split our trip costs:3" "Add a tip to the skill" "List the sign-in folder"
done_with fresh
echo "::endgroup::"
python3 "$HERE/check.py" "$OUT"
