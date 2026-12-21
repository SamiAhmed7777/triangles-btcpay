# TRI daemon container candidate

This candidate builds the classic daemon at `dd4e10fc6dd3c60dd7f25d9ca3b0ef451b4b078c` (merged address-index fix #40), with the pinned RocksDB version in the daemon's own build script and embedded Tor enabled. The default command prints daemon help so an explicit configuration is required to start it. It is not a published image or a production deployment. The Ubuntu base image and distro packages are not yet digest/version pinned; third-party notices and reproducibility verification are gates before distribution.

Run `bash docker/test-isolated.sh` on a disposable Linux GitHub Actions-compatible host with Docker Compose, Python, OpenSSL, sudo and unzip. The script uses a private internal Docker network, temporary generated fixture credentials, dedicated volumes, no exposed host ports, and no public TRI peers. Classic TRI lacks regtest; BTCPay's host runs in regtest and the real daemon is isolated at genesis. Never substitute a live node or existing data directory. The script removes only its uniquely named Compose project and temporary directory.

The proposed gate checks the original Builder 0.2.1 and 0.2.2 archive digests, loaded DLL identity, four real wallet addresses across two stores, checkout identifiers, no peers, genesis height, upgrade/restart persistence, and cumulative non-reuse of all reserved addresses. It checks unchanged unpaid invoice state, full amount due, zero payment rows (including unaccounted), and checkout destinations across a confirmed stopped daemon window (three observations spanning 30 seconds), recovery without a BTCPay restart, and a later BTCPay restart. It verifies daemon ownership of every ledger destination after the node is back. These are unpaid/genesis checks, not proof that the funded-payment listener resumes correctly. It does NOT test funded settlement, partial/excess/late payments, reorgs, or production deployment. The prior simulated RPC suite remains separate. The Python assertion tests can run independently without Docker: `python3 -m unittest discover -s docker -p test_acceptance.py -v`. The documented historical miner/lifecycle harness is not checked into this repo and needs to be recovered or independently implemented for funded isolated acceptance.

Before publishing a registry image: review dependency/third-party notices; pin OCI base digest and dependency sources; validate native build, restart, checkout, and a full mined isolated lifecycle; test production network settings without live funds; document wallet backup/reindex/migration and RPC access restrictions. The upstream btcpayserver-docker fragment and crypto definition must reference a tested image by immutable digest. Do not submit a listing until the upstream Docker PR is merged and the listing form's genuine human verification requirements are met. See issue #14.

## Funded, dedicated TRI testnet (separate gate)

The regular candidate and genesis-only acceptance above remain unchanged. Run
`TRI_HARNESS_REF=ec85fb33232776e25f75ed4a4769817e9cbfee38 bash
docker/test-funded.sh` or manually dispatch the **TRI funded testnet acceptance
(test-only)** workflow; PR CI uses the same immutable SHA.

`Dockerfile.funded` enables classic's compile-time isolated testnet flag only
for this temporary image. The Compose override requires a fresh dedicated data
directory and the isolated-testnet marker. It runs with true testnet parameters,
zero peers, no host ports, generated credentials, and the existing internal
network. The normal daemon image is not used or modified by this test. The
client enforces checksummed testnet P2PKH addresses (version 111), not a relaxed
mainnet-address check. Every chain write requires the dedicated isolation RPC
and zero peers.

This additional gate checks the published Builder 0.2.2 archive and installed
DLL digest, four small unique testnet invoices, mature disposable block rewards,
one-confirmation threshold prevents unmined settlement, exact payment, split partial payment, no duplicates over several polling cycles,
settled payment retention after BTCPay restart, unchanged payment state during
confirmed daemon outage, settlement after recovery without restarting BTCPay,
and payment retraction after a genuine longer competing branch excludes the
previously canonical payment, followed by re-confirmation. RPC errors, absent
funds, missing capability, incorrect network, wrong invoice status, missing or
duplicated payment rows, and a failed canonical block change all fail the test.
No assertion may be skipped or replaced with simulated RPC to count as native
acceptance. Until the full Docker job has actually passed at the reviewed
source pins, this remains a proposed gate, not evidence of funded acceptance.
The official plugin may fail due to real defects; do not change assertions to
obtain green CI. Preserve the ordinary genesis test as a separate control.
Never publish or deploy the test-only daemon image.

Offline tests for both assertion sets:
`python3 -m unittest discover -s docker -p 'test*acceptance.py' -v`.
