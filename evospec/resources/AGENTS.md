# Distributed resources ownership

This directory contains source assets packaged by EvoSpec for consumers. These are **not** live consumer-project state or local development copies.

- Generate Codex skills under `codex/skills/` and OpenCode commands under `opencode/commands/`
  from `../action_catalog.py`. The resource map in `../explicit_integration.py` controls installation.
- Do not edit generated assets inside a consumer project's `.opencode/` to fix a packaging issue; change the canonical packaged source, then verify the integration/refresh behavior.
- Do not write Feature agreements, Slice criteria, task progress, decisions, test receipts or Living Specs into this directory.
- When changing an asset, consider source packaging, hash ownership, conflict behavior and corresponding adapter tests.
