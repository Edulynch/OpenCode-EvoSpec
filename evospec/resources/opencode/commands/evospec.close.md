---
description: Request explicit closure of a fully checked composed Feature.
---
<!-- EvoSpec-managed: opencode-v2 -->
Apply the `evospec` skill's **Projection reuse and stops** rule. Proceed only for a clear explicit close request or still-valid explicit close intent recorded by Core. If a prior `accept` or `close` outcome is unresolved, stop and use supported recovery before retrying.

- If a complete matching Core projection shows `READY` with an exact `CURRENT` acceptance, close against that existing receipt. Use the exact Feature ID, applicable mandate ID, acceptance ID and projected revision. Do not record another `accept`, including after recovery of a lost acceptance reply.
- Without an eligible receipt, record a reasoned `accept` only if Core shows `ACCEPTANCE_REQUIRED` or `ACCEPTANCE_STALE`, evidence is current, intent still applies, and `accept` is legal. If its result qualifies for immediate reuse and projects `READY` with the exact receipt, call `close` with the exact Feature and applicable mandate IDs, `CURRENT` acceptance ID and returned revision, without an intervening read or mutation. Otherwise follow the skill's status/recovery rule; do not guess an ID or replay a write.

Never auto-renew stale acceptance. Check current status and rerun only missing or stale checks; explain any remaining blocker and the next safe step. Acceptance and closure are separate permissioned writes. Core checks current evidence, input freshness and acceptance adjacency. Report acceptance or closure only when Core confirms it; if already closed, do not close again. Passing checks, a mandate and host permission do not close work. User input: $ARGUMENTS
