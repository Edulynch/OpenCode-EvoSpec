# Release Readiness

## Current distribution and decision

EvoSpec's source/package version is `0.6.0`, the owner-selected first-release
target (Python 3.11 or newer, MIT). See the [candidate notes](../CHANGELOG.md#060--first-release-candidate-unpublished).
The supported public installation remains a source checkout, not a published
native archive, installer or PyPI distribution. See the [CLI guide](standalone-cli.md#supported-cli-surface)
for source installation, the [OpenCode guide](opencode.md#current-composed-integration)
for the current fourteen commands, and the [roadmap](../ROADMAP.md#current-focus)
for integrated work and open evaluation criteria.

**RELEASE_GO=NO.** Exact-candidate qualification and publication approval
are pending. GitHub Releases were empty at the 2026-12-03 audit. The
tag inventory and external package registries were not independently audited;
do not infer their contents from source version or CI artifacts. The checked-in
native installers and build sources must not be advertised as public downloads
until matching assets have been published.

## Recorded exact-source CI evidence

[PR #92's exact-base CI run 47187386383](https://github.com/Edulynch/OpenCode-EvoSpec/actions/runs/47187386383)
is historical candidate-input evidence only. Neither that run nor the
reference below qualifies `0.6.0`; hosted CI must pass on the exact final
candidate commit.

Reference snapshot: master [`00875503b881b1d7c5f834e44d2406b809546ec7`](https://github.com/Edulynch/OpenCode-EvoSpec/commit/00875503b881b1d7c5f834e44d2406b809546ec7),
after [PR #91](https://github.com/Edulynch/OpenCode-EvoSpec/pull/91). The [postmerge push run 47158080934](https://github.com/Edulynch/OpenCode-EvoSpec/actions/runs/47158080934)
completed successfully: five jobs passed, two manual runner-smoke jobs were
skipped. This evidence belongs only to that source snapshot, not to a later
documentation commit or future tagged candidate.

| Gate | Evidence at the reference snapshot |
| --- | --- |
| Windows and Linux source validation | PASS: Python 3.11 source tests and typecheck. |
| Python distribution | PASS: wheel/sdist build and installed-artifact smoke on both platforms; audit of package metadata, MIT license, entry points and resources, rebuild wheel from sdist and exercise both wheels outside the checkout. |
| Native Windows x86_64 | PASS: bundle build/smoke, PowerShell installer tests, documented native bootstrap fixture, versioned archive validation. |
| Native Linux x86_64 | PASS: bundle build/smoke, POSIX installer tests, versioned archive validation. |
| Release-candidate assembly | PASS: both native archives, SHA256SUMS and installer scripts assembled as an internal Actions artifact. |
| Tag identity | SKIPPED: the reference workflow was an untagged push. |
| Manual runner smoke | SKIPPED by design on the push workflow; not a native-host qualification. |

The run listed three unexpired Actions artifacts at audit time, including
`release-candidate` (ID `15753205209`, GitHub-reported artifact digest
`sha256:863dc4d3eea638ab534c9d7b6c632a34923471680b5f10abb2885e977b57d106`).
These are artifact metadata observations, not independent downloads or
rehashing of individual asset contents. The release-candidate artifact contains
the native distribution set assembled by CI; wheel/sdist validation is a
separate job step, not a claim that those Python artifacts are public or in
that native archive set. See [CI behavior](self-hosted-ci.md).

## Expected 0.6.0 native release assets (not published)

- `evospec-0.6.0-windows-x86_64.zip`
- `evospec-0.6.0-linux-x86_64.zip`
- `SHA256SUMS`
- `install.ps1`
- `install.sh`

The Python wheel and sdist are built and validated separately; neither is
part of this five-file native set, and no PyPI publication is implied.

## Product and platform qualification boundaries

- **Current Composed workflow:** source/Core/protocol/adapter fixtures and
  reported longitudinal functional evidence are scoped. The compact
  confirmation qualification accepted a reported native positive and
  deterministic negatives; it did not qualify native negative adapter
  dispatch or the permission UI. See [AC5 evidence](ac5-compact-confirmation.md)
  and [#68](https://github.com/Edulynch/OpenCode-EvoSpec/issues/68). Complete native OpenCode E2E remains
  `NOT_QUALIFIED`. The Native CI jobs build/test bundles; they do not run
  the full model-driven OpenCode workflow.
- **Historical qualification:** Windows OpenCode v2.3.2 R3-B and second-Slice
  R5-C passed the separately approved proportional native checks
  ([T2 #36](https://github.com/Edulynch/OpenCode-EvoSpec/issues/36), [T3 #37](https://github.com/Edulynch/OpenCode-EvoSpec/issues/37)); normal read-only
  recovery across two independent sessions was reported in [T4 #38](https://github.com/Edulynch/OpenCode-EvoSpec/issues/38).
  Those State-era checks are historical, not qualification of the current
  Composed-only runtime.
- **Compatibility:** no automatic State migration, no cross-computer
  synchronization, and no claim of Windows physical power-loss durability.
  Existing supported Composed history is preserved; follow the explicit
  document upgrade contract, and do not downgrade after adding scoped
  decisions. EvoSpec is a trusted-local methodology, not a sandbox or
  cryptographic human-authentication boundary.
- **Distribution:** Windows/Linux x86_64 bundle and installer fixtures pass at
  the reference source. Complete install/update/uninstall/rollback acceptance
  of the final exact candidate and actual published-endpoint lifecycle have
  not been established. macOS distribution is deferred. Keep Python
  environments outside the consumer root.
- **Efficiency:** the exploratory pilot is not a controlled benchmark.
  Additional efficiency work is parked with two completed fixture baselines,
  no candidate, and unresolved termination of the third timed workload.
  No token or user-latency improvement is claimed. [PR #85](https://github.com/Edulynch/OpenCode-EvoSpec/pull/85)
  and [#78](https://github.com/Edulynch/OpenCode-EvoSpec/issues/78) remain on hold.

## Remaining first-release gates

The current readiness record is [#69](https://github.com/Edulynch/OpenCode-EvoSpec/issues/69), with evaluation
in [#68](https://github.com/Edulynch/OpenCode-EvoSpec/issues/68) and context in [#72](https://github.com/Edulynch/OpenCode-EvoSpec/issues/72).
[T6 #40](https://github.com/Edulynch/OpenCode-EvoSpec/issues/40) is the earlier assessment record, not current GO.

- [ ] Confirm the supported scope and resolve or obtain explicit owner
  acceptance of remaining qualification limits.
- [ ] Reconcile current documentation and changelog with the exact candidate.
- [ ] Qualify the exact final candidate commit and artifacts in hosted CI:
  tests/typecheck, Python package metadata/license/resources/entry points,
  installed wheel and sdist-rebuilt wheel, native archives/installers and
  checksums. Record the SHA-256 digests of all five candidate files for
  comparison after publication. Do not transfer PASS across SHAs.
- [ ] Establish final-candidate install/update/uninstall/rollback evidence
  within the declared platform matrix; distinguish controlled fixtures,
  local install results and public endpoint results.
- [ ] Record the exact tested OpenCode version and scope when claiming native
  compatibility. Any unqualified native/benchmark criteria remain explicitly
  unresolved unless the owner accepts a narrower release boundary.
- [ ] Obtain explicit owner release authorization. Final tagging and public
  verification are deferred; CI does not publish.

## Post-publication verification (deferred)

- Verify that the public release uses the approved annotated `v0.6.0` tag
  pointing to the exact approved candidate commit and that its
  `pyproject.toml` declares `[project].version = "0.6.0"`.
- Confirm the published native asset list contains exactly the five named
  files and download each. Independently compute SHA-256 for the downloads:
  compare archive digests with `SHA256SUMS` and all five files with the
  recorded exact-candidate digests.
- Verify the versioned public `install.ps1` and `install.sh` endpoints and,
  if designated latest, their `latest/download` aliases. Confirm that the
  installers resolve the intended release and exercise the supported
  installer paths on Windows/Linux x86_64 as applicable.

## Release Policy

Versions follow Semantic Versioning. Until `1.0.0`, incompatible changes can
occur in minor releases; patch releases remain backwards-compatible fixes.
A release tag must be an annotated `v<version>` tag whose version exactly
matches `pyproject.toml`. Create it only after the pre-publication gates pass
and the owner authorizes it. The release identity validator checks the
exact tag name, annotated object type and target at HEAD; it accepts PEP 440
prerelease strings by exact equality. It is read-only. The current CI builds
and validates candidates; it does not create tags or publish release assets.

The inspected reference source contains no `uv.lock`. Do not claim
lockfile-based reproducibility or change dependency authority during
release-only work without authorization.

## License Readiness - MIT

EvoSpec is licensed under the MIT License, declared through PEP 639 project
metadata and distributed in the root `LICENSE` file. `THIRD_PARTY_NOTICES.md`
records provenance and remains alongside the project license.
