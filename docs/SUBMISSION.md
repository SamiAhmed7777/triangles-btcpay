# Official Plugin Builder submission checklist

Source: [BTCPay Server — Package and publish a plugin](https://docs.btcpayserver.org/Developers/plugins/publishing/).

## Repository prerequisites

- [x] Publicly cloneable Git repository (`SamiAhmed7777/triangles-btcpay` is public).
- [x] Plugin metadata in the `.csproj`: `Product=Cryptographic Triangles`,
      `Description`, `Version=0.2.3`.
- [x] Stable assembly/plugin identifier `BTCPayServer.Plugins.Triangles`.
- [x] Dependency condition declared: `BTCPayServer >= 2.5.0`.
- [x] Clean Release build from committed source via
      `scripts/package-candidate.sh` (pinned .NET SDK 10.0.405 in `global.json`).
- [x] Tests committed and passing: Python fixtures (18), native .NET fixtures
      (26), plugin build, isolated lifecycle, and in-place plugin-package upgrade
      from the earlier candidate over an existing install.
- [x] User-facing installation/configuration documentation (README +
      `docs/PACKAGE-CANDIDATE.md` + `docs/E2E.md`).
- [x] Owner selected MIT; root [LICENSE](../LICENSE) added.
- [ ] Verify GitHub license metadata after merge and confirm applicable third-party notices for the distributed package.
- [ ] Logo, screenshots, and demonstration video for the directory listing.
- [x] Final release notes and version bump to 0.2.3 (draft release notes updated; publish after official Builder build verification).

## Plugin Builder steps (requires operator account)

1. Create/verify a Plugin Builder account and confirm its email address.
2. Choose **Create a new plugin**: unique slug, title, description, logo, video
   URL.
3. In **Settings**, set the Git repository URL, documentation URL, branch/tag,
   plugin directory `native/BTCPayServer.Plugins.Triangles`, and build
   configuration `Release`. Initialize the pinned dependency via the public
   recursive submodule checkout. The plugin directory accepts the .NET 10.0.4xx
   SDK band for Builder; repository-root packaging still pins 10.0.405.
   Verify the exact hosted SDK and package contents on the actual Builder run.
4. Create a build, review the resolved commit/manifest/version/compatibility
   range, and download the pre-release `.btcpay` package.
5. Upload that exact package to a disposable BTCPay Server 2.5.0 instance via
   Manage Plugins, restart, and re-test installation, configuration, upgrade and
   the main payment workflows. Fix source and rebuild if anything fails.
6. Add release notes, verify the compatibility range, and choose **Release**.
   Sign the manifest hash with the configured GPG key if signed releases are
   required.
7. Choose **Request Listing** for the public directory. Plugin Builder requires
   complete metadata plus verified email, GitHub, and Nostr accounts for every
   owner, a release summary, the BTCPay Server Telegram verification message,
   and a public review from a user who tested the plugin.

## Security review (separate-model, read-only pass)

A read-only security review of the plugin source and package workflow was
performed with a separate reviewer model (MiniMax-M3) against this branch diff;
the delegated subagent review failed on provider billing, so this review is
recorded as separate-model automated review rather than a human independent
audit. Reviewer scope: authz, SQL, RPC/SSRF, amount parsing, settlement,
packaging, workflow permissions, secrets. Results:

- **Confirmed and fixed:** `TriListener.CanonicalBlockAsync` previously returned
  zero confirmations for a transaction whose block hash did not match
  `getblockhash(height)`, and a zero confirmation threshold could mark it
  Settled. The listener now classifies evidence as Mempool, CanonicalBlock,
  NonCanonicalBlock or Unknown; `SettlementDecision.CanSettle` never settles
  non-canonical or unknown evidence, even at threshold 0, and has a native
  fixture regression test. Zero-confirmation settlement for mempool
  transactions remains the explicit threshold-0 policy.
- **False positive (verified safe):** the review reported the workflow as
  `contents: write`; the committed workflow is `permissions: contents: read`
  with `persist-credentials: false` on both checkouts and actions pinned by
  commit.
- **Verified safe:** `Triangles.InvoicePolicy.dll` comes from the repository
  `ProjectReference` built in the same clean checkout enforced by the packaging
  script; address allocation SQL is parameterized and store-scoped; the settings
  controller requires `CanModifyStoreSettings`; the RPC URI is administrator
  configuration, not request input; the package allowlist excludes host
  assemblies, configuration, environment files, credentials, and executable
  scripts; no shell/exec/eval/dynamic-load calls exist in the plugin source.
- **Accepted low:** RPC exception text may include a daemon-supplied error
  message in operator logs; it does not include the Authorization header and is
  not exposed in the package.
- **Operator warning:** threshold `0` settles mempool transactions immediately
  (zero-confirmation risk); non-canonical blocks and failed canonical checks do
  not settle.

## Remaining gates before any public release

- Operator acceptance of the separate-model security review (no human
  independent audit has been performed yet).
- Patched host verification: official `btcpayserver/btcpayserver:2.5.0` image
  ships `Microsoft.AspNetCore.Mvc.NewtonsoftJson` 10.0.16 (matches the patched
  NuGet package). The build now pins the patched package in Common and checks both restore graphs. Verify the deployed host independently. The
  plugin package itself ships no Newtonsoft.Json host assembly.
- No mainnet funds, production store, or public exposure during testing.
