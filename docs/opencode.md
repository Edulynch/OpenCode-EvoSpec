# OpenCode V2 integration

> **Current operational boundary — Composed only.** AC4.R1–R3 and the scoped
> AC5 follow-ups are integrated. See [project status](../ROADMAP.md#current-focus)
> and [release readiness](release-readiness.md) for the current evidence and
> remaining gates. `NATIVE_E2E=NOT_QUALIFIED` applies to the complete current
> workflow. For release availability, see [uv distribution](standalone-cli.md#uv-distribution).

## Current Composed integration

EvoSpec's supported OpenCode workflow uses the `evospec_continuity` tool and
fourteen Composed slash commands:

| Command | Operation | Use |
| --- | --- | --- |
| `/evospec.constitution` | `constitution` | Consult governance, show requested history, or explicitly create or amend it. |
| `/evospec.adopt` | `adopt` | Inventory an existing project, propose exact historical adoption, or retrieve adopted history on demand. |
| `/evospec.specify` | `specify` | Initialize Composed continuity on a fresh root or add a Feature. |
| `/evospec.clarify` | `clarify` | Record a material decision against current Core state. |
| `/evospec.plan` | `plan` | Record a selected Feature's plan. |
| `/evospec.tasks` | `tasks` | Read or update the current Task list. |
| `/evospec.implement` | `implement` | Checkpoint, perform, and report eligible Task work. |
| `/evospec.use` | `use` | Read or explicitly change Feature selection. |
| `/evospec.change` | `change` | Record a correction or Feature change. |
| `/evospec.status` | `status` | Read the Composed projection. |
| `/evospec.verify` | `verify` | Run a supported criterion check and record its observed result. |
| `/evospec.pause` | `pause` | Persist a pause and optional detour. |
| `/evospec.resume` | `resume`, `reconcile`, `upgrade_markdown` | Recover, explicitly reconcile Markdown, or explicitly upgrade clean older Composed JSON-in-Markdown. |
| `/evospec.close` | `close` | Request separately guarded closure. |

The plugin exposes no State-era dispatcher or fallback. It does not install
`/evospec.init`, `/evospec.start`, `/evospec.continue`, `/evospec.review`,
`/evospec.converge`, `/evospec.context`, or a slash-command `doctor`. Status and
clarification always use Composed authority. A fresh root can start with
`/evospec.specify` or the first approved Constitution; reads never initialize,
select, resume, or recovery-write.
Missing, corrupt, mixed, diverged, cross-root, or ambiguous state is a stop,
not a reason to use another authority model.

Composed workflow state is `.evospec/continuity.json` plus managed Markdown
under `specs/`; all authority changes pass through the Core facade at the
current revision. Feature definitions live in `specs/<feature-directory>/spec.md` and
related managed documents; `specs/README.md` is a delimited navigation index,
not a second authority. A `.evospec/state.json` tree is incompatible and is
never read, recovered, converted, or removed. Preserve it unchanged; for
historical access, make a copy manually and use an older compatible version
only on that copy. There is no migrator. The explicit `upgrade_markdown` action
concerns only clean older Composed JSON-in-Markdown documents.

There is no `request_scoped_objective` tool, static-heading shortcut,
personal-task browser objective, Playwright verifier, or dedicated Windows
browser gate in the selected workflow. Use ordinary Composed criteria and the
supported verification contract; do not claim a browser result unless that
layer was actually exercised by an appropriate check.

The transactional integration registry still supports `evospec integrate opencode`,
provider refresh, and manifest-owned removal while preserving conflicts.
EvoSpec still distributes the packaged
plugin, fourteen command templates, one skill, and its Composed implementation
companion; it does not overwrite unmanifested or foreign resources.
CI results apply only to their recorded SHAs;
the complete current native workflow remains `NATIVE_E2E=NOT_QUALIFIED`.
See [release readiness](release-readiness.md) for exact-snapshot evidence.

Install the published [v0.7.0 uv wheel](standalone-cli.md#uv-distribution).
For development, [install from source](standalone-cli.md#install-from-source).
Existing v0.6.0 portable users can follow the [transition guide](standalone-cli.md#switch-from-v060).
Connect the target project with the intended runtime:

```text
cd <target-project>
evospec integrate opencode
```

Runtime installation never edits project registration. The plugin uses the
interpreter and package bound at integration time, not whichever `evospec`
is on PATH. Core starts outside the consumer root with Python isolation and
site initialization disabled. A trusted source checkout can also provide this
binding for development; keep it available and invoke EvoSpec with a Python
whose executable resolves to a regular file, not an opaque launcher alias.
When switching runtimes, explicitly [refresh the binding](#refresh-enrolled-projects).
To disconnect the project, run `evospec integrate opencode --remove`; it
removes only manifest-owned integration, not the runtime or workflow authority.
Reload in an idle or fresh host session rather than disrupting shared work.

### Refresh enrolled projects

Run `evospec integrate --refresh` in a project (or use `--project <path>`)
with the runtime the project should use. Successful explicit integration
or refresh enrolls that physical directory in the per-user locator; successful
removal unregisters it. A branch switch in the same directory keeps the
integration. Integrate each separate worktree explicitly; this does not copy
workflow authority or managed Feature documents.

```text
evospec integrate list
evospec integrate update --dry-run
evospec integrate update
```

The locator is version-independent and separate from the installed runtime:
`%USERPROFILE%\.evospec-integrations\projects.json` on Windows and
`~/.local/share/evospec-integrations/projects.json` on Linux. Listing and
dry runs do not write it or any project. Batch refresh only visits enrolled
directories, checking their identity, registration, manifest, and resources.
It reports and skips missing, redirected, replaced, incomplete, or conflicting
integrations and continues with the rest. Review skips individually; batch
refresh does not repair missing files or adopt a replacement directory.

`evospec doctor` reports the runtime version offline. It checks the nearest
directory with `.git` or `.evospec`, also recognizing `.opencode` in the
current directory only. Use `--project` to check an exact directory.
Automatic discovery stops before the home directory or filesystem root.
When no project is selected, its result is runtime-only.
Refresh an **OUTDATED** integration explicitly; a **CONFLICT
DETECTED** or **UNABLE TO VERIFY** result calls for manual review.

### Python criterion checks

For a `python-unittest` criterion, create the project's trusted virtual
environment **outside the project root** and install test dependencies
there. Verification fingerprints ignored and untracked files and rejects
symlinked inputs; adding `.venv` to `.gitignore` does not exclude it.
Activate the environment **before starting OpenCode** so the host inherits
its absolute `VIRTUAL_ENV`.

The permission request identifies the resolved interpreter and the exact
ordered arguments. The check runs in the project root and does not fall
back to the EvoSpec runtime, a PATH search, or an arbitrary Python command.
If the environment is missing or changes after approval, the check does not
run. Start OpenCode with the intended environment and request verification again.

### Adopt an existing project

Use `/evospec.adopt` or explicitly ask to adopt the project. Both begin with
read-only discovery; status never starts adoption. Only a root without a
Composed ledger or legacy State marker can adopt initially. For a governed
project, consult or explicitly amend its Constitution. Keep the original
framework and records intact; adoption does not convert, cut over, delete or
publish them.

1. **Select sources.** Discovery checks fixed layout markers and local Git
   identity. Inventory only authorized files, full local Git revisions or
   authorized local copies of public issues and PRs. A URL identifies a copy,
   not a Core fetch or authentication. Keep sensitive material out. Limit a
   proposal to 16 selectors, 64 KiB per original, 192 KiB total and 8 KiB of
   proposal metadata besides Constitution terms. Narrow the selection rather
   than truncate originals.
2. **Map and review.** Separate source claims, observations, gaps and proposed
   current terms. Retain exact locators, conflicting evidence, exclusions
   and unobserved sources; a checked item in a former task file is not an
   EvoSpec attempt. Review the complete Core proposal, including sources and
   digests, mappings, gaps, target paths and Constitution. Confirm separately
   using the [exact reply procedure](#confirm-a-scoped-decision); ordinary
   host permission is a separate gate.
3. **Recover and consult.** The journal publishes the approved Constitution,
   project decision and `specs/adoption-history.json` together. The immutable
   archive preserves exact source bytes, not current Feature or evidence
   authority. For interrupted publication, inspect status and use supported
   recovery with the exact revision and journal inputs. Retain conflicting
   bytes separately. Governed mandate and reconciliation journals retain the
   archive digest as a read dependency. An older adoption journal without a
   read set can recover only when recorded digests prove the archive,
   Constitution and project decisions unchanged. A lost completed reply may
   be recovered read-only only for the same observed exchange and committed
   revision; never blindly
   replay. Ordinary status exposes a Decision ID and archive digest. Request
   revision-bound history and a source page only as needed; offline exports
   can decode original bytes and verify their recorded digests.

When a historical gap affects current work, ask Core for impact on the exact
paths and research those sources first. If a current decision is still needed,
use the canonical question and complete path set in scoped clarification,
with the exact `supersedes` ID if replacing a rule. A subset cannot clear the
hold. A new rule neither rewrites historical findings nor authorizes unrelated
work. See the [adoption wire contract](agent-protocol.md#adoption-operation)
and the [packaged procedure](../evospec/resources/opencode/skills/evospec/IMPLEMENTATION.md#project-adoption).

### Project Constitution

Ask to see the Project Constitution or use `/evospec.constitution`. This reads
only the current terms; ask for history separately. A request to create or
amend it produces a proposal, not authority. Review the exact typed terms,
rationale, superseded ID (for an amendment), revision, and any checkpointed
Task. The same [confirmation procedure](#confirm-a-scoped-decision) applies.
Host write permission remains separate. Do not edit `specs/constitution.md`
or use `/evospec.clarify` to replace its admitted Decision.

Consult current terms before materially affected work. Report conflicts before
effects and use explicit amendment, replan/revalidation, or hold. The
[packaged guidance](../evospec/resources/opencode/skills/evospec/IMPLEMENTATION.md#project-constitution)
defines the approval and active-work procedure and links to the controlled
technical English profile. Deterministic adapter tests do not establish native
execution or that a permission prompt was displayed.

### Confirm a scoped decision

With `/evospec.clarify`, review the full proposal block in one normal scrollable
chat message: question and decision (up to 2,048 UTF-8 bytes each), project or
Feature scope, any decision it replaces, revision, and its `CONFIRM <code>`
command. Send only that command as a new plain reply in the same session.
Only surrounding spaces, tabs and line breaks are
ignored for the compact command; the full copy-and-paste confirmation remains
an exact-match alternative. Always use the latest proposal, even if a previous
one had identical wording. If any terms are missing, or the tool rejects the
reply as stale or ambiguous, ask to see a fresh full proposal. Do not confirm
from a collapsed tool summary, popup, or Native Form.

Host write permission is a separate check. A receipt records host-observed
session context, not proof of a human signature or permission to implement.
See [AC5 compact confirmation evidence](https://github.com/Edulynch/OpenCode-EvoSpec/blob/5b84b51aa5889ca54730dc80b5448c0506d66dc1/docs/ac5-compact-confirmation.md) for the
scoped qualification: an operator-reported Windows OpenCode 2.4.4 positive
interaction and deterministic negative regressions were accepted for PR #86.
The native negatives were rejected by the agent before adapter execution;
full native adapter/permission qualification is not established.

### Implement and recover within the current mandate

Natural language and `/evospec.implement` use the currently agreed eligible
scope; an explicit Task or Increment target narrows it. `--all` is a
compatibility spelling, not a requirement or additional authority. Reads do
not initialize or resume work. Follow the packaged skill's
[projection reuse rule](../evospec/resources/opencode/skills/evospec/SKILL.md#projection-reuse-and-stops).

For a previously completed Task projected `REPORTED` with an `input_changed`
stale receipt, under the same compatible mandate and no unresolved checkpoint,
refresh the exact linked criterion with `verify` if Core allows it. A `READY`
revalidation can require a new checkpointed attempt; explicit reopening is a
separate Task lifecycle event. Reconcile an unknown checkpoint with evidence
before any repeat. Never infer cancellation or broaden authority from a
report. The packaged [implementation guidance](../evospec/resources/opencode/skills/evospec/IMPLEMENTATION.md)
is the operational reference; acceptance and closure remain distinct.

For removal, `evospec integrate opencode --remove` removes only the owned
project integration, not the installed runtime or consumer authority. See
[standalone CLI](standalone-cli.md#supported-cli-surface).

### AC3 owner-native dogfood checklist

The [original owner checklist at the recorded source revision](https://github.com/Edulynch/OpenCode-EvoSpec/blob/5b84b51aa5889ca54730dc80b5448c0506d66dc1/docs/opencode.md#ac3-owner-native-dogfood-checklist-not-yet-executed)
is the checklist referenced by the Composed MVP contract. In a separately
authorized isolated fixture, use the host's already selected model and record
the exact host version and commit. Exercise default and narrowed work,
unknown-checkpoint reconciliation before retry, and resumption at the exact
return Task after a detour. Record only directly observed host permission
behavior. The historical host pin and automated fixtures are not current
native qualification; see [release readiness](release-readiness.md).

## Refresh after an EvoSpec upgrade

Refresh every provider previously registered for the repository:

```text
cd <path>
evospec integrate --refresh
```

The V2 manifest records exact resource paths and hashes. Refresh updates only bytes that still match the last recorded ownership hash, restores missing resources named in the manifest, and stops on unknown edits. It never replaces, migrates, or deletes an unmanifested V1 installation automatically.

## Existing V1 integration

V1 plugins, instruction files, and V2-overlapping commands or skills are not adopted as V2 resources. If the V2 manifest is absent, exact byte-for-byte V2 resources may be claimed without changing their contents; legacy EvoSpec markers and any other occupied resource destinations cause a conflict. Review and remove or relocate old EvoSpec V1 resources yourself only when that is appropriate, then run the V2 install. Unrelated OpenCode and Spec-Kit files remain untouched.

EvoSpec does not edit old `opencode.json` instruction references; any old entries remain user-owned configuration.

## Remove the integration

```text
cd <path>
evospec integrate opencode --remove
```

Removal deletes only resources named by a valid `.evospec/opencode-resources.json` manifest whose installed bytes still match the recorded hashes. It removes the V2 manifest and unregisters OpenCode using the same guarded writes and rollback as integration. Modified, unsafe, or unmanifested resources are preserved and reported as conflicts. Removal does not uninstall EvoSpec itself.

See the [CLI guide](standalone-cli.md#update-or-uninstall) for removing the
runtime separately, including the [v0.6.0 transition](standalone-cli.md#switch-from-v060).

## Doctor and recovery

`evospec doctor` is read-only. It reports the manifest, registration, and resource states. `CURRENT` means the V2 resources match the manifest. `MISSING` or `STALE` means an owned V2 resource needs refresh. `CONFLICT` or `UNREADABLE` means manual review is required; doctor does not repair files or choose a recovery action.

Use `/evospec.status` for current Core state. An exact pending checkpoint or
publication recovery uses the supported `/evospec.resume` procedure; `doctor`
does not choose it for you. Installation is not initialization. Use the
current Composed commands above, never a State-era fallback.

## Troubleshooting

### A command or skill is missing

Confirm OpenCode V2 is running in the integrated project and inspect `evospec doctor`. After installation or refresh, restart OpenCode if its current session has not reloaded the local plugin and resource directories.

### Integration reports a conflict

Run with `--dry-run` to see the conflicting resource paths. The integration will not overwrite a user edit, an unmanifested file, or an old V1 installation. Preserve any needed content, resolve the collision explicitly, then retry.

### Nothing changes

`CURRENT` means the V2 resource bytes and ownership manifest already match. With `--remove`, no changes means no manifest-owned V2 integration is installed.

### I want to remove only EvoSpec files

Run `integrate opencode --remove` from the project directory or pass it with `--project`. Removal leaves unrelated OpenCode resources, configuration, and Spec-Kit material untouched. Unmanifested V1 resources are never deleted automatically.
