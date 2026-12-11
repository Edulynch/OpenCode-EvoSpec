# Documentation placement and evidence rules

This folder describes EvoSpec; it is not the runtime record store.

- Put architecture in `architecture.md`, method-level behavior in `methodology.md`, the wire contract in `agent-protocol.md`, OpenCode usage and adoption in `opencode.md`, and CLI behavior in `standalone-cli.md`.
- Put hosted CI and qualification in `release-readiness.md`. Cite historical State-era evidence by exact Git revision, not as current operating instructions.
- Explicitly distinguish proposed methodology, implemented Core behavior, qualified native-host behavior and published releases. None implies the others.
- Document paths, commands, schema numbers and permission behavior from current code and verified evidence; never convert tests or aspirations into unqualified PASS claims.
- Link to the canonical code/record instead of copying mutable Feature/Slice/Task state into documentation.
- Keep the [README](../README.md) product-facing and the [roadmap](../ROADMAP.md) focused on milestone state.
