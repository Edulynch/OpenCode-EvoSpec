---
description: Opt a fresh or already-composed worktree into a document-backed Feature.
---
<!-- EvoSpec-managed: opencode-v2 -->
Use the dedicated `evospec_continuity` tool and the `evospec` skill's **Projection reuse and stops** rule. In an already Composed worktree, use the exact current revision. Only the exact Core `CONTINUITY_NOT_INITIALIZED` result from status for the executing worktree establishes a fresh root. Only an explicit request for a new Feature permits `specify` with `expected_revision=0` there, subject to ordinary host write permission. A status request never initializes.

Supply the outcome, its requested scope and constraints, and at least one
observable criterion with an appropriate supported check. A plan, Increments,
and Tasks are optional; do not require the user to author them. Resolve only
material scope choices. Report what Core recorded, not Feature acceptance or an
implementation grant. User input: $ARGUMENTS
