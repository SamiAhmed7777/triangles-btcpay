#!/usr/bin/env bash
set -Eeuo pipefail
mode=${1:-candidate}
expected_version=0.2.3
case "$mode" in
    candidate|--published-0.2.2) (( $# <= 1 )) || exit 2 ;;
    --published)
        (( $# == 4 )) || { echo "Usage: $0 --published BUILD VERSION ARCHIVE_SHA256" >&2; exit 2; }
        expected_version=$3
        ;;
    *) echo "Usage: $0 [--published-0.2.2 | --published BUILD VERSION ARCHIVE_SHA256]" >&2; exit 2 ;;
esac
cd "$(dirname "$0")/.."
export TRI_LAB_DIR
TRI_LAB_DIR=$(mktemp -d)
export TRI_LAB_RPC_PASSWORD=$(openssl rand -hex 32)
export TRI_LAB_PG_PASSWORD=$(openssl rand -hex 32)
project="tri-funded-$(openssl rand -hex 5)"
builder="$project-build"
compose=(docker compose -p "$project" -f compose.isolated.yml -f testnet/compose.funded.yml)
cleanup() {
    rc=$?
    trap - EXIT
    if ((rc)); then
        "${compose[@]}" logs --tail=100 tri btcpay >&2 || true
    fi
    "${compose[@]}" down --volumes --remove-orphans || true
    docker image rm "$builder" >/dev/null 2>&1 || true
    sudo rm -rf -- "$TRI_LAB_DIR"
    exit "$rc"
}
trap cleanup EXIT
mkdir "$TRI_LAB_DIR/plugins" "$TRI_LAB_DIR/client" "$TRI_LAB_DIR/miner"
(umask 077; printf 'rpcuser=fixture\nrpcpassword=%s\nrescan=1\n' "$TRI_LAB_RPC_PASSWORD" > "$TRI_LAB_DIR/triangles.conf")
chmod 600 "$TRI_LAB_DIR/triangles.conf"
sudo -n chown 10001:10001 "$TRI_LAB_DIR/triangles.conf"
# Compile the fixture tool in the exact daemon's pinned intermediate build
# stage. It is never added to the runtime image or distributed.
docker build --target build -t "$builder" .
docker run --rm --network none --user "$(id -u):$(id -g)" --entrypoint /bin/sh \
    -v "$PWD/testnet:/fixture:ro" -v "$TRI_LAB_DIR/miner:/fixture-output" "$builder" -ec '
    test "$(git -c safe.directory=/src -C /src rev-parse HEAD)" = dd4e10fc6dd3c60dd7f25d9ca3b0ef451b4b078c
    archive=$(find /src/build -name libhash9_crypto.a -type f)
    test -f "$archive"
    cc -O2 -std=c11 -Wall -Wextra -Werror -I /src/src /fixture/hash9-fixture.c \
        "$archive" -o /fixture-output/fixture-hash9
'
test -x "$TRI_LAB_DIR/miner/fixture-hash9"
# Reuse the cached build stage for the runtime candidate.
"${compose[@]}" build tri
"${compose[@]}" pull postgres btcpay client funded
id=BTCPayServer.Plugins.Triangles
published_sha=5ba9073710e17eae3d5ea9daa4aa9bbe7389b60175f17d7efcc004a8b8f293c6
if [[ "$mode" = "--published-0.2.2" ]]; then
    expected_version=0.2.2
    # Reproduce the published package baseline, including the known reorg failure.
    curl -fsSL --retry 3 -o "$TRI_LAB_DIR/$id.btcpay" "https://btcpaypluginbuilder.blob.core.windows.net/artifacts/cryptographic-triangles/2/$id.btcpay"
    printf '%s  %s\n' "$published_sha" "$TRI_LAB_DIR/$id.btcpay" | sha256sum -c -
    echo "Funded acceptance target: exact published Builder 0.2.2"
elif [[ "$mode" = "--published" ]]; then
    bash download-reviewed-builder-package.sh "$2" "$3" "$4" "$TRI_LAB_DIR/$id.btcpay"
    echo "Funded acceptance target: exact reviewed published Builder $expected_version build $2 SHA256 $4"
else
    # Exercise the actual committed fix with the pinned Builder worker and
    # verifier, rather than continuing to run the old published binary.
    bash ../scripts/builder-preflight.sh "$TRI_LAB_DIR/worker-candidate"
    (cd "$TRI_LAB_DIR/worker-candidate"; sha256sum -c SHA256SUMS)
    cat "$TRI_LAB_DIR/worker-candidate/BUILD-INFO.txt"
    cp "$TRI_LAB_DIR/worker-candidate/$id.btcpay" "$TRI_LAB_DIR/$id.btcpay"
    candidate_sha=$(sha256sum "$TRI_LAB_DIR/$id.btcpay" | cut -d ' ' -f1)
    [[ "$candidate_sha" != "$published_sha" ]] || { echo "Expected distinct source candidate, got published artifact" >&2; exit 1; }
    printf 'Funded acceptance target: unpublished exact worker candidate SHA256 %s\n' "$candidate_sha"
fi
unzip -tq "$TRI_LAB_DIR/$id.btcpay"
unzip -p "$TRI_LAB_DIR/$id.btcpay" "$id.dll" > "$TRI_LAB_DIR/expected.dll"
test -s "$TRI_LAB_DIR/expected.dll"
sudo install -m 0644 "$TRI_LAB_DIR/$id.btcpay" "$TRI_LAB_DIR/plugins/$id.btcpay"
printf 'install:%s\n' "$id" | sudo tee "$TRI_LAB_DIR/plugins/commands" >/dev/null
# Fail closed if any service publishes a port, joins a host network, or
# attaches an external network. All runtime services use the disposable lab network.
"${compose[@]}" config --format json | jq -e 'all(.networks[]; .internal and (.external // false | not)) and all(.services[]; (.ports // [] | length) == 0 and (.network_mode // "") == "" and (.privileged // false | not))' >/dev/null
"${compose[@]}" up -d --wait --wait-timeout 240 tri postgres btcpay
for i in {1..90}; do
    if "${compose[@]}" logs --no-color btcpay 2>&1 | grep -E "Running plugin BTCPayServer[.]Plugins[.]Triangles - ${expected_version//./[.]}([[:space:]]|$)" >/dev/null && \
        "${compose[@]}" exec -T btcpay test -s "/plugins/$id/$id.dll"; then break; fi
    sleep 2
done
"${compose[@]}" logs --no-color btcpay | grep -E "Running plugin BTCPayServer[.]Plugins[.]Triangles - ${expected_version//./[.]}([[:space:]]|$)"
"${compose[@]}" exec -T btcpay cat "/plugins/$id/$id.dll" > "$TRI_LAB_DIR/installed.dll"
cmp "$TRI_LAB_DIR/expected.dll" "$TRI_LAB_DIR/installed.dll"
printf 'Verified loaded plugin DLL SHA256: %s\n' "$(sha256sum "$TRI_LAB_DIR/installed.dll" | cut -d ' ' -f1)"
"${compose[@]}" run --rm --no-deps client create
python3 -u testnet/run_funded.py "$project" "$TRI_LAB_DIR" "$TRI_LAB_DIR/miner/fixture-hash9"
