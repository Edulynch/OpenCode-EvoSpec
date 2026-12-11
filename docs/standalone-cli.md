# Standalone CLI

> **Current operational boundary — Composed only.** AC4.R1–R3 and the scoped
> AC5 follow-ups are integrated. See [project status](../ROADMAP.md#current-focus)
> and [release readiness](release-readiness.md) for the current evidence and
> remaining gates. `NATIVE_E2E=NOT_QUALIFIED` applies to the complete current
> workflow. See [native distribution](#native-distribution) for availability.

## Supported CLI surface

The CLI is not a second Composed lifecycle writer. The retained commands are:

- `evospec status` — read the Composed status projection.
- `evospec doctor` — read-only local integration diagnostic.
- `evospec integrate opencode`, `evospec integrate --refresh`, and
  `evospec integrate opencode --remove` — manage manifest-owned OpenCode
  resources while preserving unowned or modified files.
- `evospec version`, `evospec --version`, and `evospec -v` — print the same
  normalized version offline.

EvoSpec is not a package manager: it does not look up releases, update the
runtime, or uninstall it. See [native distribution](#native-distribution) for
the portable bundle and manual runtime operations.

There is no standalone CLI mutation parity for Composed workflow operations.
Use the installed OpenCode Composed integration for authority changes.
Status and doctor do not initialize or recover state. The old `ui` command
and embedded dashboard are not part of the v0.7.0 runtime.
In OpenCode, Constitution consultation, history, and proposal do not
initialize state. An explicitly approved [Constitution record](agent-protocol.md#project-constitution)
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

Install from the source checkout with Python 3.11 or newer. Keep the
interpreter environment outside the consumer repository root: verification
fingerprints ignored and untracked files as well as tracked inputs. A local
virtual environment is not implicitly excluded. See [release readiness](release-readiness.md)
for the distribution boundary:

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

No published PyPI package is claimed. The published v0.6.0 native archives
and the unpublished v0.7.0 installer candidate are described below.

## OpenCode Installation Utility

`integrate opencode` installs the packaged plugin, fourteen Composed commands,
skill and companion, tracked by `.evospec/opencode-resources.json`. It does not
edit `opencode.json`, add project Node dependencies, or initialize workflow authority.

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

After an EvoSpec upgrade, refresh all providers that were set up for this repository:

```text
cd <repository>
evospec integrate --refresh
```

The provider registry and per-resource ownership manifest are separate tool-owned state under `.evospec`; they do not alter lifecycle state. Refresh dispatches registered providers and recognizes a valid V2 manifest. It does not adopt or migrate V1 integration resources or infer an integration from arbitrary `opencode.json` configuration.

Remove manifest-owned V2 resources whose bytes still match their recorded hashes:

```text
cd <repository>
evospec integrate opencode --remove
```

Removal unregisters OpenCode. `--refresh` is provider-less and cannot be combined with `opencode` or `--remove`.

The utility stops on conflicts instead of overwriting unrelated files. An exact byte match to a packaged V2 resource can be claimed without rewriting it; all other unmanifested files remain conflicts. Unmanifested V1 resources are preserved and are never migrated or deleted automatically. OpenCode V2's native command surface and the provider-neutral agent protocol are documented in [opencode.md](opencode.md) and [agent-protocol.md](agent-protocol.md).

## Native Distribution

The [v0.6.0 release](https://github.com/Edulynch/OpenCode-EvoSpec/releases/tag/v0.6.0)
provides Windows and Linux x86_64 ZIPs for [manual installation](#manual-archive-installation).
The v0.7.0 candidate adds remote installers and is **not published**. macOS
and other architectures are outside this distribution. The native runtime
does not need Git or Python.

Expected installer and archive assets for v0.7.0:

| Platform | Installer | Archive | Entry points |
| --- | --- | --- | --- |
| Windows x86_64 | `install-evospec.ps1` | `evospec-0.7.0-windows-x86_64.zip` | `evospec.exe`, `evospec-agent.exe`, `evospec-agent-protocol.exe` |
| Linux x86_64 | `install-evospec.sh` | `evospec-0.7.0-linux-x86_64.zip` | `evospec`, `evospec-agent`, `evospec-agent-protocol` |

`SHA256SUMS` covers both installers and both ZIPs. A checksum from the same
release checks download integrity, **not independent publisher authenticity**.

### Remote installers (after v0.7.0 publication)

Save and inspect the installer from the official
[GitHub release](https://github.com/Edulynch/OpenCode-EvoSpec/releases); do not
pipe a download straight into a shell. Run it as your ordinary user. Windows
requires PowerShell 5.1 or newer and `curl.exe`. Linux requires a POSIX shell,
`curl`, `jq`, Info-ZIP `unzip`, and the usual GNU core utilities.
If local Windows script policy blocks the installer, use manual archive
installation rather than changing the policy.

```powershell
.\install-evospec.ps1
# Or explicitly select a published stable version:
.\install-evospec.ps1 -Version v0.7.0
```

```sh
sh ./install-evospec.sh
# Or explicitly select a published stable version:
sh ./install-evospec.sh v0.7.0
```

By default the script uses the latest published stable GitHub release from
`Edulynch/OpenCode-EvoSpec`. It verifies the platform ZIP against that release's
unique checksum before extracting, keeps the `evospec/` layout intact, and
prints the installed directory:

- Windows: `%LOCALAPPDATA%\EvoSpec\versions\vX.Y.Z\evospec`
- Linux: `$HOME/.local/share/evospec/versions/vX.Y.Z/evospec`

The installers register the `evospec` short command when safe:

- **Windows:** Appends the installed directory to your **user** PATH, keeping
  its existing entries in order. The current shell is not updated. Open a
  new shell from the desktop and run `evospec --version`. If the host still
  uses the old environment, sign out and back in, or use the full path.
- **Linux:** Creates `$HOME/.local/bin/evospec` as a symlink to the installed
  executable. No PATH change is made. If `~/.local/bin` is already on PATH,
  run `evospec --version` now. Otherwise try a new login shell that loads
  `~/.local/bin`; if it does not, use the printed full path.

Existing commands and registrations are left alone, including ones for older
versions. If a conflict or unsafe environment prevents registration, use the
printed full path; also use it if `evospec --version` selects a different
runtime. Neither installer edits profiles, the machine PATH, or OpenCode
projects. An existing target version is a refusal, not an overwrite. Install
only under the local, unlinked directories owned by your account.

### Manual archive installation

1. From the same official [versioned release](https://github.com/Edulynch/OpenCode-EvoSpec/releases),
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

To upgrade, install the new version alongside the old one. Run the new
executable by full path with `--project <project> integrate opencode` for a new
integration, or `--project <project> integrate --refresh` for an existing one.
An existing project remains bound to its old runtime until you explicitly
refresh it: the native plugin binding contains the absolute path to the
installed sibling agent executable. Refresh honors manifest ownership and
stops on conflicts. Restart OpenCode when necessary and check the binding with
`doctor` before removing the old bundle. Moving a bundle also requires explicit
refresh in each bound project.

To stop using a project integration, explicitly run
`evospec --project <project> integrate opencode --remove` while a runtime is
still available. Before removing a runtime, close processes using it and
refresh or remove any integration that still refers to it. Remove only a
matching registration: on Windows, delete the exact installer-added version
directory entry from **user** PATH; on Linux, remove `~/.local/bin/evospec`
only if it is a symlink to the executable in that version. Do not remove
unrelated commands or PATH entries. Then delete only the verified version
directory you installed (or the single manually unpacked bundle), not its
parent or other versions. Neither action removes project specifications or
workflow authority. See the
[OpenCode guide](opencode.md#current-composed-integration).

## Related Boundaries

The current CLI has no Semantic Lock commands; [State-era lock behavior](https://github.com/Edulynch/OpenCode-EvoSpec/blob/5b84b51aa5889ca54730dc80b5448c0506d66dc1/docs/semantic-locks.md) is historical. See [architecture](architecture.md) for current persistence and authority.
