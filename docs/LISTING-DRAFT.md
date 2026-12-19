# Plugin Builder listing and release notes — DRAFT

This is preparation material for review only. It is not a published release, a public listing request, an audit, or an authorization to use real funds. The final text must describe the exact tested official Builder archive.

## Proposed listing

| Field | Draft value |
| --- | --- |
| Title | Cryptographic Triangles (TRI) |
| Proposed slug (availability unverified) | cryptographic-triangles |
| Repository | https://github.com/SamiAhmed7777/triangles-btcpay |
| Documentation | https://github.com/SamiAhmed7777/triangles-btcpay/blob/main/README.md |
| Branch | main (pin and record the resolved reviewed commit) |
| Plugin directory | native/BTCPayServer.Plugins.Triangles |
| Build configuration | Release |
| License | MIT (owner-approved; see [LICENSE](../LICENSE)) |
| Assembly identifier | BTCPayServer.Plugins.Triangles |
| Candidate version | 0.2.1 (verify against the final build manifest) |
| Tested host | BTCPay Server 2.5.0 in a disposable environment; do not claim other versions have been tested |

**Short description:** Native BTCPay Server integration for Cryptographic Triangles (TRI).

**Long description:** Adds TRI as a BTCPay payment method with store-scoped invoice address allocation, payment links, checkout presentation, configurable confirmation policy and payment observation. The integration requires a compatible TRI node configured by the operator. The current development candidate has been exercised only in isolated test environments and is not approved for production use.

## Proposed release notes — 0.2.1 candidate

- Match the patched host MVC dependency during standalone Common builds and verify both restore graphs.
- Native TRI payment-method registration and checkout integration.
- Durable store-scoped invoice address allocation and confirmation configuration.
- Payment observation, duplicate detection, restart reconciliation and reorganization handling.
- Packaged plugin installation and in-place upgrade with preserved store and invoice state, as documented for previous test candidates.
- Cross-platform offline fixture tests and a pinned BTCPay Server build dependency.

PR #7 merged. Verify the patched candidate on the official Builder and test its archive before release. The declared dependency condition is at least BTCPay Server 2.5.0, but only 2.5.0 is recorded as tested. Check whether the compatibility range should be narrowed before release. No live-value payment, production store, or independent human security audit is claimed.

## Listing media plan (capture from verified disposable installation)

- Logo: use the project owner's approved TRI brand artwork, with permission to use it in the directory; do not invent a final logo or use BTCPay branding as an endorsement.
- Screenshot 1: plugin manager showing the loaded TRI plugin and version.
- Screenshot 2: store TRI settings using a synthetic store and sanitized configuration.
- Screenshot 3: synthetic invoice checkout showing TRI as a payment option.
- Screenshot 4: synthetic invoice lifecycle, with no real merchant, wallet, customer data, secrets, or funds.
- Demo video: show the exact candidate archive being installed on a disposable server, a synthetic store being configured, a synthetic invoice checkout, and the recorded isolated lifecycle results. Caption it as an isolated demonstration. Obtain actual screenshots and video rather than presenting mockups as evidence.

## Evidence and outstanding decisions

- [x] Owner selected MIT; standard license text with the owner-specified copyright attribution is included at the repository root.
- [ ] Verify GitHub detects MIT on the default branch after merge and verify rights and applicable third-party notices for the exact distributed archive.
- [x] PR #7 is out of draft, reviewed, all applicable checks passed for the exact head, merged without bypass, and main verified.
- [ ] An actual hosted Plugin Builder **unreleased** build has been produced. Record the exact source commit, SDK, manifest/version, compatibility, archive SHA-256, and sanitized build evidence.
- [ ] Install that exact archive via the plugin manager on a disposable compatible BTCPay instance; record configuration, lifecycle, restart, reconciliation, reorganization and upgrade test outcomes.
- [ ] Independent human security reviewer and operator approve the candidate; automated review is not a substitute for that approval.
- [ ] Listing media and final release notes reviewed against the tested candidate.
- [ ] Owner account verification and required community/public tester review completed by the relevant people, without impersonating them or fabricating evidence.
- [ ] Obtain separate, explicit authorization before releasing or requesting the public listing.

References: [submission checklist](SUBMISSION.md), [package-candidate evidence](PACKAGE-CANDIDATE.md), [BTCPay publishing documentation](https://docs.btcpayserver.org/Developers/plugins/publishing/).
