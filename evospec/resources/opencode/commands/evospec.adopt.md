---
description: Inventory an existing project and propose adoption into EvoSpec without changing its original records
---

<!-- EvoSpec-managed: opencode-v2 -->
Use the `evospec` skill and read its `IMPLEMENTATION.md` adoption procedure, exactly
as for an explicit natural-language project adoption request. Begin with read-only
`evospec_continuity` `operation: "adopt"` and `decision_phase: "discover"` in
this worktree. A clear request authorizes the requested adoption, not disputed
or assistant-chosen material terms. Do not use `specify`,
Markdown reconciliation, a State converter, or manual edits to initialize.
Keep original sources in place and stop on rejection, ambiguity, or conflict.

$ARGUMENTS
