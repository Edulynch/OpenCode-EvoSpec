# This repository's local OpenCode resources

The canonical distributed EvoSpec commands, skill and plugin live in
[`evospec/resources/opencode/`](../evospec/resources/opencode/). The resource
map in [`evospec/opencode_integration.py`](../evospec/opencode_integration.py)
defines what the supported integration generates in `.opencode/`.

- Change the packaged source or its integration owner, not generated local copies. Preserve unrelated foreign tooling and user-owned resources.
- Do not write accepted Feature/Slice/Task records, decisions, test evidence or Living Specs into local command Markdown or skills. Use Core-managed state and supported tools.
- A command is an interface, not workflow authority. Observe returned legal actions, current revisions, source identity, explicit human gates and native host permissions.
- Do not change the active model, provider, credentials or global OpenCode settings for an EvoSpec test.
