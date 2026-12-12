# Security

## Scope and releases

Security fixes in this source snapshot do not change previously published artifacts.
The version in [`.project-version`](.project-version) does not imply a published release;
the v0.7.0 uv candidate is unpublished. Its GitHub Release requires the authorization
and validation gates in [release readiness](docs/release-readiness.md).

## Reporting a concern

Please do not post credentials, personal data, private repository contents, or sensitive exploit details in a public issue or discussion.

If GitHub Security > Report a vulnerability is available for this repository, use that private reporting route. Its availability has not been verified here; do not assume it is enabled. If it is unavailable, open only a minimal, non-sensitive public issue asking the maintainer for a private reporting channel. Do not send sensitive details until a private channel is confirmed. No security contact email is specified.

## Runtime and artifact boundaries

Use only the official versioned GitHub Release. Verify the selected wheel or sdist
against its unique `SHA256SUMS` entry before installing or building it. For the
[published v0.6.0 ZIPs](docs/standalone-cli.md#manual-archive-installation),
verify the ZIP before extracting. A manifest from the same release checks integrity;
it does not independently authenticate the publisher. No signing or notarization is claimed.
Do not force an executable collision or remove a path whose ownership is uncertain.
[Project integration](docs/opencode.md) is separate from runtime installation or removal.

This document does not assert a readiness approval, change repository visibility, or publish a release.
