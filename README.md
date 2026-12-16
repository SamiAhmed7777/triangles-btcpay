# Cryptographic Triangles for BTCPay Server

**Development only. No native plugin, wallet connection, real invoice, or payment settlement yet.**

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
1. Pin a supported BTCPay version; implement C# plugin, network descriptor,
   store-scoped payment method UI and handler. Maintain explicit offline or
   test-only enablement during development.
2. Establish compatible isolated TRI daemon facilities and a verified
   development Docker Compose configuration (BTCPay dependencies and TRI
   node). Do not assume -regtest exists or change consensus rules to simulate it.
3. Implement a durable test-only address provider and chain evidence adapter
   with verified daemon schemas, identity, synchronization and reorg behavior.
   Use confirmed output evidence, not lifetime receipt totals. Verify
   transaction outputs, block membership and chain tip consistently.
4. Port the offline reference tests to native .NET, run the full BTCPay
   plugin and disposable node tests, and verify restart/reconciliation
   before considering any merchant use. No release publication or deployment
   in this milestone.
