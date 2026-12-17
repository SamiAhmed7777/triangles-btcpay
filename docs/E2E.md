# End-to-end verification on an isolated stack

Everything below runs on loopback only: no public network, no real funds, no
private wallets. The TRI daemon is a classic `trianglesd` v6.2.6.8 started from a
fresh datadir with no peers and no P2P listener.

## 1. Isolated TRI daemon

```bash
TRI=/path/to/trianglesd
LIB=/path/to/cryptographic-triangles/lib
DATA=/tmp/tri-e2e/tri-data
mkdir -p "$DATA"
printf 'rpcuser=fixture\nrpcpassword=tri_verify_rpc_pw\n' > "$DATA/triangles.conf"
chmod 600 "$DATA/triangles.conf"

LD_LIBRARY_PATH="$LIB" "$TRI" -datadir="$DATA" -server=1 -daemon=0 \
  -rpcbind=127.0.0.1 -rpcport=32415 \
  -notor=1 -recovery-mode=1 -i2p=0 -listen=0 -upnp=0 -nobootstrap=1 \
  -snapshot=0 -staking=0 -keypool=20 -addressindex=1 -txindex=1 \
  -connect=127.0.0.1:1 -noseedurl=1 -onionseed=0 -dnsseed=0 &
```

Confirm isolation: `getblockchaininfo` shows `"connections":0` and height 0.

If BTCPay runs in a Docker container, the daemon's `-rpcallowip` is a glob over
the peer address (a CIDR such as `172.30.1.0/24` does **not** match), so the
simplest bridge is a TCP forwarder on the docker network gateway
(`172.30.1.1:32413 -> 127.0.0.1:32415`) plus an `INPUT` rule allowing the
docker bridge interface to that port.

## 2. Isolated BTCPay Server 2.5.0

```bash
docker network create tri-verify-net
docker run -d --name tri-verify-pg --network tri-verify-net \
  -e POSTGRES_USER=btcpay -e POSTGRES_PASSWORD=tri_verify_pw -e POSTGRES_DB=btcpay \
  postgres:16-alpine

# build the plugin against the pinned BTCPay source
git clone https://github.com/btcpayserver/btcpayserver .upstream/btcpayserver
git -C .upstream/btcpayserver checkout 95bc38a49989f27b350713f3b170a581c71c7285
dotnet build native/BTCPayServer.Plugins.Triangles/BTCPayServer.Plugins.Triangles.csproj -c Release -m:1
# copy BTCPayServer.Plugins.Triangles.dll + Triangles.InvoicePolicy.dll (+ its
# Microsoft.Data.Sqlite/SQLitePCLRaw dependencies) into a plugins/BTCPayServer.Plugins.Triangles dir

docker run -d --name tri-verify-btcpay --network tri-verify-net \
  -p 127.0.0.1:23000:8080 \
  -v $PWD/btcpay-data:/datadir -v $PWD/plugins:/plugins \
  -e BTCPAY_NODEFAULTCHAIN=true -e BTCPAY_CHAINS="" -e BTCPAY_BIND=0.0.0.0:8080 \
  -e BTCPAY_PLUGINDIR=/plugins -e BTCPAY_NETWORK=regtest -e BTCPAY_DATADIR=/datadir \
  -e "BTCPAY_POSTGRES=Host=tri-verify-pg;Port=5432;Database=btcpay;Username=btcpay;Password=tri_verify_pw" \
  -e BTCPAY_TRI_DAEMON_URI=http://172.30.1.1:32413/ \
  -e BTCPAY_TRI_DAEMON_USERNAME=fixture -e BTCPAY_TRI_DAEMON_PASSWORD=tri_verify_rpc_pw \
  btcpayserver/btcpayserver:2.5.0
```

`docker logs tri-verify-btcpay` must show:

```
Running plugin BTCPayServer.Plugins.Triangles - 0.2.0
TRI node configured at http://172.30.1.1:32413/
Supported chains: TRI
```

## 3. Enable TRI on a store and create invoices

```bash
K=<greenfield api key>
SID=$(curl -s -X POST -H "Authorization: Bearer $K" -H "Content-Type: application/json" \
  -d '{"name":"TRI E2E","defaultCurrency":"USD"}' \
  http://127.0.0.1:23000/api/v1/stores | jq -r .id)

curl -s -X PUT -H "Authorization: Bearer $K" -H "Content-Type: application/json" \
  -d '{"enabled":true,"config":{"invoiceSettledConfirmationThreshold":1}}' \
  http://127.0.0.1:23000/api/v1/stores/$SID/payment-methods/TRI-CHAIN

curl -s -X POST -H "Authorization: Bearer $K" -H "Content-Type: application/json" \
  -d '{"amount":"13.50","currency":"USD"}' \
  http://127.0.0.1:23000/api/v1/stores/$SID/invoices
```

The payment method id is `TRI-CHAIN` (BTCPay's `<CODE>-CHAIN` form; the bare
`TRI` is only accepted for legacy coins).

Expected: a `destination` from the plugin's address table, and
`paymentLink: triangles:<address>?amount=<0.000000>`.

## 4. What is NOT covered yet

The classic daemon exposes no block-generation, `submitblock` or
`getblocktemplate` RPC, and this fork has no regtest mode. On a fresh isolated
datadir the chain stays at height 0, so no transaction can ever be confirmed.
Payment detection/settlement code paths (`TriListener`) have not been exercised
against a chain with blocks; reorgs, partial payments and duplicate transactions
remain untested until a block source exists (an external miner submitting via
P2P, or a documented dev chain).
