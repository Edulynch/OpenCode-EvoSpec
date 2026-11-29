---
description: Show authoritative EvoSpec status without mutation.
---
<!-- EvoSpec-managed: opencode-v2 -->
Call `evospec_continuity` status only; this direct read-only query needs no companion guide. Report the selected Feature, optional Increments, Tasks, each criterion's evidence state, pending review decisions, pauses, unknown outcomes, close readiness/blockers, Core-provided failure/staleness reasons and next eligible Task. Keep semantic edits, formatting/notes drift, generated checklist drift and identity/reference conflicts distinct; do not treat a report/check as acceptance or closure. If continuity is missing, corrupt, mixed, or diverged, report Core's exact uncertainty and stop; never call a legacy context route or repair it. A status request never initializes, resumes, accepts, selects, reconciles, upgrades, closes or writes. User input: $ARGUMENTS
