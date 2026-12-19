"""Reversible project-local Codex skill with default MCP or opt-in Direct transport."""

from __future__ import annotations

from dataclasses import dataclass
from hashlib import sha256
from importlib.resources import files
import json
import os
from pathlib import Path
import re
import sys
import tomllib
from typing import Literal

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
from .persistence import IntegrationRegistryError, ProjectIdentity, load_integration_providers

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


def _direct_manifest(root: Path, identity: tuple[int, int], skill: bytes) -> bytes:
    # Detect a copied project or a different CLI on PATH without embedding machine paths in the skill.
    paths = (root, Path(sys.executable).resolve(strict=True), Path(__file__).resolve(strict=True).parent)
    binding = json.dumps([*identity, *(os.path.normcase(path) for path in paths)])
    return (json.dumps({
        "schema": 2, "integration": "codex", "transport": "direct",
        "skill_sha256": sha256(skill).hexdigest(), "binding_sha256": sha256(binding.encode()).hexdigest(),
    }, sort_keys=True, indent=2) + "\n").encode()


Transport = Literal["mcp", "direct"]


@dataclass(frozen=True)
class _Ownership:
    transport: Transport
    skill: str | None
    block: str | None
    created: bool


def _ownership(raw: bytes) -> _Ownership:
    doc = decode_request(raw.decode())
    if doc.get("integration") != "codex" or type(doc.get("schema")) is not int:
        raise ValueError("invalid Codex manifest")

    def digest(key: str) -> str:
        value = doc.get(key)
        if not isinstance(value, str) or not re.fullmatch("[0-9a-f]{64}", value):
            raise ValueError("invalid resource hash")
        return value

    common = {"schema", "integration", "skill_sha256"}
    if (doc["schema"] == 1 and set(doc) == common | {"created_config", "block_sha256"}
            and type(doc["created_config"]) is bool):
        return _Ownership("mcp", digest("skill_sha256"), digest("block_sha256"), doc["created_config"])
    if (doc["schema"] == 2 and set(doc) == common | {"transport", "binding_sha256"}
            and doc["transport"] == "direct"):
        _ = digest("binding_sha256")
        return _Ownership("direct", digest("skill_sha256"), None, False)
    raise ValueError("invalid Codex manifest")


@dataclass(frozen=True, slots=True)
class CodexInspection(IntegrationInspection):
    transport: Transport


@dataclass(frozen=True, slots=True)
class _CodexPlan(_Plan):
    transport: Transport


def _state(current: bytes | None, expected: bytes, digest: str | None) -> str:
    if current is None:
        return "MISSING"
    if sha256(current).hexdigest() != digest:
        return "CONFLICT"
    return "CURRENT" if current == expected else "STALE"


@dataclass(frozen=True)
class CodexIntegrationProvider:
    # None preserves an installed mode on inspection, refresh and removal.
    transport: Transport | None = None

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

        names = (SKILL,) if preview.transport == "direct" else (SKILL, CONFIG)
        return CodexInspection(registration, state(MANIFEST), tuple((n, state(n)) for n in names), preview.transport)

    def _plan(
        self, root: Path, *, remove: bool,
        registry_before: _Snapshot | None, registry_content: str | None,
        indexed: ProjectIdentity | None = None,
    ) -> _CodexPlan | IntegrationResult:
        identity = project_directory_id(root)
        observed = {root / _REGISTRY: registry_before}
        for name in (MANIFEST, SKILL, CONFIG):
            try:
                observed[root / name] = _snapshot(root / name, root)
            except OSError:
                return IntegrationResult((), (name,))
        manifest, skill, raw = (_content(observed[root / name]) for name in (MANIFEST, SKILL, CONFIG))
        if manifest is None:
            if indexed is not None or (not remove and self.name in load_integration_providers(root)):
                # A registration alone cannot tell us which transport was chosen.
                return IntegrationResult((), (MANIFEST,))
            owner = _Ownership(self.transport or "mcp", None, None, raw is None)
        else:
            try:
                owner = _ownership(manifest)
            except (ValueError, ProtocolError, RecursionError):
                return IntegrationResult((), (MANIFEST,))
            if self.transport is not None and self.transport != owner.transport:
                return IntegrationResult((), (MANIFEST,))

        direct = owner.transport == "direct"
        source = "DIRECT.md" if direct else "SKILL.md"
        desired_skill = files("evospec").joinpath("resources", "codex", source).read_bytes()
        states = [(SKILL, _state(skill, desired_skill, owner.skill))]
        desired_config = raw
        try:
            if direct:
                # Observe conflicts, but never write the user's config or require its removal.
                if not remove and _Config.read(raw or b"").block is not None:
                    return IntegrationResult((), (CONFIG,))
                desired_manifest = _direct_manifest(root, identity, desired_skill)
            else:
                desired_block = _config(root)
                config = _Config.read(raw or b"")
                states.append((CONFIG, _state(config.block, desired_block, owner.block)))
                if not remove or config.block is not None:
                    content = config.replace(b"" if remove else desired_block)
                    desired_config = None if remove and owner.created and not content else content
                desired_manifest = _manifest(desired_skill, desired_block, owner.created)
        except (ValueError, RecursionError):
            return IntegrationResult((), (CONFIG,))
        conflicts = tuple(name for name, status in states
                          if status == "CONFLICT" or (indexed is not None and status == "MISSING"))
        if conflicts:
            return IntegrationResult((), conflicts)

        operations: list[_Operation] = []

        def change(name: str, content: bytes | None) -> None:
            path = root / name
            if _content(observed[path]) != content:
                operations.append(_Operation(path, content))

        change(SKILL, None if remove else desired_skill)
        if not direct:
            change(CONFIG, desired_config)
        change(MANIFEST, None if remove else desired_manifest)
        if registry_content is not None:
            change(_REGISTRY, registry_content.encode())
        return _CodexPlan(root, identity, operations, observed, owner.transport)
