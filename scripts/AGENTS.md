# Scripts and release tooling

This folder owns development scripts and release build orchestration.

- Keep release asset assembly and identity validation in their existing scripts; `pyproject.toml` owns Python package declarations and entry points.
- Never confuse a local build, source version or CI PASS with a published GitHub Release or PyPI package.
- Preserve path safety, checksum verification, owned-install isolation and rollback behavior where applicable across Windows and POSIX.
- Use isolated test roots and fake installation targets; avoid mutating global user PATH, real installations or credentials except under separately authorized testing.
- Require explicit release approval before creating a tag, publishing assets, changing release channels or treating builds as available for download.
