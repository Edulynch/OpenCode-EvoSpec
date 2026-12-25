"""Project identity, resource ownership and transactional integration registry."""

from __future__ import annotations

import os
import stat
import sys
from collections.abc import Callable, Iterable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from hashlib import sha256
from pathlib import Path
from typing import Protocol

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

MANIFEST = ".evospec/opencode-resources.json"
CODEX_MANIFEST = ".evospec/codex-resources.json"
EXPLICIT = {"opencode": ".evospec/opencode-actions.json", "codex": ".evospec/codex-actions.json"}
_REGISTRY = ".evospec/integrations.json"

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
            if provider_name in EXPLICIT and (provider_name + "-actions" in registered
                                              or os.path.lexists(root / EXPLICIT[provider_name])):
                if not remove:
                    return IntegrationResult((), (EXPLICIT[provider_name],))
                if not any(p.name == provider_name + "-actions" for p in self.providers):
                    return IntegrationResult((), (EXPLICIT[provider_name],))
                provider = self._provider(provider_name + "-actions")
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
        discovered = self._discover(root, registered) if indexed is None else set()
        selected = registered | discovered
        return self._prepare(root, selected, before, integration_registry_content(selected) if discovered else None,
                             dry_run=dry_run, indexed=indexed)

    def _discover(self, root: Path, registered: set[str]) -> set[str]:
        # Explicit Markdown commands overlap paths retired by the plugin.
        return {p.name for p in self.providers if p.name not in registered and p.name + "-actions" not in registered
                and not (p.name in EXPLICIT and os.path.lexists(root / EXPLICIT[p.name]))
                and p.discover_legacy(root)}

    def initialize(self, root: Path, agents: set[str], *, dry_run: bool) -> IntegrationResult:
        selected = {name + "-actions" for name in agents}
        if not selected or not selected <= {p.name for p in self.providers}:
            raise ValueError("select at least one supported agent")
        identity = project_directory_id(root)
        with _integration_root(root, dry_run) as safe_root:
            if safe_root != root or project_directory_id(root) != identity:
                raise IntegrationRegistryError("project root changed")
            before, registered = _registry_membership(root)
            return self._prepare(root, selected, before, integration_registry_content(registered | selected),
                                 dry_run=dry_run, indexed=None)

    def _prepare(self, root: Path, selected: set[str], before: _Snapshot | None, registry_content: str | None,
                 *, dry_run: bool, indexed: ProjectIdentity | None) -> IntegrationResult:
        selected_providers = tuple(
            provider for provider in self.providers if provider.name in selected
        )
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
        known = {p.name for p in self.providers}
        return (known & registered) | (set() if indexed else self._discover(root, registered))

    def _provider(self, name: str) -> IntegrationProvider:
        for provider in self.providers:
            if provider.name == name:
                return provider
        raise ValueError(f"unknown integration provider {name}")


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
    if not {"opencode", "codex", "opencode-actions", "codex-actions"}.intersection(load_integration_providers(root)):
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
        from .opencode_integration import _read_manifest, _resource_bytes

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
        manifests = (root / MANIFEST, root / CODEX_MANIFEST, *(root / name for name in EXPLICIT.values()))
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
        if root / MANIFEST in observed and root / EXPLICIT["opencode"] not in observed:
            from .opencode_integration import _legacy_v1_conflicts, _RETIRED_RESOURCES, _inspect_unowned_retired_resource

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
