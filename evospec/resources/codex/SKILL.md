---
name: evospec
description: "Use EvoSpec in Codex for spec-driven features, decisions and handoffs in English or Spanish."
metadata:
  opencode/autoinvoke: "false"
---

# EvoSpec in Codex

Use the project's **evospec** MCP tools. Work in the user's language. For example,
`$evospec resume the current feature` or `$evospec revisa qué falta para terminar`.

## Find the current work

1. Call **read** with `{"operation":"status"}`. Use **read** with `list` for other Features.
   An empty project returns `CONTINUITY_NOT_INITIALIZED` on status. Confirm revision 0 with `list`.
2. Check the selected Feature, mandate, Task, revision and blockers. If selection is ambiguous, ask.
   To select existing work, use **write** with `use` and the exact `feature_id` in `data`.
3. If the tools are unavailable, stop and suggest `evospec doctor` from the project root.
   Never edit authority files, run the protocol directly, or replace missing tools with invented results.

## Start or continue

Send `operation` and an object `data`. Every write requires the last observed `expected_revision`.
Only an uninitialized project starts at 0. Read again on a conflict and reconcile before proceeding.
Use exact IDs from `continuity.feature`, its `tasks`, `criteria` and `mandate`. Follow paged **read** results.
Omit root overrides, thread identities and approval metadata.

- Read `constitution` with `decision_phase: "consult"` before planning and starting work.
  Check the current rules and `stack`. If applicable, pass `constitution_review` with the exact
  version `id` and `status: "COMPATIBLE"` only after checking the proposed effect. Stop on a conflict.
- For a new Feature, agree on outcome and checks first. Example **write** for an empty project

  ```json
  {
    "operation": "specify",
    "expected_revision": 0,
    "data": {
      "title": "Export report",
      "outcome": "Users can download a report.",
      "criteria": [{"description": "Document the export", "check_kind": "review", "check_target": "README.md"}],
      "tasks": [{"title": "Explain the export", "criteria": [0]}]
    }
  }
  ```

- For a plan, send `plan` with `feature_id` and `plan`. Inspect the queue with **read** and `tasks`.
- Only on a request to implement, send `implement` with `feature_id`, `phase: "start"`,
  the requested scope (e.g. `mode: "ALL"` for all Tasks) and `close_feature: false`.
  Use `phase: "begin"` with `feature_id`, `mandate_id` and `task_id` before editing.
  Report the same IDs with `phase: "report"`, `result` and a factual `report`.
  Use `SUCCEEDED` only for work actually done. Surface blocked work immediately.

## Evidence and decisions

- Read `verify_preflight` with `feature_id`, `task_id`, `criterion_id` and the active `mandate_id`.
  Send those IDs to **write** with `verify` for an artifact, or include `report` for a review.
  For Python unittest or Node test results use **decide** with `verify` and just the IDs. The user
  supplies the exit code and output digest. Never invent a test receipt or claim shell observation.
- For `clarify`, `constitution`, `stack` or `adopt`, read a `decision_phase: "preview"` first.
  Use the same inputs with `decision_phase: "apply"` in **decide** only at the user's request.
  Show the exact change and consequences. Respect cancellation and unavailable confirmations.
- For pending reviews read `review` with `feature_id`, `work_view: "reviews"` and `work_offset: 0`.
  Propose one `review_decision` through **decide** with `feature_id`, `evidence_ref` and
  `decision` (`ACCEPTED` or `REJECTED`). A report alone is never acceptance.
- Only on owner request, use **decide** `approval_policy` with the selected Feature ID, version 1 and
  mode STANDARD (single notes), GROUPED (up to eight), or EXPLICIT (protected clarification only).
  Explain the project-wide impact. If confirmation is unavailable leave the policy unchanged.
- Only on an explicit request to stop delivery, propose `discontinue` through **decide** with the
  selected `feature_id`, an `outcome` of `CANCELED` or `NO_GO` and a short `reason`. Reconcile
  unknown work first. Explain the permanent effect before the form. Preserve history and use a
  new Feature for any later restart.
- Only when explicitly asked to finish the whole selected Feature, use **decide** with
  `complete` and just `feature_id` in `data`. This requires a separate user confirmation.
- End with a fresh status, what changed, observed checks, open blockers and the next action.
  Never silently accept or close work, change host settings, or select a different model.
