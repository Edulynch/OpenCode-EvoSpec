# 🖥️ EvoSpec in OpenCode

🌐 **English · [Español](opencode.ES.md)** · [EvoSpec](../README.md) ·
[17 actions](../README.md#actions) · [Migration](migration.md)

## ⚡ Connect the project

The explicit commands are in [source](standalone-cli.md#install-from-source) after v0.20.0.
If you use the plugin, follow the [migration steps](migration.md#switch) first.
In an empty or existing directory, preview the files before installing.

```sh
evospec init --agent opencode --dry-run
evospec init --agent opencode
evospec doctor
```

Look for `OpenCode actions readiness: READY`. Open OpenCode at that root.
The 17 commands live in `.opencode/commands/` and need no plugin. If the first list looks
empty, check the same server again after startup. Shared Codex skills have automatic invocation
disabled.

## 🎯 Try the workflow

- 📋 `/evospec.list` · Check existing Features before creating another.
- 🎯 `/evospec.specify Export expenses to CSV and preserve accented characters.`
- 🛠️ `/evospec.implement` · Request the agreed work once scope is clear.
- 🧪 `/evospec.test` · Check the CSV without editing the product or recording evidence.
- 🔎 `/evospec.review 001` · Substitute your Feature code and inspect the reports.

## 📥 Inspect existing work

Use `/evospec.adopt` with specific authorized files to preview their scope and limitations.
The current commands cannot approve adoption. Preserve originals and leave the proposal pending.

## 🔄 Resume

Use `/evospec.status` for a summary. Ask for just the missing task or criterion page.
Keep the CLI work handle within one conversation. If you lose it, inspect status and reconcile
the in-flight task before running it again.
Stop on permission denial. Grant only the necessary access at the same root. Check the
[compatibility matrix](migration.md#matrix) before requesting a protected decision.
