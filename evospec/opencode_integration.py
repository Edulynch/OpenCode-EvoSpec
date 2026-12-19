"""OpenCode V2 resources and the shared, manifest-owned integration transaction."""

from __future__ import annotations

import json
import os
import re
import stat
import sys
from collections.abc import Callable, Iterable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from hashlib import sha256
from importlib.resources import files
from pathlib import Path
from typing import Protocol, cast

from .persistence import (
    AtomicFailure,
    ContinuityPersistence,
    FileOperations,
    IntegrationRegistryError,
    ProjectIdentity,
    RecoveryError,
    _atomic_replace,
    integration_registry_content,
    load_integration_providers,
    update_integration_index,
)

PLUGIN = ".opencode/plugins/evospec/index.ts"
MANIFEST = ".evospec/opencode-resources.json"
CODEX_MANIFEST = ".evospec/codex-resources.json"
_REGISTRY = ".evospec/integrations.json"
SKILL = ".opencode/skills/evospec/SKILL.md"
IMPLEMENTATION_GUIDE = ".opencode/skills/evospec/IMPLEMENTATION.md"
AGENT_COMMAND_PLACEHOLDER = "__EVOSPEC_AGENT_COMMAND__"
# Start without site or environment hooks, then admit only this runtime's package.
_CORE_BOOTSTRAP = """\
import sys
from importlib.util import find_spec
from pathlib import Path

def require_origin(name, expected):
    spec = find_spec(name)
    if spec is None or spec.origin is None or Path(spec.origin).resolve(strict=True) != expected:
        raise ValueError(f"unverified module: {name}")

try:
    package = Path(sys.argv[1])
    for path in (package / "__init__.py", package / "__EVOSPEC_TRANSPORT__.py"):
        if not path.is_absolute() or path.resolve(strict=True) != path or not path.is_file():
            raise ValueError(f"unverified Core file: {path.name}")
    sys.path.append(str(package.parent))
    require_origin("evospec", package / "__init__.py")
    require_origin("evospec.__EVOSPEC_TRANSPORT__", package / "__EVOSPEC_TRANSPORT__.py")
except (ImportError, OSError, ValueError) as error:
    sys.exit(f"EvoSpec Core binding unavailable; reinstall or refresh integration: {error}")
from evospec.__EVOSPEC_TRANSPORT__ import main
raise SystemExit(main(sys.argv[2:]))
"""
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
class IntegrationResult:
    changed: tuple[str, ...]
    conflicts: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class IntegrationInspection:
    """Read-only local projection of project integration ownership."""

    registration: str
    manifest: str
    resources: tuple[tuple[str, str], ...]

    @property
    def state(self) -> str:
        statuses = (self.registration, self.manifest) + tuple(
            status for _, status in self.resources
        )
        for status in (
            "UNREADABLE", "RETIRED_UNREADABLE",
            "CONFLICT", "RETIRED_CONFLICT",
            "STALE", "RETIRED_OWNED",
            "MISSING",
        ):
            if status in statuses:
                return {
                    "RETIRED_UNREADABLE": "UNREADABLE",
                    "RETIRED_CONFLICT": "CONFLICT",
                    "RETIRED_OWNED": "STALE",
                }.get(status, status)
        return "CURRENT"

    @property
    def label(self) -> str:
        state = self.state
        if state == "MISSING" and self.registration == "CURRENT" and self.manifest == "CURRENT":
            return "OUTDATED"
        return {
            "CURRENT": "UP TO DATE",
            "STALE": "OUTDATED",
            "MISSING": "NOT INTEGRATED",
            "CONFLICT": "CONFLICT DETECTED",
            "UNREADABLE": "UNABLE TO VERIFY",
        }[state]


@dataclass(frozen=True, slots=True)
class OpenCodeIntegrationInspection(IntegrationInspection):
    """OpenCode V2 resource inspection."""


@dataclass(frozen=True, slots=True)
class _Snapshot:
    content: bytes
    mode: int
    identity: tuple[int, int]
    mtime_ns: int
    # Publication can change ctime; keep it separately for enrollment identity.
    ctime_ns: int = field(compare=False)


@dataclass(frozen=True, slots=True)
class _Operation:
    path: Path
    content: bytes | None


@dataclass(frozen=True, slots=True)
class _Plan:
    root: Path
    directory_id: tuple[int, int]
    operations: list[_Operation]
    observed: dict[Path, _Snapshot | None]

    def finish(self, dry_run: bool) -> IntegrationResult:
        if dry_run:
            changes = tuple(operation.path.relative_to(self.root).as_posix() for operation in self.operations)
            return IntegrationResult(changes, ())
        return _apply(self.root, self.directory_id, self.operations, self.observed)


class _Diverged(OSError):
    def __init__(self, path: Path) -> None:
        super().__init__("changed, unsafe, or unreadable target")
        self.path = path


@contextmanager
def _integration_root(root: Path, dry_run: bool) -> Iterator[Path]:
    persistence = ContinuityPersistence(root)
    if dry_run:
        yield persistence.root
    else:
        with persistence.transaction():
            yield persistence.root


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


class IntegrationProvider(Protocol):
    """One project-local integration provider."""

    @property
    def name(self) -> str: ...

    def discover_legacy(self, root: Path) -> bool: ...

    def _plan(
        self, root: Path, *, remove: bool,
        registry_before: _Snapshot | None, registry_content: str | None,
        indexed: ProjectIdentity | None = None,
    ) -> _Plan | IntegrationResult: ...


@dataclass(frozen=True, slots=True)
class IntegrationRegistry:
    """Dispatch registered integration providers without lifecycle-state coupling."""

    providers: tuple[IntegrationProvider, ...]

    def __init__(self, providers: Iterable[IntegrationProvider]) -> None:
        entries = tuple(providers)
        names = tuple(provider.name for provider in entries)
        if not entries or len(names) != len(set(names)):
            raise ValueError("integration providers must have unique names")
        object.__setattr__(self, "providers", entries)

    def integrate(
        self, root: Path, provider_name: str, *, dry_run: bool, remove: bool
    ) -> IntegrationResult:
        provider = self._provider(provider_name)
        with _integration_root(root, dry_run) as root:
            try:
                before, registered = _registry_membership(root)
            except OSError:
                return IntegrationResult((), (_REGISTRY,))
            if remove:
                registered.discard(provider.name)
            else:
                registered.add(provider.name)
            plan = provider._plan(
                root, remove=remove, registry_before=before,
                registry_content=integration_registry_content(registered),
            )
            return plan if isinstance(plan, IntegrationResult) else plan.finish(dry_run)

    def refresh(
        self, root: Path, *, dry_run: bool, indexed: ProjectIdentity | None = None,
    ) -> IntegrationResult:
        if indexed is not None:
            project_directory_id(root)
        with _integration_root(root, dry_run) as safe_root:
            if indexed is not None:
                check_indexed_project(root, indexed)
            return self._refresh(safe_root, dry_run=dry_run, indexed=indexed)

    def _refresh(self, root: Path, *, dry_run: bool, indexed: ProjectIdentity | None) -> IntegrationResult:
        try:
            before, registered = _registry_membership(root)
        except OSError:
            return IntegrationResult((), (_REGISTRY,))
        discovered = {provider.name for provider in self.providers
                      if indexed is None and provider.discover_legacy(root)}
        selected = registered | discovered
        selected_providers = tuple(
            provider for provider in self.providers if provider.name in selected
        )
        registry_content = integration_registry_content(selected) if discovered else None
        planned = tuple(
            provider._plan(
                root,
                remove=False,
                registry_before=before,
                registry_content=registry_content if index == len(selected_providers) - 1 else None,
                indexed=indexed,
            )
            for index, provider in enumerate(selected_providers)
        )
        conflicts = {path for plan in planned if isinstance(plan, IntegrationResult) for path in plan.conflicts}
        if conflicts:
            return IntegrationResult((), tuple(sorted(conflicts)))
        # Publish all providers as one transaction, including on rollback.
        combined = _Plan(root, project_directory_id(root), [], {})
        for plan in planned:
            if isinstance(plan, IntegrationResult):
                return plan
            if plan.directory_id != combined.directory_id:
                return IntegrationResult((), (_REGISTRY,))
            for path, image in plan.observed.items():
                if path in combined.observed and combined.observed[path] != image:
                    return IntegrationResult((), (path.relative_to(root).as_posix(),))
                combined.observed[path] = image
            combined.operations.extend(plan.operations)
        if indexed is not None:
            check_indexed_project(root, indexed)
        return combined.finish(dry_run) if planned else IntegrationResult((), ())

    def active(self, root: Path, *, indexed: bool = False) -> set[str]:
        """Inspect safely registered providers, optionally discovering local manifests."""
        _, registered = _registry_membership(root)
        return {
            p.name for p in self.providers
            if p.name in registered or (not indexed and p.discover_legacy(root))
        }

    def _provider(self, name: str) -> IntegrationProvider:
        for provider in self.providers:
            if provider.name == name:
                return provider
        raise ValueError(f"unknown integration provider {name}")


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


def core_command(module: str) -> tuple[str, ...]:
    """Bind a packaged transport to this exact interpreter and package."""
    if module not in {"agent_protocol", "codex_mcp"}:
        raise ValueError("unknown EvoSpec transport")
    executable = Path(sys.executable)
    try:
        if not executable.is_absolute() or not executable.is_file():
            raise OSError("the running Python is not an absolute executable file")
        executable = executable.resolve(strict=True)
    except (OSError, RuntimeError) as error:
        raise OSError("EvoSpec Core requires a resolvable Python executable; use a trusted non-alias Python") from error
    return (
        str(executable), "-I", "-S", "-B", "-c", _CORE_BOOTSTRAP.replace("__EVOSPEC_TRANSPORT__", module),
        str(Path(__file__).resolve(strict=True).parent),
    )


def _redirected(info: object) -> bool:
    return bool(getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT)


def project_directory_id(root: Path) -> tuple[int, int]:
    """Require the existing physical directory at the exact, canonical location."""
    try:
        info = root.lstat()
        if (
            not stat.S_ISDIR(info.st_mode) or not info.st_ino or _redirected(info)
            or root == Path(root.anchor) or root.drive.startswith("\\\\")
            or root.resolve(strict=True) != root
        ):
            raise IntegrationRegistryError("project root is redirected or not identifiable")
    except FileNotFoundError as error:
        raise IntegrationRegistryError("project root is missing") from error
    except (OSError, RuntimeError) as error:
        raise IntegrationRegistryError("project root cannot be verified") from error
    return info.st_dev, info.st_ino


def _registration_id(root: Path) -> tuple[int, int, int] | None:
    path = root / _REGISTRY
    if not _safe_file(path, root):
        raise IntegrationRegistryError("unsafe project provider registry")
    if not {"opencode", "codex"}.intersection(load_integration_providers(root)):
        return None
    info = path.lstat()
    if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or not info.st_ino or _redirected(info):
        raise IntegrationRegistryError("project provider registry is not identifiable")
    # The unchanged registry also distinguishes a copied tree after directory ID reuse.
    return info.st_dev, info.st_ino, info.st_ctime_ns


def record_integration_project(root: Path, directory_id: tuple[int, int], *, remove: bool) -> None:
    """Record successful explicit CLI operations, not dry runs or batch refreshes."""
    if project_directory_id(root) != directory_id:
        raise IntegrationRegistryError("project root was replaced")
    registration = _registration_id(root)
    if registration is None:
        if remove:
            update_integration_index(root, directory_id, None)
        return
    if "opencode" in load_integration_providers(root):
        _, ownership = _read_manifest(root, root, _resource_bytes())
        if not ownership:
            raise IntegrationRegistryError("OpenCode ownership manifest is missing or invalid")
    update_integration_index(root, directory_id, (*directory_id, *registration))


def check_indexed_project(root: Path, identity: ProjectIdentity) -> None:
    if project_directory_id(root) != identity[:2]:
        raise IntegrationRegistryError("project root was replaced")
    registration = _registration_id(root)
    if registration is None:
        raise IntegrationRegistryError("no supported integration is registered")
    if registration != identity[2:]:
        providers = set(load_integration_providers(root))
        host = "OpenCode" if providers == {"opencode"} else "Codex" if providers == {"codex"} else "project"
        raise IntegrationRegistryError(f"{host} provider registry was replaced or changed")


def _safe_file(path: Path, root: Path) -> bool:
    try:
        relative_path = path.relative_to(root)
        candidate = root
        for part in relative_path.parts:
            candidate = candidate / part
            try:
                info = candidate.lstat()
            except FileNotFoundError:
                return True
            if stat.S_ISLNK(info.st_mode) or _redirected(info):
                return False
            if candidate != path and not stat.S_ISDIR(info.st_mode):
                return False
        path.resolve().relative_to(root)
        return path.is_file() and path.stat().st_nlink == 1
    except (OSError, RuntimeError, ValueError):
        return False


def _resource_hashes(resources: dict[str, bytes]) -> dict[str, str]:
    return {path: sha256(content).hexdigest() for path, content in sorted(resources.items())}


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


def _file_image(content: bytes, info: os.stat_result) -> _Snapshot:
    return _Snapshot(
        content, stat.S_IMODE(info.st_mode), (info.st_dev, info.st_ino), info.st_mtime_ns, info.st_ctime_ns,
    )


def _content(snapshot: _Snapshot | None) -> bytes | None:
    return None if snapshot is None else snapshot.content


def _snapshot(path: Path, root: Path) -> _Snapshot | None:
    if not _safe_file(path, root):
        raise _Diverged(path)
    try:
        info = path.lstat()
    except FileNotFoundError:
        return None
    if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or _redirected(info):
        raise _Diverged(path)
    content = path.read_bytes()
    current = path.lstat()
    if (
        not _safe_file(path, root) or _file_image(content, current) != _file_image(content, info)
        or current.st_ctime_ns != info.st_ctime_ns
    ):
        raise _Diverged(path)
    return _file_image(content, current)


def _registry_membership(root: Path) -> tuple[_Snapshot | None, set[str]]:
    path = root / _REGISTRY
    before = _snapshot(path, root)
    try:
        providers = load_integration_providers(root)
    finally:
        if _snapshot(path, root) != before:
            raise _Diverged(path)
    return before, set(providers)


def _missing_parents(path: Path) -> tuple[Path, ...]:
    missing: list[Path] = []
    while not path.exists():
        missing.append(path)
        path = path.parent
    return tuple(reversed(missing))


def _publish(
    path: Path, content: bytes | None, mode: int | None, *, exclusive: bool,
    check: Callable[[], None], completed: Callable[[_Snapshot | None], None],
) -> None:
    io = FileOperations()
    check()
    if content is None:
        path.unlink()
        completed(None)
        io.fsync_directory(path.parent)
        return

    def publish(temporary: Path) -> None:
        after = _file_image(content, temporary.lstat())
        if not exclusive and not os.access(path, os.W_OK):
            check()
            raise PermissionError("target is not writable")
        check()
        if exclusive:
            try:
                if os.name == "nt":
                    os.rename(temporary, path)
                else:
                    os.link(temporary, path)
            except FileExistsError as error:
                raise _Diverged(path) from error
        else:
            io.replace(temporary, path)
        # The destination changed even if staging cleanup or directory sync now fails.
        completed(after)
        if exclusive and os.name != "nt":
            temporary.unlink()

    _atomic_replace(path, content, io, strict_directory=True, publish=publish, mode=mode)


def _apply(
    root: Path, directory_id: tuple[int, int], operations: list[_Operation],
    observed: dict[Path, _Snapshot | None],
) -> IntegrationResult:
    completed: list[tuple[Path, _Snapshot | None, _Snapshot | None]] = []
    created_directories: dict[Path, tuple[int, int] | None] = {}

    def check(path: Path, expected: _Snapshot | None) -> None:
        try:
            if project_directory_id(root) == directory_id and _snapshot(path, root) == expected:
                return
        except (OSError, IntegrationRegistryError) as error:
            raise _Diverged(path) from error
        raise _Diverged(path)

    def check_forward(path: Path) -> None:
        # The manifest grants resource ownership; the registry grants dispatch membership.
        manifests = (root / MANIFEST, root / CODEX_MANIFEST)
        dependencies = observed if path in manifests else (*manifests, root / _REGISTRY)
        for dependency in dependencies:
            if dependency != path and dependency in observed:
                check(dependency, observed[dependency])
        check(path, observed[path])

    def record(path: Path, after: _Snapshot | None) -> None:
        completed.append((path, observed[path], after))
        observed[path] = after

    path = root
    try:
        for path, expected in observed.items():
            check(path, expected)
        # Recheck blocker-only paths without replanning any validated managed target.
        conflicts: tuple[str, ...] = ()
        if root / MANIFEST in observed:
            conflicts = _legacy_v1_conflicts(root, root) + tuple(
                target for target in _RETIRED_RESOURCES
                if root / target not in observed and _inspect_unowned_retired_resource(root / target, root) != "MISSING"
            )
        if conflicts:
            return IntegrationResult((), tuple(sorted(conflicts)))
        for operation in operations:
            path, content = operation.path, operation.content
            before = observed[path]
            if content is not None and before is None:
                check_forward(path)
                for directory in _missing_parents(path.parent):
                    check(path, None)
                    directory.mkdir()
                    created_directories[directory] = None
                    created_directories[directory] = project_directory_id(directory)
            _publish(
                path, content, None if before is None else before.mode, exclusive=before is None,
                check=lambda: check_forward(path), completed=lambda after: record(path, after),
            )
        if operations:
            for path, expected in observed.items():
                check(path, expected)
    except (OSError, IntegrationRegistryError, AtomicFailure) as error:
        failed_path = error.path if isinstance(error, _Diverged) else path
        incomplete: list[str] = []
        for path, before, after in reversed(completed):
            try:
                _publish(
                    path, None if before is None else before.content,
                    None if before is None else before.mode, exclusive=after is None,
                    check=lambda: check(path, after), completed=lambda _: None,
                )
                if path == root / _REGISTRY and before is not None:
                    registration = _registration_id(root)
                    if registration is not None and registration != (*before.identity, before.ctime_ns):
                        incomplete.append(
                            f"{_REGISTRY} (bytes restored but registration identity changed; "
                            "for an enrolled project, run `evospec integrate --refresh` from the project root "
                            "to re-enroll before batch refresh)"
                        )
            except (OSError, AtomicFailure, IntegrationRegistryError, RecoveryError) as rollback_error:
                incomplete.append(f"{path.relative_to(root).as_posix()} ({rollback_error})")
        for directory, identity in reversed(created_directories.items()):
            if identity is None:
                incomplete.append(
                    f"{directory.relative_to(root).as_posix()} (created directory identity unverified; left in place)"
                )
                continue
            try:
                if project_directory_id(root) != directory_id or project_directory_id(directory) != identity:
                    raise _Diverged(directory)
                directory.rmdir()
            except (OSError, IntegrationRegistryError) as rollback_error:
                incomplete.append(f"{directory.relative_to(root).as_posix()} ({rollback_error})")
        target = failed_path.relative_to(root).as_posix()
        if not incomplete and isinstance(error, _Diverged):
            return IntegrationResult((), (target,))
        detail = f"rollback incomplete: {'; '.join(incomplete)}" if incomplete else "rollback complete"
        raise OSError(f"{target}: {error}; {detail}") from error
    return IntegrationResult(tuple(path.relative_to(root).as_posix() for path, _, _ in completed), ())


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
