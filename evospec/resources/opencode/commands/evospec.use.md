---
description: Inspect or select the Feature for this session or worktree.
---
<!-- EvoSpec-managed: opencode-v2 -->
Read `evospec_continuity` status first. If it identifies composed mode, call `evospec_continuity` with `operation: "use"`; with no target, this is a read-only query and needs no companion guide. If there is no composed mode or Core reports legacy `MIXED_AUTHORITY`, call only `evospec_context` and report its projection without inferring a composed selection operation. For an explicit composed selection, resolve the requested exact ID, displayed Feature name, or one-based choice against the current projection; ask which Feature if it is ambiguous. Select for this session by default; change the shared worktree default only when explicitly requested. Selection does not start, accept, resume, or authorize work. Never choose the newest Feature. User input: $ARGUMENTS
