"""Project-local Codex skill and a bounded, reversible MCP configuration block."""

from __future__ import annotations

from dataclasses import dataclass
from hashlib import sha256
from importlib.resources import files
import json
import os
from pathlib import Path
import re
import tomllib
from typing import cast

from .agent_protocol_schema import ProtocolError, decode_request
from .opencode_integration import (
    CODEX_MANIFEST as MANIFEST,
    IntegrationInspection,
    IntegrationResult,
    _Operation,
    _Plan,
    _REGISTRY,
    _Snapshot,
    _content,
    _registry_membership,
    _snapshot,
    core_command,
    project_directory_id,
)
from .persistence import IntegrationRegistryError, ProjectIdentity

SKILL = ".agents/skills/evospec/SKILL.md"
CONFIG = ".codex/config.toml"
_BEGIN = b"\n# >>> EvoSpec managed MCP >>>\n"
_END = b"# <<< EvoSpec managed MCP <<<\n"


def _config(root: Path) -> bytes:
    command, *args = core_command("codex_mcp")
    args.extend((str(root), *(str(part) for part in project_directory_id(root))))
    # Inherit the launch directory. Pinning cwd to the original absolute path
    # would let a copied config run against a different checkout.
    block = (
        "[mcp_servers.evospec]\n"
        f"command = {json.dumps(command, ensure_ascii=False)}\n"
        f"args = {json.dumps(args, ensure_ascii=False)}\n"
        'default_tools_approval_mode = "writes"\n'
    )
    return _BEGIN + block.encode() + _END


def _server(content: bytes) -> object:
    data = tomllib.loads(content.decode("utf-8"))
    servers = data.get("mcp_servers", {})
    if not isinstance(servers, dict):
        raise ValueError("invalid MCP table")
    return servers.get("evospec")


@dataclass(frozen=True)
class _Config:
    prefix: bytes
    block: bytes | None
    suffix: bytes

    @classmethod
    def read(cls, raw: bytes) -> _Config:
        existing = _server(raw)
        if _BEGIN not in raw and _END not in raw and existing is None:
            return cls(raw, None, b"")
        if raw.count(_BEGIN) != 1 or raw.count(_END) != 1:
            raise ValueError("ambiguous or unowned Codex integration")
        prefix, _, rest = raw.partition(_BEGIN)
        body, end, suffix = rest.partition(_END)
        block = _BEGIN + body + end
        config = cls(prefix, block, suffix)
        if not end or existing is None or existing != _server(block):
            raise ValueError("conflicting Codex settings")
        config.replace(b"")
        return config

    def replace(self, desired: bytes) -> bytes:
        # Retain the line boundary if users added a new section after our block.
        boundary = b"\n" if (self.prefix and self.suffix and not self.prefix.endswith(b"\n")
                             and not self.suffix.startswith((b"\n", b"\r\n"))) else b""
        updated = self.prefix + (desired or boundary) + self.suffix
        if _server(updated) != _server(desired):
            raise ValueError("EvoSpec settings could not be isolated")
        return updated


def _manifest(skill: bytes, block: bytes, created: bool) -> bytes:
    return (json.dumps({
        "schema": 1, "integration": "codex", "created_config": created,
        "skill_sha256": sha256(skill).hexdigest(), "block_sha256": sha256(block).hexdigest(),
    }, sort_keys=True, indent=2) + "\n").encode()


def _ownership(raw: bytes) -> tuple[str, str, bool]:
    doc = decode_request(raw.decode())
    if (set(doc) != {"schema", "integration", "created_config", "skill_sha256", "block_sha256"}
            or type(doc["schema"]) is not int or doc["schema"] != 1 or doc["integration"] != "codex"
            or type(doc["created_config"]) is not bool):
        raise ValueError("invalid Codex manifest")
    for key in ("skill_sha256", "block_sha256"):
        if not isinstance(doc[key], str) or not re.fullmatch("[0-9a-f]{64}", cast(str, doc[key])):
            raise ValueError("invalid resource hash")
    return cast(str, doc["skill_sha256"]), cast(str, doc["block_sha256"]), doc["created_config"]


def _state(current: bytes | None, expected: bytes, digest: str | None) -> str:
    if current is None:
        return "MISSING"
    if sha256(current).hexdigest() != digest:
        return "CONFLICT"
    return "CURRENT" if current == expected else "STALE"


@dataclass(frozen=True)
class CodexIntegrationProvider:
    @property
    def name(self) -> str:
        return "codex"

    def discover_legacy(self, root: Path) -> bool:
        # Never infer ownership from an unrelated .codex directory or third-party skill.
        return os.path.lexists(root / MANIFEST)

    def inspect(self, root: Path) -> IntegrationInspection:
        try:
            before, providers = _registry_membership(root)
            preview = self._plan(root, remove=False, registry_before=before, registry_content=None)
        except (OSError, IntegrationRegistryError):
            return IntegrationInspection("UNREADABLE", "UNREADABLE", ())
        registration = "CURRENT" if self.name in providers else "MISSING"
        if isinstance(preview, IntegrationResult):
            return IntegrationInspection(registration, "CONFLICT", tuple((p, "CONFLICT") for p in preview.conflicts))
        changes = {op.path for op in preview.operations}

        def state(name: str) -> str:
            path = root / name
            if preview.observed[path] is None:
                return "MISSING"
            return "STALE" if path in changes else "CURRENT"

        return IntegrationInspection(registration, state(MANIFEST), ((SKILL, state(SKILL)), (CONFIG, state(CONFIG))))

    def _plan(
        self, root: Path, *, remove: bool,
        registry_before: _Snapshot | None, registry_content: str | None,
        indexed: ProjectIdentity | None = None,
    ) -> _Plan | IntegrationResult:
        identity = project_directory_id(root)
        observed = {root / _REGISTRY: registry_before}
        for name in (MANIFEST, SKILL, CONFIG):
            try:
                observed[root / name] = _snapshot(root / name, root)
            except OSError:
                return IntegrationResult((), (name,))
        manifest, skill, raw = (_content(observed[root / name]) for name in (MANIFEST, SKILL, CONFIG))
        if manifest is None:
            if indexed is not None:
                return IntegrationResult((), (MANIFEST,))
            old_skill = old_block = None
            created = raw is None
        else:
            try:
                old_skill, old_block, created = _ownership(manifest)
            except (ValueError, ProtocolError, RecursionError):
                return IntegrationResult((), (MANIFEST,))

        desired_skill = files("evospec").joinpath("resources", "codex", "SKILL.md").read_bytes()
        desired_block = _config(root)
        try:
            config = _Config.read(raw or b"")
            content = config.replace(b"" if remove else desired_block)
        except (ValueError, RecursionError):
            return IntegrationResult((), (CONFIG,))
        conflicts = []
        for name, status in ((SKILL, _state(skill, desired_skill, old_skill)),
                             (CONFIG, _state(config.block, desired_block, old_block))):
            if status == "CONFLICT" or (indexed is not None and status == "MISSING"):
                conflicts.append(name)
        if conflicts:
            return IntegrationResult((), tuple(conflicts))

        operations: list[_Operation] = []

        def change(name: str, content: bytes | None) -> None:
            path = root / name
            if _content(observed[path]) != content:
                operations.append(_Operation(path, content))

        change(SKILL, None if remove else desired_skill)
        if not remove or config.block is not None:
            change(CONFIG, None if remove and created and not content else content)
        change(MANIFEST, None if remove else _manifest(desired_skill, desired_block, created))
        if registry_content is not None:
            change(_REGISTRY, registry_content.encode())
        return _Plan(root, identity, operations, observed)
