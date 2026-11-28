---
description: Show authoritative EvoSpec status without mutation.
---
<!-- EvoSpec-managed: opencode-v2 -->
With no arguments, call `evospec_continuity` status only. If it returns valid composed state, report the selected Feature, optional Increments, Tasks, each criterion's evidence state, pending review decisions, pauses, unknown outcomes, close readiness/blockers, Core-provided failure/staleness reasons and next eligible Task. Keep semantic edits, formatting/notes drift, generated checklist drift and identity/reference conflicts distinct; do not treat a report/check as acceptance or closure. If there is no composed mode or Core reports legacy `MIXED_AUTHORITY`, call only `evospec_context` and report its legacy projection, including any `REPORTED_UNVERIFIED` checkpoint. Corrupt or diverged state is a stop, not a repair invitation. A status request never initializes, resumes, accepts, selects, reconciles, upgrades, closes or writes. User input: $ARGUMENTS
