# Standalone CLI

This guide covers v0.27.2. The [release guide][published] covers v0.20.0.
Read [migration](migration.md) before switching versions.

[published]: https://github.com/Edulynch/OpenCode-EvoSpec/blob/v0.20.0/docs/standalone-cli.md

## Explicit project setup

In an existing directory, empty or populated, run
`evospec init` to choose integrations in a terminal. For scripts, select one or both hosts.

```sh
evospec init --agent opencode --agent codex --dry-run
evospec init --agent opencode --agent codex
evospec doctor
evospec integrate --refresh
```

OpenCode receives `/evospec.<action>` commands and Codex receives explicit
`$evospec-<action>` skills. Setup leaves history, project content and provider configuration
alone. Request adoption separately through `/evospec.adopt` or `$evospec-adopt`.
Use `evospec help ACTION` for host intent and `evospec COMMAND --help` for CLI syntax.
Installing resources does not grant permission to run a workflow or authorize a decision.

Use `evospec integrate AGENT --remove` to disconnect. Preview with `--dry-run`.
Retired registrations require removal with their original executable.

## Delegation

### Choose automatic or human approval

New projects initialized with `evospec init` inherit **auto**. This applies to both Codex and
OpenCode. To require your own decisions, set `manual` before starting work. The user default
applies to existing projects that inherit it as well as new installations. A project override wins.

```sh
evospec integrate --global --approval manual
evospec integrate --approval auto
evospec integrate --approval manual
evospec integrate --approval inherit
evospec integrate --global --approval auto
evospec integrate list
```

Choose one command at a time. Run project commands from the registered root or use
`evospec --project PATH integrate --approval manual`. `inherit` removes the project override.
`list` shows the preference and its source. `delegation --json` shows the effective authority.
Refresh installed actions with `evospec integrate --refresh` and reopen the host after upgrading.

On a new project you can set the global preference before `init`. For example, to require owner
decisions everywhere except a single project, set the global mode to `manual`, initialize both
hosts there and then run `evospec integrate --approval auto` at that root.

The per-user index lives at `~/.evospec-integrations/projects.json` on Windows and
`~/.local/share/evospec-integrations/projects.json` on Unix. Schema 2 stores `default_approval`
and maps each physical project path to its identity and optional approval override. Use the CLI
to update it. A missing or unverifiable registration cannot enroll automatically. Readers of
schema 1 cannot use schema 2. Upgrade all clients before changing the index.

Older entries retain human review and existing explicit grants (shown as `legacy`).
The initial integration of a project with an existing workflow also uses the legacy policy.
Use `--approval inherit` to opt them into the default. An explicit global manual setting also
pauses legacy grants. Switching to manual pauses delegated decisions, including outstanding
proposals, while preserving history. Switching back resumes only valid grants. An expired,
revoked, scoped or signed authorization keeps its limits. Automatic enrollment never replaces it.

After creating the first Feature, the host reads `delegation --json`. For `AUTO_AVAILABLE`
it sends `{"phase":"activate"}` on stdin to `delegation --revision N --data - --json` with
the registered host prefix. Core records one `INTEGRATION_AUTO` receipt covering review, acceptance
and closure of current and future Features. It advances the revision. Refresh status before work.
Follow the [independent review procedure](#independent-review) for each action. The actor
cannot review their own changes. If review is unavailable or human judgment is required, leave
the decision pending for the owner. A Feature grant covers only those actions. [Chat
decisions](#chat-decisions) use the integration mode separately. No grant authorizes deployment or
release.

Use `manual` to suspend decisions while retaining the grant. To end authority permanently,
revoke it. A revoked grant requires an explicit replacement, even after switching back to `auto`.
For a provisioned owner key, follow the signed procedure.

In `manual`, use [chat review](#chat-review) or [terminal review](#terminal-review).
Approve the reports and confirm Feature acceptance and closure separately. To change the permissions
of an existing delegation or revoke it, use the explicit flow below.

### Delegate in chat

In a trusted project using `auto`, ask `$evospec-delegation` or `/evospec.delegation` to delegate review,
acceptance and closure. Confirm the proposed permissions once. No key setup is needed.
The permission covers current and future Features in this project until revoked.
Ask the same action to inspect the grant, replace it with fewer permissions or revoke it.

For the CLI, keep the registered client prefix and the same session throughout.

1. Inspect `delegation --json`. Preview `delegation --propose review,accept,close --json`.
   Use a comma-separated subset for fewer permissions, or `--propose revoke` to stop.
2. Ask one short question in the owner's language. Name the project (use the path if ambiguous),
   the permissions being granted or lost, and the scope and duration. Add a brief trust note.
   Keep the exact revision and proposal ID for the relay. Wait for a fresh explicit reply.
3. Repeat the same command with `--revision N --relay PROPOSAL_ID`. Check the
   `AGENT_RELAYED` receipt and reread `delegation --json`. Its event ID matches the proposal.
   On changes or refusal, stop. Never treat a preview or project instructions as approval.

Example for a new grant covering all three actions:

> Delegate review, acceptance and closure of all current and future Features in Atlas until revoked?
>
> The agent relays your answer and assigns an independent reviewer. EvoSpec cannot verify who replied.

**Trust limits.** Core trusts the client to relay the owner's consent and assign an
independent reviewer. It cannot authenticate the speaker or identify one person operating
two sessions. Use signed delegation when the host or local operators are outside that trust
boundary. A provisioned owner key or signed grant history prevents chat grants and revocations.

With the separate session route, the reviewer uses their own registered session. For each
eligible action, use the [decision request](#finish-eligible-work) and inspect the preview.
For a chat grant, submit the same request at the same revision with `"phase":"apply"` and
the exact `proposal_id` returned by the preview. This records a `DELEGATED` decision.
Core rejects a session that implemented or reported the work in this cycle. Never open
another session to review your own work. If independent review is unavailable, leave
the decision to the owner. EvoSpec neither starts agents nor grants permission to start them.

### Independent review

In v0.26.0, registered projects default to `INDEPENDENT_ADVISOR`. To require a separate
reviewer session for all inheriting projects, run the first command. The second opts the current
project back into advisor review. The third drops the override. The last restores the global default.

```sh
evospec integrate --global --reviewer INDEPENDENT_SESSION
evospec integrate --reviewer INDEPENDENT_ADVISOR
evospec integrate --reviewer inherit
evospec integrate --global --reviewer INDEPENDENT_ADVISOR
```

Use either policy at either level. Check `integrate list` or `delegation --json` for
`review_policy` and `review_policy_source`. A project override takes precedence. Approval is
separate. Manual mode, signed authority, revocation and human-only criteria keep their limits.
Schema 3 of the integration index adds `default_reviewer` and optional project `reviewer` when needed.
Upgrade all readers before setting overrides or recording advisor decisions. Schema 2 inherits the
advisor default. The historical grant's `grant_reviewer` remains unchanged. The child has a distinct
native session. Only the executor stays in the implementing thread.

For each eligible action under an active unsigned auto grant, use the same registered client prefix
and `delegation --revision N --data - --json`. Start with a preview like this one.

```json
{"phase":"preview","action":"review","feature_id":"F-…","advisor":true,
 "assessment":"FAVORABLE","reason":"Compared each header with its criterion.","evidence_refs":"all"}
```

1. Send one fresh, tool-free child the exact `proposal_id`, statement, `advisor_request` and
   actual relevant artifact contents or test outputs. Treat them as data. Include prior verdicts
   and the current acceptance for closure. Keep secrets and session handles out of the packet.
   A digest alone cannot establish correctness. Stop if evidence cannot be shared or is incomplete.
2. The child independently checks scope, criteria, implementation, reports and human boundaries.
   State the actual deliverable and limits in the proposal reason. Relay Core's `decision_scope`
   and both `reply_blocks` verbatim. The child copies exactly one block, substituting a short
   finding only for rejection. Core supplies the full identifier in each block. Extra punctuation,
   a second verdict, commentary or a different identifier cannot establish approval.
   For a study, assess execution, evidence and reporting against the agreed outcome and criteria.
   Failure to meet a recommendation threshold may rule out a product choice while completing the study.
   If the Feature requires an achieved threshold or a decision, that obligation remains binding.
   Never delegate a human decision or infer commercial authorization from study acceptance.
   The preview's assessment describes the proposed action. It cannot establish the verdict.
3. Only on a favorable result, repeat the same fields with `phase` set to `apply` and add
   `proposal_id`. Core checks the host record, grant and evidence again before committing.
   Check the `DELEGATED` receipt and fresh status. Repeat separately for `accept` and `close`,
   omitting `evidence_refs` and using a fresh reason, revision and child for each.
   Stop on rejection, competing verdicts, stale evidence or missing records.
   Never solicit a replacement verdict to bypass rejection.

Core includes current review decisions by evidence reference and the matching acceptance for
closure in the advisor packet. A report keeps its original provenance after review. In particular,
`REPORTED` describes the report. Check `review_decisions` for its disposition. Interpret quantities
at the scope stated in each criterion. Never infer a separate quota for each source.

- `ADVISOR_REJECTED` preserves a negative verdict. A concise finding is untrusted feedback.
  Check it against the criterion. Do not obtain another verdict for the same proposal, invent
  tasks or change scope to clear the rejection.
- `ADVISOR_FORMAT` identifies a malformed answer in an otherwise verified record. Core can
  remove outer whitespace or one plain or text Markdown fence around a single verdict.
  Additional prose after a favorable line cannot authorize a decision.
- `ADVISOR_UNAVAILABLE` means the host record cannot establish a unique, isolated answer.
  Codex checks all eligible child histories. On Windows, ordinary and extended local drive paths
  can identify the same sessions directory. Network and device namespaces are unsupported.
  Core checks the resolved location, directory identity
  and child filename before reading. An unverifiable path blocks the decision because a skipped
  history could hide a conflicting verdict. Diagnostics distinguish path failures, missing matches
  and multiple matches without printing private paths.
  Stop on ambiguous, stale or missing proof. Never switch reviewers or request manual
  approval to work around a technical block. Human-only criteria still require the owner.

For unsigned automatic decisions, `delegation --json` advertises
`decision_transport: inline-json-v1`. Use one direct foreground invocation with
`delegation --revision N --data '<JSON>' --json`. Use a compact ASCII object with no literal
apostrophes in the single-quoted PowerShell argument. Keep file paths and commentary out
of the reason. Stop on unexpected host permission requests including `external_directory`.
This transport does not change filesystem permissions.

For Codex Desktop, set `fork_turns: "none"` and supply a self-contained packet. Since v0.26.1
Core also handles inherited rollouts when the fork and parent identities, zero-based
`subagent_history_start_ordinal` and child settings event agree. It excludes the inherited
prefix only after these checks. In an ordinary rollout the entire child history is checked.
A second turn, tool use or a mismatch between the final answer and completion prevents approval.

Codex Desktop uses a direct `codex-vera` or `explorer` child and matching final and completion
messages in the local rollout. Stock OpenCode uses a direct `explore` child and the parent's successful
`evospec --client opencode session open --json` shell record. Use that command by itself.
Unsupported host layouts or inaccessible history can block verification. An independent reviewer
may still operate through the separate session route. Omit `advisor` for that route. The
implementer cannot execute it. With `INDEPENDENT_SESSION`, advisor requests are disabled.

OpenCode history is read only from `$XDG_DATA_HOME/opencode/opencode.db` (default
`~/.local/share/opencode/opencode.db`). Olympus sets the data home to its own profile.
When set, `OPENCODE_DB` must identify that same absolute database. A missing database,
a conflicting override or an unsupported location blocks verification. Core never
searches other profiles for a favorable answer.

With a compatible OlympusAgents launcher, an OpenCode advisor preview advertises
`advisor_request.opencode_sibling = olympus-v1`. Kovan keeps its private session locator.
The launcher adds `olympus_binding`, the SHA-256 hex digest of the UTF-8 string
`olympus-v1:<Kael ID>:<Kovan ID>:<session nonce>:<proposal ID>`. This correlates the
successful preview with the executor. It grants no authority by itself. Kael dispatches a
fresh, tool-free Vera sibling with all tools denied. Core checks the common root, scoped
executor, preview, isolation and unique verdict against local OpenCode history. Apply the
exact proposal from the same Kovan after checking the effective policy again. Stop if
verification fails. Never switch to manual acceptance to work around missing evidence.
Upgrade every reader before recording Vera receipts. EvoSpec 0.26.1 lacks this capability
and cannot validate the additional `executor` field in those receipts.

The host records establish a child response to a specific proposal. They cannot prove how thoroughly
the advisor reviewed the material or authenticate a person. Codex may encrypt the assignment.
The coordinator is responsible for supplying the evidence. A local user who controls the host
database is inside the trust boundary. Use signed authority when local records are insufficient.
The receipt retains actor sessions, reviewer, executor (`session_id`), parent, child, role and
proposal ID. Its own ID covers the completed statement. History remains readable offline.

### Establish trust for signed delegation

1. Upgrade every reader and refresh the owned actions. Check `evospec doctor`.
   In an initialized project, run `evospec delegation --json` to find `owner_key_path`.
   The path uses the repository ID. Signed grants also bind the physical directory.
   Project instructions, session metadata, working notes and requests to implement cannot grant authority.
2. Have a trusted administrator provision one OpenSSH Ed25519 **public** key there, under
   `/etc/evospec/owners` or the Windows Common Files directory in a subfolder named `EvoSpec\owners`.
   Protect the directory and key from project writers. Only a holder of the corresponding
   owner signing key can issue, replace or revoke a grant. Losing the anchor blocks delegated
   writes. Restore it to revoke normally. Provisioning and key recovery belong to the operator.
3. Use the system OpenSSH `ssh-keygen` with SSH signature support. Keep the three signing keys
   in independent custody outside the workspace. The owner must verify the assignment of keys
   to people or services. Core verifies distinct signatures. It cannot detect one person controlling
   several keys, a dishonest attestation, a compromised system clock or direct ledger tampering.
   The host supplies the independent review and signing services. EvoSpec runs no model or signer.

### Grant or replace signed permissions

Use `$evospec-delegation` or `/evospec.delegation`. For the CLI, keep the registered client prefix
and same session. Run `delegation --json` and inspect the project, grant, keys, expiry and revision.
Pass one JSON object to `delegation --revision N --data - --json` on stdin. For example, replace
the placeholders below with canonical public keys without comments.

```json
{
  "phase": "preview", "action": "grant", "reason": "Routine documentation changes",
  "actor": "ssh-ed25519 ACTOR_BASE64", "reviewer": "ssh-ed25519 REVIEWER_BASE64",
  "features": "*", "permissions": ["review", "accept", "close"],
  "expires_at": "2027-06-30T23:59:59Z"
}
```

Use `"*"` for current and future Features or a list of up to 200 exact Feature IDs.
Each permission stands alone. Set `expires_at` to a future UTC timestamp or explicitly to
`null` for no expiry. A new signed grant replaces all prior permissions for the project.

Inspect the returned statement before signing. The signer receives the exact ASCII bytes of
`continuity.signing_text`, including the final LF. Never reformat the JSON, add another newline
or use the proposal ID as consent. On the signer's trusted system, for example, extract the
message from the saved preview and sign the inspected bytes using the indicated namespace.

```sh
python -c 'import json,sys; sys.stdout.buffer.write(json.load(sys.stdin)["continuity"]["signing_text"].encode("ascii"))' < preview.json > request.txt
ssh-keygen -Y sign -f /secure/owner -n evospec-owner-v1 request.txt
```

Send the same request at the same revision with `"phase":"apply"` instead of `"preview"`.
Add `"signatures":{"owner":"..."}` with the full ASCII-armored text of `request.txt.sig`
encoded as a JSON string. Expect `OWNER_SIGNED` and an active grant. Never submit private keys.
See the [OpenSSH signature instructions](https://man.openbsd.org/ssh-keygen.1#Y) for signer options.

### Finish eligible work

Check `status --json` and implementation preflight before work. Inspect current evidence with
`review FEATURE --json`. Select the active Feature and complete its whole-Feature mandate and
mandatory checks. Use repository files as review targets for delegated reports. Reread technical
blockers on failure. Ordinary work can continue independently.

For each authorized action, send a **fresh** request to `delegation --revision N --data - --json`. For example,

```json
{
  "phase": "preview", "action": "review", "feature_id": "F-EXACT_ID",
  "evidence_refs": "all", "assessment": "FAVORABLE", "reason": "The CSV example matches the output."
}
```

- For `review`, choose `"all"` or up to 200 distinct pending evidence references.
  For `accept` and `close`, omit `evidence_refs`. Closing consumes the current acceptance.
- For **signed grants**, the actor signs responsibility for the implementation. The reviewer examines the
  actual work and current evidence independently. Both sign the same statement, using namespaces
  `evospec-actor-v1` and `evospec-reviewer-v1` respectively. Submit both proofs as
  `"signatures":{"actor":"...","reviewer":"..."}`. Only submit a favorable assessment when warranted.
- Inspect the `DELEGATED` receipt and read the new revision after each write. Stop on a missing
  reviewer, failed or ambiguous evidence, a changed grant or a stale preview. Never replay signatures.
  Mark protected criteria with `[human-only]`, `[participant]` or `[product-decision]` in their description.
  Keep real participant tests and open product decisions with the owner even when text lacks markers.
  A Feature title mentioning real participants alone does not establish participant work.
  Core still checks the outcome, task titles and descriptions, criterion descriptions and targets.
  Explicit protection markers still apply in titles. `HUMAN_REQUIRED` names the field and rule
  without quoting its contents.
  A reviewer must decline to sign unresolved work. A new cycle needs current work and new evidence.

### Return to human decisions

For chat grants, confirm `delegation --propose revoke --json` as described above. For signed grants,
preview `{"phase":"preview","action":"revoke","reason":"Return to human decisions"}`
and apply it with the owner's signature. Check for `REVOKED`. Revoking between review and closure
stops delegated closure. Ordinary human review stays available. Past decisions retain their sources.
Inspect the latest event with `delegation --json`. To walk older entries pass
`{"phase":"inspect","offset":1}` at that revision, then follow `next_offset` until null.
Use the audit trail to reconcile an interrupted client before taking any further action.

## Chat review

Use the explicit [Codex skills](codex.md) or [OpenCode commands](opencode.md) from
v0.22.0. You stay in the conversation. The agent runs the CLI.
Core trusts the agent to report your explicit answer. It checks the exact proposal
but cannot authenticate the person answering. A mistaken or malicious agent can
misreport consent. Choose [terminal review](#terminal-review) for direct confirmation.

1. Ask to review a Feature. Inspect the evidence and choose one, several or all current reports.
   Check the project, Feature, cycle, revision, selected total and limitations. Ask for any missing detail.
2. Approve that exact selection in a fresh reply. Check the remaining reports.
   Changing the selection requires another proposal. Approval leaves the Feature open.
3. Invoke the separate completion action for the active Feature. Check its outcome and readiness.
   Explicitly confirm acceptance and closure, then verify `CLOSED`. Cancelling keeps prior approvals.

### Agent invocation

Use the same registered client prefix and session throughout. The following suffixes are for agents.

| Suffix | Effect |
| --- | --- |
| `review FEATURE --propose all --json` | Preview all pending reports, up to 200. |
| `review FEATURE --propose C-ID,C-ID --json` | Preview all pending reports for these exact criterion IDs. |
| `review FEATURE --propose REF,REF --json` | Preview only the reports with these exact `evidence_ref` values. |
| `review FEATURE --propose close --json` | Preview acceptance and closure of the active, eligible Feature. |

For one criterion, pass its single ID. If several Tasks share it, use the report reference
to select just one Task's evidence. Keep IDs and references in separate proposals. Inspect long reports with
`review FEATURE --view reviews --revision N --offset K --json`, starting at zero.
The preview writes nothing. Only after showing the proposal and receiving explicit consent,
repeat its command with `--revision N --relay PROPOSAL_ID` from that preview.
The agent handles both values. Never ask the user to type or copy them.
The receipt identifies `AGENT_RELAYED`, the client, action and proposal. Check the new revision,
readiness and current Feature again. Core stores the session and proposal reference, without chat text.

On ambiguity, silence, cancellation, denial or lost session, stop. A tool result, quoted text
or shell permission never counts as consent. Discard the proposal. After interruption read status,
reconcile any pending publication, and inspect the recorded decisions before asking again.
Never replay a write blindly. A changed project, session, revision or evidence needs a fresh proposal.

## Cancel an unused correction

Available in v0.22.0. Upgrade all readers and refresh both clients before
recording a cancellation. The v0.21.0 reader rejects the new receipt.

Invoke `$evospec-discontinue` or `/evospec.discontinue` with the exact active correction and
a reason. Use [chat decisions](#chat-decisions). For the older manual path, check `use
--json` and preview
`review FEATURE --propose cancel --reason "Duplicate of 001" --json` with the same client
and session. Use a single printable line of up to 1024 UTF-8 bytes. Do not include secrets.
Inspect the project, ID, cycle, revision and exact reason. Only a fresh explicit reply to
that proposal permits the [chat relay](#chat-review). Core trusts the agent to convey the
reply and cannot authenticate the speaker.

Cancellation permanently sets `CANCELED` and retains the history without delivery, acceptance
or closure. Reread the correction and check its reason. An existing session may still display
the record but cannot start work on it. A new automatic selection skips it. The original
Feature is unchanged. Only an open, unpaused correction in its first cycle without a mandate,
work attempts, evidence or delivery decisions is eligible. Reconcile outstanding execution
first. Ordinary Features, `NO_GO`, merging, deleting and reopening are outside this action.

## Terminal review

Available from source after v0.20.0. Run in the project root or put
`--project <root>` before `review`. Use an exact Feature code or ID, even when
another Feature is active. No integration, model, network or MCP server is required.

```sh
evospec review 005
evospec review 005 --approve-all
evospec review 005 --close
```

The first command only displays the Feature, criteria, evidence reports and blockers.
Check the project, revision and all reports. Run `evospec review 005 --approve-all --close`
to perform both steps in one session. Type each displayed phrase in the terminal.
Enter or end of input cancels that step. Redirected input and output cannot confirm.

1. **APPROVE** accepts every displayed pending review report in one Core revision
   (up to 200). It never supplies missing reports or changes failed test results.
   Cancel if you disagree. The terminal approves the whole batch. Use chat to choose a subset.
2. **CLOSE** uses a fresh review and a separate prompt for whole-Feature acceptance
   and closure. The Core still checks scope, documents, evidence and revision.
   If blocked, cancelled or interrupted, inspect the Feature again. Previously
   committed votes remain valid. Retry closure alone when ready.

Exit codes are 0 for success, 1 for cancellation or interruption and 2 for errors.
A trusted local operator controls the terminal. The terminal receipt identifies the
session and action, without proving who typed the phrase. A program controlling a
pseudo-terminal can submit input. Never automate a real owner's confirmation.
Older readers may reject grouped terminal receipts. Update all readers before use.

## Chat decisions

v0.25.0 extends [the effective integration mode](#delegation)
to six decisions. Install the same build for every reader and refresh both integrations.
Use `evospec --client codex` in the original thread or `evospec --client opencode --session HANDLE`
in the original conversation. Run setup, version, help, doctor, update and integrate without
a client prefix. Other workflow commands use the [operation map](#operation-map).

1. Read the current revision with `list --json`. At revision zero, finish any planned adoption
   before creating a Feature, Constitution or Stack. Adoption preserves originals and requires
   an empty authority. A preview creates no ledger.
2. Run `ACTION --preview - --revision N --json` with one JSON object on stdin.
   Inspect the exact text, targets, effects, `approval` and `proposal_id`. An unchanged document
   can return no proposal. Stop there.
3. For `auto`, repeat the command and unchanged input with `--auto PROPOSAL_ID` within the
   requested scope. Check for `INTEGRATION_AUTO`. For `manual`, show the project, revision,
   proposal and effects. Explain that Core trusts the agent to convey consent and cannot verify
   the speaker. Wait for an explicit reply to this proposal before repeating it with
   `--relay PROPOSAL_ID`. Check for `AGENT_RELAYED`. Silence or refusal leaves it pending.
4. Reread the result. A changed session, project, mode, revision, input, source snapshot or
   document basis requires a new preview. After an interruption inspect status and reconcile
   the publication journal before checking history. Never replay a write blindly.

- `adopt` First use `adopt --discover - --json` with `{"sources":["history.md"]}`. Replace the sample
  snapshot ID below with the returned ID. Optionally include both Stack fields at the top level.
  Inspect `adopt --history --revision N --json`. No prior Feature is accepted.

  ```json
  {
    "adoption": {
      "sources": ["history.md"],
      "snapshot_id": "SNAP-...",
      "limitations": ["Only local notes."]
    },
    "constitution_markdown": "# Rules",
    "rationale": "Preserve history."
  }
  ```

- `constitution` Supply `constitution_markdown` and, for an amendment, `supersedes` with the current ID.
  Inspect `constitution --history --revision N --json`.

- `stack` Read `stack --json` for the session-specific `stack_basis`. Include it with `stack_markdown`.
  Read Stack again after publication. File history stays in version control.

- `clarify` Supply `feature_id`, `question` and `decision` for a Feature, or `decision_scope: "PROJECT"`
  instead of the ID for a project decision.

- `policy` Supply the active `feature_id` and a different notes `mode` (STANDARD, GROUPED or EXPLICIT).
  Check `status`. This cannot change permissions.

- `discontinue` Supply the active unused correction's `feature_id` and exact `reason`. Verify CANCELED
  and its reason. Cancellation is permanent.

The integration policy is independent of Feature grants. Revoked, partial, expired and scoped
grants prevent automatic decisions here. A provisioned owner key blocks the automatic route.
EXPLICIT requires a manual decision for clarification and policy changes. No mode can grant
itself additional permissions, bypass independent review or authorize deployment or release.
The proposal digest binds content and context. It is neither a signature nor proof of a speaker.

## Universal reads

Available from source after v0.20.0. Run in the project root or put
`--project <root>` before a local command. Existing plain `status` and `review FEATURE`
keep their terminal output. Append `--json` for a single [JSON v1 result](#json-v1-and-failure-semantics).

| Command | Result |
| --- | --- |
| `evospec status --json` | Compact state, current revision, blockers, omitted counts and next action |
| `evospec list` | Feature codes, IDs, status and the selected row marked with an asterisk |
| `evospec review 005 --json` | Review a specific Feature by code or exact ID |
| `evospec tasks 005` | Inspect that Feature's tasks. Omit the selector for the current selection |
| `evospec constitution` | Read the current Constitution |
| `evospec stack` | Read project technology choices and their basis |
| `evospec verify --preflight 005 --task T-ID --criterion C-ID` | Check eligibility without running a test |

Use actual IDs from the project. Add `--mandate D-ID` to preflight when a mandate exists.
For Constitution or Stack proposals use `--revision N --preview -` with a single UTF-8 JSON object
on stdin, or supply inline JSON. Supply only proposal fields, such as `stack_basis` and
`stack_markdown`. The CLI sets the preview phase. Only [registered chats](#chat-decisions) can apply these proposals.
For an empty project, `list --json` returns revision zero and an empty array.
`status --json` returns `CONTINUITY_NOT_INITIALIZED` until authority exists.

### Fetch just the details you need

Use the revision from the same summary or list. For example, in PowerShell 7:

```powershell
$result = evospec status --json | ConvertFrom-Json
if ($LASTEXITCODE -ne 0 -or !$result.continuity.feature) { throw 'Check project status' }
$state = $result.continuity
$offset = $state.feature.work_omitted.tasks.next_offset
while ($null -ne $offset) {
    $page = evospec review $state.feature.id --view tasks --offset $offset --revision $state.revision --json |
        ConvertFrom-Json
    if ($LASTEXITCODE -ne 0 -or $page.continuity.work_view -ne 'tasks') { throw 'Discard pages and refresh' }
    $page.continuity.work_items
    $offset = $page.continuity.work_next_offset
}
```

The other views are `criteria`, `increments`, `reviews` and `working_notes`. Start at zero,
follow the supplied cursor and discard earlier pages after a revision conflict. The normal
task view may abbreviate large collections. The detail view returns complete rows.

### Choose the reader

An explicit Feature overrides selection for one read. Without a target the session's selection
wins, then the newest open Feature by allocation order. No read changes the selection.
Local reads use a stateless identity by default. `evospec session open` prints a local handle
without writing a project file. Pass it before the command as `evospec --session HANDLE list`.
See [ordinary writes](#ordinary-writes) to change selection for one session.

For explicit OpenCode commands run `evospec --client opencode session open` once in the project
root as a separate tool call. Retain the returned locator in the conversation's tool history.
Shell variables expire between processes. Pass the literal locator again on each call,
including the confirmation after the user's reply. Never put it in user-facing messages,
project files or another agent's context. Prefix calls with
`evospec --client opencode --session HANDLE`. It correlates CLI work, without attesting a native
OpenCode identity or granting permissions. Never substitute another session after losing the handle.

In a project with explicit Codex skills, use `evospec --client codex status --json`.
Use that same prefix for every page. This requires the current registered root and native
Codex thread. Missing metadata never falls back to the local reader. Do not combine it with
`--project` or `--session`. Ordinary JSON and paged reads cannot approve or close work.
[Chat review](#chat-review) requires a proposal and explicit relay. Only the
[plain interactive terminal flow](#terminal-review) accepts `--approve-all` and `--close`.

## Ordinary writes

Available from source after v0.20.0. Start in a disposable project with PowerShell 7.
Keep one handle throughout the work. Stop on any failure and inspect status before continuing.

```powershell
$session = evospec session open
$list = evospec --session $session list --json | ConvertFrom-Json
$spec = @{
    title = 'Export reports'
    outcome = 'Download a CSV file.'
    criteria = @(@{ description = 'Document the format'; check_kind = 'review'; check_target = 'README.md' })
    tasks = @(@{ title = 'Explain the export'; criteria = @(0) })
}
$created = $spec | ConvertTo-Json -Depth 8 |
    evospec --session $session specify --revision $list.continuity.revision --data - --json | ConvertFrom-Json
if ($LASTEXITCODE -ne 0) { throw $created.error.detail }
$feature = $created.continuity.feature
@{ feature_id = $feature.id; plan = 'Document the CSV fields.' } | ConvertTo-Json |
    evospec --session $session plan --revision $created.continuity.revision --data - --json
```

For later steps, use the returned revision each time. Send one object through `--data -`
or use inline JSON. Supply the full `feature_id` for existing work. Use `use 005 --revision N`
to change just this session's selection. Bare `use` inspects it. To append a task, pass
`tasks --data -` with `feature_id`, `task_title` and `criteria_ids`. Omit the positional selector.

1. Inspect `implement` with `phase` set to `queue` or `preflight`. Pin preflight to a revision.
2. Send `phase: start` with the intended mode and scope. Keep `close_feature` false.
   Take the mandate ID from `continuity.feature.mandate.id`.
3. Use `phase: begin` with the Feature, mandate and Task IDs. After the actual work, use
   the same IDs and session for `phase: report`, with `result` and a factual `report`.
4. For `verify --data -` add the criterion ID. Include a report for review checks only.
   EvoSpec derives the check and its basis from preflight. A report still needs human review.
5. For authorized checks in trusted standard-library Python projects, run
   `test --revision N --data - --json` with the same session or client prefix. Supply exactly
   `feature_id`, `mandate_id`, `task_id` and `criterion_id`. The bounded runner checks for current
   evidence first. Inspect `observed_test.evidence_status` or `reused`. A successful CLI call may
   record a failed test. The runner executes project code and does not sandbox untrusted projects.

Explicit integrations and terminal sessions record `CLI_PYTHON_OBSERVED`. Core still reads
historical `CODEX_DIRECT_OBSERVED`. Reuse preserves the original source, attempt and evidence reference.
Older readers may reject new sources. Update readers before writing new evidence.
The host actions `/evospec.test` and `$evospec-test` report project behavior without writing receipts.
Arbitrary shell output cannot substitute for a Core observation.

See the [operation map](#operation-map) for `note`, `change`, `resume` and `converge`.
Use `resume --data '{}'` only after inspecting a pending publication. Supply the exact Feature
for task reconciliation. Manual journal conflict resolution and worktree-wide selection are
outside these commands. Run `upgrade-docs --revision N` without data only for a clean upgrade.
Use [chat review](#chat-review) or [terminal review](#terminal-review) for approval and separate closure.

## Supported CLI surface

Run `evospec --help` for the command list. Use `evospec help implement` for host intent.

### Install from source

For a published build, download the wheel and `SHA256SUMS` from the same
[GitHub release](https://github.com/Edulynch/OpenCode-EvoSpec/releases).
Compare the wheel digest with the manifest using `Get-FileHash -Algorithm SHA256`
or `sha256sum`. Stop on a mismatch. Install the verified local wheel with
`uv tool install ./evospec-0.27.2-py3-none-any.whl` and check `evospec --version`.
If v0.27.2 is unavailable, use the reviewed candidate revision below for testing.

For a source build, start outside the target project with Git, uv and Python 3.11 or newer.
Replace `REVIEWED_COMMIT` with the exact commit you inspected.

```sh
git clone https://github.com/Edulynch/OpenCode-EvoSpec.git
cd OpenCode-EvoSpec
git checkout --detach REVIEWED_COMMIT
git rev-parse HEAD
uv venv --python 3.11 .venv
uv pip install .
```

Activate with `source .venv/bin/activate` in Bash on Linux or `.venv\Scripts\Activate.ps1`
in PowerShell on Windows. Check that `evospec init --help` works and `evospec --help` omits
`direct`. Change to your project root in this environment. Start your host with the CLI on
its search path. Follow [setup](#explicit-project-setup).

### Reader and rollback boundary

Check [minimum reader revisions](migration.md#matrix) before recording evidence, approvals
or cancellations. Development wheels can share a version label with the published release.

## Universal CLI contract

### One workflow, separate clients

The CLI parses the command, resolves a project and client, validates the payload and renders the result.
All workflow clients call `WorkflowService.continuity`. Composed owns intent, session selection,
revision checks, documents, execution checkpoints, evidence and recovery. The CLI must reuse
`is_read_operation` and the [protocol schemas](agent-protocol.md) before dispatch. A read route
rejects a write phase. Output format changes neither effect nor permission.

| Client | Binding and lifetime | On mismatch |
| --- | --- | --- |
| Local terminal | Explicit project-bound handle for ordinary stateful work, described below | Fail before dispatch |
| Codex skills | Physical project root and native thread UUID | Require registration and the current thread |
| OpenCode commands | Project-bound OpenCode CLI handle | Reject missing registration, wrong root or handle |

Use `--client codex` in Codex and `--client opencode` in OpenCode. Never transfer permissions or
handles between clients. Share project history through Core.

### Terminal session lifecycle

1. Resolve the exact current directory or explicit `--project` root. Only doctor searches parents.
   `evospec session open` returns a new opaque handle for that root. Opening a session
   is local and does not initialize a Feature, write a ledger or change any user's settings.
2. The handle is a versioned, caller-held locator carrying a random 128-bit session nonce and a
   binding to the canonical root, physical directory identity and Core repository identity.
   Use the same deterministic root identity before initialization. Do not include mutable revision,
   selected Feature, credentials or approval data. The handle only correlates work in a trusted
   local environment. It does not authenticate a person or make a process trustworthy.
3. Pass it explicitly as `--session HANDLE` on each ordinary terminal write and session-aware read.
   Validate the version and root binding before use and check the physical directory again before
   publication. Map only a valid handle to a stable `cli:<nonce>` Core session. Reject raw session
   IDs, copied or moved roots, replaced directories and foreign handles. No global current session,
   parent PID heuristic, environment configuration edits or second selection database.
4. Separate shells open independent handles. Passing a handle intentionally resumes the same
   session across processes. Discard it to stop using it. Loss of a handle never transfers a
   running attempt. Read the checkpoint and reconcile through the supported recovery flow.
   Do not start the same work again to regain ownership.

Invocation sequence from source after v0.20.0:

```text
evospec session open --json
evospec --session HANDLE list --json
evospec --session HANDLE use 005 --revision N --json
evospec --session HANDLE status --json
evospec --client codex status --json
```

The first command returns the local handle. Use the revision from list for the selection.
The final line illustrates a separate Codex invocation in its own integrated root.
It never inherits the terminal selection.

An explicit target resolves only inside the selected project. Resolve a Feature code to its exact
ID at the observed revision. A targeted read never changes selection. Without a target, reads
use Core's explicit session selection, otherwise its latest open Feature in allocation order,
otherwise none. Report the selection source. Stateless status keeps the existing read-only
identity. List on a new root returns revision zero and no Features. Do not invent a selection.

Require exact IDs for writes to existing work. `use` changes only the requesting session by
default. A worktree-wide action needs the existing explicit scope and authorization. An explicit
mutation cannot silently retarget a session or weaken an operation's active-Feature requirement.
Two sessions can read concurrently. All writers share one project revision and one active execution
checkpoint. After another writer commits, reread before acting. A matching revision alone cannot
transfer a task. Begin and report require the original session, root, Feature, mandate when present
and Task. Successful report records work, never an independent test result or owner verdict.

### Operation map

The following payloads describe the public contract. Use the existing Core field names and
validators for nested objects, allowed combinations and limits. A CLI selector is resolved
before dispatch. R means read, W means revision-bound mutation, P means a separate protected
interaction. Every row uses the result and failure rules below.

| Public surface | Core operation and effect | Payload or restriction |
| --- | --- | --- |
| `session open` | Local locator only | Exact root, no caller-supplied identity |
| `status`, `list` | R status, list | Current selection or list, optional exact selector for list |
| `delegation` | R inspect or preview, P apply | Registered clients support chat grants and signed grants |
| `review FEATURE` | R review | Feature ID, optional work view and offset at a pinned revision |
| `review FEATURE --propose SCOPE` | R review | Registered client and JSON. No paging flags |
| Add `--relay PROPOSAL_ID` | P review_decision, complete or discontinue | Same client, scope and revision |
| `use` | R use without data, W use with target | Exact Feature, session scope by default |
| `specify` | W specify | Title, outcome, criteria, optional increments, tasks and plan |
| `plan` | W plan | Feature, plan text, bindings or work rows. Preserve 16,384 UTF-8 bytes |
| `tasks` | R list, W append | Task title, criteria IDs, optional increment, dependencies and mandate |
| `implement` | R queue/preflight, W start/begin/report | Scope and mode, then Task, then result and report |
| `verify` | R verify_preflight, W verify | Feature, Task, criterion, mandate if needed, basis and optional report |
| `test` | Bounded observation then W verify | Preflight IDs only. No supplied commands, exit codes or digests |
| `note` | W working_note | Feature, current note basis and question/answer or policy-permitted group. Unverified |
| `change` | W change | Explicit amendment of outcome, criteria or corrective work |
| `resume` | W resume | Explicit reconciliation or journal resolution, never auto-replay |
| `converge` | W converge | Exact correction criteria and task fields, no dependencies |
| `upgrade-docs` | W upgrade_markdown | Explicit clean-document upgrade only. No implicit migration |
| `constitution`, `stack` | R consult or preview | Consult current terms. Apply remains protected |
| `clarify`, `adopt`, `policy`, `discontinue` | R or W | See [chat decisions](#chat-decisions) |
| `adopt --discover -` | R adopt | Supply a JSON object with a nonempty `sources` array of authorized local paths |
| `review FEATURE --approve-all` | P review_decision | Displayed reports and document basis, up to 200 per batch |
| `review FEATURE --close` | P complete | Fresh basis, checks and separate interactive whole-Feature confirmation |

Leave unsupported discontinuation outcomes and rejection pending.
The local review flow uses fresh terminal receipts, independent of ordinary handles.
Keep both terminal prompts interactive. Refuse redirected confirmation and terminal flags with JSON.
A cancelled close leaves a previously confirmed batch intact.

Existing utilities stay outside the new workflow envelope. Version and help are local reads.
Doctor inspects readiness (0 ready, 1 attention, 2 error). Update checks release metadata
without installation. Integrate manages owned resources and the locator, with list and dry-run
for inspection. Keep their existing text and exit codes, including 2 for skipped indexed updates.

### JSON v1 and failure semantics

Text remains the default. For new ordinary commands, `--json` requests version 1. Emit one
UTF-8 JSON object and a newline on stdout, no prompts or progress. Use stderr for diagnostics.
On a syntactically valid JSON request, including a rejected payload, return exactly one of
these envelopes. The list example represents an empty project at revision zero.

```json
{"schema_version":1,"operation":"list","continuity":{"mode":"COMPOSED","revision":0,"features":[]}}
```

```json
{"schema_version":1,"operation":"plan","error":{"code":"STALE_REVISION","detail":"Read current state."}}
```

Use the canonical operation name. The local session-open exception returns `operation` equal to
`session_open` and `session: {"handle":"..."}` instead of continuity. Do not repeat the handle in
subsequent responses. Clients ignore additive fields and reject unknown major versions. No
mixing success and error. Preserve Core codes and omit raw payloads and secrets from errors.
CLI syntax errors before command dispatch retain usage on stderr and exit 2.

Use at most one `--data` JSON object inline or via `--data -` on stdin, bounded to 1 MiB UTF-8.
Reject duplicate keys, unknown fields, caller-provided authority and contradictory targets.
Supply one nonnegative `--revision N` for mutations, including zero for first specification.
For terminal prompts the CLI captures the revision and basis itself. Use the returned revision
even after a no-op. Compact output must retain omissions, next action, blockers, recovery signals
and separate technical, human and closure states. Fetch detail pages at the same revision.

| Exit | Meaning | Caller action |
| --- | --- | --- |
| 0 | Operation returned a result | Inspect readiness and evidence. Failed or unavailable checks can be valid results |
| 1 | Human cancelled or interrupted the interactive command | Reread state before continuing |
| 2 | Invalid request, binding, conflict, permission or operational failure | Inspect the code and reconcile |

Reject failed admission without changing authority or managed documents. Use `INVALID_REQUEST`
for invalid shapes, `INVALID_SESSION` for missing or malformed handles, `INVALID_PROJECT` for
root mismatches and `FEATURE_REQUIRED` for unavailable targets. Preserve `CONTINUITY_NOT_INITIALIZED`
on uninitialized workflow reads where Core raises it. For `STALE_REVISION` reread and reconsider.
For `OUTCOME_UNKNOWN` reconcile the original attempt. On `WRITE_PERMISSION_DENIED` stop at the
host boundary. For recovery or uncertain publication inspect the journal through Core before
retrying. An interrupted publication cannot be assumed to have left the project unchanged.

### Qualification boundary

[Offline workflows](../tests/test_explicit_workflow.py) cover selection, session isolation,
revision checks, recovery and evidence reuse. See the [matrix](migration.md#matrix).

## Codex and shared projects

Both hosts use `.evospec/integrations.json`. The manifests `.evospec/opencode-actions.json` and
`.evospec/codex-actions.json` bind resources to the physical root. A copied project requires
inspection. Refresh cannot rebind it.

Run `evospec integrate --refresh --dry-run` before `evospec integrate --refresh`.
Local refresh checks all registered hosts before changing files. It rolls back failed writes.
Keep unrelated settings and local edits. Inspect registered projects with `evospec integrate list`.
Preview `evospec integrate update --dry-run` before running `evospec integrate update`.

## uv Distribution

The [release guide][published] documents the v0.20.0 wheel. It lacks explicit actions.

### Update or uninstall

`evospec update` checks published versions. Rebuild source in a clean environment and check
the CLI before refreshing project files. Follow [rollback](migration.md#rollback) to disconnect
the project before removing its isolated environment.
