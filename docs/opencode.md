# OpenCode V2 integration

> **v0.10.0 workflow.** See [project status](../ROADMAP.md#current-focus)
> and [release readiness](release-readiness.md) for the current evidence and
> remaining gates. `NATIVE_E2E=NOT_QUALIFIED` applies to the complete current
> workflow. For release availability, see [uv distribution](standalone-cli.md#uv-distribution).

## Current Composed integration

EvoSpec's supported OpenCode workflow uses the `evospec_continuity` tool and
seventeen Composed slash commands:

| Command | Operation | Use |
| --- | --- | --- |
| `/evospec.constitution` | `constitution` | Consult, create or amend in plain language. |
| `/evospec.stack` | `stack` | Consult agreed technology choices, or explicitly define, amend or separate them in plain language. |
| `/evospec.adopt` | `adopt` | Discover an existing project's sources, adopt bounded history, or consult it. |
| `/evospec.specify` | `specify` | Initialize Composed continuity on a fresh root or add a Feature. |
| `/evospec.clarify` | `clarify` | Record a material decision against current Core state. |
| `/evospec.plan` | `plan` | Organize pending Increments and Tasks, refine the approach, or bind a check. |
| `/evospec.review` | `review` | Assess requirements, work, and evidence without changing them. |
| `/evospec.implement` | `implement`, `verify` | Start or continue agreed work and verify it. |
| `/evospec.test` | Project tools | Exercise implemented behavior with isolated data; no workflow or product edits. |
| `/evospec.converge` | `converge`, `implement`, `verify` | Correct gaps in the agreed scope and recheck without completing. |
| `/evospec.policy` | Native `approval_policy` | Set the [project policy](agent-protocol.md#project-approval-policy-v1) with `STANDARD\|GROUPED\|EXPLICIT FEATURE_ID REVISION`. |
| `/evospec.discontinue` | Native `discontinue` | Record cancellation or NO-GO without acceptance. |
| `/evospec.complete` | Native `complete` | Explicitly accept and close the active Feature in one transaction when current evidence and host permissions allow it. |
| `/evospec.list` | `list` | List all Features and their states without selecting any. |
| `/evospec.status` | `status` | Read the Composed projection. |
| `/evospec.use` | `use` | Read or explicitly change Feature selection. |
| `/evospec.change` | `change` | Record a correction or Feature change. |

Start with `specify → implement → complete`. Constitution and Stack are optional; so are
`clarify`, `plan`, `review`, `test`, and `converge`. A bare `/evospec.plan` requests registration
of a clear initial plan, subject to normal host permissions. Preview requests
and unchanged existing plans stay read-only. Plan can add or refine pending
Increments and Tasks as work grows without dispatching them. Review can be used
before or after implementation; use an explicit convergence or change request
to act on findings. For clarification, state the decision in plain language
or use `/evospec.clarify`; only unresolved material choices need a question.
A bare `/evospec.clarify` asks the agent to analyze the active specification
against existing decisions and constraints. It can finish without questions.
Only choices that affect user-visible behavior, scope or acceptance need an
answer. Technical methods and test matrices belong in Plan.

An explicit Clarify request includes saving material Feature questions
and their lettered options inside the existing notes block in `spec.md`
before asking. Read-only requests, host denials and conflicting edits
leave unsaved items visible in chat. Reopening Clarify presents the same
options before a new letter can be applied. A sufficient specification
requires no notes edit, decision or automatic transition to Plan.
Compact status exposes `open_question_count`
when present. These advisory notes never grant approval or block work. The
agent records agreed decisions through Core, applies agreed criterion changes
by ID and checks both before clearing the question and its options. A new session
can recover remaining questions by reading the specification.

Before asking, the agent checks current decisions with `status` and
`data: {"decision_view":"current"}`, following `decision_next_offset` as
`decision_offset` at the same revision. It checks relevant state transitions,
failure paths and recovery together. It keeps the Feature-local question
label in the agreed question text. Compact status supplies `feature.next_question_id`
without a history read. Reuse pending labels. After a reply, reuse complete
reads only while the session, selection, revision and relevant inputs match.
Stale state requires a fresh read before recording the agreement.

The conversation uses the user's language and compact comparison tables.
A single letter answers only the options visibly attached to the current
question. After an answer the agent checks related criteria and continues
with remaining material choices. The closing summary separates earlier
agreements from decisions made in this session. There is no mandatory round
of questions or automatic transition to Plan.

Specify observable behavior without choosing tests or file layout. Plan or
implementation can bind an unbound criterion without changing its meaning.
An unbound, missing, stale, or insufficient check does not pass. Implementation
can prepare a direct Task automatically; Increment Tasks need explicit links
to their own criteria.
The former `tasks`, `verify`, `pause`, and `close` slash commands have no aliases.
A request to stop does not change workflow state or persist a pause. New pauses
and detours are not created. Recover an existing legacy pause or detour only
through internal recovery for its saved checkpoint. The plugin has no State-era
dispatcher or fallback. Status and clarification always use Composed authority.
A fresh root can start with `/evospec.specify` or the first approved
Constitution; reads never initialize, select, resume, or recovery-write.
Missing, corrupt, mixed, diverged, cross-root, or ambiguous state is a stop,
not a reason to use another authority model.

Composed workflow state is `.evospec/continuity.json` plus managed Markdown
under `specs/`; all authority changes pass through the Core facade at the
current revision. Feature definitions live in `specs/<feature-directory>/spec.md` and
related managed documents; `specs/README.md` is a delimited navigation index,
not a second authority. A `.evospec/state.json` tree is incompatible and is
never read, recovered, converted, or removed. Preserve it unchanged; for
historical access, make a copy manually and use an older compatible version
only on that copy. There is no State converter.

### Refreshing Composed Markdown

To update the layout of clean Feature documents, explicitly ask
EvoSpec to refresh the project's Composed Markdown. The existing permissioned
`upgrade_markdown` action checks the current revision and admitted bytes
before writing. Preserve and reconcile legitimate unadmitted edits first;
do not reset documents to force a refresh. Ordinary reads and installing a
new version do not refresh project documents. The refresh does not accept
work, reset evidence, or rewrite the Constitution or Stack.

New specifications put agreed increments before acceptance scenarios.
New plans can use headings for approach, phases and verification. Refresh
preserves existing plan prose, notes, decision history and current Spec text.
It moves the managed progress block above Task definitions and updates its
snapshot. Large files may retain a compact snapshot or defer the layout
change to preserve authored content.

#### What changes on refresh

- **README** links to the Constitution and Stack when present. A refresh
  restores missing project links in the managed index. Each Feature has
  short links to its specification and tasks.
- **Spec** shows the outcome and existing journeys before the criteria.
- **Plan** lists agreed increments above the authored approach when there
  are several. Their order alone does not establish dependencies.
- **Tasks** puts the next review action near the totals. Each shared
  criterion counts once. Review each reported Task separately.
- **Decisions** links to the current Constitution. Expand the history
  for the original text, including its line breaks.
- **Constitution and Stack** retain the exact approved content. Request
  an editorial proposal separately if the writing needs work.

Update the runtime and refresh its OpenCode resources before refreshing
documents. Older readers may reject wrapped records or multi-line index
entries. Back up the managed Markdown and continuity state together.
Afterwards, check status and compare the open work, decisions and evidence.
Repeating the refresh with unchanged inputs should leave the revision alone.

#### Editing a document

For plain Markdown, aim for 80 columns including indentation. The index
places navigation and identity below each title. In a Feature document
marked `evospec-flow`, three leading spaces continue the preceding line
with one space. Keep that indentation when editing wrapped prose. Use a
blank line for a new paragraph. Fences, notes and generated progress have
their own rules. Keep exact literals and historical documents intact.

For an editorial rewrite, request a proposed diff separately. Check the
scope, exceptions, phases and verification steps before adopting it.
Author short scenario titles followed by a colon and an observable outcome.
Without a title the checklist points to related work. Record approved public
observations in notes, including what remains untested. Core retains private
reports and the exact review history.

Read the Task checklist first. T001 and AC01 link to the underlying Task
and criterion. US01 identifies an existing increment. These labels follow
document order and can change. Use canonical IDs for operations. A shared
criterion counts once, while each Task still needs its own evidence.
A reported result, a verified check, a human verdict and Feature closure
are separate events. Use status for the latest state between publications.

There is no `request_scoped_objective` tool, static-heading shortcut,
personal-task browser objective, Playwright verifier, or dedicated Windows
browser gate in the selected workflow. Use ordinary Composed criteria and the
supported verification contract; do not claim a browser result unless that
layer was actually exercised by an appropriate check.

The transactional integration registry still supports `evospec integrate opencode`,
provider refresh, and manifest-owned removal while preserving conflicts.

### Discontinue a Feature

To stop delivery, inspect `/evospec.status` and run the command yourself. Replace the placeholders
with the active Feature ID and revision. Choose one outcome and give a short reason.

```text
/evospec.discontinue NO_GO FEATURE_ID REVISION Cost exceeds budget
/evospec.discontinue CANCELED FEATURE_ID REVISION Request withdrawn
```

This is permanent. Check [the discontinuation rules](agent-protocol.md#discontinuation)
before proceeding.

### Integration resources

EvoSpec installs the OpenCode plugin, the EvoSpec skill and its implementation
companion. The plugin registers all seventeen commands. Fourteen submit the
slash request and attachments through the normal session and its selected
agent. Complete, Policy and Discontinue use native handlers.
Refresh removes the previous command templates only when the manifest owns
their unchanged bytes. A modified or unowned template with a conflicting
name blocks refresh; unrelated commands are preserved.
CI results apply only to their recorded SHAs;
the complete current native workflow remains `NATIVE_E2E=NOT_QUALIFIED`.
See [release readiness](release-readiness.md) for exact-snapshot evidence.

Install the verified [v0.10.0 uv wheel](standalone-cli.md#uv-distribution) once
the stable release is available. For development, [install from source](standalone-cli.md#install-from-source).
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

### Try the source candidate

Use a trusted checkout at the candidate revision, a disposable project, and
an isolated profile/session. Do not replace a published installation or use
an existing project's workflow state. From the source checkout, with a
resolvable Python 3.11+ interpreter in an environment outside the trial
project, run:

```text
python -m evospec.cli --project <trial-project> integrate opencode --dry-run
python -m evospec.cli --project <trial-project> integrate opencode
python -m evospec.cli --project <trial-project> doctor
```

Keep that checkout and interpreter available. For an already integrated
disposable project, preview and refresh instead:

```text
python -m evospec.cli --project <trial-project> integrate --refresh --dry-run
python -m evospec.cli --project <trial-project> integrate --refresh
python -m evospec.cli --project <trial-project> doctor
```

Keep the host's selected model. This standard-library trial does not need
an activated virtual environment. In the trial session:

```text
/evospec.constitution Build a small, offline calculator and keep it simple.
/evospec.stack Use the Python standard library and unittest.
/evospec.specify Add calculator.clamp(value, low, high): return low or high outside the interval and the value inside it.
/evospec.implement
/evospec.complete
/evospec.status
```

For an empty Python project, a suitable check is `tests.test_calculator`
with real unittest cases for below, above, and inside the interval. No manual
plan or Task is needed. Confirm the check ran, the Feature is `CLOSED`, and
`/evospec.implement` later reports unchanged completion rather than replaying work. If
implementation was already reported and evidence is pending, Implement can
verify under the same mandate without another implementation attempt. This
source trial does not qualify the installed wheel or full native execution.

### Refresh enrolled projects

Run `evospec integrate --refresh` in a project (or use `--project <path>`)
with the runtime the project should use. Successful explicit integration
or refresh enrolls that physical directory in the per-user locator when it
can be updated; successful removal unregisters it under the same condition.
[Locator warnings](standalone-cli.md#opencode-installation-utility) do not undo
a successful local operation. A branch switch in the same directory keeps the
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

<a id="skill-discovery"></a>

### 🔎 Why is the OpenCode skill list empty?

OpenCode can answer `skill.list` while it is still loading project skills. You may see an empty
list or just the built-in skills. Each `--standalone` command starts a fresh private server, so
repeating it can give you the same early result.

**Check the project on one running server.** If you only installed Codex, see the note below.
Otherwise, open PowerShell 7 at the root of your trusted project. This check uses the default
[background service](https://opencode.ai/docs/cli/#background-service). If you have disabled it,
use `opencode api --server <url> skill.list` with the same trusted server URL in every iteration.
Keep the directory parameter so a server started elsewhere checks the right project.

```powershell
$root = (Get-Location).ProviderPath
$expected = (Resolve-Path -LiteralPath '.opencode/skills/evospec/SKILL.md' -ErrorAction Stop).ProviderPath
for ($i = 0; $i -lt 12; $i++) {
    $json = opencode api skill.list --param "location[directory]=$root"
    if ($LASTEXITCODE -ne 0) { throw "OpenCode API failed" }
    $result = $json | ConvertFrom-Json -ErrorAction Stop
    if ($result.location.directory -ne $root) { throw "Unexpected project" }
    $skill = @($result.data | Where-Object id -eq 'evospec')
    if ($skill.Count -eq 1 -and $skill[0].path -eq $expected -and $skill[0].autoinvoke -ne $false) {
        $skill[0] | Select-Object id, path
        break
    }
    Start-Sleep -Milliseconds 200
}
if ($i -eq 12) { throw "Check evospec doctor and the OpenCode server" }
```

- ✅ **With OpenCode installed in the project**, look for one `evospec` entry from
  `.opencode/skills/evospec/SKILL.md`. This copy takes [precedence](https://opencode.ai/docs/skills/#precedence)
  even when Codex Direct or MCP is present.
- 🧩 **With only Codex installed in the project**, the file lives in
  `.agents/skills/evospec/SKILL.md`. OpenCode registers it with `autoinvoke: false` so it stays
  out of the model's automatic list. To connect OpenCode too, run `evospec integrate opencode`.
- 🩺 **Still missing?** Run `evospec doctor` to check the local files offline. If they are current,
  check the server address, project directory and skill permissions before changing any files.

### Python criterion checks

For a standard-library `python-unittest` criterion, no activation is needed:
the adapter uses the absolute Python already bound to the EvoSpec integration,
outside the project. It does not search `PATH` for Python. If tests need third-party
dependencies, activate a trusted virtual environment **outside the project root**
before starting OpenCode. An invalid inherited activation is not silently ignored.

The permission request identifies the interpreter, its executable digest, and
the exact ordered arguments. The check runs in the project root. A changed
interpreter or activation after approval stops the check or receipt.
Checks are observations of the exact linked Task and criterion. Unrelated
files and integration refreshes do not invalidate earlier receipts.

### Reuse objective tool results

When defining and planning criteria, prefer an objective check that proves the
expected behavior at the right layer. A browser probe can be objective; reserve
subjective review for actual judgment. Resolve material uncertainty before
dispatch, and don't silently change an existing criterion to fit available evidence.

An `observed-shell` criterion binds a literal command whose exit status tests
the agreed outcome. For example, an existing project browser probe can check a
Compose-served app. Run that check in the foreground using the host's shell
tool with the repository as its explicit working directory. `verify` reuses a
single matching result from within that Task's checkpoint. If the criterion
changed or needs a fresh observation, prepare the current check with
`verify` `phase: "prepare"`, run the check, then call `verify` normally.
Preparation is read-only; accepting the receipt still uses the host's
evidence-write permission. Neither route repeats implementation.

EvoSpec binds the result to the exact command and checkpointed Task. It
records the exit code, output digest and host references, not raw logs. A
background, interrupted, truncated or unsupported result, later intervening
tool effects, and bare claims do not establish PASS. This is an observation of
the recorded run, not a guarantee of later runtime health or an audit of
external changes. For visual judgment or other subjective criteria, use `review`.

For an open Feature, completion requires an `artifact-present` receipt's
exact file to still match its recorded digest. A missing, changed, or unsafe
artifact blocks completion without replacing the receipt or changing closed history.

Implement continues agreed eligible Tasks across Increments. A current
successful result can unblock a dependency while its checks are pending.
During Implement, Verify, or Review, inspect existing evidence first. Use a
current Task-local receipt as-is, or record an eligible existing observation via
`verify`; no additional run or workflow approval is needed. Host permission
still applies to evidence writes, and `review` itself is read-only. An
implementation report is not a check. Leave insufficient, failed, stale or
conflicting evidence unresolved; don't borrow another Task's receipt or
reclassify the criterion. Implement continues other eligible work and leaves
subjective verdicts for Review.
If no Task is eligible, Implement can check a reported Task's own demonstrable
behavior even when a peer is blocked. If the first suggested check still
needs later effects, leave it pending and consider the other advisory checks
for that Task.

Start with `/evospec.review`. If later observations can fill an evidence
gap, the assistant should propose the specific reports to add or update
before requesting verdicts. A missing report does not establish that a test
was skipped. Ask to register supported evidence to authorize that separate
step. Review itself does not write or repeat tests.

For several authorized reports, the assistant can submit up to 20 together
under one permission. EvoSpec records each with its own revision. If a write
stops, inspect the saved reports before authorizing any outstanding work.
Registration does not approve a report.

Review groups reports by recommendation. For example, group A can recommend
accepting eleven reports, while group B lists three that still need evidence.
You can decide one numbered report without deciding the rest of its group.
If two tasks share a criterion, use the task and criterion together.

For a decision, the assistant shows a short recommendation, the observation
behind it and any important uncertainty. Spanish and English presentations
separate actionable groups from pending work. Ask for the full report before
deciding if you need the original evidence. T004/AC05 and T010/AC05 are
separate reports even though they share a criterion.

Reply in ordinary chat. For example, "Accept group A and leave B pending."
One clear reply can record distinct verdicts for several reports. You can
also reject, request changes or review individually.
The model interprets your reply in your language. If your intent or scope is
materially unclear, it should ask in chat before recording anything. A
dismissal such as “No, thanks” leaves reports pending; to reject, make clear
which reports you reject. EvoSpec checks that decisions match the current
presentation and come from a subsequent reply in the same session; it cannot
independently prove that the model interpreted your meaning correctly.
Ordinary host permission still applies and does not count as a
verdict. Use `/evospec.complete` separately.
A new report does not clear a No on the same implementation. Dependent work
stays blocked until the current report is accepted or a successful correction
supersedes the rejected implementation.

In a grouped presentation, an **Item** number identifies the pending report;
a **Criterion** number identifies the Feature criterion. If a criterion has
multiple displayed reports, name the Item to decide just one.

### Native command results

Slash commands and ordinary chat follow the same Human-First interaction rules:
lead with the outcome in the request's language. For a native invocation,
preserve the original slash name and safe, reliably available arguments (for
example, `Feature selected · /evospec.use 001`, without a second `001` line).
A chat request does not invent or invoke a slash command.

Native `/evospec.complete` asks OpenCode to show the confirmed code, title,
task and criterion counts, and CLOSED state in a result-only turn without tools.
Command return does not confirm that the result appeared. If no result appears,
use `/evospec.status` before repeating an effect. Both existing permissions
are checked before fresh acceptance and closure are published together.
Denial writes neither; a current acceptance from an older flow is reused.

### Adopt an existing project

Use `/evospec.adopt` or explicitly ask to adopt the project. Both begin with
read-only discovery; status never starts adoption. Only a root without a
Composed ledger or legacy State marker can adopt initially. For a governed
project, consult or explicitly amend its Constitution. Keep the original
framework and records intact; adoption does not convert, cut over, delete or
publish them.

1. **Read and select.** Read authorized files normally and supply their exact
   local relative paths. Discovery checks fixed layout markers, local Git
   identity and selected bytes. Keep sensitive material out. Select at most
   16 files, 64 KiB each and 192 KiB total; proposal metadata is limited to
   8 KiB besides Constitution Markdown and rationale. Narrow rather than truncate.
2. **Review.** Explain unobserved material and uncertainty in `limitations`;
   distinguish historical claims from agreed current terms. A checked item in
   a former task file is not an EvoSpec attempt. Resolve material terms the
   request did not decide. The adapter shows the approver selected references,
   hashes and limitations, preflights the snapshot and terms, and rechecks them.
3. **Recover and consult.** The journal publishes the approved Constitution,
   project decision and `specs/adoption-history.json` together. Explicitly agreed
   technology choices may be published separately as `specs/stack.md` in
   the same operation. The archive preserves exact source bytes. It does
   not create Features or verify work. For interrupted publication, inspect status and use supported
   recovery with the exact revision and journal inputs. Retain conflicting
    bytes separately. Governed continuity journals retain the
   archive digest as a read dependency. An older adoption journal without a
   read set can recover only when recorded digests prove the archive,
    Constitution and project decisions unchanged. After a lost completed reply,
    inspect status or adoption history instead of replaying the write. Request
    revision-bound history and a source page only as needed. New source pages
    return text; legacy archive pages retain their original encoding.

When a legacy historical gap affects current work, ask Core for impact on the exact
paths and research those sources first. If a current decision is still needed,
use the canonical question and complete path set in scoped clarification,
with the exact `supersedes` ID if replacing a rule. A subset cannot clear the
hold. A new rule neither rewrites historical findings nor authorizes unrelated
work. See the [adoption wire contract](agent-protocol.md#adoption-operation)
and the [packaged command guidance](../evospec/resources/opencode/skills/evospec/SKILL.md#native-command-guidance).

### Project Constitution

Run `/evospec.constitution` without context or ask to see the current terms
and version. The Constitution captures product vision, principles and
constraints, not technology choices. Ask for history separately. To create or
amend, describe the change after the command or in ordinary chat, for example,
“Add that the application focuses on calculator sales.” Both use the same tool: the model
interprets intent, Core validates the exact change, and OpenCode enforces
write permission. The Constitution is human `constitution_markdown` with no
required sections or rationale. `adopt` apply separately requires `rationale`.
Amendments preserve unrelated text. Clear requests need no
flags, IDs or second confirmation. The first committed Constitution is v1;
an identical submission does not advance it. Creation makes no Stack or Feature.
Approved initial adoption can publish its agreed Constitution. You can also
edit `specs/constitution.md` directly. Consultation shows the complete text
without writing; an authorized continuation records pending human edits
without attributing them to an editor.

### Technology Stack

Use `/evospec.stack` without arguments to consult the optional independent
`specs/stack.md`. To define or amend it, add a plain-language request or ask
in ordinary chat. The file is yours to edit directly; use Git for history.
The Feature index links to the published file. No setup phase, template or
Feature 000 is required.

If a v0.8.0 Constitution has an embedded Technology Stack, neither consultation
nor integration refresh moves it. Ask to separate the current section
explicitly before replacing the Constitution as free-form Markdown. If human
edits make separation unsafe or both sources already exist, reconcile them
explicitly before proceeding. Separation leaves Constitution versions, adoption
history and Feature acceptance intact. Stack changes do not install, migrate
or implement anything.

Edit Living Feature Markdown directly too. Current valid definitions appear in
reads and are admitted with an authorized continuation. Keep existing references
and use readable typed aliases for new linked items. Checking a Markdown box
records human progress, not an agent report, passing check or acceptance.
Editorial edits do not reopen work. Admit new functional scope with `change`,
`plan`, or an authorized implementation of the edited Feature. The same Feature
retains its prior completions as historical acceptance, not current
verification. Only the revised work needs new evidence where the former
evidence no longer applies.

Consult current terms before materially affected work. Report conflicts before
effects and use explicit amendment, replan/revalidation, or hold. The
[packaged skill](../evospec/resources/opencode/skills/evospec/SKILL.md)
contains the routine procedure. Deterministic adapter tests do not establish native
execution or that a permission prompt was displayed.

### Transparent technical decisions

When defining the Stack, planning or implementing, proactively suggest
dependencies, development or test tools, MCP servers, and external services
only when they offer a concrete benefit. Explain material trade-offs, including
data access or recurring costs where relevant, and a simpler alternative when
useful. Optional suggestions do not block otherwise clear work.

Distinguish what was agreed, detected, proposed and actually used in the
relevant plan or result. A detected tool is not an agreement, and a proposal is
not evidence of use. When a new material choice is unresolved, ask one concise
question in ordinary conversation. Do not install or configure tooling, connect
a new server, or send data to a new service on the strength of a suggestion.
If a proposal conflicts with a Constitution principle (for example, a
mandatory remote service in an offline product), explain the conflict and
hold the affected action; unaffected authorized work may continue. See the
[packaged guidance](../evospec/resources/opencode/skills/evospec/SKILL.md#start-from-the-outcome).

### Scoped decisions

An unambiguous user request conveys intent within what it actually states.
If a material choice is unresolved, the agent asks for that choice. There is
no required phrase, proposal token, or separate confirmation for clear intent.
Host write permission is independent. The recorded tool origin is not
authentication or permission to implement. Routine commands use the Skill and
native tools directly. Use Read on the installed `IMPLEMENTATION.md` only for
the relevant advanced implementation or recovery procedure.

### How EvoSpec chooses a Feature

An explicit target for a command takes priority. Otherwise EvoSpec uses the
session selection established by creating a Feature or running `/evospec.use`.
Without a selection, Core chooses the most recently created open Feature.
Editing, reviewing or reopening an older Feature does not change creation order.
Automatic selection is read-only and follows the next newest open Feature
after closure. For example, with 001 and 003 open and 004 closed, a new
session uses 003. If none is open, use `/evospec.list` to find historical work.

Run `/evospec.complete` yourself, without arguments. Check `/evospec.status`
if you are unsure which Feature is active. The command binds the Feature ID
and cycle before permission. The receipt always describes the Feature closed.

Use `/evospec.review` to resolve outstanding decisions across the entire
Feature. A partial implementation limits what can be run. It does not limit
which current reports you can review. If a prior approval lacks a linked
human reply, Review identifies the task and criterion and shows the existing
report. You can confirm it without rerunning the work.

Once all tasks and criteria have current evidence and the necessary approvals,
`/evospec.complete` requests final acceptance and closure directly. The last
implementation scope and evidence history stay intact.

`/evospec.list` shows Feature codes, titles, states and this session's selection;
`/evospec.use 001` selects by unique directory code, not list position. Empty
`use` only reports selection. Status shows named work, progress, criteria and
current evidence, blockers, and next action. Selection does not restart or
cancel running work.
When a large Feature's inline work is partial, reported totals still cover
the whole Feature. Ask for the remaining Task, criterion, or Increment
details to use bounded, read-only review pages.
Chat text does not authorize completion. The handler checks current evidence
without running checks or making subjective review decisions. Resolve those
blockers before invoking it. Acceptance and closure require separate host
permissions; if closure stops after acceptance, the next command can reuse
the current acceptance. Completion is not queued. Refresh retires the old
Markdown registration only when its recorded ownership and bytes still match.
The native negatives were rejected by the agent before adapter execution;
full native adapter/permission qualification is not established.

### Implement and recover within the current mandate

Natural language and `/evospec.implement` use the currently agreed eligible
scope, including work already in progress; there is no public Resume command.
Before selecting or creating work, start with the Feature index or `list`,
then inspect only plausible matches and relevant project sources. An explicit
Task or Increment target stays narrowed, even when that subset finishes, until
the user asks for the remaining agreed work. Reads do not initialize or
resume work. Follow the packaged skill's
[projection reuse rule](../evospec/resources/opencode/skills/evospec/SKILL.md#projection-reuse-and-stops).

For a previously completed Task projected `REPORTED` with an `input_changed`
stale receipt, under the same compatible mandate and no unresolved checkpoint,
refresh the exact linked criterion with `verify` if Core allows it. A `READY`
Task may need a new checkpointed attempt if its implementation basis changed.
Reconcile an unknown
checkpoint with evidence before any repeat. Never infer cancellation or broaden authority from a
report. The packaged [implementation guidance](../evospec/resources/opencode/skills/evospec/IMPLEMENTATION.md)
is the operational reference; neither verification nor implementation accepts work.

### Test implemented behavior

Use Test with a target, with the selected Feature, or with no selection: the
agent discovers relevant implemented behavior before running existing suitable
project checks with isolated data. Findings may refer to other Features,
undocumented behavior, pending work or missing implementation. Results are
`PASS`, `FAIL`, `NOT_IMPLEMENTED`, `OUT_OF_SCOPE`, or `NOT_TESTED`. A result is
not a fix, an EvoSpec verification receipt or acceptance. See the
[Test procedure](../evospec/resources/opencode/skills/evospec/SKILL.md#test-implemented-behavior).

For removal, `evospec integrate opencode --remove` removes only the owned
project integration, not the installed runtime or consumer authority. See
[standalone CLI](standalone-cli.md#supported-cli-surface).

### AC3 owner-native dogfood checklist

The [original owner checklist at the recorded source revision](https://github.com/Edulynch/OpenCode-EvoSpec/blob/5b84b51aa5889ca54730dc80b5448c0506d66dc1/docs/opencode.md#ac3-owner-native-dogfood-checklist-not-yet-executed)
is the checklist referenced by the Composed MVP contract. In a separately
authorized isolated fixture, use the host's already selected model and record
the exact host version and commit. Exercise default and narrowed work,
unknown-checkpoint reconciliation before retry, and selection across a running
checkpoint. Record only directly observed host permission
behavior. The historical host pin and automated fixtures are not current
native qualification; see [release readiness](release-readiness.md).

## Continuity in delegated turns

OpenCode integrations can omit the continuity schema from a child turn
when the entire assignment can be completed without workflow reads or
writes. Send the following metadata on the **user message** through the
[OpenCode prompt API](https://github.com/anomalyco/opencode/blob/v2.5.1/packages/core/src/plugin/skill/opencode/api/session/prompt.md).

```json
{"metadata":{"evospec_continuity_required":false}}
```

The adapter checks the current session's parent and the latest user message
on each request. The omission lasts through tool calls for that turn only.
Omit the flag for a status check, a changed assignment or any uncertain scope.
The next unmarked turn uses the normal host inventory. Native EvoSpec commands
keep their existing routing. No metadata grants permission or changes Core state.

The [built-in subagent tool in OpenCode 2.5.1](https://github.com/anomalyco/opencode/blob/v2.5.1/packages/core/src/tool/plugin/subagent.ts)
does not forward this metadata. Text in a prompt, an agent name and session
metadata cannot opt in. If the host already excludes the tool, EvoSpec
suppresses its invocation guidance and leaves other tools alone.

## Refresh after an EvoSpec update

After [updating and verifying the runtime](standalone-cli.md#update-or-uninstall),
refresh registered integrations in the per-user index from any working directory:

```text
evospec integrate update
```

Use `evospec integrate list` to see which projects are indexed. If a locally
registered project is missing, run `evospec integrate --refresh` in that
project and check for inventory warnings. See
[refresh enrolled projects](#refresh-enrolled-projects) for dry run,
per-project results, and ownership checks.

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
interrupted publication may require the skill's internal Core `resume`
operation. That recovery procedure is not a slash command, and `doctor` does
not choose it for you. Installation is not initialization. Use the current
Composed commands above, never a State-era fallback.

## Troubleshooting

### A command or skill is missing

Confirm OpenCode V2 is running in the integrated project and inspect `evospec doctor`. After installation or refresh, restart OpenCode if its current session has not reloaded the local plugin and resource directories.

### Integration reports a conflict

Run with `--dry-run` to see the conflicting resource paths. The integration will not overwrite a user edit, an unmanifested file, or an old V1 installation. Preserve any needed content, resolve the collision explicitly, then retry.

### Nothing changes

`CURRENT` means the V2 resource bytes and ownership manifest already match. With `--remove`, no changes means no manifest-owned V2 integration is installed.

### I want to remove only EvoSpec files

Run `integrate opencode --remove` from the project directory or pass it with `--project`. Removal leaves unrelated OpenCode resources, configuration, and Spec-Kit material untouched. Unmanifested V1 resources are never deleted automatically.
