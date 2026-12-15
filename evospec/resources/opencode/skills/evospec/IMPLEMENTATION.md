# Advanced implementation and recovery

<!-- EvoSpec-managed: opencode-v2 -->

Read only the section needed after using the [Skill](SKILL.md). Core remains the authority for the exact revision, scope and allowed next action.

## Checkpoints and mandates

- For full agreed work, start `implement` with the current `feature_id`, `phase: "start"` and revision. Default mode is full `ALL`; `PARTIAL` takes exact `task_ids` or `increment_ids`. Before using a partial Increment, admit a Task linked to its criteria with `plan`. If full agreed work has no plan, Core can prepare direct work; add only technically necessary Tasks under the current mandate and exact Increment. Never bypass a mandate with an unbound call.
- A target-only request stays narrowed even after `FINISHED`. Use explicit `mode: "ALL"` at the current revision only when the user also requests the remaining agreed work and no attempt is unresolved. Keep compatible evidence; don't repeat implementation to change scope.
- Bind checks before dispatch. For objective build, test or browser probes with a reliable exit status, use `observed-shell` and the exact command as `check_target`. Run the host's foreground shell with the absolute repository `workdir` before reporting the attempt. `verify` can reuse its terminal result even after reconciliation. For a fresh check on reported work, call `verify` with `phase: "prepare"`, run only the check, then `verify` normally. Don't repeat implementation or paste a result.
- One unresolved checkpoint blocks other starts across the worktree. Use exact `feature_id`, `task_id`, and `mandate_id` for `begin`, `report`, and `verify` as applicable; verification also takes `criterion_id`. A current successful report or reconciliation can unblock dependents without completing the Task. Follow objective `next_verification` when demonstrable and `next_task` for remaining eligible work; don't retry failures or stop unrelated work solely because another Task lacks evidence. Leave later-Task checks pending until demonstrable, and never use another Task's receipt. Don't request subjective verdicts during Implement. A changed basis may return a Task to `READY`; start a new permitted attempt only if needed.
- If the first shared check is not demonstrable, inspect other `advisory_criterion_ids` in the compact Task rows or page `review` with `work_view: "tasks"` at the same revision. Match each ID to its current criterion, skip checks that need unfinished work, and record supported checks on their own Task. Do not repeatedly call a deferred check.
- A changed normative Feature or Increment Outcome or criterion can stale a mandate; formatting and technical plan notes do not. Reassess current Markdown and renew only where Core allows. A saved mandate without normative bindings can recover its exact checkpoint, not authorize new effects.

## Subjective review

Read `review` for the exact Feature, then pass one `review_presentations` entry's `question` unchanged as the sole item in the native `question` tool. It shows the criterion and report and lets the user choose **Yes** or **No**, with no required reason. A custom answer may include a reason, for example `No: the keyboard check is missing`.

After a clear answer, call `review_decision` directly with the read's revision, `feature_id`, `criterion_id`, `evidence_ref` and current `mandate_id` if present. Leave the decision and reason to the adapter. Don't insert another tool call, keep asking after cancellation, or infer a verdict if the client cannot display the question. A stale or ambiguous decision stays pending.

Rephrasing a rejected report does not clear the refusal. Dependents still need either a human acceptance of the current report or a superseding successful correction.

## Direct corrections and material changes

Keep a covered correction in its existing Task. If later agreement expands what an Add-button correction must deliver, change the same Feature and link any new Tasks to the exact new criteria and existing dependencies. Don't replay the original effect: if Core no longer accepts the old receipt in the new scope, reverify or report the blocker. For valid human edits, use readable typed aliases for new links and leave stable IDs intact. An admitted material change can open a new cycle; editorial edits do not reopen completed work.

## Recover the exact affected authority

- Unknown effects: read `status`, inspect the existing attempt and observed evidence, then use `resume` with `feature_id`, `task_id`, `reconcile: "COMPLETE"` or `"INCOMPLETE"`, `evidence_ref`, and current `mandate_id` if present. Restore attribution to the actual checkpoint; a different session cannot report or retarget it. If still unknown, stop. A persisted historical pause or detour has no new public writer; reconcile that record only (include `detour_summary` for its observed unresolved detour result).
- Pending publication: `status` gives `publication_recovery`. Plain `resume` is safe only for destinations matching journaled old or intended bytes. If the user chooses to retain conflicting human Markdown, use permissioned `resume` at the exact revision with `publication_resolution` (opaque token) and `preserve_current_paths` (full conflict list, not preview paths). Core refuses loss of queued IDs, links or decisions. If refused, preserve the journal and stop. For conflicting governance or a journal read dependency, stop and report the exact conflict; no manual restoration without explicit authorization for the path and effect. Preserve the user's bytes before any authorized restoration. Restore only proven admitted/journaled bytes (or proven prior absence), then recheck status. Never invent replacement bytes or replay a lost reply.
- `.evospec/state.json` blocks initialization: preserve it; no State-era converter exists. Use permissioned `upgrade_markdown` at the current revision only on explicit request to convert clean older Composed JSON-in-Markdown or refresh clean v0.11.0 Markdown. Preserve and reconcile conflicting edits first. Refresh preserves identities, evidence and checkpoints; it does not accept work or rewrite the Constitution or Stack.
- Missing decision detail: read `status` with `decision_view: "current"`; follow `decision_next_offset` as `decision_offset` at the same revision, and request `"history"` only when needed. For adoption uncertainty use `adopt` `impact` with exact `adoption.paths`; research only relevant sources. If a current rule is needed, clarify in project scope using the exact returned `decision_question` as `question`, complete `adoption_paths`, and active `supersedes` if replacing a rule. Never rewrite historical findings to remove a hold.
- Interrupted Complete: inspect the selected Feature and any pending publication. Resume the exact journal if required; do not repeat the command against an unknown outcome. An older current accepted-but-open decision remains reusable, not closed.

## Controlled technical English

For new technical records, use concise American English unless preserving user terms. State one observable outcome per requirement, with an actor, condition and active verb. Keep definitions, identifiers, quotations and historical records intact. Use MUST, MUST NOT, SHOULD and MAY for requirements, prohibitions, recommendations and options. This profile is STE-inspired; it is not a grammar check or conformance claim. Reply in the user's language.

Write for someone opening the Markdown cold. In an optional plan, explain the real sequence, trade-offs and verification when known; omit empty sections. In decisions, state what changed and why when recorded, linking to the canonical material instead of pasting a payload.
