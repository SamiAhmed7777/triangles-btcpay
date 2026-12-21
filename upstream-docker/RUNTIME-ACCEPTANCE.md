# Generated TRI configuration runtime gate

This is a **test-only** CI candidate on top of the upstream generator patch. It does not install production software, publish an image, alter an existing wallet, or submit an upstream PR. It uses the exact current pinned upstream commit and the independently successful merged checkout/outage lab from PR #17.

The workflow generates TRI-only Compose using the upstream C# generator. It keeps the emitted daemon wrapper, user, RPC binding, alias, health check, persistent volume and emitted BTCPay image, bind port and TRI RPC settings. It replaces the fixture digest reference with a locally built source-pinned candidate, uses the existing disposable plugin storage and PostgreSQL lab layout, and adds only explicitly reviewed isolation options. A projection test rejects unexpected RPC exposure, incorrect credentials, wrong selection and a real image selector; no unrelated generated services or production volumes are inherited. Before creation, both networks must be internal and no services have published ports. Peer discovery and staking are disabled. The host remains mainnet-address-compatible **at isolated genesis only**, not a production peer.

The runtime builds the candidate without publishing it, runs the emitted BTCPay host image (upstream default 2.5.1 at the pinned revision), verifies the exact Plugin Builder 0.2.2 artifact hash and loaded DLL, and checks the real daemon's zero peers/genesis, private RPC config, four invoice destinations in two stores, stopped-daemon unpaid-state observations, and persistent address ownership and new reservations after recovery.

Local checks: Python projection tests, Python syntax, shell syntax and workflow YAML. The real generated-stack job requires hosted Docker and .NET; no real runtime result until its logs pass.

Remaining separate gates: test with a published immutable image reference, dependency provenance/third-party review, the funded isolated payment lifecycle/retraction test, production host operator acceptance and actual upstream submission. This does not prove settlement or real-network suitability. See #14.

## Immutable registry gate (not yet executed)

The default remains a local source-built regression using released 0.2.2 only for unpaid checkout. On a reviewed release, dispatch the generator workflow with `registry_image` set to `ghcr.io/samiahmed7777/triangles-btcpay/trianglesd@sha256:<reviewed digest>` and the new official Builder build number, version and archive SHA256. This proposed registry path is a test input constraint, not evidence a package exists or is public. The runtime must keep that exact emitted digest (no local rebuild or tag substitution), verify the pulled RepoDigest and actual running image ID, and use the verified newer package. The funded daemon workflow separately accepts those same Builder fields; it must pass all original native funded/reorg checks. Neither workflow publishes anything.
