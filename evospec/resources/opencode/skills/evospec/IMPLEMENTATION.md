# Advanced implementation and recovery

<!-- EvoSpec-managed: opencode-v2 -->

Read only the section needed after using the [Skill](SKILL.md). Core remains the authority for the exact revision, scope and allowed next action.

## Checkpoints and mandates

- For full agreed work, start `implement` with the current `feature_id`, `phase: "start"` and revision. Default mode is full `ALL`; `PARTIAL` takes exact `task_ids` or `increment_ids`. Before using a partial Increment, admit a Task linked to its criteria with `plan`. If full agreed work has no plan, Core can prepare direct work; add only technically necessary Tasks under the current mandate and exact Increment. Never bypass a mandate with an unbound call.
- If the user explicitly requests a priority first **and then** the remaining agreed work, start `PARTIAL`; wait for `FINISHED` and no unresolved execution before starting `ALL` at the current revision. A target-only request stays narrowed. Carry current compatible evidence forward and never repeat a completed attempt just to switch scope.
- Bind unbound criteria before dispatch with `criterion_bindings` at `plan` or `implement` start (`criterion_id`, `check_kind`, `check_target`). Choose the check that observes the actual outcome; don't weaken the criterion because a check is unavailable. Core's linked evidence, not a shell result pasted into a tool field, establishes verification.
- One unresolved checkpoint blocks other starts across the worktree. Use exact `feature_id`, `task_id`, and `mandate_id` as applicable for `begin`, `report`, and `verify`; for verification, add the exact `criterion_id`. Use the projected `next_verification` even without a next Task. A changed basis may return a Task to `READY`: start a new permitted attempt if needed, and leave source unchanged if only verification is needed.
- A changed normative Feature or Increment Outcome or criterion can stale a mandate; formatting and technical plan notes do not. Reassess current Markdown and renew only where Core allows. A saved mandate without normative bindings can recover its exact checkpoint, not authorize new effects.

## Direct corrections and material changes

Keep a covered correction in its existing Task. If later agreement expands what an Add-button correction must deliver, change the same Feature and link any new Tasks to the exact new criteria and existing dependencies. Don't replay the original effect: if Core no longer accepts the old receipt in the new scope, reverify or report the blocker. For valid human edits, use readable typed aliases for new links and leave stable IDs intact. An admitted material change can open a new cycle; editorial edits do not reopen completed work.

## Recover the exact affected authority

- Unknown effects: read `status`, inspect the existing attempt and observed evidence, then use `resume` with `feature_id`, `task_id`, `reconcile: "COMPLETE"` or `"INCOMPLETE"`, `evidence_ref`, and current `mandate_id` if present. Restore attribution to the actual checkpoint; a different session cannot report or retarget it. If still unknown, stop. A persisted historical pause or detour has no new public writer; reconcile that record only (include `detour_summary` for its observed unresolved detour result).
- Pending publication: `status` gives `publication_recovery`. Plain `resume` is safe only for destinations matching journaled old or intended bytes. If the user chooses to retain conflicting human Markdown, use permissioned `resume` at the exact revision with `publication_resolution` (opaque token) and `preserve_current_paths` (full conflict list, not preview paths). Core refuses loss of queued IDs, links or decisions. If refused, preserve the journal and stop. For conflicting governance or a journal read dependency, stop and report the exact conflict; no manual restoration without explicit authorization for the path and effect. Preserve the user's bytes before any authorized restoration. Restore only proven admitted/journaled bytes (or proven prior absence), then recheck status. Never invent replacement bytes or replay a lost reply.
- `.evospec/state.json` blocks initialization: preserve it; no State-era converter exists. When Core reports `UPGRADE_REQUIRED` for older Composed JSON-in-Markdown, use permissioned `upgrade_markdown` only on explicit request and clean, unmixed sources. This preserves existing identities, evidence and checkpoints; it isn't State migration.
- Missing decision detail: read `status` with `decision_view: "current"`; follow `decision_next_offset` as `decision_offset` at the same revision, and request `"history"` only when needed. For adoption uncertainty use `adopt` `impact` with exact `adoption.paths`; research only relevant sources. If a current rule is needed, clarify in project scope using the exact returned `decision_question` as `question`, complete `adoption_paths`, and active `supersedes` if replacing a rule. Never rewrite historical findings to remove a hold.
- Interrupted Complete: inspect the selected Feature's current evidence and receipt. Current acceptance can be reused for Close; accepted-but-open is not closed. Only the user's native Complete can accept or close; never replay an unknown outcome or use older evidence as current approval.

## Controlled technical English

For new technical records, use concise American English unless preserving user terms. State one observable outcome per requirement, with an actor, condition and active verb. Keep definitions, identifiers, quotations and historical records intact. Use MUST, MUST NOT, SHOULD and MAY for requirements, prohibitions, recommendations and options. This profile is STE-inspired; it is not a grammar check or conformance claim. Reply in the user's language.
