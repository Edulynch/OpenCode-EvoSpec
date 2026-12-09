# GitHub-hosted CI

[Phase 4C validation](../.github/workflows/phase4c-validation.yml) and
[Phase 4C qualification](../.github/workflows/phase4c-qualification.yml) use only GitHub-hosted
`ubuntu-22.04` and `windows-2022` runners, with `contents: read` and SHA-pinned actions.

## Workflow behavior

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
candidate commit and see [release readiness](release-readiness.md) for the separate pre-publication gates.

## Historical self-hosted runners

The workflow no longer selects or depends on self-hosted runners. This CI migration does not delete
or deregister any existing runner; runner lifecycle and maintenance remain separate from workflow
execution.
