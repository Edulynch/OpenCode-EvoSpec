"""Explicit project commands and skills. No workflow state or host transport."""

from __future__ import annotations

from dataclasses import dataclass
from hashlib import sha256
from importlib.resources import files
import json
import os
from pathlib import Path
import re
import tomllib

from .action_catalog import ACTIONS
from .agent_protocol_schema import ProtocolError, decode_request
from .integrations import (
    CODEX_MANIFEST, EXPLICIT, MANIFEST, IntegrationInspection, IntegrationResult, _Operation,
    _Plan, _REGISTRY, _Snapshot, _content, _registry_membership, _resource_hashes, _snapshot,
    project_directory_id,
)
from .persistence import ProjectIdentity, load_integration_providers


def _resources(agent: str) -> dict[str, bytes]:
    package = files("evospec").joinpath("resources", agent)
    if agent == "opencode":
        return {f".opencode/commands/evospec.{a.name}.md":
                package.joinpath("commands", f"evospec.{a.name}.md").read_bytes() for a in ACTIONS}
    # Install policies before exposing skills. Reverse this order for removal.
    return {f".agents/skills/evospec-{a.name}/{suffix}":
            package.joinpath("skills", f"evospec-{a.name}", *suffix.split("/")).read_bytes()
            for suffix in ("agents/openai.yaml", "SKILL.md") for a in ACTIONS}


def _ownership(raw: bytes, name: str, root: Path, identity: tuple[int, int],
               resources: dict[str, bytes]) -> dict[str, str]:
    data = decode_request(raw.decode())
    digests = data.pop("resources", None)
    directory = data.get("directory")
    # Only the exact previous catalog is upgradeable. Never claim new paths already on disk.
    previous = resources.keys() - {
        ".opencode/commands/evospec.delegation.md",
        ".agents/skills/evospec-delegation/SKILL.md", ".agents/skills/evospec-delegation/agents/openai.yaml",
    }
    if (type(data.get("schema")) is not int or data != _binding(name, root, identity)
            or not isinstance(directory, list) or any(type(part) is not int for part in directory)
            or not isinstance(digests, dict) or digests.keys() not in (resources.keys(), previous)):
        raise ValueError("invalid ownership")
    result: dict[str, str] = {}
    for path, digest in digests.items():
        if not isinstance(digest, str) or not re.fullmatch("[0-9a-f]{64}", digest):
            raise ValueError("invalid resource hash")
        result[path] = digest
    return result


def _binding(name: str, root: Path, identity: tuple[int, int]) -> dict[str, object]:
    return {"schema": 1, "integration": name, "root": str(root), "directory": list(identity)}


@dataclass(frozen=True)
class ExplicitProvider:
    agent: str

    @property
    def name(self) -> str:
        return self.agent + "-actions"

    @property
    def manifest(self) -> str:
        return EXPLICIT[self.agent]

    def has_manifest(self, root: Path) -> bool:
        return os.path.lexists(root / self.manifest)

    def inspect(self, root: Path) -> IntegrationInspection:
        before, registered = _registry_membership(root)
        registration = "CURRENT" if self.name in registered else "MISSING"
        plan = self._plan(root, remove=False, registry_before=before, registry_content=None)
        if isinstance(plan, IntegrationResult):
            return IntegrationInspection(registration, "CONFLICT", tuple((p, "CONFLICT") for p in plan.conflicts))
        changed = {op.path for op in plan.operations}

        def state(path: Path) -> str:
            if plan.observed[path] is None:
                return "MISSING"
            return "STALE" if path in changed else "CURRENT"

        return IntegrationInspection(registration, state(root / self.manifest),
                                     tuple((p, state(root / p)) for p in _resources(self.agent)))

    def _plan(self, root: Path, *, remove: bool, registry_before: _Snapshot | None,
              registry_content: str | None, indexed: ProjectIdentity | None = None) -> _Plan | IntegrationResult:
        identity = project_directory_id(root)
        resources = _resources(self.agent)
        observed = {root / _REGISTRY: registry_before}
        operations: list[_Operation] = []
        providers = load_integration_providers(root)
        blockers = ((MANIFEST, ".opencode/plugins/evospec/index.ts", ".opencode/skills/evospec/SKILL.md",
                     ".opencode/plugins/evospec.ts", ".opencode/plugins/evospec.js")
                    if self.agent == "opencode" else (CODEX_MANIFEST, ".agents/skills/evospec/SKILL.md"))
        if self.agent in providers:
            return IntegrationResult((), (_REGISTRY,))
        target = self.manifest
        try:
            manifest = _snapshot(root / target, root)
            observed[root / target] = manifest
            if manifest is None and (remove or indexed is not None or self.name in providers):
                return IntegrationResult((), (target,))
            owned = {} if manifest is None else _ownership(manifest.content, self.name, root, identity, resources)
            if not remove:
                for target in blockers:
                    observed[root / target] = _snapshot(root / target, root)
                    if observed[root / target] is not None:
                        return IntegrationResult((), (target,))
                if self.agent == "codex":
                    target = ".codex/config.toml"
                    config = _snapshot(root / target, root)
                    observed[root / target] = config
                    if config is not None:
                        servers = tomllib.loads(config.content.decode()).get("mcp_servers", {})
                        if not isinstance(servers, dict) or "evospec" in servers:
                            return IntegrationResult((), (target,))
            conflicts: list[str] = []
            for target in reversed(resources) if remove else resources:
                path = root / target
                current = _snapshot(path, root)
                observed[path] = current
                if current is None:
                    if indexed is not None and target in owned:
                        conflicts.append(target)
                elif sha256(current.content).hexdigest() != owned.get(target):
                    conflicts.append(target)
                    continue
                desired = None if remove else resources[target]
                if _content(current) != desired:
                    operations.append(_Operation(path, desired))
        except (OSError, ProtocolError, ValueError, RecursionError):
            return IntegrationResult((), (target,))
        if conflicts:
            return IntegrationResult((), tuple(conflicts))
        data = {**_binding(self.name, root, identity), "resources": _resource_hashes(resources)}
        desired_manifest = None if remove else (json.dumps(data, sort_keys=True) + "\n").encode()
        if _content(manifest) != desired_manifest:
            operations.append(_Operation(root / self.manifest, desired_manifest))
        if registry_content is not None and _content(registry_before) != registry_content.encode():
            operations.append(_Operation(root / _REGISTRY, registry_content.encode()))
        return _Plan(root, identity, operations, observed)
