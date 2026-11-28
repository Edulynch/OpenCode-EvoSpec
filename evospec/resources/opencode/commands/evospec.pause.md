---
description: Persist a pause and optional related or external detour.
---
<!-- EvoSpec-managed: opencode-v2 -->
Read current canonical context, then use `evospec_continuity` at its exact revision to record why work is pausing. For a related or external detour, record its relationship and title plus the exact current Task to return to; ask only if the relationship or return point is materially ambiguous. A pause is durable bookkeeping, not cancellation: an in-flight operation remains unresolved and blocks another Task until reconciled. Preserve unrelated changes. User input: $ARGUMENTS
