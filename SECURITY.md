# Security

## Scope and releases

Security fixes in this source snapshot apply only to the source distributed from this repository.
Source installation remains the supported path. The version in [`.project-version`](.project-version)
does not imply a published release; the portable candidate is unpublished. Future distribution
requires the authorization and validation gates in [release readiness](docs/release-readiness.md).

## Reporting a concern

Please do not post credentials, personal data, private repository contents, or sensitive exploit details in a public issue or discussion.

If GitHub Security > Report a vulnerability is available for this repository, use that private reporting route. Its availability has not been verified here; do not assume it is enabled. If it is unavailable, open only a minimal, non-sensitive public issue asking the maintainer for a private reporting channel. Do not send sensitive details until a private channel is confirmed. No security contact email is specified.

## Runtime and artifact boundaries

The dashboard is intended for local loopback use and exposes read-only context. It is not designed for network exposure and does not authenticate local processes.

For a future authorized portable release, verify the selected ZIP against its matching record in
`SHA256SUMS` before extraction. A manifest from the same release checks integrity; it does not
independently authenticate the publisher. No signing or notarization is claimed. Runtime placement,
replacement, and removal are [manual](docs/standalone-cli.md#native-distribution).

This document does not assert a readiness approval, change repository visibility, or publish a release.
