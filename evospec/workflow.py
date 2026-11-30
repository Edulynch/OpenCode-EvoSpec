"""Agent-independent facade for Composed continuity operations."""

from __future__ import annotations

from pathlib import Path

from .persistence import FileOperations
from .services import CoreService


class WorkflowService:
    """Keep adapters on the single Core-to-continuity operation path."""

    __slots__ = ("__root", "__core")

    def __init__(self, root: Path, core: CoreService) -> None:
        self.__root = root
        self.__core = core

    @classmethod
    def open(
        cls, root: Path, operations: FileOperations | None = None,
    ) -> WorkflowService:
        return cls(root, CoreService.open(root, operations))

    def continuity(
        self, operation: str, expected_revision: int | None,
        session_id: str, data: dict[str, object] | None = None,
    ) -> dict[str, object]:
        """Run one Composed operation through Core and ContinuityPersistence."""
        return self.__core.composed_continuity(
            operation, expected_revision, session_id, {} if data is None else data,
        )
