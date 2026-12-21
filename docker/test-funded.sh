#!/usr/bin/env bash
# Separate funded testnet-only run. No mainnet parameters or existing wallets.
set -Eeuo pipefail
shopt -s inherit_errexit
# Preserve failure status; identify silent shell assertion failures without logging credentials.
trap 'rc=$?; printf "Funded acceptance failed at line %s (%s), status %s\n" "$LINENO" "${FUNCNAME[0]:-main}" "$rc" >&2' ERR
cd "$(dirname "$0")"
: "${TRI_HARNESS_REF:?pin the reviewed isolated testnet source commit}"
[[ "$TRI_HARNESS_REF" =~ ^[0-9a-f]{40}$ ]]
export TRI_HARNESS_REF
export TRI_LAB_DIR
TRI_LAB_DIR=$(mktemp -d)
export TRI_LAB_RPC_PASSWORD=$(openssl rand -hex 32)
export TRI_LAB_PG_PASSWORD=$(openssl rand -hex 32)
project="tri-funded-$(openssl rand -hex 5)"
compose=(docker compose -p "$project" -f compose.isolated.yml -f compose.funded.yml)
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
(umask 077; printf 'rpcuser=fixture\nrpcpassword=%s\n' "$TRI_LAB_RPC_PASSWORD" > "$TRI_LAB_DIR/triangles.conf")
sudo -n chown 10001:10001 "$TRI_LAB_DIR/triangles.conf"

cli() {
    local container
    container=$("${compose[@]}" ps --status running -q tri)
    python3 testnet_rpc.py "$project" "$container" "$@"
}
cli_hex() {
    local kind=$1
    shift
    cli "$@" | python3 rpc_result.py "$kind"
}
require_isolated() {
    test "$(docker network inspect "$project"_lab --format '{{.Internal}}')" = true
    cli testnetstatus | python3 -c 'import json,sys; d=json.load(sys.stdin); assert d["isolated"] is True and d["testnet"] is True and isinstance(d["blocks"], int), d'
    cli getinfo | python3 -c 'import json,sys; d=json.load(sys.stdin); assert d["testnet"] is True and d["connections"] == 0, d'
    cli getpeerinfo | python3 -c 'import json,sys; assert json.load(sys.stdin)==[]'
}
mine() {
    require_isolated
    local n=$1 before after
    before=$(cli getblockcount)
    cli testnetgenerate "$n" | python3 -c 'import json,sys; a=json.load(sys.stdin); assert len(a)==int(sys.argv[1]) and len(set(a))==len(a) and all(len(v)==64 for v in a); print(a[-1])' "$n"
    after=$(cli getblockcount)
    test "$after" -eq "$((before+n))"
}
client() {
    "${compose[@]}" run --rm --no-deps --entrypoint python client -u /funded_acceptance.py "$@"
}
send() {
    require_isolated
    local name=$1 amount=$2 address txid
    address=$(client address "$name")
    cli validateaddress "$address" | python3 -c 'import json,sys; d=json.load(sys.stdin); assert d["isvalid"] and d["ismine"], d'
    txid=$(cli_hex hash sendtoaddress "$address" "$amount")
    [[ "$txid" =~ ^[a-f0-9]{64}$ ]]
    printf '%s\n' "$txid"
}
prove_canonical() {
    local txid=$1 height blockhash canonical
    blockhash=$(cli getrawtransaction "$txid" 1 | python3 -c 'import json,sys; d=json.load(sys.stdin); h=d["blockhash"]; assert len(h)==64; print(h)')
    height=$(cli getblock "$blockhash" | python3 -c 'import json,sys; d=json.load(sys.stdin); assert sys.argv[1] in d["tx"]; print(d["height"])' "$txid")
    canonical=$(cli_hex hash getblockhash "$height")
    test "$canonical" = "$blockhash"
    printf '%s\n' "$blockhash"
}
check_package() {
    local id=BTCPayServer.Plugins.Triangles
    for i in {1..90}; do
        if "${compose[@]}" logs --no-color btcpay 2>&1 | grep -F "Running plugin $id - 0.2.2" >/dev/null &&
           "${compose[@]}" exec -T btcpay test -s "/plugins/$id/$id.dll"; then break; fi
        sleep 2
    done
    "${compose[@]}" logs --no-color btcpay | grep -F "Running plugin $id - 0.2.2"
    "${compose[@]}" exec -T btcpay cat "/plugins/$id/$id.dll" > "$TRI_LAB_DIR/installed.dll"
    cmp "$TRI_LAB_DIR/expected.dll" "$TRI_LAB_DIR/installed.dll"
}
btcpay_identity() {
    local id
    id=$("${compose[@]}" ps --status running -q btcpay)
    test -n "$id"
    docker inspect --format '{{.Id}} {{.State.StartedAt}}' "$id"
}

# Run against the exact 0.2.2 Builder archive on its own disposable test stack.
id=BTCPayServer.Plugins.Triangles
curl -fsSL --retry 3 -o "$TRI_LAB_DIR/$id.btcpay" "https://btcpaypluginbuilder.blob.core.windows.net/artifacts/cryptographic-triangles/2/$id.btcpay"
printf '%s  %s\n' 5ba9073710e17eae3d5ea9daa4aa9bbe7389b60175f17d7efcc004a8b8f293c6 "$TRI_LAB_DIR/$id.btcpay" | sha256sum -c -
unzip -tq "$TRI_LAB_DIR/$id.btcpay"
unzip -p "$TRI_LAB_DIR/$id.btcpay" "$id.dll" > "$TRI_LAB_DIR/expected.dll"
test -s "$TRI_LAB_DIR/expected.dll"
sudo cp "$TRI_LAB_DIR/$id.btcpay" "$TRI_LAB_DIR/plugins/"
printf 'install:%s\n' "$id" | sudo tee "$TRI_LAB_DIR/plugins/commands" >/dev/null
"${compose[@]}" build tri
"${compose[@]}" pull postgres btcpay client
"${compose[@]}" up -d --wait --wait-timeout 240 tri postgres btcpay
require_isolated
test "$(cli getblockcount)" = 0
check_package
client create
mine 20
cli getbalance | python3 -c 'import sys; from decimal import Decimal; assert Decimal(sys.stdin.read()) >= 5, "Insufficient mature disposable funds"'

# Exact, partial, duplicate observations and post-restart retention.
echo 'Checking exact payment broadcast and mempool inclusion.'
exact=$(send exact 1)
cli getrawmempool | python3 -c 'import json,sys; assert sys.argv[1] in json.load(sys.stdin)' "$exact"
client pending exact "$exact"
mine 1
prove_canonical "$exact"
client stable exact 1 Settled "$exact"
partial1=$(send partial 0.4)
mine 1
prove_canonical "$partial1"
client wait partial 0.4 Partial "$partial1"
partial2=$(send partial 0.6)
mine 1
prove_canonical "$partial2"
client stable partial 1 Settled "$partial1" "$partial2"
"${compose[@]}" restart btcpay
check_package
client stable exact 1 Settled "$exact"
client wait partial 1 Settled "$partial1" "$partial2"

# Confirm listener can still settle after a real daemon process outage.
btcpay_before=$(btcpay_identity)
"${compose[@]}" stop tri
test -z "$("${compose[@]}" ps --status running -q tri)"
client stable exact 1 Settled "$exact"
client stable outage 0 New
test -z "$("${compose[@]}" ps --status running -q tri)"
"${compose[@]}" up -d --no-deps --wait --wait-timeout 240 tri
require_isolated
outage=$(send outage 1)
mine 1
prove_canonical "$outage"
client stable outage 1 Settled "$outage"
test "$btcpay_before" = "$(btcpay_identity)"

# Create a longer alternate branch excluding the payment; prove the tip changed and require
# actual BTCPay retraction. Never treat an unsupported RPC as a successful reorg.
reorg=$(send reorg 1)
mine 1
old=$(prove_canonical "$reorg")
raw=$(cli_hex transaction getrawtransaction "$reorg")
[[ "$raw" =~ ^[a-fA-F0-9]+$ ]]
client wait reorg 1 Settled "$reorg"
require_isolated
height=$(cli getblockcount)
test "$(cli_hex hash getblockhash "$height")" = "$old"
last=$(cli testnetfork 1 | python3 -c 'import json,sys; a=json.load(sys.stdin); assert len(a)>=2 and len(set(a))==len(a) and all(len(v)==64 for v in a); print(a[-1])')
require_isolated
new_height=$(cli getblockcount)
test "$new_height" -gt "$height"
test "$(cli_hex hash getblockhash "$new_height")" = "$last"
test "$(cli_hex hash getblockhash "$height")" != "$old"
client retracted reorg "$reorg"
# Orphaned regular transactions may return to mempool; re-confirm explicitly.
require_isolated
mempool=$(cli getrawmempool)
if ! printf "%s\n" "$mempool" | python3 -c 'import json,sys; assert sys.argv[1] in json.load(sys.stdin)' "$reorg"; then
    test "$(cli_hex hash sendrawtransaction "$raw")" = "$reorg"
fi
mine 1
new_block=$(prove_canonical "$reorg")
test "$new_block" != "$old"
client stable reorg 1 Settled "$reorg"
echo 'PASS: exact Builder 0.2.2, confirmed funded testnet lifecycle, partial payment, duplicate polling, restart, daemon outage/recovery and actual reorg retraction.'
