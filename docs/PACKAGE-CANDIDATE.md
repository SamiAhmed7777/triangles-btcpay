# TRI BTCPay test candidate

This workflow creates a test archive for a disposable BTCPay Server 2.5.0 instance. It does not publish a release, upload to Plugin Builder, enable a production store, or include a TRI daemon. A green packaging job proves the archive was built and verified, not that BTCPay can install or run it.

## Get or build the package

- From a successful **TRI BTCPay package candidate** Actions run, download the **tri-btcpay-test-candidate** artifact. Extract the outer Actions ZIP; the inner `.btcpay` file is the one to upload.
- Locally, use a clean committed plugin checkout, .NET SDK 10.0.405 on Linux, Python 3 and the pinned BTCPay Server checkout in `.upstream/btcpayserver`. See the [existing build instructions](../README.md) for the upstream pin. From the repository root run `bash scripts/package-candidate.sh /absolute/path/to/new-output`.
- The packer writes the archive, manifest, and `SHA256SUMS`. In that output directory, run `sha256sum -c SHA256SUMS`; save `BUILD-INFO.txt` with the test results. The package contains no real wallet data, credentials, or host assemblies.

## Disposable install and upgrade tests

Use the **Classic TRI daemon test source** commit recorded in `BUILD-INFO.txt` (the merged address-index fix) with synthetic data only. [The published v6.2.6.8 daemon](https://github.com/SamiAhmed7777/triangles_v5/releases/tag/v6.2.6.8) does not contain that fix. Keep the daemon and BTCPay isolated from mainnet and production, following the [fixture environment](E2E.md).

1. On a fresh disposable BTCPay Server 2.5.0 instance, upload the inner `.btcpay` file via **Manage Plugins → Upload Plugin** and restart. Do not mount or copy plugin DLLs by hand. Verify BTCPay loads the declared plugin version, exposes TRI settings and checkout, and allocates unique invoice addresses.
2. Separately use an isolated v6.2.6.8 daemon fixture with a pre-existing index. Back up that disposable data directory, stop the daemon, switch to the pinned build and rebuild the index following the [fix notes](https://github.com/SamiAhmed7777/triangles_v5/pull/40). Verify the previously indexed fixture payment can be found, and that a subsequent payment is detected by BTCPay. Do not run a reindex on production or real wallets for this trial. On a short isolated chain the pinned build's `-reindex` refuses to finish because `FastImportBlockFile` requires reaching the newest compiled checkpoint; rebuild instead by starting the pinned build on a fresh data directory with the backed-up `blk0001.dat` as `bootstrap.dat` (same blocks and txids, fixed address index).
3. Using the uploaded package, repeat exact and partial settlement, duplicate observation, restart recovery, and reorg retraction and re-inclusion. Record PASS/FAIL/SKIP per case, exact source commits, package SHA-256 and sanitized logs. Keep the release and any live-value pilot out of scope.

## Verification results (isolated, disposable)

- **Install:** uploaded the inner `.btcpay` through BTCPay's plugin manager into a fresh BTCPay Server 2.5.0 instance with an empty plugin directory (no manual DLL copy), restarted, and confirmed the plugin loaded as `0.2.0`, `Supported chains: TRI`, the TRI store settings page returned HTTP 200, two invoices received unique addresses, and checkout returned HTTP 200 with a `triangles:` link.
- **Views:** the first candidate omitted compiled Razor views, so `GET /stores/{storeId}/triangles` returned HTTP 500 (`The view 'Settings' was not found`). `AddRazorSupportForMvc` now compiles `Settings.cshtml` and `NavExtension.cshtml` into the plugin assembly, and the plugin `_ViewImports.cshtml` registers the MVC/BTCPay tag helpers; the repacked candidate renders the store navigation link, a working settings form (POST saved the threshold) and the settings page.
- **Lifecycle:** exact payment, partial payment, duplicate observation, BTCPay restart recovery, and reorg retraction/re-inclusion all PASS.
- **Upgrade:** started the published v6.2.6.8 daemon with a fresh disposable chain, imported a disposable key, mined 19 blocks, paid invoice A (5 TRI) and confirmed the old index returned empty `getaddresstxids` and BTCPay kept the invoice New. Backed up the data directory, stopped the daemon, and rebuilt derived state with the pinned `dd4e10f` build. `getaddresstxids` then returned invoice A's txid, BTCPay settled invoice A, and a subsequent invoice B payment settled. This validates index rebuild/restoration from backed-up block data on a short isolated chain; it is not an in-place plugin-package upgrade test.
- **Host:** the official `btcpayserver/btcpayserver:2.5.0` image ships `Microsoft.AspNetCore.Mvc.NewtonsoftJson` 10.0.16 (DLL SHA-256 matches the NuGet 10.0.16 package), not the vulnerable 10.0.15 affected by GHSA-ffhp-5cmr-mj35. The source build still emits `NU1903` from `BTCPayServer.Common`'s 10.0.15 reference, but the application resolves 10.0.16.
- **SDK:** `global.json` pins .NET SDK 10.0.405 and `scripts/package-candidate.sh` rejects a different SDK, so `BUILD-INFO.txt` records the pinned version.

Upstream instructions: [BTCPay plugin packaging and local installation](https://docs.btcpayserver.org/Developers/plugins/publishing/).
