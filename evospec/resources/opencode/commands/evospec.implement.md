---
description: Dispatch and checkpoint eligible Tasks in the selected Feature.
---
<!-- EvoSpec-managed: opencode-v2 -->
Read current canonical status and load only the guide for the reported mode when needed. By default, implement all currently agreed eligible work in the selected Feature; `--all` is a compatibility spelling only. A natural-language Task or Increment target narrows the request to that exact current item. Resolve it from Core's current projection, and ask one concise question if it is ambiguous. Use the exact current Feature/Task/Increment IDs and revision internally; follow the mode-specific guide for Core's checkpoint, report, verification and recovery steps. Re-query Core after each result. Respect the current scope and host permissions; stop on a material decision, denial/cancellation, failure, unknown outcome or Core blocker. `continúa` preserves current bounds. Never close, commit, or expand scope implicitly. User input: $ARGUMENTS
