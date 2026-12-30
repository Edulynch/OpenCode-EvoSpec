# 🧩 EvoSpec in Codex

🌐 **English · [Español](codex.ES.md)** · [EvoSpec](../README.md) ·
[18 actions](../README.md#actions) · [Migration](migration.md)

## ⚡ Connect the project

The explicit skills are in [source](standalone-cli.md#install-from-source) for v0.27.2.
If you use MCP or Direct, follow the [migration steps](migration.md#switch) first.
In an empty or existing directory, preview the files before installing.

```sh
evospec init --agent codex --dry-run
evospec init --agent codex
evospec doctor
```

Look for `Codex actions readiness: READY`. Open Codex at that root.
The skills in `.agents/skills/` require explicit invocation. Start a fresh thread.
Codex must supply its own thread ID. Never set it manually. Setup leaves MCP settings and hooks
untouched.

In v0.26.0, `INDEPENDENT_ADVISOR` lets one thread finish with a fresh advisor for each action.
To require a separate session, run `evospec integrate --reviewer INDEPENDENT_SESSION`.
Add `--global` for the user default. [Review guide](standalone-cli.md#independent-review).

New projects inherit `auto`. Inspect `$evospec-delegation` for the effective policy.
On `AUTO_AVAILABLE` the host activates delegation before implementation. An independent reviewer can
approve eligible evidence, accept the Feature and close it. Without a reviewer the decision stays pending.
On `ADVISOR_UNAVAILABLE`, report the technical block without requesting manual acceptance.
For human confirmation use `evospec integrate --approval manual` at the root or
`evospec integrate --global --approval manual` for all inheriting projects.
Run `evospec integrate --approval inherit` to return to the user default.
See [precedence and migration](standalone-cli.md#delegation).

Ask `$evospec-adopt` to adopt selected files before creating a Feature. In v0.25.0,
[chat decisions](standalone-cli.md#chat-decisions) follow the project mode. Keep the
same thread for preview and publication. In manual mode inspect the text before confirming.

## 🎯 Try the workflow

- 📋 `$evospec-list` · Check existing Features before creating another.
- 🎯 `$evospec-specify Export expenses to CSV and preserve accented characters.`
- 🛠️ `$evospec-implement` · Request the agreed work once scope is clear.
- 🧪 `$evospec-test` · Check the CSV without editing the product or recording evidence.
- 🔎 `$evospec-review 001` · Substitute your Feature code and inspect the reports.

## 💬 Decide in the same thread

Ask `$evospec-review 001` to show the reports for the criteria you want to approve.
Check the project, revision, each selected report and the total. You can ask for more detail
or change the selection before replying. For example, “I approve the two reports just shown.”
Check the remaining count. To accept and close the active Feature, invoke `$evospec-complete`
and confirm that new proposal separately. Check for `CLOSED`.

The [chat flow](standalone-cli.md#chat-review) trusts Codex to relay your decision.
A new thread needs a new proposal. Cancel or leave the question unanswered to keep it pending.

## 🔄 Resume

Use `$evospec-status` for a summary. Ask for just the missing task or criterion page.
Report the result in the thread that began the task. In another thread, check selection with
`$evospec-use` before continuing.
Stop on permission denial. Grant only the necessary access at the same root. Check the
[compatibility matrix](migration.md#matrix) before requesting a protected decision.
