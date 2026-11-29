"""Core boundary for the single Composed continuity authority."""

from __future__ import annotations

from pathlib import Path
from typing import final

from .continuity import execute as execute_continuity
from .persistence import FileOperations


class ServiceConstructionError(TypeError):
    """Raised when callers bypass the supported open path."""


_CORE_SERVICE_FACTORY_TOKEN = object()


@final
class CoreService:
    """Route Composed operations through continuity and its persistence layer."""

    __slots__ = ("__root", "__operations")
    __root: Path
    __operations: FileOperations | None

    def __init__(
        self,
        root: Path | None = None,
        operations: FileOperations | None = None,
        *,
        _factory_token: object | None = None,
    ) -> None:
        if _factory_token is not _CORE_SERVICE_FACTORY_TOKEN or root is None:
            raise ServiceConstructionError("use CoreService.open()")
        self.__root = root.resolve()
        self.__operations = operations

    @classmethod
    def open(
        cls, root: Path, operations: FileOperations | None = None,
    ) -> CoreService:
        return cls(root, operations, _factory_token=_CORE_SERVICE_FACTORY_TOKEN)

    def composed_continuity(
        self, operation: str, expected_revision: int | None,
        session_id: str, data: dict[str, object],
    ) -> dict[str, object]:
        """Run one Composed operation without introducing a second authority."""
        return execute_continuity(
            self.__root, operation, expected_revision, session_id, data,
            self.__operations,
        )
