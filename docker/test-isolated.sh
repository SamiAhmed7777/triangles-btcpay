#!/usr/bin/env bash
set -Eeuo pipefail
cd "$(dirname "$0")"
export TRI_LAB_DIR
TRI_LAB_DIR=$(mktemp -d)
export TRI_LAB_RPC_PASSWORD=$(openssl rand -hex 32)
export TRI_LAB_PG_PASSWORD=$(openssl rand -hex 32)
project="tri-lab-$(openssl rand -hex 5)"
compose=(docker compose -p "$project" -f compose.isolated.yml)
cleanup() {
    rc=$?
    trap - EXIT
    if ((rc)); then
        "${compose[@]}" logs --tail=60 tri btcpay >&2 || true
    fi
    "${compose[@]}" down --volumes --remove-orphans || true
    sudo rm -rf -- "$TRI_LAB_DIR"
    exit "$rc"
}
trap cleanup EXIT
mkdir "$TRI_LAB_DIR/plugins" "$TRI_LAB_DIR/client"
# Match the daemon's non-root UID and private-config check.
(umask 077; printf 'rpcuser=fixture\nrpcpassword=%s\n' "$TRI_LAB_RPC_PASSWORD" > "$TRI_LAB_DIR/triangles.conf")
chmod 600 "$TRI_LAB_DIR/triangles.conf"
sudo -n chown 10001:10001 "$TRI_LAB_DIR/triangles.conf"
id=BTCPayServer.Plugins.Triangles
package() {
    local build=$1 sha=$2
    curl -fsSL --retry 3 -o "$TRI_LAB_DIR/$id.btcpay" "https://btcpaypluginbuilder.blob.core.windows.net/artifacts/cryptographic-triangles/$build/$id.btcpay"
    printf '%s  %s\n' "$sha" "$TRI_LAB_DIR/$id.btcpay" | sha256sum -c -
    unzip -tq "$TRI_LAB_DIR/$id.btcpay"
    unzip -p "$TRI_LAB_DIR/$id.btcpay" "$id.dll" > "$TRI_LAB_DIR/expected.dll"
    test -s "$TRI_LAB_DIR/expected.dll"
    sudo cp "$TRI_LAB_DIR/$id.btcpay" "$TRI_LAB_DIR/plugins/"
    printf 'install:%s\n' "$id" | sudo tee "$TRI_LAB_DIR/plugins/commands" >/dev/null
}
cli() {
    "${compose[@]}" exec -T tri triangles-cli -datadir=/data -conf=/run/tri/triangles.conf -rpcport=19112 "$@"
}
validate_ledger_addresses() {
    local addresses
    addresses=$(sudo cat "$TRI_LAB_DIR/client/addresses.txt")
    test -n "$addresses"
    while IFS= read -r address; do
        cli validateaddress "$address" | python3 -c 'import json,sys; d=json.load(sys.stdin); assert d["isvalid"] and d["ismine"], d'
    done <<< "$addresses"
}
assert_tri_stopped() {
    local running
    running=$("${compose[@]}" ps --status running -q tri)
    test -z "$running"
}
btcpay_start_identity() {
    local id
    id=$("${compose[@]}" ps --status running -q btcpay)
    test -n "$id" || return 1
    docker inspect --format '{{.Id}} {{.State.StartedAt}}' "$id"
}
isolation() {
    cli getblockchaininfo | python3 -c 'import json,sys; d=json.load(sys.stdin); assert d["connections"] == 0 and d["blocks"] == 0, d'
    test "$(cli getblockcount)" = 0
    cli getpeerinfo | python3 -c 'import json,sys; assert json.load(sys.stdin)==[]'
    test "$(docker network inspect "$project"_lab --format '{{.Internal}}')" = true
}
check_package() {
    local version=$1
    for i in {1..90}; do
        if "${compose[@]}" logs --no-color btcpay 2>&1 | grep -F "Running plugin $id - $version" >/dev/null && \
            "${compose[@]}" exec -T btcpay test -s "/plugins/$id/$id.dll"; then break; fi
        sleep 2
    done
    "${compose[@]}" logs --no-color btcpay | grep -F "Running plugin $id - $version"
    "${compose[@]}" exec -T btcpay cat "/plugins/$id/$id.dll" > "$TRI_LAB_DIR/installed.dll"
    cmp "$TRI_LAB_DIR/expected.dll" "$TRI_LAB_DIR/installed.dll"
}
# Pull/build before entering the internal network. No containers use host networking.
"${compose[@]}" build tri
# Verify the actual read-only mount as the configured daemon user without displaying secrets.
"${compose[@]}" run --rm --no-deps --entrypoint /bin/sh tri -ec '
    config=/run/tri/triangles.conf
    test "$(id -u)" = 10001
    test -f "$config" && test -r "$config"
    test "$(stat -c "%u:%g:%a" "$config")" = 10001:10001:600
'
echo 'PASS: daemon user can read the private disposable config mount.'
"${compose[@]}" pull postgres btcpay client
package 1 c723448b817648733c5fb1fa4e23fc756b331b232178ed11424021ea0a77abd9
"${compose[@]}" up -d --wait --wait-timeout 240 tri postgres btcpay
isolation
check_package 0.2.1
"${compose[@]}" run --rm --no-deps client create
validate_ledger_addresses
"${compose[@]}" stop btcpay
package 2 5ba9073710e17eae3d5ea9daa4aa9bbe7389b60175f17d7efcc004a8b8f293c6
"${compose[@]}" up -d --wait --wait-timeout 240 btcpay
check_package 0.2.2
"${compose[@]}" run --rm --no-deps client verify
validate_ledger_addresses
btcpay_before=$(btcpay_start_identity)
"${compose[@]}" stop tri
assert_tri_stopped
"${compose[@]}" run --rm --no-deps client outage
assert_tri_stopped
"${compose[@]}" up -d --no-deps --wait --wait-timeout 240 tri
isolation
validate_ledger_addresses
"${compose[@]}" run --rm --no-deps client verify
validate_ledger_addresses
btcpay_after=$(btcpay_start_identity)
test "$btcpay_before" = "$btcpay_after"
echo 'PASS: unpaid checkout survived confirmed daemon stop/recovery without restarting BTCPay.'
"${compose[@]}" restart btcpay
check_package 0.2.2
"${compose[@]}" run --rm --no-deps client verify
validate_ledger_addresses
echo 'PASS: exact package upgrade and restart, real daemon wallet and checkout; no funded settlement tested.'

# Run a separate clean 0.2.2 install after removing the upgrade lab's
# containers and named volumes. Recreate all app/client bind-mount state.
"${compose[@]}" down --volumes --remove-orphans
sudo rm -rf -- "$TRI_LAB_DIR/plugins" "$TRI_LAB_DIR/client"
mkdir "$TRI_LAB_DIR/plugins" "$TRI_LAB_DIR/client"
project="tri-lab-fresh-$(openssl rand -hex 5)"
compose=(docker compose -p "$project" -f compose.isolated.yml)
package 2 5ba9073710e17eae3d5ea9daa4aa9bbe7389b60175f17d7efcc004a8b8f293c6
"${compose[@]}" up -d --wait --wait-timeout 240 tri postgres btcpay
isolation
check_package 0.2.2
"${compose[@]}" run --rm --no-deps client create
validate_ledger_addresses
echo 'PASS: clean exact Builder 0.2.2 install and checkout against the isolated real daemon; no funded settlement tested.'
