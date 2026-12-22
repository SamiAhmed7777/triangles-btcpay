#!/usr/bin/env bash
set -Eeuo pipefail
umask 077
here=$(cd "$(dirname "$0")" && pwd)
upstream=$(cd "$1" && pwd)
lab=$(cd "$2" && pwd)
directory=$(mktemp -d)
project="tri-generated-$(openssl rand -hex 5)"
image="$project-daemon:local"
registry_image=${TRI_REVIEWED_REGISTRY_IMAGE:-}
if [[ -n "$registry_image" ]]; then
    [[ "$registry_image" =~ ^ghcr\.io/samiahmed7777/triangles-btcpay/trianglesd@sha256:[0-9a-f]{64}$ && "$registry_image" != *@sha256:"$(printf '0%.0s' {1..64})" ]] || exit 2
    image=$registry_image
fi
expected_version=0.2.2
compose=(docker compose -p "$project" -f "$directory/compose.json")
cleanup() {
    rc=$?
    trap - EXIT
    if test -s "$directory/compose.json"; then
        # Do not print an entire rendered configuration or service environment.
        if ((rc)); then "${compose[@]}" ps >&2 || true; fi
        "${compose[@]}" down --volumes --remove-orphans || true
    fi
    if [[ -z "$registry_image" ]]; then docker image rm "$image" >/dev/null 2>&1 || true; fi
    sudo rm -rf -- "$directory"
    exit "$rc"
}
trap cleanup EXIT
export BTCPAY_TRI_DAEMON_IMAGE="${registry_image:-example.invalid/triangles@sha256:$(printf '0%.0s' {1..64})}"
export BTCPAY_TRI_DAEMON_PASSWORD
BTCPAY_TRI_DAEMON_PASSWORD=$(openssl rand -hex 32)
openssl rand -hex 32 > "$directory/pg-password"
export NBITCOIN_NETWORK=mainnet BTCPAYGEN_CRYPTO1=tri BTCPAYGEN_CRYPTO2=""
export BTCPAYGEN_REVERSEPROXY=none BTCPAYGEN_LIGHTNING=none
export BTCPAYGEN_ADDITIONAL_FRAGMENTS="" BTCPAYGEN_EXCLUDE_FRAGMENTS="btcpay-host"
# The emitted fragment's mainnet-only selection is exercised using disposable
# genesis data on two internal networks, never external mainnet peers or funds.
mkdir -p "$upstream/Generated"
(
    cd "$upstream/docker-compose-generator"
    BTCPAYGEN_SUBNAME=tri-generated-runtime dotnet run --project src/docker-compose-generator.csproj \
      --configuration Release --no-launch-profile -p:TargetFrameworkOverride=net8.0
)
generated="$upstream/Generated/docker-compose.tri-generated-runtime.yml"
docker compose -f "$generated" config --format json > "$directory/rendered.json"
mkdir "$directory/plugins" "$directory/client"
# Reuse cumulative checkout acceptance. Only change the test-only API URL
# to match the real upstream host service name/port.
sed 's|http://btcpay:8080/|http://btcpayserver:49392/|g' "$lab/docker/acceptance.py" > "$directory/acceptance.py"
chmod 644 "$directory/acceptance.py"
python3 "$here/prepare-runtime-lab.py" "$directory/rendered.json" "$directory/compose.json" \
    "$image" "$directory" "$directory/pg-password" ${registry_image:+"$registry_image"}
# Pull/download/build before creating the fully internal disposable runtime.
host_image=$(jq -r '.services.btcpayserver.image' "$directory/compose.json")
if [[ -n "$registry_image" ]]; then
    docker pull "$registry_image"
    docker image inspect "$registry_image" --format '{{json .RepoDigests}}' | jq -e --arg ref "$registry_image" 'index($ref) != null' > /dev/null
else
    docker build -t "$image" "$lab/docker"
fi
expected_image_id=$(docker image inspect "$image" --format '{{.Id}}')
echo "Runtime daemon reference: $image; image ID: $expected_image_id"
docker image inspect "$image" --format '{{index .Config.Labels "org.opencontainers.image.revision"}}' | grep -Fx dd4e10fc6dd3c60dd7f25d9ca3b0ef451b4b078c
docker run --rm --network none --entrypoint sh "$image" -ec 'cd /opt/tri && sha256sum -c provenance/binaries.sha256 && cat provenance/classic-commit.txt provenance/rocksdb-commit.txt'
docker pull "$host_image"
docker pull postgres:16-alpine
docker pull python:3.12-alpine
id=BTCPayServer.Plugins.Triangles
if [[ -n "${BUILDER_BUILD:-}${BUILDER_VERSION:-}${BUILDER_SHA256:-}" ]]; then
    expected_version=$BUILDER_VERSION
    bash "$lab/docker/download-reviewed-builder-package.sh" "$BUILDER_BUILD" "$BUILDER_VERSION" "$BUILDER_SHA256" "$directory/$id.btcpay"
else
    if [[ -n "$registry_image" ]]; then
        echo "Registry acceptance requires the exact reviewed newer Builder package" >&2
        exit 2
    fi
    curl -fsSL --retry 3 -o "$directory/$id.btcpay" "https://btcpaypluginbuilder.blob.core.windows.net/artifacts/cryptographic-triangles/2/$id.btcpay"
    printf '%s  %s\n' 5ba9073710e17eae3d5ea9daa4aa9bbe7389b60175f17d7efcc004a8b8f293c6 "$directory/$id.btcpay" | sha256sum -c -
fi
unzip -tq "$directory/$id.btcpay"
unzip -p "$directory/$id.btcpay" "$id.dll" > "$directory/expected.dll"
test -s "$directory/expected.dll"
sudo cp "$directory/$id.btcpay" "$directory/plugins/"
printf 'install:%s\n' "$id" | sudo tee "$directory/plugins/commands" >/dev/null
cli() {
    "${compose[@]}" exec -T trianglesd triangles-cli -datadir=/data -conf=/tmp/btcpay-tri.conf \
        -rpcconnect=172.30.93.2 -rpcport=19112 "$@"
}
isolation() {
    test "$(docker inspect --format '{{.Image}}' "$("${compose[@]}" ps --status running -q trianglesd)")" = "$expected_image_id"
    for network in default tri_rpc; do
        test "$(docker network inspect "$project"_$network --format '{{.Internal}}')" = true
    done
    cli getblockchaininfo | python3 -c 'import json,sys; d=json.load(sys.stdin); assert d["connections"]==0 and d["blocks"]==0'
    cli getpeerinfo | python3 -c 'import json,sys; assert json.load(sys.stdin)==[]'
    "${compose[@]}" exec -T trianglesd sh -ec 'test "$(id -u)" = 10001 && test "$(stat -c "%u:%g:%a" /tmp/btcpay-tri.conf)" = 10001:10001:600'
}
verify_package() {
    for i in {1..90}; do
        if "${compose[@]}" logs --no-color btcpayserver 2>&1 | grep -E "Running plugin BTCPayServer[.]Plugins[.]Triangles - ${expected_version//./[.]}([[:space:]]|$)" >/dev/null && \
            "${compose[@]}" exec -T btcpayserver test -s "/plugins/$id/$id.dll"; then break; fi
        sleep 2
    done
    "${compose[@]}" logs --no-color btcpayserver | grep -E "Running plugin BTCPayServer[.]Plugins[.]Triangles - ${expected_version//./[.]}([[:space:]]|$)"
    "${compose[@]}" exec -T btcpayserver cat "/plugins/$id/$id.dll" > "$directory/installed.dll"
    cmp "$directory/expected.dll" "$directory/installed.dll"
    printf 'Verified loaded plugin DLL SHA256: %s\n' "$(sha256sum "$directory/installed.dll" | cut -d ' ' -f1)"
}
verify_addresses() {
    local addresses
    addresses=$(sudo cat "$directory/client/addresses.txt")
    test -n "$addresses"
    while IFS= read -r address; do
        cli validateaddress "$address" | python3 -c 'import json,sys; d=json.load(sys.stdin); assert d["isvalid"] and d["ismine"]'
    done <<< "$addresses"
}
# The runtime file is constructed from an allowlisted subset; no ports or
# privileged mounts are inherited. Confirm both networks are internal first.
"${compose[@]}" config --format json > "$directory/runtime.json"
jq -e 'all(.networks[]; .internal) and all(.services[]; (.ports // [] | length) == 0 and (.privileged // false | not))' "$directory/runtime.json" > /dev/null
"${compose[@]}" up -d --wait --wait-timeout 300 trianglesd postgres btcpayserver
isolation
verify_package
"${compose[@]}" run --rm --no-deps client create
verify_addresses
"${compose[@]}" stop trianglesd
running=$("${compose[@]}" ps --status running -q trianglesd)
test -z "$running"
"${compose[@]}" run --rm --no-deps client outage
"${compose[@]}" up -d --no-deps --wait --wait-timeout 300 trianglesd
isolation
"${compose[@]}" run --rm --no-deps client verify
verify_addresses
echo "PASS: generated TRI wrapper, private RPC network, emitted BTCPay image and plugin RPC settings, exact Builder $expected_version checkout, and persistent unpaid recovery on isolated genesis; daemon $image ($expected_image_id)."
