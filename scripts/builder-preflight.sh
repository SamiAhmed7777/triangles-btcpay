#!/usr/bin/env bash
# Disposable Linux amd64 runner. No registry push or Builder account access.
set -euo pipefail
cd "$(dirname "$0")/.."
# Optional private output for the native acceptance job only; never publish.
if (( $# > 1 )); then
    echo "Usage: $0 [NEW_ABSOLUTE_OUTPUT_DIRECTORY]" >&2
    exit 2
fi
output=${1:-}
if [[ -n "$output" ]]; then
    [[ "$output" = /* && ! -e "$output" ]] || { echo 'Use a new absolute output directory.' >&2; exit 2; }
fi
worker=5adb980bef898619f1f68cc3ece32868dd6e74e0
plugin=BTCPayServer.Plugins.Triangles
host=.upstream/btcpayserver
test "$(git -C "$host" rev-parse HEAD)" = 95bc38a49989f27b350713f3b170a581c71c7285
git diff --quiet HEAD --ignore-submodules=untracked ||
    { echo "Commit tracked changes in a disposable checkout first." >&2; exit 1; }
tmp=$(mktemp -d)
container=
cleanup() {
    if [[ -n "$container" ]]; then docker rm -fv "$container" >/dev/null || true; fi
    rm -rf -- "$tmp"
}
trap cleanup EXIT
git submodule status --recursive > "$tmp/modules"
if grep -q '^[^ ]' "$tmp/modules"; then
    echo 'Initialize all pinned submodules recursively.' >&2
    exit 1
fi

# Export only tracked inputs, excluding local credentials, caches and bin/obj.
export source_tree="$tmp/source"
mkdir -p "$source_tree" "$tmp/result"
umask 022
git checkout-index -a --prefix="$source_tree/"
git submodule foreach --recursive 'git checkout-index -a --prefix="$source_tree/$displaypath/"'
chmod -R a+rX "$source_tree"

git init -q "$tmp/worker"
git -C "$tmp/worker" fetch --depth=1 https://github.com/btcpayserver/btcpayserver-plugin-builder.git "$worker"
git -C "$tmp/worker" checkout -q --detach "$worker"
# Dockerfile.worker copies NuGet.Config and the entry scripts from PluginBuilder/.
docker build --platform linux/amd64 --iidfile "$tmp/image" \
    -f "$tmp/worker/Dockerfile.worker" "$tmp/worker/PluginBuilder"
image=$(cat "$tmp/image")
echo "Source $(git rev-parse HEAD), worker $worker, local image $image"
test "$(docker run --rm -e TMPDIR=/tmp --entrypoint dotnet "$image" --version)" = 10.0.400

# Use the default UID, entrypoint, private filesystem and NuGet caches.
container=$(docker create --cap-drop=ALL --security-opt=no-new-privileges \
    --mount "type=bind,src=$source_tree,dst=/source/repository,readonly" \
    -e "PLUGIN_DIR=native/$plugin" -e BUILD_CONFIG=Release "$image")
docker start -a "$container"
test "$(docker inspect -f '{{.State.ExitCode}}' "$container")" = 0
docker cp "$container:/build/publish" "$tmp/result/publish"
docker cp "$container:/out" "$tmp/result/out"
for project in BTCPayServer.Common BTCPayServer; do
    docker cp "$container:/build/repository/$host/$project/obj/project.assets.json" \
        "$tmp/result/$project.json"
done
python3 scripts/verify-builder.py "$tmp/result"

if [[ -n "$output" ]]; then
    # Copy only the already verified exact worker output. Record both source
    # and bytes; this is an unpublished build, not an official Builder release.
    revision=$(git rev-parse HEAD)
    mkdir -m 0700 -- "$output"
    install -m 0600 "$tmp/result/out/$plugin.btcpay" "$tmp/result/out/$plugin.btcpay.json" "$output/"
    (
        cd "$output"
        sha256sum "$plugin.btcpay" "$plugin.btcpay.json" > SHA256SUMS
        printf 'TRI source: %s\nWorker source: %s\nWorker image: %s\nHost source: %s\nUnpublished local Builder-worker candidate\n' \
            "$revision" "$worker" "$image" \
            95bc38a49989f27b350713f3b170a581c71c7285 > BUILD-INFO.txt
    )
fi
