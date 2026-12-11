# Release Readiness

## Current distribution and decision

The [v0.6.0 GitHub Release](https://github.com/Edulynch/OpenCode-EvoSpec/releases/tag/v0.6.0)
is published. The source/package version is `0.7.0`, derived from
[`.project-version`](../.project-version), and is an unpublished candidate
for [#107](https://github.com/Edulynch/OpenCode-EvoSpec/issues/107). See the
[CLI guide](standalone-cli.md#native-distribution) for public archive and
candidate installer instructions. No PyPI distribution is claimed.

**v0.7.0 publication is not authorized by this work.** Exact-candidate
qualification and a separate owner publication decision are pending. The
historical [#69](https://github.com/Edulynch/OpenCode-EvoSpec/issues/69) gate
snapshot is not the acceptance gate for #107. CI artifacts are not public
release downloads, and neither source tests nor bundle smoke qualify native
OpenCode execution.

## GitHub-hosted CI

[Phase 4C validation](../.github/workflows/phase4c-validation.yml) and
[Phase 4C qualification](../.github/workflows/phase4c-qualification.yml) use only GitHub-hosted
`ubuntu-22.04` and `windows-2022` runners, with `contents: read` and SHA-pinned actions.

- **Ordinary validation:** Pull requests and pushes to `master`, including docs/specs-only changes,
  run only the deterministic Python 3.11 unittest subset on both runners. This lane does not build
  or upload artifacts.
- **Targeted qualification:** Pull requests and pushes to `master` qualify when at least one changed
  path is outside `docs/` and `specs/`. `v*` tag pushes also qualify and check release identity.
  Qualification runs full unittest discovery, typecheck, wheel/sdist builds, and installed-artifact
  smoke on both runners. Native jobs build and validate the Linux and Windows x86_64 archives,
  exercise each exact archive through its installer fixture, smoke-test the extracted bundles, then
  upload the validated archives as `native-<platform>` artifacts.
- **Candidate assembly:** On qualifying pushes, same-repository pull requests, and full manual
  dispatches, the workflow assembles a `release-candidate` artifact with exactly five files:
  `install-evospec.ps1`, `install-evospec.sh`, both versioned platform ZIPs, and `SHA256SUMS`.
  The manifest covers the four payloads. The job downloads the artifact by ID and checks
  all five files byte for byte, verifies the manifest, and revalidates both archives.
  Fork pull requests skip assembly. Neither workflow publishes a release or creates a tag.
- **Manual dispatch:** In Phase 4C validation, `smoke_only: true` runs only the Linux and Windows
  runner checks (OS, X64 architecture, and `github-hosted` environment), logging identity metadata
  without secrets. `smoke_only: false` (the default) calls full qualification at the selected commit,
  without path filtering.

An ordinary CI measurement does not qualify a release. Run full qualification on the exact final
candidate commit and satisfy the separate [publication gates](#remaining-v070-candidate-gates).

The workflow no longer selects or depends on self-hosted runners. This CI migration does not delete
or deregister any existing runner. The tracked `ops/actions-runner` tooling is retained because
runner lifecycle and maintenance remain separate from workflow execution.

## Recorded exact-source CI evidence

The earlier #69 first-release snapshot recorded `G5=BLOCKED`,
`G6=NOT_QUALIFIED`, `G7/G8=DEFERRED_PUBLICATION`, and `RELEASE_GO=NO`.
GitHub Releases were empty at the 2026-12-03 audit; the tag inventory and
external package registries were not independently audited. This is
historical evidence, not the current distribution status.

[PR #92's exact-base CI run 47187386383](https://github.com/Edulynch/OpenCode-EvoSpec/actions/runs/47187386383)
is historical candidate-input evidence only. Neither that run nor the
reference below qualifies v0.7.0; hosted CI must pass on the exact final
candidate commit.

The frozen [#93](https://github.com/Edulynch/OpenCode-EvoSpec/pull/93)
snapshot `dbeea3df…` had G1–G3 PASS and a controlled G4 pass. Those historical
results do not transfer to the #69 candidate.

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
that native archive set. See [CI behavior](#github-hosted-ci).

## Expected v0.7.0 native release assets (not published)

- `install-evospec.ps1`
- `install-evospec.sh`
- `evospec-0.7.0-windows-x86_64.zip`
- `evospec-0.7.0-linux-x86_64.zip`
- `SHA256SUMS`

The Python wheel and sdist are built and validated separately; neither is
part of this five-file native set. `SHA256SUMS` covers the four payloads, not
itself. The installers are separate from the CLI; they do not integrate
projects, update existing bundles, or uninstall anything. Release-provided
checksums do not independently authenticate a publisher.
See [native distribution](standalone-cli.md#native-distribution).

## Product and platform qualification boundaries

- **Current Composed workflow:** source/Core/protocol/adapter fixtures and
  reported longitudinal functional evidence are scoped. The compact
  confirmation qualification accepted a reported native positive and
  deterministic negatives; it did not qualify native negative adapter
  dispatch or the permission UI. See [AC5 evidence](https://github.com/Edulynch/OpenCode-EvoSpec/blob/5b84b51aa5889ca54730dc80b5448c0506d66dc1/docs/ac5-compact-confirmation.md)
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
- **Distribution:** The reference installer results are historical. Verify
  the exact portable archives on Windows/Linux x86_64 and keep the runtime
  separate from the consumer root. macOS distribution is deferred.
- **Efficiency:** the exploratory pilot is not a controlled benchmark.
  Additional efficiency work is parked with two completed fixture baselines,
  no candidate, and unresolved termination of the third timed workload.
  No token or user-latency improvement is claimed. [PR #85](https://github.com/Edulynch/OpenCode-EvoSpec/pull/85)
  and [#78](https://github.com/Edulynch/OpenCode-EvoSpec/issues/78) remain on hold.
  [Mission C fixture evidence](https://github.com/Edulynch/OpenCode-EvoSpec/blob/5b84b51aa5889ca54730dc80b5448c0506d66dc1/docs/mission-c-execution-efficiency.md)
  is historical and is not a release gate or measured product improvement.

## Remaining v0.7.0 candidate gates

The candidate work is tracked in [#107](https://github.com/Edulynch/OpenCode-EvoSpec/issues/107),
with broader evaluation in [#68](https://github.com/Edulynch/OpenCode-EvoSpec/issues/68)
and the open roadmap in [#72](https://github.com/Edulynch/OpenCode-EvoSpec/issues/72).
[T6 #40](https://github.com/Edulynch/OpenCode-EvoSpec/issues/40) is the earlier assessment record, not current GO.

- [ ] Confirm the supported scope and resolve or obtain explicit owner
  acceptance of remaining qualification limits.
- [ ] Reconcile current documentation and changelog with the exact candidate.
- [ ] Qualify the exact final candidate commit and artifacts in
  [Phase 4C qualification](#github-hosted-ci):
  tests/typecheck, Python package metadata/license/resources/entry points,
  installed wheel and sdist-rebuilt wheel, native bundles, archive safety,
  both local installer fixtures and the five-file exact-byte candidate round
  trip. Record SHA-256 for all five candidate files. Do not transfer PASS
  across SHAs or substitute an ordinary CI measurement.
- [ ] Before publication, run a separate Windows standard-user smoke test
  without elevation using the exact final candidate's `install-evospec.ps1`,
  Windows x86_64 ZIP, and matching `SHA256SUMS`. Verify installation,
  `evospec --version`, and `evospec doctor` as that standard user. Record the
  candidate commit, SHA-256 digests, and smoke result. The GitHub-hosted Windows
  administrator smoke does not satisfy this gate.
- [ ] Verify unpacked final-candidate runtimes and offline version aliases on
   both platforms. Verify explicit manifest-scoped refresh after a runtime
   path change and distinguish isolated fixture, native host, and public
   asset evidence. Automated runtime lifecycle is out of scope.
- [ ] Record the exact tested OpenCode version and scope when claiming native
  compatibility. Any unqualified native/benchmark criteria remain explicitly
  unresolved unless the owner accepts a narrower release boundary.
- [ ] Obtain explicit owner release authorization. Final tagging and public
  verification are deferred; CI does not publish.

## Post-publication verification (deferred)

- Verify that the public release uses the approved annotated `v0.7.0` tag
  pointing to the exact approved candidate commit and that its
  `.project-version` contains exactly `v0.7.0` (no newline or BOM).
- Confirm the published native asset list contains exactly the five named
  files and download each. Independently compute SHA-256 for the downloads:
  compare the four payload digests with `SHA256SUMS` and all five files with
  the recorded exact-candidate digests.

## Release Policy

Versions follow Semantic Versioning. Until `1.0.0`, incompatible changes can
occur in minor releases; patch releases remain backwards-compatible fixes.
A release tag must be an annotated `v<version>` tag whose version exactly
matches `.project-version`. Create it only after the pre-publication gates pass
and the owner authorizes it. The release identity validator checks the
exact stable tag name, annotated object type and target at HEAD. Alternate
spellings, prereleases and build metadata are refused. It is read-only. The current CI builds
and validates candidates; it does not create tags or publish release assets.

The inspected reference source contains no `uv.lock`. Do not claim
lockfile-based reproducibility or change dependency authority during
release-only work without authorization.

## License Readiness - MIT

EvoSpec is licensed under the MIT License, declared through PEP 639 project
metadata and distributed in the root `LICENSE` file. `THIRD_PARTY_NOTICES.md`
records provenance and remains alongside the project license.
