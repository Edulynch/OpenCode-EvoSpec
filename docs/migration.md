# 🔁 Change integrations safely

🌐 **English · [Español](migration.ES.md)** · [EvoSpec](../README.md) ·
[Compatibility](#matrix) · [Switch](#switch) · [Rollback](#rollback)

<a id="matrix"></a>

## 🧭 Compatibility

| Build and mode | Entry point | Decision channel |
| --- | --- | --- |
| v0.22.0 · OpenCode | `/evospec.review 001` | Approve selected reports. Confirm closure in `/evospec.complete`. |
| v0.22.0 · Codex | `$evospec-review 001` | Approve selected reports. Confirm closure in `$evospec-complete`. |
| v0.22.0 · terminal | `evospec review 001` | Separate interactive review and closure prompts. |

**Development (#303).** Upgrade all readers and refresh both integrations before using
[advisor review](standalone-cli.md#independent-review). Existing auto projects inherit the
advisor default. To keep the previous workflow set `evospec integrate --global --reviewer INDEPENDENT_SESSION`.
Older clients cannot read schema 3 preferences or advisor receipts. Changing policy preserves history.

**v0.25.0** Upgrade all readers and run `evospec integrate --refresh`
before recording [chat decisions](standalone-cli.md#chat-decisions). Earlier builds can reject
new decision sources and cancellation receipts. To keep governance manual choose
`evospec integrate --approval manual` before upgrading. This also pauses delegated Feature decisions.

**v0.24.0** New projects inherit `auto`. Existing integrations keep their grants.
Update both hosts before [choosing an approval mode](standalone-cli.md#delegation).

**v0.23.2** Refresh the managed actions for shorter delegation prompts. Existing grants remain valid.

**v0.23.1** fixes delegated review of preparation materials when the title mentions real participants.
Existing v0.23.0 history and grants need no migration.

**v0.23.0** adds [chat and signed delegation](standalone-cli.md#delegation) as the eighteenth action.
Refresh the owned catalog on both clients. Before the first grant, upgrade every reader.
Older builds reject the new history even after revocation. Signed-only readers cannot read chat grants.
Revoke the grant in the current build to return to human decisions. Keep the audit history intact.

v0.21.0 removed the plugin, MCP, Direct, private confirmation and `direct --ordinary`.
The [v0.20.0 package][release] still uses the earlier adapters. It lacks `init`, individual
skills and terminal review. `NO_GO` remains outside the [chat review](standalone-cli.md#chat-review) flow.

In chat you trust the agent to relay your reply. Core checks the exact proposal and records
the intermediary. It cannot verify who replied. Check the selected count before approving.
If several tasks share a criterion, name the specific reports you want to approve.
Cancelling closure keeps the approvals. After an interruption check the recorded decisions
before asking again. Permission to run a command never counts as approval.

- 🔎 **v0.22.0 discovery** · [Isolated probes](../tests/explicit_native_smoke.py) found all 17 actions per
  host on Windows with OpenCode 2.6.7 and Codex CLI 0.180.0, separately and together.
- 🧪 **Scripted execution** · [CLI fixtures](../tests/test_explicit_workflow.py) use synthetic
  sessions. They check selection, evidence, permissions and recovery across three clients.
- 👤 **Human validation** · Discovery and scripted tests cannot establish live model execution,
  the appearance of a permission dialog or personal approval.

The [live Build trial](release-readiness.md#live-chat) used separate replies for approval
and closure. Keep one OpenCode session throughout.
See [global Kael trials](release-readiness.md#global-validation).

<a id="cancel"></a>

### Cancel an unused correction

[v0.22.0](standalone-cli.md#cancel-an-unused-correction) supports permanent
cancellation in either chat. Before writing a cancellation, update every reader to a build
that understands agent-relayed cancellation receipts and refresh the installed actions.
The v0.21.0 reader rejects these records with `CORRUPT_CONTINUITY`.
Use a compatible reader before attempting repairs and keep it available for rollback.

### 🔐 Check readers

Before writing new records, upgrade every reader, including teammates, automation and bound
interpreters. Verify the build commit. A development wheel can display the same version as a release.

| Record | Minimum source revision or compatible successor |
| --- | --- |
| Grouped terminal verdicts | [5237752][review] |
| `CLI_PYTHON_OBSERVED` evidence | [522a7e6][evidence] |
| Chat approval and closure | [a5dba89][relay] |
| Correction cancellation | [b588aea][cancel-reader] |

The published v0.20.0 cannot read the complete history. Even [a7402f8][prior] rejects
grouped chat approvals. Keep a reader compatible with the entire history.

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

For existing explicit integrations, update the runtime and refresh the action files together.
Preview changes. Apply only if you recognize every managed file. Reload the host afterward.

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
[prior]: https://github.com/Edulynch/OpenCode-EvoSpec/commit/a7402f860941e524c4bfae2a7bb3036e57ea6ee9
[cancel-reader]: https://github.com/Edulynch/OpenCode-EvoSpec/commit/b588aeaded35cd2767cbaacaed768982d397a4d2
[relay]: https://github.com/Edulynch/OpenCode-EvoSpec/commit/a5dba89c18773135c271ef2a81595714f078d485
