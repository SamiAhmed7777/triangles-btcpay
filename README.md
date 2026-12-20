# Cryptographic Triangles for BTCPay Server

**Published for isolated evaluation. The plugin registers TRI as a chain payment method, allocates a unique address per invoice from a durable store-scoped pool, renders the checkout, and settles or retracts payments from canonical block evidence. Exact payment, partial payment, duplicate observation, BTCPay restart recovery and reorg retraction were verified on an isolated loopback chain — see [docs/E2E.md](docs/E2E.md). Version 0.2.2 is published on GitHub; official plugin-directory listing and production readiness have not been established.**

This independent project follows the [BTCPay altcoin development guide](https://docs.btcpayserver.org/Development/Altcoins/).
BTCPay requires a plugin derived from BaseBTCPayServerPlugin plus separate
Docker infrastructure. Its Monero example demonstrates plugin registration,
payment handlers, listening and UI. TRI needs its own implementation rather
than changes to BTCPay core.

## First milestone: offline conformance reference

`invoice_model.py` is a synthetic-only Python reference for the native
implementation's payment policies. It has no network, private keys,
or BTCPay dependencies. The fixture suite covers:

- Exact integer units (1 TRI = 1,000,000 units), rejecting extra precision
  and amounts above 2,222,222 TRI.
- Base58Check mainnet P2PKH address version 65, as in triangles-sdk.
- SQLite atomic reservation, one address per invoice, idempotent retry,
  immutable amount, no recycling, concurrent invoice creation.
- Deduplicated regular transaction outputs, minimum depth from an explicit
  canonical block map, reorganization evidence retraction and manual review.
- No use of getreceivedbyaddress minconf for payment settlement.

Run from the repository root with Python 3.10 or newer:

    python3 -m unittest discover -s tests -v

Fixtures are public synthetic addresses or arbitrary synthetic HASH160 data;
never send funds to them. SQLite files are created inside disposable temporary
directories by the tests. The reference model is NOT part of a production
gateway and does not establish authenticity of chain observations.

## Second milestone: native .NET offline plugin

The native C# implementation in `native/` targets .NET 10. It ports the
synthetic invoice policy, transaction-evidence checks, and SQLite reservations
with explicit disposal, including failure paths. Run the independent fixture
harness (25 deterministic cases):

    dotnet run --project native/FixtureTests/FixtureTests.csproj --configuration Release

The plugin entry point extends BTCPay's `BaseBTCPayServerPlugin`. Since the
network/payment-handler milestone it registers the TRI chain network, a payment
handler that reserves one address per invoice from a durable store-scoped pool
(`TrianglesPlugin.Addresses`, `SELECT ... FOR UPDATE SKIP LOCKED`), a JSON-RPC
client for the node, payment-link and checkout-model extensions, a background
address-pool refill service, a settlement listener (`TriListener`) and a
merchant settings page. CI builds the plugin
against the source of [BTCPay v2.5.0](https://github.com/btcpayserver/btcpayserver/releases/tag/v2.5.0)
at commit `95bc38a49989f27b350713f3b170a581c71c7285`, and runs the independent
fixtures on Ubuntu, Windows and macOS. Packaging CI saves a short-lived test artifact only.

The BTCPay source is pinned as a public HTTPS Git submodule at
`.upstream/btcpayserver`. After a recursive clone, or in an existing checkout
without a manually cloned directory at that path, run:

    git submodule update --init --recursive
    dotnet build native/BTCPayServer.Plugins.Triangles/BTCPayServer.Plugins.Triangles.csproj --configuration Release -m:1

No wallets or funds are required.

## Third milestone: offline classic transaction evidence

`ClassicTransactionEvidence` interprets classic v6.2.6.8 version-1 timestamped transaction bytes and a separately supplied `getblock(hash, 1)` result. It verifies the double-SHA256 transaction ID, binds the transaction to the supplied canonical block identity and membership list, validates CompactSize lengths and six-decimal integer output values, and matches the complete P2PKH destination script. Coinbase and coinstake outputs are excluded. Raw bytes, not reported amount/address/confirmation fields, determine candidate evidence. The existing offline review policy must still calculate depth and retract evidence following a reorganization.

Tests use the [SDK Blockbook fixture generator](https://github.com/SamiAhmed7777/triangles-sdk/blob/561efee0401f1e877e4239bd2f3bfe52c2f283c5/explorer/blockbook/fixtures.mjs) and [classic transaction serialization](https://github.com/SamiAhmed7777/triangles_v5/blob/v6.2.6.8/src/main.h). The adapter only checks structural consistency; it does not authenticate the daemon, verify consensus or prove chain identity. A verified stable canonical snapshot, durable store-scoped address allocation, a running isolated node, and a disabled-by-default payment handler still need implementation. No RPC or network connection is made in these tests.

## Installation and configuration (isolated development use)

Download the original Plugin Builder build 2 archive and `SHA256SUMS` from the [v0.2.2 GitHub release](https://github.com/SamiAhmed7777/triangles-btcpay/releases/tag/v0.2.2). The release identifies its exact source commit and package digest. [Installation and upgrade smoke tests](https://github.com/SamiAhmed7777/triangles-btcpay/actions/runs/50486854753) passed on BTCPay Server 2.5.0 with simulated RPC; this is not a production-readiness claim or proof of directory listing. For development changes, build a test candidate with `scripts/package-candidate.sh` (see [docs/PACKAGE-CANDIDATE.md](docs/PACKAGE-CANDIDATE.md)) or use the short-lived CI artifact.

1. On a disposable BTCPay Server 2.5.0 instance, open **Manage Plugins → Upload
   Plugin**, upload the inner `.btcpay` archive, and restart BTCPay Server.
2. Configure the classic TRI node connection with environment variables on the
   BTCPay Server container: `BTCPAY_TRI_DAEMON_URI` (required, e.g.
   `http://<daemon-host>:<rpc-port>/`), `BTCPAY_TRI_DAEMON_USERNAME`,
   `BTCPAY_TRI_DAEMON_PASSWORD`, and optionally `BTCPAY_TRI_WALLET_NAME`. The
   daemon must run with `-addressindex=1 -txindex=1` and use a build that
   includes the merged address-index serialization fix.
3. Restart BTCPay Server, open the store, and use the **Triangles** store
   settings page to enable TRI payments and optionally set the confirmation
   threshold. The page also shows the store-scoped address-pool counts.
4. Create an invoice; the checkout shows the `triangles:` payment link/QR and
   the listener settles it from canonical block evidence.

Do not point this development build at mainnet funds or expose it publicly.
Operator warning: a confirmation threshold of `0` (including BTCPay's
HighSpeed default when no store threshold is set) settles mempool transactions
before any block confirmation; use a threshold of at least `1` unless you
explicitly accept zero-confirmation risk. Non-canonical block evidence and
canonical-check RPC failures never settle.
See [docs/E2E.md](docs/E2E.md) for the isolated lab and
[docs/SUBMISSION.md](docs/SUBMISSION.md) for the Plugin Builder checklist.

## Source audit and remaining work

- [triangles-sdk](https://github.com/SamiAhmed7777/triangles-sdk):
  payments.js contains matching amount limits, version 65 Base58Check, URI
  scheme. SDK does not reserve addresses or establish settlement.
- [classic TRI](https://github.com/SamiAhmed7777/triangles_v5):
  src/util.h (COIN), src/main.h (MAX_MONEY), src/base58.h (address versions),
  src/rpcwallet.cpp (getnewaddress), src/rpcblockchain.cpp (block APIs).
  Classic uses a testnet flag; no supported Bitcoin-compatible regtest
  mode has been established by this audit.
- [TRI7](https://github.com/SamiAhmed7777/tri7): src/rpc.rs distinguishes
  cached wallet/receipt information from daemon-only reads. Native
  transaction evidence and current best chain must be verified separately.
  Do not rely on getreceivedbyaddress minconf to settle payments.

Next milestones:
1. Keep production deployment and live-value merchant pilots out of scope until an independent security review and operator approval. The isolated test stack is not a production gateway.
2. Package the verified isolated daemon + BTCPay development stack as a
   documented local Compose setup without changing consensus rules.
3. Extend the isolated harness to additional merchant-facing flows (refund and
   multi-invoice store operations) before any hosted use.
4. Re-run the full plugin and disposable-node tests on release candidates,
   including restart/reconciliation and reorg checks. Verify the exact released archive before any further release or deployment.
