"""OpenCode V2 plugin and legacy resource compatibility."""

from __future__ import annotations

import json
import re
import stat
from dataclasses import dataclass
from hashlib import sha256
from importlib.resources import files
from pathlib import Path
from typing import cast

from .integrations import (
    MANIFEST as MANIFEST, _REGISTRY, IntegrationInspection, IntegrationRegistry as IntegrationRegistry,
    IntegrationResult as IntegrationResult, _Diverged, _Operation, _Plan, _Snapshot, _content, _integration_root,
    _redirected, record_integration_project as record_integration_project, _resource_hashes, _safe_file, _snapshot,
    check_indexed_project as check_indexed_project, core_command,
    project_directory_id as project_directory_id,
)
from .persistence import IntegrationRegistryError, ProjectIdentity, load_integration_providers

PLUGIN = ".opencode/plugins/evospec/index.ts"
SKILL = ".opencode/skills/evospec/SKILL.md"
IMPLEMENTATION_GUIDE = ".opencode/skills/evospec/IMPLEMENTATION.md"
AGENT_COMMAND_PLACEHOLDER = "__EVOSPEC_AGENT_COMMAND__"
_RETIRED_RESOURCES = frozenset({
    ".opencode/plugins/evospec/continuation.mjs",
    ".opencode/skills/evospec/LEGACY.md",
    *(f".opencode/commands/evospec.{name}.md" for name in (
        "init", "start", "continue", "context", "doctor", "tasks", "verify", "pause", "close", "complete", "resume",
        "constitution", "stack", "adopt", "specify", "clarify", "plan", "review", "implement", "test", "converge",
        "list", "status", "use", "change",
    )),
})
LEGACY_V1_ONLY_RESOURCES = (
    ".opencode/tools/evospec.ts",
    ".opencode/instructions/evospec.md",
)
LEGACY_V1_MARKERS = (
    "<!-- EvoSpec-managed: opencode-v1 -->",
    "// EvoSpec-managed: opencode-v1",
)


@dataclass(frozen=True, slots=True)
class OpenCodeIntegrationInspection(IntegrationInspection):
    """OpenCode V2 resource inspection."""


@dataclass(frozen=True, slots=True)
class OpenCodeIntegrationProvider:
    """The OpenCode V2 adapter registered by the generic integration registry."""

    @property
    def name(self) -> str:
        return "opencode"

    def discover_legacy(self, root: Path) -> bool:
        """Select only a V2 manifest or detectable V1 residue for safe preflight."""
        safe_root = root.resolve()
        manifest = root / MANIFEST
        return (
            manifest.is_symlink()
            or manifest.exists()
            or bool(_legacy_v1_conflicts(root, safe_root))
            or any(
                _inspect_retired_resource(safe_root / target, safe_root, None) != "MISSING"
                or not _safe_file(safe_root / target, safe_root)
                for target in _RETIRED_RESOURCES
            )
        )

    def inspect(self, root: Path) -> OpenCodeIntegrationInspection:
        """Inspect manifest ownership and packaged resources without remediation."""
        resources = _resource_bytes()
        root = root.resolve()
        safe_root = root
        manifest_state, ownership = _read_manifest(root, safe_root, resources)
        if manifest_state == "CURRENT" and ownership is not None:
            manifest_state = "CURRENT" if ownership == _resource_hashes(resources) else "STALE"
        inspected = tuple(
            (
                target,
                _inspect_resource(root / target, safe_root, content, None if ownership is None else ownership.get(target)),
            )
            for target, content in resources.items()
        )
        legacy = tuple((path, "CONFLICT") for path in _legacy_v1_conflicts(root, safe_root))
        retired = ()
        if manifest_state in ("MISSING", "CURRENT", "STALE"):
            retired = tuple(
                (target, status)
                for target in sorted(_RETIRED_RESOURCES)
                if (status := _inspect_retired_resource(
                    root / target, safe_root,
                    None if ownership is None else ownership.get(target),
                )) != "MISSING"
            )
        if not _safe_file(root / _REGISTRY, root):
            registration = "CONFLICT"
        else:
            try:
                registered = self.name in load_integration_providers(root)
            except IntegrationRegistryError:
                registration = "UNREADABLE"
            else:
                registration = "CURRENT" if registered else "MISSING"
        return OpenCodeIntegrationInspection(
            registration,
            manifest_state,
            inspected + legacy + retired,
        )

    def integrate(
        self, root: Path, *, dry_run: bool, remove: bool, registry_content: str | None = None
    ) -> IntegrationResult:
        return integrate(
            root, dry_run=dry_run, remove=remove, registry_content=registry_content,
        )

    def _plan(
        self, root: Path, *, remove: bool,
        registry_before: _Snapshot | None, registry_content: str | None,
        indexed: ProjectIdentity | None = None,
    ) -> _Plan | IntegrationResult:
        return _plan(
            root, remove=remove, indexed=indexed,
            registry_content=registry_content, registry_before={root / _REGISTRY: registry_before},
        )


def _resources() -> dict[str, str]:
    source = files("evospec").joinpath("resources", "opencode")
    paths = {
        PLUGIN: "plugins/evospec/index.ts",
        SKILL: "skills/evospec/SKILL.md",
        IMPLEMENTATION_GUIDE: "skills/evospec/IMPLEMENTATION.md",
    }
    resources = {target: source.joinpath(template).read_text(encoding="utf-8") for target, template in paths.items()}
    resources[PLUGIN] = resources[PLUGIN].replace(
        AGENT_COMMAND_PLACEHOLDER, json.dumps(_agent_command()),
    )
    return resources


def _resource_bytes() -> dict[str, bytes]:
    return {path: content.encode("utf-8") for path, content in _resources().items()}


def _agent_command() -> tuple[str, ...]:
    return core_command("agent_protocol")


def _manifest_content(resources: dict[str, bytes]) -> bytes:
    value = {
        "integration": "opencode",
        "resources": _resource_hashes(resources),
        "schema": 1,
    }
    return (json.dumps(value, ensure_ascii=False, indent=2, sort_keys=True) + "\n").encode("utf-8")


def _read_manifest(
    root: Path,
    safe_root: Path,
    resources: dict[str, bytes],
) -> tuple[str, dict[str, str] | None]:
    path = root / MANIFEST
    try:
        snapshot = _snapshot(path, safe_root)
    except _Diverged:
        return "CONFLICT", None
    except OSError:
        return "UNREADABLE", None
    if snapshot is None:
        return "MISSING", None
    return _decode_manifest(snapshot.content, resources)


def _decode_manifest(
    content: bytes, resources: dict[str, bytes],
) -> tuple[str, dict[str, str] | None]:
    try:
        def reject_duplicates(pairs: list[tuple[str, object]]) -> dict[str, object]:
            value: dict[str, object] = {}
            for key, item in pairs:
                if key in value:
                    raise ValueError("duplicate manifest field")
                value[key] = item
            return value

        decoded: object = json.loads(content.decode("utf-8"), object_pairs_hook=reject_duplicates)
    except (ValueError, RecursionError):
        return "UNREADABLE", None
    if not isinstance(decoded, dict) or set(decoded) != {"integration", "resources", "schema"}:
        return "UNREADABLE", None
    value = cast(dict[str, object], decoded)
    if value["integration"] != "opencode" or type(value["schema"]) is not int or value["schema"] != 1:
        return "UNREADABLE", None
    raw_resources = value["resources"]
    if not isinstance(raw_resources, dict):
        return "UNREADABLE", None
    allowed = set(resources) | _RETIRED_RESOURCES
    ownership: dict[str, str] = {}
    for target, digest in cast(dict[object, object], raw_resources).items():
        if not isinstance(target, str) or target not in allowed:
            return "UNREADABLE", None
        if not isinstance(digest, str) or re.fullmatch(r"[0-9a-f]{64}", digest) is None:
            return "UNREADABLE", None
        ownership[target] = digest
    return "CURRENT", ownership


def _inspect_resource(
    path: Path,
    safe_root: Path,
    expected: bytes,
    recorded_hash: str | None,
) -> str:
    if not _safe_file(path, safe_root):
        return "CONFLICT"
    if not path.exists():
        return "MISSING"
    if recorded_hash is None:
        return "CONFLICT"
    try:
        current = path.read_bytes()
    except OSError:
        return "UNREADABLE"
    if sha256(current).hexdigest() != recorded_hash:
        return "CONFLICT"
    return "CURRENT" if current == expected else "STALE"


def _inspect_retired_resource(
    path: Path,
    safe_root: Path,
    recorded_hash: str | None,
) -> str:
    """Distinguish digest-owned cleanup from any unowned or unsafe retired residue."""
    if recorded_hash is None:
        return _inspect_unowned_retired_resource(path, safe_root)
    if not _safe_file(path, safe_root):
        return "RETIRED_CONFLICT"
    if not path.exists():
        return "MISSING"
    try:
        current = path.read_bytes()
    except OSError:
        return "RETIRED_UNREADABLE"
    return (
        "RETIRED_OWNED"
        if sha256(current).hexdigest() == recorded_hash
        else "RETIRED_CONFLICT"
    )


def _inspect_unowned_retired_resource(path: Path, safe_root: Path) -> str:
    """Check residue with lstat only; never follow a redirected parent."""
    try:
        relative_path = path.relative_to(safe_root)
    except ValueError:
        return "RETIRED_CONFLICT"
    candidate = safe_root
    parts = relative_path.parts
    for index, part in enumerate(parts):
        candidate = candidate / part
        try:
            info = candidate.lstat()
        except FileNotFoundError:
            return "MISSING"
        except OSError:
            return "RETIRED_UNREADABLE"
        if stat.S_ISLNK(info.st_mode) or _redirected(info):
            return "RETIRED_CONFLICT"
        if index < len(parts) - 1 and not stat.S_ISDIR(info.st_mode):
            return "RETIRED_CONFLICT"
    return "RETIRED_CONFLICT"


def _legacy_v1_conflicts(root: Path, safe_root: Path) -> tuple[str, ...]:
    conflicts: list[str] = []
    for target in LEGACY_V1_ONLY_RESOURCES:
        path = root / target
        if not path.exists():
            continue
        if not _safe_file(path, safe_root):
            conflicts.append(target)
            continue
        try:
            content = path.read_text(encoding="utf-8")
        except (OSError, UnicodeError):
            conflicts.append(target)
            continue
        if any(marker in content for marker in LEGACY_V1_MARKERS):
            conflicts.append(target)
    return tuple(sorted(conflicts))


def integrate(
    root: Path,
    *,
    dry_run: bool = False,
    remove: bool = False,
    registry_content: str | None = None,
    indexed: ProjectIdentity | None = None,
) -> IntegrationResult:
    """Apply a preflighted, manifest-owned OpenCode V2 resource update."""
    if indexed is not None:
        project_directory_id(root)  # Do not canonicalize a redirected indexed root.
    with _integration_root(root, dry_run) as safe_root:
        if indexed is not None:
            check_indexed_project(root, indexed)
        plan = _plan(
            safe_root, remove=remove,
            registry_content=registry_content, indexed=indexed,
        )
        if isinstance(plan, IntegrationResult):
            return plan
        if indexed is not None and not dry_run:
            check_indexed_project(safe_root, indexed)
        return plan.finish(dry_run)


def _plan(
    root: Path, *, remove: bool, registry_content: str | None,
    registry_before: dict[Path, _Snapshot | None] | None = None,
    indexed: ProjectIdentity | None = None,
) -> _Plan | IntegrationResult:
    directory_id = project_directory_id(root)
    resources = _resource_bytes()
    manifest_path = root / MANIFEST
    conflicts = list(_legacy_v1_conflicts(root, root))
    operations: list[_Operation] = []
    observed = {} if registry_before is None else dict(registry_before)

    def read(target: str) -> _Snapshot | None:
        path = root / target
        if path not in observed:
            observed[path] = _snapshot(path, root)
        return observed[path]

    try:
        manifest = read(MANIFEST)
        if manifest is None:
            manifest_state, ownership = "MISSING", None
        else:
            manifest_state, ownership = _decode_manifest(manifest.content, resources)
    except OSError:
        manifest_state, ownership = "UNREADABLE", None
    if indexed is not None and not ownership:
        return IntegrationResult((), (MANIFEST,))
    if manifest_state == "UNREADABLE":
        conflicts.append(MANIFEST)
    manifest_or_legacy_conflict = bool(conflicts)
    if manifest_state != "UNREADABLE":
        for target in sorted(_RETIRED_RESOURCES):
            if ownership is None or target not in ownership:
                if _inspect_unowned_retired_resource(root / target, root) != "MISSING":
                    conflicts.append(target)
                continue
            try:
                current = read(target)
            except OSError:
                conflicts.append(target)
                continue
            if current is None:
                if indexed is not None:
                    conflicts.append(target)
            elif sha256(current.content).hexdigest() != ownership[target]:
                conflicts.append(target)
            elif not remove:
                operations.append(_Operation(root / target, None))

    if not manifest_or_legacy_conflict:
        targets = dict.fromkeys((*ownership, *resources)) if remove and ownership is not None else resources
        for target in targets:
            try:
                current = read(target)
            except OSError:
                conflicts.append(target)
                continue
            recorded_hash = None if ownership is None else ownership.get(target)
            if current is None:
                if indexed is not None and recorded_hash is not None:
                    conflicts.append(target)
                elif not remove:
                    operations.append(_Operation(root / target, resources[target]))
            elif recorded_hash is None:
                if remove or ownership is not None or current.content != resources[target]:
                    conflicts.append(target)
            elif sha256(current.content).hexdigest() != recorded_hash:
                conflicts.append(target)
            elif remove or current.content != resources[target]:
                operations.append(_Operation(root / target, None if remove else resources[target]))
        if not conflicts:
            desired_manifest = None if remove else _manifest_content(resources)
            if _content(observed[manifest_path]) != desired_manifest:
                operations.append(_Operation(manifest_path, desired_manifest))

    if conflicts:
        return IntegrationResult((), tuple(sorted(set(conflicts))))

    if registry_content is not None or indexed is not None:
        try:
            current_registry = read(_REGISTRY)
        except OSError:
            return IntegrationResult((), (_REGISTRY,))
        if registry_content is not None:
            desired_registry = registry_content.encode("utf-8")
            if _content(current_registry) != desired_registry:
                operations.append(_Operation(root / _REGISTRY, desired_registry))
    return _Plan(root, directory_id, operations, observed)
