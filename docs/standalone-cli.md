# Standalone CLI

> **Current operational boundary — Composed only.** AC4.R1–R3 and the scoped
> AC5 follow-ups are integrated. See [project status](../ROADMAP.md#current-focus)
> and [release readiness](release-readiness.md) for the current evidence and
> remaining gates. `NATIVE_E2E=NOT_QUALIFIED` applies to the complete current
> workflow. See [uv distribution](#uv-distribution) for availability.

## Supported CLI surface

The CLI is not a second Composed lifecycle writer. The retained commands are:

- `evospec status` — read the Composed status projection.
- `evospec doctor` - read-only diagnostics. It checks the nearest directory
  with `.git` or `.evospec`, and recognizes `.opencode` in the current directory
  only. Auto-discovery stops before the home directory or filesystem root.
  `evospec --project <root> doctor` checks that exact root. If neither selects
  a project, doctor explicitly reports a runtime-only result.
- `evospec integrate opencode`, `evospec integrate --refresh`, and
  `evospec integrate opencode --remove` — manage manifest-owned OpenCode
  resources while preserving unowned or modified files.
- `evospec version`, `evospec --version`, and `evospec -v` - print the same
  normalized version offline.
- `evospec update` — check the official GitHub repository for its latest
  stable release and update an eligible uv tool installation. This is the only
  runtime update command; it does not take `--project`.

EvoSpec delegates runtime replacement to uv. It never automatically checks
for updates from version, status, or doctor. Project integration is separate.

There is no standalone CLI mutation parity for Composed workflow operations.
Use the installed OpenCode Composed integration for authority changes.
Status and doctor do not initialize or recover state. The `ui` command and
embedded dashboard, already absent in v0.7.0, are retired in the current CLI.
A ready integration on a fresh project may report
`Authority: UNINITIALIZED` and still be ready to start. This is not a failure.
In OpenCode, Constitution consultation or history does not initialize
state. An explicit, permission-gated [Constitution update](opencode.md#project-constitution)
can initialize a fresh Composed ledger without creating a Feature.
`/evospec.specify` can initialize without a Constitution or add a Feature to
the same ledger. State-era CLI lifecycle and schema-upgrade commands are retired.

If `.evospec/state.json` is present, including a corrupt or symlink marker,
stop and preserve its bytes/tree. The Composed runtime does not read, recover,
convert, or delete it. For historical access, make a preserved copy manually
and use a compatible older version only against that copy; no migrator exists.
The explicit Composed `upgrade_markdown` operation is not a State converter:
it only handles clean older Composed JSON-in-Markdown documents. There is no
dedicated static-heading or personal-task browser objective CLI path.

### Install from source

Install from a trusted source checkout with Python 3.11 or newer. If the
consumer project needs a separate test environment, see [Python criterion
checks](opencode.md#python-criterion-checks). See [release
readiness](release-readiness.md) for the distribution boundary:

```sh
git clone https://github.com/Edulynch/OpenCode-EvoSpec.git
cd OpenCode-EvoSpec
python -m pip install .
```

Then run retained read-only commands against the target project:

```text
cd <target-project>
evospec --version
evospec status
evospec doctor
```

No PyPI release is used. See the distribution options below.

## OpenCode Installation Utility

`integrate opencode` installs the packaged plugin, skill and companion, tracked
by `.evospec/opencode-resources.json`. The plugin registers all fifteen
[EvoSpec commands](opencode.md#current-composed-integration); there are no
installed EvoSpec command templates. Integration does not edit `opencode.json`,
add project Node dependencies, or initialize workflow authority.

Preview an installation:

```text
cd <repository>
evospec integrate opencode --dry-run
```

Apply the installation:

```text
cd <repository>
evospec integrate opencode
```

After confirming an EvoSpec runtime update, refresh the providers set up for this repository:

```text
cd <repository>
evospec integrate --refresh
```

The provider registry and per-resource ownership manifest are separate tool-owned state under `.evospec`; they do not alter lifecycle state. Refresh dispatches registered providers and recognizes a valid V2 manifest. It does not adopt or migrate V1 integration resources or infer an integration from arbitrary `opencode.json` configuration.
Refresh removes retired command files only when the manifest
owns their unchanged bytes, and preserves modified or foreign files.
If the CLI warns that the project operation completed but inventory is not
confirmed, the local install, refresh, or removal still exits with status `0`.
On Windows, the optional per-user index relies on Windows to enforce filesystem
access. EvoSpec does not inspect ownership or certify that other accounts
cannot modify the index. Keep the profile isolated using OS access controls;
the index locates projects but does not grant ownership of their resources.
If the OS denies access, EvoSpec reports the denial rather than resetting the
index. Explicit `integrate list` and `integrate update` exit with status `2`
if the index cannot be read safely.

Remove manifest-owned V2 resources whose bytes still match their recorded hashes:

```text
cd <repository>
evospec integrate opencode --remove
```

Removal unregisters OpenCode. `--refresh` is provider-less and cannot be combined with `opencode` or `--remove`.

The utility stops on conflicts instead of overwriting unrelated files. An exact byte match to a packaged V2 resource can be claimed without rewriting it; all other unmanifested files remain conflicts. Unmanifested V1 resources are preserved and are never migrated or deleted automatically. OpenCode V2's native command surface and the provider-neutral agent protocol are documented in [opencode.md](opencode.md) and [agent-protocol.md](agent-protocol.md).

## uv Distribution

Use these v0.9.2 examples once the official [stable v0.9.2 release](https://github.com/Edulynch/OpenCode-EvoSpec/releases/tag/v0.9.2)
is publicly available. For the previous release, use the [v0.9.1 CLI guide](https://github.com/Edulynch/OpenCode-EvoSpec/blob/v0.9.1/docs/standalone-cli.md#uv-distribution).
The wheel is the end-user install; the sdist is provided for source builds.
EvoSpec is distributed through GitHub Releases, not PyPI. Do not install by package name alone.

1. Save the wheel and `SHA256SUMS` from the same official stable release.
   Compute SHA-256 (`Get-FileHash -Algorithm SHA256` on PowerShell or
   `sha256sum` on Linux). Compare against the single record for the wheel's
   exact filename. Stop on a missing, duplicate or mismatched record.
   The manifest checks download integrity, not independent publisher authenticity.
2. With [uv](https://docs.astral.sh/uv/getting-started/installation/) installed,
   install the verified wheel as your ordinary user, outside the consumer project.
   EvoSpec needs Python 3.11 or newer; the example requests 3.11.

   ```text
   uv tool install --no-index --python 3.11 ./evospec-0.9.2-py3-none-any.whl
   ```

3. Confirm `evospec --version` matches the tag without `v`, and run
   `evospec doctor` outside a project. uv installs `evospec`, `evospec-agent`,
   and `evospec-agent-protocol` into its user executable directory. If necessary,
   locate it with `uv tool dir --bin` and invoke `evospec` by full path, or use
   uv's documented PATH setup and open a fresh shell. Inspect existing
   resolutions with `Get-Command evospec -All` in PowerShell or `type -a evospec`
   in Bash before updating any project. Do not force a name collision.

No project integration is installed or modified by these steps.

### Update or uninstall

- **Official Git or verified-wheel uv install:** Run `evospec update`. It checks the official
  repository's latest published stable GitHub release (GitHub's designation,
  not a search across tags), compares numeric versions and does nothing if
  current or ahead. It checks the uv receipt and launchers and proves the
  installed commit against the official tag, or the installed wheel against
  the official asset SHA-256 (falling back to the release's `SHA256SUMS`).
  Use a trusted uv executable on an absolute PATH outside the project.
  Git installs update to the exact Git commit behind the new release tag.
  Wheel installs stay on wheels: EvoSpec checks the current installed files
  against the official wheel even if uv recorded its hash. It uses the retained
  wheel when available, rejecting changed bytes; if absent, it downloads the
  official wheel for that version. It verifies the new release wheel before
  handing the exact local bytes to `uv tool install --offline --no-index`. This route
  needs neither Git nor a package index. Both routes preserve a recorded
  `link-mode = "copy"` and refuse unsupported options or executable conflicts.
  EvoSpec reports success only after verifying post-install provenance and
  running the absolute installed launcher. Don't run another installer
  against the same tool during the update.
- **Windows:** Exit `3` means no update started. Close any other EvoSpec
  processes and run the printed foreground command in the same PowerShell
  environment after the original launcher exits. The second command
  rechecks ownership and the selected release, then returns the update's
  verification result. No background process is started.
- **Other installs or manual wheel update:** Use the original installer
  for source checkouts, portable archives and custom environments. To update
  manually from a wheel, verify the newer local wheel and use the same
  `uv tool install` command above. Plain `uv tool upgrade evospec` retains a
  fixed source and is not a GitHub release lookup. If an automatic attempt
  fails or its result is unknown, inspect `uv tool list` and the exact
  executable's `--version` before retrying or repairing; do not force conflicts.
- **Project integrations:** After confirming the runtime version, run
  `evospec integrate --refresh` in each project (or
  `evospec --project <project> integrate --refresh`). Updating the runtime does
  not refresh project files or move [embedded Stack choices](opencode.md#technology-stack).
- **Uninstall:** Before removing the runtime, refresh enrolled projects to a
  different working runtime or explicitly remove their integrations with
  `evospec --project <project> integrate opencode --remove`. Then run
  `uv tool uninstall evospec`. This removes the uv-managed runtime and its
  launchers, not project integration files, specifications or workflow authority.

### Manual archive installation

The published [v0.6.0 release](https://github.com/Edulynch/OpenCode-EvoSpec/releases/tag/v0.6.0)
has portable Windows/Linux x86_64 ZIPs that do not need Git or Python.

1. From the official [v0.6.0 GitHub Release](https://github.com/Edulynch/OpenCode-EvoSpec/releases/tag/v0.6.0),
   save the ZIP for your platform and `SHA256SUMS`. Use a stable release
   tag, not a draft or prerelease.
2. Compute the selected archive's SHA-256 and proceed only if it matches the
   single record for that exact filename in `SHA256SUMS`. For example:

   ```powershell
   Get-FileHash -Algorithm SHA256 .\evospec-0.6.0-windows-x86_64.zip
   ```

   ```sh
   sha256sum evospec-0.6.0-linux-x86_64.zip
   ```

   A checksum from the same release checks integrity, not independent
   publisher authenticity. Stop on a mismatch or missing record.
3. Inspect the archive before extracting. Expect one top-level `evospec/`
   directory with the three launchers and `_internal/`. Reject paths that
   escape that directory, links, or other unexpected entries. Extract into a
   new trusted local directory outside the project, preserving executable
   permissions on Linux. Keep the bundle together, then run the executable
   by its full path with `--version` and compare the result with the release
   tag (without `v`). No PATH change is required.

### Switch from v0.6.0

1. Keep the v0.6.0 bundle intact while installing the verified new wheel. If
   a v0.6.0 command shadows uv, use the uv entry by full path and confirm
   its version. If uv refuses a collision in its executable directory, stop:
   identify the conflicting file and move or remove it only if you can prove
   it is a registration for your own old bundle. Do not overwrite it by force.
2. From the verified new runtime, use `--project <project> integrate --refresh`
   for each existing integration or `--project <project> integrate opencode`
   for a new one. The old project binding does not switch with shell PATH.
   Refresh honors manifest ownership and stops on conflicts; resolve these
   without deleting user resources. Check each binding with `doctor` and reload
   OpenCode if needed before retiring the old runtime.
3. Once no project or process uses the old bundle, remove only its known user
   PATH entry or launcher/symlink (if you configured one) and the single verified
   unpacked bundle. Leave other versions, unrelated files and user PATH entries,
   project specifications and `.evospec` authority untouched.

## Related Boundaries

The current CLI has no Semantic Lock commands; [State-era lock behavior](https://github.com/Edulynch/OpenCode-EvoSpec/blob/5b84b51aa5889ca54730dc80b5448c0506d66dc1/docs/semantic-locks.md) is historical. See [architecture](architecture.md) for current persistence and authority.
