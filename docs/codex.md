# 🧩 EvoSpec in Codex

🌐 **English · [Español](codex.ES.md)** · [Back to EvoSpec](../README.md#codex)

Use the same Feature in Codex and OpenCode. Both read one project ledger and the same Markdown.
Each host keeps its own session. Finish reporting any in-flight Task before switching hosts.

> 🧪 **Source preview.** The published `v0.18.1` lacks this adapter. Start in a disposable project.
> A Codex confirmation can add provenance older Core builds cannot read. Use the same new build
> for both hosts before recording decisions. Removing the adapter preserves those records.

## ⚡ Connect a project

Start in the root of a trusted Git project. Install [uv](https://docs.astral.sh/uv/) and Codex first.
Use a fresh sibling folder for the Python environment. Keep it while the project uses the integration.

**🪟 PowerShell**

```powershell
uv venv --python 3.11 ..\evospec-codex-venv
..\evospec-codex-venv\Scripts\Activate.ps1
uv pip install git+https://github.com/Edulynch/OpenCode-EvoSpec.git@master
```

**🐧 Bash**

```sh
uv venv --python 3.11 ../evospec-codex-venv
. ../evospec-codex-venv/bin/activate
uv pip install git+https://github.com/Edulynch/OpenCode-EvoSpec.git@master
```

**🔌 In the same terminal**

```sh
evospec integrate codex --dry-run
evospec integrate codex
evospec doctor
```

If OpenCode is already connected, review `evospec integrate --refresh --dry-run`, then run
`evospec integrate --refresh` from this environment. Reopen both hosts after refreshing.
To add OpenCode for the first time, run `evospec integrate opencode`.

Look for `Codex readiness: READY`. Start a new Codex thread at the project root.
Codex loads the project's MCP settings only after you trust the project.
[Skills](https://developers.openai.com/codex/skills/) · [MCP settings](https://developers.openai.com/codex/mcp/)

## 🎯 Try it

```text
$evospec Show the current Feature, open Tasks and pending decisions.
```

In a new project, try `$evospec Define a report export and a review criterion for its README.`
Ask for implementation separately. When you return, ask what changed and which checks are missing.

| Tool | What happens |
| --- | --- |
| 🔎 `read` | Reads status, reviews, check targets and proposed decisions. |
| ✍️ `write` | Sends a change at the current revision. A stale write stops for a fresh read. |
| 🖐️ `decide` | Asks for confirmation of the exact proposal. Declining leaves it pending. |

Reviewing a report and accepting the whole Feature require separate confirmations.
The server can check a file or collect a review report. For Python or Node tests you can enter an
exit code and output digest in a form. EvoSpec labels that evidence as forwarded and unattested.
The adapter never runs your shell or records OpenCode shell observations.

## 🧹 Refresh or disconnect

- 🔄 After moving the project or updating the environment, inspect `evospec integrate --refresh --dry-run`
  and apply with `evospec integrate --refresh`. The binding includes machine-specific paths.
- 🛡️ EvoSpec owns `.agents/skills/evospec/SKILL.md` and one marked section of `.codex/config.toml`.
  Keep the generated binding local. Review conflicts manually. Existing settings outside the block stay intact.
- 🗑️ Run `evospec integrate codex --remove` in the project before deleting the environment.
  If OpenCode uses it too, keep the environment until you refresh or disconnect that host.
- 🩺 If the tools are missing, check trust, restart at the exact root and run `evospec doctor`.
  If your client declines forms or cannot provide a thread ID, stop and review the host settings.

<a id="coverage"></a>

## 🧪 Coverage

On Windows, Codex App Server 0.179.0 discovered the skill and used all three tools in a disposable profile.
The [repeatable test](../tests/codex_native_smoke.py) uses synthetic form replies and zero model turns.
Live agent behavior, interactive prompts and other Codex clients remain unverified.
See [release readiness](release-readiness.md#codex-preview) and [the tool contract](agent-protocol.md#codex-mcp).
