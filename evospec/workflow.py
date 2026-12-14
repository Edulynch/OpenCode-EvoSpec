"""Agent-independent facade for Composed continuity operations."""

from __future__ import annotations

from pathlib import Path

from .continuity import execute as execute_continuity
from .persistence import FileOperations


class WorkflowService:
    """Route adapter calls through the single continuity authority."""

    __slots__ = ("__root", "__operations")
    __root: Path
    __operations: FileOperations | None

    def __init__(
        self, root: Path, operations: FileOperations | None = None,
    ) -> None:
        self.__root = root.resolve()
        self.__operations = operations

    @classmethod
    def open(
        cls, root: Path, operations: FileOperations | None = None,
    ) -> WorkflowService:
        return cls(root, operations)

    def continuity(
        self, operation: str, expected_revision: int | None,
        session_id: str, data: dict[str, object] | None = None,
        *, opencode_observed: bool = False, compact: bool = False,
    ) -> dict[str, object]:
        """Run one Composed operation through continuity and its persistence layer."""
        return execute_continuity(
            self.__root, operation, expected_revision, session_id,
            {} if data is None else data, self.__operations,
            opencode_observed=opencode_observed, **({"compact": True} if compact else {}),
        )
