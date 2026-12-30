# 🖥️ EvoSpec in OpenCode

🌐 **English · [Español](opencode.ES.md)** · [EvoSpec](../README.md) ·
[18 actions](../README.md#actions) · [Migration](migration.md)

## ⚡ Connect the project

The explicit commands are in [source](standalone-cli.md#install-from-source) for v0.26.1.
If you use the plugin, follow the [migration steps](migration.md#switch) first.
In an empty or existing directory, preview the files before installing.

```sh
evospec init --agent opencode --dry-run
evospec init --agent opencode
evospec doctor
```

Look for `OpenCode actions readiness: READY`. Open OpenCode at that root.
The commands live in `.opencode/commands/` and need no plugin. If the first list looks
empty, check the same server again after startup. Shared Codex skills have automatic invocation
disabled.

## 🎯 Try the workflow

- 📋 `/evospec.list` · Check existing Features before creating another.
- 🎯 `/evospec.specify Export expenses to CSV and preserve accented characters.`
- 🛠️ `/evospec.implement` · Request the agreed work once scope is clear.
- 🧪 `/evospec.test` · Check the CSV without editing the product or recording evidence.
- 🔎 `/evospec.review 001` · Substitute your Feature code and inspect the reports.

<a id="delegation"></a>

## Delegate review, acceptance and closure

In v0.26.0, `INDEPENDENT_ADVISOR` lets one thread finish with a fresh advisor for each action.
To require a separate session, run `evospec integrate --reviewer INDEPENDENT_SESSION`.
Add `--global` for the user default. [Review guide](standalone-cli.md#independent-review).

New projects inherit `auto`. Inspect `/evospec.delegation` for the effective policy.
On `AUTO_AVAILABLE` the host activates delegation before implementation. An independent reviewer can
approve eligible evidence, accept the Feature and close it. Without a reviewer the decision stays pending.
On `ADVISOR_UNAVAILABLE`, report the technical block without requesting manual acceptance.
For human confirmation use `evospec integrate --approval manual` at the root or
`evospec integrate --global --approval manual` for all inheriting projects.
Run `evospec integrate --approval inherit` to return to the user default.
See [precedence and migration](standalone-cli.md#delegation).

With Kael in OpenCode, replace `001` with your Feature code and ask in chat:

> Kael, use the active grant via `/evospec.delegation` for Feature 001. Have an independent
> reviewer check the evidence. If it supports approval, approve the reports, accept the
> Feature and close it. Show me the receipts and final status.

All three delegated decisions can proceed without further confirmation from you.
Expect a `DELEGATED` receipt for each action, zero pending reports and `CLOSED`. If the agent
asks for confirmation after a preview, check the active permissions and which workflow it
selected before proceeding. A preview alone leaves the decision pending. If the work requires
human judgment, decide in chat. A technical failure leaves the decision pending.

See the [Kael CLI trial](release-readiness.md#global-validation) and
[delegation limits](standalone-cli.md#delegation).

## 💬 Decide in the conversation

Ask `/evospec.review 001` to show all pending reports or choose a subset. Read the evidence and
check the total before approving. The agent reports the remaining count. Ask `/evospec.complete`
for the active Feature only when ready. Confirm acceptance and closure separately and check for
`CLOSED`. Cancelling at this point preserves previous approvals.

The [chat flow](standalone-cli.md#chat-review) trusts OpenCode to relay your decision.
A shell permission grants no approval. If the conversation loses its handle, stop and review again.

## 📥 Inspect existing work

Use `/evospec.adopt` with specific authorized files to preview their scope and limitations.
Complete adoption before the first Feature. Use the same handle for discovery, preview and
[publication](standalone-cli.md#chat-decisions). In manual mode inspect the text and reply in
the same conversation. In auto mode check the receipt and history.

## 🔄 Resume

Use `/evospec.status` for a summary. Ask for just the missing task or criterion page.
Keep the CLI work handle within one conversation. If you lose it, inspect status and reconcile
the in-flight task before running it again.
Stop on permission denial. Grant only the necessary access at the same root. Check the
[compatibility matrix](migration.md#matrix) before requesting a protected decision.
