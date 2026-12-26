# 🔁 Change integrations safely

🌐 **English · [Español](migration.ES.md)** · [EvoSpec](../README.md) ·
[Compatibility](#matrix) · [Switch](#switch) · [Rollback](#rollback)

<a id="matrix"></a>

## 🧭 Compatibility

| Build and mode | Entry point | Decision channel |
| --- | --- | --- |
| Source · OpenCode commands | `/evospec.status` | Proposals only. Use a trusted channel to apply. |
| Source · Codex skills | `$evospec-status` | Same limits as the explicit commands. |
| Source · terminal | `evospec review 001` | Separate interactive review and closure prompts. |

This branch removes the plugin, MCP, Direct, private confirmation and `direct --ordinary`.
The [published package][release] still uses the earlier adapters. It lacks `init`, individual
skills and terminal review. Adoption, governance decisions, policy changes, discontinuation and
selective verdicts remain pending. Neither chat nor permission to run a command can confirm them.

- 🔎 **Discovery** · [Isolated probes](../tests/explicit_native_smoke.py) found all 17 actions per
  host on Windows with OpenCode 2.6.7 and Codex CLI 0.180.0, separately and together.
- 🧪 **Scripted execution** · [CLI fixtures](../tests/test_explicit_workflow.py) use synthetic
  sessions. They check selection, evidence, permissions and recovery across three clients.
- 👤 **Human validation** · Discovery and scripted tests cannot establish live model execution,
  the appearance of a permission dialog or personal approval.

### 🔐 Check readers

Before writing new records, upgrade every reader, including teammates, automation and bound
interpreters. Verify the build commit. A development wheel can display the same version as a release.

| Record | Minimum source revision or compatible successor |
| --- | --- |
| Grouped terminal verdicts | [5237752][review] |
| `CLI_PYTHON_OBSERVED` evidence | [522a7e6][evidence] |

v0.20.0 rejects these records. Keep a reader compatible with the entire history.

<a id="switch"></a>

## 🔀 Switch

1. 📋 Finish reporting the task in its original session. Resolve pending publication.
   Stop writers and back up the whole directory including ignored files, `.evospec/`, `specs/`,
   configuration and local changes. Record the exact path and build.
2. 🔌 If previously installed, disconnect with the original executable.
   See the [previous guide][old]. Stop on conflicts. This build blocks retired registrations.
   Never delete manifests or configuration blocks by hand.
3. 🧰 Install the [source build](standalone-cli.md#install-from-source). At the original root
   choose [OpenCode](opencode.md) or [Codex](codex.md). Retire old automation calls.
   Check scope, permissions, session and revision before mapping supported operations to the
   [CLI](standalone-cli.md#ordinary-writes).
4. 🔍 Verify the same Feature, revision and evidence with `list` and `status`.

## 🩺 Refresh

Preview changes. Apply only if you recognize every managed file.

```sh
evospec integrate --refresh --dry-run
evospec integrate --refresh
evospec doctor
```

Save local edits on conflict. Compare each file with its original before restoring managed bytes.
Never force a refresh on a copied project.

<a id="rollback"></a>

## ↩️ Rollback

To disconnect one integration, select only its block. Inspect the preview before continuing.

```sh
evospec integrate opencode --remove --dry-run
evospec integrate opencode --remove
```

```sh
evospec integrate codex --remove --dry-run
evospec integrate codex --remove
```

Removal preserves history and unrelated configuration. Reload the host.
Before restoring a runtime, verify that it reads **all** records. Otherwise keep the compatible
reader. Restore a complete backup at its original root only after reconciling later work.
Never split or rewrite receipts.

[old]: https://github.com/Edulynch/OpenCode-EvoSpec/blob/v0.20.0/docs/standalone-cli.md
[release]: https://github.com/Edulynch/OpenCode-EvoSpec/releases/tag/v0.20.0
[review]: https://github.com/Edulynch/OpenCode-EvoSpec/commit/5237752b7698a4ce884c2a4f49ec7baaac42668a
[evidence]: https://github.com/Edulynch/OpenCode-EvoSpec/commit/522a7e6e0d346c0a907e3c754c07b13cb1fffce2
