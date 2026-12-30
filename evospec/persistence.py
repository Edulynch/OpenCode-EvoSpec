"""Strict recovery and byte-level atomic persistence for Composed continuity."""

from __future__ import annotations

import json
import os
import tempfile
import threading
from contextlib import contextmanager
from copy import deepcopy
from dataclasses import dataclass, field
from collections.abc import Callable, Iterator
from hashlib import sha256
from pathlib import Path
from stat import FILE_ATTRIBUTE_REPARSE_POINT, S_ISDIR, S_ISLNK, S_ISREG
from typing import Final, Protocol, TypeAlias, TypeVar, cast
from uuid import uuid4

from .adoption import read_archive, verify_snapshot
from .continuity_documents import (
    admitted_constitutions, admitted_project_decisions, parse_document_content,
    read_constitution_markdown, semantic_digest, separate_constitution,
)
from .domain import (
    PROJECT_ADOPTION_PATH,
    PROJECT_CONSTITUTION_PATH,
    PROJECT_DECISIONS_PATH,
    PROJECT_STACK_PATH,
    CONSTITUTION_STACK,
    UNBOUND_CHECK,
    _CONTINUITY_DOC,
    _DIRECT_REQUEST_PREFIXES,
    ContinuityError,
    ContinuityPending,
    ContinuityPendingWrite,
    ContinuityStateData,
    RepositoryPath,
    continuity_check_descriptor_valid,
    validate_continuity_state,
)
from .lifecycle import _continuity_digest

JsonValue: TypeAlias = (
    str | int | float | bool | None | list["JsonValue"] | dict[str, "JsonValue"]
)
_CONTINUITY_RECOVERY_MAX_BYTES: Final = 4 * 1024 * 1024
INTEGRATION_REGISTRY_SCHEMA: Final = 1
_CONTINUITY_LOCKS: dict[str, threading.RLock] = {}
_CONTINUITY_LOCKS_GUARD = threading.Lock()
_PROJECT_INDEX_LOCK = threading.Lock()
_ReadResult = TypeVar("_ReadResult")
ProjectIdentity: TypeAlias = tuple[int, int, int, int, int]


class DecodeError(Exception):
    """Raised when JSON does not exactly match its persisted schema."""


class RecoveryError(Exception):
    """Raised when persisted authority cannot be safely recovered."""


class IntegrationRegistryError(Exception):
    """Raised when durable integration registration cannot be safely used."""


class AtomicFailure(Exception):
    """Atomic publication failed, possibly during the final directory sync."""


class _BeforeReplacement(AtomicFailure):
    """The target has not been replaced by this write."""


class BinaryFile(Protocol):
    def write(self, data: bytes, /) -> int: ...

    def flush(self) -> None: ...

    def fileno(self) -> int: ...

    def close(self) -> None: ...


class FileOperations:
    """Injectable operating-system calls for deterministic failure tests."""

    def flush(self, handle: BinaryFile) -> None:
        handle.flush()

    def write(self, handle: BinaryFile, data: bytes) -> int:
        return handle.write(data)

    def fsync_file(self, descriptor: int) -> None:
        os.fsync(descriptor)

    def close(self, handle: BinaryFile) -> None:
        handle.close()

    def replace(self, source: Path, target: Path) -> None:
        os.replace(source, target)

    def fsync_directory(self, directory: Path) -> None:
        if os.name == "posix":
            descriptor = os.open(directory, os.O_RDONLY)
            try:
                os.fsync(descriptor)
            finally:
                os.close(descriptor)

    def unlink(self, path: Path) -> None:
        path.unlink(missing_ok=True)

def encode_json(value: JsonValue) -> bytes:
    return (
        json.dumps(
            value,
            ensure_ascii=False,
            allow_nan=False,
            sort_keys=True,
            separators=(",", ":"),
        )
        + "\n"
    ).encode("utf-8")


def decode_json(text: str) -> JsonValue:
    def reject_constant(value: str) -> float:
        raise DecodeError(f"non-finite JSON number {value}")

    def reject_duplicate_keys(
        pairs: list[tuple[str, JsonValue]],
    ) -> dict[str, JsonValue]:
        decoded: dict[str, JsonValue] = {}
        for key, item in pairs:
            if key in decoded:
                raise DecodeError(f"duplicate JSON key {key}")
            decoded[key] = item
        return decoded

    try:
        value: JsonValue = json.loads(
            text,
            parse_constant=reject_constant,
            object_pairs_hook=reject_duplicate_keys,
        )
    except (ValueError, RecursionError, DecodeError) as error:
        raise DecodeError("invalid JSON") from error
    return value


def _resolved_root(root: Path) -> Path:
    try:
        resolved = root.expanduser().resolve()
    except OSError as error:
        raise RecoveryError("repository root cannot be resolved") from error
    if not resolved.is_dir():
        raise RecoveryError("repository root must be an accessible directory")
    return resolved


def _artifact_path(root: Path, relative: str) -> Path:
    path = root / ".evospec" / RepositoryPath(relative).value
    try:
        resolved = path.resolve()
    except OSError as error:
        raise RecoveryError("artifact path cannot be resolved") from error
    if not resolved.is_relative_to(root):
        raise RecoveryError("artifact path escapes the repository root")
    return path


@contextmanager
def _continuity_lock(
    key: str, lock_path: Path, *, create: bool,
) -> Iterator[None]:
    """Use the canonical in-process and OS lock, optionally without creating it."""
    with _CONTINUITY_LOCKS_GUARD:
        process_lock = _CONTINUITY_LOCKS.setdefault(key, threading.RLock())
    with process_lock:
        if create:
            lock_path.parent.mkdir(parents=True, exist_ok=True)
            handle_context = lock_path.open("a+b")
        else:
            handle_context = lock_path.open("r+b")
        with handle_context as handle:
            if os.name == "nt":
                import msvcrt

                if create:
                    handle.seek(0, os.SEEK_END)
                    if handle.tell() == 0:
                        handle.write(b"\0")
                        handle.flush()
                handle.seek(0)
                msvcrt.locking(handle.fileno(), msvcrt.LK_LOCK, 1)
                try:
                    yield
                finally:
                    handle.seek(0)
                    msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)
            else:
                import fcntl

                fcntl.flock(handle.fileno(), fcntl.LOCK_EX)
                try:
                    yield
                finally:
                    fcntl.flock(handle.fileno(), fcntl.LOCK_UN)


def _continuity_lock_identity(root: Path) -> tuple[str, Path]:
    """Return the shared canonical key and persistent lock path for a root."""
    key = str(root)
    lock_directory = Path(tempfile.gettempdir()) / "evospec-state-locks"
    lock_path = lock_directory / f"{sha256(key.encode('utf-8')).hexdigest()}.lock"
    return key, lock_path


def _continuity_lock_exists(lock_path: Path) -> bool:
    try:
        lock_path.lstat()
    except FileNotFoundError:
        return False
    return True


@contextmanager
def _continuity_publish_lock(root: Path) -> Iterator[None]:
    """Serialize state compare-and-publish across threads and Core processes."""
    key, lock_path = _continuity_lock_identity(root)
    with _continuity_lock(key, lock_path, create=True):
        yield


@contextmanager
def _continuity_existing_lock(key: str, lock_path: Path) -> Iterator[None]:
    """Lock an existing file without creating or initializing it."""
    with _continuity_lock(key, lock_path, create=False):
        yield


def _open_staging_file(path: Path, mode: int) -> tuple[int, Path]:
    # Windows can report W_OK on a directory where creation is denied. In that
    # case mkstemp can retry PermissionError up to TMP_MAX times. Only an actual
    # name collision warrants another exclusive create in the same directory.
    flags = (os.O_WRONLY | os.O_CREAT | os.O_EXCL
             | getattr(os, "O_BINARY", 0) | getattr(os, "O_NOFOLLOW", 0))
    for _ in range(8):
        temporary = path.with_name(f".{path.name}.{uuid4().hex}.tmp")
        try:
            return os.open(temporary, flags, mode), temporary
        except FileExistsError:
            continue
    raise FileExistsError("atomic staging name collision limit reached")


def _atomic_replace(
    path: Path, data: bytes, operations: FileOperations, *, strict_directory: bool = False,
    publish: Callable[[Path], None] | None = None, mode: int | None = None,
    before_replace: Callable[[], None] | None = None,
) -> None:
    try:
        if publish is None:
            path.parent.mkdir(parents=True, exist_ok=True)
        # Only new integration files use ordinary creation permissions (including umask).
        creation_mode = 0o666 if publish is not None and mode is None else 0o600
        descriptor, temporary = _open_staging_file(path, creation_mode)
    except OSError as error:
        raise _BeforeReplacement("atomic temporary setup failed") from error
    try:
        handle = os.fdopen(descriptor, "wb")
    except OSError as error:
        try:
            os.close(descriptor)
        except OSError as cleanup_error:
            del cleanup_error
        try:
            operations.unlink(temporary)
        except OSError as cleanup_error:
            del cleanup_error
        raise _BeforeReplacement("atomic temporary open failed") from error
    try:
        if operations.write(handle, data) != len(data):
            raise OSError("incomplete atomic write")
        operations.flush(handle)
        if mode is not None:
            os.chmod(temporary, mode)
        operations.fsync_file(handle.fileno())
        operations.close(handle)
        if before_replace is not None:
            before_replace()
        if publish is None:
            operations.replace(temporary, path)
        else:
            publish(temporary)
    except (OSError, ContinuityError) as error:
        try:
            handle.close()
        except OSError as cleanup_error:
            del cleanup_error
        try:
            operations.unlink(temporary)
        except OSError as cleanup_error:
            del cleanup_error
        if isinstance(error, ContinuityError) or publish is not None:
            raise
        raise _BeforeReplacement("atomic publication failed before replacement") from error
    try:
        operations.fsync_directory(path.parent)
    except OSError as error:
        # The rename may already be visible; a caller must reread before retrying.
        if strict_directory:
            raise AtomicFailure("publication durability is uncertain after replacement") from error


def _encode_recoverable_continuity(
    state: ContinuityStateData, description: str,
) -> bytes:
    encoded = encode_json(cast(JsonValue, cast(object, state)))
    if len(encoded) > _CONTINUITY_RECOVERY_MAX_BYTES:
        raise ContinuityError(
            "LIMIT_EXCEEDED",
            f"serialized continuity {description} exceeds its 4 MiB recovery bound",
        )
    return encoded

class ContinuityPersistence:
    """Shared-lock state and recoverable Markdown publication for composed work."""

    __slots__ = ("__root", "__operations")

    def __init__(self, root: Path, operations: FileOperations | None = None) -> None:
        self.__root = _resolved_root(root)
        self.__operations = FileOperations() if operations is None else operations

    @property
    def root(self) -> Path:
        return self.__root

    @property
    def repository_id(self) -> str:
        return sha256(str(self.__root).encode("utf-8")).hexdigest()[:16]

    def transaction(self):
        return _continuity_publish_lock(self.__root)

    def read_consistent(self, read: Callable[[], _ReadResult]) -> _ReadResult:
        """Read without creating a lock; retry under it if a writer appeared."""
        key, lock_path = _continuity_lock_identity(self.__root)
        if _continuity_lock_exists(lock_path):
            with _continuity_existing_lock(key, lock_path):
                return read()
        try:
            result = read()
        except Exception:
            if _continuity_lock_exists(lock_path):
                with _continuity_existing_lock(key, lock_path):
                    return read()
            raise
        if _continuity_lock_exists(lock_path):
            with _continuity_existing_lock(key, lock_path):
                return read()
        return result

    def assert_legacy_absent(self) -> None:
        path = self.__root / ".evospec" / "state.json"
        if path.exists() or path.is_symlink():
            raise ContinuityError(
                "MIXED_AUTHORITY",
                "legacy state.json and composed continuity cannot coexist; no migration or automatic mode switch is supported",
            )

    def check_constitution_paths(self) -> None:
        """Check the two exact targets before Constitution recording takes a writer lock."""
        for relative in (PROJECT_CONSTITUTION_PATH, PROJECT_DECISIONS_PATH):
            self.__safe_document_path(relative)

    def check_adoption_paths(self) -> None:
        self.check_constitution_paths()
        self.__safe_document_path(PROJECT_ADOPTION_PATH)
        self.__safe_document_path(".evospec/continuity.json")

    def load(self) -> ContinuityStateData | None:
        self.assert_legacy_absent()
        marker = self.__safe_document_path(".evospec/continuity.json")
        try:
            try:
                before = marker.lstat()
            except FileNotFoundError:
                return None
            if not S_ISREG(before.st_mode) or before.st_nlink != 1 or not before.st_ino:
                raise ContinuityError("UNSAFE_PATH", "continuity.json must be an identifiable unaliased regular file")
            fd = os.open(
                marker, os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0)
                | getattr(os, "O_NONBLOCK", 0) | getattr(os, "O_BINARY", 0),
            )
            with os.fdopen(fd, "rb") as handle:
                opened = os.fstat(handle.fileno())
                current = self.__safe_document_path(".evospec/continuity.json").lstat()
                if (
                    not S_ISREG(opened.st_mode) or opened.st_nlink != 1 or current.st_nlink != 1
                    or not os.path.samestat(before, opened) or not os.path.samestat(current, opened)
                ):
                    raise ContinuityError("UNSAFE_PATH", "continuity.json identity changed before reading")
                encoded = handle.read(_CONTINUITY_RECOVERY_MAX_BYTES + 1)
            if len(encoded) > _CONTINUITY_RECOVERY_MAX_BYTES:
                raise ContinuityError(
                    "CORRUPT_CONTINUITY", "continuity.json exceeds its recovery bound",
                )
            raw = decode_json(encoded.decode("utf-8"))
        except ContinuityError:
            raise
        except (OSError, UnicodeDecodeError, DecodeError, RecursionError) as error:
            raise ContinuityError(
                "CORRUPT_CONTINUITY", "continuity.json cannot be recovered",
            ) from error
        validate_continuity_state(raw, repository_id=self.repository_id)
        return cast(ContinuityStateData, cast(object, raw))

    def check_documents(self, state: ContinuityStateData) -> None:
        for relative, expected in state["documents"].items():
            actual = self.__document_hash(relative)
            if actual != expected:
                raise ContinuityError(
                    "DOCUMENT_DIVERGED",
                    f"{relative} changed outside Core; preserve it and reconcile manually",
                )

    def read_document_bytes(self, relative: str) -> bytes | None:
        """Read one bounded managed document through the persistence path guard."""
        path = self.__safe_document_path(relative)
        if not path.exists():
            return None
        try:
            if path.is_symlink() or not path.is_file():
                raise ContinuityError("UNSAFE_PATH", f"{path.name} is not a regular file")
            with path.open("rb") as handle:
                content = handle.read(512 * 1024 + 1)
        except ContinuityError:
            raise
        except OSError as error:
            raise ContinuityError("DOCUMENT_UNREADABLE", f"{path.name} cannot be read") from error
        if len(content) > 512 * 1024:
            raise ContinuityError("LIMIT_EXCEEDED", f"{relative} exceeds the document size limit")
        return content

    def evidence_hash(self, relative: str) -> str | None:
        """Resolve the reserved input scope separately from repository artifact paths."""
        from .domain import PYTHON_INPUTS

        if relative == PYTHON_INPUTS:
            from .bounded_check import snapshot

            return snapshot(self.__root)
        return self.artifact_hash(relative)

    def artifact_hash(self, relative: str) -> str | None:
        """Observe only the explicitly bound artifact, without traversing siblings."""
        if not continuity_check_descriptor_valid("artifact-present", relative):
            raise ContinuityError("UNSAFE_ARTIFACT", "artifact target is not repository-relative")
        parts = relative.split("/")
        path = self.__root
        try:
            for part in parts[:-1]:
                path /= part
                info = path.lstat()
                if not S_ISDIR(info.st_mode) or getattr(info, "st_file_attributes", 0) & FILE_ATTRIBUTE_REPARSE_POINT:
                    raise ContinuityError("UNSAFE_ARTIFACT", "artifact path is not an unaliased regular file")
            path /= parts[-1]
            info = path.lstat()
        except FileNotFoundError:
            return None
        except OSError as error:
            raise ContinuityError("UNSAFE_ARTIFACT", "artifact path cannot be inspected") from error
        if (
            not S_ISREG(info.st_mode) or info.st_nlink != 1 or not info.st_ino or info.st_size > 1024 ** 3
            or getattr(info, "st_file_attributes", 0) & FILE_ATTRIBUTE_REPARSE_POINT
        ):
            raise ContinuityError("UNSAFE_ARTIFACT", "artifact is aliased or exceeds the byte limit")
        try:
            fd = os.open(path, os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0)
                         | getattr(os, "O_NONBLOCK", 0) | getattr(os, "O_BINARY", 0))
            with os.fdopen(fd, "rb") as handle:
                opened = os.fstat(handle.fileno())
                if not S_ISREG(opened.st_mode) or opened.st_nlink != 1 or not os.path.samestat(info, opened):
                    raise ContinuityError("UNSAFE_ARTIFACT", "artifact identity changed before reading")
                digest = sha256()
                remaining = info.st_size
                while remaining:
                    chunk = handle.read(min(remaining, 1024 ** 2))
                    if not chunk:
                        break
                    remaining -= len(chunk)
                    digest.update(chunk)
                current = path.lstat()
                after = os.fstat(handle.fileno())
                if (
                    remaining or not os.path.samestat(current, after) or current.st_nlink != 1
                    or after.st_size != info.st_size or after.st_mtime_ns != info.st_mtime_ns
                    or after.st_ctime_ns != opened.st_ctime_ns
                    or info.st_mode != current.st_mode or path.resolve() != path
                    or getattr(current, "st_file_attributes", 0) & FILE_ATTRIBUTE_REPARSE_POINT
                ):
                    raise ContinuityError("UNSAFE_ARTIFACT", "artifact changed during observation")
                return digest.hexdigest()
        except OSError as error:
            raise ContinuityError("UNSAFE_ARTIFACT", "artifact could not be observed safely") from error

    def pending_resolution_preview(
        self, state: ContinuityStateData,
    ) -> dict[str, object] | None:
        """Project bounded third-version diagnostics without changing the journal."""
        token, current, _, conflicts = self.__pending_resolution_snapshot(state)
        if not conflicts:
            return None

        def preview(content: bytes | None, redact: bool) -> tuple[str | None, bool]:
            if content is None:
                return "<missing>", False
            if redact:
                return "<redacted>", False
            text = content.decode("utf-8", errors="replace")
            return text[:4096], len(text) > 4096

        pending = state["pending"]
        assert pending is not None
        writes = {item["path"]: item for item in pending["writes"]}
        visible: list[dict[str, object]] = []
        for relative in conflicts[:8]:
            write = writes.get(relative)
            intended = None if write is None else write["content"].encode("utf-8")
            redact = relative in (PROJECT_CONSTITUTION_PATH, PROJECT_ADOPTION_PATH, PROJECT_STACK_PATH) or relative.endswith("/decisions.md")
            current_preview, current_truncated = preview(current[relative], redact)
            intended_preview, intended_truncated = preview(intended, redact)
            visible.append({
                "path": relative,
                "current": current_preview,
                "intended": intended_preview,
                "current_truncated": current_truncated,
                "intended_truncated": intended_truncated,
            })
        return {
            "token": token,
            "conflict_paths": conflicts,
            "conflicts": visible,
            "omitted_conflicts": max(0, len(conflicts) - len(visible)),
        }

    def resolve_pending_preserving_current(
        self, state: ContinuityStateData, token: str, paths: list[str],
    ) -> None:
        """Rejournal explicit current-byte preservation, then recover remaining writes."""
        self.assert_legacy_absent()
        snapshot_token, _current, _current_digests, conflicts = (
            self.__pending_resolution_snapshot(state)
        )
        if token != snapshot_token:
            raise ContinuityError(
                "STALE_PUBLICATION_RESOLUTION",
                "publication bytes changed; reread status and use its current resolution token",
            )
        if (
            not paths or len(paths) > 4001 or len(paths) != len(set(paths))
            or set(paths) != set(conflicts)
        ):
            raise ContinuityError(
                "INVALID_REQUEST",
                "preserve_current_paths must name every current third-version path exactly once",
            )

        # Reobserve every affected byte immediately before replacing the journal.
        fresh_token, _fresh_current, fresh_digests, fresh_conflicts = (
            self.__pending_resolution_snapshot(state)
        )
        if fresh_token != token or fresh_conflicts != conflicts:
            raise ContinuityError(
                "STALE_PUBLICATION_RESOLUTION",
                "publication bytes changed while resolving; reread status for a fresh token",
            )
        pending = state["pending"]
        if pending is None:
            raise ContinuityError("NO_RECOVERY", "there is no pending document transaction")
        selected = set(paths)
        written = {item["path"] for item in pending["writes"]}
        if written & {PROJECT_CONSTITUTION_PATH, PROJECT_STACK_PATH} or selected & {PROJECT_CONSTITUTION_PATH, PROJECT_DECISIONS_PATH, PROJECT_ADOPTION_PATH}:
            raise ContinuityError("PENDING_RESOLUTION_UNSAFE", "restore exact governance bytes before recovery")
        next_state = cast(ContinuityStateData, cast(object, pending["next_state"]))
        for admission in next_state.get("decision_admissions", []):
            feature_id = admission["feature_id"]
            if feature_id is None:
                continue
            directory = next_state["features"][feature_id]["directory"]
            relative = f"specs/{directory}/decisions.md"
            if relative in selected and relative not in written:
                raise ContinuityError(
                    "PENDING_RESOLUTION_UNSAFE",
                    f"{relative}: restore the exact admitted Feature decision document before resuming",
                )
        replacement = deepcopy(state)
        replacement_pending = cast(
            ContinuityPending,
            cast(object, deepcopy(pending)),
        )
        replacement_pending["writes"] = [
            item for item in replacement_pending["writes"]
            if item["path"] not in selected
        ]
        read_set = self.__pending_read_set(state, pending)
        for relative in paths:
            read_set[relative] = fresh_digests[relative]
        replacement_pending["read_set"] = read_set
        replacement["pending"] = replacement_pending
        validate_continuity_state(replacement, repository_id=self.repository_id)
        journal_bytes = _encode_recoverable_continuity(
            replacement, "recovery journal",
        )
        marker = _artifact_path(self.__root, "continuity.json")
        self.assert_legacy_absent()
        try:
            _atomic_replace(
                marker, journal_bytes, self.__operations, strict_directory=True,
            )
        except (AtomicFailure, RecoveryError) as error:
            raise ContinuityError(
                "PUBLICATION_UNCERTAIN",
                "replacement recovery journal publication is uncertain; reread status before retrying",
            ) from error
        self.recover_pending(replacement)

    def __pending_resolution_snapshot(
        self, state: ContinuityStateData,
    ) -> tuple[str, dict[str, bytes | None], dict[str, str | None], list[str]]:
        validate_continuity_state(state, repository_id=self.repository_id)
        pending = state["pending"]
        if pending is None:
            raise ContinuityError("NO_RECOVERY", "there is no pending document transaction")
        writes = {item["path"]: item for item in pending["writes"]}
        read_set = self.__pending_read_set(state, pending)
        affected = sorted(set(writes) | set(read_set))
        current: dict[str, bytes | None] = {}
        digests: dict[str, str | None] = {}
        conflicts: list[str] = []
        for relative in affected:
            content = self.read_document_bytes(relative)
            digest = None if content is None else sha256(content).hexdigest()
            current[relative] = content
            digests[relative] = digest
            write = writes.get(relative)
            expected = read_set.get(
                relative, None if write is None else write["before"],
            )
            if digest != expected and (write is None or digest != write["sha256"]):
                conflicts.append(relative)
        material = json.dumps(
            {
                "revision": state["revision"],
                "pending": pending,
                "current": [[path, digests[path]] for path in affected],
            },
            ensure_ascii=False,
            sort_keys=True,
            separators=(",", ":"),
        ).encode("utf-8")
        token = "pubres-v1-" + sha256(material).hexdigest()
        return token, current, digests, conflicts

    def commit(
        self, current: ContinuityStateData, candidate: ContinuityStateData,
        writes: dict[str, tuple[bytes, str | None]],
        *, read_set: dict[str, str | None] | None = None,
        commit_guard: Callable[[], None] | None = None,
    ) -> None:
        self.assert_legacy_absent()
        if candidate["pending"] is not None:
            raise ContinuityError("INVALID_STATE", "candidate state cannot contain a pending journal")
        next_state = deepcopy(candidate)
        documents = dict(candidate["documents"])
        pending_writes: list[ContinuityPendingWrite] = []
        observed: dict[str, str | None] = (
            dict(current["documents"]) if read_set is None else dict(read_set)
        )
        if PROJECT_ADOPTION_PATH in current["documents"]:
            observed.setdefault(PROJECT_ADOPTION_PATH, current["documents"][PROJECT_ADOPTION_PATH])
        for relative, (content, before_hash) in sorted(writes.items()):
            self.__safe_document_path(relative)
            if type(content) is not bytes or len(content) > 512 * 1024:
                raise ContinuityError("LIMIT_EXCEEDED", f"{relative} exceeds the document size limit")
            try:
                text = content.decode("utf-8")
            except UnicodeDecodeError as error:
                raise ContinuityError("INVALID_DOCUMENT", f"{relative} is not UTF-8") from error
            actual_hash = self.__document_hash(relative)
            if relative not in observed:
                observed[relative] = before_hash
            if actual_hash != observed[relative]:
                raise ContinuityError(
                    "DOCUMENT_DIVERGED",
                    f"{relative} changed after it was read; reread and reconcile before writing",
                )
            digest = sha256(content).hexdigest()
            if actual_hash != before_hash and actual_hash != digest:
                raise ContinuityError(
                    "DOCUMENT_DIVERGED",
                    f"{relative} changed; reconcile it manually before writing",
                )
            if relative != PROJECT_STACK_PATH and (
                relative != PROJECT_CONSTITUTION_PATH or PROJECT_STACK_PATH not in writes
                or PROJECT_ADOPTION_PATH in writes or relative in documents
            ):
                documents[relative] = digest
            pending_writes.append({
                "path": relative, "before": before_hash,
                "content": text, "sha256": digest,
            })
        self.__check_read_set(observed, pending_writes, "after it was read; state was not published")
        next_state["documents"] = documents
        next_state["revision"] = candidate["revision"]
        next_state["pending"] = None
        validate_continuity_state(
            next_state, repository_id=self.repository_id, pending_state=True,
        )
        _ = _encode_recoverable_continuity(next_state, "state")
        next_state_record: dict[str, object] = {}
        next_state_record.update(next_state)
        pending_record: ContinuityPending = {
            "next_state": next_state_record,
            "writes": pending_writes,
            "read_set": observed,
        }
        journal: ContinuityStateData = {
            **current,
            "pending": pending_record,
        }
        validate_continuity_state(journal, repository_id=self.repository_id)
        self.__check_direct_clarification(current, next_state, pending_writes)
        self.__check_governed_preparation(current, next_state, pending_writes)
        journal_bytes = _encode_recoverable_continuity(journal, "recovery journal")
        marker = _artifact_path(self.__root, "continuity.json")
        self.assert_legacy_absent()
        if commit_guard is not None:
            commit_guard()
        try:
            _atomic_replace(
                marker,
                journal_bytes,
                self.__operations,
                strict_directory=True,
            )
        except (AtomicFailure, RecoveryError) as error:
            if isinstance(error, _BeforeReplacement) and isinstance(error.__cause__, PermissionError):
                raise ContinuityError(
                    "WRITE_PERMISSION_DENIED",
                    "Cannot write the continuity journal. Check write access to the project and reread status.",
                ) from error
            raise ContinuityError(
                "PUBLICATION_UNCERTAIN",
                "continuity journal publication is uncertain; reread before retrying",
            ) from error
        self.recover_pending(journal)

    def recover_pending(self, state: ContinuityStateData) -> None:
        self.assert_legacy_absent()
        validate_continuity_state(state, repository_id=self.repository_id)
        _ = _encode_recoverable_continuity(state, "recovery journal")
        pending = state["pending"]
        if pending is None:
            raise ContinuityError("NO_RECOVERY", "there is no pending document transaction")
        next_state = pending["next_state"]
        pending_writes = pending["writes"]
        validate_continuity_state(
            next_state, repository_id=self.repository_id, pending_state=True,
        )
        next_state = cast(ContinuityStateData, cast(object, next_state))
        final_state = deepcopy(next_state)
        final_state["pending"] = None
        validate_continuity_state(final_state, repository_id=self.repository_id)
        final_state_bytes = _encode_recoverable_continuity(final_state, "state")
        governance = {
            item["path"]: item["content"].encode("utf-8")
            for item in pending_writes
            if item["path"] in (PROJECT_CONSTITUTION_PATH, PROJECT_DECISIONS_PATH, PROJECT_ADOPTION_PATH)
        }
        archive = governance.get(PROJECT_ADOPTION_PATH)
        if PROJECT_DECISIONS_PATH in governance and PROJECT_CONSTITUTION_PATH not in governance:
            _ = admitted_project_decisions(governance[PROJECT_DECISIONS_PATH], final_state)
        if PROJECT_CONSTITUTION_PATH in governance:
            separating = archive is None and any(item["path"] == PROJECT_STACK_PATH for item in pending_writes)
            publication = governance[PROJECT_CONSTITUTION_PATH]
            decisions = governance.get(PROJECT_DECISIONS_PATH)
            if separating:
                if CONSTITUTION_STACK in read_constitution_markdown(publication):
                    raise ContinuityError("CORRUPT_CONTINUITY", "Stack separation did not remove the embedded section")
                current = self.read_document_bytes(PROJECT_CONSTITUTION_PATH)
                if current is not None and current != publication and separate_constitution(current) != publication:
                    raise ContinuityError("DOCUMENT_DIVERGED", "Constitution changed before Stack separation")
                decisions = self.read_document_bytes(PROJECT_DECISIONS_PATH) if PROJECT_DECISIONS_PATH in final_state["documents"] else None
            constitutions = admitted_constitutions(
                decisions, publication, final_state,
                preview=separating and PROJECT_CONSTITUTION_PATH not in final_state["documents"],
            )
            if archive is not None:
                history, _ = read_archive(archive)
                head = constitutions[-1]
                content_field = "constitution_markdown" if "constitution_markdown" in head else "terms"
                rationale = head.get("rationale")
                if rationale is None or history.get(content_field) != head.get(content_field) or history.get("rationale") != rationale:
                    raise ContinuityError("CORRUPT_CONTINUITY", "adoption history does not match the approved Constitution")
                verify_snapshot(self.__root, self.repository_id, archive)
        read_set = self.__pending_read_set(state, pending)
        self.__check_read_set(
            read_set, pending_writes, "before document publication; manual reconciliation is required",
        )
        self.__check_direct_clarification(state, final_state, pending_writes)
        self.__check_governed_preparation(state, final_state, pending_writes)
        prepared_writes: list[tuple[str, Path, bytes, str | None]] = []
        for item in pending_writes:
            relative = item["path"]
            content = item["content"]
            expected = item["sha256"]
            before = item["before"]
            if not isinstance(content, str):
                raise ContinuityError("CORRUPT_CONTINUITY", "recovery journal text is invalid")
            try:
                data = content.encode("utf-8")
            except UnicodeEncodeError as error:
                raise ContinuityError("CORRUPT_CONTINUITY", "journal text is not UTF-8") from error
            if sha256(data).hexdigest() != expected:
                raise ContinuityError("CORRUPT_CONTINUITY", "journal document digest does not match")
            destination = self.__safe_document_path(relative)
            actual = self.__document_hash(relative)
            if actual == expected:
                continue
            if actual != before:
                raise ContinuityError(
                    "DOCUMENT_DIVERGED",
                    f"{relative} no longer matches either journal version; manual reconciliation is required",
                )
            prepared_writes.append((relative, destination, data, before))

        def check_replacement(relative: str, before: str | None) -> None:
            if self.__document_hash(relative) != before:
                raise ContinuityError(
                    "DOCUMENT_DIVERGED",
                    f"{relative} changed during replacement preparation; manual reconciliation is required",
                )

        stack_reads = {
            path: read_set[path] for path in (PROJECT_STACK_PATH, PROJECT_CONSTITUTION_PATH) if path in read_set
        } if any(item["path"] == PROJECT_STACK_PATH for item in pending_writes) else {}
        for relative, destination, data, before in prepared_writes:
            def replacement_guard(relative: str = relative, before: str | None = before) -> None:
                if relative in stack_reads:
                    self.__check_read_set(stack_reads, pending_writes, "during Stack publication")
                check_replacement(relative, before)

            try:
                _atomic_replace(
                    destination, data, self.__operations, strict_directory=True, before_replace=replacement_guard,
                )
            except (AtomicFailure, RecoveryError) as error:
                raise ContinuityError(
                    "RECOVERY_INCOMPLETE",
                    f"publication for {relative} remains journaled; reconcile again after inspecting it",
                ) from error
        # Only intended writes and unchanged read dependencies can finalize the journal.
        final_reads = {**read_set, **{item["path"]: item["sha256"] for item in pending_writes}}

        def check_final_reads() -> None:
            self.__check_read_set(final_reads, [], "before state publication; manual reconciliation is required")

        check_final_reads()
        if archive is not None:
            verify_snapshot(self.__root, self.repository_id, archive)
        try:
            _atomic_replace(
                _artifact_path(self.__root, "continuity.json"),
                final_state_bytes,
                self.__operations,
                strict_directory=True,
                before_replace=check_final_reads,
            )
        except (AtomicFailure, RecoveryError) as error:
            raise ContinuityError(
                "PUBLICATION_UNCERTAIN",
                "documents are published but the journal may still be pending; reread before retrying",
            ) from error

    @staticmethod
    def __check_direct_clarification(
        state: ContinuityStateData, final: ContinuityStateData, writes: list[ContinuityPendingWrite],
    ) -> None:
        history = final.get("decision_admissions", [])
        if not history:
            return
        entry = history[-1]
        if entry["revision"] != final["revision"] or entry["source"] not in _DIRECT_REQUEST_PREFIXES:
            return
        # Domain validation has already pinned one Feature, one new admission and one write.
        owner = cast(str, entry["feature_id"])
        document, = writes
        path = document["path"]
        parsed = parse_document_content(document["content"].encode("utf-8"), path, "decisions", owner)
        records = parsed.get("decisions")
        if not isinstance(records, list) or not records:
            raise ContinuityError("CORRUPT_CONTINUITY", "Direct clarification has no decision record")
        last = records[-1]
        prior = {**parsed, "decisions": records[:-1]}
        if (
            not isinstance(last, dict) or last.get("id") != entry["id"]
            or _continuity_digest(last) != entry["content_digest"]
            or semantic_digest("decisions", parsed) != final.get("semantic_digests", {}).get(path)
            or (semantic_digest("decisions", prior) != state.get("semantic_digests", {}).get(path)
                if path in state["documents"] else len(records) != 1)
        ):
            raise ContinuityError(
                "CORRUPT_CONTINUITY", "Direct publication must preserve prior decisions and append the admitted text",
            )

    def __check_governed_preparation(
        self, state: ContinuityStateData, final: ContinuityStateData, writes: list[ContinuityPendingWrite],
    ) -> None:
        if not writes or PROJECT_CONSTITUTION_PATH not in state["documents"]:
            return
        mandate = next((
            item for item in final.get("mandates", {}).values() if item["recorded_revision"] == final["revision"]
        ), None)
        if mandate is None:
            return
        # The journal schema has already confined writes to this Feature's spec or direct Task.
        feature_id = mandate["feature_id"]
        prefix = f"specs/{state['features'][feature_id]['directory']}"
        spec_path, tasks_path = f"{prefix}/spec.md", f"{prefix}/tasks.md"
        intended = {item["path"]: item["content"].encode("utf-8") for item in writes}
        if not {spec_path, tasks_path} & intended.keys():
            return
        spec_bytes = intended[spec_path] if spec_path in intended else self.read_document_bytes(spec_path)
        invalid = ContinuityError("CORRUPT_CONTINUITY", "governed preparation must preserve the agreed Feature and Task scope")
        if spec_bytes is None:
            raise invalid
        spec = parse_document_content(spec_bytes, spec_path, "spec", feature_id)
        raw_criteria = spec.get("criteria")
        if type(raw_criteria) is not list or any(
            type(item) is not dict or not isinstance(item.get("id"), str) for item in raw_criteria
        ):
            raise invalid
        criteria = cast(list[dict[str, object]], raw_criteria)
        admitted_edit = any(
            item["path"].startswith(prefix + "/") and item["before"] != state["documents"].get(item["path"])
            for item in writes
        )
        if admitted_edit:
            criterion_digests = {item["id"]: _continuity_digest(item) for item in criteria}
            if (
                mandate.get("outcome_digest") != _continuity_digest(spec.get("outcome"))
                or any(criterion_digests.get(item["id"]) != item["digest"] for item in mandate["criteria"])
            ):
                raise invalid
            return
        old_metadata, new_metadata = state.get("identity_metadata", {}), final.get("identity_metadata", {})
        if spec_path in intended:
            prior_criteria: list[dict[str, object]] = []
            bound = {item["id"]: item["digest"] for item in mandate["criteria"]}
            for criterion in criteria:
                identity = cast(str, criterion["id"])
                digest = _continuity_digest(criterion)
                old = old_metadata.get(identity)
                if old is None:
                    raise invalid
                if old["digest"] == digest:
                    if new_metadata.get(identity) != old:
                        raise invalid
                    prior_criteria.append(criterion)
                    continue
                prior = {**criterion, "check_kind": UNBOUND_CHECK, "check_target": ""}
                if (
                    old["digest"] != _continuity_digest(prior) or bound.get(identity) != digest
                    or not continuity_check_descriptor_valid(criterion.get("check_kind"), criterion.get("check_target"))
                    or new_metadata.get(identity) != {**old, "digest": digest}
                ):
                    raise invalid
                prior_criteria.append(prior)
            if (
                prior_criteria == criteria
                or semantic_digest("spec", {**spec, "criteria": prior_criteria})
                != state.get("semantic_digests", {}).get(spec_path)
                or semantic_digest("spec", spec) != final.get("semantic_digests", {}).get(spec_path)
                or new_metadata.get(feature_id) != {
                    "feature_id": feature_id, "kind": "F", "active": True, "digest": _continuity_digest(spec),
                }
            ):
                raise invalid
        if tasks_path in intended:
            (task_id,) = final["task_states"].keys() - state["task_states"].keys()
            task = {
                "id": task_id, "title": spec.get("title"), "description": spec.get("outcome"),
                "increment_id": None, "criteria_ids": [item["id"] for item in criteria], "depends_on": [],
            }
            expected: dict[str, object] = {"feature_id": feature_id, "tasks": [task]}
            if (
                spec.get("increments") != []
                or tasks_path in state["documents"] and state.get("semantic_digests", {}).get(tasks_path)
                != semantic_digest("tasks", {"feature_id": feature_id, "tasks": []})
                or parse_document_content(intended[tasks_path], tasks_path, "tasks", feature_id) != expected
                or semantic_digest("tasks", expected) != final.get("semantic_digests", {}).get(tasks_path)
                or new_metadata.get(task_id) != {
                    "feature_id": feature_id, "kind": "T", "active": True, "digest": _continuity_digest(task),
                }
            ):
                raise invalid

    @staticmethod
    def __pending_read_set(state: ContinuityStateData, pending: ContinuityPending) -> dict[str, str | None]:
        if "read_set" in pending:
            return dict(pending["read_set"])
        if PROJECT_ADOPTION_PATH not in state["documents"]:
            return {}
        # Without a recorded read set, only unchanged admitted governance is provable.
        next_state = cast(ContinuityStateData, cast(object, pending["next_state"]))
        reads: dict[str, str | None] = {}
        for path in (PROJECT_ADOPTION_PATH, PROJECT_CONSTITUTION_PATH, PROJECT_DECISIONS_PATH):
            digest = state["documents"].get(path)
            if digest is None or next_state["documents"].get(path) != digest:
                raise ContinuityError(
                    "CORRUPT_CONTINUITY",
                    f"{path}: old-format journal cannot prove unchanged admitted governance; recovery cannot advance",
                )
            reads[path] = digest
        return reads

    def __check_read_set(
        self, read_set: dict[str, str | None], writes: list[ContinuityPendingWrite], detail: str,
    ) -> None:
        intended = {item["path"]: item["sha256"] for item in writes}
        for relative, expected in read_set.items():
            actual = self.__document_hash(relative)
            if actual != expected and (relative not in intended or actual != intended[relative]):
                raise ContinuityError("DOCUMENT_DIVERGED", f"{relative} changed {detail}")

    def __document_hash(self, relative: object) -> str | None:
        path = self.__safe_document_path(relative)
        if not path.exists():
            return None
        try:
            if path.is_symlink() or not path.is_file():
                raise ContinuityError("UNSAFE_PATH", f"{path.name} is not a regular file")
            return sha256(path.read_bytes()).hexdigest()
        except OSError as error:
            raise ContinuityError("DOCUMENT_UNREADABLE", f"{path.name} cannot be read") from error

    def __safe_document_path(self, relative: object) -> Path:
        if type(relative) is not str or (
            relative not in (".evospec/continuity.json", PROJECT_STACK_PATH) and _CONTINUITY_DOC.fullmatch(relative) is None
        ):
            raise ContinuityError("UNSAFE_PATH", "continuity path is outside the managed document set")
        path = self.__root / Path(relative)
        current = self.__root
        try:
            parts = Path(relative).parts
            for index, part in enumerate(parts):
                current = current / part
                try:
                    info = current.lstat()
                except FileNotFoundError:
                    continue
                if S_ISLNK(info.st_mode) or getattr(info, "st_file_attributes", 0) & FILE_ATTRIBUTE_REPARSE_POINT:
                    raise ContinuityError("UNSAFE_PATH", "continuity refuses symbolic-link targets")
                if index < len(parts) - 1 and relative in (
                    PROJECT_CONSTITUTION_PATH, PROJECT_DECISIONS_PATH, PROJECT_ADOPTION_PATH, PROJECT_STACK_PATH, ".evospec/continuity.json",
                ):
                    if not S_ISDIR(info.st_mode):
                        raise ContinuityError("UNSAFE_PATH", f"{relative} has a non-directory ancestor")
                if index == len(parts) - 1 and relative == PROJECT_STACK_PATH and (
                    not S_ISREG(info.st_mode) or info.st_nlink != 1
                ):
                    raise ContinuityError("UNSAFE_PATH", "Stack must be an unaliased regular file")
            resolved = path.resolve()
            if not resolved.is_relative_to(self.__root) or (
                relative in (PROJECT_CONSTITUTION_PATH, PROJECT_ADOPTION_PATH, PROJECT_STACK_PATH) and resolved != path
            ):
                raise ContinuityError("UNSAFE_PATH", "continuity path escapes the repository")
        except OSError as error:
            raise ContinuityError("UNSAFE_PATH", "continuity path cannot be resolved") from error
        return path

def load_integration_providers(root: Path) -> tuple[str, ...]:
    """Recover tool-owned provider registrations without loading workflow authority."""
    path = integration_registry_path(root)
    if not path.exists():
        return ()
    try:
        raw = decode_json(path.read_text(encoding="utf-8"))
        if type(raw) is not dict or set(raw) != {"schema", "providers"}:
            raise DecodeError("integration registry fields are invalid")
        if type(raw["schema"]) is not int or raw["schema"] != INTEGRATION_REGISTRY_SCHEMA:
            raise DecodeError("unknown integration registry schema")
        providers = raw["providers"]
        if (
            type(providers) is not list
            or any(type(provider) is not str or not provider for provider in providers)
            or len(providers) != len(set(providers))
        ):
            raise DecodeError("integration providers must be unique nonempty strings")
        return tuple(cast(list[str], providers))
    except (OSError, UnicodeDecodeError, DecodeError) as error:
        raise IntegrationRegistryError("integration registry cannot be recovered") from error


def save_integration_providers(root: Path, providers: set[str]) -> None:
    """Atomically save the exact set of registered provider names."""
    try:
        _atomic_replace(
            integration_registry_path(root),
            integration_registry_content(providers).encode("utf-8"),
            FileOperations(),
        )
    except AtomicFailure as error:
        raise IntegrationRegistryError("integration registry could not be saved") from error


def integration_registry_path(root: Path) -> Path:
    """Return the tool-owned registry artifact path under an accessible repository."""
    return _artifact_path(_resolved_root(root), "integrations.json")


def integration_registry_content(providers: set[str]) -> str:
    """Render canonical integration-registry JSON for a validated provider set."""
    if any(not provider for provider in providers):
        raise IntegrationRegistryError("integration providers must be nonempty strings")
    value: dict[str, JsonValue] = {
        "schema": INTEGRATION_REGISTRY_SCHEMA,
        "providers": cast(JsonValue, sorted(providers)),
    }
    return encode_json(value).decode("utf-8")


def _project_index_path() -> Path:
    # Keep the locator separate from the installer-owned runtime directory.
    base = Path.home()
    if not base.is_absolute() or base == Path(base.anchor) or base.drive.startswith("\\\\"):
        raise IntegrationRegistryError("no local per-user directory for the integration index")
    if base.resolve(strict=True) != base or not S_ISDIR(base.stat().st_mode):
        raise IntegrationRegistryError("unsafe per-user directory for the integration index")
    directory = base / ".evospec-integrations" if os.name == "nt" else base / ".local/share/evospec-integrations"
    for parent in (*reversed(directory.parents), directory):
        try:
            info = parent.lstat()
        except FileNotFoundError:
            continue
        if not S_ISDIR(info.st_mode) or getattr(info, "st_file_attributes", 0) & FILE_ATTRIBUTE_REPARSE_POINT:
            raise IntegrationRegistryError("unsafe integration index directory")
        if os.name == "posix" and parent.is_relative_to(base) and (info.st_uid != os.getuid() or info.st_mode & 0o022):
            raise IntegrationRegistryError("integration index directory is not privately writable")
    return directory / "projects.json"


def _index_file_info(path: Path) -> os.stat_result:
    info = path.lstat()
    if (
        not S_ISREG(info.st_mode) or info.st_nlink != 1 or not info.st_ino
        or getattr(info, "st_file_attributes", 0) & FILE_ATTRIBUTE_REPARSE_POINT
    ):
        raise IntegrationRegistryError("unsafe integration index file")
    if os.name == "posix" and (info.st_uid != os.getuid() or info.st_mode & 0o022):
        raise IntegrationRegistryError("integration index file is not privately writable")
    return info


def _assert_index_handle(fd: int, before: os.stat_result) -> None:
    opened = os.fstat(fd)
    if not os.path.samestat(before, opened) or opened.st_nlink != 1:
        raise IntegrationRegistryError("integration index changed before use")
    if os.name == "posix" and (opened.st_uid != os.getuid() or opened.st_mode & 0o022):
        raise IntegrationRegistryError("integration index handle is not privately writable")


ADVISOR = "INDEPENDENT_ADVISOR"
SESSION = "INDEPENDENT_SESSION"
REVIEWERS = (ADVISOR, SESSION)


@dataclass
class IntegrationIndex:
    projects: dict[Path, ProjectIdentity] = field(default_factory=dict)
    overrides: dict[Path, str] = field(default_factory=dict)
    default_approval: str = "auto"

    reviewers: dict[Path, str] = field(default_factory=dict)
    default_reviewer: str = ADVISOR

    def reviewer(self, root: Path) -> tuple[str, str]:
        if root in self.reviewers:
            return self.reviewers[root], "project"
        return self.default_reviewer, "global"

    def approval(self, root: Path) -> tuple[str, str]:
        override = self.overrides.get(root)
        if override == "legacy":
            return "manual", "global" if self.default_approval == "manual" else "legacy"
        return (override, "project") if override else (self.default_approval, "global")

    def serialize(self) -> bytes:
        entries: dict[str, JsonValue] = {}
        for root, identity in self.projects.items():
            entry: dict[str, JsonValue] = {"identity": list(identity)}
            if root in self.overrides:
                entry["approval"] = self.overrides[root]
            if root in self.reviewers:
                entry["reviewer"] = self.reviewers[root]
            entries[str(root)] = entry
        if self.reviewers or self.default_reviewer != ADVISOR:
            return encode_json({"schema": 3, "default_approval": self.default_approval,
                                "default_reviewer": self.default_reviewer, "projects": entries})
        return encode_json({"schema": 2, "default_approval": self.default_approval, "projects": entries})


def _read_project_index(path: Path) -> IntegrationIndex:
    try:
        before = _index_file_info(path)
    except FileNotFoundError:
        return IntegrationIndex()
    with path.open("rb") as handle:
        _assert_index_handle(handle.fileno(), before)
        raw = decode_json(handle.read().decode("utf-8"))
    if (not isinstance(raw, dict) or type(raw.get("schema")) is not int
            or raw["schema"] not in (1, 2, 3) or "projects" not in raw or not isinstance(raw["projects"], dict)):
        raise DecodeError("invalid integration index schema")
    legacy = raw["schema"] == 1
    expected = {"schema", "projects"} if legacy else {"schema", "projects", "default_approval"}
    modern = raw["schema"] == 3
    if modern:
        expected.add("default_reviewer")
    reviewer = raw.get("default_reviewer", ADVISOR)
    if not isinstance(reviewer, str) or reviewer not in REVIEWERS:
        raise DecodeError("invalid reviewer default")
    default = raw.get("default_approval", "auto")
    if set(raw) != expected or not isinstance(default, str) or default not in ("auto", "manual"):
        raise DecodeError("invalid integration approval default")
    index = IntegrationIndex(default_approval=default, default_reviewer=reviewer)
    projects = index.projects
    for location, entry in cast(dict[str, JsonValue], raw["projects"]).items():
        if legacy:
            identity = entry
            index.overrides[Path(location)] = "legacy"
        else:
            allowed = {"identity", "approval", "reviewer"} if modern else {"identity", "approval"}
            if not isinstance(entry, dict) or "identity" not in entry or not set(entry) <= allowed:
                raise DecodeError("invalid integration project")
            if "reviewer" in entry:
                policy = entry["reviewer"]
                if not isinstance(policy, str) or policy not in REVIEWERS:
                    raise DecodeError("invalid reviewer policy")
                index.reviewers[Path(location)] = policy
            identity = entry["identity"]
            if "approval" in entry:
                mode = entry["approval"]
                if not isinstance(mode, str) or mode not in ("auto", "manual", "legacy"):
                    raise DecodeError("invalid integration approval")
                index.overrides[Path(location)] = mode
        root = Path(location)
        if (
            not root.is_absolute() or root == Path(root.anchor) or root.drive.startswith("\\\\")
            or root in projects or str(root) != location or ".." in root.parts or "\0" in location
            or not isinstance(identity, list) or len(identity) != 5
            or any(type(item) is not int or item < 0 for item in identity)
            or not identity[1] or not identity[3] or not identity[4]
        ):
            raise DecodeError("invalid integration index entry")
        projects[root] = cast(ProjectIdentity, tuple(identity))
    return index


def load_approval_index() -> IntegrationIndex:
    """Read the last published locator snapshot without creating a lock or directory."""
    try:
        return _read_project_index(_project_index_path())
    except PermissionError as error:
        raise IntegrationRegistryError(f"integration index cannot be read: {error.strerror or error}") from error
    except (OSError, UnicodeError, DecodeError) as error:
        raise IntegrationRegistryError("integration index cannot be read") from error


def load_integration_index() -> dict[Path, ProjectIdentity]:
    return load_approval_index().projects


@contextmanager
def _project_index_lock(path: Path) -> Iterator[None]:
    # This lock coordinates locator writers only, never Core operations.
    with _PROJECT_INDEX_LOCK:
        path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        if _project_index_path().parent != path.parent:
            raise IntegrationRegistryError("integration index directory changed")
        flags = getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0)
        try:
            before = _index_file_info(path)
        except FileNotFoundError:
            before = None
        fd = os.open(path, os.O_RDWR | os.O_CREAT | flags, 0o600)
        with os.fdopen(fd, "r+b") as handle:
            info = _index_file_info(path)
            if info.st_size or (before is not None and not os.path.samestat(before, info)):
                raise IntegrationRegistryError("unsafe integration index lock")
            _assert_index_handle(fd, info)
            if os.name == "nt":
                import msvcrt

                msvcrt.locking(fd, msvcrt.LK_LOCK, 1)
                try:
                    yield
                finally:
                    handle.seek(0)
                    msvcrt.locking(fd, msvcrt.LK_UNLCK, 1)
            else:
                import fcntl

                fcntl.flock(fd, fcntl.LOCK_EX)
                yield  # Closing the descriptor releases the lock, without unlinking it.


def _edit_index(edit: Callable[[IntegrationIndex], bool]) -> None:
    try:
        path = _project_index_path()
        with _project_index_lock(path.with_name("projects.lock")):
            index = _read_project_index(path)
            if edit(index):
                _atomic_replace(path, index.serialize(), FileOperations())
    except (OSError, UnicodeError, DecodeError, AtomicFailure) as error:
        cause = error.__cause__ if isinstance(error, AtomicFailure) else error
        if isinstance(cause, PermissionError):
            raise IntegrationRegistryError(
                f"integration index could not be updated: {cause.strerror or cause}",
            ) from error
        raise IntegrationRegistryError("integration index could not be updated") from error


def update_integration_index(
    root: Path, directory_id: tuple[int, int], identity: ProjectIdentity | None, *, new_project: bool = False,
) -> None:
    """Only an explicit first installation can enroll an inheriting project."""
    def edit(index: IntegrationIndex) -> bool:
        prior = index.projects.get(root)
        if identity is None:
            if prior is None or prior[:2] != directory_id:
                return False
            del index.projects[root]
            index.reviewers.pop(root, None)
            index.overrides.pop(root, None)
        elif prior == identity:
            return False
        else:
            if prior is None or prior[:2] != directory_id:
                index.reviewers.pop(root, None)
                if new_project and prior is None:
                    index.overrides.pop(root, None)
                else:
                    index.overrides[root] = "legacy"
            index.projects[root] = identity
        return True

    if identity is None and root not in load_integration_index():
        return
    _edit_index(edit)


def set_reviewer(mode: str, root: Path | None = None, identity: ProjectIdentity | None = None) -> None:
    if mode not in REVIEWERS and not (root is not None and mode == "inherit"):
        raise IntegrationRegistryError("invalid reviewer policy")

    def edit(index: IntegrationIndex) -> bool:
        if root is None:
            index.default_reviewer = mode
        elif identity is None or index.projects.get(root) != identity:
            raise IntegrationRegistryError("project registration changed or missing")
        elif mode == "inherit":
            index.reviewers.pop(root, None)
        else:
            index.reviewers[root] = mode
        return True

    _edit_index(edit)


def set_approval(mode: str, root: Path | None = None, identity: ProjectIdentity | None = None) -> None:
    """Publish a per-user default or a verified physical project's override."""
    if mode not in ("auto", "manual") and not (root is not None and mode == "inherit"):
        raise IntegrationRegistryError("invalid approval mode")

    def edit(index: IntegrationIndex) -> bool:
        if root is None:
            index.default_approval = mode
        elif identity is None or index.projects.get(root) != identity:
            raise IntegrationRegistryError("project registration changed or missing")
        elif mode == "inherit":
            index.overrides.pop(root, None)
        else:
            index.overrides[root] = mode
        return True

    _edit_index(edit)


__all__ = (
    "AtomicFailure",
    "BinaryFile",
    "ContinuityPersistence",
    "DecodeError",
    "FileOperations",
    "IntegrationRegistryError",
    "RecoveryError",
    "decode_json",
    "encode_json",
    "integration_registry_content",
    "integration_registry_path",
    "load_integration_providers",
    "save_integration_providers",
)
