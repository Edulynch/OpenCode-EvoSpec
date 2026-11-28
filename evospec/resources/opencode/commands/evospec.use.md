---
description: Inspect or select the Feature for this session or worktree.
---
<!-- EvoSpec-managed: opencode-v2 -->
Call `evospec_continuity` with `operation: "use"`. With no target, this is read-only and reports the session selection or worktree default. For an explicit selection, resolve the requested exact ID, displayed Feature name, or one-based choice against the current projection; ask which Feature if it is ambiguous. Select for this session by default; change the shared worktree default only when explicitly requested. Selection does not start, accept, resume, or authorize work. Never choose the newest Feature. User input: $ARGUMENTS
