# Cryptographic Triangles for BTCPay Server

**Development only. The plugin registers TRI as a chain payment method, allocates a unique address per invoice from a durable pool and renders the checkout. Settlement is implemented but has not been exercised against a chain with blocks — see [docs/E2E.md](docs/E2E.md).**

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
handler that reserves one address per invoice from a durable pool
(`TrianglesPlugin.Addresses`, `SELECT ... FOR UPDATE SKIP LOCKED`), a JSON-RPC
client for the node, payment-link and checkout-model extensions, a background
address-pool refill service and a settlement listener (`TriListener`). It does
**not** yet ship a merchant settings page, and settlement has not been run
against a chain with blocks. CI builds the plugin
against the source of [BTCPay v2.5.0](https://github.com/btcpayserver/btcpayserver/releases/tag/v2.5.0)
at commit `95bc38a49989f27b350713f3b170a581c71c7285`, and runs the independent
fixtures on Ubuntu, Windows and macOS. It does not publish artifacts or deploy.

For a local plugin build, place a checkout of that exact upstream commit at
`.upstream/btcpayserver` (not tracked by this repository); then:

    dotnet build native/BTCPayServer.Plugins.Triangles/BTCPayServer.Plugins.Triangles.csproj --configuration Release

No wallets or funds are required.

## Third milestone: offline classic transaction evidence

`ClassicTransactionEvidence` interprets classic v6.2.6.8 version-1 timestamped transaction bytes and a separately supplied `getblock(hash, 1)` result. It verifies the double-SHA256 transaction ID, binds the transaction to the supplied canonical block identity and membership list, validates CompactSize lengths and six-decimal integer output values, and matches the complete P2PKH destination script. Coinbase and coinstake outputs are excluded. Raw bytes, not reported amount/address/confirmation fields, determine candidate evidence. The existing offline review policy must still calculate depth and retract evidence following a reorganization.

Tests use the [SDK Blockbook fixture generator](https://github.com/SamiAhmed7777/triangles-sdk/blob/561efee0401f1e877e4239bd2f3bfe52c2f283c5/explorer/blockbook/fixtures.mjs) and [classic transaction serialization](https://github.com/SamiAhmed7777/triangles_v5/blob/v6.2.6.8/src/main.h). The adapter only checks structural consistency; it does not authenticate the daemon, verify consensus or prove chain identity. A verified stable canonical snapshot, durable store-scoped address allocation, a running isolated node, and a disabled-by-default payment handler still need implementation. No RPC or network connection is made in these tests.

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
1. The v2.5.0 plugin entry point and C# fixtures are in place. Next, design
   the network descriptor and store-scoped payment method UI and handler;
   keep them disabled until isolated node evidence and integration tests exist.
2. Establish compatible isolated TRI daemon facilities and a verified
   development Docker Compose configuration (BTCPay dependencies and TRI
   node). Do not assume -regtest exists or change consensus rules to simulate it.
3. Implement a durable test-only address provider and chain evidence adapter
   with verified daemon schemas, identity, synchronization and reorg behavior.
   Use confirmed output evidence, not lifetime receipt totals. Verify
   transaction outputs, block membership and chain tip consistently.
4. Run full BTCPay plugin and disposable node tests, independently compare
   Python and .NET fixtures, and verify restart/reconciliation
   before considering any merchant use. No release publication or deployment
   in this milestone.
